"""Which queued card may go next, and what counts as work in flight.

Pure policy. Nothing here opens a socket, spawns a process, reads a file or
writes to the board — it is the decision in front of `dispatch.py`, and a
decision that can be read in one file with no I/O in it is one a later session
can still audit.

The rule is a count. A project may have `limit` assistants working at once
(`board_parallel`, overridden per project by `board_parallel_by_root`), so the
queue's head goes exactly when that project has a free place: `claims` says who
is holding one, `holds` / `run_active` / `needs_you` publish that per card, and
`slot_head` picks the one card to release in `queue_key` order.

The cost is stated rather than mitigated: **at a limit above 1, two agents may
edit one tree, the same file included.** The file-overlap comparison that once
guarded against it was retired from the decision 24 Aug 2026 and removed
5 Sep 2026; nothing here is a tie-break or an extra condition on the count.

**A card waiting on another card is not a barrier.** A queued card whose
dependencies are not all met (`dependency_met`) cannot start, so it must not
hold a place in the line either: `eligible` drops it before `slot_head` picks
and before the "no overtaking" rung counts who is ahead. Otherwise A, waiting
on B and queued first, would hold B for ever — the 23 Aug deadlock argument
one rung on. Among eligible cards the order is `queue_key`, unchanged.
Nor does it use one of the queue's places: a waiting card is counted against a
limit of its own (`board.MAX_WAITING_PER_PROJECT`, `waits_on_a_card`).

**A scout card has its own lane.** It edits no tree, so it holds no place,
waits for none and is never "queued ahead" of a code card; a queued scout
goes as soon as the account it would run on is under its usage limit
(`is_scout`, `docs/scouting.md`).
"""

from __future__ import annotations

import hashlib

from typing import Iterable, Mapping, Optional, Sequence, Set

from . import decision_delivery, merges

#: Link states that mean an assistant may be editing this project's tree right
#: now. `ended` is deliberately absent: a dead session cannot edit anything, so
#: a card sitting in In progress with an ended session holds no claim and its
#: files are immediately available to the next card. Holding the claim until
#: the card reaches Done would wedge the pipeline behind human verification,
#: which can take a day — at which point the queue adds nothing over pressing
#: Start by hand.
CLAIMING_LINK_STATES = ("dispatching", "live")

#: The numbers the "agents at once" pickers offer, smallest first: the one
#: list the daemon publishes (`parallel_choices`), the phone's door accepts
#: and the clamp takes its ceiling from.
PARALLEL_CHOICES = (1, 2, 3, 4, 6, 8)
#: Places a project fills with no extra test. The fifth and later ones wait
#: while the Mac is busy or the usage limits are near.
PARALLEL_FREE_PLACES = 4


class InLine(str):
    """Why a Start opened no terminal, when the card was put (or already
    stands) in line. `dispatch_card` still answers `(False, words)`, because
    True means a terminal opened; a door that has to tell this from a refusal
    asks `isinstance`."""


class QueueFull(str):
    """The store's refusal of a card joining a full queue, in words. `waiting`
    says which limit was met: the waiting cards' or the ready ones'. A caller
    asks `isinstance`, so the string is passed on as it is, never re-wrapped."""

    def __new__(cls, words: str, waiting: bool = False) -> "QueueFull":
        made = super().__new__(cls, words)
        made.waiting = bool(waiting)
        return made


def waits_on_a_card(card: Mapping) -> bool:
    """Whether a published card carries an unmet entry in `dependencies`. Pure."""
    return any(isinstance(entry, Mapping) and not entry.get("met")
               for entry in card.get("dependencies") or ())


def in_open_projects(cards, projects) -> list:
    """The cards filed in one of `projects` (the board's published
    `[{name, root}]`), by root string. No list, or a card with no root,
    gives nothing. Pure."""
    roots = {str(p.get("root") or "") for p in projects or ()
             if isinstance(p, dict)} - {""}
    return [card for card in cards or ()
            if isinstance(card, dict) and str(card.get("root") or "") in roots]


def claims(cards: Iterable[Mapping], project: str,
           active_sessions: Optional[Set[str]] = None,
           working: Optional[Set[str]] = None) -> list:
    """The cards holding this project's tree right now.

    A claim is a card of the same project whose `link_state` says an assistant
    is starting or running. Sessions a person started by hand hold no claim and
    are deliberately invisible here: counting every live session as an
    undeclared total claim would wedge every pipeline behind the person's own
    interactive terminal, which is worse than the gap it closes. Stated in the
    plan's Risks, not smuggled.

    Two narrowings, both saying *this work is over even though the row is
    still there*, and both learned from one wedge in which four queued cards
    waited an hour on a session that had finished and gone quiet:

    **A card in Done holds nothing.** The column is a term here because the
    board's own promise is that Done means somebody said the work was
    finished; a session left sitting in its terminal afterwards is not
    editing anything, and until `board_wrap_up` was switched off the `/clear`
    that route typed was the only thing releasing the claim — by accident.

    **A card flagged for a manual check holds nothing.** `manual_steps` is the
    assistant's own declaration that its work is over and what is left is a
    person's eyeball check — the same sentence Done makes, arriving one gate
    earlier, and the gate that keeps such a card *out* of Done (`/buildidea`'s
    PASS-only rule) is precisely why it cannot rely on the Done narrowing
    above. Measured 24 Aug 2026: six cards sat QUEUED behind one card whose
    code was finished, whose tests were green, and which was held open solely
    for four on-screen checks. A pipeline that stalls until a human looks at a
    screen is not a pipeline, and nothing about a pending eyeball check means
    an assistant is still editing the tree.

    **A `live` card whose session Dark Army can no longer hear holds nothing.**
    `active_sessions` is the set of session ids the daemon still has a hook
    stream (or an equivalent register) for. A dispatched session that goes
    quiet is evicted from that stream after the staleness window and then
    comes *back* as a roster-only row for as long as its terminal stays open,
    so `link_state` never reaches `ended` and the claim outlived the work by
    hours. This is `CLAIMING_LINK_STATES`' own argument one rung further on:
    a dead session cannot edit anything, and neither can one that has emitted
    nothing for five minutes. `dispatching` cards are exempt — they have no
    session yet, which is the whole point of that state — and passing `None`
    keeps the old behaviour for a caller that cannot say which sessions are
    live.

    A session in a terminal Dark Army hosts is never evicted while that
    terminal runs (`_hosted_and_running`), so a finished hosted run keeps its
    claim until its card moves on or its terminal closes; the Chief Agent's
    `⏏` line is what says so (`docs/chief-agent.md`, *Held run places*).
    """
    name = str(project or "")
    return [card for card in (cards or ())
            if str(card.get("project") or "") == name
            and holds(card, active_sessions, working)]


def run_active(card: Optional[Mapping],
               active_sessions: Optional[Set[str]] = None) -> bool:
    """Whether an assistant is actually working this card, right now.

    `holds()`' sibling, and the split is deliberate: `holds()` answers "is
    the project's tree held" — the queue gate's question — while this answers
    "is an assistant working", which is what the pipeline band's RUN/DONE
    split draws. `manual_steps` is the only term they disagree on: a card
    flagged for a hand-check releases its claim (so queued work flows past
    it) while its session may still be busily working, and drawing that card
    as DONE while its assistant types is the bug that split the predicate.
    Published per card as `run_active` beside the gate's `work_active`.
    """
    card = card or {}
    state = str(card.get("link_state") or "")
    if state not in CLAIMING_LINK_STATES:
        return False
    if str(card.get("column_name") or "") == "done":
        return False
    if (active_sessions is not None and state == "live"
            and str(card.get("session_id") or "") not in active_sessions):
        return False
    return True


#: The hook states that mean a session's turn is still open. `confused` is
#: added only beside `tool_snag`: the same word is what an idle reminder
#: writes after a turn has ended.
OPEN_TURN_STATES = ("registered", "thinking", "working", "waiting")


def turn_closed(entry: Optional[Mapping]) -> bool:
    """Whether a held session's state says its turn is over. None, a session
    Dark Army does not hold, says nothing and reads as not closed."""
    entry = entry or {}
    state = entry.get("state")
    return (state in ("idle", "error")
            or (state == "confused" and not entry.get("tool_snag"))
            or (state == "registered" and bool(entry.get("turn_closed"))))


def being_worked(card: Optional[Mapping], *,
                 active: Optional[Set[str]],
                 open_turns: Optional[Set[str]],
                 mid_turn: Optional[Set[str]],
                 goal_running: bool = False,
                 fast_running: bool = False,
                 answer_on_way: bool = False) -> bool:
    """Whether somebody is still working on an In progress card.

    **False is when the person still needs Done.** `run_active` stays true
    for a hosted session that finished hours ago and the running bucket drops
    out on every failed command, so this reads whether the session's *turn*
    is still open (`open_turns`, the daemon's `_open_turn_ids`). None there
    means no agents snapshot has been built yet: answer `run_active`, so a
    restart does not flash Done on every card.
    """
    card = card or {}
    if str(card.get("column_name") or "") != "in_progress":
        return False
    state = str(card.get("link_state") or "")
    # A fast track's card has no session of its own: Dark Army says it runs.
    # An answer on its way is carried on by Dark Army itself, until it is late.
    if fast_running or state == "dispatching" or answer_on_way:
        return True
    if open_turns is None:
        return run_active(card, active)
    sid = str(card.get("session_id") or "")
    if state == "live" and sid:
        heard = active is None or sid in active
        if heard and sid in open_turns:
            return True
        if sid in (mid_turn or ()):
            return True
    # A running goal's pilot sleeps between wakes; that is its normal state.
    return goal_running and run_active(card, active)


#: The one value of `dark_army_needs_decision`'s `mark`. A parked question a
#: Lead or the Chief Agent may settle carries it; anything else is the person's.
ROUTINE_MARK = "routine"


def routine_stamp(question) -> str:
    """What `cards.decision_mark` holds for a question marked routine. It
    names the question's own words, so a mark never carries to another one
    (a build that predates the column re-parks without clearing it)."""
    digest = hashlib.sha256(str(question or "").encode("utf-8", "replace"))
    return f"{ROUTINE_MARK}:{digest.hexdigest()[:16]}"


def decision_marked(card: dict) -> bool:
    """Whether the card's **pending** question was marked routine by the
    session that holds the card now. Any doubt is False."""
    question = str(card.get("decision_question") or "")
    session = str(card.get("session_id") or "")
    return (decision_pending(card) and bool(session)
            and str(card.get("decision_session_id") or "") == session
            and card.get("decision_mark") == routine_stamp(question))


def decision_pending(card: Optional[Mapping]) -> bool:
    """Whether a session parked a one-way question on this card and the
    person has not answered it (`board.py`, `flag_decision`).

    The one predicate the start gate, the hold below, the goal's scheduling
    and the snapshot's `decision_due` share. An answered question stays on
    the card (the next start carries it) and is not pending.
    """
    card = card or {}
    return (bool(str(card.get("decision_question") or "").strip())
            and not str(card.get("decision_answer") or "").strip())


def no_work_pending(card: Optional[Mapping]) -> bool:
    """Whether a refinement reported this Prep card needs no work and the
    person has not yet deleted it (`board.py`, `flag_no_work`).

    The one predicate the snapshot's `needs_you` and the clients' Delete
    primary share. The note is cleared by the store when the card is Refined
    again or leaves Prep, so a non-empty note on a Prep card is the whole test.
    """
    card = card or {}
    return (str(card.get("column_name") or "") == "prep"
            and bool(str(card.get("no_work_note") or "").strip()))


def _manual_check_releases(card: Optional[Mapping]) -> bool:
    """Whether the card's hand-check flag releases its place.

    Only a flag the card's *current* run raised does. `manual_steps` is
    cleared by a person alone (`Board.clear_manual`), so it survives a
    second Start: a card started again with an earlier run's check still
    open carries steps its new session never wrote, and reading those as
    "this run's work is over" let the fresh run hold no place — three
    agents in a project whose limit was two (7 Dec 2026). The flagging
    session is on the row as `manual_session_id`; a flag from another
    session (or a run not yet bound, `dispatching`) leaves the claim
    standing. A legacy flag with no recorded session keeps the old release.
    """
    card = card or {}
    if not str(card.get("manual_steps") or "").strip():
        return False
    flagged_by = str(card.get("manual_session_id") or "")
    if not flagged_by:
        return True
    return flagged_by == str(card.get("session_id") or "")


def holds(card: Optional[Mapping],
          active_sessions: Optional[Set[str]] = None,
          working: Optional[Set[str]] = None) -> bool:
    """Whether this one card is holding its project's tree.

    `claims()`' test for a single card. The snapshot publishes it per card as
    `work_active` — the gate's answer, kept on the wire for older panels —
    while the band's RUN/DONE split reads `run_active()`, the sibling above.
    Delegates to it so the shared releases exist once: two implementations of
    the same release is the drift the module's docstrings already warn about.
    The terms added here are `manual_steps` — a card flagged for a
    hand-check holds nothing, whatever its session is still doing — a card
    parked on a one-way decision (`decision_pending`: the agent has stopped,
    and a parked card must not wedge the project at a limit of 1), unless its
    session is in `working` (the person typed into its terminal instead) — and
    a goal card, whose pilot only plans (`goals.py`). `working=None` releases
    every parked card.
    """
    return (run_active(card, active_sessions)
            and not _manual_check_releases(card)
            and not (decision_pending(card)
                     and str((card or {}).get("session_id") or "")
                     not in (working or ()))
            # A goal's pilot plans and files cards and waits for them; it
            # edits nothing they edit. Holding a place would wedge a project
            # at a limit of 1 behind its own goal (`goals.py`).
            and str((card or {}).get("kind") or "") != "goal"
            # A scouting run reads a page and writes only its own folder
            # under `scout/`: it has its own lane (`is_scout`) and holds no
            # place in the project's line.
            and not is_scout(card))


def is_scout(card: Optional[Mapping]) -> bool:
    """Whether this card runs in the scouting lane (`docs/scouting.md`,
    *The scouting lane*): a scout card never waits for a free place, never
    holds one and never stands in a code card's line. Only usage limits hold
    it. Pure."""
    return str((card or {}).get("kind") or "") == "scout"


#: The session states that mean *this turn is not over*. A session Dark Army loses
#: sight of while it reads one of these was mid-tool when the silence started,
#: and silence during a turn is what a long build or a long test run sounds
#: like. Kept here, beside the predicate that reads it, because it is a policy
#: word rather than a fact about the hook stream.
MID_TURN_STATES = ("working", "thinking")


def waits_to_start(card: Optional[Mapping], starting=None) -> bool:
    """Whether Dark Army will start this In progress card by itself.

    Queued, or being started: its folder is being prepared (`starting`, the
    ids in `_worktree_preparing`), which leaves the link `ended` and the queue
    empty. Such a card asks nothing of the person. Read the card's own
    `queue_state` and that map only: hiding a real stop fails silently. A
    refused start clears the queue (`_queue_hard_refusal`, `_fail_prepare`),
    so the card asks again with no extra write.
    """
    card = card or {}
    if str(card.get("column_name") or "") != "in_progress":
        return False
    return (str(card.get("queue_state") or "") == "queued"
            or str(card.get("id") or "") in (starting or ()))


def needs_you(card: Optional[Mapping],
              active_sessions: Optional[Set[str]] = None,
              mid_turn: Optional[Set[str]] = None,
              starting=None, stop_unwatched: bool = False,
              answer_on_way: bool = False) -> bool:
    """The daemon's BoardCardView.endedBannerDrawn plus the roster-stub case.

    Dispatching never qualifies: a re-Start is the assistant coming back.
    None means no freshness reading, so only an explicitly ended link counts.

    **Silence is not a lost session, and this is the one predicate that must
    not confuse them.** `active_sessions` is `_claiming_session_ids()`, whose
    evidence is hook-stream freshness — and a session emits no hook for the
    whole of one long tool call, so five quiet minutes inside a `swift build`
    evicts it from that set while its terminal, its process and its work are
    all exactly where they were. The queue can afford that reading (a wrong
    "gone" only frees a slot early); this cannot, because what it publishes is
    a card in the person's Needs you offering *Mark done* and *Send back* — an
    invitation to bury work that is still being done. Measured 7 Sep 2026: a
    dispatched implementation session was evicted after 5 minutes inside one
    tool call, its card appeared under CARDS WITHOUT A SESSION on the phone,
    and it left again the moment the next hook landed.

    So the quiet-live rung asks for one more thing: that the last state Dark Army
    saw was **the end of a turn**. `mid_turn` is the set of sessions Dark Army lost
    sight of *during* one (`MID_TURN_STATES`, and only through wall-clock
    eviction — a dead process is a real end and is never in it), and a card
    whose session is in it is working, not abandoned. The intended case is
    untouched: a session that finished its turn and went quiet with its
    terminal open was last seen `idle`, so it is not in the set and its card
    still asks for a person. None means no such reading, which is the old
    behaviour exactly.
    """
    card = card or {}
    # A refinement that found nothing to plan says so (`flag_no_work`): the
    # Prep card needs a person to delete it. Its own rung, ahead of and apart
    # from the In-progress rule below, which is unchanged.
    if no_work_pending(card):
        return True
    # An answer the agent has not had, failed or late (`answer_unsent`).
    if card.get("answer_unsent"):
        return True
    # A review's STOP with nobody there to carry it (`_stop_unwatched`).
    if stop_unwatched:
        return True
    if waits_to_start(card, starting):
        return False
    # An answer on its way is not a lost assistant; late, it is listed above.
    if answer_on_way:
        return False
    sid = str(card.get("session_id") or "")
    if (card.get("column_name") != "in_progress"
            or card.get("closed_by") or not sid):
        return False
    state = card.get("link_state")
    return (state == "ended"
            or (state == "live" and active_sessions is not None
                and sid not in active_sessions
                and sid not in (mid_turn or ())))


def _said_stop(card: Mapping) -> bool:
    return (card.get("column_name") == "done"
            and card.get("review_verdict") == "stop")


#: How each stopped Review & merge reads in Needs you: what happened, then what
#: to press. `review_stop` has no row: its words are `merges.stop_words`.
MERGE_STOP_WORDS = {
    "conflict": ("the merge stopped on a conflict",
                 "open the card to see the files"),
    "checks_failed": ("the merge stopped on a failed check",
                      "open the card to see which"),
    "unsaved": ("the merge stopped on unsaved edits in the main folder",
                "open the card"),
    "folder_dirty": ("the merge stopped on unsaved work in the card's folder",
                     "open the card"),
    "blocked": ("the merge was stopped", "open the card to read why"),
    "gave_up": ("Dark Army used up its tries to merge it",
                "open the card and press Review & merge"),
}


def merge_stop_kind(card: Optional[Mapping], limits_stop: str = "") -> str:
    """What stopped a **stored** Done card's merge, or `""` when it is merged
    or nothing stands: `conflict`, `checks_failed`, `unsaved`,
    `folder_dirty`, `blocked` or `review_stop`. A recorded merge state wins
    over an older STOP. A stored row carries no `limits_stop`, so the caller
    hands the word in. Pure."""
    card = card or {}
    if str(card.get("column_name") or "") != "done":
        return ""
    state = str(card.get("merge_state") or "")
    if state == "merged":
        return ""
    state = merges.fix_state(state, card.get("merge_note"))
    if state in MERGE_STOP_WORDS:
        return state
    if merges.stopped(dict(card, limits_stop=limits_stop)):
        return "review_stop"
    return ""


def merge_stop_mark(card: Optional[Mapping], kind: str) -> str:
    """The stop's Dismiss material. A STOP keeps `review_stop:<tip>`; any
    other adds its kind and a digest of the note and the reviewed tip."""
    card = card or {}
    tip = str(card.get("review_tip") or "")
    if kind == "review_stop":
        return f"review_stop:{tip}"
    said = f"{card.get('merge_note') or ''}\n{tip}"
    return f"merge_stop:{kind}:" + hashlib.sha256(
        said.encode("utf-8", "replace")).hexdigest()[:16]


def stop_mark_kind(mark) -> str:
    """The kind a stop's mark names, `""` for any other string."""
    parts = str(mark or "").split(":")
    if parts[0] == "review_stop":
        return "review_stop"
    if parts[0] == "merge_stop" and len(parts) == 3 \
            and parts[1] in MERGE_STOP_WORDS:
        return parts[1]
    return ""


def needs_you_mark(card: Optional[Mapping]) -> str:
    """Which stop of this card the person is looking at: the Dismiss
    fingerprint's material, published so no client builds it.

    `<session_id>:<whole second the run ended, or 0 while quiet>`, or
    `no_work:` and a digest of the planner's note, or a stopped merge's
    `merge_stop_mark`. A card that runs again and
    stops again carries a new mark, so an old hide does not cover it.
    """
    card = card or {}
    if no_work_pending(card):
        note = str(card.get("no_work_note") or "")
        return "no_work:" + hashlib.sha256(
            note.encode("utf-8")).hexdigest()[:16]
    if card.get("answer_unsent"):
        # The question alone: a Dismiss hides that one.
        question = str(card.get("decision_question") or "")
        return "answer_unsent:" + hashlib.sha256(
            question.encode("utf-8", "replace")).hexdigest()[:16]
    if card.get("merge_stop_mark"):
        return str(card["merge_stop_mark"])
    if _said_stop(card):
        return merge_stop_mark(card, "review_stop")
    try:
        ended = int(float(card.get("session_ended_at") or 0))
    except (TypeError, ValueError, OverflowError):
        ended = 0
    return f"{card.get('session_id') or ''}:{ended}"


def needs_you_words(card: Optional[Mapping]) -> str:
    """The one table of words for a card in Needs you: what happened and what
    to press, one clause with no capital and no full stop. Asked only of a
    card `needs_you` answered True for."""
    card = card or {}
    if no_work_pending(card):
        note = " ".join(str(card.get("no_work_note") or "").split())
        return (f"nothing to do, {note.rstrip('.')}: "
                "delete the card or refine it again")
    if card.get("answer_unsent"):
        said = str(card.get("decision_undelivered") or "").rstrip(".")
        return said[:1].lower() + said[1:]
    kind = stop_mark_kind(card.get("merge_stop_mark"))
    if kind in MERGE_STOP_WORDS:
        return ": ".join(MERGE_STOP_WORDS[kind])
    if kind or _said_stop(card):
        words = merges.stop_words(card)
        return (words if card.get("limits_stop") in merges.LIMITS_STOP_WORDS
                else words + ": open the card to read why")
    if str(card.get("link_state") or "") == "ended":
        # A batch member cannot be started again on its own
        # (`dispatch.ended_run_restartable`).
        again = "" if str(card.get("batch_id") or "") else "start it again, "
        return ("the run stopped before the card was closed: "
                f"{again}send it back or mark it done")
    return ("its assistant went quiet without closing the card: "
            "open its terminal, send it back or mark it done")


def needs_you_line(card: Optional[Mapping]) -> str:
    """`needs_you_words` as the sentence both clients draw. A stopped merge
    with its own `merge_line` says that: it names the reason and the button
    the card offers."""
    kind = stop_mark_kind((card or {}).get("merge_stop_mark"))
    if kind in MERGE_STOP_WORDS and kind != "gave_up" \
            and str(card.get("merge_line") or "").strip():
        return str(card["merge_line"]).strip()
    words = needs_you_words(card)
    return words[:1].upper() + words[1:] + "."


def slot_head(queued: Sequence[Mapping], running_count: int,
              limit: int) -> Optional[Mapping]:
    """The one card this project may start next under the slot rule, or None.

    The whole steady-state waiting rule as of 24 Aug 2026, and it is this
    short on purpose: a project may have `limit` agents working at once, so
    the queue's head goes exactly when the project has a free place. `queued`
    arrives already in drain order (`queue_key`), and the answer is its first
    element or nothing.

    The trade-off is stated in the module docstring: above a limit of 1, two
    agents may edit one tree. Nothing here mitigates that, and adding a
    file-overlap comparison as an extra condition is the one named anti-goal
    of the change that put this here.

    `limit` is floored at 1 rather than trusted: a 0 would park every queue
    for ever, which is `board_autostart` off wearing a number's clothes.

    One card, never a list: binding by elimination needs "the first new
    session in this project" to be singular.

    Pure, no I/O.
    """
    rows = list(queued or ())
    if not rows:
        return None
    return rows[0] if running_count < max(1, int(limit or 0)) else None


def queue_key(card: Mapping) -> tuple:
    """The drain's sort key: a hand-set rank on the enqueue-stamp axis, then id.

    A rank lives on the same axis as the enqueue stamps (epoch seconds), which
    is what lets NULL and non-NULL interleave and what makes SQLite's
    `ORDER BY COALESCE(queue_rank, queued_at, 0), id` the same order. A rank
    is always minted relative to neighbours' effective keys, so a fresh
    enqueue (rank NULL, stamp now) always lands at the back. The trailing `0`
    matches Python's `or 0.0` so a card with both NULL does not disagree
    across the two spellings (SQLite's two-argument `COALESCE` would leave
    NULL, which sorts first by a different rule).

    Pure, no I/O.
    """
    card = card or {}
    rank = card.get("queue_rank")
    stamp = card.get("queued_at") or 0.0
    return (rank if rank is not None else stamp, str(card.get("id") or ""))


def line_order(rows: Iterable[Mapping], held_ids=(),
               scout_waits=None) -> list:
    """One project's queued cards as `(card, ready)`, in the order they would
    start.

    The one order the drain picks from and the Queue column draws. Cards sort
    by `queue_key`; a card is held when its id is in `held_ids`.
    `scout_waits(card)` is asked **once**, of the first scout that is not held,
    as the drain asks it: when it says yes, every scout waits. Ready scouts
    come first, then ready code cards, then every waiting card, each part in
    `queue_key` order. Pure: no I/O of its own.
    """
    ordered = sorted(rows or (), key=queue_key)
    free = {str(c.get("id") or "") for c in eligible(ordered, held_ids)}
    scouts_wait = False
    if scout_waits is not None:
        first = next((c for c in ordered if is_scout(c)
                      and str(c.get("id") or "") in free), None)
        if first is not None:
            scouts_wait = bool(scout_waits(first))
    scouts, code, waiting = [], [], []
    for card in ordered:
        scout = is_scout(card)
        if str(card.get("id") or "") not in free or (scout and scouts_wait):
            waiting.append((card, False))
        elif scout:
            scouts.append((card, True))
        else:
            code.append((card, True))
    return scouts + code + waiting


def _score(card: Mapping) -> int:
    """A card's score as the board's own order reads it: the whole number in
    `priority`, else 0 (`CAST(priority AS INTEGER)`'s reading; `''` is 0).
    Pure."""
    text = str((card or {}).get("priority") or "").strip()
    return int(text) if text.isascii() and text.isdigit() else 0


def rescore_before_id(others: Sequence[Mapping], card: Mapping,
                      previous: object = None) -> Optional[str]:
    """Where a queued card goes when its score changes: the one placement rule.

    `others` is the card's project queue in drain order **without** `card`.
    The card goes just ahead of the first waiting card with a lower score, or
    ahead of an equal-scored one only if that one already stands behind it
    (equal scores keep their order); `""` appends. `None` means no move: the
    card is already where the rule puts it. A scout has its own lane, so
    scouts are ignored as targets and a scout card is never moved. The id is
    what `BoardStore.move_queued` takes as `before_id`. Pure, no I/O.

    `previous` is the score the card held before this change. When given,
    the move follows the change's direction: a raised score never moves the
    card back and a lowered one never moves it forward (the queue is not
    sorted by score, so the first lower card can sit on either side of it);
    such a move is `None`, the card keeps its place.
    """
    if is_scout(card):
        return None
    score = _score(card)
    mine = queue_key(card)
    rest = [c for c in others if not is_scout(c)]
    target = ""
    for c in rest:
        if _score(c) < score or (_score(c) == score and queue_key(c) > mine):
            target = str(c.get("id") or "")
            break
    successor = ""
    for c in rest:
        if queue_key(c) > mine:
            successor = str(c.get("id") or "")
            break
    if target == successor:
        return None
    if previous is not None:
        old = _score({"priority": previous})
        here = sum(1 for c in rest if queue_key(c) < mine)
        ids = [str(c.get("id") or "") for c in rest]
        there = ids.index(target) if target else len(rest)
        if (score > old and there > here) or (score < old and there < here):
            return None
    return target


# The word a dependency waits behind a landed merge wears; the one spelling.
MERGE_PENDING_WORD = "merge pending"


def merge_pending(dep: Optional[Mapping]) -> bool:
    """Whether `dep` still remembers a branch that is not on main yet.

    Two columns, no git: `worktree_branch` (written by `record_worktree`,
    emptied by a landed merge that deleted the branch) and `merge_state`
    (`merged` is written only by a landed merge, a contained-branch backfill
    or the pending-merge look). A card that ran in the main checkout records
    no branch and is never merge-pending.

    Pure, no I/O.
    """
    dep = dep or {}
    return (bool(str(dep.get("worktree_branch") or "").strip())
            and str(dep.get("merge_state") or "") != "merged")


def _finished(dep: Mapping, working: bool) -> bool:
    """The old reading of "finished": in Done, or on the manual-check rung."""
    column = str(dep.get("column_name") or "")
    if column == "done":
        return True
    if not str(dep.get("manual_steps") or "").strip():
        return False
    if column != "in_progress":
        return False
    if str(dep.get("link_state") or "") == "dispatching":
        return False
    flagger = str(dep.get("manual_session_id") or "")
    if flagger and flagger != str(dep.get("session_id") or ""):
        return False
    return not working


def dependency_met(dep: Optional[Mapping], working: bool) -> bool:
    """Whether one card another waits on counts as finished.

    Three ways to be met, and the rule is the board's own reading of
    "finished": the card is gone (a deleted or cleared dependency can hold
    nobody, and the stored id is left alone — `parse_ids`' note); it is in
    Done, whatever its review state; or **the run that flagged a manual check
    is still the card's run and has stopped** — the moment the card's own
    MANUAL CHECK badge lights (`manual_check_due`), with three narrowings the
    badge does not need, because `manual_steps` outlives the run that wrote
    it: the card must still be In progress (a card reset to Backlog after a
    failed check is not finished), not `dispatching` (a re-start for rework
    is a new run), and bound to the session that flagged it
    (`manual_session_id`; a rework run re-binds a new one). A flag from
    before that column (`''`) keeps the column and link tests alone.
    `working` is the caller's `_card_session_working` answer — asked there
    because only the daemon holds the hook-stream freshness it needs.

    With card worktrees "Done" alone no longer means "on the code the
    dependent will be cut from": a finished card (either rung) that still
    remembers an unmerged branch (`merge_pending`) is **not** met until its
    merge lands. A card that ran in the main checkout records no branch and
    keeps the old reading.

    Pure, no I/O.
    """
    if dep is None:
        return True
    return _finished(dep, working) and not merge_pending(dep)


def dependency_word(dep: Optional[Mapping], working: bool) -> str:
    """The one word a dependency wears on every surface.

    `done` (in Done, met), `check pending` (met on the manual-check rung),
    `merge pending` (finished on either rung but its branch is not on main
    yet), `not yet` otherwise. The column is tested first: a card reopened
    from Done clears its merge state but keeps the branch name, and reads
    `not yet`. A deleted card is met and reads `done`.

    Pure, no I/O.
    """
    if dep is None:
        return "done"
    if not _finished(dep, working):
        return "not yet"
    if merge_pending(dep):
        return MERGE_PENDING_WORD
    return "done" if str(dep.get("column_name") or "") == "done" else "check pending"


def eligible(rows: Iterable[Mapping], held_ids) -> list:
    """`rows` minus the cards held by a dependency, order kept.

    What the drain's head selection and `_slot_refusal`'s "queued ahead"
    rung both see, so a dependency-held card neither starts nor stands in
    anybody's way (the module docstring). `held_ids` is the ids the caller
    resolved as waiting on an unmet dependency.

    Pure, no I/O.
    """
    held = {str(i) for i in (held_ids or ())}
    return [row for row in (rows or ())
            if str((row or {}).get("id") or "") not in held]
