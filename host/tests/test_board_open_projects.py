# host/tests/test_board_open_projects.py
"""The board's open projects: every enrolled project a live session works in —
a subset of what dispatch accepts, so a person who works only in terminals
still sees their projects on the strip and in `open_counts`."""

from __future__ import annotations

import os

from dark_army_daemon import enrollment
from dark_army_daemon.daemon import BobDaemon


def _daemon(tmp_path, monkeypatch, *, enrolled=()):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    real = {os.path.realpath(p) for p in enrolled}
    monkeypatch.setattr(enrollment, "root_enrolled",
                        lambda root: os.path.realpath(root) in real)
    return d


def test_a_live_session_opens_its_enrolled_project_with_no_other_source(tmp_path, monkeypatch):
    trains = tmp_path / "model-trains"
    trains.mkdir()
    d = _daemon(tmp_path, monkeypatch, enrolled=[trains])
    d._agents_snapshot_cache = {"running": [{"cwd": str(trains)}]}
    assert d._board_projects() == [
        {"name": "model-trains", "root": os.path.realpath(trains)}]


def test_a_card_folder_session_opens_its_checkout(tmp_path, monkeypatch):
    trains = tmp_path / "model-trains"
    card = trains / ".worktrees" / "card-1234abcd"
    card.mkdir(parents=True)
    d = _daemon(tmp_path, monkeypatch, enrolled=[trains])
    d._agents_snapshot_cache = {"waiting": [{"cwd": str(card)}]}
    assert [p["root"] for p in d._board_projects()] == [os.path.realpath(trains)]


def test_unenrolled_and_ended_sessions_open_nothing(tmp_path, monkeypatch):
    stray = tmp_path / "stray"
    stray.mkdir()
    done = tmp_path / "done"
    done.mkdir()
    d = _daemon(tmp_path, monkeypatch, enrolled=[done])
    d._agents_snapshot_cache = {
        "running": [{"cwd": str(stray)}],
        "finished": [{"cwd": str(done), "alive": False}]}
    assert d._board_projects() == []


# --- the strip's + and × -------------------------------------------------------

import asyncio  # noqa: E402
import json  # noqa: E402

from dark_army_daemon import paths  # noqa: E402


def _strip(tmp_path, monkeypatch, *names):
    roots = []
    for name in names:
        p = tmp_path / name
        p.mkdir()
        roots.append(os.path.realpath(p))
    d = _daemon(tmp_path, monkeypatch, enrolled=roots)
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: set(roots))
    store = tmp_path / "board-projects.json"
    monkeypatch.setattr(paths, "BOARD_PROJECTS_PATH", store)
    published = []

    async def publish():
        published.append(True)
    monkeypatch.setattr(d, "_publish_board", publish)
    return d, roots, store, published


def test_plus_adds_an_enrolled_project_with_no_session_and_it_survives_a_restart(
        tmp_path, monkeypatch):
    d, (jar, trains), store, published = _strip(
        tmp_path, monkeypatch, "jar", "model-trains")
    d._agents_snapshot_cache = {}
    assert d._board_projects() == []
    assert [p["name"] for p in d._addable_projects([])] == ["jar", "model-trains"]

    ok, detail = asyncio.run(d.set_board_project_shown(jar, True))
    assert ok, detail
    assert published == [True]
    assert d._board_projects() == [{"name": "jar", "root": jar}]
    assert [p["name"] for p in d._addable_projects(d._board_projects())] == [
        "model-trains"]
    assert json.loads(store.read_text()) == {"shown": [jar], "hidden": []}

    again = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    assert again._board_projects() == [{"name": "jar", "root": jar}]


def test_x_removes_a_project_even_while_a_session_works_there(tmp_path, monkeypatch):
    d, (trains,), store, _ = _strip(tmp_path, monkeypatch, "model-trains")
    d._agents_snapshot_cache = {"running": [{"cwd": trains}]}
    assert [p["root"] for p in d._board_projects()] == [trains]

    ok, _ = asyncio.run(d.set_board_project_shown(trains, False))
    assert ok
    assert d._board_projects() == []
    assert [p["root"] for p in d._addable_projects([])] == [trains]

    # + brings it back, and the × is forgotten.
    asyncio.run(d.set_board_project_shown(trains, True))
    assert [p["root"] for p in d._board_projects()] == [trains]
    assert json.loads(store.read_text()) == {"shown": [trains], "hidden": []}


def test_plus_refuses_a_folder_that_is_not_enrolled(tmp_path, monkeypatch):
    d, _, store, published = _strip(tmp_path, monkeypatch, "jar")
    ok, detail = asyncio.run(d.set_board_project_shown(str(tmp_path / "x"), True))
    assert not ok and "not enrolled" in detail
    assert not store.exists() and published == []


def test_a_damaged_strip_file_reads_as_no_choice(tmp_path, monkeypatch):
    d, (jar,), store, _ = _strip(tmp_path, monkeypatch, "jar")
    store.write_text("{not json")
    d._agents_snapshot_cache = {"running": [{"cwd": jar}]}
    assert [p["root"] for p in d._board_projects()] == [jar]
