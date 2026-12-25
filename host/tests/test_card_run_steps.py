"""What path a card's build run took: the closed step vocabulary, the table
that keeps each report, the daemon verb that takes it and the timeline that
draws it (`plans/2026-12-19-card-run-path-marks.md`).

Seams: `card_run_steps` is pure; the store is a real `BoardStore` on a temp
file; the daemon handler is a real `BobDaemon` with the session lookup, the
publish and the analytics sender stubbed; the success criterion drives the
real `gate.sh dispatch` and `loop.py close` under a temp `HOME`.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from dark_army_daemon import card_run_steps as crs
from dark_army_daemon import card_timeline
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / ".claude/skills/buildidea/gate.sh"
LOOP = REPO / ".claude/skills/buildidea/loop.py"


def _row(step, verdict="pass", *, session="s1", ts=1.0, rnd=0, cause="",
         reason="", repairs=None, gate_attempts=None):
    return {"ts": ts, "session_id": session, "step": step, "verdict": verdict,
            "round": rnd, "cause": cause, "reason": reason,
            "repairs": repairs, "gate_attempts": gate_attempts}


# --- clean --------------------------------------------------------------------


@pytest.mark.parametrize("step", ["preflight", "verify", "audit",
                                  "integration", "security"])
@pytest.mark.parametrize("verdict", ["pass", "warn", "block", "skipped"])
def test_clean_accepts_every_check_and_verdict(step, verdict):
    out, why = crs.clean({"step": step, "verdict": verdict})
    assert why == "" and out["step"] == step and out["verdict"] == verdict


def test_clean_accepts_a_repair_with_its_cause_and_round():
    out, why = crs.clean({"step": "repair", "cause": "audit", "round": 2,
                          "verdict": "pass"})
    assert why == ""
    assert (out["step"], out["verdict"], out["cause"], out["round"]) == (
        "repair", "", "audit", 2)


def test_clean_accepts_the_handoff_figures():
    out, why = crs.clean({"step": "handoff", "verdict": "pass",
                          "repairs": 2, "gate_attempts": 7})
    assert why == "" and (out["repairs"], out["gate_attempts"]) == (2, 7)


@pytest.mark.parametrize("fields", [
    {"step": "dance", "verdict": "pass"},
    {"step": "verify"},
    {"step": "verify", "verdict": "great"},
    {"step": "repair", "round": 1},
    {"step": "repair", "cause": "audit"},
    {"step": "repair", "cause": "audit", "round": 0},
    {"step": "repair", "cause": "audit", "round": 10},
    {"step": "repair", "cause": "mood", "round": 1},
    {"step": "repair", "cause": "audit", "round": True},
    {"step": "verify", "verdict": "pass", "gate_attempts": 3},
    {"step": "verify", "verdict": "pass", "repairs": 1},
    {"step": "handoff", "verdict": "pass", "repairs": True},
    {"step": "handoff", "verdict": "pass", "repairs": 1000},
    {"step": "handoff", "verdict": "pass", "gate_attempts": -1},
    {"step": "audit", "verdict": "pass", "round": 10},
    {},
    None,
])
def test_clean_refuses_each_bad_shape_in_a_sentence(fields):
    out, why = crs.clean(fields)
    assert out is None and why and isinstance(why, str)


def test_clean_maps_a_free_text_reason_to_other_and_drops_unknown_keys():
    out, why = crs.clean({"step": "security", "verdict": "skipped",
                          "reason": "because I said so", "card_id": "abc",
                          "note": "hello"})
    assert why == "" and out["reason"] == "other"
    assert set(out) == {"step", "verdict", "round", "cause", "reason",
                        "repairs", "gate_attempts"}


def test_clean_keeps_a_reason_only_with_skipped():
    out, _ = crs.clean({"step": "audit", "verdict": "pass",
                        "reason": "fast_lane"})
    assert out["reason"] == ""
    out, _ = crs.clean({"step": "audit", "verdict": "skipped",
                        "reason": "fast_lane"})
    assert out["reason"] == "fast_lane"


def test_clean_drops_a_round_on_a_step_that_takes_none():
    out, why = crs.clean({"step": "preflight", "verdict": "pass", "round": 3})
    assert why == "" and out["round"] == 0
    out, why = crs.clean({"step": "verify", "verdict": "block", "round": 2})
    assert why == "" and out["round"] == 2


# --- step_label ---------------------------------------------------------------


def test_step_label_words():
    assert crs.step_label(_row("verify", "pass")) == "Blind verify: PASS"
    assert crs.step_label(_row("preflight", "warn")) == "Plan check: WARN"
    assert crs.step_label(_row("security", "skipped", reason="fast_lane")) \
        == "Security review: skipped (short review)"
    assert crs.step_label(_row("repair", "", rnd=2, cause="audit")) \
        == "Repair round 2 (after bug scan)"
    assert crs.step_label(_row("handoff", "pass", repairs=1, gate_attempts=7)) \
        == "Run handed off: 1 repair round · 7 gate attempts"


# --- run_path -----------------------------------------------------------------


def test_run_path_empty():
    assert crs.run_path([]) == {"marks": [], "line": ""}


def test_run_path_a_clean_run():
    rows = [_row("preflight", "pass", session="plan", ts=1),
            _row("verify", "pass", ts=2), _row("audit", "pass", ts=3),
            _row("integration", "skipped", ts=4, reason="not_triggered"),
            _row("security", "skipped", ts=5, reason="fast_lane"),
            _row("handoff", "pass", ts=6, repairs=0, gate_attempts=4)]
    out = crs.run_path(rows)
    assert [m["step"] for m in out["marks"]] == [
        "preflight", "verify", "audit", "integration", "security", "handoff"]
    assert out["line"] == (
        "Preflight PASS · Verify PASS · Audit PASS · Integration skipped · "
        "Security skipped · 0 repair rounds · 4 gate attempts")


def test_run_path_verify_fail_repair_then_pass_says_after_one_block():
    rows = [_row("verify", "block", ts=1),
            _row("repair", "", ts=2, rnd=1, cause="verify"),
            _row("verify", "pass", ts=3)]
    out = crs.run_path(rows)
    assert out["line"].startswith("Verify PASS after 1 BLOCK")
    assert out["line"].endswith("1 repair round")
    verdicts = [m["verdict"] for m in out["marks"]]
    assert verdicts == ["block", "repair", "pass"]


def test_run_path_marks_only_the_newest_build_session():
    rows = [_row("verify", "block", session="old", ts=1),
            _row("verify", "pass", session="new", ts=5),
            _row("audit", "pass", session="new", ts=6)]
    out = crs.run_path(rows)
    assert [(m["step"], m["verdict"]) for m in out["marks"]] == [
        ("verify", "pass"), ("audit", "pass")]


def test_run_path_puts_the_refine_sessions_preflight_first():
    rows = [_row("preflight", "warn", session="plan", ts=1),
            _row("verify", "pass", session="build", ts=5)]
    out = crs.run_path(rows)
    assert [m["step"] for m in out["marks"]] == ["preflight", "verify"]
    assert out["line"].startswith("Preflight WARN · Verify PASS")


def test_run_path_uses_the_handoff_figure_over_the_repair_row_count():
    rows = [_row("repair", "", ts=1, rnd=1, cause="verify"),
            _row("handoff", "pass", ts=2, repairs=4, gate_attempts=9)]
    assert "4 repair rounds · 9 gate attempts" in crs.run_path(rows)["line"]


def test_run_path_repair_mark_carries_its_number_on_the_wire():
    out = crs.run_path([_row("repair", "", rnd=2, cause="audit")])
    mark = out["marks"][0]
    assert mark["verdict"] == "repair" and mark["round"] == 2
    assert mark["label"] == "Repair round 2 (after bug scan)"


# --- the store ----------------------------------------------------------------


@pytest.fixture
def store(tmp_path):
    s = BoardStore(tmp_path / "b.db")
    s.connect()
    try:
        yield s
    finally:
        s.close()


def _card(store, **kw):
    fields = {"title": "t", "project": "bob", "prompt": "go", "tool": "claude",
              "root": "/tmp/x", "column_name": "backlog"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


def _clean(**f):
    out, why = crs.clean(f)
    assert out, why
    return out


def test_the_table_exists_after_connect(store):
    names = {r[0] for r in store._conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "card_run_steps" in names


def test_record_on_an_unknown_card_is_refused(store):
    row, why = store.record_run_step("nope", "s", _clean(step="verify",
                                                        verdict="pass"))
    assert row is None and why == "no such card"


def test_record_and_read_back_in_order(store):
    card = _card(store)
    for v in ("block", "pass"):
        row, why = store.record_run_step(
            card["id"], "s1", _clean(step="verify", verdict=v))
        assert why == "" and row["verdict"] == v
    got = store.run_steps_for(card["id"])
    assert [r["verdict"] for r in got] == ["block", "pass"]
    assert store.run_step_counts() == {card["id"]: 2}


def test_the_ring_keeps_the_newest_sixty_four(store):
    card = _card(store)
    for i in range(crs.MAX_ROWS_PER_CARD + 5):
        store.record_run_step(card["id"], "s1", _clean(
            step="handoff", verdict="pass", repairs=i % 100))
    got = store.run_steps_for(card["id"])
    assert len(got) == crs.MAX_ROWS_PER_CARD
    assert got[-1]["repairs"] == (crs.MAX_ROWS_PER_CARD + 4) % 100


def test_delete_clear_done_and_prune_done_drop_the_rows(store):
    a, b, c = _card(store), _card(store, column_name="done"), _card(
        store, column_name="done")
    for card in (a, b, c):
        store.record_run_step(card["id"], "s", _clean(step="audit",
                                                      verdict="pass"))
    store.delete(a["id"])
    assert store.run_steps_for(a["id"]) == []
    count, token = store.done_scope()
    assert store.clear_done(count, token)[0] is True
    assert store.run_step_counts() == {}


def test_prune_done_drops_the_rows(store):
    card = _card(store, column_name="done")
    store.record_run_step(card["id"], "s", _clean(step="audit",
                                                  verdict="pass"))
    assert store.prune_done(time.time() + 3600) == 1
    assert store.run_step_counts() == {}


def test_an_orphan_row_is_swept_on_reconnect(tmp_path):
    s = BoardStore(tmp_path / "o.db")
    s.connect()
    card = _card(s)
    s.record_run_step(card["id"], "s", _clean(step="audit", verdict="pass"))
    s._conn.execute("DELETE FROM cards WHERE id = ?", (card["id"],))
    s._conn.commit()
    s.close()
    again = BoardStore(tmp_path / "o.db")
    again.connect()
    try:
        assert again.run_step_counts() == {}
    finally:
        again.close()


def test_the_timeline_facts_carry_run_steps_in_order(store):
    card = _card(store)
    store.record_run_step(card["id"], "s", _clean(step="verify",
                                                  verdict="pass"))
    store.record_run_step(card["id"], "s", _clean(step="audit",
                                                  verdict="block"))
    facts = store.card_timeline_facts(card["id"])
    assert [r["step"] for r in facts["run_steps"]] == ["verify", "audit"]


# --- the timeline -------------------------------------------------------------


def test_compose_one_mark_per_reported_check():
    facts = {"run_steps": [
        _row("verify", "pass", ts=100), _row("audit", "block", ts=110),
        _row("repair", "", ts=120, rnd=1, cause="audit"),
        _row("audit", "pass", ts=130),
        _row("integration", "skipped", ts=140, reason="not_triggered")]}
    out = card_timeline.compose({"id": "c", "created_at": 50.0}, facts, [], 200)
    marks = out["run_path"]["marks"]
    assert len(marks) == 5
    assert [m["verdict"] for m in marks] == [
        "pass", "block", "repair", "pass", "skipped"]
    kinds = [s["kind"] for s in out["steps"] if s["kind"].startswith("run_")]
    assert kinds == ["run_verify", "run_audit", "run_repair", "run_audit",
                     "run_integration"]
    labels = [s["label"] for s in out["steps"] if s["kind"].startswith("run_")]
    assert labels[0] == "Blind verify: PASS"
    assert labels[2] == "Repair round 1 (after bug scan)"


def test_compose_without_run_steps_has_an_empty_path():
    out = card_timeline.compose({"id": "c", "created_at": 50.0}, {}, [], 200)
    assert out["run_path"] == {"marks": [], "line": ""}
    assert card_timeline.unavailable("x")["run_path"] == {
        "marks": [], "line": ""}


# --- the daemon verb ----------------------------------------------------------


class _Sender:
    def __init__(self):
        self.events = []

    def track(self, event, props=None, **kw):
        self.events.append((event, dict(props or {})))
        return True


@pytest.fixture
def env(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    d._board = s
    sender = _Sender()
    published = []
    sessions = {}

    async def fresh(port):
        return "s1" if port == 51000 else None

    async def publish():
        published.append(1)

    monkeypatch.setattr(d, "_board_request_session_fresh", fresh)
    monkeypatch.setattr(d, "_publish_board", publish)
    monkeypatch.setattr(d, "analytics", lambda: sender)
    e = type("Env", (), {})()
    e.d, e.store, e.sender, e.published, e.sessions = d, s, sender, published, sessions
    try:
        yield e
    finally:
        s.close()


def _bound(store, sid="s1", **kw):
    card = _card(store, **kw)
    card, _ = store.bind_session(card["id"], sid)
    return card


@pytest.mark.asyncio
async def test_a_bound_open_card_gets_the_row_and_one_event(env):
    card = _bound(env.store)
    got, detail = await env.d.run_step_by_session(
        "s1", {"step": "verify", "verdict": "pass"})
    assert got is not None, detail
    rows = env.store.run_steps_for(card["id"])
    assert [(r["step"], r["verdict"], r["session_id"]) for r in rows] == [
        ("verify", "pass", "s1")]
    assert env.published
    assert env.sender.events == [("card_run_step_recorded", {
        "step": "verify", "verdict": "pass", "round": 0, "cause": "",
        "reason": ""})]


@pytest.mark.asyncio
async def test_the_tracked_props_are_enums_and_numbers_only(env):
    _bound(env.store)
    await env.d.run_step_by_session(
        "s1", {"step": "security", "verdict": "skipped", "reason": "free words"})
    event, props = env.sender.events[0]
    assert event == "card_run_step_recorded"
    allowed = {"step": crs.STEPS, "verdict": crs.VERDICTS + ("repair", ""),
               "cause": crs.REPAIR_CAUSES + ("",),
               "reason": crs.SKIP_REASONS + ("",)}
    for key, value in props.items():
        if isinstance(value, str):
            assert value in allowed[key], (key, value)
        else:
            assert isinstance(value, int) and not isinstance(value, bool)
    assert "card_id" not in props


@pytest.mark.asyncio
async def test_two_open_unbatched_cards_are_refused_and_nothing_is_written(env):
    a, b = _bound(env.store), _bound(env.store)
    got, detail = await env.d.run_step_by_session(
        "s1", {"step": "verify", "verdict": "pass"})
    assert got is None and "more than one" in detail
    assert env.store.run_step_counts() == {}
    assert env.sender.events == [] and not env.published


@pytest.mark.asyncio
async def test_a_batch_with_an_ended_member_resolves_to_the_live_one(env):
    ended = _bound(env.store)
    live = _bound(env.store)
    for card in (ended, live):
        env.store._conn.execute(
            "UPDATE cards SET batch_id = 'b1' WHERE id = ?", (card["id"],))
    env.store._conn.commit()
    env.store.mark_ended(ended["id"])
    got, detail = await env.d.run_step_by_session(
        "s1", {"step": "audit", "verdict": "pass"})
    assert got is not None, detail
    assert env.store.run_steps_for(live["id"])
    assert env.store.run_steps_for(ended["id"]) == []


@pytest.mark.asyncio
async def test_preflight_from_a_refining_session_lands_on_its_prep_card(env):
    prep = _card(env.store, column_name="prep")
    env.store.update(prep["id"], {"refine_session_id": "s1"}, bump=False)
    got, detail = await env.d.run_step_by_session(
        "s1", {"step": "preflight", "verdict": "warn"})
    assert got is not None, detail
    assert env.store.run_steps_for(prep["id"])[0]["step"] == "preflight"


@pytest.mark.asyncio
async def test_verify_from_a_refining_session_is_refused(env):
    prep = _card(env.store, column_name="prep")
    env.store.update(prep["id"], {"refine_session_id": "s1"}, bump=False)
    got, detail = await env.d.run_step_by_session(
        "s1", {"step": "verify", "verdict": "pass"})
    assert got is None and detail
    assert env.store.run_steps_for(prep["id"]) == []


@pytest.mark.asyncio
async def test_no_session_is_refused(env):
    reply = await env.d._handle_board_run_step_request(
        {"type": "board_run_step_request", "port": 1, "step": "verify",
         "verdict": "pass"})
    assert reply["ok"] is False and "which session" in reply["detail"]


@pytest.mark.asyncio
async def test_a_maintenance_session_is_refused(env, monkeypatch):
    _bound(env.store)
    monkeypatch.setattr(env.d, "_maintenance_stamped", lambda sid: True)
    got, detail = await env.d.run_step_by_session(
        "s1", {"step": "verify", "verdict": "pass"})
    assert got is None and detail
    assert env.store.run_step_counts() == {}


@pytest.mark.asyncio
async def test_the_handler_takes_no_card_id_and_replies_in_words(env):
    mine = _bound(env.store)
    other = _card(env.store)
    reply = await env.d._handle_board_run_step_request(
        {"type": "board_run_step_request", "port": 51000, "step": "verify",
         "verdict": "pass", "card_id": other["id"]})
    assert reply["ok"] is True
    assert env.store.run_steps_for(mine["id"])
    assert env.store.run_steps_for(other["id"]) == []


@pytest.mark.asyncio
async def test_an_invalid_step_is_refused_by_the_daemon_too(env):
    _bound(env.store)
    got, detail = await env.d.run_step_by_session(
        "s1", {"step": "verify", "verdict": "wonderful"})
    assert got is None and detail
    assert env.store.run_step_counts() == {}


def test_the_frame_stamps_run_step_count_beside_thread_count(env):
    src = (REPO / "host/dark_army_daemon/daemon_board.py").read_text()
    assert src.count('card["run_step_count"]') == 2


# --- the success criterion, end to end ---------------------------------------


def _gate(scratch, cwd, *args):
    e = {k: v for k, v in os.environ.items()}
    e["SCRATCH"] = str(scratch)
    return subprocess.run(["bash", str(GATE), *args], cwd=cwd, env=e,
                          capture_output=True, text=True)


@pytest.mark.asyncio
async def test_the_card_repair_count_matches_the_run_record(env, tmp_path):
    spec = importlib.util.spec_from_file_location("ship_loop_e2e", LOOP)
    loop = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loop)

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    card = _bound(env.store)

    reports = []
    for n, reason in enumerate(["initial", "verify", "audit", "security"], 1):
        done = _gate(scratch, work, "dispatch", str(n), reason)
        assert done.returncode == 0, done.stderr
        reports += [ln for ln in done.stdout.splitlines()
                    if ln.startswith("REPORT:")]
    assert len(reports) == 3
    with open(scratch / "ship-attempts.json", "a") as fh:
        for i in range(5):
            fh.write(json.dumps({"gate": "pytest-targeted", "attempt": i % 3,
                                 "dispatch": 1, "exit": 0}) + "\n")

    # The run reports each check as it returns, and each repair from its line.
    await env.d.run_step_by_session("s1", {"step": "verify", "verdict": "block"})
    for line in reports:
        fields = dict(p.split("=", 1) for p in line.split()[2:])
        fields["step"] = "repair"
        fields["round"] = int(fields["round"])
        got, detail = await env.d.run_step_by_session("s1", fields)
        assert got is not None, detail
    await env.d.run_step_by_session("s1", {"step": "verify", "verdict": "pass"})
    await env.d.run_step_by_session("s1", {"step": "audit", "verdict": "pass"})
    await env.d.run_step_by_session(
        "s1", {"step": "security", "verdict": "pass"})

    home = tmp_path / "home"
    home.mkdir()
    lines = []
    assert loop.main(["close", "--scratch", str(scratch), "--card", "c",
                      "--plan", "/p.md", "--verify", "PASS", "--audit", "SHIP",
                      "--integration", "none", "--security", "CLEAN",
                      "--closed", "yes", "--state-file", str(tmp_path / "x"),
                      "--root", "/work/proj"],
                     env={"HOME": str(home)}, out=lines.append) == 0
    tally = [ln for ln in lines if ln.startswith("TALLY ")]
    assert len(tally) == 1
    figures = dict(p.split("=") for p in tally[0].split()[1:])
    row = json.loads((home / ".dark-army" / "ship-runs.jsonl").read_text())
    repairs = sum(row["dispatches"].values()) - row["dispatches"]["initial"]
    attempts = sum(row["gate_attempts"].values())
    assert repairs == 3 and attempts == 5
    assert int(figures["repairs"]) == repairs
    assert int(figures["gate_attempts"]) == attempts

    got, detail = await env.d.run_step_by_session("s1", {
        "step": "handoff", "verdict": "pass",
        "repairs": int(figures["repairs"]),
        "gate_attempts": int(figures["gate_attempts"])})
    assert got is not None, detail

    facts = env.store.card_timeline_facts(card["id"])
    path = card_timeline.compose(card, facts, [], 10 ** 10)["run_path"]
    assert sum(1 for m in path["marks"] if m["verdict"] == "repair") == repairs
    assert "3 repair rounds" in path["line"]
    assert "%d gate attempts" % attempts in path["line"]
    checks = [m for m in path["marks"] if m["step"] in (
        "verify", "audit", "security")]
    assert len(checks) == 4


def test_the_channel_copy_of_the_vocabulary_equals_the_source():
    from dark_army_daemon import channel_server as cs
    assert cs.RUN_STEPS == crs.STEPS
    assert cs.RUN_VERDICTS == crs.VERDICTS
    assert cs.RUN_SKIP_REASONS == crs.SKIP_REASONS
    assert cs.RUN_REPAIR_CAUSES == crs.REPAIR_CAUSES
    assert (cs.RUN_MAX_ROUND, cs.RUN_MAX_FIGURE) == (crs.MAX_ROUND,
                                                      crs.MAX_FIGURE)
