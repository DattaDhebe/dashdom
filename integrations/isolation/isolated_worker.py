"""One browser process per tab, optionally inside a restricted local container."""
from itertools import count
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from threading import Lock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clients"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dashdom import DashDOM
from origins import origin_arguments
from worker_budget import resolve_budget

SLOTS = count(1)
MAX_REPLY = 8 * 1024 * 1024
DOCKER_MEMORY = 768 * 1024 * 1024
DOCKER_LIMITS = {"nofile": 256, "core": 0, "fsize": 0, "cpu": 120}
DOCKER_PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "ALL_PROXY", "NO_PROXY")


def container_args(image, name, slot, public):
    # Docker must use an existing local image, explicitly selected by the operator.
    if not re.fullmatch(r"[a-z0-9][a-z0-9._/@:-]{0,254}", image):
        raise ValueError("Expected a local image reference")
    return ["docker", "create", "--pull=never", "--rm", "--interactive",
            "--name", name, "--read-only", "--user", "65532:65532",
            "--network", "bridge" if public else "none", "--ipc=none", "--cgroupns=private",
            "--log-driver=none", "--no-healthcheck",
            "--security-opt", "no-new-privileges", "--cap-drop=ALL",
            "--memory=768m", "--memory-swap=768m", "--cpus=1", "--pids-limit=64",
            *(arg for key, n in DOCKER_LIMITS.items() for arg in ("--ulimit", f"{key}={n}:{n}")),
            # Docker CLI proxy defaults can contain host credentials. Override
            # both cases explicitly even for the isolated network.
            *(arg for key in DOCKER_PROXIES for case in (key, key.lower()) for arg in ("--env", case + "=")),
            "--env", "TOKIO_WORKER_THREADS=2", "--env", f"DASHDOM_WORKER_SLOT={slot}",
            "--entrypoint", "/usr/local/bin/dashdom", image, "mcp"]


def check_environment(entries, slot):
    if not isinstance(entries, list):
        return False
    expected = {"DASHDOM_WORKER_SLOT": str(slot), "TOKIO_WORKER_THREADS": "2"}
    seen = set()
    for item in entries:
        if not isinstance(item, str):
            return False
        key, sep, value = item.partition("=")
        if not sep or not key or key in seen:
            return False
        if key.upper() in DOCKER_PROXIES and value:
            return False
        if key in expected and value != expected[key]:
            return False
        seen.add(key)
    return expected.keys() <= seen


def check_limits(entries):
    # Docker merges daemon defaults on inspection. Additional unrelated
    # limits are normal, duplicate definitions of one limit are ambiguous.
    if not isinstance(entries, list):
        return False
    limits = {}
    for item in entries:
        name, soft, hard = item["Name"], item["Soft"], item["Hard"]
        if not isinstance(name, str) or name in limits or type(soft) is not int or type(hard) is not int:
            return False
        limits[name] = (soft, hard)
    return all(limits.get(key) == (n, n) for key, n in DOCKER_LIMITS.items())


def check_container(data, container_id, public, *, name, slot):
    """Verify the daemon's saved policy before starting the selected executable."""
    try:
        config, host = data["Config"], data["HostConfig"]
        network = "bridge" if public else "none"
        endpoints = data["NetworkSettings"]["Networks"]
        valid = (
            data["Id"] == container_id and data["State"]["Status"] == "created"
            and data["Name"] == "/" + name and data["Platform"] == "linux"
            and data["Path"] == "/usr/local/bin/dashdom" and data["Args"] == ["mcp"]
            and data["Mounts"] in (None, []) and config.get("Volumes") in (None, {})
            and host.get("Tmpfs") in (None, {}) and host.get("Mounts") in (None, [])
            and all(host.get(key) in (None, []) for key in (
                "Binds", "VolumesFrom", "Devices", "DeviceRequests", "DeviceCgroupRules", "GroupAdd", "CapAdd"))
            and config["User"] == "65532:65532" and config["OpenStdin"] is True
            and config["Tty"] is False and check_environment(config["Env"], slot)
            and config["Entrypoint"] == ["/usr/local/bin/dashdom"] and config["Cmd"] == ["mcp"]
            and config["Healthcheck"]["Test"] == ["NONE"]
            and host["LogConfig"]["Type"] == "none"
            and host["AutoRemove"] is True and host["ReadonlyRootfs"] is True
            and host["Privileged"] is False and host["IpcMode"] == "none"
            and host["NetworkMode"] == network
            and (endpoints is None or (isinstance(endpoints, dict) and endpoints.keys() <= {network}))
            and host["PublishAllPorts"] is False and host["PortBindings"] in (None, {})
            and host["CgroupnsMode"] == "private"
            and all(host[key] in ("", "private") for key in ("PidMode", "UTSMode", "UsernsMode"))
            and host["CapDrop"] == ["ALL"]
            and host["SecurityOpt"] in (["no-new-privileges"], ["no-new-privileges=true"],
                                        ["no-new-privileges:true"])
            and host["Memory"] == host["MemorySwap"] == DOCKER_MEMORY
            and host["PidsLimit"] == 64 and host["NanoCpus"] == 1_000_000_000
            and check_limits(host["Ulimits"])
        )
    except (AttributeError, KeyError, TypeError):
        valid = False
    if not valid:
        raise RuntimeError("Docker worker policy could not be verified")


def docker_output(cmd, cwd):
    return subprocess.check_output(cmd, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                   cwd=cwd, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Worker(DashDOM):
    def __init__(self, binary, *, allow_private_network=False, image=None, public=False,
                 linux_sandbox=False, windows_job=False, isolated_reads=False,
                 cpu_seconds=None, memory_mib=None, allowed_origins=None, macos_limits=False):
        restricted = origin_arguments(allowed_origins)
        if image is not None and restricted:
            raise ValueError("Origin restrictions require a native worker")
        if isolated_reads:
            if allow_private_network or image is not None or windows_job or public:
                raise ValueError("Isolated reads require a native Linux worker with public address checks")
            linux_sandbox = True
        if image == "" or (public and not image):
            raise ValueError("Expected a local Docker image")
        if linux_sandbox and (image or sys.platform != "linux"):
            raise ValueError("The Linux sandbox requires a native Linux worker")
        if windows_job and (image or sys.platform != "win32"):
            raise ValueError("Windows jobs require a native Windows worker")
        if macos_limits and (image or sys.platform != "darwin"):
            raise ValueError("macOS resource limits require a native macOS worker")
        budget = resolve_budget(linux_sandbox=linux_sandbox, windows_job=windows_job, macos_limits=macos_limits,
                                cpu_seconds=cpu_seconds, memory_mib=memory_mib)
        slot = next(SLOTS)
        if slot > 65535:
            raise RuntimeError("Worker limit reached. Restart the broker.")
        if image and allow_private_network:
            raise ValueError("Container workers require the default browser network policy")
        self.container = None
        self._container_id = None
        self._guard = None
        self._job = None
        self._macos_limits = None
        self._closing = Lock()
        self._closed = False
        self._cleanup_failed = False
        self.folder = tempfile.TemporaryDirectory(prefix="dashdom-worker-")
        self._proc = None
        try:
            if image:
                name = "dashdom-" + secrets.token_hex(16)
                create = container_args(image, name, slot, public)
                if sys.platform == "linux":
                    # A separate pipe has one writer in this broker. On an
                    # abrupt broker exit, EOF triggers cleanup even if the
                    # Docker client or browser is still waiting for a reply.
                    self._guard = subprocess.Popen(
                        [sys.executable, "-I", "-B", "-S",
                         str(Path(__file__).with_name("container_guard.py")), name],
                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        start_new_session=True, close_fds=True, cwd=self.folder.name)
                # Keep client input out of both setup commands. Only start the
                # exact container ID that was inspected, even if a tag changes.
                try:
                    raw_id = docker_output(create, self.folder.name)
                except subprocess.TimeoutExpired:
                    # A timed-out CLI may still have created the named worker.
                    self.container = name
                    raise
                self.container = name
                cid = raw_id.strip().decode("ascii")
                if not re.fullmatch(r"[0-9a-f]{64}", cid):
                    raise RuntimeError("Invalid Docker container ID")
                info, = json.loads(docker_output(["docker", "container", "inspect", cid], self.folder.name))
                check_container(info, cid, public, name=name, slot=slot)
                self._container_id = cid
                cmd = ["docker", "start", "--attach", "--interactive", cid]
                env = None  # Docker client only. No host environment is forwarded to the image.
            else:
                trusted = shutil.which(os.fspath(binary))
                if not trusted:
                    raise FileNotFoundError("Missing DashDOM binary")
                cmd = [str(Path(trusted).resolve(strict=True))]
                if windows_job:
                    from windows_job import WindowsJob
                    if Path(cmd[0]).suffix.lower() != ".exe":
                        raise ValueError("Windows jobs require a trusted .exe worker")
                    self._job = WindowsJob(cpu_seconds=budget.cpu_seconds, memory_mib=budget.memory_mib)
                if allow_private_network:
                    cmd.append("--allow-private-network")
                if isolated_reads:
                    # This also tells the launcher to require its TCP port rule.
                    # An older binary will reject the flag before the handshake.
                    cmd.append("--https-only")
                cmd.extend(restricted)
                cmd.append("mcp")
                env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
                env.update(TOKIO_WORKER_THREADS="2", DASHDOM_WORKER_SLOT=str(slot),
                           HOME=self.folder.name, TEMP=self.folder.name, TMP=self.folder.name,
                           TMPDIR=self.folder.name)
                if linux_sandbox:
                    env["MALLOC_ARENA_MAX"] = "2"
                    # Use launcher options only for overrides. An older launcher
                    # rejects them instead of silently starting with wider limits.
                    options = []
                    if cpu_seconds is not None or memory_mib is not None:
                        options = ["--cpu-seconds", str(budget.cpu_seconds), "--memory-mib", str(budget.memory_mib)]
                    cmd = [sys.executable, "-I", "-B", "-S",
                           str(Path(__file__).with_name("linux_sandbox.py")), *options, str(os.getpid()), *cmd]
            process = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           shell=False, env=env, close_fds=True, cwd=self.folder.name,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if macos_limits:
                from macos_limits import start
                self._proc, self._macos_limits = start(cmd, budget.cpu_seconds, **process)
            else:
                self._proc = subprocess.Popen(cmd, **process)
            if self._job:
                # No MCP request, URL, page data or other client input can
                # reach the trusted executable until membership is verified.
                self._job.attach(self._proc)
            super().__init__(_child=self._proc)
            self.isolated_reads = isolated_reads
        except BaseException as error:
            self._close_after_error(error)
            raise

    def _listen(self):
        # Apply the same reply bounds to MCP and CDP, including discovery.
        # The synchronous client has at most one outstanding worker call.
        try:
            while True:
                line = self._proc.stdout.readline(MAX_REPLY + 1)
                if not line:
                    return
                if len(line) > MAX_REPLY or not line.endswith(b"\n") or self._messages.qsize() >= 2:
                    self._proc.kill()
                    return
                self._messages.put(line)
        finally:
            self._messages.put(None)

    def close(self):
        with self._closing:
            if self._closed:
                if self._cleanup_failed:
                    raise RuntimeError("DashDOM worker cleanup failed")
                return
            self._closed = True
            # An SDK write failure may close this worker before pool retirement.
            # Remember unsuccessful cleanup without storing the original error.
            self._cleanup_failed = True
            try:
                if self._proc is not None:
                    if hasattr(self, "_thread"):
                        super().close()
                    else:
                        with self._proc:
                            self._proc.kill()
            finally:
                try:
                    if self._job:
                        self._job.close()
                    if self.container and (self._proc is None or self._proc.returncode):
                        # Normal cleanup uses the verified ID. Setup failures
                        # may only have a generated container name available.
                        subprocess.run(["docker", "rm", "--force", "--volumes",
                                        self._container_id or self.container],
                                       stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
                finally:
                    try:
                        if self._guard:
                            self._guard.communicate(input=b"x", timeout=12)
                    finally:
                        self.folder.cleanup()
            self._cleanup_failed = False
