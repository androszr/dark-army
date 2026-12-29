"""Taking a waiting message back, and sending an undelivered one again
(`docs/steering-queue.md`, *Taking a message back, and sending it again*).

The person's promise: a message that went in is never cancelled and never
sent twice."""
import asyncio
import inspect
import json
import threading
import time
from types import SimpleNamespace

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import daemon as dm
from dark_army_daemon import daemon_steering, session_io, steering
from dark_army_daemon.api_server import ApiServer, _Request
from tests.test_steering_daemon import World, endings
from tests.test_steering_recovery import _age, _rows

STOPPED = {"s1": "waiting"}
WORKING = {"s1": "working"}


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = World(monkeypatch, tmp_path, delay=0)
    w.logged = []
    w.d._log_event = lambda kind, **f: w.logged.append((kind, f))
    w.d._schedule_agents_push = lambda: None
    yield w
    w.close()


def _hold(world, monkeypatch):
    """Every send waits for the returned event."""
    release = asyncio.Event()
    typing = asyncio.Event()

    async def send(pid, tty, text, newline=True, **_kw):
        typing.set()
        await release.wait()
        world.sent.append((pid, text, newline))
        return world.result

    monkeypatch.setattr(session_io, "send_text", send)
    return release, typing


def _as_door(coro_factory):
    async def run():
        with steering.calling(steering.Caller("mac", "", from_door=True)):
            return await coro_factory()
    return asyncio.ensure_future(run())


def _say(world, text, sid="s1"):
    return _as_door(lambda: world.d.reply_to_session(sid, text))


def _items(world, sid="s1"):
    mq = world.d._message_queue_details([{"session_id": sid}])
    return mq.get(sid, {}).get("items", [])


async def _until(ready):
    """Wait for a state, not for a time: the store answers from a thread,
    and a busy machine is slow to run one."""
    for _ in range(1000):
        if ready():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it never came to that")


def _texts(world):
    return [t for _p, t, _n in world.sent]


async def _two_waiting(world, monkeypatch):
    release, typing = _hold(world, monkeypatch)
    first = _say(world, "first")
    await typing.wait()
    second = _say(world, "second")
    await _until(lambda: len(world.store.steer_queued()) == 2)
    return release, first, second


async def _refused(world, monkeypatch, text="hello there"):
    """A reply refused before anything was typed, then the session stops."""
    monkeypatch.setattr(world.d, "_reconciled_categories", lambda: WORKING)
    before = list(world.sent)
    ok, _why = await _say(world, text)
    assert ok is False and world.sent == before
    monkeypatch.setattr(world.d, "_reconciled_categories",
                        lambda: STOPPED)
    (item,) = [i for i in _items(world) if i["group"] == "undelivered"]
    return item


# --- cancel -----------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_cancelled_waiting_reply_is_never_typed_and_the_next_one_is(
        world, monkeypatch):
    release, first, second = await _two_waiting(world, monkeypatch)
    third = _say(world, "third")
    await _until(lambda: len(_items(world)) == 3)
    item = _items(world)[1]
    assert item["can_cancel"] is True and len(item["message_id"]) == 16
    assert await world.d.cancel_waiting_message(
        "s1", item["message_id"]) == (True, steering.STEER_CANCEL_DONE)
    release.set()
    assert await first == (True, "")
    assert await third == (True, "")
    assert _texts(world) == ["\x15first", "\x15third"]
    assert world.store.steer_counts() == {"typed": 2, "cancelled": 1}
    assert not any(i["group"] == "undelivered" for i in _items(world))


@pytest.mark.asyncio
async def test_the_sender_still_waiting_is_told(world, monkeypatch):
    release, first, second = await _two_waiting(world, monkeypatch)
    await world.d.cancel_waiting_message("s1", _items(world)[1]["message_id"])
    assert await second == (False, steering.STEER_CANCELLED)
    # One already answered "queued" and then taken back tells nobody.
    lost = []
    world.d._observers.append(SimpleNamespace(
        on_answer_lost=lambda sid, why: lost.append(sid)))
    monkeypatch.setattr(steering, "STEER_REPLY_WAIT_SECONDS", 0.01)
    assert await _say(world, "third") == (True, steering.STEER_QUEUED_NOTE)
    await world.d.cancel_waiting_message("s1", _items(world)[1]["message_id"])
    release.set()
    await first
    await endings(world.d)
    assert lost == []


@pytest.mark.asyncio
async def test_race_the_one_being_typed_cannot_be_cancelled(
        world, monkeypatch):
    release, first, second = await _two_waiting(world, monkeypatch)
    lane = world.d._steering_lanes()
    running = lane._running["sid:s1"]
    assert _items(world)[0]["message_id"] == ""
    assert _items(world)[0]["can_cancel"] is False
    ok, why = await world.d.cancel_waiting_message("s1", running.handle)
    assert (ok, why) == (False, steering.STEER_CANCEL_TYPING)
    release.set()
    await asyncio.gather(first, second)
    assert _texts(world) == ["\x15first", "\x15second"]


@pytest.mark.asyncio
async def test_cancel_twice_answers_gone(world, monkeypatch):
    release, first, second = await _two_waiting(world, monkeypatch)
    ident = _items(world)[1]["message_id"]
    assert (await world.d.cancel_waiting_message("s1", ident))[0] is True
    assert await world.d.cancel_waiting_message("s1", ident) == (
        False, steering.STEER_GONE)
    release.set()
    await first


@pytest.mark.asyncio
async def test_a_wrong_session_cannot_cancel(world, monkeypatch):
    release, first, second = await _two_waiting(world, monkeypatch)
    ident = _items(world)[1]["message_id"]
    for sid in ("s2", ""):
        assert await world.d.cancel_waiting_message(sid, ident) == (
            False, steering.STEER_GONE)
    release.set()
    await asyncio.gather(first, second)
    assert _texts(world) == ["\x15first", "\x15second"]


@pytest.mark.asyncio
async def test_the_same_terminal_after_a_cleared_session_may_cancel(
        world, monkeypatch):
    world.d._pty_handle_for = lambda sid: "h1" if sid in ("s1", "s2") else None
    release, first, second = await _two_waiting(world, monkeypatch)
    ident = _items(world)[1]["message_id"]
    assert (await world.d.cancel_waiting_message("s2", ident))[0] is True
    release.set()
    await first
    assert _texts(world) == ["\x15first"]


@pytest.mark.asyncio
async def test_race_cancel_while_it_is_written_down(world, monkeypatch):
    release, typing = _hold(world, monkeypatch)
    first = _say(world, "first")
    await typing.wait()
    gate = threading.Event()
    real = world.store.steer_enqueue

    def slow(entry):
        row = real(entry)
        gate.wait(5)
        return row

    monkeypatch.setattr(world.store, "steer_enqueue", slow)
    second = _say(world, "second")
    await _until(lambda: len(world.store.steer_queued()) == 2)
    lane = world.d._steering_lanes()
    (entry,) = lane._queues["sid:s1"]
    assert entry.ready is False
    cancel = asyncio.ensure_future(
        world.d.cancel_waiting_message("s1", entry.handle))
    await asyncio.sleep(0.02)
    assert not cancel.done()  # the row is not closed yet
    gate.set()
    assert (await cancel)[0] is True
    assert await second == (False, steering.STEER_CANCELLED)
    release.set()
    await first
    await lane.drained()
    assert _texts(world) == ["\x15first"]
    assert world.store.steer_counts() == {"typed": 1, "cancelled": 1}
    assert not lane.has(entry.id)


@pytest.fixture
def relaunched(monkeypatch, tmp_path):
    made = []

    def build(seed):
        dead = World(monkeypatch, tmp_path)
        seed(dead)
        dead.close()
        w = World(monkeypatch, tmp_path, delay=0)
        w.d._log_event = lambda kind, **f: None
        w.d._schedule_agents_push = lambda: None
        made.append(w)
        return w

    yield build
    for w in made:
        w.close()


def _door_row(dead, **kw):
    payload = kw.pop("payload", {"text": "hello", "from_door": True})
    return _rows(dead, payload=payload, **kw)


@pytest.mark.asyncio
async def test_cancel_during_a_restarts_pause(relaunched, monkeypatch):
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0.3)
    w = relaunched(lambda dead: _door_row(dead, created_at=_age(10)))
    await w.d.recover_actions()
    await w.d.recover_steering()
    (item,) = _items(w)
    assert item["can_cancel"] is True
    assert (await w.d.cancel_waiting_message(
        "s1", item["message_id"]))[0] is True
    await w.d._steering_lanes().drained()
    assert w.sent == []


@pytest.mark.asyncio
async def test_relaunch_after_a_cancel_types_nothing(
        relaunched, monkeypatch, tmp_path):
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0)
    ran = {}

    async def first_life(dead):
        release, first, second = await _two_waiting(dead, monkeypatch)
        await dead.d.cancel_waiting_message(
            "s1", _items(dead)[1]["message_id"])
        release.set()
        await first

    dead = World(monkeypatch, tmp_path)
    await first_life(dead)
    ran["sent"] = list(dead.sent)
    dead.close()
    w = relaunched(lambda _d: None)
    await w.d.recover_actions()
    rep = await w.d.recover_steering()
    await w.d._steering_lanes().drained()
    assert rep["replayed"] == 0 and w.sent == []
    assert [t for _p, t, _n in ran["sent"]] == ["\x15first"]


@pytest.mark.asyncio
async def test_a_store_that_fails_says_it_could_not_write_it_down(
        world, monkeypatch):
    release, first, second = await _two_waiting(world, monkeypatch)

    def boom(*a, **kw):
        raise OSError("disk")

    monkeypatch.setattr(world.store, "steer_resolve", boom)
    ident = _items(world)[1]["message_id"]
    assert await world.d.cancel_waiting_message("s1", ident) == (
        False, steering.STEER_CANCEL_UNRECORDED)
    release.set()
    await first
    assert _texts(world) == ["\x15first"]


@pytest.mark.asyncio
async def test_a_phones_resend_of_the_same_press_gets_the_same_answer(
        world, monkeypatch):
    release, typing = _hold(world, monkeypatch)
    first = _say(world, "first")
    await typing.wait()

    async def press():
        with steering.calling(steering.Caller(
                "phone", "d" * 32, from_door=True)):
            return await world.d.reply_to_session("s1", "from the phone")

    one = asyncio.ensure_future(press())
    await _until(lambda: len(_items(world)) == 2)
    await world.d.cancel_waiting_message("s1", _items(world)[1]["message_id"])
    assert await one == (False, steering.STEER_CANCELLED)
    assert await press() == (False, steering.STEER_CANCELLED)
    release.set()
    await first
    assert _texts(world) == ["\x15first"]


@pytest.mark.asyncio
async def test_cancel_while_the_lanes_stop_is_refused(world):
    world.d._steering_lanes()._stopping = True
    assert await world.d.cancel_waiting_message("s1", "0" * 16) == (
        False, steering.STEER_CANCEL_RESTARTING)


def test_a_cancelled_entry_is_never_a_replay_twin():
    lanes = steering.Lanes()
    entry = steering.Entry(kind="reply", payload={"text": "hi"}, source="mac",
                           created_at=10.0, replayed=True, cancelled=True)
    lanes._recent["k"] = [entry]
    assert lanes.find_replay_twin("k", "reply", {"text": "hi"}, "mac",
                                  11.0) is None
    entry.cancelled = False
    assert lanes.find_replay_twin("k", "reply", {"text": "hi"}, "mac",
                                  11.0) is entry


@pytest.mark.asyncio
async def test_the_diary_says_what_happened_never_the_words(
        world, monkeypatch):
    release, first, second = await _two_waiting(world, monkeypatch)
    ident = _items(world)[1]["message_id"]
    await world.d.cancel_waiting_message("s1", ident)
    release.set()
    await first
    item = await _refused(world, monkeypatch, "secret words")
    await world.d.resend_waiting_message("s1", item["message_id"])
    kinds = [k for k, _ in world.logged]
    assert kinds == ["steer_cancelled", "steer_resent"]
    assert world.logged[0][1]["detail"]["kind"] == "reply"
    assert world.logged[0][1]["detail"]["source"] == "mac"
    blob = str(world.logged)
    assert "secret words" not in blob and "second" not in blob
    assert ident not in blob and item["message_id"] not in blob


# --- send again --------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_refusal_before_typing_is_sent_again_once(
        world, monkeypatch):
    item = await _refused(world, monkeypatch)
    assert item["can_resend"] is True and item["can_cancel"] is False
    assert len(item["message_id"]) == 16
    assert await world.d.resend_waiting_message(
        "s1", item["message_id"]) == (True, "")
    assert _texts(world) == ["\x15hello there"]
    assert await world.d.resend_waiting_message(
        "s1", item["message_id"]) == (False, steering.STEER_GONE)
    assert _texts(world) == ["\x15hello there"]
    assert _items(world) == []


@pytest.mark.asyncio
async def test_two_presses_at_once_type_it_once_twice(world, monkeypatch):
    item = await _refused(world, monkeypatch)
    out = await asyncio.gather(
        world.d.resend_waiting_message("s1", item["message_id"]),
        world.d.resend_waiting_message("s1", item["message_id"]))
    assert sorted(out) == [(False, steering.STEER_GONE), (True, "")]
    assert len(world.sent) == 1


@pytest.mark.asyncio
async def test_a_full_lane_puts_it_back(world, monkeypatch):
    item = await _refused(world, monkeypatch)
    lanes = world.d._steering_lanes()
    monkeypatch.setattr(lanes, "full", lambda key: True)
    assert await world.d.resend_waiting_message("s1", item["message_id"]) == (
        False, steering.STEER_FULL_REFUSAL)
    assert _items(world) == [item]


@pytest.mark.asyncio
async def test_refused_again_gives_a_new_mark(world, monkeypatch):
    item = await _refused(world, monkeypatch)
    monkeypatch.setattr(world.d, "_reconciled_categories", lambda: WORKING)
    ok, _why = await world.d.resend_waiting_message("s1", item["message_id"])
    assert ok is False
    (again,) = _items(world)
    assert again["can_resend"] is True
    assert again["message_id"] != item["message_id"]


@pytest.mark.asyncio
async def test_after_nine_hundred_seconds_it_is_gone(world, monkeypatch):
    item = await _refused(world, monkeypatch)
    later = time.time() + steering.UNDELIVERED_SECONDS + 1
    monkeypatch.setattr(daemon_steering, "time",
                        SimpleNamespace(time=lambda: later,
                                        monotonic=time.monotonic))
    assert await world.d.resend_waiting_message("s1", item["message_id"]) == (
        False, steering.STEER_GONE)
    assert world.sent == []


@pytest.mark.asyncio
async def test_a_terminal_line_is_never_sent_again(world, monkeypatch):
    world.d._steer_note_undelivered(
        session_id="s1", kind="terminal_line", source="mac",
        created_at=time.time(), state="refused", text="pw", why="no",
        from_door=True, payload={"text": "pw"})
    (item,) = _items(world)
    assert item["can_resend"] is False and item["message_id"] == ""
    (record,) = world.d._steer_undelivered["s1"]
    assert record.payload is None


@pytest.mark.asyncio
async def test_the_same_words_as_a_finished_replay_are_still_typed(
        world, monkeypatch):
    item = await _refused(world, monkeypatch)
    lanes = world.d._steering_lanes()
    lanes._recent["sid:s1"] = [steering.Entry(
        kind="reply", payload={"text": "hello there"}, source="mac",
        created_at=time.time(), replayed=True,
        future=asyncio.get_running_loop().create_future())]
    lanes._recent["sid:s1"][0].future.set_result((False, "no"))
    assert await world.d.resend_waiting_message(
        "s1", item["message_id"]) == (True, "")
    assert _texts(world) == ["\x15hello there"]


@pytest.mark.asyncio
async def test_a_dropped_one_after_a_restart_is_sent_again(relaunched):
    w = relaunched(lambda dead: _door_row(dead, created_at=_age(180)))
    await w.d.recover_actions()
    await w.d.recover_steering()
    (item,) = _items(w)
    assert item["can_resend"] is True
    assert await w.d.resend_waiting_message(
        "s1", item["message_id"]) == (True, "")
    assert [t for _p, t, _n in w.sent] == ["\x15hello"]


@pytest.mark.asyncio
async def test_a_row_without_the_door_mark_offers_neither_after_a_restart(
        relaunched):
    w = relaunched(lambda dead: _rows(dead, created_at=_age(180)))
    await w.d.recover_actions()
    await w.d.recover_steering()
    (item,) = _items(w)
    assert item["can_resend"] is False and item["message_id"] == ""


@pytest.mark.asyncio
async def test_an_interrupted_one_is_never_sent_again(relaunched):
    def seed(dead):
        aid = dead.store.journal_begin("steer", "s1")
        row = _door_row(dead, created_at=_age(10), action_id=aid)
        dead.store.journal_intent(aid, "steer", "s1", "type",
                                  {"entry_id": row["id"]})

    w = relaunched(seed)
    await w.d.recover_actions()
    await w.d.recover_steering()
    (item,) = _items(w)
    assert item["can_resend"] is False and item["message_id"] == ""


@pytest.mark.asyncio
async def test_the_stored_row_keeps_the_door_mark(world, monkeypatch):
    release, first, second = await _two_waiting(world, monkeypatch)
    payloads = [r["payload"] for r in world.store.steer_queued()]
    assert len(payloads) == 2
    assert all(p["from_door"] is True for p in payloads)
    release.set()
    await asyncio.gather(first, second)


# --- touched: once anything may have gone in, it is not offered again ---------

async def _outcome(world, coro):
    ok, _why = await coro
    assert ok is False
    (item,) = _items(world)
    assert item["group"] == "undelivered"
    return item


class _Pty:
    def __init__(self):
        self.written = []

    def write(self, handle, data):
        self.written.append(data)
        return True

    async def drain(self, handle, seconds):
        return False

    def screen(self, handle):
        return None


@pytest.mark.asyncio
async def test_touched_by_the_terminal_is_not_resendable(world):
    d = world.d
    d.typed_reply_enabled = False
    d._pty_handle_for = lambda sid: "h1"
    d._pty_exited = lambda handle: False
    d._pty = _Pty()
    item = await _outcome(world, _say(world, "hello"))
    assert d._pty.written and item["can_resend"] is False


@pytest.mark.asyncio
async def test_touched_by_the_typed_route_is_not_resendable(
        monkeypatch, tmp_path):
    """The real `send_text`: the words land, the terminal stops reading."""
    d = dm.BobDaemon(sessions_path=tmp_path / "s.json", headless=True)
    d.typed_reply_enabled = True
    d._session_states["s1"] = {"pid": 4242, "last_event": 0,
                               "state": "idle", "provider": "claude"}
    d._schedule_agents_push = lambda: None
    monkeypatch.setattr(d, "_reconciled_categories", lambda: STOPPED)
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
    monkeypatch.setattr(d, "_channel_for_session", lambda sid: None)
    sends = []

    def send(handle, text, newline):
        sends.append(text)
        return {"matched": True, "sent": True}

    async def drain(handle, seconds):
        return False

    monkeypatch.setattr(session_io.ptyhost, "owns", lambda pid: "h1")
    monkeypatch.setattr(session_io.ptyhost, "send", send)
    monkeypatch.setattr(session_io, "_pty_settle",
                        lambda handle: (lambda: drain(handle, 0)))
    w = SimpleNamespace(d=d)
    with steering.calling(steering.Caller("mac", "", from_door=True)):
        ok, _why = await d.reply_to_session("s1", "hello")
    assert ok is False and sends
    (item,) = _items(w)
    assert item["can_resend"] is False and item["message_id"] == ""


class _Writer:
    def write(self, data):
        pass

    async def drain(self):
        raise OSError("gone")

    def close(self):
        pass

    async def wait_closed(self):
        pass


@pytest.mark.asyncio
@pytest.mark.parametrize("connects, resendable", [(True, False),
                                                  (False, True)])
async def test_touched_by_the_channel_only_once_it_wrote(
        world, monkeypatch, connects, resendable):
    d = world.d
    d.typed_reply_enabled = False
    d._channels = {5: {"secret": "x"}}
    monkeypatch.setattr(d, "_channel_for_session", lambda sid: {"port": 5})

    async def open_connection(host, port):
        if not connects:
            raise OSError("refused")
        return None, _Writer()

    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    item = await _outcome(world, _say(world, "hello"))
    assert item["can_resend"] is resendable


@pytest.mark.asyncio
async def test_touched_by_grok_is_not_resendable_and_an_early_refusal_is(
        world, monkeypatch):
    d = world.d
    monkeypatch.setattr(d, "_session_provider", lambda sid: "grok")
    item = await _outcome(world, _say(world, "early"))
    assert item["can_resend"] is True  # the leader is not running
    d._steer_undelivered.clear()
    d._grok_leader_up = True
    d._grok_resident = frozenset({"s1"})

    async def prompt(sid, text):
        return False, "lost"

    d._leader = SimpleNamespace(prompt=prompt)
    item = await _outcome(world, _say(world, "late"))
    assert item["can_resend"] is False


@pytest.mark.asyncio
async def test_touched_by_codex_is_not_resendable(world, monkeypatch):
    d = world.d
    monkeypatch.setattr(d, "_session_provider", lambda sid: "codex")
    monkeypatch.setattr(d, "_codex_reply_candidate",
                        lambda sid: (None, "not confirmed"))
    item = await _outcome(world, _say(world, "early"))
    assert item["can_resend"] is True
    d._steer_undelivered.clear()
    proof = SimpleNamespace(candidate=SimpleNamespace(
        root=SimpleNamespace(thread_id="t"), turn_id="u"))
    monkeypatch.setattr(d, "_codex_reply_candidate",
                        lambda sid: (proof, ""))

    async def submit(*a):
        return False, "no confirmation"

    monkeypatch.setattr(dm.codex_input, "submit", submit)
    item = await _outcome(world, _say(world, "late"))
    assert item["can_resend"] is False


def test_touched_every_write_stands_after_a_mark():
    """In each function that writes words for a resendable kind, the mark
    comes before the write."""
    sinks = {
        session_io._type_into_pty: "ptyhost.send(",
        dm.BobDaemon._send_to_channel: "writer.write(",
        dm.BobDaemon._terminal_line_input: "self._pty.write(",
        dm.BobDaemon._reply_to_session_now: "_leader.prompt(",
        dm.BobDaemon._reply_native_codex: "codex_input.submit(",
    }
    for function, sink in sinks.items():
        source = inspect.getsource(function)
        assert sink in source, sink
        assert -1 < source.find("mark_touched()") < source.find(sink), sink
    # And the bodies above them reach no other way out.
    from dark_army_daemon.daemon_board import BoardVerbsMixin
    for function in (dm.BobDaemon._reply_to_hosted_terminal,
                     dm.BobDaemon._reply_by_typing,
                     BoardVerbsMixin._message_card_now,
                     BoardVerbsMixin._ask_card_push_now,
                     dm.BobDaemon.push_channel_event):
        source = inspect.getsource(function)
        for raw in ("ptyhost.send(", "._pty.write(", "writer.write(",
                    "_leader.prompt(", "codex_input.submit("):
            assert raw not in source, (function.__name__, raw)


def test_mark_touched_outside_a_lane_does_nothing():
    steering.mark_touched()


# --- whose message ------------------------------------------------------------

@pytest.mark.asyncio
async def test_dark_armys_own_replies_offer_neither(world, monkeypatch):
    release, typing = _hold(world, monkeypatch)
    cid = world.card()
    first = asyncio.ensure_future(world.d.reply_to_session("s1", "hand-off"))
    await typing.wait()
    second = asyncio.ensure_future(world.d.reply_to_session("s1", "answer"))
    third = asyncio.ensure_future(world.d.message_card(cid, "lead message"))
    await _until(lambda: len(_items(world)) == 3)
    assert [(i["can_cancel"], i["message_id"]) for i in _items(world)] == [
        (False, "")] * 3
    lanes = world.d._steering_lanes()
    for entry in lanes._queues["sid:s1"]:
        assert await world.d.cancel_waiting_message(
            "s1", entry.handle) == (False, steering.STEER_GONE)
    release.set()
    await asyncio.gather(first, second, third)


@pytest.mark.asyncio
async def test_a_door_mark_is_spent_by_the_press_it_came_with(world):
    seen = []

    async def press():
        with steering.calling(steering.Caller("mac", "", from_door=True)):
            await world.d.reply_to_session("s1", "x")
            seen.append(steering.CALLER.get().from_door)

    await press()
    assert seen == [False]


# --- a card that moved --------------------------------------------------------

@pytest.mark.asyncio
async def test_a_card_that_moved_is_not_written_to_and_keeps_its_offer(
        world):
    cid = world.card()
    world.d._steer_note_undelivered(
        session_id="s1", kind="card_message", source="mac",
        created_at=time.time(), state="refused", text="go on", why="no",
        from_door=True, payload={"card_id": cid, "text": "go on"})
    (item,) = _items(world)
    world.store.update(cid, {"session_id": "s9"})
    assert await world.d.resend_waiting_message(
        "s1", item["message_id"]) == (False, steering.STEER_RESEND_MOVED)
    assert _items(world) == [item] and world.sent == []


@pytest.mark.asyncio
async def test_a_card_question_never_starts_a_helper(world, monkeypatch):
    cid = world.card()

    async def no_helper(*a):
        raise AssertionError("a resend is not a launcher")

    monkeypatch.setattr(world.d, "_ask_card_consult_locked", no_helper)
    world.d._steer_note_undelivered(
        session_id="s1", kind="card_ask", source="mac",
        created_at=time.time(), state="refused", text="why?", why="no",
        from_door=True, payload={"card_id": cid, "text": "why?"})
    (item,) = _items(world)
    ok, why = await world.d.resend_waiting_message("s1", item["message_id"])
    assert (ok, why) == (False, "That session is no longer listening.")


# --- the door -----------------------------------------------------------------

class _ApiDaemon:
    _agents_poller = None

    def __init__(self, answer=(True, "")):
        self.answer = answer
        self.calls = []

    async def cancel_waiting_message(self, session_id, message_id):
        self.calls.append(("cancel", session_id, message_id))
        return self.answer

    async def resend_waiting_message(self, session_id, message_id):
        self.calls.append(("resend", session_id, message_id))
        return self.answer


def _server(daemon):
    server = ApiServer(daemon)
    server.token = "desk-secret"
    server.session_token = "session-secret"
    return server


def _post(token=None, origin=None, action="waiting_message_cancel",
          message_id="0123456789abcdef", session_id="s1"):
    headers = {"content-type": "application/json"}
    if token:
        headers["x-bob-token"] = token
    if origin:
        headers["origin"] = origin
    return _Request("POST", "/api/action", {}, headers, json.dumps(
        {"action": action, "session_id": session_id,
         "message_id": message_id}).encode())


@pytest.mark.asyncio
@pytest.mark.parametrize("action, verb", [
    ("waiting_message_cancel", "cancel"),
    ("waiting_message_resend", "resend")])
async def test_the_desk_token_calls_the_verb(action, verb):
    daemon = _ApiDaemon()
    server = _server(daemon)
    call = server._waiting_message_request(
        _post("desk-secret", action=action))
    status, _c, body = await server._waiting_message_action(*call)
    assert status == 200 and json.loads(body) == {"ok": True, "detail": ""}
    assert daemon.calls == [(verb, "s1", "0123456789abcdef")]


@pytest.mark.asyncio
async def test_a_refusal_is_a_409_with_its_kind():
    daemon = _ApiDaemon((False, steering.STEER_GONE))
    server = _server(daemon)
    status, ctype, body = await server._waiting_message_action(
        "waiting_message_cancel", "s1", "0123456789abcdef")
    assert status == 409
    stamped = json.loads(server._with_refusal_code(status, ctype, body))
    assert stamped["refusal_code"] == "gone"


def test_no_other_caller_is_let_in():
    daemon = _ApiDaemon()
    server = _server(daemon)
    session = _post("session-secret")
    assert server._waiting_message_request(session) is None
    assert server._route(session)[0] == 403
    for request in (_post(), _post("desk-secret", "http://evil.example")):
        assert server._waiting_message_request(request) is None
    for bad in ("", "xyz", "0123456789abcdeg", "0123456789ABCDEF ", "0" * 17):
        assert server._waiting_message_request(
            _post("desk-secret", message_id=bad)) is None, bad
    assert server._waiting_message_request(
        _post("desk-secret", session_id="")) is None
    assert daemon.calls == []


def test_the_verbs_stay_off_every_other_door():
    for action in ApiServer.WAITING_MESSAGE_ACTIONS:
        assert action not in ApiServer.LAN_ACTIONS
        assert action not in ApiServer.REMOTE_ACTIONS
        assert action not in api_mod.SESSION_ACTIONS
    assert set(ApiServer.WAITING_MESSAGE_ACTIONS) == {
        "waiting_message_cancel", "waiting_message_resend"}


@pytest.mark.asyncio
async def test_the_persons_doors_mark_their_words():
    seen = []

    class Daemon:
        _agents_poller = None

        async def reply_to_session(self, sid, text):
            seen.append(("reply", steering.CALLER.get().from_door))
            return True, ""

        async def terminal_input(self, sid, text, **kw):
            seen.append(("line", steering.CALLER.get().from_door))
            return True, ""

        async def message_card(self, cid, text):
            seen.append(("message", steering.CALLER.get().from_door))
            return True, ""

        async def ask_card(self, cid, text):
            seen.append(("ask", steering.CALLER.get().from_door))
            return True, ""

        async def send_line_notes(self, cid, tip, notes):
            seen.append(("notes", steering.CALLER.get().from_door))
            return True, ""

    server = _server(Daemon())
    await server._reply("s1", "a")
    await server._terminal_input("s1", "b", from_phone=False)
    await server._terminal_input("s1", "", from_phone=False, raw=True,
                                 data=b"x")
    for action in ("board_message", "board_ask", "board_line_notes"):
        await server._board_action(action, {"card_id": "c1", "text": "t"})
    assert seen == [("reply", True), ("line", True), ("line", False),
                    ("message", True), ("ask", True), ("notes", True)]
    assert steering.CALLER.get().from_door is False


# --- the tab is theirs, and the bot is not them --------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("result, marked", [
    ({"matched": True, "sent": True}, True),
    ({"matched": True, "sent": False, "error": session_io.PTY_BUSY_REFUSAL},
     True),
    (None, False)])
async def test_a_resent_reply_marks_the_tab_as_the_reply_door_does(
        world, monkeypatch, result, marked):
    noted = []
    world.d.note_person_typed = lambda sid, data: noted.append((sid, data))
    item = await _refused(world, monkeypatch)
    world.result = result
    await world.d.resend_waiting_message("s1", item["message_id"])
    assert noted == ([("s1", "hello there\r")] if marked else [])


@pytest.mark.asyncio
async def test_a_resent_card_message_marks_no_tab(world):
    noted = []
    world.d.note_person_typed = lambda sid, data: noted.append(sid)
    cid = world.card()
    world.d._steer_note_undelivered(
        session_id="s1", kind="card_message", source="mac",
        created_at=time.time(), state="refused", text="go on", why="no",
        from_door=True, payload={"card_id": cid, "text": "go on"})
    (item,) = _items(world)
    assert (await world.d.resend_waiting_message(
        "s1", item["message_id"]))[0] is True
    assert noted == []


@pytest.mark.asyncio
@pytest.mark.parametrize("is_bot", [True, False])
@pytest.mark.parametrize("payload", [
    {"action": "reply", "session_id": "s1", "text": "a"},
    {"action": "terminal_input", "session_id": "s1", "text": "b"},
    {"action": "board_message", "card_id": "c1", "text": "c"}])
async def test_the_bots_words_are_never_a_persons_own(
        monkeypatch, is_bot, payload):
    seen = []

    class Daemon:
        _agents_poller = None

        async def reply_to_session(self, sid, text):
            seen.append(steering.CALLER.get().from_door)
            return True, ""

        async def terminal_input(self, sid, text, **kw):
            seen.append(steering.CALLER.get().from_door)
            return True, ""

        async def message_card(self, cid, text):
            seen.append(steering.CALLER.get().from_door)
            return True, ""

        def chief_input_target(self, payload):
            return False

    monkeypatch.setattr(api_mod.devices, "is_bot", lambda device: is_bot)
    monkeypatch.setattr(api_mod.relay, "materialise_bot_grants",
                        lambda device: None)
    server = _server(Daemon())
    monkeypatch.setattr(server, "_bot_refusal", lambda device, side: "")
    status, _c, _b = await server._sealed_run(
        "action", dict(payload), "dev1", actions=server.LAN_ACTIONS,
        check_lease=False, record=False)
    assert status == 200 and seen == [not is_bot]


# --- privacy ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_no_word_past_eighty_no_row_id_and_no_digest_anywhere(
        world, monkeypatch, caplog):
    caplog.set_level("DEBUG")
    release, typing = _hold(world, monkeypatch)
    first = _say(world, "first")
    await typing.wait()
    tail = "TAIL-" + "z" * 30
    words = "a" * 90 + tail

    async def press():
        with steering.calling(steering.Caller(
                "phone", "d" * 32, from_door=True)):
            return await world.d.reply_to_session("s1", words)

    second = asyncio.ensure_future(press())
    await _until(lambda: len(world.store.steer_queued()) == 2)
    row_ids = [r["id"] for r in world.store.steer_queued()]
    mq = str(world.d._message_queue_details([{"session_id": "s1"}]))
    ident = _items(world)[1]["message_id"]
    await world.d.cancel_waiting_message("s1", ident)
    blob = mq + str(world.logged) + caplog.text
    assert tail not in blob and "d" * 32 not in blob
    assert not any(r in blob for r in row_ids)
    assert ident not in str(world.logged) + caplog.text
    release.set()
    await asyncio.gather(first, second)
