"""Render the two 500-tab working-set traces after verifying their saved reports."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scale

REPORTS = Path(__file__).resolve().parents[2] / "docs/results/page-startup"
LABELS = ("Startup", "Open", "Check", "Revisit", "Close", "Reopen", "Release")


def observations():
    digest = json.loads((REPORTS / "overall.json").read_bytes())["run"]["builds"]["candidate"]["sha256"]
    for name, limit, flags in (("static", 512, []), ("scripted", 1024, ["--javascript"])):
        path = REPORTS / f"{name}-500.json"
        plan = scale.plan(scale.options(["--sha256", digest, "--sessions", "500",
                                         "--max-rss-mib", str(limit), "--check", str(path), *flags]))
        report = json.loads(path.read_bytes(), object_pairs_hook=scale.unique)
        scale.verify(report, plan)
        scale.require((report["system"], report["architecture"]) == ("Windows", "AMD64"), "Wrong host")
        memory = report["sampled_worker_rss_bytes"]
        yield [memory[phase] / 2**20 for phase in ("startup", *scale.phases(plan["javascript"]))]


def chart():
    rows = list(zip(*observations(), strict=True))
    largest = max(max(pair) for pair in rows)
    parts = ['''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 536 414" role="img" aria-labelledby="title desc">
<title id="title">Working memory across 20 workers with 500 tabs</title>
<desc id="desc">Seven separate Windows working set samples in MiB per trial. Each pair shows scripts off above and JavaScript on below. Both peaks occurred on revisit.</desc>
<style>
text{font:18.5px system-ui,sans-serif;fill:#163950;font-variant-numeric:tabular-nums}
.heading{font-size:23px;font-weight:650}.label{font-weight:550}
.bg{fill:#f6f9fc}.off{fill:#21748a}.on{fill:#c3521a}
@media(prefers-color-scheme:dark){.bg{fill:#101e2c}text{fill:#e4f2f9}.off{fill:#67cdd7}.on{fill:#ff9c5c}}
@media(prefers-reduced-motion:no-preference){
  .bars{transform-origin:124px 0;animation:expand .58s cubic-bezier(.2,.7,.2,1) backwards}
  @keyframes expand{from{transform:scaleX(0)}to{transform:scaleX(1)}}
}
</style>
<rect class="bg" width="536" height="414" rx="16"/>
<text x="18" y="30" class="heading">500 tabs · working memory in MiB</text>
<rect class="off" x="18" y="49" width="22" height="9" rx="2"/>
<text x="48" y="59">Scripts off</text>
<rect class="on" x="184" y="49" width="22" height="9" rx="2"/>
<text x="214" y="59">JavaScript on</text>''']
    for i, (label, pair) in enumerate(zip(LABELS, rows, strict=True)):
        y = 86 + 46 * i
        parts.append(f'<text x="18" y="{y+13}" class="label">{label}</text>')
        for pos, (value, style) in enumerate(zip(pair, ("off", "on"), strict=True)):
            width = 336 * value / largest
            top = y - 6 + pos * 18
            parts.append(f'<rect x="124" y="{top}" width="{width:.2f}" height="11" rx="2" '
                         f'class="bars {style}" style="animation-delay:{i*110}ms"/>')
            parts.append(f'<text x="{131+width:.2f}" y="{top+11}">{value:.1f}</text>')
    return "\n".join([*parts, "</svg>", ""])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target = REPORTS / "working-set.svg"
    data = chart().encode()
    if args.check:
        if target.read_bytes() != data:
            sys.exit("The archived chart differs from the verified reports.")
    else:
        target.write_bytes(data)
