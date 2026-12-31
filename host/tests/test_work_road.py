"""The Dashboard's road: which stage is named slowest, what is counted, and
what never rides (`docs/fleet-map-contract.md`, *The road*)."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import daemon_work_road, deploys, merge_trip, work_road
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
    daemon._deploy_cache = {"/w/p": reading(cards=CARDS)}
    daemon._work_road_refresh()
    out = daemon.work_road_snapshot()
    assert out["available"] and out["projects"][0]["slow"] == "merge"
    assert out["projects"][0]["tests"]["ahead"] == 0
    assert out["projects"][0]["main"]["deploy"]["count"] == 1
    assert "/w/" not in json.dumps(out) and "://" not in json.dumps(out)


def reading(**over):
    base = {"root": "/w/p", "project": "p", "branch": "main", "remote": "origin",
            "remote_url": "https://host/r.git", "cards": [], "other": [], "more": 0,
            "offered": True, "reason": "", "read_failed": False}
    return (NOW, {**base, **over})


CARDS = [{"id": "x", "title": "X", "at": NOW - 9}]


@pytest.mark.parametrize("hit,note", [
    (None, "Not read yet"),
    ((NOW, None), "Not a git project"),
    (reading(read_failed=True, cards=CARDS), "Could not be read"),
    (reading(branch="", remote="", offered=False, reason="no"), "Not on a branch"),
    (reading(remote="", offered=False, reason="no"), "No remote set"),
    (reading(remote="", offered=False, reason="no", page="o/r", visibility="public"),
     "Public on o/r"),
    (reading(remote="", offered=False, reason="no", page="o/r", visibility="unset"),
     "On o/r"),
    (reading(offered=False, reason="on another branch"), "Not on its main branch"),
    (reading(offered=False, reason="on another branch", cards=CARDS, other=[1], more=3),
     "Not on its main branch"),
])
def test_a_reading_that_cannot_tell_is_never_a_zero(hit, note):
    out = work_road.outgoing(hit)
    assert (out["known"], out["note"], out["cards"]) == (False, note, [])
    assert (out["count"], out["other"], out["more"]) == (0, 0, 0)
    assert road(deploy=out)["main"]["deploy"] == out
    assert road()["main"]["deploy"]["note"] == "Not read yet"


def test_ready_for_deploy_lists_the_readings_cards_oldest_first():
    cards = [{"id": f"c{n}", "title": "t", "at": NOW - n} for n in range(119)]
    hit = reading(cards=[{"id": "unknown", "title": "t", "at": 0}] + cards, other=[1, 2])
    out = work_road.outgoing(hit, running=True)
    assert (out["known"], out["count"], out["other"], out["running"]) == (True, 120, 2, True)
    assert len(out["cards"]) == work_road.DEPLOY_ROW_CAP
    assert out["cards"][0]["id"] == "c118" and out["cards"][-1]["id"] != "unknown"
    plain, with_it = road(), road(deploy=out)
    assert plain["slow"] == with_it["slow"] == ""
    for key in ("landed", "finished", "cards"):
        assert plain["main"][key] == with_it["main"][key]
    nothing = work_road.outgoing(reading(offered=False, reason=deploys.NOTHING_REFUSAL))
    assert (nothing["known"], nothing["count"], nothing["note"]) == (True, 0, "")
    held = work_road.outgoing(reading(offered=False, reason="r", address_only=True))
    assert (held["known"], held["note"]) == (False, "The page may have work this folder lacks")


def test_a_closed_project_with_outgoing_cards_is_on_the_road(monkeypatch, tmp_path):
    from dark_army_daemon import enrollment, paths
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path)
    monkeypatch.setattr(enrollment, "_run_git", lambda *a, **k: (0, "", ""))
    daemon = _Daemon(0)
    daemon._deploy_cache = {"/w/shut": reading(project="shut", cards=CARDS),
                            "/w/idle": reading(project="idle"),
                            "/w/plain": (NOW, None)}
    daemon._work_road_refresh()
    roads = {r["project"]: r for r in daemon.work_road_snapshot()["projects"]}
    assert set(roads) == {"p", "shut"}
    assert roads["shut"]["main"]["deploy"]["count"] == 1
    assert roads["p"]["main"]["deploy"]["note"] == "Not read yet"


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


def test_a_lines_file_path_never_rides_and_the_sentence_still_reads():
    card = {"id": "c", "title": "T"}
    said = work_road.row(card, 1, "The merge checks failed (exit 1) — see /Users/x/.dark-army/m/x.log.")
    assert said["line"] == "The merge checks failed (exit 1)"


def test_a_damaged_record_is_read_as_nothing_and_stays_json():
    now = 1_000_000.0
    runs = [{"at": now - 5, "cwd": "/w/p", "ended": "own", "wait_s": bad}
            for bad in ("x", float("nan"), float("inf"), 600)]
    out = work_road.tests(runs, 0, {"since": float("inf")}, "/w/p", now)
    assert out["typical_min"] == 0
    json.dumps(out, allow_nan=False)
    assert daemon_work_road._alive(10 ** 20) is False


def test_an_unread_log_is_not_a_day_without_a_landing():
    now = 1_000_000.0
    done = [{"id": f"0000000{n}", "project": "p", "column_name": "done", "title": "t",
             "worktree_branch": "card/x", "done_at": now - 9 * 3600} for n in range(4)]
    for lines, slow in ((None, ""), ([], "merge")):
        road = work_road.compose("p", [], done, places={}, log_lines=lines, now=now)
        assert road["slow"] == slow


def test_a_stopped_merge_says_a_sentence_of_the_roads_own():
    note = "Conflicts in secret/file.py and /Users/x/a b.py"
    for state in ("conflict", "checks_failed", "blocked", "unsaved", "folder_dirty"):
        card = done(1, merge_state=state, merge_line=note)
        line = road([card], [card])["merge"]["cards"][0]["line"]
        assert line.endswith((".",)) and "secret" not in line and "/" not in line


def test_a_card_found_on_main_does_not_also_wait():
    out = road([], [done(1), done(2)], log_lines=log(1))
    assert (out["merge"]["count"], out["main"]["landed"]) == (1, 1)


def test_a_project_with_a_closed_window_keeps_its_pile(monkeypatch, tmp_path):
    from dark_army_daemon import enrollment, paths
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path)
    monkeypatch.setattr(enrollment, "_run_git", lambda *a, **k: (0, "", ""))
    daemon = _Daemon(0)
    daemon._board.done_since = lambda since, limit: [
        done(n, project="closed", root="/w/closed") for n in range(4)]
    daemon._work_road_refresh()
    roads = {r["project"]: r for r in daemon.work_road_snapshot()["projects"]}
    assert roads["closed"]["merge"]["count"] == 4


def test_cards_landed_together_all_count():
    out = road([], [done(1), done(2), done(3)],
               log_lines=[f"{int(NOW - 60)}\tLand two finished cards together: 00000001, 00000002"])
    assert (out["merge"]["count"], out["main"]["landed"]) == (1, 2)


def test_a_card_finished_again_after_it_landed_waits_again():
    again = done(1, hours=1)
    out = road([], [again], log_lines=[f"{int(NOW - 3 * HOUR)}\tMerge card/00000001: x"])
    assert (out["merge"]["count"], out["main"]["landed"]) == (1, 0)


def test_prep_leaves_out_scouts_and_goals_and_an_empty_queue_is_not_held():
    out = road([{"id": k, "project": "p", "column_name": "prep", "kind": k}
                for k in ("scout", "goal", "")], held="Paused")
    assert (out["prep"], out["queue"]["held"]) == (1, "")


def test_a_started_card_nobody_works_on_says_so_and_comes_last():
    out = road([{"id": "idle", "project": "p", "column_name": "in_progress",
                 "being_worked": False, "dispatched_at": 1},
                {"id": "busy", "project": "p", "column_name": "in_progress",
                 "being_worked": True, "dispatched_at": 2}])
    assert [(c["id"], bool(c["line"])) for c in out["building"]["cards"]] == [
        ("busy", False), ("idle", True)]


def test_a_quiet_line_is_never_named_slow():
    runs = [{"at": NOW - HOUR, "cwd": "/w/p", "wait_s": 1800, "ended": "gave_up"}]
    assert work_road.tests(runs, 0, None, "/w/p", NOW)["slow"] is False
    assert work_road.tests(runs, 1, None, "/w/p", NOW)["slow"] is True


@pytest.mark.slow
def test_the_projects_log_is_read_under_the_installed_apps_ascii_locale(tmp_path):
    """The bundled app has no UTF-8 locale: a "…" in a commit's title emptied
    the whole road there, while a terminal's tests stayed green."""
    env = {**os.environ, "HOME": str(tmp_path), "LC_ALL": "C",
           "PYTHONCOERCECLOCALE": "0", "PYTHONUTF8": "0",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty",
                    "-m", "Merge card/0123abcd: a cut title…"], check=True, env=env)
    code = ("import sys, time\n"
            "from dark_army_daemon.daemon_work_road import WorkRoadMixin\n"
            "lines = WorkRoadMixin()._main_log(sys.argv[1], time.time(),"
            " time.monotonic() + 60)\n"
            "sys.exit(0 if len(lines) == 1 and lines[0].endswith('title\\u2026') else 1)")
    ran = subprocess.run([sys.executable, "-c", code, str(repo)], env=env,
                         cwd=Path(__file__).resolve().parents[1],
                         capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr


def _building(**over):
    return {"id": "abcdef01" + "0" * 24, "project": "p", "column_name": "in_progress",
            "being_worked": True, "dispatched_at": 1, **over}


def test_a_slowed_card_under_building_says_so():
    out = road([_building()], slowed=frozenset({"abcdef01"}))
    assert [c["line"] for c in out["building"]["cards"]] == [work_road.SLOWED]
    assert work_road.SLOWED == "Slowed down while another card is tested for its merge"
    assert [c["line"] for c in road([_building()])["building"]["cards"]] == [""]


def test_nobody_working_on_it_goes_before_slowed():
    out = road([_building(being_worked=False)], slowed=frozenset({"abcdef01"}))
    assert out["building"]["cards"][0]["line"] == "Nobody is working on it now"


def test_the_daemon_reads_slowed_cards_from_a_living_helper(monkeypatch, tmp_path):
    from dark_army_daemon import paths
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path)
    record = tmp_path / "heavy-suite.lock.slowed"
    daemon = _Daemon(0)
    assert daemon._slowed_cards() == frozenset()
    body = {"pid": os.getpid(), "slowed": [[1, "s"]], "cards": ["abcdef01", 3, "x" * 99]}
    record.write_text(json.dumps(body))
    assert daemon._slowed_cards() == frozenset({"abcdef01"})
    record.write_text(json.dumps(dict(body, slowed=[])))
    assert daemon._slowed_cards() == frozenset()
    dead = subprocess.Popen(["true"])
    dead.wait()
    record.write_text(json.dumps(dict(body, pid=dead.pid)))
    assert daemon._slowed_cards() == frozenset()
    record.write_text("broken")
    assert daemon._slowed_cards() == frozenset()
