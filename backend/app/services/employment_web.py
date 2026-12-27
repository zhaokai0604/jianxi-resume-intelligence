"""Read text from explicitly sourced public HTTPS pages."""

import http.client
import ipaddress
import json
import re
import socket
import ssl
from html.parser import HTMLParser
from time import monotonic
from urllib.parse import quote, urlsplit

from app.services.employment_documents import safe_text

BODY_LIMIT = 640_000
_DENIED_SSRF_NETWORKS = (
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
)


def _is_public_ip(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if not address.is_global or address.is_multicast:
        return False
    if any(address in network for network in _DENIED_SSRF_NETWORKS):
        return False
    if isinstance(address, ipaddress.IPv6Address):
        for embedded in (address.ipv4_mapped, address.sixtofour):
            if embedded is not None and not _is_public_ip(embedded):
                return False
        if address.teredo is not None:
            if not _is_public_ip(address.teredo[0]) or not _is_public_ip(address.teredo[1]):
                return False
    return True


class PageText(HTMLParser):
    IGNORED = {"script", "style", "noscript", "head", "svg", "nav", "footer"}
    BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "td", "section", "article"}

    def __init__(self):
        super().__init__()
        self.skipped = []
        self.title = ""
        self.parts = []
        self.title_open = False
        self.published_at = set()

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            attributes = dict(attrs)
            label = (attributes.get("property") or attributes.get("name") or attributes.get("itemprop") or "").lower()
            if label in {"article:published_time", "datepublished", "pubdate", "publishdate", "publish_date"}:
                self.published_at.add(attributes.get("content") or "")
        if tag in self.IGNORED:
            self.skipped.append(tag)
        if tag in self.BLOCK and not self.skipped:
            self.parts.append("\n")
        if tag == "title":
            self.title_open = True

    def handle_endtag(self, tag):
        if self.skipped and tag == self.skipped[-1]:
            self.skipped.pop()
        if tag in self.BLOCK and not self.skipped:
            self.parts.append("\n")
        if tag == "title":
            self.title_open = False

    def handle_data(self, data):
        if self.title_open:
            self.title += data[:180]
        elif not self.skipped:
            self.parts.append(re.sub(r"\s+", " ", data))


def posting_metadata(html):
    postings = []
    for raw in re.findall(r'<script\b[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.I | re.S):
        try:
            value = json.loads(raw.strip())
        except (ValueError, RecursionError):
            continue
        queue = value if isinstance(value, list) else [value]
        for entry in queue[:25]:
            if not isinstance(entry, dict):
                continue
            graph = entry.get("@graph")
            nodes = [entry, *graph[:25]] if isinstance(graph, list) else [entry]
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                kinds = node.get("@type")
                if "JobPosting" in (kinds if isinstance(kinds, list) else [kinds]):
                    postings.append({key: str(node[key])[:200] for key in ("title", "datePosted", "validThrough")
                                     if isinstance(node.get(key), str)})
    return postings[0] if len(postings) == 1 else None


def fetch_public_page(url):
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.port not in (443, None) or re.search(r"[\x00-\x20\\]", url)):
            return {"status": "invalid_public_url"}
        host = parsed.hostname.encode("idna").decode("ascii")
        if "." not in host:
            return {"status": "invalid_public_url"}
        answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        addresses = [ipaddress.ip_address(entry[4][0]) for entry in answers]
        if not addresses or any(not _is_public_ip(address) for address in addresses):
            return {"status": "invalid_public_url"}
        address = next((entry[4][0] for entry in answers if entry[0] == socket.AF_INET), answers[0][4][0])
        connection = http.client.HTTPSConnection(host, timeout=5, context=ssl.create_default_context())
        # Pin the vetted address while retaining normal hostname/SNI certificate verification.
        connection._create_connection = lambda _endpoint, timeout, source_address: socket.create_connection(
            (address, 443), timeout, source_address
        )
        wire_path = quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~")
        if parsed.query:
            wire_path += "?" + quote(parsed.query, safe="/?%:@!$&'()*+,;=-._~")
        started = monotonic()
        try:
            connection.request("GET", wire_path, headers={"User-Agent": "ZhituResearch/1.0", "Accept": "text/html,text/plain"})
            response = connection.getresponse()
            if response.status != 200 or response.headers.get_content_type() not in {"text/html", "text/plain"}:
                return {"status": "unavailable"}
            chunks = bytearray()
            while len(chunks) < BODY_LIMIT:
                if monotonic() - started > 9:
                    return {"status": "unavailable"}
                chunk = response.read1(min(32_000, BODY_LIMIT - len(chunks)))
                if not chunk:
                    break
                chunks.extend(chunk)
            raw = chunks.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
            posting = None
            published_at = []
            title = host
            if response.headers.get_content_type() == "text/html":
                posting = posting_metadata(raw)
                parser = PageText()
                parser.feed(raw)
                raw = "".join(parser.parts)
                title = parser.title.strip() or host
                published_at = sorted(parser.published_at - {""})
        finally:
            connection.close()
    except (ValueError, LookupError, OSError, http.client.HTTPException):
        return {"status": "unavailable"}
    text = safe_text("\n".join(line.strip() for line in raw.splitlines() if line.strip())).strip()
    if len(text) < 40:
        return {"status": "empty"}
    return {"status": "ok", "title": safe_text(title)[:180], "url": url, "text": text[:5700],
            "job_posting": posting is not None, "posting": posting, "published_at": published_at,
            "truncated": len(chunks) >= BODY_LIMIT or len(text) > 5700}
