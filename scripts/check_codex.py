"""Optional integration probe. Uses an isolated Codex home and no model turn."""

from contextlib import contextmanager
from itertools import count
from pathlib import Path
from queue import Queue
from threading import Thread
from time import monotonic, sleep
import argparse
import base64
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from fixture_http import LoopbackServer
from workload import Site, case


class CodexSite(Site):
    # Keep the hash-pinned workload and its request checks unchanged.
    # Skip the reverse DNS lookup only for this integration probe.
    server_bind = LoopbackServer.server_bind


# Registry SHA-512 integrity values for the native @openai/codex 0.177.4
# packages. No npm install, lifecycle scripts or changes to the user's PATH.
CLIENTS = {
    ("linux", "aarch64"): "vjnkpPe0ZsQRgJSin3gjQ7pxkwXwjNKl6JCVna1aATurelz76ezktRGvjhkZY+T8GK/bGsjFiBgVAtOXt1nM1Q==",
    ("win32", "amd64"): "DYswDG//5F6E1/a5g16ymZV5lx5/zdhiY0tIMGqj2mYOD2/LO3/ymubqjP/HFdMfYv3Lx30mYrz8Fx/YscL+dg==",
    ("linux", "x86_64"): "DRvCCqRt4krDATyxcEYVHHniCshGkSlDOAyZXp0APe1y9F3ZFlDnNKZSnGVtQVUPhjR/h5t4GeT8jCp/kUnfFw==",
    ("darwin", "arm64"): "3oTLmYi96o82dAFaxdxj0k1csY1Jw4if54aIrYUB1rE5UWNPv/mLzCQW9R4HjsVkuAOn4PUltYc41IJMDBh/9Q==",
    ("darwin", "x86_64"): "bOV0V5q7fUYrZngA2WTbhifGigA1OR4ihub5oBkiokG8uBtoeBoZm7cg4icYQPhqpcB/tuR2doKMa9xZKSFpuQ==",
}
EXPECTED = {"dashdom_" + name for name in (
    "article", "table", "press", "select", "interact",
    "navigate", "snapshot", "controls", "changes", "extract", "text", "fill", "click", "click_link",
    "wait", "workflow", "network", "history", "go_back", "go_forward", "close_page", "close_session",
)}


def unpack_client(archive, directory):
    key = (sys.platform, platform.machine().lower())
    expected = CLIENTS[key]
    name = "codex.exe" if os.name == "nt" else "codex"
    binary = directory / name
    with archive.open("rb") as src:
        if hashlib.file_digest(src, "sha512").digest() != base64.b64decode(expected):
            raise ValueError(f"Unexpected Codex CLI archive for {key}")
        src.seek(0)
        with tarfile.open(fileobj=src, mode="r|gz") as tar:
            for member in tar:
                if member.isfile() and member.name.endswith("/bin/" + name):
                    with tar.extractfile(member) as exe, binary.open("xb") as out:
                        shutil.copyfileobj(exe, out)
                    binary.chmod(0o755)
                    return str(binary)
    raise ValueError("Codex executable missing from archive")


def check(process, *, reader=False):
    replies = Queue()
    serial = count(1)

    def read():
        try:
            for line in process.stdout:
                replies.put(json.loads(line))
        finally:
            replies.put(None)

    Thread(target=read, daemon=True).start()

    def rpc(method, params, notify=False):
        event = dict(method=method, params=params)
        if not notify:
            event["id"] = next(serial)
        process.stdin.write(json.dumps(event).encode() + b"\n")
        process.stdin.flush()
        if notify:
            return
        deadline = monotonic() + 30
        while True:
            reply = replies.get(timeout=max(0, deadline - monotonic()))
            if reply is None:
                raise RuntimeError(f"Codex exited during {method}")
            if reply.get("id") == event["id"]:
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                return reply["result"]

    rpc("initialize", {"clientInfo": {"name": "dashdom_test", "version": "1"},
                       "capabilities": {"experimentalApi": True}})
    rpc("initialized", {}, notify=True)
    status = rpc("mcpServerStatus/list", {"serverName": "dashdom"})
    tools = status["data"][0]["tools"]
    if reader:
        if set(tools) != {"dashdom_read"}:
            raise RuntimeError("Generated reader configuration exposed unexpected tools")
        print("Codex discovered only dashdom_read from the generated configuration.")
        return
    if not EXPECTED.issubset(tools):
        raise RuntimeError(f"Codex could not discover {sorted(EXPECTED.difference(tools))}")
    thread = rpc("thread/start", {"ephemeral": True})["thread"]["id"]

    def call(tool_name, **arguments):
        tool = "dashdom_" + tool_name
        result = rpc("mcpServer/tool/call", dict(server="dashdom", threadId=thread,
                                                 tool=tool, arguments=arguments))
        if result.get("isError"):
            raise RuntimeError(result["content"])
        return result["structuredContent"]

    with CodexSite() as site:
        task = case("combined", 813274)
        page = call("navigate", url=site.install(task))
        refs = {el["tag"]: el["reference"] for el in page["elements"]}
        for tag, value in task.fields:
            receipt = call("fill", element_ref=refs[tag], value=value, view="summary")
            if set(receipt) != {"url", "revision"} or receipt["url"] != page["url"]:
                raise RuntimeError("Unexpected compact fill result")
        target = {"role": "button", "name": "Send"}
        matches = call("controls", **target)
        if matches["total"] != 1 or matches["controls"][0]["reference"] != refs["button"]:
            raise RuntimeError("Wrong semantic target")
        call("click", target=target, revision=matches["revision"], view="summary")
        call("wait", selector="#ready", timeout_ms=5000, view="summary")
        answer, = call("extract", selector="#ready", text_only=True)["texts"]
        found = call("text", query=answer, limit=len(answer))
        if found["match_offset"] is None or found["text"] != answer:
            raise RuntimeError("Codex could not find the asynchronous result in the page text")
        if not call("close_session")["closed"]:
            raise RuntimeError("Session cleanup failed")
        if not task.correct(answer, site.requests):
            raise RuntimeError(f"Unexpected result or requests: {answer!r} {site.requests!r}")
        print(f"Codex discovered {len(tools)} tools and verified the local form result and requests.")


@contextmanager
def isolated_home(target):
    directory = tempfile.TemporaryDirectory(prefix="dashdom-codex-", dir=target)
    try:
        yield directory.name
    finally:
        # Windows can briefly hold codex.exe open after the app server exits.
        # Retry only the sharing violation during cleanup, never the probe.
        deadline = monotonic() + 5
        while True:
            try:
                directory.cleanup()
                break
            except PermissionError as error:
                if getattr(error, "winerror", None) != 32 or monotonic() >= deadline:
                    raise
                sleep(0.1)


def probe(command, home, env, *, reader=False):
    process = subprocess.Popen([*command, "app-server"], cwd=home, env=env,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)
    try:
        check(process, reader=reader)
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise
        process.stdout.close()
    if process.returncode:
        raise RuntimeError(f"Codex app server exited with {process.returncode}")


def main(binary, archive=None):
    target = Path(__file__).resolve().parents[1] / "target"
    target.mkdir(exist_ok=True)
    with isolated_home(target) as home:
        env = dict(os.environ, CODEX_HOME=home)
        client = unpack_client(archive, Path(home)) if archive else "codex"
        subprocess.run([client, "--version"], cwd=home, env=env, check=True, timeout=20)
        # A marketplace clone can keep writing to CODEX_HOME after the app
        # server exits. The probe only needs the explicitly registered server.
        command = [client, "--disable", "plugins"]
        # Load the generated TOML as the only configuration. This exercises
        # parsing and tool discovery without modifying project trust settings.
        project = Path(home) / "reader-project"
        project.mkdir()
        subprocess.run([str(binary), "setup", "--agent", "codex", "--current-exe", "--apply"],
                       cwd=project, env=env, check=True, timeout=20, stdout=subprocess.DEVNULL)
        probe(command, home, dict(env, CODEX_HOME=str(project / ".codex")), reader=True)
        subprocess.run([*command, "mcp", "add", "dashdom", "--", str(binary),
                        "--allow-private-network", "mcp"],
                       cwd=home, env=env, check=True, timeout=20)
        probe(command, home, env)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--client-archive", type=Path,
                        help="Use a verified native Codex 0.177.4 npm archive instead of PATH")
    args = parser.parse_args()
    main(args.binary.resolve(strict=True), args.client_archive)
