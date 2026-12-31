"""The scratch sweep (`scratch_sweep.py`): a finished session's scratch folder
is cleared once the session is really gone, a folder nobody owns once nothing
has touched it for 12 hours, and nothing else ever.

Every case runs over fake roots under `tmp_path` —
``Roots(claude=tmp_path/"claude-501", tmp=tmp_path/"tmp")`` — with a stubbed
`owner_alive`, a stubbed `held` scan, a `live_ids` lambda and a fixed clock;
trees are aged with `os.utime`. The real `/private/tmp/claude-<uid>` is never
reached: `default_roots()` is None under pytest, which is itself pinned here.
"""
import asyncio
import contextlib
import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path

import psutil
import pytest

from dark_army_daemon import scratch_sweep as sw
from dark_army_daemon.scratch_sweep import Roots, ScratchSweeper

#: The real process look, for the one test that needs it: every other daemon
#: here reads an empty table.
_REAL_CLAUDE_PROCESSES = getattr(sw, "claude_processes", None)

NOW = time.time()
MIN = 60
HOUR = 3600


def _sid() -> str:
    return str(uuid.uuid4())


@pytest.fixture(autouse=True)
def _no_real_session_list(monkeypatch, tmp_path):
    """A real daemon here reads the running-session lists, searches the
    transcripts and looks at the process table: never the real ones."""
    from dark_army_daemon import session_registry, session_stats
    monkeypatch.setattr(session_stats, "CLAUDE_PROJECTS_DIR",
                        tmp_path / "default" / "projects")
    monkeypatch.setattr(session_registry, "SESSIONS_DIR",
                        tmp_path / "default" / "sessions")
    monkeypatch.setattr(sw, "claude_processes",
                        lambda commands=frozenset(): {}, raising=False)


@pytest.fixture
def roots(tmp_path):
    r = Roots(claude=tmp_path / "claude-501", tmp=tmp_path / "tmp")
    r.claude.mkdir()
    r.tmp.mkdir()
    return r


def _age(path: Path, seconds_ago: float) -> None:
    """Set the mtime of `path` and everything under it (links not followed)."""
    when = NOW - seconds_ago
    if path.is_dir() and not path.is_symlink():
        for dirpath, dirnames, filenames in os.walk(path, topdown=False):
            for name in filenames + dirnames:
                os.utime(os.path.join(dirpath, name), (when, when),
                         follow_symlinks=False)
    os.utime(path, (when, when), follow_symlinks=False)


def _tree(folder: Path, seconds_ago: float = None, child: str = "dd") -> Path:
    """A folder holding a small build tree, optionally aged."""
    (folder / child / "Build").mkdir(parents=True)
    (folder / child / "Build" / "out.o").write_bytes(b"x" * 2048)
    if seconds_ago is not None:
        _age(folder, seconds_ago)
    return folder


def _record(path: str) -> str:
    return json.dumps({"type": "attachment", "attachment": {
        "type": "environment", "snapshot": {"scratchpadDirectory": path}}})


def _transcript(tmp_path: Path, *paths: str, filler: int = 0) -> Path:
    t = tmp_path / ("t-%s.jsonl" % uuid.uuid4().hex[:8])
    lines = [json.dumps({"type": "user", "message": "hi"})]
    for p in paths:
        lines.append(_record(p))
    if filler:
        lines.insert(1, json.dumps({"type": "assistant", "pad": "y" * filler}))
    t.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return t


class _Alive:
    def __init__(self, alive=False):
        self.alive = alive
        self.asked = []

    def __call__(self, pid, provider=None):
        self.asked.append((pid, provider))
        return self.alive


def _sweeper(roots, alive=False, held=frozenset(), resolve=None, clock=None,
             **kw):
    owner = alive if callable(alive) else _Alive(alive)
    return ScratchSweeper(
        roots, owner_alive=owner,
        held=(held if callable(held) else (lambda: held)),
        clock=clock or (lambda: NOW),
        resolve=resolve or (lambda sid: ""), **kw)


def _no_live():
    return frozenset()


# ── the end path ────────────────────────────────────────────────────────────


def test_an_ended_session_folder_is_gone_after_one_pass(roots):
    """The success criterion on the end path: a session that really ended
    leaves no build copies behind."""
    sid = _sid()
    folder = _tree(roots.claude / "-Users-me-proj" / sid / "scratchpad", None).parent
    _age(folder, 10 * MIN)
    s = _sweeper(roots)
    s.note_ended(sid, 4242, "claude", "", "ended")
    removed = s.run_pass(_no_live)
    assert not folder.exists()
    assert [(p, why) for p, why, _ in removed] == [(str(folder), "session ended")]
    assert removed[0][2] >= 2048
    assert s.pending() == []


def test_the_newer_layout_is_tied_through_the_transcript(roots, tmp_path):
    sid = _sid()
    s_folder = _tree(roots.claude / "s" / "123" / "scratchpad").parent
    _age(s_folder, 10 * MIN)
    t = _transcript(tmp_path, str(s_folder / "scratchpad"))
    s = _sweeper(roots)
    s.note_ended(sid, None, "", str(t), "closed")
    s.run_pass(_no_live)
    assert not s_folder.exists()


def test_the_last_record_wins_and_one_past_the_first_megabyte_is_found(tmp_path):
    t = _transcript(tmp_path, "/private/tmp/claude-501/s/1/scratchpad",
                    "/private/tmp/claude-501/s/2/scratchpad", filler=1_200_000)
    value, offset = sw.scratch_from_transcript(str(t))
    assert value == "/private/tmp/claude-501/s/2/scratchpad"
    assert offset == t.stat().st_size
    # Incremental: a record appended later is found from the stored offset.
    with open(t, "a", encoding="utf-8") as f:
        f.write(_record("/private/tmp/claude-501/s/3/scratchpad") + "\n")
        f.write('{"partial": ')                       # held back, not consumed
    value, offset2 = sw.scratch_from_transcript(str(t), offset)
    assert value == "/private/tmp/claude-501/s/3/scratchpad"
    assert offset2 < t.stat().st_size


def test_a_live_owner_keeps_it_pending_until_it_dies(roots):
    sid = _sid()
    folder = _tree(roots.claude / "proj" / sid, 10 * MIN)
    owner = _Alive(True)
    s = _sweeper(roots, alive=owner)
    s.note_ended(sid, 4242, "claude", "", "ended")
    assert s.run_pass(_no_live) == []
    assert folder.exists()
    assert len(s.pending()) == 1
    owner.alive = False
    s.run_pass(_no_live)
    assert not folder.exists()
    assert s.pending() == []
    assert owner.asked[0] == (4242, "claude")


def test_a_folder_younger_than_the_settle_window_is_kept(roots):
    sid = _sid()
    folder = _tree(roots.claude / "proj" / sid, sw.SETTLE_SECONDS - 30)
    s = _sweeper(roots)
    s.note_ended(sid, None, "claude", "", "ended")
    assert s.run_pass(_no_live) == []
    assert folder.exists()
    assert len(s.pending()) == 1          # still waiting to settle


@pytest.mark.parametrize("inside", ["dd", "dd/Build/out.o"])
def test_a_held_cwd_or_open_file_keeps_it(roots, inside):
    sid = _sid()
    folder = _tree(roots.claude / "proj" / sid, 10 * MIN)
    held = frozenset({os.path.realpath(folder / inside)})
    s = _sweeper(roots, held=held)
    s.note_ended(sid, None, "claude", "", "ended")
    assert s.run_pass(_no_live) == []
    assert folder.exists()


def test_a_failed_process_scan_removes_nothing(roots):
    sid = _sid()
    ended = _tree(roots.claude / "proj" / sid, 10 * MIN)
    orphan = _tree(roots.tmp / "da-dd-old", 13 * HOUR)
    s = _sweeper(roots, held=lambda: None)
    s.note_ended(sid, None, "claude", "", "ended")
    assert s.run_pass(_no_live) == []
    assert ended.exists() and orphan.exists()
    assert len(s.pending()) == 1


def test_a_live_sid_is_kept_on_the_end_path(roots):
    sid = _sid()
    folder = _tree(roots.claude / "proj" / sid, 13 * HOUR)
    s = _sweeper(roots)
    s.note_ended(sid, None, "claude", "", "ended")
    assert s.run_pass(lambda: frozenset({sid})) == []
    assert folder.exists()


def test_a_live_sid_is_kept_on_the_orphan_path_at_any_age(roots):
    sid = _sid()
    folder = _tree(roots.claude / "proj" / sid, 30 * 24 * HOUR)
    s = _sweeper(roots)
    assert s.run_pass(lambda: frozenset({sid})) == []
    assert folder.exists()


def test_a_live_sessions_transcript_named_scratch_is_kept(roots, tmp_path):
    live = _sid()
    s_folder = _tree(roots.claude / "s" / "77" / "scratchpad").parent
    _age(s_folder, 13 * HOUR)
    t = _transcript(tmp_path, str(s_folder / "scratchpad"))
    s = _sweeper(roots, resolve={live: str(t)}.get)
    assert s.run_pass(lambda: frozenset({live})) == []
    assert s_folder.exists()


def test_a_slash_clear_successor_keeps_its_predecessors_scratch(roots, tmp_path):
    """The predecessor ended (its pid already gone) but the successor, live,
    names the same `s/<n>`: the live memo keeps it."""
    old, new = _sid(), _sid()
    s_folder = _tree(roots.claude / "s" / "88" / "scratchpad").parent
    _age(s_folder, 10 * MIN)
    t_old = _transcript(tmp_path, str(s_folder / "scratchpad"))
    t_new = _transcript(tmp_path, str(s_folder / "scratchpad"))
    s = _sweeper(roots, resolve={new: str(t_new)}.get)
    s.note_ended(old, None, "claude", str(t_old), "ended")
    assert s.run_pass(lambda: frozenset({new})) == []
    assert s_folder.exists()


def test_the_recheck_at_the_moment_of_deletion_sees_a_new_owner(roots):
    sid = _sid()
    folder = _tree(roots.claude / "proj" / sid, 10 * MIN)
    calls = []

    def live_ids():
        calls.append(1)
        return frozenset() if len(calls) == 1 else frozenset({sid})

    s = _sweeper(roots)
    s.note_ended(sid, None, "claude", "", "ended")
    assert s.run_pass(live_ids) == []
    assert folder.exists()
    assert len(calls) >= 2


def test_live_ids_raising_keeps_everything(roots):
    sid = _sid()
    ended = _tree(roots.claude / "proj" / sid, 10 * MIN)
    orphan = _tree(roots.tmp / "da-dd-old", 13 * HOUR)

    def broken():
        raise TimeoutError("the loop did not answer")

    s = _sweeper(roots)
    s.note_ended(sid, None, "claude", "", "ended")
    assert s.run_pass(broken) == []
    assert ended.exists() and orphan.exists()

    # And when only the re-check fails, the candidates still stay.
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) > 1:
            raise TimeoutError
        return frozenset()

    assert s.run_pass(flaky) == []
    assert ended.exists() and orphan.exists()


# ── the orphan path ─────────────────────────────────────────────────────────


def test_an_idle_orphan_is_gone_after_twelve_hours(roots):
    """The success criterion on the orphan path: leftovers nobody owns go
    once untouched for 12 hours."""
    a = _tree(roots.claude / "-Users-me-proj" / _sid(), sw.IDLE_SECONDS + 1)
    b = _tree(roots.claude / "s" / "502412703521", sw.IDLE_SECONDS + 1)
    c = _tree(roots.tmp / "da-dd-x", sw.IDLE_SECONDS + 1)
    s = _sweeper(roots)
    removed = s.run_pass(_no_live)
    assert not a.exists() and not b.exists() and not c.exists()
    assert sorted(p for p, _, _ in removed) == sorted(map(str, (a, b, c)))
    assert {why for _, why, _ in removed} == {"idle 12h"}


def test_an_orphan_short_of_twelve_hours_is_kept(roots):
    a = _tree(roots.claude / "proj" / _sid(), 11 * HOUR + 59 * MIN)
    b = _tree(roots.claude / "s" / "5", 11 * HOUR + 59 * MIN)
    c = _tree(roots.tmp / "da-dd-y", 11 * HOUR + 59 * MIN)
    assert _sweeper(roots).run_pass(_no_live) == []
    assert a.exists() and b.exists() and c.exists()


def test_one_fresh_file_deep_inside_an_old_tree_keeps_it(roots):
    folder = _tree(roots.claude / "proj" / _sid(), 13 * HOUR)
    deep = folder / "dd" / "Build" / "fresh.o"
    deep.write_bytes(b"new")
    _age(folder / "dd", 13 * HOUR)                  # the folders, not the file
    os.utime(deep, (NOW, NOW))
    os.utime(folder, (NOW - 13 * HOUR,) * 2)
    assert _sweeper(roots).run_pass(_no_live) == []
    assert deep.exists()


def test_a_symlinked_candidate_is_never_followed(roots, tmp_path):
    sentinel = tmp_path / "sentinel"
    (sentinel / "keep").mkdir(parents=True)
    (sentinel / "keep" / "file").write_text("precious")
    (roots.claude / "proj").mkdir()
    link = roots.claude / "proj" / _sid()
    link.symlink_to(sentinel, target_is_directory=True)
    loose = roots.tmp / "da-dd-link"
    loose.symlink_to(sentinel, target_is_directory=True)
    _age(sentinel, 13 * HOUR)
    os.utime(link, (NOW - 13 * HOUR,) * 2, follow_symlinks=False)
    s = _sweeper(roots)
    s.note_ended(link.name, None, "claude", "", "ended")
    assert s.run_pass(_no_live) == []
    assert (sentinel / "keep" / "file").read_text() == "precious"
    assert link.is_symlink() and loose.is_symlink()
    assert sw.remove(link, roots) == 0
    assert (sentinel / "keep" / "file").exists()


def test_a_symlink_inside_a_removed_tree_is_unlinked_not_followed(roots, tmp_path):
    sentinel = tmp_path / "outside"
    sentinel.mkdir()
    (sentinel / "file").write_text("precious")
    folder = _tree(roots.claude / "proj" / _sid())
    (folder / "dd" / "to-outside").symlink_to(sentinel, target_is_directory=True)
    (folder / "top-link").symlink_to(sentinel, target_is_directory=True)
    _age(folder, 13 * HOUR)
    _sweeper(roots).run_pass(_no_live)
    assert not folder.exists()
    assert (sentinel / "file").read_text() == "precious"


@pytest.mark.parametrize("claim", [
    "/Users/x/scratchpad",
    "{claude}/../../etc/scratchpad",
    "{claude}/proj/{other}/scratchpad",
    "{claude}/proj/{sid}/scratchpad/deeper",
    "{claude}/proj/{sid}",
    "{claude}/a/b/{sid}/scratchpad",
    "{claude}/s/12x/scratchpad",
    "{claude}/s/../{sid}/scratchpad",
    "{claude}/scratchpad",
    "",
])
def test_owned_folder_names_only_the_two_shapes(roots, claim):
    sid = _sid()
    text = claim.format(claude=roots.claude, sid=sid, other=_sid())
    assert sw.owned_folder(text, sid, roots) is None


def test_owned_folder_answers_both_shapes(roots):
    sid = _sid()
    real = Path(os.path.realpath(roots.claude))
    assert (sw.owned_folder(str(roots.claude / "p" / sid / "scratchpad"), sid, roots)
            == real / "p" / sid)
    assert (sw.owned_folder(str(roots.claude / "s" / "42" / "scratchpad"), sid, roots)
            == real / "s" / "42")


@pytest.mark.parametrize("bad", ["*", "../x", "abc", "", "*/..",
                                 "ABCDEF01-2345-6789-abcd-ef0123456789",
                                 "3e4945c8-7a62-4dca-9b56-ec23824faa59\n"])
def test_session_folders_refuses_anything_but_a_session_id(roots, bad):
    (roots.claude / "proj" / "abc").mkdir(parents=True)
    assert sw.session_folders(bad, roots) == []


def test_a_tree_holding_a_worktrees_folder_is_skipped_and_logged(roots, caplog):
    folder = _tree(roots.claude / "proj" / _sid())
    (folder / "scratchpad" / ".worktrees" / "card").mkdir(parents=True)
    _age(folder, 13 * HOUR)
    with caplog.at_level(logging.INFO, logger="dark-army.scratch"):
        assert _sweeper(roots).run_pass(_no_live) == []
    assert folder.exists()
    assert any(".worktrees" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("name", ["da-ddx", "da-dd", "other", "da-d-dx"])
def test_near_miss_loose_names_are_never_candidates(roots, name):
    folder = _tree(roots.tmp / name, 13 * HOUR)
    assert _sweeper(roots).run_pass(_no_live) == []
    assert folder.exists()
    assert sw.remove(folder, roots) == 0
    assert folder.exists()


def test_a_fifo_at_the_transcript_path_answers_promptly(tmp_path):
    fifo = tmp_path / "t.jsonl"
    os.mkfifo(fifo)
    answer = []
    worker = threading.Thread(
        target=lambda: answer.append(sw.scratch_from_transcript(str(fifo))),
        daemon=True)
    worker.start()
    worker.join(timeout=30)
    assert not worker.is_alive()
    assert answer == [("", 0)]


def test_a_nul_or_missing_transcript_is_nothing(tmp_path):
    assert sw.scratch_from_transcript("/x\0y") == ("", 0)
    assert sw.scratch_from_transcript(str(tmp_path / "missing"), 7) == ("", 7)


# ── inertness, the queue, the stop flag, the memo ───────────────────────────


def test_default_roots_is_none_under_pytest():
    assert sw.default_roots() is None


def test_a_sweeper_without_roots_touches_nothing(roots):
    folder = _tree(roots.tmp / "da-dd-z", 13 * HOUR)
    asked = []
    s = ScratchSweeper(None, owner_alive=lambda *_: False,
                       held=lambda: asked.append("held") or frozenset())
    s.note_ended(_sid(), None, "claude", "", "ended")
    assert s.pending() == []
    assert s.run_pass(lambda: asked.append("live") or frozenset()) == []
    assert asked == []
    assert folder.exists()
    assert not s.active


@pytest.mark.parametrize("provider", ["codex", "grok"])
def test_codex_and_grok_ends_are_ignored(roots, provider):
    s = _sweeper(roots)
    s.note_ended(_sid(), 1, provider, "", "ended")
    assert s.pending() == []


def test_the_queue_is_bounded_and_ages_out(roots):
    t = [0.0]
    s = ScratchSweeper(roots, owner_alive=lambda *_: True, held=lambda: frozenset(),
                       clock=lambda: NOW, mono=lambda: t[0], resolve=lambda _: "")
    for _ in range(sw.MAX_PENDING + 10):
        s.note_ended(_sid(), 1, "claude", "", "ended")
    assert len(s.pending()) == sw.MAX_PENDING
    for e in s.pending():
        (roots.claude / "p" / e.sid).mkdir(parents=True, exist_ok=True)
    s.run_pass(_no_live)
    assert len(s.pending()) == sw.MAX_PENDING   # owner alive: all kept
    t[0] = sw.PENDING_MAX_SECONDS + 1
    s.run_pass(_no_live)
    assert s.pending() == []


def test_stop_mid_pass_leaves_the_remaining_candidates_untouched(roots):
    a = _tree(roots.tmp / "da-dd-a", 13 * HOUR)
    b = _tree(roots.tmp / "da-dd-b", 13 * HOUR)
    s = _sweeper(roots)
    calls = []

    def live_ids():
        calls.append(1)
        if len(calls) == 3:             # the re-check for the second candidate
            s.stop()
        return frozenset()

    removed = s.run_pass(live_ids)
    assert len(removed) == 1
    kept = a if a.exists() else b
    assert (kept / "dd" / "Build" / "out.o").exists()
    assert s.run_pass(_no_live) == []     # stopped for good


def test_a_young_orphan_is_not_rewalked_before_its_time(roots, monkeypatch):
    folder = _tree(roots.tmp / "da-dd-young", 1 * HOUR)
    walked = []
    real = sw.survey

    def counting(path, cutoff, stop=None):
        walked.append(str(path))
        return real(path, cutoff, stop)

    monkeypatch.setattr(sw, "survey", counting)
    clock = [NOW]
    s = _sweeper(roots, clock=lambda: clock[0])
    s.run_pass(_no_live)
    s.run_pass(_no_live)
    assert walked.count(str(folder)) == 1
    clock[0] = NOW + sw.IDLE_SECONDS            # past newest + 12 h
    s.run_pass(_no_live)
    assert walked.count(str(folder)) == 2
    assert not folder.exists()


def test_the_process_scan_answers_a_frozenset_holding_our_cwd():
    held = sw.held_paths()
    assert isinstance(held, frozenset)
    assert os.path.realpath(os.getcwd()) in held



def _unlistable():
    raise OSError("no process table")


def test_one_process_psutil_cannot_list_is_skipped_not_the_whole_scan(monkeypatch):
    """macOS psutil raises a bare RuntimeError (`proc_pidinfo(PROC_PIDLISTFDS)
    ... syscall failed`) for some processes; that one is skipped, its cwd kept,
    and the scan still answers."""
    uid = os.getuid()

    class _Proc:
        def __init__(self, cwd, files, boom=False):
            self._cwd, self._files, self._boom = cwd, files, boom

        def uids(self):
            return type("U", (), {"real": uid})()

        def cwd(self):
            return self._cwd

        def open_files(self):
            if self._boom:
                raise RuntimeError("proc_pidinfo(PROC_PIDLISTFDS) 2/2 syscall failed")
            return [type("F", (), {"path": p})() for p in self._files]

    procs = [_Proc("/odd", [], boom=True), _Proc("/fine", ["/fine/open.txt"])]
    monkeypatch.setattr(sw.process_table, "my_processes", lambda: iter(procs))
    held = sw.held_paths()
    assert held is not None
    assert os.path.realpath("/odd") in held
    assert os.path.realpath("/fine/open.txt") in held
    # The processes cannot be listed at all: nothing may be deleted.
    monkeypatch.setattr(sw.process_table, "my_processes", _unlistable)
    assert sw.held_paths() is None

# ── the daemon wiring ───────────────────────────────────────────────────────


class _Recorder:
    def __init__(self):
        self.ended = []
        self.active = False

    def note_ended(self, *args):
        self.ended.append(args)

    def stop(self):
        pass


def _daemon_with_state(sid):
    from dark_army_daemon.daemon import BobDaemon
    daemon = BobDaemon()
    daemon._scratch = _Recorder()
    daemon._session_states[sid] = {
        "state": "idle", "project": "p", "last_event": 0.0, "pid": 4242,
        "provider": "claude", "transcript_path": "/t/x.jsonl"}
    return daemon


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["ended", "stopped", "closed", "no process",
                                    "terminal closed"])
async def test_a_real_end_enqueues_the_session(reason):
    sid = _sid()
    daemon = _daemon_with_state(sid)
    daemon._forget_session(sid, reason)
    assert daemon._scratch.ended == [(sid, 4242, "claude", "/t/x.jsonl", reason)]


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["evicted", "cleared", "unenrolled", ""])
async def test_staleness_eviction_enqueues_nothing(reason):
    """`evicted` is wall-clock staleness: a session quiet inside a long build
    reaches it with its DerivedData still being written."""
    sid = _sid()
    daemon = _daemon_with_state(sid)
    daemon._forget_session(sid, reason)
    assert daemon._scratch.ended == []


@pytest.mark.asyncio
async def test_the_enqueue_does_no_filesystem_call(roots, monkeypatch):
    from dark_army_daemon.daemon import BobDaemon
    daemon = BobDaemon()
    daemon._scratch = _sweeper(roots)
    sid = _sid()
    state = {"pid": 9, "provider": "claude", "transcript_path": "/t/y.jsonl"}

    def boom(*_a, **_k):
        raise AssertionError("filesystem touched on the loop")

    with monkeypatch.context() as m:
        for name in ("stat", "lstat", "scandir", "listdir", "open"):
            m.setattr(os, name, boom)
        m.setattr(Path, "glob", boom)
        daemon._note_scratch_end(sid, state, "ended")
    assert [e.sid for e in daemon._scratch.pending()] == [sid]


def test_the_sweep_is_a_background_task_and_the_daemon_is_inert():
    from dark_army_daemon import daemon as daemon_mod
    assert "_scratch_task" in daemon_mod.BobDaemon._BACKGROUND_TASKS
    assert "evicted" not in daemon_mod.SCRATCH_END_REASONS
    assert "cleared" not in daemon_mod.SCRATCH_END_REASONS
    assert daemon_mod.BobDaemon()._scratch.active is False


# ── another account's folder, a swap mid-delete, deferral ───────────────────


def test_a_folder_another_account_owns_is_never_a_candidate(roots, monkeypatch):
    """/private/tmp is world-writable: a `da-dd-*` someone else planted is not
    ours to delete, whatever its age (every shape is held to the same rule)."""
    loose = _tree(roots.tmp / "da-dd-planted", 13 * HOUR)
    session = _tree(roots.claude / "proj" / _sid(), 13 * HOUR)
    monkeypatch.setattr(sw, "_uid", lambda: os.getuid() + 1)
    assert sw.orphan_candidates(roots) == []
    assert _sweeper(roots).run_pass(_no_live) == []
    assert sw.remove(loose, roots) == 0
    assert sw.remove(session, roots) == 0
    assert (loose / "dd" / "Build" / "out.o").exists()
    assert (session / "dd" / "Build" / "out.o").exists()


def test_a_top_swapped_for_a_link_mid_delete_cannot_aim_it_elsewhere(
        roots, tmp_path, monkeypatch):
    sentinel = tmp_path / "victim"
    (sentinel / "dd" / "Build").mkdir(parents=True)
    (sentinel / "dd" / "Build" / "precious").write_text("keep")
    (sentinel / "loose.txt").write_text("keep")
    folder = _tree(roots.tmp / "da-dd-swap", 13 * HOUR)
    (folder / "loose.txt").write_text("x")
    real_rmtree = sw.shutil.rmtree
    swapped = []

    def swap_then_rmtree(path, *args, **kwargs):
        if not swapped:
            os.rename(folder, tmp_path / "moved-away")
            folder.symlink_to(sentinel, target_is_directory=True)
            swapped.append(1)
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(sw.shutil, "rmtree", swap_then_rmtree)
    assert sw.remove(folder, roots, size=5) == 0
    assert swapped
    assert (sentinel / "dd" / "Build" / "precious").read_text() == "keep"
    assert (sentinel / "loose.txt").read_text() == "keep"
    assert folder.is_symlink()


def test_a_held_candidate_is_deferred_not_rewalked_every_pass(roots, monkeypatch):
    folder = _tree(roots.tmp / "da-dd-held", 13 * HOUR)
    walked = []
    real = sw.survey

    def counting(path, cutoff, stop=None):
        walked.append(str(path))
        return real(path, cutoff, stop)

    monkeypatch.setattr(sw, "survey", counting)
    clock = [NOW]
    held = frozenset({os.path.realpath(folder / "dd")})
    s = _sweeper(roots, held=held, clock=lambda: clock[0])
    assert s.run_pass(_no_live) == []
    assert s.run_pass(_no_live) == []
    assert walked.count(str(folder)) == 1
    clock[0] = NOW + sw.DEFER_SECONDS
    s.run_pass(_no_live)
    assert walked.count(str(folder)) == 2
    assert folder.exists()


def test_a_failed_remove_is_deferred_on_the_end_path_too(roots, monkeypatch):
    sid = _sid()
    folder = _tree(roots.claude / "proj" / sid, 10 * MIN)
    tries = []
    monkeypatch.setattr(sw, "remove", lambda *a, **k: tries.append(a[0]) or 0)
    clock = [NOW]
    s = _sweeper(roots, clock=lambda: clock[0])
    s.note_ended(sid, None, "claude", "", "ended")
    s.run_pass(_no_live)
    s.run_pass(_no_live)
    assert len(tries) == 1
    assert len(s.pending()) == 1          # still waiting, not forgotten
    clock[0] = NOW + sw.DEFER_SECONDS
    s.run_pass(_no_live)
    assert len(tries) == 2
    assert folder.exists()


# ── where the claude-<uid> folder lives ────────────────────────────────────
# Claude Code's CLAUDE_CODE_TMPDIR moves it; the daemon learns that from its
# own environment or from the env block of ~/.claude/settings.json.


def test_the_temp_dir_defaults_to_private_tmp(tmp_path):
    assert sw.claude_temp_dir({}, tmp_path / "absent.json") == Path("/private/tmp")


def test_the_temp_dir_follows_the_environment_first(tmp_path):
    moved, other = tmp_path / "moved", tmp_path / "other"
    moved.mkdir()
    other.mkdir()
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"env": {sw.TEMP_DIR_ENV: str(other)}}))
    got = sw.claude_temp_dir({sw.TEMP_DIR_ENV: str(moved)}, settings)
    assert got == Path(os.path.realpath(moved))


def test_the_temp_dir_follows_the_settings_env_block(tmp_path):
    moved = tmp_path / "moved"
    moved.mkdir()
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"env": {sw.TEMP_DIR_ENV: str(moved)}}))
    assert sw.claude_temp_dir({}, settings) == Path(os.path.realpath(moved))


@pytest.mark.parametrize("value", ["relative/dir", "/no/such/folder/anywhere", 7, ""])
def test_an_unusable_temp_dir_falls_back_to_the_default(tmp_path, value):
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"env": {sw.TEMP_DIR_ENV: value}}))
    assert sw.claude_temp_dir({}, settings) == Path("/private/tmp")


@pytest.mark.parametrize("body", ["{not json", "[1, 2]", '{"env": "x"}'])
def test_an_unreadable_settings_file_falls_back_to_the_default(tmp_path, body):
    settings = tmp_path / "settings.json"
    settings.write_text(body)
    assert sw.claude_temp_dir({}, settings) == Path("/private/tmp")


# ── a live session's folder, and work in progress ───────────────────────────
# The `test_guard_` cases fail on the sweep as it was before the account-aware
# resolver, the fail-closed rule and the worktree marker. Every keep also
# asserts that an ordinary leftover beside it went: a pass that keeps
# everything looks like a pass that works.

#: name -> (the quiet the pass asks for, how old the trees are)
_PASSES = {"timer": (sw.IDLE_SECONDS, 13 * HOUR),
           "press": (sw.SETTLE_SECONDS, 10 * MIN)}


def _numbered(roots, number: int, age: float) -> Path:
    folder = roots.claude / "s" / str(number)
    _tree(folder / "scratchpad")
    _age(folder, age)
    return folder


def _leftover(roots, age: float) -> Path:
    folder = roots.claude / "-Users-me-proj" / _sid()
    _tree(folder / "scratchpad")
    _age(folder, age)
    return folder


@pytest.mark.parametrize("how", ["timer", "press"])
def test_guard_no_record_keeps_every_numbered_folder(roots, how):
    idle, age = _PASSES[how]
    numbered = _numbered(roots, 7, age)
    old = _leftover(roots, age)
    loose = _tree(roots.tmp / "da-dd-x", age)
    sid = _sid()
    _sweeper(roots).run_pass(lambda: frozenset({sid}), idle_seconds=idle)
    assert numbered.exists()
    assert not old.exists() and not loose.exists()


def _account_daemon(monkeypatch, tmp_path, roots, age):
    """A real daemon with a second account whose transcript only is under that
    account's folder, and no `transcript_path` on the session."""
    from dark_army_daemon import session_stats
    from dark_army_daemon.daemon import BobDaemon
    second = tmp_path / "second"
    project = second / "projects" / "p"
    project.mkdir(parents=True)
    sid = _sid()
    own = _numbered(roots, 11, age)
    (project / (sid + ".jsonl")).write_text(
        _record(str(own / "scratchpad")) + "\n", encoding="utf-8")
    unclaimed = _numbered(roots, 12, age)
    search = session_stats.resolve_transcript
    default = tmp_path / "default" / "projects"
    monkeypatch.setattr(session_stats, "resolve_transcript",
                        lambda s, extra_dirs=(): search(s, default, extra_dirs))
    monkeypatch.setattr(session_stats, "_TRANSCRIPT_PATHS",
                        type(session_stats._TRANSCRIPT_PATHS)())
    monkeypatch.setattr(session_stats, "_TRANSCRIPT_MISSES",
                        type(session_stats._TRANSCRIPT_MISSES)())
    daemon = BobDaemon()
    daemon.launch_accounts = [{"name": "second", "config_dir": str(second)}]
    daemon._session_states[sid] = {
        "state": "idle", "project": "p", "last_event": time.time(),
        "pid": os.getpid(), "provider": "claude"}
    daemon._scratch.roots = roots
    daemon._scratch._held = lambda: frozenset()
    return daemon, own, unclaimed


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_guard_a_second_account_session_keeps_its_folder(
        monkeypatch, tmp_path, roots, how):
    from dark_army_daemon import daemon as daemon_mod
    daemon, own, unclaimed = _account_daemon(
        monkeypatch, tmp_path, roots, _PASSES[how][1])
    try:
        if how == "press":
            ok, words, _extra = await daemon.free_scratch_space()
            assert ok, words
        else:
            done = threading.Event()
            inner = daemon._scratch.run_pass

            def one_pass(*args, **kwargs):
                try:
                    return inner(*args, **kwargs)
                finally:
                    done.set()

            monkeypatch.setattr(daemon._scratch, "run_pass", one_pass)
            monkeypatch.setattr(daemon_mod, "SCRATCH_SWEEP_SECONDS", 0.01)
            daemon._running = True
            task = asyncio.create_task(daemon._scratch_sweeper())
            try:
                for _ in range(500):
                    if done.is_set():
                        break
                    await asyncio.sleep(0.01)
                assert done.is_set()
            finally:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        assert own.exists()
        assert not unclaimed.exists()
    finally:
        daemon._scratch_pool().shutdown(wait=True)


def _worktree_marker(folder: Path) -> Path:
    """A `.git` file deep inside `folder`'s build tree, beside an unsaved file,
    written by hand: what `git worktree add` leaves."""
    here = folder / "scratchpad" / "build" / "probe" / "tree"
    here.mkdir(parents=True)
    (here / ".git").write_text("gitdir: /Users/me/proj/.git/worktrees/tree\n")
    (here / "unsaved.py").write_text("work")
    return here / "unsaved.py"


@pytest.mark.parametrize("how", ["timer", "press"])
def test_guard_a_git_worktree_keeps_its_folder(roots, caplog, how):
    idle, age = _PASSES[how]
    kept = roots.claude / "-Users-me-proj" / _sid()
    unsaved = _worktree_marker(kept)
    _age(kept, age)
    old = _leftover(roots, age)
    with caplog.at_level(logging.INFO, logger="dark-army.scratch"):
        _sweeper(roots).run_pass(_no_live, idle_seconds=idle)
    assert unsaved.read_text() == "work"
    assert not old.exists()


def test_guard_a_worktree_keeps_an_ended_sessions_folder(roots):
    sid = _sid()
    kept = roots.claude / "-Users-me-proj" / sid
    unsaved = _worktree_marker(kept)
    _age(kept, 10 * MIN)
    old = _leftover(roots, 13 * HOUR)
    s = _sweeper(roots)
    s.note_ended(sid, None, "claude", "", "ended")
    s.run_pass(_no_live)
    assert unsaved.read_text() == "work"
    assert not old.exists()


def _long_transcript(tmp_path: Path, record_path: str, lines: int) -> Path:
    t = tmp_path / ("t-%s.jsonl" % uuid.uuid4().hex[:8])
    pad = json.dumps({"type": "assistant", "pad": "y" * 1000})
    t.write_text("\n".join([pad] * lines + [_record(record_path)]) + "\n",
                 encoding="utf-8")
    return t


def test_guard_a_half_read_record_keeps_the_numbered_folders(
        roots, tmp_path, monkeypatch):
    own = _numbered(roots, 3, 13 * HOUR)
    other = _numbered(roots, 4, 13 * HOUR)
    old = _leftover(roots, 13 * HOUR)
    t = _long_transcript(tmp_path, str(own / "scratchpad"), 10)
    monkeypatch.setattr(sw, "MAX_TRANSCRIPT_SCAN_BYTES", 2048)
    sid = _sid()
    _sweeper(roots, resolve=lambda _s: str(t)).run_pass(
        lambda: frozenset({sid}))
    assert own.exists() and other.exists()
    assert not old.exists()


# ── the rule for "placed", and its edges ────────────────────────────────────


def test_a_half_read_transcript_is_finished_on_later_passes(
        roots, tmp_path, monkeypatch):
    own = _numbered(roots, 3, 13 * HOUR)
    other = _numbered(roots, 4, 13 * HOUR)
    t = _long_transcript(tmp_path, str(own / "scratchpad"), 10)
    monkeypatch.setattr(sw, "MAX_TRANSCRIPT_SCAN_BYTES", 4096)
    sid = _sid()
    s = _sweeper(roots, resolve=lambda _s: str(t))
    for _ in range(6):
        s.run_pass(lambda: frozenset({sid}))
    assert own.exists()
    assert not other.exists()


@pytest.mark.parametrize("claim,held", [("elsewhere", False),
                                        ("unknown shape", True)])
def test_a_record_outside_the_numbered_tree_does_not_hold(
        roots, tmp_path, claim, held):
    other = _numbered(roots, 4, 13 * HOUR)
    path = (tmp_path / "elsewhere" / "scratchpad" if claim == "elsewhere"
            else roots.claude / "s" / "9" / "deeper" / "scratchpad")
    t = _transcript(tmp_path, str(path))
    sid = _sid()
    # An older-layout scratchpad does not excuse a record that names a folder
    # this build does not know.
    (roots.claude / "-Users-me-proj" / sid / "scratchpad").mkdir(parents=True)
    _sweeper(roots, resolve=lambda _s: str(t)).run_pass(
        lambda: frozenset({sid}))
    assert other.exists() is held


def test_no_record_holds_until_the_older_layout_scratchpad_exists(
        roots, tmp_path):
    other = _numbered(roots, 4, 13 * HOUR)
    t = _transcript(tmp_path)
    sid = _sid()
    s = _sweeper(roots, resolve=lambda _s: str(t))
    live = lambda: frozenset({sid})
    s.run_pass(live)
    assert other.exists()
    (roots.claude / "-Users-me-proj" / sid / "scratchpad").mkdir(parents=True)
    s.run_pass(live)
    assert not other.exists()


def test_needs_record_false_does_not_hold_and_raising_does(roots):
    def boom(_sid):
        raise RuntimeError("gone")

    sid = _sid()
    live = lambda: frozenset({sid})
    folder = _numbered(roots, 4, 13 * HOUR)
    _sweeper(roots, needs_record=boom).run_pass(live)
    assert folder.exists()
    _sweeper(roots, needs_record=lambda _s: False).run_pass(live)
    assert not folder.exists()


def test_the_daemon_says_which_sessions_can_have_a_record():
    from dark_army_daemon.agents_poll import AgentRecord
    from dark_army_daemon.daemon import BobDaemon
    daemon = BobDaemon()
    daemon._session_states.update({
        "codex-row": {"provider": "codex"}, "grok-row": {"provider": "grok"},
        "claude-row": {"provider": "claude"}, "bare-row": {}})
    daemon._agent_records.update({
        "idle-background": AgentRecord("idle-background", kind="background"),
        "running-background": AgentRecord("running-background",
                                          kind="background", pid=7),
        "interactive": AgentRecord("interactive", kind="interactive")})
    daemon._finished.update({
        "gone-codex": {"stub": {"provider": "codex"}},
        "gone-claude": {"stub": {"provider": "claude"}}})
    for sid in ("codex-row", "grok-row", "idle-background", "gone-codex"):
        assert daemon._scratch_needs_record(sid) is False, sid
    for sid in ("claude-row", "bare-row", "running-background", "interactive",
                "gone-claude", "nobody"):
        assert daemon._scratch_needs_record(sid) is True, sid


def test_a_new_transcript_path_is_read_and_its_folder_kept(roots, tmp_path):
    first = _numbered(roots, 3, 13 * HOUR)
    second = _numbered(roots, 4, 13 * HOUR)
    paths = [str(_transcript(tmp_path, str(first / "scratchpad")))]
    sid = _sid()
    s = _sweeper(roots, resolve=lambda _s: paths[0])
    live = lambda: frozenset({sid})
    s.run_pass(live)
    assert first.exists() and not second.exists()
    second = _numbered(roots, 4, 13 * HOUR)
    paths[0] = str(_transcript(tmp_path, str(second / "scratchpad")))
    s.run_pass(live)
    assert second.exists()


def test_a_git_link_is_protected(roots, tmp_path):
    kept = _leftover(roots, 13 * HOUR)
    (kept / "scratchpad" / ".git").symlink_to(tmp_path, target_is_directory=True)
    _age(kept, 13 * HOUR)
    old = _leftover(roots, 13 * HOUR)
    _sweeper(roots).run_pass(_no_live)
    assert kept.exists() and not old.exists()


def test_a_git_folder_is_not_protected(roots):
    checkout = _leftover(roots, 13 * HOUR)
    (checkout / "scratchpad" / "SourcePackages" / "checkouts" / "x"
     / ".git").mkdir(parents=True)
    _age(checkout, 13 * HOUR)
    _sweeper(roots).run_pass(_no_live)
    assert not checkout.exists()


def test_a_held_back_folder_is_logged_once_and_not_walked(
        roots, caplog, monkeypatch):
    numbered = _numbered(roots, 4, 13 * HOUR)
    walked = []
    real = sw.survey

    def counting(path, cutoff, stop=None, measure=False):
        walked.append(str(path))
        return real(path, cutoff, stop, measure)

    monkeypatch.setattr(sw, "survey", counting)
    sid = _sid()
    s = _sweeper(roots)
    live = lambda: frozenset({sid})

    def lines():
        return [r.getMessage() for r in caplog.records
                if "no scratchpad record" in r.getMessage()]

    with caplog.at_level(logging.INFO, logger="dark-army.scratch"):
        s.run_pass(live)
        s.run_pass(live)
        assert lines() == ["Scratch: kept 1 numbered folder(s): no scratchpad "
                           "record yet for live session(s) " + sid[:8]]
        assert str(numbered) not in walked
        # A press always says so.
        s.run_pass(live, idle_seconds=sw.SETTLE_SECONDS)
        assert len(lines()) == 2


# ── a running session Dark Army has forgotten ───────────────────────────────


FAKE_PID = 424242


def _process(monkeypatch, alive: bool) -> None:
    """The daemon's process check, stubbed before a daemon is built with it."""
    from dark_army_daemon import daemon as daemon_mod
    monkeypatch.setattr(daemon_mod, "_still_our_process",
                        lambda pid, provider=None: alive)


def _register(sessions: Path, sid: str, pid: int = FAKE_PID) -> Path:
    """Claude Code's own file for one running session."""
    sessions.mkdir(parents=True, exist_ok=True)
    path = sessions / ("%d.json" % pid)
    path.write_text(json.dumps({"pid": pid, "sessionId": sid}))
    return path


def _forget(daemon) -> str:
    """Put the daemon's one session through the real staleness eviction and
    let its tombstone expire: nothing in memory remembers it."""
    (sid,) = daemon._session_states
    daemon._session_states[sid]["pid"] = FAKE_PID
    daemon._session_states[sid]["last_event_monotonic"] = (
        time.monotonic() - daemon._session_staleness_timeout - 60)
    daemon._evict_stale_sessions()
    assert sid not in daemon._session_states
    daemon._finished.clear()
    return sid


async def _one_run(daemon, monkeypatch, how) -> int:
    """One timer pass through `_scratch_sweeper`, or one press. A press also
    checks that the report offered exactly what it freed. Answers how many
    folders went."""
    from dark_army_daemon import daemon as daemon_mod
    if how == "press":
        report = await daemon.scratch_space_report(fresh=True)
        ok, words, extra = await daemon.free_scratch_space()
        assert ok, words
        assert extra["freed_count"] == report["freeable_count"]
        assert extra["freed_bytes"] == report["freeable_bytes"]
        return extra["freed_count"]
    done = threading.Event()
    removed = []
    inner = daemon._scratch.run_pass

    def one_pass(*args, **kwargs):
        try:
            removed.extend(inner(*args, **kwargs))
        finally:
            done.set()
        return removed

    monkeypatch.setattr(daemon._scratch, "run_pass", one_pass)
    monkeypatch.setattr(daemon_mod, "SCRATCH_SWEEP_SECONDS", 0.01)
    daemon._running = True
    task = asyncio.create_task(daemon._scratch_sweeper())
    try:
        for _ in range(500):
            if done.is_set():
                break
            await asyncio.sleep(0.01)
        assert done.is_set()
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    return len(removed)


async def _forgotten_run(monkeypatch, tmp_path, roots, how, alive):
    """A second-account session, forgotten for silence, still on that
    account's list; answers its numbered folder, its per-session folder and
    the unclaimed numbered folder beside them."""
    _process(monkeypatch, alive)
    age = _PASSES[how][1]
    daemon, own, unclaimed = _account_daemon(monkeypatch, tmp_path, roots, age)
    try:
        sid = _forget(daemon)
        session = _tree(roots.claude / "-Users-me-proj" / sid / "scratchpad")
        _age(session.parent, age)
        _register(tmp_path / "second" / "sessions", sid)
        await _one_run(daemon, monkeypatch, how)
    finally:
        daemon._scratch_pool().shutdown(wait=True)
    return own, session.parent, unclaimed


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_forgotten_second_account_session_keeps_its_folder(
        monkeypatch, tmp_path, roots, how):
    own, session, unclaimed = await _forgotten_run(
        monkeypatch, tmp_path, roots, how, alive=True)
    assert own.exists() and session.exists()
    assert not unclaimed.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_a_dead_forgotten_session_loses_its_folder(
        monkeypatch, tmp_path, roots, how):
    own, session, unclaimed = await _forgotten_run(
        monkeypatch, tmp_path, roots, how, alive=False)
    assert not own.exists() and not session.exists()
    assert not unclaimed.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_forgotten_unreadable_list_keeps_every_leftover(
        monkeypatch, tmp_path, roots, how):
    _process(monkeypatch, True)
    age = _PASSES[how][1]
    daemon, own, unclaimed = _account_daemon(monkeypatch, tmp_path, roots, age)
    try:
        _forget(daemon)
        sessions = tmp_path / "second" / "sessions"
        sessions.mkdir()
        (sessions / "7.json").write_text('{"sessionId": "half')
        old = _leftover(roots, age)
        loose = _tree(roots.tmp / "da-dd-x", age)
        assert await _one_run(daemon, monkeypatch, how) == 0
        for folder in (own, unclaimed, old, loose):
            assert folder.exists(), folder
    finally:
        daemon._scratch_pool().shutdown(wait=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_forgotten_a_session_that_registers_during_a_pass_is_kept(
        monkeypatch, tmp_path, roots, how):
    """The lists are asked again before each delete."""
    _process(monkeypatch, True)
    age = _PASSES[how][1]
    daemon, own, unclaimed = _account_daemon(monkeypatch, tmp_path, roots, age)
    try:
        sid = _forget(daemon)
        session = _tree(roots.claude / "-Users-me-proj" / sid / "scratchpad")
        _age(session.parent, age)
        old = _leftover(roots, age)

        def held():
            # The candidates are gathered; the session appears only now.
            _register(tmp_path / "second" / "sessions", sid)
            return frozenset()

        daemon._scratch._held = held
        if how == "press":
            # Not `_one_run`: its report would be measured before the session
            # appears.
            ok, words, _extra = await daemon.free_scratch_space()
            assert ok, words
        else:
            await _one_run(daemon, monkeypatch, how)
        assert own.exists() and session.parent.exists()
        assert not old.exists()
    finally:
        daemon._scratch_pool().shutdown(wait=True)


def test_a_missing_session_list_does_not_hold(monkeypatch, tmp_path, roots):
    from dark_army_daemon.daemon import BobDaemon
    daemon = BobDaemon()
    daemon.launch_accounts = [{"name": "second",
                               "config_dir": str(tmp_path / "nowhere")}]
    daemon._scratch.roots = roots
    daemon._scratch._held = lambda: frozenset()
    old = _leftover(roots, 13 * HOUR)
    daemon._scratch.run_pass(_no_live)
    assert not old.exists()


def _lists(complete=True, reason="", entries=()):
    from dark_army_daemon.session_registry import RegistryReading
    return lambda: RegistryReading(tuple(entries), complete, reason)


def test_an_incomplete_list_keeps_even_a_session_seen_to_end(roots, caplog):
    """The ended session's folder may be shared with a running session the
    short list does not show, so it waits too and stays pending."""
    sid = _sid()
    ended = _leftover(roots, 10 * MIN)
    ended = ended.rename(ended.parent / sid)
    orphan = _leftover(roots, 13 * HOUR)
    s = _sweeper(roots, running=_lists(False, "a file could not be read"))
    s.note_ended(sid, None, "claude", "", "ended")

    def lines():
        return [r.getMessage() for r in caplog.records
                if "running-session list" in r.getMessage()]

    with caplog.at_level(logging.INFO, logger="dark-army.scratch"):
        s.run_pass(_no_live)
        s.run_pass(_no_live)
        assert len(lines()) == 1 and str(roots.claude) not in lines()[0]
        s.run_pass(_no_live, idle_seconds=sw.SETTLE_SECONDS)
        assert len(lines()) == 2
    assert ended.exists() and orphan.exists()
    assert [e.sid for e in s.pending()] == [sid]


def test_a_reading_that_raises_keeps_the_leftovers(roots):
    def boom():
        raise RuntimeError("boom")

    orphan = _leftover(roots, 13 * HOUR)
    s = _sweeper(roots, running=boom)
    assert s.run_pass(_no_live) == [] and orphan.exists()
    assert s.report(_no_live).freeable_count == 0


def test_a_running_id_nothing_can_be_matched_to_keeps_the_leftovers(roots):
    from dark_army_daemon.session_registry import RegistryEntry
    orphan = _leftover(roots, 13 * HOUR)
    s = _sweeper(roots, alive=True, running=_lists(
        entries=[RegistryEntry(session_id="not-a-uuid", pid=5)]))
    assert s.run_pass(_no_live) == [] and orphan.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("record", ["missing", "unknown shape"])
@pytest.mark.parametrize("when", ["before the pass", "during the pass"])
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_forgotten_listed_session_holds_beside_a_pidless_roster_row(
        monkeypatch, tmp_path, roots, how, when, record):
    """The roster says no process, the account's list says a live one: the
    list wins, and an unplaced session holds the numbered folders."""
    from dark_army_daemon.agents_poll import AgentRecord
    _process(monkeypatch, True)
    age = _PASSES[how][1]
    daemon, own, unclaimed = _account_daemon(monkeypatch, tmp_path, roots, age)
    try:
        sid = _forget(daemon)
        daemon._agent_records[sid] = AgentRecord(sid, kind="background")
        (transcript,) = (tmp_path / "second" / "projects" / "p").iterdir()
        if record == "missing":
            transcript.unlink()
        else:
            transcript.write_text(
                _record(str(roots.claude / "s" / "11" / "new" / "layout"))
                + "\n", encoding="utf-8")
        old = _leftover(roots, age)
        sessions = tmp_path / "second" / "sessions"
        if when == "before the pass":
            _register(sessions, sid)
            await _one_run(daemon, monkeypatch, how)
        else:
            def held():
                _register(sessions, sid)
                return frozenset()

            daemon._scratch._held = held
            if how == "press":
                ok, words, _extra = await daemon.free_scratch_space()
                assert ok, words
            else:
                await _one_run(daemon, monkeypatch, how)
        assert own.exists() and unclaimed.exists()
        assert not old.exists()
    finally:
        daemon._scratch_pool().shutdown(wait=True)


# ── two records under one id, and the end path ──────────────────────────────


def _older_record(monkeypatch, tmp_path, roots, sid, age):
    """A second, older transcript for `sid` in the default account, naming its
    own numbered folder and already remembered by `resolve_transcript`."""
    from dark_army_daemon import session_stats
    folder = _numbered(roots, 10, age)
    project = tmp_path / "default" / "projects" / "p"
    project.mkdir(parents=True)
    path = project / (sid + ".jsonl")
    path.write_text(_record(str(folder / "scratchpad")) + "\n",
                    encoding="utf-8")
    os.utime(path, (NOW - HOUR, NOW - HOUR))
    session_stats._TRANSCRIPT_PATHS[sid] = str(path)
    return folder


async def _two_records_run(monkeypatch, tmp_path, roots, how, alive):
    _process(monkeypatch, alive)
    age = _PASSES[how][1]
    daemon, current, unclaimed = _account_daemon(
        monkeypatch, tmp_path, roots, age)
    try:
        (sid,) = daemon._session_states
        older = _older_record(monkeypatch, tmp_path, roots, sid, age)
        _forget(daemon)
        _register(tmp_path / "second" / "sessions", sid)
        await _one_run(daemon, monkeypatch, how)
    finally:
        daemon._scratch_pool().shutdown(wait=True)
    return older, current, unclaimed


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_two_records_keep_the_current_folder(
        monkeypatch, tmp_path, roots, how):
    older, current, unclaimed = await _two_records_run(
        monkeypatch, tmp_path, roots, how, alive=True)
    assert current.exists() and older.exists()
    assert not unclaimed.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_two_records_of_a_dead_session_lose_both_folders(
        monkeypatch, tmp_path, roots, how):
    older, current, unclaimed = await _two_records_run(
        monkeypatch, tmp_path, roots, how, alive=False)
    assert not current.exists() and not older.exists()
    assert not unclaimed.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_two_records_unreadable_projects_folder_removes_nothing(
        monkeypatch, tmp_path, roots, how):
    _process(monkeypatch, True)
    age = _PASSES[how][1]
    daemon, own, unclaimed = _account_daemon(monkeypatch, tmp_path, roots, age)
    projects = tmp_path / "second" / "projects"
    try:
        old = _leftover(roots, age)
        loose = _tree(roots.tmp / "da-dd-x", age)
        projects.chmod(0)
        assert await _one_run(daemon, monkeypatch, how) == 0
        for folder in (own, unclaimed, old, loose):
            assert folder.exists(), folder
    finally:
        projects.chmod(0o700)
        daemon._scratch_pool().shutdown(wait=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_two_records_one_naming_nothing_holds_the_numbered_folders(
        monkeypatch, tmp_path, roots, how):
    _process(monkeypatch, True)
    age = _PASSES[how][1]
    daemon, own, unclaimed = _account_daemon(monkeypatch, tmp_path, roots, age)
    try:
        (sid,) = daemon._session_states
        second = tmp_path / "default" / "projects" / "q"
        second.mkdir(parents=True)
        (second / (sid + ".jsonl")).write_text('{"type": "user"}\n')
        old = _leftover(roots, age)
        await _one_run(daemon, monkeypatch, how)
        assert own.exists() and unclaimed.exists()
        assert not old.exists()
    finally:
        daemon._scratch_pool().shutdown(wait=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_two_records_one_appearing_during_a_pass_keeps_its_folder(
        monkeypatch, tmp_path, roots, how):
    _process(monkeypatch, True)
    age = _PASSES[how][1]
    daemon, own, unclaimed = _account_daemon(monkeypatch, tmp_path, roots, age)
    try:
        (sid,) = daemon._session_states
        (later,) = (tmp_path / "second" / "projects" / "p").iterdir()
        text = later.read_text()
        later.unlink()
        older = _older_record(monkeypatch, tmp_path, roots, sid, age)
        old = _leftover(roots, age)

        def held():
            # The candidates are gathered; the second record appears only now.
            later.write_text(text)
            return frozenset()

        daemon._scratch._held = held
        if how == "press":
            # Not `_one_run`: its report would be measured before the record
            # appears.
            ok, words, _extra = await daemon.free_scratch_space()
            assert ok, words
        else:
            await _one_run(daemon, monkeypatch, how)
        assert own.exists() and older.exists()
        assert not old.exists()
    finally:
        daemon._scratch_pool().shutdown(wait=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["two_records", "unplaced", "lists_unreadable"])
@pytest.mark.parametrize("how", ["timer", "press"])
async def test_end_path_keeps_a_running_sessions_folder(
        monkeypatch, tmp_path, roots, how, why):
    """Session A ended; running session B's record names the same numbered
    folder. It stays, and A stays pending, until B has closed."""
    _process(monkeypatch, True)
    age = _PASSES[how][1]
    daemon, shared, _unclaimed = _account_daemon(
        monkeypatch, tmp_path, roots, age)
    try:
        (running,) = daemon._session_states
        (transcript,) = (tmp_path / "second" / "projects" / "p").iterdir()
        record = _record(str(shared / "scratchpad")) + "\n"
        ended = _sid()
        theirs = tmp_path / ("a-%s.jsonl" % ended)
        theirs.write_text(record, encoding="utf-8")
        daemon._scratch.note_ended(ended, None, "claude", str(theirs), "ended")
        damaged = tmp_path / "second" / "sessions" / "7.json"
        if why == "two_records":
            _older_record(monkeypatch, tmp_path, roots, running, age)
        elif why == "unplaced":
            pad = json.dumps({"type": "assistant", "pad": "y" * 1000})
            transcript.write_text("\n".join([pad] * 8) + "\n" + record,
                                  encoding="utf-8")
            monkeypatch.setattr(sw, "MAX_TRANSCRIPT_SCAN_BYTES", 2048)
        else:
            # B is known only through a list that does not parse.
            daemon._session_states.clear()
            damaged.parent.mkdir()
            damaged.write_text('{"sessionId": "half')
        old = _leftover(roots, age)
        await _one_run(daemon, monkeypatch, how)
        assert shared.exists()
        assert [e.sid for e in daemon._scratch.pending()] == [ended]
        assert old.exists() is (why == "lists_unreadable")
        daemon._session_states.clear()
        if damaged.exists():
            damaged.unlink()
        await _one_run(daemon, monkeypatch, how)
        assert not shared.exists()
        assert daemon._scratch.pending() == []
    finally:
        daemon._scratch_pool().shutdown(wait=True)


def test_find_transcripts_answers_every_record_and_says_when_short(tmp_path):
    from dark_army_daemon.session_stats import find_transcripts
    sid = _sid()
    for account in ("a", "b"):
        (tmp_path / account / "p").mkdir(parents=True)
        (tmp_path / account / "p" / (sid + ".jsonl")).write_text("")
    dirs = [tmp_path / "a", tmp_path / "b", tmp_path / "missing"]
    found, complete = find_transcripts([sid, _sid()], dirs)
    assert complete
    assert sorted(found) == [sid] and len(found[sid]) == 2
    (tmp_path / "b").chmod(0)
    try:
        found, complete = find_transcripts([sid], dirs)
    finally:
        (tmp_path / "b").chmod(0o700)
    assert not complete and len(found[sid]) == 1


def _projects(tmp_path, count):
    root = tmp_path / "projects"
    folders = [root / ("p%d" % i) for i in range(count)]
    for folder in folders:
        folder.mkdir(parents=True)
    return root, folders


def test_the_checks_before_a_delete_do_not_scale_with_projects_times_ids(
        roots, tmp_path, monkeypatch):
    from dark_army_daemon import session_stats
    monkeypatch.setattr(session_stats, "_RACY_FOLDER_NS", -10**9)
    projects, _folders = _projects(tmp_path, 20)
    sids = frozenset(_sid() for _ in range(5))
    candidates = [_leftover(roots, 13 * HOUR) for _ in range(10)]
    probes = []
    real = os.stat

    def counting(path, *args, **kwargs):
        if str(path).startswith(str(projects) + os.sep):
            probes.append(path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", counting)
    s = _sweeper(roots, alive=lambda pid, provider=None: True,
                 records=lambda ids, index:
                 session_stats.find_transcripts(ids, [projects], index))
    # An ended session whose process still runs is searched for too.
    s.note_ended(_sid(), 4242, "claude", "", "ended")
    s.run_pass(lambda: sids)
    assert not any(c.exists() for c in candidates)
    # One look at each folder for the whole pass: nothing moved.
    assert len(probes) == 20


@pytest.mark.parametrize("case", ["no listing", "no search", "listed names",
                                  "lands while listed", "changed just now"])
def test_a_listing_is_as_careful_as_asking_by_name(tmp_path, monkeypatch, case):
    from dark_army_daemon import session_stats
    monkeypatch.setattr(session_stats, "_RACY_FOLDER_NS", -10**9)
    projects, (folder,) = _projects(tmp_path, 1)
    sid = _sid()
    path = folder / (sid + ".jsonl")
    asked, there, complete = [sid], True, True
    if case == "listed names":
        # A link to nowhere is listed and is no transcript; a name in other
        # letters is one where the volume says so.
        asked.append(_sid())
        (folder / (asked[1] + ".jsonl")).symlink_to(tmp_path / "nowhere")
        (folder / (sid.upper() + ".jsonl")).write_text("")
        there = path.exists()                      # as the volume answers
    elif case == "lands while listed":
        os.utime(folder, (NOW - HOUR, NOW - HOUR))
        listdir = os.listdir

        def listing(where):
            names = listdir(where)
            if str(where) == str(folder):
                path.write_text("")
            return names

        monkeypatch.setattr(os, "listdir", listing)
    elif case == "changed just now":
        # A file inside the folder's last timestamp step: the listing misses
        # it and the folder's times do not say so.
        monkeypatch.setattr(session_stats, "_RACY_FOLDER_NS", 3600 * 10**9)
        path.write_text("")
        listdir = os.listdir
        monkeypatch.setattr(os, "listdir", lambda where: [
            n for n in listdir(where) if n != path.name])
    elif case == "no listing":
        path.write_text("")
        folder.chmod(0o100)
    else:
        folder.chmod(0o600)
        there, complete = False, False
    try:
        answer = session_stats.TranscriptIndex().search(asked, [projects])
    finally:
        folder.chmod(0o700)
    assert answer == ({sid: (str(path),)} if there else {}, complete)


@pytest.mark.parametrize("change", ["file", "folder", "sid", "unsearchable"])
def test_an_indexed_search_sees_what_changed(tmp_path, monkeypatch, change):
    from dark_army_daemon import session_stats
    monkeypatch.setattr(session_stats, "_RACY_FOLDER_NS", 0)
    projects, (first, second) = _projects(tmp_path, 2)
    sid, other = _sid(), _sid()
    (second / (other + ".jsonl")).write_text("")
    index = session_stats.TranscriptIndex()
    assert index.search([sid], [projects]) == ({}, True)
    time.sleep(0.01)
    wanted = [sid]
    if change == "file":
        expected = first / (sid + ".jsonl")
        expected.write_text("")
    elif change == "folder":
        (projects / "later").mkdir()
        expected = projects / "later" / (sid + ".jsonl")
        expected.write_text("")
    elif change == "sid":
        wanted, expected = [sid, other], second / (other + ".jsonl")
    else:
        first.chmod(0)
        try:
            assert index.search(wanted, [projects]) == ({}, False)
            assert index.search(wanted, [projects]) == ({}, False)
        finally:
            first.chmod(0o700)
        return
    found, complete = index.search(wanted, [projects])
    assert complete
    assert [p for paths in found.values() for p in paths] == [str(expected)]


class _Proc:
    """One row of a stand-in process table."""

    def __init__(self, pid, argv, account="", name="node"):
        self.pid = pid
        self._argv = argv            # None: the arguments are refused
        self._env = {"CLAUDE_CONFIG_DIR": account} if account else {}
        self._name = name

    def uids(self):
        return type("Uids", (), {"real": os.getuid()})()

    def name(self):
        return self._name

    def cmdline(self):
        if self._argv is None:
            raise psutil.AccessDenied(self.pid)
        return self._argv

    def environ(self):
        return self._env


def _listed(folder: Path, sid: str, pid: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ("%d.json" % pid)).write_text(
        json.dumps({"sessionId": sid, "pid": pid}))


def test_a_running_session_no_list_shows_is_found_or_keeps_everything(
        monkeypatch, tmp_path):
    """A Claude session under an account Dark Army does not know is found
    through its own folder; one that cannot be placed answers None."""
    from dark_army_daemon import daemon as daemon_mod
    monkeypatch.setattr(sw, "claude_processes", _REAL_CLAUDE_PROCESSES)
    monkeypatch.setattr(daemon_mod, "_still_our_process",
                        lambda pid, provider=None: True)
    mine, other = _sid(), _sid()
    account = tmp_path / "other-account"
    _listed(tmp_path / "default" / "sessions", mine, 101)
    _listed(account / "sessions", other, 102)
    table = [
        _Proc(101, ["/u/.local/bin/claude"], name="claude"),
        _Proc(102, ["node", "/u/bin/claude", "--resume"], str(account)),
        _Proc(103, ["claude", "agents", "--json"], name="claude"),
        _Proc(104, ["rg", "-n", "x", "/u/.local/bin/claude"], name="rg"),
        _Proc(105, None, name="login"),
        _Proc(109, ["claude", "daemon", "run"], name="claude"),
        _Proc(110, ["/u/bin/claude", "--bg-pty-host", "x"], name="claude"),
    ]
    monkeypatch.setattr(sw.process_table, "my_processes", lambda: iter(table))
    look = daemon_mod.BobDaemon()._scratch._unlisted
    assert look() == frozenset({other})
    # A crashed session's file under a pid since reused hides nothing.
    _listed(tmp_path / "default" / "sessions", _sid(), 102)
    assert look() == frozenset({other})
    table.append(_Proc(106, ["claude"], name="claude"))   # no account folder
    assert look() is None
    table[-1] = _Proc(107, None, name="claude")           # cannot be read
    assert look() is None
    table[-1] = _Proc(108, [], name="claude")             # no arguments
    assert look() is None
    monkeypatch.setattr(sw.process_table, "my_processes", _unlistable)
    assert sw.claude_processes() is None
