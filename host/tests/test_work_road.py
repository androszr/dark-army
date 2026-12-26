"""The Dashboard's road: which stage is named slowest, what is counted, and
what never rides (`docs/fleet-map-contract.md`, *The road*)."""

import json
import re
from pathlib import Path

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import merge_trip, work_road
from dark_army_daemon.daemon_work_road import WorkRoadMixin

ROOT = Path(__file__).resolve().parent.parent.parent
NOW = 2_000_000_000.0
HOUR = 3600.0


def done(n, hours=2.0, **over):
    return {"id": f"{n:08x}" + "0" * 24, "project": "p", "title": f"Card {n}",
            "column_name": "done", "worktree_branch": f"card/{n:08x}-x",
            "merge_state": "", "done_at": NOW - hours * HOUR, **over}


def queued(n, ready=True):
    return {"id": f"q{n}", "project": "p", "title": f"Queued {n}", "column_name": "backlog",
            "queue_state": "queued", "queue_place": n, "queue_ready": ready,
            "queued_at": NOW - HOUR, "queue_wait": "" if ready else 'Waits on: "x"'}


def log(*numbers):
    return [f"{NOW - HOUR:.0f}\tMerge card/{n:08x}: something" for n in numbers]


def road(cards=(), finished=(), **over):
    base = {"places": {"taken": 1, "places": 3}, "now": NOW}
    return work_road.compose("p", list(cards), list(finished), **{**base, **over})


def test_a_pile_that_holds_the_queue_is_named_and_says_so():
    out = road([queued(1)], [done(n) for n in range(5)], holds_queue=True, held="paused")
    assert out["slow"] == "merge"
    assert out["line"].startswith("5 finished cards wait to reach main.")
    assert "no queued card starts by itself" in out["line"]


def test_a_pile_is_slow_by_hours_to_clear_not_by_size_alone():
    fast = [done(n, merge_state="merged") for n in range(100, 124)]
    assert road(finished=[done(n) for n in range(4)] + fast,
                log_lines=log(*range(100, 124)))["slow"] == ""
    slow = road(finished=[done(n) for n in range(4)] + fast[:4],
                log_lines=log(*range(100, 104)))
    assert (slow["slow"], slow["merge"]["hours"]) == ("merge", 24)


def test_with_nothing_landed_only_an_old_pile_is_slow():
    assert road(finished=[done(n, 1) for n in range(3)])["slow"] == ""
    assert road(finished=[done(n, 5) for n in range(3)])["slow"] == "merge"
    assert road(finished=[done(n, 50) for n in range(2)])["slow"] == ""


def test_stopped_merges_then_tests_then_a_full_building_are_named():
    line = {"ahead": 6, "typical_min": 17, "slow": True, "line": "A run usually waits 17 min"}
    cards = [queued(n) for n in range(3)]
    full = {"taken": 3, "places": 3}
    assert road(cards, paused="Merges keep stopping", test_line=line, places=full)["slow"] == "queue"
    tests = road(cards, test_line=line, places=full)
    assert (tests["slow"], tests["line"]) == (
        "tests", "6 test runs wait in line. A run usually waits 17 min.")
    assert road(cards, places=full)["slow"] == "building"
    assert road(cards)["title"] == "Work is flowing"


def test_counts_leave_out_scouts_goals_other_projects_and_merged_cards():
    out = road([queued(1), queued(2, ready=False),
                {"id": "a", "project": "p", "column_name": "in_progress", "title": "A"},
                {"id": "g", "project": "p", "column_name": "in_progress", "kind": "goal"},
                {"id": "o", "project": "other", "column_name": "prep"}],
               [done(1), done(2, kind="scout"), done(3, merge_state="merged"),
                done(4, worktree_branch=""), done(5, project="other")],
               log_lines=log(3, 2))
    assert (out["queue"]["count"], out["queue"]["ready"], out["prep"]) == (2, 1, 0)
    assert [c["id"] for c in out["building"]["cards"]] == ["a"]
    assert out["merge"]["count"] == 1
    # By hand or by Dark Army, and a card worked on straight in the project.
    assert (out["main"]["landed"], out["main"]["finished"]) == (2, 3)
    assert out["queue"]["cards"][1]["line"] == 'Waits on: "x"'


def test_a_stage_lists_at_most_twenty_and_counts_all():
    out = road(finished=[done(n) for n in range(30)])
    assert (out["merge"]["count"], len(out["merge"]["cards"])) == (30, work_road.ROW_CAP)


def test_the_test_line_shows_only_where_its_runs_came_from():
    runs = [{"at": NOW - HOUR, "cwd": "/w/p/.worktrees/card-1/host", "wait_s": 1200, "ended": "own"},
            {"at": NOW - 50 * HOUR, "cwd": "/w/p", "wait_s": 1, "ended": "own"}]
    mine = work_road.tests(runs, 2, {"since": 5}, "/w/p", NOW)
    assert (mine["typical_min"], mine["slow"], mine["ahead"]) == (20, True, 2)
    assert work_road.tests(runs, 2, None, "/w/pp", NOW) is None
    assert work_road.tests(runs, 2, None, "/w/other", NOW) is None


class _Store:
    def done_since(self, since, limit):
        return [done(n) for n in range(6)]


class _Daemon(WorkRoadMixin):
    def __init__(self, waiting):
        self._board = _Store()
        self._waiting = waiting
        self._board_state = {"cards": [queued(1)], "queue_lines": [
            {"project": "p", "root": "/w/p", "taken": 0, "places": 3}]}

    def _auto_start_hold(self, root):
        return "held"

    def _waiting_to_merge(self, root):
        return self._waiting


def test_the_daemon_composes_it_and_no_path_rides(monkeypatch, tmp_path):
    from dark_army_daemon import enrollment, paths
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path)
    monkeypatch.setattr(enrollment, "_run_git", lambda *a, **k: (0, "", ""))
    (tmp_path / "suite-runs.jsonl").write_text(json.dumps(
        {"at": __import__("time").time(), "cwd": "/w/p", "wait_s": 0, "ended": "own"}) + "\nnot json\n")
    daemon = _Daemon(merge_trip.WAITING_MOST + 1)
    assert daemon.work_road_snapshot() == {"available": False, "projects": []}
    daemon._work_road_refresh()
    out = daemon.work_road_snapshot()
    assert out["available"] and out["projects"][0]["slow"] == "merge"
    assert out["projects"][0]["tests"]["ahead"] == 0
    assert "/w/" not in json.dumps(out)


def test_a_failure_keeps_the_last_answer():
    daemon = _Daemon(0)
    daemon._work_road = {"available": True, "projects": []}
    daemon._board_state = {"cards": [], "queue_lines": 3}
    daemon._work_road_refresh()
    assert daemon.work_road_snapshot()["available"] is True


def test_the_section_rides_every_door_and_the_phones_delta():
    assert "work_road" in api_mod._OMITTABLE_SECTIONS
    assert "work_road" not in api_mod._LOOPBACK_ONLY_SECTIONS


def test_both_apps_read_it_with_one_rule_file():
    for name, start in (("WorkRoad.swift", "enum WorkRoad {"),
                        ("WorkRoadView.swift", "struct WorkRoadView: View {")):
        mac, phone = [(ROOT / where / name).read_text().split(start, 1)[1]
                      for where in ("panel/Sources/BobPanel", "ios/BobPhone")]
        assert mac == phone, name
    assert re.search(r'case workRoad = "work_road"', (ROOT / "ios/BobPhone/Models.swift").read_text())
    assert re.search(r'case workRoad = "work_road"',
                     (ROOT / "panel/Sources/BobPanel/Models.swift").read_text())
