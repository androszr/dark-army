"""`start_epic`: one press, one session, the epic's own order.

The seam is `test_board_batch_start.py`'s: a real `BoardStore`, the spawner
stubbed. `docs/epics.md`.
"""

import time
from pathlib import Path

import pytest

from dark_army_daemon import daemon_board, dispatch
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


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
    try:
        yield d, store
    finally:
        store.close()


def _plan(project: Path, name: str) -> str:
    path = project / "plans" / f"{name}.md"
    path.write_text(f"# {name}\n\n- **Stages:** bc-implementer\n")
    return str(path)


def _make(store, project, title, *, planned=True, **kw):
    fields = {"title": title, "project": "bob", "prompt": "go",
              "tool": "claude", "root": str(project), "column_name": "prep"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    if planned:
        card, detail = store.attach_plan(
            card["id"], _plan(project, title.replace(" ", "-")), "")
        assert card is not None, detail
    time.sleep(0.002)
    return card


def _stub_spawn(d, monkeypatch, project, opened):
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(project)})
    monkeypatch.setattr(dispatch, "resolve_executable", lambda tool: "/bin/claude")

    async def accept(root, argv, name, **_kw):
        opened.append({"root": root, "argv": list(argv), "name": name})
        return True, "opened", None

    monkeypatch.setattr(dispatch, "spawn_local", accept)


def _epic(store, project, cards):
    epic, detail = store.create_epic(str(project), "bob", "The epic", "person",
                                     [c["id"] for c in cards])
    assert epic is not None, detail
    return epic


@pytest.mark.asyncio
async def test_epic_start_spawns_once_in_epic_order(daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, project, opened)
    a, b, c = (_make(store, project, n) for n in ("alpha", "beta", "gamma"))
    # Board order is a, b, c; the epic's order is c, a, b (ranks 3,1,2 -> b first).
    epic = _epic(store, project, [c, a, b])
    ok, detail = await d.start_epic(epic["id"])
    assert ok, detail
    assert len(opened) == 1
    prompt = opened[0]["argv"][-1]
    assert prompt.startswith("/buildidea batch: implement")
    assert prompt.index("gamma") < prompt.index("alpha") < prompt.index("beta")
    head = store.get(c["id"])
    assert head["column_name"] == "in_progress" and head["batch_rank"] == "1"
    assert store.get(a["id"])["batch_rank"] == "2"
    assert store.get(b["id"])["batch_rank"] == "3"
    assert "gamma started · 2 waiting" in detail
    assert "tick" not in detail


@pytest.mark.asyncio
async def test_a_member_waiting_on_a_later_ranked_member_goes_after_it(
        daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, project, opened)
    a, b, c = (_make(store, project, n) for n in ("alpha", "beta", "gamma"))
    store.update(a["id"], {"blocked_by": c["id"]})
    epic = _epic(store, project, [a, b, c])
    ok, detail = await d.start_epic(epic["id"])
    assert ok, detail
    assert store.get(b["id"])["batch_rank"] == "1"
    assert store.get(c["id"])["batch_rank"] == "2"
    assert store.get(a["id"])["batch_rank"] == "3"


@pytest.mark.asyncio
async def test_prep_members_are_left_behind_and_named(daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, project, opened)
    a, b = _make(store, project, "alpha"), _make(store, project, "beta")
    raw1 = _make(store, project, "raw one", planned=False)
    raw2 = _make(store, project, "raw two", planned=False)
    epic = _epic(store, project, [a, raw1, b, raw2])
    ok, detail = await d.start_epic(epic["id"])
    assert ok, detail
    assert "2 still in Prep without a plan were left behind" in detail
    assert store.get(raw1["id"])["column_name"] == "prep"
    assert store.get(raw1["id"])["batch_id"] == ""


@pytest.mark.asyncio
async def test_nine_planned_start_eight_and_name_the_ninth(
        daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, project, opened)
    cards = [_make(store, project, f"card {i}") for i in range(9)]
    epic = _epic(store, project, cards)
    ok, detail = await d.start_epic(epic["id"])
    assert ok, detail
    assert "1 past the eight was left for next time" in detail
    assert store.get(cards[8]["id"])["batch_id"] == ""
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_one_planned_card_goes_through_dispatch_card(
        daemon, project, monkeypatch):
    d, store = daemon
    seen: list = []

    async def fake_dispatch(card_id, **kw):
        seen.append(card_id)
        return True, "Started"

    async def no_batch(*a, **k):
        raise AssertionError("one card is no batch")

    monkeypatch.setattr(d, "dispatch_card", fake_dispatch)
    monkeypatch.setattr(d, "start_cards", no_batch)
    a = _make(store, project, "alpha")
    raw = _make(store, project, "raw", planned=False)
    epic = _epic(store, project, [a, raw])
    ok, detail = await d.start_epic(epic["id"])
    assert ok and seen == [a["id"]]
    assert "1 still in Prep without a plan was left behind" in detail


@pytest.mark.asyncio
async def test_nothing_planned_is_refused_in_words(daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, project, opened)
    raw = _make(store, project, "raw", planned=False)
    epic = _epic(store, project, [raw])
    ok, detail = await d.start_epic(epic["id"])
    assert not ok and detail == daemon_board.EPIC_NOTHING_PLANNED_REFUSAL
    assert opened == []


@pytest.mark.asyncio
async def test_dispatch_off_and_unknown_epic_are_refused(daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, project, opened)
    cards = [_make(store, project, n) for n in ("a1", "a2")]
    epic = _epic(store, project, cards)
    ok, detail = await d.start_epic("no-such-epic")
    assert not ok and detail == daemon_board.EPIC_UNKNOWN_REFUSAL
    d.board_dispatch_enabled = False
    ok, detail = await d.start_epic(epic["id"])
    assert not ok and "not allowed to start sessions" in detail
    assert opened == []


@pytest.mark.asyncio
async def test_a_single_start_on_a_member_starts_only_that_card(
        daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, project, opened)
    a, b = _make(store, project, "alpha"), _make(store, project, "beta")
    _epic(store, project, [a, b])
    ok, detail = await d.dispatch_card(a["id"])
    assert ok, detail
    assert len(opened) == 1
    assert store.get(a["id"])["column_name"] == "in_progress"
    assert store.get(b["id"])["column_name"] == "backlog"
    assert store.get(b["id"])["batch_id"] == ""


@pytest.mark.asyncio
async def test_too_few_words_never_say_tick_for_an_epic(daemon, project, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, project, opened)
    a = _make(store, project, "alpha")
    b = _make(store, project, "beta", planned=False, column_name="backlog")
    ok, detail = await d.start_cards([a["id"], b["id"]], keep_order=True,
                                     too_few=daemon_board.EPIC_START_TOO_FEW_REFUSAL)
    assert not ok and "tick" not in detail
    assert "starts two or more planned cards" in detail
