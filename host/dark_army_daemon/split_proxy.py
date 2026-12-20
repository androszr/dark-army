"""Split traffic: the loopback proxy that sends a Claude session's quick
background turns to the local model and everything else to Anthropic
(`docs/local-model.md`, *Split traffic*).

A session launched with `ANTHROPIC_BASE_URL` pointing here sends the person's
own Claude login (an OAuth bearer) to this listener, as it would to
Anthropic. The proxy reads each request's JSON `model` and forwards it:

* the split model (an installed Ollama tag) -> Ollama, with `Authorization`,
  `x-api-key` and `cookie` **removed** and Ollama's documented bearer set, so
  the person's login never reaches Ollama;
* anything else -> `https://api.anthropic.com`, headers untouched but `Host`
  and the hop-by-hop ones.

The response is piped back verbatim (SSE and chunked framing kept), one
request per connection (`Connection: close` on both legs). Both upstreams are
**constants in code**: no preference, payload or environment chooses a place to
send a conversation, and the Anthropic leg never goes through an environment
proxy. The proxy holds no credential of its own and never logs a header or a
body, only the route, the status and the duration.

Stdlib only (the bundle is py2app). Runs on the daemon's loop.
"""

import asyncio
import json
import logging
import os
import re
import ssl
import time
import urllib.parse
from typing import Callable, Optional

from . import local_models

logger = logging.getLogger(__name__)

SPLIT_HOST = "127.0.0.1"
SPLIT_PORT = 19877
SPLIT_URL = f"http://{SPLIT_HOST}:{SPLIT_PORT}"
ANTHROPIC_UPSTREAM = "https://api.anthropic.com"

#: `off` sends everything to Anthropic (the default), `background` sends Claude
#: Code's Haiku-class turns to the local model, `helpers` also the Agent
#: tool's helpers.
MODES = ("off", "background", "helpers")
DEFAULT_SPLIT_MODEL = "qwen3.8:27b"

MAX_HEAD_BYTES = 64 * 1024
MAX_BODY_BYTES = 32 * 1024 * 1024
HEAD_TIMEOUT_SECONDS = 30.0
BODY_TIMEOUT_SECONDS = 120.0
CONNECT_TIMEOUT_SECONDS = 30.0
#: A cold local model can think for minutes before its first byte.
IDLE_TIMEOUT_SECONDS = 900.0

_HOP_BY_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "proxy-connection", "te", "trailer", "trailers", "transfer-encoding",
    "upgrade", "expect",
})
_CREDENTIALS = frozenset({"authorization", "x-api-key"})
#: Dropped on both legs: the proxy has no use for a browser's cookie.
_ALWAYS_DROPPED = frozenset({"cookie"})
_BROWSER_MARKERS = ("sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest")
_NO_PROXY_HOSTS = "127.0.0.1,localhost,::1"
#: Bodies over this are parsed for their model off the loop.
INLINE_PARSE_BYTES = 1024 * 1024
MAX_CONCURRENT = 16
_TOKEN_RE = re.compile(r"\A[!#$%&'*+.^_`|~0-9A-Za-z-]+\Z")
_REQUEST_LINE_RE = re.compile(r"\A([A-Z]{3,10}) (/\S*) HTTP/1\.[01]\Z")


def valid_mode(mode) -> str:
    """`mode` when it is one of `MODES`, else `off`."""
    return mode if isinstance(mode, str) and mode in MODES else "off"


def route_for(model, split_model) -> str:
    """`local` only when the request's model is exactly the split model (a
    well-formed Ollama tag), else `anthropic`. A name the proxy does not
    recognise always goes to Anthropic, never the other way round."""
    if not isinstance(model, str) or not isinstance(split_model, str):
        return "anthropic"
    if not split_model or model != split_model:
        return "anthropic"
    if local_models.LOCAL_TAG_RE.fullmatch(model) is None:
        return "anthropic"
    return "local"


def _no_proxy(environ) -> list:
    """`NO_PROXY` and `no_proxy` words that keep the loopback out of any
    proxy the caller's environment names, appended to what is already there
    (never replacing it), so the bearer cannot be routed away from here."""
    out = []
    for key in ("NO_PROXY", "no_proxy"):
        existing = str((environ or {}).get(key) or "").strip().strip(",")
        value = f"{existing},{_NO_PROXY_HOSTS}" if existing else _NO_PROXY_HOSTS
        out.append(f"{key}={value}")
    return out


def env_pairs(mode, model, environ=None) -> list:
    """The `KEY=value` words that lead a split launch
    (`dispatch.split_argv`), `[]` while the mode is off or no model is
    chosen. Claude Code sends its Haiku-class turns under
    `ANTHROPIC_DEFAULT_HAIKU_MODEL` and the Agent tool's helpers under
    `CLAUDE_CODE_SUBAGENT_MODEL`; nothing about the login changes."""
    mode = valid_mode(mode)
    model = str(model or "")
    if mode == "off" or local_models.LOCAL_TAG_RE.fullmatch(model) is None:
        return []
    pairs = [f"ANTHROPIC_BASE_URL={SPLIT_URL}",
             f"ANTHROPIC_DEFAULT_HAIKU_MODEL={model}"]
    if mode == "helpers":
        pairs.append(f"CLAUDE_CODE_SUBAGENT_MODEL={model}")
    return pairs + _no_proxy(os.environ if environ is None else environ)


class Refused(Exception):
    """A request the proxy turns away: an HTTP status and a short reason."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class Head:
    """A parsed request head: method, target, version-less headers in order."""

    def __init__(self, method: str, target: str, headers: list):
        self.method = method
        self.target = target
        self.headers = headers

    def get(self, name: str) -> Optional[str]:
        name = name.lower()
        for key, value in self.headers:
            if key.lower() == name:
                return value
        return None

    def count(self, name: str) -> int:
        name = name.lower()
        return sum(1 for key, _ in self.headers if key.lower() == name)


def parse_head(raw: bytes, allowed_hosts) -> tuple:
    """`(Head, content_length)` out of the bytes up to and including the blank
    line, or raises `Refused`. Pure. Enforces the size limits, the Host and
    Origin rules (DNS rebinding, browsers) and the body rules (a
    `Content-Length`, never a chunked request body)."""
    if len(raw) > MAX_HEAD_BYTES:
        raise Refused(413, "request head too large")
    try:
        text = raw.decode("latin-1")
    except UnicodeDecodeError:  # pragma: no cover - latin-1 decodes anything
        raise Refused(400, "bad request")
    lines = text.split("\r\n")
    for line in lines:
        # A lone CR or LF would read as one header here and as two upstream
        # (header smuggling past the credential filter); NUL and other
        # control bytes have no place in a head.
        if any((ord(ch) < 0x20 and ch != "\t") or ord(ch) == 0x7F
               for ch in line):
            raise Refused(400, "control byte in head")
    match = _REQUEST_LINE_RE.match(lines[0])
    if match is None:
        raise Refused(400, "bad request line")
    method, target = match.group(1), match.group(2)
    headers = []
    for line in lines[1:]:
        if line == "":
            continue
        if line[0] in " \t":
            raise Refused(400, "folded header")
        name, sep, value = line.partition(":")
        if not sep or _TOKEN_RE.match(name) is None:
            raise Refused(400, "bad header")
        headers.append((name, value.strip()))
    head = Head(method, target, headers)
    host = (head.get("host") or "").lower()
    if head.count("host") != 1 or host not in set(allowed_hosts):
        raise Refused(403, "forbidden host")
    if head.get("origin") is not None or any(
            head.get(name) is not None for name in _BROWSER_MARKERS):
        raise Refused(403, "forbidden origin")
    if head.get("transfer-encoding") is not None:
        raise Refused(400, "chunked request bodies are not accepted")
    length = 0
    declared = head.get("content-length")
    if head.count("content-length") > 1:
        raise Refused(400, "bad Content-Length")
    if declared is not None:
        if not declared.isascii() or not declared.isdigit():
            raise Refused(400, "bad Content-Length")
        length = int(declared)
        if length > MAX_BODY_BYTES:
            raise Refused(413, "request body too large")
    elif method in ("POST", "PUT", "PATCH"):
        raise Refused(400, "Content-Length required")
    return head, length


def model_of(body: bytes) -> str:
    """The JSON body's `model` when it is a string, else `""`. Pure."""
    if not body:
        return ""
    try:
        parsed = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return ""
    model = parsed.get("model") if isinstance(parsed, dict) else None
    return model if isinstance(model, str) else ""


def rewrite_head(head: Head, route: str, host_header: str,
                 body_length: int) -> bytes:
    """The request head sent upstream. Hop-by-hop headers are dropped, `Host`
    set to the upstream, `Connection: close` added and the content length
    restated. On the local leg every credential header is dropped and
    Ollama's bearer set; on the Anthropic leg the caller's headers are kept
    as they came."""
    local = route == "local"
    out = [f"{head.method} {head.target} HTTP/1.1", f"Host: {host_header}"]
    for name, value in head.headers:
        low = name.lower()
        if (low in _HOP_BY_HOP or low in _ALWAYS_DROPPED
                or low in ("host", "content-length")):
            continue
        if local and low in _CREDENTIALS:
            continue
        out.append(f"{name}: {value}")
    if local:
        out.append("Authorization: Bearer ollama")
    if body_length or head.method in ("POST", "PUT", "PATCH"):
        out.append(f"Content-Length: {body_length}")
    out.append("Connection: close")
    return ("\r\n".join(out) + "\r\n\r\n").encode("latin-1")


def error_response(status: int, message: str) -> bytes:
    """An Anthropic-shaped error reply, one request per connection."""
    reasons = {400: "Bad Request", 403: "Forbidden", 413: "Payload Too Large",
               502: "Bad Gateway", 503: "Service Unavailable"}
    body = json.dumps({"type": "error",
                       "error": {"type": "api_error",
                                 "message": message}}).encode("utf-8")
    head = (f"HTTP/1.1 {status} {reasons.get(status, 'Error')}\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n").encode("latin-1")
    return head + body


def _local_endpoint() -> tuple:
    parts = urllib.parse.urlsplit(local_models.OLLAMA_URL)
    return parts.hostname or "127.0.0.1", parts.port or 11434


class SplitProxy:
    """The listener. `get_model()` returns the split model at request time
    (`""` sends everything to Anthropic). `get_known()`, when given, returns
    the local tags a session started earlier may still name: a request for
    one of them also goes to Ollama, so changing the split model does not
    send a running session's turns to Anthropic under a name it refuses.
    `anthropic` and `local` are `(host, port, ssl_context_or_None)` seams for
    the tests; production uses the constants and a verifying default TLS
    context."""

    def __init__(self, get_model: Callable[[], str], *, port: int = SPLIT_PORT,
                 anthropic: Optional[tuple] = None,
                 local: Optional[tuple] = None,
                 get_known: Optional[Callable[[], list]] = None):
        self._get_model = get_model
        self._get_known = get_known
        self._port = int(port)
        self._anthropic = anthropic
        self._local = local
        self._server: Optional[asyncio.AbstractServer] = None
        self._slots: Optional[asyncio.Semaphore] = None
        self.bound_port = 0

    @property
    def serving(self) -> bool:
        return self._server is not None and self._server.is_serving()

    def _hosts(self) -> tuple:
        port = self.bound_port
        return (f"127.0.0.1:{port}", f"localhost:{port}")

    async def start(self) -> bool:
        """Bind `127.0.0.1` only. False (logged) when the port is taken."""
        if self.serving:
            return True
        self._slots = asyncio.Semaphore(MAX_CONCURRENT)
        try:
            self._server = await asyncio.start_server(
                self._handle, SPLIT_HOST, self._port, limit=MAX_HEAD_BYTES)
        except OSError as exc:
            logger.warning("split proxy could not listen on port %s: %s",
                           self._port, exc)
            self._server = None
            return False
        self.bound_port = self._server.sockets[0].getsockname()[1]
        logger.info("split proxy listening on port %s", self.bound_port)
        return True

    async def stop(self) -> None:
        server, self._server = self._server, None
        if server is None:
            return
        server.close()
        try:
            await asyncio.wait_for(server.wait_closed(), 2.0)
        except Exception:  # noqa: BLE001 - a stuck connection must not block
            logger.debug("split proxy close did not finish", exc_info=True)
        logger.info("split proxy stopped")

    # --- one request ------------------------------------------------------

    async def _open_upstream(self, route: str) -> tuple:
        """`(reader, writer, host_header)` for the route's upstream."""
        if route == "local":
            host, port = (self._local[:2] if self._local
                          else _local_endpoint())
            context = self._local[2] if self._local else None
            host_header = f"{host}:{port}"
        else:
            if self._anthropic:
                host, port, context = self._anthropic
                host_header = f"{host}:{port}"
            else:
                host, port = urllib.parse.urlsplit(
                    ANTHROPIC_UPSTREAM).hostname, 443
                context = ssl.create_default_context()
                host_header = host
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(
                host, port, ssl=context,
                server_hostname=host if context else None),
            CONNECT_TIMEOUT_SECONDS)
        return reader, writer, host_header

    async def _handle(self, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> None:
        """At most `MAX_CONCURRENT` requests at once; the rest queue."""
        slots = self._slots
        if slots is None:
            slots = self._slots = asyncio.Semaphore(MAX_CONCURRENT)
        async with slots:
            await self._serve(reader, writer)

    @staticmethod
    async def _drain(writer: asyncio.StreamWriter) -> None:
        await asyncio.wait_for(writer.drain(), IDLE_TIMEOUT_SECONDS)

    async def _serve(self, reader: asyncio.StreamReader,
                     writer: asyncio.StreamWriter) -> None:
        started = time.monotonic()
        route, status = "none", 0
        upstream_writer = None
        try:
            try:
                raw = await asyncio.wait_for(
                    reader.readuntil(b"\r\n\r\n"), HEAD_TIMEOUT_SECONDS)
            except asyncio.LimitOverrunError:
                raise Refused(413, "request head too large")
            except (asyncio.IncompleteReadError, asyncio.TimeoutError,
                    ConnectionError):
                return
            head, length = parse_head(raw, self._hosts())
            body = b""
            if length:
                try:
                    body = await asyncio.wait_for(
                        reader.readexactly(length), BODY_TIMEOUT_SECONDS)
                except (asyncio.IncompleteReadError, asyncio.TimeoutError,
                        ConnectionError):
                    return
            if len(body) > INLINE_PARSE_BYTES:
                model = await asyncio.get_running_loop().run_in_executor(
                    None, model_of, body)
            else:
                model = model_of(body)
            split = self._safe_model()
            if model and model != split and model in self._safe_known():
                split = model
            route = route_for(model, split)
            try:
                up_reader, upstream_writer, host_header = (
                    await self._open_upstream(route))
            except (OSError, asyncio.TimeoutError, ssl.SSLError):
                where = ("Ollama on this Mac" if route == "local"
                         else "Anthropic")
                status = 502
                writer.write(error_response(
                    502, f"Dark Army's split proxy could not reach {where}"))
                await self._drain(writer)
                return
            upstream_writer.write(rewrite_head(head, route, host_header,
                                               len(body)) + body)
            await self._drain(upstream_writer)
            status = await self._pipe(up_reader, writer)
        except Refused as refusal:
            status = refusal.status
            try:
                writer.write(error_response(refusal.status, refusal.message))
                await self._drain(writer)
            except (ConnectionError, OSError):
                pass
        except (ConnectionError, OSError, asyncio.TimeoutError):
            pass
        except Exception:  # noqa: BLE001 - one request never kills the listener
            logger.debug("split proxy request failed", exc_info=True)
        finally:
            for w in (upstream_writer, writer):
                if w is not None:
                    try:
                        w.close()
                    except Exception:  # noqa: BLE001
                        pass
            if route != "none" or status:
                logger.info("split proxy: route=%s status=%s ms=%d", route,
                            status or "-",
                            int((time.monotonic() - started) * 1000))

    def _safe_model(self) -> str:
        try:
            return str(self._get_model() or "")
        except Exception:  # noqa: BLE001 - an unreadable model is Anthropic
            return ""

    def _safe_known(self) -> tuple:
        if self._get_known is None:
            return ()
        try:
            return tuple(str(t) for t in (self._get_known() or ()))
        except Exception:  # noqa: BLE001 - an unreadable list is Anthropic
            return ()

    async def _pipe(self, up_reader: asyncio.StreamReader,
                    writer: asyncio.StreamWriter) -> int:
        """Copy the upstream's bytes back untouched until it closes; the
        status is read off the first line, for the log only."""
        status = 0
        first = True
        while True:
            chunk = await asyncio.wait_for(up_reader.read(65536),
                                           IDLE_TIMEOUT_SECONDS)
            if not chunk:
                return status
            if first:
                first = False
                parts = chunk.split(b" ", 2)
                if len(parts) > 1 and parts[1].isdigit():
                    status = int(parts[1])
            writer.write(chunk)
            await self._drain(writer)
