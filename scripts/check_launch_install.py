"""Check the native release, Codex setup and a disposable action consumer."""
import argparse
from contextlib import chdir, nullcontext
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch_install as launch
from launch_install import ROOT, PINS, VERSION, require
from check_agent_setup import stdio

SAMPLE = ROOT / "examples/action-consumer"
SELECTOR = "#departure"
ANSWER = "G24 on platform 3"


def check_archive(root, downloads, target, sums):
    name = launch.archive_name(target)
    digest = PINS["assets"][name]
    sidecar = (downloads / (name + ".sha256")).read_bytes()
    require(hashlib.sha256(sidecar).hexdigest() == PINS["assets"][name + ".sha256"]
            and sidecar.decode().split() == [digest, name]
            and [digest, name] in [line.split() for line in sums.splitlines()],
            "Release checksum files do not match the pinned archive.")
    folder = root / target
    folder.mkdir()
    binary = launch.install(folder, target, downloads)
    return binary, dict(file=name, sha256=digest, executable_sha256=PINS["executables"][target])


def call(request, tool, **arguments):
    result = request("tools/call", name="dashdom_" + tool, arguments=arguments)["result"]
    require(not result.get("isError"), "MCP tool failed.")
    content, = result["content"]
    data = result["structuredContent"]
    require(content["type"] == "text" and json.loads(content["text"]) == data, "MCP replies differ.")
    return data


def check_setup(binary, project, origin, reader):
    project.mkdir()
    profile = "reader" if reader else "browser"
    command = ["setup", "--agent", "codex", "--current-exe"]
    if not reader:
        command += ["--access", profile]
    preview = json.loads(launch.run(binary, *command, cwd=project))
    config, = preview["clients"]
    require(preview["access"] == profile and config["status"] == "missing"
            and not any(project.iterdir()), "Preview unexpectedly changed the project.")
    applied = json.loads(launch.run(binary, *command, "--apply", cwd=project))
    content = (project / ".codex/config.toml").read_bytes()
    require(applied["clients"][0]["status"] == "created"
            and content == config["configuration"].encode(), "Applied configuration differs.")
    server = tomllib.loads(content.decode())["mcp_servers"]["dashdom"]
    require(Path(server["command"]).samefile(binary) and server["args"] == ["mcp", "--access", profile],
            "Generated launch arguments differ.")
    expected = {"dashdom_read"} if reader else set(json.loads((ROOT / "scripts/v1_contract.json").read_bytes()))
    # Try the generated command unchanged, then grant only the disposable
    # fixture origin to a second process. Never persist private network access.
    with chdir(project):
        for flags in ([], launch.local_flags(origin)):
            with stdio(server["command"], *flags, *server["args"]) as request:
                tools = request("tools/list")["result"]["tools"]
                require(len(tools) == len(expected) and {tool["name"] for tool in tools} == expected,
                        "Unexpected MCP catalog.")
                if not flags:
                    continue
                if reader:
                    row, = call(request, "read", url=origin + "/", selector=SELECTOR)["matches"]
                else:
                    call(request, "navigate", url=origin + "/")
                    row, = call(request, "extract", selector=SELECTOR)["elements"]
                    call(request, "close_page")
                require(row["text"] == ("Loading" if reader else ANSWER), "Unexpected MCP text.")
    return dict(preview_applied=True, tools=len(tools), extraction=row["text"],
                protocol="2025-11-25", clean_exits=2)


def check_consumer(root, downloads):
    workspace = root / "consumer project"
    shutil.copytree(SAMPLE, workspace)
    outputs = root / "outputs"
    path = root / "path"
    env = dict(os.environ, GITHUB_WORKSPACE=str(workspace), RUNNER_TEMP=str(root),
               GITHUB_OUTPUT=str(outputs), GITHUB_PATH=str(path), DASHDOM_FILE="board.html",
               DASHDOM_SELECTOR=SELECTOR, DASHDOM_EXPECTED=ANSWER, DASHDOM_SECONDS="10",
               DASHDOM_SHA256="")
    command = [sys.executable, "-I", "-B", str(ROOT / "scripts/launch_install.py"),
               "--downloads", str(downloads)]
    failures = []
    for key, value, message in (
        ("SHA256", "0" * 64, b"checksum mismatch"),
        ("SELECTOR", "#fixture-private", b"Selector not found"),
        ("EXPECTED", "$(echo fixture-private) ::error::", b"did not match"),
    ):
        result = subprocess.run(command, cwd=workspace, env={**env, "DASHDOM_" + key: value},
                                capture_output=True, timeout=25)
        require(result.returncode != 0 and message in result.stderr and not result.stdout
                and b"fixture-private" not in result.stderr and not path.exists() and not outputs.exists(),
                "Missing, noisy or unsafe action failure.")
        failures.append(message.decode())
    # No network service accepts this request. Exercise a real DashDOM process
    # with the shortest allowed deadline, independent of QuickJS execution speed.
    with socket.socket() as pending:
        pending.bind(("127.0.0.1", 0))
        pending.listen()
        origin = "http://127.0.0.1:" + str(pending.getsockname()[1])
        with patch.object(launch, "fixture", return_value=nullcontext(origin)):
            try:
                launch.action({**env, "DASHDOM_SECONDS": "1"}, downloads)
            except launch.Failure as exc:
                require("timed out" in str(exc), "Expected an extraction timeout.")
                failures.append("timed out")
            else:
                raise launch.Failure("A stalled fixture unexpectedly passed.")
    require(not outputs.exists() and not path.exists() and not list(root.glob("dashdom-*")),
            "Failed action retained outputs or installation.")
    subprocess.run(command, cwd=workspace, env=env, capture_output=True, timeout=25, check=True)
    lines = outputs.read_text(encoding="utf-8").splitlines()
    require(lines == [f"version={VERSION}", "matches=1"], "Unexpected consumer outputs.")
    folder = path.read_text(encoding="utf-8").strip()
    executable = shutil.which("dashdom", path=folder)
    require(executable and Path(executable).parent == Path(folder), "Installation missing from PATH.")
    launch.version(Path(executable))
    return dict(workspace="disposable", outputs=lines, verified_path=True, expected_failures=failures)


def check(root, downloads, all_archives):
    target = launch.host()
    if not downloads:
        downloads = root / "downloads"
        downloads.mkdir()
        name = launch.archive_name(target)
        for file in ["SHA256SUMS", name + ".sha256", name]:
            (downloads / file).write_bytes(launch.download(file, None))
    sums = (downloads / "SHA256SUMS").read_bytes()
    require(hashlib.sha256(sums).hexdigest() == PINS["assets"]["SHA256SUMS"],
            "SHA256SUMS does not match the release pin.")
    archives = {}
    for key in (launch.TARGETS if all_archives else [target]):
        path, archives[key] = check_archive(root, downloads, key, sums.decode())
        if key == target:
            binary = path
    launch.version(binary)
    result = dict(version=VERSION, release_commit=PINS["commit"], os=platform.platform(),
                  architecture=platform.machine(), python=platform.python_version(),
                  archives_verified=archives, executed_target=target,
                  source="local archives" if downloads.parent != root else "GitHub Releases")
    with launch.fixture((SAMPLE / "board.html").read_bytes()) as origin:
        off = launch.extract(binary, origin, SELECTOR, 10, static=True)
        on = launch.extract(binary, origin, SELECTOR, 10)
        require((off, on) == ("Loading", ANSWER), "Unexpected CLI result.")
        result["cli"] = dict(selector=SELECTOR, scripts_off=off, scripts_on=on)
        result["reader"] = check_setup(binary, root / "reader", origin, True)
        result["browser"] = check_setup(binary, root / "browser", origin, False)
    result["consumer"] = check_consumer(root, downloads)
    result["completed_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--downloads", type=Path, help="Use previously downloaded archives and checksums.")
    parser.add_argument("--all-archives", action="store_true", help="Check hashes on other platforms too.")
    parser.add_argument("--output", type=Path, help="Write new JSON evidence. Never replace old results.")
    args = parser.parse_args()
    if args.all_archives and not args.downloads:
        parser.error("--all-archives requires --downloads")
    with TemporaryDirectory(prefix="launch check ") as directory:
        report = check(Path(directory), args.downloads.resolve() if args.downloads else None, args.all_archives)
    text = json.dumps(report, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as output:
            output.write(text)
    print(text, end="")
