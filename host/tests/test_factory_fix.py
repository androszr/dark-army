"""The Delivery Agent's repair rules (`factory_fix.py`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from dark_army_daemon import factory_fix as ff
from dark_army_daemon.fast_track import Change

REPO = Path(__file__).resolve().parents[2]
NOW = 2_000_000.0
OK = "host/dark_army_daemon/run_health.py"


def _rec(**kw):
    return ff.read_record({"id": "fix-00000001", "stage": "landed", **kw})


def test_every_protected_file_named_whole_exists():
    """A rule for a file that moved protects nothing."""
    names = {str(p.relative_to(REPO)).lower() for folder in
             ("host/dark_army_daemon", "host/dark_army_menubar", "host/tests",
              "tools", "docs", ".claude/skills/buildidea", ".claude")
             for p in (REPO / folder).iterdir()}
    names |= {p.name.lower() for p in REPO.iterdir()} | {
        "host/" + p.name.lower() for p in (REPO / "host").iterdir()}
    gone = [r for r in ff._NEVER + ff._ASK_FIRST if not r.endswith("/")
            and r not in names and r != ".claude/settings.local.json"]
    assert gone == []
    # It settles what a run's reviews cover, as gate.sh does.
    assert ff.never(".claude/skills/buildidea/inherited.py")
    # What says a release may go.
    assert ff.never("tools/full_run.py")
    # What says a test may go and pay for nothing.
    assert ff.never("tools/flaky_list.py")


@pytest.mark.parametrize("path", [
    "CLAUDE.md", "claude.MD", "tools/landing_check.py", "tools/other_mac.py",
    "host/tests/guard_tier.py", "host/tests/conftest.py",
    "host/dark_army_daemon/factory_fix.py", "docs/delivery-lead-brief.md",
    "host/dark_army_daemon/api_server.py", "host/dark_army_daemon/ptyhost.py",
    "host/dark_army_daemon/relay_ws.py", ".dark-army/merge-check.sh",
    "docs/decisions/0006.md", "host/dark_army_menubar/kill_switch.py",
    "/etc/passwd", "../x.py", "a//b.py", "a\\b.py", "", "~/x"])
def test_no_answer_opens_these(path):
    assert ff.never(path)
    _files, refusal, _yes = ff.declared([path or " "])
    assert refusal


def test_ask_first_files_need_a_yes_and_the_rest_do_not():
    assert ff.declared(["tools/suite_lock.py"]) == (
        ("tools/suite_lock.py",), "", True)
    assert ff.declared([OK]) == ((OK,), "", False)
    assert ff.declared([])[1] and ff.declared("x")[1]
    assert ff.declared([OK] * 11)[1] == ff.FILES_REFUSAL


def test_the_whole_diff_is_judged():
    assert ff.judge([Change(OK, added=("x = 1",))], [OK]).ok
    assert not ff.judge(None).ok and not ff.judge([]).ok
    assert ff.judge([Change("tools/suite_lock.py")]).code == "area"
    assert ff.judge([Change("tools/suite_lock.py")],
                    ["tools/suite_lock.py"]).ok
    assert ff.judge([Change(OK, added=("x",) * 601)], [OK]).code == "size"
    many = [f"docs/m{i}.md" for i in range(11)]
    assert ff.judge([Change(m) for m in many], many).code == "size"
    assert ff.judge([Change(OK, added=("x = 1",))]).code == "area", "not named"


def test_every_file_that_holds_its_switch_is_protected():
    """Else a fix could make the person's own switch anybody's."""
    holders = [p for folder in ("host/dark_army_daemon", "host/dark_army_menubar",
                                "panel/Sources/BobPanel", "ios/BobPhone")
               for p in (REPO / folder).rglob("*")
               if p.suffix in (".py", ".swift")
               and "factory_fixes" in p.read_text(encoding="utf-8")]
    assert len(holders) > 5
    assert [p.name for p in holders
            if not ff.never(str(p.relative_to(REPO)))] == []


@pytest.mark.parametrize("path", [
    "host/dark_army_daemon/srp.py", "host/dark_army_daemon/session_store.py",
    "host/dark_army_daemon/a_new_module.py", "ios/BobPhone/SRP.swift",
    "host/dark_army_daemon/subprocess_env.py", "host/requirements.txt",
    "tools/phone_test_guard.py", "tools/ci_phone_gate.py", "tools/deploy_suites.py",
    "docs/transport-contract.md", "host/tests/data/swift_pin_baseline.json", "docs/caf\u00e9.md"])
def test_product_code_is_protected_unless_it_is_named(path):
    assert ff.never(path)


def test_a_fix_that_did_not_land_says_a_fixed_sentence():
    rec = _rec(stage="ended", code="tests", words="the log is /Users/x/y.log",
               title="Fix /Users/x/tools/a.py from 4f2a9c1d8")
    row = ff.shown([rec])[0]
    assert row["line"] == "Not landed: the tests failed"
    assert "/" not in row["title"] and "4f2a9c1d8" not in row["title"]


def test_a_guard_test_is_never_edited():
    for name in ("tools/suite_budget.py", "host/tests/budget/budget.json",
                 "host/tests/budget_watch.py"):
        assert ff.never(name), name
    guard = ff.guard_tests(REPO)
    assert "test_claude_md_size.py" in guard
    change = [Change("host/tests/test_claude_md_size.py", added=("x",))]
    assert ff.judge(change, guarded=guard).code == "area"
    plain = [Change("host/tests/test_zz_plain.py", added=("x",))]
    assert ff.judge(plain, guarded=guard).ok
    assert ff.judge(plain, guarded=None).code == "area", "unreadable refuses"
    assert ff.guard_tests("/nowhere") is None


def test_the_lane_is_shut_until_switched_on_and_takes_one_at_a_time():
    assert ff.start_refusal([], NOW, landing=False) == ff.OFF_REFUSAL
    assert ff.start_refusal([], NOW, landing=True) == ""
    for stage in ff.OPEN_STAGES:
        assert "still open" in ff.start_refusal(
            [_rec(stage=stage)], NOW, landing=True)


def test_three_hand_ins_a_day_count_failed_ones_and_retries():
    rec = _rec(stage="ended", tried=NOW - 10, attempts=3, ended_at=NOW)
    assert ff.start_refusal([rec], NOW, landing=True) == ff.DAY_REFUSAL
    assert ff.tries([rec], NOW + ff.DAY_SECONDS) == 0


def test_two_misses_in_a_row_stop_it_until_it_is_set_going():
    old = NOW - 3 * ff.DAY_SECONDS
    miss = [_rec(id=f"fix-0000000{i}", stage="taken_back", tried=old,
                 attempts=1, ended_at=old + i) for i in range(2)]
    assert ff.start_refusal(miss, NOW, landing=True) == ff.MISSED_REFUSAL
    assert ff.start_refusal(miss, NOW, landing=True, resumed_at=NOW) == ""
    off = [{**m, "stage": "ended", "code": "person"} for m in miss]
    assert ff.start_refusal(off, NOW, landing=True) == "", "a stop is no failure"
    good = _rec(stage="landed", tried=old, attempts=1, ended_at=old + 9)
    assert ff.start_refusal([*miss, good], NOW, landing=True) == ""


def test_the_persons_yes_is_needed_for_two_weeks():
    assert ff.persons_yes(0.0, NOW), "a lost record asks again"
    assert ff.persons_yes(NOW - 13 * ff.DAY_SECONDS, NOW)
    assert not ff.persons_yes(NOW - 14 * ff.DAY_SECONDS, NOW)
    assert ff.persons_yes(NOW + 99, NOW)


@pytest.mark.parametrize("before,after,said", [
    ({"wait": 100}, {"wait": 50}, "better"),
    ({"wait": 100}, {"wait": 90}, "same"),
    ({"wait": 100}, {"wait": 120}, "worse"),
    ({"wait": 100, "red": 0.1}, {"wait": 10, "red": 0.3}, "worse"),
    ({"wait": 0}, {"wait": 10}, "unknown")])
def test_only_a_real_difference_counts(before, after, said):
    assert ff.result(before, after)[0] == said


def test_a_turn_that_proved_nothing_is_not_red():
    got = ff.sample([{"code": 0, "wait_s": 10}, {"code": 76, "wait_s": 30},
                     {"code": 1, "wait_s": 20}])
    assert got == {"n": 3, "wait": 20.0, "red": 0.5}


def test_a_damaged_record_reads_as_nothing():
    for data in (None, [], {"fixes": "x", "history": 3}, {"fixes": [1, {}]}):
        got = ff.read_file(data)
        assert got["fixes"] == {} and got["first_on"] == 0.0
    state = ff.read_file({"fixes": [_rec(title="A")], "first_on": 5, "pace": {
        "day": "2026-12-28", "lines": ["a"], "say": ["b"],
        "told": {"/r": {"at": 5, "middle": 9, "owner": "lead"}},
        "cards": [{"id": "c", "root": "/r", "at": 5, "check_s": 1, "runs": 1,
                   "mid_s": 1, "merge_s": 0}]}})
    assert state["pace"]["told"]["/r"]["middle"] == 9.0
    assert state["pace"]["cards"][0]["id"] == "c"
    assert ff.read_file(ff.dump_file(state)) == state
    damaged = ff.read_file({"pace": {"cards": [1, {}], "told": [1],
                                     "lines": 3}})["pace"]
    assert damaged == ff.read_file(None)["pace"]


def test_what_the_clients_draw_holds_no_path_or_commit():
    rec = _rec(title="A", path="/p", commit="a" * 40, station="tests",
               result="better", wait_before=600, wait_after=60)
    assert ff.shown([rec]) == [{
        "id": "fix-00000001", "title": "A", "station": "Waiting for tests",
        "line": "It helped: 10 min before, 1 min after"}]
