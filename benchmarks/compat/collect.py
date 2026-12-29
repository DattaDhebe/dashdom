"""Read a fixed public corpus. The default suite never calls collect()."""

import csv
from http.client import HTTPSConnection, HTTPException
from ipaddress import ip_address
from pathlib import Path
import re
import socket
import ssl
import time
from urllib.parse import quote, urlsplit
from math import isfinite

MANIFEST = Path(__file__).with_name("sites.csv")
AGENT = "DashDOMCompatibility/1.0 (+https://github.com/DattaDhebe/dashdom)"
HTML_LIMIT = 2 * 1024 * 1024
ROBOTS_LIMIT = 512 * 1024


class Unavailable(Exception):
    """A fixed reason code safe to record in public results."""

    def __init__(self, reason, *, phase=None, category=None):
        super().__init__(reason)
        self.phase = phase
        self.category = category


def transport_category(error):
    """Use exception types only. Messages can include addresses and response data."""
    for kind, label in (
        (socket.gaierror, "dns"), (TimeoutError, "timeout"),
        (ssl.SSLCertVerificationError, "certificate"), (ssl.SSLError, "tls"),
        (ConnectionRefusedError, "refused"), (ConnectionResetError, "reset"),
        (HTTPException, "http_protocol"), (UnicodeError, "encoding"),
    ):
        if isinstance(error, kind):
            return label
    return "os_error"


def normalize_path(path):
    # Escaped reserved characters must not acquire wildcard or separator semantics.
    def decode(match):
        ch = chr(int(match[1], 16))
        if ch.isascii() and (ch.isalnum() or ch in "-._~"):
            return ch
        return match[0].upper()

    return re.sub(r"%([0-9a-fA-F]{2})", decode, quote(path, safe="/%:*?+=&;,@!$'()[]"))


def matches(pattern, path):
    """Match a robots prefix, with '*' and a possible final '$', without backtracking."""
    exact = pattern.endswith("$")
    head, *parts = pattern.removesuffix("$").split("*")
    if not path.startswith(head):
        return False
    start, end = len(head), len(path)
    if exact:
        if not parts:
            return start == end
        suffix = parts.pop()
        if not path.endswith(suffix):
            return False
        end -= len(suffix)
        if end < start:
            return False
    for part in parts:
        at = path.find(part, start, end)
        if at == -1:
            return False
        start = at + len(part)
    return True


def robots_delay(body, path):
    """Merge applicable groups. Refuse unclear instructions without a page request."""
    agent = AGENT.partition("/")[0].lower()
    rank, best, rules, in_rules = 0, 0, [], False
    for line in body.decode("utf-8-sig").splitlines():
        name, sep, value = line.partition("#")[0].partition(":")
        name, value = name.strip().lower(), value.strip()
        if not sep:
            continue
        if name == "user-agent":
            if in_rules:
                rank, in_rules = 0, False
            product = value.partition("/")[0].strip().lower()
            if product == "*":
                rank = max(rank, 1)
            elif product and product in agent:
                rank = max(rank, len(product) + 1)
        elif name in {"allow", "disallow", "crawl-delay", "request-rate"}:
            in_rules = True
            if rank:
                best = max(best, rank)
                if value:
                    rules.append((rank, name, value))
    if len(rules) > 8192:
        raise Unavailable("robots_too_many_rules")
    path = normalize_path(path)
    delay, winner = 2, (-1, True)
    for rank, name, value in rules:
        if rank != best:
            continue
        if name in {"allow", "disallow"}:
            if not value.startswith(("/", "*")) or "$" in value[:-1]:
                raise Unavailable("robots_unsupported_pattern")
            pattern = normalize_path(value)
            if matches(pattern, path):
                winner = max(winner, (len(pattern), name == "allow"))
        else:
            if name == "request-rate":
                # Conservatively wait the entire declared window before the only page GET.
                rate = re.fullmatch(r"[1-9][0-9]*\s*/\s*([0-9]+)", value)
                if not rate:
                    raise Unavailable("robots_invalid_delay")
                value = rate[1]
            if not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)", value):
                raise Unavailable("robots_invalid_delay")
            seconds = float(value)
            if not isfinite(seconds) or seconds > 30:
                raise Unavailable("robots_long_delay")
            delay = max(delay, seconds)
    if not winner[1]:
        raise Unavailable("robots_denied")
    return delay


def sites():
    with MANIFEST.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    hosts = set()
    for row in rows:
        url = urlsplit(row["url"])
        host = url.hostname or ""
        if (url.scheme != "https" or url.netloc != host or host in hosts
                or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host)
                or not url.path.startswith("/") or url.query or url.fragment
                or not all(row.values())):
            raise ValueError(f"Invalid or repeated case for {host}")
        hosts.add(host)
        row["id"] = host
    if len(hosts) != 100:
        raise ValueError("Expected 100 distinct public site candidates")
    return rows


def resolve(host):
    answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    for _, _, _, _, addr in answers:
        ip = ip_address(addr[0])
        if (not ip.is_global or ip.is_multicast or
                (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))):
            raise Unavailable("non_public_address")
    if not answers:
        raise Unavailable("no_addresses")
    return answers[0][4][0]


def get(host, address, path, language, limit):
    # Keep TLS hostname verification, SNI and the Host header on the original
    # domain. Connect only to the numeric address checked above. No redirects.
    connection = HTTPSConnection(host, timeout=10)
    connection._create_connection = lambda *args, **kw: socket.create_connection((address, 443), timeout=10)
    try:
        connection.request("GET", path, headers={
            "User-Agent": AGENT, "Accept-Language": language, "Accept-Encoding": "identity",
        })
        response = connection.getresponse()
        if response.status != 200:
            return response.status, None, None
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise Unavailable("encoded_response")
        body = response.read(limit + 1)
        if len(body) > limit:
            raise Unavailable("response_too_large")
        mime = response.headers.get_content_type()
        charset = response.headers.get_content_charset()
        if charset and re.fullmatch("[a-z0-9._-]{1,40}", charset):
            mime += "; charset=" + charset
        return 200, mime, body
    finally:
        connection.close()


def collect(row):
    url = urlsplit(row["url"])
    phase = "resolve"
    try:
        host = url.hostname
        address = resolve(host)
        phase = "robots"
        status, mime, body = get(host, address, "/robots.txt", row["language"], ROBOTS_LIMIT)
        delay = 2
        if status == 200:
            if mime.split(";")[0] != "text/plain":
                raise Unavailable("robots_not_plain_text")
            delay = robots_delay(body, url.path)
        elif status not in (404, 410):
            raise Unavailable(f"robots_http_{status}")
        time.sleep(delay)
        phase = "document"
        status, mime, body = get(host, address, quote(url.path, safe="/%"), row["language"], HTML_LIMIT)
    except (OSError, HTTPException, UnicodeError) as error:
        raise Unavailable("transport_or_encoding_error", phase=phase,
                          category=transport_category(error)) from None
    if status != 200:
        raise Unavailable(f"document_http_{status}")
    if mime.split(";")[0] != "text/html":
        raise Unavailable("not_html")
    return mime, body
