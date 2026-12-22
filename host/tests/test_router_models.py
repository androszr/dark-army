"""The model router's pure half (`router_models.py`, `docs/local-model.md`,
*The model router*). Nothing here reaches the network."""

import json

import pytest

from dark_army_daemon import router_models as rm


@pytest.mark.parametrize("name", [
    "openrouter/anthropic/claude-sonnet-4", "ollama/qwen3:8b",
    "deepseek,deepseek-chat", "a", "a" * 120])
def test_the_name_shape_accepts(name):
    assert rm.valid_name(name)


@pytest.mark.parametrize("name", [
    "-x", "a b", "a/../b", "ok\n", "a" * 121, "", "a//b", "/a", "a/", 5, None,
    "a/b/c/d/e/f"])
def test_the_name_shape_refuses(name):
    assert not rm.valid_name(name)


def test_key_shape():
    assert rm.valid_key("abcdefgh")
    assert not rm.valid_key("short")
    assert not rm.valid_key("has space 123")
    assert not rm.valid_key("x" * 257)
    assert not rm.valid_key("abcdefgh\n")


def test_env_pairs_order_and_values():
    pairs = rm.env_pairs("p/m")
    assert pairs == [
        "ANTHROPIC_BASE_URL=http://127.0.0.1:3456",
        "ANTHROPIC_AUTH_TOKEN=dark-army-router",
        "ANTHROPIC_API_KEY=",
        "ANTHROPIC_MODEL=p/m",
        "ANTHROPIC_DEFAULT_OPUS_MODEL=p/m",
        "ANTHROPIC_DEFAULT_SONNET_MODEL=p/m",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL=p/m",
        "CLAUDE_CODE_SUBAGENT_MODEL=p/m"]


def test_parse_models_both_list_shapes_and_garbage():
    assert rm.parse_models({"data": [{"id": "a/b"}, {"id": "c"}]}) == ["a/b", "c"]
    assert rm.parse_models({"data": [{"id": "x", "type": "model"}]}) == ["x"]
    assert rm.parse_models({"data": [{"id": "a b"}, {"id": 4}, 7, {"id": "ok"},
                                     {"id": "ok"}]}) == ["ok"]
    for junk in (None, [], "x", {"data": "no"}, {"data": None}, {}):
        assert rm.parse_models(junk) == []


def _fetch(status, body="", seen=None):
    def fetch(path, headers):
        if seen is not None:
            seen.append((path, dict(headers)))
        if isinstance(status, Exception):
            raise status
        return status, body
    return fetch


def test_probe_listed():
    seen = []
    reading = rm.probe(_fetch(200, json.dumps({"data": [{"id": "a/b"}]}), seen))
    assert reading == {"up": True, "needs_key": False, "listed": True,
                       "models": ["a/b"]}
    assert seen[0][0] == "/v1/models"
    assert "Authorization" not in seen[0][1]


def test_probe_other_status_is_not_answering():
    reading = rm.probe(_fetch(404))
    assert not reading["up"] and not reading["listed"] and reading["models"] == []


@pytest.mark.parametrize("status", [401, 403])
def test_probe_needs_key(status):
    reading = rm.probe(_fetch(status))
    assert reading["up"] and reading["needs_key"]


def test_probe_down_on_error():
    assert rm.probe(_fetch(OSError("refused")))["up"] is False


def test_probe_sends_the_key_only_when_given():
    seen = []
    rm.probe(_fetch(200, "{}", seen), key="secret-key-1")
    assert seen[0][1]["Authorization"] == "Bearer secret-key-1"


def test_probe_reads_nothing_under_pytest_without_fetch():
    assert rm.probe()["up"] is False


def test_choices_order_dedupe_cap_and_off():
    reading = {"up": True, "models": ["a", "b"]}
    assert rm.choices(True, reading, ["b", "c", "bad name"]) == ["a", "b", "c"]
    assert rm.choices(False, reading, ["c"]) == []
    many = [f"m{i}" for i in range(80)]
    assert len(rm.choices(True, {"models": many}, many)) == 50


def test_is_router_model_id():
    assert rm.is_router_model_id("ollama/qwen3:8b", ["ollama/qwen3:8b"])
    assert not rm.is_router_model_id("ollama/qwen3:8b", [])
    assert not rm.is_router_model_id(None, ["x"])


def test_compose_section_each_state():
    up = {"up": True, "needs_key": False, "models": ["a", "b"]}
    assert rm.compose_section(False, up, [], False)["state"] == "off"
    s = rm.compose_section(True, rm.unavailable(), [], False)
    assert s["state"] == "down" and "No model router is answering" in s["headline"]
    s = rm.compose_section(True, {"up": True, "needs_key": True, "models": []},
                           [], False)
    assert s["state"] == "needs_key" and "client key" in s["headline"]
    s = rm.compose_section(True, {"up": True, "models": []}, [], False)
    assert s["state"] == "no_model"
    s = rm.compose_section(True, {"up": True, "models": []}, ["t"], False)
    assert s["state"] == "up" and s["source"] == "typed"
    s = rm.compose_section(True, up, [], True)
    assert s["state"] == "up" and s["models"] == ["a", "b"]
    assert s["headline"] == "Model router answering \u00b7 2 models"
    assert s["key_set"] is True and s["source"] == "listed"


def test_the_section_holds_no_key_and_no_address():
    text = json.dumps(rm.compose_section(
        True, {"up": True, "models": ["a"]}, [], True))
    assert "127.0.0.1" not in text and "Bearer" not in text
    assert "http" not in text


def test_settings_body():
    assert rm.settings_body("k" * 8) == {
        "env": {"ANTHROPIC_AUTH_TOKEN": "k" * 8}}


def test_the_address_is_one_constant():
    assert rm.ROUTER_URL == "http://127.0.0.1:3456"


# --- the probe's transport and verdicts ---------------------------------------------


def test_the_opener_ignores_proxies_and_refuses_redirects(monkeypatch):
    import urllib.request as ur
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:9")
    monkeypatch.setenv("http_proxy", "http://proxy.invalid:9")
    opener = rm._opener()
    handlers = {type(h) for h in opener.handlers}
    proxies = [h for h in opener.handlers if isinstance(h, ur.ProxyHandler)]
    # an empty ProxyHandler registers no protocol, and the default one (which
    # would read the environment) is displaced: no proxy handler at all
    assert proxies == []
    assert rm._NoRedirect in handlers
    assert ur.HTTPRedirectHandler not in handlers


def test_a_redirect_is_not_followed_and_the_key_goes_nowhere():
    import http.server
    import threading
    seen = []

    class Target(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a):
            pass

    target = http.server.HTTPServer(("127.0.0.1", 0), Target)

    class Redirector(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location",
                             f"http://127.0.0.1:{target.server_port}/x")
            self.end_headers()

        def log_message(self, *a):
            pass

    front = http.server.HTTPServer(("127.0.0.1", 0), Redirector)
    for srv in (target, front):
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        import urllib.error
        import urllib.request as ur
        req = ur.Request(f"http://127.0.0.1:{front.server_port}/v1/models",
                         headers={"Authorization": "Bearer secret-key-1"})
        try:
            with rm._opener().open(req, timeout=30) as reply:
                status = reply.status
        except urllib.error.HTTPError as exc:
            status = exc.code
        assert status == 302 and seen == []
    finally:
        target.shutdown()
        front.shutdown()
    # and as a reading, a redirect is not "up"
    assert rm.probe(fetch=lambda p, h: (302, ""), key="k" * 8)["up"] is False


def test_only_a_2xx_is_up_and_auth_failures_need_a_key():
    for status in (301, 404, 500, 503):
        assert rm.probe(fetch=lambda p, h, s=status: (s, ""))["up"] is False
    for status in (401, 403):
        r = rm.probe(fetch=lambda p, h, s=status: (s, ""))
        assert r["up"] and r["needs_key"]
    r = rm.probe(fetch=lambda p, h: (200, "not json"))
    assert r["up"] and not r["needs_key"] and r["models"] == []
    r = rm.probe(fetch=lambda p, h: (204, ""))
    assert r["up"] and r["models"] == []
    r = rm.probe(fetch=lambda p, h: (200, '{"data":[{"id":"a/b"}]}'))
    assert r["models"] == ["a/b"]


def test_local_models_http_uses_no_proxy(monkeypatch):
    import urllib.request as ur
    from dark_army_daemon import local_models
    built = []
    real = ur.build_opener

    def spy(*handlers):
        built.append(handlers)
        raise OSError("stop")

    monkeypatch.setattr(local_models, "_under_pytest", lambda: False)
    monkeypatch.setattr(ur, "build_opener", spy)
    assert local_models._http("/api/version") is None
    assert built and isinstance(built[0][0], ur.ProxyHandler)
    assert built[0][0].proxies == {}
    assert real


# --- a router that took over every session -----------------------------------

def _files(claude="", codex=""):
    table = {rm.CLAUDE_USER_SETTINGS: claude, rm.CODEX_CONFIG: codex}
    return lambda path: table.get(path, "")


def test_takeover_spots_claude_settings_pointing_at_the_router():
    claude = '{"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:3456"}}'
    assert rm.takeover(_files(claude=claude)) == ["Claude Code"]


def test_takeover_spots_codex_default_provider_on_the_router():
    codex = 'model_provider = "claude-code-router"\nmodel = "x"\n'
    assert rm.takeover(_files(codex=codex)) == ["Codex"]


def test_takeover_ignores_ordinary_settings_and_other_gateways():
    claude = '{"env": {"ANTHROPIC_BASE_URL": "https://gateway.example:34567"}}'
    codex = 'model = "gpt-5"\n# model_provider = "claude-code-router"\n'
    assert rm.takeover(_files(claude=claude, codex=codex)) == []
    assert rm.takeover(_files(claude="not json")) == []


def test_takeover_overrides_the_headline_whatever_the_switch_says():
    off = rm.compose_section(False, rm.unavailable(), [], False,
                             ["Claude Code", "Codex"])
    assert off["state"] == "off"
    assert off["takeover"] == ["Claude Code", "Codex"]
    assert "taken over every Claude Code and Codex session" in off["headline"]
    plain = rm.compose_section(False, rm.unavailable(), [], False)
    assert plain["takeover"] == [] and plain["headline"] == "Model router off"


def test_takeover_reads_nothing_under_pytest():
    assert rm.takeover() == []


# --- no ordinary start runs on a router that took over ------------------------

from dark_army_daemon import dispatch  # noqa: E402

CLAUDE = "/opt/homebrew/bin/claude"


def test_a_plain_claude_start_is_refused_while_claude_is_taken_over():
    why = dispatch.takeover_refusal([CLAUDE, "do it"], ["Claude Code"])
    assert "taken over every Claude Code session" in why


def test_a_chosen_router_start_passes():
    argv = dispatch.router_argv([CLAUDE, "do it"], "ollama/qwen3:8b")
    assert dispatch.takeover_refusal(argv, ["Claude Code"]) == ""


def test_a_local_model_start_is_refused_too():
    argv = dispatch.local_argv([CLAUDE, "do it"], "qwen3:8b")
    assert dispatch.takeover_refusal(argv, ["Claude Code"]) != ""


def test_another_accounts_folder_is_untouched():
    argv = dispatch.account_argv([CLAUDE, "x"], "/Users/x/.claude-work")
    assert dispatch.takeover_refusal(argv, ["Claude Code"]) == ""


def test_codex_and_other_tools_follow_their_own_takeover():
    assert dispatch.takeover_refusal(["/usr/local/bin/codex"], ["Claude Code"]) == ""
    assert dispatch.takeover_refusal(["/usr/local/bin/codex"], ["Codex"]) != ""
    assert dispatch.takeover_refusal(["/usr/local/bin/grok"], ["Claude Code", "Codex"]) == ""
    assert dispatch.takeover_refusal([CLAUDE], []) == ""


def test_the_spawners_refuse_before_starting_anything(monkeypatch):
    import asyncio
    monkeypatch.setattr(dispatch, "ROUTER_TAKEOVER", ["Claude Code"])
    for spawn in (dispatch.spawn_local, dispatch.spawn_terminal_app):
        ok, detail, pid = asyncio.run(spawn("/tmp", [CLAUDE, "x"], "n"))
        assert not ok and pid is None
        assert detail.startswith("the model router has taken over")
