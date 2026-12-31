"""What keeps a finished step's terminal open — the pure rule
(`docs/card-worktrees.md`, *A finished assistant still open*).

A Done card's own session is normally `sleeping` or `finished` and is closed
before its merge. One flagged as waiting, or whose last Stop was lost while
Dark Army was down, is closed only when nothing at all is open on it: closing
somebody's conversation is the worst outcome, so every doubt keeps it.
`daemon_finished_hold.py` gathers the facts and closes.
"""

from __future__ import annotations

from . import merge_trip

#: How long a flagged agent must have been quiet: its own close-out and a
#: corrected flag come first.
QUIET_SECONDS = 30
#: How long after a start, with nothing heard and the roster idle, a session
#: still drawn as working is taken to have lost its Stop.
LOST_STOP_SECONDS = 60
#: How long a finished step waits before its reason is told.
HELD_SECONDS = 300

#: Every reason a finished step is held, in plain words.
WORDS = {
    "prompt": "its agent is asking for a permission",
    "question": "its agent has a question or permission request open",
    "decision": "a decision on it waits for your answer",
    "helper": "its agent is still waiting on a helper or a question it sent",
    "unknown": "Dark Army cannot tell what its agent is doing",
    "failed": "its agent's last turn failed",
    "asked": "its agent's last message asks for an answer",
    "settling": "its agent has only just stopped",
    "working": "its agent is still working",
    "typing": "there are words typed in its terminal",
    "other_agent": "another agent is working in its folder",
    "starting": "something is still starting in its folder",
    "project_held": "automatic starts are paused for its project",
    "other": "its terminal or folder could not be freed",
}

#: `merge_trip`'s reasons as they are said of a goal's merge or next step:
#: theirs are the queued cards' words ("Queued ... press Start yourself").
#: Each is found by its fixed opening.
_HOLDS = (
    ("Quiet ",
     "quiet time is on, so its automatic merges and starts wait"),
    (merge_trip.LANDING_OPENING,
     "Dark Army is testing one of its own merges, and other merges and "
     "starts wait until those tests end"),
    (merge_trip.WAITING_REASON.partition("{")[0],
     "too many finished cards of its project wait to merge, so its "
     "automatic merges and starts wait"),
    (merge_trip.QUEUE_REASON.partition("{")[0],
     "its project's merges keep stopping, so its automatic merges and "
     "starts are paused"),
)


def hold_words(hold: str) -> str:
    """The plain clause for what `_auto_start_hold` answered."""
    for opening, words in _HOLDS:
        if str(hold or "").startswith(opening):
            return words
    return WORDS["project_held"]


#: The buckets of a finished turn: closed as they always were.
QUIET_BUCKETS = ("sleeping", "finished")


def why_open(*, bucket: str, prompt: bool, question: bool, decision: bool,
             helper: bool, lost_stop: bool, hook_state: bool, failed: bool,
             asked: bool, quiet_seconds: float) -> str:
    """Why this finished card's own session may not be closed, `""` when it
    may. `failed` and `asked` are not applied to a `sleeping` or `finished`
    row: a report often carries an asking phrase, and the close after a normal
    finish stays as it is."""
    if prompt:
        return "prompt"
    if question:
        return "question"
    if decision:
        return "decision"
    if helper:
        return "helper"
    if bucket in QUIET_BUCKETS:
        return ""
    if bucket != "waiting" and not lost_stop:
        return "working"
    if not hook_state:
        return "unknown"
    if failed:
        return "failed"
    if asked:
        return "asked"
    if quiet_seconds < QUIET_SECONDS:
        return "settling"
    return ""
