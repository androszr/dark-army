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


# --- the two verbs on the phone's doors (1 Dec 2026) ---------------------------

def _door(daemon=None):
    from dark_army_daemon import api_server

    return api_server.ApiServer(daemon if daemon is not None else object())


def test_the_project_verbs_ride_both_phone_tuples_once_and_the_lan_board_set():
    from dark_army_daemon import api_server

    srv = api_server.ApiServer
    for verb in ("board_project_show", "board_project_hide"):
        assert srv.LAN_ACTIONS.count(verb) == 1
        assert srv.REMOTE_ACTIONS.count(verb) == 1
        assert verb in srv._LAN_BOARD
        assert verb in srv.BOARD_ACTIONS


def test_the_project_marker_rides_the_pipeline_writable_block(tmp_path, monkeypatch):
    d = _daemon(tmp_path, monkeypatch)
    assert d._pipeline_writable()["project_show_writable"] is True


def test_a_phone_show_reaches_the_daemon_and_a_refusal_is_a_409_in_its_words():
    from unittest.mock import AsyncMock, MagicMock

    daemon = MagicMock()
    daemon.set_board_project_shown = AsyncMock(return_value=(True, "shown"))
    srv = _door(daemon)
    status, _ctype, out = asyncio.run(
        srv._lan_run("board_project_show", {"root": "/tmp/x"}, ""))
    assert status == 200
    daemon.set_board_project_shown.assert_awaited_once_with("/tmp/x", True)
    assert json.loads(out)["detail"] == "shown"

    daemon.set_board_project_shown = AsyncMock(
        return_value=(False, "That folder is not enrolled."))
    status, _ctype, out = asyncio.run(
        srv._lan_run("board_project_show", {"root": "/tmp/y"}, ""))
    assert status == 409
    assert "not enrolled" in json.loads(out)["detail"]


def test_a_phone_hide_reaches_the_daemon_and_no_root_is_a_400():
    from unittest.mock import AsyncMock, MagicMock

    daemon = MagicMock()
    daemon.set_board_project_shown = AsyncMock(return_value=(True, "hidden"))
    srv = _door(daemon)
    status, _ctype, _out = asyncio.run(
        srv._lan_run("board_project_hide", {"root": "/tmp/x"}, ""))
    assert status == 200
    daemon.set_board_project_shown.assert_awaited_once_with("/tmp/x", False)
    status, _ctype, _out = asyncio.run(
        srv._lan_run("board_project_hide", {}, ""))
    assert status == 400


def test_an_unlisted_root_is_refused_and_never_written(tmp_path, monkeypatch):
    """A phone-chosen root the board does not publish is refused in words for
    show and hide alike. It is never resolved on the event loop (any
    resolution runs in the executor, a worker thread) and nothing is written."""
    import threading

    from dark_army_daemon import dispatch

    d, _, store, _published = _strip(tmp_path, monkeypatch, "jar")
    main = threading.get_ident()
    seen = []
    real = dispatch.normalise_root

    def spy(value):
        seen.append((value, threading.get_ident()))
        return real(value)

    monkeypatch.setattr(dispatch, "normalise_root", spy)
    stray = "/Volumes/not-a-listed-project"
    for shown in (True, False):
        ok, detail = asyncio.run(d.set_board_project_shown(stray, shown))
        assert not ok and "not enrolled" in detail
    assert all(thread != main for value, thread in seen if value == stray)
    assert not store.exists()


def test_a_symlinked_spelling_of_a_published_root_is_stored_as_the_published_root(
        tmp_path, monkeypatch):
    d, (jar,), store, _published = _strip(tmp_path, monkeypatch, "jar")
    link = tmp_path / "jar-link"
    link.symlink_to(jar)
    ok, _detail = asyncio.run(d.set_board_project_shown(str(link), False))
    assert ok
    assert json.loads(store.read_text())["hidden"] == [jar]


def test_an_unenrolment_republishes_the_board_so_the_rail_drops_it(monkeypatch):
    """Un-enrolling from Settings (or the rail's context menu) republishes the
    board at once: the rail lists enrolled projects only, and without the
    republish the tile stayed until the board next changed. A refused
    un-enrolment republishes nothing."""
    from unittest.mock import AsyncMock, MagicMock

    from dark_army_daemon import enrollment

    daemon = MagicMock()
    daemon._publish_board = AsyncMock()
    srv = _door(daemon)
    monkeypatch.setattr(enrollment, "unenroll", lambda root: (True, "un-enrolled"))
    status, _ctype, out = asyncio.run(srv._enrollment("unenroll_project", "/tmp/x"))
    assert status == 200 and json.loads(out)["ok"] is True
    daemon._publish_board.assert_awaited_once_with()

    daemon._publish_board.reset_mock()
    monkeypatch.setattr(enrollment, "unenroll", lambda root: (False, "not enrolled"))
    status, _ctype, _out = asyncio.run(srv._enrollment("unenroll_project", "/tmp/x"))
    assert status == 409
    daemon._publish_board.assert_not_awaited()

    daemon._publish_board = AsyncMock(side_effect=RuntimeError("boom"))
    monkeypatch.setattr(enrollment, "unenroll", lambda root: (True, "un-enrolled"))
    status, _ctype, _out = asyncio.run(srv._enrollment("unenroll_project", "/tmp/x"))
    assert status == 200


# --- open cards put their project on the rail (19 Dec 2026) -------------------

from dark_army_daemon.board import BoardStore  # noqa: E402


def test_a_project_with_an_open_card_is_on_the_list_and_done_ones_are_not(
        tmp_path, monkeypatch):
    """`meeting-dictation` had three cards and no session, and was missing
    from the rail: an enrolled project with work not yet in Done is shown."""
    d, (dictation, finished), store_path, _ = _strip(
        tmp_path, monkeypatch, "meeting-dictation", "finished")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        store.create({"title": "build it", "project": "meeting-dictation",
                      "root": dictation})
        old, _ = store.create({"title": "old", "project": "finished",
                               "root": finished})
        store.move(old["id"], "done")
        d._board = store
        assert d._board_projects() == [
            {"name": "meeting-dictation", "root": dictation}]
        assert [p["root"] for p in d._addable_projects(d._board_projects())] == [
            finished]
    finally:
        store.close()


def test_x_still_hides_a_project_with_open_cards(tmp_path, monkeypatch):
    d, (dictation,), store_path, _ = _strip(tmp_path, monkeypatch, "dictation")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        store.create({"title": "build it", "project": "dictation",
                      "root": dictation})
        d._board = store
        ok, _ = asyncio.run(d.set_board_project_shown(dictation, False))
        assert ok
        assert d._board_projects() == []
    finally:
        store.close()


def test_an_unreadable_board_leaves_the_other_sources(tmp_path, monkeypatch):
    d, (trains,), _, _ = _strip(tmp_path, monkeypatch, "trains")

    class Broken:
        def open_card_roots(self):
            raise RuntimeError("disk gone")

    d._board = Broken()
    d._agents_snapshot_cache = {"running": [{"cwd": trains}]}
    assert [p["root"] for p in d._board_projects()] == [trains]


def test_a_session_in_a_subfolder_opens_its_project_not_the_subfolder(
        tmp_path, monkeypatch):
    """19 Dec 2026: a session working in `dark-army/host` put a tile named
    `host` on the rail. The real `root_enrolled` returns the containing
    enrolled root; the list must carry that root, once."""
    army = tmp_path / "dark-army"
    sub = army / "host"
    sub.mkdir(parents=True)
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    owner = os.path.realpath(army)
    monkeypatch.setattr(
        enrollment, "root_enrolled",
        lambda root: owner if os.path.realpath(root).startswith(owner) else "")
    d._agents_snapshot_cache = {"running": [{"cwd": str(sub)},
                                            {"cwd": str(army)}]}
    assert d._board_projects() == [{"name": "dark-army", "root": owner}]


def test_hiding_the_project_hides_a_session_in_its_subfolder(tmp_path, monkeypatch):
    d, (army,), _, _ = _strip(tmp_path, monkeypatch, "dark-army")
    (tmp_path / "dark-army" / "host").mkdir()
    monkeypatch.setattr(
        enrollment, "root_enrolled",
        lambda root: army if os.path.realpath(root).startswith(army) else "")
    asyncio.run(d.set_board_project_shown(army, False))
    d._agents_snapshot_cache = {"running": [{"cwd": os.path.join(army, "host")}]}
    assert d._board_projects() == []
