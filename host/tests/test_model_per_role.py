"""Each kind of agent runs on the model and thinking level of its role
(plans/2026-12-22-model-per-role.md): the approved table, its pick-up of the
5.6 ids, the fallback flag, every launch site's argv, the row note, the run
ledger's columns and the one-time reset of the stored Claude row."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from dark_army_daemon import (agent_models, card_epics, card_prepare,
                              card_priority, dispatch, origin, session_title,
                              stuck_turn)
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from tests.test_chief_agent import chief_checkout  # noqa: F401 — fixture
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _stub_spawn, checkout, daemon as mission_daemon)

OPUS = "claude-opus-5-6"
SONNET = "claude-sonnet-5-6"
REPO = Path(__file__).resolve().parents[2]

APPROVED = {
    "chief": (OPUS, "high"),
    "lead": (OPUS, "medium"),
    "refine": (OPUS, "high"),
    "planner": (OPUS, "high"),
    "main": (SONNET, "medium"),
    "implementer": (SONNET, "medium"),
    "verifier": (OPUS, "high"),
    "bug-auditor": (SONNET, "medium"),
    "integration-reviewer": (SONNET, "low"),
    "security-reviewer": (OPUS, "medium"),
    "review": (OPUS, "medium"),
    "card-preparer": (SONNET, "low"),
}


# --- the table ---------------------------------------------------------------


def test_the_table_is_the_approved_one_row_for_row():
    assert agent_models.ROLE_TABLE == APPROVED


@pytest.mark.parametrize("slot", sorted(APPROVED))
def test_with_the_56_ids_offered_the_shipped_cells_are_the_table(slot):
    row, efforts = agent_models._derive_shipped(
        dispatch.MODELS["claude"] + (OPUS, SONNET))
    assert (row[slot], efforts[slot]) == APPROVED[slot]


@pytest.mark.parametrize("slot", sorted(APPROVED))
def test_without_the_56_ids_the_shipped_cells_are_the_family_aliases(slot):
    models = tuple(m for m in dispatch.MODELS["claude"]
                   if m not in (OPUS, SONNET))
    row, efforts = agent_models._derive_shipped(models)
    alias = "opus" if APPROVED[slot][0] == OPUS else "sonnet"
    assert (row[slot], efforts[slot]) == (alias, APPROVED[slot][1])


def test_the_shipped_row_passes_the_allowlist_today():
    for slot, model in agent_models.SHIPPED["claude"].items():
        assert agent_models.validate("claude", slot, model), slot


def test_the_worker_stays_the_shunt_helper_at_default():
    assert agent_models.SHIPPED["claude"]["worker"] == (
        card_prepare.WORKER_MODELS["claude"])
    assert agent_models.SHIPPED_EFFORTS["claude"]["worker"] == ""


def test_codex_and_grok_new_slots_equal_their_main_cell():
    for provider in ("codex", "grok"):
        for slot in agent_models.LAUNCH_SLOTS:
            assert agent_models.SHIPPED[provider][slot] == (
                agent_models.SHIPPED[provider]["main"]), (provider, slot)
            assert agent_models.SHIPPED_EFFORTS[provider][slot] == (
                agent_models.SHIPPED_EFFORTS[provider]["main"])


def test_the_helper_constants_equal_the_helper_model():
    assert agent_models.HELPER_MODEL == "haiku"
    assert session_title.MODEL == agent_models.HELPER_MODEL
    assert card_priority.MODEL == agent_models.HELPER_MODEL
    assert card_epics.MODEL == agent_models.HELPER_MODEL
    assert stuck_turn.JUDGE_MODEL == agent_models.HELPER_MODEL
    assert card_prepare.WORKER_MODELS["claude"] == agent_models.HELPER_MODEL


# --- the fallback family -----------------------------------------------------


@pytest.mark.parametrize("model,alias", [
    (OPUS, "opus"), ("claude-opus-5-5[1m]", "opus"), (SONNET, "sonnet"),
    ("claude-haiku-5-5", "haiku"),
    ("opus", ""), ("sonnet", ""), ("", ""), ("local:qwen3.8:27b", ""),
    ("router-main", ""), ("gpt-6-sol", ""), ("claude-fable-5", ""),
])
def test_fallback_for(model, alias):
    assert agent_models.fallback_for(model) == alias


def test_with_fallback_goes_right_after_the_executable_and_is_idempotent():
    argv = ["/bin/claude", "--model", OPUS, "prompt"]
    out = dispatch.with_fallback(argv, "opus")
    assert out == ["/bin/claude", "--fallback-model", "opus",
                   "--model", OPUS, "prompt"]
    assert dispatch.with_fallback(out, "sonnet") == out
    assert dispatch.with_fallback(argv, "") == argv
    assert dispatch.with_fallback([], "opus") == []


# --- the role of a session ---------------------------------------------------


@pytest.mark.parametrize("by,slot", [
    ("card-start", "main"), ("card-consult", "main"),
    ("card-merge-fix", "main"), ("maintenance", "main"),
    ("card-refine", "refine"), ("card-review", "review"),
    ("card-review-merge", "review"), ("review", "review"), ("adhoc", ""),
])
def test_role_for_origin(by, slot):
    assert agent_models.role_for_origin(by) == slot


def test_role_for_origin_tells_the_chief_from_lead_and_covers_every_kind():
    assert agent_models.role_for_origin("mission", True) == "chief"
    assert agent_models.role_for_origin("mission", False) == "lead"
    assert agent_models.role_for_origin("nonesuch") == ""
    for kind in origin.KINDS:
        slot = agent_models.role_for_origin(kind)
        assert slot == "" or slot in agent_models.SLOTS, kind


# --- the row note ------------------------------------------------------------

PLAN = {"slot": "main", "model": SONNET, "effort": "medium",
        "fallback": "sonnet", "picked": "table"}


def test_row_note_match_says_the_role_model_and_level():
    state, words = agent_models.model_note(PLAN, SONNET)
    assert state == "match"
    assert words == "Builder \u00b7 Sonnet 5.6 \u00b7 medium"


def test_row_note_ignores_the_1m_suffix():
    assert agent_models.model_note(PLAN, SONNET + "[1m]")[0] == "match"


def test_row_note_an_alias_matches_any_id_of_its_family():
    plan = {**PLAN, "model": "sonnet", "fallback": ""}
    assert agent_models.model_note(plan, "claude-sonnet-5-5")[0] == "match"
    assert agent_models.model_note(plan, "claude-opus-5-6")[0] == "differs"


def test_row_note_fallback_names_both_models():
    state, words = agent_models.model_note(PLAN, "claude-sonnet-5-5")
    assert state == "fallback"
    assert words == ("Builder \u00b7 planned Sonnet 5.6, running Sonnet 5.5 "
                     "(fallback)")


def test_row_note_the_pin_never_offered_reads_as_fallback():
    plan = {**PLAN, "model": "sonnet", "fallback": "", "preferred": SONNET}
    state, words = agent_models.model_note(plan, "claude-sonnet-5-5")
    assert state == "fallback" and "planned Sonnet 5.6" in words


def test_row_note_another_model_says_so_plainly():
    plan = {"slot": "lead", "model": OPUS, "effort": "medium",
            "fallback": "opus", "picked": "table"}
    state, words = agent_models.model_note(plan, "claude-sonnet-5-6")
    assert state == "differs"
    assert words == ("Lead Agents \u00b7 planned Opus 5.6, running "
                     "Sonnet 5.6")


def test_row_note_unknown_until_observed_and_empty_without_a_plan():
    state, words = agent_models.model_note(PLAN, "")
    assert (state, words) == ("unknown", "Builder \u00b7 Sonnet 5.6 \u00b7 medium")
    assert agent_models.model_note({}, SONNET) == ("unknown", "")
    assert agent_models.model_note(None, SONNET) == ("unknown", "")


def test_row_note_effort_is_compared_only_where_reported():
    assert agent_models.model_note(PLAN, SONNET, "")[0] == "match"
    assert agent_models.model_note(PLAN, SONNET, "medium")[0] == "match"
    assert agent_models.model_note(PLAN, SONNET, "high")[0] == "differs"


def _daemon(tmp_path):
    return BobDaemon(sessions_path=tmp_path / "sessions.json")


class _Tracker:
    def __init__(self):
        self.events = []

    def track(self, event, props=None, **_kw):
        self.events.append((event, props))


def test_row_note_enrich_publishes_the_three_keys_for_a_planned_session(tmp_path):
    d = _daemon(tmp_path)
    d.analytics = lambda: tracker
    tracker = _Tracker()
    d._session_states["s1"] = {"launch_plan": dict(PLAN)}
    entry: dict = {}
    stats = SimpleNamespace(model="claude-sonnet-5-5", effort="")
    d._compose_model_note("s1", entry, {}, stats, "card-start")
    assert entry["model_role"] == "main"
    assert entry["model_off_plan"] is True
    assert "running Sonnet 5.5 (fallback)" in entry["model_line"]
    assert tracker.events == [("session_model_checked", {
        "role": "main", "planned_family": "sonnet",
        "observed_family": "sonnet", "state": "fallback", "picked": "table"})]
    # Once per session.
    d._compose_model_note("s1", {}, {}, stats, "card-start")
    assert len(tracker.events) == 1


def test_row_note_enrich_leaves_an_unattributed_row_byte_identical(tmp_path):
    d = _daemon(tmp_path)
    entry: dict = {}
    d._compose_model_note("s2", entry, {}, SimpleNamespace(
        model="claude-opus-5-5", effort=""), "")
    assert entry == {}
    d._compose_model_note("s2", entry, {}, SimpleNamespace(
        model="claude-opus-5-5", effort=""), "adhoc")
    assert entry == {}


def test_row_note_enrich_a_match_carries_no_amber(tmp_path):
    d = _daemon(tmp_path)
    d._session_states["s3"] = {"launch_plan": dict(PLAN)}
    entry: dict = {}
    d._compose_model_note("s3", entry, {}, SimpleNamespace(
        model=SONNET, effort="medium"), "card-start")
    assert "model_off_plan" not in entry
    assert entry["model_line"] == "Builder \u00b7 Sonnet 5.6 \u00b7 medium"


def test_the_launch_plan_is_claimed_by_the_session_and_survives_a_restart(tmp_path):
    d = _daemon(tmp_path)
    stamp = origin.stamp("card-start", "c1", "")
    d._note_launch_plan(stamp, slot="main", model="sonnet", effort="medium",
                        fallback="", picked="table")
    # The pin is not on `dispatch.MODELS`, so the plan remembers the table's.
    assert d._launch_plans[stamp]["preferred"] == SONNET
    d._session_states["s1"] = {"state": "working", "last_event": 1.0,
                               "origin": stamp}
    step = SimpleNamespace(now=1.0, now_mono=1.0)
    entry = d._after_state_step("s1", step, None, stamp)
    assert entry["launch_plan"]["slot"] == "main"
    assert stamp not in d._launch_plans
    d._step_session_start("s1", step)
    assert d._session_states["s1"]["launch_plan"]["slot"] == "main"
    assert d._session_states["s1"]["origin"] == stamp


@pytest.mark.parametrize("provider,model,observed", [
    ("codex", "gpt-6-sol", "gpt-6-sol"),
    ("grok", "", "grok-4.6"),
])
def test_a_codex_or_grok_run_is_never_judged_against_the_claude_table(
        tmp_path, provider, model, observed):
    d = _daemon(tmp_path)
    stamp = origin.stamp("card-start", "c9", "")
    d._note_launch_plan(stamp, slot="main", model=model, effort="",
                        fallback="", picked="table", provider=provider)
    plan = d._launch_plans[stamp]
    assert "preferred" not in plan
    d._session_states["s9"] = {"launch_plan": plan}
    entry: dict = {}
    d._compose_model_note("s9", entry, {}, SimpleNamespace(
        model=observed, effort=""), "card-start")
    assert "model_off_plan" not in entry
    assert "Sonnet" not in entry.get("model_line", "")
    assert d._outcome_plan_kwargs("s9")["planned_model"] == model


def test_launch_plans_are_bounded(tmp_path):
    d = _daemon(tmp_path)
    for n in range(100):
        d._note_launch_plan(origin.stamp("card-start", f"c{n}", ""), slot="main",
                            model=SONNET, effort="", fallback="sonnet",
                            picked="table")
    assert len(d._launch_plans) == 64


# --- the one-time reset ------------------------------------------------------

STORED = {
    "agent_models": {"claude": {"implementer": "sonnet", "planner": "",
                                "verifier": "", "bug-auditor": "sonnet",
                                "security-reviewer": "opus",
                                "integration-reviewer": "sonnet",
                                "card-preparer": "sonnet"},
                     "codex": {"main": "gpt-5.5"},
                     "grok": {"planner": "grok-4.5"}},
    "agent_efforts": {"claude": {"planner": "low"},
                      "codex": {"planner": "medium"}},
    "agent_models_by_root": {"/tmp/p": {"claude": {"planner": "sonnet"}}},
    "agent_efforts_by_root": {"/tmp/p": {"claude": {"planner": "low"}}},
}


def test_the_reset_drops_the_claude_row_and_keeps_everything_else():
    out, dropped = agent_models.reset_claude_row(STORED)
    assert "claude" not in out["agent_models"]
    assert "claude" not in out["agent_efforts"]
    assert out["agent_models"]["codex"] == {"main": "gpt-5.5"}
    assert out["agent_models"]["grok"] == {"planner": "grok-4.5"}
    assert out["agent_efforts"]["codex"] == {"planner": "medium"}
    assert out["agent_models_by_root"] == STORED["agent_models_by_root"]
    assert out["agent_efforts_by_root"] == STORED["agent_efforts_by_root"]
    assert out["agent_models_role_table"] == agent_models.ROLE_TABLE_VERSION
    assert any("planner" in cell for cell in dropped) and len(dropped) == 8
    assert STORED["agent_models"]["claude"]["planner"] == ""  # input untouched


def test_the_reset_runs_once_and_a_later_press_wins():
    once, _ = agent_models.reset_claude_row(STORED)
    again, dropped = agent_models.reset_claude_row(once)
    assert dropped == [] and again == once
    pressed = {**once, "agent_models": {"claude": {"planner": "sonnet"}}}
    kept, dropped = agent_models.reset_claude_row(pressed)
    assert dropped == [] and kept["agent_models"] == pressed["agent_models"]


def test_the_reset_on_an_empty_or_odd_settings_dict_is_safe():
    out, dropped = agent_models.reset_claude_row({})
    assert dropped == []
    assert out["agent_models_role_table"] == agent_models.ROLE_TABLE_VERSION
    assert agent_models.reset_claude_row(None)[1] == []
    bad = {"agent_models": "nope", "agent_models_role_table": "x"}
    assert agent_models.reset_claude_row(bad)[1] == []


def test_the_resolved_table_shows_through_once_reset():
    out, _ = agent_models.reset_claude_row(STORED)
    table = agent_models.resolve(out, "/nowhere")
    assert table["claude"]["planner"] == agent_models.SHIPPED["claude"]["planner"]
    assert table["claude"]["planner"] != ""


# --- the argv ----------------------------------------------------------------


def test_mission_argv_with_nothing_chosen_is_byte_identical():
    base = dispatch.mission_argv("/x/claude", "{}", ["Read(//x/**)"], "lead",
                                 "go", display_name="Lead", session_id="sid")
    same = dispatch.mission_argv("/x/claude", "{}", ["Read(//x/**)"], "lead",
                                 "go", display_name="Lead", session_id="sid",
                                 model="", effort="", fallback="")
    assert base == same
    assert "--model" not in base and "--effort" not in base


def test_mission_argv_puts_the_role_flags_before_agents():
    argv = dispatch.mission_argv(
        "/x/claude", "{}", ["Read(//x/**)"], "lead", "go",
        display_name="Lead", session_id="sid",
        model=OPUS, effort="high", fallback="opus")
    assert argv.index("--session-id") < argv.index("--model") < argv.index(
        "--agents")
    assert argv[argv.index("--model") + 1] == OPUS
    assert argv[argv.index("--effort") + 1] == "high"
    assert argv[argv.index("--fallback-model") + 1] == "opus"
    assert argv[-1] == "go"


def _capture(d, monkeypatch, executable="/bin/claude"):
    seen = {"argv": None}
    monkeypatch.setattr(d, "_known_project_roots",
                        lambda: {"/private/tmp", "/tmp"})
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: executable)

    async def accept(root, argv, name, **_kw):
        seen["argv"] = argv
        seen["stamp"] = _kw.get("stamp", "")
        return True, "bob", None

    monkeypatch.setattr(dispatch, "spawn_local", accept)
    return seen


@pytest.fixture
def board(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    # The 5.6 ids on the allowlist, as once the model-list card has merged.
    models = dict(dispatch.MODELS)
    models["claude"] = dispatch.MODELS["claude"] + (OPUS, SONNET)
    saved = dispatch.MODELS
    dispatch.MODELS = models
    row, efforts = agent_models._derive_shipped(models["claude"])
    saved_row = dict(agent_models.SHIPPED["claude"])
    saved_efforts = dict(agent_models.SHIPPED_EFFORTS["claude"])
    agent_models.SHIPPED["claude"].update(row)
    agent_models.SHIPPED_EFFORTS["claude"].update(efforts)
    try:
        yield d, store
    finally:
        dispatch.MODELS = saved
        agent_models.SHIPPED["claude"].update(saved_row)
        agent_models.SHIPPED_EFFORTS["claude"].update(saved_efforts)
        store.close()


def _make(store, **kw):
    fields = {"title": "do the thing", "project": "bob", "root": "/tmp",
              "prompt": "go", "tool": "claude", "column_name": "backlog"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


def _flag(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


@pytest.mark.slow
@pytest.mark.asyncio
async def test_start_opens_the_builder_on_sonnet_at_medium_with_a_fallback(
        board, monkeypatch):
    d, store = board
    card = _make(store)
    seen = _capture(d, monkeypatch)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert ok, detail
    argv = seen["argv"]
    assert _flag(argv, "--model") == SONNET
    assert _flag(argv, "--effort") == "medium"
    assert _flag(argv, "--fallback-model") == "sonnet"
    assert argv[-1].startswith("go")
    plan = d._launch_plans[seen["stamp"]]
    assert (plan["slot"], plan["model"], plan["picked"]) == (
        "main", SONNET, "table")


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_card_picked_model_wins_and_an_alias_adds_no_fallback(
        board, monkeypatch):
    d, store = board
    card = _make(store, model="opus")
    seen = _capture(d, monkeypatch)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert ok, detail
    assert _flag(seen["argv"], "--model") == "opus"
    assert "--fallback-model" not in seen["argv"]
    assert d._launch_plans[seen["stamp"]]["picked"] == "card"


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_project_override_wins_over_the_table(board, monkeypatch):
    d, store = board
    d.set_agent_model_override("/tmp", {"claude": {"main": OPUS}})
    card = _make(store)
    seen = _capture(d, monkeypatch)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert ok, detail
    assert _flag(seen["argv"], "--model") == OPUS
    assert _flag(seen["argv"], "--fallback-model") == "opus"
    assert d._launch_plans[seen["stamp"]]["picked"] == "project"


@pytest.mark.slow
@pytest.mark.asyncio
async def test_refine_opens_the_planner_on_opus_at_high(board, monkeypatch):
    d, store = board
    card = _make(store, column_name="prep")
    seen = _capture(d, monkeypatch)
    ok, detail = await d.refine_card(card["id"])
    assert ok, detail
    assert _flag(seen["argv"], "--model") == OPUS
    assert _flag(seen["argv"], "--effort") == "high"
    assert _flag(seen["argv"], "--fallback-model") == "opus"
    assert d._launch_plans[seen["stamp"]]["slot"] == "refine"


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_consult_is_builder_work(board, monkeypatch):
    d, store = board
    card = _make(store, tool="codex")
    seen = _capture(d, monkeypatch)
    ok, detail = await d.ask_card(card["id"], "is it done?")
    assert ok, detail
    assert _flag(seen["argv"], "--model") == SONNET
    assert d._launch_plans[seen["stamp"]]["slot"] == "main"


def test_review_and_review_merge_resolve_the_review_slot(board):
    d, _store = board
    model, effort, fallback, picked = d._role_launch("/tmp", "claude", "review")
    assert (model, effort, fallback, picked) == (OPUS, "medium", "opus", "table")
    # Codex and Grok keep their main-session cell for the new slots.
    model, effort, fallback, _ = d._role_launch("/tmp", "codex", "review")
    assert model == agent_models.SHIPPED["codex"]["main"] and fallback == ""


def test_maintenance_resolves_the_builder_slot(board):
    d, _store = board
    assert d._role_launch("/tmp", "claude", "main")[:3] == (
        SONNET, "medium", "sonnet")


@pytest.mark.slow
@pytest.mark.asyncio
async def test_chief_and_lead_open_on_their_own_rows(
        mission_daemon, chief_checkout, monkeypatch):
    d, _store = mission_daemon
    opened: list = []
    _enrol(monkeypatch, chief_checkout)
    _stub_spawn(monkeypatch, opened)
    models = dict(dispatch.MODELS)
    models["claude"] = dispatch.MODELS["claude"] + (OPUS, SONNET)
    monkeypatch.setattr(dispatch, "MODELS", models)
    row, efforts = agent_models._derive_shipped(models["claude"])
    monkeypatch.setitem(agent_models.SHIPPED, "claude",
                        {**agent_models.SHIPPED["claude"], **row})
    monkeypatch.setitem(agent_models.SHIPPED_EFFORTS, "claude",
                        {**agent_models.SHIPPED_EFFORTS["claude"], **efforts})
    ok, detail, spawned = await d._spawn_mission_terminal(chief=True)
    assert ok, detail
    argv = opened[-1]["argv"]
    assert (_flag(argv, "--model"), _flag(argv, "--effort"),
            _flag(argv, "--fallback-model")) == (OPUS, "high", "opus")
    assert d._launch_plans["sid:" + spawned[4]]["slot"] == "chief"
    d._mission_attempt = 0.0
    d._adhoc_launches.clear()
    ok, detail, spawned = await d._spawn_mission_terminal()
    assert ok, detail
    argv = opened[-1]["argv"]
    assert (_flag(argv, "--model"), _flag(argv, "--effort")) == (OPUS, "medium")
    assert d._launch_plans["sid:" + spawned[4]]["slot"] == "lead"
    await _close_all(d)


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_router_or_local_lead_tab_carries_one_model_flag_only(
        mission_daemon, checkout, monkeypatch):
    d, _store = mission_daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _stub_spawn(monkeypatch, opened)
    ok, detail, _ = await d._spawn_mission_terminal(local="qwen3.8:27b")
    assert ok, detail
    argv = opened[-1]["argv"]
    assert argv.count("--model") == 1
    assert _flag(argv, "--model") == "qwen3.8:27b"
    assert "--fallback-model" not in argv and "--effort" not in argv
    d._mission_attempt = 0.0
    d._adhoc_launches.clear()
    ok, detail, _ = await d._spawn_mission_terminal(router="main-router")
    assert ok, detail
    argv = opened[-1]["argv"]
    assert argv.count("--model") == 1
    assert _flag(argv, "--model") == "main-router"


def test_an_ad_hoc_terminal_stays_the_bare_executable():
    assert dispatch.adhoc_argv("claude", "/bin/claude") == ["/bin/claude"]


# --- the run ledger ----------------------------------------------------------


def _columns(path):
    conn = sqlite3.connect(path)
    try:
        return {row[1] for row in conn.execute("PRAGMA table_info(outcome_runs)")}
    finally:
        conn.close()


def test_an_old_shape_outcome_table_gains_the_four_columns(tmp_path):
    path = tmp_path / "board.db"
    store = BoardStore(path)
    store.connect()
    store.close()
    conn = sqlite3.connect(path)
    for column in ("role", "planned_model", "planned_effort", "observed_model"):
        conn.execute(f"ALTER TABLE outcome_runs DROP COLUMN {column}")
    conn.commit()
    conn.close()
    assert not {"role", "observed_model"} & _columns(path)
    store = BoardStore(path)
    store.connect()
    store.close()
    assert {"role", "planned_model", "planned_effort",
            "observed_model"} <= _columns(path)


def test_a_run_records_its_role_and_planned_model_and_the_observed_once(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        card = _make(store)
        assert store.record_outcome_run(
            card["id"], "claude", "sess-1", "implementation",
            role="main", planned_model=SONNET, planned_effort="medium")
        before = store.change_counter()
        assert store.note_outcome_run_model("claude", "sess-1", "claude-sonnet-5-5")
        assert not store.note_outcome_run_model("claude", "sess-1", "claude-opus-5-6")
        assert store.change_counter() == before
        row = store._conn.execute(
            "SELECT role, planned_model, planned_effort, observed_model "
            "FROM outcome_runs WHERE session_id='sess-1'").fetchone()
        assert tuple(row) == ("main", SONNET, "medium", "claude-sonnet-5-5")
    finally:
        store.close()


def test_a_run_without_a_plan_keeps_the_columns_empty(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        card = _make(store)
        assert store.record_outcome_run(card["id"], "claude", "sess-2",
                                        "implementation")
        row = store._conn.execute(
            "SELECT role, planned_model, planned_effort, observed_model "
            "FROM outcome_runs WHERE session_id='sess-2'").fetchone()
        assert tuple(row) == ("", "", "", "")
    finally:
        store.close()


# --- no launch site names a model --------------------------------------------


def test_no_launch_site_names_a_5_6_id():
    import subprocess
    out = subprocess.run(
        ["grep", "-rn", "claude-opus-5-6\\|claude-sonnet-5-6",
         str(REPO / "host" / "dark_army_daemon"), "--include=*.py"],
        capture_output=True, text=True).stdout.splitlines()
    allowed = ("agent_models.py", "dispatch.py", "pricing.py", "local_models.py")
    assert [line for line in out if not any(a in line for a in allowed)] == []


# --- the same launch plans, through the snapshot ------------------------------


def _enrich_one(d, monkeypatch, sid, tmp_path, model):
    from dark_army_daemon import session_stats as ss
    stats = ss.SessionStats()
    stats.model = model

    class _Cache:
        def get(self, _path):
            return stats

    path = tmp_path / f"{sid}.jsonl"
    path.write_text("")
    monkeypatch.setattr(ss, "resolve_transcript", lambda *a, **k: path)
    d.__dict__["_stats_cache"] = _Cache()
    stub = {"session_id": sid, "project": "proj", "state": "idle",
            "subagents": 0, "subagent_ids": [], "_category": "sleeping"}
    return d._enrich_agent_stubs([stub])["sleeping"][0]


def test_enrich_agent_stubs_publishes_the_model_keys_for_a_planned_session(
        tmp_path, monkeypatch):
    d = _daemon(tmp_path)
    d.analytics = lambda: _Tracker()
    d._session_states["s1"] = {"state": "idle", "last_event": 1.0,
                               "launch_plan": dict(PLAN)}
    row = _enrich_one(d, monkeypatch, "s1", tmp_path, "claude-sonnet-5-5")
    assert row["model_role"] == "main"
    assert row["model_off_plan"] is True
    assert "running Sonnet 5.5 (fallback)" in row["model_line"]
    assert "launch_plan" not in row


def test_enrich_agent_stubs_leaves_an_unattributed_session_without_the_keys(
        tmp_path, monkeypatch):
    d = _daemon(tmp_path)
    d._session_states["s2"] = {"state": "idle", "last_event": 1.0}
    row = _enrich_one(d, monkeypatch, "s2", tmp_path, "claude-opus-5-5")
    for key in ("model_line", "model_off_plan", "model_role"):
        assert key not in row


@pytest.mark.slow
@pytest.mark.asyncio
async def test_chief_and_lead_opened_back_to_back_each_claim_their_own_plan(
        mission_daemon, chief_checkout, monkeypatch):
    d, _store = mission_daemon
    opened: list = []
    _enrol(monkeypatch, chief_checkout)
    _stub_spawn(monkeypatch, opened)
    ok, detail, chief_spawn = await d._spawn_mission_terminal(chief=True)
    assert ok, detail
    d._mission_attempt = 0.0
    d._adhoc_launches.clear()
    ok, detail, lead_spawn = await d._spawn_mission_terminal()
    assert ok, detail
    chief_sid, lead_sid = chief_spawn[4], lead_spawn[4]
    assert chief_sid != lead_sid
    stamp = origin.stamp("mission")
    step = SimpleNamespace(now=1.0, now_mono=1.0)
    for sid in (lead_sid, chief_sid):
        d._session_states[sid] = {"state": "idle", "last_event": 1.0}
        d._after_state_step(sid, step, None, stamp)
    assert d._session_states[chief_sid]["launch_plan"]["slot"] == "chief"
    assert d._session_states[lead_sid]["launch_plan"]["slot"] == "lead"
    await _close_all(d)
