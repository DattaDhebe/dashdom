"""Count real HTTP/1.1 sockets used by two private MCP sessions in one process."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks"))
from mcp_client import PROTOCOL

WARM = [f"/warm-{i}" for i in range(5)]
BURST = [f"/part-{i}" for i in range(4)]
PAGES = ["/first", *WARM, "/peer", "/batch", "/after", "/peer-again", "/fresh"]
SCRIPT = """<output>pending</output><script>
Promise.all(%s.map(url => fetch(url).then(r => r.text()))).then(parts => {
    document.querySelector('output').textContent = parts.join(',');
});
</script>""" % json.dumps(BURST)


def check(condition, label):
    if not condition:
        raise ValueError(label)


class Site:
    def __init__(self):
        self.accepted = self.peak = 0
        self.socket_for = {}
        self.live, self.pending, self.eof = set(), set(), set()
        self.gate = asyncio.Event()
        self.failed = False

    async def handle(self, reader, writer):
        self.accepted += 1
        number = self.accepted
        self.live.add(number)
        try:
            while line := await reader.readline():
                method, path, version = line.decode("ascii").strip().split()
                check((method, version) == ("GET", "HTTP/1.1"), "HTTP version")
                headers = (await reader.readuntil(b"\r\n\r\n")).decode("ascii").split("\r\n")
                cookies = [h.split(":", 1)[1].strip() for h in headers if h.lower().startswith("cookie:")]
                check(path in PAGES + BURST and path not in self.socket_for, "request trace")
                self.socket_for[path] = number
                new = path in ("/first", "/peer", "/fresh")
                cookie = "owner=b" if path.startswith("/peer") else "owner=a"
                check(cookies == ([] if new else [cookie]), "cookie isolation")
                if path in BURST:
                    self.pending.add(number)
                    self.peak = max(self.peak, len(self.pending))
                    if self.peak == len(BURST):
                        self.gate.set()
                    await asyncio.wait_for(self.gate.wait(), 5)
                    self.pending.remove(number)
                body = (SCRIPT if path == "/batch" else path).encode()
                mime = "text/plain" if path in BURST else "text/html"
                extra = f"Set-Cookie: {cookie}; Path=/\r\n" if new else ""
                writer.write(("HTTP/1.1 200 OK\r\n" + extra + f"Content-Type: {mime}\r\n"
                              f"Content-Length: {len(body)}\r\n\r\n").encode() + body)
                await writer.drain()
            # Only an EOF from the client counts as a graceful connection release.
            self.eof.add(number)
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            self.failed = True
            self.gate.set()
        finally:
            self.live.discard(number)
            writer.close()

    async def wait_for_close(self, ids, remaining=0):
        async with asyncio.timeout(3):
            while len(ids - self.eof) > remaining:
                await asyncio.sleep(0.01)
        check(not self.failed, "server rejected a request")


async def measure(proc, site, origin):
    serial = 0

    async def rpc(method, params, notify=False):
        nonlocal serial
        serial += 1
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            msg["id"] = serial
        proc.stdin.write(json.dumps(msg).encode() + b"\n")
        await proc.stdin.drain()
        if notify:
            return
        while True:
            reply = json.loads(await proc.stdout.readline())
            if "id" not in reply and reply.get("method", "").startswith("notifications/"):
                continue
            check(reply.get("jsonrpc") == "2.0" and reply.get("id") == serial
                  and "error" not in reply and not reply["result"].get("isError"), "MCP reply")
            return reply["result"]

    async def visit(session, path):
        args = dict(session_id=session, url=origin + path, javascript=path == "/batch")
        if args["javascript"]:
            args.update(idle_ms=25, timeout_ms=8000)
        start = time.perf_counter_ns()
        reply = await rpc("tools/call", dict(name="dashdom_navigate", arguments=args))
        elapsed = (time.perf_counter_ns() - start) / 1e6
        value = reply["structuredContent"]
        expected = ",".join(BURST) if path == "/batch" else path
        check(value["status"] == 200 and value["text"] == expected
              and value["url"] == args["url"], "navigation or response body")
        return elapsed

    async def close(session, ids):
        args = dict(session_id=session)
        reply = await rpc("tools/call", dict(name="dashdom_close_session", arguments=args))
        check(reply["structuredContent"] == dict(closed=True, **args), "session close")
        await site.wait_for_close(ids)

    info = await rpc("initialize", dict(protocolVersion=PROTOCOL, capabilities={},
                                       clientInfo={"name": "pool-check", "version": "1"}))
    check(info["protocolVersion"] == PROTOCOL, "protocol")
    await rpc("notifications/initialized", {}, notify=True)
    socket = site.socket_for
    first = await visit("a", "/first")
    warm = [await visit("a", path) for path in WARM]
    check(set(socket.values()) == {socket["/first"]}, "sequential socket reuse")
    await visit("b", "/peer")
    peer = socket["/peer"]
    check(peer != socket["/first"], "private socket")
    await visit("a", "/batch")
    burst = {socket[p] for p in BURST}
    check(site.peak == len(BURST) == len(burst), "parallel requests")
    check(socket["/first"] == socket["/batch"] and socket["/first"] in burst
          and peer not in burst, "private pool reuse")
    await site.wait_for_close(burst, remaining=2)
    idle = burst & site.live
    check(1 <= len(idle) <= 2, "idle connections")
    await visit("a", "/after")
    check(socket["/after"] in idle, "reuse after burst")
    await close("a", burst)
    check(site.live == {peer}, "peer remained connected")
    await visit("b", "/peer-again")
    check(socket["/peer-again"] == peer, "peer socket reuse")
    await visit("a", "/fresh")
    check(socket["/fresh"] not in burst | {peer}, "new session socket")
    await close("a", {socket["/fresh"]})
    await close("b", {peer})
    check(len(site.eof) == site.accepted == len(burst) + 2 and set(socket) == set(PAGES + BURST),
          "connection and request totals")
    return dict(version=info["serverInfo"]["version"], processes=1, origin="loopback", protocol="HTTP/1.1",
                gets=len(socket), connections=site.accepted, peer_eof_before_shutdown=len(site.eof),
                parallel_fetches=site.peak, idle_after_fetches=len(idle), warm_visits=len(warm),
                first_navigation_ms=first, warm_navigation_median_ms=statistics.median(warm))


async def run(binary):
    with binary.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    site = Site()
    async with await asyncio.start_server(site.handle, "127.0.0.1", 0, limit=8192) as server:
        origin = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        proc = await asyncio.create_subprocess_exec(
            str(binary), "--allow-private-network", "--allow-origin", origin, "mcp",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            report = await asyncio.wait_for(measure(proc, site, origin), 30)
        finally:
            site.gate.set()
            proc.stdin.close()
            try:
                code = await asyncio.wait_for(proc.wait(), 5)
            except TimeoutError:
                proc.kill()
                await asyncio.wait_for(proc.wait(), 2)
                raise
        check(code == 0 and not site.failed, "worker shutdown")
    return dict(status="passed", executable_sha256=digest, **report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = asyncio.run(run(args.dashdom.resolve(strict=True)))
    except Exception as exc:
        result = dict(status="failed", reason=str(exc) if type(exc) is ValueError else type(exc).__name__)
    print(json.dumps(result, indent=2))
    sys.exit(int(result["status"] != "passed"))
