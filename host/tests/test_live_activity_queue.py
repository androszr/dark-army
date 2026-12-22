# host/tests/test_live_activity_queue.py
"""The Lock Screen card says how many questions wait in the queue.

`docs/phone-contract.md`, *The waiting agent is a Live Activity*, and
`docs/transport-contract.md`, *The buzz has a live-card leg*. The fleet card
carries three more closed fields from the Chief Agent's question queue
(`chief_asks_snapshot()`): `queue_count`, `queue_top_source` (the first
`blocking` item's asker kind: `delegate`, `card` or `chief`) and
`queue_top_since` (its stamp, whole seconds). The question's words, the
asker's name, the options and every id stay on the Mac. The Mac composes,
the connector joins from the closed set, `push.js` writes from the same set,
the phone decodes optionally; a malformed field is dropped and the card kept.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

from dark_army_daemon import (devices, live_activity, paths, relay,
                              relay_client)

ROOT = Path(__file__).resolve().parents[2]
PUSH_JS = ROOT / "relay" / "api" / "push.js"
SHARED = ROOT / "ios" / "Shared" / "NeedsYouActivity.swift"
RULE = ROOT / "ios" / "BobPhone" / "LiveActivity.swift"

SECRET = "the-secret-phrase-7731"


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    from dark_army_daemon.daemon import BobDaemon
    monkeypatch.setattr(BobDaemon, "_schedule_agents_push", lambda self: None)
    monkeypatch.setattr(paths, "RELAY_PATH", tmp_path / "relay.json")
    monkeypatch.setattr(paths, "DEVICES_PATH", tmp_path / "devices.json")
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(paths, "CHIEF_QUEUE_PATH", tmp_path / "chief-queue.json")
    relay.reset()
    devices.reset()
    yield
    relay.reset()
    devices.reset()


def _item(lane="blocking", source="delegate", at=1_700_000_000.9, **over):
    base = {"id": "d" + SECRET, "who": "Lead Agents (" + SECRET + ")",
            "question": SECRET, "about": SECRET,
            "options": [{"label": SECRET, "detail": SECRET}],
            "at": at, "lane": lane, "source": source, "group": "g",
            "group_label": SECRET, "group_bulk": False, "expires_at": 0.0,
            "card_id": ""}
    base.update(over)
    return base


# --- the pure reading ---------------------------------------------------------


def test_an_unknown_queue_is_absent_and_an_empty_one_is_a_zero():
    assert live_activity.queue_fields(None) == {}
    assert live_activity.queue_fields("nope") == {}
    assert live_activity.queue_fields([]) == {"queue_count": 0}


def test_count_and_top_from_a_leads_question():
    out = live_activity.queue_fields([_item()])
    assert out == {"queue_count": 1, "queue_top_source": "delegate",
                   "queue_top_since": 1_700_000_000}


def test_the_count_includes_risky_and_next_and_no_blocking_means_no_top():
    items = [_item("risky", "chief"), _item("next", "chief")]
    assert live_activity.queue_fields(items) == {"queue_count": 2}


def test_the_top_is_the_first_blocking_item_in_list_order_not_the_oldest():
    items = [_item("risky", "chief", at=5.0),
             _item("blocking", "card", at=2_000.0),
             _item("blocking", "delegate", at=1_000.0)]
    out = live_activity.queue_fields(items)
    assert out["queue_top_source"] == "card"
    assert out["queue_top_since"] == 2_000


def test_an_off_set_source_gives_no_top_keys():
    out = live_activity.queue_fields([_item(source="mystery")])
    assert out == {"queue_count": 1}


@pytest.mark.parametrize("at", [0, -3, float("nan"), float("inf"), None, "x",
                                True])
def test_a_bad_stamp_gives_no_since(at):
    out = live_activity.queue_fields([_item(at=at)])
    assert out["queue_top_source"] == "delegate"
    assert "queue_top_since" not in out


def test_the_count_is_clamped_at_ninety_nine():
    out = live_activity.queue_fields([_item("next", "chief")] * 150)
    assert out["queue_count"] == live_activity.QUEUE_COUNT_MAX == 99


def test_a_snoozed_item_is_neither_counted_nor_the_top():
    # The daemon's wire puts snoozed items last; the card counts the awake
    # ones only, as the Mac's briefcase badge and the phone's Queue do.
    items = [_item("risky", "chief"),
             _item("blocking", "card", at=2_000.0, snoozed_until=9e9),
             _item("blocking", "delegate", at=3_000.0, snoozed_until=8e9)]
    assert live_activity.queue_fields(items) == {"queue_count": 1}
    awake = [_item("blocking", "delegate", at=4_000.0, snoozed_until=0.0)]
    assert live_activity.queue_fields(awake + items[1:]) == {
        "queue_count": 1, "queue_top_source": "delegate",
        "queue_top_since": 4_000}


def test_a_non_dict_entry_is_not_counted():
    assert live_activity.queue_fields([_item(), "x", None])["queue_count"] == 1


def test_no_words_reach_the_card():
    items = [_item(), _item("next", "chief")]
    queue = live_activity.queue_fields(items)
    state = live_activity.fleet_state({"attention": 1, "working": 1}, {},
                                      live_activity.empty_face(0), queue)
    assert SECRET not in json.dumps(state)
    assert SECRET not in json.dumps(queue)
    assert set(queue) <= set(live_activity.QUEUE_KEYS)


def test_no_card_name_reaches_the_card_either(monkeypatch):
    d = _daemon()
    title = "Secret card name"
    d._board_state = {"cards": [{"id": "3751d995" + "a" * 24,
                                 "title": title}]}
    d._chief_state()["open_asks"] = [{
        "id": "1", "question": "Ship 3751d995?", "source": "delegate",
        "lane": "blocking", "at": 1_700_000_000}]
    wire = d.chief_asks_snapshot()
    assert title in wire[0]["question"]
    queue = live_activity.queue_fields(wire)
    assert title not in json.dumps(queue) and "3751d995" not in json.dumps(queue)


def test_fleet_state_without_a_queue_is_todays_state():
    counts = {"attention": 1, "working": 2, "idle": 3}
    face = live_activity.empty_face(0)
    plain = live_activity.fleet_state(counts, {}, face)
    assert plain == live_activity.fleet_state(counts, {}, face, None)
    assert not set(plain) & set(live_activity.QUEUE_KEYS)
    with_queue = live_activity.fleet_state(counts, {}, face, {"queue_count": 2})
    assert with_queue["queue_count"] == 2
    # Shape 1 never carries a queue key.
    state = live_activity.content_state(
        {"session_id": "s", "nickname": "Vex", "kind": "attention"}, "", 1.0)
    assert not set(state) & set(live_activity.QUEUE_KEYS)


def test_a_queue_change_is_a_different_card_sent_at_once():
    a = live_activity.fleet_state({"attention": 1}, {},
                                  live_activity.empty_face(0),
                                  {"queue_count": 1})
    b = {**a, "queue_count": 2}
    assert live_activity.same(a, dict(a))
    assert not live_activity.same(a, b)
    assert not live_activity.figures_only_change(a, b)
    assert not live_activity.same(a, {k: v for k, v in a.items()
                                      if k != "queue_count"})


# --- the daemon ---------------------------------------------------------------


def _daemon():
    from dark_army_daemon.daemon import BobDaemon
    return BobDaemon()


def test_the_fleet_card_reads_the_queue(monkeypatch):
    d = _daemon()
    monkeypatch.setattr(d, "_activity_counts",
                        lambda: {"working": 1, "attention": 1, "idle": 0})
    monkeypatch.setattr(d, "chief_asks_snapshot", lambda: [_item()])
    state = d._activity_fleet_state({})
    assert state["queue_count"] == 1
    assert state["queue_top_source"] == "delegate"
    assert state["queue_top_since"] == 1_700_000_000
    assert SECRET not in json.dumps(state)


def test_a_queue_fault_never_takes_the_card_down(monkeypatch):
    d = _daemon()
    monkeypatch.setattr(d, "_activity_counts",
                        lambda: {"working": 1, "attention": 0, "idle": 0})

    def boom():
        raise RuntimeError("queue broke")

    monkeypatch.setattr(d, "chief_asks_snapshot", boom)
    state = d._activity_fleet_state({})
    assert state is not None and "queue_count" not in state


def test_the_pipeline_says_the_queue_is_sent():
    from dark_army_daemon import daemon_board
    src = (ROOT / "host" / "dark_army_daemon" / "daemon_board.py").read_text()
    assert '"live_activity_queue": True' in src
    assert daemon_board is not None


def test_a_changed_queue_nudges_the_card_once(monkeypatch):
    d = _daemon()
    pushed = []
    monkeypatch.setattr(d, "_push_live_activity", lambda s: pushed.append(s))
    d._agents_snapshot_cache = {"running": []}
    queue = [_item()]
    monkeypatch.setattr(d, "chief_asks_snapshot", lambda: queue)
    d._queue_live_nudge()
    assert len(pushed) == 1
    d._queue_live_nudge()
    assert len(pushed) == 1                       # unchanged: nothing
    queue.append(_item("next", "chief"))
    d._queue_live_nudge()
    assert len(pushed) == 2


def test_a_nudge_before_the_first_agents_push_schedules_one(monkeypatch):
    d = _daemon()
    scheduled, pushed = [], []
    monkeypatch.setattr(d, "_schedule_agents_push",
                        lambda: scheduled.append(1))
    monkeypatch.setattr(d, "_push_live_activity", lambda s: pushed.append(s))
    monkeypatch.setattr(d, "chief_asks_snapshot", lambda: [_item()])
    d._agents_snapshot_cache = None
    d._queue_live_nudge()
    assert scheduled == [1] and pushed == []


def test_saving_the_queue_nudges_the_card(monkeypatch):
    d = _daemon()
    nudges = []
    monkeypatch.setattr(d, "_queue_live_nudge", lambda: nudges.append(1))
    d._queue_save()
    assert nudges == [1]


def test_card_items_keep_their_stamp(monkeypatch):
    d = _daemon()
    d._board_state = {"cards": [{
        "id": "card-1", "title": "T", "column_name": "in_progress",
        "decision_question": "Ship it?", "decision_answer": ""}]}
    monkeypatch.setattr(d, "_notify_board", lambda: None)
    monkeypatch.setattr(d, "track_event", lambda *a, **k: None)
    state = d._chief_state()
    d._queue_cards_sweep(state, 1000.0)
    first = live_activity.queue_fields(d.chief_asks_snapshot())
    d._queue_cards_sweep(state, 1060.0)
    second = live_activity.queue_fields(d.chief_asks_snapshot())
    assert first == second
    assert first["queue_top_source"] == "card"
    assert first["queue_top_since"] == 1000
    d._board_state = {"cards": []}
    d._queue_cards_sweep(state, 1090.0)
    assert state.get("card_seen_at") == {}


# --- analytics ----------------------------------------------------------------


def _send(d, body, outcome, last=None, device="dev-1"):
    class Conn:
        async def push_activity_outcome(self, did, b):
            return outcome

    d._live_activity_last[device] = last
    d._live_activity_generation[device] = 1
    events = []
    d.track_event = lambda name, props=None, **k: events.append((name, props))
    asyncio.run(d._send_live_activity(Conn(), device, body,
                                      remember=dict(body), generation=1))
    return events


def _update(**queue):
    return {"event": "update", "kind": "attention", **queue}


def test_a_landed_changed_queue_is_counted_once_with_closed_properties():
    d = _daemon()
    body = _update(queue_count=3, queue_top_source="card",
                   queue_top_since=1_700_000_000)
    events = _send(d, body, "landed", last={"kind": "attention"})
    assert events == [("live_card_queue_landed",
                       {"count": 3, "top_source": "card"})]


def test_an_unchanged_triple_or_a_refusal_is_not_counted():
    d = _daemon()
    body = _update(queue_count=3, queue_top_source="card",
                   queue_top_since=1_700_000_000)
    assert _send(d, body, "landed", last=dict(body)) == []
    assert _send(d, body, "refused", last={"kind": "attention"}) == []
    assert _send(d, {"event": "update", "kind": "attention"}, "landed",
                 last={"kind": "attention"}) == []


def test_an_emptied_queue_is_counted_with_no_top():
    d = _daemon()
    last = _update(queue_count=2, queue_top_source="delegate",
                   queue_top_since=5)
    events = _send(d, _update(queue_count=0), "landed", last=last)
    assert events == [("live_card_queue_landed",
                       {"count": 0, "top_source": "none"})]


# --- the connector ------------------------------------------------------------


def _connector():
    from dark_army_daemon.api_server import ApiServer
    from dark_army_daemon.daemon import BobDaemon
    data = relay.load()
    data["url"] = "http://127.0.0.1:1"
    assert relay.save(data)
    assert relay.create_channel("dev-1")
    daemon = BobDaemon()
    srv = ApiServer(daemon, port=0)
    daemon._api = srv
    conn = relay_client.RelayConnector(srv)
    calls = []

    async def fake_http(method, url, data=None, headers=None):
        calls.append(json.loads(data))
        return 200, b"ok"

    conn._http = fake_http
    return conn, calls


def _body(**over):
    base = {"event": "update", "nickname": "Vex", "slug": "vex",
            "kind": "attention", "work": "w", "since": 1_700_000_000,
            "session_id": "s-1", "working": 1, "needs_you": 1,
            "standing_by": 0}
    base.update(over)
    return base


def test_the_connector_joins_the_three_from_the_closed_set():
    conn, calls = _connector()
    relay.note_activity_token("dev-1", "ab" * 32, "dev", 2)
    asyncio.run(conn.push_activity("dev-1", _body(
        queue_count=4, queue_top_source="chief",
        queue_top_since=1_700_000_100)))
    assert calls[-1]["queue_count"] == 4
    assert calls[-1]["queue_top_source"] == "chief"
    assert calls[-1]["queue_top_since"] == 1_700_000_100


@pytest.mark.parametrize("field, value", [
    ("queue_count", True), ("queue_count", -1), ("queue_count", 100),
    ("queue_count", "3"), ("queue_count", 2.5),
    ("queue_top_source", SECRET), ("queue_top_source", 7),
    ("queue_top_since", 1.5), ("queue_top_since", 4_102_444_801),
    ("queue_top_since", -1), ("queue_top_since", True),
])
def test_a_malformed_field_is_dropped_and_the_card_still_goes(field, value):
    conn, calls = _connector()
    relay.note_activity_token("dev-1", "ab" * 32, "dev", 2)
    asyncio.run(conn.push_activity("dev-1", _body(**{field: value})))
    assert calls, "the card was refused"
    assert field not in calls[-1]
    assert SECRET not in json.dumps(calls[-1])


def test_the_connectors_wire_stays_a_closed_set_and_carries_no_words():
    conn, calls = _connector()
    relay.note_activity_token("dev-1", "ab" * 32, "dev", 2)
    asyncio.run(conn.push_activity("dev-1", _body(
        queue_count=1, queue_top_source="delegate", queue_top_since=9,
        question=SECRET, who=SECRET, options=[SECRET], group_label=SECRET)))
    allowed = {"tok", "env", "event", *live_activity.STATE_KEYS,
               *live_activity.ACTION_KEYS, *live_activity.ASK_KEYS,
               *live_activity.QUEUE_KEYS}
    assert set(calls[-1]) <= allowed
    assert SECRET not in json.dumps(calls[-1])


# --- pins at every end --------------------------------------------------------


def test_the_closed_sets_agree_at_the_mac_the_connector_and_the_relay():
    assert live_activity.QUEUE_KEYS == (
        "queue_count", "queue_top_source", "queue_top_since")
    assert relay_client.ACTIVITY_QUEUE_KEYS == live_activity.QUEUE_KEYS
    assert live_activity.QUEUE_SOURCES == ("delegate", "card", "chief")
    assert relay_client.ACTIVITY_QUEUE_SOURCES == live_activity.QUEUE_SOURCES
    from dark_army_daemon import chief
    assert set(live_activity.QUEUE_SOURCES) == set(chief.QUEUE_SOURCES)
    js = re.search(r"const QUEUE_SOURCES = \[(.*?)\];", PUSH_JS.read_text())
    assert js, "push.js lost QUEUE_SOURCES"
    assert tuple(re.findall(r'"(\w+)"', js.group(1))) == live_activity.QUEUE_SOURCES
    for key in live_activity.QUEUE_KEYS:
        assert key not in live_activity.STATE_KEYS


def test_push_js_drops_and_never_refuses_a_bad_queue_field():
    text = PUSH_JS.read_text()
    block = text.split("The queue's closed summary")[1].split(
        'leg = "liveactivity"')[0]
    assert "QUEUE_SOURCES.includes(" in block
    assert "bad activity" not in block


def test_the_phone_decodes_the_queue_optionally():
    shared = SHARED.read_text()
    for raw in ("queue_count", "queue_top_source", "queue_top_since"):
        assert f'"{raw}"' in shared, raw
    assert "twenty keys" in shared
    assert "seventeen keys" not in shared
    for word in ("an agent's question", "a card's decision",
                 "the Chief Agent's question"):
        assert word in shared, word
    block = shared.split("enum QueueSource")[1]
    assert tuple(re.findall(r'"(delegate|card|chief)"', block.split("}")[0])
                 ) == live_activity.QUEUE_SOURCES or all(
        w in block for w in live_activity.QUEUE_SOURCES)


def test_the_phone_composes_the_queue_only_under_the_flag_and_compares_it():
    rule = RULE.read_text()
    assert "liveActivityQueue" in rule
    for name in ("queueCount", "queueTopSource", "queueTopSince"):
        assert name in rule.split("static func same")[1], name
    assert "queueFields" in rule
    models = (ROOT / "ios" / "BobPhone" / "Models.swift").read_text()
    assert '"live_activity_queue"' in models or ".liveActivityQueue" in models
