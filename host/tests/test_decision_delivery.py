# host/tests/test_decision_delivery.py
"""An answer on a card reaches the waiting agent, or the card says it did not.

`plans/2026-12-25-card-answer-reaches-agent.md`: the pure rules, the store's
one verb and the daemon half (`docs/steering-queue.md`, *An answer on a
card*).
"""
import asyncio
import sqlite3
import time

from types import SimpleNamespace

import pytest

from dark_army_daemon import (board as board_mod, board_queue,
                              decision_delivery as dd, devices, dispatch,
                              paths, relay, session_io, steering)
from dark_army_daemon import daemon as dm
from dark_army_daemon.board import (DECISION_CHANGED_REFUSAL,
                                    MAX_DECISION_CHARS, BoardStore)
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.vtgrid import Screen
from tests.test_input_draft import model_list, offer_one, paint

QUESTION = "Keep the old column or drop it? I recommend keeping it."
SID = "s1"


# --- helpers ------------------------------------------------------------------


def _store(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    return store


def _parked(store, session=SID, question=QUESTION):
    card, detail = store.create({
        "title": "rework the store", "project": "bob", "root": "/tmp",
        "prompt": "go", "tool": "claude", "column_name": "backlog"})
    assert card is not None, detail
    store.bind_session(card["id"], session)
    flagged, detail = store.flag_decision(card["id"], session, question)
    assert flagged is not None, detail
    return flagged


def _answered(store, state="", **kw):
    card = _parked(store, **kw)
    got, detail = store.answer_decision(card["id"], "keep it", QUESTION)
    assert got is not None, detail
    if state:
        assert store.mark_decision_delivery(
            got["id"], got["session_id"], QUESTION, ("",), state)
    return store.get(got["id"])


def _card(**kw):
    card = {"decision_answer": "keep it", "decision_delivery": dd.NOT_SENT,
            "link_state": "live", "session_id": SID,
            "decision_session_id": SID}
    card.update(kw)
    return card


# --- the pure rules -----------------------------------------------------------


@pytest.mark.parametrize("state", [dd.UNCONFIRMED])
def test_a_failed_answer_on_a_live_card_is_undelivered(state):
    card = _card(decision_delivery=state)
    assert dd.undelivered(card)
    assert dd.line(card)


@pytest.mark.parametrize("change", [
    {"decision_delivery": ""},
    {"decision_delivery": dd.SENDING},
    {"link_state": "ended"},
    {"session_id": "s2"},                # a new start
    {"decision_answer": ""},             # asked again
    {"decision_answer": "  "},
])
def test_an_ended_rebound_or_re_asked_card_shows_nothing(change):
    assert not dd.undelivered(_card(**change))


@pytest.mark.parametrize("compose", [dd.person_line, dd.lead_line])
def test_a_long_line_keeps_the_answer_whole_and_drops_the_question(compose):
    question, answer = "q" * MAX_DECISION_CHARS, "a" * MAX_DECISION_CHARS
    line = compose(question, answer)
    assert answer in line
    assert "q" not in line.replace("question", "")


def test_a_long_question_is_shortened_to_fit():
    line = dd.lead_line("q" * MAX_DECISION_CHARS, "yes, keep it")
    assert len(line) <= dd.LINE_CHARS
    assert "yes, keep it" in line and "…" in line


def test_a_line_is_one_line_with_no_control_characters():
    line = dd.person_line("first?\r\n\tsecond\x1b[201~?", "one\ntwo\x00\x07 three\x7f")
    assert "one two three" in line
    assert not any(ord(c) < 32 or ord(c) == 127 for c in line)


def test_the_person_line_names_the_question_and_the_lead_line_starts_as_said():
    assert dd.person_line("Which?", "Blue") == (
        "Answer to the question you parked on this card: Blue "
        "(The question was: Which?)")
    said = "Answer from Bravo, not from the person: red"
    assert dd.lead_line("Which?", said) == (
        said + " (The question you parked on this card was: Which?)")


# --- the store ----------------------------------------------------------------


def test_the_mark_verb_pins_card_session_question_answer_and_state(tmp_path):
    store = _store(tmp_path)
    try:
        card = _parked(store)
        cid = card["id"]
        # No answer yet.
        assert not store.mark_decision_delivery(
            cid, SID, QUESTION, ("",), dd.SENDING)
        store.answer_decision(cid, "keep it", QUESTION)
        assert not store.mark_decision_delivery(
            "nope", SID, QUESTION, ("",), dd.SENDING)
        assert not store.mark_decision_delivery(
            cid, "s2", QUESTION, ("",), dd.SENDING)
        assert not store.mark_decision_delivery(
            cid, SID, "another?", ("",), dd.SENDING)
        assert not store.mark_decision_delivery(
            cid, SID, QUESTION, dd.FAILED, dd.SENDING)
        assert store.mark_decision_delivery(
            cid, SID, QUESTION, ("",), dd.SENDING)
    finally:
        store.close()


def test_two_claims_have_one_winner(tmp_path):
    store = _store(tmp_path)
    try:
        card = _answered(store, state=dd.NOT_SENT)
        claims = [store.mark_decision_delivery(
            card["id"], SID, QUESTION, dd.FAILED, dd.SENDING)
            for _ in range(2)]
        assert claims == [True, False]
    finally:
        store.close()


def test_the_revision_steps_only_when_what_is_drawn_changes(tmp_path):
    # The sentence each state draws.
    assert dd.line(_card(decision_delivery=dd.NOT_SENT)) == (
        "Your answer has not reached it yet: it could not be sent.")
    assert dd.line(_card(decision_delivery=dd.UNCONFIRMED)) == (
        "Your answer was sent, but the agent has not reacted.")
    assert dd.line(_card(decision_delivery=dd.HELD)) == (
        "Your answer has not reached it yet: Dark Army cannot see the agent "
        "just now.")
    assert dd.line(_card(decision_delivery="")) == ""
    store = _store(tmp_path)
    try:
        card = _answered(store)
        cid = card["id"]

        def mark(was, state):
            assert store.mark_decision_delivery(cid, SID, QUESTION, was, state)
            return store.get(cid)["revision"]

        start = card["revision"]
        assert mark(("",), dd.SENDING) == start
        assert mark((dd.SENDING,), "") == start
        assert mark(("",), dd.SENDING) == start
        failed = mark((dd.SENDING,), dd.UNCONFIRMED)
        assert failed == start + 1
        assert mark((dd.UNCONFIRMED,), dd.SENDING) == failed + 1
        held = mark((dd.SENDING,), dd.HELD)
        assert held == failed + 2
        assert mark((dd.HELD,), dd.SENDING) == held + 1
    finally:
        store.close()


def test_a_new_question_and_a_new_answer_blank_the_mark(tmp_path):
    store = _store(tmp_path)
    try:
        card = _answered(store, state=dd.NOT_SENT)
        store.flag_decision(card["id"], SID, "Which index?")
        got = store.get(card["id"])
        assert got["decision_delivery"] == ""
        got, _ = store.answer_decision(card["id"], "the old one",
                                       "Which index?", "lead")
        assert got["decision_answer_by"] == "lead"
        assert got["decision_delivery"] == ""
    finally:
        store.close()


def test_a_sending_mark_left_by_a_restart_is_settled_unconfirmed(tmp_path):
    store = _store(tmp_path)
    try:
        card = _answered(store, state=dd.SENDING)
        other = _answered(store, session="s2")
        store.settle_interrupted_deliveries()
        got = store.get(card["id"])
        assert got["decision_delivery"] == dd.UNCONFIRMED
        assert got["revision"] == card["revision"] + 1
        assert store.get(other["id"])["decision_delivery"] == ""
    finally:
        store.close()


def test_the_two_columns_are_single_writer_and_in_no_surfaces_ring(tmp_path):
    assert board_mod.SINGLE_WRITER["decision_delivery"] == (
        "mark_decision_delivery")
    assert board_mod.SINGLE_WRITER["decision_answer_by"] == "answer_decision"
    assert "decision_delivery" in board_mod.REVISED_COLUMNS
    assert "decision_answer_by" not in board_mod.REVISED_COLUMNS
    for name in ("decision_delivery", "decision_answer_by"):
        assert name not in BoardStore._WRITABLE
        assert f"{name} TEXT NOT NULL DEFAULT ''" in board_mod._SCHEMA
        assert (name, "TEXT NOT NULL DEFAULT ''") \
            in BoardStore._ADDED_COLUMNS["cards"]


def test_a_file_without_the_columns_gains_them(tmp_path):
    path = tmp_path / "old.db"
    store = BoardStore(path)
    store.connect()
    card, _ = store.create({"title": "kept", "project": "bob", "root": "/tmp"})
    store.close()
    conn = sqlite3.connect(path)
    for column in ("decision_delivery", "decision_answer_by"):
        conn.execute(f"ALTER TABLE cards DROP COLUMN {column}")
    conn.commit()
    conn.close()
    store = BoardStore(path)
    store.connect()
    try:
        got = store.get(card["id"])
        assert got["title"] == "kept"
        assert got["decision_delivery"] == "" == got["decision_answer_by"]
    finally:
        store.close()


# --- the daemon ---------------------------------------------------------------


class Terminal:
    """A hosted terminal that records what is written into it; the Enter fires
    the real prompt hook where `hook` says so."""

    def __init__(self, d, hook=False):
        self.d = d
        self.hook = hook
        self.writes: list = []

    def write(self, handle, text="", data=None):
        self.writes.append(text)
        if text == "\r" and self.hook:
            asyncio.get_running_loop().create_task(self.d._handle_message({
                "event": "dismiss", "hook": "UserPromptSubmit",
                "session_id": SID}))
        return True

    async def drain(self, handle, timeout):
        return True

    def screen(self, handle):
        return None

    def __len__(self):
        return 1

    @property
    def enters(self):
        return self.writes.count("\r")

    @property
    def words(self):
        return "".join(w for w in self.writes if w != "\r")


class Windowed(Terminal):
    """`Terminal` with a grid: the box, or a window drawn over it that one Esc
    closes."""

    def __init__(self, d, window):
        super().__init__(d, hook=True)
        self.window = window
        self.box = ""
        self.grid = Screen(80, 24)
        self._draw()

    def _draw(self):
        if self.window:
            paint(self.grid, self.window(80))
            return
        rule = "\u2500" * 80
        rows = [self.box[i:i + 76] for i in range(0, len(self.box), 76)] or [""]
        self.grid.feed("\x1b[2J\x1b[H" + rule + "\r\n\u276f\u00a0"
                       + "\r\n  ".join(rows) + "\x1b7\r\n" + rule
                       + "\x1b8")

    def write(self, handle, text="", data=None):
        if self.window:
            self.writes.append(text)
            if text == "\x1b" and self.window is offer_one:
                self.window = None
        else:
            super().write(handle, text, data)
            self.box = "" if text == "\r" else self.box + text
        self._draw()
        return True

    def screen(self, handle):
        return self.grid


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "TURN_SECONDS", 0.3)
    monkeypatch.setattr(dd, "TURN_POLL_SECONDS", 0.02)
    monkeypatch.setattr(session_io, "PTY_ENTER_GAP_SECONDS", 0.0)
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = _store(tmp_path)
    d._board = store
    d.typed_reply_enabled = False
    tracked: list = []
    monkeypatch.setattr(
        d, "track_event",
        lambda event, props=None, **kw: tracked.append((event, props)))
    w = World(d, store, monkeypatch, tracked)
    w.session()
    try:
        yield w
    finally:
        for task in list(d.__dict__.get("_decision_watches", ())):
            task.cancel()
        store.close()


class World:
    def __init__(self, d, store, monkeypatch, tracked):
        self.d, self.store, self.monkeypatch = d, store, monkeypatch
        self.tracked = tracked
        self.pushed: list = []
        self.push_result = True
        self.term = Terminal(d)
        self.category = "waiting"
        d._pty = self.term
        monkeypatch.setattr(d, "_pty_handle_for", lambda sid, row=None: "h1")
        monkeypatch.setattr(d, "_pty_exited", lambda handle: False)
        monkeypatch.setattr(d, "_reconciled_categories",
                            lambda: {SID: self.category})

    def session(self, state="idle"):
        self.d._session_states[SID] = {
            "state": state, "provider": "claude", "last_event": time.time(),
            "pid": 4242}

    def channel(self):
        async def push(session_id, content, meta=None):
            self.pushed.append((session_id, content, meta))
            return self.push_result

        self.monkeypatch.setattr(self.d, "push_channel_event", push)
        self.monkeypatch.setattr(self.d, "_channel_for_session",
                                 lambda sid: {"port": 1})

    async def answer(self, card, words="keep it", **kw):
        return await self.d.answer_card_decision(card["id"], words, QUESTION,
                                                 **kw)

    async def resend(self, card, words="keep it", question=QUESTION):
        return await self.d.answer_card_decision(
            card["id"], words, question, resend=True)

    async def settle(self):
        for _ in range(200):
            await asyncio.sleep(0.02)
            if not self.d.__dict__.get("_decision_watches"):
                return
        raise AssertionError("the watch never ended")

    def delivery(self, card):
        return self.store.get(card["id"])["decision_delivery"]

    def published(self, card):
        cards = (self.d._board_state or {}).get("cards") or []
        return next(c for c in cards if c["id"] == card["id"])

    def delivered(self):
        return [p for e, p in self.tracked if e == "card_answer_delivered"]

    def phone(self):
        """A paired phone buzzes can reach: the bodies sent to it."""
        buzzes: list = []

        async def push_alert(device_id, body):
            buzzes.append(body)
            return True

        d = self.d
        d.phone_push_enabled = d.remote_access_enabled = True
        d._relay_connector = SimpleNamespace(push_alert=push_alert)
        self.monkeypatch.setattr(relay, "channel_ids", lambda: ["d1"])
        self.monkeypatch.setattr(relay, "push_token", lambda device: "tok")
        return buzzes

    def windowed(self, window):
        """A terminal that draws its box, with `window` over it."""
        self.term = self.d._pty = Windowed(self.d, window)
        return self.term

    def outcomes(self):
        return [p["outcome"] for p in self.delivered()]


@pytest.mark.asyncio
async def test_hosted_terminal_idle_agent_gets_the_line_and_starts(world):
    card = _parked(world.store)
    world.term.hook = True
    ok, detail = await world.answer(card)
    assert ok, detail
    await world.settle()
    assert world.term.enters == 1
    assert world.term.words.startswith(
        "Answer to the question you parked on this card: keep it")
    assert world.delivery(card) == ""
    assert "decision_undelivered" not in world.published(card)
    assert world.outcomes() == ["arrived"]
    # By name: typing into a terminal counts events of its own.
    props = world.delivered()[0]
    assert props["by"] == "person" and props["again"] is False
    assert isinstance(props["seconds"], int)


@pytest.mark.asyncio
async def test_no_turn_after_a_channel_takes_the_line_is_said(world, caplog):
    card = _parked(world.store)
    world.channel()
    buzzes = world.phone()
    ok, detail = await world.answer(card)
    assert ok, detail
    await world.settle()
    assert world.delivery(card) == dd.UNCONFIRMED
    assert len(world.pushed) == 1 and world.pushed[0][2] == {"kind": "user"}
    assert world.published(card)["decision_undelivered"] == dd.line(
        _card(decision_delivery=dd.UNCONFIRMED))
    assert any(r.levelname == "WARNING" and "keep it" not in r.getMessage()
               for r in caplog.records)
    assert world.outcomes() == ["unconfirmed"]
    assert world.delivered()[0]["buzzed"] is True
    assert [b["need"] for b in buzzes] == [
        "Open the card to see why, then press Send again"]


@pytest.mark.asyncio
async def test_no_turn_hook_but_a_working_channel_session_counts(world):
    card = _parked(world.store)
    world.channel()
    ok, _ = await world.answer(card)
    assert ok
    world.session("working")
    await world.settle()
    assert world.delivery(card) == ""
    assert world.outcomes() == ["working"]


@pytest.mark.asyncio
async def test_push_false_is_marked_warned_and_can_be_sent_again(world, caplog):
    card = _parked(world.store)
    world.channel()
    world.push_result = False
    buzzes = world.phone()
    ok, _ = await world.answer(card)
    assert ok
    assert world.delivery(card) == dd.NOT_SENT
    assert world.published(card)["decision_undelivered"] == (
        "Your answer has not reached it yet: it could not be sent.")
    assert any(r.levelname == "WARNING" for r in caplog.records)
    assert world.outcomes() == ["not_sent"]
    assert world.delivered()[0]["buzzed"] is True and len(buzzes) == 1
    _silent(world)
    # Kept for Send again, but a quiet failed answer holds no run place.
    assert SID in world.d._session_states
    assert SID not in world.d._claiming_session_ids()
    world.push_result = True
    ok, detail = await world.resend(card)
    assert ok, detail
    assert len(world.pushed) == 2
    assert "decision_undelivered" not in world.published(card)


@pytest.mark.asyncio
async def test_an_open_prompt_types_nothing(world, monkeypatch):
    card = _parked(world.store)
    monkeypatch.setattr(world.d, "_prompts_by_session", lambda: {SID: {}})
    ok, _ = await world.answer(card)
    assert ok
    assert world.term.writes == []
    assert world.delivery(card) == dd.NOT_SENT

    # A full lane is not sent either.
    card = _parked(world.store)

    async def full(*args, **kwargs):
        return False, steering.STEER_FULL_REFUSAL

    monkeypatch.setattr(world.d, "_steer", full)
    ok, _ = await world.answer(card)
    assert ok
    assert world.delivery(card) == dd.NOT_SENT
    assert world.outcomes() == ["not_sent", "not_sent"]


@pytest.mark.asyncio
async def test_an_ended_session_is_sent_nothing_and_waits_for_the_next_start(
        world):
    # Still held by Dark Army: the card's link alone says it ended.
    card = _parked(world.store)
    _end(world, card)
    ok, _ = await world.answer(card)
    assert ok
    assert world.term.writes == []
    assert world.delivery(card) == ""
    assert "keep it" in dispatch.decision_block(world.store.get(card["id"]))
    assert world.outcomes() == ["ended"]


@pytest.mark.asyncio
async def test_mid_turn_is_sent_and_not_watched(world):
    card = _parked(world.store)
    world.category = "running"
    # A full project does not hold back an agent that is already working.
    world.session("working")
    _other_run(world, "s2")

    def broken(*args, **kwargs):
        raise RuntimeError("no")

    world.monkeypatch.setattr(world.d, "_place_claims", broken)
    ok, _ = await world.answer(card)
    assert ok
    assert world.term.enters == 1
    assert not world.d.__dict__.get("_decision_watches")
    assert world.delivery(card) == ""


@pytest.mark.asyncio
async def test_a_late_turn_clears_unconfirmed_and_not_not_sent(world):
    card = _parked(world.store)
    ok, _ = await world.answer(card)
    assert ok
    await world.settle()
    assert world.delivery(card) == dd.UNCONFIRMED
    await world.d._handle_message({
        "event": "dismiss", "hook": "UserPromptSubmit", "session_id": SID})
    await asyncio.sleep(0.1)
    assert world.delivery(card) == ""
    assert "decision_undelivered" not in world.published(card)

    assert world.store.mark_decision_delivery(
        card["id"], SID, QUESTION, ("",), dd.NOT_SENT)
    await world.d._publish_board()
    world.d._decision_turn_started(SID)
    await asyncio.sleep(0.1)
    assert world.delivery(card) == dd.NOT_SENT


@pytest.mark.asyncio
async def test_resend_pressed_twice_at_once_sends_once(world):
    card = _parked(world.store)
    world.channel()
    world.push_result = False
    await world.answer(card)
    world.push_result = True
    results = await asyncio.gather(world.resend(card), world.resend(card))
    assert sorted(ok for ok, _ in results) == [False, True]
    assert len(world.pushed) == 2


@pytest.mark.asyncio
async def test_resend_refuses_another_question_other_words_and_a_replay(world):
    card = _parked(world.store)
    world.channel()
    world.push_result = False
    await world.answer(card)
    for attempt in (world.resend(card, question="another?"),
                    world.resend(card, words="drop it"),
                    world.answer(card)):          # no mark: a late replay
        assert await attempt == (False, DECISION_CHANGED_REFUSAL)
    assert len(world.pushed) == 1
    assert world.delivery(card) == dd.NOT_SENT


@pytest.mark.asyncio
async def test_resend_is_refused_once_the_answer_arrived(world):
    card = _parked(world.store)
    world.term.hook = True
    await world.answer(card)
    await world.settle()
    assert await world.resend(card) == (False, DECISION_CHANGED_REFUSAL)
    assert world.term.enters == 1


@pytest.mark.asyncio
async def test_resend_returns_the_refusal_at_the_press(world, monkeypatch):
    card = _parked(world.store)
    monkeypatch.setattr(world.d, "_prompts_by_session", lambda: {SID: {}})
    await world.answer(card)
    ok, detail = await world.resend(card)
    assert not ok and detail == dm.TERMINAL_PROMPT_REFUSAL
    assert world.delivery(card) == dd.NOT_SENT
    # In Done: sent at the press, never kept, since nothing sends a kept
    # answer of a card in Done.
    monkeypatch.setattr(world.d, "_prompts_by_session", dict)
    world.store.update(card["id"], {"column_name": "done"}, bump=False)
    world.term.hook = True
    ok, detail = await world.resend(card)
    assert ok and detail != dd.UNSEEN_WAITING
    assert world.term.enters == 1
    await world.settle()


# --- a Lead's answer ----------------------------------------------------------


LEAD_WORDS = "Answer from Bravo, not from the person: red"


def _other_run(world, session):
    """A second card of the same project, bound to a session Dark Army holds."""
    card, detail = world.store.create({
        "title": f"run {session}", "project": "bob", "root": "/tmp",
        "prompt": "go", "tool": "claude", "column_name": "backlog"})
    assert card is not None, detail
    world.store.bind_session(card["id"], session)
    world.d._session_states[session] = dict(world.d._session_states[SID],
                                            state="idle")
    return world.store.get(card["id"])


def _queued(world, title):
    card, detail = world.store.create({
        "title": title, "project": "bob", "root": "/tmp", "prompt": "go",
        "tool": "claude", "column_name": "backlog"})
    assert card is not None, detail
    got, detail = world.store.update(
        card["id"], {"queue_state": "queued", "queued_at": time.time()})
    assert got is not None, detail
    return got


def _named(world):
    d = world.d
    d.board_parallel_limit = 1
    d.board_dispatch_enabled = d.board_autostart_enabled = True
    d.board_load_ceiling = 0
    return d._queue_decision(world.store.cards())


def _end(world, card):
    world.store.update(card["id"], {"link_state": "ended"}, bump=False)


async def _drain(world):
    await world.d._publish_board()
    await world.d._flush_queue_dispatches([])


def _lead(world, monkeypatch, refused=""):
    d = world.d
    typed: list = []
    seen = {"delivered": 0, "sent_to": 0}

    async def send_text(pid, tty, text, newline=True, *, still_clear=None):
        if still_clear is not None and not still_clear():
            return {"sent": False}
        typed.append(text)
        return {"sent": True, "terminalName": "t"}

    async def delivered(act, picks=""):
        seen["delivered"] += 1

    async def dropped(act, why, left=False):
        seen.setdefault("dropped", []).append((why, left))

    monkeypatch.setattr(session_io, "send_text", send_text)
    monkeypatch.setattr(d, "_ensure_session_pid", lambda sid, st: 4242)
    monkeypatch.setattr(
        d, "_lead_may_deliver",
        lambda act, card=None: refused if act.get("written") else "")
    monkeypatch.setattr(d, "_lead_act_line",
                        lambda act, text: LEAD_WORDS)
    monkeypatch.setattr(d, "_lead_delivered", delivered)
    monkeypatch.setattr(d, "_lead_words_dropped", dropped)
    d._lead_acts[SID] = time.time()      # the press, as the judge saw it
    return {"session": SID, "row": "answer", "act": "answer",
            "label": "Bravo"}, typed, seen


@pytest.mark.asyncio
async def test_a_leads_answer_is_typed_with_its_own_opening_words(
        world, monkeypatch):
    card = _parked(world.store)
    act, typed, seen = _lead(world, monkeypatch)
    ok, detail = await world.answer(card, "red", lead=act)
    assert ok, detail
    assert len(typed) == 1 and LEAD_WORDS in typed[0]
    assert world.store.get(card["id"])["decision_answer_by"] == "lead"
    assert world.d._session_states[SID].get("turn_by") != "person"
    assert seen["delivered"] == 1
    await world.settle()
    assert world.delivered()[-1]["by"] == "lead"


@pytest.mark.asyncio
async def test_resend_of_a_refused_lead_answer_stays_the_leads(
        world, monkeypatch):
    card = _parked(world.store)
    act, typed, seen = _lead(world, monkeypatch, refused="permission")
    ok, detail = await world.answer(card, "red", lead=act)
    assert ok
    assert "did not reach the agent" in detail
    assert typed == [] and seen["delivered"] == 0
    assert world.delivery(card) == dd.NOT_SENT
    ok, detail = await world.resend(card, LEAD_WORDS)
    assert ok, detail
    assert len(typed) == 1 and LEAD_WORDS in typed[0]
    assert "Answer to the question" not in typed[0]
    assert world.d._session_states[SID].get("turn_by") != "person"


def _claims(world):
    return len(world.d._place_claims(world.store.cards(), "bob",
                                     world.d._claiming_session_ids()))


async def _late(world):
    """Past the two minutes, and one more pass or three."""
    world.monkeypatch.setattr(dd, "LATE_SECONDS", 0)
    for _ in range(3):
        await _drain(world)


def _said(d):
    return [line for line in d._chief_state().get("held_notes") or []
            if "Needs you" in line]


def _silent(world):
    """A quiet run outside a hosted terminal whose process lives, then the
    eviction sweep."""
    d = world.d
    world.monkeypatch.setattr(dm, "_still_our_process", lambda pid, p=None: True)
    world.monkeypatch.setattr(d, "_hosted_and_running", lambda sid: False)
    d._session_states[SID]["last_event_monotonic"] = time.monotonic() - 10000
    d._evict_stale_sessions()


def _unsent(world):
    return [p for e, p in world.tracked if e == "card_answer_unsent"]


@pytest.mark.asyncio
async def test_an_answer_kept_for_quiet_time_is_not_late(world, monkeypatch):
    """Kept on purpose for a paused agent: no buzz and no late mark however
    long quiet time lasts, and Send now says the time, not "changed"."""
    d = world.d
    card = _parked(world.store)
    d._session_states[SID]["quiet_paused_at"] = time.time()
    monkeypatch.setattr(d, "_quiet_hold", lambda: "quiet")
    monkeypatch.setattr(d, "_quiet_words", lambda: "Quiet until 18:00")
    await world.answer(card)
    assert world.delivery(card) == dd.HELD
    d._answer_waits[card["id"]]["since"] -= dd.LATE_SECONDS + 1
    await d._flush_held_answers()
    assert not d._answer_waits[card["id"]]["late"]
    assert _unsent(world) == [] and _said(d) == []
    ok, detail = await world.resend(card)
    assert not ok and detail.startswith("Quiet until 18:00"), detail
    # Once it is over, the full wait counts from then.
    monkeypatch.setattr(d, "_quiet_hold", lambda: "")
    assert (time.monotonic() - d._answer_waits[card["id"]]["since"]
            < dd.LATE_SECONDS)


@pytest.mark.asyncio
async def test_an_answer_goes_at_once_over_the_limit_and_no_new_card_starts(
        world, monkeypatch):
    d = world.d
    card = _parked(world.store)
    others = [_other_run(world, sid) for sid in ("s2", "s3", "s4")]
    queued = _queued(world, "fourth")
    d.board_parallel_limit = 2
    d.board_dispatch_enabled = d.board_autostart_enabled = False
    d.board_load_ceiling = 1
    monkeypatch.setattr(d, "fleet_load_snapshot",
                        lambda: {"cpu_pct": 99, "ram_pct": 99})
    monkeypatch.setattr(d, "_extra_place_hold", lambda c, n: "usage is near")
    world.term.hook = True
    async with d._dispatch_lock:
        ok, detail = await world.answer(card)
    assert ok, detail
    assert world.term.enters == 1
    await world.settle()
    assert world.delivery(card) == ""
    assert world.delivered()[-1]["over_limit"] is True

    d.board_dispatch_enabled = d.board_autostart_enabled = True
    d.board_load_ceiling = 0
    monkeypatch.setattr(d, "_extra_place_hold", lambda c, n: "")
    def start():
        """`(claims, a Start would queue, the drain's picks)`."""
        cards = world.store.cards()
        return (_claims(world),
                d._slot_refusal(world.store.get(queued["id"]), cards),
                d._queue_decision(cards))

    assert start() == (4, True, [])
    _end(world, others.pop())
    _end(world, others.pop())
    assert start() == (2, True, [])
    _end(world, others.pop())
    assert start() == (1, False, [queued["id"]])


@pytest.mark.asyncio
async def test_two_answers_go_together_and_a_parked_session_is_kept(
        world, monkeypatch):
    d = world.d
    d.board_parallel_limit = 1
    one = _parked(world.store)
    two = _parked(world.store, session="s2")
    parked = _parked(world.store, session="s3")
    gone = _parked(world.store, session="s4")
    for sid in ("s2", "s3", "s4"):
        d._session_states[sid] = dict(d._session_states[SID])
    ok, detail = await world.answer(one)
    assert ok, detail
    ok, detail = await world.answer(two)
    assert ok, detail
    assert world.term.enters == 2
    await world.settle()

    # Long silence: a parked, unanswered run is kept while its process lives,
    # through the sweep and through a restart.
    world.monkeypatch.setattr(dm, "_still_our_process", lambda pid, p=None: True)
    await d._publish_board()
    for entry in d._session_states.values():
        entry["last_event"] = time.time() - 10000
        entry["last_event_monotonic"] = time.monotonic() - 10000
    d._persist_sessions()
    restarted = BobDaemon(sessions_path=d._sessions_path)
    restarted._board = world.store
    registry = {"s3": SimpleNamespace(pid=4242)}      # s4's process is gone
    monkeypatch.setattr(restarted, "_registry_cached", lambda: registry)
    monkeypatch.setattr(restarted, "_adoptable_claude_pid",
                        lambda sid, state, pid: True)
    await restarted._readmit_owed_sessions()
    assert "s3" in restarted._session_states
    assert "s4" not in restarted._session_states
    # What was taken back is written down at once.
    assert set(dm.load_sessions(d._sessions_path)) == {"s3"}
    with monkeypatch.context() as unhosted:
        unhosted.setattr(d, "_pty", None)
        unhosted.setattr(dm, "_still_our_process",
                         lambda pid, p=None: pid == 4242)
        d._session_states["s4"]["pid"] = 999
        d._evict_stale_sessions()
    assert "s3" in d._session_states
    assert "s4" not in d._session_states
    assert parked["id"] and gone["id"]


@pytest.mark.asyncio
async def test_an_unsent_answer_is_said_once_and_clears(world, monkeypatch):
    d = world.d
    card = _parked(world.store)
    buzzes = world.phone()
    held = d._session_states.pop(SID)
    ok, detail = await world.answer(card)
    assert ok and detail == dd.UNSEEN_WAITING
    assert world.delivery(card) == dd.HELD
    await _drain(world)
    shown = world.published(card)
    sentence = dd.line(_card(decision_delivery=dd.HELD))
    assert shown["decision_undelivered"] == sentence
    assert shown["being_worked"] is True
    assert shown["needs_you"] is False and "answer_unsent" not in shown
    assert buzzes == [] and _said(d) == []

    await _late(world)
    shown = world.published(card)
    assert shown["needs_you"] is True and shown["answer_unsent"] is True
    assert shown["needs_you_line"] == sentence
    assert shown["needs_you_mark"].startswith("answer_unsent:")
    assert shown["decision_send_word"] == "Send now"
    assert shown["being_worked"] is False
    assert len(buzzes) == 1 and len(_said(d)) == 1
    assert "keep it" not in _said(d)[0] and QUESTION not in _said(d)[0]
    assert _unsent(world) == [{"why": "unseen", "by": "person",
                               "buzzed": True}]

    world.term.hook = True
    d._session_states[SID] = held
    await _drain(world)
    await _drain(world)
    await world.settle()
    assert world.term.enters == 1 and world.delivery(card) == ""
    shown = world.published(card)
    assert "decision_undelivered" not in shown
    assert "answer_unsent" not in shown and shown["needs_you"] is False
    assert _said(d) == []

    # Behind other messages in its lane: said, and a press changes nothing.
    world.monkeypatch.setattr(dd, "LATE_SECONDS", 100)
    behind = _parked(world.store)
    gate = asyncio.Event()

    async def hold():
        await gate.wait()
        return True, ""

    assert d._steer_nowait("permission_key", SID, hold)
    pressing = asyncio.ensure_future(world.answer(behind))
    for _ in range(500):
        if world.delivery(behind) == dd.SENDING \
                and d._steering_lanes().busy("pty:h1"):
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    # The press restarted the clock, and a long wait in line evicts nothing.
    assert time.monotonic() - d._session_states[SID][
        "last_event_monotonic"] < 60
    _silent(world)
    # An answer on its way keeps its place, however quiet.
    assert SID in d._session_states
    assert SID in d._claiming_session_ids()
    await _late(world)
    shown = world.published(behind)
    assert shown["needs_you"] is True
    assert shown["needs_you_line"] == (
        "Your answer has not reached it yet: other messages go first.")
    assert await world.resend(behind) == (False, dd.LANE_WAITING)
    assert world.delivery(behind) == dd.SENDING
    gate.set()
    await pressing
    await world.settle()
    assert world.term.enters == 2 and world.delivery(behind) == ""
    assert _said(d) == []

    # Not seen at its turn, with the link live: kept, never cleared.
    unseen = _parked(world.store)
    gate = asyncio.Event()
    assert d._steer_nowait("permission_key", SID, hold)
    pressing = asyncio.ensure_future(world.answer(unseen))
    for _ in range(500):
        if world.delivery(unseen) == dd.SENDING \
                and d._steering_lanes().busy("pty:h1"):
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    gone = d._session_states.pop(SID)
    gate.set()
    assert await pressing == (True, dd.UNSEEN_WAITING)
    assert world.term.enters == 2 and world.delivery(unseen) == dd.HELD
    d._session_states[SID] = gone
    await _drain(world)
    await world.settle()
    assert world.term.enters == 3 and world.delivery(unseen) == ""

    # A row an older build left `held`, in a fresh daemon.
    world.monkeypatch.setattr(dd, "LATE_SECONDS", 100)
    old = _answered(world.store, state=dd.HELD, session="s9")
    cut_off = _answered(world.store, state=dd.UNCONFIRMED, session="s8")
    fresh = BobDaemon(sessions_path=d._sessions_path.with_name("other.json"))
    fresh._board = world.store
    counted: list = []
    world.monkeypatch.setattr(
        fresh, "track_event",
        lambda event, props=None, **kw: counted.append((event, props)))
    later = World(fresh, world.store, world.monkeypatch, counted)
    await _drain(later)
    assert later.published(old)["needs_you"] is False
    await _late(later)
    assert later.published(old)["needs_you"] is True
    assert later.published(cut_off)["decision_undelivered"] == (
        "Your answer may not have arrived, and the agent has not reacted.")
    assert len(_said(fresh)) == 2
    # The failed one was counted before the restart, if at all.
    assert [p["why"] for p in _unsent(later)] == ["unseen"]


@pytest.mark.asyncio
async def test_the_persons_own_words_stop_a_kept_answer(world):
    d = world.d
    card = _parked(world.store)
    buzzes = world.phone()
    held = d._session_states.pop(SID)
    await world.answer(card)
    d._session_states[SID] = held
    await d._handle_message({
        "event": "dismiss", "hook": "UserPromptSubmit", "session_id": SID})
    assert d._session_states[SID]["turn_by"] == "person"
    await _late(world)
    assert world.term.writes == []
    assert world.delivery(card) == dd.OWN
    shown = world.published(card)
    assert shown["decision_undelivered"] == (
        "You wrote to the agent yourself, so this answer was not sent.")
    assert shown["decision_send_word"] == "Send now"
    assert "answer_unsent" not in shown and shown["needs_you"] is False
    assert buzzes == [] and _said(d) == []
    assert world.outcomes()[-1] == "own_words"
    with world.monkeypatch.context() as prompt:
        prompt.setattr(d, "_prompts_by_session", lambda: {SID: {}})
        assert (await world.resend(card))[0] is False
    assert world.delivery(card) == dd.NOT_SENT
    assert buzzes == [] and len(_said(d)) == 1
    world.term.hook = True
    ok, detail = await world.resend(card)
    assert ok, detail
    await world.settle()
    assert world.term.enters == 1 and world.delivery(card) == ""

    # A Lead's prompt does not stop it.
    other = _parked(world.store)
    world.term.hook = False
    held = d._session_states.pop(SID)
    await world.answer(other)
    d._session_states[SID] = held
    d._lead_acts[SID] = time.time()
    await d._handle_message({
        "event": "dismiss", "hook": "UserPromptSubmit", "session_id": SID})
    assert d._session_states[SID]["turn_by"] == "lead"
    await _drain(world)
    assert world.term.enters == 2
    assert world.delivery(other) != dd.OWN


@pytest.mark.asyncio
@pytest.mark.parametrize("ahead, after, sent", [
    ("reply", False, True),         # said before the press: the answer goes
    ("keys", False, True),
    ("reply", True, False),         # and written to again since
    ("cancelled", True, False),     # a reply never typed excuses nothing
])
async def test_only_words_sent_after_the_press_stop_an_answer(
        world, ahead, after, sent):
    d = world.d
    world.term.hook = True
    card = _parked(world.store)
    gate = asyncio.Event()

    async def hold():
        await gate.wait()
        return True, ""

    async def prompt():
        await d._handle_message({"event": "dismiss", "hook": "UserPromptSubmit",
                                 "session_id": SID})

    assert d._steer_nowait("permission_key", SID, hold)
    lanes = d._steering_lanes()
    waiting = None
    if ahead == "keys":
        def keys():
            asyncio.get_running_loop().create_task(prompt())
            return d._terminal_raw_input("h1", b"wait\r", SID)
        assert d._steer_raw("pty:h1", keys, SID) == (True, "")
    else:
        with steering.from_door():
            waiting = asyncio.ensure_future(
                d._steer("reply", SID, {"text": "wait"}))
            await asyncio.sleep(0)
        for _ in range(500):
            if lanes.pending("pty:h1") == 2:
                break
            await asyncio.sleep(0.01)
    pressing = asyncio.ensure_future(world.answer(card))
    for _ in range(500):
        if world.delivery(card) == dd.SENDING and lanes.pending("pty:h1") == (
                2 if ahead == "keys" else 3):
            break
        await asyncio.sleep(0.01)
    assert world.delivery(card) == dd.SENDING
    if ahead == "cancelled":
        handle = next(v.handle for v in lanes.views("pty:h1")
                      if v.text == "wait")
        assert lanes.cancel(handle) == "cancelled"
    if after:
        await prompt()
    gate.set()
    await pressing
    if waiting is not None:
        await waiting
    await world.settle()
    typed = "Answer to the question you parked" in world.term.words
    assert typed is sent
    assert world.delivery(card) == ("" if sent else dd.OWN)
    assert d._prompt_submits[SID] >= 1
    assert (world.outcomes()[-1] == "own_words") is not sent


@pytest.mark.asyncio
async def test_a_leads_kept_answer_stays_the_leads(world, monkeypatch):
    card = _parked(world.store)
    act, typed, seen = _lead(world, monkeypatch)
    held = world.d._session_states.pop(SID)
    ok, detail = await world.answer(card, "red", lead=act)
    assert ok and detail == dd.LEAD_HELD_NOTE
    assert typed == [] and world.delivery(card) == dd.HELD
    world.d._session_states[SID] = held
    world.d._session_states[SID]["last_event_monotonic"] = -1e9
    await _drain(world)
    assert world.d._session_states[SID]["last_event_monotonic"] > 0
    assert len(typed) == 1 and LEAD_WORDS in typed[0]
    assert "Answer to the question" not in typed[0]
    assert world.d._session_states[SID].get("turn_by") == "lead"
    assert seen["delivered"] == 1
    await world.settle()

    # Kept again, and judged again: refused, it is under Needs you.
    assert world.store.mark_decision_delivery(
        card["id"], SID, QUESTION, (world.delivery(card),), dd.HELD)
    world.d._held_lead_acts[card["id"]] = act
    monkeypatch.setattr(world.d, "_lead_may_deliver",
                        lambda act, card=None: "person_turn")
    await _drain(world)
    assert len(typed) == 1 and seen["delivered"] == 1
    assert world.delivery(card) == dd.NOT_SENT
    assert seen["dropped"] == [("person_turn", False)]
    shown = world.published(card)
    assert shown["needs_you"] is True and shown["answer_unsent"] is True


def _change_while_marking(world, monkeypatch):
    """The Lead's right to speak goes while the card is being marked SENDING."""
    act, typed, seen = _lead(world, monkeypatch)
    changed: list = []
    monkeypatch.setattr(
        world.d, "_lead_may_deliver",
        lambda a, card=None: "permission" if changed and a.get("written")
        else "")
    mark = world.d._decision_mark

    async def marking(card, was, state):
        result = await mark(card, was, state)
        if state == dd.SENDING:
            changed.append(True)
        return result

    monkeypatch.setattr(world.d, "_decision_mark", marking)
    return act, typed, seen


@pytest.mark.asyncio
async def test_a_leads_channel_answer_is_judged_again_right_before_it_leaves(
        world, monkeypatch):
    card = _parked(world.store)
    world.channel()
    act, typed, seen = _change_while_marking(world, monkeypatch)
    ok, detail = await world.answer(card, "red", lead=act)
    assert ok
    assert "did not reach the agent" in detail
    assert world.pushed == [] and typed == [] and seen["delivered"] == 0
    assert world.delivery(card) == dd.NOT_SENT
    assert seen["dropped"] == [("permission", False)]


@pytest.mark.asyncio
async def test_a_leads_typed_answer_refused_at_the_line_tells_the_lead(
        world, monkeypatch):
    card = _parked(world.store)
    act, typed, seen = _change_while_marking(world, monkeypatch)
    ok, detail = await world.answer(card, "red", lead=act)
    assert ok
    assert "did not reach the agent" in detail
    assert typed == [] and seen["delivered"] == 0
    assert world.delivery(card) == dd.NOT_SENT
    assert seen["dropped"] == [("permission", False)]


def test_a_handed_over_run_takes_the_undelivered_answer_with_it(tmp_path):
    store = _store(tmp_path)
    try:
        card = _answered(store)
        assert store.hand_over_run(card["id"], SID, "successor", "Work")[0]
        assert store.get(card["id"])["decision_session_id"] == "successor"
        assert store.mark_decision_delivery(
            card["id"], "successor", QUESTION, ("",), dd.NOT_SENT)
    finally:
        store.close()


def test_a_handed_over_pending_question_is_no_longer_routine(tmp_path):
    store = _store(tmp_path)
    try:
        card = _parked(store)
        flagged, detail = store.flag_decision(
            card["id"], SID, QUESTION, mark=board_queue.ROUTINE_MARK)
        assert flagged is not None, detail
        assert board_queue.decision_marked(flagged)
        moved, detail = store.hand_over_run(card["id"], SID, "successor", "Work")
        assert moved is not None, detail
        assert moved["decision_session_id"] == SID
        assert not board_queue.decision_marked(moved)
    finally:
        store.close()


@pytest.mark.asyncio
async def test_a_question_answered_after_a_hand_over_can_be_sent_again(world):
    card = _parked(world.store, session="before")
    moved, detail = world.store.hand_over_run(card["id"], "before", SID, "Work")
    assert moved is not None, detail
    assert moved["decision_session_id"] == "before"
    world.channel()
    world.push_result = False
    await world.answer(card)
    assert world.store.get(card["id"])["decision_session_id"] == SID
    assert world.delivery(card) == dd.NOT_SENT
    assert world.published(card)["decision_undelivered"]
    world.push_result = True
    ok, detail = await world.resend(card)
    assert ok, detail


@pytest.mark.parametrize("state,after,steps", [
    (dd.SENDING, dd.UNCONFIRMED, 1),
    (dd.NOT_SENT, dd.NOT_SENT, 0),
])
def test_a_hand_over_mid_send_says_the_answer_is_unconfirmed(
        tmp_path, state, after, steps):
    store = _store(tmp_path)
    try:
        card = _answered(store, state=state)
        moved, detail = store.hand_over_run(card["id"], SID, "successor", "Work")
        assert moved is not None, detail
        assert moved["decision_delivery"] == after
        assert moved["revision"] == card["revision"] + steps
        assert dd.undelivered(moved) == (after in dd.FAILED)
    finally:
        store.close()


# --- an answer from a phone that is removed while it waits ---------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("reply_wait", [0.05, 30.0])
async def test_a_removed_phone_waiting_answer_is_marked_not_sent(
        world, monkeypatch, tmp_path, reply_wait):
    """Both sides of the reply wait: the press that was told "queued" and the
    one still waiting. Either way the card offers Send again, once counted."""
    monkeypatch.setattr(paths, "DEVICES_PATH", tmp_path / "devices.json")
    monkeypatch.setattr(steering, "STEER_REPLY_WAIT_SECONDS", reply_wait)
    devices.reset()
    _token, phone, detail = devices.redeem(devices.begin(), "iPhone")
    assert phone, detail
    world.channel()
    card = _parked(world.store)
    gate = asyncio.Event()

    async def hold():
        await gate.wait()
        return True, ""

    assert world.d._steer_nowait("permission_key", SID, hold)

    async def press():
        with steering.calling(steering.Caller("phone", "", device=phone)):
            return await world.answer(card)

    pressing = asyncio.ensure_future(press())
    for _ in range(500):
        lanes = world.d._steering_lanes()
        if world.delivery(card) == dd.SENDING and lanes.busy("pty:h1") \
                and (reply_wait > 1 or pressing.done()):
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    assert devices.unpair(phone)[0]
    gate.set()
    assert await pressing == (True, "answered")
    await world.d._steering_lanes().drained()

    assert world.delivery(card) == dd.NOT_SENT
    assert world.published(card)["decision_undelivered"]
    assert world.outcomes() == ["not_sent"]
    assert world.pushed == []
    devices.reset()


# --- a window of Claude Code's own over the agent's box -----------------------


@pytest.mark.asyncio
async def test_an_answer_reaches_the_agent_with_the_offer_over_the_box(world):
    card = _parked(world.store)
    term = world.windowed(offer_one)
    buzzes = world.phone()
    ok, detail = await world.answer(card)
    assert ok, detail
    await world.settle()
    assert term.writes[0] == "\x1b" and term.writes.count("\x1b") == 1
    assert term.enters == 1
    assert term.words.count("keep it") == 1
    assert world.delivery(card) == ""
    assert world.outcomes() == ["arrived"] and buzzes == []
    assert world.delivered()[0]["buzzed"] is False


@pytest.mark.asyncio
async def test_an_answer_refused_by_a_window_over_the_box_can_be_sent_again(
        world):
    card = _parked(world.store)
    term = world.windowed(model_list)
    buzzes = world.phone()
    ok, _ = await world.answer(card)
    assert ok
    assert term.writes == []
    assert world.delivery(card) == dd.NOT_SENT
    assert world.published(card)["decision_undelivered"] == dd.WINDOW_LINE
    assert world.delivered()[0]["buzzed"] is True
    assert buzzes == [{
        "title": "Your answer did not arrive", "badge": buzzes[0]["badge"],
        "kind": "attention", "work": "rework the store",
        "card_id": card["id"],
        "need": "Close the window in its terminal, then press Send now"}]
    assert await world.resend(card) == (False, dm.TERMINAL_WINDOW_REFUSAL)
    assert term.writes == [] and len(buzzes) == 1
    assert world.published(card)["decision_undelivered"] == dd.WINDOW_LINE
    term.window = None
    term._draw()
    ok, detail = await world.resend(card)
    assert ok, detail
    await world.settle()
    assert term.enters == 1 and term.words.count("keep it") == 1
    assert world.delivery(card) == ""


@pytest.mark.asyncio
async def test_one_buzz_per_question_with_a_window_over_the_box(world):
    card = _parked(world.store)
    world.windowed(model_list)
    buzzes = world.phone()
    await world.answer(card)
    assert world.d._answer_buzz(world.store.get(card["id"]), True) is False
    assert len(buzzes) == 1
    other = "Which index?"
    await world.d.flag_decision_by_session(SID, other)
    await world.d.answer_card_decision(card["id"], "the old one", other)
    assert world.delivery(card) == dd.NOT_SENT
    # The new question's own buzz goes out between them.
    assert [b["title"] for b in buzzes].count("Your answer did not arrive") == 2
    # Send again on a kept answer is a press read at once: no buzz.
    world.store.mark_decision_delivery(
        card["id"], SID, other, (dd.NOT_SENT,), dd.HELD)
    await world.d._publish_board()
    world.d._answer_buzzed.clear()
    await world.resend(card, "the old one", other)
    assert world.delivery(card) == dd.NOT_SENT
    assert [b["title"] for b in buzzes].count("Your answer did not arrive") == 2
