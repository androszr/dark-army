"""Interview records on the card (`plans/2026-12-06-decision-records-revisit-if.md`).

What a person sees: open a planned card and each question asked when it was
planned is there, the option chosen, who chose it, when, and one line of why;
planning the card again replaces them. Seams: the pure parser over literal
plan text, the store on a temp `board.db`, the attach seam on a stub daemon
with a plan file under a temp root, and the on-open card read.
"""

from __future__ import annotations

import asyncio
import sqlite3

import pytest

from dark_army_daemon import board, board_workflow
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

PLAN = """\
# A plan

- **Date:** 2026-12-06
- **Slug:** x

## Idea

Words.

## Interview record

<!-- A comment line is not a record. -->

- **Asked:** Where do they live? **Options:** a table | a column **Chose:** a table **By:** person **Why:** it has fields.
- **Asked:** Who writes? **Options:** two verbs **Chose:** two verbs **By:** guessed **Why:** assumed by default.
- **Asked:** <question> **Options:** <a> | <b> **Chose:** <a> **By:** person **Why:** <one line>
- none

## Steps

- **Asked:** Not a record. **Options:** x **Chose:** x **By:** person **Why:** it sits outside the section.
"""


# --- the parser -------------------------------------------------------------------------


def test_the_parser_reads_five_labels_and_the_plans_date():
    got = board_workflow.parse_interview_record(PLAN)
    assert [r["question"] for r in got] == ["Where do they live?", "Who writes?"]
    first = got[0]
    assert first["options"] == ["a table", "a column"]
    assert first["chosen"] == "a table"
    assert first["by"] == "person"
    assert first["why"] == "it has fields."
    assert first["decided_on"] == "2026-12-06"


def test_an_unknown_by_is_assumed_and_a_placeholder_or_none_yields_nothing():
    got = board_workflow.parse_interview_record(PLAN)
    assert got[1]["by"] == "assumed"
    assert all("<" not in r["question"] for r in got)


def test_a_bullet_outside_the_section_is_ignored():
    got = board_workflow.parse_interview_record(PLAN)
    assert "Not a record." not in [r["question"] for r in got]


def test_no_section_or_a_none_section_is_no_records():
    assert board_workflow.parse_interview_record("# t\n\n## Idea\n\nx\n") == []
    assert board_workflow.parse_interview_record(
        "## Interview record\n\n- none\n") == []
    assert board_workflow.parse_interview_record("") == []


def test_a_missing_date_leaves_decided_on_empty():
    text = PLAN.replace("- **Date:** 2026-12-06\n", "")
    assert board_workflow.parse_interview_record(text)[0]["decided_on"] == ""


def test_the_parser_caps_the_count_and_clamps_the_words():
    line = ("- **Asked:** {q} **Options:** {o} **Chose:** {c} **By:** person "
            "**Why:** {w}\n")
    lines = "".join(line.format(q="Q%d" % i, o="a | b", c="a", w="y")
                    for i in range(board.MAX_CARD_DECISIONS + 5))
    got = board_workflow.parse_interview_record("## Interview record\n\n" + lines)
    assert len(got) == board.MAX_CARD_DECISIONS
    big = line.format(q="q" * 900, o=" | ".join("o" * 300 for _ in range(9)),
                      c="c" * 900, w="w" * 900)
    one = board_workflow.parse_interview_record("## Interview record\n\n" + big)[0]
    assert len(one["question"]) == board.MAX_DECISION_QUESTION_CHARS
    assert len(one["options"]) == board.MAX_DECISION_OPTIONS
    assert all(len(o) <= board.MAX_DECISION_OPTION_CHARS for o in one["options"])
    assert len(one["chosen"]) == board.MAX_DECISION_CHOSEN_CHARS
    assert len(one["why"]) == board.MAX_DECISION_WHY_CHARS


def test_the_reader_reads_a_file_and_a_missing_one_is_empty(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text(PLAN, encoding="utf-8")
    assert len(board_workflow.read_plan_interview_record(p)) == 2
    assert board_workflow.read_plan_interview_record(tmp_path / "gone.md") == []


# --- the store --------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path):
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    try:
        yield s
    finally:
        s.close()


def _card(store, title="t"):
    c, detail = store.create({"title": title, "root": "/project", "tool": "claude"})
    assert c is not None, detail
    return c


def _records(*names):
    return [{"question": n, "options": ["a", "b"], "chosen": "a", "by": "person",
             "why": "because", "decided_on": "2026-12-06"} for n in names]


def test_seeding_stores_and_reads_back_in_order(store):
    c = _card(store)
    n, detail = store.seed_card_decisions(c["id"], _records("one", "two"), "p.md")
    assert n == 2, detail
    rows = store.card_decisions(c["id"])
    assert [r["question"] for r in rows] == ["one", "two"]
    r = rows[0]
    assert r["options"] == ["a", "b"] and r["chosen"] == "a"
    assert r["decided_by"] == "person" and r["decided_on"] == "2026-12-06"
    assert r["why"] == "because" and r["reopened"] is False
    assert r["id"]


def test_planning_again_replaces_the_records_rather_than_adding_a_second_set(store):
    c = _card(store)
    store.seed_card_decisions(c["id"], _records("one", "two"), "p.md")
    store.seed_card_decisions(c["id"], _records("three"), "q.md")
    assert [r["question"] for r in store.card_decisions(c["id"])] == ["three"]
    store.seed_card_decisions(c["id"], [], "r.md")
    assert store.card_decisions(c["id"]) == []


def test_seeding_a_missing_card_is_refused_and_writes_nothing(store):
    n, detail = store.seed_card_decisions("nope", _records("x"), "p.md")
    assert n is None and detail
    assert store._conn.execute(
        "SELECT COUNT(*) FROM card_decisions").fetchone()[0] == 0


def test_seeding_touches_neither_the_card_nor_its_revision(store):
    c = _card(store)
    before = store.get(c["id"])
    store.seed_card_decisions(c["id"], _records("one"), "p.md")
    after = store.get(c["id"])
    assert after["revision"] == before["revision"]
    assert "decisions" not in after and "card_decisions" not in after


def test_the_table_is_nobodys_writable_field():
    assert "card_decisions" not in board.BoardStore._WRITABLE
    assert "decisions" not in ApiServer._BOARD_FIELDS


def test_delete_clear_done_and_prune_take_the_records_with_the_card(store):
    c = _card(store, "a")
    store.seed_card_decisions(c["id"], _records("one"), "p.md")
    ok, _ = store.delete(c["id"])
    assert ok and store.card_decisions(c["id"]) == []

    d = _card(store, "b")
    store.seed_card_decisions(d["id"], _records("one"), "p.md")
    store.update(d["id"], {"column_name": "done"})
    count, token = store.done_scope()
    assert store.clear_done(count, token)[0] is True
    assert store.card_decisions(d["id"]) == []

    e = _card(store, "c")
    store.seed_card_decisions(e["id"], _records("one"), "p.md")
    store.update(e["id"], {"column_name": "done"})
    store._conn.execute("UPDATE cards SET done_at = 1 WHERE id = ?", (e["id"],))
    store._conn.commit()
    assert store.prune_done(10.0) == 1
    assert store.card_decisions(e["id"]) == []


def test_connect_sweeps_records_whose_card_is_gone(tmp_path):
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    c = _card(s)
    s.seed_card_decisions(c["id"], _records("one"), "p.md")
    s._conn.execute("DELETE FROM cards WHERE id = ?", (c["id"],))
    s._conn.commit()
    s.close()
    again = BoardStore(tmp_path / "board.db")
    again.connect()
    try:
        assert again._conn.execute(
            "SELECT COUNT(*) FROM card_decisions").fetchone()[0] == 0
    finally:
        again.close()


def test_an_older_file_without_the_table_gains_it_on_connect(tmp_path):
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    c = _card(s)
    s._conn.execute("DROP TABLE card_decisions")
    s._conn.execute("UPDATE schema_meta SET value = '44' WHERE key = 'version'")
    s._conn.commit()
    s.close()
    again = BoardStore(tmp_path / "board.db")
    again.connect()
    try:
        assert again.seed_card_decisions(c["id"], _records("x"), "p.md")[0] == 1
    finally:
        again.close()


def test_an_older_builds_select_star_never_sees_the_records(store):
    c = _card(store)
    store.seed_card_decisions(c["id"], _records("one"), "p.md")
    row = store._conn.execute(
        "SELECT * FROM cards WHERE id = ?", (c["id"],)).fetchone()
    assert "options" not in row.keys() and "chosen" not in row.keys()


# --- the attach seam --------------------------------------------------------------------


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    d._board = s
    try:
        yield d, s
    finally:
        s.close()


def test_attaching_a_plan_copies_its_interview_onto_the_card(daemon, tmp_path):
    d, s = daemon
    c = _card(s)
    plan = tmp_path / "plan.md"
    plan.write_text(PLAN, encoding="utf-8")
    asyncio.run(d._seed_from_plan(c, str(plan)))
    rows = s.card_decisions(c["id"])
    assert [r["question"] for r in rows] == ["Where do they live?", "Who writes?"]
    assert rows[1]["decided_by"] == "assumed"


def test_a_second_plan_replaces_the_first_plans_records(daemon, tmp_path):
    d, s = daemon
    c = _card(s)
    first = tmp_path / "one.md"
    first.write_text(PLAN, encoding="utf-8")
    second = tmp_path / "two.md"
    second.write_text(PLAN.split("- **Asked:** Who writes?")[0]
                      + "\n## Steps\n", encoding="utf-8")
    asyncio.run(d._seed_from_plan(c, str(first)))
    asyncio.run(d._seed_from_plan(c, str(second)))
    assert [r["question"] for r in s.card_decisions(c["id"])] == [
        "Where do they live?"]


def test_a_plan_with_no_section_seeds_nothing_and_the_attach_still_lands(
        daemon, tmp_path):
    d, s = daemon
    c = _card(s)
    plan = tmp_path / "plan.md"
    plan.write_text("# t\n\n## Idea\n\nx\n", encoding="utf-8")
    out = asyncio.run(d._seed_from_plan(c, str(plan)))
    assert out["id"] == c["id"]
    assert s.card_decisions(c["id"]) == []


# --- the card read ----------------------------------------------------------------------


def test_the_on_open_read_carries_decisions_beside_the_timeline_only(daemon):
    d, s = daemon
    c = _card(s)
    s.seed_card_decisions(c["id"], _records("one"), "p.md")
    srv = ApiServer(d, port=0)
    on_open = srv._card_collect(c["id"], with_plan=True, with_timeline=True)
    assert [r["question"] for r in on_open["decisions"]] == ["one"]
    assert on_open["decisions"][0]["options"] == ["a", "b"]
    assert "decisions" not in on_open["cards"][0]
    assert "decisions" not in srv._card_collect(c["id"], with_plan=True)
    assert "decisions" not in srv._card_collect(c["id"], with_plan=False)


def test_a_failing_decisions_read_leaves_the_key_absent_not_raised(daemon, monkeypatch):
    d, s = daemon
    c = _card(s)
    monkeypatch.setattr(s, "card_decisions",
                        lambda _id: (_ for _ in ()).throw(sqlite3.Error("boom")))
    srv = ApiServer(d, port=0)
    out = srv._card_collect(c["id"], with_plan=True, with_timeline=True)
    assert "decisions" not in out and out["timeline"]["available"] is True


def test_a_card_that_does_not_exist_has_no_decisions_key(daemon):
    d, _ = daemon
    srv = ApiServer(d, port=0)
    out = srv._card_collect("nope", with_plan=True, with_timeline=True)
    assert out.get("decisions", []) == []


# --- Phase 3: Reopen --------------------------------------------------------------------

from dark_army_daemon import dispatch  # noqa: E402
from tests.test_board_refine import (  # noqa: E402,F401
    _arm_spawn, _make, _project, daemon as refine_daemon)


def _planned(store, n=2, **kw):
    """A Backlog card carrying a plan and `n` recorded decisions."""
    c = _make(store, **kw)
    got, detail = store.attach_plan(c["id"], "plans/the-plan.md", "planner-1")
    assert got is not None, detail
    store.seed_card_decisions(c["id"], _records(*[f"q{i}" for i in range(n)]),
                              "plans/the-plan.md")
    return store.get(c["id"])


def test_reopening_marks_the_decision_sends_the_card_to_prep_and_clears_its_plan(
        refine_daemon):
    _, s = refine_daemon
    c = _planned(s)
    rows = s.card_decisions(c["id"])
    got, detail = s.reopen_card_decision(c["id"], rows[0]["id"])
    assert got is not None, detail
    assert got["column_name"] == "prep" and got["plan_path"] == ""
    assert got["plan_approved"] == "" and got["revision"] == c["revision"] + 1
    after = s.card_decisions(c["id"])
    assert [r["reopened"] for r in after] == [True, False]
    assert len(after) == 2, "the rows survive until the next attach"


def test_a_reopened_card_passes_refine_guard_and_a_new_attach_replaces_the_rows(
        refine_daemon):
    _, s = refine_daemon
    c = _planned(s)
    s.reopen_card_decision(c["id"], s.card_decisions(c["id"])[0]["id"])
    card = s.get(c["id"])
    ok, detail = dispatch.refine_guard(
        card, roots={"/tmp", "/private/tmp"}, in_flight=[], now=1e12)
    assert ok, detail
    got, detail = s.attach_plan(c["id"], "plans/second.md", "planner-2")
    assert got is not None and got["column_name"] == "backlog", detail
    s.seed_card_decisions(c["id"], _records("fresh"), "plans/second.md")
    rows = s.card_decisions(c["id"])
    assert [r["question"] for r in rows] == ["fresh"]
    assert rows[0]["reopened"] is False


def test_reopen_is_refused_in_words_for_queued_running_done_and_repeats(refine_daemon):
    _, s = refine_daemon
    c = _planned(s)
    d0, d1 = [r["id"] for r in s.card_decisions(c["id"])]
    s._conn.execute("UPDATE cards SET queue_state = 'queued' WHERE id = ?", (c["id"],))
    s._conn.commit()
    got, detail = s.reopen_card_decision(c["id"], d0)
    assert got is None and "not queued" in detail
    s._conn.execute("UPDATE cards SET queue_state = '', column_name = 'done' WHERE id = ?",
                    (c["id"],))
    s._conn.commit()
    assert s.reopen_card_decision(c["id"], d0)[0] is None
    s._conn.execute("UPDATE cards SET column_name = 'in_progress' WHERE id = ?", (c["id"],))
    s._conn.commit()
    assert s.reopen_card_decision(c["id"], d0)[0] is None
    s._conn.execute("UPDATE cards SET column_name = 'backlog', refine_state = 'live'"
                    " WHERE id = ?", (c["id"],))
    s._conn.commit()
    assert s.reopen_card_decision(c["id"], d0)[0] is None
    s._conn.execute("UPDATE cards SET refine_state = '' WHERE id = ?", (c["id"],))
    s._conn.commit()
    assert s.get(c["id"])["plan_path"], "refusals changed nothing"
    assert s.reopen_card_decision(c["id"], d0)[0] is not None
    got, detail = s.reopen_card_decision(c["id"], d0)
    assert got is None and "already reopened" in detail
    other = _planned(s, n=1, title="other")
    got, detail = s.reopen_card_decision(other["id"], d1)
    assert got is None and "no such decision" in detail
    assert s.reopen_card_decision("nope", d1)[0] is None


def test_the_route_is_loopback_only():
    assert "board_decision_reopen" in ApiServer.BOARD_ACTIONS
    assert "board_decision_reopen" not in ApiServer.LAN_ACTIONS
    assert "board_decision_reopen" not in ApiServer.REMOTE_ACTIONS
    assert "board_decision_reopen" not in ApiServer._LAN_BOARD


@pytest.mark.asyncio
async def test_the_route_reopens_through_board_action(refine_daemon):
    d, s = refine_daemon
    c = _planned(s)
    srv = ApiServer(d, port=0)
    did = s.card_decisions(c["id"])[0]["id"]
    status, _, body = await srv._board_action(
        "board_decision_reopen", {"card_id": c["id"], "decision_id": did})
    assert status == 200 and s.get(c["id"])["column_name"] == "prep"
    status, _, body = await srv._board_action(
        "board_decision_reopen", {"card_id": c["id"], "decision_id": did})
    assert status == 409 and b"already reopened" in body


def test_reopened_block_is_empty_with_none_and_names_question_and_old_choice():
    recs = [{"question": "Where?", "chosen": "a table", "why": "fields",
             "reopened": False}]
    assert dispatch.reopened_block(recs) == ""
    assert dispatch.reopened_block(None) == ""
    recs[0]["reopened"] = True
    block = dispatch.reopened_block(recs)
    assert block.startswith(dispatch.REOPENED_BLOCK_HEAD)
    assert "- Where? (was: a table; fields)" in block


def test_batch_blocks_include_the_block_per_card_only_where_reopened():
    cards = [{"id": "a", "title": "A"},
             {"id": "b", "title": "B", "reopened_decisions": [
                 {"question": "Q?", "chosen": "x", "why": "y", "reopened": True}]}]
    out = dispatch.batch_blocks(cards)
    first, second = out.split("## Card 2")
    assert "Reopened decisions" not in first and "- Q? (was: x; y)" in second


@pytest.mark.asyncio
async def test_the_next_refine_names_the_reopened_question_after_the_objective(
        refine_daemon, monkeypatch):
    d, s = refine_daemon
    c = _planned(s, beneficiary="Ops")
    s.reopen_card_decision(c["id"], s.card_decisions(c["id"])[0]["id"])
    spawns = []
    _arm_spawn(d, monkeypatch, spawns)
    ok, detail = await d.refine_card(c["id"])
    assert ok, detail
    card = s.get(c["id"])
    want = (dispatch.refine_prompt(card) + dispatch.objective_block(card)
            + dispatch.reopened_block(s.card_decisions(c["id"])))
    # The planner session now rides its role's model flags before the prompt.
    assert spawns[0]["argv"][0] == "/bin/claude"
    assert spawns[0]["argv"][-1] == want
    assert "q0" in want and "q1" not in want


@pytest.mark.asyncio
async def test_a_replan_with_no_interview_record_clears_the_old_rows_and_the_reopened_block(
        refine_daemon, monkeypatch, tmp_path):
    d, s = refine_daemon
    c = _planned(s)
    s.reopen_card_decision(c["id"], s.card_decisions(c["id"])[0]["id"])
    s.update(c["id"], {"refine_session_id": "planner-1", "refine_state": "live"})
    root, plan = _project(tmp_path)
    s._conn.execute("UPDATE cards SET root = ? WHERE id = ?", (str(root), c["id"]))
    s._conn.commit()
    got, detail = await d.attach_plan_by_session("planner-1", str(plan))
    assert got is not None, detail
    assert s.card_decisions(c["id"]) == []
    assert s.reopened_decisions(c["id"]) == []
    assert dispatch.reopened_block(s.reopened_decisions(c["id"])) == ""
