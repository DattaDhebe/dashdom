"""Run bounded native crawls on independent HTTPS origins. Offline without --live."""

import argparse
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import csv
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from read_pool import _bounded, _origin

DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
SIMPLE = {"pending", "interrupted", "timeout", "failed", "denied"}
COUNTS = ("pages", "errors", "blocked", "pending", "skipped_queries")


@dataclass(frozen=True)
class Options:
    workers: int = 2
    per_domain: int = 1
    max_pages: int = 5
    page_budget: int = 100
    max_depth: int = 2
    delay_ms: int = 2000
    timeout: int = 120

    def __post_init__(self):
        _bounded(self.workers, 1, 8)
        _bounded(self.per_domain, 1, self.workers)
        _bounded(self.max_pages, 1, 100)
        _bounded(self.page_budget, 1, 6400)
        _bounded(self.max_depth, 0, 10)
        _bounded(self.delay_ms, 500, 60000)
        _bounded(self.timeout, 1, 3600)


def plan(path, options):
    with path.open("rb") as source:
        data = source.read(256 * 1024 + 1)
    if len(data) > 256 * 1024:
        raise ValueError("Manifest exceeds 256 KiB")
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if next(rows, None) != ["domain", "url"]:
        raise ValueError("Expected domain,url header")
    jobs, domains, origins = [], set(), set()
    for domain, seed in rows:
        origin = _origin(seed)
        host = urlsplit(origin).hostname
        if (len(jobs) >= 64 or origin in origins or not origin.startswith("https://")
                or "?" in seed or "#" in seed or len(host) > 253 or not DOMAIN.fullmatch(host)
                or not DOMAIN.fullmatch(domain) or (host != domain and not host.endswith("." + domain))
                or any(domain.endswith("." + d) or d.endswith("." + domain) for d in domains)):
            raise ValueError("Invalid, overlapping or repeated site")
        domains.add(domain)
        origins.add(origin)
        jobs.append((domain, origin, seed))
    if not jobs or len(jobs) * options.max_pages > options.page_budget:
        raise ValueError("Empty batch or aggregate page budget exceeded")
    return jobs


def command(binary, job, output, options):
    _, origin, seed = job
    return [str(binary), "--https-only", "--allow-origin=" + origin, "crawl", seed,
            "--concurrency", "1", "--retries", "0", "--max-pages", str(options.max_pages),
            "--max-depth", str(options.max_depth), "--delay-ms", str(options.delay_ms),
            "--output", str(output)]


def summary(report, options):
    pages = report["pages"]
    if report["robots_status"] not in (200, 204, 404, 410):
        raise ValueError("Invalid robots decision")
    _bounded(report["delay_ms"], options.delay_ms, 60000)
    blocked = _bounded(report["blocked"], 0, 1000000)
    if not isinstance(pages, list) or len(pages) > options.max_pages or report.get("retry_failures"):
        raise ValueError("Unexpected crawl report")
    if not pages and blocked == 1:
        return {"status": "denied"}
    if not pages or type(report["truncated"]) is not bool:
        raise ValueError("Missing page report")
    progress = report["progress"]
    pending = _bounded(progress["pending"], 0, 100)
    skipped = _bounded(progress["skipped_queries"], 0, 1000000)
    errors = sum(page.get("error") is not None for page in pages)
    status = "limited" if pending or report["truncated"] else "partial" if errors else "done"
    return dict(status=status, pages=len(pages), errors=errors, blocked=blocked,
                pending=pending, skipped_queries=skipped)


def crawl(binary, job, output, options):
    try:
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "LANG") if k in os.environ}
        env["TOKIO_WORKER_THREADS"] = "2"
        proc = subprocess.run(command(binary, job, output, options), stdin=subprocess.DEVNULL, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=options.timeout)
        if not proc.returncode and len(proc.stdout) <= 16 * 1024 * 1024:
            return summary(json.loads(proc.stdout), options)
    except subprocess.TimeoutExpired:
        return {"status": "timeout"}
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    return {"status": "failed"}


def schedule(jobs, options, results, launch, save):
    queue = [i for i, result in enumerate(results) if result["status"] == "pending"]
    busy, active = Counter(), {}
    with ThreadPoolExecutor(max_workers=options.workers) as pool:
        while queue or active:
            while len(active) < options.workers:
                # Skip saturated groups without occupying an idle worker.
                i = next((i for i in queue if busy[jobs[i][0]] < options.per_domain), None)
                if i is None:
                    break
                queue.remove(i)
                results[i] = {"status": "interrupted"}
                save()
                active[pool.submit(launch, i)] = i
                busy[jobs[i][0]] += 1
            for future in wait(active, return_when=FIRST_COMPLETED).done:
                i = active.pop(future)
                busy[jobs[i][0]] -= 1
                results[i] = future.result()
                save()


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Repeated batch state field")
    return obj


def restore(path, fingerprint, count, options):
    with path.open("rb") as source:
        data = source.read(65537)
    if len(data) > 65536:
        raise ValueError("Oversized batch state")
    saved = json.loads(data, object_pairs_hook=unique)
    if (set(saved) != {"batch_sha256", "sites"} or saved["batch_sha256"] != fingerprint
            or not isinstance(saved["sites"], list) or len(saved["sites"]) != count):
        raise ValueError("Changed batch")
    for result in saved["sites"]:
        status = result["status"]
        if status in SIMPLE and set(result) == {"status"}:
            continue
        if status not in ("done", "partial", "limited") or set(result) != {"status", *COUNTS}:
            raise ValueError("Unknown site outcome")
        for key in COUNTS:
            _bounded(result[key], 0, 1000000)
        _bounded(result["pages"], 1, options.max_pages)
        _bounded(result["errors"], 0, result["pages"])
        _bounded(result["pending"], 0, 100)
        if status != "limited" and (result["pending"] or bool(result["errors"]) != (status == "partial")):
            raise ValueError("Invalid completion counts")
    return saved["sites"]


def batch(jobs, options, binary, root, resume):
    binary = binary.resolve(strict=True)
    if not binary.is_file() or (sys.platform == "win32" and binary.suffix.lower() != ".exe"):
        raise ValueError("Expected native executable")
    with binary.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    spec = json.dumps([1, digest, jobs, vars(options)], sort_keys=True).encode()
    fingerprint = hashlib.sha256(spec).hexdigest()
    if not resume:
        root.mkdir(mode=0o700)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected private batch directory")
    lock = root / ".active"
    lock.touch(exist_ok=False)
    try:
        state = root / "batch.json"
        results = (restore(state, fingerprint, len(jobs), options) if resume
                   else [{"status": "pending"} for job in jobs])
        outputs = [root / f"site-{i + 1:03}" for i in range(len(jobs))]
        for output, result in zip(outputs, results):
            if result["status"] == "pending" and (output.exists() or output.is_symlink()):
                raise ValueError("Unclaimed output already exists")

        def save():
            with tempfile.NamedTemporaryFile(dir=root, delete=False) as file:
                file.write(json.dumps(dict(batch_sha256=fingerprint, sites=results)).encode())
                file.flush()
                os.fsync(file.fileno())
            os.replace(file.name, state)
            if os.name == "posix":
                directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)

        def launch(i):
            return crawl(binary, jobs[i], outputs[i], options)

        save()
        schedule(jobs, options, results, launch, save)
        return results
    finally:
        lock.unlink()


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("--live", action="store_true", help="Start native HTTPS crawls")
    cli.add_argument("--dashdom", type=Path)
    cli.add_argument("--output", type=Path)
    cli.add_argument("--resume", action="store_true", help="Run unstarted sites only")
    for key, value in vars(Options()).items():
        cli.add_argument("--" + key.replace("_", "-"), type=int, default=value)
    args = cli.parse_args(argv)
    options = Options(**{key: getattr(args, key) for key in vars(Options())})
    jobs = plan(args.manifest, options)
    if not args.live:
        print(json.dumps(dict(sites=len(jobs), max_documents=len(jobs) * options.max_pages,
                              workers=options.workers, per_domain=options.per_domain)))
        return 0
    if not args.dashdom or not args.output:
        cli.error("--live requires --dashdom and --output")
    results = batch(jobs, options, args.dashdom, args.output.absolute(), args.resume)
    for i, result in enumerate(results, 1):
        print(json.dumps(dict(site=i, **result)))
    return int(any(result["status"] != "done" for result in results))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError, csv.Error, RecursionError):
        sys.exit("Invalid site plan, limits, binary, output directory or batch state")
