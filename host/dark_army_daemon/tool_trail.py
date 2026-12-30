"""A session's own transcript, read for what its tools did — the tool calls an
agent made and whether each one failed (`docs/session-state-contract.md`,
*Stuck turns and the nudge*).

The hook stream says which tool is running; it does not say that a shell
command exited non-zero (`PostToolUseFailure` is for a tool that failed
outright). The transcript does: a failed result is a `tool_result` block with
`"is_error": true`, and a shell command's starts `Exit code N`. This module
reads those blocks, incrementally, by byte offset.

**The transcript is written by a process outside Dark Army**, so the open is
`background_watch._read_tail`'s: `O_RDONLY | O_NONBLOCK` and a regular-file
test on the descriptor, never a `stat` first — a FIFO at that name must not
block the executor for ever. A NUL byte refuses the read.

**Output text never leaves this module** beyond four things: the failure
class, the run-wide failure kind (`run_failure_kind`, one of
`RUN_FAILURE_KINDS`), the signature (a hash) and `error_head`, the first 200
characters of the first line, which stays in memory for the stuck-turn judge
and is never stored or printed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat as stat_mod
from datetime import datetime, timezone
from typing import Optional

from . import background_watch

#: The most one read takes. A session that wrote more than this since the last
#: read is skipped to the end: better blind than wrong.
MAX_READ_BYTES = 1024 * 1024
#: The most a whole-run read (`read_calls_between`) streams, shared across
#: one run's main journal and its helper journals.
MAX_TRAIL_BYTES = 64 * 1024 * 1024
#: Helper journals listed for one run.
MAX_HELPER_FILES = 200
#: How much of a result's text is looked at for its class.
CLASS_LOOK_BYTES = 2048
#: How much of a command goes into a signature.
SIGNATURE_COMMAND_CHARS = 400
#: How much of the error's first line goes into a signature, and into the
#: judge's `error_head`.
SIGNATURE_ERROR_CHARS = 120
ERROR_HEAD_CHARS = 200
#: Pairs held waiting for the other half, per session.
MAX_PENDING_CALLS = 200

NOT_FOUND = "not_found"
MODULE_MISSING = "module_missing"
OTHER = "other"

_EXIT_RE = re.compile(r"\A\s*Exit code (\d+)")
#: Shell evidence only: the shell's own line (`bash: x: command not found`,
#: `/bin/zsh: command not found: x`), never a word in a command's output.
_SHELL_NOT_FOUND_RE = re.compile(
    r"(?m)^(?:\S*/)?(?:ba|z)?sh: .*command not found(?::.*)?$")
_MODULE_RE = re.compile(
    r"(?m)^\s*(?:ModuleNotFoundError|No module named)\b")
_HEX_RUN_RE = re.compile(r"\b[0-9a-fA-F]{6,}\b")
_DIGITS_RE = re.compile(r"\d+")


def _open_regular(path):
    """A descriptor for a regular file at `path`, or `None`."""
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        st = os.fstat(fd)
        if not stat_mod.S_ISREG(st.st_mode):
            os.close(fd)
            return None, 0
        return fd, st.st_size
    except (OSError, ValueError, TypeError):
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        return None, 0


def read_since(path, offset: Optional[int], limit: int = MAX_READ_BYTES):
    """`(calls, results, new_offset)` for the whole lines written after
    `offset`.

    `offset=None` means "start at the file's current end" — a session Dark
    Army meets mid-run never has its old turns learned from. A file that
    shrank is read from its start only when it is under `limit`, else from
    its end. More than `limit` unread bytes are skipped (`new_offset` moves
    past them, calls and results empty): the caller sees
    `new_offset - offset > limit`.

    `calls` is `[{"id", "name", "input"}]`, `results` is
    `[{"tool_use_id", "is_error", "text"}]` (text clipped to
    `CLASS_LOOK_BYTES`). A partial last line is left for the next read. A
    missing, non-regular or NUL-carrying file reads as nothing and leaves the
    offset where it was.
    """
    fd, size = _open_regular(path)
    if fd is None:
        return [], [], (offset if offset is not None else 0)
    try:
        if offset is None:
            return [], [], size
        if offset > size:
            offset = 0 if size <= limit else size
            if offset == size:
                return [], [], size
        if size - offset > limit:
            return [], [], size
        if size == offset:
            return [], [], offset
        try:
            os.lseek(fd, offset, os.SEEK_SET)
            chunks = []
            remaining = size - offset
            while remaining > 0:
                block = os.read(fd, min(remaining, 262144))
                if not block:
                    break
                chunks.append(block)
                remaining -= len(block)
        except OSError:
            return [], [], offset
        data = b"".join(chunks)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    if b"\x00" in data:
        return [], [], offset
    end = data.rfind(b"\n")
    if end < 0:
        return [], [], offset
    whole = data[:end + 1]
    calls: list = []
    results: list = []
    for raw in whole.split(b"\n"):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            continue
        _blocks(row, calls, results)
    return calls, results, offset + len(whole)


def _blocks(row, calls: list, results: list) -> None:
    if not isinstance(row, dict):
        return
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return
    for block in content:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "tool_use":
            ident = block.get("id")
            name = block.get("name")
            if isinstance(ident, str) and isinstance(name, str):
                given = block.get("input")
                calls.append({"id": ident, "name": name,
                              "input": given if isinstance(given, dict) else {}})
        elif kind == "tool_result":
            ident = block.get("tool_use_id")
            if isinstance(ident, str):
                results.append({"tool_use_id": ident,
                                "is_error": block.get("is_error") is True,
                                "text": _text_of(block.get("content"))})


def blocks_of(row) -> tuple:
    """`(calls, results)` for one parsed transcript row, in fresh lists.

    The public seam for `crew_check`'s condenser, so a second reader never
    reaches into `_blocks`. Result text is clipped to `CLASS_LOOK_BYTES` and
    stays in memory."""
    calls: list = []
    results: list = []
    _blocks(row, calls, results)
    return calls, results


#: The public name of `_open_regular` for the same reader: `(fd, size)` for a
#: regular file, `(None, 0)` otherwise.
open_regular = _open_regular


def result_text(content) -> str:
    """The text of a `tool_result` block's `content`, clipped to
    `CLASS_LOOK_BYTES`. Memory only."""
    return _text_of(content)


def _text_of(content) -> str:
    if isinstance(content, str):
        return content[:CLASS_LOOK_BYTES]
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)[:CLASS_LOOK_BYTES]
    return ""


def pair(calls: list, results: list, pending: dict) -> list:
    """`[(call, result)]` for every result whose call is known. `pending` is
    the session's `{tool_use id: call}` carried between reads (a call and its
    result can land in different reads); it is updated in place and bounded
    at `MAX_PENDING_CALLS`."""
    for call in calls:
        pending[call["id"]] = call
    while len(pending) > MAX_PENDING_CALLS:
        pending.pop(next(iter(pending)))
    out = []
    for result in results:
        call = pending.pop(result["tool_use_id"], None)
        if call is not None:
            out.append((call, result))
    return out


def failure_class(text) -> str:
    """`not_found`, `module_missing` or `other`, from the first 2 KiB."""
    head = str(text or "")[:CLASS_LOOK_BYTES]
    if _MODULE_RE.search(head):
        return MODULE_MISSING
    code = _EXIT_RE.match(head)
    if code is not None:
        # A shell that could not find the program exits 127; any other exit
        # code is the command's own, whatever its output says.
        return NOT_FOUND if code.group(1) == "127" else OTHER
    if _SHELL_NOT_FOUND_RE.search(head):
        return NOT_FOUND
    return OTHER


#: The closed set of kinds a run's failed tool calls are sorted into, in the
#: order a tie is broken (`run_health.top_failure_kind`). Never widened by
#: tool output: a result is classed by `run_failure_kind` and by nothing else.
RUN_FAILURE_KINDS = ("blocked", "bad_input", "module_missing", "not_found",
                     "shell_exit", "tool_server", "other")
#: A refusal, not a fault: a person's or the harness's "no".
_BLOCKED_PREFIXES = (
    "Permission for this action was denied",
    "Permission to use ",
    "The user doesn't want to proceed",
    "[Request interrupted by user",
    "The server-side auto mode classifier",
    "<tool_use_error>Blocked:",
)


def run_failure_kind(name, text) -> str:
    """One of `RUN_FAILURE_KINDS` for a failed call: a refusal, a bad input,
    a missing module or command, a shell exit, a tool-server error, or
    `other`. Pure; `failure_class` is left alone because it feeds
    `signature` and `repo_facts`. No text leaves the function."""
    head = str(text or "")[:CLASS_LOOK_BYTES].strip()
    if head.startswith(_BLOCKED_PREFIXES):
        return "blocked"
    if head.startswith("<tool_use_error>"):
        return "bad_input"
    cls = failure_class(head)
    if cls == MODULE_MISSING:
        return "module_missing"
    if cls == NOT_FOUND:
        return "not_found"
    if _EXIT_RE.match(head) is not None:
        return "shell_exit"
    if str(name or "").startswith("mcp__"):
        return "tool_server"
    return "other"


def _first_line(text) -> str:
    for line in str(text or "")[:CLASS_LOOK_BYTES].splitlines():
        if line.strip() and not line.strip().startswith("Exit code"):
            return line.strip()
    return ""


def error_head(text) -> str:
    """The error's first line, at most `ERROR_HEAD_CHARS`. Memory only."""
    return _first_line(text)[:ERROR_HEAD_CHARS]


def _command_of(name: str, given) -> str:
    given = given if isinstance(given, dict) else {}
    if name == "Bash" and isinstance(given.get("command"), str):
        return " ".join(given["command"].split())[:SIGNATURE_COMMAND_CHARS]
    try:
        return json.dumps(given, sort_keys=True, default=str)[
            :SIGNATURE_COMMAND_CHARS]
    except (TypeError, ValueError):
        return ""


def command_text(name, given) -> str:
    """The agent's own command (a shell command, else the sorted-JSON input),
    whitespace-collapsed and clipped to `SIGNATURE_COMMAND_CHARS`. Memory
    only: it feeds a signature and the judge's prompt."""
    return _command_of(str(name or ""), given)


def call_key(name, given) -> str:
    """16 hex characters naming "the same call" whatever its outcome: the tool
    and its command or input. A later success of the same call clears the
    repeats of its failures (`stuck_turn.TurnCounter.clear_call`)."""
    body = "\x1f".join([str(name or ""), _command_of(str(name or ""), given)])
    return hashlib.sha256(body.encode("utf-8", "replace")).hexdigest()[:16]


EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def signature(name, given, cls, text) -> str:
    """16 hex characters naming "the same failing call": the tool, the
    whitespace-collapsed command (or the sorted-JSON input) clipped to 400
    characters, the failure class and the error's first line with digits and
    hex runs stripped. Two failures that differ only in an exit time or a
    count share one."""
    line = _DIGITS_RE.sub("", _HEX_RUN_RE.sub("", _first_line(text)))
    line = " ".join(line.split())[:SIGNATURE_ERROR_CHARS]
    body = "\x1f".join([str(name or ""), _command_of(str(name or ""), given),
                        str(cls or ""), line])
    return hashlib.sha256(body.encode("utf-8", "replace")).hexdigest()[:16]


def tool_kind(name) -> str:
    """The analytics label: `bash`, `edit`, `mcp` or `other`."""
    name = str(name or "")
    if name == "Bash":
        return "bash"
    if name in EDIT_TOOLS:
        return "edit"
    if name.startswith("mcp__"):
        return "mcp"
    return "other"


def _epoch(stamp) -> Optional[float]:
    """A journal line's `timestamp` as epoch seconds, or `None`."""
    if not isinstance(stamp, str) or not stamp:
        return None
    text = stamp[:-1] + "+00:00" if stamp.endswith("Z") else stamp
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.timestamp()


def read_calls_between(path, since: float, until: Optional[float] = None,
                       budget: int = MAX_TRAIL_BYTES):
    """`(calls, complete)`: every `tool_use` block in the journal at `path`
    whose line's `timestamp` falls in `[since, until]`, as
    `{"name", "input", "ts"}` (epoch seconds), in file order.

    Streamed line by line off the descriptor of `_open_regular` (so a FIFO is
    refused, never waited on), and `json.loads` runs only on a line that
    carries `"tool_use"`. A line without a parseable timestamp is dropped. A
    NUL byte, an unreadable or non-regular file, or a file larger than
    `budget` makes the read **incomplete**: the caller must treat a partial
    trail as no reading, never as a run that skipped a step."""
    fd, size = _open_regular(path)
    if fd is None:
        return [], False
    if size > budget:
        try:
            os.close(fd)
        except OSError:
            pass
        return [], False
    calls: list = []
    try:
        with os.fdopen(fd, "rb", closefd=True) as handle:
            for raw in handle:
                if b"\x00" in raw:
                    return [], False
                if b'"tool_use"' not in raw:
                    continue
                try:
                    row = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if not isinstance(row, dict):
                    continue
                when = _epoch(row.get("timestamp"))
                if when is None or when < since:
                    continue
                if until is not None and when > until:
                    continue
                found: list = []
                _blocks(row, found, [])
                for call in found:
                    calls.append({"name": call["name"],
                                  "input": call["input"], "ts": when})
    except (OSError, ValueError):
        return [], False
    return calls, True


def check_spans(journals, since: float, until: float, wanted,
                budget: int = MAX_TRAIL_BYTES):
    """`(spans, complete)`: from when to when each `Bash` command `wanted`
    accepts ran, over all of one card's `journals`, clipped to `until`.

    A call opens at its line's time and its result closes it; one the harness
    put in the background closes at the first later line naming its task, in
    whichever journal. A command with no end on record is left out. Read as
    `read_calls_between` reads, with the same rule: an incomplete read is no
    reading. Nothing of a command or its output is kept."""
    opened: dict = {}
    seen: set = set()
    background: list = []
    ended: dict = {}
    spans: list = []
    for path in journals:
        fd, size = _open_regular(path)
        if fd is None:
            return [], False
        if size > budget:
            os.close(fd)
            return [], False
        budget -= size
        try:
            with os.fdopen(fd, "rb", closefd=True) as handle:
                for raw in handle:
                    if b"\x00" in raw:
                        return [], False
                    notified = b"task-id>" in raw
                    if not (notified or b'"tool_use"' in raw
                            or any(i.encode() in raw for i in opened)):
                        continue
                    try:
                        row = json.loads(raw.decode("utf-8", "replace"))
                    except ValueError:
                        continue
                    when = _epoch(row.get("timestamp")) \
                        if isinstance(row, dict) else None
                    if when is None:
                        continue
                    if notified:
                        for m in background_watch.NOTIFIED.finditer(raw):
                            ended.setdefault(m.group(1).decode(),
                                             []).append(when)
                    calls, results = blocks_of(row)
                    for call in calls:
                        ident = call["id"]
                        if (call["name"] == "Bash" and ident not in seen
                                and since <= when <= until
                                and wanted(call["input"].get("command"))):
                            seen.add(ident)
                            opened[ident] = when
                    for result in results:
                        start = opened.pop(result["tool_use_id"], None)
                        if start is None:
                            continue
                        task = next((t for t, _p, _a in
                                     background_watch.launches(raw)), "")
                        if task:
                            background.append((task, start))
                        else:
                            spans.append((start, when))
        except (OSError, ValueError):
            return [], False
    for task, start in background:
        end = min((t for t in ended.get(task, ()) if t >= start), default=None)
        if end is not None:
            spans.append((start, end))
    return [(s, min(e, until)) for s, e in spans
            if min(e, until) > s], True


def helper_journals(transcript_path) -> Optional[list]:
    """The sorted `agent-*.jsonl` regular files of the helpers that ran
    beside a session transcript (`<stem>/subagents/`), or `None` when there
    are more than `MAX_HELPER_FILES`: a list cut short would be a partial
    trail, and a partial trail must read as no reading, never as a run that
    skipped a step. Never raises."""
    if not transcript_path:
        return []
    base = os.path.dirname(str(transcript_path))
    stem = os.path.splitext(os.path.basename(str(transcript_path)))[0]
    folder = os.path.join(base, stem, "subagents")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    out = []
    for name in names:
        if not (name.startswith("agent-") and name.endswith(".jsonl")):
            continue
        full = os.path.join(folder, name)
        try:
            regular = stat_mod.S_ISREG(os.lstat(full).st_mode)
        except OSError:
            continue
        if regular:
            out.append(full)
        if len(out) > MAX_HELPER_FILES:
            return None
    return out
