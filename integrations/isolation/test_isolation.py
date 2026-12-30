"""Exercise the isolation broker. Supply --image only on a Docker test host."""

import argparse
from contextlib import ExitStack, contextmanager
from functools import partial
from http.server import BaseHTTPRequestHandler
from io import BytesIO
import json
from pathlib import Path
from queue import Queue
import subprocess
import sys
from threading import Thread
import time
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import serve
import isolated_worker
from container_guard import guard
from isolated_worker import container_args
from dashdom import DashDOM, DashDOMError
from fixture_http import LoopbackServer

DASHDOM = None
IMAGE = None
LINUX_SANDBOX = False
WINDOWS_JOB = False


def call(broker, tab="default", tool="dashdom_snapshot", **args):
    return broker.dispatch("tools/call", dict(name=tool, arguments=dict(session_id=tab, **args)))


def initialize(factory, capacity=2):
    broker = serve.Broker(factory, capacity)
    broker.dispatch("initialize", {"protocolVersion": "2025-11-25"})
    return broker


class PermissionTests(unittest.TestCase):
    def setUp(self):
        from io import StringIO
        self.log = StringIO()
        self.worker = Mock()
        self.worker.tools = [{"name": "dashdom_" + op} for op in ("snapshot", "close_session", "click")]
        self.worker.server_info = {"protocolVersion": "2025-11-25"}
        self.factory = Mock(return_value=self.worker)

    def configured(self, names, *, isolated_reads=False):
        policy = serve.ToolPolicy(names, audit=True, stream=self.log)
        broker = serve.Broker(self.factory, 1, isolated_reads=isolated_reads, policy=policy)
        self.addCleanup(broker.close)
        broker.dispatch("initialize", {})
        return broker

    def test_hidden_tools_cannot_consume_tabs_or_close_live_workers(self):
        broker = self.configured("dashdom_snapshot")
        self.assertEqual(broker.dispatch("tools/list", {}), {"tools": [{"name": "dashdom_snapshot"}]})
        for name in ("dashdom_click", "unlisted-private-name", ["dashdom_snapshot"]):
            with self.assertRaises(serve.RpcError):
                call(broker, "private", name, url="https://example.org/path")
        self.assertFalse(broker.tabs)
        self.assertIs(broker.spare, self.worker)
        self.worker.call.assert_not_called()
        call(broker, "private")
        with self.assertRaises(serve.RpcError):
            call(broker, "private", "dashdom_close_session")
        self.assertIs(broker.tabs["private"], self.worker)
        self.worker.close.assert_not_called()
        self.factory.assert_called_once_with()
        self.worker.call.assert_called_once_with("dashdom_snapshot", {"session_id": "private"})
        deny = dict(event="tools/call", decision="deny")
        allow = dict(event="tools/call", decision="allow", tool="dashdom_snapshot")
        self.assertEqual([json.loads(line) for line in self.log.getvalue().splitlines()],
                         [deny, deny, deny, allow, deny])

    def test_unavailable_tool_closes_discovery_worker(self):
        with self.assertRaises(serve.RpcError):
            self.configured("dashdom_snapshot,dashdom_missing")
        self.worker.close.assert_called_once_with()
        self.assertEqual(self.log.getvalue(), "")

    def test_isolated_mode_remains_static_and_cannot_gain_actions(self):
        self.worker.isolated_reads = True
        self.worker.tools += [dict(name=name, inputSchema=schema) for name, schema in serve.READ_TOOLS.items()]
        for tool in self.worker.tools:
            tool.setdefault("inputSchema", {})
        with self.assertRaises(serve.RpcError):
            self.configured("dashdom_click", isolated_reads=True)
        worker = self.worker
        worker.close.assert_called_once_with()
        broker = self.configured("dashdom_navigate", isolated_reads=True)
        self.assertEqual(len(broker.tools), 1)
        self.assertEqual(broker.tools[0]["inputSchema"]["properties"]["javascript"]["enum"], [False])
        for tool in ("dashdom_workflow", "dashdom_navigate"):
            with self.assertRaises(serve.RpcError):
                call(broker, "private", tool, url="https://example.org/", javascript=True)
        self.assertEqual(self.factory.call_count, 2)
        worker.call.assert_not_called()

    def test_cli_rejects_duplicate_configuration_before_start(self):
        with patch.object(sys, "argv", ["serve.py", "--allow-tools", "dashdom_click",
                                       "--allow-tools", "dashdom_text"]), patch.object(serve, "Browser") as launch:
            with patch.object(sys, "stderr"), self.assertRaises(SystemExit) as stopped:
                serve.main()
            self.assertEqual(stopped.exception.code, 2)
            launch.assert_not_called()


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.first, self.second = Mock(), Mock()
        for worker in (self.first, self.second):
            worker.tools = [{"name": "dashdom_" + name} for name in ("snapshot", "close_session")]
            worker.server_info = {"protocolVersion": "2025-11-25"}
        self.spawn = Mock(side_effect=[self.first, self.second])
        self.broker = initialize(self.spawn, capacity=1)
        self.addCleanup(self.broker.close)

    def test_reject_invalid_calls_and_ignore_notifications(self):
        for tab in (None, 0, "a/b", "", "x" * 129):
            with self.subTest(tab=tab), self.assertRaises(serve.RpcError):
                call(self.broker, tab)
        with self.assertRaises(serve.RpcError):
            call(self.broker, "a", "unknown")
        self.assertIsNone(serve.answer(self.broker, b'{"jsonrpc":"2.0","method":"tools/call",'
                                                  b'"params":{"name":"dashdom_snapshot"}}'))
        self.first.call.assert_not_called()
        self.assertFalse(self.broker.tabs)

    def test_bounded_frame_recovery_and_eof_cleanup(self):
        call(self.broker)
        ping = b'{"jsonrpc":"2.0","id":"abc","method":"ping"}\n'
        source = BytesIO(b"{" + b"x" * (serve.MAX_REQUEST * 2) + ping + b"\xff\n" + ping)
        sink = BytesIO()
        serve.serve(self.broker, source, sink)
        replies = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual([r["error"]["code"] for r in replies[:-1]], [-32700, -32700])
        self.assertEqual(replies[-1], dict(jsonrpc="2.0", id="abc", result={}))
        self.first.close.assert_called_once()

    def test_worker_reply_limit_kills_before_forwarding(self):
        for wire in (b"x" * 100 + b"\n", b"truncated"):
            worker = Mock(_messages=Queue())
            worker._proc.stdout = BytesIO(wire)
            with patch.object(isolated_worker, "MAX_REPLY", 32):
                isolated_worker.Worker._listen(worker)
            worker._proc.kill.assert_called_once()
            self.assertIsNone(worker._messages.get_nowait())

    def test_reply_backlog_is_bounded_across_transports(self):
        worker = Mock(_messages=Queue())
        worker._proc.stdout = BytesIO(b"1\n2\n3\n4\n")
        isolated_worker.Worker._listen(worker)
        worker._proc.kill.assert_called_once()
        self.assertEqual([worker._messages.get_nowait() for _ in range(3)], [b"1\n", b"2\n", None])

    def test_transport_failure_never_retries_or_reuses_worker(self):
        self.first.call.side_effect = TimeoutError("private URL")
        failure = call(self.broker)
        self.assertTrue(failure["isError"])
        self.assertNotIn("private URL", str(failure))
        self.first.call.assert_called_once()
        self.first.close.assert_called_once()
        self.spawn.assert_called_once()
        call(self.broker)
        self.second.call.assert_called_once()

    def test_capacity_close_and_reopen(self):
        call(self.broker, "a")
        self.assertTrue(call(self.broker, "b")["isError"])
        call(self.broker, "absent", "dashdom_close_session")
        self.spawn.assert_called_once()
        self.first.close.assert_not_called()
        call(self.broker, "a", "dashdom_close_session")
        self.first.close.assert_called_once()
        call(self.broker, "a")
        self.second.call.assert_called_once()

    def test_docker_flags_offline_by_default(self):
        argv = container_args("local:trusted", "test", 3, False)
        self.assertEqual(argv[:2], ["docker", "create"])
        for opt in ["--pull=never", "--rm", "--read-only", "65532:65532", "--ipc=none",
                    "no-new-privileges", "--cap-drop=ALL", "--memory=768m", "--memory-swap=768m",
                    "--log-driver=none", "--no-healthcheck", "--cgroupns=private", "fsize=0:0", "cpu=120:120",
                    "--cpus=1", "--pids-limit=64", "nofile=256:256", "core=0:0", "DASHDOM_WORKER_SLOT=3"]:
            self.assertIn(opt, argv)
        self.assertEqual(argv[argv.index("--network") + 1], "none")
        self.assertIn("bridge", container_args("local:trusted", "test", 1, True))
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "FTP_PROXY", "ALL_PROXY"):
            for name in (key, key.lower()):
                self.assertIn(name + "=", argv)
        with self.assertRaises(ValueError):
            container_args("--privileged", "test", 1, False)

    def test_invalid_image_options_do_not_start_native_workers(self):
        with patch.object(subprocess, "Popen") as popen:
            for options in ({"image": ""}, {"public": True}, {"image": "local", "allow_private_network": True}):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    serve.Browser("dashdom", **options)
            popen.assert_not_called()

    def test_linux_sandbox_cannot_downgrade_to_other_modes(self):
        with patch.object(subprocess, "Popen") as popen:
            with self.assertRaises(ValueError):
                serve.Browser("dashdom", image="local", linux_sandbox=True)
            with patch.object(sys, "platform", "win32"), self.assertRaises(ValueError):
                serve.Browser("dashdom", linux_sandbox=True)
            popen.assert_not_called()

    def test_windows_job_cannot_downgrade_to_other_modes(self):
        with patch.object(subprocess, "Popen") as popen:
            with self.assertRaises(ValueError):
                serve.Browser("dashdom", image="local", windows_job=True)
            with self.assertRaises(ValueError):
                serve.Browser("dashdom", linux_sandbox=True, windows_job=True)
            with patch.object(sys, "platform", "linux"), self.assertRaises(ValueError):
                serve.Browser("dashdom", windows_job=True)
            popen.assert_not_called()

    def test_docker_guard_only_removes_its_own_container_on_eof(self):
        name = "dashdom-" + "f" * 32
        with patch.object(subprocess, "run") as run:
            guard(name, BytesIO(b"x"))
            with self.assertRaises(ValueError):
                guard("other", BytesIO())
            run.assert_not_called()
            guard(name, BytesIO())
            run.assert_called_once_with(["docker", "rm", "--force", "--volumes", name],
                                        stdin=subprocess.DEVNULL, timeout=10, check=False)


class IsolatedReadTests(unittest.TestCase):
    def reader(self):
        worker = MagicMock(isolated_reads=True)
        worker.__enter__.return_value = worker
        worker.tools = [
            dict(name=name, inputSchema=dict(properties={**schema["properties"], "submit": {}}))
            for name, schema in serve.READ_TOOLS.items()
        ] + [dict(name="dashdom_click", inputSchema={})]
        worker.server_info = {"protocolVersion": "2025-11-25"}
        return worker

    def setUp(self):
        self.discovery, self.first, self.second = self.reader(), self.reader(), self.reader()
        self.spawn = Mock(side_effect=[self.discovery, self.first, self.second])
        self.broker = serve.Broker(self.spawn, 1, isolated_reads=True)
        self.addCleanup(self.broker.close)
        self.broker.dispatch("initialize", {})
        self.url = "https://example.test/search"

    def test_static_apis_only_and_fresh_worker_per_call(self):
        tools = self.broker.dispatch("tools/list", {})["tools"]
        self.assertEqual([t["name"] for t in tools], ["dashdom_navigate", "dashdom_workflow"])
        for tool in tools:
            schema = tool["inputSchema"]
            self.assertFalse(schema["additionalProperties"])
            self.assertNotIn("submit", schema["properties"])
            self.assertEqual(schema["properties"]["javascript"]["enum"], [False])
        self.discovery.close.assert_called_once()
        call(self.broker, "same", "dashdom_navigate", url=self.url)
        self.first.call.assert_called_once_with(
            "dashdom_navigate", {"url": self.url, "javascript": False, "view": "text"})
        self.first.__exit__.assert_called_once()
        args = dict(url="https://example.test:443/path", javascript=False, selector="h1", limit=2)
        call(self.broker, "same", "dashdom_workflow", **args)
        self.second.call.assert_called_once_with("dashdom_workflow", args)
        self.second.__exit__.assert_called_once()
        self.assertFalse(self.broker.tabs)
        self.assertIsNone(self.broker.spare)

    def test_unsupported_arguments_are_rejected_before_worker_start(self):
        for item in (dict(url="http://example.test"), dict(url="https://example.test:8080"),
                     dict(url="https://example.test:65536"), dict(url="https://user@example.test"),
                     dict(url="https:///"), dict(url="https://[invalid"), dict(url=None),
                     dict(url="https://example.test\n"), dict(url="https://example.test\\path"),
                     dict(javascript=True), dict(javascript=None), dict(javascript=0), dict(wait_text="ready"),
                     dict(fields=[]), dict(submit="Send"), dict(selector=" "), dict(limit=True),
                     dict(limit=101), dict(future_action=True)):
            with self.subTest(item=item), self.assertRaises(serve.RpcError):
                call(self.broker, tool="dashdom_workflow", **dict(dict(url=self.url, selector="p"), **item))
        for name in ("dashdom_click", "dashdom_snapshot", "dashdom_close_session"):
            with self.subTest(name=name), self.assertRaises(serve.RpcError):
                call(self.broker, tool=name)
        with self.assertRaises(serve.RpcError):
            call(self.broker, tool="dashdom_navigate", url=self.url, view="refs")
        self.spawn.assert_called_once()

    def test_unconfined_and_incompatible_workers_never_receive_input(self):
        self.first.isolated_reads = False
        self.second.tools[0]["inputSchema"]["properties"].pop("javascript")
        for worker in (self.first, self.second):
            result = call(self.broker, tool="dashdom_navigate", url=self.url)
            self.assertTrue(result["isError"])
            worker.call.assert_not_called()
            worker.__exit__.assert_called_once()

    def test_discard_after_rpc_failure_and_timeout(self):
        self.first.call.side_effect = serve.RpcError(-32602, "rejected")
        with self.assertRaises(serve.RpcError):
            call(self.broker, tool="dashdom_navigate", url=self.url)
        self.first.__exit__.assert_called_once()
        self.second.call.side_effect = TimeoutError("private input")
        result = call(self.broker, tool="dashdom_navigate", url=self.url)
        self.assertTrue(result["isError"])
        self.assertNotIn("private input", str(result))
        self.second.__exit__.assert_called_once()
        self.assertEqual(self.spawn.call_count, 3)

    def test_incompatible_options_never_fall_back(self):
        with patch.object(subprocess, "Popen") as popen:
            for options in (dict(image="trusted"), dict(windows_job=True), dict(allow_private_network=True),
                            dict(public=True)):
                with self.subTest(options=options), patch.object(sys, "platform", "linux"), self.assertRaises(ValueError):
                    serve.Browser("dashdom", isolated_reads=True, **options)
            with patch.object(sys, "platform", "win32"), self.assertRaises(ValueError):
                serve.Browser("dashdom", isolated_reads=True)
            popen.assert_not_called()


class ContainerPolicyTests(unittest.TestCase):
    def setUp(self):
        self.cid = "1" * 64
        self.name = "dashdom-" + "a" * 32
        self.config = dict(User="65532:65532", OpenStdin=True, Tty=False, Healthcheck=dict(Test=["NONE"]),
                           Env=["PATH=/usr/bin", "DASHDOM_WORKER_SLOT=3", "TOKIO_WORKER_THREADS=2",
                                "http_proxy=", "HTTP_PROXY="],
                           Entrypoint=["/usr/local/bin/dashdom"], Cmd=["mcp"])
        self.host = dict(LogConfig=dict(Type="none"), ReadonlyRootfs=True, Privileged=False,
                         AutoRemove=True, NetworkMode="none", IpcMode="none", PidMode="",
                         UTSMode="", UsernsMode="", CgroupnsMode="private", PublishAllPorts=False,
                         PortBindings={}, Binds=None, VolumesFrom=None, Devices=[], DeviceRequests=None,
                         DeviceCgroupRules=None, GroupAdd=None,
                         CapDrop=["ALL"], CapAdd=None, SecurityOpt=["no-new-privileges"],
                         Memory=805306368, MemorySwap=805306368, NanoCpus=1_000_000_000, PidsLimit=64,
                         Ulimits=[dict(Name=k, Hard=n, Soft=n) for k, n in
                                  (("cpu", 120), ("nofile", 256), ("core", 0), ("fsize", 0))])
        self.info = dict(Config=self.config, HostConfig=self.host, Id=self.cid, Platform="linux",
                         Path="/usr/local/bin/dashdom", Args=["mcp"], Name="/" + self.name,
                         NetworkSettings=dict(Networks={"none": {}}), State=dict(Status="created"), Mounts=[])
        self.check = partial(isolated_worker.check_container, name=self.name, slot=3)

    def test_docker_inspect_default_shapes(self):
        for flag in ("no-new-privileges", "no-new-privileges=true", "no-new-privileges:true"):
            # The daemon may report null slices, empty collections or extra default ulimits.
            host = dict(self.host, CapAdd=[], Devices=None, SecurityOpt=[flag], PortBindings=None,
                        Ulimits=[*self.host["Ulimits"], dict(Name="nproc", Soft=128, Hard=128)])
            for networks in (None, {}, {"none": {}}):
                self.check(dict(self.info, HostConfig=host, Mounts=None,
                                NetworkSettings=dict(Networks=networks)), self.cid, False)
        omitted = {k: v for k, v in self.host.items() if k not in ("DeviceCgroupRules", "DeviceRequests")}
        self.check(dict(self.info, HostConfig=omitted), self.cid, False)
        self.check(dict(self.info, HostConfig=dict(self.host, NetworkMode="bridge"),
                        NetworkSettings=dict(Networks={"bridge": {}})), self.cid, True)

    def test_missing_or_weaker_container_restrictions_are_rejected(self):
        check = self.check
        check(self.info, self.cid, False)
        for key, value in (("Privileged", True), ("CapAdd", ["NET_ADMIN"]), ("CapDrop", []),
                           ("SecurityOpt", []), ("ReadonlyRootfs", False), ("IpcMode", "host"),
                           ("SecurityOpt", ["no-new-privileges", "no-new-privileges=false"]),
                           ("SecurityOpt", ["no-new-privileges", "seccomp=unconfined"]),
                           ("UTSMode", "host"), ("UsernsMode", "host"), ("CgroupnsMode", "host"),
                           ("Devices", [{}]), ("DeviceRequests", [{}]), ("DeviceCgroupRules", ["all"]),
                           ("GroupAdd", ["extra"]), ("Binds", ["source:dest"]), ("Mounts", [{}]),
                           ("Tmpfs", {"/work": "rw"}), ("VolumesFrom", ["source"]),
                           ("PublishAllPorts", True), ("PortBindings", {"8080/tcp": []}),
                           ("PidMode", "host"), ("LogConfig", {"Type": "json-file"}),
                           ("NetworkMode", "bridge"), ("MemorySwap", -1), ("Memory", 0),
                           ("PidsLimit", -1), ("NanoCpus", 0), ("Ulimits", []), ("AutoRemove", False)):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                check(dict(self.info, HostConfig=dict(self.host, **{key: value})), self.cid, False)
        for changes in ({"Id": "other"}, {"Mounts": [{}]}, {"HostConfig": {}},
                        {"HostConfig": None}, {"Config": []}, {"NetworkSettings": {}},
                        {"Platform": "windows"}, {"Name": "/other"}, {"Args": []},
                        {"Path": "/other"}, {"NetworkSettings": dict(Networks={"none": {}, "bridge": {}})},
                        {"State": {"Status": "running"}}, {"Config": dict(self.config, Tty=True)},
                        {"Config": dict(self.config, User="root")},
                        {"Config": dict(self.config, Healthcheck=dict(Test=["CMD", "other"]))},
                        {"Config": dict(self.config, Volumes={"/tmp": {}})}):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                check(dict(self.info, **changes), self.cid, False)

    def test_ambiguous_limits_and_injected_environment_are_rejected(self):
        for entry in (dict(Name="cpu", Soft=120, Hard=120), dict(Name="core", Hard=False, Soft=False)):
            host = dict(self.host, Ulimits=[entry, *self.host["Ulimits"]])
            with self.assertRaises(RuntimeError):
                self.check(dict(self.info, HostConfig=host), self.cid, False)
        for env in ([], None, [None], ["DASHDOM_WORKER_SLOT=4", "TOKIO_WORKER_THREADS=2"],
                    [*self.config["Env"], "DASHDOM_WORKER_SLOT=99"],
                    [*self.config["Env"], "ALL_PROXY=http://private.test"],
                    [*self.config["Env"], "https_proxy=https://private.test"]):
            with self.subTest(env=env), self.assertRaises(RuntimeError):
                self.check(dict(self.info, Config=dict(self.config, Env=env)), self.cid, False)

    @contextmanager
    def mock_setup(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(sys, "platform", "win32"))  # No Linux guard subprocess
            stack.enter_context(patch.object(isolated_worker, "SLOTS", iter([3])))
            stack.enter_context(patch.object(isolated_worker.secrets, "token_hex", return_value="a" * 32))
            replies = [self.cid.encode(), json.dumps([self.info]).encode()]
            docker = stack.enter_context(patch.object(isolated_worker, "docker_output", side_effect=replies))
            popen = stack.enter_context(patch.object(subprocess, "Popen"))
            remove = stack.enter_context(patch.object(subprocess, "run"))
            handshake = stack.enter_context(patch.object(DashDOM, "__init__", return_value=None))
            yield popen, handshake, remove
            create, inspect = [entry.args[0] for entry in docker.call_args_list]
            self.assertEqual(create[:2], ["docker", "create"])
            self.assertEqual(inspect, ["docker", "container", "inspect", self.cid])
            self.assertEqual(create[create.index("--name") + 1], self.name)

    def test_start_uses_the_verified_container_id(self):
        with self.mock_setup() as (popen, handshake, remove):
            popen.return_value.returncode = 0
            with serve.Browser(None, image="local:trusted") as worker:
                self.assertEqual(worker.container, self.name)
                self.assertEqual(popen.call_args.args[0],
                                 ["docker", "start", "--attach", "--interactive", self.cid])
                handshake.assert_called_once_with(_child=popen.return_value)
            remove.assert_not_called()

    def test_rejected_container_is_removed_before_start_or_handshake(self):
        self.host["NetworkMode"] = "host"
        with self.mock_setup() as (popen, handshake, remove):
            with self.assertRaisesRegex(RuntimeError, "Docker worker policy"):
                serve.Browser(None, image="local:trusted")
            popen.assert_not_called()
            handshake.assert_not_called()
            self.assertEqual(remove.call_args.args[0], ["docker", "rm", "--force", "--volumes", self.name])

    def test_failed_start_uses_verified_id_for_cleanup(self):
        with self.mock_setup() as (popen, handshake, remove):
            popen.side_effect = OSError("start failed")
            with self.assertRaises(OSError):
                serve.Browser(None, image="local:trusted")
            handshake.assert_not_called()
            self.assertEqual(remove.call_args.args[0], ["docker", "rm", "--force", "--volumes", self.cid])


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        cookie = self.headers.get("Cookie", "empty")
        body = f"<title>{cookie}</title><button>Submit</button>".encode()
        self.send_response(200)
        if self.path == "/set":
            self.send_header("Set-Cookie", "marker=one; Path=/")
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def site():
    with LoopbackServer(Handler) as http:
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{http.server_port}"
        finally:
            http.shutdown()
            thread.join()


class NativeTests(unittest.TestCase):
    def setUp(self):
        if not DASHDOM:
            self.skipTest("supply --dashdom to exercise local workers")

    def test_stdio_tabs_do_not_share_cookies_or_references(self):
        cmd = [sys.executable, "-B", str(Path(serve.__file__)), "--dashdom", DASHDOM,
               "--allow-private-network", "--max-tabs", "2"]
        if LINUX_SANDBOX:
            cmd.append("--linux-sandbox")
        if WINDOWS_JOB:
            cmd.append("--windows-job")
        with site() as url, subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            with DashDOM(_child=child) as client:
                a, b = client.tab("a"), client.tab("b")
                left = a.call("dashdom_navigate", url=url + "/set")
                right = b.call("dashdom_navigate", url=url + "/read")
                self.assertEqual(right["title"], "empty")
                ref = left["elements"][0]["reference"]
                self.assertNotEqual(ref, right["elements"][0]["reference"])
                self.assertNotEqual(left["revision"], right["revision"])
                with self.assertRaises(DashDOMError):
                    b.call("dashdom_click", element_ref=ref)
                with self.assertRaisesRegex(DashDOMError, "limit"):
                    client.tab("third").read(url + "/read")
                a.call("dashdom_close_page")
                self.assertEqual(a.read(url + "/read")["title"], "marker=one")
                a.close()
                fresh = a.call("dashdom_navigate", url=url + "/read")
                self.assertEqual(fresh["title"], "empty")
                self.assertNotEqual(fresh["elements"][0]["reference"], ref)
                with self.assertRaises(DashDOMError):
                    a.call("dashdom_click", element_ref=ref)
                self.assertEqual(b.call("dashdom_snapshot")["revision"], right["revision"])
            self.assertEqual(child.returncode, 0)

    def test_dead_worker_is_discarded_without_disturbing_its_peer(self):
        broker = initialize(lambda: serve.Browser(
            DASHDOM, allow_private_network=True, linux_sandbox=LINUX_SANDBOX, windows_job=WINDOWS_JOB))
        self.addCleanup(broker.close)
        with site() as url:
            def load(tab):
                return call(broker, tab, "dashdom_navigate", url=url + "/read")["structuredContent"]

            first, peer = load("one"), load("two")
            worker = broker.tabs["one"]
            self.assertNotEqual(worker._proc.pid, broker.tabs["two"]._proc.pid)
            worker._proc.kill()
            worker._proc.wait(timeout=5)
            self.assertTrue(call(broker, "one")["isError"])
            self.assertNotIn("one", broker.tabs)
            self.assertFalse(Path(worker.folder.name).exists())
            self.assertEqual(call(broker, "two")["structuredContent"]["revision"], peer["revision"])
            self.assertNotEqual(load("one")["elements"][0]["reference"], first["elements"][0]["reference"])

    def test_worker_timeout_stops_only_the_affected_tab(self):
        broker = initialize(lambda: serve.Browser(
            DASHDOM, allow_private_network=True, linux_sandbox=LINUX_SANDBOX, windows_job=WINDOWS_JOB))
        self.addCleanup(broker.close)
        with site() as url:
            call(broker, "one", "dashdom_navigate", url=url + "/read")
            peer = call(broker, "two", "dashdom_navigate", url=url + "/read")["structuredContent"]
            worker = broker.tabs["one"]
            with patch.object(serve, "DEADLINE", 0.2):
                result = call(broker, "one", "dashdom_wait", selector="#never", timeout_ms=10000)
            self.assertTrue(result["isError"])
            self.assertNotIn("one", broker.tabs)
            self.assertIsNotNone(worker._proc.poll())
            self.assertEqual(call(broker, "two")["structuredContent"]["revision"], peer["revision"])


class WindowsTests(unittest.TestCase):
    def setUp(self):
        if not WINDOWS_JOB:
            self.skipTest("supply --windows-job for mandatory Windows containment checks")

    def test_job_membership_limits_and_kill_on_last_handle_close(self):
        with isolated_worker.Worker(DASHDOM, windows_job=True) as worker:
            job = worker._job
            self.assertTrue(job.contains(worker._proc))
            limits = job.limits()
            basic = limits.BasicLimitInformation
            # Assert the actual kernel limits, independently of setup constants.
            self.assertEqual(basic.LimitFlags & 0x210A, 0x210A)
            self.assertEqual(basic.ActiveProcessLimit, 1)
            self.assertEqual(basic.PerProcessUserTimeLimit, 120 * 10_000_000)
            self.assertEqual(limits.ProcessMemoryLimit, 768 * 1024 * 1024)
            self.assertIsNone(worker._proc.poll())
            job.close()
            worker._proc.wait(timeout=5)
            self.assertIsNone(job.handle)

    def test_job_assignment_failure_prevents_handshake_and_reaps_process(self):
        from windows_job import WindowsJob
        children = []

        def fail(job, child):
            children.append((job, child))
            raise PermissionError("assignment denied")

        with patch.object(WindowsJob, "attach", fail), patch.object(DashDOM, "__init__") as handshake:
            with self.assertRaisesRegex(PermissionError, "assignment denied"):
                isolated_worker.Worker(DASHDOM, windows_job=True)
            handshake.assert_not_called()
        (job, child), = children
        self.assertIsNone(job.handle)
        self.assertIsNotNone(child.poll())
        self.assertTrue(child.stdin.closed and child.stdout.closed)

    def test_unverified_job_quotas_prevent_handshake(self):
        from windows_job import ExtendedLimits, WindowsJob
        with patch.object(WindowsJob, "limits", return_value=ExtendedLimits()), patch.object(
                DashDOM, "__init__") as handshake:
            with self.assertRaisesRegex(RuntimeError, "Windows job limits"):
                isolated_worker.Worker(DASHDOM, windows_job=True)
            handshake.assert_not_called()

    def test_lost_cpu_accounting_discards_tab_without_replay(self):
        import windows_job
        broker = initialize(lambda: serve.Browser(DASHDOM, windows_job=True))
        self.addCleanup(broker.close)
        child = broker.spare._proc
        with patch.object(windows_job, "user_ticks", side_effect=OSError("No CPU readings")):
            child.wait(timeout=5)
        self.assertTrue(call(broker)["isError"])
        self.assertFalse(broker.tabs)
        self.assertIsNone(broker.spare)

    def test_kernel_blocks_second_process(self):
        from windows_job import WindowsJob
        probe = """
import subprocess, sys
if sys.stdin.buffer.read(1) != b'x':
    sys.exit(2)
try:
    subprocess.run([sys.executable, '-I', '-B', '-S', '-c', 'pass'],
                   creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
except OSError as error:
    if error.winerror == 1816:  # ERROR_NOT_ENOUGH_QUOTA
        sys.exit(0)
    raise
sys.exit(1)
"""
        job = WindowsJob()
        self.addCleanup(job.close)
        with subprocess.Popen([sys.executable, "-I", "-B", "-S", "-c", probe],
                              stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            job.attach(proc)
            proc.communicate(b"x", timeout=10)
            self.assertEqual(proc.returncode, 0)


class LinuxTests(unittest.TestCase):
    def setUp(self):
        if not LINUX_SANDBOX:
            self.skipTest("supply --linux-sandbox for mandatory kernel checks")

    def test_kernel_denies_unlisted_reads_writes_and_new_processes(self):
        with TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "readable"
            fixture.write_bytes(b"fixture")
            subprocess.run([sys.executable, "-I", "-B", "-S",
                            str(Path(__file__).with_name("sandbox_probe.py")),
                            str(Path(DASHDOM).resolve()), str(fixture)], check=True, timeout=15)
            self.assertEqual(fixture.read_bytes(), b"fixture")
            self.assertFalse((Path(tmp) / "output").exists())

    def test_worker_exec_inherits_limits_and_filters(self):
        import os
        import resource
        with site() as url, serve.Browser(DASHDOM, linux_sandbox=True, allow_private_network=True) as worker:
            pid = worker._proc.pid
            status = Path(f"/proc/{pid}/status").read_text()
            for name, expected in (("NoNewPrivs", 1), ("Seccomp", 2)):
                self.assertRegex(status, rf"(?m)^{name}:\s+{expected}$")
            for kind, maximum in ((resource.RLIMIT_AS, 1024**3), (resource.RLIMIT_NOFILE, 256),
                                  (resource.RLIMIT_CPU, 120), (resource.RLIMIT_CORE, 0)):
                self.assertIn(resource.prlimit(pid, kind)[1], range(maximum + 1))
            self.assertLessEqual(len(os.sched_getaffinity(pid)), 2)
            page = worker.tab().read(url.replace("127.0.0.1", "localhost") + "/read")
            self.assertEqual(page["title"], "empty")

    def test_missing_kernel_support_is_fatal(self):
        from linux_sandbox import filesystem
        libc = Mock()
        libc.syscall.return_value = 3
        with self.assertRaisesRegex(RuntimeError, "Landlock"):
            filesystem(libc, DASHDOM)
        libc.syscall.return_value = -1
        with self.assertRaises(OSError):
            filesystem(libc, DASHDOM)

    def test_fresh_sandbox_per_read_with_private_addresses_blocked(self):
        workers = []

        def spawn():
            worker = serve.Browser(DASHDOM, isolated_reads=True)
            workers.append(worker)
            return worker

        broker = serve.Broker(spawn, 1, isolated_reads=True)
        self.addCleanup(broker.close)
        broker.dispatch("initialize", {})
        for name, extra in [("dashdom_navigate", {}), ("dashdom_workflow", {"selector": "h1"})]:
            result = call(broker, "same", name, url="https://127.0.0.1/", **extra)
            self.assertTrue(result["isError"])
            self.assertEqual(result["structuredContent"]["diagnostic"]["code"], "policy")
        self.assertEqual(len(workers), 3)
        self.assertFalse(broker.tabs)
        for worker in workers:
            self.assertIn("--https-only", worker._proc.args)
            self.assertIsNotNone(worker._proc.poll())
            self.assertFalse(Path(worker.folder.name).exists())


class DockerTests(unittest.TestCase):
    def test_local_image_workers(self):
        if not IMAGE:
            self.skipTest("supply --image to exercise a trusted local Docker image")
        broker = initialize(lambda: serve.Browser(None, image=IMAGE))
        self.addCleanup(broker.close)
        names = set()
        for tab in ("a", "b"):
            result = call(broker, tab)
            self.assertEqual(result["structuredContent"]["diagnostic"]["code"], "no_page")
            name = broker.tabs[tab].container
            names.add(name)
            data = json.loads(subprocess.check_output(["docker", "inspect", name], timeout=10))[0]
            self.assertEqual(data["Id"], broker.tabs[tab]._container_id)
            self.assertEqual(data["State"]["Status"], "running")
            self.assertEqual(data["Config"]["User"], "65532:65532")
            host = data["HostConfig"]
            self.assertTrue(host["ReadonlyRootfs"])
            self.assertEqual(host["NetworkMode"], "none")
            self.assertEqual(host["CgroupnsMode"], "private")
            self.assertEqual(host["CapDrop"], ["ALL"])
            self.assertEqual(host["PidsLimit"], 64)
            self.assertEqual(host["NanoCpus"], 1_000_000_000)
            self.assertEqual(host["Memory"], 768 * 1024 * 1024)
            self.assertEqual(host["LogConfig"]["Type"], "none")
            self.assertEqual(data["Config"]["Healthcheck"]["Test"], ["NONE"])
            cpu, = [limit for limit in host["Ulimits"] if limit["Name"] == "cpu"]
            self.assertEqual((cpu["Hard"], cpu["Soft"]), (120, 120))
            self.assertFalse(data["Mounts"])
        self.assertEqual(len(names), 2)
        broker.close()
        for name in names:
            # Auto-removal may finish just after the attached CLI exits.
            deadline = time.monotonic() + 5
            while subprocess.check_output(
                    ["docker", "ps", "-aq", "--filter", f"name=^/{name}$"], timeout=10):
                if time.monotonic() >= deadline:
                    self.fail(f"Container {name} was not removed")
                time.sleep(0.1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom")
    parser.add_argument("--image")
    parser.add_argument("--linux-sandbox", action="store_true")
    parser.add_argument("--windows-job", action="store_true")
    options, rest = parser.parse_known_args()
    DASHDOM, IMAGE = options.dashdom, options.image
    LINUX_SANDBOX = options.linux_sandbox
    WINDOWS_JOB = options.windows_job
    if LINUX_SANDBOX and (sys.platform != "linux" or not DASHDOM):
        parser.error("--linux-sandbox requires --dashdom and a Linux host")
    if WINDOWS_JOB and (sys.platform != "win32" or not DASHDOM):
        parser.error("--windows-job requires --dashdom and a Windows host")
    unittest.main(argv=[sys.argv[0], *rest], verbosity=2)
