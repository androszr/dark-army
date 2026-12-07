# host/tests/test_feature_flags_git.py
"""Feature flags against a real temporary git repository: tags, commits,
ancestry, HEAD moving, the cache's call count, the per-pass root cap and a git
that times out."""

import asyncio
import json
import os
import subprocess
import time

import pytest

from dark_army_daemon import daemon_board, enrollment
from dark_army_daemon import feature_flags as ff
from dark_army_daemon.daemon_flags import FlagsMixin

GIT_ENV = {
    **os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
    "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
}


def git(root, *args):
    out = subprocess.run(["git", "-C", str(root), *args], env=GIT_ENV,
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def commit(root, name):
    (root / name).write_text(name)
    git(root, "add", name)
    git(root, "commit", "-q", "-m", name)
    return git(root, "rev-parse", "HEAD")


class Daemon(FlagsMixin):
    def __init__(self):
        self.notified = 0
        self.calls = []

    def _notify_board(self):
        self.notified += 1


@pytest.fixture(autouse=True)
def _reset():
    ff.reset()
    yield
    ff.reset()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q")
    return root


def make(monkeypatch, roots, *flags):
    monkeypatch.setattr(enrollment, "enrolled_roots",
                        lambda: {str(r) for r in roots})
    monkeypatch.setattr(daemon_board, "_find_own_checkout", lambda: "")
    d = Daemon()
    state = d._flags_state()
    state.store = ff.empty_store()
    state.store["flags"] = [ff._flag_from_raw(f) for f in flags]
    state.facts = {str(r): ff.unchecked_fact(str(r)) for r in roots}
    return d


def counting(d):
    original = d._flags_git

    def run(argv, root):
        d.calls.append(next(w for w in argv if w in (
            "rev-parse", "tag", "merge-base")))
        return original(argv, root)
    d._flags_git = run


def refresh(d, *, due_again=False):
    state = d._flags_state()
    if due_again:
        state.checked_at = {}
    result = d._flags_refresh(dict(state.facts), dict(state.dirty),
                              dict(state.checked_at), state.cursor,
                              d._flags_commits_by_root())
    d._flags_publish(result)
    return result


def answer(d, key, root):
    sec = d.flags_snapshot()
    index = [p["root"] for p in sec["projects"]].index(str(root))
    flag = next(f for f in sec["flags"] if f["key"] == key)
    return index in flag["on"], flag["why"][index]


def test_from_version_reads_off_below_and_on_at_the_release(repo, monkeypatch):
    """(success criterion) 'on from 1.2.0' is off below it and on at it, in the
    window's answer and in the project's own file alike."""
    commit(repo, "a")
    git(repo, "tag", "v1.1.0")
    commit(repo, "b")
    d = make(monkeypatch, [repo], {"key": "f", "enabled": True,
                                   "from_version": "1.2.0"})
    refresh(d)
    assert d.flags_snapshot()["projects"][0]["version"] == "1.1.0"
    assert answer(d, "f", repo) == (False, "before 1.2.0 (this project is 1.1.0)")
    below = json.loads(ff.project_file(d.flags_snapshot(), str(repo)))
    assert below["flags"][0]["on"] is False
    assert below["flags"][0]["why"] == "before 1.2.0 (this project is 1.1.0)"
    assert below["version"] == "1.1.0"

    commit(repo, "c")
    git(repo, "tag", "v1.2.0")
    refresh(d, due_again=True)
    assert answer(d, "f", repo) == (True, "on")
    at = json.loads(ff.project_file(d.flags_snapshot(), str(repo)))
    assert at["flags"][0]["on"] is True and at["version"] == "1.2.0"


def test_from_commit_is_on_only_when_the_commit_is_an_ancestor(repo, monkeypatch):
    a = commit(repo, "a")
    commit(repo, "b")
    d = make(monkeypatch, [repo],
             {"key": "has-a", "enabled": True, "from_commit": a[:10]})
    refresh(d)
    assert answer(d, "has-a", repo) == (True, "on")
    other = repo.parent / "other"
    other.mkdir()
    git(other, "init", "-q")
    stranger = commit(other, "z")
    d2 = make(monkeypatch, [repo], {"key": "has-z", "enabled": True,
                                    "from_commit": stranger[:10]})
    refresh(d2)
    # `z` is unknown to this repository: git cannot say, so it is not on.
    assert answer(d2, "has-z", repo)[0] is False


def test_a_commit_that_is_not_an_ancestor_reads_off(repo, monkeypatch):
    commit(repo, "a")
    git(repo, "branch", "side")
    git(repo, "switch", "-q", "-c", "work")
    later = commit(repo, "b")
    git(repo, "switch", "-q", "side")
    d = make(monkeypatch, [repo],
             {"key": "later", "enabled": True, "from_commit": later[:10]})
    refresh(d)
    assert answer(d, "later", repo) == (
        False, f"commit {later[:7]} not in this checkout")


def test_a_non_repository_reads_not_a_git_checkout(tmp_path, monkeypatch):
    folder = tmp_path / "plain"
    folder.mkdir()
    d = make(monkeypatch, [folder], {"key": "f", "enabled": True,
                                     "from_version": "1.0.0"})
    refresh(d)
    assert answer(d, "f", folder) == (False, "not a git checkout")


def test_a_repository_without_a_tag_reads_no_release_tag_yet(repo, monkeypatch):
    commit(repo, "a")
    d = make(monkeypatch, [repo], {"key": "f", "enabled": True,
                                   "from_version": "1.0.0"})
    refresh(d)
    assert answer(d, "f", repo) == (False, "no release tag yet")


def test_a_second_refresh_with_head_unchanged_runs_no_ancestry_call(
        repo, monkeypatch):
    a = commit(repo, "a")
    git(repo, "tag", "v1.0.0")
    d = make(monkeypatch, [repo], {"key": "f", "enabled": True,
                                   "from_commit": a[:10],
                                   "from_version": "1.0.0"})
    counting(d)
    refresh(d)
    assert d.calls == ["rev-parse", "tag", "merge-base"]
    d.calls.clear()
    refresh(d, due_again=True)
    assert d.calls == ["rev-parse", "tag"]
    commit(repo, "b")
    d.calls.clear()
    refresh(d, due_again=True)
    assert d.calls == ["rev-parse", "tag", "merge-base"]


def test_a_root_that_is_not_due_is_not_visited(repo, monkeypatch):
    commit(repo, "a")
    d = make(monkeypatch, [repo], {"key": "f", "enabled": True,
                                   "from_version": "1.0.0"})
    counting(d)
    refresh(d)
    d.calls.clear()
    refresh(d)
    assert d.calls == []


def test_at_most_four_roots_are_visited_per_pass_round_robin(tmp_path, monkeypatch):
    roots = []
    for i in range(6):
        folder = tmp_path / f"p{i}"
        folder.mkdir()
        roots.append(folder)
    d = make(monkeypatch, roots, {"key": "f", "enabled": True,
                                  "from_version": "1.0.0"})
    visited = []

    def run(argv, root):
        visited.append(root)
        return 128, b""
    d._flags_git = run
    refresh(d)
    assert len(visited) == ff.MAX_GIT_ROOTS_PER_PASS == 4
    refresh(d)
    assert len(visited) == 6
    assert set(visited) == {str(r) for r in roots}


def test_a_git_that_times_out_reads_not_checked_yet(repo, monkeypatch):
    commit(repo, "a")
    d = make(monkeypatch, [repo], {"key": "f", "enabled": True,
                                   "from_version": "1.0.0"})

    def run(argv, root):
        raise subprocess.TimeoutExpired(argv, 5)
    d._flags_git = run
    refresh(d)
    assert answer(d, "f", repo) == (False, "not checked yet")


def test_a_timeout_keeps_the_last_facts(repo, monkeypatch):
    commit(repo, "a")
    git(repo, "tag", "v1.0.0")
    d = make(monkeypatch, [repo], {"key": "f", "enabled": True,
                                   "from_version": "1.0.0"})
    refresh(d)
    assert answer(d, "f", repo) == (True, "on")

    def run(argv, root):
        raise subprocess.TimeoutExpired(argv, 5)
    d._flags_git = run
    refresh(d, due_again=True)
    assert answer(d, "f", repo) == (True, "on")


@pytest.mark.asyncio
async def test_a_slow_git_does_not_block_the_loop_or_the_agents_push(
        repo, monkeypatch):
    commit(repo, "a")
    d = make(monkeypatch, [repo], {"key": "f", "enabled": True,
                                   "from_version": "1.0.0"})
    pushed = []
    d._schedule_agents_push = lambda: pushed.append(1)

    def slow(argv, root):
        time.sleep(0.4)
        raise subprocess.TimeoutExpired(argv, 5)
    d._flags_git = slow
    task = asyncio.create_task(d._flags_pass())
    started = time.monotonic()
    await asyncio.sleep(0.02)
    assert time.monotonic() - started < 0.3, "the loop was blocked"
    assert d._flags_state().inflight is True
    await d._flags_pass()  # single-flight: a second pass is skipped at once
    await task
    assert pushed == []
    assert answer(d, "f", repo) == (False, "not checked yet")
    assert d._flags_state().inflight is False


def test_a_release_tag_added_to_the_checked_out_commit_is_seen(repo, monkeypatch):
    """The normal release step: tag the commit already checked out."""
    commit(repo, "a")
    git(repo, "tag", "v1.1.0")
    d = make(monkeypatch, [repo], {"key": "f", "enabled": True,
                                   "from_version": "1.2.0"})
    refresh(d)
    assert answer(d, "f", repo)[0] is False
    git(repo, "tag", "v1.2.0")
    refresh(d, due_again=True)
    assert d.flags_snapshot()["projects"][0]["version"] == "1.2.0"
    assert answer(d, "f", repo) == (True, "on")
    body = json.loads(ff.project_file(d.flags_snapshot(), str(repo)))
    assert body["flags"][0]["on"] is True and body["version"] == "1.2.0"


def test_a_save_during_a_probe_keeps_its_dirty_mark(repo, monkeypatch):
    commit(repo, "a")
    d = make(monkeypatch, [repo], {"key": "f", "enabled": True})
    state = d._flags_state()
    state.dirty[str(repo)] = 1
    state.dirty_gen = 1
    result = d._flags_refresh(dict(state.facts), dict(state.dirty),
                              dict(state.checked_at), 0,
                              d._flags_commits_by_root())
    # A save lands while the executor works.
    state.dirty_gen += 1
    state.dirty[str(repo)] = state.dirty_gen
    d._flags_publish(result)
    assert str(repo) in state.dirty
    # An unraced probe clears it.
    result = d._flags_refresh(dict(state.facts), dict(state.dirty),
                              dict(state.checked_at), 0,
                              d._flags_commits_by_root())
    d._flags_publish(result)
    assert str(repo) not in state.dirty


def test_a_refused_root_is_written_again_once_it_can_be(repo, monkeypatch):
    from dark_army_menubar import pack_install
    commit(repo, "a")
    d = make(monkeypatch, [repo], {"key": "f", "enabled": True})
    monkeypatch.setattr(pack_install, "_is_bobs_own", lambda r: False)
    refresh(d)
    sec = d.flags_snapshot()
    assert d._flags_write_files(sec) is True  # no .dark-army folder yet
    (repo / ".dark-army").mkdir()
    assert d._flags_write_files(sec) is False
    dest = repo / ".dark-army" / "flags.json"
    assert dest.is_file()
    dest.unlink()  # the person deleted it
    assert d._flags_write_files(sec) is False
    assert dest.is_file()
