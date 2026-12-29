"""Expose DashDOM MCP over stdio with an independent worker for each named tab."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from queue import Empty
import re
import sys
from threading import Timer
from time import monotonic
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from isolated_worker import Worker
from origins import origin_arguments, site_workers
from permissions import ToolPolicy
from worker_budget import add_budget_arguments, resolve_budget

MAX_REQUEST = 256 * 1024
DEADLINE = 70


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


READ_VIEWS = ("text", "markdown", "overview", "summary")
READ_COMMON = {
    "url": dict(type="string", pattern="^https://", maxLength=16384,
                description="An authorized public HTTPS URL on the default port."),
    "language": dict(type="string", description="Language tag for Accept-Language."),
    "javascript": dict(type="boolean", enum=[False], default=False),
    "session_id": dict(type="string", pattern="^[a-zA-Z0-9_.-]{1,128}$",
                       description="Optional client label. No session state is retained."),
}
READ_TOOLS = {
    "dashdom_navigate": dict(required=["url"], properties={
        **READ_COMMON, "view": dict(type="string", enum=list(READ_VIEWS), default="text")}),
    "dashdom_workflow": dict(required=["url", "selector"], properties={
        **READ_COMMON, "selector": dict(type="string", description="CSS selector for text extraction."),
        "limit": dict(type="integer", minimum=1, maximum=100, default=20)}),
}


def read_catalog(worker):
    # Only expose static input schemas matching the broker's allowlist. Never
    # inherit an action, wait or new option from an updated engine by default.
    if worker.isolated_reads is not True:
        raise RuntimeError("Isolated reader unavailable")
    tools = {tool["name"]: tool["inputSchema"] for tool in worker.tools}
    catalog = []
    for name, schema in READ_TOOLS.items():
        if not schema["properties"].keys() <= tools[name]["properties"].keys():
            raise RuntimeError("Incompatible reader binary")
        subject = "Read a page" if name == "dashdom_navigate" else "Extract text by CSS selector"
        catalog.append(dict(name=name, description=subject + " in a fresh worker with JavaScript disabled.",
                            inputSchema=dict(type="object", additionalProperties=False, **schema)))
    return catalog


DISPOSABLE_TOOLS = {
    "dashdom_navigate": ({"url", "javascript", "view"},
                         "Load an HTTP(S) page. JavaScript runs by default. Returned references expire immediately."),
    "dashdom_workflow": ({"url", "javascript", "selector", "fields", "submit"},
                         "Load, optionally fill, submit and wait, then extract CSS matches. "
                         "Actions may take effect even on error. Do not automatically retry."),
}


def disposable_catalog(worker):
    # Keep the worker's full schemas, including action and script settings.
    # A tab label has no meaning once this request's process exits.
    if worker.isolated_reads is not False:
        raise RuntimeError("Expected a disposable navigation worker")
    catalog = {}
    for tool in worker.tools:
        name = tool["name"]
        if name not in DISPOSABLE_TOOLS:
            continue
        required, description = DISPOSABLE_TOOLS[name]
        schema = tool["inputSchema"]
        properties = schema["properties"]
        if name in catalog or not required <= properties.keys():
            raise RuntimeError("Incompatible disposable worker")
        properties = dict(properties, session_id=dict(READ_COMMON["session_id"]))
        catalog[name] = dict(tool, description=description + " Each call uses a fresh worker.",
                             inputSchema=dict(schema, properties=properties))
    if catalog.keys() != DISPOSABLE_TOOLS.keys():
        raise RuntimeError("Incomplete disposable worker catalog")
    return list(catalog.values())


def read_args(name, args):
    schema = READ_TOOLS[name]
    url = args.get("url")
    try:
        if (args.keys() - schema["properties"].keys() or not set(schema["required"]) <= args.keys()
                or args.get("javascript", False) is not False
                or not isinstance(url, str) or not url.startswith("https://") or len(url) > 16384
                or re.search(r"[\x00-\x20\\]", url)
                or not isinstance(args.get("language", "en"), str)
                or args.get("view", "text") not in READ_VIEWS):
            raise ValueError
        parsed = urlsplit(url)
        if (not parsed.hostname or parsed.username is not None or parsed.netloc.endswith(":")
                or parsed.port not in (None, 443)):
            raise ValueError
        if name == "dashdom_workflow":
            limit = args.get("limit", 20)
            if (not isinstance(args["selector"], str) or not args["selector"].strip()
                    or type(limit) is not int or not 1 <= limit <= 100):
                raise ValueError
    except ValueError:
        raise RpcError(-32602, "Expected a static HTTPS read on port 443 with supported arguments") from None
    result = dict(args, javascript=False)
    result.pop("session_id", None)
    if name == "dashdom_navigate":
        result.setdefault("view", "text")
    return result


def tool_result(data, error=False):
    return dict(content=[dict(type="text", text=json.dumps(data))],
                structuredContent=data, isError=error)


class Browser(Worker):
    def call(self, name, arguments):
        # Cover a blocked write as well as waiting for a response. A lost
        # reply can follow a completed action, so never replay the request.
        if self._proc.poll() is not None:
            raise ConnectionError
        timer = Timer(DEADLINE, self._proc.kill)
        timer.daemon = True
        timer.start()
        try:
            deadline = monotonic() + DEADLINE
            self._ids += 1
            self._send(id=self._ids, method="tools/call", params=dict(name=name, arguments=arguments))
            while True:
                raw = self._messages.get(timeout=max(0, deadline - monotonic()))
                if raw is None:
                    raise ConnectionError
                reply = json.loads(raw)
                if "id" not in reply and reply.get("method", "").startswith("notifications/"):
                    continue
                if reply.get("jsonrpc") != "2.0" or reply.get("id") != self._ids:
                    raise ConnectionError
                if "error" in reply:
                    raise RpcError(-32602, "DashDOM rejected the tool arguments")
                return reply["result"]
        except Empty:
            raise TimeoutError from None
        finally:
            timer.cancel()
            timer.join()


class Broker:
    def __init__(self, factory, capacity, *, isolated_reads=False, disposable=False, policy=None, sites=None):
        if isolated_reads and disposable:
            raise ValueError("Choose one worker mode")
        self.sites = site_workers(sites)
        if self.sites and (isolated_reads or disposable):
            raise ValueError("Site assignments require persistent tabs")
        self.factory = factory
        self.capacity = capacity
        self.tabs = {}
        self.spare = None
        self.tools = None
        self.isolated_reads = isolated_reads
        self.disposable = disposable
        self.policy = policy if policy is not None else ToolPolicy()

    def close(self):
        with ExitStack() as cleanup:
            for worker in self.tabs.values():
                cleanup.callback(worker.close)
            self.tabs.clear()
            if self.spare is not None:
                cleanup.callback(self.spare.close)
                self.spare = None

    def dispatch(self, method, params):
        if method == "ping":
            return {}
        if method == "initialize":
            if self.tools is not None:
                raise RpcError(-32600, "Already initialized")
            try:
                with ExitStack() as cleanup:
                    # Discover the catalog under a real site restriction. Never
                    # hand a worker configured for one site to another session.
                    worker = self.factory(next(iter(self.sites.values()))) if self.sites else self.factory()
                    cleanup.callback(worker.close)
                    if self.isolated_reads:
                        tools = read_catalog(worker)
                    elif self.disposable:
                        tools = disposable_catalog(worker)
                    else:
                        tools = worker.tools
                    info = dict(worker.server_info)
                    # An operator can narrow this worker mode's catalog. A
                    # mode-specific restriction cannot be lifted by a caller.
                    tools = self.policy.bind(tools)
                    if not self.isolated_reads and not self.disposable and not self.sites:
                        self.spare = worker
                        cleanup.pop_all()
            except Exception:
                raise RpcError(-32603, "Cannot start the configured DashDOM worker") from None
            self.tools = tools
            if params.get("protocolVersion") in ("2025-06-18", "2025-11-25"):
                info["protocolVersion"] = params["protocolVersion"]
            return info
        if self.tools is None:
            raise RpcError(-32600, "Initialize the connection first")
        if method == "tools/list":
            return {"tools": self.tools}
        if method != "tools/call":
            raise RpcError(-32601, "Method not found")
        name = params.get("name")
        if not self.policy.allows(name):
            raise RpcError(-32602, "Expected a listed tool and an arguments object")
        args = params.get("arguments", {})
        if not isinstance(args, dict):
            raise RpcError(-32602, "Expected a listed tool and an arguments object")
        tab = args.get("session_id", "default")
        if not isinstance(tab, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", tab):
            raise RpcError(-32602, "Invalid session_id")
        if self.sites and tab not in self.sites:
            raise RpcError(-32602, "Expected a configured session_id")
        if self.isolated_reads or self.disposable:
            if self.isolated_reads:
                args = read_args(name, args)
            else:
                args = dict(args)
                args.pop("session_id", None)
            try:
                # Discard all state even when the caller repeats a tab name
                # or the worker rejects a request. No operation is retried.
                with self.factory() as worker:
                    if self.isolated_reads:
                        read_catalog(worker)
                    else:
                        current = disposable_catalog(worker)
                        if any(tool not in current for tool in self.tools):
                            raise RuntimeError("Disposable worker catalog changed")
                    return worker.call(name, args)
            except RpcError:
                raise
            except Exception:
                if self.disposable:
                    return tool_result(dict(error="Disposable worker unavailable. Action outcome unknown. "
                                                  "Do not automatically retry."), True)
                return tool_result(dict(error="Isolated read failed. Worker unavailable."), True)
        if name == "dashdom_close_session":
            worker = self.tabs.pop(tab, None)
            if worker is not None:
                worker.close()
            return tool_result(dict(closed=True, session_id=tab))
        if tab not in self.tabs and len(self.tabs) >= self.capacity:
            return tool_result(dict(error="Tab limit reached. Close a session first."), True)
        try:
            if tab not in self.tabs:
                self.tabs[tab] = self.factory(self.sites[tab]) if self.sites else self.spare or self.factory()
                self.spare = None
            return self.tabs[tab].call(name, args)
        except RpcError:
            raise
        except Exception:
            worker = self.tabs.pop(tab, None)
            if worker is not None:
                worker.close()
            return tool_result(dict(error="Worker unavailable. Tab discarded. Action outcome unknown."), True)


def answer(broker, raw):
    try:
        if len(raw) > MAX_REQUEST:
            raise ValueError
        request = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return dict(jsonrpc="2.0", id=None, error=dict(code=-32700, message="Invalid or oversized JSON"))
    response = dict(jsonrpc="2.0", id=None)
    try:
        if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
                or not isinstance(request.get("method"), str)):
            raise RpcError(-32600, "Invalid request")
        if "id" not in request:
            return None  # Notifications must never execute a tool.
        if type(request["id"]) not in (int, str):
            raise RpcError(-32600, "Invalid request ID")
        response["id"] = request["id"]
        params = request.get("params", {})
        if not isinstance(params, dict):
            raise RpcError(-32602, "Invalid params")
        response["result"] = broker.dispatch(request["method"], params)
    except RpcError as error:
        response["error"] = dict(code=error.code, message=str(error))
    except Exception:
        response["error"] = dict(code=-32603, message="Broker error")
    return response


def serve(broker, source, sink):
    try:
        while line := source.readline(MAX_REQUEST + 1):
            if len(line) > MAX_REQUEST:
                # Drain the rest of this one frame without parsing its tail.
                tail = line
                while tail and not tail.endswith(b"\n"):
                    tail = source.readline(MAX_REQUEST + 1)
            response = answer(broker, line)
            if response is not None:
                sink.write((json.dumps(response, allow_nan=False) + "\n").encode())
                sink.flush()
    finally:
        broker.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--dashdom", default="dashdom", help="Trusted native executable")
    source.add_argument("--image", help="Trusted local Docker image, offline by default")
    parser.add_argument("--public-network", action="store_true", help="Enable Docker bridge networking")
    parser.add_argument("--allow-private-network", action="store_true", help="Native local testing only")
    parser.add_argument("--linux-sandbox", action="store_true", help="Require native Linux confinement")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--isolated-reads", action="store_true",
                      help="Fresh Linux sandbox for each static HTTPS read. No actions or scripts.")
    mode.add_argument("--disposable", action="store_true",
                      help="Fresh worker per navigation or workflow. Allows scripts and workflow actions.")
    parser.add_argument("--windows-job", action="store_true", help="Require a Windows Job Object per worker")
    parser.add_argument("--macos-limits", action="store_true", help="Require macOS CPU and file limits per worker")
    parser.add_argument("--max-tabs", type=int, default=4)
    origins = parser.add_mutually_exclusive_group()
    origins.add_argument("--allow-origin", action="append", metavar="ORIGIN",
                         help="Allow native workers to contact only these HTTP(S) origins. Repeat to add origins.")
    origins.add_argument("--site", action="append", metavar="SESSION=ORIGIN",
                         help="Restrict each named tab to its own configured origin. Repeat for more tabs.")
    add_budget_arguments(parser)
    parser.add_argument("--allow-tools", metavar="NAMES", action="append",
                        help="Only list and permit the comma-separated MCP tool names")
    parser.add_argument("--audit-tools", action="store_true",
                        help="Write up to 1024 tool permission decisions to stderr")
    args = parser.parse_args()
    if args.allow_tools and len(args.allow_tools) != 1:
        parser.error("Specify --allow-tools once")
    try:
        origin_arguments(args.allow_origin)
        site_workers(args.site)
        policy = ToolPolicy(args.allow_tools[0] if args.allow_tools else None, audit=args.audit_tools)
        resolve_budget(windows_job=args.windows_job, linux_sandbox=args.linux_sandbox,
                       macos_limits=args.macos_limits,
                       isolated_reads=args.isolated_reads, cpu_seconds=args.cpu_seconds,
                       memory_mib=args.memory_mib)
    except ValueError as error:
        parser.error(str(error))
    if not 1 <= args.max_tabs <= 32:
        parser.error("--max-tabs must be between 1 and 32")
    if args.image == "" or (args.public_network and not args.image):
        parser.error("--public-network requires a local --image")
    if args.allow_private_network and args.image:
        parser.error("--allow-private-network is only available for native workers")
    if (args.allow_origin or args.site) and args.image is not None:
        parser.error("Origin restrictions require a native worker")
    if args.site and (args.isolated_reads or args.disposable):
        parser.error("--site requires persistent tabs")
    if args.linux_sandbox and (args.image or sys.platform != "linux"):
        parser.error("--linux-sandbox requires a native Linux worker")
    if args.windows_job and (args.image or sys.platform != "win32"):
        parser.error("--windows-job requires a native Windows worker")
    if args.macos_limits and (args.image is not None or sys.platform != "darwin"):
        parser.error("--macos-limits requires a native macOS worker")
    if args.isolated_reads and (sys.platform != "linux" or args.image is not None
                                or args.allow_private_network or args.public_network or args.windows_job):
        parser.error("--isolated-reads requires native Linux with private networking disabled")

    def spawn(site=None):
        return Browser(args.dashdom, image=args.image, public=args.public_network,
                       allow_private_network=args.allow_private_network, linux_sandbox=args.linux_sandbox,
                       windows_job=args.windows_job, isolated_reads=args.isolated_reads,
                       macos_limits=args.macos_limits,
                       cpu_seconds=args.cpu_seconds, memory_mib=args.memory_mib,
                       allowed_origins=[site] if site is not None else args.allow_origin)

    broker = Broker(spawn, args.max_tabs, isolated_reads=args.isolated_reads,
                    disposable=args.disposable, policy=policy, sites=args.site)
    serve(broker, sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
