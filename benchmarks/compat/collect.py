"""Read a fixed public corpus. The default suite never calls collect()."""

import csv
from http.client import HTTPSConnection, HTTPException
from ipaddress import ip_address
from pathlib import Path
import re
import socket
import time
from urllib.parse import quote, urlsplit
from urllib.robotparser import RobotFileParser

MANIFEST = Path(__file__).with_name("sites.csv")
AGENT = "DashDOMCompatibility/1.0 (+https://github.com/DattaDhebe/dashdom)"
HTML_LIMIT = 2 * 1024 * 1024
ROBOTS_LIMIT = 512 * 1024


class Unavailable(Exception):
    """A fixed reason code safe to record in public results."""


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
    try:
        host = url.hostname
        address = resolve(host)
        status, mime, body = get(host, address, "/robots.txt", row["language"], ROBOTS_LIMIT)
        delay = 2
        if status == 200:
            if mime.split(";")[0] != "text/plain":
                raise Unavailable("robots_not_plain_text")
            lines = body.decode("utf-8-sig").splitlines()
            # robotparser's pattern support varies across Python versions.
            # Skip ambiguous sites instead of guessing that a wildcard allows us.
            for line in lines:
                name, _, value = line.partition("#")[0].partition(":")
                if name.strip().lower() in ("allow", "disallow") and ("*" in value or "$" in value):
                    raise Unavailable("robots_unsupported_pattern")
            rules = RobotFileParser()
            rules.parse(lines)
            if not rules.can_fetch(AGENT, row["url"]):
                raise Unavailable("robots_denied")
            delay = max(delay, rules.crawl_delay(AGENT) or 0)
            rate = rules.request_rate(AGENT)
            if rate:
                delay = max(delay, rate.seconds)
            if delay > 30:
                raise Unavailable("robots_long_delay")
        elif status not in (404, 410):
            raise Unavailable(f"robots_http_{status}")
        time.sleep(delay)
        status, mime, body = get(host, address, quote(url.path, safe="/%"), row["language"], HTML_LIMIT)
    except (OSError, HTTPException, UnicodeError) as error:
        raise Unavailable("transport_or_encoding_error") from error
    if status != 200:
        raise Unavailable(f"document_http_{status}")
    if mime.split(";")[0] != "text/html":
        raise Unavailable("not_html")
    return mime, body
