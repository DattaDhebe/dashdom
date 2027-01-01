"""Explain the local timetable fixture without starting any browsers or servers."""

import argparse
from html import escape
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_blob_reads import DATA, EXPECTED

CHART = ROOT / "assets/timetable-bytes.svg"


def render():
    record = DATA["binary"][2]
    marker, flags, hour, minute, platform = record[:5]
    title, checksum = record[5:-1], record[-1]
    if (marker, flags) != (255, 0) or sum(record[:-1]) % 256 != checksum:
        raise ValueError("Invalid timetable marker, flags or checksum")
    fields = (title.decode("utf-8"), f"{hour}:{minute}", str(platform))
    answer = " / ".join(fields)
    if (DATA["text"][2] != "|".join(fields).encode()
            or any(EXPECTED[kind]["scripted"] != [answer] for kind in ("binary", "text"))):
        raise ValueError("The binary fields must reproduce both expected timetable reads")

    # Two hand-drawn characters keep the destination legible without CJK fonts.
    if not fields[0].startswith("京都 "):
        raise ValueError("Update the destination lettering for the new fixture")
    title_hex = " ".join(piece.hex().upper() for piece in (title[:3], title[3:6], title[6:7], title[7:]))
    replacement = "\ufffd".encode()
    round_trip = record.decode("utf-8", errors="replace").encode()
    if round_trip != replacement + record[1:-1] + replacement:
        raise ValueError("The illustration expects replacement at the two ends of the record")
    substituted = replacement.hex(" ").upper()

    parts = [f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 736 448" role="img" aria-labelledby="title desc">
<title id="title">Reading a {len(record)}-byte local timetable</title>
<desc id="desc">The marker is 0x{marker:02X} and the flags byte is NUL. Hex {hour:02X}, {minute:02X} and {platform:02X} give the hour, minute and platform.
Only the title uses UTF-8. The sum of the first {len(record)-1} bytes modulo 256 matches the final byte, 0x{checksum:02X}.
The result is {escape(answer)}. Decoding the whole record as UTF-8 with replacement and encoding it again
changes both end bytes to {substituted} each, producing {len(round_trip)} bytes.</desc>
<style>
:root{{--paper:#faf6eb;--ink:#0b343a;--muted:#405e61;--track:#adc6c1;--pass:#067164;
       --warning:#9c3d15;--ticket:#0a3c40;--text:#fff6e2;--lamp:#81ead3}}
@media (prefers-color-scheme:dark){{
  :root{{--paper:#092f35;--ink:#fff6e2;--muted:#bfd9d6;--track:#4d7779;--pass:#81ead3;
         --warning:#ffaf65;--ticket:#b4efdc;--text:#083239;--lamp:#075e54}}
}}
text{{font:26px Arial,"Liberation Sans",sans-serif;fill:var(--muted)}}
.strong{{font-weight:bold;fill:var(--ink)}}
.hex{{font:bold 29px Consolas,"Liberation Mono",monospace;fill:var(--ink)}}
.edge{{fill:var(--warning)}}
.ok{{fill:var(--pass)}}
.ticket{{font-size:41px;font-weight:bold;fill:var(--text)}}
@media screen and (prefers-reduced-motion:no-preference){{
  .pulse{{animation:read 7s ease-in-out infinite}}
  .second{{animation-delay:1.8s}}
  .arrive{{animation:arrive 7s ease-in-out 3.6s infinite}}
  @keyframes read{{
    0%,27%,100%{{opacity:0}}
    4%,23%{{opacity:1}}
    0%{{transform:translateX(0)}}
    27%,100%{{transform:translateX(666px)}}
  }}
  @keyframes arrive{{0%,28%,100%{{opacity:0}} 6%,18%{{opacity:1}}}}
}}
</style>
<rect width="736" height="448" rx="22" fill="var(--paper)"/>
<text class="strong" x="28" y="45" style="font-size:34px">Local timetable</text>
<text class="strong" x="708" y="44" text-anchor="end">{len(record)} bytes in hex</text>
<path d="M32 150H704M32 250H704" stroke="var(--track)" stroke-width="3" stroke-linecap="round"/>
<g text-anchor="middle">"""]
    for i, (x, label, byte) in enumerate(zip((78, 218, 352, 490, 650),
                                            ("Marker", "NUL", "Hour", "Minute", "Platform"),
                                            record[:5], strict=True)):
        color = " edge" if i == 0 else ""
        parts.append(f'  <text x="{x}" y="91">{label}</text>\n'
                     f'  <text x="{x}" y="133" class="hex{color}" style="font-size:38px">{byte:02X}</text>')
    parts.append(f"""</g>
<text x="30" y="190">UTF-8 title · {len(title)} bytes</text>
<text x="30" y="232" class="hex">{title_hex}</text>
<text x="644" y="190" text-anchor="middle">Checksum</text>
<text x="642" y="232" text-anchor="end" class="hex edge" style="font-size:38px">{checksum:02X}</text>
<path d="M657 219l7 7 15-17" stroke="var(--pass)" stroke-width="5" fill="none" stroke-linejoin="round" stroke-linecap="round"/>
<g fill="var(--pass)" aria-hidden="true">
  <circle class="pulse" opacity="0" cx="35" cy="150" r="7"/>
  <circle class="pulse second" opacity="0" cx="35" cy="250" r="7"/>
</g>
<path fill="var(--ticket)" d="M28 270H708V301a12 12 0 0 0 0 24V356H28V325a12 12 0 0 0 0-24Z"/>
<path d="M127 276V350" stroke="var(--lamp)" stroke-width="2" stroke-dasharray="6 6"/>
<g transform="translate(61 284)" fill="none" stroke="var(--lamp)" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round">
  <rect x="2" y="3" width="40" height="43" rx="9"/>
  <path d="M3 13H41M3 29H41M22 13V29M12 46L4 55M32 46L40 55M9 52H35"/>
  <path d="M12 38h1M31 38h1" stroke-width="5"/>
  <path class="arrive" opacity="0" d="M12 38h1M31 38h1" stroke-width="11"/>
</g>
<g transform="translate(175 293) scale(1.25)" stroke="var(--text)" fill="none" stroke-width="2.5" stroke-linejoin="round" aria-label="京都">
  <path d="M16 1V6M1 6H31M7 10H25V18H7ZM16 18V28Q16 30 14 30H10M10 22L3 29M22 22L29 29"/>
  <path transform="translate(34 0)" d="M2 6H15M9 1V12M1 12H19M18 2Q12 14 1 20M6 30V17H16V30M6 22H16M6 28H16M21 31V3H30L26 13Q31 18 30 22Q29 26 24 25"/>
</g>
<text class="ticket" x="270" y="327">{escape(answer.removeprefix("京都 "))}</text>
<text x="28" y="397" class="strong">Decode and re-encode as UTF-8</text>
<text x="708" y="397" class="strong edge" text-anchor="end">{len(record)} → {len(round_trip)} bytes</text>
<text x="28" y="431"><tspan class="hex edge">{marker:02X}</tspan> and <tspan class="hex edge">{checksum:02X}</tspan> each become <tspan class="hex edge">{substituted}</tspan>.</text>
</svg>""")
    return "\n".join(parts) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the saved diagram without rewriting it")
    args = parser.parse_args()
    chart = render()
    if args.check:
        if not CHART.exists() or CHART.read_text(encoding="utf-8") != chart:
            parser.error("Regenerate assets/timetable-bytes.svg with scripts/render_timetable_bytes.py")
    else:
        CHART.write_text(chart, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
