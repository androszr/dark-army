"""Lead Agents' extra conversations on the local model.

Comm's + may open a new conversation on an Ollama model behind a Settings
switch (`docs/local-model.md`, *Lead Agents on the local model*). The
Ollama reading is injected; Ollama is never reached. Exemplar:
`test_mission_tabs.py`.
"""

import json
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (analytics, daemon_board, devices, dispatch,
                              launch_accounts, local_models, local_usage, mission,
                              panel_analytics)
from dark_army_daemon.api_server import ApiServer, _Request
from tests.test_mission_control import (  # noqa: F401 — fixtures
    FORBIDDEN, _close_all, _enrol, _real_spawn, checkout, daemon)

TAG = "qwen3.8:27b"
LEAD = ["/usr/bin/env", *dispatch.LEAN_ENV, *local_models.env_pairs(TAG)]
THIS_MAC = ["inkling-2-mini:q4", "hf.co/unsloth/Inkling-2-Mini-GGUF:UD-Q4_K_XL",
            "gemma4:31b", "qwen3.8:27b", "qwen3.6:27b"]
REPO = Path(__file__).resolve().parents[2]


def _reading(up=True, tags=(TAG,)):
    if not up:
        return local_models.unavailable()
    return local_models.parse_reading(
        {"version": "0.40.24"},
        {"models": [{"name": t, "size": 1, "capabilities": ["tools"]}
                    for t in tags]},
        {"models": []})


def set_reading(d, reading):
    d._local_reading = reading
    d._local_reading_at = time.monotonic()
    d._local_reading_wall = time.time()


def _ready(d):
    d._mission_attempt = 0.0
    d._adhoc_launches.clear()


# --- the suggestion ----------------------------------------------------------


def test_suggest_tag_prefers_the_strongest_installed():
    assert local_models.suggest_tag(THIS_MAC) == "qwen3.8:27b"
    assert local_models.suggest_tag(
        [t for t in THIS_MAC if t != "qwen3.8:27b"]
        + ["muse-glimmer-1.5:latest"]) == "muse-glimmer-1.5:latest"
    assert local_models.suggest_tag(
        ["inkling-2-mini:q4", "gemma4:31b"]) == "gemma4:31b"
    assert local_models.suggest_tag(
        ["zeta:1b", "alpha:2b"]) == "zeta:1b"
    assert local_models.suggest_tag([]) == ""


def test_suggest_tag_honours_a_listed_choice_only():
    assert local_models.suggest_tag(THIS_MAC, "gemma4:31b") == "gemma4:31b"
    assert local_models.suggest_tag(THIS_MAC, "gone:7b") == "qwen3.8:27b"
    assert local_models.suggest_tag(["qwen3.8:27b"], "qwen3.8:27b\n") \
        == "qwen3.8:27b"
    assert local_models.suggest_tag(THIS_MAC, "qwen3.6:27b\n") == "qwen3.8:27b"


def test_mission_offer_words_and_privacy():
    off = local_models.mission_offer(False, THIS_MAC, THIS_MAC, "")
    assert off["offered"] is False
    down = local_models.mission_offer(True, [], ["qwen3.6:27b"], "")
    assert down["offered"] is False and down["suggested"] == "qwen3.6:27b"
    up = local_models.mission_offer(True, THIS_MAC, THIS_MAC, "")
    assert up["offered"] is True
    assert up["label"] == "Local \u00b7 qwen3.8:27b"
    assert up["caveat"] == local_models.CAVEAT
    blob = json.dumps(up)
    assert "11434" not in blob and "http" not in blob


# --- a local tab -------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_local_tab_runs_on_the_model_with_no_account(
        daemon, checkout, monkeypatch, tmp_path):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    set_reading(d, _reading(tags=(TAG, "qwen3.6:27b")))
    d.set_mission_local_enabled(True)

    async def boom(*_a, **_k):
        raise AssertionError("an account wrap on a local tab")
    monkeypatch.setattr(d, "_wrap_on_account", boom)
    # Every Claude tab weighs Main's limit (21 Dec 2026), the local one never.
    weighed: list = []
    monkeypatch.setattr(d, "_mission_tab_account", lambda: (
        weighed.append(1), (launch_accounts.main_account(), "off"))[1])
    diary: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: diary.append((kind, kw)))
    try:
        ok, main = await d.open_mission()
        assert ok, main
        _ready(d)
        ok, claude_tab = await d.open_mission_tab()
        assert ok, claude_tab
        claude = opened[-1]["argv"]
        _ready(d)
        d.set_launch_accounts_enabled(True)
        ok, tab = await d.open_mission_tab(local_model=TAG)
        assert ok, tab
        assert len(weighed) == 2        # the main tab and the Claude tab
        argv = opened[-1]["argv"]
        assert argv[:len(LEAD) + 7] == LEAD + [
            "/usr/local/bin/claude", *dispatch.LEAN_FLAGS, "--model", TAG]
        assert argv[len(LEAD)] == claude[0]
        assert argv[-1] == mission.OPENING_PROMPT
        assert "--name" in argv
        for flag in ("--agents", "--allowed-tools"):
            assert argv[argv.index(flag) + 1] == claude[claude.index(flag) + 1]
        assert not any(str(a).startswith("CLAUDE_CONFIG_DIR=") for a in argv)
        assert not any(str(a).startswith(dispatch.REMOTE_CONTROL_FLAG)
                       for a in argv)
        assert opened[-1]["stamp"] == opened[-2]["stamp"]
        entry = next(e for e in d._mission["extras"] if e["id"] == tab)
        assert entry["local_model"] == TAG
        snap = d.mission_snapshot()
        local = next(t for t in snap["tabs"] if t["id"] == tab)
        assert local["local_model"] == TAG
        assert snap["local_offer"]["offered"] is True
        assert not any(k in snap for k in FORBIDDEN)
        saved = json.loads((tmp_path / "mission.json").read_text())
        assert {e["id"]: e["local_model"] for e in saved["extras"]} == {
            claude_tab: "", tab: TAG}
        assert ("mission_tab_opened", {"detail": {"kind": "local"}}) in diary
        assert ("mission_tab_opened", {"detail": {"kind": "claude"}}) in diary
    finally:
        await _close_all(d)


@pytest.mark.asyncio
async def test_a_claude_tab_is_what_it_was(daemon, checkout, monkeypatch):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    set_reading(d, _reading())
    try:
        await d.open_mission()
        _ready(d)
        ok, tab = await d.open_mission_tab()
        assert ok, tab
        argv = opened[-1]["argv"]
        # A Claude tab rides Lead Agents' own model row, never a local tag.
        assert argv[0] == "/usr/local/bin/claude"
        assert argv.count("--model") == 1 and TAG not in argv
        entry = next(e for e in d._mission["extras"] if e["id"] == tab)
        # The pre-change path, called directly under the same stubs: the
        # whole argv is equal byte for byte once each run's own session id
        # is named.
        _ready(d)
        ok, detail, spawned = await d._spawn_mission_terminal(least_used=True)
        assert ok, detail
        direct = opened[-1]["argv"]
        assert direct is not argv

        def norm(a, sid):
            return [str(x).replace(sid, "SID") for x in a]
        assert norm(argv, entry["session_id"]) == norm(direct, spawned[4])
        snap = d.mission_snapshot()
        assert snap["tabs"][0]["local_model"] == ""
        assert snap["local_offer"]["offered"] is False
    finally:
        await _close_all(d)


@pytest.mark.asyncio
async def test_the_switch_off_refuses_in_words_and_spawns_nothing(
        daemon, checkout, monkeypatch):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    set_reading(d, _reading())
    try:
        await d.open_mission()
        n = len(opened)
        _ready(d)
        result = await d.open_mission_tab(local_model=TAG)
        assert result == (False, daemon_board.MISSION_LOCAL_OFF_REFUSAL)
        assert len(opened) == n
    finally:
        await _close_all(d)


@pytest.mark.asyncio
async def test_ollama_down_or_missing_refuses_and_never_falls_back(
        daemon, checkout, monkeypatch):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    d.set_mission_local_enabled(True)
    diary: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: diary.append((kind, kw)))
    try:
        await d.open_mission()
        n = len(opened)
        _ready(d)
        set_reading(d, _reading(up=False))
        ok, detail = await d.open_mission_tab(local_model=TAG)
        assert not ok
        assert detail == dispatch.LOCAL_MODEL_UNAVAILABLE_REFUSAL.format(tag=TAG)
        assert ("local_launch_refused",
                {"detail": {"reason": "down", "kind": "mission"}}) in diary
        set_reading(d, _reading(tags=("other:1b",)))
        ok, detail = await d.open_mission_tab(local_model=TAG)
        assert not ok
        assert ("local_launch_refused",
                {"detail": {"reason": "missing", "kind": "mission"}}) in diary
        set_reading(d, _reading())
        for bad in ("a b", "x\n", "-flag", "../x"):
            ok, _detail = await d.open_mission_tab(local_model=bad)
            assert not ok
        assert len(opened) == n and not d._mission.get("extras")
    finally:
        await _close_all(d)


# --- the doors ---------------------------------------------------------------


def _post(body: dict):
    return _Request("POST", "/api/action", {},
                    {"content-type": "application/json",
                     "x-bob-token": "t"}, json.dumps(body).encode())


@pytest.mark.asyncio
async def test_the_panel_door_reads_one_optional_model():
    class _Daemon:
        open_mission_tab = AsyncMock(return_value=(True, "abcd"))
    server = ApiServer(_Daemon())
    status, _c, _b = await server._mission(
        "mission_tab_open", _post({"action": "mission_tab_open", "model": 5}))
    assert status == 400
    _Daemon.open_mission_tab.assert_not_awaited()
    status, _c, _b = await server._mission(
        "mission_tab_open", _post({"action": "mission_tab_open",
                                   "model": "x" * 101}))
    assert status == 400
    status, _c, _b = await server._mission(
        "mission_tab_open", _post({"action": "mission_tab_open",
                                   "model": TAG}))
    assert status == 200
    _Daemon.open_mission_tab.assert_awaited_once_with(local_model=TAG)
    _Daemon.open_mission_tab.reset_mock()
    status, _c, _b = await server._mission(
        "mission_tab_open", _post({"action": "mission_tab_open"}))
    assert status == 200
    _Daemon.open_mission_tab.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_a_phone_passes_the_model_and_the_bot_loses_it(monkeypatch):
    class _Daemon:
        open_mission_tab = AsyncMock(return_value=(True, "abcd"))
    server = ApiServer(_Daemon())
    monkeypatch.setattr(devices, "is_bot", lambda _id: False)
    await server._lan_run("mission_tab_open", {"model": TAG}, "phone-1")
    _Daemon.open_mission_tab.assert_awaited_once_with(local_model=TAG)
    _Daemon.open_mission_tab.reset_mock()
    monkeypatch.setattr(devices, "is_bot", lambda _id: True)
    await server._lan_run("mission_tab_open", {"model": TAG}, "bot-1")
    _Daemon.open_mission_tab.assert_awaited_once_with()


# --- hand-off, the review, settings, the ledger ------------------------------


@pytest.mark.asyncio
async def test_a_local_tab_is_never_a_handoff_candidate(
        daemon, checkout, monkeypatch):
    d, _store = daemon
    d._set_mission_extras([
        {"id": "aa", "handle": "h1", "session_id": "sid-local",
         "local_model": TAG},
        {"id": "bb", "handle": "h2", "session_id": "sid-claude"}])
    assert d._handoff_kind_of("sid-local") == ("", "", None)
    assert d._handoff_kind_of("sid-claude")[0] == "mission_tab"


@pytest.mark.asyncio
async def test_a_local_tab_cannot_file_the_review_cards(
        daemon, checkout, monkeypatch):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    set_reading(d, _reading())
    d.set_mission_local_enabled(True)
    try:
        ok, main = await d.open_mission()
        assert ok, main
        _ready(d)
        ok, tab = await d.open_mission_tab(local_model=TAG)
        assert ok, tab
        extra = d._mission["extras"][0]["session_id"]
        card, detail, status = await d.propose_analytics_card(extra, {})
        assert card is None and status == "refused"
        assert "only Lead Agents" in detail
        assert d.mission_snapshot()["session_id"] != extra
    finally:
        await _close_all(d)


def test_the_setters_and_the_preference_defaults(daemon):
    d, _store = daemon
    d.set_mission_local_model("local:a b")
    assert d._mission_local_choice == ""
    d.set_mission_local_model("local:" + TAG)
    assert d._mission_local_choice == "local:" + TAG
    d.set_mission_local_enabled(1)
    assert d._mission_local_enabled is True
    from dark_army_menubar import preferences
    assert preferences.DEFAULTS["mission_local_enabled"] is False
    assert preferences.DEFAULTS["mission_local_model"] == ""
    app = (REPO / "host/dark_army_menubar/app.py").read_text()
    assert '"mission_local_enabled": prefs.get(' in app
    assert '"mission_local_model": str(prefs.get(' in app
    assert '"set_mission_local_enabled":' in app
    assert '"set_mission_local_model":' in app
    # The switch is retired (Support Agents replaced it): its value is kept
    # in the file but never reaches the daemon, so Comm's + stays on Claude.
    assert "self._daemon.set_mission_local_enabled(" not in app
    swift = (REPO / "panel/Sources/BobPanel/Settings.swift").read_text()
    assert 'raw["mission_local_enabled"]' in swift
    assert 'raw["mission_local_model"]' in swift


def test_the_choice_is_the_stored_one_when_listed(daemon):
    d, _store = daemon
    set_reading(d, _reading(tags=THIS_MAC))
    d.set_mission_local_enabled(True)
    assert d._mission_local_offer()["model"] == "qwen3.8:27b"
    d.set_mission_local_model("local:gemma4:31b")
    assert d._mission_local_offer()["model"] == "gemma4:31b"
    d.set_mission_local_model("local:gone:1b")
    assert d._mission_local_offer()["model"] == "qwen3.8:27b"


def test_a_mission_row_is_a_mission_entry_in_the_ledger():
    state = local_usage.empty()
    new, _ended, changed = local_usage.observe(
        state, [{"session_id": "s1", "local_model": TAG, "mission": True,
                 "stop_failures": 0, "metrics": {}}], 1000.0)
    assert changed and new["entries"][0]["kind"] == "mission"
    new, *_ = local_usage.observe(
        local_usage.empty(), [{"session_id": "s2", "local_model": TAG,
                               "metrics": {}}], 1000.0)
    assert new["entries"][0]["kind"] == "terminal"


def test_the_events_are_mapped():
    event, props = analytics.event_from_diary(
        "mission_tab_opened", {"detail": {"kind": "local"}})
    assert event == "mission_tab_opened" and props["kind"] == "local"
    assert panel_analytics.admit(
        "local_model_chosen", {"surface": "mission"}) == {"surface": "mission"}
    bogus = panel_analytics.admit("local_model_chosen", {"surface": "bogus"})
    assert not bogus or "surface" not in bogus


# --- Support Agents: the rail's tile (plans/2026-12-20-support-control.md) --


@pytest.mark.asyncio
async def test_support_control_opens_one_local_tab_without_the_switch(
        daemon, checkout, monkeypatch):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    set_reading(d, _reading(tags=("gemma4:31b", TAG)))
    assert not d.__dict__.get("_mission_local_enabled", False)

    async def boom(*_a, **_k):
        raise AssertionError("an account wrap on Support Agents")
    monkeypatch.setattr(d, "_wrap_on_account", boom)
    diary: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: diary.append((kind, kw)))
    try:
        await d.open_mission()
        _ready(d)
        n = len(opened)
        ok, tab = await d.open_mission_tab(support=True)
        assert ok, tab
        assert len(opened) == n + 1
        argv = opened[-1]["argv"]
        # The daemon's own pick: the recommended tag, not the first listed.
        assert argv[:len(LEAD) + 7] == LEAD + [
            "/usr/local/bin/claude", *dispatch.LEAN_FLAGS, "--model", TAG]
        # Support Agents introduce themselves as such, never as Lead Agents.
        assert argv[-1] == mission.SUPPORT_OPENING_PROMPT
        assert "Support Agents" in argv[-1] and "Lead Agents" in argv[-1]
        snap = d.mission_snapshot()
        entry = next(t for t in snap["tabs"] if t["id"] == tab)
        assert entry["support"] is True
        assert entry["name"] == daemon_board.SUPPORT_TAB_NAME
        assert entry["local_model"] == TAG
        assert ("mission_tab_opened",
                {"detail": {"kind": "support"}}) in diary
        # A second press finds it alive and spawns nothing.
        _ready(d)
        again = await d.open_mission_tab(support=True)
        assert again == (True, tab)
        assert len(opened) == n + 1
        # An ordinary + tab is not a support tab.
        _ready(d)
        ok, plain = await d.open_mission_tab()
        assert ok
        snap = d.mission_snapshot()
        assert next(t for t in snap["tabs"] if t["id"] == plain)[
            "support"] is False
    finally:
        await _close_all(d)


@pytest.mark.asyncio
async def test_support_control_refuses_when_ollama_lists_nothing(
        daemon, checkout, monkeypatch):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    set_reading(d, _reading(up=False))
    try:
        await d.open_mission()
        _ready(d)
        n = len(opened)
        result = await d.open_mission_tab(support=True)
        assert result == (False, daemon_board.SUPPORT_NO_LOCAL_REFUSAL)
        assert len(opened) == n
    finally:
        await _close_all(d)


@pytest.mark.asyncio
async def test_support_open_is_a_loopback_verb_reading_no_field():
    class _Daemon:
        open_mission_tab = AsyncMock(return_value=(True, "abcd"))
    server = ApiServer(_Daemon())
    assert "support_open" in ApiServer.MISSION_ACTIONS
    status, _c, _b = await server._mission(
        "support_open", _post({"action": "support_open", "model": "evil:1b"}))
    assert status == 200
    _Daemon.open_mission_tab.assert_awaited_once_with(support=True)
    # `another` is read only as a real true.
    _Daemon.open_mission_tab.reset_mock()
    await server._mission(
        "support_open", _post({"action": "support_open", "another": "yes"}))
    _Daemon.open_mission_tab.assert_awaited_once_with(support=True)
    _Daemon.open_mission_tab.reset_mock()
    await server._mission(
        "support_open", _post({"action": "support_open", "another": True}))
    _Daemon.open_mission_tab.assert_awaited_once_with(
        support=True, another=True)
    assert "support_open" not in ApiServer.LAN_ACTIONS
    assert "support_open" not in ApiServer.REMOTE_ACTIONS


@pytest.mark.asyncio
async def test_support_control_has_its_own_two_tabs_apart_from_mission(
        daemon, checkout, monkeypatch):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    set_reading(d, _reading(tags=("gemma4:31b", TAG)))
    try:
        await d.open_mission()
        # Lead Agents' every extra place taken.
        for _ in range(daemon_board.MAX_MISSION_TABS):
            _ready(d)
            ok, detail = await d.open_mission_tab()
            assert ok, detail
        _ready(d)
        assert await d.open_mission_tab() == (
            False, daemon_board.MISSION_TABS_FULL_REFUSAL)
        # Support Agents still opens: it is not in Lead Agents' limit.
        _ready(d)
        ok, first = await d.open_mission_tab(support=True)
        assert ok, first
        _ready(d)
        ok, second = await d.open_mission_tab(support=True, another=True)
        assert ok, second
        assert second != first
        names = {t["id"]: t["name"] for t in d.mission_snapshot()["tabs"]}
        assert names[first] == daemon_board.SUPPORT_TAB_NAME
        assert names[second] == daemon_board.SUPPORT_TAB_NAME + " 2"
        # Two is Support Agents' own maximum.
        _ready(d)
        n = len(opened)
        assert await d.open_mission_tab(support=True, another=True) == (
            False, daemon_board.SUPPORT_TABS_FULL_REFUSAL)
        assert len(opened) == n
        # And the support tabs never freed nor took a Lead Agents place.
        _ready(d)
        assert await d.open_mission_tab() == (
            False, daemon_board.MISSION_TABS_FULL_REFUSAL)
    finally:
        await _close_all(d)


# --- Support Agents on a model router name ---------------------------------


def _router_on(d, monkeypatch, tmp_path, names=("bocian",)):
    from dark_army_daemon import paths
    monkeypatch.setattr(paths, "ROUTER_SETTINGS_PATH",
                        tmp_path / "router-settings.json")
    d.set_model_router(True, [])
    d._router_reading = {"up": True, "needs_key": False, "listed": True,
                         "models": list(names)}
    d._router_reading_at = time.monotonic()
    d._router_reading_wall = time.time()


def test_a_router_name_is_a_valid_support_choice(daemon, monkeypatch,
                                                  tmp_path):
    d, _store = daemon
    set_reading(d, _reading(tags=THIS_MAC))
    _router_on(d, monkeypatch, tmp_path)
    d.set_mission_local_model("router:bocian")
    assert d._mission_local_choice == "router:bocian"
    offer = d._mission_local_offer()
    assert offer["model"] == "bocian" and offer["router"] is True
    assert offer["label"] == "Router \u00b7 bocian"
    assert offer["suggested"] == "qwen3.8:27b"
    # A name the router does not list falls back to the Ollama suggestion.
    d.set_mission_local_model("router:gone")
    assert d._mission_local_offer()["model"] == "qwen3.8:27b"
    d.set_mission_local_model("router:a b")
    assert d._mission_local_choice == ""


@pytest.mark.asyncio
async def test_support_control_launches_through_the_router(
        daemon, checkout, monkeypatch, tmp_path):
    from dark_army_daemon import router_models
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    set_reading(d, local_models.unavailable())
    _router_on(d, monkeypatch, tmp_path)
    d.set_mission_local_model("router:bocian")

    async def boom(*_a, **_k):
        raise AssertionError("an account wrap on Support Agents")
    monkeypatch.setattr(d, "_wrap_on_account", boom)
    try:
        await d.open_mission()
        _ready(d)
        ok, tab = await d.open_mission_tab(support=True)
        assert ok, tab
        argv = opened[-1]["argv"]
        lead = ["/usr/bin/env", *dispatch.LEAN_ENV,
                *router_models.env_pairs("bocian")]
        assert argv[:len(lead) + 7] == lead + [
            "/usr/local/bin/claude", *dispatch.LEAN_FLAGS, "--model", "bocian"]
        entry = next(t for t in d._mission_extras() if t["id"] == tab)
        assert entry["router_model"] == "bocian"
        assert entry["local_model"] == ""
    finally:
        await _close_all(d)


@pytest.mark.asyncio
async def test_support_control_refuses_when_the_router_is_down(
        daemon, checkout, monkeypatch, tmp_path):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    set_reading(d, _reading(tags=THIS_MAC))
    _router_on(d, monkeypatch, tmp_path)
    d.set_mission_local_model("router:bocian")
    d._router_reading = {"up": False, "needs_key": False, "listed": False,
                         "models": []}
    try:
        await d.open_mission()
        _ready(d)
        n = len(opened)
        ok, detail = await d.open_mission_tab(support=True)
        assert not ok and "model router" in detail
        assert len(opened) == n
    finally:
        await _close_all(d)
