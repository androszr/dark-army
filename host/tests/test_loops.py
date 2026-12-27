# host/tests/test_loops.py
"""Standing loops (`loops.py`, `daemon_loops.py`, `docs/standing-loops.md`).

What must hold: a loop is a goal whose charter keeps one number under a
limit; Dark Army files it only with a fit charter and refuses a second loop
over the same number in the same project; the loop's pilot may file a card
only while the latest reading is over the limit, fresh, the loop has fewer
open cards than its cap and its week has not run out; a loop nobody renews
starts nothing after its week; a loop is exempt from the 40-card lifetime
cap; and a missing reading holds filing (never invented).

Seams: `board_daemon` / `_file` and `daemon` / `_reading` / `_charter_file`
(`test_goals.py`'s shapes), and a ledger on `tmp_path`.
"""
import json
import os
import time
from datetime import datetime, timedelta

import pytest

from dark_army_daemon import channel_server as cs
from dark_army_daemon import goals, loops, paths
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

NOW = time.mktime((2026, 12, 17, 12, 0, 0, 0, 0, -1))
DAY = 86400.0


def _day(offset: float) -> str:
    return datetime.fromtimestamp(NOW + offset * DAY).date().isoformat()


LOOP_CHARTER = """# Loop: keep the analytics list honest

- **Goal:** Keep the analytics list honest.
- **Keeps:** silent_events at most 3
- **Renews:** {renews}
- **Open cards:** {open_cards}
- **Budget:** half

## Notes

Silent events are the ones the list calls live that sent nothing.
"""


def _loop_text(renews=None, open_cards="2", keeps=None):
    text = LOOP_CHARTER.format(renews=renews or _day(5), open_cards=open_cards)
    if keeps is not None:
        text = text.replace("silent_events at most 3", keeps)
    return text


def _charter(**kw) -> dict:
    return goals.parse_charter(_loop_text(**kw))


def _loop_goal(**kw) -> dict:
    card = {"id": "g1", "kind": "goal", "title": "Loop: events",
            "column_name": "in_progress", "plan_path": "",
            "session_id": "pilot", "root": "/p", "created_at": NOW - DAY,
            "loop_renewed_until": ""}
    card.update(kw)
    return card


def _kid(cid, column="backlog", gid="g1", **kw) -> dict:
    card = {"id": cid, "goal_id": gid, "title": f"card {cid}",
            "column_name": column, "plan_path": f"/p/{cid}.md",
            "link_state": "", "queue_state": "", "dispatch_error": "",
            "created_at": NOW - 3600.0}
    card.update(kw)
    return card


def _today(offset: float = 0) -> str:
    """A day relative to the real clock, for the tests whose cards are filed
    through the handler (their `created_at` is the wall clock's)."""
    return (datetime.now() + timedelta(days=offset)).date().isoformat()


def _refusals(d):
    """The reasons of every `loop_card_refused` line the daemon logged."""
    return [f["detail"]["reason"] for k, f in d._test_logged
            if k == "loop_card_refused"]


def _set_plan(store, card_id, path):
    """The charter a goal card stands on, written straight to the column
    (`attach_plan` is the refinement's, and these tests have none)."""
    store._conn.execute("UPDATE cards SET plan_path = ? WHERE id = ?",
                        (str(path), card_id))
    store._conn.commit()


def _reading_row(offset, value):
    return {"day": _day(offset), "value": value, "at": NOW + offset * DAY}


# ── the pure module ────────────────────────────────────────────────────


@pytest.mark.parametrize("text", [
    "silent_events at most 3", "silent_events <= 3", "silent_events ≤ 3",
    "  Silent_Events   AT MOST   12 "])
def test_keeps_accepts_the_three_spellings(text):
    kept = loops.parse_keeps(text)
    assert kept is not None and kept[0] == "silent_events"


@pytest.mark.parametrize("text", [
    "", "silent_events", "docs_failures at most 3",
    "silent_events at most three", "silent_events at most 3.5",
    "silent_events at most -1", "silent_events at least 3"])
def test_keeps_refuses_an_unknown_number_or_a_bad_bound(text):
    assert loops.parse_keeps(text) is None


def test_a_fit_loop_charter_checks_clean_through_goals():
    fields = _charter()
    assert fields["keeps"] == "silent_events at most 3"
    assert loops.check_loop(fields) == []
    assert goals.check_charter(fields) == []
    assert loops.is_loop(fields)
    assert not loops.is_loop(goals.parse_charter("- **Goal:** x\n"))


@pytest.mark.parametrize("drop,phrase", [
    ("Goal", "no Goal line"), ("Keeps", "no Keeps line"),
    ("Renews", "no Renews line"), ("Budget", "no Budget line")])
def test_check_loop_names_each_missing_key(drop, phrase):
    lines = [ln for ln in _loop_text().splitlines()
             if not ln.startswith(f"- **{drop}:**")]
    # Dropping `Keeps` leaves no loop at all: judge it as the loop it was.
    fields = goals.parse_charter("\n".join(lines))
    if drop == "Keeps":
        fields["keeps"] = ""
    assert phrase in loops.check_loop(fields)


def test_a_bad_keeps_renews_or_budget_is_named():
    problems = loops.check_loop(_charter(keeps="silent_events at most x"))
    assert any(p.startswith("Keeps must name") for p in problems)
    assert "Renews must be a date like 2026-12-19" in loops.check_loop(
        _charter(renews="soon"))
    fields = _charter()
    fields["budget"] = "lots"
    assert "Budget must be light, half or most" in loops.check_loop(fields)


@pytest.mark.parametrize("value,ok", [("1", True), ("5", True), ("0", False),
                                      ("6", False), ("two", False)])
def test_open_cards_outside_one_to_five_is_refused(value, ok):
    fields = _charter(open_cards=value)
    assert (loops.check_loop(fields) == []) is ok


def test_open_cards_absent_means_two():
    fields = _charter()
    fields.pop("open cards")
    assert loops.check_loop(fields) == []
    assert loops.open_limit(fields) == 2
    assert loops.open_limit(_charter(open_cards="4")) == 4


def test_the_charters_renews_opens_only_the_first_week():
    charter = _charter(renews=_day(5))
    goal = _loop_goal()
    assert loops.end_day(goal, charter).isoformat() == _day(5)
    assert not loops.lapsed(goal, charter, NOW)
    assert loops.lapsed(goal, charter, NOW + 6 * DAY)


def test_an_edited_far_future_renews_still_lapses_a_week_after_filing():
    charter = _charter(renews="2030-01-01")
    goal = _loop_goal(created_at=NOW - DAY)
    cap = datetime.fromtimestamp(NOW - DAY).date() + timedelta(days=7)
    assert loops.end_day(goal, charter) == cap
    assert not loops.lapsed(goal, charter, NOW)
    assert loops.lapsed(goal, charter, NOW + 8 * DAY)


def test_the_persons_renewal_extends_the_week_and_never_shortens_it():
    charter = _charter(renews=_day(5))
    goal = _loop_goal(created_at=NOW - 20 * DAY, loop_renewed_until=_day(7))
    assert loops.end_day(goal, charter).isoformat() == _day(7)
    assert not loops.lapsed(goal, charter, NOW + 6 * DAY)
    assert loops.lapsed(goal, charter, NOW + 8 * DAY)
    older = _loop_goal(created_at=NOW - DAY, loop_renewed_until=_day(-3))
    assert loops.end_day(older, charter).isoformat() == _day(5)


def test_a_loop_with_no_readable_week_is_lapsed():
    assert loops.lapsed(_loop_goal(created_at=None), {"keeps": "x"}, NOW)


def test_open_cards_counts_backlog_progress_and_unmerged_done():
    kids = [
        _kid("a"), _kid("b", "in_progress"),
        _kid("c", "done", worktree_branch="card/c", merge_state=""),
        _kid("d", "done", worktree_branch="card/d", merge_state="merged"),
        _kid("e", "done"), _kid("f", route_step="replaced")]
    assert [k["id"] for k in loops.open_cards(kids)] == ["a", "b", "c"]


def _refusal(goal=None, charter=None, kids=(), readings=None, now=NOW):
    return loops.filing_refusal(
        goal or _loop_goal(), charter or _charter(), list(kids),
        [_reading_row(0, 5)] if readings is None else readings, now)[0]


def test_a_loop_over_its_limit_with_room_may_file():
    assert loops.filing_refusal(_loop_goal(), _charter(), [],
                                [_reading_row(0, 5)], NOW) == ("", "")


def test_each_filing_rung_refuses_in_order():
    over = [_reading_row(0, 5)]
    full = [_kid("a"), _kid("b")]
    # lapsed beats everything
    lapsed_goal = _loop_goal(created_at=NOW - 30 * DAY)
    assert _refusal(lapsed_goal, kids=full, readings=[]) == "lapsed"
    # cap beats a missing reading
    assert _refusal(kids=full, readings=[]) == "cap"
    # week cap beats a missing reading, with room under the cap
    many = [_kid(f"m{i}", "done", worktree_branch="", merge_state="merged")
            for i in range(loops.MAX_LOOP_CARDS_PER_WEEK)]
    assert _refusal(kids=many, readings=[]) == "week_cap"
    # no reading beats in line
    assert _refusal(readings=[]) == "no_reading"
    # then in line
    assert _refusal(readings=[_reading_row(0, 3)]) == "in_line"
    assert _refusal(readings=over) == ""


def test_a_reading_four_days_old_is_no_reading():
    assert _refusal(readings=[_reading_row(-4, 9)]) == "no_reading"
    assert _refusal(readings=[_reading_row(-3, 9)]) == ""


def test_the_refusal_words_say_why_and_name_no_path():
    for readings, kids, goal in (
            ([_reading_row(0, 3)], [], None),
            ([], [], None),
            ([_reading_row(0, 9)], [_kid("a"), _kid("b")], None),
            ([_reading_row(0, 9)], [], _loop_goal(created_at=NOW - 30 * DAY))):
        reason, words = loops.filing_refusal(
            goal or _loop_goal(), _charter(), kids, readings, NOW)
        assert reason in loops.REFUSAL_REASONS and words
        assert "/" not in words.replace("n/a", "")
    assert "Back in line" in loops.filing_refusal(
        _loop_goal(), _charter(), [], [_reading_row(0, 3)], NOW)[1]


def test_judge_reads_the_newest_fresh_reading_and_never_guesses():
    charter = _charter()
    rows = [_reading_row(-2, 9), _reading_row(-1, 2)]
    got = loops.judge(charter, rows, NOW)
    assert (got["latest"], got["fresh"], got["in_line"]) == (2, True, True)
    assert loops.judge(charter, [], NOW)["in_line"] is None
    stale = loops.judge(charter, [_reading_row(-9, 1)], NOW)
    assert stale["latest"] == 1 and not stale["fresh"]
    assert stale["in_line"] is None


def test_stop_reason_holds_without_the_cards_and_has_no_lifetime_cap():
    goal, charter = _loop_goal(), _charter()
    assert loops.stop_reason(goal, charter, NOW) == loops.LOOP_UNJUDGED
    forty_one = [_kid(f"k{i}", "done", merge_state="merged")
                 for i in range(goals.MAX_GOAL_CARDS + 1)]
    assert loops.stop_reason(goal, charter, NOW, kids=forty_one) == ""
    assert loops.stop_reason(_loop_goal(created_at=NOW - 30 * DAY), charter,
                             NOW, kids=[]) == loops.LOOP_LAPSED


def test_the_loop_line_words():
    goal, charter = _loop_goal(), _charter()
    kids = [_kid("a"), _kid("b")]
    over = loops.loop_line(goal, kids, charter, [_reading_row(0, 5)], 31.0,
                           NOW + 3600, NOW)
    assert over == ("LOOP · silent events 5, keep ≤ 3 · over "
                    f"· 2 of 2 open · renews "
                    f"{datetime.fromtimestamp(NOW + 5 * DAY).strftime('%-d %b')}"
                    " · window 31% of 50%")
    fine = loops.loop_line(goal, [], charter, [_reading_row(0, 2)], 10.0,
                           NOW + 3600, NOW)
    assert "in line" in fine and "0 of 2 open" in fine
    none = loops.loop_line(goal, [], charter, [], 10.0, NOW + 3600, NOW)
    assert "no recent reading" in none
    paused = loops.loop_line(_loop_goal(created_at=NOW - 30 * DAY), kids,
                             charter, [], None, None, NOW)
    assert paused.startswith("LOOP PAUSED")
    assert "Keep going for a week" in paused
    off = loops.loop_line(_loop_goal(column_name="backlog"), [], charter,
                          [_reading_row(0, 5)], None, None, NOW)
    assert off.startswith("LOOP · autopilot off")
    done = loops.loop_line(_loop_goal(column_name="done"), kids, charter, [],
                           None, None, NOW)
    assert done == "LOOP FINISHED"
    # No clock that ages: the same inputs an hour later read the same.
    assert over == loops.loop_line(goal, kids, charter, [_reading_row(0, 5)],
                                   31.0, NOW + 3600, NOW + 3600)


def test_the_younger_of_two_loops_over_one_number_holds():
    older = _loop_goal(id="old", created_at=NOW - 3 * DAY, root="/p")
    younger = _loop_goal(id="young", created_at=NOW - DAY, root="/p")
    other = _loop_goal(id="other", created_at=NOW - DAY, root="/q")
    charter = _charter()
    held = loops.duplicate_ids([(older, charter), (younger, charter),
                                (other, charter)])
    assert held == {"young"}


# ── the readings ledger ────────────────────────────────────────────────


def test_the_first_reading_of_a_day_is_kept_and_a_second_ignored():
    ledger, stored = loops.with_reading({}, "silent_events", "/p", "2026-12-17",
                                        4, NOW)
    assert stored is True
    again, stored = loops.with_reading(ledger, "silent_events", "/p",
                                       "2026-12-17", 9, NOW + 60)
    assert stored is False
    rows = loops.readings_for(again, "silent_events", "/p")
    assert [r["value"] for r in rows] == [4]


def test_a_corrupt_or_absent_ledger_reads_empty(tmp_path):
    assert loops.load(tmp_path / "none.json")["readings"] == {}
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert loops.load(bad)["readings"] == {}
    bad.write_text("[1, 2]")
    assert loops.load(bad)["readings"] == {}
    bad.write_text(json.dumps({"readings": {"k": "nope", "j": [3, {"day": "x"}]}}))
    assert loops.load(bad)["readings"] == {"j": []}


def test_the_newest_sixty_are_kept():
    ledger = {}
    for n in range(70):
        day = (datetime(2026, 1, 1) + timedelta(days=n)).date().isoformat()
        ledger, _ = loops.with_reading(ledger, "silent_events", "/p", day, n,
                                       NOW + n)
    rows = loops.readings_for(ledger, "silent_events", "/p")
    assert len(rows) == loops.KEEP_READINGS
    assert rows[-1]["value"] == 69 and rows[0]["value"] == 10


def test_unknown_keys_survive_a_round_trip(tmp_path):
    path = tmp_path / "loop-readings.json"
    path.write_text(json.dumps({
        "version": 1, "future": {"a": 1},
        "readings": {"silent_events|/p": [
            {"day": "2026-12-16", "value": 2, "at": 1.0, "note": "kept"}]}}))
    ledger = loops.load(path)
    ledger, _ = loops.with_reading(ledger, "silent_events", "/p", "2026-12-17",
                                   3, NOW)
    loops.save(path, ledger)
    back = json.loads(path.read_text())
    assert back["future"] == {"a": 1}
    assert back["readings"][loops.ledger_key("silent_events", "/p")][0][
        "note"] == "kept"
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"


def test_the_ledger_is_in_the_private_ring():
    assert "loop-readings.json" in paths._PRIVATE_FILES
    assert paths.LOOP_READINGS_PATH.name == "loop-readings.json"


# ── the daemon: readings ───────────────────────────────────────────────


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.board_dispatch_enabled = True
    d.board_autostart_enabled = True
    yield d


def _window(d, pct=10, reset=NOW + 3600):
    d._agents_snapshot_cache = {"running": [{
        "session_id": "x", "provider": "claude",
        "metrics": {"five_hour_pct": pct, "five_hour_resets_at": reset,
                    "received_at": NOW}}]}


def test_recording_stores_one_reading_a_root_a_day_and_replaces_the_dict(
        daemon, tmp_path):
    before = daemon._loop_readings_now()
    assert daemon._record_loop_readings(
        "silent_events", {"/p": 4, "/q": 0}, now=NOW) == 2
    after = daemon._loop_readings_now()
    assert after is not before and before["readings"] == {}
    assert [r["value"] for r in loops.readings_for(
        after, "silent_events", "/p")] == [4]
    assert daemon._record_loop_readings(
        "silent_events", {"/p": 9}, now=NOW + 60) == 0
    assert loops.load(paths.LOOP_READINGS_PATH)["readings"]
    # A second daemon reads what the first stored.
    other = BobDaemon(sessions_path=tmp_path / "other.json")
    assert [r["value"] for r in loops.readings_for(
        other._loop_readings_now(), "silent_events", "/q")] == [0]


def test_recording_never_raises_and_a_bad_value_is_skipped(daemon,
                                                           monkeypatch):
    assert daemon._record_loop_readings(
        "silent_events", {"/p": "many", "/q": True, "/r": 2}, now=NOW) == 1

    def boom(*a, **k):
        raise RuntimeError("no")

    monkeypatch.setattr(loops, "with_reading", boom)
    assert daemon._record_loop_readings(
        "silent_events", {"/s": 1}, now=NOW + DAY) == 0


def test_a_reading_is_logged_only_for_a_project_with_a_loop(daemon, tmp_path,
                                                            monkeypatch):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    proj = tmp_path / "with"
    plain = tmp_path / "without"
    proj.mkdir()
    plain.mkdir()
    charter = proj / "charter.md"
    charter.write_text(_loop_text())
    goal, _ = store.create({"title": "Loop: events", "kind": "goal",
                            "column_name": "in_progress", "root": str(proj),
                            "project": "demo"})
    _set_plan(store, goal["id"], charter)
    store.create({"title": "Goal: other", "kind": "goal",
                  "column_name": "in_progress", "root": str(plain),
                  "project": "demo"})
    logged = []
    monkeypatch.setattr(daemon, "_event_log", object(), raising=False)
    monkeypatch.setattr(daemon, "_log_event",
                        lambda kind, **f: logged.append((kind, f)))
    try:
        daemon._record_loop_readings(
            "silent_events", {str(proj): 6, str(plain): 1}, now=NOW)
    finally:
        store.close()
    assert [(k, f["detail"]) for k, f in logged] == [
        ("loop_reading", {"kind": "silent_events", "count": 6})]


# ── the daemon: filing ─────────────────────────────────────────────────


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
    logged = []
    monkeypatch.setattr(d, "_event_log", object(), raising=False)
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **f: logged.append((kind, f)))
    d._test_logged = logged
    try:
        yield d, store, root
    finally:
        store.close()


def _file(d, **fields):
    msg = {"type": "board_card_request", "port": 51000}
    msg.update(fields)
    return d._handle_board_card_request(msg)


def _write(root, name, text):
    path = root / "goals" / name / "charter.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


async def _running_loop(d, store, root, open_cards="2", renews=None):
    """File a loop through the handler, then start it by hand: its pilot is
    the session `s1`."""
    charter = _write(root, "loop", _loop_text(open_cards=open_cards,
                                              renews=renews or _today(5)))
    reply = await _file(d, title="Loop: events", kind="goal", plan=str(charter))
    assert reply["ok"] is True, reply
    goal = store.get(reply["card_id"])
    store.update(goal["id"], {"column_name": "in_progress",
                              "session_id": "s1", "link_state": "live"})
    return store.get(goal["id"])


def _seed(d, root, value, offset=0):
    d._loop_readings, _ = loops.with_reading(
        d.__dict__.get("_loop_readings"), "silent_events", str(root),
        _today(offset), value, time.time())


async def _pilot_files(d, root, name):
    plan = root / "goals" / "loop" / "plans" / f"{name}.md"
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(f"# {name}\n")
    return await _file(d, title=name, plan=str(plan), secret="x")


@pytest.mark.asyncio
async def test_a_loop_goal_card_files_into_backlog(board_daemon):
    d, store, root = board_daemon
    charter = _write(root, "loop", _loop_text())
    reply = await _file(d, title="Loop: events", kind="goal", plan=str(charter))
    assert reply["ok"] is True, reply
    card = store.get(reply["card_id"])
    assert card["kind"] == "goal" and card["column_name"] == "backlog"
    assert card["loop_renewed_until"] == ""


@pytest.mark.asyncio
async def test_a_malformed_loop_charter_is_refused_in_words(board_daemon):
    d, store, root = board_daemon
    bad = _write(root, "bad", _loop_text(keeps="docs_failures at most 3"))
    reply = await _file(d, title="Loop: x", kind="goal", plan=str(bad))
    assert reply["ok"] is False
    assert reply["detail"].startswith(goals.CHARTER_MALFORMED)
    assert "Keeps must name" in reply["detail"]
    assert store.cards() == []


@pytest.mark.asyncio
async def test_a_second_loop_over_the_same_number_is_refused(board_daemon):
    d, store, root = board_daemon
    first = _write(root, "one", _loop_text())
    assert (await _file(d, title="Loop: one", kind="goal",
                        plan=str(first)))["ok"] is True
    second = _write(root, "two", _loop_text())
    reply = await _file(d, title="Loop: two", kind="goal", plan=str(second))
    assert reply["ok"] is False
    assert "already has a loop keeping" in reply["detail"]
    assert "analytics events listed as live" in reply["detail"]
    assert len(store.cards()) == 1
    assert "duplicate" in _refusals(d)


@pytest.mark.asyncio
async def test_the_same_number_in_another_project_is_accepted(board_daemon,
                                                              tmp_path):
    d, store, root = board_daemon
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    charter = elsewhere / "charter.md"
    charter.write_text(_loop_text())
    other, _ = store.create({"title": "Loop: other", "kind": "goal",
                             "column_name": "backlog", "root": str(elsewhere),
                             "project": "other"})
    _set_plan(store, other["id"], charter)
    assert d._loop_duplicate_sync(str(root), "silent_events") is False
    assert d._loop_duplicate_sync(str(elsewhere), "silent_events") is True
    # And a Done loop no longer holds the number.
    store.update(other["id"], {"column_name": "done"})
    assert d._loop_duplicate_sync(str(elsewhere), "silent_events") is False
    ok = _write(root, "ok", _loop_text())
    assert (await _file(d, title="Loop: ok", kind="goal",
                        plan=str(ok)))["ok"] is True


@pytest.mark.asyncio
async def test_planned_cards_are_accepted_up_to_the_cap_and_no_further(
        board_daemon):
    d, store, root = board_daemon
    goal = await _running_loop(d, store, root, open_cards="2")
    _seed(d, root, 5)
    one = await _pilot_files(d, root, "one")
    two = await _pilot_files(d, root, "two")
    assert one["ok"] is True and two["ok"] is True
    assert store.get(one["card_id"])["goal_id"] == goal["id"]
    three = await _pilot_files(d, root, "three")
    assert three["ok"] is False
    assert "2 of 2 cards open" in three["detail"]
    assert "cap" in _refusals(d)
    assert len(store.cards()) == 3


@pytest.mark.asyncio
async def test_a_card_is_refused_once_the_number_is_back_in_line(board_daemon):
    d, store, root = board_daemon
    await _running_loop(d, store, root)
    _seed(d, root, 2)
    reply = await _pilot_files(d, root, "one")
    assert reply["ok"] is False and "Back in line" in reply["detail"]
    assert "in_line" in _refusals(d)


@pytest.mark.asyncio
async def test_no_reading_holds_the_filing(board_daemon):
    d, store, root = board_daemon
    await _running_loop(d, store, root)
    reply = await _pilot_files(d, root, "one")
    assert reply["ok"] is False
    assert "no reading of silent events" in reply["detail"].lower()
    assert store.cards()[0]["kind"] == "goal" and len(store.cards()) == 1


@pytest.mark.asyncio
async def test_a_lapsed_loop_refuses_a_card_but_a_planless_note_still_files(
        board_daemon):
    d, store, root = board_daemon
    goal = await _running_loop(d, store, root)
    _seed(d, root, 9)
    # The week ran out: the card was filed more than a week ago.
    store._conn.execute("UPDATE cards SET created_at = ? WHERE id = ?",
                        (time.time() - 20 * DAY, goal["id"]))
    store._conn.commit()
    reply = await _pilot_files(d, root, "one")
    assert reply["ok"] is False and "paused" in reply["detail"].lower()
    assert "lapsed" in _refusals(d)
    note = await _file(d, title="A follow-up note", secret="x")
    assert note["ok"] is True
    got = store.get(note["card_id"])
    assert got["column_name"] == "prep" and got["goal_id"] == ""


@pytest.mark.asyncio
async def test_an_ordinary_goals_pilot_is_not_held_by_the_loop_gate(
        board_daemon):
    d, store, root = board_daemon
    goal, _ = store.create({"title": "Goal: X", "kind": "goal",
                            "column_name": "in_progress", "root": str(root),
                            "project": "bob"})
    store.update(goal["id"], {"session_id": "s1", "link_state": "live"})
    reply = await _pilot_files(d, root, "level")
    assert reply["ok"] is True, reply


# ── the decision ───────────────────────────────────────────────────────


def _loop_file(tmp_path, **kw):
    path = tmp_path / "charter.md"
    path.write_text(_loop_text(**kw))
    return str(path)


def _dgoal(tmp_path, **kw):
    # Only when missing: a second _loop_file would overwrite the caller's charter.
    if "plan_path" not in kw:
        kw["plan_path"] = _loop_file(tmp_path)
    kw.setdefault("root", "")
    return _loop_goal(**kw)


def test_a_running_loop_within_its_week_names_its_first_planned_card(
        daemon, tmp_path):
    _window(daemon)
    goal = _dgoal(tmp_path)
    starts, wakes = daemon._goal_decision(
        [goal, _kid("a", plan_path=""), _kid("b"), _kid("c")], active=set(),
        now=NOW)
    assert starts == ["b"] and wakes == []


def test_a_lapsed_loop_names_nothing_and_queues_one_notice_once(daemon,
                                                                tmp_path):
    _window(daemon)
    goal = _dgoal(tmp_path, created_at=NOW - 30 * DAY)
    kids = [_kid("b"), _kid("d", "in_progress", link_state="ended")]
    for _ in range(2):
        starts, _wakes = daemon._goal_decision([goal] + kids, active=set(),
                                               now=NOW)
        assert starts == []
    assert daemon._goal_pilot_relaunches == []
    assert daemon._goal_pilot_nudges == []
    assert len(daemon._loop_lapse_notices) == 1
    notified, open_count = daemon._loop_lapse_notices[0]
    assert notified["id"] == "g1" and open_count == 2
    # A renewal that lapses again is a new lapse.
    renewed = dict(goal, loop_renewed_until=_day(-2))
    daemon._goal_decision([renewed] + kids, active=set(), now=NOW)
    assert len(daemon._loop_lapse_notices) == 2


def test_a_lapsed_loop_does_not_nudge_or_relaunch_its_pilot(daemon, tmp_path):
    _window(daemon)
    goal = _dgoal(tmp_path, created_at=NOW - 30 * DAY, session_id="")
    daemon._goal_decision([goal], active=set(), now=NOW)
    assert daemon._goal_pilot_relaunches == []
    live = _dgoal(tmp_path, created_at=NOW - 30 * DAY)
    done = _kid("a", "done", merge_state="merged")
    daemon._goal_decision([live, done], active=set(), now=NOW)
    assert daemon._goal_pilot_nudges == []


def test_a_loop_with_forty_children_within_its_week_still_starts(daemon,
                                                                 tmp_path):
    _window(daemon)
    goal = _dgoal(tmp_path)
    kids = [_kid(f"k{i}", "done", merge_state="merged")
            for i in range(goals.MAX_GOAL_CARDS + 3)]
    starts, _ = daemon._goal_decision([goal] + kids + [_kid("b")],
                                      active=set(), now=NOW)
    assert starts == ["b"]


def test_of_two_running_loops_over_one_number_the_younger_starts_nothing(
        daemon, tmp_path):
    _window(daemon)
    charter = _loop_file(tmp_path)
    older = _loop_goal(id="old", plan_path=charter, root="",
                       created_at=NOW - 3 * DAY, loop_renewed_until=_day(5))
    younger = _loop_goal(id="young", plan_path=charter, root="",
                         created_at=NOW - DAY)
    cards = [older, younger, _kid("o1", gid="old"), _kid("y1", gid="young")]
    starts, _ = daemon._goal_decision(cards, active=set(), now=NOW)
    assert starts == ["o1"]


def test_goal_allows_holds_a_loop_when_the_caller_forgot_the_cards(tmp_path):
    goal = _dgoal(tmp_path)
    allows = BobDaemon._goal_allows
    assert allows(goal, 0, 10.0, NOW + 3600, NOW) is False
    assert allows(goal, 0, 10.0, NOW + 3600, NOW, kids=[]) is True
    lapsed = _dgoal(tmp_path, created_at=NOW - 30 * DAY)
    assert allows(lapsed, 0, 10.0, NOW + 3600, NOW, kids=[]) is False


def test_a_goal_that_is_no_loop_is_judged_as_before(tmp_path):
    path = tmp_path / "charter.md"
    path.write_text(
        "- **Goal:** x\n- **Done when:** y\n- **Deadline:** "
        f"{_day(5)}\n- **Budget:** half\n")
    goal = {"id": "g", "kind": "goal", "column_name": "in_progress",
            "plan_path": str(path), "root": str(tmp_path)}
    assert BobDaemon._goal_allows(goal, 0, 10.0, NOW + 3600, NOW) is True
    assert BobDaemon._goal_allows(
        goal, goals.MAX_GOAL_CARDS, 10.0, NOW + 3600, NOW) is True
    assert BobDaemon._goal_allows(
        goal, goals.MAX_GOAL_CARDS + 1, 10.0, NOW + 3600, NOW) is False


@pytest.mark.asyncio
async def test_the_flush_logs_the_lapse_once(daemon, tmp_path, monkeypatch):
    logged = []
    monkeypatch.setattr(daemon, "_event_log", object(), raising=False)
    monkeypatch.setattr(daemon, "_log_event",
                        lambda kind, **f: logged.append((kind, f)))
    daemon._loop_lapse_notices = [(_dgoal(tmp_path), 2)]
    await daemon._flush_goal_starts()
    await daemon._flush_goal_starts()
    assert [(k, f["detail"]) for k, f in logged] == [
        ("loop_lapsed", {"count": 2})]


def test_the_goal_decoration_wears_the_loops_line(daemon, tmp_path):
    _window(daemon)
    daemon._loop_readings, _ = loops.with_reading(
        None, "silent_events", str(tmp_path),
        datetime.fromtimestamp(time.time()).date().isoformat(), 5, time.time())
    goal = _dgoal(tmp_path, created_at=time.time() - 3600,
                  root=str(tmp_path),
                  plan_path=_loop_file(tmp_path, renews=_today(5)))
    out = dict(goal)
    daemon._decorate_goal(out, {"g1": goal}, [goal, _kid("a")],
                          reading=(10.0, time.time() + 3600))
    assert out["goal_line"].startswith("LOOP · silent events 5")
    assert "1 of 2 open" in out["goal_line"]
    assert out["goal_on"] is True


# ── a loop never files a route ─────────────────────────────────────────


def _route_steps(root, n=2):
    folder = root / "goals" / "x" / "plans"
    folder.mkdir(parents=True, exist_ok=True)
    steps = []
    for i in range(1, n + 1):
        plan = folder / f"{i:02d}.md"
        plan.write_text(f"# Step {i}\n")
        steps.append({"key": f"s{i}", "title": f"Step {i}",
                      "summary": f"does {i}", "plan": str(plan),
                      "depends_on": []})
    return steps


def _route(d, steps):
    return d._handle_board_route_request({
        "type": "board_route_request", "port": 51000, "secret": "x",
        "steps": steps, "keep": []})


@pytest.mark.asyncio
async def test_a_loop_pilots_route_files_nothing_and_is_refused(board_daemon):
    # RULE: 1 => tests/test_loops.py::test_a_loop_pilots_route_files_nothing_and_is_refused
    d, store, root = board_daemon
    await _running_loop(d, store, root)
    _seed(d, root, 9)  # over the bound, fresh: a card would be allowed
    before = len(store.cards())
    reply = await _route(d, _route_steps(root))
    assert reply["ok"] is False
    assert reply["detail"] == loops.ROUTE_REFUSAL
    assert len(store.cards()) == before
    assert "route" in _refusals(d)
    assert "route" in loops.REFUSAL_REASONS


@pytest.mark.asyncio
async def test_an_ordinary_goals_route_still_files(board_daemon):
    d, store, root = board_daemon
    goal, _ = store.create({"title": "Goal: X", "kind": "goal",
                            "column_name": "in_progress", "root": str(root),
                            "project": "bob", "tool": "claude"})
    store.update(goal["id"], {"session_id": "s1", "link_state": "live"})
    reply = await _route(d, _route_steps(root))
    assert reply["ok"] is True, reply
    assert reply["filed"] == 2


def test_the_ledger_first_load_waits_for_the_record_lock(daemon):
    import threading
    from dark_army_daemon import daemon_loops
    done = threading.Event()
    with daemon_loops._READINGS_LOCK:
        t = threading.Thread(
            target=lambda: (daemon._loop_readings_now(), done.set()))
        t.start()
        assert not done.wait(0.2)
    t.join(30)
    assert done.is_set()
