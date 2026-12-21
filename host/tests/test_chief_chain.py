"""The Chief Agent's chain — the cards his hand-offs started and the last
that finished (`chief_chain.py`, `docs/chief-agent.md`, *Surfaces*)."""

from __future__ import annotations

import json
import time

from dark_army_daemon import chief_chain as cc
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

NOW = 1_000_000.0
TABS = [("main", "s-main"), ("t2", "s-two")]


def _start(card, ts, sid="s-two", action="start", ok=True, **detail):
    return {"kind": "handoff_action", "ts": ts, "card_id": card,
            "session_id": sid, "title": "", "nickname": "",
            "detail": {"action": action, "ok": ok, **detail}}


def _chief_start(card, ts):
    return {"kind": "chief_card_started", "ts": ts, "card_id": card,
            "session_id": "s-chief", "title": "T", "nickname": "", "detail": {}}


def _done(card, ts, title="Design", nick="Cipher"):
    return {"kind": "card_done", "ts": ts, "card_id": card, "title": title,
            "nickname": nick, "session_id": "s-card", "detail": {}}


def _ids(out):
    return [c["card_id"] for c in out["cards"]]


def test_a_chief_start_is_a_chain_card_by_the_chief():
    out = cc.compose([_chief_start("c1", NOW - 5)], TABS, NOW)
    assert out["cards"] == [{"card_id": "c1", "by": "chief", "tab": "", "at": NOW - 5}]


def test_lead_start_names_the_tab_of_its_session():
    out = cc.compose([_start("c1", NOW - 5)], TABS, NOW)
    assert out["cards"] == [{"card_id": "c1", "by": "lead", "tab": "t2", "at": NOW - 5}]
    main = cc.compose([_start("c1", NOW - 5, sid="s-main")], TABS, NOW)
    assert main["cards"][0]["tab"] == "main"


def test_lead_start_new_tab_counts():
    out = cc.compose([_start("c1", NOW - 5, action="start_new_tab")], TABS, NOW)
    assert _ids(out) == ["c1"]


def test_lead_start_refused_or_direct_or_other_verbs_are_not_the_chain():
    entries = [
        _start("refused", NOW - 1, ok=False),
        _start("direct", NOW - 2, handoff=False),
        _start("refine", NOW - 3, action="refine"),
        _start("remove", NOW - 4, action="remove"),
    ]
    assert cc.compose(entries, TABS, NOW)["cards"] == []


def test_lead_start_from_before_the_handoff_flag_counts():
    assert _ids(cc.compose([_start("old", NOW - 9)], TABS, NOW)) == ["old"]
    assert _ids(cc.compose([_start("new", NOW - 9, handoff=True)], TABS, NOW)) == ["new"]


def test_lead_start_of_an_unknown_session_has_no_tab():
    out = cc.compose([_start("c1", NOW - 5, sid="s-cleared")], TABS, NOW)
    assert out["cards"][0]["tab"] == "" and out["cards"][0]["by"] == "lead"


def test_the_same_card_twice_is_one_record_the_newest():
    entries = [_start("c1", NOW - 1), _chief_start("c1", NOW - 50)]  # newest first
    out = cc.compose(entries, TABS, NOW)
    assert out["cards"] == [{"card_id": "c1", "by": "lead", "tab": "t2", "at": NOW - 1}]


def test_the_chain_is_capped_newest_first():
    entries = [_chief_start(f"c{i}", NOW - i) for i in range(1, cc.MAX_CARDS + 10)]
    out = cc.compose(entries, TABS, NOW)
    assert len(out["cards"]) == cc.MAX_CARDS
    assert _ids(out)[0] == "c1"


def test_landed_is_a_chain_card_done_inside_the_hour():
    entries = [_done("c1", NOW - 60), _chief_start("c1", NOW - 900)]
    out = cc.compose(entries, TABS, NOW)
    assert out["landed"] == [{"card_id": "c1", "title": "Design",
                              "nickname": "Cipher", "at": NOW - 60}]


def test_landed_outside_the_hour_or_not_in_the_chain_is_left_out():
    entries = [
        _done("late", NOW - cc.LANDED_WINDOW_SECONDS - 1),
        _done("stranger", NOW - 10),
        _chief_start("late", NOW - 7000), _chief_start("c9", NOW - 8000),
    ]
    assert cc.compose(entries, TABS, NOW)["landed"] == []


def test_landed_is_capped_at_three_newest_first():
    entries = [_done(f"c{i}", NOW - i * 10) for i in range(1, 7)]
    entries += [_chief_start(f"c{i}", NOW - 3000) for i in range(1, 7)]
    out = cc.compose(entries, TABS, NOW)
    assert [x["card_id"] for x in out["landed"]] == ["c1", "c2", "c3"]
    assert cc.MAX_LANDED == 3


def test_malformed_entries_are_skipped():
    entries = [
        {"kind": "chief_card_started", "card_id": "nots"},
        {"kind": "handoff_action", "ts": NOW - 1, "card_id": "c1",
         "session_id": "s-two", "detail": "not a dict"},
        {"kind": "chief_card_started", "ts": NOW - 2, "session_id": "x"},
        {"kind": "chief_card_started", "ts": "soon", "card_id": "c3"},
        {"kind": "chief_card_started", "ts": float("nan"), "card_id": "c4"},
        "junk", None, 7,
        _chief_start("ok", NOW - 3),
    ]
    assert _ids(cc.compose(entries, TABS, NOW)) == ["ok"]


def test_the_output_carries_no_session_id_or_word():
    entries = [_start("c1", NOW - 5, persons_word="deploy it"),
               _done("c1", NOW - 2)]
    out = cc.compose(entries, TABS, NOW)
    blob = json.dumps(out)
    for needle in ("session_id", "persons_word", "s-two", "s-card", "deploy it"):
        assert needle not in blob


def test_five_hundred_entries_compose_quickly():
    entries = [_chief_start(f"c{i}", NOW - i) if i % 2 else _done(f"c{i - 1}", NOW - i)
               for i in range(500)]
    began = time.perf_counter()
    out = cc.compose(entries, TABS, NOW)
    assert time.perf_counter() - began < 0.5
    assert len(out["cards"]) == cc.MAX_CARDS


def test_the_mission_snapshot_carries_the_chain(daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(d, "_mission_tabs_snapshot", lambda: [
        {"id": "t2", "session_id": "s-two", "alive": True}])

    class Log:
        def recent(self):
            return [_start("c1", time.time() - 5)]

    d._event_log = Log()
    snap = d.mission_snapshot()
    assert set(snap["chief_chain"]) == {"cards", "landed"}
    assert snap["chief_chain"]["cards"][0]["tab"] == "t2"


def test_no_diary_or_a_failing_one_is_an_empty_chain(daemon, monkeypatch):
    d, _store = daemon
    d._event_log = None
    assert d.mission_snapshot()["chief_chain"] == {"cards": [], "landed": []}

    class Broken:
        def recent(self):
            raise RuntimeError("disk")

    d._event_log = Broken()
    assert d.mission_snapshot()["chief_chain"] == {"cards": [], "landed": []}
