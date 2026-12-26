"""What a Lead's words may do to a card agent (`docs/chief-agent.md`, *A card's
question goes to its Lead first*): one rule, judged at the press and again where
the words are typed. A routine question, the person's own quoted answer, a fact
to a working agent, and work for one that stopped with nothing open."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from dark_army_daemon import lead_route as lr, session_io
from dark_army_daemon.daemon_lead_route import PERSONS_ONLY_REFUSAL
from tests.test_lead_coordinates_cards import _card
from tests.test_lead_route_daemon import World
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

FIXTURE = json.loads((Path(__file__).parent / "fixtures"
                      / "closing_messages.json").read_text())["messages"]
REPORT = FIXTURE[0]["text"]


class Words(World):
    """`World`, with a terminal that records what is typed into it."""

    def __init__(self, d, monkeypatch, **kw):
        super().__init__(d, monkeypatch, **kw)
        self.typed: list = []
        self.notes: list = []
        self.on_type = None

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
            return {"sent": True, "terminalName": "t"}

        monkeypatch.setattr(d, "_board_call", board_call)
        monkeypatch.setattr(session_io, "send_text", send_text)
        monkeypatch.setattr(d, "_ensure_session_pid", lambda sid, st: 4242)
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


REFUSED = {
    "unmarked_popup": _unmarked_popup,
    "unmarked_parked": _unmarked_parked,
    "closing_question": _closing("Shall I delete the old table?"),
    "marker_no_question_mark": _closing(
        "Parked for now.\n\n<!-- bob-tldr: pick a format -->"),
    "risky_statement": _closing(
        "The next step would publish the release, so I stopped."),
    "unreadable": _unreadable,
    "stale_closing": _stale,
    "one_stop_earlier": _earlier,
    "unknown_after_a_restart": _unknown_after_restart,
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(REFUSED))
@pytest.mark.parametrize("text", ["Repair the failing check.", "carry on"])
async def test_repair_refused(words, case, text):
    REFUSED[case](words)
    ok, detail = await words.send(text)
    assert not ok and detail == PERSONS_ONLY_REFUSAL, case
    assert not words.typed


@pytest.mark.asyncio
async def test_repair_refused_when_a_question_appears_before_the_keys(words):
    words.stopped()
    words.on_type = lambda: words.state.update(open_ask=True)
    ok, detail = await words.send()
    assert not ok and detail == PERSONS_ONLY_REFUSAL
    assert not words.typed
    assert words.dropped() == [{"act": "message", "why": "question_open"}]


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
    assert not ok and detail == PERSONS_ONLY_REFUSAL
    assert not words.typed


@pytest.mark.asyncio
async def test_gap_1_a_fact_is_dropped_when_the_turn_parks(words):
    record = words.record()
    assert record["row"] == "fact"
    words.state["turn_parked_at"] = 1.0
    assert words.d._lead_may_deliver(record) == "stopped"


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
    assert not ok and detail == PERSONS_ONLY_REFUSAL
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
    assert not ok and detail == PERSONS_ONLY_REFUSAL
    assert words.card() is not None
    assert not words.d._board_state["cards"][0]["decision_answer"]


@pytest.mark.asyncio
async def test_gap_4_an_unmarked_question_on_another_card(words):
    words.d._board_state["cards"].append(_card(
        "c2", column="in_progress", session_id="s-card", link_state="live",
        decision_question="Which plan do we pay for?",
        decision_session_id="s-card", decision_mark=""))
    ok, detail = await words.send()
    assert not ok and detail == PERSONS_ONLY_REFUSAL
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
    assert not ok and detail == PERSONS_ONLY_REFUSAL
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
    assert not ok and detail == PERSONS_ONLY_REFUSAL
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
    assert not ok and detail == PERSONS_ONLY_REFUSAL
    assert not words.typed


@pytest.mark.asyncio
async def test_a_quote_never_answers_a_permission_prompt(words, monkeypatch):
    words.stopped("Which colour?")
    monkeypatch.setattr(words.d, "_prompts_by_session", lambda: {"s-card": {}})
    ok, detail = await words.press("message", **QUOTE)
    assert not ok and detail == PERSONS_ONLY_REFUSAL
    assert not words.typed


@pytest.mark.asyncio
async def test_a_short_quote_of_the_question_is_refused(words):
    words.stopped("Which colour?")
    ok, _ = await words.press("message", persons_word="blue",
                              question="colour?")
    assert not ok and not words.typed
