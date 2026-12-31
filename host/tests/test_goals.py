# host/tests/test_goals.py
"""Goals and autopilot (`goals.py`, `plans/2026-12-05-autopilot-goals.md`).

What must hold: a goal is filed with a charter that parses; the cards its
pilot files carry its id and nobody else can set one; autopilot starts at
most one card per goal, only while the goal card is In progress, the
deadline has not passed, the card cap is not reached, the five-hour window
is under the charter's share (an unknown reading holds), and nothing of the
goal is running, queued or waiting for the person's MERGE; the start is
`dispatch_card` and nothing else; the pilot is woken when a card finishes or
cannot start; the goal card holds no place in its project.
"""
import asyncio
import os
import sqlite3
import time

import pytest
from types import SimpleNamespace

from dark_army_daemon import board as board_mod
from dark_army_daemon import board_queue
from dark_army_daemon import channel_server as cs
from dark_army_daemon import dispatch, feature_flags, finished_hold, merge_trip
from dark_army_daemon import goals
from dark_army_daemon import merges
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore, normalise_kind
from dark_army_daemon.daemon import BobDaemon

from tests.test_loop_renew import _post

NOW = time.time()
CHARTER = """# Goal: Model trains

- **Goal:** A working model-trains game whose growing gamification keeps players coming back.
- **Done when:** a playable first level | XP and badges | a daily challenge
- **For whom:** casual players
- **Never:** no payments
- **Deadline:** {deadline}
- **Budget:** half

## Milestones

1. A playable first level.
"""


def test_a_looks_like_line_is_prose_the_daemon_ignores():
    text = CHARTER.format(deadline=_deadline(10)).replace(
        "- **Never:** no payments\n",
        "- **Never:** no payments\n- **Looks like:** https://example.com\n")
    fields = goals.parse_charter(text)
    assert goals.check_charter(fields) == []
    assert "looks like" not in fields


def _deadline(days: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(NOW + days * 86400))


# ── the charter ────────────────────────────────────────────────────────


def test_a_charter_parses_and_checks():
    fields = goals.parse_charter(CHARTER.format(deadline=_deadline(10)))
    assert fields["budget"] == "half"
    assert fields["done when"].startswith("a playable first level")
    assert goals.check_charter(fields) == []


@pytest.mark.parametrize("text, problem", [
    ("- **Goal:** x\n- **Done when:** y\n- **Deadline:** 2026-12-19\n",
     "no Budget line"),
    ("- **Goal:** x\n- **Done when:** y\n- **Deadline:** soon\n- **Budget:** half\n",
     "Deadline must be a date"),
    ("- **Goal:** x\n- **Done when:** y\n- **Deadline:** 2026-12-19\n- **Budget:** lots\n",
     "Budget must be light, half or most"),
])
def test_a_bad_charter_names_what_is_wrong(text, problem):
    problems = goals.check_charter(goals.parse_charter(text))
    assert any(problem in p for p in problems), problems


@pytest.mark.parametrize("word, share", [
    ("Half", 50), ("60%", 60),
    ("0", None), ("lots", None),
])
def test_budget_words(word, share):
    assert goals.budget_share(word) == share


def test_read_charter_reads_a_file_and_caches_it(tmp_path):
    path = tmp_path / "charter.md"
    path.write_text(CHARTER.format(deadline=_deadline(3)))
    assert goals.read_charter(str(path))["budget"] == "half"
    path.write_text(CHARTER.format(deadline=_deadline(3)).replace("half", "most!!"))
    assert goals.read_charter(str(path))["budget"] == "most!!"
    assert goals.read_charter(str(tmp_path / "missing.md")) == {}


# ── the budget ─────────────────────────────────────────────────────────


def test_under_the_share_starts():
    assert goals.budget_hold(50, 31.0, NOW + 3600, NOW) == ""


def test_at_or_over_the_share_holds_and_says_until_when():
    hold = goals.budget_hold(50, 52.0, NOW + 3600, NOW)
    assert hold.startswith("Autopilot paused until ")
    assert "52% of your 50%" in hold


def test_an_unknown_reading_holds():
    assert goals.budget_hold(50, None, None, NOW).startswith("Autopilot waits")


def test_a_reading_from_a_window_that_reset_reads_as_empty():
    # Holding for a fresh reading stalled an idle goal for good: nothing
    # running means nothing produces one. A new window starts empty.
    assert goals.budget_hold(50, 90.0, NOW - 60, NOW) == ""


def test_an_unfit_charter_says_autopilot_waits():
    line = goals.goal_line(_goal(), [], {}, 10.0, NOW + 60, now=NOW)
    assert goals.CHARTER_UNFIT in line


def test_a_charter_outside_its_root_or_not_a_file_reads_empty(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    outside = tmp_path / "charter.md"
    outside.write_text(CHARTER.format(deadline=_deadline(9)))
    assert goals.read_charter(str(outside), str(root)) == {}
    link = root / "charter.md"
    link.symlink_to(outside)
    assert goals.read_charter(str(link), str(root)) == {}
    fifo = root / "fifo.md"
    os.mkfifo(fifo)
    assert goals.read_charter(str(fifo), str(root)) == {}, \
        "a FIFO in the charter's place must not block the thread"
    inside = root / "real.md"
    inside.write_text(CHARTER.format(deadline=_deadline(9)))
    assert goals.read_charter(str(inside), str(root))["budget"] == "half"


# ── the goal line and the mark ─────────────────────────────────────────


def _goal(column="in_progress", **kw):
    card = {"id": "g1", "kind": "goal", "title": "Goal: Model trains",
            "column_name": column, "plan_path": "", "session_id": "pilot"}
    card.update(kw)
    return card


def _kid(cid, column="backlog", **kw):
    card = {"id": cid, "goal_id": "g1", "title": f"card {cid}",
            "column_name": column, "plan_path": f"/p/{cid}.md",
            "link_state": "", "queue_state": "", "dispatch_error": ""}
    card.update(kw)
    return card


def test_the_goal_line_counts_and_shows_the_window():
    charter = goals.parse_charter(CHARTER.format(deadline=_deadline(9)))
    kids = [_kid("a", "done"), _kid("b", "in_progress", link_state="live"),
            _kid("c")]
    line = goals.goal_line(_goal(), kids, charter, 31.0, NOW + 3600, now=NOW)
    assert line.startswith("AUTOPILOT · 1 of 3 done · 1 running")
    assert "window 31% of 50%" in line
    assert line.endswith("9 days left")


def test_the_goal_line_says_paused_over_budget():
    charter = goals.parse_charter(CHARTER.format(deadline=_deadline(9)))
    line = goals.goal_line(_goal(), [], charter, 60.0, NOW + 3600, now=NOW)
    assert "no cards yet" in line
    assert "Autopilot paused until" in line


def test_the_goal_line_when_off_and_when_finished():
    charter = goals.parse_charter(CHARTER.format(deadline=_deadline(9)))
    assert goals.goal_line(_goal("backlog"), [], charter, 10.0, NOW + 60,
                           now=NOW).startswith("GOAL · autopilot off")
    assert goals.goal_line(_goal("done"), [], charter, 10.0, NOW + 60,
                           now=NOW).startswith("GOAL FINISHED")


def test_the_goal_line_names_a_merge_wait():
    charter = goals.parse_charter(CHARTER.format(deadline=_deadline(9)))
    # Untried on a running goal: Dark Army merges it by itself.
    kids = [_kid("a", "done", worktree_branch="card/a", merge_state="")]
    line = goals.goal_line(_goal(), kids, charter, 10.0, NOW + 60, now=NOW)
    assert "1 merging" in line and "MERGE" not in line
    # A conflict, or the goal paused: the person's MERGE.
    kids = [_kid("a", "done", worktree_branch="card/a", merge_state="conflict")]
    line = goals.goal_line(_goal(), kids, charter, 10.0, NOW + 60, now=NOW)
    assert "1 waiting for your MERGE" in line
    kids = [_kid("a", "done", worktree_branch="card/a", merge_state="")]
    line = goals.goal_line(_goal("backlog"), kids, charter, 10.0, NOW + 60,
                           now=NOW)
    assert "1 waiting for your MERGE" in line


@pytest.mark.parametrize("kw, ready", [
    ({}, True),
    ({"merge_state": "merged"}, False),
    ({"merge_state": "conflict"}, False),
    ({"merge_state": "checks_failed"}, False),
    ({"review_verdict": "stop"}, True),
    ({"worktree_branch": ""}, False),
    ({"column_name": "in_progress"}, False),
])
def test_auto_merge_ready(kw, ready):
    card = _kid("a", "done", worktree_branch="card/a", merge_state="")
    card.update(kw)
    assert goals.auto_merge_ready(card) is ready


def test_the_goal_line_says_the_deadline_passed():
    charter = goals.parse_charter(CHARTER.format(deadline=_deadline(-2)))
    line = goals.goal_line(_goal(), [], charter, 10.0, NOW + 60, now=NOW)
    assert "the deadline has passed" in line


def test_the_child_mark_names_the_goal():
    assert goals.child_mark(_goal()) == "AUTO · Goal: Model trains"
    assert goals.child_mark(None) == "AUTO"


def test_the_child_mark_puts_the_state_before_the_goal():
    """The state first, so a one-line clip takes the goal's title."""
    assert goals.child_mark(_goal(), "Step 2 of 5 · running") == \
        "AUTO · Step 2 of 5 · running · Goal: Model trains"
    assert goals.child_mark(None, "building") == "AUTO · building"


def _steps():
    return [
        _kid("a", "done", route_step="1", merge_state="merged",
             worktree_branch="b/a"),
        _kid("b", "in_progress", route_step="2", link_state="live",
             blocked_by="a"),
        _kid("c", route_step="3", blocked_by="b"),
        _kid("d", route_step="4", blocked_by="a"),
        _kid("e", "in_progress", route_step="5", link_state="ended"),
        _kid("f", route_step="6", blocked_by="e"),
        _kid("g", route_step="replaced"),
        _kid("h", route_step="7"),
    ]


def test_each_step_says_where_it_stands_on_the_board():
    from dark_army_daemon import autopilot_view
    read = autopilot_view.step_readings(_steps(), goal_on=True)
    assert read["a"] == ("Step 1 of 7 · done", "quiet")
    assert read["b"] == ("Step 2 of 7 · running", "")
    assert read["c"] == ("Step 3 of 7 · waits for step 2", "")
    assert read["d"] == ("Step 4 of 7 · up next", "")
    assert read["e"] == ("Step 5 of 7 · stopped short", "warn")
    assert read["f"][1] == "warn"
    assert read["f"][0].startswith("Step 6 of 7 · held by step 5")
    assert read["g"] == ("Replaced by a later route", "quiet")
    assert read["h"] == ("Step 7 of 7 · ready, waits its turn", "")


def test_a_step_says_autopilot_is_off_while_it_is():
    from dark_army_daemon import autopilot_view
    read = autopilot_view.step_readings(_steps(), goal_on=False)
    assert read["d"] == ("Step 4 of 7 · up next · autopilot off", "")
    assert read["c"][0].endswith("· autopilot off")
    assert read["b"] == ("Step 2 of 7 · running", "")


def test_a_card_that_is_no_step_wears_its_chip():
    from dark_army_daemon import autopilot_view
    read = autopilot_view.step_readings(
        [_kid("x", "in_progress", link_state="live"),
         _kid("y", decision_question="Which store?")], goal_on=True)
    assert read["x"] == ("building", "")
    assert read["y"] == ("needs a decision", "warn")
    assert autopilot_view.step_readings([], goal_on=True) == {}


def test_the_board_card_wears_its_step_and_tone(daemon):
    goal = _goal()
    kids = _steps()
    memo = {}
    for kid in kids:
        daemon._decorate_goal(kid, {"g1": goal}, [goal] + kids, (10.0, None),
                              step_memo=memo)
    by = {k["id"]: k for k in kids}
    assert by["b"]["goal_mark"] == \
        "AUTO · Step 2 of 7 · running · Goal: Model trains"
    assert "goal_mark_tone" not in by["b"]
    assert by["e"]["goal_mark_tone"] == "warn"
    assert by["a"]["goal_mark_tone"] == "quiet"
    assert list(memo) == ["g1"]


# ── the prompts ────────────────────────────────────────────────────────


def test_a_goal_opens_its_pilot_on_the_charter():
    prompt = dispatch.start_prompt(_goal(plan_path="/r/goals/x/charter.md"))
    assert prompt.startswith("/autopilot /r/goals/x/charter.md")


def test_a_goal_without_a_charter_opens_the_interview_first():
    prompt = dispatch.start_prompt(_goal(summary="build the trains game"))
    assert prompt.startswith("/goal build the trains game")


def test_a_goals_card_opens_with_the_preamble_then_the_plan():
    prompt = dispatch.start_prompt(dict(_kid("a"), goal_title="Goal: X"))
    assert prompt.startswith("AUTOPILOT — this card belongs to the goal")
    assert "Goal: X" in prompt
    assert "/buildidea implement /p/a.md" in prompt
    assert "dark_army_needs_decision" in prompt
    assert "Decisions made without you" in prompt


def test_an_ordinary_card_has_no_preamble():
    prompt = dispatch.start_prompt({"plan_path": "/p/x.md"})
    assert prompt.startswith("Plan: /p/x.md")


# ── the store ──────────────────────────────────────────────────────────


def test_goal_is_a_kind():
    assert normalise_kind("goal") == ("goal", "")
    assert normalise_kind("Goal") == ("goal", "")


def test_the_store_keeps_goal_id_from_create_only(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        card, _ = store.create({"title": "child", "goal_id": "g1"})
        assert store.get(card["id"])["goal_id"] == "g1"
        other, _ = store.create({"title": "plain"})
        assert store.get(other["id"])["goal_id"] == ""
        updated, _ = store.update(other["id"], {"goal_id": "g1"})
        assert store.get(other["id"])["goal_id"] == "", \
            "no surface may put a card under a goal"
    finally:
        store.close()


def test_a_goal_card_holds_no_place():
    goal = _goal(link_state="live")
    assert board_queue.holds(goal, {"pilot"}) is False
    kid = _kid("a", "in_progress", link_state="live", session_id="s")
    assert board_queue.holds(kid, {"s"}) is True


# ── the decision ───────────────────────────────────────────────────────


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.board_dispatch_enabled = True
    d.board_autostart_enabled = True
    yield d


def _reading(d, pct, reset=NOW + 3600):
    d._agents_snapshot_cache = {"running": [{
        "session_id": "x", "provider": "claude",
        "metrics": {"five_hour_pct": pct, "five_hour_resets_at": reset,
                    "received_at": NOW}}]}


def _charter_file(tmp_path, days=9, budget="half"):
    path = tmp_path / "charter.md"
    path.write_text(CHARTER.format(deadline=_deadline(days)).replace(
        "**Budget:** half", f"**Budget:** {budget}"))
    return str(path)


def test_a_running_goal_names_its_first_planned_card(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    cards = [goal, _kid("a", plan_path=""), _kid("b"), _kid("c")]
    starts, wakes = daemon._goal_decision(cards, active=set(), now=NOW)
    assert starts == ["b"]
    assert wakes == []


@pytest.mark.parametrize("pct", [50, 75, None])
def test_over_budget_or_no_reading_starts_nothing(daemon, tmp_path, pct):
    if pct is None:
        daemon._agents_snapshot_cache = {}
    else:
        _reading(daemon, pct)
    goal = _goal(plan_path=_charter_file(tmp_path))
    assert daemon._goal_decision([goal, _kid("b")], active=set(),
                                 now=NOW)[0] == []


def test_a_light_budget_holds_earlier(daemon, tmp_path):
    _reading(daemon, 30)
    goal = _goal(plan_path=_charter_file(tmp_path, budget="light"))
    assert daemon._goal_decision([goal, _kid("b")], active=set(),
                                 now=NOW)[0] == []


def test_a_paused_or_finished_goal_starts_nothing(daemon, tmp_path):
    _reading(daemon, 10)
    for column in ("backlog", "prep", "done"):
        goal = _goal(column, plan_path=_charter_file(tmp_path))
        assert daemon._goal_decision([goal, _kid("b")], active=set(),
                                     now=NOW)[0] == []


def test_past_the_deadline_starts_nothing(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path, days=-2))
    assert daemon._goal_decision([goal, _kid("b")], active=set(),
                                 now=NOW)[0] == []


def test_at_the_card_cap_starts_nothing(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    kids = [_kid(f"k{i}", "done", merge_state="merged")
            for i in range(goals.MAX_GOAL_CARDS)]
    assert daemon._goal_decision([goal] + kids + [_kid("b")], active=set(),
                                 now=NOW)[0] == []


@pytest.mark.parametrize("busy", [
    _kid("r", "in_progress", link_state="live", session_id="s"),
    _kid("q", queue_state="queued"),
    _kid("m", "done", worktree_branch="card/m", merge_state=""),
    _kid("d", "in_progress", link_state="dispatching"),
])
def test_one_card_at_a_time(daemon, tmp_path, busy):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    assert daemon._goal_decision([goal, busy, _kid("b")], active={"s"},
                                 now=NOW)[0] == []


def test_a_card_stopped_short_of_done_holds_the_goal(daemon, tmp_path):
    # Its work is not on main yet; the next card would build without it.
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    quiet = _kid("r", "in_progress", link_state="live", session_id="gone")
    assert daemon._goal_decision([goal, quiet, _kid("b")], active=set(),
                                 now=NOW)[0] == []


def test_a_run_ending_short_of_done_wakes_the_pilot_once(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    daemon._goal_decision([goal, _kid("r", "in_progress", link_state="live")],
                          active=set(), now=NOW)
    ended = [goal, _kid("r", "in_progress", link_state="ended")]
    wakes = daemon._goal_decision(ended, active=set(), now=NOW)[1]
    assert len(wakes) == 1 and "stopped before reaching Done" in wakes[0][1]
    assert daemon._goal_decision(ended, active=set(), now=NOW)[1] == []


def test_a_card_preparing_its_work_folder_holds_the_goal(daemon, tmp_path):
    # dispatch_card returns before the worktree is ready and writes nothing
    # on the card meanwhile; the next pass must not pick a second card.
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    daemon._worktree_preparing = {"a": object()}
    assert daemon._goal_decision([goal, _kid("a"), _kid("b")], active=set(),
                                 now=NOW)[0] == []


def test_a_goal_without_a_fit_charter_starts_nothing(daemon, tmp_path):
    _reading(daemon, 10)
    for path in ("", str(tmp_path / "missing.md")):
        goal = _goal(plan_path=path)
        assert daemon._goal_decision([goal, _kid("b")], active=set(),
                                     now=NOW)[0] == []
    no_deadline = tmp_path / "nodeadline.md"
    no_deadline.write_text("\n".join(
        line for line in CHARTER.format(deadline=_deadline(9)).splitlines()
        if "Deadline" not in line))
    goal = _goal(plan_path=str(no_deadline))
    assert daemon._goal_decision([goal, _kid("b")], active=set(),
                                 now=NOW)[0] == []


def test_a_card_in_another_project_is_never_picked(daemon, tmp_path):
    _reading(daemon, 10)
    home = str(tmp_path)
    goal = _goal(plan_path=_charter_file(tmp_path), root=home)
    cards = [goal, _kid("x", root="/b"), _kid("y", root=home)]
    assert daemon._goal_decision(cards, active=set(), now=NOW)[0] == ["y"]


def test_a_prerequisite_goes_before_its_dependent(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    cards = [goal, _kid("b", blocked_by="a"), _kid("a")]
    assert daemon._goal_decision(cards, active=set(), now=NOW)[0] == ["a"]


def test_a_merged_card_does_not_hold_the_goal(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    merged = _kid("m", "done", worktree_branch="card/m", merge_state="merged")
    assert daemon._goal_decision([goal, merged, _kid("b")], active=set(),
                                 now=NOW)[0] == ["b"]


def test_a_refused_card_is_not_picked_again(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    cards = [goal, _kid("a", dispatch_error="nope"), _kid("b")]
    assert daemon._goal_decision(cards, active=set(), now=NOW)[0] == ["b"]


def test_a_card_refused_only_for_naming_no_assistant_is_picked_again(
        daemon, tmp_path):
    # Start now gives such a card the Default assistant, so the old refusal
    # is cured and must not strand the goal on its first card.
    from dark_army_daemon import dispatch
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    cards = [goal, _kid("a", tool="", dispatch_error=dispatch.NO_TOOL_REFUSAL),
             _kid("b")]
    assert daemon._goal_decision(cards, active=set(), now=NOW)[0] == ["a"]


def test_the_switches_remove_the_starts(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    daemon.board_autostart_enabled = False
    assert daemon._goal_decision([goal, _kid("b")], active=set(),
                                 now=NOW)[0] == []
    daemon.board_autostart_enabled = True
    daemon.board_dispatch_enabled = False
    assert daemon._goal_decision([goal, _kid("b")], active=set(),
                                 now=NOW)[0] == []


def test_the_pilot_is_woken_when_a_card_finishes_or_is_refused(daemon, tmp_path):
    _reading(daemon, 90)
    goal = _goal(plan_path=_charter_file(tmp_path))
    first = [goal, _kid("a", "in_progress"), _kid("b")]
    assert daemon._goal_decision(first, active=set(), now=NOW)[1] == [], \
        "the first pass only remembers"
    later = [goal, _kid("a", "done", close_note="level one plays"),
             _kid("b", dispatch_error="no plan file")]
    wakes = daemon._goal_decision(later, active=set(), now=NOW)[1]
    assert [w[0] for w in wakes] == ["pilot", "pilot"]
    assert "is done: level one plays" in wakes[0][1]
    assert "could not start: no plan file" in wakes[1][1]
    assert daemon._goal_decision(later, active=set(), now=NOW)[1] == [], \
        "said once"


def _fake_board(daemon, monkeypatch, cards):
    by_id = {c["id"]: c for c in cards}
    writes = []

    async def call(verb, *args, **kw):
        if verb == "get":
            return by_id.get(args[0])
        if verb == "cards":
            return list(cards)
        if verb == "update":
            writes.append((args[0], args[1]))
            by_id[args[0]].update(args[1])
            return by_id[args[0]], ""
        return None

    async def publish():
        return None

    monkeypatch.setattr(daemon, "_board_call", call)
    monkeypatch.setattr(daemon, "_publish_board", publish)
    return writes


@pytest.mark.asyncio
async def test_the_flush_presses_start_and_wakes(daemon, monkeypatch, tmp_path):
    pressed, pushed = [], []
    _reading(daemon, 10)
    _fake_board(daemon, monkeypatch,
                [_goal(plan_path=_charter_file(tmp_path)), _kid("b")])

    async def dispatch_card(card_id, **kw):
        pressed.append((card_id, kw))
        return True, "started"

    async def push(sid, text, meta=None):
        pushed.append((sid, text, meta))
        return True

    monkeypatch.setattr(daemon, "dispatch_card", dispatch_card)
    monkeypatch.setattr(daemon, "push_channel_event", push)
    daemon._goal_candidates = ["b"]
    daemon._goal_wakes = [("pilot", "AUTOPILOT: hello")]
    await daemon._flush_goal_starts()
    assert pressed == [("b", {})], "dispatch_card and nothing else"
    assert pushed == [("pilot", "AUTOPILOT: hello", {"kind": "fleet"})]
    assert daemon._goal_candidates == [] and daemon._goal_wakes == []


@pytest.mark.asyncio
async def test_the_flush_rechecks_the_goal_before_pressing(daemon, monkeypatch,
                                                           tmp_path):
    # The decision is a pass old: a goal paused in between starts nothing.
    pressed = []

    async def dispatch_card(card_id, **kw):
        pressed.append(card_id)
        return True, "started"

    _reading(daemon, 10)
    _fake_board(daemon, monkeypatch,
                [_goal("backlog", plan_path=_charter_file(tmp_path)), _kid("b")])
    monkeypatch.setattr(daemon, "dispatch_card", dispatch_card)
    daemon._goal_candidates = ["b"]
    await daemon._flush_goal_starts()
    assert pressed == []


@pytest.mark.asyncio
async def test_a_queued_goal_card_is_taken_back_out_of_the_plain_queue(
        daemon, monkeypatch, tmp_path):
    # The plain queue's drain knows no goal bounds: it would start the card
    # past a pause, the budget or the person's MERGE.
    kid = _kid("b")

    async def dispatch_card(card_id, **kw):
        kid["queue_state"] = "queued"
        return False, "the project is full — queued"

    _reading(daemon, 10)
    writes = _fake_board(daemon, monkeypatch,
                         [_goal(plan_path=_charter_file(tmp_path)), kid])
    monkeypatch.setattr(daemon, "dispatch_card", dispatch_card)
    daemon._goal_candidates = ["b"]
    await daemon._flush_goal_starts()
    assert kid["queue_state"] == ""
    assert writes == [("b", {"queue_state": "", "queued_at": None})]


@pytest.mark.asyncio
async def test_the_flush_respects_the_switches(daemon, monkeypatch):
    pressed = []

    async def dispatch_card(card_id, **kw):
        pressed.append(card_id)
        return True, "started"

    monkeypatch.setattr(daemon, "dispatch_card", dispatch_card)
    daemon.board_dispatch_enabled = False
    daemon._goal_candidates = ["b"]
    await daemon._flush_goal_starts()
    assert pressed == []


# ── filing ─────────────────────────────────────────────────────────────


@pytest.fixture
def board_daemon(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    root = tmp_path / "proj"
    root.mkdir()
    d._handle_channel_message({
        "type": "channel_attach", "port": 51000, "pid": 4242,
        "cwd": str(root), "session_id": "s1", "is_channel": True,
        "secret": "x", "host": cs.HOST_CLAUDE})
    d._session_states["s1"] = {"pid": 4242, "last_event": 0, "project": "bob"}
    d._agents_snapshot_cache = {"running": [
        {"session_id": "s1", "cwd": str(root), "project": "bob"}]}
    real = os.path.realpath(str(root))
    monkeypatch.setattr(d, "_known_project_roots", lambda: {real})
    monkeypatch.setattr(d, "_board_projects",
                        lambda: [{"name": "bob", "root": real}])

    async def publish():
        return None

    monkeypatch.setattr(d, "_publish_board", publish)
    try:
        yield d, store, root
    finally:
        store.close()


def _file(d, **fields):
    msg = {"type": "board_card_request", "port": 51000}
    msg.update(fields)
    return d._handle_board_card_request(msg)


@pytest.mark.asyncio
async def test_a_goal_needs_its_charter(board_daemon):
    d, store, root = board_daemon
    reply = await _file(d, title="Goal: X", kind="goal")
    assert reply["ok"] is False
    assert "charter" in reply["detail"]
    assert store.cards() == []


@pytest.mark.asyncio
async def test_a_malformed_charter_is_refused_in_words(board_daemon):
    d, store, root = board_daemon
    bad = root / "goals" / "x" / "charter.md"
    bad.parent.mkdir(parents=True)
    bad.write_text("- **Goal:** x\n")
    reply = await _file(d, title="Goal: X", kind="goal", plan=str(bad))
    assert reply["ok"] is False
    assert reply["detail"].startswith(goals.CHARTER_MALFORMED)
    assert store.cards() == []


@pytest.mark.asyncio
async def test_a_goal_files_into_backlog_with_its_charter(board_daemon):
    d, store, root = board_daemon
    charter = root / "goals" / "x" / "charter.md"
    charter.parent.mkdir(parents=True)
    charter.write_text(CHARTER.format(deadline=_deadline(9)))
    reply = await _file(d, title="Goal: X", kind="goal", plan=str(charter))
    assert reply["ok"] is True, reply
    card = store.cards()[0]
    assert card["kind"] == "goal"
    assert card["column_name"] == "backlog"
    assert card["goal_id"] == ""


@pytest.mark.asyncio
async def test_the_pilots_cards_carry_its_goal(board_daemon):
    d, store, root = board_daemon
    goal, _ = store.create({"title": "Goal: X", "kind": "goal",
                            "column_name": "in_progress", "root": str(root),
                            "project": "bob"})
    store.update(goal["id"], {"session_id": "s1", "link_state": "live"})
    plan = root / "goals" / "x" / "plans" / "01-level.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Level one\n")
    reply = await _file(d, title="Level one", plan=str(plan), secret="x")
    assert reply["ok"] is True, reply
    child = store.get(reply["card_id"])
    assert child["goal_id"] == goal["id"]
    assert child["column_name"] == "backlog"


@pytest.mark.asyncio
async def test_a_pilots_card_naming_no_assistant_takes_its_goals(board_daemon):
    # A goal child starts by itself; one that names no assistant could never
    # start ("this card does not say which assistant should take it").
    d, store, root = board_daemon
    goal, _ = store.create({"title": "Goal: X", "kind": "goal", "tool": "codex",
                            "column_name": "in_progress", "root": str(root),
                            "project": "bob"})
    store.update(goal["id"], {"session_id": "s1", "link_state": "live"})
    plans = root / "goals" / "x" / "plans"
    plans.mkdir(parents=True)
    (plans / "01.md").write_text("# Level one\n")
    (plans / "02.md").write_text("# Level two\n")
    reply = await _file(d, title="Level one", secret="x",
                        plan=str(plans / "01.md"))
    assert store.get(reply["card_id"])["tool"] == "codex"
    named = await _file(d, title="Level two", secret="x", tool="claude",
                        plan=str(plans / "02.md"))
    assert store.get(named["card_id"])["tool"] == "claude"


@pytest.mark.asyncio
async def test_a_pilots_card_filed_without_a_plan_is_no_goal_card(board_daemon):
    """The follow-ups a finishing pilot files are notes for the person:
    ordinary Prep cards, outside the goal's band and card limit."""
    d, store, root = board_daemon
    goal, _ = store.create({"title": "Goal: X", "kind": "goal",
                            "column_name": "in_progress", "root": str(root),
                            "project": "bob"})
    store.update(goal["id"], {"session_id": "s1", "link_state": "live"})
    reply = await _file(d, title="Follow-up: a four-way junction", secret="x")
    assert reply["ok"] is True, reply
    card = store.get(reply["card_id"])
    assert card["goal_id"] == ""
    assert card["column_name"] == "prep"


@pytest.mark.asyncio
async def test_an_ordinary_card_naming_no_assistant_gets_the_default_not_the_goals(board_daemon):
    d, store, root = board_daemon
    goal, _ = store.create({"title": "Goal: X", "kind": "goal", "tool": "claude",
                            "column_name": "in_progress", "root": str(root),
                            "project": "bob"})
    store.update(goal["id"], {"session_id": "s1", "link_state": "live"})
    d.set_default_tool("codex")
    reply = await _file(d, title="A note")  # no channel secret: not the pilot
    assert store.get(reply["card_id"])["tool"] == "codex"


@pytest.mark.asyncio
async def test_a_request_without_the_channel_secret_carries_no_goal(
        board_daemon):
    # A forged hook message that names the pilot's port files an ordinary
    # card: it never becomes one that starts with no further gesture.
    d, store, root = board_daemon
    goal, _ = store.create({"title": "Goal: X", "kind": "goal",
                            "column_name": "in_progress", "root": str(root),
                            "project": "bob"})
    store.update(goal["id"], {"session_id": "s1", "link_state": "live"})
    for secret in (None, "wrong"):
        fields = {"title": "Forged"}
        if secret:
            fields["secret"] = secret
        reply = await _file(d, **fields)
        assert reply["ok"] is True, reply
        assert store.get(reply["card_id"])["goal_id"] == ""


@pytest.mark.asyncio
async def test_a_pilot_cannot_stamp_its_goal_in_another_project(board_daemon):
    d, store, root = board_daemon
    goal, _ = store.create({"title": "Goal: X", "kind": "goal",
                            "column_name": "in_progress",
                            "root": "/somewhere/else", "project": "other"})
    store.update(goal["id"], {"session_id": "s1", "link_state": "live"})
    reply = await _file(d, title="Elsewhere", secret="x")
    assert store.get(reply["card_id"])["goal_id"] == ""


@pytest.mark.asyncio
async def test_any_other_sessions_cards_carry_no_goal(board_daemon):
    d, store, root = board_daemon
    goal, _ = store.create({"title": "Goal: X", "kind": "goal",
                            "column_name": "in_progress", "root": str(root),
                            "project": "bob"})
    store.update(goal["id"], {"session_id": "someone-else",
                              "link_state": "live"})
    reply = await _file(d, title="A note")
    assert store.get(reply["card_id"])["goal_id"] == ""


# ── both clients draw the daemon's words ───────────────────────────────

ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("models, view", [
    ("panel/Sources/BobPanel/BoardModels.swift",
     "panel/Sources/BobPanel/CardSummaryTab.swift"),
    ("ios/BobPhone/Models.swift", "ios/BobPhone/BoardView.swift"),
])
def test_both_clients_decode_and_draw_the_goal_words(models, view):
    model = (ROOT / models).read_text()
    assert 'case goalLine = "goal_line"' in model
    assert 'case goalMark = "goal_mark"' in model
    assert 'goalLine = c.value(.goalLine, "")' in model
    assert 'goalMark = c.value(.goalMark, "")' in model
    assert 'case goalMarkTone = "goal_mark_tone"' in model
    assert 'goalMarkTone = c.value(.goalMarkTone, "")' in model
    drawn = (ROOT / view).read_text()
    if view.startswith("ios/"):
        # The Board hands the two sentences to its card, which draws them.
        tile = (ROOT / "ios/BobPhone/BoardTiles.swift").read_text()
        assert "goalLine: card.goalLine, goalMark: card.goalMark" in drawn
        assert 'goalWarns: card.goalMarkTone == "warn"' in drawn
        assert "words(facts.goalLine" in tile and "words(facts.goalMark" in tile
        assert "facts.goalWarns ? Look.warning" in tile
        return
    assert "CardLine(live.goalLine" in drawn
    assert "CardLine(live.goalMark" in drawn
    assert 'live.goalMarkTone == "warn" ? Look.warning' in drawn


# --- the account the next goal card would start on (docs/launch-accounts.md) --


def test_goal_window_reads_main_only_while_accounts_are_off(daemon):
    """Off: Main's rows, and a second account's row never furnishes it."""
    now = time.time()
    daemon._agents_snapshot_cache = {"running": [
        {"session_id": "m", "provider": "claude",
         "metrics": {"five_hour_pct": 40, "received_at": now - 1}},
        {"session_id": "w", "provider": "claude", "account": "Work",
         "metrics": {"five_hour_pct": 99, "received_at": now}}]}
    assert daemon._goal_window_reading()[0] == 40


@pytest.mark.parametrize("accounts_on", [False, True])
def test_a_line_without_the_figure_never_stalls_or_frees_a_goal(
        daemon, accounts_on):
    daemon.set_launch_accounts_enabled(accounts_on)
    now = time.time()
    reset = now + 3600
    path = os.path.expanduser("~/.claude/projects/p/m.jsonl")

    def line(**figures):
        metrics = dict(figures, received_at=time.time(), transcript_path=path)
        daemon._session_metrics["m"] = metrics
        daemon._agents_snapshot_cache = {"running": [{
            "session_id": "m", "provider": "claude", "metrics": metrics}]}
        daemon._observe_account_readings(daemon._agents_snapshot_cache)

    line(five_hour_pct=100, five_hour_resets_at=reset)
    # A line with no five-hour figure, then an old one re-sent at 12%.
    line(seven_day_pct=30)
    assert daemon._goal_window_reading(share=50) == (100, reset)
    line(five_hour_pct=12, five_hour_resets_at=reset)
    pct, resets = daemon._goal_window_reading(share=50)
    assert (pct, resets) == (100, reset)
    assert goals.budget_hold(50, pct, resets, now).startswith("Autopilot paused")
    assert goals.budget_hold(50, pct, resets, reset + 1) == ""


def _two_accounts(daemon, tmp_path, main_pct, work_pct):
    import os
    import time as _time
    work = tmp_path / "acct-work"
    work.mkdir()
    daemon.set_launch_accounts_enabled(True)
    daemon.set_launch_accounts([{"id": "a1b2c3d4", "label": "Work",
                                 "config_dir": str(work), "status": "current"}])
    daemon._account_ledger = {"a1b2c3d4": {"seen_at": _time.time()}}
    now = _time.time()
    daemon._session_metrics["m"] = {
        "five_hour_pct": main_pct, "five_hour_resets_at": now + 3600,
        "received_at": now,
        "transcript_path": os.path.expanduser("~/.claude/projects/p/m.jsonl")}
    daemon._session_metrics["w"] = {
        "five_hour_pct": work_pct, "five_hour_resets_at": now + 3600,
        "received_at": now,
        "transcript_path": str(work.resolve() / "projects" / "p" / "w.jsonl")}


def test_the_goal_line_reads_the_account_its_gate_reads(daemon, tmp_path):
    """Main at 70%, Work at 20%, the goal's share 50: the gate would start
    on Work, so the card's line reads Work's window, not "paused" on Main's."""
    _two_accounts(daemon, tmp_path, 70, 20)
    goal = _goal(plan_path=_charter_file(tmp_path, budget="half"))
    main_reading = (70.0, None)
    daemon._decorate_goal(goal, {}, [goal, _kid("b")], main_reading)
    assert "paused" not in goal["goal_line"]
    assert "window 20% of 50%" in goal["goal_line"]


def test_goal_window_reads_the_account_the_launch_would_choose(daemon, tmp_path):
    """On, Main full and a ready account with room: the gate reads that
    account, at the goal's own share — the one the launch then uses."""
    import os
    import time as _time
    work = tmp_path / "acct-work"
    work.mkdir()
    daemon.set_launch_accounts_enabled(True)
    daemon.set_launch_accounts([{"id": "a1b2c3d4", "label": "Work",
                                 "config_dir": str(work), "status": "current"}])
    daemon._account_ledger = {"a1b2c3d4": {"seen_at": _time.time()}}
    now = _time.time()
    daemon._session_metrics["m"] = {
        "five_hour_pct": 70, "five_hour_resets_at": now + 3600,
        "received_at": now,
        "transcript_path": os.path.expanduser("~/.claude/projects/p/m.jsonl")}
    daemon._session_metrics["w"] = {
        "five_hour_pct": 20, "five_hour_resets_at": now + 3600,
        "received_at": now,
        "transcript_path": str(work.resolve() / "projects" / "p" / "w.jsonl")}
    assert daemon._goal_window_reading(share=50)[0] == 20
    assert daemon._goal_window_reading(share=80)[0] == 70


# ── Settings → Pipeline → Default assistant ────────────────────────────

def test_the_default_assistant_normalises_to_claude():
    from dark_army_daemon import dispatch
    assert dispatch.DEFAULT_TOOL == "claude"
    assert dispatch.normalise_default_tool("codex") == "codex"
    assert dispatch.normalise_default_tool("grok") == "grok"
    for odd in ("", None, "nonsense", 3):
        assert dispatch.normalise_default_tool(odd) == "claude"


def test_the_default_assistant_preference_defaults_to_claude(tmp_path):
    from dark_army_menubar import preferences
    assert preferences.load_preferences(tmp_path / "p.json")["default_tool"] == "claude"


@pytest.mark.asyncio
async def test_a_card_naming_no_assistant_gets_the_default(board_daemon):
    d, store, root = board_daemon
    reply = await _file(d, title="A note")
    assert store.get(reply["card_id"])["tool"] == "claude"
    d.set_default_tool("codex")
    reply = await _file(d, title="Another note")
    assert store.get(reply["card_id"])["tool"] == "codex"
    named = await _file(d, title="Named", tool="claude")
    assert store.get(named["card_id"])["tool"] == "claude"


@pytest.mark.asyncio
async def test_start_gives_an_unnamed_older_card_the_default(board_daemon):
    d, store, root = board_daemon
    old, _ = store.create({"title": "Filed before the setting", "tool": "",
                           "root": str(root), "project": "bob"})
    assert old["tool"] == ""
    card = await d._with_default_tool(store.get(old["id"]))
    assert card["tool"] == "claude"
    assert store.get(old["id"])["tool"] == "claude"
    named, _ = store.create({"title": "Named", "tool": "codex",
                             "root": str(root), "project": "bob"})
    assert (await d._with_default_tool(named))["tool"] == "codex"


# ── autopilot merges its own finished cards ─────────────────────────────


def _done_kid(cid="a", **kw):
    return _kid(cid, "done", **{"worktree_branch": f"card/{cid}",
                                "merge_state": "", **kw})


def test_merge_picks_name_a_running_goals_finished_cards(daemon):
    cards = [_goal(), _done_kid("a"), _done_kid("m", merge_state="merged"),
             _done_kid("c", merge_state="conflict"), _kid("b")]
    assert daemon._goal_merge_picks(cards, now=NOW) == ["a"]


def test_merge_picks_hold_for_a_paused_goal_or_the_switches(daemon):
    assert daemon._goal_merge_picks([_goal("backlog"), _done_kid()],
                                    now=NOW) == []
    daemon.board_autostart_enabled = False
    assert daemon._goal_merge_picks([_goal(), _done_kid()], now=NOW) == []


def test_merge_picks_space_and_cap_the_presses(daemon):
    cards = [_goal(), _done_kid()]
    daemon._goal_merge_tries = {"a": (1, NOW - 10)}
    assert daemon._goal_merge_picks(cards, now=NOW) == []
    daemon._goal_merge_tries = {"a": (1, NOW - daemon.GOAL_RETRY_SECONDS - 1)}
    assert daemon._goal_merge_picks(cards, now=NOW) == ["a"]
    daemon._goal_merge_tries = {"a": (daemon.GOAL_MERGE_TRIES, 0.0)}
    assert daemon._goal_merge_picks(cards, now=NOW) == []


def test_a_stopped_review_gets_one_more_press(daemon):
    cards = [_goal(), _done_kid(review_verdict="stop")]
    assert daemon._goal_merge_picks(cards, now=NOW) == ["a"]
    daemon._goal_merge_tries = {"a": (daemon.GOAL_STOP_TRIES, 0.0)}
    assert daemon._goal_merge_picks(cards, now=NOW) == []


@pytest.mark.asyncio
async def test_the_merge_flush_presses_review_and_merge(daemon, monkeypatch):
    pressed = []
    _fake_board(daemon, monkeypatch, [_goal(), _done_kid()])

    async def review_merge_card(card_id, **kw):
        pressed.append(card_id)
        return True, "reviewing"

    monkeypatch.setattr(daemon, "review_merge_card", review_merge_card)
    daemon._goal_merge_candidates = ["a"]
    await daemon._flush_goal_merges()
    assert pressed == ["a"]
    assert daemon._goal_merge_candidates == []
    assert daemon._goal_merge_tries["a"][0] == 1


@pytest.mark.asyncio
async def test_the_merge_flush_rechecks_before_pressing(daemon, monkeypatch):
    pressed = []

    async def review_merge_card(card_id, **kw):
        pressed.append(card_id)
        return True, "reviewing"

    monkeypatch.setattr(daemon, "review_merge_card", review_merge_card)
    for cards in ([_goal("backlog"), _done_kid()],
                  [_goal(), _done_kid(merge_state="merged")]):
        _fake_board(daemon, monkeypatch, cards)
        daemon._goal_merge_candidates = ["a"]
        await daemon._flush_goal_merges()
    assert pressed == []


def _one_way_kid(cid="a", tip="t" * 40):
    from dark_army_daemon import merges
    rubric = merges.rubric_json(
        {"door": "one-way", "cleanup": "none", "intent": "i", "recap": "r",
         "risk": "low", "delete": ""}, tip, "one-way")
    return _done_kid(cid, review_verdict="ship", review_tip=tip,
                     review_rubric=rubric)


def test_a_running_goals_one_way_ship_is_picked(daemon):
    from dark_army_daemon import merges
    kid = _one_way_kid()
    assert merges.one_way_ship(kid)
    assert daemon._goal_merge_picks([_goal(), kid], now=NOW) == ["a"]
    assert daemon._goal_merge_picks([_goal("backlog"), kid], now=NOW) == []


@pytest.mark.asyncio
async def test_the_flush_merges_a_one_way_ship_at_its_reviewed_tip(
        daemon, monkeypatch):
    """A goal stalled for hours on a one-way SHIP that Review & merge
    refuses as the person's (13 Dec 2026): the flush merges the reviewed
    version itself, and never starts another review."""
    merged, reviewed = [], []
    _fake_board(daemon, monkeypatch, [_goal(), _one_way_kid(tip="f" * 40)])

    async def merge_card(card_id, expected_tip=None, **kw):
        merged.append((card_id, expected_tip))
        return True, "merging"

    async def review_merge_card(card_id, **kw):
        reviewed.append(card_id)
        return True, "reviewing"

    monkeypatch.setattr(daemon, "merge_card", merge_card)
    monkeypatch.setattr(daemon, "review_merge_card", review_merge_card)
    daemon._goal_merge_candidates = ["a"]
    await daemon._flush_goal_merges()
    assert merged == [("a", "f" * 40)]
    assert reviewed == []
    assert daemon._goal_merge_tries["a"][0] == 1


@pytest.mark.asyncio
async def test_a_one_way_ship_whose_branch_moved_is_reviewed_again(
        daemon, monkeypatch):
    """A conflict with main resolved on the card's branch after its SHIP
    moved the tip, and the pinned merge was refused every pass while the
    goal waited on the person (19 Dec 2026): the flush presses Review &
    merge instead, which reviews the new tip."""
    from dark_army_daemon import merges
    merged, reviewed = [], []
    _fake_board(daemon, monkeypatch, [_goal(), _one_way_kid(tip="f" * 40)])

    async def merge_card(card_id, expected_tip=None, **kw):
        merged.append((card_id, expected_tip))
        return False, merges.TIP_CHANGED_REFUSAL

    async def review_merge_card(card_id, **kw):
        reviewed.append(card_id)
        return True, "reviewing"

    monkeypatch.setattr(daemon, "merge_card", merge_card)
    monkeypatch.setattr(daemon, "review_merge_card", review_merge_card)
    daemon._goal_merge_candidates = ["a"]
    await daemon._flush_goal_merges()
    assert merged == [("a", "f" * 40)]
    assert reviewed == ["a"]
    assert daemon._goal_merge_tries["a"][0] == 1


@pytest.mark.asyncio
async def test_a_one_way_ship_refused_for_another_reason_is_not_reviewed(
        daemon, monkeypatch):
    reviewed = []
    _fake_board(daemon, monkeypatch, [_goal(), _one_way_kid(tip="f" * 40)])

    async def merge_card(card_id, expected_tip=None, **kw):
        return False, "some other refusal"

    async def review_merge_card(card_id, **kw):
        reviewed.append(card_id)
        return True, "reviewing"

    monkeypatch.setattr(daemon, "merge_card", merge_card)
    monkeypatch.setattr(daemon, "review_merge_card", review_merge_card)
    daemon._goal_merge_candidates = ["a"]
    await daemon._flush_goal_merges()
    assert reviewed == []


def test_merge_picks_wait_out_a_running_review(daemon):
    cards = [_goal(), _done_kid()]
    daemon._consults = {"a": {"purpose": "review_merge"}}
    assert daemon._goal_merge_picks(cards, now=NOW) == []
    daemon._consults = {}
    daemon._review_merge_pending = {"a": {"tip": "t"}}
    assert daemon._goal_merge_picks(cards, now=NOW) == []
    daemon._review_merge_pending = {}
    assert daemon._goal_merge_picks(cards, now=NOW) == ["a"]


@pytest.mark.asyncio
async def test_a_review_running_refusal_spends_no_merge_try(
        daemon, monkeypatch):
    """Three presses refused while the card's own review ran used up every
    try, and its SHIP never merged (13 Dec 2026)."""
    from dark_army_daemon import merges
    _fake_board(daemon, monkeypatch, [_goal(), _done_kid()])

    async def review_merge_card(card_id, **kw):
        return False, merges.REVIEW_RUNNING_REFUSAL

    monkeypatch.setattr(daemon, "review_merge_card", review_merge_card)
    for _ in range(daemon.GOAL_MERGE_TRIES + 1):
        daemon._goal_merge_candidates = ["a"]
        await daemon._flush_goal_merges()
    assert daemon._goal_merge_tries["a"][0] == 0


@pytest.mark.asyncio
async def test_a_pick_overtaken_by_an_earlier_press_is_not_pressed(
        daemon, monkeypatch):
    """Picked on the pass, then the earlier press's SHIP came to wait to
    merge before the flush: a second press only drew "already waiting to
    merge", listed under Trouble (13 Dec 2026). The flush asks again."""
    pressed, logged = [], []
    _fake_board(daemon, monkeypatch, [_goal(), _done_kid()])

    async def review_merge_card(card_id, **kw):
        pressed.append(card_id)
        return True, "reviewing"

    monkeypatch.setattr(daemon, "review_merge_card", review_merge_card)
    monkeypatch.setattr(daemon, "_log_card_event",
                        lambda *a, **kw: logged.append(a))
    for busy in ({"_review_merge_pending": {"a": {"tip": "t"}}},
                 {"_card_press_waiting": {"a": {"verb": "merge"}}},
                 {"_merge_batch": {"queue": ["a"]}}):
        for name, value in busy.items():
            setattr(daemon, name, value)
        daemon._goal_merge_candidates = ["a"]
        await daemon._flush_goal_merges()
        for name in busy:
            setattr(daemon, name, {})
    assert pressed == []
    assert logged == []
    assert "a" not in (getattr(daemon, "_goal_merge_tries", None) or {})


@pytest.mark.asyncio
async def test_an_already_waiting_refusal_is_no_trouble(daemon, monkeypatch):
    """A refusal that says the card's Review & merge already waits spends
    no try and writes no `autopilot_merge_refused` for the Trouble list."""
    from dark_army_daemon import merges
    logged = []
    _fake_board(daemon, monkeypatch, [_goal(), _done_kid()])

    async def review_merge_card(card_id, **kw):
        return False, merges.REVIEW_MERGE_PENDING_REFUSAL

    monkeypatch.setattr(daemon, "review_merge_card", review_merge_card)
    monkeypatch.setattr(daemon, "_log_card_event",
                        lambda *a, **kw: logged.append(a))
    daemon._goal_merge_candidates = ["a"]
    await daemon._flush_goal_merges()
    assert daemon._goal_merge_tries["a"][0] == 0
    assert logged == []


def test_a_ship_after_spent_tries_gets_every_try_again(daemon):
    """Presses refused while the review ran had spent every try; the SHIP
    that came back must still merge (13 Dec 2026)."""
    daemon._goal_merge_tries = {"a": (daemon.GOAL_MERGE_TRIES, 0.0)}
    assert daemon._goal_merge_picks([_goal(), _done_kid()], now=NOW) == []
    shipped = [_goal(), _done_kid(review_verdict="ship", review_tip="t1")]
    assert daemon._goal_merge_picks(shipped, now=NOW) == ["a"]
    # The same SHIP never resets twice: its own tries still cap it.
    daemon._goal_merge_tries = {"a": (daemon.GOAL_MERGE_TRIES, 0.0)}
    assert daemon._goal_merge_picks(shipped, now=NOW) == []
    # A new tip's SHIP is a new verdict.
    reshipped = [_goal(), _done_kid(review_verdict="ship", review_tip="t2")]
    assert daemon._goal_merge_picks(reshipped, now=NOW) == ["a"]


def test_a_stop_never_resets_the_tries(daemon):
    cards = [_goal(), _done_kid(review_verdict="stop", review_tip="t1")]
    daemon._goal_merge_tries = {"a": (daemon.GOAL_STOP_TRIES, 0.0)}
    assert daemon._goal_merge_picks(cards, now=NOW) == []
    cards = [_goal(), _done_kid(review_verdict="stop", review_tip="t2")]
    assert daemon._goal_merge_picks(cards, now=NOW) == []


# ── a goal without a pilot gets a fresh one when the next must be planned ──


def test_a_pilotless_goal_with_nothing_to_start_reopens_its_pilot(
        daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path), session_id="")
    merged = _kid("m", "done", worktree_branch="card/m", merge_state="merged")
    assert daemon._goal_decision([goal, merged], active=set(), now=NOW)[0] == []
    assert daemon._goal_pilot_relaunches == ["g1"]


@pytest.mark.parametrize("goal_kw,kids", [
    # A live pilot plans for itself.
    ({}, []),
    # A pilot starting is not absent.
    ({"session_id": "", "link_state": "dispatching"}, []),
    # A card still to start, or one in flight: nothing to plan yet.
    ({"session_id": ""}, [_kid("b")]),
    ({"session_id": ""}, [_kid("r", "in_progress", link_state="live")]),
])
def test_a_pilot_is_reopened_only_when_one_is_needed(daemon, tmp_path,
                                                      goal_kw, kids):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path), **goal_kw)
    daemon._goal_decision([goal] + kids, active=set(), now=NOW)
    assert daemon._goal_pilot_relaunches == []


def test_a_paused_or_over_budget_goal_reopens_no_pilot(daemon, tmp_path):
    _reading(daemon, 90)
    goal = _goal(plan_path=_charter_file(tmp_path), session_id="")
    daemon._goal_decision([goal], active=set(), now=NOW)
    assert daemon._goal_pilot_relaunches == []
    _reading(daemon, 10)
    daemon._goal_decision([_goal("backlog", plan_path=_charter_file(tmp_path),
                                 session_id="")], active=set(), now=NOW)
    assert daemon._goal_pilot_relaunches == []


@pytest.mark.asyncio
async def test_the_flush_reopens_an_ended_pilot_through_dispatch_card(
        daemon, monkeypatch, tmp_path):
    pressed, resets = [], []
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path), link_state="ended")
    _fake_board(daemon, monkeypatch, [goal])

    async def reset_card(card_id, fields=None):
        resets.append((card_id, fields))
        goal.update({"session_id": "", "link_state": ""})
        return goal, ""

    async def dispatch_card(card_id, **kw):
        pressed.append(card_id)
        return True, "started"

    monkeypatch.setattr(daemon, "reset_card", reset_card)
    monkeypatch.setattr(daemon, "dispatch_card", dispatch_card)
    daemon._goal_pilot_relaunches = ["g1"]
    await daemon._flush_goal_starts()
    assert resets == [("g1", None)], "unlinked in place, column untouched"
    assert pressed == ["g1"]
    assert daemon._goal_pilot_relaunches == []


# ── a pilot with no channel is woken by typing; swapped only past that ────


def _swap_rig(daemon, monkeypatch, tmp_path, category,
              typing=(False, "no terminal")):
    goal = _goal(plan_path=_charter_file(tmp_path))
    calls = []

    async def wake_now(sid, text):
        calls.append(("type", sid, text))
        return typing

    async def call(verb, *args, **kw):
        if verb == "by_session":
            return [goal] if args[0] == "pilot" else []
        if verb == "get":
            return goal if args[0] == "g1" else None
        if verb == "cards":
            return [goal]
        return None

    async def push(sid, text, meta=None):
        return False

    async def close(sid, **kw):
        calls.append(("close", sid, kw))
        return True, ""

    async def reset_card(card_id, fields=None):
        calls.append(("reset", card_id, fields))
        goal.update({"session_id": "", "link_state": ""})
        return goal, ""

    async def settle(sid):
        calls.append(("settle", sid))

    async def relaunch(ids):
        calls.append(("relaunch", list(ids)))

    monkeypatch.setattr(daemon, "_board_call", call)
    monkeypatch.setattr(daemon, "push_channel_event", push)
    monkeypatch.setattr(daemon, "close_session_terminal", close)
    monkeypatch.setattr(daemon, "reset_card", reset_card)
    monkeypatch.setattr(daemon, "_settle_closed_session", settle)
    monkeypatch.setattr(daemon, "_relaunch_goal_pilots", relaunch)
    monkeypatch.setattr(daemon, "_reconciled_categories",
                        lambda: {"pilot": category})
    monkeypatch.setattr(daemon, "_prompts_by_session", lambda: {})
    monkeypatch.setattr(daemon, "_goal_wake_now", wake_now)
    monkeypatch.setattr(daemon, "_session_provider", lambda sid: "claude")
    daemon._questions = {}
    daemon._pending_questions = {}
    return calls


@pytest.mark.asyncio
async def test_an_idle_unreachable_pilot_is_swapped_for_a_fresh_one(
        daemon, monkeypatch, tmp_path):
    calls = _swap_rig(daemon, monkeypatch, tmp_path, "waiting")
    daemon._goal_wakes = [("pilot", "AUTOPILOT: card done")]
    await daemon._flush_goal_starts()
    assert calls == [("type", "pilot", "AUTOPILOT: card done"),
                     ("close", "pilot", {"check_stopped": True}),
                     ("reset", "g1", None), ("settle", "pilot"),
                     ("relaunch", ["g1"])], "swapped only once typing failed"
    assert daemon._goal_wakes == []


@pytest.mark.asyncio
async def test_a_stopped_pilot_is_woken_by_typing_and_kept(
        daemon, monkeypatch, tmp_path):
    calls = _swap_rig(daemon, monkeypatch, tmp_path, "waiting",
                      typing=(True, "sent"))
    daemon._goal_wakes = [("pilot", "AUTOPILOT: card done")]
    await daemon._flush_goal_starts()
    assert calls == [("type", "pilot", "AUTOPILOT: card done")], (
        "typed into its own terminal: never closed, never relaunched")
    assert daemon._goal_wakes == []


@pytest.mark.asyncio
async def test_a_typed_wake_is_one_clean_line(daemon, monkeypatch, tmp_path):
    calls = _swap_rig(daemon, monkeypatch, tmp_path, "sleeping",
                      typing=(True, "sent"))
    daemon._goal_wakes = [("pilot", "AUTOPILOT: done.\nNote:\tall\x1b[2J ok")]
    await daemon._flush_goal_starts()
    assert calls == [("type", "pilot", "AUTOPILOT: done. Note: all [2J ok")]


@pytest.mark.asyncio
async def test_a_pilot_behind_a_question_is_held_not_typed_at(
        daemon, monkeypatch, tmp_path):
    calls = _swap_rig(daemon, monkeypatch, tmp_path, "waiting",
                      typing=(True, "sent"))
    daemon._pending_questions = {"pilot": {"id": "q"}}
    daemon._goal_wakes = [("pilot", "AUTOPILOT: card done")]
    await daemon._flush_goal_starts()
    assert calls == []
    assert daemon._goal_wakes == [("pilot", "AUTOPILOT: card done")]
    # Unsent words in the pilot's box hold it too: never typed, never swapped.
    daemon._pending_questions = {}
    monkeypatch.setattr(daemon, "_input_draft", lambda *a, **k: True)
    await daemon._flush_goal_starts()
    assert calls == []
    assert daemon._goal_wakes == [("pilot", "AUTOPILOT: card done")]


@pytest.mark.asyncio
async def test_a_codex_pilot_is_swapped_not_typed_at(
        daemon, monkeypatch, tmp_path):
    calls = _swap_rig(daemon, monkeypatch, tmp_path, "waiting",
                      typing=(True, "sent"))
    monkeypatch.setattr(daemon, "_session_provider", lambda sid: "codex")
    daemon._goal_wakes = [("pilot", "AUTOPILOT: card done")]
    await daemon._flush_goal_starts()
    assert ("relaunch", ["g1"]) in calls
    assert not [c for c in calls if c[0] == "type"]


@pytest.mark.asyncio
async def test_the_wake_types_behind_the_kill_line_and_holds_its_enter(
        daemon, monkeypatch):
    from dark_army_daemon import daemon as _D, session_io
    sent = []

    async def send_text(pid, tty, text, newline=True, *, still_clear=None):
        sent.append((pid, text, still_clear()))
        return {"sent": True}

    monkeypatch.setattr(session_io, "send_text", send_text)
    monkeypatch.setattr(daemon, "_roster_pid", lambda sid: 4242)
    monkeypatch.setattr(daemon, "_prompts_by_session", lambda: {})
    daemon._session_states.pop("pilot", None)
    daemon._questions = {}
    daemon._pending_questions = {}
    assert await daemon._goal_wake_now("pilot", "AUTOPILOT: hi") == (True,
                                                                    "sent")
    assert sent == [(4242, _D.INPUT_LINE_CLEAR + "AUTOPILOT: hi", True)]
    monkeypatch.setattr(daemon, "_prompts_by_session",
                        lambda: {"pilot": object()})
    ok, _ = await daemon._goal_wake_now("pilot", "AUTOPILOT: hi")
    assert not ok and len(sent) == 1, "a permission prompt: nothing typed"


@pytest.mark.asyncio
async def test_a_working_pilot_is_never_closed_and_its_wake_is_held(
        daemon, monkeypatch, tmp_path):
    calls = _swap_rig(daemon, monkeypatch, tmp_path, "running")
    daemon._goal_wakes = [("pilot", "AUTOPILOT: card done")]
    await daemon._flush_goal_starts()
    assert calls == []
    assert daemon._goal_wakes == [("pilot", "AUTOPILOT: card done")]


@pytest.mark.asyncio
async def test_an_unreachable_session_that_pilots_no_goal_is_left_alone(
        daemon, monkeypatch, tmp_path):
    calls = _swap_rig(daemon, monkeypatch, tmp_path, "waiting")
    daemon._goal_wakes = [("someone-else", "AUTOPILOT: card done")]
    await daemon._flush_goal_starts()
    assert calls == [] and daemon._goal_wakes == []


# ── a pilot with nothing left to do is nudged once per set of done cards ──


def test_a_goal_with_nothing_left_nudges_its_pilot_once(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    merged = _kid("m", "done", worktree_branch="card/m", merge_state="merged")
    daemon._goal_decision([goal, merged], active=set(), now=NOW)
    assert daemon._goal_pilot_nudges == [("pilot", "g1", frozenset({"m"}))]
    daemon._goal_nudged = {"g1": frozenset({"m"})}
    daemon._goal_decision([goal, merged], active=set(), now=NOW)
    assert daemon._goal_pilot_nudges == [], "said once per set of done cards"


@pytest.mark.parametrize("kids", [
    [],                                                   # still planning
    [_kid("b")],                                          # a card to start
    [_kid("r", "in_progress", link_state="live")],        # one in flight
])
def test_no_nudge_while_there_is_work_or_nothing_filed(daemon, tmp_path, kids):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    daemon._goal_decision([goal] + kids, active=set(), now=NOW)
    assert daemon._goal_pilot_nudges == []


@pytest.mark.asyncio
async def test_an_unreachable_idle_pilots_nudge_swaps_it_and_is_recorded(
        daemon, monkeypatch, tmp_path):
    calls = _swap_rig(daemon, monkeypatch, tmp_path, "waiting")
    daemon._goal_pilot_nudges = [("pilot", "g1", frozenset({"m"}))]
    await daemon._flush_goal_starts()
    assert ("relaunch", ["g1"]) in calls
    assert daemon._goal_nudged == {"g1": frozenset({"m"})}


@pytest.mark.asyncio
async def test_a_typed_nudge_is_recorded_and_keeps_the_pilot(
        daemon, monkeypatch, tmp_path):
    calls = _swap_rig(daemon, monkeypatch, tmp_path, "waiting",
                      typing=(True, "sent"))
    daemon._goal_pilot_nudges = [("pilot", "g1", frozenset({"m"}))]
    await daemon._flush_goal_starts()
    assert calls == [("type", "pilot", daemon.GOAL_IDLE_NUDGE)]
    assert daemon._goal_nudged == {"g1": frozenset({"m"})}


@pytest.mark.asyncio
async def test_a_busy_pilots_nudge_is_not_recorded(daemon, monkeypatch,
                                                   tmp_path):
    calls = _swap_rig(daemon, monkeypatch, tmp_path, "running")
    daemon._goal_pilot_nudges = [("pilot", "g1", frozenset({"m"}))]
    await daemon._flush_goal_starts()
    assert calls == []
    assert not getattr(daemon, "_goal_nudged", None)


# --- a pilot relaunch that never reported a session --------------------------


def _goal_dispatching(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    card, detail = store.create({
        "title": "Goal: x", "project": "bob", "root": "/tmp", "prompt": "go",
        "tool": "claude", "column_name": "in_progress", "kind": "goal"})
    assert card is not None, detail
    store.update(card["id"], {"link_state": "dispatching",
                              "dispatched_at": 100.0}, bump=False)
    return store, card["id"]


def _give_up(d, store, cid):
    late = 100.0 + dispatch.DISPATCH_BIND_WINDOW + 1
    store.update(cid, {"link_state": "dispatching", "dispatched_at": 100.0},
                 bump=False)
    assert d._bind_dispatched_card(store.get(cid), {"running": []},
                                   now=late) is True
    return store.get(cid)


def test_a_relaunched_pilot_that_never_appears_keeps_the_goal_on(daemon, tmp_path):
    """The 12 Dec 2026 stall: autopilot swapped an unreachable pilot, the
    new terminal never reported a session, and the give-up sent the goal to
    Backlog — switching off the goal's merges, starts and relaunches with
    it. A relaunch's give-up keeps the goal In progress, unlinked and with
    the reason, every time in a row (the 13 Dec 2026 stall: the second
    give-up still paused the goal and its finished card never merged)."""
    store, cid = _goal_dispatching(tmp_path)
    daemon._board = store
    try:
        for n in (1, 2, 3):
            daemon._goal_pilot_launches = {cid: 100.0 * n}
            after = _give_up(daemon, store, cid)
            assert after["column_name"] == "in_progress"
            assert after["link_state"] == ""
            assert after["dispatch_error"].startswith("no session appeared")
            assert goals.goal_running(after)
            assert BobDaemon._goal_pilot_absent(after)
            assert daemon._goal_pilot_give_ups == {cid: n}
    finally:
        store.close()


def test_pilot_relaunches_that_never_appear_wait_longer_each_time(daemon):
    base = daemon.GOAL_RETRY_SECONDS
    assert daemon._goal_pilot_retry_seconds("g") == base
    daemon._goal_pilot_give_ups = {"g": 1}
    assert daemon._goal_pilot_retry_seconds("g") == 2 * base
    daemon._goal_pilot_give_ups = {"g": 2}
    assert daemon._goal_pilot_retry_seconds("g") == 4 * base
    daemon._goal_pilot_give_ups = {"g": 40}
    assert daemon._goal_pilot_retry_seconds("g") == daemon.GOAL_PILOT_RETRY_CAP
    assert daemon._goal_pilot_retry_seconds("other") == base


def test_the_goal_decision_spaces_pilot_relaunches_by_the_misses(
        daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path), session_id="")
    cards = [goal, _kid("m", "done", worktree_branch="card/m",
                        merge_state="merged")]
    daemon._goal_attempts = {"g1": NOW - daemon.GOAL_RETRY_SECONDS - 1}
    daemon._goal_decision(cards, active=set(), now=NOW)
    assert daemon._goal_pilot_relaunches == ["g1"]
    daemon._goal_pilot_give_ups = {"g1": 2}
    daemon._goal_decision(cards, active=set(), now=NOW)
    assert daemon._goal_pilot_relaunches == []
    daemon._goal_attempts = {"g1": NOW - 4 * daemon.GOAL_RETRY_SECONDS - 1}
    daemon._goal_decision(cards, active=set(), now=NOW)
    assert daemon._goal_pilot_relaunches == ["g1"]


def _pause_whole_merge(monkeypatch):
    """The way back: any merge under way holds starts, tests or none."""
    monkeypatch.setattr(feature_flags, "enabled",
                        lambda key, **kw: key == merge_trip.PAUSE_WHOLE_FLAG)


@pytest.mark.asyncio
async def test_a_still_running_refusal_spends_no_merge_try(
        daemon, monkeypatch, tmp_path):
    """13 Dec 2026: the finished card's session was still open, Review &
    merge refused, and each refusal spent one of the three presses — a
    person reading that session for six minutes left the goal stalled on
    its MERGE. A "still going away" refusal keeps the count; only the
    spacing applies."""
    _fake_board(daemon, monkeypatch, [_goal(), _done_kid()])
    answer = [(False, merges.CARD_LIVE_REFUSAL)]
    notes, events = [], []
    monkeypatch.setattr(daemon, "_chief_note", notes.append)
    monkeypatch.setattr(daemon, "track_event",
                        lambda name, props=None, **kw: events.append(
                            (name, props)))
    daemon._goal_merge_open = {"a": ""}

    async def review_merge_card(card_id, **kw):
        return answer[0]

    monkeypatch.setattr(daemon, "review_merge_card", review_merge_card)
    for _ in range(daemon.GOAL_MERGE_TRIES + 2):
        daemon._goal_merge_candidates = ["a"]
        await daemon._flush_goal_merges()
    assert daemon._goal_merge_tries["a"][0] == 0
    assert daemon._goal_merge_tries["a"][1] > 0
    # Held for five minutes: the Chief Agent hears it once.
    assert not notes and not events
    held = daemon._goal_merge_held["a"]
    daemon._goal_merge_held = {"a": {**held, "since": held["since"] - 301}}
    for _ in range(2):
        await daemon._flush_goal_merges()
    assert len(notes) == 1 and notes[0].startswith("\u26a0")
    assert events == [("goal_merge_held", {"cause": "other"})]
    # A merge of Dark Army's own checkout is testing: another project's
    # finished step and ready next step both wait, and both say so in words
    # that fit, with nothing pressed. The hold itself is as it was.
    _pause_whole_merge(monkeypatch)
    daemon._lane_roots = {dispatch.normalise_root("/own"): True}
    daemon._merging = {"x": {"root": "/own"}}
    _reading(daemon, 10)
    other = str(tmp_path)
    goal = _goal(plan_path=_charter_file(tmp_path), root=other)
    finished = [goal, _done_kid("f", root=other)]
    assert daemon._goal_merge_picks(finished, now=NOW) == []
    assert daemon._goal_merge_open == {"f": merge_trip.LANDING_REASON}
    waiting = [goal, _kid("n", root=other)]
    assert daemon._goal_decision(waiting, active=set(), now=NOW)[0] == []
    assert daemon._goal_start_held == {"n": merge_trip.LANDING_REASON}
    daemon._goal_merge_held = {}
    notes.clear()
    await daemon._flush_goal_merges()
    words = {cid: e["words"] for cid, e in daemon._goal_merge_held.items()}
    assert words["f"] == words["n"] == finished_hold.hold_words(
        merge_trip.LANDING_REASON)
    assert "testing one of its own merges" in words["f"]
    assert "press Start" not in words["f"]
    daemon._goal_merge_held = {
        cid: {**e, "since": e["since"] - 301}
        for cid, e in daemon._goal_merge_held.items()}
    await daemon._flush_goal_merges()
    await daemon._flush_goal_merges()
    assert len(notes) == 2 and len(events) == 2
    assert sum("to start" in n for n in notes) == 1
    # The hold lifts and returns while the step still waits: no words in
    # between, and the Chief Agent is not told again.
    told = daemon._goal_merge_held["f"]
    daemon._goal_merge_open = {"f": ""}
    await daemon._flush_goal_merges()
    lifted = daemon._goal_merge_held["f"]
    assert lifted["words"] == "" and lifted["told"]
    assert lifted["since"] == told["since"]
    daemon._goal_merge_open = {"f": merge_trip.LANDING_REASON}
    await daemon._flush_goal_merges()
    assert len(notes) == 2 and len(events) == 2
    daemon._merging, daemon._goal_start_held = {}, {}
    answer[0] = (False, "Merge refused: conflict")
    daemon._goal_merge_candidates = ["a"]
    await daemon._flush_goal_merges()
    assert daemon._goal_merge_tries["a"][0] == 1


def test_a_persons_goal_start_that_never_appears_goes_back(daemon, tmp_path):
    # Not autopilot's relaunch (a person's START): the give-up is unchanged.
    store, cid = _goal_dispatching(tmp_path)
    daemon._board = store
    try:
        assert _give_up(daemon, store, cid)["column_name"] == "prep"
    finally:
        store.close()


def test_a_pilot_that_binds_starts_its_give_up_count_afresh(daemon, tmp_path):
    store, cid = _goal_dispatching(tmp_path)
    daemon._board = store
    try:
        daemon._goal_pilot_launches = {cid: 100.0}
        _give_up(daemon, store, cid)
        assert daemon._goal_pilot_give_ups == {cid: 1}
        daemon._goal_pilot_launches[cid] = 200.0
        store.update(cid, {"link_state": "dispatching",
                           "dispatched_at": 200.0}, bump=False)
        daemon._dispatch_baseline[cid] = set()
        row = {"session_id": "pilot-2", "provider": "claude", "project": "bob",
               "cwd": "/tmp", "kind": "interactive", "started_at": 201.0}
        assert daemon._bind_dispatched_card(
            store.get(cid), {"running": [row]}, now=210.0) is True
        assert store.get(cid)["session_id"] == "pilot-2"
        assert daemon._goal_pilot_give_ups == {}
        assert daemon._goal_pilot_launches == {}
    finally:
        store.close()


# --- a running goal reads as running (13 Dec 2026) ---------------------------


def test_a_running_goal_card_carries_goal_on(daemon, tmp_path):
    """The pilot idles between wakes by design; `goal_on` is what lets a
    surface draw the card as running rather than idle or waiting."""
    goal = _goal(plan_path=_charter_file(tmp_path))
    daemon._decorate_goal(goal, {"g1": goal}, [goal], (10.0, None))
    assert goal.get("goal_on") is True


def test_a_goal_off_or_held_on_a_decision_carries_no_goal_on(daemon, tmp_path):
    for goal in (_goal("backlog", plan_path=_charter_file(tmp_path)),
                 _goal(plan_path=_charter_file(tmp_path),
                       decision_question="Which way?")):
        daemon._decorate_goal(goal, {"g1": goal}, [goal], (10.0, None))
        assert "goal_on" not in goal


def test_a_finished_card_autopilot_will_merge_carries_goal_merging(daemon):
    goal = _goal()
    kid = _kid("a", "done", worktree_branch="card/a", merge_state="")
    daemon._decorate_goal(kid, {"g1": goal}, [goal, kid], None)
    assert kid.get("goal_merging") is True


def test_goal_merging_is_absent_once_the_merge_stopped_or_the_goal_is_off(daemon):
    stopped = _kid("a", "done", worktree_branch="card/a", merge_state="conflict")
    daemon._decorate_goal(stopped, {"g1": _goal()}, [stopped], None)
    assert "goal_merging" not in stopped
    off = _kid("b", "done", worktree_branch="card/b", merge_state="")
    daemon._decorate_goal(off, {"g1": _goal("backlog")}, [off], None)
    assert "goal_merging" not in off
    merged = _kid("c", "done", worktree_branch="card/c", merge_state="merged")
    daemon._decorate_goal(merged, {"g1": _goal()}, [merged], None)
    assert "goal_merging" not in merged


def test_a_card_the_goal_gave_up_on_is_listed(daemon, tmp_path, monkeypatch):
    _pause_whole_merge(monkeypatch)
    goal = _goal()
    daemon._board = SimpleNamespace(get=lambda cid: goal)
    kid = _kid("a", "done", worktree_branch="card/a", merge_state="")

    def read(tries, **kw):
        daemon._goal_merge_tries = {"a": (tries, 0.0)}
        card = dict(kid, **kw)
        daemon._decorate_goal(card, {"g1": goal}, [goal, card], None)
        return daemon._merge_stop_now(card), card.get("goal_merging", False)

    assert read(1) == ("", True)
    mark, merging = read(daemon.GOAL_MERGE_TRIES)
    assert mark.startswith("merge_stop:gave_up:") and not merging
    # A SHIP the goal has not taken yet starts with every try again.
    daemon._goal_merge_ships = {}
    assert read(daemon.GOAL_MERGE_TRIES, review_verdict="ship")[0] == ""

    # A STOP the goal will look at again is its own try; a paused project's
    # is not, and the drift check sees the pause start and end.
    stop = dict(kid, review_verdict="stop", root="/r")
    daemon._goal_merge_tries = {}
    assert daemon._needs_you_drifted([stop]) is False
    daemon._merge_trips = {"/r": {"tripped_at": 1.0}}
    assert daemon._merge_stop_now(stop).startswith("review_stop:")
    assert daemon._needs_you_drifted([stop]) is True
    # A landing under test holds starts too, and ends by itself: a wait.
    daemon._merge_trips = {}
    daemon._lane_roots, daemon._merging = {"/r": 1}, {"z": {"root": "/r"}}
    assert daemon._auto_start_hold("/r")
    assert daemon._merge_stop_now(stop) == ""
    assert daemon._needs_you_drifted([stop]) is True

    # While the goal presses, before any run shows: not listed. Refused:
    # listed, and published.
    during, published = [], []

    async def press(card_id):
        during.append(daemon._merge_stop_now(kid))
        return False, "no"

    async def call(name, cid):
        return goal if cid == "g1" else kid

    async def publish():
        published.append(daemon._merge_stop_now(kid))

    daemon.review_merge_card, daemon._board_call = press, call
    daemon._publish_board = publish
    daemon._goal_merge_tries = {"a": (daemon.GOAL_MERGE_TRIES - 1, 0.0)}
    daemon._goal_merge_candidates = ["a"]
    asyncio.run(daemon._flush_goal_merges())
    assert during == [""]
    assert published[0].startswith("merge_stop:gave_up:")


def test_a_running_goal_s_pilot_stopping_is_not_waiting_on_anyone(daemon):
    daemon._board_state = {"cards": [
        {"id": "g1", "kind": "goal", "session_id": "pilot",
         "link_state": "live", "goal_on": True}]}
    assert daemon._goal_pilot_idle("pilot")
    assert not daemon._goal_pilot_idle("someone-else")
    assert not daemon._goal_pilot_idle("")


def test_a_held_or_unbound_goal_s_pilot_still_raises_its_card(daemon):
    for card in ({"id": "g1", "kind": "goal", "session_id": "pilot",
                  "link_state": "live"},
                 {"id": "g1", "kind": "goal", "session_id": "pilot",
                  "link_state": "ended", "goal_on": True},
                 {"id": "c1", "kind": "", "session_id": "pilot",
                  "link_state": "live", "goal_on": True}):
        daemon._board_state = {"cards": [card]}
        assert not daemon._goal_pilot_idle("pilot")


@pytest.mark.asyncio
async def test_a_running_goal_s_pilot_stop_raises_no_waiting_card(daemon):
    daemon._board_state = {"cards": [
        {"id": "g1", "kind": "goal", "session_id": "pilot",
         "link_state": "live", "goal_on": True}]}
    await daemon._handle_message({"event": "add", "hook": "Stop",
                                  "session_id": "pilot", "provider": "claude",
                                  "message": "Waiting for input"})
    assert "pilot" not in daemon._active_notifications


# ── finishing, superseding and the quick retry (13 Dec 2026) ───────────


def _closed_goal(closer="pilot", done_at=None, **kw):
    return _goal("done", closed_by=closer,
                 done_at=NOW - 60 if done_at is None else done_at, **kw)


def test_a_goal_its_pilot_closed_is_finishing():
    assert goals.goal_finishing(_closed_goal(), now=NOW)
    assert goals.goal_merges_on(_closed_goal(), now=NOW)
    assert not goals.goal_running(_closed_goal())


def test_a_goal_the_person_closed_or_long_closed_is_not_finishing():
    assert not goals.goal_finishing(_closed_goal(closer=""), now=NOW)
    assert not goals.goal_finishing(_closed_goal(closer="someone"), now=NOW)
    old = NOW - goals.FINISHING_SECONDS - 1
    assert not goals.goal_finishing(_closed_goal(done_at=old), now=NOW)
    assert not goals.goal_finishing(_goal("backlog"), now=NOW)
    assert goals.goal_merges_on(_goal(), now=NOW)


def test_merge_picks_carry_on_for_a_finishing_goal(daemon):
    cards = [_closed_goal(), _done_kid("a")]
    assert daemon._goal_merge_picks(cards, now=NOW) == ["a"]
    cards = [_closed_goal(closer=""), _done_kid("a")]
    assert daemon._goal_merge_picks(cards, now=NOW) == []


def test_a_finishing_goal_starts_nothing(daemon):
    starts, _wakes = daemon._goal_decision(
        [_closed_goal(), _kid("b")], now=NOW)
    assert starts == []


@pytest.mark.asyncio
async def test_the_merge_flush_presses_for_a_finishing_goal(daemon, monkeypatch):
    pressed = []
    _fake_board(daemon, monkeypatch, [_closed_goal(done_at=time.time() - 60),
                                      _done_kid()])

    async def review_merge_card(card_id, **kw):
        pressed.append(card_id)
        return True, "reviewing"

    monkeypatch.setattr(daemon, "review_merge_card", review_merge_card)
    daemon._goal_merge_candidates = ["a"]
    await daemon._flush_goal_merges()
    assert pressed == ["a"]


def test_the_goal_line_counts_a_finishing_goals_merges():
    charter = goals.parse_charter(CHARTER.format(deadline=_deadline(9)))
    line = goals.goal_line(_closed_goal(), [_done_kid("a")], charter,
                           None, None, now=NOW)
    assert line.startswith("GOAL FINISHED")
    assert "1 merging" in line


@pytest.mark.asyncio
async def test_a_wait_on_the_finishing_assistant_retries_soon(
        daemon, monkeypatch):
    """15 of one goal's 17 cards sat two idle minutes after a first press
    that only met the card's assistant writing its last words."""
    refusal = next(iter(daemon._FINISHED_GOING_REFUSALS))
    _fake_board(daemon, monkeypatch, [_goal(), _done_kid()])

    async def review_merge_card(card_id, **kw):
        return False, refusal

    monkeypatch.setattr(daemon, "review_merge_card", review_merge_card)
    daemon._goal_merge_candidates = ["a"]
    await daemon._flush_goal_merges()
    count, last = daemon._goal_merge_tries["a"]
    assert count == 0
    soon = time.time() + daemon.GOAL_MERGE_WAIT_SECONDS + 1
    assert daemon._goal_merge_picks([_goal(), _done_kid()], now=soon) == ["a"]
    early = time.time() + 1
    assert daemon._goal_merge_picks([_goal(), _done_kid()], now=early) == []


def test_a_goal_card_is_never_reviewed_or_merged(daemon):
    from dark_army_daemon import merges
    daemon._board = object()
    card = _goal("done", worktree_branch="card/g1", root="/r")
    assert daemon._merge_gate_sync(card)[0] == merges.GOAL_CARD_REFUSAL


def test_the_supersedes_header_is_read_like_depends_on():
    from dark_army_daemon import board_workflow
    text = ("# Road junctions\n\n- **Supersedes:** Road junctions in the "
            "editor | `abc12345`\n- **Depends on:** none\n")
    assert board_workflow.parse_header_supersedes(text) == [
        "Road junctions in the editor", "abc12345"]
    assert board_workflow.parse_header_supersedes("# x\n") == []


@pytest.mark.asyncio
async def test_a_merged_goal_card_closes_the_cards_it_supersedes(
        daemon, monkeypatch, tmp_path):
    plan = tmp_path / "17.md"
    plan.write_text("# Road junctions\n\n- **Supersedes:** old | busy | "
                    "touched | theirs\n")
    kid = _done_kid("k", merge_state="merged", plan_path=str(plan),
                    root="/r", done_at=NOW - 100)
    old = {"id": "old", "title": "old", "column_name": "backlog",
           "root": "/r", "updated_at": NOW - 500}
    busy = {"id": "busy", "title": "busy", "column_name": "in_progress",
            "root": "/r", "updated_at": NOW - 500}
    touched = {"id": "touched", "title": "touched", "column_name": "prep",
               "root": "/r", "updated_at": NOW - 10}
    theirs = {"id": "theirs", "title": "theirs", "column_name": "prep",
              "root": "/r", "goal_id": "g1", "updated_at": NOW - 500}
    cards = [_closed_goal(done_at=time.time() - 60), kid, old, busy,
             touched, theirs]
    writes = _fake_board(daemon, monkeypatch, cards)
    daemon._board = object()
    notes, events = [], []
    real_call = daemon._board_call

    async def call(verb, *args, **kw):
        if verb == "add_message":
            notes.append(args)
            return None
        return await real_call(verb, *args, **kw)

    monkeypatch.setattr(daemon, "_board_call", call)
    monkeypatch.setattr(daemon, "_match_dependency_refs",
                        lambda refs, root, exclude: {
                            "ids": list(refs), "problems": [], "refusal": ""})
    monkeypatch.setattr(daemon, "_log_card_event",
                        lambda card, kind, **kw: events.append(kind))
    await daemon._close_superseded()
    assert [w[0] for w in writes] == ["old"]
    assert writes[0][1]["column_name"] == "done"
    assert notes and notes[0][0] == "old" and notes[0][1] == "bob"
    assert events == ["autopilot_card_superseded"]
    # Read once per run: a second pass closes nothing more.
    daemon._superseded_at = 0.0
    await daemon._close_superseded()
    assert [w[0] for w in writes] == ["old"]


# --- a standing loop's charter beside an ordinary goal's ----------------


def test_an_ordinary_charter_checks_the_same_and_a_loop_charter_is_fit():
    plain = goals.parse_charter(CHARTER.format(deadline=_deadline(10)))
    assert goals.check_charter(plain) == []
    assert goals.check_charter({k: v for k, v in plain.items()
                                if k != "deadline"}) == ["no Deadline line"]
    loop = goals.parse_charter(
        "- **Goal:** keep it\n- **Keeps:** silent_events at most 3\n"
        f"- **Renews:** {_deadline(5)}\n- **Open cards:** 2\n"
        "- **Budget:** half\n")
    assert loop["keeps"] == "silent_events at most 3"
    assert loop["open cards"] == "2"
    assert goals.check_charter(loop) == []
    # A loop is judged by the loop's own keys: no Done when, no Deadline.
    assert "done when" not in loop and "deadline" not in loop
    assert goals.check_charter(dict(loop, renews="")) == ["no Renews line"]
    assert goals.stop_reason(loop, 400, NOW) == ""


# ── the goal's own card limit ──────────────────────────────────────────


@pytest.mark.parametrize("stored, expected", [
    ("", 40), (None, 40), ("40", 40), ("100", 100), ("39", 40),
    ("250", 100), ("abc", 40), ("６０", 40)])
def test_card_limit_reads_the_goals_own_number(stored, expected):
    assert goals.card_limit(_goal(goal_card_limit=stored)) == expected


def test_card_limit_of_a_goal_with_no_column_is_the_default():
    assert goals.card_limit(_goal()) == goals.MAX_GOAL_CARDS
    assert goals.card_limit(None) == goals.MAX_GOAL_CARDS


def test_card_limit_refusal_allows_at_the_limit_and_refuses_one_past():
    assert goals.limit_refusal(38, 2, "the route", 40) == ""
    words = goals.limit_refusal(38, 3, "the route", 40)
    assert "may file 40" in words
    assert "the route adds 3" in words and "38 cards" in words
    assert "Only the person" in words


@pytest.mark.parametrize("count, stops", [(60, False), (61, True)])
def test_card_limit_on_the_goal_line(count, stops):
    goal = _goal(goal_card_limit="60")
    charter = goals.parse_charter(CHARTER.format(deadline=_deadline(9)))
    kids = [_kid(f"k{i}") for i in range(count)]
    line = goals.goal_line(goal, kids, charter, 10, NOW + 3600, now=NOW)
    assert ("more than the 60 it may file" in line) is stops


@pytest.mark.parametrize("stored, limit", [("", 40), ("60", 60)])
def test_card_limit_at_exactly_the_limit_starts_the_waiting_card(
        daemon, tmp_path, stored, limit):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path), goal_card_limit=stored)
    done = [_kid(f"k{i}", "done", merge_state="merged")
            for i in range(limit - 1)]
    cards = [goal] + done + [_kid("b")]
    assert daemon._goal_decision(cards, active=set(), now=NOW)[0] == ["b"]


@pytest.mark.parametrize("stored, limit", [("", 40), ("60", 60)])
def test_card_limit_one_past_the_limit_starts_nothing(
        daemon, tmp_path, stored, limit):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path), goal_card_limit=stored)
    done = [_kid(f"k{i}", "done", merge_state="merged") for i in range(limit)]
    cards = [goal] + done + [_kid("b")]
    assert daemon._goal_decision(cards, active=set(), now=NOW)[0] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("stored, limit, past, starts", [
    ("", 40, 0, True), ("", 40, 1, False),
    ("60", 60, 0, True), ("60", 60, 1, False)])
async def test_card_limit_the_flush_starts_at_and_not_past_it(
        daemon, monkeypatch, tmp_path, stored, limit, past, starts):
    pressed = []
    _reading(daemon, 10)
    done = [_kid(f"k{i}", "done", merge_state="merged")
            for i in range(limit - 1 + past)]
    _fake_board(daemon, monkeypatch, [
        _goal(plan_path=_charter_file(tmp_path), goal_card_limit=stored),
        *done, _kid("b")])

    async def dispatch_card(card_id, **kw):
        pressed.append(card_id)
        return True, "started"

    monkeypatch.setattr(daemon, "dispatch_card", dispatch_card)
    daemon._goal_candidates = ["b"]
    await daemon._flush_goal_starts()
    assert pressed == (["b"] if starts else [])


def test_card_limit_written_into_the_charter_changes_nothing(
        daemon, tmp_path):
    _reading(daemon, 10)
    path = _charter_file(tmp_path)
    with open(path) as handle:
        text = handle.read()
    with open(path, "w") as handle:
        handle.write(text.replace(
            "- **Budget:** half",
            "- **Budget:** half\n- **Card limit:** 90"))
    assert goals.read_charter(path, str(tmp_path))["budget"] == "half"
    goal = _goal(plan_path=path)
    assert goals.card_limit(goal) == 40
    done = [_kid(f"k{i}", "done", merge_state="merged") for i in range(40)]
    assert daemon._goal_decision([goal] + done + [_kid("b")], active=set(),
                                 now=NOW)[0] == []


def test_card_limit_column_is_in_both_spellings():
    spelled = "goal_card_limit TEXT NOT NULL DEFAULT ''"
    assert spelled in board_mod._SCHEMA
    assert ("goal_card_limit", "TEXT NOT NULL DEFAULT ''") in \
        BoardStore._ADDED_COLUMNS["cards"]


def test_card_limit_column_is_single_writer_revised_and_no_surface_field():
    assert board_mod.SINGLE_WRITER["goal_card_limit"] == "set_goal_card_limit"
    assert "goal_card_limit" in board_mod.REVISED_COLUMNS
    assert "goal_card_limit" not in BoardStore._WRITABLE
    assert "goal_card_limit" not in ApiServer._BOARD_FIELDS
    assert "goal_card_limit" not in BoardStore._SPLIT_COPIED


def test_card_limit_of_an_old_database_reopens_empty(tmp_path):
    path = tmp_path / "old.db"
    store = BoardStore(path)
    store.connect()
    card, _ = store.create({"title": "G", "kind": "goal", "root": "/tmp"})
    store.close()
    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE cards DROP COLUMN goal_card_limit")
    conn.commit()
    conn.close()
    reopened = BoardStore(path)
    reopened.connect()
    try:
        assert reopened.get(card["id"])["goal_card_limit"] == ""
    finally:
        reopened.close()


@pytest.fixture
def store(tmp_path):
    s = BoardStore(tmp_path / "limit.db")
    s.connect()
    try:
        yield s
    finally:
        s.close()


def _store_goal(store, **fields):
    row = {"title": "Goal: X", "kind": "goal", "root": "/tmp",
           "column_name": "in_progress"}
    row.update(fields)
    card, detail = store.create(row)
    assert card is not None, detail
    return store.get(card["id"])


def test_card_limit_is_set_put_back_and_repeated(store):
    card = _store_goal(store)
    got, detail = store.set_goal_card_limit(card["id"], 60)
    assert got is not None, detail
    assert got["goal_card_limit"] == "60"
    assert got["revision"] == card["revision"] + 1
    again, detail = store.set_goal_card_limit(card["id"], 60)
    assert detail == "already set"
    assert again["revision"] == got["revision"]
    back, _ = store.set_goal_card_limit(card["id"], 40)
    assert back["goal_card_limit"] == ""


@pytest.mark.parametrize("bad", [39, 101, "60", 60.0, True, None])
def test_card_limit_setter_refuses_bad_numbers(store, bad):
    card = _store_goal(store)
    assert store.set_goal_card_limit(card["id"], bad)[0] is None
    assert store.get(card["id"])["goal_card_limit"] == ""


def test_card_limit_setter_refuses_the_wrong_card(store):
    done = _store_goal(store, column_name="done")
    plain, _ = store.create({"title": "A card", "root": "/tmp"})
    for cid in (done["id"], plain["id"], "nope"):
        assert store.set_goal_card_limit(cid, 60)[0] is None
    assert store.get(done["id"])["goal_card_limit"] == ""
    assert store.get(plain["id"])["goal_card_limit"] == ""


def test_card_limit_cannot_be_set_by_create_or_update(store):
    card = _store_goal(store, goal_card_limit="90")
    assert card["goal_card_limit"] == ""
    store.update(card["id"], {"goal_card_limit": "90"})
    assert store.get(card["id"])["goal_card_limit"] == ""


@pytest.mark.asyncio
async def test_card_limit_cannot_be_set_through_the_door(board_daemon):
    d, store, root = board_daemon
    card = _store_goal(store, root=str(root), project="bob")
    api = ApiServer(d, port=0)
    api.token = "desk-token"
    await _post(api, {"action": "board_update", "card_id": card["id"],
                      "goal_card_limit": "90"}, "desk-token")
    status, _body = await _post(api, {
        "action": "board_create", "title": "Another", "root": str(root),
        "project": "bob", "goal_card_limit": "90"}, "desk-token")
    assert status == 200
    assert [c["goal_card_limit"] for c in store.cards()] == ["", ""]


def _pilot_with_forty(store, root):
    goal = _store_goal(store, root=str(root), project="bob")
    store.update(goal["id"], {"session_id": "s1", "link_state": "live"})
    for n in range(40):
        store.create({"title": f"old {n}", "goal_id": goal["id"],
                      "root": str(root)})
    plan = root / "goals" / "x" / "plans" / "41.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Level\n")
    return goal, plan


@pytest.mark.asyncio
async def test_card_limit_refuses_the_pilots_planned_card(board_daemon):
    d, store, root = board_daemon
    goal, plan = _pilot_with_forty(store, root)
    reply = await _file(d, title="One more", plan=str(plan), secret="x")
    assert reply["ok"] is False
    assert "may file 40" in reply["detail"]
    assert len(store.cards()) == 41


@pytest.mark.asyncio
async def test_card_limit_raised_admits_the_pilots_planned_card(board_daemon):
    d, store, root = board_daemon
    goal, plan = _pilot_with_forty(store, root)
    store.set_goal_card_limit(goal["id"], 60)
    reply = await _file(d, title="One more", plan=str(plan), secret="x")
    assert reply["ok"] is True, reply
    assert store.get(reply["card_id"])["goal_id"] == goal["id"]


@pytest.mark.asyncio
async def test_card_limit_leaves_an_unplanned_card_in_prep(board_daemon):
    d, store, root = board_daemon
    _pilot_with_forty(store, root)
    reply = await _file(d, title="A follow-up", secret="x")
    assert reply["ok"] is True, reply
    card = store.get(reply["card_id"])
    assert card["column_name"] == "prep" and card["goal_id"] == ""
