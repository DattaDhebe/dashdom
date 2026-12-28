"""One opt-in, loopback-only CDP page endpoint for read-only DashDOM clients."""

import argparse
import asyncio
from contextlib import asynccontextmanager
from http import HTTPStatus
import json
from pathlib import Path
import secrets
import time
from urllib.parse import urlsplit

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed


READS = {"document.title": "title", "document.URL": "url", "location.href": "url",
         "document.body.innerText": "text"}


async def cli(binary, *args):
    process = await asyncio.create_subprocess_exec(
        str(binary), *args, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout=35)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode:
        raise ValueError("DashDOM rejected the request")
    return output.decode("utf-8")


async def navigate(binary, url):
    # No shell, client-supplied options, private network access or page scripts.
    data = json.loads(await cli(binary, "navigate", url, "--no-js"))
    return {"title": data["title"][:512], "text": data["text"][:4000], "url": data["url"][:16384]}


def valid_url(value):
    if not isinstance(value, str) or not value.startswith(("http://", "https://")):
        return False
    try:
        url = urlsplit(value)
        return bool(url.hostname and url.username is None and url.password is None
                    and "\0" not in value and len(value.encode()) <= 16384)
    except ValueError:
        return False


class Page:
    def __init__(self, version, load):
        self.product = f"DashDOM/{version}"
        self.load = load
        self.enabled = False
        self.snapshot = None

    async def handle(self, message):
        try:
            request = json.loads(message)
        except (ValueError, RecursionError):
            return {"id": None, "error": {"code": -32700, "message": "Invalid JSON"}}
        if (not isinstance(request, dict) or type(request.get("id")) is not int
                or not 0 <= request["id"] <= 2147483647 or "sessionId" in request):
            return {"id": None, "error": {"code": -32600, "message": "Expected a page request"}}
        msg_id = request["id"]
        method = request.get("method")
        params = request.get("params", {})
        invalid = {"id": msg_id, "error": {"code": -32602, "message": "Unsupported parameters"}}
        if (not isinstance(params, dict) or set(request) - {"method", "id", "params"}
                or (method in ("Browser.getVersion", "Page.enable") and params)):
            return invalid
        if method == "Browser.getVersion":
            result = dict(protocolVersion="1.3", product=self.product, userAgent=self.product,
                          revision="unknown", jsVersion="disabled")
        elif method == "Page.enable":
            self.enabled = True
            result = {}
        elif method == "Page.navigate":
            if set(params) != {"url"} or not valid_url(params["url"]):
                return invalid
            result = {"frameId": "main"}
            try:
                self.snapshot = await self.load(params["url"])
            except (ValueError, OSError, KeyError, TypeError, asyncio.TimeoutError):
                result["errorText"] = "Navigation blocked or failed"
            else:
                result["loaderId"] = secrets.token_hex(8)
        elif method == "Runtime.evaluate":
            # Exact lookup only. No JavaScript parser or evaluation, even on the page.
            expr = params.get("expression")
            if (not isinstance(expr, str) or expr not in READS
                    or not isinstance(params.get("returnByValue", False), bool)
                    or set(params) - {"expression", "returnByValue"}):
                return invalid
            if self.snapshot is None:
                return {"id": msg_id, "error": {"code": -32000, "message": "No loaded page"}}
            result = {"result": {"type": "string", "value": self.snapshot[READS[expr]]}}
        else:
            return {"id": msg_id, "error": {"code": -32601, "message": "Method not supported"}}
        return {"id": msg_id, "result": result}


@asynccontextmanager
async def socket_endpoint(kind, connection, max_size):
    """Serve one trusted client at a time at a fresh, private loopback URL."""
    path = f"/devtools/{kind}/" + secrets.token_urlsafe(32)
    busy = False

    def check(ws, request):
        host = f"127.0.0.1:{ws.local_address[1]}"
        if request.path != path or request.headers.get_all("Host") != [host] or "Origin" in request.headers:
            return ws.respond(HTTPStatus.FORBIDDEN, "Forbidden")

    async def handle(ws):
        nonlocal busy
        if busy:
            await ws.close(1013, "Another client is connected")
            return
        busy = True
        try:
            await connection(ws)
        except (ConnectionClosed, asyncio.TimeoutError):
            pass
        finally:
            busy = False

    async with serve(handle, "127.0.0.1", 0, process_request=check, origins=[None],
                     max_size=max_size, max_queue=4, compression=None, server_header=None) as server:
        yield f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}{path}"


@asynccontextmanager
async def endpoint(version, load):
    async def connection(ws):
        page = Page(version, load)
        while True:
            request = await asyncio.wait_for(ws.recv(), timeout=120)
            if not isinstance(request, str):
                await ws.close(1003, "Expected JSON text")
                return
            reply = await page.handle(request)
            await ws.send(json.dumps(reply))
            if page.enabled and "loaderId" in reply.get("result", {}):
                await ws.send(json.dumps({"method": "Page.loadEventFired",
                                          "params": {"timestamp": time.monotonic()}}))

    async with socket_endpoint("page", connection, 32768) as address:
        yield address


async def start(binary):
    version = (await cli(binary, "--version")).strip().removeprefix("dashdom ")
    async with endpoint(version, lambda url: navigate(binary, url)) as address:
        print(address, flush=True)
        await asyncio.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    args = parser.parse_args()
    try:
        asyncio.run(start(args.dashdom.resolve(strict=True)))
    except KeyboardInterrupt:
        pass
