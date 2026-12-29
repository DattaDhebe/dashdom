"""Compare two native DashDOM builds on identical local static HTML reads."""
from hashlib import file_digest, sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from statistics import median
from threading import Thread
from time import perf_counter_ns
import argparse
import json
import os
import platform
import subprocess
import sys


HERE = Path(__file__).resolve()
BENCHMARKS = HERE.parents[1]
SIZES = {"small": 2, "large": 2048}
SELECTOR = "main [data-proof]"


def fixture(name):
    paragraph = ("<p>" + "This paragraph belongs to the field notes for the current survey. " * 15 + "</p>").encode()
    section = paragraph * SIZES[name]
    return (f'<!doctype html><meta charset="utf-8"><main><h1 data-proof>{name} &amp; complete</h1>'.encode()
            + section + "<p data-proof>Middle <b>東京</b></p>".encode() + section
            + b'<footer data-proof>End &#x1f34e;</footer></main>')


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        body = self.server.pages.get(self.path)
        if body is None:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def measure(binary, port, name):
    """One fresh helper per CLI child keeps Unix RUSAGE_CHILDREN independent."""
    if sys.platform == "win32":
        sys.path.insert(0, str(BENCHMARKS))
        from windows_usage import usage
    else:
        import resource
        if resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss:
            raise RuntimeError("Measurement helper already ran another child")
    origin = f"http://127.0.0.1:{int(port)}"
    url = f"{origin}/{name}"
    command = [binary, "--allow-private-network", "--allow-origin", origin,
               "navigate", url, "--no-js", "--extract", SELECTOR]
    env = dict(os.environ, no_proxy="127.0.0.1", NO_PROXY="127.0.0.1")
    start = perf_counter_ns()
    with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as child:
        try:
            output, _ = child.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            child.kill()
            child.communicate()
            raise
        elapsed = perf_counter_ns() - start
        if child.returncode:
            raise RuntimeError(f"{name} command failed with exit {child.returncode}")
        if sys.platform == "win32":
            cpu, peak_kib = usage(child.pid)
            peak = (peak_kib or 0) * 1024
        else:
            counters = resource.getrusage(resource.RUSAGE_CHILDREN)
            cpu = counters.ru_utime + counters.ru_stime
            peak = counters.ru_maxrss
            if sys.platform == "linux":
                peak *= 1024
    expected = [{"tag": "h1", "text": f"{name} & complete"},
                {"tag": "p", "text": "Middle 東京"},
                {"tag": "footer", "text": "End 🍎"}]
    if cpu is None or cpu < 0 or peak <= 0 or elapsed <= 0 or json.loads(output) != {"url": url, "elements": expected}:
        raise RuntimeError(f"{name} failed output or process-counter validation")
    digest = sha256(output.replace(origin.encode(), b"<loopback>")).hexdigest()
    return dict(elapsed_ns=elapsed, cpu_ns=round(cpu * 1e9), peak_bytes=peak, output_sha256=digest)


def run(builds, pairs):
    samples = []
    pages = {"/" + name: fixture(name) for name in SIZES}
    fixtures = {path[1:]: dict(bytes=len(body), sha256=sha256(body).hexdigest())
                for path, body in pages.items()}
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.pages, server.requests = pages, []
        Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        try:
            for pair in range(pairs + 1):
                for index, name in enumerate(SIZES):
                    order = list(builds)
                    if (pair + index) % 2:
                        order.reverse()
                    for build in order:
                        server.requests.clear()
                        data = subprocess.check_output(
                            [sys.executable, "-B", str(HERE), "_measure", str(builds[build]),
                             str(server.server_port), name], timeout=45)
                        result = json.loads(data)
                        digest = fixtures[name].setdefault("output_sha256", result["output_sha256"])
                        if digest != result["output_sha256"] or server.requests != ["/" + name]:
                            raise RuntimeError(f"Output or request sequence changed for {name}")
                        samples.append(dict(pair=pair, page=name, build=build, **result))
        finally:
            server.shutdown()
    medians = {}
    for name in SIZES:
        medians[name] = {}
        for build in builds:
            rows = [s for s in samples if s["pair"] and s["page"] == name and s["build"] == build]
            medians[name][build] = {key: median(row[key] for row in rows)
                                    for key in ("elapsed_ns", "cpu_ns", "peak_bytes")}
    return dict(fixtures=fixtures, samples=samples, medians=medians)


def digest(path):
    with path.open("rb") as src:
        return file_digest(src, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=8)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform not in ("win32", "linux", "darwin"):
        parser.error("Process counters require Windows, Linux or macOS")
    if args.pairs not in range(2, 31, 2) or args.out.exists():
        parser.error("Use an even pair count from 2 to 30 and a new output file")
    builds = dict(baseline=args.baseline.resolve(strict=True), candidate=args.candidate.resolve(strict=True))
    hashes = {name: digest(path) for name, path in builds.items()}
    if hashes["baseline"] == hashes["candidate"]:
        parser.error("The two executable files are identical")
    scripts = [HERE, BENCHMARKS / "windows_usage.py"]
    report = dict(scope="One fresh CLI process per static loopback extraction, pair 0 excluded",
                  os=platform.platform(), arch=platform.machine(), python=platform.python_version(),
                  counter="peak working set" if sys.platform == "win32" else "peak RSS",
                  binaries=hashes, scripts={p.name: digest(p) for p in scripts},
                  pairs=args.pairs, **run(builds, args.pairs))
    if hashes != {name: digest(path) for name, path in builds.items()}:
        raise RuntimeError("An executable changed during the run")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2)
        out.write("\n")
    print(json.dumps(report["medians"], indent=2))


if __name__ == "__main__":
    if sys.argv[1:2] == ["_measure"]:
        print(json.dumps(measure(*sys.argv[2:])))
    else:
        main()
