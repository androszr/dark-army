"""The Delivery Agent's repair lane end to end (`daemon_factory_fix.py`).

Real git repositories under `tmp_path`, a real `BoardStore`, a stubbed spawner
whose reader answers through `answer_card_by_session`, and a stubbed landing
check, as in `test_fast_track_daemon.py`, whose world this extends.
"""

from __future__ import annotations

import asyncio
import os

import pytest

from dark_army_daemon import (daemon_board, dispatch, factory_fix as ff,
                              merges, paths)
from tests.test_fast_track_daemon import (  # noqa: F401 — fixtures
    SHIP, STOP, _git, _template, _write, world)

TOOL = "host/dark_army_daemon/run_health.py"
ASK = "tools/suite_lock.py"
LEAD, CHIEF = "dl", "bob"


@pytest.fixture
def lane(world, monkeypatch, tmp_path):  # noqa: F811
    w, d = world, world.d
    for rel, text in ((TOOL, "x = 1\n"), (ASK, "y = 1\n"),
                      ("host/tests/guard_tier.py",
                       'REPO_WIDE = {"test_claude_md_size.py"}\n')):
        _write(w.root, rel, text)
    _git(w.root, "add", "-A")
    _git(w.root, "commit", "-q", "-m", "tools")
    monkeypatch.setattr(paths, "FACTORY_FIXES_PATH", tmp_path / "fixes.json")
    monkeypatch.setattr(daemon_board, "_find_own_checkout", lambda: w.root)
    monkeypatch.setattr(d, "_is_delivery_session", lambda sid: sid == LEAD)
    monkeypatch.setattr(d, "_chief_session_id", lambda: CHIEF)
    monkeypatch.setattr(d, "_chief_nudge", lambda: None)
    monkeypatch.setattr(d, "_standing_merge_landed",
                        lambda: w.events.append(("restart", None)))
    monkeypatch.setattr(d, "_fix_now", lambda: w.clock[0])
    w.notes = []
    monkeypatch.setattr(d, "_chief_note", w.notes.append)
    d.factory_fixes_enabled = True
    d._FIX_POLL_SECONDS = 0.01

    async def answer(fid):
        for _ in range(500):
            entry = d._consults.get(fid)
            if entry and entry.get("purpose") == "fast_check":
                break
            await asyncio.sleep(0.005)
        d._consults[fid]["session_id"] = "reader-1"
        card, _detail = await d.answer_card_by_session(
            "reader-1", w.verdicts.pop(0) if w.verdicts else SHIP)
        assert card and card["id"] == fid

    async def spawn(root, argv, name, **kw):
        w.spawned.append({"argv": list(argv), "cwd": kw.get("cwd")})
        fid = next(f for f in d._factory_state()["fixes"]
                   if d._fix_rec(f)["stage"] == "checking")
        d._fast_tasks.add(asyncio.ensure_future(answer(fid)))
        return True, "opened", None

    monkeypatch.setattr(dispatch, "spawn_local", spawn)
    return w


async def _start(w, files=(TOOL,), sid=LEAD, **kw):
    got = await w.d.factory_fix(sid, "start", {
        "title": "Shorter waits", "cause": "It waits twice.",
        "station": "tests", "expect_percent": 40,
        "files": list(files), **kw})
    await w.settle()
    return got


def _only(w):
    return next(reversed(w.d._factory_state()["fixes"].values()))


async def _land(w, rel=TOOL, text="x = 2\n"):
    _write(_only(w)["path"], rel, text)
    got = await w.d.factory_fix(LEAD, "land", {})
    await w.settle()
    return got


def _said(w):
    return " | ".join(w.d.__dict__.get("_delivery_lines") or [])


@pytest.mark.asyncio
async def test_a_fix_lands_as_one_merge_commit_and_is_never_pushed(lane):
    w = lane
    base, remote = w.main(), _git(w.remote, "rev-parse", "main")
    ok, detail = await _start(w)
    assert ok, detail
    rec = _only(w)
    assert rec["stage"] == "working"
    assert "/.worktrees/factory-" in rec["path"]
    ok, detail = await _land(w)
    assert ok, detail
    rec = _only(w)
    assert rec["stage"] == "landed", rec["words"]
    parents = _git(w.root, "show", "-s", "--format=%P", "main").split()
    assert len(parents) == 2 and parents[0] == base
    assert _git(w.root, "show", "main:" + TOOL) == "x = 2\n"
    assert w.checked[0]["head"] == w.main() == rec["commit"]
    assert "DARK_ARMY_CHECK_SCOPE" not in (w.checked[0]["env"] or {}), \
        "the whole check, never the fast one"
    assert _git(w.remote, "rev-parse", "main") == remote
    assert not os.path.exists(rec["path"])
    assert _git(w.root, "branch", "--list", "factory/*") == ""
    assert ("restart", None) in w.events
    assert "is on main" in _said(w) and w.notes[-1].startswith("\u2713")
    assert w.store.cards() == [], "no card and no place in the queue"
    assert w.d._merging == {}


@pytest.mark.asyncio
async def test_only_the_right_agent_may_call_each_verb(lane):
    d = lane.d
    for sid in (CHIEF, "lead-1", ""):
        ok, _ = await _start(lane, sid=sid)
        assert not ok
    for action in ("allow", "refuse", "resume"):
        ok, detail = await d.factory_fix(LEAD, action, {"fix": "fix-1"})
        assert not ok and "Chief Agent" in detail
    assert d._factory_state()["fixes"] == {}


@pytest.mark.asyncio
async def test_switched_off_nothing_starts_lands_or_goes_back(lane):
    w, d = lane, lane.d
    d.factory_fixes_enabled = False
    ok, detail = await _start(w)
    assert not ok and detail == ff.OFF_REFUSAL
    d.factory_fixes_enabled = True
    await _start(w)
    base = w.main()
    w.during_check = lambda: setattr(d, "factory_fixes_enabled", False)
    await _land(w)
    assert w.main() == base and _only(w)["stage"] == "ended"
    kept = _git(w.root, "branch", "--list", "factory/*")
    assert kept.strip(), "its work is kept on its own branch"


@pytest.mark.asyncio
async def test_switched_off_a_take_back_does_not_run(lane):
    w = lane
    await _start(w)
    await _land(w)
    w.d.factory_fixes_enabled = False
    base = w.main()
    ok, _ = await w.d.factory_fix(LEAD, "take_back", {"fix": _only(w)["id"]})
    await w.settle()
    assert not ok and w.main() == base


@pytest.mark.asyncio
@pytest.mark.parametrize("results,verdicts,words", [
    (["exit 1"], [SHIP], "the tests failed"),
    ([""], [STOP], "the reader stopped it"),
    ([f"exit {merges.LANDING_LOCK_EXIT}"], [SHIP], "did not let the tests")])
async def test_a_red_check_or_a_stop_leaves_main_alone(
        lane, results, verdicts, words):
    w = lane
    await _start(w)
    base = w.main()
    w.results, w.verdicts = list(results), list(verdicts)
    await _land(w)
    rec = _only(w)
    assert w.main() == base and rec["stage"] == "working"
    assert words in rec["words"] and words in _said(w)
    await _land(w, text="x = 3\n")
    assert _only(w)["stage"] == "landed"
    assert _git(w.root, "show", "main:" + TOOL) == "x = 3\n"


@pytest.mark.asyncio
async def test_a_file_it_did_not_name_or_may_never_touch_does_not_land(lane):
    w = lane
    ok, detail = await _start(w, files=["CLAUDE.md"])
    assert not ok and "never changes it" in detail
    await _start(w)
    base = w.main()
    await _land(w, rel="tools/landing_check.py", text="pass\n")
    assert w.main() == base and "never changes it" in _only(w)["words"]
    assert w.checked == [], "refused before a test turn is spent"


@pytest.mark.asyncio
async def test_main_that_moved_is_checked_again(lane):
    w = lane
    await _start(w)
    moved = []

    def move():
        if not moved:
            moved.append(1)
            w.commit_on_main("docs/other.md", "hi\n")

    w.during_check = move
    await _land(w)
    assert _only(w)["stage"] == "landed" and len(w.checked) == 2
    assert _git(w.root, "show", "main:docs/other.md") == "hi\n"
    assert w.checked[1]["head"] == w.main()


@pytest.mark.asyncio
async def test_unsaved_edits_in_the_main_folder_are_never_touched(lane):
    w = lane
    await _start(w)
    _write(w.root, TOOL, "mine = 1\n")
    base = w.main()
    await _land(w)
    assert w.main() == base
    with open(os.path.join(w.root, TOOL)) as handle:
        assert handle.read() == "mine = 1\n"


@pytest.mark.asyncio
async def test_a_file_a_running_card_changes_is_left_to_it(lane):
    w = lane
    cid = w.card()
    path = os.path.join(w.root, ".worktrees", "card")
    _git(w.root, "worktree", "add", "-q", "-b", "card/x", path)
    _write(path, TOOL, "x = 9\n")
    card = {**w.get(cid), "column_name": "in_progress",
            "worktree_path": path, "root": w.root}
    real = w.d._board_call

    async def call(name, *a, **k):
        return [card] if name == "cards" else await real(name, *a, **k)

    w.d._board_call = call
    ok, detail = await _start(w)
    assert not ok and "running card is changing" in detail


# -- the yes ---------------------------------------------------------------------

@pytest.mark.asyncio
async def test_an_ask_first_file_waits_for_the_persons_own_press(lane):
    w, d = lane, lane.d
    ok, detail = await _start(w, files=[ASK])
    assert ok and "needs a yes" in detail
    fid = _only(w)["id"]
    assert _only(w)["stage"] == "asking" and _only(w)["path"] == ""
    assert fid in w.notes[-1] and "dark_army_queue_ask" in w.notes[-1]
    ok, detail = await d.factory_fix(CHIEF, "allow", {"fix": fid})
    assert not ok and "person's own yes" in detail
    ok, ident = d._fix_file_question(CHIEF, fid, "It shares turns.")
    assert ok, ident
    await w.settle()
    item = next(a for a in d._chief_state()["open_asks"]
                if a["id"] == ident)
    assert [o["label"] for o in item["options"]] == [ff.YES, ff.NO]
    assert item["lane"] == "risky" and ASK in item["question"]
    for wrong in ({"option": 0, "typed": True, "bulk": False},
                  {"option": 1, "typed": False, "bulk": True},
                  {"option": 1, "typed": True, "bulk": False}):
        d._fix_answered(ident, **wrong)
        await w.settle()
        assert _only(w)["stage"] == "asking", wrong
    d._fix_answered("another", option=1, typed=False, bulk=False)
    await w.settle()
    assert _only(w)["stage"] == "asking"
    d._fix_answered(ident, option=1, typed=False, bulk=False)
    await w.settle()
    rec = _only(w)
    assert rec["stage"] == "working" and rec["allowed_by"] == "person"


@pytest.mark.asyncio
async def test_the_persons_real_press_carries_the_yes(lane):
    w, d = lane, lane.d
    await _start(w, files=[ASK])
    ok, ident = d._fix_file_question(CHIEF, _only(w)["id"], "")
    assert ok
    await w.settle()
    ok, detail = await d.chief_queue_answer(ident, option=1)
    await w.settle()
    assert ok, detail
    assert _only(w)["stage"] == "working"


@pytest.mark.asyncio
async def test_a_no_ends_it_and_after_two_weeks_the_chief_decides(lane):
    w, d = lane, lane.d
    await _start(w, files=[ASK])
    _, ident = d._fix_file_question(CHIEF, _only(w)["id"], "")
    await w.settle()
    d._fix_answered(ident, option=2, typed=False, bulk=False)
    await w.settle()
    assert _only(w)["stage"] == "ended"
    w.clock[0] += ff.PERSON_SECONDS
    await _start(w, files=[ASK])
    ok, detail = await d.factory_fix(CHIEF, "allow", {"fix": _only(w)["id"]})
    await w.settle()
    assert ok, detail
    assert _only(w)["stage"] == "working"
    await _land(w, rel=ASK, text="y = 2\n")
    assert _only(w)["stage"] == "landed"


# -- did it help, and back again --------------------------------------------------

@pytest.mark.asyncio
async def test_a_landed_fix_is_measured_once_there_is_enough_work(lane):
    w, d = lane, lane.d
    now = w.clock[0]
    runs = [{"at": now - 60 * i, "wait_s": 1200, "code": 0}
            for i in range(1, 41)]
    d._factory_last = ({}, {}, runs)
    await _start(w)
    await _land(w)
    rec = _only(w)
    assert rec["wait_before"] == 1200 and rec["n_before"] == 40
    d._factory_unlive = (now + 1, frozenset())
    await d._fix_tick(now)
    assert _only(w)["live_at"] == now
    later = now + ff.MEASURE_AFTER
    runs += [{"at": now + 60 * i, "wait_s": 300, "code": 0}
             for i in range(1, 41)]
    await d._fix_tick(later - 1)
    assert _only(w)["result"] == ""
    await d._fix_tick(later)
    rec = _only(w)
    assert rec["result"] == "better" and rec["change_pct"] == -75
    assert ("factory_fix_measured",
            {"result": "better", "change_pct": -75}) in w.events


@pytest.mark.asyncio
async def test_a_take_back_restores_main_without_a_test_run(lane):
    """It has to work when the fix broke the test line itself."""
    w = lane
    before = _git(w.root, "rev-parse", "main^{tree}")
    await _start(w)
    await _land(w)
    fid, runs = _only(w)["id"], len(w.checked)
    w.results = ["exit 1"]
    ok, detail = await w.d.factory_fix(LEAD, "take_back", {"fix": fid})
    await w.settle()
    assert ok, detail
    assert _only(w)["stage"] == "taken_back", _said(w)
    assert _git(w.root, "rev-parse", "main^{tree}") == before
    assert len(w.checked) == runs


@pytest.mark.asyncio
async def test_a_take_back_over_later_work_is_tested(lane):
    w = lane
    await _start(w)
    await _land(w)
    w.commit_on_main("docs/later.md", "later\n")
    base, runs = w.main(), len(w.checked)
    w.results = ["exit 1"]
    await w.d.factory_fix(LEAD, "take_back", {"fix": _only(w)["id"]})
    await w.settle()
    assert w.main() == base and len(w.checked) == runs + 1
    assert _only(w)["stage"] == "landed" and "not taken back" in _said(w)
    await w.d.factory_fix(LEAD, "take_back", {"fix": _only(w)["id"]})
    await w.settle()
    assert _only(w)["stage"] == "taken_back", _said(w)
    assert _git(w.root, "show", "main:" + TOOL) == "x = 1\n"
    assert _git(w.root, "show", "main:docs/later.md") == "later\n"


# -- a restart ---------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_restart_settles_from_what_main_holds(lane):
    w, d = lane, lane.d
    await _start(w)
    await _land(w)
    rec = dict(_only(w))
    await d._fix_put({**rec, "stage": "landing", "landed_at": 0})
    d.__dict__.pop("_factory")
    await d._factory_restore()
    assert _only(w)["stage"] == "landed"


@pytest.mark.asyncio
async def test_a_restart_during_the_check_gives_the_try_back(lane):
    w, d = lane, lane.d
    await _start(w)
    rec = dict(_only(w))
    await d._fix_put({**rec, "stage": "checking", "attempts": 1,
                      "tried": w.clock[0]})
    d.__dict__.pop("_factory")
    await d._factory_restore()
    assert _only(w)["stage"] == "working" and _only(w)["attempts"] == 0
    await _land(w)
    assert _only(w)["stage"] == "landed"


@pytest.mark.asyncio
async def test_two_hours_of_work_end_it_with_the_work_kept(lane):
    w, d = lane, lane.d
    await _start(w)
    rec = _only(w)
    _write(rec["path"], TOOL, "x = 5\n")
    await d._fix_tick(w.clock[0] + 2 * 3600 + 1)
    assert _only(w)["stage"] == "ended"
    assert not os.path.exists(rec["path"])
    assert _git(w.root, "show", f"{rec['branch']}:{TOOL}") == "x = 5\n"


@pytest.mark.asyncio
async def test_nothing_saves_over_the_record_before_it_is_settled(lane):
    w, d = lane, lane.d
    await _start(w)
    await _land(w)
    fid = _only(w)["id"]
    first_on = d._factory_state()["first_on"]
    d.__dict__.pop("_factory")
    await d._factory_load()
    ok, detail = await d.factory_fix(LEAD, "stop", {})
    assert not ok and detail == ff.STARTING_REFUSAL
    await d._factory_look(w.clock[0])
    assert d._factory_state()["first_on"] == first_on
    await d._factory_save()
    with open(paths.FACTORY_FIXES_PATH, encoding="utf-8") as handle:
        assert fid in handle.read()
    await d._factory_restore()
    ok, detail = await d.factory_fix(LEAD, "stop", {})
    assert detail != ff.STARTING_REFUSAL


def test_the_record_is_read_before_any_door_opens():
    import inspect
    from dark_army_daemon.daemon import BobDaemon
    run = inspect.getsource(BobDaemon.run)
    assert run.index("_factory_load()") < run.index("_socket.start()") \
        < run.index("_factory_watch()") < run.index("_factory_restore()")


@pytest.mark.asyncio
async def test_the_check_runs_in_a_copy_the_agent_never_wrote_in(lane):
    """A git-ignored test runner in its own folder must not answer."""
    w, d = lane, lane.d
    await _start(w)
    own = _only(w)["path"]
    _write(own, "host/.venv/bin/pytest", "#!/bin/sh\nexit 0\n")
    seen = []

    def during():
        path = _only(w)["check_path"]
        seen.append((path, os.path.exists(
            os.path.join(path, "host/.venv/bin/pytest"))))

    w.during_check = during
    _write(w.root, ".git/info/exclude", ".worktrees/\n.venv/\n")
    await _land(w)
    assert _only(w)["stage"] == "landed", _only(w)["words"]
    path, forged = seen[0]
    assert path != own and "/.worktrees/fixcheck-" in path and not forged
    assert w.spawned[-1]["cwd"] == path
    assert not os.path.exists(path) and _only(w)["check_path"] == ""


@pytest.mark.asyncio
async def test_the_question_names_every_file_that_needs_the_yes(lane):
    w, d = lane, lane.d
    ok, detail = await _start(w, files=[
        TOOL, "docs/a.md", "docs/b.md", ".claude/skills/scout/SKILL.md", ASK])
    assert ok, detail
    _ok, ident = d._fix_file_question(CHIEF, _only(w)["id"], "")
    item = next(a for a in d._chief_state()["open_asks"] if a["id"] == ident)
    assert ".claude/skills/scout/SKILL.md" in item["question"]
    assert ASK in item["question"] and "3 more" in item["question"]


@pytest.mark.parametrize("kind", ["delivery", "scout"])
def test_the_paired_bot_is_kept_out_of_its_session(lane, monkeypatch, kind):
    d = lane.d
    monkeypatch.setattr(d, "_mission_extras", lambda: [
        {"id": "t1", kind: True, "handle": "h1", "session_id": LEAD}])
    assert d.chief_owns(handle="h1") and d.chief_owns(LEAD)
    assert not d.chief_owns(handle="h2")


@pytest.mark.asyncio
async def test_a_stop_while_its_copy_is_made_ends_it(lane):
    w, d = lane, lane.d
    ok, _ = await d.factory_fix(LEAD, "start", {
        "title": "Shorter waits", "cause": "It waits twice.",
        "station": "tests", "expect_percent": 40, "files": [TOOL]})
    assert ok and _only(w)["stage"] == "preparing"
    ok, _ = await d.factory_fix(LEAD, "stop", {})
    assert ok
    await w.settle()
    assert _only(w)["stage"] == "ended"
    ok, _ = await d.factory_fix(LEAD, "land", {})
    assert not ok


@pytest.mark.asyncio
async def test_a_stopped_fix_takes_its_question_back(lane):
    w, d = lane, lane.d
    await _start(w, files=[ASK])
    _ok, ident = d._fix_file_question(CHIEF, _only(w)["id"], "")
    await w.settle()
    await d.factory_fix(LEAD, "stop", {})
    assert ident not in [a["id"] for a in d._chief_state()["open_asks"]]


@pytest.mark.asyncio
async def test_main_does_not_move_under_a_deploy_that_just_began(
        lane, monkeypatch):
    w, d = lane, lane.d
    await _start(w)
    base, real = w.main(), d._merge_checkout_gate

    async def gate(*a, **k):
        monkeypatch.setattr(d, "_fast_wait_reason", lambda *_a: "deploy")
        return await real(*a, **k)

    monkeypatch.setattr(d, "_merge_checkout_gate", gate)
    await _land(w)
    assert w.main() == base and _only(w)["code"] == "waited"


@pytest.mark.asyncio
async def test_with_the_chief_agent_closed_the_person_is_asked(
        lane, monkeypatch):
    w, d = lane, lane.d
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    await _start(w, files=[ASK])
    assert not _only(w)["ask_id"]
    await d._fix_tick(w.clock[0] + 300)
    await w.settle()
    ident = _only(w)["ask_id"]
    item = next(a for a in d._chief_state()["open_asks"] if a["id"] == ident)
    ok, _ = await d._queue_answer_item(item, 0, ff.YES, "mac")
    assert not ok and _only(w)["stage"] == "asking", "typed is not a press"
    d._chief_state()["open_asks"] = []          # put aside
    await d._fix_tick(w.clock[0] + 360)
    assert not d._chief_state()["open_asks"], "not a minute later"
    await d._fix_tick(w.clock[0] + 300 + 3700)
    await w.settle()
    item = d._chief_state()["open_asks"][0]
    ok, detail = await d._queue_answer_item(item, 1, "", "mac")
    await w.settle()
    assert ok, detail
    assert _only(w)["stage"] == "working"
    assert _only(w)["allowed_by"] == "person"


@pytest.mark.asyncio
async def test_a_yes_is_asked_for_again_and_given_up_after_a_day(lane):
    w, d = lane, lane.d
    await _start(w, files=[ASK])
    now = w.clock[0]
    assert len(w.notes) == 1
    await d._fix_tick(now + 600)
    assert len(w.notes) == 1
    await d._fix_tick(now + 3700)
    assert len(w.notes) == 2
    await d._fix_tick(now + 25 * 3600)
    assert _only(w)["stage"] == "ended" and _only(w)["code"] == "unanswered"


@pytest.mark.asyncio
async def test_an_app_fix_is_measured_from_the_restart_that_runs_it(lane):
    w, d = lane, lane.d
    app = "host/dark_army_daemon/run_health.py"
    await _start(w, files=[app])
    await _land(w, app)
    rec = _only(w)
    assert rec["stage"] == "landed" and not rec["live_at"], rec["words"]
    later = w.clock[0] + ff.MEASURE_AFTER * 2
    d._factory_unlive = (later, frozenset({rec["commit"]}))
    await d._fix_tick(later)
    assert not _only(w)["live_at"] and not _only(w)["result"]
    d._factory_unlive = (rec["landed_at"], frozenset())
    await d._fix_tick(later)
    assert not _only(w)["live_at"], "a reading from before it landed"
    d._factory_unlive = (later, frozenset())
    await d._fix_tick(later)
    assert _only(w)["live_at"] == later and not _only(w)["result"]


@pytest.mark.asyncio
@pytest.mark.parametrize("expect", [None, 0, 100, True, "40"])
async def test_it_says_how_much_shorter_before_it_starts(lane, expect):
    ok, detail = await _start(lane, expect_percent=expect)
    assert not ok and "expect_percent" in detail


@pytest.mark.asyncio
async def test_giving_up_after_a_red_check_still_counts_as_a_failure(lane):
    w, d = lane, lane.d
    for _ in range(2):
        w.results = ["exit 1"]
        await _start(w)
        await _land(w)
        rec = _only(w)
        assert rec["stage"] == "working" and rec["failed"]
        # Stopped during the next check, which says `person`.
        await d._fix_end(rec["id"], "person", "it was stopped")
        w.clock[0] += 60
    ok, detail = await _start(w)
    assert not ok and detail == ff.MISSED_REFUSAL
