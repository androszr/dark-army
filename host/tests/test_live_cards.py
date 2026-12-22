"""The board's Live group (docs/deploy.md, *Live*): `live_cards` and the
deploy mixin's `_live_note` / `clear_live`."""

import asyncio
import json
import os
import threading
import time
import types

from dark_army_daemon import enrollment
from dark_army_daemon import live_cards
from dark_army_daemon import paths
from dark_army_daemon.daemon_deploy import DeployVerbsMixin

DAY = 86400.0


def _card(cid, title="T", project="proj", updated_at=100.0):
    return {"id": cid, "title": title, "project": project,
            "updated_at": updated_at}


def test_mark_keeps_the_first_moment_and_shows_for_seven_days():
    state, changed = live_cards.mark(live_cards.empty(), [_card("a")], 1000.0)
    assert changed
    state, changed = live_cards.mark(state, [_card("a")], 5000.0)
    assert not changed
    assert state["cards"]["a"]["at"] == 1000.0
    assert [r["id"] for r in live_cards.shown(state, 1000.0 + 6 * DAY)] == ["a"]
    assert live_cards.shown(state, 1000.0 + 7 * DAY) == []


def test_clear_retires_shown_cards_and_they_stay_off_done():
    state, _ = live_cards.mark(live_cards.empty(),
                               [_card("a"), _card("b")], 1000.0)
    state, n = live_cards.clear(state, 1001.0)
    assert n == 2
    assert live_cards.shown(state, 1001.0) == []
    # Cleared cards are still recorded, so never re-added and off Done.
    state, changed = live_cards.mark(state, [_card("a")], 1002.0)
    assert not changed
    section = live_cards.section(state, 1002.0, ["a", "zzz"])
    assert section["cards"] == [] and section["off_done"] == ["a"]
    _state, n = live_cards.clear(state, 1003.0)
    assert n == 0


def test_expired_card_is_off_done_too():
    state, _ = live_cards.mark(live_cards.empty(), [_card("a")], 0.0 + 1)
    section = live_cards.section(state, 8 * DAY, ["a"])
    assert section["cards"] == [] and section["off_done"] == ["a"]


def test_parse_is_tolerant():
    assert live_cards.parse(None) == live_cards.empty()
    assert live_cards.parse({"cards": []}) == live_cards.empty()
    got = live_cards.parse({"cards": {"a": {"at": "x"}, "b": {"at": 5,
                                                             "new": 1}},
                            "later": True})
    assert list(got["cards"]) == ["b"]


def test_prune_drops_old_records():
    state, _ = live_cards.mark(live_cards.empty(), [_card("old")], 1.0)
    state, _ = live_cards.mark(state, [_card("new")], 70 * DAY)
    assert list(live_cards.prune(state, 70 * DAY)["cards"]) == ["new"]


def test_deployed_candidates_needs_absent_and_written_before_the_read():
    cards = [_card("pushed", updated_at=10.0),
             _card("unpushed", updated_at=10.0),
             _card("late", updated_at=50.0)]
    got = live_cards.deployed_candidates(cards, ["unpushed"], read_at=20.0)
    assert [c["id"] for c in got] == ["pushed"]


class _Store:
    def __init__(self, cards):
        self.cards = cards

    def get(self, card_id):
        return next((c for c in self.cards if c["id"] == card_id), None)

    def merged_done_since(self, since, limit=200):
        return list(self.cards)

    def done_count_among(self, ids):
        return len([c for c in self.cards if c["id"] in set(ids)])


def _daemon(tmp_path, monkeypatch, cards):
    monkeypatch.setattr(paths, "LIVE_CARDS_PATH", tmp_path / "live.json")
    d = types.SimpleNamespace()
    d._board = _Store(cards)
    d._deploy_lock = threading.Lock()
    d.events = []
    d.track_event = lambda e, p=None, **kw: d.events.append((e, p))
    for name in ("_live_state", "_live_note", "live_snapshot",
                 "_deploy_lock_get", "clear_live", "_live_scope_of",
                 "_live_card_roots", "_live_backfill_roots",
                 "_live_shown_scopes", "_track_live_hidden"):
        setattr(d, name, types.MethodType(getattr(DeployVerbsMixin, name), d))
    return d


def _reading(**kw):
    base = {"root": "/x/proj", "project": "proj", "branch": "main",
            "trunk": "main", "remote": "origin", "tracked": True,
            "more": 0, "cards": []}
    base.update(kw)
    return base


def test_live_note_records_pushed_cards_and_saves(tmp_path, monkeypatch):
    d = _daemon(tmp_path, monkeypatch,
                [_card("a", updated_at=1.0), _card("b", updated_at=1.0),
                 _card("other", project="else", updated_at=1.0)])
    read_at = time.time()
    assert d._live_note([(read_at, _reading(cards=[{"id": "b"}]))])
    saved = json.loads((tmp_path / "live.json").read_text())
    assert list(saved["cards"]) == ["a"]
    snap = d.live_snapshot(["a", "b"])
    assert [c["id"] for c in snap["cards"]] == ["a"]
    assert snap["off_done"] == ["a"]
    assert snap["done_recorded"] == 1
    # The same reading again changes nothing.
    assert not d._live_note([(read_at, _reading(cards=[{"id": "b"}]))])


def test_live_note_ignores_untrustworthy_readings(tmp_path, monkeypatch):
    d = _daemon(tmp_path, monkeypatch, [_card("a", updated_at=1.0)])
    now = time.time()
    for bad in (_reading(more=3), _reading(tracked=False),
                _reading(remote=""), _reading(branch="feature")):
        assert not d._live_note([(now, bad)])
    assert not (tmp_path / "live.json").exists()


def test_clear_live_retires_and_publishes(tmp_path, monkeypatch):
    d = _daemon(tmp_path, monkeypatch, [_card("a", updated_at=1.0)])
    published = []

    async def publish():
        published.append(True)
    d._publish_board = publish
    d._live_note([(time.time(), _reading())])
    ok, detail = asyncio.run(d.clear_live())
    assert ok and detail == "Cleared 1 from Live." and published
    ok, detail = asyncio.run(d.clear_live())
    assert not ok and detail == live_cards.NOTHING_TO_CLEAR


def test_done_count_among_counts_done_cards_only(tmp_path):
    from dark_army_daemon.board import BoardStore
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    a, _ = store.create({"title": "A", "project": "p"})
    b, _ = store.create({"title": "B", "project": "p"})
    store._conn.execute("UPDATE cards SET column_name = 'done' WHERE id = ?",
                        (a["id"],))
    store._conn.commit()
    assert store.done_count_among([a["id"], b["id"], "nope"]) == 1
    assert store.done_count_among([]) == 0


# --- one project -------------------------------------------------------------


def _projects(tmp_path, monkeypatch, *names):
    out = {}
    for name in names:
        folder = os.path.realpath(str(tmp_path / "work" / name))
        os.makedirs(folder, exist_ok=True)
        out[name] = folder
    monkeypatch.setattr(enrollment, "enrolled_roots",
                        lambda: set(out.values()))
    return out


def _publishing(d):
    async def publish():
        return None
    d._publish_board = publish
    return d


def test_a_project_hide_retires_only_that_projects_rows(tmp_path, monkeypatch):
    roots = _projects(tmp_path, monkeypatch, "a", "b")
    cards = [dict(_card("x", project="a"), root=roots["a"]),
             dict(_card("y", project="b"), root=roots["b"])]
    d = _publishing(_daemon(tmp_path, monkeypatch, cards))
    state, _ = live_cards.mark(live_cards.empty(), cards, time.time())
    d._live_cards = state
    scopes = d.live_snapshot([])["scopes"]
    assert [(s["project"], s["count"]) for s in scopes] == [("a", 1), ("b", 1)]
    ok, detail = asyncio.run(d.clear_live(root=roots["a"]))
    assert ok and detail == \
        "Hid 1 from Live for a. No card was deleted."
    assert [r["id"] for r in live_cards.shown(d._live_cards, time.time())] \
        == ["y"]
    assert len(d._board.cards) == 2
    ok, detail = asyncio.run(d.clear_live(root=roots["a"]))
    assert not ok and detail == live_cards.NOTHING_TO_CLEAR


def test_a_folder_that_is_not_a_project_hides_nothing(tmp_path, monkeypatch):
    roots = _projects(tmp_path, monkeypatch, "a")
    cards = [dict(_card("x", project="a"), root=roots["a"])]
    d = _publishing(_daemon(tmp_path, monkeypatch, cards))
    d._live_cards, _ = live_cards.mark(live_cards.empty(), cards, time.time())
    ok, _ = asyncio.run(d.clear_live(root=str(tmp_path / "elsewhere")))
    assert not ok
    assert not d._live_cards["cards"]["x"]["cleared"]


def test_live_note_stamps_the_root_and_backfill_fills_blank_ones(
        tmp_path, monkeypatch):
    roots = _projects(tmp_path, monkeypatch, "proj")
    cards = [_card("a", updated_at=1.0)]
    d = _daemon(tmp_path, monkeypatch, cards)
    assert d._live_note([(time.time(), _reading(root=roots["proj"]))])
    assert d._live_cards["cards"]["a"]["root"] == roots["proj"]
    d._live_cards["cards"]["a"]["root"] = ""
    cards[0]["root"] = roots["proj"]
    d._live_backfill_roots()
    assert d._live_cards["cards"]["a"]["root"] == roots["proj"]
    assert live_cards.load(tmp_path / "live.json")["cards"]["a"]["root"] \
        == roots["proj"]


def test_an_old_record_without_a_root_loads_and_an_ambiguous_label_waits(
        tmp_path, monkeypatch):
    roots = _projects(tmp_path, monkeypatch, "one/proj", "two/proj", "solo")
    old = live_cards.parse({"cards": {
        "amb": {"at": time.time(), "project": "proj"},
        "lone": {"at": time.time(), "project": "solo"}}})
    assert old["cards"]["amb"]["root"] == ""
    d = _publishing(_daemon(tmp_path, monkeypatch, []))
    d._live_cards = old
    assert d._live_scope_of(old["cards"]["amb"]) == ""
    assert d._live_scope_of(old["cards"]["lone"]) == roots["solo"]
    ok, _ = asyncio.run(d.clear_live(root=roots["one/proj"]))
    assert not ok
    ok, detail = asyncio.run(d.clear_live())
    assert ok and detail == "Cleared 2 from Live."
