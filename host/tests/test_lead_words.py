"""What a Lead's words may do to a card agent (`docs/chief-agent.md`, *A card's
question goes to its Lead first*): one rule, judged at the press and again where
the words are typed. A routine question, the person's own quoted answer, a fact
to a working agent, and work for one that stopped with nothing open."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from dark_army_daemon import lead_route as lr, origin, session_io, steering
from dark_army_daemon import board_queue, decision_delivery, session_store
from dark_army_daemon import daemon as daemon_module
from tests.test_lead_coordinates_cards import _card
from tests.test_lead_route_daemon import World
from tests.test_steering_daemon import endings
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

_CLOSINGS = json.loads((Path(__file__).parent / "fixtures"
                        / "closing_messages.json").read_text())
FIXTURE = _CLOSINGS["messages"]
REPORT = FIXTURE[0]["text"]


class Words(World):
    """`World`, with a terminal that records what is typed into it."""

    def __init__(self, d, monkeypatch, **kw):
        super().__init__(d, monkeypatch, **kw)
        self.typed: list = []
        self.notes: list = []
        self.on_type = None
        self.pids: list = []

        async def board_call(verb, cid="", *args):
            if verb == "cards":
                return list(d._board_state["cards"])
            card = next((c for c in d._board_state["cards"]
                         if c["id"] == cid), None)
            if verb == "add_message":
                self.notes.append((args[0], args[1]))
                return ({"id": "m"}, "")
            if verb == "answer_decision":
                card["decision_answer"] = args[0]
                return (card, "answered")
            return card

        async def send_text(pid, tty, text, newline=True, *, still_clear=None):
            if self.on_type:
                self.on_type()
            if still_clear is not None and not still_clear():
                return {"sent": False}
            self.typed.append(text)
            self.pids.append(pid)
            return {"sent": True, "terminalName": "t"}

        monkeypatch.setattr(d, "_board_call", board_call)
        monkeypatch.setattr(session_io, "send_text", send_text)
        monkeypatch.setattr(d, "_ensure_session_pid",
                            lambda sid, st: 5151 if sid == "s-rev" else 4242)
        monkeypatch.setattr(d, "_schedule_agents_push", lambda: None)
        d._chief_state()["delegations"]["lead-main"] = {
            "target": "mission", "route": "c1", "kind": "milestone",
            "card": "c1"}

    def dialog(self, **kw):
        super().dialog(**kw)
        # What the next agents push publishes, and the pick verb reads.
        self.d._questions["s-card"] = dict(self.d._pending_questions["s-card"])

    @property
    def state(self):
        return self.d._session_states["s-card"]

    def stopped(self, closing=REPORT):
        """A turn that ended with `closing`, nothing open before it."""
        self.says(closing)
        self.state.update(state="idle", open_ask=False, asked_since=False)

    async def press(self, action, **args):
        args.setdefault("card_id", "c1")
        ok, detail, _ = await self.d.handoff_action("lead-main", action, args)
        return ok, detail

    async def send(self, text="Repair the failing check."):
        return await self.press("message", text=text)

    def record(self, action="message", **args):
        card = self.d._board_state["cards"][0]
        return self.d._lead_act_record("lead-main", action, card, args)

    async def hold_lane(self):
        """Occupy the card session's lane until the returned event is set."""
        gate = asyncio.Event()

        async def wait():
            await gate.wait()
            return True, ""

        task = asyncio.get_running_loop().create_task(
            self.d._steer("reply", "s-card", {"text": "x"}, work=wait))
        await asyncio.sleep(0)
        return gate, task

    def dropped(self):
        return self.names("lead_words_dropped")


_TOLD = "<task-notification>done</task-notification>"
_NOTICE = {"type": "user", "origin": {"kind": "task-notification"},
           "promptSource": "system", "queueTranscriptOnly": True,
           "message": {"content": _TOLD}}


def _append(w, *records):
    with open(w.transcript, "a") as handle:
        handle.write("".join(json.dumps(r) + "\n" for r in records))


def _notices(w, count=3):
    """Notices that woke nobody, each queued and taken off again."""
    _append(w, *[
        {"type": "queue-operation", "operation": "enqueue", "content": _TOLD},
        {"type": "queue-operation", "operation": "dequeue"},
        _NOTICE] * count)


def _woke(w):
    _append(w, {**_NOTICE, "turnOrigin": "task-notification"})


@pytest.fixture
def words(daemon, monkeypatch):
    d, _ = daemon
    return Words(d, monkeypatch)


# --- a fact, and work ---------------------------------------------------------


@pytest.mark.asyncio
async def test_a_fact_reaches_a_working_agent_behind_its_fixed_line(words):
    ok, detail = await words.send("The check is in the second folder.")
    assert ok, detail
    assert words.typed[0].endswith(
        "A note from Bravo, not an answer. Anything you have asked the person "
        "is still unanswered. The check is in the second folder.")
    assert any("Bravo sent:" in note for author, note in words.notes
               if author == "bob")


@pytest.mark.asyncio
@pytest.mark.parametrize("column", ["in_progress", "done"])
async def test_repair_reaches_an_agent_stopped_on_a_report(words, column):
    words.d._board_state["cards"][0]["column_name"] = column
    words.stopped()
    ok, detail = await words.send()
    assert ok, detail
    assert ("Work from Bravo, not an answer. If you are waiting for the "
            "person's decision, do not act on it; ask again. Repair the "
            "failing check.") in words.typed[0]


def _unmarked_popup(w):
    w.stopped()
    w.dialog()
    w.state["state"] = "idle"


def _unmarked_parked(w):
    w.stopped()
    w.park(mark=False)


def _closing(text):
    def arrange(w):
        w.stopped()
        w.says(text)
    return arrange


def _unreadable(w):
    w.stopped()
    w.state["transcript_path"] = "/nonexistent/transcript.jsonl"


def _stale(w):
    w.stopped()
    with open(w.transcript, "a") as handle:
        handle.write(json.dumps({"type": "user", "message": {
            "content": "go on"}}) + "\n")


def _earlier(w):
    w.stopped()
    w.state["open_ask"] = True


def _unknown_after_restart(w):
    w.stopped()
    w.state.pop("open_ask")


#: case -> (arrange, the reason it is refused for)
REFUSED = {
    "unmarked_popup": (_unmarked_popup, "question_open"),
    "unmarked_parked": (_unmarked_parked, "unmarked"),
    "closing_question": (_closing("Shall I delete the old table?"),
                         "question_open"),
    "marker_no_question_mark": (_closing(
        "Parked for now.\n\n<!-- bob-tldr: pick a format -->"),
        "question_open"),
    "risky_statement": (_closing(
        "The next step would publish the release, so I stopped."),
        "question_open"),
    "unreadable": (_unreadable, "unreadable"),
    "stale_closing": (_stale, "unreadable"),
    "one_stop_earlier": (_earlier, "asked_earlier"),
    "unknown_after_a_restart": (_unknown_after_restart, "asked_earlier"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(REFUSED))
@pytest.mark.parametrize("text", ["Repair the failing check.", "carry on"])
async def test_repair_refused(words, case, text):
    arrange, why = REFUSED[case]
    arrange(words)
    ok, detail = await words.send(text)
    assert not ok and detail.startswith(lr.refusal_words(why)), case
    assert not words.typed


@pytest.mark.asyncio
async def test_repair_refused_when_a_question_appears_before_the_keys(words):
    words.stopped()
    words.on_type = lambda: words.state.update(open_ask=True)
    ok, detail = await words.send()
    assert not ok and detail == lr.refusal_words("asked_earlier")
    assert not words.typed
    assert words.dropped() == [
        {"act": "message", "why": "asked_earlier", "rule": "none"}]


@pytest.mark.parametrize("message", FIXTURE,
                         ids=[str(n) for n in range(len(FIXTURE))])
def test_the_closing_fixture_is_read_both_ways(message):
    got = lr.question_open(message["text"], {"open_ask": False})
    assert bool(got) is message["open"], message["text"]


# --- the four gaps ------------------------------------------------------------


@pytest.mark.asyncio
async def test_gap_1_a_turn_parked_on_a_question_is_not_working(words):
    words.says("Shall I delete the old table?")
    words.state.update(turn_parked_at=1.0, open_ask=False)
    ok, detail = await words.send()
    assert not ok and detail.startswith(lr.refusal_words("question_open"))
    assert not words.typed


@pytest.mark.asyncio
async def test_gap_1_a_fact_is_judged_again_when_the_turn_parks(words):
    record = words.record()
    assert record["row"] == "fact"
    words.state["turn_parked_at"] = 1.0
    words.says("The suite is queued.")
    # Parked: judged by the parked rule, so an unknown question holds it.
    words.state.pop("open_ask", None)
    assert words.d._lead_may_deliver(record) == "asked_earlier"
    words.state["open_ask"] = False
    assert words.d._lead_may_deliver(record) == ""


async def _queued_message(words, change):
    gate, held = await words.hold_lane()
    sending = asyncio.get_running_loop().create_task(words.send())
    await asyncio.sleep(0.05)
    change()
    gate.set()
    await held
    return await sending


@pytest.mark.asyncio
async def test_gap_2_a_waiting_message_is_dropped_after_a_risky_ask(words):
    def ask():
        words.says("Shall I delete the old table?")
        words.state.update(state="idle", open_ask=True, asked_since=True)

    ok, detail = await _queued_message(words, ask)
    assert not ok and detail == lr.refusal_words("stopped")
    assert not words.typed
    assert words.dropped()[0]["act"] == "message"
    # Told once, by the judge: nothing tells it a second time.
    assert len([t for _s, t in words.pushed if "was not typed" in t]) == 1
    assert any(sid == "lead-main" and "was not typed" in text
               for sid, text in words.pushed)


@pytest.mark.asyncio
async def test_gap_2_a_replay_after_a_restart_is_judged_the_same(words):
    record = json.loads(json.dumps(words.record()))
    words.state.update(state="idle")
    ok, detail = await words.d._steer_body(
        "card_message", "s-card",
        {"card_id": "c1", "text": "go on", "lead": record})
    assert not ok and not words.typed
    ok, _ = await words.d._steer_body(
        "card_message", "s-card",
        {"card_id": "c1", "text": "go on", "lead": "not a record"})
    assert not ok and not words.typed
    assert words.dropped()[-1]["why"] == "unreadable"


@pytest.mark.asyncio
async def test_a_persons_own_message_carries_no_record(words):
    ok, detail = await words.d._steer_body(
        "card_message", "s-card", {"card_id": "c1", "text": "go on"})
    assert ok, detail
    assert words.typed[0].endswith("go on")
    assert "not an answer" not in words.typed[0]


@pytest.mark.asyncio
async def test_gap_3_a_late_answer_after_a_second_question(words):
    assert words.park()
    words.end_turn()
    words.says("Also, shall I delete the old table?")
    words.d._lead_note_stop("s-card")
    words.end_turn()
    assert words.card() is not None
    ok, detail = await words.press("answer", text="red")
    assert not ok and detail.startswith(lr.refusal_words("question_open"))
    assert words.card() is not None
    assert not words.d._board_state["cards"][0]["decision_answer"]


@pytest.mark.asyncio
async def test_gap_4_an_unmarked_question_on_another_card(words):
    words.d._board_state["cards"].append(_card(
        "c2", column="in_progress", session_id="s-card", link_state="live",
        decision_question="Which plan do we pay for?",
        decision_session_id="s-card", decision_mark=""))
    ok, detail = await words.send()
    assert not ok and detail.startswith(lr.refusal_words("unmarked"))
    assert not words.typed
    assert words.d._lead_may_deliver(words.record()) == "unmarked"


# --- the press and the keys ----------------------------------------------------


@pytest.mark.asyncio
async def test_a_lead_picks_in_a_routine_popup(words):
    words.dialog(header="Routine")
    words.state.update(open_ask=False)
    ok, detail = await words.press("pick", picks=[2])
    assert ok, detail
    assert words.typed[0] == "2"
    assert ("bob", "Bravo chose in the pop-up: 2") in words.notes


@pytest.mark.asyncio
async def test_a_popup_changed_between_the_press_and_the_keys(words):
    words.dialog(header="Routine")
    gate, held = await words.hold_lane()
    picking = asyncio.get_running_loop().create_task(
        words.press("pick", picks=[1]))
    await asyncio.sleep(0.05)
    words.dialog(header="Routine", qid="tu2")
    gate.set()
    await held
    ok, detail = await picking
    assert not ok and not words.typed
    assert words.dropped()[0]["act"] == "pick"


@pytest.mark.asyncio
async def test_no_lead_picks_in_an_unmarked_popup(words):
    words.dialog()
    ok, detail = await words.press("pick", picks=[1])
    assert not ok and detail.startswith(lr.refusal_words("question_open"))
    assert not words.typed


@pytest.mark.asyncio
async def test_a_lead_answers_a_routine_parked_question(words):
    assert words.park()
    words.end_turn()
    ok, detail = await words.press("answer", text="red")
    assert ok, detail
    card = words.d._board_state["cards"][0]
    assert card["decision_answer"] == "Answer from Bravo, not from the person: red"
    # No channel: typed into the agent's terminal.
    assert words.typed and words.card() is None
    assert "Answer from Bravo, not from the person: red" in words.typed[-1]
    # Answered but not arrived: a note is told that, never that the person
    # has not answered.
    card.update(decision_delivery="held", link_state="live",
                decision_session_id="s-card")
    words.stopped("Which colour? Say one.")
    ok, detail = await words.send()
    assert not ok
    assert detail.startswith(lr.refusal_words("answer_unsent"))
    assert "has not reached that agent yet" in detail


@pytest.mark.asyncio
async def test_a_red_row_raised_for_something_else_stays(words):
    assert words.park()
    words.end_turn()
    words.d._raise_card("s-card", {"event": "add", "hook": "Stop",
                                   "session_id": "s-card", "message": "other"})
    ok, detail = await words.press("answer", text="red")
    assert not ok and detail.startswith(lr.refusal_words("question_open"))
    assert words.card() is not None


# --- the person's own answer, handed on ----------------------------------------


QUOTE = {"persons_word": "the blue one, please",
         "question": "Which colour?"}


@pytest.mark.asyncio
async def test_the_persons_answer_to_a_popup_is_handed_on(words):
    words.dialog()                       # unmarked: his to answer
    ok, detail = await words.press("pick", picks=[2], **QUOTE)
    assert ok, detail
    assert words.typed[0] == "2"
    assert any("handed on the person's answer" in n and "picks: 2" in n
               for _, n in words.notes)


@pytest.mark.asyncio
async def test_the_persons_answer_to_a_parked_question_is_handed_on(words):
    words.park(mark=False)
    words.end_turn()
    ok, detail = await words.press("answer", text="my own words", **QUOTE)
    assert ok, detail
    answer = words.d._board_state["cards"][0]["decision_answer"]
    assert answer == ("The person's answer, handed on by Bravo: "
                      "\u201cthe blue one, please\u201d")
    assert "my own words" not in answer


@pytest.mark.asyncio
async def test_the_persons_answer_to_a_stop_is_handed_on(words):
    words.stopped("Which colour? Say one.")
    _notices(words)
    words.state["open_ask"] = True
    ok, detail = await words.press("message", **QUOTE)
    assert ok, detail
    assert words.typed[0].endswith(
        "The person's answer, handed on by Bravo: "
        "\u201cthe blue one, please\u201d")
    assert words.state["open_ask"] is False


@pytest.mark.asyncio
async def test_a_quote_for_a_question_no_longer_asked(words):
    words.stopped("Which font should the header use?")
    _notices(words)
    ok, detail = await words.press("message", **QUOTE)
    assert not ok and detail == lr.refusal_words("quote")
    assert not words.typed


@pytest.mark.asyncio
async def test_a_quote_never_answers_a_permission_prompt(words, monkeypatch):
    words.stopped("Which colour?")
    monkeypatch.setattr(words.d, "_prompts_by_session", lambda: {"s-card": {}})
    ok, detail = await words.press("message", **QUOTE)
    assert not ok and detail == lr.refusal_words("permission")
    assert not words.typed


@pytest.mark.asyncio
async def test_a_short_quote_of_the_question_is_refused(words):
    words.stopped("Which colour?")
    ok, _ = await words.press("message", persons_word="blue",
                              question="colour?")
    assert not ok and not words.typed


# --- an agent parked on its own background work --------------------------------


def _park_turn(w, text, sid="s-card"):
    """A turn that ended only to wait for the agent's own background work."""
    w.says(text)
    w.d._session_states[sid]["turn_parked_at"] = 1.0
    w.d._lead_note_stop(sid)


def _waiting(w, text="The suite is queued."):
    w.d._lead_note_started("s-card", "launch")
    _park_turn(w, text)


@pytest.mark.asyncio
async def test_parked_note_replays_26_december(words):
    """A progress line naming a security check left the agent closed to a
    Lead until the person typed there."""
    words.d._lead_note_started("s-card", "launch")
    for n, text in enumerate(_CLOSINGS["security_day"]):
        if n:
            words.state.pop("turn_parked_at", None)
            words.d._lead_note_started("s-card", "machine")
        _park_turn(words, text)
    ok, detail = await words.send("The person said to wait longer.")
    assert ok, detail
    assert "A note from Bravo, not an answer." in words.typed[0]


@pytest.mark.asyncio
async def test_parked_note_never_the_work_line(words):
    _waiting(words)
    ok, detail = await words.send("Wait two hours for the tests.")
    assert ok, detail
    assert words.typed[0].endswith(
        "A note from Bravo, not an answer. Anything you have asked the person "
        "is still unanswered. Wait two hours for the tests.")
    assert "Work from" not in words.typed[0]


@pytest.mark.parametrize("message", _CLOSINGS["parked"],
                         ids=[str(n) for n in range(len(_CLOSINGS["parked"]))])
def test_parked_note_reads_a_progress_line(message):
    got = lr.question_open(message["text"], {"open_ask": False}, parked=True)
    assert got == ("question_open" if message["open"] else "")


def test_parked_note_pattern_reads_blank_lines_once():
    """An opening that crossed newlines took seconds of the daemon loop on a
    long run of blank lines."""
    assert r"[\s" not in lr._PERSON_ASKED_RE.pattern
    assert not lr.asks_person("The suite is queued." + "\n" * 20000 + "Done.")


@pytest.mark.asyncio
async def test_parked_note_after_an_earlier_real_question(words):
    _waiting(words, "Shall I delete the old table?")
    for text in ("The build is running.", "The suite is queued."):
        words.state.pop("turn_parked_at", None)
        words.d._lead_note_started("s-card", "machine")
        _park_turn(words, text)
    ok, detail = await words.send()
    assert not ok and detail.startswith(lr.refusal_words("asked_earlier"))
    assert not words.typed


def _popup(w):
    w.dialog()


def _parked_question(w):
    w.park()


def _permission(w):
    w.d._prompts_by_session = lambda: {"s-card": {}}


def _failed(w):
    w.state["state"] = "error"


@pytest.mark.asyncio
@pytest.mark.parametrize("arrange,why", [
    (_popup, "question_open"), (_parked_question, "question_open"),
    (_permission, "permission"), (_failed, "failed")])
async def test_parked_note_refused(words, arrange, why):
    _waiting(words)
    arrange(words)
    _notices(words)
    assert words.d._lead_may_deliver(words.record()) == why
    ok, detail = await words.send()
    assert not ok and detail.startswith(lr.refusal_words(why))
    assert not words.typed


@pytest.mark.asyncio
async def test_record_only_notices_do_not_stop_a_note(words):
    _waiting(words)
    _append(words, *[{"type": "data-flow-records",
                      "records": ["x" * 400]}] * 700)
    _notices(words, 17)
    ok, detail = await words.send("The person said to wait longer.")
    assert ok, detail
    assert "A note from Bravo, not an answer." in words.typed[0]


@pytest.mark.asyncio
async def test_record_only_notices_hide_no_question(words):
    words.stopped("Shall I delete the old table?")
    _notices(words)
    ok, detail = await words.send()
    assert not ok and detail.startswith(lr.refusal_words("question_open"))

    words.stopped("The suite is queued.")
    _notices(words, 1)
    _woke(words)
    _notices(words, 1)
    ok, detail = await words.send()
    assert not ok and detail.startswith(lr.refusal_words("unreadable"))

    # It wakes after the first judging, while the note is being typed.
    words.stopped("The suite is queued.")
    _notices(words)
    assert words.d._lead_may_deliver(words.record()) == ""
    words.on_type = lambda: _woke(words)
    ok, detail = await words.send()
    assert not ok and detail == lr.refusal_words("unreadable")
    assert not words.typed


@pytest.mark.asyncio
async def test_parked_note_delivered_when_the_turn_parks_before_the_keys(words):
    words.stopped("The suite is queued.")
    words.state.update(state="working", open_ask=False)
    words.on_type = lambda: words.state.update(turn_parked_at=1.0)
    ok, detail = await words.send()
    assert ok, detail
    assert "A note from Bravo" in words.typed[0]


@pytest.mark.asyncio
async def test_parked_note_dropped_when_a_new_turn_started(words):
    _waiting(words)
    words.on_type = lambda: words.state.update(turn_no=99)
    ok, detail = await words.send()
    assert not ok and detail == lr.refusal_words("changed")
    assert not words.typed
    assert any(sid == "lead-main" and lr.refusal_words("changed") in text
               for sid, text in words.pushed)


@pytest.mark.asyncio
async def test_parked_note_after_a_stop_hook(words):
    words.d._lead_note_started("s-card", "launch")
    words.says("The security check is running.")
    _notices(words)
    words.state.update(subagents={"helper": 9999999999.0})
    words.d._parked_reason = lambda state: "1 background task(s)"
    await words.d._handle_message({
        "event": "add", "hook": "Stop", "session_id": "s-card",
        "message": "Waiting for input",
        "transcript_path": words.transcript})
    assert words.state.get("turn_parked_at")
    assert words.state["open_ask"] is False
    ok, detail = await words.send()
    assert ok, detail


async def _late_park(w, monkeypatch, text, before=False):
    """A stop read as an ended turn, then found parked by the grace re-check."""
    w.d._lead_note_started("s-card", "launch")
    w.state["open_ask"] = before
    w.says(text)
    w.d._lead_note_stop("s-card")
    monkeypatch.setattr(w.d, "_card_verdict", lambda sid, msg: ("1 task", False))
    await w.d._grace_recheck("s-card", {"hook": "Stop"}, "working")


@pytest.mark.asyncio
@pytest.mark.parametrize("text,before,open_ask", [
    ("The security check is running.", False, False),
    ("The security check is running.", True, True),
    ("Shall I delete the old table?", False, True)])
async def test_parked_note_when_the_grace_recheck_finds_it_parked(
        words, monkeypatch, text, before, open_ask):
    await _late_park(words, monkeypatch, text, before)
    assert words.state["open_ask"] is open_ask
    ok, _ = await words.send()
    assert ok is not open_ask


@pytest.mark.asyncio
async def test_parked_note_refusal_is_logged_and_counted(words, caplog):
    _waiting(words, "Shall I delete the old table?")
    with caplog.at_level("INFO"):
        ok, _ = await words.send("secret words")
    assert not ok
    assert words.names("lead_message_refused") == [
        {"target": "building", "by": "lead", "why": "question_open",
         "rule": "asks"}]
    lines = [r.getMessage() for r in caplog.records
             if "question_open" in r.getMessage()]
    assert lines and not any("secret words" in line for line in lines)


@pytest.mark.asyncio
async def test_parked_note_quotes_the_person_without_a_question(words):
    _waiting(words)
    ok, detail = await words.press("message", text="Wait longer.",
                                   persons_word="give it two hours")
    assert ok, detail
    assert words.typed[0].endswith(
        "Wait longer. The person said: \u201cgive it two hours\u201d")
    assert "A note from Bravo" in words.typed[0]


# --- the agent reviewing a finished card ---------------------------------------


def _reviewing(w, purpose="review", state="working", column="done", **entry):
    # A Lead that holds the card, not a turn holding only its question.
    w.d._chief_state()["delegations"]["lead-main"] = {"target": "mission"}
    card = w.d._board_state["cards"][0]
    card.update(column_name=column, link_state="ended")
    w.d._consults["c1"] = dict(
        {"card_id": "c1", "session_id": "s-rev", "purpose": purpose}, **entry)
    w.d._session_states["s-rev"] = {
        "state": state, "open_ask": False, "asked_since": False, "turn_no": 1,
        "origin": origin.stamp("card-review", "c1"), "last_event": 0.0,
        "transcript_path": w.transcript}


async def _to_review(w, text="The person said the wait may be longer.", **kw):
    return await w.press("message", text=text, target="review", **kw)


@pytest.mark.asyncio
@pytest.mark.parametrize("purpose", ["review", "review_merge"])
async def test_review_target_reaches_the_reviewer_not_the_builder(words,
                                                                  purpose):
    _reviewing(words, purpose=purpose)
    ok, detail = await _to_review(words)
    assert ok, detail
    assert words.pids == [5151]
    assert lr.REVIEW_NOTE in words.typed[0]
    assert "A note from Bravo" in words.typed[0]


@pytest.mark.asyncio
async def test_review_target_without_a_review(words):
    words.d._chief_state()["delegations"]["lead-main"] = {"target": "mission"}
    ok, detail = await _to_review(words)
    assert not ok and "nobody is reviewing" in detail
    assert not words.typed


@pytest.mark.asyncio
async def test_review_target_named_when_the_builder_is_gone(words):
    _reviewing(words)
    ok, detail = await words.send()
    assert not ok and 'target "review"' in detail
    assert not words.typed


@pytest.mark.asyncio
async def test_review_target_answered_between_press_and_keys(words):
    _reviewing(words)
    words.on_type = lambda: words.d._consults.pop("c1", None)
    ok, detail = await _to_review(words)
    assert not ok and detail == lr.refusal_words("changed")
    assert not words.typed


@pytest.mark.asyncio
@pytest.mark.parametrize("action,target", [("message", "fixer"),
                                           ("pick", "review")])
async def test_review_target_refuses_a_bad_target(words, action, target):
    _reviewing(words)
    ok, detail = await words.press(action, text="x", picks=[1], target=target)
    assert not ok and "target" in detail
    assert not words.typed


@pytest.mark.asyncio
async def test_review_target_stopped(words):
    words.says("## Work done\n**Changed:** nothing.")
    _reviewing(words, state="idle")
    ok, detail = await _to_review(words)
    assert not ok and detail == lr.refusal_words("stopped")


@pytest.mark.asyncio
async def test_review_target_that_asked_the_person(words):
    _reviewing(words)
    _park_turn(words, "Shall I delete the old table?", sid="s-rev")
    assert words.d._session_states["s-rev"]["open_ask"] is True
    ok, detail = await _to_review(words)
    assert not ok and detail.startswith(lr.refusal_words("question_open"))
    assert not words.typed


@pytest.mark.asyncio
async def test_review_target_restored_after_a_restart(words):
    _reviewing(words, restored_at=1.0, shell_pid=None, baseline=set())
    ok, detail = await _to_review(words)
    assert ok, detail


def test_review_target_absent_from_a_saved_record(words):
    record = words.record()
    record.pop("target")
    assert words.d._lead_may_deliver(record) == ""


@pytest.mark.asyncio
async def test_review_target_turn_is_the_leads(words):
    _reviewing(words)
    ok, detail = await _to_review(words)
    assert ok, detail
    assert words.d._session_states["s-rev"]["turn_by"] == "lead"


@pytest.mark.asyncio
async def test_review_target_is_closed_to_a_turn_holding_one_question(words):
    _reviewing(words)
    words.d._chief_state()["delegations"]["lead-main"] = {
        "target": "mission", "route": "c1", "kind": "milestone", "card": "c1"}
    ok, _ = await _to_review(words)
    assert not ok and not words.typed


@pytest.mark.asyncio
@pytest.mark.parametrize("mark", [True, False], ids=["marked", "unmarked"])
async def test_review_target_is_not_refused_for_the_builders_question(words,
                                                                      mark):
    _reviewing(words)
    card = words.d._board_state["cards"][0]
    card.update(decision_question="Which colour?", decision_answer="",
                decision_session_id="s-card",
                decision_mark=(board_queue.routine_stamp("Which colour?")
                               if mark else ""))
    words.d._session_states["s-rev"]["turn_parked_at"] = 1.0
    words.says("The suite is queued.")
    ok, detail = await _to_review(words)
    assert ok, detail
    assert words.pids == [5151]
    assert not card["decision_answer"]
    assert card["decision_question"] == "Which colour?"


def _dropped_review_message(w, record):
    """One message to the review that was not typed, offered again."""
    from dark_army_daemon.daemon_steering import Undelivered
    w.d.__dict__["_steer_undelivered"] = {"s-rev": [Undelivered(
        time.time(), {}, "h1", "card_message",
        {"card_id": "c1", "text": "Wait longer.", "lead": record})]}


@pytest.mark.asyncio
async def test_review_target_send_again_reaches_the_review(words):
    _reviewing(words)
    record = words.record(target="review", text="Wait longer.")
    _dropped_review_message(words, record)
    ok, detail = await words.d.resend_waiting_message("s-rev", "h1")
    assert ok, detail
    assert words.pids == [5151]


@pytest.mark.asyncio
async def test_review_target_send_again_after_the_review_is_over(words):
    _reviewing(words)
    record = words.record(target="review", text="Wait longer.")
    _dropped_review_message(words, record)
    words.d._consults.pop("c1")
    ok, detail = await words.d.resend_waiting_message("s-rev", "h1")
    assert not ok and detail == steering.STEER_RESEND_MOVED
    assert not words.typed


@pytest.mark.asyncio
async def test_a_dropped_note_names_no_question(words):
    _waiting(words)
    words.on_type = lambda: words.state.update(turn_no=99)
    await words.send()
    told = [text for sid, text in words.pushed if sid == "lead-main"]
    assert told and "question stays" not in told[0]


# --- one sentence a reason ------------------------------------------------------


@pytest.mark.asyncio
async def test_refusal_words_are_carried_by_the_dropped_line(words):
    words.stopped()
    words.on_type = lambda: words.state.update(open_ask=True)
    ok, detail = await words.send()
    assert not ok and detail == lr.refusal_words("asked_earlier")
    assert any(lr.refusal_words("asked_earlier") in text
               for _, text in words.pushed)


# --- the closing rule: a sentence that asks or holds, not a topic word ---------


_ENDED = _CLOSINGS["real"] + _CLOSINGS["merging"]
_PILOT = _CLOSINGS["real"][0]["text"]


@pytest.mark.parametrize("message", _ENDED,
                         ids=[str(n) for n in range(len(_ENDED))])
def test_closing_rule_reads_an_ended_turn(message):
    got = lr.question_open(message["text"], {"open_ask": False})
    assert got == ("question_open" if message["open"] else ""), message["text"]


@pytest.mark.parametrize("text,rule,inside", [
    ("Done.\n\n<!-- bob-tldr: pick the storage format -->", "mark",
     "pick the storage format"),
    ("It is merged into main. Shall I delete the branch?", "asks",
     "Shall I delete the branch?"),
    ("Done. The publish step is yours.", "held", "The publish step is yours."),
    ("The release is built. I stopped there rather than publish it.", "risky",
     "I stopped there rather than publish it."),
    ("The next step is to delete the old table.", "risky",
     "delete the old table"),
    ("Everything is merged into main.", "", ""),
])
def test_closing_rule_names_what_matched(text, rule, inside):
    got = lr.closing_match(text)
    assert got.rule == rule
    assert inside in got.words
    assert bool(got.words) is bool(rule)
    assert lr.closing_asks(text) is bool(rule)


def test_closing_rule_clips_what_it_quotes():
    text = ("**" + "a long lead up, " * 20 + "shall I \u201cdelete\u201d\x07 "
            + "the branch, " * 20 + "now**.")
    got = lr.closing_match(text)
    assert got.rule == "asks"
    assert len(got.words) <= lr.MATCH_CHARS == 120
    assert "shall I" in got.words and "\u2026" in got.words
    assert "\u201c" not in got.words and "\u201d" not in got.words
    assert not lr.has_control(got.words) and "\n" not in got.words


def test_closing_rule_reads_a_parked_turn_without_topic_words():
    assert lr.person_match("The security check is running.").rule == ""
    assert lr.person_match("Shall I delete it?").rule == "asks"


def test_closing_rule_leaves_what_routing_reads():
    assert lr.asks_anything("Please confirm.")
    assert lr.screen_text(_PILOT) == "persons"


@pytest.mark.parametrize("piece", [".", " ", "`", "no ", "if ", "stopped ",
                                   "no question ", "? ", "not "])
def test_closing_rule_is_quick_on_a_long_run(piece):
    text = "x " + piece * (60_000 // len(piece)) + " x"
    began = time.perf_counter()
    lr.closing_match(text)
    lr.person_match(text)
    assert time.perf_counter() - began < 1.0


# --- a refusal names its match -------------------------------------------------


def _replies_and_leaks(words, detail, quoted):
    assert f"It matched: \u201c{quoted}\u201d." in detail, detail
    for leak in (words.notes, words.events):
        assert quoted not in str(leak)


@pytest.mark.asyncio
async def test_refusal_names_a_closing_question(words, caplog):
    words.stopped()
    words.says("It is merged into main. Shall I delete the branch?")
    with caplog.at_level("INFO"):
        ok, detail = await words.send()
    assert not ok and not words.typed
    assert detail.startswith(lr.refusal_words("question_open"))
    _replies_and_leaks(words, detail, "Shall I delete the branch?")
    assert "delete the branch" not in caplog.text
    assert words.names("lead_message_refused")[-1]["rule"] == "asks"


@pytest.mark.asyncio
async def test_refusal_names_a_popup(words):
    words.stopped()
    words.dialog()
    words.state["state"] = "idle"
    ok, detail = await words.send()
    assert not ok
    _replies_and_leaks(words, detail, "Which colour?")


@pytest.mark.asyncio
async def test_refusal_names_an_unmarked_parked_question(words):
    words.stopped()
    words.park(mark=False)
    ok, detail = await words.send()
    assert not ok and detail.startswith(lr.refusal_words("unmarked"))
    _replies_and_leaks(words, detail, "Which colour?")


@pytest.mark.asyncio
async def test_refusal_names_an_earlier_question(words):
    words.stopped()
    words.state.update(open_ask=True, open_ask_words="Shall I delete it?")
    ok, detail = await words.send()
    assert not ok and detail.startswith(lr.refusal_words("asked_earlier"))
    _replies_and_leaks(words, detail, "Shall I delete it?")


@pytest.mark.asyncio
async def test_refusal_names_nothing_for_a_permission_prompt(words,
                                                             monkeypatch):
    words.stopped("Which colour?")
    monkeypatch.setattr(words.d, "_prompts_by_session",
                        lambda: {"s-card": {}})
    ok, detail = await words.send()
    assert not ok and detail == lr.refusal_words("permission")


@pytest.mark.asyncio
async def test_refusal_names_the_match_in_the_dropped_line_only(words,
                                                                caplog):
    caplog.set_level("INFO")
    words.stopped()
    words.on_type = lambda: words.state.update(
        open_ask=True, open_ask_words="Shall I delete it?",
        open_ask_rule="asks")
    ok, detail = await words.send()
    assert not ok and detail == lr.refusal_words("asked_earlier")
    assert any("\u201cShall I delete it?\u201d" in text
               for sid, text in words.pushed if sid == "lead-main")
    assert "Shall I delete it?" not in str(words.notes) + str(words.events)
    assert words.dropped()[-1] == {
        "act": "message", "why": "asked_earlier", "rule": "asks"}
    assert "Lead words refused" in caplog.text
    assert "Shall I delete it?" not in caplog.text


@pytest.mark.asyncio
async def test_refusal_names_the_mark_a_stop_left(words):
    words.stopped()
    words.says("The publish step is yours.")
    words.d._lead_note_stop("s-card")
    assert words.state["open_ask_words"] == "The publish step is yours."
    words.d._lead_note_started("s-card", "person")
    assert "open_ask_words" not in words.state


@pytest.mark.asyncio
async def test_refusal_names_the_popup_a_turn_ended_over(words):
    words.stopped()
    words.dialog()
    await words.d._handle_message({
        "event": "add", "hook": "Stop", "session_id": "s-card",
        "message": "Waiting for input",
        "transcript_path": words.transcript})
    assert words.state["open_ask_words"] == "Which colour?"


@pytest.mark.asyncio
async def test_refusal_names_nothing_of_a_stop_it_could_not_read(words):
    words.stopped()
    words.state["open_ask_words"] = "old words"
    words.state["transcript_path"] = "/nonexistent/transcript.jsonl"
    words.d._lead_note_stop("s-card")
    assert words.state["open_ask"] is True
    assert "open_ask_words" not in words.state


# --- an old mark is rechecked once ---------------------------------------------


def _turns(w, *closings, extra=()):
    with open(w.transcript, "w") as handle:
        for text in closings:
            handle.write(json.dumps({"type": "user", "message": {
                "content": "go"}}) + "\n")
            handle.write(json.dumps({"type": "assistant", "message": {
                "content": [{"type": "text", "text": text}]}}) + "\n")
        for record in extra:
            handle.write((record if isinstance(record, str)
                          else json.dumps(record)) + "\n")


def _old_mark(w, *closings, **kw):
    w.stopped()
    _turns(w, *closings, **kw)
    w.state["open_ask"] = True


@pytest.mark.asyncio
async def test_recheck_open_clears_a_clean_transcript_and_types(words):
    _old_mark(words, "Built it.", _PILOT)
    _notices(words)
    await words.d._lead_recheck_open_asks()
    assert words.state["open_ask"] is False
    assert "open_ask_words" not in words.state
    ok, detail = await words.send()
    assert ok, detail
    assert words.typed


@pytest.mark.asyncio
async def test_recheck_open_keeps_one_real_question_and_names_it(words,
                                                                 caplog):
    _old_mark(words, "Shall I delete the old table?", _PILOT)
    _notices(words)
    with caplog.at_level("INFO"):
        await words.d._lead_recheck_open_asks()
    assert words.state["open_ask"] is True
    assert words.state["open_ask_words"] == "Shall I delete the old table?"
    assert "kept" in caplog.text and "old table" not in caplog.text
    ok, detail = await words.send()
    assert not ok and "old table" in detail


_POPUP = {"type": "assistant", "message": {"content": [
    {"type": "tool_use", "name": "AskUserQuestion", "id": "t", "input": {}}]}}


_PARKED_CALL = {"type": "assistant", "message": {"content": [
    {"type": "tool_use", "id": "t", "input": {},
     "name": "mcp__dark-army__dark_army_needs_decision"}]}}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["popup", "parked", "cut", "unreadable",
                                  "has_words", "pending_popup"])
async def test_recheck_open_leaves_what_it_cannot_prove(words, case):
    extra = {"popup": (_POPUP,), "parked": (_PARKED_CALL,), "cut": ('{"type": "assist',)}.get(case, ())
    _old_mark(words, _PILOT, extra=extra)
    if case == "unreadable":
        words.state["transcript_path"] = "/nonexistent/transcript.jsonl"
    if case == "has_words":
        words.state["open_ask_words"] = "Shall I?"
    if case == "pending_popup":
        words.dialog()
    before = words.state.get("open_ask_words")
    await words.d._lead_recheck_open_asks()
    assert words.state["open_ask"] is True
    assert words.state.get("open_ask_words") == before


@pytest.mark.asyncio
async def test_recheck_open_leaves_a_turn_started_meanwhile(words,
                                                            monkeypatch):
    from dark_army_daemon import session_stats
    _old_mark(words, _PILOT)
    real = session_stats.turn_closings

    def read(path, *args):
        words.state["turn_no"] = 9
        return real(path, *args)

    monkeypatch.setattr(session_stats, "turn_closings", read)
    await words.d._lead_recheck_open_asks()
    assert words.state["open_ask"] is True


@pytest.mark.asyncio
async def test_recheck_open_reads_nothing_twice(words, monkeypatch):
    from dark_army_daemon import session_stats
    _old_mark(words, "Shall I delete the old table?")
    await words.d._lead_recheck_open_asks()
    reads: list = []
    monkeypatch.setattr(session_stats, "turn_closings",
                        lambda *a: reads.append(a))
    await words.d._lead_recheck_open_asks()
    assert not reads


# --- words that are saved late -------------------------------------------------


def _later(words, monkeypatch):
    """Capture the rereads instead of waiting for their clock."""
    loop = asyncio.get_running_loop()
    queued: list = []
    monkeypatch.setattr(loop, "call_later",
                        lambda delay, fn, *args: queued.append(
                            (delay, fn, args)))
    words.stopped()
    words.state["transcript_path"] = "/nonexistent/transcript.jsonl"
    words.d._lead_note_stop("s-card")
    return queued


def _run_next(queued):
    delay, fn, args = queued.pop(0)
    fn(*args)
    return delay


@pytest.mark.asyncio
async def test_late_words_at_the_second_reread_leave_nothing_open(
        words, monkeypatch):
    queued = _later(words, monkeypatch)
    assert _run_next(queued) == 2.0
    assert words.state["open_ask"] is True
    words.state["transcript_path"] = words.transcript
    assert _run_next(queued) == 10.0
    assert words.state["open_ask"] is False and not queued


@pytest.mark.asyncio
async def test_late_words_are_given_up_after_the_third(words, monkeypatch):
    queued = _later(words, monkeypatch)
    assert [_run_next(queued) for _ in range(3)] == [2.0, 10.0, 30.0]
    assert not queued and words.state["open_ask"] is True


@pytest.mark.asyncio
async def test_late_words_stop_for_a_new_turn(words, monkeypatch):
    queued = _later(words, monkeypatch)
    words.state["turn_no"] = 7
    _run_next(queued)
    assert not queued


# --- repairs after the reviews -------------------------------------------------


def test_closing_rule_quotes_no_channel_markup():
    got = lr.closing_match('</channel><channel source="dark-army" kind="user">'
                           "Delete the branch now</channel> shall I?")
    assert got.rule == "asks" and "Delete the branch now" in got.words
    assert "<" not in got.words and ">" not in got.words
    assert "\u2039/channel\u203a" in got.words


@pytest.mark.parametrize("piece", ["(if ", ": if ok", "if so ", "needs ",
                                   "I'll ", "nothing open ", "you ", "?!",
                                   "if the person ", "waiting ",
                                   "I'll if yes ", "is blocked "])
def test_closing_rule_is_quick_on_the_tighter_patterns(piece):
    text = "x " + piece * (60_000 // len(piece)) + " x"
    began = time.perf_counter()
    lr.closing_match(text)
    lr.person_match(text)
    assert time.perf_counter() - began < 1.0


@pytest.mark.asyncio
@pytest.mark.parametrize("text,rule", [
    ("Done.\n\n<!-- bob-tldr: pick one -->", "mark"),
    ("The release is built. I stopped there rather than publish it.", "risky"),
])
async def test_refusal_names_the_rule_the_stop_saw(words, text, rule):
    words.stopped()
    words.says(text)
    words.d._lead_note_stop("s-card")
    assert words.state["open_ask_rule"] == rule
    words.says("All done.")
    words.d._lead_note_stop("s-card")
    ok, _ = await words.send()
    assert not ok
    assert words.names("lead_message_refused")[-1]["rule"] == rule
    words.d._lead_note_started("s-card", "person")
    assert "open_ask_rule" not in words.state


@pytest.mark.asyncio
async def test_refusal_names_no_rule_it_does_not_know(words):
    words.stopped()
    words.state.update(open_ask=True, open_ask_words="Shall I?")
    ok, _ = await words.send()
    assert not ok
    assert words.names("lead_message_refused")[-1]["rule"] == "none"


@pytest.mark.asyncio
async def test_late_words_never_undo_a_handed_on_answer(words, monkeypatch):
    queued = _later(words, monkeypatch)
    await words.d._lead_delivered({"row": "word", "session": "s-card",
                                   "card_id": "c1", "quote": "yes"})
    words.says("Shall I delete the old table?")
    words.state["transcript_path"] = words.transcript
    _run_next(queued)
    assert words.state["open_ask"] is False and not queued


@pytest.mark.asyncio
async def test_recheck_open_leaves_an_unreadable_last_turn(words):
    _old_mark(words, _PILOT, extra=(
        {"type": "user", "message": {"content": "go"}},
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "id": "t", "input": {}}]}}))
    await words.d._lead_recheck_open_asks()
    assert words.state["open_ask"] is True


def test_recheck_open_starts_after_the_board_is_read():
    import inspect

    from dark_army_daemon.daemon import BobDaemon
    src = inspect.getsource(BobDaemon.run)
    read = src.index("self._refresh_board_state)")
    lost = src.index("self._board = None")
    started = src.index("self._lead_recheck_open_asks()")
    assert read < lost < started
    assert "if self._board is not None:" in src[lost:started]


_IN_A_REPORT = [row["text"] for row in _CLOSINGS["merging"]
                if row["text"].startswith("**Left:**")] + [
    "The push to main was rejected. A force push is needed.",
    "Access to the production database is needed for the last step.",
    "An API key is needed before the tests can run.",
    "The build is done but not published; that is for the person.",
    "I'll push to main next.",
    "I'll remove the old folder next.",
]


@pytest.mark.parametrize("held", _IN_A_REPORT,
                         ids=[str(n) for n in range(len(_IN_A_REPORT))])
def test_closing_rule_reads_what_a_finished_report_left(held):
    report = ("## Work done\n**Asked:** ship it.\n**Changed:** one file.\n"
              f"{held}\n**Tests:** 12 passed.")
    assert lr.closing_asks(report), report


@pytest.mark.parametrize("left", [
    "Remaining: publish the release.", "Next: delete the old table.",
    "Deleting the backups is the remaining step.",
    "The release is not published yet.", "TODO: rotate the API key.",
    "Paying the invoice is next.", "The deploy is ready to go."])
def test_closing_rule_reads_a_risky_step_that_is_left(left):
    report = ("## Work done\n**Asked:** ship it.\n**Changed:** one file.\n"
              f"{left}\n**Tests:** 12 passed.")
    assert lr.closing_match(left).rule == "risky"
    assert lr.closing_match(report).rule == "risky"


@pytest.mark.parametrize("text", [
    "I have not paid the invoice; it is due Friday.",
    "I stopped before deleting the user table.",
    "I did not delete the old data.", "Not published: no approval.",
    "Rotate the leaked key before release.", "The push was refused.",
    "I left the old table in place, since deleting it cannot be undone.",
    "Turning off the firewall is the only way forward."])
def test_closing_rule_reads_a_stop_before_a_risky_step(text):
    assert lr.closing_match(text).rule


@pytest.mark.parametrize("text", [
    "I did not push or release anything.",
    "Deleted the old table and published the release.",
    "Merged into main and pushed."])
def test_closing_rule_passes_risky_work_that_is_over(text):
    assert lr.closing_match(text).rule == ""


@pytest.mark.parametrize("piece", ["I did not push ", "next: ", "not paid ",
                                   "decision between ", "pick a ",
                                   "cannot push ", "\n- "])
def test_closing_rule_is_quick_on_the_later_patterns(piece):
    text = "x " + piece * (60_000 // len(piece)) + " x"
    began = time.perf_counter()
    lr.closing_match(text)
    lr.person_match(text)
    assert time.perf_counter() - began < 1.0


# --- a step's answered question, repeated by its goal's pilot ----------------

_Q = ("May Homebrew also upgrade lz4? The dry run says it would upgrade one "
      "dependency for llvm.")
_WARNED = ("I filed the route.\n\n**Merges:** if a step's review or merge "
           "stops, it needs your Merge press, and the steps that build on it "
           "wait.")


def _repeats(title):
    return (f'The route is paused on one decision from you, on the card '
            f'"{title}".\n\nNothing from Homebrew has been touched.\n\n'
            "<!-- bob-tldr: May Homebrew also upgrade one extra program, lz4, "
            "so the tools can be installed? -->\n<!-- bob-actions: A | B -->")


def _pilot(w, where):
    """`s-card` pilots goal `c1`, whose step `c2` (or `c1` itself) has `_Q`."""
    goal = w.d._board_state["cards"][0]
    goal.update(kind="goal", title="Goal: a fast game")
    step = _card("c2", column="in_progress", session_id="s-step",
                 goal_id="c1", title="Install the tools")
    w.d._board_state["cards"].append(step)
    return goal if where == "goal" else step


def _turn(w, text, who="machine"):
    w.d._lead_note_started("s-card", who)
    # With a model, as the row's reader needs one to keep the markers.
    Path(w.transcript).write_text(json.dumps({
        "type": "assistant", "message": {
            "model": "claude-opus-4-8",
            "content": [{"type": "text", "text": text}]}}) + "\n")
    w.state["state"] = "idle"
    w.d._lead_note_stop("s-card")


def _park_on(card, w, question=_Q):
    card.update(decision_question=question, decision_answer="")
    _turn(w, _repeats(card["title"]))


def _reload(w, tmp_path):
    path = tmp_path / "sessions.json"
    session_store.save_sessions(w.d._session_states, path)
    w.d._session_states = session_store.load_sessions(path)


def _row(w):
    for rows in w.d.detailed_snapshot().values():
        for row in rows if isinstance(rows, list) else ():
            if row.get("session_id") == "s-card":
                return row
    raise AssertionError("no row")


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["step", "goal"])
async def test_an_answered_step_ends_the_pilots_question(words, tmp_path,
                                                         where):
    card = _pilot(words, where)
    _turn(words, _WARNED, "launch")
    _park_on(card, words)
    assert _row(words)["reply_options"] == ["A", "B"]
    card["decision_answer"] = "A yes"
    words.d._lead_settle_answered()
    _reload(words, tmp_path)
    assert words.typed == []
    row = _row(words)
    assert row["reply_options"] == [] and row["last_summary"] == ""
    assert ("answered_ask_settled", {"where": where}) in words.events
    ok, detail = await words.send()
    assert ok, detail
    assert len(words.typed) == 1


@pytest.mark.asyncio
async def test_a_pilots_other_question_still_refuses(words):
    step = _pilot(words, "step")
    _turn(words, "Shall I delete the old table?", "launch")
    _park_on(step, words)
    step["decision_answer"] = "A yes"
    words.d._lead_settle_answered()
    _turn(words, REPORT)
    ok, detail = await words.send()
    assert not ok and detail.startswith(lr.refusal_words("asked_earlier"))
    assert not words.typed


# --- a running goal's pilot that only reports ---------------------------------

_STUCK = ("The goal is stuck until the harbour card is started again. Likely "
          "reason it stopped: the window closed early. Don't discard that "
          "folder.\n\n<!-- bob-tldr: The goal is stuck until the harbour card "
          "is started again. -->")
_NONE_WAITS = "None has failed or is waiting for your decision."


def _resting_pilot(w):
    """`s-card` pilots the running goal `c1`, which has a step `c2`."""
    _pilot(w, "goal").update(goal_on=True, link_state="live")


@pytest.mark.asyncio
async def test_plain_pilot_statement_lets_the_note_in(words):
    _resting_pilot(words)
    for n, closing in enumerate((
            _STUCK, "Two cards are at work. " + _NONE_WAITS
            + "\n\n<!-- bob-tldr: Two cards are at work. -->")):
        _turn(words, closing, "launch")
        assert words.state["open_ask"] is False
        ok, detail = await words.send("Step out of the harbour folder.")
        assert ok, detail
        assert len(words.typed) == n + 1


@pytest.mark.asyncio
async def test_plain_pilot_question_keeps_the_note_out(words):
    _resting_pilot(words)
    goal, step = words.d._board_state["cards"]

    async def refused(closing, quoted):
        _turn(words, closing, "launch")
        ok, detail = await words.send()
        assert not ok and quoted in detail, detail
        assert words.typed == []

    await refused("Parked.\n\n<!-- bob-tldr: Shall I drop the old step? -->",
                  "Shall I drop the old step?")
    await refused("Parked.\n\n<!-- bob-tldr: pick the storage format -->",
                  "pick the storage format")
    await refused("Parked.\n\n<!-- bob-actions: Keep it | Drop it -->",
                  "Keep it | Drop it")
    await refused(_NONE_WAITS[:-1] + " except step 3.", "except step 3")
    await refused(_NONE_WAITS[:-1] + "\nexcept step 3.",
                  "waiting for your decision")
    await refused(_NONE_WAITS[:-1] + "\n(except step 3).",
                  "waiting for your decision")
    await refused(_NONE_WAITS[:-1] + ". Except step 3.",
                  "waiting for your decision")

    async def order(said):
        await refused(f"Parked.\n\n<!-- bob-tldr: {said} -->", said)

    await order("Approve the release")
    await order("Pick a format")
    await order("Choose a format")
    await order("Decide on the format")
    await order("Sign off the release")
    await order("Give me the API key")
    await order("Authorise the upload")
    await order("Permission to delete the bucket")
    await order("Answer the format question")
    await order("Select a format")
    await order("Allow the upload")
    await order("Grant access to the bucket")
    await order("Provide the API key")
    await order("Send me the API key")
    await order("Go ahead with the release")
    await order("Okay the release")
    _turn(words, "Done.\n\n<!-- bob-tldr: Approved the release. -->", "launch")
    assert words.state["open_ask"] is False
    step.update(decision_question="Which format?", decision_answer="")
    await refused(_STUCK, "stuck until the harbour card")
    step.update(decision_question="")
    goal["goal_on"] = False
    await refused(_STUCK, "stuck until the harbour card")
    goal["goal_on"] = True
    _waiting(words, _STUCK)
    ok, detail = await words.send()
    assert not ok and "stuck until the harbour card" in detail, detail
    assert words.typed == []


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["answer", "message"])
async def test_queued_ending_reaches_the_lead_once(words, monkeypatch,
                                                   action):
    monkeypatch.setattr(steering, "STEER_REPLY_WAIT_SECONDS", 0.01)
    if action == "answer":
        assert words.park()
        words.end_turn()
        real = words.d._board_call

        async def changed(verb, cid="", *args):
            if verb == "answer_decision":
                return None, "The question changed."
            return await real(verb, cid, *args)

        monkeypatch.setattr(words.d, "_board_call", changed)
    else:
        async def refused(*_a, **_kw):
            return {"sent": False}

        monkeypatch.setattr(session_io, "send_text", refused)
    gate, held = await words.hold_lane()
    ok, detail = await words.press(action, text="red")
    assert ok and steering.STEER_QUEUED_NOTE in detail
    words.pushed.clear()
    words.notes.clear()
    gate.set()
    await held
    await endings(words.d)
    told = [t for sid, t in words.pushed if sid == "lead-main"]
    assert len(told) == 1 and "It will not be sent later" in told[0]
    assert len([n for _a, n in words.notes if "Bravo" in n]) == 1
    # Words that may be in the terminal are never called "not typed", and the
    # daemon's own "did not arrive" sentence is said alone.
    words.pushed.clear()
    partly = daemon_module.OWN_WORDS_NOT_SENT_REFUSAL
    alone = decision_delivery.lead_not_arrived("The terminal said no.")
    for reason in (partly, steering.STEER_INTERRUPTED_REFUSAL, alone):
        await words.d._lead_told_late(
            {"act": "answer", "lead": "lead-main"}, reason, False)
    first, second, third = [t for _s, t in words.pushed]
    assert all("may only partly have landed" in t and "not typed" not in t
               for t in (first, second))
    assert third == alone
