"""Where the Scout Agent reads: the source list, one careful fetch, and feeds and pages
read into items (`docs/scout-agent.md`).

Everything fetched is untrusted. `fetch` takes https on port 443 only, checks
every address a host resolves to before it connects **to that address** (so a
name cannot answer once for the check and again for the connection), checks
again after each redirect, and is bounded in size and time. Feeds are parsed
with no entity declarations. What leaves here is short plain text.

Pure but for `fetch`, which blocks: executor only.
"""

from __future__ import annotations

import calendar
import datetime
import email.utils
import hashlib
import html
import http.client
import ipaddress
import itertools
import re
import socket
import ssl
import threading
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from xml.parsers import expat

from . import scouting

KINDS = ("feed", "page")

#: The list a first run starts from. Each was read on 26 Dec 2026: a feed that
#: answered with entries, or a page with no feed, which is compared with the
#: links it held before.
DEFAULT_SOURCES = (
    ("claude-code", "Claude Code releases",
     "https://github.com/anthropics/claude-code/releases.atom", "feed"),
    ("codex", "Codex releases",
     "https://github.com/openai/codex/releases.atom", "feed"),
    ("crush", "Crush releases",
     "https://github.com/charmbracelet/crush/releases.atom", "feed"),
    ("openai", "OpenAI news", "https://openai.com/news/rss.xml", "feed"),
    ("simon-willison", "Simon Willison",
     "https://simonwillison.net/atom/everything/", "feed"),
    ("latent-space", "Latent Space", "https://www.latent.space/feed", "feed"),
    ("linear", "Linear changelog",
     "https://linear.app/rss/changelog.xml", "feed"),
    ("langchain-video", "LangChain on YouTube",
     "https://www.youtube.com/feeds/videos.xml"
     "?channel_id=UCC-lyoTfSrcJzA1ab3APAgw", "feed"),
    ("ai-engineer-video", "AI Engineer on YouTube",
     "https://www.youtube.com/feeds/videos.xml"
     "?channel_id=UCLKPca3kwwd-B59HNr-_lvA", "feed"),
    ("claude-blog", "Claude blog", "https://claude.dev/blog", "page"),
    ("anthropic", "Anthropic news", "https://www.anthropic.com/news", "page"),
    ("warp-blog", "Warp blog", "https://www.warp.dev/blog", "page"),
)

MAX_SOURCES = 60
MAX_BYTES = 4 * 1024 * 1024
MAX_REDIRECTS = 4
CONNECT_SECONDS = 10
TOTAL_SECONDS = 25
USER_AGENT = "Mozilla/5.0 (compatible; feed-reader)"

MAX_TITLE = 200
MAX_SUMMARY = 300
#: How far back a dated item still counts as new, and the most one source and
#: one day may bring.
FRESH_SECONDS = 14 * 86400
MAX_PER_SOURCE = 8
MAX_ITEMS = 60
#: A page's link needs this many letters to be a headline, not a menu word.
MIN_LINK_WORDS = 16
MAX_PAGE_LINKS = 80
#: The items remembered per source; only the newest this many are looked at.
MAX_SEEN = 400
MAX_READ = 120

_ID_RE = re.compile(r"[^a-z0-9]+")
_CHANNEL_RE = re.compile(r"\bchannel/(UC[A-Za-z0-9_-]{22})\b"
                         r"|channel_id=(UC[A-Za-z0-9_-]{22})\b")
_OWN_CHANNEL_RE = re.compile(r'"externalId":"(UC[A-Za-z0-9_-]{22})()"')
#: `[^<>]`, never `[^>]`: a text of nothing but `<` is then read once, not
#: once per character, and a regex holds every other thread of the daemon.
_TAG_RE = re.compile(r"<[^<>]*>")
#: The most of one untrusted text looked at, before any pattern runs on it.
MAX_RAW = 8000
MAX_PARTS = 200
MAX_ENTRIES = 3000
MAX_ELEMENTS = 300_000


class Unreadable(Exception):
    """Why a source could not be read, in words."""


# --- text ----------------------------------------------------------------

def plain(value, limit: int) -> str:
    """Untrusted text as one short plain line: no tags, no control or
    direction characters."""
    text = html.unescape(_TAG_RE.sub(" ", html.unescape(
        str(value or "")[:MAX_RAW])))
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    return " ".join(text.split())[:limit].rstrip()


def link(value, base: str = "") -> str:
    """An http(s) link a scouting run may read, else `""`."""
    url = str(value or "").strip()
    try:
        url = urljoin(base, url) if base else url
        url = url.split("#", 1)[0]
    except ValueError:
        return ""
    return "" if scouting.url_refusal(url) else url


def source_id(title: str, taken=()) -> str:
    base = _ID_RE.sub("-", str(title or "").lower()).strip("-")[:28] or "source"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    return out


def defaults() -> list:
    return [{"id": i, "title": t, "url": u, "kind": k}
            for i, t, u, k in DEFAULT_SOURCES]


def clean_sources(raw) -> list:
    """The stored list, each entry checked; an odd one is dropped."""
    out, taken = [], set()
    for item in raw if isinstance(raw, list) else ():
        if not isinstance(item, dict):
            continue
        ident, url = str(item.get("id") or ""), str(item.get("url") or "")
        if (not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", ident)
                or ident in taken or item.get("kind") not in KINDS
                or scouting.url_refusal(url)
                or not url.startswith("https://")):
            continue
        taken.add(ident)
        out.append({"id": ident, "url": url, "kind": item["kind"],
                    "title": plain(item.get("title"), 80) or ident})
    return out[:MAX_SOURCES]


# --- the fetch -------------------------------------------------------------

#: IPv6 forms that carry an IPv4 address, and count as public themselves.
_MAPPED = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("::/96"))


def public_address(host: str) -> tuple:
    """`(family, address)` of `host`, refused when **any** address it has is
    not a public one."""
    try:
        found = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Unreadable("its address could not be found") from None
    if not found:
        raise Unreadable("its address could not be found")
    for _family, _type, _proto, _name, address in found:
        try:
            ip = ipaddress.ip_address(str(address[0]).split("%", 1)[0])
        except ValueError:
            raise Unreadable("its address is not a public one") from None
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast or any(
                ip in net for net in _MAPPED if net.version == ip.version):
            raise Unreadable("its address is not a public one")
    return found[0][0], str(found[0][4][0])


class _Pinned(http.client.HTTPSConnection):
    """HTTPS to one checked address, the certificate still the host's."""

    def __init__(self, host: str, address: str):
        super().__init__(host, 443, timeout=CONNECT_SECONDS,
                         context=ssl.create_default_context())
        self._address = address
        self.held = None
        self.over = False

    def cut(self) -> None:
        """End the connection from another thread: whatever waits returns."""
        self.over = True
        if self.held is not None:
            try:
                socket.socket.shutdown(self.held, socket.SHUT_RDWR)
            except OSError:
                pass

    def connect(self) -> None:
        raw = self.held = socket.create_connection(
            (self._address, 443), self.timeout)
        try:
            self.sock = self.held = self._context.wrap_socket(
                raw, server_hostname=self.host,
                do_handshake_on_connect=False)
            # The cut may have come while there was no socket to cut.
            if self.over:
                raise TimeoutError
            self.sock.do_handshake()
        except BaseException:
            raw.close()
            raise


def fetch(url: str) -> tuple:
    """`(bytes, final_url)` of an https page. Raises `Unreadable`."""
    deadline = time.monotonic() + TOTAL_SECONDS
    for _hop in range(MAX_REDIRECTS + 1):
        refusal = scouting.url_refusal(url)
        parts = urlsplit(url) if not refusal else None
        if parts is None or parts.scheme != "https" \
                or parts.port not in (None, 443):
            raise Unreadable("only ordinary https links are read")
        _family, address = public_address(parts.hostname or "")
        left = deadline - time.monotonic()
        if left <= 0:
            raise Unreadable("it was too slow")
        path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        conn = _Pinned(parts.hostname or "", address)
        conn.timeout = min(CONNECT_SECONDS, left)
        # A socket's own timeout starts again with every byte, so a server
        # that drips is ended from outside.
        timer = threading.Timer(left, conn.cut)
        timer.daemon = True
        timer.start()
        try:
            conn.request("GET", path, headers={
                "User-Agent": USER_AGENT, "Accept-Encoding": "identity",
                "Accept": "application/atom+xml, application/rss+xml, "
                          "text/html;q=0.8, */*;q=0.5"})
            reply = conn.getresponse()
            if reply.status in (301, 302, 303, 307, 308):
                url = urljoin(url, reply.getheader("Location") or "")
                continue
            if reply.status != 200:
                raise Unreadable(f"it answered {reply.status}")
            data = bytearray()
            while chunk := reply.read1(65536):
                data += chunk
                if len(data) > MAX_BYTES:
                    raise Unreadable("it is too large")
                if time.monotonic() > deadline:
                    raise Unreadable("it was too slow")
            if time.monotonic() > deadline:
                raise Unreadable("it was too slow")
            return bytes(data), url
        except (OSError, http.client.HTTPException, ValueError):
            raise Unreadable("it did not answer") from None
        finally:
            timer.cancel()
            conn.close()
    raise Unreadable("it redirects too often")


# --- a feed -----------------------------------------------------------------

def _local(tag) -> str:
    return str(tag).rsplit(":", 1)[-1].lower()


def _tree(data: bytes):
    """The feed's elements, named as written ("media:title").

    Never `ET.fromstring`: it writes the whole namespace into every name, and
    a declared default into every element, so a small feed with one long
    namespace could take all the memory there is."""
    builder, count = ET.TreeBuilder(), itertools.count(1)

    def start(tag, attrs):
        if next(count) > MAX_ELEMENTS:
            raise Unreadable("its feed is too large")
        builder.start(tag, attrs)

    def doctype(_name, _system, _public, has_internal_subset):
        if has_internal_subset:
            raise Unreadable("its feed is not one Dark Army reads")

    parser = expat.ParserCreate()
    parser.buffer_text = True
    parser.StartElementHandler = start
    parser.EndElementHandler = builder.end
    parser.CharacterDataHandler = builder.data
    parser.StartDoctypeDeclHandler = doctype
    parser.Parse(data, True)
    return builder.close()


def _when(text) -> float:
    """An RSS or Atom date as epoch seconds, 0 when it says none."""
    raw = str(text or "").strip()
    if not raw:
        return 0.0
    try:
        stamp = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return (stamp.timestamp() if stamp.tzinfo
                else float(calendar.timegm(stamp.timetuple())))
    except (ValueError, OverflowError):
        pass
    try:
        return email.utils.parsedate_to_datetime(raw).timestamp()
    except (TypeError, ValueError, IndexError, OverflowError):
        return 0.0


def looks_like_feed(data: bytes) -> bool:
    head = data[:2048].lower()
    return any(mark in head for mark in (b"<rss", b"<feed", b"<rdf:rdf"))


def _text(node, limit: int) -> str:
    """A node's words, from a bounded number of its parts."""
    return plain("".join(itertools.islice(node.itertext(), MAX_PARTS)), limit)


def parse_feed(data: bytes, base: str = "") -> list:
    """The items of an RSS, RDF or Atom feed, newest first."""
    if b"\x00" in data or b"<!ENTITY" in data:
        raise Unreadable("its feed is not one Dark Army reads")
    try:
        root = _tree(data)
    except (expat.ExpatError, ValueError, LookupError, RecursionError):
        raise Unreadable("its feed is broken") from None
    out = []
    for node in itertools.islice(
            (n for n in root.iter() if _local(n.tag) in ("item", "entry")),
            MAX_ENTRIES):
        got = {"title": "", "url": "", "at": 0.0, "summary": ""}
        # Its own children only: a nested item is never read twice.
        for child in itertools.islice(node, MAX_PARTS):
            name = _local(child.tag)
            if name == "title" and not got["title"]:
                got["title"] = _text(child, MAX_TITLE)
            elif name == "link" and (
                    not got["url"] or child.get("rel") == "alternate"):
                if child.get("rel") in (None, "alternate"):
                    got["url"] = link(child.get("href") or child.text,
                                      base) or got["url"]
            elif name in ("published", "pubdate", "date"):
                got["at"] = got["at"] or _when(child.text)
            elif name == "updated" and not got["at"]:
                got["at"] = _when(child.text)
            elif name in ("description", "summary", "content") \
                    and not got["summary"]:
                got["summary"] = _text(child, MAX_SUMMARY)
        if got["title"] and got["url"]:
            out.append(got)
    out.sort(key=lambda i: i["at"], reverse=True)
    return out[:MAX_READ]


# --- a page with no feed -------------------------------------------------------

class _Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.feeds, self._open = [], [], None

    def handle_starttag(self, tag, attrs):
        got = dict(attrs)
        if tag == "a" and got.get("href"):
            self._open = [got["href"], []]
        elif tag == "link" and "alternate" in str(got.get("rel") or "") \
                and str(got.get("type") or "") in (
                    "application/rss+xml", "application/atom+xml"):
            self.feeds.append(str(got.get("href") or ""))

    def handle_data(self, data):
        if self._open is not None:
            self._open[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._open is not None:
            self.links.append((self._open[0], " ".join(self._open[1])))
            self._open = None


def _read_links(data: bytes) -> _Links:
    reader = _Links()
    try:
        reader.feed(data.decode("utf-8", "replace"))
    except (AssertionError, ValueError):
        pass
    return reader


def feed_of_page(data: bytes, base: str) -> str:
    """The feed an HTML page names for itself, or a YouTube channel's."""
    host = (urlsplit(base).hostname or "").lower()
    if host in ("youtube.com", "www.youtube.com"):
        text = data.decode("utf-8", "replace")
        # The page's own id first: it links to other channels too.
        hit = (_CHANNEL_RE.search(base) or _OWN_CHANNEL_RE.search(text)
               or _CHANNEL_RE.search(text))
        if hit:
            return ("https://www.youtube.com/feeds/videos.xml?channel_id="
                    + (hit.group(1) or hit.group(2)))
    for raw in _read_links(data).feeds:
        url = link(raw, base)
        if url.startswith("https://"):
            return url
    return ""


def parse_page(data: bytes, base: str) -> list:
    """The headlines a page links to on its own site, below itself."""
    here = urlsplit(base)
    root = (here.path or "/").rstrip("/") + "/"
    out, seen = [], set()
    for raw, words in _read_links(data).links:
        url, title = link(raw, base), plain(words, MAX_TITLE)
        parts = urlsplit(url) if url else None
        if (parts is None or parts.hostname != here.hostname
                or not parts.path.startswith(root)
                or parts.path.rstrip("/") + "/" == root
                or len(title) < MIN_LINK_WORDS or url in seen):
            continue
        seen.add(url)
        out.append({"title": title, "url": url, "at": 0.0, "summary": ""})
        if len(out) >= MAX_PAGE_LINKS:
            break
    return out


def releases_feed(url: str) -> str:
    """A GitHub repository's own release feed, else `""`."""
    repo = scouting.github_repo(url)
    return f"https://github.com/{repo}/releases.atom" if repo else ""


def discover(url: str, title: str = "", taken=(), get=None) -> dict:
    """The source a pasted link becomes: a repository's releases, the feed
    itself, the feed a page names, or the page. Raises `Unreadable`."""
    get = get or fetch
    refusal = scouting.url_refusal(url)
    if refusal:
        raise Unreadable(refusal)
    url = releases_feed(url) or url
    data, final = get(url)
    kind = "feed"
    if looks_like_feed(data):
        items = parse_feed(data, final)
    else:
        named = feed_of_page(data, final)
        items = []
        if named:
            try:
                inner, inner_url = get(named)
                items, final = parse_feed(inner, inner_url), named
            except Unreadable:
                items = []
        if not items:
            kind, items = "page", parse_page(data, final)
            if not items:
                raise Unreadable("no feed and no headlines were found there")
    words = plain(title, 80) or (urlsplit(final).hostname or "source")
    return {"id": source_id(words, taken), "title": words, "url": final,
            "kind": kind}


# --- what is new ----------------------------------------------------------------

def mark(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8", "replace")).hexdigest()[:12]


def fresh(kind: str, items: list, seen, now: float) -> tuple:
    """`(new items, the marks to remember)`. `seen` is None on a source's
    first look: its dated items of the last days are new, and a page with no
    dates only sets what the next look is compared with."""
    first, before = seen is None, list(seen or ())
    known = set(before)
    new = []
    for item in items:
        if mark(item["url"]) in known:
            continue
        if item["at"]:
            if now - item["at"] > FRESH_SECONDS:
                continue
        elif first:
            continue
        new.append(item)
    marks = [mark(i["url"]) for i in items]
    held = set(marks)
    return (new[:MAX_PER_SOURCE],
            (marks + [m for m in before if m not in held])[:MAX_SEEN])


def look(source: dict, seen, now: float, get=None) -> tuple:
    """One source read now: `(new items, marks)`. Raises `Unreadable`."""
    data, final = (get or fetch)(source["url"])
    items = (parse_feed(data, final) if source["kind"] == "feed"
             else parse_page(data, final))
    if not items:
        raise Unreadable("nothing was found there")
    return fresh(source["kind"], items, seen, now)
