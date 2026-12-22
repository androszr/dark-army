"""A card whose run ended is started again by the ordinary Start.

The seam is `test_start_project.py`'s: a real `BoardStore` on a temp file with
`dispatch.spawn_local` stubbed, so "a terminal opened" is a fact. The person's
point of view: the agent stopped partway, the card sits in In progress, and
Start works again, unless that agent is still running.
"""

import time

import pytest

from dark_army_daemon import dispatch
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

pytestmark = pytest.mark.slow  # a start inspects the project with git

OLD = "s-old"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "plans").mkdir(parents=True)
    return root


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    d._agents_snapshot_cache = {"running": []}
    try:
        yield d, store
    finally:
        store.close()


def _stub_spawn(d, monkeypatch, opened, root):
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})
    monkeypatch.setattr(dispatch, "resolve_executable", lambda tool: "/bin/claude")

    async def accept(spawn_root, argv, name, **kw):
        opened.append({"argv": list(argv), "kw": dict(kw)})
        return True, "bob", None

    monkeypatch.setattr(dispatch, "spawn_local", accept)


def _ended(store, project, **extra):
    """An In-progress card with a plan whose run ended."""
    plan = project / "plans" / "p.md"
    plan.write_text("# p\n\n- **Stages:** bc-implementer\n")
    card, detail = store.create({
        "title": "do the thing", "project": "bob", "root": str(project),
        "prompt": "go", "tool": "claude", "column_name": "prep"})
    assert card is not None, detail
    card, detail = store.attach_plan(card["id"], str(plan), "")
    assert card is not None, detail
    fields = {"column_name": "in_progress", "session_id": OLD,
              "link_state": "ended", "session_ended_at": time.time() - 500}
    fields.update(extra)
    card, detail = store.update(card["id"], fields)
    assert card is not None, detail
    return store.get(card["id"])


@pytest.mark.asyncio
async def test_start_on_a_card_whose_run_ended_opens_a_new_run(
        daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, opened, project)
    events: list = []
    monkeypatch.setattr(d, "_log_card_event",
                        lambda card, kind, **kw: events.append((kind, kw)))
    card = _ended(store, project)

    ok, detail = await d.dispatch_card(card["id"])
    assert ok, detail
    assert len(opened) == 1
    got = store.get(card["id"])
    assert got["link_state"] == "dispatching"
    assert got["session_id"] == ""
    assert got["session_ended_at"] is None
    dispatched = [kw for kind, kw in events if kind == "card_dispatched"]
    assert dispatched and dispatched[0].get("restart") is True


@pytest.mark.asyncio
async def test_a_fresh_start_carries_no_restart_mark(daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, opened, project)
    events: list = []
    monkeypatch.setattr(d, "_log_card_event",
                        lambda card, kind, **kw: events.append((kind, kw)))
    card = _ended(store, project, session_id="", link_state="",
                  column_name="backlog", session_ended_at=None)
    ok, detail = await d.dispatch_card(card["id"])
    assert ok, detail
    dispatched = [kw for kind, kw in events if kind == "card_dispatched"]
    assert dispatched and "restart" not in dispatched[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("bucket,row", [
    ("running", {"session_id": OLD}),
    ("finished", {"session_id": OLD, "alive": True}),
])
async def test_start_is_refused_while_the_old_agent_is_still_running(
        daemon, project, monkeypatch, bucket, row):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, opened, project)
    d._agents_snapshot_cache = {bucket: [row]}
    card = _ended(store, project)
    ok, detail = await d.dispatch_card(card["id"])
    assert not ok
    assert "already being worked on" in detail
    assert opened == []
    assert store.get(card["id"])["session_id"] == OLD


@pytest.mark.asyncio
async def test_an_ended_batch_member_is_refused(daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, opened, project)
    card = _ended(store, project, batch_id="tok")
    ok, _detail = await d.dispatch_card(card["id"])
    assert not ok
    assert opened == []


@pytest.mark.asyncio
async def test_start_stays_off_when_dispatch_is_off(daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, opened, project)
    d.board_dispatch_enabled = False
    card = _ended(store, project)
    ok, _detail = await d.dispatch_card(card["id"])
    assert not ok
    assert opened == []


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["start", "start_new_tab"])
async def test_handoff_start_works_on_an_ended_card(
        daemon, project, monkeypatch, action):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, opened, project)
    card = _ended(store, project)
    monkeypatch.setattr(d, "_lead_may", lambda sid, card: (True, "handed"))
    ok, detail, _title, via, refused = await d._handoff_card(
        action, {"card_id": card["id"]}, "lead-main")
    assert ok, detail
    assert (via, refused) == ("handed", False)
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_ask_start_admits_an_ended_card_and_refuses_a_live_one(
        daemon, project, monkeypatch):
    d, store = daemon
    monkeypatch.setattr(d, "_is_mission_session", lambda sid: True)
    d.board_dispatch_enabled = True
    ended = _ended(store, project)
    card, detail = await d.ask_start("lead", ended["id"])
    assert card is not None, detail
    live = _ended(store, project, link_state="live")
    card, detail = await d.ask_start("lead", live["id"])
    assert card is None
    assert "already being worked on" in detail


def test_a_late_reconcile_cannot_take_a_restarted_card_back(daemon, project):
    _d, store = daemon
    card = _ended(store, project)
    store.update(card["id"], {"link_state": "dispatching", "session_id": "",
                              "session_ended_at": None}, bump=False)
    moved, why = store.mark_live(card["id"], OLD)
    assert moved is None and why
    assert store.get(card["id"])["link_state"] == "dispatching"


def test_mark_live_with_the_matching_session_writes_live(daemon, project):
    _d, store = daemon
    card = _ended(store, project)
    moved, _why = store.mark_live(card["id"], OLD)
    assert moved is not None
    got = store.get(card["id"])
    assert got["link_state"] == "live" and got["session_ended_at"] is None


@pytest.mark.asyncio
async def test_no_snapshot_yet_keeps_the_ended_card_refused(
        daemon, project, monkeypatch):
    """Just after a daemon restart nothing is known about who is alive."""
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, opened, project)
    d._agents_snapshot_cache = {}
    card = _ended(store, project)
    ok, detail = await d.dispatch_card(card["id"])
    assert not ok
    assert "already being worked on" in detail
    assert opened == []


@pytest.mark.asyncio
async def test_ask_start_refuses_an_ended_card_before_any_snapshot(
        daemon, project, monkeypatch):
    d, store = daemon
    monkeypatch.setattr(d, "_is_mission_session", lambda sid: True)
    d.board_dispatch_enabled = True
    d._agents_snapshot_cache = {}
    card = _ended(store, project)
    got, detail = await d.ask_start("lead", card["id"])
    assert got is None
    assert "already being worked on" in detail
