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
from dark_army_daemon import board_queue
from tests.test_lead_coordinates_cards import _card
from tests.test_lead_route_daemon import World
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

        async def board_call(verb, cid, *args):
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
    assert not ok and detail == lr.refusal_words(why), case
    assert not words.typed


@pytest.mark.asyncio
async def test_repair_refused_when_a_question_appears_before_the_keys(words):
    words.stopped()
    words.on_type = lambda: words.state.update(open_ask=True)
    ok, detail = await words.send()
    assert not ok and detail == lr.refusal_words("asked_earlier")
    assert not words.typed
    assert words.dropped() == [{"act": "message", "why": "asked_earlier"}]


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
    assert not ok and detail == lr.refusal_words("question_open")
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
    assert not ok and detail == lr.refusal_words("question_open")
    assert words.card() is not None
    assert not words.d._board_state["cards"][0]["decision_answer"]


@pytest.mark.asyncio
async def test_gap_4_an_unmarked_question_on_another_card(words):
    words.d._board_state["cards"].append(_card(
        "c2", column="in_progress", session_id="s-card", link_state="live",
        decision_question="Which plan do we pay for?",
        decision_session_id="s-card", decision_mark=""))
    ok, detail = await words.send()
    assert not ok and detail == lr.refusal_words("unmarked")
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
    assert not ok and detail == lr.refusal_words("question_open")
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


@pytest.mark.asyncio
async def test_a_red_row_raised_for_something_else_stays(words):
    assert words.park()
    words.end_turn()
    words.d._raise_card("s-card", {"event": "add", "hook": "Stop",
                                   "session_id": "s-card", "message": "other"})
    ok, detail = await words.press("answer", text="red")
    assert not ok and detail == lr.refusal_words("question_open")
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
    assert not ok and detail == lr.refusal_words("asked_earlier")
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
    assert words.d._lead_may_deliver(words.record()) == why
    ok, detail = await words.send()
    assert not ok and detail == lr.refusal_words(why)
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
        {"target": "building", "by": "lead", "why": "question_open"}]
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
    assert not ok and detail == lr.refusal_words("question_open")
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
