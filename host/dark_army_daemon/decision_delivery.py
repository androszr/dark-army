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


def undelivered(card: dict) -> bool:
    """An answer on a live card that the session which asked has not had. An
    ended run, a new start or a new question shows nothing."""
    session = str(card.get("session_id") or "")
    return (bool(str(card.get("decision_answer") or "").strip())
            and str(card.get("decision_delivery") or "") in FAILED
            and str(card.get("link_state") or "") == "live"
            and bool(session)
            and str(card.get("decision_session_id") or "") == session)


def line(card: dict) -> str:
    """The sentence for the card's mark, `""` where there is none."""
    state = str(card.get("decision_delivery") or "")
    if state == NOT_SENT:
        return NOT_SENT_LINE
    if state == UNCONFIRMED:
        return UNCONFIRMED_LINE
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
