# host/tests/test_split_proxy.py
"""Split traffic (`docs/local-model.md`, *Split traffic*): the routing rule,
the head parser's refusals, the header rewrite, the launch lead and the proxy
in front of two fake upstreams on loopback. Nothing real is reached."""

import asyncio
import json
import time

import pytest

from dark_army_daemon import dispatch
from dark_army_daemon import paths
from dark_army_daemon import split_proxy as sp
from dark_army_daemon.daemon import BobDaemon

MODEL = "qwen3.8:27b"
HOSTS = ("127.0.0.1:19877", "localhost:19877")


def head(extra="", host="127.0.0.1:19877", length=None, method="POST"):
    lines = [f"{method} /v1/messages?beta=true HTTP/1.1", f"Host: {host}"]
    if length is not None:
        lines.append(f"Content-Length: {length}")
    raw = "\r\n".join(lines) + "\r\n" + extra + "\r\n"
    return raw.encode("latin-1")


# --- routing, modes, lead -----------------------------------------------------


def test_route_for():
    assert sp.route_for(MODEL, MODEL) == "local"
    assert sp.route_for("claude-haiku-4-5", MODEL) == "anthropic"
    assert sp.route_for("", MODEL) == "anthropic"
    assert sp.route_for(None, MODEL) == "anthropic"
    assert sp.route_for(MODEL, "") == "anthropic"
    assert sp.route_for(MODEL + "-x", MODEL) == "anthropic"
    assert sp.route_for("x" + MODEL, MODEL) == "anthropic"
    assert sp.route_for(MODEL.upper(), MODEL) == "anthropic"
    assert sp.route_for("claude:1", "claude:1") == "local"  # the pick is a tag
    assert sp.route_for("bad tag", "bad tag") == "anthropic"


def test_env_pairs_per_mode():
    assert sp.env_pairs("off", MODEL) == []
    assert sp.env_pairs("nonsense", MODEL) == []
    assert sp.env_pairs("background", "") == []
    assert sp.env_pairs("background", MODEL, {}) == [
        "ANTHROPIC_BASE_URL=http://127.0.0.1:19877",
        f"ANTHROPIC_DEFAULT_HAIKU_MODEL={MODEL}",
        "NO_PROXY=127.0.0.1,localhost,::1", "no_proxy=127.0.0.1,localhost,::1"]
    assert sp.env_pairs("helpers", MODEL, {}) == [
        "ANTHROPIC_BASE_URL=http://127.0.0.1:19877",
        f"ANTHROPIC_DEFAULT_HAIKU_MODEL={MODEL}",
        f"CLAUDE_CODE_SUBAGENT_MODEL={MODEL}",
        "NO_PROXY=127.0.0.1,localhost,::1", "no_proxy=127.0.0.1,localhost,::1"]


def test_split_argv_leads_a_claude_start_only():
    argv = ["/opt/bin/claude", "--name", "x", "prompt"]
    out = dispatch.split_argv(argv, "background", MODEL)
    assert out == ["/usr/bin/env", *sp.env_pairs("background", MODEL), *argv]
    assert out[-1] == "prompt"
    # off, or no model: untouched
    assert dispatch.split_argv(argv, "off", MODEL) == argv
    assert dispatch.split_argv(argv, "background", "") == argv
    # Codex and Grok untouched
    assert dispatch.split_argv(["/x/codex", "p"], "helpers", MODEL) == ["/x/codex", "p"]
    assert dispatch.split_argv(["/x/grok", "p"], "helpers", MODEL) == ["/x/grok", "p"]
    # after an account's lead
    acct = ["/usr/bin/env", "CLAUDE_CONFIG_DIR=/a", *argv]
    out = dispatch.split_argv(acct, "helpers", MODEL)
    assert out[:2] == ["/usr/bin/env", sp.env_pairs("helpers", MODEL)[0]]
    assert "CLAUDE_CONFIG_DIR=/a" in out and out[-1] == "prompt"
    # a local or router launch, or a second application: untouched
    local = dispatch.local_argv(argv, "gemma4:31b")
    assert dispatch.split_argv(local, "helpers", MODEL) == local
    once = dispatch.split_argv(argv, "helpers", MODEL)
    assert dispatch.split_argv(once, "helpers", MODEL) == once
    assert dispatch.split_argv([], "helpers", MODEL) == []


# --- the head parser ----------------------------------------------------------


def test_head_accepts_loopback_hosts_and_reads_length():
    parsed, length = sp.parse_head(head(length=12, extra="X-A: b\r\n"), HOSTS)
    assert length == 12 and parsed.get("x-a") == "b"
    sp.parse_head(head(host="LOCALHOST:19877", length=0), HOSTS)


@pytest.mark.parametrize("raw,status", [
    (head(host="evil.example:19877", length=1), 403),
    (head(host="127.0.0.1", length=1), 403),
    (head(length=1, extra="Origin: https://x\r\n"), 403),
    (head(length=1, extra="Transfer-Encoding: chunked\r\n"), 400),
    (head(), 400),  # POST without Content-Length
    (head(length="abc"), 400),
    (head(length=1, extra="Content-Length: 1\r\n"), 400),
    (head(length=sp.MAX_BODY_BYTES + 1), 413),
    (b"x" * (sp.MAX_HEAD_BYTES + 1), 413),
    (b"NOPE\r\nHost: 127.0.0.1:19877\r\n\r\n", 400),
    (head(length=1, extra=" folded: x\r\n"), 400),
])
def test_head_refusals(raw, status):
    with pytest.raises(sp.Refused) as info:
        sp.parse_head(raw, HOSTS)
    assert info.value.status == status


def test_a_get_needs_no_content_length():
    parsed, length = sp.parse_head(head(method="GET"), HOSTS)
    assert length == 0 and parsed.method == "GET"


def test_the_model_is_read_from_the_json_body():
    assert sp.model_of(b'{"model": "a:b"}') == "a:b"
    assert sp.model_of(b"") == ""
    assert sp.model_of(b"not json") == ""
    assert sp.model_of(b'["model"]') == ""
    assert sp.model_of(b'{"model": 5}') == ""


# --- the rewrite --------------------------------------------------------------

CALLER = ("Authorization: Bearer sk-ant-secret\r\nx-api-key: k\r\n"
          "Cookie: c=1\r\nanthropic-beta: oauth-2025-04-20\r\n"
          "Connection: keep-alive\r\nExpect: 100-continue\r\n")


def test_the_local_leg_drops_every_credential():
    parsed, _ = sp.parse_head(head(length=7, extra=CALLER), HOSTS)
    out = sp.rewrite_head(parsed, "local", "127.0.0.1:11434", 7).decode()
    low = out.lower()
    assert "sk-ant-secret" not in out and "x-api-key" not in low
    assert "cookie" not in low and "expect" not in low
    assert out.count("Authorization:") == 1
    assert "Authorization: Bearer ollama\r\n" in out
    assert "Host: 127.0.0.1:11434\r\n" in out
    assert "Connection: close\r\n" in out and "keep-alive" not in out
    assert "Content-Length: 7\r\n" in out
    assert "anthropic-beta: oauth-2025-04-20" in out
    assert out.endswith("\r\n\r\n")


def test_the_anthropic_leg_keeps_the_callers_headers():
    parsed, _ = sp.parse_head(head(length=7, extra=CALLER), HOSTS)
    out = sp.rewrite_head(parsed, "anthropic", "api.anthropic.com", 7).decode()
    assert "Authorization: Bearer sk-ant-secret\r\n" in out
    assert "x-api-key: k\r\n" in out and "cookie" not in out.lower()
    assert "Host: api.anthropic.com\r\n" in out
    assert "ollama" not in out and "keep-alive" not in out


# --- the proxy in front of two fake upstreams ----------------------------------


class Fake:
    """A one-shot upstream: records the request, answers with `reply`."""

    def __init__(self, reply):
        self.reply = reply
        self.heads = []
        self.bodies = []
        self.server = None
        self.port = 0

    async def start(self):
        self.server = await asyncio.start_server(self._on, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def _on(self, reader, writer):
        raw = await reader.readuntil(b"\r\n\r\n")
        text = raw.decode("latin-1")
        length = 0
        for line in text.split("\r\n"):
            if line.lower().startswith("content-length:"):
                length = int(line.split(":")[1])
        body = await reader.readexactly(length) if length else b""
        self.heads.append(text)
        self.bodies.append(body)
        for piece in self.reply:
            writer.write(piece)
            await writer.drain()
            await asyncio.sleep(0.02)
        writer.close()

    async def stop(self):
        self.server.close()


SSE = [b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
       b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n",
       b"5\r\ndata1\r\n", b"5\r\ndata2\r\n", b"0\r\n\r\n"]


async def _exchange(proxy, request: bytes) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", proxy.bound_port)
    writer.write(request)
    await writer.drain()
    data = await asyncio.wait_for(reader.read(-1), 30)
    writer.close()
    return data


def _request(proxy, model, extra=CALLER, host=None):
    body = json.dumps({"model": model, "stream": True}).encode()
    h = (f"POST /v1/messages?beta=true HTTP/1.1\r\n"
         f"Host: {host or '127.0.0.1:%d' % proxy.bound_port}\r\n"
         f"Content-Length: {len(body)}\r\n{extra}\r\n").encode("latin-1")
    return h + body, body


def _run(coro):
    return asyncio.run(coro)


def test_a_local_request_reaches_ollama_without_the_login():
    async def go():
        ollama, anthropic = Fake(SSE), Fake([b"HTTP/1.1 200 OK\r\n\r\nno"])
        await ollama.start()
        await anthropic.start()
        proxy = sp.SplitProxy(lambda: MODEL, port=0,
                              anthropic=("127.0.0.1", anthropic.port, None),
                              local=("127.0.0.1", ollama.port, None))
        assert await proxy.start()
        try:
            request, body = _request(proxy, MODEL)
            reply = await _exchange(proxy, request)
        finally:
            await proxy.stop()
            await ollama.stop()
            await anthropic.stop()
        return ollama, anthropic, body, reply

    ollama, anthropic, body, reply = _run(go())
    assert anthropic.heads == []
    assert len(ollama.heads) == 1 and ollama.bodies == [body]
    sent = ollama.heads[0]
    assert "sk-ant-secret" not in sent and "x-api-key" not in sent.lower()
    assert "Bearer ollama" in sent
    assert reply == b"".join(SSE)  # chunked SSE framing intact, verbatim


def test_a_session_on_the_previous_split_model_still_reaches_ollama():
    """The split model changed after a session started: its turns still name
    the old tag, which Ollama lists, so they go to Ollama without the login
    rather than to Anthropic under a name Anthropic refuses."""
    old = "llama3.3:70b"

    async def go():
        ollama, anthropic = Fake(SSE), Fake([b"HTTP/1.1 200 OK\r\n\r\nno"])
        await ollama.start()
        await anthropic.start()
        proxy = sp.SplitProxy(lambda: MODEL, port=0,
                              anthropic=("127.0.0.1", anthropic.port, None),
                              local=("127.0.0.1", ollama.port, None),
                              get_known=lambda: [MODEL, old])
        await proxy.start()
        try:
            request, _ = _request(proxy, old)
            await _exchange(proxy, request)
        finally:
            await proxy.stop()
            await ollama.stop()
            await anthropic.stop()
        return ollama, anthropic

    ollama, anthropic = _run(go())
    assert anthropic.heads == []
    assert len(ollama.heads) == 1
    assert "sk-ant-secret" not in ollama.heads[0]


def test_a_claude_request_reaches_anthropic_with_the_login():
    async def go():
        ollama, anthropic = Fake(SSE), Fake(SSE)
        await ollama.start()
        await anthropic.start()
        proxy = sp.SplitProxy(lambda: MODEL, port=0,
                              anthropic=("127.0.0.1", anthropic.port, None),
                              local=("127.0.0.1", ollama.port, None))
        await proxy.start()
        try:
            request, body = _request(proxy, "claude-sonnet-5-5")
            reply = await _exchange(proxy, request)
        finally:
            await proxy.stop()
            await ollama.stop()
            await anthropic.stop()
        return ollama, anthropic, body, reply

    ollama, anthropic, body, reply = _run(go())
    assert ollama.heads == []
    assert anthropic.bodies == [body]
    assert "Authorization: Bearer sk-ant-secret" in anthropic.heads[0]
    assert reply == b"".join(SSE)


def test_a_dead_ollama_is_an_anthropic_shaped_502():
    async def go():
        proxy = sp.SplitProxy(lambda: MODEL, port=0,
                              local=("127.0.0.1", 1, None))
        await proxy.start()
        try:
            request, _ = _request(proxy, MODEL)
            return await _exchange(proxy, request)
        finally:
            await proxy.stop()

    reply = _run(go())
    assert reply.startswith(b"HTTP/1.1 502")
    payload = json.loads(reply.split(b"\r\n\r\n", 1)[1])
    assert payload["type"] == "error" and "Ollama" in payload["error"]["message"]


def test_the_listener_refuses_a_foreign_host_and_a_browser_origin():
    async def go():
        anthropic = Fake([b"HTTP/1.1 200 OK\r\n\r\n"])
        await anthropic.start()
        proxy = sp.SplitProxy(lambda: MODEL, port=0,
                              anthropic=("127.0.0.1", anthropic.port, None))
        await proxy.start()
        try:
            bad_host, _ = _request(proxy, "claude-x", host="evil.example")
            browser, _ = _request(proxy, "claude-x",
                                  extra="Origin: https://evil.example\r\n")
            return (await _exchange(proxy, bad_host),
                    await _exchange(proxy, browser), anthropic.heads)
        finally:
            await proxy.stop()
            await anthropic.stop()

    first, second, heads = _run(go())
    assert first.startswith(b"HTTP/1.1 403") and second.startswith(b"HTTP/1.1 403")
    assert heads == []


def test_nothing_is_logged_but_route_status_and_duration(caplog):
    caplog.set_level("DEBUG")

    async def go():
        ollama = Fake(SSE)
        await ollama.start()
        proxy = sp.SplitProxy(lambda: MODEL, port=0,
                              local=("127.0.0.1", ollama.port, None))
        await proxy.start()
        try:
            request, _ = _request(proxy, MODEL)
            await _exchange(proxy, request)
        finally:
            await proxy.stop()
            await ollama.stop()

    _run(go())
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "route=local status=200" in text
    assert "sk-ant" not in text and "qwen" not in text


def test_the_port_taken_reads_as_not_serving():
    async def go():
        first = sp.SplitProxy(lambda: "", port=0)
        await first.start()
        second = sp.SplitProxy(lambda: "", port=first.bound_port)
        started = await second.start()
        await first.stop()
        return started, second.serving

    assert _run(go()) == (False, False)


# --- the daemon half ----------------------------------------------------------


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d._log_event = lambda kind, **f: d.__dict__.setdefault(
        "_events", []).append((kind, f))
    d._local_reading = {"up": True, "version": "1", "loaded": [],
                        "models": [{"name": "gemma4:31b"}, {"name": MODEL}]}
    d._local_reading_at = time.monotonic()
    d._local_reading_wall = time.time()
    return d


class _Serving:
    serving = True


def test_off_changes_nothing_and_runs_no_listener(daemon):
    argv = ["/x/claude", "p"]
    assert daemon._split_wrap(argv) == argv
    assert daemon._split_proxy_state() == "off"
    assert daemon.local_split_snapshot()["mode"] == "off"
    assert daemon.__dict__.get("_split_proxy") is None
    _run(daemon._split_apply())  # off never starts a listener
    assert daemon.__dict__.get("_split_proxy") is None


def test_on_with_a_listener_and_the_model_leads_the_argv(daemon):
    daemon.set_local_split("helpers", "")
    daemon._split_proxy = _Serving()
    argv = ["/x/claude", "p"]
    assert daemon._split_wrap(argv) == [
        "/usr/bin/env", *sp.env_pairs("helpers", MODEL), *argv]
    snap = daemon.local_split_snapshot()
    assert snap["mode"] == "helpers" and snap["model"] == MODEL
    assert snap["proxy"] == "up"
    # the pick wins when installed; an uninstalled pick falls back
    daemon.set_local_split("background", "gemma4:31b")
    assert daemon._split_model_now() == "gemma4:31b"
    daemon.set_local_split("background", "gone:1b")
    assert daemon._split_model_now() == MODEL
    # a malformed pick reads as the default; a bad mode as off
    daemon.set_local_split("junk", "bad tag")
    assert daemon._split_mode_now() == "off"
    assert daemon._split_choice == ""


def test_a_dead_proxy_or_ollama_sends_the_start_unchanged(daemon):
    argv = ["/x/claude", "p"]
    daemon.set_local_split("background", "")
    assert daemon._split_wrap(argv) == argv  # no listener
    daemon._split_proxy = _Serving()
    daemon._local_reading = {"up": False, "models": [], "loaded": []}
    assert daemon._split_wrap(argv) == argv  # Ollama down


def test_a_mode_change_is_diaried_once_as_an_enum(daemon):
    daemon.set_local_split("off", "")  # startup, nothing to say
    assert daemon.__dict__.get("_events") is None
    daemon.set_local_split("background", "")
    daemon.set_local_split("background", "")
    assert daemon.__dict__["_events"] == [
        ("local_split_changed", {"detail": {"mode": "background"}})]


def test_the_section_is_loopback_only_and_omittable():
    from dark_army_daemon import api_server
    assert "local_split" in api_server._OMITTABLE_SECTIONS
    assert "local_split" in api_server._LOOPBACK_ONLY_SECTIONS


def test_the_diary_maps_to_a_closed_enum():
    from dark_army_daemon import analytics
    event, props = analytics.event_from_diary(
        "local_split_changed", {"detail": {"mode": "helpers"}})
    assert (event, props) == ("local_split_changed", {"mode": "helpers"})
    assert analytics.event_from_diary(
        "local_split_changed", {"detail": {"mode": "free text"}})[1] == {
            "mode": "off"}


def test_the_account_wrap_applies_the_split_after_the_account(daemon):
    daemon.set_local_split("background", "")
    daemon._split_proxy = _Serving()
    daemon.launch_accounts_enabled = False
    out, label = _run(daemon._account_wrap("claude", ["/x/claude", "p"]))
    assert label == "" and out[0] == "/usr/bin/env"
    assert out[-3:] == ["/x/claude", "--remote-control=", "p"]
    # a local launch is never split
    out, _ = _run(daemon._account_wrap("claude", ["/x/claude", "p"],
                                       local="gemma4:31b"))
    assert not any(a.startswith("ANTHROPIC_DEFAULT_HAIKU_MODEL=" + MODEL)
                   for a in out)
    # Codex untouched
    assert _run(daemon._account_wrap("codex", ["/x/codex", "p"]))[0] == [
        "/x/codex", "p"]


# --- the menu-bar setters -------------------------------------------------------


def test_the_setters_store_normalise_and_hand_to_the_daemon(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from dark_army_menubar import app as A
    saved, calls = [], []
    monkeypatch.setattr(A, "save_preferences",
                        lambda updates=None: saved.append(updates))
    app = object.__new__(A.BobCompanionApp)
    app._settings = {}
    app._loop = None
    app._daemon = SimpleNamespace(
        set_local_split=lambda *a: calls.append(a))
    assert "set_local_split_mode" in A.BobCompanionApp.PANEL_ACTIONS
    assert "set_local_split_model" in A.BobCompanionApp.PANEL_ACTIONS
    app._set_local_split_mode("helpers")
    app._set_local_split_model("gemma4:31b")
    app._set_local_split_mode("nonsense")
    app._set_local_split_model("-bad")
    assert saved == [{"local_split_mode": "helpers"},
                     {"local_split_model": "gemma4:31b"},
                     {"local_split_mode": "off"},
                     {"local_split_model": ""}]
    assert calls[0] == ("helpers", "")
    assert calls[-1] == ("off", "")


# --- the security review's fixes ----------------------------------------------


@pytest.mark.parametrize("extra", [
    "X-A: a\nAuthorization: Bearer tok\r\n",
    "X-A: a\rb\r\n",
    "X-A: a\x00b\r\n",
    "X-A: a\x01b\r\n",
    "X-A: a\x7fb\r\n",
    "X\nA: b\r\n",
    "X\rA: b\r\n",
    "X\x00A: b\r\n",
])
def test_a_control_byte_in_a_header_is_a_400(extra):
    with pytest.raises(sp.Refused) as info:
        sp.parse_head(head(length=1, extra=extra), HOSTS)
    assert info.value.status == 400


def test_a_tab_in_a_value_is_fine():
    sp.parse_head(head(length=1, extra="X-A: a\tb\r\n"), HOSTS)


@pytest.mark.parametrize("marker", ["Sec-Fetch-Site: cross-site",
                                    "Sec-Fetch-Mode: cors",
                                    "Sec-Fetch-Dest: empty"])
def test_a_browser_marker_is_a_403(marker):
    with pytest.raises(sp.Refused) as info:
        sp.parse_head(head(length=1, extra=marker + "\r\n"), HOSTS)
    assert info.value.status == 403


def test_the_cookie_is_dropped_on_both_legs():
    parsed, _ = sp.parse_head(head(length=1, extra="Cookie: c=1\r\n"), HOSTS)
    for route in ("local", "anthropic"):
        assert "cookie" not in sp.rewrite_head(parsed, route, "h", 1).decode().lower()


def test_no_proxy_is_appended_never_replaced():
    pairs = sp.env_pairs("background", MODEL,
                         {"NO_PROXY": "corp.example", "no_proxy": ""})
    assert "NO_PROXY=corp.example,127.0.0.1,localhost,::1" in pairs
    assert "no_proxy=127.0.0.1,localhost,::1" in pairs
    out = dispatch.split_argv(["/x/claude", "p"], "background", MODEL)
    assert any(a.startswith("NO_PROXY=") and "127.0.0.1" in a for a in out)
    assert any(a.startswith("no_proxy=") for a in out)


def test_the_production_anthropic_leg_is_pinned(monkeypatch):
    seen = {}

    async def fake_open(host, port, **kw):
        seen.update(host=host, port=port, **kw)
        raise OSError("stop here")

    monkeypatch.setattr(asyncio, "open_connection", fake_open)
    proxy = sp.SplitProxy(lambda: MODEL)
    with pytest.raises(OSError):
        _run(proxy._open_upstream("anthropic"))
    import ssl
    assert seen["host"] == "api.anthropic.com" and seen["port"] == 443
    assert seen["server_hostname"] == "api.anthropic.com"
    assert seen["ssl"].check_hostname is True
    assert seen["ssl"].verify_mode == ssl.CERT_REQUIRED


def test_requests_beyond_the_limit_queue_and_a_big_body_still_routes():
    async def go():
        anthropic = Fake([b"HTTP/1.1 200 OK\r\n\r\nok"])
        await anthropic.start()
        proxy = sp.SplitProxy(lambda: MODEL, port=0,
                              anthropic=("127.0.0.1", anthropic.port, None))
        await proxy.start()
        assert proxy._slots._value == sp.MAX_CONCURRENT
        try:
            body = json.dumps({"model": "claude-x",
                               "pad": "x" * (sp.INLINE_PARSE_BYTES + 10)}).encode()
            req = (f"POST /v1/messages HTTP/1.1\r\nHost: 127.0.0.1:{proxy.bound_port}\r\n"
                   f"Content-Length: {len(body)}\r\n\r\n").encode() + body
            replies = await asyncio.gather(
                *[_exchange(proxy, req) for _ in range(sp.MAX_CONCURRENT + 4)])
            return replies, len(anthropic.heads), proxy._slots._value
        finally:
            await proxy.stop()
            await anthropic.stop()

    replies, seen, free = _run(go())
    assert all(r.endswith(b"ok") for r in replies) and seen == len(replies)
    assert free == sp.MAX_CONCURRENT


def test_off_keeps_a_started_listener_for_running_sessions(daemon, monkeypatch):
    real = sp.SplitProxy
    monkeypatch.setattr(sp, "SplitProxy",
                        lambda get_model, **kw: real(get_model, port=0, **kw))

    async def go():
        daemon.set_local_split("background", "")
        await daemon._split_apply()
        proxy = daemon._split_proxy
        try:
            assert proxy.serving and daemon._split_proxy_state() == "up"
            daemon.set_local_split("off", "")
            await daemon._split_apply()
            assert daemon._split_proxy is proxy and proxy.serving
            assert daemon._split_proxy_state() == "lingering"
            # no new split lead while off
            assert daemon._split_wrap(["/x/claude", "p"]) == ["/x/claude", "p"]
            assert "still serves" in daemon.local_split_snapshot()["headline"]
            # the listener still routes the running sessions' model
            assert proxy._get_model() == MODEL
        finally:
            await daemon._split_stop()
        assert not proxy.serving

    _run(go())
