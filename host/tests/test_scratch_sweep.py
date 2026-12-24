"""The scratch sweep (`scratch_sweep.py`): a finished session's scratch folder
is cleared once the session is really gone, a folder nobody owns once nothing
has touched it for 12 hours, and nothing else ever.

Every case runs over fake roots under `tmp_path` —
``Roots(claude=tmp_path/"claude-501", tmp=tmp_path/"tmp")`` — with a stubbed
`owner_alive`, a stubbed `held` scan, a `live_ids` lambda and a fixed clock;
trees are aged with `os.utime`. The real `/private/tmp/claude-<uid>` is never
reached: `default_roots()` is None under pytest, which is itself pinned here.
"""
import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path

import pytest

from dark_army_daemon import scratch_sweep as sw
from dark_army_daemon.scratch_sweep import Roots, ScratchSweeper

NOW = time.time()
MIN = 60
HOUR = 3600


def _sid() -> str:
    return str(uuid.uuid4())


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


def _sweeper(roots, alive=False, held=frozenset(), resolve=None, clock=None):
    owner = alive if callable(alive) else _Alive(alive)
    return ScratchSweeper(
        roots, owner_alive=owner,
        held=(held if callable(held) else (lambda: held)),
        clock=clock or (lambda: NOW),
        resolve=resolve or (lambda sid: ""))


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
    monkeypatch.setattr(sw.psutil, "process_iter", lambda: iter(procs))
    held = sw.held_paths()
    assert held is not None
    assert os.path.realpath("/odd") in held
    assert os.path.realpath("/fine/open.txt") in held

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
