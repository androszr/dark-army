"""The board's Live group (docs/deploy.md, *Live*): `live_cards` and the
deploy mixin's `_live_note` / `clear_live`."""

import asyncio
import json
import threading
import time
import types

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

    def merged_done_since(self, since, limit=200):
        return list(self.cards)

    def done_count_among(self, ids):
        return len([c for c in self.cards if c["id"] in set(ids)])


def _daemon(tmp_path, monkeypatch, cards):
    monkeypatch.setattr(paths, "LIVE_CARDS_PATH", tmp_path / "live.json")
    d = types.SimpleNamespace()
    d._board = _Store(cards)
    d._deploy_lock = threading.Lock()
    for name in ("_live_state", "_live_note", "live_snapshot",
                 "_deploy_lock_get", "clear_live"):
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
