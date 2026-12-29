"""Settings' temporary-folder readout and its Free press: the sweeper's
`report` and the press's quiet threshold, the daemon's cache and coalescing
and the API's gate (`scratch_sweep.py`, `docs/session-state-contract.md`,
*On a person's press*).

Every sweeper case runs over fake roots under `tmp_path` with a stubbed
`owner_alive`, a stubbed `held` scan and a fixed clock, as `test_scratch_sweep.py`
does: the real `/private/tmp/claude-<uid>` is never reached.
"""
import asyncio
import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import scratch_sweep as sw
from dark_army_daemon.api_server import ApiServer, DESK_TOKEN_REFUSAL, _Request
from dark_army_daemon.scratch_sweep import Roots, ScratchSweeper, SpaceReport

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
    when = NOW - seconds_ago
    if path.is_dir() and not path.is_symlink():
        for dirpath, dirnames, filenames in os.walk(path, topdown=False):
            for name in filenames + dirnames:
                os.utime(os.path.join(dirpath, name), (when, when),
                         follow_symlinks=False)
    os.utime(path, (when, when), follow_symlinks=False)


def _folder(roots, seconds_ago, size=4096, sid=None, project="-Users-me-p"):
    sid = sid or _sid()
    folder = roots.claude / project / sid
    (folder / "scratchpad" / "dd").mkdir(parents=True)
    (folder / "scratchpad" / "dd" / "out.o").write_bytes(b"x" * size)
    _age(folder, seconds_ago)
    return folder


class _Alive:
    def __init__(self, alive=False):
        self.alive = alive

    def __call__(self, pid, provider=None):
        return self.alive


def _sweeper(roots, alive=False, held=frozenset(), **kw):
    owner = alive if callable(alive) else _Alive(alive)
    return ScratchSweeper(roots, owner_alive=owner,
                          held=(held if callable(held) else (lambda: held)),
                          clock=lambda: NOW, resolve=lambda sid: "", **kw)


def _no_live():
    return frozenset()


def _snapshot(root: Path):
    return sorted((str(p.relative_to(root)), p.stat().st_size, p.stat().st_mtime)
                  for p in root.rglob("*"))


# ── the sweeper ─────────────────────────────────────────────────────────────


def test_the_figure_offered_is_the_figure_freed(roots):
    """The success criterion: what `report` says is freeable is what a press
    frees, the same paths, and the three kept folders stay."""
    free = [_folder(roots, 10 * MIN, size=1000 * (i + 1)) for i in range(3)]
    live_sid = _sid()
    live = _folder(roots, 10 * MIN, sid=live_sid)
    held = _folder(roots, 10 * MIN)
    young = _folder(roots, 2 * MIN)
    s = _sweeper(roots, held=frozenset({os.path.realpath(held / "scratchpad")}))
    live_ids = lambda: frozenset({live_sid})
    report = s.report(live_ids)
    assert report.available and report.processes_checked
    assert report.freeable_count == 3
    removed = s.run_pass(live_ids, idle_seconds=sw.SETTLE_SECONDS)
    assert sum(b for _, _, b in removed) == report.freeable_bytes
    assert {p for p, _, _ in removed} == {str(f) for f in free}
    assert all(not f.exists() for f in free)
    assert live.exists() and held.exists() and young.exists()


def test_the_report_keeps_what_the_press_keeps(roots):
    """A numbered folder held for a live session with no record, and a folder
    holding a git worktree, count as kept, and the press frees exactly the
    figure offered."""
    numbered = roots.claude / "s" / "5"
    (numbered / "scratchpad").mkdir(parents=True)
    (numbered / "scratchpad" / "out.o").write_bytes(b"x" * 100)
    _age(numbered, 10 * MIN)
    worktree = _folder(roots, 10 * MIN, size=200)
    (worktree / "scratchpad" / ".git").write_text("gitdir: /elsewhere")
    _age(worktree, 10 * MIN)
    free = _folder(roots, 10 * MIN, size=300)
    sid = _sid()
    s = _sweeper(roots)
    live_ids = lambda: frozenset({sid})
    report = s.report(live_ids)
    assert report.freeable_count == 1 and report.kept_count == 2
    removed = s.run_pass(live_ids, idle_seconds=sw.SETTLE_SECONDS)
    assert [p for p, _, _ in removed] == [str(free)]
    assert sum(b for _, _, b in removed) == report.freeable_bytes
    assert numbered.exists() and worktree.exists()


def test_the_total_is_kept_plus_freeable(roots):
    _folder(roots, 10 * MIN, size=3000)
    _folder(roots, 10 * MIN, size=5000)
    _folder(roots, 1 * MIN, size=7000)
    sid = _sid()
    _folder(roots, 10 * MIN, size=9000, sid=sid)
    r = _sweeper(roots).report(lambda: frozenset({sid}))
    assert r.total_bytes == r.kept_bytes + r.freeable_bytes
    assert r.kept_count == 2 and r.freeable_count == 2
    assert r.kept_bytes >= 16000 and r.freeable_bytes >= 8000


def test_the_timer_pass_still_leaves_a_ten_minute_orphan(roots):
    folder = _folder(roots, 10 * MIN)
    assert _sweeper(roots).run_pass(_no_live) == []
    assert folder.exists()
    old = _folder(roots, 13 * HOUR)
    assert [p for p, _, _ in _sweeper(roots).run_pass(_no_live)] == [str(old)]


def test_a_press_neither_reads_nor_writes_the_memo(roots):
    folder = _folder(roots, 10 * MIN)
    s = _sweeper(roots)
    s._next_look[str(folder)] = NOW + 5 * HOUR
    removed = s.run_pass(_no_live, idle_seconds=sw.SETTLE_SECONDS)
    assert [p for p, _, _ in removed] == [str(folder)]
    # Unchanged by the press: the removal only pops its own key.
    young = _folder(roots, 2 * MIN)
    s._next_look.clear()
    s.run_pass(_no_live, idle_seconds=sw.SETTLE_SECONDS)
    assert s._next_look == {} and young.exists()
    # And the timer's own memo is untouched when a press finds a young one.
    s._next_look[str(young)] = 123.0
    s.run_pass(_no_live, idle_seconds=sw.SETTLE_SECONDS)
    assert s._next_look == {str(young): 123.0}


def test_each_guard_keeps_its_folder_on_a_press_and_in_the_report(roots, tmp_path):
    live_sid = _sid()
    live = _folder(roots, 10 * MIN, sid=live_sid)
    held = _folder(roots, 10 * MIN)
    young = _folder(roots, 2 * MIN)
    trees = _folder(roots, 10 * MIN)
    (trees / ".worktrees").mkdir()
    _age(trees, 10 * MIN)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    link = roots.claude / "-Users-me-p" / _sid()
    link.symlink_to(elsewhere)
    unlisted = _folder(roots, 10 * MIN)     # a session no list shows
    s = _sweeper(roots, held=frozenset({os.path.realpath(held)}),
                 unlisted=lambda: frozenset({unlisted.name}))
    live_ids = lambda: frozenset({live_sid})
    r = s.report(live_ids)
    assert r.freeable_count == 0 and r.kept_count == 5
    assert s.run_pass(live_ids, idle_seconds=sw.SETTLE_SECONDS) == []
    for f in (live, held, young, trees, elsewhere):
        assert f.exists()
    assert unlisted.exists()


def test_a_recent_owner_still_running_keeps_its_folder(roots):
    sid = _sid()
    folder = _folder(roots, 10 * MIN, sid=sid)
    owners = [(sid, 4242, "claude")]
    s = _sweeper(roots, alive=True)
    assert s.report(_no_live, owners).freeable_count == 0
    assert s.run_pass(_no_live, idle_seconds=sw.SETTLE_SECONDS,
                      recent_owners=owners) == []
    assert folder.exists()
    s = _sweeper(roots, alive=False)
    assert s.report(_no_live, owners).freeable_count == 1
    assert len(s.run_pass(_no_live, idle_seconds=sw.SETTLE_SECONDS,
                          recent_owners=owners)) == 1
    assert not folder.exists()


def test_an_ended_session_whose_process_runs_keeps_its_folder_on_a_press(roots):
    sid = _sid()
    folder = _folder(roots, 10 * MIN, sid=sid)
    s = _sweeper(roots, alive=True)
    s.note_ended(sid, 4242, "claude", "", "ended")
    assert s.report(_no_live).freeable_count == 0
    assert s.run_pass(_no_live, idle_seconds=sw.SETTLE_SECONDS) == []
    assert folder.exists() and len(s.pending()) == 1


def test_an_unreadable_process_scan_removes_nothing(roots):
    folder = _folder(roots, 10 * MIN)
    s = _sweeper(roots, held=lambda: None)
    r = s.report(_no_live)
    assert not r.processes_checked and r.freeable_bytes == 0
    assert r.kept_count == 1
    assert s.run_pass(_no_live, idle_seconds=sw.SETTLE_SECONDS) == []
    assert s.last_unchecked is True
    assert folder.exists()
    # A running session that could not be placed is the same answer.
    s = _sweeper(roots, unlisted=lambda: None)
    r = s.report(_no_live)
    assert not r.processes_checked and r.freeable_bytes == 0
    assert s.run_pass(_no_live, idle_seconds=sw.SETTLE_SECONDS) == []
    assert s.last_unchecked is True
    assert folder.exists()


def test_a_press_looks_again_just_before_each_delete(roots):
    """A folder written into after the first look survives, and a look that
    fails keeps every folder that is left."""
    for _ in range(4):
        _folder(roots, 10 * MIN)
    order = sw.orphan_candidates(roots)
    seen = []

    def held():
        seen.append(sum(f.exists() for f in order))
        if len(seen) == 1:
            (order[1] / "scratchpad" / "late.txt").write_bytes(b"y")
        return None if len(seen) == 3 else frozenset()

    s = _sweeper(roots, held=held)
    removed = s.run_pass(_no_live, idle_seconds=sw.SETTLE_SECONDS)
    assert [p for p, _, _ in removed] == [str(order[0])]
    assert seen == [4, 3, 3]
    assert s.last_unchecked is True
    assert all(f.exists() for f in order[1:])


def test_the_report_removes_nothing_and_leaves_the_queue(roots):
    _folder(roots, 10 * MIN)
    ended = _folder(roots, 10 * MIN)
    s = _sweeper(roots)
    s.note_ended(ended.name, None, "claude", "", "ended")
    before = _snapshot(roots.claude)
    s.report(_no_live)
    assert _snapshot(roots.claude) == before
    assert len(s.pending()) == 1


def test_measure_counts_a_young_files_whole_tree(roots):
    folder = _folder(roots, 10 * MIN, size=5000)
    (folder / "scratchpad" / "fresh.txt").write_bytes(b"y" * 100)   # newest, now
    cutoff = NOW - 5 * MIN
    early = sw.survey(folder, cutoff)
    whole = sw.survey(folder, cutoff, measure=True)
    assert early.complete is False
    assert whole.size >= 5100 and whole.newest > cutoff
    assert whole.complete is True


def test_no_roots_means_unavailable_and_no_disk(roots, monkeypatch):
    s = ScratchSweeper(None, owner_alive=_Alive())
    monkeypatch.setattr(sw, "orphan_candidates",
                        lambda *_a: pytest.fail("touched the disk"))
    r = s.report(_no_live)
    assert r.available is False and r.total_bytes == 0


def test_the_wire_shape_is_figures_only(roots):
    _folder(roots, 10 * MIN)
    d = _sweeper(roots).report(_no_live).as_dict()
    assert set(d) == {"available", "measured_at", "total_bytes", "kept_bytes",
                      "kept_count", "freeable_bytes", "freeable_count",
                      "processes_checked", "complete"}
    assert all("/" not in str(v) for v in d.values())
    assert d == SpaceReport(**d).as_dict()


# ── the daemon ──────────────────────────────────────────────────────────────


class _Stub:
    """A recording `daemon._scratch`."""
    roots = object()
    active = True

    def __init__(self):
        self.reports = 0
        self.passes = []
        self.last_unchecked = False
        self.gate = None
        self.boom = False
        self.pool_threads = []

    def report(self, live_ids, owners=()):
        self.reports += 1
        self.pool_threads.append(threading.current_thread().name)
        return SpaceReport(available=True, measured_at=NOW, total_bytes=30,
                           kept_bytes=10, kept_count=1, freeable_bytes=20,
                           freeable_count=2)

    def run_pass(self, live_ids, idle_seconds=sw.IDLE_SECONDS, recent_owners=()):
        self.passes.append((idle_seconds, tuple(recent_owners)))
        if self.gate is not None:
            self.gate.wait(30)
        if self.boom:
            raise RuntimeError("boom")
        return [("/x/a", "idle 5 min", 12), ("/x/b", "idle 5 min", 8)]


def _daemon():
    from dark_army_daemon.daemon import BobDaemon
    daemon = BobDaemon()
    daemon._scratch = _Stub()
    daemon._scratch_executor = ThreadPoolExecutor(max_workers=1,
                                                  thread_name_prefix="scratch")
    return daemon


@pytest.mark.asyncio
async def test_concurrent_reports_share_one_walk_and_then_the_cache():
    daemon = _daemon()
    try:
        a, b = await asyncio.gather(daemon.scratch_space_report(),
                                    daemon.scratch_space_report())
        assert a == b and a["freeable_bytes"] == 20
        assert daemon._scratch.reports == 1
        await daemon.scratch_space_report()
        assert daemon._scratch.reports == 1
        await daemon.scratch_space_report(fresh=True)
        assert daemon._scratch.reports == 2
        assert set(daemon._scratch.pool_threads) <= {"scratch_0"}
    finally:
        daemon._scratch_executor.shutdown()


@pytest.mark.asyncio
async def test_a_press_uses_the_settle_quiet_and_the_tombstones_then_refreshes():
    daemon = _daemon()
    sid = _sid()
    daemon._finished[sid] = {"stub": {"pid": 77, "provider": "claude"}}
    daemon._finished[_sid()] = {"stub": {"provider": "claude"}}      # no pid
    try:
        ok, words, extra = await daemon.free_scratch_space()
        assert ok and words == ""
        assert daemon._scratch.passes == [
            (sw.SETTLE_SECONDS, ((sid, 77, "claude"),))]
        assert extra["freed_bytes"] == 20 and extra["freed_count"] == 2
        assert extra["report"]["freeable_bytes"] == 20
        assert daemon._scratch_report_cache[1] == extra["report"]
    finally:
        daemon._scratch_executor.shutdown()


@pytest.mark.asyncio
async def test_a_second_press_while_one_runs_is_refused_and_the_flag_clears():
    daemon = _daemon()
    daemon._scratch.gate = threading.Event()
    try:
        first = asyncio.ensure_future(daemon.free_scratch_space())
        await asyncio.sleep(0.1)
        ok, words, _ = await daemon.free_scratch_space()
        assert not ok and words == daemon_mod().SCRATCH_BUSY_REFUSAL
        daemon._scratch.gate.set()
        assert (await first)[0] is True
        assert daemon._scratch_freeing is False
    finally:
        daemon._scratch.gate.set()
        daemon._scratch_executor.shutdown()


def daemon_mod():
    from dark_army_daemon import daemon
    return daemon


@pytest.mark.asyncio
async def test_a_failed_pass_clears_the_flag_and_keeps_the_cache():
    daemon = _daemon()
    daemon._scratch.boom = True
    try:
        before = daemon._scratch_report_cache
        ok, words, _ = await daemon.free_scratch_space()
        assert not ok and words
        assert daemon._scratch_freeing is False
        assert daemon._scratch_report_cache == before
    finally:
        daemon._scratch_executor.shutdown()


@pytest.mark.asyncio
async def test_an_unchecked_scan_is_refused_in_words():
    daemon = _daemon()
    real = daemon._scratch.run_pass

    def run_pass(*a, **k):
        daemon._scratch.last_unchecked = True
        return real(*a, **k)[:0]

    daemon._scratch.run_pass = run_pass
    sent = []
    daemon._analytics = type("Tracker", (), {
        "track": lambda _self, name, props: sent.append((name, props))})()
    try:
        ok, words, extra = await daemon.free_scratch_space()
        assert not ok and words == daemon_mod().SCRATCH_UNCHECKED_REFUSAL
        assert extra["freed_count"] == 0

        def part_way(*a, **k):
            daemon._scratch.last_unchecked = True
            return real(*a, **k)[:1]

        daemon._scratch.run_pass = part_way
        ok, words, extra = await daemon.free_scratch_space()
        assert not ok and words == daemon_mod().SCRATCH_STOPPED_REFUSAL
        assert extra["freed_count"] == 1
        assert [(n, p["outcome"], p["freed_count"], p["freed_mb"])
                for n, p in sent] == [("scratch_freed", "unchecked", 0, 0),
                                      ("scratch_freed", "stopped", 1, 0)]
    finally:
        daemon._scratch_executor.shutdown()


@pytest.mark.asyncio
async def test_the_worker_is_never_the_default_executor(monkeypatch):
    daemon = _daemon()
    loop = asyncio.get_running_loop()
    seen = []
    real = loop.run_in_executor

    def spy(executor, *a):
        seen.append(executor)
        return real(executor, *a)

    monkeypatch.setattr(loop, "run_in_executor", spy)
    try:
        await daemon.scratch_space_report(fresh=True)
        await daemon.free_scratch_space()
        assert seen and all(e is daemon._scratch_executor for e in seen)
    finally:
        daemon._scratch_executor.shutdown()


@pytest.mark.asyncio
async def test_a_real_daemon_under_pytest_is_unavailable():
    from dark_army_daemon.daemon import BobDaemon
    daemon = BobDaemon()
    assert (await daemon.scratch_space_report())["available"] is False
    ok, words, _ = await daemon.free_scratch_space()
    assert not ok and words == daemon_mod().SCRATCH_UNAVAILABLE_REFUSAL


# ── the API ─────────────────────────────────────────────────────────────────


class _ApiDaemon:
    _agents_poller = None

    def __init__(self, answer=(True, "", {"freed_bytes": 20, "freed_count": 2,
                                           "report": {"available": True}})):
        self.answer = answer
        self.calls = 0

    async def free_scratch_space(self):
        self.calls += 1
        return self.answer

    async def scratch_space_report(self, fresh=False):
        self.fresh = fresh
        return {"available": True}


def _post(token=None, origin=None, action="scratch_free"):
    headers = {"content-type": "application/json"}
    if token:
        headers["x-bob-token"] = token
    if origin:
        headers["origin"] = origin
    return _Request("POST", "/api/action", {}, headers,
                    json.dumps({"action": action}).encode())


def _server(daemon):
    server = ApiServer(daemon)
    server.token = "desk-secret"
    server.session_token = "session-secret"
    return server


@pytest.mark.asyncio
async def test_the_desk_token_frees_and_hears_the_figures():
    daemon = _ApiDaemon()
    server = _server(daemon)
    action = server._scratch_request(_post("desk-secret"))
    assert action == "scratch_free"
    status, _ctype, body = await server._scratch_action(action)
    data = json.loads(body)
    assert status == 200 and data["ok"] is True
    assert data["freed_bytes"] == 20 and data["report"] == {"available": True}
    assert daemon.calls == 1


def test_the_session_token_and_a_foreign_origin_are_turned_away():
    daemon = _ApiDaemon()
    server = _server(daemon)
    request = _post("session-secret")
    assert server._scratch_request(request) is None
    status, _ctype, body = server._route(request)
    assert status == 403 and json.loads(body)["detail"] == DESK_TOKEN_REFUSAL
    assert server._scratch_request(_post("desk-secret", "http://evil.example")) is None
    assert server._scratch_request(_post()) is None
    assert daemon.calls == 0


def test_the_verb_and_the_read_stay_off_every_other_door():
    assert "scratch_free" not in ApiServer.LAN_ACTIONS
    assert "scratch_free" not in ApiServer.REMOTE_ACTIONS
    assert "scratch_free" not in api_mod.SESSION_ACTIONS
    assert "/api/scratch-space" not in api_mod.SESSION_READS


@pytest.mark.asyncio
async def test_a_refusal_is_a_409_in_the_daemons_words():
    server = _server(_ApiDaemon((False, "Already freeing space", {})))
    status, _ctype, body = await server._scratch_action("scratch_free")
    assert status == 409
    assert json.loads(body)["detail"] == "Already freeing space"
    assert json.loads(body)["ok"] is False


@pytest.mark.asyncio
async def test_the_read_passes_fresh_and_a_bare_daemon_answers_404():
    daemon = _ApiDaemon()
    server = _server(daemon)
    status, _c, body = await server._scratch_space_for("fresh=1")
    assert status == 200 and daemon.fresh is True
    await server._scratch_space_for("")
    assert daemon.fresh is False

    class Bare:
        _agents_poller = None

    status, _c, _b = await _server(Bare())._scratch_space_for("")
    assert status == 404
