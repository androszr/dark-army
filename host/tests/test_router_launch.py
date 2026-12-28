# host/tests/test_router_launch.py
"""A card, a terminal or a limit switch on a model the model router offers:
the store, the guard, the argv, the launch seams with the spawners stubbed,
the status-line seam, the board snapshot and the key's secrecy
(`docs/local-model.md`, *The model router*).

The router is never reached: every reading is injected into the daemon."""

import json
import stat
import os
import time

import pytest

from dark_army_daemon import analytics
from dark_army_daemon import board
from dark_army_daemon import dispatch
from dark_army_daemon import enrollment
from dark_army_daemon import event_log
from dark_army_daemon import paths
from dark_army_daemon import router_models
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

NAME = "ollama/qwen3:8b"
CHOICE = "router:" + NAME
LEAD = ["/usr/bin/env", *router_models.env_pairs(NAME)]
KEY = "sk-router-secret-9999"


def set_router(d, enabled=True, models=(NAME,), up=True, typed=()):
    d.set_model_router(enabled, list(typed))
    d._router_reading = ({"up": True, "needs_key": False, "listed": bool(models),
                          "models": list(models)} if up
                         else router_models.unavailable())
    d._router_reading_at = time.monotonic()
    d._router_reading_wall = time.time()


@pytest.fixture
def daemon(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "ROUTER_SETTINGS_PATH",
                        tmp_path / "router-settings.json")
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.board_dispatch_enabled = True
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    d.__dict__["_local_usage_path"] = tmp_path / "local-usage.json"
    d._log_event = lambda kind, **f: d.__dict__.setdefault(
        "_events", []).append((kind, f))
    set_router(d)
    try:
        yield d, store
    finally:
        store.close()


def _events(d):
    return d.__dict__.get("_events", [])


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


def _enrol(monkeypatch, *roots):
    normalised = {dispatch.normalise_root(str(r)) for r in roots}
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: set(normalised))
    monkeypatch.setattr(
        enrollment, "enrolled_label",
        lambda cwd: os.path.basename(dispatch.normalise_root(str(cwd or "")))
        if dispatch.normalise_root(str(cwd or "")) in normalised else "")


# --- the store ---------------------------------------------------------------


def test_model_allowed_accepts_a_router_choice_on_claude_only(tmp_path):
    assert board.model_allowed("claude", CHOICE)
    assert not board.model_allowed("codex", CHOICE)
    assert not board.model_allowed("claude", "router:-x")
    assert not board.model_allowed("claude", "router:")
    store = BoardStore(tmp_path / "b.db")
    store.connect()
    assert _make(store, tmp_path, model=CHOICE)["model"] == CHOICE
    store.close()


# --- the argv ---------------------------------------------------------------


def test_router_helpers_and_efforts():
    assert dispatch.router_name(CHOICE) == NAME
    assert dispatch.router_name("local:x") == ""
    assert dispatch.is_router_choice(CHOICE)
    assert dispatch.efforts_for("claude", CHOICE) == ()


def test_argv_for_a_router_choice():
    assert dispatch.argv_for("claude", "/bin/claude", "p", model=CHOICE,
                             effort="high") == [
        "/bin/claude", "--model", NAME, "p"]


def test_router_argv_ordering_with_and_without_a_settings_file():
    base = ["/bin/claude", "--model", NAME, "the prompt"]
    plain = dispatch.router_argv(base, NAME)
    assert plain == [*LEAD, *base]
    withfile = dispatch.router_argv(base, NAME, "/s/router-settings.json")
    assert withfile[:len(LEAD)] == LEAD
    rest = withfile[len(LEAD):]
    assert rest == ["/bin/claude", "--settings", "/s/router-settings.json",
                    "--model", NAME, "the prompt"]
    assert withfile[-1] == "the prompt"
    assert not any(a.startswith("CLAUDE_CONFIG_DIR=") for a in withfile)
    # a malformed name leaves the argv alone
    assert dispatch.router_argv(base, "-x") == base


# --- the guard ---------------------------------------------------------------


def _card(root="/r", **kw):
    return {"id": "c1", "column_name": "backlog", "tool": "claude",
            "model": CHOICE, "prompt": "go", "title": "t", "project": "p",
            "root": str(root), "effort": "", **kw}


def _guard(card, **kw):
    return dispatch.guard(card, roots=[card["root"]], in_flight=[],
                          now=1.8e9, **kw)


def test_guard_accepts_a_listed_router_choice(tmp_path):
    ok, detail = _guard(_card(tmp_path), router_models=[NAME])
    assert ok, detail


def test_guard_refuses_when_the_router_is_not_offering_it():
    ok, detail = _guard(_card(), router_models=["other"])
    assert not ok and detail == dispatch.ROUTER_MODEL_UNAVAILABLE_REFUSAL.format(
        name=NAME)
    assert not dispatch.is_transient(detail)


def test_guard_with_no_router_models_refuses_every_router_choice():
    ok, detail = _guard(_card())
    assert not ok and detail.startswith("the model router ")


def test_guard_never_accepts_a_router_choice_on_codex():
    ok, detail = _guard(_card(tool="codex"), router_models=[NAME])
    assert not ok and "does not offer for codex" in detail


# --- the account wrap -------------------------------------------------------------


@pytest.mark.asyncio
async def test_account_wrap_router_adds_no_account_and_no_remote_control(
        daemon):
    d, _ = daemon
    d.set_launch_accounts_enabled(True)
    argv, label = await d._account_wrap(
        "claude", ["/bin/claude", "--model", NAME, "p"], router=NAME)
    assert argv == [*LEAD, "/bin/claude", "--model", NAME, "p"]
    assert label == ""
    assert not any(a.startswith("CLAUDE_CONFIG_DIR=") for a in argv)
    assert not any(a.startswith("--remote-control") for a in argv)


@pytest.mark.asyncio
async def test_account_wrap_router_adds_the_settings_path_when_the_file_exists(
        daemon):
    d, _ = daemon
    paths.ROUTER_SETTINGS_PATH.write_text(
        json.dumps(router_models.settings_body(KEY)))
    argv, _ = await d._account_wrap(
        "claude", ["/bin/claude", "p"], router=NAME)
    assert argv[len(LEAD):] == ["/bin/claude", "--settings",
                                str(paths.ROUTER_SETTINGS_PATH), "p"]
    assert KEY not in " ".join(argv)


@pytest.mark.asyncio
async def test_an_older_router_file_gains_the_offer_switch(
        daemon, caplog, monkeypatch):
    d, _ = daemon
    caplog.set_level("DEBUG")
    old = {"env": {"ANTHROPIC_AUTH_TOKEN": KEY}, "theme": "dark"}
    paths.ROUTER_SETTINGS_PATH.write_text(json.dumps(old))
    # Another writer's temp file is never ours to truncate.
    other = paths.ROUTER_SETTINGS_PATH.with_name(
        f"{paths.ROUTER_SETTINGS_PATH.name}.{os.getpid()}.tmp")
    other.write_text("theirs")
    argv, _ = await d._account_wrap(
        "claude", ["/bin/claude", "p"], router=NAME)
    assert str(paths.ROUTER_SETTINGS_PATH) in argv
    assert json.loads(paths.ROUTER_SETTINGS_PATH.read_text()) == {
        **old, "skillOverrides": {"auto-mode-setup": "off"}}
    assert stat.S_IMODE(paths.ROUTER_SETTINGS_PATH.stat().st_mode) == 0o600
    assert KEY not in caplog.text
    assert other.read_text() == "theirs"
    # A key cleared while the file was being rewritten stays cleared.
    paths.ROUTER_SETTINGS_PATH.write_text(json.dumps(old))
    dump = json.dump

    def cleared(*a, **kw):
        paths.ROUTER_SETTINGS_PATH.unlink()
        dump(*a, **kw)

    monkeypatch.setattr(router_models.json, "dump", cleared)
    assert router_models.ensure_offer_off(paths.ROUTER_SETTINGS_PATH) is False
    assert not paths.ROUTER_SETTINGS_PATH.exists()


# --- starting a card ---------------------------------------------------------------


async def _start(d, store, monkeypatch, root, **kw):
    monkeypatch.setattr(d, "_known_project_roots",
                        lambda: {dispatch.normalise_root(str(root))})
    card = _make(store, root, **kw)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    return card, ok, detail


@pytest.mark.slow
@pytest.mark.asyncio
async def test_dispatch_card_router_argv(daemon, tmp_path, monkeypatch):
    d, store = daemon
    d.set_launch_accounts_enabled(True)
    opened: list = []
    _record_spawns(monkeypatch, opened)
    card, ok, detail = await _start(d, store, monkeypatch, tmp_path,
                                    model=CHOICE)
    assert ok, detail
    argv = opened[0]["argv"]
    assert argv[:2] == ["/usr/bin/env",
                        "ANTHROPIC_BASE_URL=http://127.0.0.1:3456"]
    assert argv[len(LEAD):][:3] == ["/usr/local/bin/claude", "--model", NAME]
    assert "--name" not in argv and "--remote-control=" not in argv
    assert store.get(card["id"])["run_account"] == ""
    assert "router_launch_started" in [k for k, _ in _events(d)]
    assert NAME in d._router_launched


@pytest.mark.slow
@pytest.mark.asyncio
async def test_start_is_refused_in_words_when_the_router_is_down(
        daemon, tmp_path, monkeypatch):
    d, store = daemon
    set_router(d, up=False)
    opened: list = []
    _record_spawns(monkeypatch, opened)
    card, ok, detail = await _start(d, store, monkeypatch, tmp_path,
                                    model=CHOICE)
    assert not ok and opened == []
    assert "model router" in detail
    assert ("router_launch_refused",
            {"detail": {"reason": "down", "kind": "card"}}) in _events(d)


@pytest.mark.slow
@pytest.mark.asyncio
async def test_start_is_refused_while_the_switch_is_off(
        daemon, tmp_path, monkeypatch):
    d, store = daemon
    set_router(d, enabled=False)
    opened: list = []
    _record_spawns(monkeypatch, opened)
    card, ok, detail = await _start(d, store, monkeypatch, tmp_path,
                                    model=CHOICE)
    assert not ok and opened == []
    assert _events(d)[-1][1]["detail"]["reason"] == "off"


# --- a new terminal ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_adhoc_router_argv(daemon, tmp_path, monkeypatch):
    d, _ = daemon
    root = tmp_path / "proj"
    root.mkdir()
    opened: list = []
    _enrol(monkeypatch, root)
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_adhoc_terminal(str(root), "claude",
                                             local_model=CHOICE)
    assert ok, detail
    assert opened[0]["argv"] == [*LEAD, "/usr/local/bin/claude", "--model",
                                 NAME]
    assert NAME in d._router_launched


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["router:-x", "router:other/x", "router:"])
async def test_adhoc_refuses_a_bad_or_unoffered_name(daemon, tmp_path,
                                                     monkeypatch, model):
    d, _ = daemon
    root = tmp_path / "proj"
    root.mkdir()
    opened: list = []
    _enrol(monkeypatch, root)
    _record_spawns(monkeypatch, opened)
    ok, _detail = await d.open_adhoc_terminal(str(root), "claude",
                                              local_model=model)
    assert not ok and opened == []


@pytest.mark.asyncio
async def test_adhoc_router_refuses_when_down_or_off_and_on_other_tools(
        daemon, tmp_path, monkeypatch):
    d, _ = daemon
    root = tmp_path / "proj"
    root.mkdir()
    opened: list = []
    _enrol(monkeypatch, root)
    _record_spawns(monkeypatch, opened)
    set_router(d, up=False)
    ok, detail = await d.open_adhoc_terminal(str(root), "claude",
                                             local_model=CHOICE)
    assert not ok and "model router" in detail
    set_router(d, enabled=False)
    ok, _ = await d.open_adhoc_terminal(str(root), "claude",
                                        local_model=CHOICE)
    assert not ok
    set_router(d)
    ok, _ = await d.open_adhoc_terminal(str(root), "codex",
                                        local_model=CHOICE)
    assert not ok and opened == []


# --- the catalogue and the board snapshot ----------------------------------------------


def test_catalogue_carries_router_choices_with_the_switch_on_only(daemon):
    d, _ = daemon
    assert d._model_catalogue()["claude"][-1] == CHOICE
    assert d._effort_catalogue()["claude"][CHOICE] == []
    set_router(d, enabled=False)
    assert CHOICE not in d._model_catalogue()["claude"]
    assert CHOICE not in d._effort_catalogue()["claude"]


def test_catalogue_adds_typed_names(daemon):
    d, _ = daemon
    set_router(d, models=(), typed=("typed/one",))
    assert "router:typed/one" in d._model_catalogue()["claude"]


def test_board_snapshot_router_models_and_note(daemon):
    d, _ = daemon
    snap = d._build_board_state()
    assert snap["router_models"] == [CHOICE]
    assert snap["router_note"] == router_models.ROUTER_CAVEAT
    assert CHOICE in snap["models"]["claude"]
    set_router(d, enabled=False)
    snap = d._build_board_state()
    assert snap["router_models"] == []
    assert CHOICE not in snap["models"]["claude"]


# --- the status-line seam ------------------------------------------------------------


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


def test_statusline_of_a_router_model_is_marked_and_unmeasured(daemon):
    d, _ = daemon
    d._router_launch_started("card", NAME)
    d._handle_statusline(_statusline(NAME))
    m = d._session_metrics["sess-1"]
    assert m["router_model"] == NAME
    assert m["cost_usd"] is None
    assert m["five_hour_pct"] is None and m["seven_day_pct"] is None
    # an Ollama-shaped router name is never counted as a local model
    assert not m.get("local_model")


def test_a_launched_name_is_marked_even_when_not_listed(daemon):
    d, _ = daemon
    set_router(d, models=())
    d._router_launch_started("card", "x/unlisted")
    d._handle_statusline(_statusline("x/unlisted"))
    assert d._session_metrics["sess-1"]["router_model"] == "x/unlisted"


def test_a_claude_status_line_is_untouched(daemon):
    d, _ = daemon
    d._handle_statusline(_statusline("claude-opus-5-5"))
    m = d._session_metrics["sess-1"]
    assert m["cost_usd"] == 1.5 and m["five_hour_pct"] == 97
    assert not m.get("router_model")


def test_with_the_switch_off_an_ollama_name_is_local_again(daemon):
    d, _ = daemon
    set_router(d, enabled=False)
    d._handle_statusline(_statusline(NAME))
    assert d._session_metrics["sess-1"].get("local_model") == NAME


def test_the_row_carries_router_model_and_resume_and_handoff_skip_it(daemon):
    d, _ = daemon
    d._router_launch_started("card", NAME)
    d._handle_statusline(_statusline(NAME))
    out = d._enrich_agent_stubs([{"session_id": "sess-1", "pid": 1,
                                  "_category": "waiting", "cwd": ""}])
    rows = [r for b in out.values() for r in b]
    assert rows[0]["router_model"] == NAME
    d.set_launch_accounts_enabled(True)
    d._decide_account_handoffs({"waiting": [{
        "session_id": "sess-1", "provider": "claude", "kind": "",
        "router_model": NAME, "pid": 1, "metrics": {"five_hour_pct": 95}}]})
    policy = d.__dict__.get("_account_handoff")
    assert policy is None or policy.episode("sess-1") is None


# --- probing -----------------------------------------------------------------------------


def test_with_the_switch_off_the_probe_is_never_called(daemon, monkeypatch):
    d, _ = daemon

    def boom(*a, **k):
        raise AssertionError("the router must not be contacted")

    monkeypatch.setattr(router_models, "probe", boom)
    set_router(d, enabled=False)
    d._router_reading_at = None
    d._router_refresh()


def test_the_refresh_probes_when_on_and_memoises(daemon, monkeypatch):
    d, _ = daemon
    calls = []

    def probe(fetch=None, key=""):
        calls.append(key)
        return {"up": True, "needs_key": False, "listed": True,
                "models": ["a/b"]}

    monkeypatch.setattr(router_models, "probe", probe)
    paths.ROUTER_SETTINGS_PATH.write_text(
        json.dumps(router_models.settings_body(KEY)))
    d._router_reading_at = None
    d._router_refresh()
    d._router_refresh()
    assert calls == [KEY]
    assert d._router_choices() == ["a/b"]
    assert d.model_router_snapshot()["key_set"] is True
    assert ("model_router_changed", {"detail": {
        "state": "up", "models": 1, "source": "listed"}}) in _events(d)


# --- the key never leaves ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_key_is_in_no_argv_and_no_snapshot(daemon, tmp_path,
                                                     monkeypatch):
    d, _ = daemon
    paths.ROUTER_SETTINGS_PATH.write_text(
        json.dumps(router_models.settings_body(KEY)))
    d._router_key_set = True
    root = tmp_path / "proj"
    root.mkdir()
    opened: list = []
    _enrol(monkeypatch, root)
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_adhoc_terminal(str(root), "claude",
                                             local_model=CHOICE)
    assert ok, detail
    argv = opened[0]["argv"]
    assert "--settings" in argv and KEY not in " ".join(argv)
    assert KEY not in json.dumps(d.model_router_snapshot())
    assert KEY not in json.dumps(d._build_board_state(), default=str)


# --- the words and the diary ------------------------------------------------------------------------


def test_the_diary_kinds_exist_and_map_with_enumerated_properties():
    for kind in ("model_router_changed", "router_launch_started",
                 "router_launch_refused"):
        assert kind in event_log.KINDS and kind in analytics.DIARY_EVENTS
        assert event_log.sentence(kind, state="up", reason="down")
    ev, props = analytics.event_from_diary(
        "router_launch_refused",
        {"detail": {"reason": "a sentence", "kind": "card", "model": NAME}})
    assert ev == "router_launch_refused"
    assert props == {"reason": "down", "kind": "card"}
    ev, props = analytics.event_from_diary(
        "model_router_changed",
        {"detail": {"state": "up", "models": 500, "source": "listed",
                    "name": NAME}})
    assert props == {"state": "up", "models": 50, "source": "listed"}
    ev, props = analytics.event_from_diary(
        "router_launch_started", {"detail": {"kind": "switch", "x": 1}})
    assert props == {"kind": "switch"}
    _, props = analytics.event_from_diary(
        "session_switched_local", {"detail": {"kind": "card",
                                              "backend": "router"}})
    assert props["backend"] == "router"


def test_panel_event_takes_a_backend():
    from dark_army_daemon import panel_analytics
    assert "backend" in panel_analytics.PANEL_EVENTS["local_model_chosen"]


def test_the_section_is_loopback_only_and_omittable():
    from dark_army_daemon import api_server
    assert "model_router" in api_server._OMITTABLE_SECTIONS
    assert "model_router" in api_server._LOOPBACK_ONLY_SECTIONS


def test_the_address_lives_in_one_module():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1] / "dark_army_daemon"
    hits = [p.name for p in root.glob("*.py")
            if "127.0.0.1:3456" in p.read_text()]
    assert hits == ["router_models.py"]
    for p in list(root.glob("*.py")) + list(
            (root.parent / "dark_army_menubar").glob("*.py")):
        text = p.read_text()
        assert "service.json" not in text and "config.sqlite" not in text


# --- classification is by launch, sticky, never by name alone ----------------------------


def test_a_name_match_without_a_launch_is_not_a_router_session(daemon):
    d, _ = daemon
    set_router(d, models=("claude-sonnet-4-5",))
    d._handle_statusline(_statusline("claude-sonnet-4-5"))
    m = d._session_metrics["sess-1"]
    assert not m.get("router_model")
    assert m["cost_usd"] == 1.5 and m["five_hour_pct"] == 97


def test_a_launched_session_stays_router_when_the_router_goes_down(daemon):
    d, _ = daemon
    d._router_launch_started("card", NAME)
    d._handle_statusline(_statusline(NAME))
    set_router(d, up=False)
    d._handle_statusline(_statusline(NAME))
    m = d._session_metrics["sess-1"]
    assert m["router_model"] == NAME and not m.get("local_model")


def test_an_ollama_tag_of_the_same_name_stays_local_for_another_session(daemon):
    d, _ = daemon
    d._router_launch_started("card", NAME)
    d._handle_statusline(_statusline(NAME))
    other = _statusline(NAME)
    other["data"]["session_id"] = "sess-2"
    d._handle_statusline(other)
    assert d._session_metrics["sess-1"]["router_model"] == NAME
    assert d._session_metrics["sess-2"].get("local_model") == NAME
    assert not d._session_metrics["sess-2"].get("router_model")


def test_a_switch_records_its_minted_session_id(daemon):
    d, _ = daemon
    d._router_launch_started("switch", NAME, sid="sess-1")
    d._handle_statusline(_statusline(NAME))
    assert d._session_metrics["sess-1"]["router_model"] == NAME


def test_a_launch_claim_goes_stale(daemon):
    d, _ = daemon
    d._router_launch_started("card", NAME)
    d._router_pending = [(NAME, time.time() - 10_000)]
    d._handle_statusline(_statusline(NAME))
    assert not d._session_metrics["sess-1"].get("router_model")


@pytest.mark.asyncio
async def test_limit_resume_defers_to_an_account_hand_off(daemon):
    from dark_army_daemon import account_handoff as ah
    d, _ = daemon
    policy = d._handoff_policy()
    policy.open(ah.Episode(
        sid="sess-1", kind="card", mode="rate_limit", lineage="l", to_id="a",
        to_label="A", from_id="main", from_label="Main", pct=None,
        opened_at=time.time(), state=ah.LAUNCHING))
    from dark_army_daemon import limit_resume
    d._active_notifications["sess-1"] = {"limit": True}
    import unittest.mock as mock
    with mock.patch.object(limit_resume, "is_limit_card", lambda c: True):
        sent, detail = await d._limit_resume_now("sess-1", 123)
    assert sent is False and "hand-off" in detail
