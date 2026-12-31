"""Whether a session's background shell tasks are still running.

**A Stop hook is not a promise the session is waiting on you.** Claude Code's
`Bash` tool takes `run_in_background`: the command is detached, the tool
returns at once with *"Command running in background with ID: … Output is
being written to: …"*, and the harness **ends the turn** — the Stop hook
fires, the transcript goes quiet — then re-invokes the session by itself when
the command exits, delivering a `<task-notification>` as the next user
record. Nobody is asked anything in between.

`subagent_watch` is the same story for an async `Agent(...)`, and this module
is its sibling for the shell: the parent's own transcript says what it
launched, and the task's output file says whether it has come back.

Measured 20 Sep 2026 over this machine's 759 Claude Code transcripts: of
2,038 Stops, **399 (20%) ended with a background task still pending**, and
the 133 resumptions that could be matched to their notification took a
median of 116s and a p90 of 513s — every one of those a "Waiting for input"
Dark Army raised about a session that was waiting on `gh run watch`. The run that
prompted this sat under *Needs you* for two and a half minutes watching four
CI runs.

The reading, in two halves:

* **What is pending** comes from the transcript's tail: every `tool_result`
  announcing a background launch, minus every later user record carrying that
  task's `<task-id>` — the notification is the resumption, so a task whose
  notification has landed is not pending whatever its file says.
* **Whether it has finished** comes from the output file the launch named.
  The harness appends `[exited with code N]` when the command ends; of the
  Bash outputs still on disk here, every finished one carried it. A file
  with the marker is finished; a file without it, and not too old, is still
  running.

Three bounds, all deliberate:

* **`PARK_MAX_SECONDS` is a ceiling on being wrong.** Over the longest thing a
  person here waits on in the background (a TestFlight archive, up to 45
  minutes), under the overnight outlier in the measurement. A task past it
  no longer holds its session, marker or not. Two exceptions, on proof: a
  command `command_life` sees working (`moving`), and a tool call still open
  while the session's own run is in the test line (`suite_line`), both up to
  `LINE_PARK_MAX_SECONDS`.
* **Failure means "not running".** An unreadable, missing, oddly named or
  not-a-regular-file output returns nothing, because a hit here *suppresses*
  a card a person would otherwise be shown. This fails open, towards telling
  them. A launch record whose timestamp cannot be read is treated the same
  way: no age means no proof.
* **Claude Code only, and by shape rather than by name.** Grok and Codex end
  no turn on pending work — their journals carry neither the launch sentence
  nor the notification — so they never park on this rung.

**The output path is a string the transcript chose**, and the transcript is
written by a process outside Dark Army, so the open is `subagent_watch._tail`'s:
`O_NONBLOCK` and a regular-file test on the descriptor, never a `stat` first.
The name is also required to be `<tasks dir>/<task id>.output` with the id
the launch announced — the one shape the harness writes — so a transcript
cannot point this reader at an arbitrary file.

The cost, stated plainly: a session whose background command is genuinely
running has its next Stop held back, and a command that hangs holds it for
`PARK_MAX_SECONDS`. Both are the price of not raising a card every time an
agent waits on its own shell.
"""

from __future__ import annotations

import json
import os
import re
import stat as stat_mod
import time
from datetime import datetime
from typing import Optional

# A background task older than this no longer holds its session. Over a
# TestFlight archive (up to 45 minutes of `gh run watch`), under the
# overnight outlier in the measurement above.
# And over a run that waited its hour in the test line and then ran its half
# hour (`tools/suite_lock.py`): 31 of 1,506 runs passed the hour, none 75 min.
PARK_MAX_SECONDS = 90 * 60
# An open call's ceiling while its run is proven to be in the test line: one
# command stood in it twice and was 1 h 52 min old and at work (26 Dec 2026).
LINE_PARK_MAX_SECONDS = 4 * 60 * 60

# The two sentences the harness writes. A launch is read only off a
# `tool_result` block whose text *begins* with the sentence — the harness's
# own reply — so a session that quotes another's launch (a transcript grep,
# a pasted log) announces nothing. The id is the harness's short token; the
# path runs to whitespace, minus the sentence's full stop.
LAUNCH = re.compile(
    r"Command running in background with ID: ([A-Za-z0-9_-]+)\. "
    r"Output is being written to: (\S+?)\.?(?:\s|$)")
# The other two ways the harness puts a running `Bash` in the background,
# both measured 6 Dec 2026 on Claude Code 2.1.337 (72 of them in this
# machine's transcripts): a foreground command that outlives its timeout —
# "Command did not complete within its 600s timeout and was moved to the
# background (ID: …). Output is being written to: …" — and one moved so a
# message could reach the session ("Command was moved to the background
# (ID: …) so that a message … it was not interrupted. Output is being
# written to: …"). Missing them left a ten-minute test run looking
# finished. The timed-out sentence follows whatever the command had
# printed, so it is not always at the start of the block: a match off the
# start counts only when the record's own `toolUseResult.backgroundTaskId`
# — the harness's structured field, not text a command could print — names
# the same task.
MOVED = re.compile(
    r"Command (?:did not complete within its \d+s timeout and was|was) "
    r"moved to the background \(ID: ([A-Za-z0-9_-]+)\)[^\n]*?\. "
    r"Output is being written to: (\S+?)\.?(?:\s|$)")
NOTIFIED = re.compile(rb"<task-id>([A-Za-z0-9_-]+)</task-id>")

# The harness's own closing line on a finished task's output.
EXIT_MARKER = b"[exited with code"

# How much of the transcript the first read takes, and how far it may grow.
# The launch is not always close to the Stop it parks: a model call writes an
# `api-request-shape` record of about 66 KB and the prompt after a compaction
# an `attachment` of about 98 KB, so a launch a few calls back sits past
# 512 KiB (22 Dec 2026). `_read_window` doubles until it reaches records older
# than `PARK_MAX_SECONDS`, or this cap.
TAIL_BYTES = 512 * 1024
TAIL_MAX_BYTES = 8 * 1024 * 1024
# How much of an output file to read for its marker.
OUTPUT_TAIL_BYTES = 4 * 1024


def _read_tail(path, limit: int) -> Optional[bytes]:
    """The last `limit` bytes of a regular file, or None.

    Opened `O_RDONLY | O_NONBLOCK` and typed on the descriptor: a FIFO at
    that name would otherwise block the daemon's loop for ever, and a
    character device reports a size the seek would never fire on.
    """
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        st = os.fstat(fd)
        if not stat_mod.S_ISREG(st.st_mode):
            return None
        if st.st_size > limit:
            os.lseek(fd, -limit, os.SEEK_END)
        chunks = []
        remaining = limit
        while remaining > 0:
            block = os.read(fd, remaining)
            if not block:
                break
            chunks.append(block)
            remaining -= len(block)
        return b"".join(chunks)
    except (OSError, ValueError):
        return None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _read_window(path, now: Optional[float] = None,
                 ceiling: Optional[float] = None) -> Optional[bytes]:
    """The transcript's tail, wide enough to hold every record of the last
    `ceiling` seconds (`PARK_MAX_SECONDS` unless given), or None.

    Reads `TAIL_BYTES`, then doubles while the file is longer than the window,
    the window is under `TAIL_MAX_BYTES` and the first complete record is
    newer than that ceiling (or carries no timestamp). The partial first line
    of a read that did not start at the file's beginning is dropped.
    `_read_tail`'s open and file-type rules.
    """
    cutoff = (now or time.time()) - (ceiling or PARK_MAX_SECONDS)
    limit = TAIL_BYTES
    while True:
        data = _read_tail(path, limit + 1)
        if data is None:
            return None
        # One byte more than the window: a longer read says the file goes on,
        # and keeps a first line that starts exactly at the boundary.
        if len(data) <= limit:
            return data
        data = data.partition(b"\n")[2]
        if limit >= TAIL_MAX_BYTES:
            return data
        at = None
        try:
            record = json.loads(data.partition(b"\n")[0])
            at = _stamp(record) if isinstance(record, dict) else None
        except ValueError:
            pass
        if at is not None and at <= cutoff:
            return data
        limit = min(limit * 2, TAIL_MAX_BYTES)


def output_path(task_id: str, claimed: str) -> Optional[str]:
    """`claimed` when it is the one shape the harness writes, else None.

    `<something>/tasks/<task_id>.output`, absolute, no NUL, no traversal:
    the transcript is not Dark Army's file, and a reader that opened whatever it
    named would be a reader that could be pointed at anything.
    """
    if not task_id or not claimed or "\x00" in claimed:
        return None
    if not os.path.isabs(claimed):
        return None
    parts = claimed.split("/")
    if ".." in parts or "." in parts[1:]:
        return None
    if len(parts) < 3 or parts[-2] != "tasks":
        return None
    if parts[-1] != f"{task_id}.output":
        return None
    return claimed


def _stamp(record: dict) -> Optional[float]:
    """The record's own `timestamp`, as epoch seconds, or None."""
    stamp = record.get("timestamp")
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _result_texts(record: dict):
    """The text of every `tool_result` block on a user record."""
    if record.get("type") != "user":
        return
    content = (record.get("message") or {}).get("content")
    if not isinstance(content, list):
        return
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        inner = block.get("content")
        if isinstance(inner, str):
            yield inner
        elif isinstance(inner, list):
            for part in inner:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    yield part["text"]


def _launches(line: bytes):
    """`(task_id, claimed path, launch time)` for each launch the harness
    itself announced on this record; a line that will not parse is none."""
    try:
        record = json.loads(line)
    except ValueError:
        return
    if not isinstance(record, dict):
        return
    at = _stamp(record)
    structured = record.get("toolUseResult")
    stated = (str(structured.get("backgroundTaskId") or "")
              if isinstance(structured, dict) else "")
    for text in _result_texts(record):
        m = LAUNCH.match(text)
        if m:
            yield m.group(1), m.group(2), at
            continue
        for m in MOVED.finditer(text):
            if m.start() == 0 or m.group(1) == stated:
                yield m.group(1), m.group(2), at
                break


#: The public name of `_launches`, for the check-time reader (`tool_trail`).
launches = _launches


def launched(transcript_path: str, moving=None
             ) -> "dict[str, tuple[str, Optional[float]]]":
    """Every background launch in the transcript's tail that has not been
    notified back: `{task_id: (claimed output path, launch time)}`.

    Order of launch preserved. A task whose `<task-id>` appears in a later
    record is dropped — its notification is the resumption. `moving.wide`
    reads far enough back to see a command `command_life` saw working.
    """
    if not transcript_path or "\x00" in transcript_path:
        return {}
    tail = _read_window(transcript_path, ceiling=(
        LINE_PARK_MAX_SECONDS if getattr(moving, "wide", False) else None))
    if not tail:
        return {}
    out: "dict[str, tuple[str, Optional[float]]]" = {}
    for line in tail.split(b"\n"):
        if b"in background" in line or b"to the background" in line:
            for task_id, path, at in _launches(line):
                out[task_id] = (path, at)
        if b"task-id>" in line:
            for m in NOTIFIED.finditer(line):
                out.pop(m.group(1).decode("ascii", "replace"), None)
    return out


def still_running(task_id: str, claimed: str, launched_at: Optional[float],
                  now: Optional[float] = None, moving=None) -> bool:
    """Whether the task the transcript announced is still running.

    True only where every proof lines up: a launch time inside
    `PARK_MAX_SECONDS`, an output file at the one name the harness writes,
    and no exit marker on its tail. Everything else is "not running".

    With `moving(task_id)`, a launch past `PARK_MAX_SECONDS` still counts
    while that says the command is working, never past
    `LINE_PARK_MAX_SECONDS`.
    """
    if launched_at is None:
        return False
    age = (now or time.time()) - launched_at
    if age > PARK_MAX_SECONDS and (
            moving is None or age > LINE_PARK_MAX_SECONDS
            or not moving(task_id)):
        return False
    path = output_path(task_id, claimed)
    if path is None:
        return False
    tail = _read_tail(path, OUTPUT_TAIL_BYTES)
    if tail is None:
        return False
    return EXIT_MARKER not in tail


def running_tasks(transcript_path: str, now: Optional[float] = None,
                  moving=None) -> "list[str]":
    """The ids of this session's background tasks still running, in launch
    order — empty for anything that is not a Claude Code transcript."""
    return [
        task_id
        for task_id, (claimed, at) in launched(transcript_path, moving).items()
        if still_running(task_id, claimed, at, now, moving)
    ]


def _open_calls(transcript_path: str, ceiling: Optional[float] = None,
                helper: bool = False) -> "Optional[dict[str, tuple]]":
    """`{tool id: (when, tool_use block)}` for every call in the transcript's
    tail still waiting on its result (`open_tool_call`'s rules).

    With `helper` the file is a helper's own, whose records are all sidechain
    ones, and an unreadable or empty file is None: it must not look like a
    file with no open call."""
    unread = None if helper else {}
    if not transcript_path or "\x00" in transcript_path:
        return unread
    tail = _read_window(transcript_path, ceiling=ceiling)
    if not tail:
        return unread
    open_calls: "dict[str, tuple]" = {}
    for line in tail.split(b"\n"):
        if b"tool_use" not in line and b'"user"' not in line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or record.get("isMeta") \
                or (record.get("isSidechain") and not helper):
            continue
        kind = record.get("type")
        content = (record.get("message") or {}).get("content")
        if kind == "assistant" and isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_use" \
                        and isinstance(block.get("id"), str):
                    open_calls[block["id"]] = (_stamp(record), block)
        elif kind == "user":
            answered = [b.get("tool_use_id") for b in content
                        if isinstance(b, dict)
                        and b.get("type") == "tool_result"] \
                if isinstance(content, list) else []
            if not answered:
                open_calls.clear()
            for tid in answered:
                open_calls.pop(tid, None)
    return open_calls


def judge_launches(launches: "dict[str, tuple[str, Optional[float]]]",
                   now: Optional[float] = None, moving=None
                   ) -> "tuple[list[str], bool, Optional[float]]":
    """What `launched()`'s answer says right now: `(running ids, whether any
    launch is visible, newest mtime among the output files that still
    count)`. An output counts while its launch is inside `PARK_MAX_SECONDS`
    or once it carries the exit marker: an expired command that goes on
    writing (a server, `tail -f`) is evidence of nothing.

    Split from the read so a caller may remember the launches of a file that
    has not changed; the output files are looked at afresh every time."""
    now = now or time.time()
    running: "list[str]" = []
    newest: Optional[float] = None
    for task_id, (claimed, at) in launches.items():
        if still_running(task_id, claimed, at, now, moving):
            running.append(task_id)
        path = output_path(task_id, claimed)
        if path is None:
            continue
        if at is None or now - at > PARK_MAX_SECONDS:
            tail = _read_tail(path, OUTPUT_TAIL_BYTES)
            if tail is None or EXIT_MARKER not in tail:
                continue
        try:
            st = os.stat(path)
        except (OSError, ValueError):
            continue
        if stat_mod.S_ISREG(st.st_mode):
            newest = st.st_mtime if newest is None else max(newest, st.st_mtime)
    return running, bool(launches), newest


def own_work(transcript_path: str, now: Optional[float] = None, moving=None
             ) -> "tuple[list[str], bool, Optional[float]]":
    """`judge_launches` over one read of the transcript (a session's own, or
    a helper's)."""
    return judge_launches(launched(transcript_path, moving), now, moving)


def launch_calls(transcript_path: str, task_ids
                 ) -> "dict[str, Optional[float]]":
    """`{task_id: when the tool call that launched it was made}`, None where
    the call's own record is not in the tail."""
    if not transcript_path or "\x00" in transcript_path:
        return {}
    tail = _read_window(transcript_path, ceiling=LINE_PARK_MAX_SECONDS)
    calls: "dict[str, Optional[float]]" = {}
    out: "dict[str, Optional[float]]" = {}
    for line in (tail or b"").split(b"\n"):
        if b"tool_use" not in line and b"background" not in line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        content = (record.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                calls[str(block.get("id"))] = _stamp(record)
        for task_id, _path, _at in _launches(line):
            if task_id not in task_ids:
                continue
            out[task_id] = next(
                (calls.get(str(b.get("tool_use_id"))) for b in content
                 if isinstance(b, dict) and b.get("type") == "tool_result"),
                None)
    return out


def open_tool_call(transcript_path: str,
                   ceiling: Optional[float] = None) -> Optional[float]:
    """When the newest tool call still waiting on its result was made, or
    None when every call in the tail has been answered.

    **A tool in flight is a session at work, however quiet.** Claude Code
    sends no hook while a foreground command runs — Dark Army registers
    PostToolUse for the ask tools only — so a ten-minute test run is ten
    minutes of silence, and the 300-second evictor forgot a working
    Review & merge run mid-`pytest` (6 Dec 2026). The transcript says it
    plainly: the assistant record carrying the `tool_use` is written when
    the call is made, its `tool_result` when it returns.

    A user record that answers nothing — a typed prompt, a notification —
    abandons every call still open before it (an interrupted turn writes
    no result); a meta record (a reminder the harness slipped in) is
    neither. Sidechain records are a helper's, not this session's. Any
    doubt is None, which is the evictor's old behaviour exactly.
    """
    stamps = [at for at, _ in _open_calls(transcript_path, ceiling).values()
              if at is not None]
    return max(stamps) if stamps else None


def open_command(transcript_path: str) -> Optional[tuple]:
    """`(tool id, when, command)` of the newest foreground `Bash` call still
    waiting on its result, or None."""
    best = None
    for tool_id, (at, block) in _open_calls(transcript_path).items():
        if at is None or block.get("name") != "Bash":
            continue
        args = block.get("input")
        if not isinstance(args, dict) or args.get("run_in_background") is True:
            continue
        command = args.get("command")
        if isinstance(command, str) and (best is None or at > best[1]):
            best = (tool_id, at, command)
    return best
