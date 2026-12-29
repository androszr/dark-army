"""Restart, replay, drop, interrupt and dedupe for the steering queue
(`docs/steering-queue.md`). The store is a temp file reopened under a fresh
daemon, as a relaunch finds it."""
import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (daemon_answer_ending, daemon_steering, devices,
                              dispatch, relay, steering)
from tests.test_steering_daemon import World, hearing, phones  # noqa: F401  (fixture)


def _rows(w, **kw):
    return w.store.steer_enqueue({
        "session_id": "s1", "kind": "reply", "source": "mac",
        "payload": {"text": "hello"}, "action_id": "", **kw})


def _mark(digest):
    return steering.entry_mark(digest, "reply", "s1", {"text": "hello"})


def _age(seconds):
    return time.time() - seconds


@pytest.fixture
def relaunch(monkeypatch, tmp_path):
    """`rows(w)` seeds the dead process's rows; the fresh daemon is returned."""
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0)
    made = []

    def build(seed):
        dead = World(monkeypatch, tmp_path)
        seed(dead)
        dead.close()
        w = World(monkeypatch, tmp_path, delay=0)
        w.logged = []
        w.d._log_event = lambda kind, **f: w.logged.append((kind, f))
        made.append(w)
        return w

    yield build
    for w in made:
        w.close()


async def _recover(w):
    await w.d.recover_actions()
    rep = await w.d.recover_steering()
    await w.d._steering_lanes().drained()
    return rep


def _kinds(w):
    return [k for k, _f in w.logged]


@pytest.mark.asyncio
async def test_a_fresh_queued_reply_is_typed_once(relaunch):
    w = relaunch(lambda dead: _rows(dead, created_at=_age(60)))
    rep = await _recover(w)
    assert rep["replayed"] == 1
    assert [t for _p, t, _n in w.sent] == ["\x15hello"]
    assert _kinds(w) == ["steer_replayed"]
    assert w.logged[0][1]["detail"]["kind"] == "reply"
    assert w.store.steer_counts() == {"typed": 1}
    assert w.store._conn.execute(
        "SELECT payload FROM steer_queue").fetchone()[0] == ""


@pytest.mark.asyncio
async def test_a_stale_queued_reply_is_not_delivered(relaunch):
    w = relaunch(lambda dead: _rows(dead, created_at=_age(180)))
    rep = await _recover(w)
    assert rep["dropped"] == 1 and w.sent == []
    assert _kinds(w) == ["steer_not_delivered"]
    detail = w.logged[0][1]["detail"]
    assert detail["kind"] == "reply" and detail["source"] == "mac"
    assert all(isinstance(v, str) for v in detail.values())
    assert "hello" not in str(w.logged)
    assert w.store.steer_counts() == {"not_delivered": 1}


class _Clock:
    """`daemon_steering`'s wall clock, held by the test: `time()` answers
    `now`, everything else (`monotonic`, `sleep`) is the real module's."""

    def __init__(self, now):
        self.now = now

    def time(self):
        return self.now

    def __getattr__(self, name):
        return getattr(time, name)


@pytest.mark.asyncio
async def test_a_replay_that_waits_out_its_freshness_is_dropped_at_its_turn(
        relaunch, monkeypatch):
    seeded = 1_000_000.0
    w = relaunch(lambda dead: _rows(dead, created_at=seeded))
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0.5)
    clock = _Clock(seeded + 60)
    # Only the module's own name: asyncio and the store keep the real clock.
    monkeypatch.setattr(daemon_steering, "time", clock)
    rep = await w.d.recover_steering()
    # Nothing awaited since recovery queued the replay, so the lane has not
    # had its turn: its freshness is now spent while it waits the pause.
    clock.now = seeded + steering.STEER_REPLAY_FRESH_SECONDS + 1
    await w.d._steering_lanes().drained()
    assert rep["replayed"] == 1
    assert w.sent == []
    assert _kinds(w) == ["steer_not_delivered"]
    assert w.store.steer_counts() == {"not_delivered": 1}


@pytest.mark.asyncio
async def test_replays_wait_for_the_settle_pause(relaunch, monkeypatch):
    w = relaunch(lambda dead: _rows(dead, created_at=_age(10)))
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0.3)
    await w.d.recover_steering()
    await asyncio.sleep(0.1)
    assert w.sent == []
    await w.d._steering_lanes().drained()
    assert len(w.sent) == 1


@pytest.mark.asyncio
async def test_replays_keep_their_original_order(relaunch):
    def seed(dead):
        _rows(dead, created_at=_age(20), payload={"text": "second"})
        _rows(dead, created_at=_age(50), payload={"text": "first"})

    w = relaunch(seed)
    await _recover(w)
    assert [t for _p, t, _n in w.sent] == ["\x15first", "\x15second"]


@pytest.mark.asyncio
async def test_a_fresh_card_message_refused_at_replay_says_why(relaunch):
    def seed(dead):
        cid = dead.card()
        dead.cid = cid
        dead.store.update(cid, {"session_id": "", "link_state": ""})
        _rows(dead, kind="card_message", created_at=_age(30),
              payload={"card_id": cid, "text": "ping"})
        seed.cid = cid

    w = relaunch(seed)
    await _recover(w)
    assert w.sent == []
    assert _kinds(w) == ["steer_not_delivered"]
    assert w.logged[0][1]["detail"]["why"]
    assert w.store.steer_counts() == {"refused": 1}


@pytest.mark.asyncio
async def test_a_stale_card_message_leaves_a_note_with_the_excerpt(relaunch):
    ids = {}

    def seed(dead):
        ids["cid"] = dead.card()
        _rows(dead, kind="card_message", created_at=_age(300),
              payload={"card_id": ids["cid"], "text": "x" * 200})

    w = relaunch(seed)
    await _recover(w)
    assert w.sent == []
    notes = [m for m in w.store.messages(ids["cid"]) if m["kind"] == "note"]
    assert len(notes) == 1 and notes[0]["author"] == "bob"
    assert "x" * 80 in notes[0]["text"] and "x" * 81 not in notes[0]["text"]
    assert w.store._conn.execute(
        "SELECT payload FROM steer_queue").fetchone()[0] == ""


@pytest.mark.asyncio
async def test_a_fresh_answer_is_never_typed_and_is_surfaced(relaunch):
    w = relaunch(lambda dead: _rows(
        dead, kind="answer", created_at=_age(5),
        payload={"question_id": "q", "option_index": 0}))
    lost = []
    w.d._observers.append(SimpleNamespace(
        on_answer_lost=lambda sid, why: lost.append(sid)))
    w.d._session_states["s1"]["state"] = "waiting"
    w.d._pending_questions["s1"] = {"id": "q", "text": "?", "options": ["a"]}
    w.d._agents_snapshot_cache = {}     # the roster has been read
    rep = await _recover(w)
    await w.d._answer_endings_idle(5)
    assert lost == ["s1"]
    assert rep["dropped"] == 1 and w.sent == []
    assert _kinds(w) == ["steer_not_delivered"]
    assert w.logged[0][1]["detail"]["kind"] == "answer"


@pytest.mark.asyncio
async def test_an_answer_with_its_own_action_is_listed_and_told(relaunch):
    def seed(dead):
        _rows(dead, kind="answer", created_at=_age(5),
              payload={"question_id": "q", "option_index": 0})
        aid = dead.store.journal_begin("answer_burst", "s1")
        dead.store.journal_intent(aid, "answer_burst", "s1", "type", {})

    w = relaunch(seed)
    lost = []
    w.d._observers.append(SimpleNamespace(
        on_answer_lost=lambda sid, why: lost.append(sid)))
    w.d._session_states["s1"]["state"] = "waiting"
    w.d._pending_questions["s1"] = {"id": "q", "text": "?", "options": ["a"]}
    w.d._agents_snapshot_cache = {}     # the roster has been read
    rep = await _recover(w)
    await w.d._answer_endings_idle(5)
    assert rep["interrupted"] == 1 and w.sent == []
    assert "steer_not_delivered" not in _kinds(w)
    assert w.store.steer_counts() == {"interrupted": 1}
    # Listed and told, still never typed.
    assert lost == ["s1"]
    (row,) = w.d._steer_undelivered["s1"]
    assert "partly" in row.item["status"]


@pytest.mark.asyncio
async def test_an_open_intent_is_interrupted_and_never_typed(relaunch):
    def seed(dead):
        aid = dead.store.journal_begin("steer", "s1")
        row = _rows(dead, created_at=_age(10), action_id=aid)
        dead.store.journal_intent(aid, "steer", "s1", "type",
                                  {"entry_id": row["id"]})

    w = relaunch(seed)
    rep = await _recover(w)
    assert rep["interrupted"] == 1 and w.sent == []
    assert _kinds(w) == ["action_interrupted"]
    assert w.store.steer_counts() == {"interrupted": 1}
    assert w.store.journal_open() == []


@pytest.mark.asyncio
async def test_an_interrupted_card_message_says_to_check_the_terminal(relaunch):
    ids = {}

    def seed(dead):
        ids["cid"] = dead.card()
        aid = dead.store.journal_begin("steer", "s1")
        row = _rows(dead, kind="card_message", created_at=_age(10),
                    action_id=aid, payload={"card_id": ids["cid"], "text": "q"})
        dead.store.journal_intent(aid, "steer", "s1", "type",
                                  {"entry_id": row["id"]})

    w = relaunch(seed)
    await _recover(w)
    notes = w.store.messages(ids["cid"])
    assert [m["text"] for m in notes] == [steering.STEER_CARD_INTERRUPTED_NOTE]


@pytest.mark.asyncio
async def test_a_row_whose_result_exists_is_copied_as_finished(relaunch):
    def seed(dead):
        aid = dead.store.journal_begin("steer", "s1")
        row = _rows(dead, created_at=_age(10), action_id=aid)
        intent = dead.store.journal_intent(aid, "steer", "s1", "type", {})
        dead.store.journal_result(intent, "typed")

    w = relaunch(seed)
    rep = await _recover(w)
    assert rep["finished"] == 1 and w.sent == []
    assert w.logged == []
    assert w.store.steer_counts() == {"typed": 1}


@pytest.mark.asyncio
async def test_a_phone_resend_after_restart_is_deduped(relaunch):
    digest = steering.dedupe_digest("dev", "token-cccccccc")

    def seed(dead):
        row = _rows(dead, created_at=_age(5), source="phone", dedupe=_mark(digest))
        dead.store.steer_resolve(row["id"], "typed", True, "")

    w = relaunch(seed)
    await _recover(w)
    with steering.calling(steering.Caller("phone", digest)):
        assert await w.d.reply_to_session("s1", "hello") == (True, "")
    assert w.sent == []


@pytest.mark.asyncio
async def test_a_phone_resend_while_the_replay_waits_joins_it(relaunch, monkeypatch):
    digest = steering.dedupe_digest("dev", "token-dddddddd")
    w = relaunch(lambda dead: _rows(dead, created_at=_age(5), source="phone",
                                    dedupe=_mark(digest)))
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0.2)
    await w.d.recover_steering()
    with steering.calling(steering.Caller("phone", digest)):
        assert await w.d.reply_to_session("s1", "hello") == (True, "")
    await w.d._steering_lanes().drained()
    assert len(w.sent) == 1


@pytest.mark.asyncio
async def test_a_phone_resend_of_a_dropped_message_is_not_typed_late(relaunch):
    digest = steering.dedupe_digest("dev", "token-eeeeeeee")
    w = relaunch(lambda dead: _rows(dead, created_at=_age(500), source="phone",
                                    dedupe=_mark(digest)))
    await _recover(w)
    with steering.calling(steering.Caller("phone", digest)):
        ok, detail = await w.d.reply_to_session("s1", "hello")
    assert ok is False and w.sent == []
    assert detail == steering.STEER_NOT_DELIVERED_WHY


@pytest.mark.asyncio
async def test_a_mac_press_joins_its_replay_twin(relaunch, monkeypatch):
    w = relaunch(lambda dead: _rows(dead, created_at=_age(5)))
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0.2)
    await w.d.recover_steering()
    assert await w.d.reply_to_session("s1", "hello") == (True, "")
    await w.d._steering_lanes().drained()
    assert len(w.sent) == 1


@pytest.mark.asyncio
async def test_two_live_identical_mac_presses_type_twice(relaunch):
    w = relaunch(lambda dead: None)
    await asyncio.gather(w.d.reply_to_session("s1", "yes"),
                         w.d.reply_to_session("s1", "yes"))
    assert len(w.sent) == 2


@pytest.mark.asyncio
async def test_recovering_twice_changes_nothing(relaunch):
    def seed(dead):
        _rows(dead, created_at=_age(10))
        _rows(dead, created_at=_age(500), payload={"text": "old"})

    w = relaunch(seed)
    first = await _recover(w)
    counts = w.store.steer_counts()
    sent = list(w.sent)
    second = await _recover(w)
    assert first["replayed"] == 1 and first["dropped"] == 1
    assert second == {"replayed": 0, "dropped": 0, "interrupted": 0,
                      "finished": 0}
    assert w.store.steer_counts() == counts and w.sent == sent


@pytest.mark.asyncio
async def test_recovery_never_launches_anything(relaunch, monkeypatch):
    def seed(dead):
        cid = dead.card()
        _rows(dead, kind="card_ask", created_at=_age(10),
              payload={"card_id": cid, "text": "why?"})

    w = relaunch(seed)

    async def boom(*a, **k):
        raise AssertionError("recovery launched something")

    monkeypatch.setattr(dispatch, "spawn_local", boom)
    w.d._ask_card_consult_locked = boom
    w.d.dispatch_card = boom
    await _recover(w)
    assert w.sent == []
    assert w.store.steer_counts() == {"refused": 1}


@pytest.mark.asyncio
async def test_without_a_board_recovery_is_a_no_op(monkeypatch):
    w = World(monkeypatch, None, board=False)
    assert await w.d.recover_steering() == {
        "replayed": 0, "dropped": 0, "interrupted": 0, "finished": 0}


@pytest.mark.asyncio
async def test_a_removed_phone_stored_line_is_not_typed_after_a_restart(
        relaunch, phones):
    gone, kept = phones

    def seed(dead):
        _rows(dead, created_at=_age(30), source="phone",
              payload={"text": "from-gone", "device": gone,
                       "from_door": True})
        _rows(dead, created_at=_age(20), source="phone",
              payload={"text": "from-kept", "device": kept})
        _rows(dead, created_at=_age(10), payload={"text": "no-device"})

    w = relaunch(seed)
    assert devices.unpair(gone)[0]
    await _recover(w)
    assert [t for _p, t, _n in w.sent] == ["\x15from-kept", "\x15no-device"]
    assert w.store.steer_counts() == {"refused": 1, "typed": 2}
    assert [f["detail"]["why"] for k, f in w.logged
            if k == "steer_not_delivered"] == [steering.STEER_REMOVED_REFUSAL]
    record, = w.d._steer_undelivered["s1"]
    assert record.payload == {"text": "from-gone"}


@pytest.mark.asyncio
async def test_queued_ending_after_a_restart_reaches_the_lead(relaunch,
                                                             monkeypatch):
    monkeypatch.setattr(daemon_answer_ending, "LEAD_PUSH_RETRY_SECONDS", 0.01)
    monkeypatch.setattr(daemon_answer_ending, "START_POLL_SECONDS", 0.01)
    monkeypatch.setattr(devices, "is_paired", lambda did: True)
    monkeypatch.setattr(relay, "channel_ids", lambda: {"dev1": "a"})
    monkeypatch.setattr(relay, "push_token", lambda did: "tok")
    ids = {}

    def seed(dead):
        ids["cid"] = dead.card()
        act = {"act": "message", "lead": "lead-1", "label": "Bravo",
               "card_id": ids["cid"], "session": "s1"}
        _rows(dead, kind="card_message", created_at=_age(500),
              payload={"card_id": ids["cid"], "text": "go", "lead": act,
                       "late": {"to": "lead", "act": act}})
        _rows(dead, created_at=_age(500), payload={"text": "c", "late": {
            "to": "lead", "act": {"act": "message", "lead": "bob"}}})
        _rows(dead, created_at=_age(500), source="phone",
              payload={"text": "p", "from_door": True, "device": "dev1"})
        _rows(dead, created_at=_age(500), session_id="codex:one",
              payload={"text": "m", "from_door": True})
        # Fresh: replayed, then refused at its turn.
        _rows(dead, created_at=_age(10), payload={"text": "r", "late": {
            "to": "lead", "act": {"act": "message", "lead": "lead-2"}}})

    w = relaunch(seed)
    w.result = {"matched": True, "sent": False}
    notes, pushes, back, counted, bodies = [], [], set(), [], []

    async def note(card_id, words):
        notes.append((card_id, words))

    async def push(sid, content, meta=None):
        if sid not in back:
            back.add(sid)
            return False
        pushes.append((sid, content))
        return True

    async def push_alert(device_id, body):
        bodies.append(device_id)

    monkeypatch.setattr(w.d, "_lead_note", note)
    monkeypatch.setattr(w.d, "push_channel_event", push)
    monkeypatch.setattr(w.d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(w.d, "track_event",
                        lambda name, props=None: counted.append((name, props)))
    w.d.phone_push_enabled = w.d.remote_access_enabled = True
    w.d._codex_records["codex:one"] = SimpleNamespace()
    lost = hearing(w.d)
    # Never assigned: the class default is an empty roster, not a read one.
    assert "_agents_snapshot_cache" not in w.d.__dict__
    await _recover(w)
    await w.d._answer_endings_idle(5)
    # The queue's own note is the card's only one.
    assert notes == []
    assert len([m for m in w.store.messages(ids["cid"])
                if "not delivered" in m["text"]]) == 1
    # The phone waits for the connector, which starts after recovery.
    assert bodies == [] and lost == []
    w.d._codex_records.clear()      # not yet read is not gone
    w.d._relay_connector = None
    assert w.d._answer_still_open(steering.Entry(
        kind="reply", session_id="codex:one", payload={}, source="mac",
        dedupe="", created_at=0.0), True)
    w.d._codex_records["codex:one"] = SimpleNamespace()
    w.d._agents_snapshot_cache = {}
    w.d._relay_connector = SimpleNamespace(push_alert=push_alert)
    for _ in range(200):
        if len(pushes) == 2 and bodies:
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    assert sorted(sid for sid, _c in pushes) == ["lead-1", "lead-2"]
    assert [sid for sid, _why in lost] == ["codex:one"]
    assert bodies == ["dev1"] and [t for _p, t, _n in w.sent] == ["\x15r"]
    assert {p["restart"] for n, p in counted
            if n == "answer_ended_late"} == {True}
    # The Chief's line survives the first look after the launch.
    monkeypatch.setattr(w.d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(w.d, "_chief_deliver", AsyncMock(return_value=False))
    w.d._board_state = {"cards": []}
    await w.d._chief_pass(1000.0)
    assert any("was not typed" in line
               for line in w.d._chief_state()["lines"])
