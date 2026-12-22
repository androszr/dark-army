# host/tests/test_adhoc_terminal_app.py
"""+ TERMINAL follows the Terminal app launcher.

With "Where Start opens its terminal" set to the Terminal app, a card-less
start opens a real Terminal window in the project's folder, so a person can
close every editor and still start an assistant in any enrolled project from
Dark Army. The other launchers keep Dark Army's own terminal, as before. The
launch bound is released as soon as the session the receipt names reports in,
so a second window in the same project does not wait out the bind window.
"""

import os
import time

import pytest

from dark_army_daemon import dispatch
from dark_army_daemon import enrollment
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "model-trains"
    root.mkdir()
    return root


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.board_dispatch_enabled = True
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    try:
        yield d, store
    finally:
        store.close()


def _enrol(monkeypatch, *roots):
    normalised = {dispatch.normalise_root(str(r)) for r in roots}
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: set(normalised))

    def label(cwd: str) -> str:
        cwd = dispatch.normalise_root(str(cwd or ""))
        return os.path.basename(cwd) if cwd in normalised else ""

    monkeypatch.setattr(enrollment, "enrolled_label", label)


def _stub(monkeypatch, opened, *, receipt=5151):
    """Record both spawners; open nothing."""
    async def local(root, argv, name, *, stamp="", **_kw):
        opened.append(("own", root, list(argv), stamp))
        return True, "bob-terminal", 4242

    async def terminal_app(root, argv, name, *, stamp="", **_kw):
        opened.append(("terminal", root, list(argv), stamp))
        return True, "a Terminal window", receipt

    monkeypatch.setattr(dispatch, "spawn_local", local)
    monkeypatch.setattr(dispatch, "spawn_terminal_app", terminal_app)
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: f"/usr/local/bin/{tool}")


@pytest.mark.asyncio
async def test_the_terminal_launcher_opens_a_terminal_window(
        daemon, project, monkeypatch):
    d, _store = daemon
    d.board_launcher = "terminal"
    opened: list = []
    _enrol(monkeypatch, project)
    _stub(monkeypatch, opened)

    ok, detail = await d.open_adhoc_terminal(str(project), "claude")
    assert ok, detail
    assert [o[0] for o in opened] == ["terminal"]
    kind, root, argv, stamp = opened[0]
    assert root == str(project)
    assert argv == ["/usr/local/bin/claude", "--remote-control="]
    assert stamp  # still says Dark Army opened it
    entry = next(iter(d._adhoc_launches.values()))
    assert entry["pid"] == 5151
    assert entry["handle"] == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("launcher", ["own", "editor", ""])
async def test_other_launchers_keep_dark_armys_own_terminal(
        daemon, project, monkeypatch, launcher):
    d, _store = daemon
    d.board_launcher = launcher
    opened: list = []
    _enrol(monkeypatch, project)
    _stub(monkeypatch, opened)

    ok, detail = await d.open_adhoc_terminal(str(project), "claude")
    assert ok, detail
    assert [o[0] for o in opened] == ["own"]


@pytest.mark.asyncio
async def test_the_bound_is_held_until_the_receipts_session_reports_in(
        daemon, project, monkeypatch):
    d, store = daemon
    d.board_launcher = "terminal"
    opened: list = []
    _enrol(monkeypatch, project)
    _stub(monkeypatch, opened)

    ok, _ = await d.open_adhoc_terminal(str(project), "claude")
    assert ok
    cards = store.cards() if hasattr(store, "cards") else []
    held = d._launch_inflight(cards)
    assert any(str(c["id"]).startswith("adhoc:") for c in held)

    # The session the helper exec'd reports in under the receipt's pid.
    d._session_states["s-1"] = {"pid": 5151}
    released = d._launch_inflight(cards)
    assert not any(str(c["id"]).startswith("adhoc:") for c in released)
    assert d._adhoc_launches == {}


@pytest.mark.asyncio
async def test_a_receiptless_launch_is_still_bounded_by_the_window(
        daemon, project, monkeypatch):
    d, store = daemon
    d.board_launcher = "terminal"
    opened: list = []
    _enrol(monkeypatch, project)
    _stub(monkeypatch, opened, receipt=None)

    ok, _ = await d.open_adhoc_terminal(str(project), "claude")
    assert ok
    cards = store.cards() if hasattr(store, "cards") else []
    assert any(str(c["id"]).startswith("adhoc:")
               for c in d._launch_inflight(cards))
    for entry in d._adhoc_launches.values():
        entry["at"] = time.time() - dispatch.DISPATCH_BIND_WINDOW - 1
    assert not any(str(c["id"]).startswith("adhoc:")
                   for c in d._launch_inflight(cards))
