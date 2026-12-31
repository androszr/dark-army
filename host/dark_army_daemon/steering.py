"""The steering queue's pure half: the rules and the lanes, no store and no
daemon (`docs/steering-queue.md`).

Everything Dark Army types into a session waits in that session's *lane*, one
sender at a time, in the order it arrived. `Lanes` is the ordering; it does
no I/O of its own. What a lane's worker does with an entry is a callable the
daemon hands in (`daemon_steering.SteeringMixin._steer_execute`), and the
table of what is written down is `board_steering_store.py`'s.

Loop-only: every method here runs on the daemon's asyncio loop, and a lane's
worker is a task on that loop, so each lane has exactly one writer at a time.
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import hashlib
import json
import logging
import secrets
import time
import weakref
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Awaitable, Callable, Optional

from . import command_receipts

logger = logging.getLogger("dark-army.steering")

#: A queued message is replayed after a restart only while it is this young.
STEER_REPLAY_FRESH_SECONDS = 120
#: After a restart, replays wait this long so the sessions, the pty attach and
#: the editor windows are found again.
STEER_REPLAY_SETTLE_SECONDS = 10
#: How long a caller waits for its own entry before being told it is queued.
STEER_REPLY_WAIT_SECONDS = 20
#: Entries a lane holds at once (the running one included).
STEER_MAX_PENDING = 8
#: Raw keys waiting behind a busy lane, before the next frame is turned away.
STEER_MAX_RAW_PENDING = 256
#: The running entry's grace at shutdown, before it is cancelled.
STEER_SHUTDOWN_GRACE_SECONDS = 1.0
#: Resolved rows kept, oldest pruned first. A queued row is never pruned.
MAX_STEER_ROWS = 2000
#: How long a resolved row answers a phone's resend; the phone mark's own
#: lifetime, imported so the two cannot drift.
STEER_RETENTION_SECONDS = command_receipts.RECEIPT_SECONDS

STEER_QUEUED_NOTE = ("Waiting behind earlier input to this session. It is not "
                     "typed yet; if it is refused, Dark Army says so.")
STEER_FULL_REFUSAL = ("Too much is already waiting to be typed into that "
                      "session — wait a moment and try again.")
STEER_INTERRUPTED_REFUSAL = ("Dark Army restarted while typing this — check "
                             "the terminal before sending it again.")
STEER_FAILED_REFUSAL = ("Dark Army could not type that — check the terminal "
                        "before sending it again.")
STEER_SHUTDOWN_REFUSAL = "Dark Army is shutting down — nothing was typed."
#: How the answer burst's own refusals end once a key has landed.
BURST_REST_TAIL = "finish the rest in the terminal."
BURST_CONFIRM_TAIL = "confirm it in the terminal."
STEER_REMOVED_REFUSAL = ("The phone that sent this was removed — nothing was "
                         "typed.")
STEER_RESTARTING_NOTE = (
    "Dark Army is restarting — this will be typed after it comes back if it "
    "is still fresh, or reported as not delivered.")
STEER_NOT_DELIVERED_WHY = (
    "Dark Army restarted before typing it, and it was too old to type late.")
STEER_STALE_WHY = "it waited too long to be typed"
STEER_CARD_NOT_DELIVERED_NOTE = (
    "Dark Army restarted before this message was typed, so it was not "
    "delivered: “{excerpt}”. Send it again if you still want it.")
STEER_CARD_INTERRUPTED_NOTE = (
    "Dark Army restarted while typing a message to this card's session. It "
    "may have only partly arrived — check the terminal before sending it "
    "again.")
#: Taking a message back, and sending it again (`docs/steering-queue.md`).
STEER_CANCEL_DONE = "Cancelled. It was not sent."
STEER_CANCEL_TYPING = (
    "That message is being typed now, so it cannot be cancelled.")
STEER_GONE = "That message is no longer waiting."
STEER_CANCEL_UNRECORDED = (
    "It will not be typed now, but Dark Army could not write that down. If "
    "it restarts in the next two minutes, the message may still be sent.")
STEER_CANCEL_RESTARTING = (
    "Dark Army is restarting, so this could not be cancelled.")
STEER_RESEND_MOVED = (
    "Another agent has that card now. Open the card to write to it.")
#: What the sender of a cancelled message, still waiting on it, is told.
STEER_CANCELLED = "Cancelled before it was sent."


@dataclass(frozen=True)
class Kind:
    """What one kind of typed input is.

    `durable`: written down before it is typed. `replay`: typed again after a
    restart when it never started and is still fresh. `journal`: `"steer"`
    writes the `steer`/`type` intent itself, `"own"` leaves it to the verb's
    own action (the answer burst), `""` writes none."""
    durable: bool
    replay: bool
    journal: str


KINDS: dict = {
    "reply": Kind(True, True, "steer"),
    "card_message": Kind(True, True, "steer"),
    "card_ask": Kind(True, True, "steer"),
    "terminal_line": Kind(True, True, "steer"),
    "wrap_up": Kind(True, True, "steer"),
    "low_priority": Kind(True, True, "steer"),
    "answer": Kind(True, False, "own"),
    "autocompact": Kind(False, False, "own"),
    "limit_resume": Kind(False, False, "own"),
    "quiet_resume": Kind(False, False, "own"),
    "account_handoff": Kind(False, False, "own"),
    "goal_wake": Kind(False, False, ""),
    "goal_thread_wake": Kind(False, False, ""),
    "analytics_review": Kind(False, False, ""),
    "stuck_nudge": Kind(False, False, ""),
    "chief_briefing": Kind(False, False, ""),
    "lead_nudge": Kind(False, False, ""),
    "permission_key": Kind(False, False, ""),
    "line_finish": Kind(False, False, ""),
    "raw": Kind(False, False, ""),
}

#: The diary's noun per kind.
WORDS: dict = {
    "reply": "a message",
    "card_message": "a card message",
    "card_ask": "a question to the card's session",
    "terminal_line": "a line",
    "wrap_up": "Wrap up's clear",
    "low_priority": "the low-priority switch",
    "answer": "an answer",
    "autocompact": "an auto-compact",
    "limit_resume": "a continue after the usage limit",
    "quiet_resume": "the carry-on line after quiet time",
    "account_handoff": "a hand-off brief request",
    "goal_wake": "an autopilot wake",
    "goal_thread_wake": "a goal-thread wake",
    "analytics_review": "the daily analytics review line",
    "stuck_nudge": "a stuck-turn nudge",
    "chief_briefing": "the Chief Agent's briefing",
    "lead_nudge": "an end-your-turn line",
    "permission_key": "a permission key",
    "line_finish": "finishing a typed line",
    "raw": "keys",
}

#: Every function in `daemon.py`, `daemon_board.py` and `daemon_steering.py`
#: that puts keystrokes or words on a session's input. `test_steering_routes`
#: fails by name when one appears that is not here, and when a caller of one
#: of these is neither here nor the lane's own runner.
TYPING_SITES = frozenset({
    "_reply_to_session_now",
    "_reply_native_codex",
    "_reply_by_typing",
    "_wrap_up_session_now",
    "_low_priority_session_now",
    "_type_answer_burst",
    "_grok_permission_key_now",
    "_auto_compact_now",
    "_limit_resume_now",
    "_quiet_resume_now",
    "_handoff_ask_now",
    "_terminal_raw_input",
    "_terminal_line_input",
    "_input_line_ready",
    "_message_card_now",
    "_ask_card_push_now",
    "_lead_line_now",
    "_goal_wake_now",
    "_goal_thread_wake_now",
    "_analytics_review_now",
    "_finish_line_now",
    "_clear_own_words",
    "_clear_line_now",
    "_clear_the_way",
})

#: Bodies the lane runs that reach a typing site without containing the call.
LANE_BODIES = frozenset({
    "_answer_question_now",
    "_answer_questions_now",
    "_terminal_line_now",
    "_reply_to_hosted_terminal",
    "_lead_answer_now",
    "_decision_deliver_now",
    "_decision_push_now",
    "_line_watch",
})


#: The only kinds a person may cancel while they wait. Each also has to have
#: come through a person's door (`Caller.from_door`): Dark Army's own replies
#: keep books on whether they arrived.
MESSAGE_KINDS = frozenset({"reply", "card_message", "card_ask",
                           "terminal_line"})


#: Kinds whose keys start no turn of their own: keys into a dialog, and slash
#: commands. Raw keys say how many Enters they held (`Entry.enters`).
NO_PROMPT_KINDS = frozenset({"answer", "permission_key", "autocompact",
                             "wrap_up", "low_priority", "raw"})


def prompts_sent(entry) -> int:
    """How many prompts an entry that has had its turn sent its session. One
    refused before a byte left, cancelled, or still waiting sent none."""
    if entry.kind == "raw":
        return entry.enters
    if entry.kind in NO_PROMPT_KINDS:
        return 0
    future = entry.future
    if (future is None or not future.done() or future.cancelled()
            or future.exception() is not None):
        return 0
    return int(bool(future.result()[0]) or entry.touched)


def draft_refusal_waits(entry) -> bool:
    """Whether a line refused for a person's draft is still waiting, and so is
    not listed as not delivered: Dark Army's own, which its sender tries again.
    A person's words, a card message and a Wrap up or Low priority press
    (no `work`: Dark Army's own chores carry one) are not tried again, and
    their caller may already have been answered "queued"."""
    if entry.from_door or entry.kind == "card_message":
        return False
    return not (entry.kind in ("wrap_up", "low_priority")
                and entry.work is None)


@dataclass(frozen=True)
class Caller:
    """Who is pressing: `"mac"` (the loopback door) or `"phone"` (a sealed
    door), and for a phone press the digest of its one-time mark.
    `from_door` says the words are a person's own, sent through the app; the
    first entry made from them spends it. `bot` says the verified sender is
    the paired bot, whose words are never a person's own. `device` is the
    paired device a sealed press came from, `""` at the desk. `resent` says
    the words are a **Send again** of an older message. `task` is the task
    that opened the press (`calling`); read the caller through `pressing`."""
    source: str = "mac"
    dedupe: str = ""
    from_door: bool = False
    bot: bool = False
    device: str = ""
    resent: bool = False
    task: Optional[weakref.ref] = field(default=None, compare=False,
                                        repr=False)


CALLER: contextvars.ContextVar = contextvars.ContextVar(
    "dark_army_steering_caller", default=Caller("mac", ""))


#: Whether the words being typed are a line Dark Army composed itself. Only
#: such a line is remembered as its own words in an input box
#: (`session_io.note_typed`); anything unmarked counts as a person's.
COMPOSED: contextvars.ContextVar = contextvars.ContextVar(
    "dark_army_steering_composed", default=False)


@contextlib.contextmanager
def composing(value: bool = True):
    """Mark every line typed or queued inside the block as Dark Army's own."""
    token = COMPOSED.set(bool(value))
    try:
        yield
    finally:
        COMPOSED.reset(token)


@contextlib.contextmanager
def calling(caller: Caller):
    """Tag every steering verb awaited inside the block with `caller`, in
    this task alone (`pressing`)."""
    task = _current_task()
    caller = replace(caller, task=weakref.ref(task) if task else None)
    token = CALLER.set(caller)
    try:
        yield caller
    finally:
        CALLER.reset(token)


def _current_task() -> Optional[asyncio.Task]:
    try:
        return asyncio.current_task()
    except RuntimeError:          # no running loop
        return None


def pressing() -> Caller:
    """Who is pressing **here**: the caller of the enclosing `calling()` when
    this is the task that opened it, else a plain `Caller()`. A task copies
    the context it was made in, so work a press leaves running (a Lead's
    line, a merge round) would otherwise keep that press's mark and device
    for life. A child task that must speak for the press opens its own
    `calling()`."""
    caller = CALLER.get()
    ref = caller.task
    task = _current_task()
    if ref is None:               # opened outside any task
        return caller if task is None else Caller()
    mine = ref()                  # None once that task is collected
    return caller if mine is not None and mine is task else Caller()


@contextlib.contextmanager
def from_door():
    """Mark the words handed on inside the block as a person's own, keeping
    who is pressing. The paired bot's are left unmarked. Open it in the
    press's own task, never a child: a child reads nobody pressing, not even
    the bot."""
    here = pressing()
    with calling(replace(here, from_door=not here.bot)) as caller:
        yield caller


def take_from_door() -> bool:
    """Read the person's-own-words mark and spend it, so nothing started
    later in this context (a task, a timer) can inherit it."""
    caller = pressing()
    if caller.from_door:
        CALLER.set(replace(caller, from_door=False))
    return caller.from_door


#: Who to tell if an answer that had to wait is refused (`daemon_answer_ending.py`):
#: a one-slot box holding the record, or None outside a `telling` block.
_LATE: contextvars.ContextVar = contextvars.ContextVar(
    "dark_army_steering_late", default=None)


@contextlib.contextmanager
def telling(late: dict):
    """The first entry made inside the block carries `late`. The box is
    emptied on the way out, so a task started inside (which keeps a copy of
    this context) cannot take it later."""
    box = [late]
    token = _LATE.set(box)
    try:
        yield late
    finally:
        box[0] = None
        _LATE.reset(token)


def pending_late() -> Optional[dict]:
    """The record still waiting for its entry, or None."""
    box = _LATE.get()
    return box[0] if box is not None else None


def take_late() -> Optional[dict]:
    """Read the record and spend it, so it marks one entry only."""
    box = _LATE.get()
    if box is None:
        return None
    late, box[0] = box[0], None
    return late


def dedupe_digest(device_id, token) -> str:
    """The first 32 hex of SHA-256 over `device_id + NUL + token`, or `""`
    when either part is empty. The token itself is never kept."""
    device = str(device_id or "")
    mark = str(token or "")
    if not device or not mark:
        return ""
    return hashlib.sha256((device + "\0" + mark).encode("utf-8")).hexdigest()[:32]


def entry_mark(mark: str, kind: str, session_id: str, payload) -> str:
    """One entry's own mark: the press's mark with what it says and to whom,
    so a press that types several things does not take its second for a
    repeat of its first. The recipient is the card where there is one (its
    session may change), else the session. `""` for a press with no mark."""
    if not mark:
        return ""
    said = dict(payload or {})
    said.pop("lead", None)
    blob = json.dumps(
        [mark, kind, str(said.get("card_id") or session_id), said],
        sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def is_fresh(created_at, now) -> bool:
    """`0 <= now - created_at <= STEER_REPLAY_FRESH_SECONDS`. A negative age
    (a clock that went backwards) is stale: the failure direction is "not
    typed", never "typed late"."""
    try:
        age = float(now) - float(created_at)
    except (TypeError, ValueError):
        return False
    return 0 <= age <= STEER_REPLAY_FRESH_SECONDS


def replay_verdict(row: dict, journal_state: str, now) -> str:
    """What a restart does with one `queued` row: `replay`, `not_delivered`,
    `interrupted`, `finished` or `own`.

    `journal_state` is `none`, `open`, `interrupted` or `finished:<outcome>`
    for a row whose `steer`/`type` intent the queue wrote itself, and for a
    row the verb journals under its own action (`journal == "own"`) `none`
    when that action never began and anything else when it did."""
    kind = KINDS.get(str(row.get("kind") or ""))
    state = str(journal_state or "none")
    if kind is not None and kind.journal == "own":
        return "not_delivered" if state == "none" else "own"
    if state.startswith("finished"):
        return "finished"
    if state in ("open", "interrupted"):
        return "interrupted"
    if (state == "none" and kind is not None and kind.replay
            and is_fresh(row.get("created_at"), now)):
        return "replay"
    return "not_delivered"


@dataclass(eq=False)
class Entry:
    """One thing waiting to be typed, or being typed, in a lane."""
    kind: str
    session_id: str = ""
    payload: dict = field(default_factory=dict)
    source: str = "mac"
    dedupe: str = ""
    created_at: float = 0.0
    id: str = ""
    action_id: str = ""
    replayed: bool = False
    #: Memory-only work, run in place of the kind's body.
    work: Optional[Callable[[], Awaitable]] = None
    #: A raw write: synchronous, memory-only.
    write: Optional[Callable[[], tuple]] = None
    #: Whether a row records it (set once the store has taken it).
    recorded: bool = False
    future: Optional[asyncio.Future] = None
    ready: bool = True
    gate: Optional[asyncio.Event] = None
    done_at: float = 0.0
    #: The random name a person cancels or resends by. Memory only: never in
    #: the table, the journal, the diary or the log.
    handle: str = field(default_factory=lambda: secrets.token_hex(8))
    #: A person's own words, sent through the app.
    from_door: bool = False
    #: The paired device that sent it, `""` from the desk and for Dark Army's
    #: own lines. Nothing is typed once that device is removed.
    device: str = ""
    #: A **Send again** of an older message. Memory only.
    resent: bool = False
    #: Who to tell if this is refused after its caller heard "queued"
    #: (`telling`), None for the person who sent it. Saved in the payload.
    late: Optional[dict] = None
    #: A watcher already waits for this entry's ending.
    watched: bool = False
    #: A Grok verdict's own confirmation, begun once the key is down.
    confirm: Optional[asyncio.Task] = None
    #: Memory only: told when the entry is refused because its device was
    #: removed. That refusal runs neither `work` nor the body, so whoever
    #: marked something as on its way undoes it here: the caller may have
    #: stopped waiting with "queued".
    on_removed: Optional[Callable[[], Awaitable]] = None
    #: Dark Army composed the words (`COMPOSED` when the entry was made).
    composed: bool = False
    #: A write towards the session has begun (`mark_touched`).
    touched: bool = False
    #: Raw keys only: the Enters written (`note_enters`).
    enters: int = 0
    cancelled: bool = False
    #: Set once the store write is over, whatever became of the entry.
    written: Optional[asyncio.Event] = None


@dataclass(frozen=True)
class EntryView:
    """A read-only look at one entry for the agent detail. `text` is the
    payload's words and is only ever turned into an excerpt for the kinds in
    `EXCERPT_KINDS` (`detail_item`)."""
    kind: str
    source: str
    session_id: str
    created_at: float
    running: bool
    text: str = ""
    handle: str = ""
    can_cancel: bool = False


def _view(entry: Entry, running: bool) -> EntryView:
    text = (entry.payload or {}).get("text")
    return EntryView(
        kind=entry.kind, source=entry.source, session_id=entry.session_id,
        created_at=entry.created_at, running=running,
        text=text if isinstance(text, str) else "",
        handle=entry.handle,
        can_cancel=(not running and entry.from_door
                    and entry.kind in MESSAGE_KINDS))


_RUNNING: contextvars.ContextVar = contextvars.ContextVar(
    "dark_army_steering_running", default=None)

#: The entry whose body the current lane worker is running.
_ENTRY: contextvars.ContextVar = contextvars.ContextVar(
    "dark_army_steering_entry", default=None)


def running_entry() -> Optional["Entry"]:
    """The entry whose body is running here, or None outside a lane."""
    return _ENTRY.get()


def mark_touched() -> None:
    """Called before the first byte of a message leaves for a session: from
    here on it may have arrived, so it is never offered to be sent again.
    Nothing outside a lane."""
    entry = _ENTRY.get()
    if entry is not None:
        entry.touched = True


def note_enters(blob: bytes) -> None:
    """Raw keys were written: keep how many Enters they held, never the keys.
    Nothing outside a lane."""
    entry = _ENTRY.get()
    if entry is not None:
        entry.enters += bytes(blob).count(b"\r")


def was_touched() -> bool:
    """Whether the entry running now has begun a write towards its session,
    so its words may have arrived. False outside a lane."""
    entry = _ENTRY.get()
    return bool(entry is not None and entry.touched)


class Lanes:
    """One FIFO per lane key and one worker task per non-empty lane, started
    on demand and gone when the lane is empty.

    `run(entry)` is the daemon's coroutine for one entry, answering
    `(ok, detail)`. An exception from it resolves the entry `failed` with the
    generic refusal and never kills the worker; a `BaseException` that is not
    a cancellation (a simulated crash in a test) reaches the entry's waiter
    and ends the worker.
    """

    RECENT = 16

    def __init__(self, run: Optional[Callable[[Entry], Awaitable]] = None,
                 clock: Callable[[], float] = time.monotonic,
                 on_change: Optional[Callable[[], None]] = None):
        self.run = run
        self._clock = clock
        #: Called on the loop after an entry joins, starts or finishes; never
        #: awaited and never allowed to raise into a worker.
        self._on_change = on_change
        self._queues: dict = {}
        self._workers: dict = {}
        self._holds: dict = {}
        self._running: dict = {}
        self._recent: dict = {}
        self._by_id: dict = {}
        self._stopping = False

    # --- counting ------------------------------------------------------------

    def pending(self, key: str) -> int:
        """Entries in the lane, the running one included."""
        queued = sum(1 for e in self._queues.get(key, ())
                     if e.write is None)
        running = self._running.get(key)
        return queued + (1 if running is not None and running.write is None
                         else 0)

    def _changed(self) -> None:
        if self._on_change is None:
            return
        try:
            self._on_change()
        except Exception:
            logger.debug("steering: on_change raised", exc_info=True)

    def keys(self) -> tuple:
        """Every lane key with something queued or running."""
        found = list(self._queues)
        found.extend(k for k in self._running if k not in self._queues)
        return tuple(found)

    def held(self, key: str) -> bool:
        """The lane is paused until a deadline (a restart's settle pause)."""
        return self._holds.get(key, 0.0) > self._clock()

    def views(self, key: str) -> tuple:
        """The lane's entries in order, the running one first, as frozen
        `EntryView`s. Raw writes are left out: they carry no words and wait
        for milliseconds. A copy; the lane is never handed out."""
        out = []
        running = self._running.get(key)
        if running is not None and running.write is None:
            out.append(_view(running, True))
        out.extend(_view(e, False) for e in self._queues.get(key, ())
                   if e.write is None)
        return tuple(out)

    def ahead(self, key: str) -> tuple:
        """The lane's own entries, the running one first, raw keys included:
        what goes before anything that joins now."""
        running = self._running.get(key)
        return ((running,) if running is not None else ()) \
            + tuple(self._queues.get(key, ()))

    def full(self, key: str) -> bool:
        return self.pending(key) >= STEER_MAX_PENDING

    @property
    def stopping(self) -> bool:
        return self._stopping

    def has(self, entry_id: str) -> bool:
        return bool(entry_id) and entry_id in self._by_id

    def entry(self, entry_id: str) -> Optional[Entry]:
        return self._by_id.get(entry_id)

    def busy(self, key: str) -> bool:
        return key in self._workers or bool(self._queues.get(key)) \
            or key in self._holds

    def running_key(self) -> str:
        """The lane key whose worker the caller is running inside, or `""`."""
        found = _RUNNING.get()
        if found and found[0] == id(self):
            return found[1]
        return ""

    # --- submitting ----------------------------------------------------------

    def reserve(self, key: str, entry: Entry, *, force: bool = False
                ) -> Optional[asyncio.Future]:
        """Take the entry's place in the lane **now**, before anything is
        awaited, so arrival order is the order of the calls however long the
        store writes take. The worker waits at an unready entry until
        `release`. `None` when the lane is full (unless `force`)."""
        if self._stopping:
            return None
        if not force and self.full(key):
            return None
        loop = asyncio.get_running_loop()
        entry.future = loop.create_future()
        entry.ready = False
        entry.gate = asyncio.Event()
        entry.written = asyncio.Event()
        self._queues.setdefault(key, deque()).append(entry)
        if entry.id:
            self._by_id[entry.id] = entry
        self._ensure_worker(key)
        self._changed()
        return entry.future

    def release(self, entry: Entry) -> None:
        """The entry is written down (or will go memory-only): let it run.
        One cancelled meanwhile is not let back in."""
        if entry.written is not None:
            entry.written.set()
        if entry.cancelled:
            return
        if entry.id:
            self._by_id[entry.id] = entry
        entry.ready = True
        if entry.gate is not None:
            entry.gate.set()

    def withdraw(self, entry: Entry, answer=(False, STEER_FAILED_REFUSAL)) -> None:
        """Give up a reserved place (the write that should have preceded it
        raised or was cancelled)."""
        for q in self._queues.values():
            if entry in q:
                q.remove(entry)
                break
        self._by_id.pop(entry.id, None)
        if entry.future is not None and not entry.future.done():
            entry.future.set_result(answer)
        entry.ready = True
        if entry.gate is not None:
            entry.gate.set()
        if entry.written is not None:
            entry.written.set()
        self._changed()

    # --- taking one back -----------------------------------------------------

    def find_handle(self, handle: str) -> Optional[tuple]:
        """`(lane key, entry)` for a waiting, running or recently finished
        entry, or `None`."""
        if not handle:
            return None
        for key in set(self._queues) | set(self._running) | set(self._recent):
            pool = list(self._queues.get(key, ()))
            running = self._running.get(key)
            if running is not None:
                pool.append(running)
            pool.extend(self._recent.get(key, ()))
            for entry in pool:
                if entry.handle == handle:
                    return key, entry
        return None

    def cancel(self, handle: str) -> str:
        """Take a waiting entry out of its lane: `cancelled`, `typing` or
        `gone`. **Nothing is awaited here**, so the worker, which takes an
        entry out and marks it running just as plainly, can never meet it
        halfway."""
        found = self.find_handle(handle)
        if found is None:
            return "gone"
        key, entry = found
        if self._running.get(key) is entry:
            return "typing"
        queue = self._queues.get(key)
        if queue is None or entry not in queue:
            return "gone"
        queue.remove(entry)
        entry.cancelled = True
        self._by_id.pop(entry.id, None)
        if entry.future is not None and not entry.future.done():
            entry.future.set_result((False, STEER_CANCELLED))
        if entry.gate is not None:
            entry.gate.set()
        # A phone's resend of the same press joins this answer and types
        # nothing.
        self._recent.setdefault(key, deque(maxlen=self.RECENT)).append(entry)
        self._changed()
        return "cancelled"

    def submit(self, key: str, entry: Entry, *, force: bool = False
               ) -> Optional[asyncio.Future]:
        """Queue a ready entry. `None` when the lane is full (unless `force`,
        the restart's replays, already counted by the store)."""
        future = self.reserve(key, entry, force=force)
        if future is None:
            return None
        self.release(entry)
        return future

    def offer_raw(self, key: str, write: Callable[[], tuple]) -> tuple:
        """Raw keys. On an idle, empty lane `write()` runs inline and its
        `(ok, detail)` is the answer: today's latency. Behind anything else
        the write is queued in order and the answer is `(True, "")`."""
        if not self.busy(key):
            return write()
        queued = [e for e in self._queues.get(key, ()) if e.write is not None]
        if len(queued) >= STEER_MAX_RAW_PENDING or self._stopping:
            return False, STEER_FULL_REFUSAL
        entry = Entry(kind="raw", write=write, created_at=time.time())
        self.submit(key, entry, force=True)
        return True, ""

    def hold_until(self, key: str, deadline: float) -> None:
        """Nothing in the lane starts before the monotonic `deadline`; later
        submits queue behind."""
        self._holds[key] = max(self._holds.get(key, 0.0), float(deadline))
        self._ensure_worker(key)

    def find_dedupe(self, dedupe: str, since: float) -> Optional[Entry]:
        """An entry in any lane — queued, running or recently finished —
        carrying this phone press's one-time mark and created at or after
        `since`. The store answers the same question only once the entry is
        written down; this answers it from the moment the place is taken, so
        two presses arriving inside that write never both type."""
        if not dedupe:
            return None
        for key in set(self._queues) | set(self._running) | set(self._recent):
            pool = list(self._queues.get(key, ()))
            running = self._running.get(key)
            if running is not None:
                pool.append(running)
            pool.extend(self._recent.get(key, ()))
            for entry in pool:
                if (entry.dedupe == dedupe and entry.future is not None
                        and entry.created_at >= since):
                    return entry
        return None

    def find_replay_twin(self, key: str, kind: str, payload: dict,
                         source: str, now: float) -> Optional[Entry]:
        """A queued or recently finished entry of this lane that was replayed
        after a restart and says the same thing, for a person at the Mac who
        presses again what Dark Army is already replaying. Never matches two
        live presses."""
        if source != "mac":
            return None
        words = str((payload or {}).get("text") or "").strip()
        pool = list(self._queues.get(key, ()))
        running = self._running.get(key)
        if running is not None:
            pool.append(running)
        pool.extend(self._recent.get(key, ()))
        for entry in pool:
            if (entry.replayed and not entry.cancelled and entry.kind == kind
                    and entry.source == "mac"
                    and str((entry.payload or {}).get("text") or "").strip()
                    == words
                    and 0 <= now - entry.created_at <= STEER_REPLAY_FRESH_SECONDS):
                return entry
        return None

    # --- the worker ----------------------------------------------------------

    def _ensure_worker(self, key: str) -> None:
        task = self._workers.get(key)
        if task is not None and not task.done():
            return
        self._workers[key] = asyncio.get_running_loop().create_task(
            self._work(key))

    async def _work(self, key: str) -> None:
        token = _RUNNING.set((id(self), key))
        try:
            while True:
                hold = self._holds.get(key, 0.0)
                now = self._clock()
                if hold > now:
                    await asyncio.sleep(hold - now)
                    continue
                self._holds.pop(key, None)
                queue = self._queues.get(key)
                if not queue:
                    break
                entry = queue[0]
                if not entry.ready and entry.gate is not None:
                    await entry.gate.wait()
                    # It may have been withdrawn while we waited.
                    if not queue or queue[0] is not entry:
                        continue
                queue.popleft()
                self._running[key] = entry
                self._changed()
                try:
                    await self._run_one(entry)
                finally:
                    self._running.pop(key, None)
                    self._by_id.pop(entry.id, None)
                    entry.done_at = time.time()
                    if entry.replayed:
                        recent = self._recent.setdefault(
                            key, deque(maxlen=self.RECENT))
                        recent.append(entry)
                    self._changed()
        finally:
            _RUNNING.reset(token)
            if self._workers.get(key) is asyncio.current_task():
                self._workers.pop(key, None)
            if not self._queues.get(key):
                self._queues.pop(key, None)

    async def _run_one(self, entry: Entry) -> None:
        future = entry.future
        running = _ENTRY.set(entry)
        try:
            if entry.write is not None:
                answer = entry.write()
            elif self.run is None:
                answer = (False, STEER_FAILED_REFUSAL)
            else:
                # The body runs as its own press: the worker task is not the
                # task that pressed, so `pressing` reads nobody in it until
                # this says who the entry is from.
                with calling(Caller(entry.source or "mac", entry.dedupe,
                                    device=entry.device)):
                    answer = await self.run(entry)
        except asyncio.CancelledError:
            if future is not None and not future.done():
                # Cancelled mid-entry: part of its words may have landed.
                future.set_result((False, STEER_INTERRUPTED_REFUSAL))
            raise
        except Exception:
            logger.warning("steering: a %s entry raised", entry.kind,
                           exc_info=True)
            answer = (False, STEER_FAILED_REFUSAL)
        except BaseException as exc:
            if future is not None and not future.done():
                future.set_exception(exc)
            raise
        finally:
            _ENTRY.reset(running)
        if future is not None and not future.done():
            future.set_result(answer)

    # --- stopping ------------------------------------------------------------

    async def drained(self) -> None:
        """Wait until every lane is empty and every worker has exited."""
        while self._workers:
            await asyncio.wait(list(self._workers.values()))
        await asyncio.sleep(0)

    async def stop(self, grace: float = STEER_SHUTDOWN_GRACE_SECONDS) -> None:
        """Queued entries are dropped from memory (a durable one stays
        `queued` on disk for the next launch's freshness rule); the running
        one gets `grace` to finish and is then cancelled."""
        self._stopping = True
        for key, queue in list(self._queues.items()):
            for entry in list(queue):
                queue.remove(entry)
                self._by_id.pop(entry.id, None)
                if entry.future is not None and not entry.future.done():
                    entry.future.set_result((False, STEER_RESTARTING_NOTE
                                            if entry.recorded
                                            else STEER_SHUTDOWN_REFUSAL))
                if entry.gate is not None:
                    entry.gate.set()
        self._holds.clear()
        tasks = []
        for key, task in list(self._workers.items()):
            if task.done():
                continue
            if key in self._running:
                tasks.append(task)
            else:
                # Asleep in a hold or at a gate: nothing is typing.
                task.cancel()
                tasks.append(task)
        if not tasks:
            return
        _done, pending = await asyncio.wait(tasks, timeout=max(0.0, grace))
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait(pending)


# --- the agent detail (`docs/steering-queue.md`, *What the agent detail shows*)

DETAIL_MAX_ITEMS = 6
DETAIL_EXCERPT_CHARS = 80
DETAIL_WHY_CHARS = 200
UNDELIVERED_PER_SESSION = 8
UNDELIVERED_MAX_SESSIONS = 64
#: How long a not-delivered entry stays on the row (memory only); the
#: retention the store keeps its resolved rows for, imported so they agree.
UNDELIVERED_SECONDS = STEER_RETENTION_SECONDS

#: The only kinds whose words (clamped) ride the snapshot. `terminal_line`
#: and `raw` can land in a password prompt, `answer` and `permission_key` are
#: digits, the rest are fixed commands.
EXCERPT_KINDS = frozenset({"reply", "card_message", "card_ask"})
#: Left out of the list altogether: they wait milliseconds, and `raw` is one
#: frame per keystroke.
DETAIL_HIDDEN_KINDS = frozenset({"raw", "permission_key", "chief_briefing",
                                 "lead_nudge", "line_finish"})
SOURCE_WORDS = {"phone": "the phone", "mac": "the Mac"}
STATUS_WORDS = {
    "typing": "being typed now",
    "waiting": "waiting its turn",
    "not_delivered": "not delivered",
    "interrupted": "may only partly have landed \u2014 check the terminal",
}
#: The sentence a dropped entry resolves with (the tree's own).
RESTART_WHY = STEER_NOT_DELIVERED_WHY


def excerpt(text) -> str:
    """One line of at most `DETAIL_EXCERPT_CHARS` characters: whitespace runs
    collapsed, cut with an ellipsis. `""` for anything that is not text."""
    if not isinstance(text, str):
        return ""
    line = " ".join(text.split())
    if len(line) > DETAIL_EXCERPT_CHARS:
        return line[:DETAIL_EXCERPT_CHARS - 1] + "\u2026"
    return line


def detail_item(*, kind, source, created_at, group, state, text="",
                why="", handle="", can_cancel=False,
                can_resend=False) -> dict:
    """One list entry, every word composed here. Exactly
    `{"group", "label", "status", "excerpt", "why", "message_id",
    "can_cancel", "can_resend"}`; `message_id` is `""` when neither act is
    offered."""
    noun = WORDS.get(kind, "a message")
    noun = noun[:1].upper() + noun[1:]
    origin = ("Dark Army" if kind in ("autocompact", "limit_resume",
                                 "quiet_resume",
                                 "account_handoff", "stuck_nudge")
              else SOURCE_WORDS.get(source, "the Mac"))
    try:
        clock = time.strftime("%H:%M", time.localtime(float(created_at)))
    except (TypeError, ValueError, OverflowError, OSError):
        clock = ""
    label = f"{noun} from {origin}"
    if clock:
        label += f", {clock}"
    status = STATUS_WORDS.get(
        "not_delivered" if state in ("refused", "failed") else state,
        STATUS_WORDS["not_delivered"])
    why_line = " ".join(str(why or "").split())
    if len(why_line) > DETAIL_WHY_CHARS:
        why_line = why_line[:DETAIL_WHY_CHARS - 1] + "\u2026"
    return {"group": str(group), "label": label, "status": status,
            "excerpt": excerpt(text) if kind in EXCERPT_KINDS else "",
            "why": why_line,
            "message_id": str(handle) if (can_cancel or can_resend) else "",
            "can_cancel": bool(can_cancel),
            "can_resend": bool(can_resend)}


def compose_detail(waiting: list, undelivered: list) -> Optional[dict]:
    """The row's `message_queue`: waiting entries in lane order, then the
    undelivered newest first, cut to `DETAIL_MAX_ITEMS`. `None` for nothing.
    Exactly `{"headline", "items", "more_line"}`."""
    if not waiting and not undelivered:
        return None
    items = list(waiting) + list(undelivered)
    shown = items[:DETAIL_MAX_ITEMS]
    parts = []
    if waiting:
        parts.append(f"{len(waiting)} waiting to be typed")
    if undelivered:
        parts.append(f"{len(undelivered)} not delivered")
    rest = len(items) - len(shown)
    return {"headline": " \u00b7 ".join(parts), "items": shown,
            "more_line": f"and {rest} more" if rest > 0 else ""}


def listable(views, held: bool) -> list:
    """The views of one lane worth showing: none when a lone entry is being
    typed or about to be (an ordinary reply, so the page never flickers on
    one), everything once a second entry waits behind it or a restart's
    settle pause holds the lane."""
    shown = [v for v in views if v.kind not in DETAIL_HIDDEN_KINDS]
    if len(shown) >= 2 or (shown and held):
        return shown
    return []
