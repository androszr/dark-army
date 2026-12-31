"""Whether a session's spawned subagents are still working.

**`SubagentStop` is not a promise the child has finished.** For an *async*
spawn — an `Agent(...)` call that returns at once and reports back minutes
later — the harness fires the stop hook when the spawning **turn** ends,
seconds after the start, while the child runs on. Measured 7 Sep 2026 on
2.1.263: a probe agent told to sleep 90s was struck from the parent's live
`subagents` set 7.6s after it began, and a poll of `/api/state` read
`subagents=1`, then `0`, then `0`, while it was still working.

The consequence was a false *"Waiting for input"*. The parent's own Stop
arrives with an empty live set, `_parked_reason` finds nothing to park on,
and a session that is merely waiting on its own child lands under **Needs
you** — staying there until the child returns and the parent's next tool call
dismisses the card. Half an hour, in the run that prompted this.

So the live set is not the whole answer, and this module supplies the other
half from the child's own transcript. **The test is whether the file moved
after the stop hook**, and that is the whole design:

* A child that stopped *because it finished* leaves a file frozen at that
  instant. A child whose hook fired early because its parent's turn ended
  keeps writing. Measured over this machine's 8 days of daemon logs: of 447
  subagents whose stop event could be matched to a transcript, **399 were
  frozen within ±1s of the hook** and **48 went on writing for a further 7s
  to 82 minutes**. Nothing at all landed between 1s and 7s, so
  `WROTE_AFTER_STOP_SECONDS` sits inside an empty band with room either side
  rather than on a threshold somebody has to tune.
* This replaced a reading built on `"stop_reason":"end_turn"`, which was
  sound but nowhere near sufficient: over the 1,194 finished child
  transcripts on this machine, **506 (42%) carry no terminal marker on their
  last line at all** — and they are Opus, Fable and Sonnet children, not one
  model's quirk. Freshness was then the only thing left to release them, so
  every ordinary synchronous spawn would have suppressed its parent's real
  card for the next fifteen minutes. That is the failure this rung exists to
  prevent, inverted.

The markers are kept as an **early release**, not as the test: `end_turn` and
`[Request interrupted` never appear mid-run, so a child that writes one is
finished whatever its mtime says. They can only ever let a card through
sooner, which is the safe direction.

Three bounds, all deliberate:

* **`STALE_SECONDS` is a ceiling on being wrong.** Long enough to sit through
  the longest single tool call this repo has (a full `pytest` run, ~7 minutes,
  writing nothing while it runs); short enough that a child killed outright
  releases its parent soon after.
* **Failure means "not running".** An unreadable, missing, underivable or
  not-a-regular-file path returns False, because a True here *suppresses* a
  card a person would otherwise be shown. This fails open, towards telling
  them. So does the stop-time test itself: a child that cannot be proved to
  have written after its hook is treated as finished.
* **Claude Code only, and by shape rather than by name.** The path is derived
  and then required to exist; Grok and Codex write nothing there, so they
  simply never park on this rung.

**The path is composed from two strings a hook payload chose**, and the hook
socket authenticates nothing beyond the project's enrolment key. So the open
is defensive in a way an ordinary file read need not be: `O_NONBLOCK` and a
regular-file test on the **opened descriptor**, because a FIFO left at that
name blocks `open()` for ever and would wedge the whole daemon — no SSE, no
API, no hooks — and `sessions.json` would restore the state and re-hang it on
the next start.

All of the above is the fallback reading (`still_running` / `running_ids`),
for a child the parent's transcript does not name. For the rest the parent's
transcript is the authority (`BackgroundSpawns`, `helpers_out`), and the row
and the card rung both ask it.

The cost, stated plainly: a session whose helper, or whose helper's own
command, is still running has a plain-prose ask held back, at most
`background_watch.PARK_MAX_SECONDS` (four hours while that command is seen
working, and never past ninety minutes for a turn that asked). That is the price of not raising a card
every time an agent delegates. `docs/session-state-contract.md`, *Parked
turns*, holds the rules.
"""

from __future__ import annotations

import json
import os
import re
import stat as stat_mod
import threading
import time
from pathlib import Path
from typing import Iterable, Mapping, Optional, Union

from . import background_watch
from . import session_stats

# A subagent transcript untouched for this long stops holding its parent.
# Over any single tool call an agent makes (a full `pytest` run in this repo
# is ~7 minutes and writes nothing while it runs), under the 30-minute ceiling
# `SUBAGENT_PARK_MAX_SECONDS` puts on the live set.
STALE_SECONDS = 15 * 60

# How far past its own stop hook a transcript must have been written for its
# child to count as still running. The measured gap is 1s to 7s wide with
# nothing in it (see the module docstring), so this is not a tuned threshold;
# it is the middle of an empty band. Erring low costs a suppressed card, erring
# high costs a delayed one, and low is the direction that tells the person.
WROTE_AFTER_STOP_SECONDS = 2.0

# The one marker that never appears mid-run. Matched on the raw bytes of the
# last record: a JSON parse of a half-written line raises, and the answer to
# "has it ended?" for a line nobody can read is no. Whitespace is permitted
# because JSON permits it — a marker that only matches one encoder is one that
# will quietly stop matching. An **early release**, never the test: 42% of
# finished children write no such line.
END_MARKER = re.compile(rb'"stop_reason"\s*:\s*"end_turn"')

# The other ending, and it is not rare: a child stopped by the person writes
# no `end_turn` at all, finishing on a `user` record carrying this sentence.
INTERRUPT_MARKER = re.compile(rb'"\[Request interrupted')

# How much of the tail to read. Generous, because one assistant record is not
# small — a thinking block carries a signature of several kilobytes. Read by
# two callers at two rates: the park rung (`running_ids`) reads it fresh once
# per card decision, per pending child; the enrich pass
# (`BackgroundSpawns.running`) looks on every push, but reads it again only
# when the child's file changed since its last look (`_tail_unless_same`).
TAIL_BYTES = 256 * 1024


def transcript_for(transcript_path: str, agent_id: str) -> Optional[Path]:
    """Where the harness keeps `agent_id`'s own transcript, or None.

    **Composed from the session's own `transcript_path`, never re-derived
    from its cwd.** The obvious `cwd.replace("/", "-")` is wrong and wrong
    silently: Claude Code mangles `.` to `-` as well, so
    `/Users/me/.dark-army` lives under `-Users-me--dark-army`, and
    every project with a dot in its path would resolve to a directory that
    does not exist — a rung that reads "no children running" for ever and is
    indistinguishable from one that is working. The hook carries the real
    string; `session_stats._subagents_dir` is the seam that already turns it
    into this directory, and it is reused rather than copied.
    """
    if not transcript_path or not agent_id:
        return None
    # Both arrive from a hook payload, which authenticates nothing. A NUL is
    # refused here rather than caught below because it is not a path at all:
    # `stat()` raises `ValueError` on one, which is not an `OSError`.
    if "\x00" in transcript_path or "\x00" in agent_id:
        return None
    if agent_id in (".", "..") or "/" in agent_id or "\\" in agent_id:
        return None
    parent = session_stats._subagents_dir(transcript_path)
    if parent is None:
        return None
    return parent / f"agent-{agent_id}.jsonl"


def ask_call(transcript_path: str, agent_id: str, tool: str,
             words: Optional[str], call_id: str, taken,
             words_of, asked_at: float = 0.0) -> "tuple[str, str]":
    """Whether the call a helper asked permission for is still waiting on its
    result, in the helper's own record: `(open | closed | unknown, call id)`.

    With `call_id` the answer is about that call alone. Without one it is the
    newest open call of `tool` whose input reads as `words` (`words_of`) and
    that no other ask has `taken`; with `words` None, the newest open call of
    any tool. A file that cannot be read, or holds no such call yet, is
    `unknown`: the record may lag the ask.

    `asked_at` widens the read to reach back past the ask, however old: a call
    outside the window would look answered."""
    child = transcript_for(transcript_path, agent_id)
    if child is None:
        return "unknown", call_id
    # The call may have queued behind a slow sibling before it asked.
    ceiling = (max(0.0, time.time() - asked_at)
               + background_watch.PARK_MAX_SECONDS if asked_at else None)
    calls = background_watch._open_calls(str(child), ceiling, helper=True)
    if calls is None:
        return "unknown", call_id
    if call_id:
        return ("open" if call_id in calls else "closed"), call_id
    for found, (_at, block) in reversed(list(calls.items())):
        if found in taken:
            continue
        if words is None or (block.get("name") == tool
                             and words_of(block.get("input")) == words):
            return "open", found
    return "unknown", ""


def call_input(transcript_path: str, agent_id: str, call_id: str,
               asked_at: float = 0.0) -> Optional[dict]:
    """The input of a helper's still-open call, out of its own record, or
    None. For an ask listed again after a restart, whose words were never
    saved. Same read and same reach as `ask_call`."""
    child = transcript_for(transcript_path, agent_id)
    if child is None:
        return None
    ceiling = (max(0.0, time.time() - asked_at)
               + background_watch.PARK_MAX_SECONDS if asked_at else None)
    calls = background_watch._open_calls(str(child), ceiling, helper=True)
    found = (calls or {}).get(call_id)
    value = found[1].get("input") if found else None
    return value if isinstance(value, dict) else None


def _read_tail(fd: int, st: os.stat_result) -> Optional[bytes]:
    """The last non-blank line within `TAIL_BYTES` of the open regular file
    `fd`, or None. Shared by `_tail` and `_tail_unless_same` so the two
    readings cannot drift; raises what `os.lseek` / `os.read` raise."""
    if st.st_size > TAIL_BYTES:
        os.lseek(fd, -TAIL_BYTES, os.SEEK_END)
    chunks = []
    remaining = TAIL_BYTES
    while remaining > 0:
        block = os.read(fd, remaining)
        if not block:
            break
        chunks.append(block)
        remaining -= len(block)
    tail = b"".join(chunks)
    lines = [line for line in tail.split(b"\n") if line.strip()]
    if not lines:
        return None
    return lines[-1]


def _tail(path: Path) -> Optional[tuple]:
    """`(st, last non-blank line)` for a regular file, or None.

    The open is `O_RDONLY | O_NONBLOCK` and the file type is checked on the
    **descriptor**, not with a prior `stat`: the name was chosen by a hook
    payload, a FIFO there blocks `open()` indefinitely on the asyncio loop,
    and a `stat`-then-open would be a check/use gap besides. A character
    device is refused for the same reason — `/dev/zero` reports `st_size` 0,
    so the tail seek would never fire and the read would never end.
    """
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        st = os.fstat(fd)
        if not stat_mod.S_ISREG(st.st_mode):
            return None
        last = _read_tail(fd, st)
    except (OSError, ValueError):
        return None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if last is None:
        return None
    return st, last


def _tail_unless_same(path: Path, prior: Optional[tuple]) -> Optional[tuple]:
    """`(st, last non-blank line or None, key)` for a regular file, or None.

    `_tail` for a caller that looks often: `prior` is the `(key, last)` this
    function handed back on the previous look, and when the file's identity,
    size and mtime still equal `key` the remembered `last` is returned with
    the **fresh** `st` and nothing is read. The memo is consulted only after
    the same `O_NONBLOCK` open and the same regular-file test on the
    **descriptor** as `_tail`, so a FIFO or device swapped in at the name is
    refused on every look, never waved through on a remembered answer.

    `last` may be None (a file with no non-blank line yet); the caller treats
    that as `_tail`'s None for display while still remembering the key. The
    park rung keeps `_tail`: its reading must be fresh at every Stop.
    """
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        st = os.fstat(fd)
        if not stat_mod.S_ISREG(st.st_mode):
            return None
        key = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
        if prior is not None and prior[0] == key:
            return st, prior[1], key
        return st, _read_tail(fd, st), key
    except (OSError, ValueError):
        return None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def still_running(path: Optional[Path], since: Optional[float] = None,
                  now: Optional[float] = None) -> Optional[float]:
    """The child's transcript mtime when it is still writing, else None.

    `since` is the last moment we know the file had **not** moved past — its
    `SubagentStop` hook the first time, and the mtime this function itself
    returned on every look after that. That re-stamping is what keeps the
    reading a liveness test rather than a latch: "has it written past its
    stop hook" is true for ever once it is true, so a child that wrote for
    two minutes and then finished would have gone on holding its parent
    until `STALE_SECONDS`, which is the very bug this module exists to fix,
    moved to the other end of the run. Asking "has it written since I last
    looked" releases the parent on the next card decision instead.

    The mtime is returned rather than a bool so the caller can store it
    without a second `stat`, and because an mtime is always truthy there is
    no truth-value trap in reading the result as a yes/no.

    `since` None keeps the freshness-only reading, for a pending id with no
    stop time behind it.

    The cost of the re-stamp, stated: two card decisions less than
    `WROTE_AFTER_STOP_SECONDS` apart release a child that is genuinely
    running. That is the fail-open direction — the person is told about an
    ask that is real. Card decisions come from hooks, which may be minutes
    apart or never: the `idle_prompt` Notification does not reliably fire
    for a parked session, so the daemon asks again on its own tick, and with
    `since` None there, so that the ten-second cadence cannot release a
    child that is merely silent (`BobDaemon._recheck_parked_turns`).
    """
    if path is None:
        return None
    got = _tail(path)
    if got is None:
        return None
    st, last = got
    if (now or time.time()) - st.st_mtime > STALE_SECONDS:
        return None
    if since is not None and st.st_mtime <= since + WROTE_AFTER_STOP_SECONDS:
        return None
    if (END_MARKER.search(last) is not None
            or INTERRUPT_MARKER.search(last) is not None):
        return None
    return st.st_mtime


def running_ids(transcript_path: str,
                agent_ids: Union[Mapping[str, float], Iterable[str]],
                now: Optional[float] = None) -> "dict[str, float]":
    """Which of `agent_ids` are still writing, `{id: mtime just observed}`.

    Order preserved, deduped. The values are what the caller stores back as
    the next `since`, so the next look asks for movement since this one.

    Takes the pending mapping `{agent_id: last known quiet-until}` the daemon
    keeps, or a bare iterable of ids for a state with no times behind it.
    """
    stops: Mapping[str, float] = (
        agent_ids if isinstance(agent_ids, Mapping) else {})
    seen: set = set()
    out: "dict[str, float]" = {}
    for agent_id in agent_ids:
        if agent_id in seen:
            continue
        seen.add(agent_id)
        since = stops.get(agent_id)
        if not isinstance(since, (int, float)):
            since = None
        mtime = still_running(transcript_for(transcript_path, agent_id),
                              since, now)
        if mtime is not None:
            out[agent_id] = mtime
    return out


# ---------------------------------------------------------------------------
# Background helpers on screen
#
# The live set a session carries is fed by `SubagentStart` / `SubagentStop`,
# and for a background `Agent(...)` both lie: the stop fires when the
# spawning turn ends, and the next prompt clears whatever survived. So a
# chat that delegated three builders and was then asked "how is it going"
# drew no helper rows at all while all three were writing (5 Dec 2026).
#
# The parent's own transcript says both halves plainly, and this reads them:
# the harness's `tool_result` for an async spawn carries
# `toolUseResult.status == "async_launched"` with the child's `agentId`, and
# the child's return arrives as a `<task-notification>` whose `<task-id>` is
# that same id. Launched minus notified is what is still out; the child's own
# transcript says whether it is still out (`BackgroundSpawns.running`). The
# row and the card rungs ask the same reader, so the two cannot disagree.
# Failure means "not out": neither drawn nor holding a card back.
#
# Read incrementally: the enrich pass runs on every snapshot, and a working
# parent's transcript grows every second, so each look reads only the bytes
# appended since the last one, from a starting window of `SPAWN_WINDOW_BYTES`.

ASYNC_LAUNCHED = b"async_launched"
RESUMED = b"resumedAgentId"
NOTIFIED_ID = re.compile(rb"<task-id>([A-Za-z0-9_-]+)</task-id>")
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SPAWN_WINDOW_BYTES = 4 * 1024 * 1024
# A launch is forgotten after this long whatever the files say.
SPAWN_MAX_SECONDS = 6 * 60 * 60
# Bound on how many unanswered launches one session keeps.
MAX_PENDING_SPAWNS = 64
# A notification is not always the child's return. When a helper ends its own
# turn with background shells of its own still out (a long `pytest`), the
# harness sends an *interim* `<task-notification>` — `completed`, with a note
# that it is waiting on that work and that the same task-id notifies again
# when it resumes (Claude Code 2.1.337, 6 Dec 2026). Its transcript ends on
# `end_turn` and goes quiet for as long as the shells run. Read as an ending,
# it dropped both of a card run's re-verify helpers off the chat while they
# waited on their tests. Such a child is *parked*: kept until a notification
# without this note arrives, whatever its transcript's last record says.
NOTIFICATION_OPEN = b"<task-notification>"
PARKED_NOTE = re.compile(
    rb"stopped with background work of its own still running"
    rb"|is waiting on its own background work")
# A child's transcript is silent while its own command runs, so the
# fifteen-minute staleness test cannot apply; this longer one still lets a
# child that died parked go.
PARKED_STALE_SECONDS = 2 * 60 * 60
# How long after a child's own commands have all ended it still counts as out:
# the gap in which the harness resumes it.
PARKED_SETTLE_SECONDS = 60
# Windows one card decision will read to reach the end of the parent.
CATCH_UP_WINDOWS = 16
# Bound on the launched or resumed ids one session remembers naming.
MAX_NAMED_SPAWNS = 512


def _async_launch(line: bytes) -> "Optional[tuple]":
    """`(child id, record time)` for the child the harness itself reported
    setting to work on this record: the `agentId` of an async spawn, or the
    `resumedAgentId` of a finished one woken by `SendMessage` (which carries no
    `status`). Else None; a record that will not parse reports nothing."""
    try:
        record = json.loads(line)
    except ValueError:
        return None
    if not isinstance(record, dict) or record.get("type") != "user":
        return None
    result = record.get("toolUseResult")
    if not isinstance(result, dict):
        return None
    aid = result.get("resumedAgentId")
    if not aid and result.get("status") == "async_launched":
        aid = result.get("agentId")
    if isinstance(aid, str) and SAFE_ID.match(aid):
        return aid, background_watch._stamp(record)
    return None


def _delivery(line: bytes) -> "Optional[tuple]":
    """`(text, record time)` when this record *delivers* a notification: a
    `queue-operation` `enqueue`, a `user` record that opens with the
    envelope, or a `queued_command` attachment (all a forked history holds).
    A `remove`, a reminder, a request blob, a tool result and an assistant
    record only quote one, and quoting is not coming back (28 Dec 2026: a
    helper woken 14 seconds after it finished was dropped by the queue's
    `remove` of its old note)."""
    try:
        record = json.loads(line)
    except ValueError:
        return None
    if not isinstance(record, dict):
        return None
    kind = record.get("type")
    text = None
    if kind == "queue-operation" and record.get("operation") == "enqueue":
        text = record.get("content")
    elif kind == "user":
        message = record.get("message")
        text = message.get("content") if isinstance(message, dict) else None
    elif kind == "attachment":
        attachment = record.get("attachment")
        if (isinstance(attachment, dict)
                and attachment.get("type") == "queued_command"):
            text = attachment.get("prompt")
    if isinstance(text, list):
        text = next((part.get("text") for part in text
                     if isinstance(part, dict) and part.get("type") == "text"),
                    None)
    if not isinstance(text, str) or not text.lstrip().startswith(
            NOTIFICATION_OPEN.decode()):
        return None
    return text, background_watch._stamp(record)


def _settle(line: bytes, pending: "dict[str, float]", parked: set,
            since: dict, returned: dict, named: set, now: float) -> None:
    """Apply every notification this record delivers, in order.

    A return ends a child only when it is not older than the launch or resume
    it would end (either time unknown: it ends, towards telling the person).
    A note carrying `PARKED_NOTE` parks a child still out, and brings back one
    already returned only when the note is newer than that return."""
    got = _delivery(line)
    if got is None:
        return
    text, at = got
    for block in text.encode("utf-8", "replace").split(NOTIFICATION_OPEN)[1:]:
        m = NOTIFIED_ID.search(block)
        if m is None:
            continue
        aid = m.group(1).decode("ascii", "replace")
        if PARKED_NOTE.search(block) is not None:
            if aid in pending:
                parked.add(aid)
            elif (at is not None and aid in returned
                    and at > returned[aid]
                    and len(pending) < MAX_PENDING_SPAWNS):
                pending[aid] = now
                since[aid] = at
                parked.add(aid)
            continue
        if at is not None and aid in named:
            returned[aid] = max(at, returned.get(aid, at))
        started = since.get(aid)
        if aid in pending and (at is None or started is None or at >= started):
            pending.pop(aid)
            parked.discard(aid)


class BackgroundSpawns:
    """Per-transcript reader of a parent's unanswered async spawns and
    resumes.

    `{transcript path: [offset read to, {agent_id: first seen},
    {agent_ids parked on their own background work},
    {every agent_id seen launched}, {agent_id: its launch or resume record's
    time}, {agent_id: its last return's time}]}`. One instance lives on the daemon and
    is asked from two threads — the enrich pass on the executor and the card
    decision on the loop — so every public call takes `_lock`, over one
    transcript at a time and never across an `await`.

    `_tails` is `{transcript path: {agent_id: (key, last line, launches)}}`,
    each pending child's last reading, so a child whose file has not changed
    since the previous look is not read again (`_tail_unless_same`).
    `launches` is `background_watch.launched` over that child, filled only
    once its turn has ended; the output files it names are checked afresh at
    every look. The memo holds only the children seen on the latest look and
    is dropped with the transcript by `keep_only`.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen: "dict[str, list]" = {}
        self._tails: "dict[str, dict[str, tuple]]" = {}

    def _advance(self, transcript_path: str, now: float) -> "dict[str, float]":
        fd = None
        try:
            fd = os.open(transcript_path, os.O_RDONLY | os.O_NONBLOCK)
            st = os.fstat(fd)
            if not stat_mod.S_ISREG(st.st_mode):
                self._seen.pop(transcript_path, None)
                return {}
            got = self._seen.get(transcript_path)
            if got is None or st.st_size < got[0]:
                got = [max(0, st.st_size - SPAWN_WINDOW_BYTES), {}, set(),
                       set(), {}, {}]
                self._seen[transcript_path] = got
            offset, pending, parked, named, since, returned = got
            if st.st_size > offset:
                os.lseek(fd, offset, os.SEEK_SET)
                want = min(st.st_size - offset, SPAWN_WINDOW_BYTES)
                chunks = []
                while want > 0:
                    block = os.read(fd, want)
                    if not block:
                        break
                    chunks.append(block)
                    want -= len(block)
                data = b"".join(chunks)
                # Only whole lines are consumed; a half-written record is
                # read again, complete, on the next look.
                cut = data.rfind(b"\n")
                if cut >= 0:
                    for line in data[:cut].split(b"\n"):
                        if ASYNC_LAUNCHED in line or RESUMED in line:
                            launched = _async_launch(line)
                            aid = launched[0] if launched else None
                            if aid and (aid in pending
                                        or len(pending) < MAX_PENDING_SPAWNS):
                                # A resume starts a fresh stretch of work:
                                # new clock, not parked.
                                pending[aid] = now
                                since[aid] = launched[1]
                                parked.discard(aid)
                                if len(named) < MAX_NAMED_SPAWNS:
                                    named.add(aid)
                        if b"task-id>" in line:
                            _settle(line, pending, parked, since, returned,
                                    named, now)
                    got[0] = offset + cut + 1
                elif len(data) == SPAWN_WINDOW_BYTES:
                    # One record longer than the whole window (a pasted
                    # screenshot, a huge tool result): step past it, or every
                    # look re-reads the same window and nothing after it is
                    # ever seen. The record's tail is read as a partial line
                    # next time, as the first window's head already is.
                    got[0] = offset + len(data)
            for aid, at in list(pending.items()):
                if now - at > SPAWN_MAX_SECONDS:
                    pending.pop(aid, None)
                    parked.discard(aid)
            return pending
        except (OSError, ValueError):
            return {}
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def running(self, transcript_path: str, now: Optional[float] = None,
                catch_up: bool = False, moving=None) -> "list[str]":
        """The async children of this transcript still out, in launch order.
        Empty for anything but a Claude Code transcript.

        `catch_up` reads on until the parent stops yielding more (at most
        `CATCH_UP_WINDOWS`), so a card decision never judges a half-read
        parent; the enrich pass reads one window per look."""
        if not transcript_path or "\x00" in transcript_path:
            return []
        now = time.time() if now is None else now
        with self._lock:
            return self._running(transcript_path, now, catch_up, moving)

    def pending(self, transcript_path: str) -> "list[str]":
        """The children this parent has not had back, out or not."""
        with self._lock:
            seen = self._seen.get(transcript_path)
            return list(seen[1]) if seen else []

    def returned(self, transcript_path: str, agent_id: str,
                 since: float) -> bool:
        """Whether the parent recorded this child's return later than
        `since`. A note that it is parked is no return, and silence proves
        nothing."""
        if not transcript_path or "\x00" in transcript_path:
            return False
        now = time.time()
        with self._lock:
            for _ in range(CATCH_UP_WINDOWS):
                before = (self._seen.get(transcript_path) or [None])[0]
                self._advance(transcript_path, now)
                if (self._seen.get(transcript_path) or [None])[0] == before:
                    break
            seen = self._seen.get(transcript_path)
            at = seen[5].get(agent_id) if seen else None
        return at is not None and at > since

    def names(self, transcript_path: str) -> "set[str]":
        """Every child this parent's transcript has been seen to launch,
        returned or not: for those the transcript is the authority."""
        with self._lock:
            seen = self._seen.get(transcript_path)
            return set(seen[3]) if seen else set()

    def _running(self, transcript_path: str, now: float,
                 catch_up: bool, moving=None) -> "list[str]":
        out: "list[str]" = []
        memo = self._tails.get(transcript_path) or {}
        fresh: "dict[str, tuple]" = {}
        pending = self._advance(transcript_path, now)
        if catch_up:
            for _ in range(CATCH_UP_WINDOWS - 1):
                seen = self._seen.get(transcript_path)
                offset = seen[0] if seen else None
                pending = self._advance(transcript_path, now)
                seen = self._seen.get(transcript_path)
                if (seen[0] if seen else None) == offset:
                    break
        seen = self._seen.get(transcript_path)
        parked = seen[2] if seen else set()
        for aid in pending:
            child = transcript_for(transcript_path, aid) or Path("/nonexistent")
            prior = memo.get(aid)
            got = _tail_unless_same(child, prior)
            if got is None:
                # Refused or unreadable: no memo, so a regular file later put
                # at that name is read whole.
                continue
            st, last, key = got
            launches = (prior[2] if prior is not None and prior[0] == key
                        else None)
            fresh[aid] = (key, last, launches)
            if last is None:
                continue
            # Judged on the fresh `st` every look, never the memo's: a child
            # that stopped writing must still age out. First match wins.
            quiet = now - st.st_mtime
            if INTERRUPT_MARKER.search(last) is not None:
                continue
            if END_MARKER.search(last) is None:
                # Mid-turn: silence inside one command does not release it.
                if quiet <= STALE_SECONDS:
                    out.append(aid)
                continue
            if launches is None:
                launches = background_watch.launched(str(child), moving)
                fresh[aid] = (key, last, launches)
            running, saw_any, newest = background_watch.judge_launches(
                launches, now, moving)
            if running:
                # Its turn ended while its own command runs on. A command seen
                # working stretches the two hours to four.
                if quiet <= PARKED_STALE_SECONDS or (
                        moving is not None
                        and quiet <= background_watch.LINE_PARK_MAX_SECONDS
                        and any(moving(task) for task in running)):
                    out.append(aid)
            elif saw_any:
                # The command is over; the harness is about to resume it.
                if now - max(st.st_mtime, newest or 0.0) <= PARKED_SETTLE_SECONDS:
                    out.append(aid)
            elif aid in parked and quiet <= STALE_SECONDS:
                out.append(aid)
        if fresh:
            self._tails[transcript_path] = fresh
        else:
            self._tails.pop(transcript_path, None)
        return out

    def keep_only(self, transcript_paths: Iterable[str]) -> None:
        """Forget every transcript not in `transcript_paths`."""
        keep = set(transcript_paths)
        with self._lock:
            for path in list(self._seen):
                if path not in keep:
                    del self._seen[path]
            for path in list(self._tails):
                if path not in keep:
                    del self._tails[path]


def helpers_out(live: Iterable[str], stamped_at: Optional[float],
                transcript_path: str, spawns: BackgroundSpawns,
                now: Optional[float] = None, catch_up: bool = False,
                *, park_max: float, moving=None) -> "list[str]":
    """The one answer to "which of this Claude session's helpers are out",
    asked by the row and by the card rung alike.

    The hook-fed live set while its clock (`stamped_at`) is within `park_max`
    or it has no stamp; past that, only live ids whose own transcript still
    reads as mid-turn. Then the children the parent's transcript has not had
    back (`BackgroundSpawns`)."""
    now = time.time() if now is None else now
    held = (not isinstance(stamped_at, (int, float))
            or now - stamped_at <= park_max)
    out = [aid for aid in live
           if held or still_running(transcript_for(transcript_path, aid),
                                    None, now) is not None]
    listed = set(out)
    out.extend(aid for aid in spawns.running(transcript_path, now, catch_up,
                                             moving)
               if aid not in listed)
    return out
