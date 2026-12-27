"""Independent newline JSON-RPC client. Neither browser is linked into the driver."""

from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from time import perf_counter_ns
import json
import os
import re
import subprocess
import sys

TIMEOUT_MS = 5000
PROTOCOL = "2025-06-18"
LIGHTPANDA = "1.0.11"
LP_SHA256 = "8734662871929c56651670a4ce382d5a08e8aa701db5cff333fff8296a1ec120"


def usage(pid):
    if sys.platform == "win32":
        from windows_usage import usage as windows_usage
        return windows_usage(pid)
    if sys.platform != "linux":
        return None, None
    try:
        proc = Path(f"/proc/{pid}")
        stat = (proc / "stat").read_text().rsplit(")", 1)[1].split()
        cpu = (int(stat[11]) + int(stat[12])) / os.sysconf("SC_CLK_TCK")
        peak = int((proc / "status").read_text().split("VmHWM:")[1].split()[0])
        return cpu, peak
    except (OSError, IndexError):
        return None, None


class Worker:
    def __init__(self, engine, path, stderr):
        self.engine = engine
        self.command = [str(path), *(["--allow-private-network"] if engine == "dashdom" else []), "mcp"]
        self.replies = Queue()
        self.serial = self.bytes = 0
        self.calls = []
        self.started = perf_counter_ns()
        self.deadline = self.started + 15_000_000_000
        self.proc = subprocess.Popen(
            self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
            env=dict(os.environ, LIGHTPANDA_DISABLE_TELEMETRY="true", NO_PROXY="127.0.0.1",
                     no_proxy="127.0.0.1"),
        )
        self.reader = Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        for line in self.proc.stdout:
            self.replies.put(line)
        self.replies.put(None)

    def send(self, method, params, **fields):
        message = dict(jsonrpc="2.0", method=method, params=params, **fields)
        self.proc.stdin.write(json.dumps(message, separators=(",", ":")).encode() + b"\n")
        self.proc.stdin.flush()

    def request(self, method, **params):
        self.serial += 1
        self.send(method, params, id=self.serial)
        while True:
            try:
                raw = self.replies.get(timeout=max(0, self.deadline - perf_counter_ns()) / 1e9)
            except Empty:
                self.proc.kill()
                raise TimeoutError(f"{method} exceeded deadline") from None
            if raw is None:
                raise RuntimeError("unexpected MCP EOF")
            self.bytes += len(raw)
            msg = json.loads(raw)
            if msg.get("jsonrpc") != "2.0":
                raise ValueError("invalid JSON-RPC version")
            if "id" not in msg and msg.get("method", "").startswith("notifications/"):
                continue
            if msg.get("id") != self.serial or "error" in msg:
                raise RuntimeError(str(msg)[:512])
            result = msg["result"]
            if result.get("isError"):
                raise RuntimeError(str(result["content"])[:512])
            return result

    def handshake(self):
        info = self.request("initialize", protocolVersion=PROTOCOL, capabilities={},
                            clientInfo={"name": "dashdom-benchmark", "version": "1"})
        if info["protocolVersion"] != PROTOCOL:
            raise RuntimeError(f"unexpected protocol {info['protocolVersion']}")
        self.send("notifications/initialized", {})
        tools = sorted(t["name"] for t in self.request("tools/list")["tools"])
        return dict(command=self.command, server=info["serverInfo"], tools=tools,
                    protocol=PROTOCOL, cold_ns=perf_counter_ns() - self.started)

    def call(self, name, **arguments):
        self.calls.append(name)
        result = self.request("tools/call", name=name, arguments=arguments)
        if self.engine == "dashdom":
            return result["structuredContent"]
        return json.loads(result["content"][0]["text"])

    def measure(self, task, site):
        url = site.install(task)
        first = len(site.requests)
        self.bytes, self.calls = 0, []
        answer = error = None
        cpu_before, _ = usage(self.proc.pid)
        start = perf_counter_ns()
        self.deadline = start + TIMEOUT_MS * 1_000_000
        try:
            answer = (dashdom if self.engine == "dashdom" else lightpanda)(self.call, task, url)
        except (RuntimeError, LookupError, ValueError, OSError, TypeError, StopIteration) as exc:
            error = f"{type(exc).__name__} {exc}"
        end = perf_counter_ns()
        cpu, peak = usage(self.proc.pid)
        requests = site.requests[first:]
        if end > self.deadline:
            error = error or "deadline exceeded"
        if not task.correct(answer, requests):
            error = error or "incorrect result or request sequence"
        return dict(engine=self.engine, name=task.name, seed=task.seed, answer=answer,
                    requests=requests, error=error, timeout=end > self.deadline,
                    elapsed_ns=end - start, calls=self.calls, response_bytes=self.bytes,
                    cpu_s=None if None in (cpu, cpu_before) else cpu - cpu_before, peak_kib=peak)

    def close(self):
        try:
            self.proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            code = self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            code = self.proc.wait()
        self.reader.join(timeout=1)
        self.proc.stdout.close()
        return code == 0 and not self.reader.is_alive() and self.replies.qsize() == 1


def dashdom(call, task, url):
    page = call("dashdom_navigate", url=url)
    if task.group == "documents":
        return [page["title"], page["text"]]
    if task.group == "extraction":
        result = call("dashdom_extract", selector=task.selector, limit=100)
        return [element["text"] for element in result["elements"]]

    def reference(tag, label=None):
        return next(e["reference"] for e in page["elements"]
                    if e["tag"] == tag and (label is None or e["text"] == label))

    if task.group == "navigation":
        for _ in range(task.clicks):
            page = call("dashdom_click", element_ref=reference("a", "Continue"))
        return page["text"]
    for tag, value in task.fields:
        page = call("dashdom_fill", element_ref=reference(tag), value=value)
    if task.fields:
        page = call("dashdom_click", element_ref=reference("button"))
    match = re.search("⟦[^⟧]+⟧", page["text"])
    if not match:
        page = call("dashdom_wait", selector="#ready", timeout_ms=TIMEOUT_MS)
        match = re.search("⟦[^⟧]+⟧", page["text"])
    return match[0] if match else None


def lightpanda(call, task, url):
    # One native MCP call per task. Keep URL navigation inside the timing window.
    if task.group in ("documents", "extraction"):
        expression = ("[document.title, document.body.textContent]" if task.group == "documents"
                      else f"Array.from(document.querySelectorAll({json.dumps(task.selector)}), e => e.textContent)")
        return call("evaluate", url=url, script=f"return {{answer: {expression}}};",
                    timeout=TIMEOUT_MS)["answer"]
    script = ["const page = new Page();", f"await page.goto({json.dumps(url)});"]
    if task.group == "navigation":
        script += ["page.click({selector:'#next',waitForPopup:false});"] * task.clicks
        script.append("return page.extract({answer:'h1'});")
    else:
        for tag, value in task.fields:
            method = "selectOption" if tag == "select" else "fill"
            args = json.dumps(dict(selector=tag, value=value))
            script.append(f"page.{method}({args});")
        if task.fields:
            script.append("page.click({selector:'button',waitForPopup:false});")
        script += [f"page.waitForSelector({{selector:'#ready',timeout:{TIMEOUT_MS}}});",
                   "return page.extract({answer:'#ready'});"]
    return call("run", script="".join(script), timeout=TIMEOUT_MS)["answer"]
