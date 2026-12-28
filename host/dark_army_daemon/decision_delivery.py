"""Whether the answer a person gave on a card reached the agent waiting for it.

The states, the one predicate, the sentences both screens draw, the two lines
typed at the agent and the bounds. Pure: no I/O, no clock. The daemon half is
`daemon_board.BoardVerbsMixin` (`_decision_deliver_now`, `_decision_watch`);
the contract is `docs/steering-queue.md`, *An answer on a card*.
"""
from __future__ import annotations

import unicodedata

#: `cards.decision_delivery`. `''` is nothing to say: delivered, or never
#: sent because nobody was there to receive it.
SENDING = "sending"
NOT_SENT = "not_sent"
UNCONFIRMED = "unconfirmed"
FAILED = (NOT_SENT, UNCONFIRMED)
#: Kept on the card while every run place of the project is taken; sent when
#: one is free. Not a failure.
HELD = "held"
#: The states both screens draw a sentence for.
DRAWN = FAILED + (HELD,)

#: The longest typed line, unless the answer alone is longer: under the
#: length Claude Code wraps as pasted material.
LINE_CHARS = 780

#: How long a stopped agent is given to start a turn, and how often it is
#: looked at.
TURN_SECONDS = 30.0
TURN_POLL_SECONDS = 1.0

NOT_SENT_LINE = "This answer did not reach the agent."
UNCONFIRMED_LINE = ("This answer was sent, but the agent has not reacted. "
                    "It may not have arrived.")
#: Why a `not_sent` answer was not typed, where Dark Army knows: a window of
#: Claude Code's covered the agent's input box.
WINDOW = "window"
WINDOW_LINE = ("This answer was not sent: a window is open in the agent's "
               "terminal. Close it there, then press Send again.")
HELD_LINE = ("Your answer is kept. The agent gets it as soon as a run place "
             "is free.")

#: What Send again is told while the answer waits for a place.
STILL_WAITING = ("Every run place in this project is taken. The answer goes to "
                 "the agent as soon as one is free.")

#: What Send again is told where a place is not the reason.
STARTING_WAITING = ("A start is under way. The answer goes after it, once a "
                    "run place is free.")
UNSEEN_WAITING = ("Dark Army cannot see that agent just now. The answer stays "
                  "on the card and goes when the agent is seen again.")
SEND_FAILED_WAITING = ("The answer could not be sent just now. It is still "
                       "kept on the card.")

#: A Lead's own tool reply when its answer waits for a place.
LEAD_HELD_NOTE = ("Answered on the card. The agent gets it as soon as a run "
                  "place is free.")

#: What a resend of an answer to an ended agent is told.
ENDED_REFUSAL = ("That agent has ended. The answer waits on the card for the "
                 "next start.")

#: A Lead's own tool reply when the answer is on the card and nowhere else.
LEAD_ENDED_NOTE = ("Answered on the card. The agent has ended, so the next "
                   "start carries the answer.")


def lead_not_arrived(why: str) -> str:
    """The Lead is told its answer did not arrive, never that all went well."""
    return ("Answered on the card, but it did not reach the agent: "
            f"{why or 'it could not be typed.'} "
            "The person can send it again from the card.")


def _owed(card: dict, states: tuple) -> bool:
    """An answer in one of `states` on a live card, owed to the session which
    asked. An ended run, a new start or a new question owes nothing."""
    session = str(card.get("session_id") or "")
    return (bool(str(card.get("decision_answer") or "").strip())
            and str(card.get("decision_delivery") or "") in states
            and str(card.get("link_state") or "") == "live"
            and bool(session)
            and str(card.get("decision_session_id") or "") == session)


def undelivered(card: dict) -> bool:
    """An answer that was sent, or tried, and the session has not had."""
    return _owed(card, FAILED)


def waiting(card: dict) -> bool:
    """An answer that waits for a free run place. A card in Done runs no
    more: its answer stays on the card and is not sent."""
    return (_owed(card, (HELD,))
            and str(card.get("column_name") or "") != "done")


def line(card: dict, why: str = "") -> str:
    """The sentence for the card's mark, `""` where there is none. `why` is
    read for `not_sent` alone."""
    state = str(card.get("decision_delivery") or "")
    if state == NOT_SENT:
        return WINDOW_LINE if why == WINDOW else NOT_SENT_LINE
    if state == UNCONFIRMED:
        return UNCONFIRMED_LINE
    if state == HELD:
        return HELD_LINE
    return ""


def _one_line(text) -> str:
    kept = "".join(c for c in str(text or "")
                   if c.isspace() or unicodedata.category(c) != "Cc")
    return " ".join(kept.split())


def _with_question(said: str, label: str, question: str) -> str:
    """`said` whole, then the question shortened to what is left of
    `LINE_CHARS`; left out where the answer leaves no room for it."""
    question = _one_line(question)
    room = LINE_CHARS - len(said) - len(f" ({label}: )")
    if not question or room < 2:
        return said
    if len(question) > room:
        question = question[:room - 1].rstrip() + "…"
    return f"{said} ({label}: {question})"


def person_line(question: str, answer: str) -> str:
    said = ("Answer to the question you parked on this card: "
            f"{_one_line(answer)}")
    return _with_question(said, "The question was", question)


def lead_line(question: str, answer: str) -> str:
    """A Lead's answer already opens with whose words it is."""
    return _with_question(_one_line(answer),
                          "The question you parked on this card was", question)
