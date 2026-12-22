# host/tests/test_local_launch.py
"""A card or a terminal on the local model: the store, the guard, the argv,
the launch seams with the spawners stubbed, what stays off Claude's account
machinery, the helpers, the status-line seam and the dashboard section
(`docs/local-model.md`).

Ollama is never reached: every reading is injected into the daemon's memo."""

import json
import os
import time

import pytest

from dark_army_daemon import api_server
from dark_army_daemon import board
from dark_army_daemon import dispatch
from dark_army_daemon import enrollment
from dark_army_daemon import local_models
from dark_army_daemon import local_usage
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

TAG = "qwen3.6:27b"
CHOICE = "local:" + TAG
LEAD = ["/usr/bin/env", *local_models.env_pairs(TAG)]
NOW = 1_800_000_000.0


def _reading(up=True, tags=(TAG,), loaded=True):
    if not up:
        return local_models.unavailable()
    return local_models.parse_reading(
        {"version": "0.40.24"},
        {"models": [{"name": t, "size": 1, "capabilities": ["tools"]}
                    for t in tags]},
        {"models": ([{"name": TAG, "size": 100, "size_vram": 100,
                      "context_length": 32768}] if loaded else [])})


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.board_dispatch_enabled = True
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    d.__dict__["_local_usage_path"] = tmp_path / "local-usage.json"
    set_reading(d, _reading())
    try:
        yield d, store
    finally:
        store.close()


def set_reading(d, reading):
    d._local_reading = reading
    d._local_reading_at = time.monotonic()
    d._local_reading_wall = time.time()


def _record_spawns(monkeypatch, opened):
    async def spawn(root, argv, name, *, stamp="", **_kw):
        opened.append({"root": root, "argv": list(argv), "name": name})
        return (True, "terminal", 4242)

    monkeypatch.setattr(dispatch, "spawn_local", spawn)
    monkeypatch.setattr(dispatch, "spawn_terminal_app", spawn)
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: f"/usr/local/bin/{tool}")


def _make(store, root, **kw):
    fields = {"title": "do the thing", "project": "proj", "root": str(root),
              "prompt": "go", "tool": "claude", "column_name": "backlog"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


# --- the store ---------------------------------------------------------------


def test_the_store_accepts_a_local_choice_on_claude(tmp_path):
    store = BoardStore(tmp_path / "b.db")
    store.connect()
    card = _make(store, tmp_path, model=CHOICE)
    assert card["model"] == CHOICE
    store.close()


@pytest.mark.parametrize("tool", ["codex", "grok"])
def test_the_store_refuses_a_local_choice_on_another_tool(tmp_path, tool):
    store = BoardStore(tmp_path / "b.db")
    store.connect()
    card, detail = store.create({
        "title": "t", "project": "p", "root": str(tmp_path), "prompt": "go",
        "tool": tool, "column_name": "backlog", "model": CHOICE})
    assert card is None and detail
    store.close()


@pytest.mark.parametrize("bad", ["local:-x", "local:a b", "local:", "local:" + "a" * 120,
                                 "local:../x"])
def test_the_store_refuses_a_malformed_local_tag(tmp_path, bad):
    store = BoardStore(tmp_path / "b.db")
    store.connect()
    card, _ = store.create({
        "title": "t", "project": "p", "root": str(tmp_path), "prompt": "go",
        "tool": "claude", "column_name": "backlog", "model": bad})
    assert card is None
    store.close()


def test_an_update_to_a_local_model_clears_a_stored_effort(tmp_path):
    store = BoardStore(tmp_path / "b.db")
    store.connect()
    card = _make(store, tmp_path, model="opus", effort="high")
    out, detail = store.update(card["id"], {"model": CHOICE})
    assert out is not None, detail
    assert out["model"] == CHOICE and out["effort"] == ""
    store.close()


def test_schema_is_v45():
    assert board.SCHEMA_VERSION == 45


def test_step_model_lives_on_a_goal_card_only(tmp_path):
    store = BoardStore(tmp_path / "b.db")
    store.connect()
    plain = _make(store, tmp_path)
    out, detail = store.update(plain["id"], {"step_model": CHOICE})
    assert out is None and detail
    goal = _make(store, tmp_path, kind="goal")
    before = goal["revision"]
    out, detail = store.update(goal["id"], {"step_model": CHOICE})
    assert out is not None, detail
    assert out["step_model"] == CHOICE and out["revision"] > before
    out, _ = store.update(goal["id"], {"step_model": "local:a b"})
    assert out is None
    assert "step_model" in board.REVISED_COLUMNS
    assert "step_model" in ApiServer._BOARD_FIELDS
    store.close()


# --- dispatch ----------------------------------------------------------------


def test_local_tag_helpers():
    assert dispatch.local_tag(CHOICE) == TAG
    assert dispatch.local_tag("opus") == ""
    assert dispatch.local_tag("local:-x") == ""
    assert dispatch.is_local_choice(CHOICE) is True
    assert dispatch.is_local_choice("sonnet") is False


def test_a_local_choice_has_no_efforts():
    assert dispatch.efforts_for("claude", CHOICE) == ()
    assert dispatch.efforts_for("claude", "opus") != ()


def test_argv_for_a_local_choice_drops_the_effort():
    argv = dispatch.argv_for("claude", "/bin/claude", "the prompt",
                             model=CHOICE, effort="high")
    assert argv == ["/bin/claude", "--model", TAG, "the prompt"]


def test_the_default_argv_is_byte_identical():
    assert dispatch.argv_for("claude", "/bin/claude", "p") == [
        "/bin/claude", "p"]
    assert dispatch.argv_for("claude", "/bin/claude", "p", model="opus",
                             effort="high") == [
        "/bin/claude", "--model", "opus", "--effort", "high", "p"]


def test_local_argv_leads_with_the_environment():
    out = dispatch.local_argv(["/bin/claude", "--model", TAG, "p"], TAG)
    assert out == [*LEAD, "/bin/claude", "--model", TAG, "p"]
    assert out[1] == "ANTHROPIC_BASE_URL=http://127.0.0.1:11434"
    assert dispatch.argv_config_dir(out) == ""


def _card(tmp_path, **kw):
    card = {"id": "c1", "column_name": "backlog", "tool": "claude",
            "model": CHOICE, "prompt": "go", "title": "t", "project": "p",
            "root": str(tmp_path), "effort": ""}
    card.update(kw)
    return card


def _guard(card, tmp_path, **kw):
    return dispatch.guard(card, roots=[str(tmp_path)], in_flight=[],
                          now=NOW, **kw)


def test_guard_refuses_a_local_card_by_default(tmp_path):
    ok, detail = _guard(_card(tmp_path), tmp_path)
    assert not ok
    assert detail == dispatch.LOCAL_MODEL_UNAVAILABLE_REFUSAL.format(tag=TAG)
    assert "Is Ollama running" in detail or "is Ollama running" in detail
    assert dispatch.is_transient(detail) is False


def test_guard_accepts_a_local_card_with_the_tag_present(tmp_path):
    ok, detail = _guard(_card(tmp_path), tmp_path, local_tags=[TAG])
    assert ok, detail


def test_guard_refuses_a_tag_ollama_did_not_report(tmp_path):
    ok, _ = _guard(_card(tmp_path, model="local:other:1"), tmp_path,
                   local_tags=[TAG])
    assert not ok


def test_guard_never_accepts_a_local_choice_on_codex(tmp_path):
    ok, _ = _guard(_card(tmp_path, tool="codex"), tmp_path, local_tags=[TAG])
    assert not ok


# --- the account wrap ---------------------------------------------------------


@pytest.mark.asyncio
async def test_account_wrap_with_a_local_tag_returns_the_lead_and_no_account(
        daemon, tmp_path):
    d, _ = daemon
    d.set_launch_accounts_enabled(True)
    argv, label = await d._account_wrap(
        "claude", ["/bin/claude", "--model", TAG, "p"], local=TAG)
    assert argv == [*LEAD, "/bin/claude", "--model", TAG, "p"]
    assert label == ""


@pytest.mark.asyncio
async def test_account_wrap_without_local_is_unchanged(daemon):
    d, _ = daemon
    argv, label = await d._account_wrap("claude", ["/bin/claude", "p"])
    assert argv == ["/bin/claude", "--remote-control=", "p"] and label == ""


# --- starting a card ----------------------------------------------------------


async def _start(d, store, monkeypatch, root, **kw):
    monkeypatch.setattr(d, "_known_project_roots",
                        lambda: {dispatch.normalise_root(str(root))})
    card = _make(store, root, **kw)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    return card, ok, detail


@pytest.mark.slow
@pytest.mark.asyncio
async def test_dispatch_card_local_argv(daemon, tmp_path, monkeypatch):
    d, store = daemon
    d.set_launch_accounts_enabled(True)
    opened: list = []
    _record_spawns(monkeypatch, opened)
    card, ok, detail = await _start(d, store, monkeypatch, tmp_path,
                                    model=CHOICE)
    assert ok, detail
    argv = opened[0]["argv"]
    assert argv[:2] == ["/usr/bin/env",
                        "ANTHROPIC_BASE_URL=http://127.0.0.1:11434"]
    assert argv[1 + len(local_models.env_pairs(TAG)):][:3] == [
        "/usr/local/bin/claude", "--model", TAG]
    assert store.get(card["id"])["run_account"] == ""
    assert "--remote-control=" not in argv
    assert "--name" not in argv


@pytest.mark.slow
@pytest.mark.asyncio
async def test_start_is_refused_in_words_when_ollama_is_down(
        daemon, tmp_path, monkeypatch):
    d, store = daemon
    set_reading(d, _reading(up=False))
    opened: list = []
    _record_spawns(monkeypatch, opened)
    card, ok, detail = await _start(d, store, monkeypatch, tmp_path,
                                    model=CHOICE)
    assert not ok and opened == []
    assert "Ollama" in detail and TAG in detail


# --- a new terminal -----------------------------------------------------------


def _enrol(monkeypatch, *roots):
    normalised = {dispatch.normalise_root(str(r)) for r in roots}
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: set(normalised))
    monkeypatch.setattr(
        enrollment, "enrolled_label",
        lambda cwd: os.path.basename(dispatch.normalise_root(str(cwd or "")))
        if dispatch.normalise_root(str(cwd or "")) in normalised else "")


@pytest.mark.asyncio
async def test_adhoc_local_argv(daemon, tmp_path, monkeypatch):
    d, _ = daemon
    root = tmp_path / "proj"
    root.mkdir()
    opened: list = []
    _enrol(monkeypatch, root)
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_adhoc_terminal(str(root), "claude",
                                             local_model=TAG)
    assert ok, detail
    assert opened[0]["argv"] == [*LEAD, "/usr/local/bin/claude", "--model", TAG]


@pytest.mark.asyncio
async def test_adhoc_refuses_a_model_on_another_tool(daemon, tmp_path,
                                                     monkeypatch):
    d, _ = daemon
    root = tmp_path / "proj"
    root.mkdir()
    opened: list = []
    _enrol(monkeypatch, root)
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_adhoc_terminal(str(root), "codex",
                                             local_model=TAG)
    assert not ok and opened == []


@pytest.mark.asyncio
@pytest.mark.parametrize("tag", ["-x", "a b", "other:1"])
async def test_adhoc_refuses_a_bad_or_unlisted_tag(daemon, tmp_path,
                                                   monkeypatch, tag):
    d, _ = daemon
    root = tmp_path / "proj"
    root.mkdir()
    opened: list = []
    _enrol(monkeypatch, root)
    _record_spawns(monkeypatch, opened)
    ok, _detail = await d.open_adhoc_terminal(str(root), "claude",
                                              local_model=tag)
    assert not ok and opened == []


@pytest.mark.asyncio
async def test_adhoc_refuses_when_ollama_is_down(daemon, tmp_path, monkeypatch):
    d, _ = daemon
    set_reading(d, _reading(up=False))
    root = tmp_path / "proj"
    root.mkdir()
    opened: list = []
    _enrol(monkeypatch, root)
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_adhoc_terminal(str(root), "claude",
                                             local_model=TAG)
    assert not ok and "Ollama" in detail and opened == []


@pytest.mark.asyncio
async def test_sealed_spawn_terminal_local(daemon, tmp_path, monkeypatch):
    d, _ = daemon
    root = tmp_path / "proj"
    root.mkdir()
    opened: list = []
    _enrol(monkeypatch, root)
    _record_spawns(monkeypatch, opened)
    server = ApiServer(d)
    status, _ctype, body = await server._lan_run(
        "spawn_terminal", {"root": str(root), "tool": "claude", "model": TAG})
    assert status == 200, body
    assert json.loads(body) == {"ok": True, "detail": "started"}
    assert opened[0]["argv"][:2] == [
        "/usr/bin/env", "ANTHROPIC_BASE_URL=http://127.0.0.1:11434"]


@pytest.mark.asyncio
async def test_sealed_spawn_terminal_rejects_a_non_string_model(daemon):
    d, _ = daemon
    server = ApiServer(d)
    status, _c, _b = await server._lan_run(
        "spawn_terminal", {"root": "/x", "tool": "claude", "model": 5})
    assert status == 400


def test_spawn_terminal_request_reads_an_optional_model():
    class _D:
        pass

    from dark_army_daemon.api_server import _Request
    server = ApiServer(_D())
    server.token = "s"
    body = json.dumps({"action": "spawn_terminal", "root": "/a",
                       "tool": "claude", "model": TAG}).encode()
    req = _Request("POST", "/api/action", {},
                   {"content-type": "application/json", "x-bob-token": "s"},
                   body)
    assert server._spawn_terminal_request(req) == ("/a", "claude", TAG)


# --- autopilot ----------------------------------------------------------------


def test_a_step_takes_its_goals_local_choice_on_claude_only():
    goal = {"step_model": CHOICE}
    assert dispatch.goal_step_model(goal, "claude", "") == CHOICE
    assert dispatch.goal_step_model(goal, "codex", "") == ""
    assert dispatch.goal_step_model(goal, "claude", "opus") == "opus"
    assert dispatch.goal_step_model({"step_model": "local:a b"}, "claude",
                                    "") == ""
    assert dispatch.goal_step_model({}, "claude", "") == ""


def test_file_route_gives_each_step_the_model(tmp_path):
    store = BoardStore(tmp_path / "b.db")
    store.connect()
    goal = _make(store, tmp_path, kind="goal")
    plan = tmp_path / "step.md"
    plan.write_text("# step\n")
    result, detail = store.file_route(
        goal["id"], str(tmp_path),
        [{"key": "a", "title": "one", "summary": "s", "plan": str(plan),
          "depends_on": []}],
        [], "sess", NOW, tool="claude", model=CHOICE)
    assert result is not None, detail
    assert result["cards"][0]["model"] == CHOICE
    store.close()


# --- the status-line seam ------------------------------------------------------


def _statusline(model_id, cost=1.5):
    return {"data": {
        "session_id": "sess-1", "model": {"id": model_id},
        "cost": {"total_cost_usd": cost, "total_api_duration_ms": 4000,
                 "total_duration_ms": 9000},
        "context_window": {"total_input_tokens": 5000,
                           "total_output_tokens": 800},
        "rate_limits": {"five_hour": {"used_percentage": 97,
                                      "resets_at": 1234},
                        "seven_day": {"used_percentage": 50,
                                      "resets_at": 99}}}}


def test_statusline_of_a_local_model_costs_nothing_and_has_no_limits(daemon):
    d, _ = daemon
    d._handle_statusline(_statusline(TAG))
    m = d._session_metrics["sess-1"]
    assert m["cost_usd"] == 0.0
    assert m["five_hour_pct"] is None and m["seven_day_pct"] is None
    assert m["five_hour_resets_at"] is None
    assert m["local_model"] == TAG
    assert m["ctx_output_tokens"] == 800


def test_statusline_of_a_claude_model_is_untouched(daemon):
    d, _ = daemon
    d._handle_statusline(_statusline("claude-opus-5-5"))
    m = d._session_metrics["sess-1"]
    assert m["cost_usd"] == 1.5 and m["five_hour_pct"] == 97
    assert not m.get("local_model")


def test_a_local_row_never_furnishes_the_five_hour_bar(daemon):
    from dark_army_daemon import limits
    d, _ = daemon
    d._handle_statusline(_statusline(TAG))
    rows = [{"provider": "claude", "metrics": d._session_metrics["sess-1"]}]
    assert limits.pick_live(limits.claude_payloads(rows)) is None or \
        limits.pick_live(limits.claude_payloads(rows)).get(
            "five_hour_pct") in (None, 0)


# --- hand-off and limit resume skip a local row --------------------------------


def test_account_handoff_skips_a_local_row(daemon):
    d, _ = daemon
    d.set_launch_accounts_enabled(True)
    snapshot = {"working": [{
        "session_id": "sess-1", "provider": "claude", "kind": "",
        "local_model": TAG, "pid": 1,
        "metrics": {"five_hour_pct": 95}}]}
    d._decide_account_handoffs(snapshot)
    policy = d.__dict__.get("_account_handoff")
    assert policy is None or policy.episode("sess-1") is None


# --- the helpers ----------------------------------------------------------------


def test_the_helper_tag_is_empty_by_default(daemon):
    d, _ = daemon
    assert d._helper_local_tag() == ""


def test_the_helper_tag_needs_ollama_up_and_listing_it(daemon):
    d, _ = daemon
    d.set_helpers_local_model(CHOICE)
    assert d._helper_local_tag() == TAG
    set_reading(d, _reading(tags=("other:1",)))
    assert d._helper_local_tag() == ""
    set_reading(d, _reading(up=False))
    assert d._helper_local_tag() == ""


def test_set_helpers_local_model_refuses_a_bad_shape(daemon):
    d, _ = daemon
    d.set_helpers_local_model("local:a b")
    assert d._helper_local_tag() == ""
    d.set_helpers_local_model("")
    assert d._helper_local_tag() == ""


def test_helper_launch_wraps_only_when_set(daemon):
    from dark_army_daemon import session_title
    d, _ = daemon
    plain = session_title.argv("/bin/claude", "x", 0)
    assert d._helper_launch("title", plain, 45)[0] == plain
    d.set_helpers_local_model(CHOICE)
    argv, timeout, tag = d._helper_launch("title", plain, 45)
    assert tag == TAG and timeout == local_models.HELPER_TIMEOUT_SECONDS
    assert argv[:1] == ["/usr/bin/env"]


# --- the dashboard section --------------------------------------------------------


class _StubDaemon:
    def __init__(self, d):
        self._d = d

    def __getattr__(self, name):
        return getattr(self._d, name)


def test_state_local_model_section(daemon):
    d, _ = daemon
    state = local_usage.empty()
    state, _, _ = local_usage.observe(state, [{
        "session_id": "s1", "local_model": TAG, "stop_failures": 0,
        "metrics": {"ctx_input_tokens": 12000, "ctx_output_tokens": 3000,
                    "api_duration_ms": 60000, "duration_ms": 90000,
                    "local_model": TAG}}], time.time())
    state, _, _ = local_usage.observe(state, [], time.time())
    d._local_usage = state
    server = ApiServer(d)
    section = server.state()["local_model"]
    assert section["state"] == "up"
    today = section["today"]
    for key in ("sessions", "tokens_in", "tokens_out", "tok_s", "saved_usd"):
        assert key in today
    assert today["sessions"] == 1 and today["tokens_in"] == 12000
    assert today["tok_s"] == 50.0
    # the sealed door's own state read carries every figure, and nothing
    # secret rides it
    import asyncio
    status, _c, raw = asyncio.run(server._sealed_run(
        "state", {}, "fixture", actions=server.LAN_ACTIONS,
        check_lease=False, record=False))
    assert status == 200
    picture = json.loads(raw)
    sealed_today = picture["local_model"]["today"]
    for key in ("sessions", "tokens_in", "tokens_out", "tok_s", "saved_usd"):
        assert key in sealed_today, key
    assert sealed_today["sessions"] == 1
    blob = json.dumps(picture["local_model"])
    assert "127.0.0.1" not in blob and "token" not in blob.lower().replace(
        "tokens_in", "").replace("tokens_out", "")


def test_local_model_is_omittable_and_not_loopback_only():
    assert "local_model" in api_server._OMITTABLE_SECTIONS
    assert "local_model" not in api_server._LOOPBACK_ONLY_SECTIONS


def test_the_speed_test_is_loopback_only():
    assert "local_model_speed_test" not in ApiServer.LAN_ACTIONS
    assert "local_model_speed_test" not in ApiServer.REMOTE_ACTIONS


@pytest.mark.asyncio
async def test_the_speed_test_refuses_while_a_local_row_is_live(daemon):
    d, _ = daemon
    d._live_local_rows = [{"session_id": "s1"}]
    ok, detail = await d.run_local_speed_test()
    assert not ok and "working" in detail


@pytest.mark.asyncio
async def test_the_speed_test_refuses_when_ollama_is_down(daemon):
    d, _ = daemon
    set_reading(d, _reading(up=False))
    ok, detail = await d.run_local_speed_test()
    assert not ok and "Ollama" in detail


# --- the card's line ---------------------------------------------------------------


def test_a_card_that_ran_locally_says_so(daemon, tmp_path):
    d, store = daemon
    card = _make(store, tmp_path, model=CHOICE)
    state = local_usage.empty()
    state, _, _ = local_usage.observe(
        state, [{"session_id": "s1", "local_model": TAG, "stop_failures": 0,
                 "metrics": {"ctx_input_tokens": 41000,
                             "ctx_output_tokens": 6200,
                             "api_duration_ms": 163000, "duration_ms": 1,
                             "local_model": TAG}}],
        NOW, card_by_sid={"s1": card["id"]})
    state, _, _ = local_usage.observe(state, [], NOW + 5)
    d._local_usage = state
    decorated = d._decorate_card_for_snapshot(store.get(card["id"]), {})
    assert decorated["local_line"].startswith("Ran on this Mac \u00b7 " + TAG)
    plain = _make(store, tmp_path)
    assert d._decorate_card_for_snapshot(store.get(plain["id"]), {}).get(
        "local_line", "") == ""


# --- the catalogue ------------------------------------------------------------------


def test_the_catalogue_lists_local_choices_under_claude(daemon):
    d, _ = daemon
    models = d._model_catalogue()
    assert models["claude"][-1] == CHOICE
    assert models["codex"] == list(dispatch.MODELS["codex"])
    efforts = d._effort_catalogue()
    assert efforts["claude"][CHOICE] == []


def test_the_catalogue_keeps_the_choice_while_ollama_is_down(daemon):
    d, _ = daemon
    d._local_known = [TAG]
    set_reading(d, _reading(up=False))
    assert CHOICE in d._model_catalogue()["claude"]


def test_with_nothing_known_the_catalogue_is_the_static_one(daemon):
    d, _ = daemon
    d._local_known = []
    set_reading(d, _reading(up=False))
    assert d._model_catalogue()["claude"] == list(dispatch.MODELS["claude"])


# --- the settings and doors ---------------------------------------------------------


def test_ledger_path_is_private():
    from dark_army_daemon import paths
    assert paths.LOCAL_USAGE_PATH.name == "local-usage.json"
    assert paths.LOCAL_USAGE_PATH.name in paths._PRIVATE_FILES


def test_the_preference_has_a_default():
    from dark_army_menubar import preferences
    assert preferences.DEFAULTS["helpers_local_model"] == ""


def test_the_diary_kinds_exist_and_read_as_sentences():
    from dark_army_daemon import analytics, event_log
    for kind in ("local_run_ended", "local_launch_refused",
                 "local_speed_tested"):
        assert kind in event_log.KINDS
        assert kind in analytics.DIARY_EVENTS


def test_the_panel_event_is_declared():
    from dark_army_daemon import panel_analytics
    assert "local_model_chosen" in panel_analytics.PANEL_EVENTS
