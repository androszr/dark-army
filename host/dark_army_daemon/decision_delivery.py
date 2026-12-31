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
#: Dark Army cannot see the agent just now: kept on the card and sent when
#: it is seen. Not a failure.
HELD = "held"
#: The person wrote to the agent themselves while the answer was kept, so it
#: was not sent after their words. Not a failure; Send now sends it.
OWN = "own_words"
#: The states both screens draw a sentence for (a late `SENDING` besides).
DRAWN = FAILED + (HELD, OWN)

#: How long an answer may stay unsent before it is under Needs you. A pass
#: runs every 10 s, so it is said inside two minutes.
LATE_SECONDS = 100

#: The longest typed line, unless the answer alone is longer: under the
#: length Claude Code wraps as pasted material.
LINE_CHARS = 780

#: How long a stopped agent is given to start a turn, and how often it is
#: looked at.
TURN_SECONDS = 30.0
TURN_POLL_SECONDS = 1.0

#: Why an answer has not arrived, in one place for every sentence.
WINDOW = "window"
WHY_WORDS = {
    WINDOW: "a window is open in its terminal",
    "unseen": "Dark Army cannot see the agent just now",
    "lane": "other messages go first",
    "failed": "it could not be sent",
}
STUCK_LINE = "Your answer has not reached it yet: {}."
NOT_SENT_LINE = STUCK_LINE.format(WHY_WORDS["failed"])
WINDOW_LINE = STUCK_LINE.format(WHY_WORDS[WINDOW])
UNCONFIRMED_LINE = "Your answer was sent, but the agent has not reacted."
#: `why` for an `unconfirmed` mark this process did not see made (a restart cut
#: the send off): it may never have left.
UNOBSERVED = "unobserved"
UNOBSERVED_LINE = ("Your answer may not have arrived, and the agent has not "
                   "reacted.")
OWN_LINE = ("You wrote to the agent yourself, so this answer was not sent.")

#: What a press is told while the answer is kept or in line.
UNSEEN_WAITING = ("Dark Army cannot see that agent just now. The answer stays "
                  "on the card and goes when the agent is seen again.")
LANE_WAITING = ("Other messages go first. Your answer is in line and goes by "
                "itself.")
SEND_FAILED_WAITING = ("The answer could not be sent just now. It is still "
                       "kept on the card.")

#: A Lead's own tool reply when its answer is kept.
LEAD_HELD_NOTE = ("Answered on the card. Dark Army cannot see the agent just "
                  "now, so the answer goes when it is seen again.")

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
    """A kept answer. A card in Done runs no more: its answer stays on the
    card and is not sent."""
    return (_owed(card, (HELD,))
            and str(card.get("column_name") or "") != "done")


def on_its_way(card: dict) -> bool:
    """An answer Dark Army still has to type: kept, or in line."""
    return (_owed(card, (HELD, SENDING))
            and str(card.get("column_name") or "") != "done")


def own_words(card: dict) -> bool:
    """An answer left unsent because the person wrote to the agent."""
    return _owed(card, (OWN,))


def not_arrived(card: dict) -> bool:
    """Any answer of a live card's session that the agent has not had."""
    return _owed(card, (HELD, SENDING, OWN) + FAILED)


def why_kind(card: dict, why: str = "") -> str:
    """The closed word for why an answer is stuck, by its state."""
    state = str(card.get("decision_delivery") or "")
    if state == HELD:
        return "unseen"
    if state == SENDING:
        return "lane"
    if state == UNCONFIRMED:
        return "no_reaction"
    return WINDOW if why == WINDOW else "failed"


def line(card: dict, why: str = "") -> str:
    """The sentence for the card's mark, `""` where there is none. `why` is
    read for `not_sent` and `unconfirmed`. The caller says when a `sending`
    one is late."""
    state = str(card.get("decision_delivery") or "")
    if state == UNCONFIRMED:
        return UNOBSERVED_LINE if why == UNOBSERVED else UNCONFIRMED_LINE
    if state == OWN:
        return OWN_LINE
    if state in (NOT_SENT, HELD, SENDING):
        return STUCK_LINE.format(WHY_WORDS[why_kind(card, why)])
    return ""


def send_word(card: dict) -> str:
    """The card's button: the answer never left, or left and got no answer."""
    return ("Send again"
            if str(card.get("decision_delivery") or "") == UNCONFIRMED
            else "Send now")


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
