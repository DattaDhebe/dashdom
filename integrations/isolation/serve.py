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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from isolated_worker import Worker

MAX_REQUEST = 256 * 1024
MAX_REPLY = 8 * 1024 * 1024
DEADLINE = 70


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def tool_result(data, error=False):
    return dict(content=[dict(type="text", text=json.dumps(data))],
                structuredContent=data, isError=error)


class Browser(Worker):
    def _listen(self):
        # The client issues only one request at a time. Bound both frames
        # and backlog, including during discovery of the worker's tools.
        try:
            while True:
                line = self._proc.stdout.readline(MAX_REPLY + 1)
                if not line:
                    return
                if len(line) > MAX_REPLY or self._messages.qsize() >= 2:
                    self._proc.kill()
                    return
                self._messages.put(line)
        finally:
            self._messages.put(None)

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
    def __init__(self, factory, capacity):
        self.factory = factory
        self.capacity = capacity
        self.tabs = {}
        self.spare = None
        self.tools = None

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
                self.spare = self.factory()
            except Exception:
                raise RpcError(-32603, "Cannot start the configured DashDOM worker") from None
            self.tools = self.spare.tools
            info = dict(self.spare.server_info)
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
        args = params.get("arguments", {})
        if not isinstance(args, dict) or not any(tool["name"] == name for tool in self.tools):
            raise RpcError(-32602, "Expected a listed tool and an arguments object")
        tab = args.get("session_id", "default")
        if not isinstance(tab, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", tab):
            raise RpcError(-32602, "Invalid session_id")
        if name == "dashdom_close_session":
            worker = self.tabs.pop(tab, None)
            if worker is not None:
                worker.close()
            return tool_result(dict(closed=True, session_id=tab))
        if tab not in self.tabs and len(self.tabs) >= self.capacity:
            return tool_result(dict(error="Tab limit reached. Close a session first."), True)
        try:
            if tab not in self.tabs:
                self.tabs[tab] = self.spare or self.factory()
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
    parser.add_argument("--max-tabs", type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.max_tabs <= 32:
        parser.error("--max-tabs must be between 1 and 32")
    if args.image == "" or (args.public_network and not args.image):
        parser.error("--public-network requires a local --image")
    if args.allow_private_network and args.image:
        parser.error("--allow-private-network is only available for native workers")
    if args.linux_sandbox and (args.image or sys.platform != "linux"):
        parser.error("--linux-sandbox requires a native Linux worker")

    def spawn():
        return Browser(args.dashdom, image=args.image, public=args.public_network,
                       allow_private_network=args.allow_private_network, linux_sandbox=args.linux_sandbox)

    serve(Broker(spawn, args.max_tabs), sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
