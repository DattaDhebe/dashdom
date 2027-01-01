"""Exercise the locked Playwright matrix with two clients on a loopback server."""

import argparse
import asyncio
import contextlib
from importlib.metadata import version
from importlib import import_module
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate import DIGEST, HERE, VERSION, SUITES, expectations, unique, validate


@contextlib.asynccontextmanager
async def board():
    requests = []

    async def serve(reader, writer):
        try:
            async with asyncio.timeout(5):
                header = await reader.readuntil(b"\r\n\r\n")
                line = header.split(b"\r\n", 1)[0].split()
                method, path = line[0], line[1]
                requests.append((method, path))
                status, body = "404 Not Found", b""
                media, extra = "text/html", ""
                if method == b"GET":
                    if path in {b"/board", b"/controls", b"/elements", b"/journey", b"/windows", b"/nested", b"/shadow"}:
                        status = "200 OK"
                        body = (HERE / (path[1:].decode() + ".html")).read_bytes()
                    elif path == b"/controls/load":
                        status = "200 OK"
                        body = (b'<!doctype html><body><output id="script-result">pending</output>'
                                b'<script src="/controls/gate.js"></script>')
                    elif path == b"/controls/gate.js":
                        await asyncio.sleep(0.7)
                        media, status = "application/javascript", "200 OK"
                        body = b"document.getElementById('script-result').textContent='finished'"
                    elif path == b"/controls/stall":
                        await asyncio.sleep(4)
                        return
                    elif path in {b"/controls/unrelated", b"/controls/matched"}:
                        status = "202 Accepted" if path == b"/controls/matched" else "200 OK"
                        media, body = "text/plain", b"done"
                    elif path == b"/counted":
                        count = requests.count((method, path))
                        status, body = "200 OK", f"<h1>Visit {count}</h1>".encode()
                        extra = "Cache-Control: no-store\r\n"
                    elif path == b"/detail":
                        status, body = "200 OK", b"<h1>Detail</h1>"
                    elif path == b"/redirect":
                        status, extra = "302 Found", "Location: /detail\r\n"
                    elif path == b"/empty":
                        status = "204 No Content"
                    elif path == b"/drop":
                        return
                    elif path == b"/gated":
                        status, body = "200 OK", b"AB"
                    elif path == b"/finished":
                        status = "200 OK" if (b"sent", b"/gated") in requests else "409 Conflict"
                    elif path == b"/child":
                        status, body = "200 OK", b"<body><script>fetch('/child-data')</script></body>"
                    elif path == b"/child-data":
                        status, body = "200 OK", b"Data"
                elif (method, path) == (b"POST", b"/reserve"):
                    status, body = "201 Created", b"Reserved"
                writer.write((f"HTTP/1.1 {status}\r\n{extra}Content-Type: {media}; charset=utf-8\r\n"
                              f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode())
                if path == b"/gated":
                    writer.write(body[:1])
                    await writer.drain()
                    await asyncio.sleep(0.4)
                    body = body[1:]
                    requests.append((b"sent", path))
                writer.write(body)
                await writer.drain()
        except (IndexError, TimeoutError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}", requests


async def node_observations(driver, endpoint, origin, suite):
    # The Python distribution includes a matching Node executable and the
    # public playwright-core client. The assertions suite additionally uses
    # the matching @playwright/test runner.
    package = driver / "package"
    metadata = json.loads((package / "package.json").read_text(encoding="utf-8"))
    if metadata["name"] != "playwright-core" or metadata["version"] != VERSION:
        raise RuntimeError("unexpected Node package")
    node = driver / ("node.exe" if os.name == "nt" else "node")
    launcher = "element-runner.mjs" if suite == "elements" else "launch.mjs"
    child = await asyncio.create_subprocess_exec(
        str(node), str(HERE / launcher), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        payload = {"endpoint": endpoint, "origin": origin, "packageDir": str(package), "suite": suite}
        output, _ = await child.communicate(json.dumps(payload).encode())
        if child.returncode:
            raise RuntimeError("Node client did not finish")
        return json.loads(output, object_pairs_hook=unique)
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


@contextlib.asynccontextmanager
async def reference(binary):
    """Only connect to the ephemeral loopback port of this run's clean profile."""
    from playwright.async_api import async_playwright

    with TemporaryDirectory(prefix="dashdom-reference-") as folder:
        async with async_playwright() as pw:
            context = await pw.chromium.launch_persistent_context(
                folder, executable_path=str(binary), headless=True,
                args=["--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1"],
            )
            try:
                port, path = (Path(folder) / "DevToolsActivePort").read_text().splitlines()
                if not path.startswith("/devtools/browser/"):
                    raise RuntimeError("unexpected reference endpoint")
                yield f"ws://127.0.0.1:{int(port)}{path}"
            finally:
                await context.close()


async def exercise(binary, client, suite, chromium=False):
    import playwright
    from playwright.async_api import async_playwright

    if chromium:
        browser = reference(binary)
    else:
        import playwright_bridge
        browser = playwright_bridge.endpoint(binary, allow_private_network=True)

    async with board() as (origin, requests):
        async with browser as endpoint:
            if client == "python":
                async with async_playwright() as pw:
                    result = await import_module(suite).observe(pw.chromium, endpoint, origin)
            else:
                driver = Path(playwright.__file__).resolve().parent / "driver"
                result = await node_observations(driver, endpoint, origin, suite)
    # Only the fixture can verify absence of a second document request.
    if suite == "smoke":
        result["navigation.url"].append(
            [p for m, p in requests if m == b"GET" and p != b"/favicon.ico"] == [b"/board"]
        )
    return result


async def run(binary, suites=SUITES, chromium=False, baseline=None):
    ids, _ = validate(suites)
    if version("playwright") != VERSION:
        raise RuntimeError(f"install playwright=={VERSION}")
    sys.path.insert(0, str(HERE.parent))
    results = {"python": {}, "node": {}}
    errors = {}
    for suite in suites:
        expected = expectations(suite)
        for client in results:
            try:
                async with asyncio.timeout(90):
                    observations = await exercise(binary, client, suite, chromium)
                if observations.keys() != expected.keys():
                    raise ValueError("incomplete client evidence")
                for key, expected_value in expected.items():
                    actual = observations[key]
                    if actual == {"error": "client"}:
                        results[client][key] = "client-error"
                    else:
                        # JSON distinguishes false from 0 and true from 1.
                        matches = json.dumps(actual) == json.dumps(expected_value)
                        results[client][key] = "pass" if matches else "fail"
            except Exception as error:
                # Playwright exceptions can include the private endpoint URL.
                errors[client + "/" + suite] = type(error).__name__
    paired = [key for key in ids if all(key in r for r in results.values())]
    passed = sum(all(r[key] == "pass" for r in results.values()) for key in paired)
    with binary.open("rb") as file:
        binary_sha = hashlib.file_digest(file, "sha256").hexdigest()
    report = {
        "engine": "chromium" if chromium else "dashdom",
        "manifest": "v1", "sha256": DIGEST, "playwright": VERSION,
        "results": results, "incomplete_clients": errors,
        "binary_sha256": binary_sha, "defined": len(ids), "paired": len(paired),
        "passed_in_both": passed, "untested": [key for key in ids if key not in paired],
    }
    print(json.dumps(report, indent=2))
    if baseline and not errors and len(paired) == len(ids):
        from results import load_report, regressions
        lost = regressions(load_report(baseline), report)
        if lost:
            print("Lost coverage on " + ", ".join(lost), file=sys.stderr)
        return int(bool(lost) or 10 * passed < 9 * len(ids))
    return int(bool(errors) or any(value != "pass" for checks in results.values() for value in checks.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--chromium", action="store_true", help="test a local Chromium executable as a reference")
    parser.add_argument("--suite", action="append", choices=SUITES, help="run only these groups")
    parser.add_argument("--baseline", type=Path, help="require all previous passes and at least 90 percent paired")
    args = parser.parse_args()
    if args.baseline and (args.suite or args.chromium):
        parser.error("--baseline requires a complete DashDOM run")
    sys.exit(asyncio.run(run(args.binary.resolve(strict=True), args.suite or SUITES, args.chromium, args.baseline)))
