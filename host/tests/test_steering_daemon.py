"""Every typing verb through its session's lane (`docs/steering-queue.md`)."""
import asyncio
from types import SimpleNamespace

import pytest

from dark_army_daemon import daemon as dm
from dark_army_daemon import devices, paths, relay, session_io, steering
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

LANDED = {"matched": True, "sent": True, "terminalName": "zsh"}


class World:
    def __init__(self, monkeypatch, tmp_path=None, board=True, delay=0.05):
        self.events = []
        self.sent = []
        self.delay = delay
        self.began = asyncio.Event()
        self.result = LANDED
        self.d = BobDaemon(sessions_path=(tmp_path / "s.json") if tmp_path
                           else None, headless=True)
        self.store = None
        if board and tmp_path is not None:
            self.store = BoardStore(tmp_path / "board.db")
            self.store.connect()
            self.d._board = self.store
        d = self.d
        d.typed_reply_enabled = True
        d._session_states["s1"] = {"pid": 4242, "last_event": 0,
                                   "state": "idle", "provider": "claude"}
        monkeypatch.setattr(d, "_reconciled_categories",
                            lambda: {"s1": "waiting"})
        monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
        monkeypatch.setattr(d, "_channel_for_session", lambda sid: None)
        monkeypatch.setattr(session_io, "can_send_text",
                            lambda pid, tty="": True)
        world = self

        async def send(pid, tty, text, newline=True, **_kw):
            world.events.append(("begin", text))
            world.began.set()
            await asyncio.sleep(world.delay)
            world.events.append(("end", text))
            world.sent.append((pid, text, newline))
            return world.result

        monkeypatch.setattr(session_io, "send_text", send)

    def card(self, text="do it"):
        card, _ = self.store.create({
            "title": "t", "project": "bob", "root": "/tmp", "prompt": "go",
            "tool": "claude", "summary": "s"})
        self.store.update(card["id"], {"session_id": "s1",
                                       "link_state": "live"})
        return card["id"]

    def close(self):
        if self.store:
            self.store.close()


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = World(monkeypatch, tmp_path)
    yield w
    w.close()


def _whole(events):
    """No begin lands between another message's begin and end."""
    depth = 0
    for kind, _text in events:
        depth += 1 if kind == "begin" else -1
        assert 0 <= depth <= 1, events
    return True


@pytest.mark.asyncio
async def test_two_sources_never_interleave_and_keep_order(world):
    cid = world.card()

    async def from_phone():
        with steering.calling(steering.Caller("phone", "")):
            return await world.d.reply_to_session("s1", "from the phone")

    results = await asyncio.gather(
        from_phone(), world.d.message_card(cid, "from the panel"))
    assert [r[0] for r in results] == [True, True]
    assert _whole(world.events)
    assert [t for _k, t in world.events if _k == "begin"] == [
        "\x15from the phone", "\x15from the panel"]


@pytest.mark.asyncio
async def test_a_second_answer_waits_where_it_used_to_be_refused(world):
    d = world.d
    log = []

    async def batch(session_id, question_id, indexes):
        assert session_id not in d._answering
        d._answering.add(session_id)
        try:
            log.append("batch begin")
            await asyncio.sleep(0.05)
            log.append("batch end")
            return True, ""
        finally:
            d._answering.discard(session_id)

    async def single(session_id, question_id, index):
        if session_id in d._answering:
            return False, "Already typing an answer into that session"
        log.append("single")
        return True, ""

    d._answer_questions_now = batch
    d._answer_question_now = single
    first = asyncio.ensure_future(d.answer_questions("s1", "q", [0, 1, 2]))
    await asyncio.sleep(0.01)
    second = await d.answer_question("s1", "q", 1)
    assert await first == (True, "")
    assert second == (True, "")
    assert log == ["batch begin", "batch end", "single"]


@pytest.mark.asyncio
async def test_an_idle_lane_makes_exactly_todays_calls(world):
    world.delay = 0
    assert await world.d.reply_to_session("s1", "accept") == (True, "")
    assert world.sent == [(4242, "\x15accept", True)]


@pytest.mark.asyncio
async def test_an_idle_refusal_is_the_bodys_own_answer(world):
    world.delay = 0
    ok, detail = await world.d.reply_to_session("s1", "   ")
    assert (ok, detail) == (False, "Nothing to send.")
    assert world.sent == []


@pytest.mark.asyncio
async def test_an_auto_compact_lands_after_the_replys_enter(world):
    from dark_army_daemon import autocompact
    d = world.d
    d._autocompact = autocompact.AutoCompactPolicy()
    reply = asyncio.ensure_future(d.reply_to_session("s1", "words"))
    await asyncio.sleep(0.01)
    d._compact_queue = [("s1", 4242, "claude")]
    await d._flush_auto_compacts()
    await reply
    await d._steering_lanes().drained()
    assert [t for _p, t, _n in world.sent] == ["\x15words", "\x15/compact"]
    assert _whole(world.events)


@pytest.mark.asyncio
async def test_note_failed_fires_on_a_miss_and_not_on_success(world):
    d = world.d
    calls = []

    class Policy:
        def note_failed(self, sid):
            calls.append(sid)

    d._autocompact = Policy()
    world.delay = 0
    d._compact_queue = [("s1", 4242, "claude")]
    await d._flush_auto_compacts()
    await d._steering_lanes().drained()
    assert calls == []
    world.result = {"sent": False}
    d._compact_queue = [("s1", 4242, "claude")]
    await d._flush_auto_compacts()
    await d._steering_lanes().drained()
    assert calls == ["s1"]


@pytest.mark.asyncio
async def test_a_full_lane_hands_the_compact_back(world):
    d = world.d
    calls = []
    d._autocompact = SimpleNamespace(note_failed=calls.append)
    world.delay = 0.2
    lanes = d._steering_lanes()
    gate = asyncio.Event()

    async def hold():
        await gate.wait()
        return True, ""

    for _ in range(steering.STEER_MAX_PENDING):
        d._steer_nowait("permission_key", "s1", hold)
    d._compact_queue = [("s1", 4242, "claude")]
    await d._flush_auto_compacts()
    assert calls == ["s1"]
    gate.set()
    await lanes.drained()


def _pty_daemon(world, monkeypatch):
    d = world.d
    writes = []

    async def drain(handle, seconds):
        return True

    d._pty = SimpleNamespace(
        write=lambda handle, text="", data=None: writes.append(
            data if data is not None else text) or True,
        drain=drain, owns=lambda pid: None, get=lambda h: None,
        screen=lambda h: None)
    monkeypatch.setattr(d, "_pty_handle_for", lambda sid, row=None: "h1")
    monkeypatch.setattr(d, "_pty_exited", lambda handle: False)
    monkeypatch.setattr(session_io, "PTY_ENTER_GAP_SECONDS", 0.05)
    return writes


@pytest.mark.asyncio
async def test_raw_frames_during_a_queued_line_land_after_it(world, monkeypatch):
    d = world.d
    writes = _pty_daemon(world, monkeypatch)
    # A wide Enter gap and a wait for the line's own write, not a fixed 20 ms
    # sleep: on a loaded machine the sleep could end before the line was
    # written, or after its gap had already closed.
    monkeypatch.setattr(session_io, "PTY_ENTER_GAP_SECONDS", 1.0)
    line = asyncio.ensure_future(d.terminal_input("s1", "hello"))
    for _ in range(3000):
        if writes:
            break
        await asyncio.sleep(0.01)
    assert d.terminal_stream_input("h1", b"x") == (True, "")
    assert d.terminal_stream_input("h1", b"y") == (True, "")
    assert writes == ["hello"]
    assert await line == (True, "")
    await d._steering_lanes().drained()
    assert writes == ["hello", "\r", b"x", b"y"]


@pytest.mark.asyncio
async def test_raw_frames_on_an_idle_terminal_are_written_at_once(world, monkeypatch):
    writes = _pty_daemon(world, monkeypatch)
    assert world.d.terminal_stream_input("h1", b"k") == (True, "")
    assert writes == [b"k"]


@pytest.mark.asyncio
async def test_each_durable_verb_leaves_one_resolved_row_with_no_words(world):
    world.delay = 0
    d = world.d
    assert await d.reply_to_session("s1", "secret words") == (True, "")
    counts = world.store.steer_counts()
    assert counts == {"typed": 1}
    row = world.store._conn.execute("SELECT * FROM steer_queue").fetchone()
    assert row["payload"] == "" and row["kind"] == "reply"
    assert row["source"] == "mac" and row["action_id"]
    intents = world.store.journal_recent("steer", "s1")
    assert len(intents) == 1
    step = intents[0]["steps"][0]
    assert step["step"] == "type" and step["result"]["outcome"] == "typed"
    assert "secret words" not in str(intents)
    assert step["payload"]["entry_id"] == row["id"]


@pytest.mark.asyncio
async def test_a_refusal_resolves_the_row_refused(world):
    world.delay = 0
    world.result = {"sent": False}
    ok, _ = await world.d.reply_to_session("s1", "x")
    assert ok is False
    assert world.store.steer_counts() == {"refused": 1}
    assert world.store.journal_recent("steer", "s1")[0]["steps"][0][
        "result"]["outcome"] == "refused"


@pytest.mark.asyncio
async def test_an_answer_leaves_a_row_but_no_steer_intent(world):
    world.delay = 0
    d = world.d

    async def single(sid, qid, index):
        return True, ""

    d._answer_question_now = single
    assert await d.answer_question("s1", "q", 0) == (True, "")
    assert world.store.steer_counts() == {"typed": 1}
    assert world.store.journal_recent("steer", "s1") == []


@pytest.mark.asyncio
async def test_memory_only_without_a_board(monkeypatch):
    w = World(monkeypatch, None, board=False, delay=0)
    assert w.d._board is None
    assert await w.d.reply_to_session("s1", "hi") == (True, "")
    assert await w.d.wrap_up_session("s1") == (True, "")
    assert [t for _p, t, _n in w.sent] == ["\x15hi", "\x15/clear"]


async def held_lane(d, sid="s1"):
    """Occupy `sid`'s lane until the returned event is set."""
    gate = asyncio.Event()

    async def wait():
        await gate.wait()
        return True, ""

    task = asyncio.ensure_future(d._steer("reply", sid, {"text": "x"},
                                          work=wait))
    await asyncio.sleep(0)
    return gate, task


async def endings(d):
    await d._steering_lanes().drained()
    await asyncio.sleep(0)
    await d._answer_endings_idle(5)


def hearing(d):
    lost = []
    d._observers.append(SimpleNamespace(
        on_answer_lost=lambda sid, why: lost.append((sid, why))))
    return lost


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["landed", "refused_mac", "refused_phone",
                                  "question_gone"])
async def test_queued_ending_is_told_once(world, monkeypatch, case):
    monkeypatch.setattr(steering, "STEER_REPLY_WAIT_SECONDS", 0.01)
    world.delay = 0
    d = world.d
    lost = hearing(d)
    gate, held = await held_lane(d)
    if case == "landed":
        with steering.from_door():
            first = await d.reply_to_session("s1", "one")
        with steering.from_door():
            second = await d.reply_to_session("s1", "two")
        assert first == second == (True, steering.STEER_QUEUED_NOTE)
        gate.set()
        await held
        await endings(d)
        assert [t for _p, t, _n in world.sent] == ["\x15one", "\x15two"]
        assert lost == []
        return

    async def refused(*_a, **_kw):
        return False, "The terminal said no."

    monkeypatch.setattr(d, "_answer_question_now", refused)
    d._session_states["s1"]["state"] = "waiting"
    d._pending_questions["s1"] = {"id": "q1", "text": "Which?",
                                  "options": ["a", "b"]}
    buzzes, bodies = [], []

    async def push_alert(device_id, body):
        bodies.append(device_id)

    monkeypatch.setattr(devices, "is_paired", lambda did: True)
    monkeypatch.setattr(relay, "channel_ids", lambda: {"dev1": "a",
                                                       "dev2": "b"})
    monkeypatch.setattr(relay, "push_token", lambda did: "tok")
    d.phone_push_enabled = d.remote_access_enabled = True
    d._relay_connector = SimpleNamespace(push_alert=push_alert)
    caller = (steering.Caller("phone", "", device="dev1")
              if case == "refused_phone" else steering.Caller("mac", ""))
    with steering.calling(caller):
        assert await d.answer_question("s1", "q1", 0) == (
            True, steering.STEER_QUEUED_NOTE)
    if case == "question_gone":
        d._pending_questions.clear()
    gate.set()
    await held
    await endings(d)
    await asyncio.sleep(0)
    if case == "refused_mac":
        assert lost == [("s1", "The terminal said no.")] and bodies == []
    elif case == "question_gone":
        assert lost == [] and bodies == []
    else:
        assert lost == [] and bodies == ["dev1"]
        # A phone that cannot be buzzed: the Mac says it instead.
        monkeypatch.setattr(relay, "push_token", lambda did: None)
        # The label is not asked: the question is open, so this is told.
        d._session_states["s1"]["state"] = "working"
        gate, held = await held_lane(d)
        with steering.calling(caller):
            await d.answer_question("s1", "q1", 1)
        gate.set()
        await held
        await endings(d)
        assert lost == [("s1", "The terminal said no.")]
        assert bodies == ["dev1"]


@pytest.mark.asyncio
async def test_cancelling_the_caller_does_not_cancel_the_typing(world):
    task = asyncio.ensure_future(world.d.reply_to_session("s1", "keep going"))
    # Wait for the typing to actually start, not for a fixed pause that a
    # loaded machine overruns before the message reaches the lane.
    await asyncio.wait_for(world.began.wait(), 30)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await world.d._steering_lanes().drained()
    assert world.sent == [(4242, "\x15keep going", True)]
    assert world.store.steer_counts() == {"typed": 1}


@pytest.mark.asyncio
async def test_wrap_up_or_close_does_not_deadlock(world):
    world.delay = 0
    d = world.d
    d.board_close_terminal_enabled = False
    assert await asyncio.wait_for(d.wrap_up_or_close_session("s1"), 30) == (
        True, "")
    assert [t for _p, t, _n in world.sent] == ["\x15/clear"]


@pytest.mark.asyncio
async def test_a_body_calling_a_verb_on_its_own_lane_runs_inline(world):
    d = world.d
    world.delay = 0

    async def nested():
        return await d._steer("reply", "s1", {"text": "inner"})

    ok = await asyncio.wait_for(
        d._steer("permission_key", "s1", {}, work=nested), 30)
    assert ok == (True, "")
    assert [t for _p, t, _n in world.sent] == ["\x15inner"]


@pytest.mark.asyncio
async def test_a_ninth_pending_entry_is_refused(world):
    d = world.d
    gate = asyncio.Event()

    async def hold():
        await gate.wait()
        return True, ""

    futures = [d._steer_nowait("permission_key", "s1", hold)
               for _ in range(steering.STEER_MAX_PENDING)]
    assert all(futures)
    assert await d.reply_to_session("s1", "late") == (
        False, steering.STEER_FULL_REFUSAL)
    assert world.store.steer_counts() == {}
    gate.set()
    await d._steering_lanes().drained()


@pytest.mark.asyncio
async def test_a_card_ask_whose_channel_has_gone_refuses_and_never_consults(
        world, monkeypatch):
    d = world.d
    cid = world.card()
    channel = {"name": "dark-army"}
    state = {"channel": channel}
    monkeypatch.setattr(d, "_channel_for_session",
                        lambda sid: state["channel"])

    async def forbidden(*a, **k):
        raise AssertionError("a replayed ask must never consult")

    d._ask_card_consult_locked = forbidden
    state["channel"] = None
    ok, detail = await d._steer("card_ask", "s1",
                                {"card_id": cid, "text": "why?"})
    assert (ok, detail) == (False, "That session is no longer listening.")
    assert world.store.steer_counts() == {"refused": 1}


@pytest.mark.asyncio
async def test_a_card_ask_pushes_in_the_lane_and_records(world, monkeypatch):
    d = world.d
    cid = world.card()
    pushed = []
    monkeypatch.setattr(d, "_channel_for_session",
                        lambda sid: {"name": "dark-army"})

    async def push(sid, text, extra=None):
        pushed.append((sid, extra))
        return True

    d.push_channel_event = push
    assert await d.ask_card(cid, "why?") == (True, "asked")
    assert pushed == [("s1", {"kind": "user"})]
    assert world.store.steer_counts() == {"typed": 1}


@pytest.mark.asyncio
async def test_a_card_with_no_live_session_queues_nothing(world):
    card, _ = world.store.create({"title": "t", "project": "bob",
                                  "root": "/tmp", "prompt": "go",
                                  "tool": "claude", "summary": "s"})
    ok, detail = await world.d.message_card(card["id"], "hello")
    assert ok is False and detail == dm.CARD_MESSAGE_NO_SESSION_REFUSAL
    assert world.store.steer_counts() == {}


@pytest.mark.asyncio
async def test_a_phone_resend_with_the_same_mark_types_once(world):
    world.delay = 0
    digest = steering.dedupe_digest("dev", "token-aaaaaaaa")
    with steering.calling(steering.Caller("phone", digest)):
        first = await world.d.reply_to_session("s1", "once")
        again = await world.d.reply_to_session("s1", "once")
        assert first == again == (True, "")
        assert len(world.sent) == 1
        # One press may type several things; other words are not a repeat.
        assert await world.d.reply_to_session("s1", "more") == (True, "")
        assert len(world.sent) == 2

        async def child():
            return steering.pressing()

        # A task the press starts carries no mark.
        assert (await asyncio.ensure_future(child())).dedupe == ""
    rows = [dict(r) for r in world.store._conn.execute(
        "SELECT * FROM steer_queue")]
    assert steering.entry_mark(digest, "reply", "s1", {"text": "once"}) in [
        r["dedupe"] for r in rows]
    assert digest not in str(rows) and "token-aaaaaaaa" not in str(rows)


@pytest.mark.asyncio
async def test_a_resend_while_the_original_waits_joins_it(world, monkeypatch):
    digest = steering.dedupe_digest("dev", "token-bbbbbbbb")
    # The original is held mid-typing until the resend has joined it: the
    # ordering is by events, never by a sleep that hopes it is in flight.
    entered, release, two_waiting = (asyncio.Event(), asyncio.Event(),
                                     asyncio.Event())

    async def send(pid, tty, text, newline=True, **_kw):
        entered.set()
        await asyncio.wait_for(release.wait(), 30)
        world.sent.append((pid, text, newline))
        return world.result

    monkeypatch.setattr(session_io, "send_text", send)
    real_wait = world.d._steer_wait
    waiters = []

    async def counted(future):
        waiters.append(future)
        if len(waiters) == 2:
            two_waiting.set()
        return await real_wait(future)

    monkeypatch.setattr(world.d, "_steer_wait", counted)

    async def press():
        with steering.calling(steering.Caller("phone", digest)):
            return await world.d.reply_to_session("s1", "once")

    a = asyncio.ensure_future(press())
    await asyncio.wait_for(entered.wait(), 30)
    b = asyncio.ensure_future(press())
    await asyncio.wait_for(two_waiting.wait(), 30)
    release.set()
    assert await a == await b == (True, "")
    assert len(world.sent) == 1
    # Joined presses share the entry, so one late ending is told once.
    monkeypatch.setattr(steering, "STEER_REPLY_WAIT_SECONDS", 0.01)
    lost = hearing(world.d)
    entered.clear()
    release.clear()
    world.result = {"matched": True, "sent": False}
    digest = steering.dedupe_digest("dev", "token-dddddddd")

    async def door_press():
        with steering.calling(steering.Caller("phone", digest,
                                              from_door=True)):
            return await world.d.reply_to_session("s1", "again")

    first = asyncio.ensure_future(door_press())
    await asyncio.wait_for(entered.wait(), 30)
    both = [await first, await door_press()]
    assert both == [(True, steering.STEER_QUEUED_NOTE)] * 2
    release.set()
    await endings(world.d)
    assert len(lost) == 1


@pytest.mark.asyncio
async def test_two_presses_inside_the_store_write_type_once(world):
    # Both presses ask the store before either is written down — the store
    # alone cannot see the twin; the lane's own record must.
    digest = steering.dedupe_digest("dev", "token-cccccccc")

    async def press():
        with steering.calling(steering.Caller("phone", digest)):
            return await world.d.reply_to_session("s1", "once")

    a, b = await asyncio.gather(press(), press())
    assert a == b == (True, "")
    assert len(world.sent) == 1


@pytest.mark.asyncio
async def test_a_store_that_cannot_be_written_still_types(world, monkeypatch):
    world.delay = 0

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(world.store, "steer_enqueue", boom)
    assert await world.d.reply_to_session("s1", "still typed") == (True, "")
    assert len(world.sent) == 1


@pytest.mark.asyncio
async def test_the_grok_permission_key_rides_the_terminal_lane(world, monkeypatch):
    d = world.d
    order = []

    async def key(request_id, request, behavior, sid, handle, confirm=None):
        order.append("key")
        return True, ""

    d._grok_permission_key_now = key
    d._permission_requests["r1"] = {"via": "grok", "session_id": "s1"}
    monkeypatch.setattr(d, "_pty_handle_for", lambda sid, row=None: "h1")
    assert await d.answer_permission("r1", "allow") == (True, "")
    assert order == ["key"]


@pytest.mark.asyncio
async def test_shutdown_leaves_a_queued_row_on_disk(world, monkeypatch):
    d = world.d
    # The first is held mid-typing and the second is written down behind it
    # before shutdown; the first then finishes inside the grace, so the one
    # row left queued is the second's. Ordered by events, never by sleeps.
    entered, release, queued = (asyncio.Event(), asyncio.Event(),
                                asyncio.Event())

    async def send(pid, tty, text, newline=True, **_kw):
        entered.set()
        await asyncio.wait_for(release.wait(), 30)
        world.sent.append((pid, text, newline))
        return world.result

    monkeypatch.setattr(session_io, "send_text", send)
    real_wait = d._steer_wait
    waiters = []

    async def counted(future):
        # Each press waits only after its row is written down.
        waiters.append(future)
        if len(waiters) == 2:
            queued.set()
        return await real_wait(future)

    monkeypatch.setattr(d, "_steer_wait", counted)
    # A grace no load can outlast: `_stop_steering` reads it off `steering`
    # at call time, and the stop returns as soon as the typing entry settles,
    # so this costs nothing and leaves no wall-clock bound in the test.
    monkeypatch.setattr(steering, "STEER_SHUTDOWN_GRACE_SECONDS", 30)
    first = asyncio.ensure_future(d.reply_to_session("s1", "one"))
    await asyncio.wait_for(entered.wait(), 30)
    second = asyncio.ensure_future(d.reply_to_session("s1", "two"))
    await asyncio.wait_for(queued.wait(), 30)
    stop = asyncio.ensure_future(d._stop_steering())
    await asyncio.sleep(0)          # the stop has dropped the queued entry
    release.set()                   # the typing one finishes inside the grace
    await asyncio.wait_for(stop, 30)
    await asyncio.gather(first, second, return_exceptions=True)
    assert [t for _p, t, _n in world.sent] == ["\x15one"]
    assert world.store.steer_counts() == {"typed": 1, "queued": 1}


@pytest.mark.asyncio
async def test_the_grok_confirmation_poll_does_not_hold_the_lane(world, monkeypatch):
    from dark_army_daemon import grok_events
    from dark_army_daemon.vtgrid import Screen
    d = world.d
    writes = []

    async def drain(handle, seconds):
        return True

    d._pty = SimpleNamespace(
        write=lambda handle, text="", data=None: writes.append(
            data if data is not None else text) or True,
        drain=drain, screen=lambda h: shown, owns=lambda pid: None,
        get=lambda h: None)
    shown = Screen(80, 6)
    shown.feed("  ┃  ›  List\r\n  ┃  │ ls\r\n  ┃  3 (●) Yes, proceed\r\n"
               "  ┃  4 (○) No, reject (type to add feedback)".encode("utf-8"))
    monkeypatch.setattr(d, "_pty_handle_for", lambda sid, row=None: "h1")
    monkeypatch.setattr(d, "_pty_exited", lambda handle: False)
    state = {"pending": True}
    monkeypatch.setattr(grok_events, "permission_pending",
                        lambda path: state["pending"])
    monkeypatch.setattr(grok_events, "permission_request_mark",
                        lambda path: "mark-1")
    d._permission_requests["r1"] = {"via": "grok", "session_id": "s1",
                                    "events_path": "x", "ask_command": "ls",
                                    "ask_mark": "mark-1"}
    answer = asyncio.ensure_future(d.answer_permission("r1", "allow"))
    await asyncio.sleep(0.1)
    assert writes == ["3"] and not answer.done()
    assert "s1" in d._answering        # the second press is still refused
    # The lane is free: raw keys for the terminal go straight through.
    assert d.terminal_stream_input("h1", b"y") == (True, "")
    assert writes == ["3", b"y"]
    state["pending"] = False
    assert await asyncio.wait_for(answer, 30) == (True, "")
    assert "s1" not in d._answering
    assert "r1" not in d._permission_requests


# --- a removed phone's waiting words and keys ----------------------------------


def _paired_phone(name: str) -> str:
    _token, device_id, detail = devices.redeem(devices.begin(), name)
    assert device_id, detail
    return device_id


@pytest.fixture
def phones(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "DEVICES_PATH", tmp_path / "devices.json")
    monkeypatch.setattr(paths, "RELAY_PATH", tmp_path / "relay.json")
    devices.reset()
    relay.reset()
    yield _paired_phone("gone"), _paired_phone("kept")
    devices.reset()
    relay.reset()


@pytest.mark.asyncio
async def test_a_removed_phone_has_its_waiting_line_and_keys_dropped(
        world, monkeypatch, phones):
    gone, kept = phones
    d = world.d
    writes = _pty_daemon(world, monkeypatch)
    gate = asyncio.Event()

    async def hold():
        await gate.wait()
        return True, ""

    assert d._steer_nowait("permission_key", "s1", hold)

    async def press(device, text=None, key=None):
        caller = (steering.Caller("phone", "", device=device, from_door=True)
                  if device else steering.Caller("mac", ""))
        with steering.calling(caller):
            if key is None:
                return await d.terminal_input("s1", text,
                                              from_phone=bool(device))
            return await d.terminal_input("s1", "", data=key)

    lines = [asyncio.ensure_future(press(gone, "from-gone")),
             asyncio.ensure_future(press("", "from-mac")),
             asyncio.ensure_future(press(kept, "from-kept"))]
    for _ in range(3000):
        if len(world.store.steer_queued()) == 3:
            break
        await asyncio.sleep(0.01)
    stored = {r["payload"]["text"]: r["payload"].get("device")
              for r in world.store.steer_queued()}
    assert stored == {"from-gone": gone, "from-mac": None, "from-kept": kept}
    for device, key in ((gone, b"G"), (kept, b"K"), ("", b"M")):
        assert await press(device, key=key) == (True, "")

    ok, detail = d.unpair_device(gone)
    assert ok, detail
    gate.set()
    results = await asyncio.gather(*lines)
    await d._steering_lanes().drained()

    assert results[0] == (False, steering.STEER_REMOVED_REFUSAL)
    assert [r[0] for r in results[1:]] == [True, True]
    assert writes == ["from-mac", "\r", "from-kept", "\r", b"K", b"M"]
    assert world.store.steer_counts() == {"refused": 1, "typed": 2}
    assert [r.kind for r in d._steer_undelivered["s1"]] == ["terminal_line"]
