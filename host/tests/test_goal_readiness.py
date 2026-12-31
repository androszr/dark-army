# host/tests/test_goal_readiness.py
"""The readiness score a goal card shows (`readiness.py`,
`docs/goal-readiness.md`, `plans/2026-12-06-goal-readiness-score.md`).

What must hold: the seven items compose into one line every client draws
verbatim; a low score warns and never gates; measuring runs nothing from the
project and never publishes the remote's address; the per-frame decoration
only reads the cache; opening a goal card re-measures its project.
"""
import ast
import asyncio
import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import dispatch
from dark_army_daemon import enrollment
from dark_army_daemon import merges
from dark_army_daemon import paths
from dark_army_daemon import readiness
from dark_army_daemon import work_record
from dark_army_daemon import worktrees
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

SRC = Path(readiness.__file__)


# ── the pure module ────────────────────────────────────────────────────


def _all(state=readiness.PASS, **over):
    items = {key: (state, "") for key in readiness.KEYS}
    items.update(over)
    return items


def test_parse_test_gate_finds_a_filled_row():
    text = ("| Key | Value |\n|---|---|\n"
            "| `test_gate` | `pnpm test` |\n| `lint_gate` | `ruff` |\n")
    assert readiness.parse_test_gate(text) == "pnpm test"


@pytest.mark.parametrize("text", [
    "| `test_gate` | `<your test command>` |\n",
    "| `test_gate` | `{{TEST}}` |\n",
    "| `test_gate` | pnpm test |\n",
    "| `lint_gate` | `ruff` |\n",
])
def test_parse_test_gate_ignores_an_unfilled_row(text):
    assert readiness.parse_test_gate(text) == ""
    assert readiness.parse_test_gate(None) == ""


def test_parse_test_gate_reads_only_the_first_two_hundred_lines():
    text = "\n" * readiness.CONTEXT_LINES + "| `test_gate` | `make test` |\n"
    assert readiness.parse_test_gate(text) == ""


def test_last_check_outcome_takes_the_newest_settled_merge():
    old_bad = {"merge_state": "checks_failed", "updated_at": 1}
    new_good = {"merge_state": "merged", "updated_at": 5,
                "merge_note": "Merged."}
    assert readiness.last_check_outcome([new_good, old_bad]) == "passed"
    assert readiness.last_check_outcome([old_bad, new_good]) == "passed"
    new_bad = {"merge_state": "checks_failed", "updated_at": 9}
    assert readiness.last_check_outcome([new_good, new_bad, old_bad]) \
        == "failed"
    unchecked = {"merge_state": "merged", "updated_at": 11,
                 "merge_note": "Merged." + merges.MERGED_UNCHECKED_NOTE}
    assert readiness.last_check_outcome([new_bad, unchecked]) == "unchecked"
    assert readiness.last_check_outcome(
        [{"merge_state": "conflict", "updated_at": 3}, {}]) == ""
    assert readiness.last_check_outcome(None) == ""


def test_the_unchecked_mark_is_in_the_merge_notes_own_words():
    assert readiness.UNCHECKED_MARK in merges.MERGED_UNCHECKED_NOTE


def test_compose_with_everything_passing():
    summary = readiness.compose(_all(), "/r", 5.0)
    assert summary["line"] == "READY 7 of 7"
    assert summary["warn"] is False
    assert "missing" not in summary["line"]
    assert [i["key"] for i in summary["items"]] == list(readiness.KEYS)


def test_compose_names_every_missing_item():
    summary = readiness.compose(_all(
        knowledge=(readiness.MISSING, "No notes yet"),
        setup=(readiness.MISSING, "No setup script"),
        merge_check=(readiness.FAIL, "words")), "/r")
    assert summary["line"] == (
        "READY 4 of 7 · missing: worktree setup script, merge check, "
        "knowledge notes")
    for item in summary["items"]:
        if item["state"] != readiness.PASS:
            assert item["fix"], item
        else:
            assert item["fix"] == ""
    assert summary["warn"] is True


def test_compose_optional_items_lower_the_score_without_warning():
    summary = readiness.compose(_all(
        knowledge=(readiness.MISSING, ""), setup=(readiness.MISSING, ""),
        remote=(readiness.MISSING, ""), pack=(readiness.MISSING, "")))
    assert summary["line"].startswith("READY 3 of 7 · missing:")
    assert summary["warn"] is False


@pytest.mark.parametrize("key", readiness.WARN_KEYS[:1])
def test_compose_a_main_line_item_missing_warns(key):
    assert readiness.compose(_all(**{key: (readiness.MISSING, "")}))["warn"]


def test_compose_leaves_a_not_applicable_item_out():
    summary = readiness.compose(_all(pack=(readiness.NOT_APPLICABLE, "")))
    assert summary["total"] == 6
    assert summary["line"] == "READY 6 of 6"
    assert "pack" not in [i["key"] for i in summary["items"]]


def test_compose_reads_an_absent_item_as_unknown_never_a_pass():
    summary = readiness.compose({})
    assert summary["score"] == 0 and summary["warn"] is True
    assert all(i["state"] == readiness.UNKNOWN and i["fix"]
               for i in summary["items"])


def test_every_fix_is_a_short_sentence():
    for _key, _label, fixes in readiness.ITEMS:
        for words in fixes.values():
            assert 0 < len(words) <= readiness.MAX_FIX_CHARS, words


def test_the_dirty_rule_and_the_other_item_words():
    assert readiness.git_item(True, True, [], 10)[0] == readiness.PASS
    assert readiness.git_item(True, True, [], 11)[0] == readiness.MISSING
    assert readiness.git_item(True, True, ["MERGE_HEAD"], 0)[0] \
        == readiness.MISSING
    assert readiness.git_item(True, False, [], 0)[0] == readiness.MISSING
    assert readiness.git_item(False, None, None, None)[0] == readiness.MISSING
    assert readiness.git_item(True, True, None, 0)[0] == readiness.UNKNOWN
    assert readiness.tests_item("", False, "")[0] == readiness.MISSING
    assert readiness.tests_item("", True, "")[0] == readiness.PASS
    assert readiness.tests_item("make", False, "failed")[0] == readiness.FAIL
    assert "not yet seen run" in readiness.tests_item("make", False, "")[1]
    assert readiness.pack_item(None)[0] == readiness.MISSING
    assert readiness.pack_item({"last_result": "ok; could not write "
                                ".gitignore"})[0] == readiness.PASS
    assert readiness.pack_item({"last_result": "resync failed"})[0] \
        == readiness.FAIL
    assert readiness.pack_item({"last_result": "ok"})[1] == "Synced"
    kept = ("kept 1 changed file(s), the kit has another version: a.py "
            "(delete and re-sync to take it)")
    for tail in ("", "; pack files not committed: fatal: /Users/x/y is locked"):
        assert readiness.pack_item({"last_result": "ok; " + kept + tail}
                                   )[1] == "Synced; " + kept
    assert readiness.pack_item({"last_result": "ok; pack files not committed: "
                                "fatal: /Users/x/y is locked"})[1] == "Synced"


def test_same_ignores_checked_at():
    a = readiness.compose(_all(), "/r", 1.0)
    b = readiness.compose(_all(), "/r", 99.0)
    assert readiness.same(a, b)
    assert not readiness.same(a, readiness.compose(
        _all(start=(readiness.MISSING, "")), "/r", 1.0))


def test_the_module_is_stdlib_only_and_runs_nothing():
    tree = ast.parse(SRC.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(a.name.split(".")[0] != "subprocess"
                       and not a.name.startswith("dark_army")
                       for a in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0 and (node.module or "") != "subprocess"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id != "open"


# ── the daemon ─────────────────────────────────────────────────────────


def _git(root, *args):
    subprocess.run(["git", "-c", "user.email=t@e.invalid", "-c",
                    "user.name=t", *args], cwd=str(root), check=True,
                   capture_output=True)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    _git(root, "init", "-q")
    for name in ("a.txt", "b.txt"):
        (root / name).write_text("x\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "one")
    return Path(os.path.realpath(root))


@pytest.fixture
def d(tmp_path, project, monkeypatch):
    daemon = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    monkeypatch.setattr(enrollment, "enrolled_roots",
                        lambda: {str(project)})
    monkeypatch.setattr(enrollment, "snapshot", lambda: {
        "available": True,
        "enrolled": [{"root": str(project), "label": "proj"}]})

    async def publish():
        return None

    monkeypatch.setattr(daemon, "_publish_board", publish)
    try:
        yield daemon
    finally:
        store.close()


def _item(summary, key):
    return next(i for i in summary["items"] if i["key"] == key)


def _script(root, rel, mode):
    path = root / rel
    path.parent.mkdir(exist_ok=True)
    os.chmod(path.parent, 0o700)
    path.write_text("#!/bin/sh\ntrue\n")
    os.chmod(path, mode)
    return path


def test_measure_a_fresh_repo_has_no_remote_and_hides_the_address(d, project):
    summary = d._measure_readiness(str(project))
    # A remote is optional: none still passes, and says so.
    assert _item(summary, "remote")["state"] == readiness.PASS
    assert _item(summary, "remote")["detail"] == readiness.NO_REMOTE_DETAIL
    assert _item(summary, "start")["state"] == readiness.PASS
    assert _item(summary, "knowledge")["state"] == readiness.MISSING
    _git(project, "remote", "add", "origin",
         "https://u:secret@example.invalid/r.git")
    summary = d._measure_readiness(str(project))
    assert _item(summary, "remote")["state"] == readiness.PASS
    d._readiness_by_root = {str(project): {"summary": summary,
                                           "stale": False}}
    assert "secret" not in json.dumps(summary)
    assert "secret" not in json.dumps(d.enrollment_snapshot())
    assert "secret" not in json.dumps(d._build_board_state())


def test_measure_a_merge_check_passes_when_safe_and_fails_when_open(d, project):
    assert _item(d._measure_readiness(str(project)),
                 "merge_check")["state"] == readiness.MISSING
    script = _script(project, merges.MERGE_CHECK_SCRIPT, 0o700)
    summary = d._measure_readiness(str(project))
    assert _item(summary, "merge_check")["state"] == readiness.PASS
    assert _item(summary, "tests")["state"] == readiness.PASS
    os.chmod(script, 0o777)
    summary = d._measure_readiness(str(project))
    item = _item(summary, "merge_check")
    assert item["state"] == readiness.FAIL
    assert item["detail"].startswith("Dark Army will not run")
    assert summary["warn"] is True


def test_measure_runs_nothing_from_the_project(d, project, monkeypatch):
    _script(project, merges.MERGE_CHECK_SCRIPT, 0o700)
    _script(project, worktrees.SETUP_SCRIPT, 0o700)

    def boom(*a, **k):
        raise AssertionError("the project's own script was run")

    monkeypatch.setattr(d, "_exec_setup_script", boom, raising=False)
    seen = []
    real = d._git_blocking

    def watch(argv, root, **kw):
        seen.append(list(argv))
        return real(argv, root, **kw)

    monkeypatch.setattr(d, "_git_blocking", watch)
    summary = d._measure_readiness(str(project))
    assert _item(summary, "setup")["state"] == readiness.PASS
    assert seen
    head = work_record._git(str(project))
    assert all(argv[:len(head)] == head for argv in seen)


def test_measure_eleven_dirty_tracked_files_is_not_clean_enough(d, project):
    for n in range(11):
        (project / f"t{n}.txt").write_text("1\n")
    _git(project, "add", ".")
    _git(project, "commit", "-q", "-m", "more")
    for n in range(10):
        (project / f"t{n}.txt").write_text("2\n")
    assert _item(d._measure_readiness(str(project)),
                 "start")["state"] == readiness.PASS
    (project / "t10.txt").write_text("2\n")
    summary = d._measure_readiness(str(project))
    assert _item(summary, "start")["state"] == readiness.MISSING
    assert summary["warn"] is True
    (project / "untracked.txt").write_text("new\n")
    for n in range(11):
        _git(project, "checkout", "--", f"t{n}.txt")
    assert _item(d._measure_readiness(str(project)),
                 "start")["state"] == readiness.PASS


def test_measure_reads_the_test_command_and_the_last_merge(d, project):
    (project / "docs").mkdir()
    (project / "docs" / "context.md").write_text(
        "| `test_gate` | `pnpm test` |\n")
    summary = d._measure_readiness(str(project))
    assert _item(summary, "tests")["state"] == readiness.PASS
    assert "declared in docs/context.md" in _item(summary, "tests")["detail"]
    card, _ = d._board.create({"title": "c", "root": str(project) + "/"})
    d._board._conn.execute(
        "UPDATE cards SET merge_state='checks_failed', updated_at=? "
        "WHERE id=?", (time.time(), card["id"]))
    d._board._conn.commit()
    assert _item(d._measure_readiness(str(project)),
                 "tests")["state"] == readiness.FAIL


def test_the_card_filter_asks_once_per_folder_and_the_script_check_afresh(
        d, project, tmp_path, monkeypatch):
    elsewhere = str(tmp_path / "elsewhere")
    for i in range(6):
        d._board.create({"title": "c%d" % i, "root": elsewhere})
    resolved, memos = [], []
    resolve, check = dispatch._normalise_root, d._setup_script_file_check

    def checking(root, rel):
        memos.append(dispatch.snapshot_memo())
        return check(root, rel)

    monkeypatch.setattr(dispatch, "_normalise_root",
                        lambda root: resolved.append(root) or resolve(root))
    monkeypatch.setattr(d, "_setup_script_file_check", checking)
    d._measure_readiness(str(project))
    assert resolved.count(elsewhere) == 1
    # What decides whether a script may run is never a remembered folder.
    assert memos and set(memos) == {None}


@pytest.mark.asyncio
async def test_the_sweep_and_a_measurement_take_turns_and_a_press_waits_for_neither(
        d, project, monkeypatch):
    loop = asyncio.get_running_loop()
    # One worker: what is handed over first is done first.
    loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
    events, began, release = [], threading.Event(), threading.Event()

    def sweep(live_ids):
        events.append("sweep began")
        began.set()
        release.wait(10)
        d._running = False
        events.append("sweep ended")

    measure = d._measure_readiness

    def measuring(root):
        events.append("measure began")
        return measure(root)

    monkeypatch.setattr(daemon_mod, "SCRATCH_SWEEP_SECONDS", 0)
    monkeypatch.setattr(d, "_measure_readiness", measuring)
    d._scratch = SimpleNamespace(active=True, run_pass=sweep)
    d._running = True
    key = dispatch.normalise_root(str(project))
    sweeper = asyncio.create_task(d._scratch_sweeper())
    try:
        assert await loop.run_in_executor(None, began.wait, 10)
        measurement = asyncio.create_task(d._measure_readiness_task(key))
        await asyncio.sleep(0)
        # A mark that lands while it waits is older than the measurement.
        d._mark_readiness_stale(key)
        answer = await loop.run_in_executor(None, d.done_archive_cards)
        assert answer["available"] and events == ["sweep began"]
        release.set()
        await asyncio.wait_for(measurement, 10)
        await asyncio.wait_for(sweeper, 10)
    finally:
        release.set()
        d._scratch_pool().shutdown(wait=True)
    assert events == ["sweep began", "sweep ended", "measure began"]
    assert d._readiness_by_root[key]["stale"] is False


def test_measure_never_raises(d, project, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no")

    monkeypatch.setattr(d, "_git_blocking", boom)
    summary = d._measure_readiness(str(project))
    assert _item(summary, "start")["state"] == readiness.UNKNOWN
    assert _item(summary, "remote")["state"] == readiness.UNKNOWN


def _goal(project, column="backlog", **kw):
    card = {"id": "g1", "kind": "goal", "title": "Goal: X",
            "column_name": column, "plan_path": "", "session_id": "",
            "root": str(project)}
    card.update(kw)
    return card


def _seed(d, project, **over):
    d._readiness_by_root = {dispatch.normalise_root(str(project)): {
        "summary": readiness.compose(_all(**over), str(project), time.time()),
        "stale": False}}


def test_the_decoration_only_reads_the_cache(d, project, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("measured on the frame path")

    monkeypatch.setattr(d, "_measure_readiness", boom)
    goal = _goal(project)
    d._decorate_goal(goal, {}, [goal])
    assert "readiness" not in goal
    d._board.create({"title": "Goal: X", "kind": "goal",
                     "column_name": "backlog", "root": str(project)})
    state = d._build_board_state()
    assert all("readiness" not in c for c in state["cards"])


def test_backlog_goal_card_carries_readiness(d, project):
    _seed(d, project, knowledge=(readiness.MISSING, ""),
          setup=(readiness.MISSING, ""),
          remote=(readiness.PASS, ""), pack=(readiness.PASS, ""))
    # A trailing slash on the card's root still finds the entry.
    goal = _goal(project, root=str(project) + "/")
    d._decorate_goal(goal, {}, [goal])
    assert goal["readiness"]["line"].startswith("READY 5 of 7 · missing:")
    for item in goal["readiness"]["items"]:
        if item["state"] != readiness.PASS:
            assert item["fix"]
    for column in ("in_progress", "done"):
        other = _goal(project, column)
        d._decorate_goal(other, {}, [other])
        assert "readiness" not in other
    kid = {"id": "k", "goal_id": "g1", "root": str(project),
           "column_name": "backlog"}
    d._decorate_goal(kid, {"g1": _goal(project)}, [kid])
    assert "readiness" not in kid
    plain = {"id": "p", "kind": "", "root": str(project),
             "column_name": "backlog"}
    d._decorate_goal(plain, {}, [plain])
    assert "readiness" not in plain
    gcard, _ = d._board.create({"title": "Goal: X", "kind": "goal",
                                "column_name": "backlog",
                                "root": str(project)})
    state = d._build_board_state()
    mine = next(c for c in state["cards"] if c["id"] == gcard["id"])
    assert mine["readiness"]["line"].startswith("READY 5 of 7 · missing:")


def test_compose_names_every_missing_item_on_the_snapshot(d, project):
    _seed(d, project, start=(readiness.MISSING, ""), tests=(readiness.FAIL, ""))
    snap = d.enrollment_snapshot()["readiness"]
    assert snap["available"] is True
    (row,) = snap["roots"]
    assert row["line"].startswith("READY 5 of 7 · missing: clean starting")
    assert all(i["fix"] for i in row["items"] if i["state"] != "pass")


def test_the_snapshot_drops_a_root_that_left_enrolment(d, project):
    _seed(d, project)
    d._readiness_by_root["/gone"] = {
        "summary": readiness.compose(_all(), "/gone"), "stale": False}
    roots = d.enrollment_snapshot()["readiness"]["roots"]
    assert [r["root"] for r in roots] == [str(project)]
    d._readiness_by_root = {}
    assert d.enrollment_snapshot()["readiness"] == {"available": True,
                                                    "roots": []}


def test_opening_a_goal_card_marks_its_root_stale(d, project):
    from dark_army_daemon.api_server import ApiServer
    _seed(d, project)
    gcard, _ = d._board.create({"title": "Goal: X", "kind": "goal",
                                "column_name": "backlog",
                                "root": str(project)})
    plain, _ = d._board.create({"title": "plain", "root": str(project)})
    api = ApiServer.__new__(ApiServer)
    api._daemon = d
    key = dispatch.normalise_root(str(project))
    api._card_collect(plain["id"], with_plan=True, with_timeline=True)
    api._card_collect(gcard["id"], with_plan=True, with_timeline=False)
    assert d._readiness_by_root[key]["stale"] is False
    api._card_collect(gcard["id"], with_plan=True, with_timeline=True)
    assert d._readiness_by_root[key]["stale"] is True


def test_a_changed_pack_ledger_marks_every_entry_stale(d, project):
    _seed(d, project)
    d._consider_readiness([])
    key = dispatch.normalise_root(str(project))
    assert d._readiness_by_root[key]["stale"] is False
    assert d._readiness_want == ""
    paths.AGENT_PACK_PATH.parent.mkdir(parents=True, exist_ok=True)
    paths.AGENT_PACK_PATH.write_text("{}")
    d._consider_readiness([])
    assert d._readiness_by_root[key]["stale"] is True
    assert d._readiness_want == key


def test_consider_names_one_root_goal_roots_first(d, tmp_path, project,
                                                  monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    other = os.path.realpath(other)
    monkeypatch.setattr(enrollment, "enrolled_roots",
                        lambda: {other, str(project)})
    d._consider_readiness([])
    assert d._readiness_want == min(other, str(project))
    d._consider_readiness([_goal(project)])
    assert d._readiness_want == str(project)
    _seed(d, project)
    d._consider_readiness([_goal(project)])
    assert d._readiness_want == other


def test_an_old_measurement_is_taken_again(d, project):
    _seed(d, project)
    key = dispatch.normalise_root(str(project))
    d._consider_readiness([])
    assert d._readiness_want == ""
    old = dict(d._readiness_by_root[key]["summary"])
    old["checked_at"] = time.time() - readiness.TTL_SECONDS - 5
    d._readiness_by_root = {key: {"summary": old, "stale": False}}
    d._consider_readiness([])
    assert d._readiness_want == key


@pytest.mark.asyncio
async def test_the_flush_measures_once_and_publishes_only_a_change(
        d, project, monkeypatch):
    frames = []

    async def publish():
        frames.append(1)

    monkeypatch.setattr(d, "_publish_board", publish)
    key = dispatch.normalise_root(str(project))
    for expected in (1, 1):
        d._consider_readiness([])
        await d._flush_readiness()
        await d._readiness_task
        assert key in d._readiness_by_root
        assert len(frames) == expected
        d._mark_readiness_stale(str(project))
    assert d._readiness_by_root[key]["stale"] is True


def _warn_start_setup(d, project, monkeypatch):
    _seed(d, project, start=(readiness.MISSING, ""),
          merge_check=(readiness.MISSING, ""))
    assert d._readiness_by_root[dispatch.normalise_root(str(project))][
        "summary"]["warn"] is True
    d.board_dispatch_enabled = True
    d.board_launcher = "own"
    d.board_isolation_overrides = {dispatch.normalise_root(str(project)): False}
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(project)})
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: "/bin/claude")
    calls = []

    async def local(root, argv, name, **_kw):
        calls.append(root)
        return True, "agent", 4242

    monkeypatch.setattr(dispatch, "spawn_local", local)
    return calls


@pytest.mark.asyncio
async def test_a_low_score_never_blocks_a_start(d, project, monkeypatch):
    """The score is a warning: a warn summary in the cache changes nothing
    `dispatch_card` decides, and `dispatch.py` never mentions it."""
    assert "readiness" not in Path(dispatch.__file__).read_text()
    calls = _warn_start_setup(d, project, monkeypatch)
    card, detail = d._board.create({
        "title": "do the thing", "project": "bob", "root": str(project),
        "prompt": "go", "tool": "claude", "column_name": "backlog"})
    assert card is not None, detail
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert ok, detail
    assert calls


@pytest.mark.asyncio
async def test_a_low_score_never_blocks_a_goal_start(d, project, monkeypatch):
    """The goal card itself, in Backlog with a warn summary cached, starts."""
    calls = _warn_start_setup(d, project, monkeypatch)
    charter = project / "charter.md"
    charter.write_text(
        "# Goal: X\n\n- **Goal:** A working thing.\n"
        "- **Done when:** it works\n- **Deadline:** 2099-01-01\n"
        "- **Budget:** half\n")
    goal, detail = d._board.create({
        "title": "Goal: X", "kind": "goal", "project": "bob",
        "root": str(project), "tool": "claude", "column_name": "backlog",
        "plan_path": str(charter)})
    assert goal is not None, detail
    shown = dict(d._board.get(goal["id"]))
    d._decorate_goal(shown, {}, [shown])
    assert shown["readiness"]["warn"] is True
    ok, detail = await d.dispatch_card(goal["id"], allow_unplanned=True)
    assert ok, detail
    assert len(calls) == 1


# ── the repairs of dispatch 3 ──────────────────────────────────────────


def test_a_linked_context_file_pointing_outside_is_never_read(
        d, project, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "context.md").write_text("| `test_gate` | `OUTSIDE-CMD` |\n")
    (project / "docs").mkdir()
    (project / "docs" / "context.md").symlink_to(outside / "context.md")
    summary = d._measure_readiness(str(project))
    assert _item(summary, "tests")["state"] == readiness.MISSING
    assert "OUTSIDE-CMD" not in json.dumps(summary)
    # A linked docs/ folder too.
    (project / "docs" / "context.md").unlink()
    (project / "docs").rmdir()
    (project / "docs").symlink_to(outside)
    summary = d._measure_readiness(str(project))
    assert _item(summary, "tests")["state"] == readiness.MISSING
    assert "OUTSIDE-CMD" not in json.dumps(summary)


def test_the_declared_command_is_never_published(d, project):
    (project / "docs").mkdir()
    (project / "docs" / "context.md").write_text(
        "| `test_gate` | `TOKEN=hunter2 pytest` |\n")
    summary = d._measure_readiness(str(project))
    assert _item(summary, "tests")["state"] == readiness.PASS
    assert "hunter2" not in json.dumps(summary)
    assert "declared in docs/context.md" in _item(summary, "tests")["detail"]


def test_an_unsafe_merge_check_does_not_make_a_test_command(d, project):
    script = _script(project, merges.MERGE_CHECK_SCRIPT, 0o777)
    summary = d._measure_readiness(str(project))
    assert _item(summary, "merge_check")["state"] == readiness.FAIL
    assert _item(summary, "tests")["state"] == readiness.MISSING
    os.chmod(script, 0o700)
    assert _item(d._measure_readiness(str(project)),
                 "tests")["state"] == readiness.PASS


def test_the_clean_start_ignores_untracked_files_and_counts_a_rename_once(
        d, project):
    for n in range(10):
        (project / f"t{n}.txt").write_text("1\n")
    _git(project, "add", ".")
    _git(project, "commit", "-q", "-m", "more")
    # Ten renames: twenty paths, ten entries.
    for n in range(10):
        _git(project, "mv", f"t{n}.txt", f"r{n}.txt")
    for n in range(50):
        (project / f"untracked{n}.txt").write_text("x\n")
    summary = d._measure_readiness(str(project))
    assert _item(summary, "start")["state"] == readiness.PASS
    assert merges.count_status_entries(
        b"R  new\0old\0 M a\0?? u\0") == 2
    assert "--untracked-files=no" in merges.argv_status_tracked(str(project))


@pytest.mark.asyncio
async def test_a_mark_during_a_measurement_keeps_the_entry_stale(
        d, project, monkeypatch):
    key = dispatch.normalise_root(str(project))
    real = d._measure_readiness

    def slow(root):
        out = real(root)
        d._mark_readiness_stale(str(project))     # lands mid-measure
        return out

    monkeypatch.setattr(d, "_measure_readiness", slow)
    d._consider_readiness([])
    await d._flush_readiness()
    await d._readiness_task
    assert d._readiness_by_root[key]["stale"] is True
    monkeypatch.setattr(d, "_measure_readiness", real)
    d._consider_readiness([])
    assert d._readiness_want == key
    await d._flush_readiness()
    await d._readiness_task
    assert d._readiness_by_root[key]["stale"] is False


@pytest.mark.asyncio
async def test_a_pack_sync_during_a_measurement_keeps_every_entry_stale(
        d, project, tmp_path, monkeypatch):
    """The reconcile marks every entry stale on an executor thread when the
    agent kit's ledger changes; a measurement out at that moment must not
    write its older copy of the cache back over those marks."""
    key = dispatch.normalise_root(str(project))
    other = dispatch.normalise_root(str(tmp_path / "elsewhere"))
    old = readiness.compose(_all(), other, time.time())
    d._readiness_by_root = {other: {"summary": old, "stale": False}}
    d._readiness_stamps = None
    d._consider_readiness([])                 # records the file stamps
    real = d._measure_readiness
    real_roots = enrollment.enrolled_roots

    def slow(root):
        out = real(root)
        paths.AGENT_PACK_PATH.parent.mkdir(parents=True, exist_ok=True)
        paths.AGENT_PACK_PATH.write_text('{"synced": %d}' % time.time_ns())
        d._consider_readiness([])             # the pack sync lands mid-measure
        return out

    monkeypatch.setattr(d, "_measure_readiness", slow)
    monkeypatch.setattr(enrollment, "enrolled_roots",
                        lambda: set(real_roots()) | {other})
    d._readiness_want = key
    await d._flush_readiness()
    await d._readiness_task
    assert d._readiness_by_root[key]["stale"] is True
    assert d._readiness_by_root[other]["stale"] is True


def test_a_paused_goal_sits_in_prep_or_backlog(d, project):
    """Pause is dragging the goal out of In progress (`goals.py`), so a
    paused goal is in Backlog or Prep and already carries `readiness`."""
    _seed(d, project)
    for column in ("prep", "backlog"):
        goal = _goal(project, column)
        d._decorate_goal(goal, {}, [goal])
        assert "readiness" in goal


# ── the hard rules ride beside the score (`hard_rules.py`) ─────────────


def test_rules_ride_the_summary_without_changing_the_score():
    rules = {"total": 9, "enforced": 2, "judgment": 4, "prose_only": 3,
             "truncated": False, "line": "3 rules are only asked for"}
    plain = readiness.compose(_all(), "/r", 5.0)
    with_rules = readiness.compose(_all(), "/r", 5.0, rules)
    assert "rules" not in plain
    assert with_rules["rules"] == rules
    for key in ("score", "total", "warn", "line", "items"):
        assert with_rules[key] == plain[key]


def test_same_sees_a_changed_prose_only_count_but_not_checked_at():
    a = readiness.compose(_all(), "/r", 1.0, {"prose_only": 3})
    b = readiness.compose(_all(), "/r", 2.0, {"prose_only": 3})
    c = readiness.compose(_all(), "/r", 2.0, {"prose_only": 4})
    assert readiness.same(a, b)
    assert not readiness.same(a, c)


def test_dispatch_mentions_neither_readiness_nor_hard_rules():
    text = Path(dispatch.__file__).read_text()
    assert "readiness" not in text
    assert "hard_rules" not in text
