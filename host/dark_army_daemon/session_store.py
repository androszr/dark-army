"""`sessions.json`: the per-session state the daemon keeps across a restart.

One envelope, `{"sessions": {...}, "pending_questions": {...},
"open_asks": {...}}`, written atomically at 0600. Some keys are only true inside the process that wrote
them (a pid the OS may have handed to someone else since, a monotonic clock
reading), so they are left out on the way out or dropped on the way in; a
session's `subagents` is a set in memory and a sorted list on disk. An older
file with the sessions at the top level, or one carrying keys no current
build writes, still loads. An older build reading this file finds nothing it
does not already know how to read past.
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from pathlib import Path
from typing import Optional

from .paths import SESSIONS_PATH, STATE_DIR, atomic_write_json, ensure_state_dir
from .subagent_watch import SAFE_ID

logger = logging.getLogger("dark-army")

#: Keys that mean nothing once the writing process is gone. The first line
#: is never written; all are dropped from an older file on read.
_PROCESS_ONLY = ("last_event_monotonic", "wait_stood_monotonic")
_DROPPED_ON_READ = ("pid", "last_event_monotonic", "wait_stood_monotonic",
                    "async_park_at")

# RecursionError: a file nested too deep for the parser.
_UNREADABLE = (OSError, ValueError, RecursionError)

#: Marks the first pictures read without checking. None is allowed; any other
#: type starts and then fails for every session. Name a mark here only after
#: checking who writes it, or a healthy row is left out.
_SHAPES = {"state": str, "cwd": str, "provider": str, "project": str,
           "origin": str, "transcript_path": str, "_codex_metrics": dict,
           "tool_name": str, "asked_on": dict}

#: The same for the marks that are numbers, which must also be finite.
_NUMBERS = ("subagent_event_at", "permission_asks", "permission_denied",
            "stop_failures", "stuck_repeats", "ask_at", "started_floor",
            "quiet_paused_at", "quiet_tries")

#: Far past anything Dark Army writes. A session id names files, and a mark
#: nested far deeper loads and then stops every later save.
_MAX_ID_BYTES = 200
_MAX_DEPTH = 100

#: The list as it was read, when something in it had to be left out.
_DAMAGED_NAME = "sessions-damaged.json"

_DIGEST = re.compile(r"^[0-9a-f]{64}$")


def _make_room(path: Path) -> None:
    # The state folder has its own permissions discipline; anywhere else
    # (a test's temp dir) just needs to exist.
    if path.parent == STATE_DIR:
        ensure_state_dir()
    else:
        path.parent.mkdir(parents=True, exist_ok=True)


def _on_disk(state: dict) -> dict:
    kept = {key: value for key, value in state.items() if key not in _PROCESS_ONLY}
    if "subagents" in kept:
        kept["subagents"] = sorted(kept["subagents"])
    return kept


def save_sessions(sessions: dict[str, dict], path: Path = SESSIONS_PATH,
                  pending_questions: dict[str, dict] | None = None,
                  open_asks: dict[str, dict] | None = None) -> bool:
    """Write every session, and the questions sessions are stopped on.
    True when the file was written.

    `open_asks` says who asked each open permission question, by request id:
    ids and the digest of the script's claim, never the claim, a verdict or
    the command.

    The questions sit beside the sessions rather than inside them: they are
    not state-machine fields, `load_pending_questions` filters them against
    what survived the restart, and a downgraded build rewriting a session
    must never carry one forward as if it were its own. A failed write is a
    log line; the next structural change writes again.
    """
    envelope: dict = {"sessions": {sid: _on_disk(state) for sid, state in sessions.items()}}
    if pending_questions:
        envelope["pending_questions"] = {
            sid: question for sid, question in pending_questions.items()
            if isinstance(question, dict) and question
        }
    if open_asks:
        envelope["open_asks"] = open_asks
    _make_room(path)
    try:
        # The helper fsyncs before the rename, so a crash cannot leave a
        # half-written file under the real name.
        atomic_write_json(path, envelope, mode=0o600)
    except OSError:
        logger.warning("Could not write session state to %s", path)
        return False
    return True


def _finite(value: object) -> bool:
    # isfinite raises on a number too large for a float; the caller catches it.
    return isinstance(value, (int, float)) and math.isfinite(value)


def _sound(text: str) -> bool:
    # A path or a name with these fails wherever it is used. encode raises on
    # a lone surrogate; the caller catches it.
    return "\x00" not in text and text.encode("utf-8") is not None


def _too_deep(value: object) -> bool:
    level = [value]
    for _ in range(_MAX_DEPTH):
        level = [child for node in level if isinstance(node, (dict, list))
                 for child in (node.values() if isinstance(node, dict) else node)]
        if not level:
            return False
    return True


def _restored(state: object) -> Optional[dict]:
    """One entry made safe to resume, or None when it is not a session."""
    if not isinstance(state, dict) or "state" not in state or _too_deep(state):
        return None
    if not _finite(state.get("last_event")):
        return None
    if any(state.get(k) is not None and not _finite(state[k]) for k in _NUMBERS):
        return None
    for key, kind in _SHAPES.items():
        value = state.get(key)
        if value is not None and not (isinstance(value, kind)
                                      and (kind is not str or _sound(value))):
            return None
    for key in _DROPPED_ON_READ:
        state.pop(key, None)
    # The async-child map is read by iterating it; a string from a damaged
    # file would be walked a character at a time, one phantom child per
    # letter. Both container shapes are readable, anything else goes.
    if "subagents_async" in state and not isinstance(state["subagents_async"], (dict, list)):
        del state["subagents_async"]
    if "subagent_spawns" in state and not isinstance(state["subagent_spawns"], list):
        del state["subagent_spawns"]
    live = state.pop("subagents", None)
    if isinstance(live, list):
        if not all(isinstance(child, str) for child in live):
            return None
        state["subagents"] = set(live)
    return state


def _read_text(path: Path) -> str:
    # A stray byte costs what it sits in, never the whole list.
    return path.read_text(encoding="utf-8", errors="replace")


def _also_named(kept: Path, text: str, names: list[str]) -> list[str]:
    """`names` after whatever the copy of this same list already names, so one
    start that sets aside twice names everything."""
    try:
        earlier = json.loads(_read_text(kept))
        if earlier["file"] == text:
            return list(dict.fromkeys(earlier["damaged"] + names))
    except Exception:
        pass  # no copy yet, or not one of ours
    return names


def set_aside(path: Path, damaged: list[str], what: str = "sessions") -> None:
    """Keep the list as read beside `path` and log what was left out.

    One file, overwritten by the latest damage. It holds question text and
    paths, so it is 0600 and in `paths._PRIVATE_FILES`. Never raises: it runs
    while the daemon is starting.
    """
    # A damaged id must not cost the log line that names it.
    names = [name.encode("utf-8", "backslashreplace").decode()
             .replace("\x00", "\\x00")[:40] for name in damaged]
    kept = path.with_name(_DAMAGED_NAME)
    logger.warning("Damaged saved %s left out: %s (list to be kept in %s)",
                   what, ", ".join(names), kept)
    try:
        text = _read_text(path)
        atomic_write_json(kept, {"at": time.time(),
                                 "damaged": _also_named(kept, text, names),
                                 "file": text}, mode=0o600)
    except Exception:
        logger.warning("Could not keep a copy of %s", path, exc_info=True)


def load_sessions(path: Path = SESSIONS_PATH) -> dict[str, dict]:
    """Every restorable session in the file, or `{}` when it cannot be read.

    Accepts the envelope and the older top-level layout alike; keys an older
    daemon wrote and no current reader wants (`session_order`,
    `next_display_id`) are simply not looked at. A damaged entry, or a list
    that cannot be read, is set aside (`set_aside`); a missing file is not.
    """
    if path.parent == STATE_DIR:
        ensure_state_dir()
    try:
        document = json.loads(_read_text(path))
    except FileNotFoundError:
        return {}
    except _UNREADABLE:
        document = None
    if not isinstance(document, dict) or (
            "sessions" in document
            and not isinstance(document["sessions"], dict)):
        set_aside(path, ["the whole list"])
        return {}
    wrapped = document.get("sessions")
    entries = wrapped if wrapped is not None else document
    resumed, damaged = {}, []
    for sid, state in entries.items():
        try:
            usable = _sound(sid) and len(sid.encode("utf-8")) <= _MAX_ID_BYTES
            state = _restored(state) if usable else None
        except Exception:
            logger.debug("Saved entry %s cannot be read", sid[:40], exc_info=True)
            state = None
        if state is not None:
            resumed[sid] = state
        elif wrapped is not None:
            # In the older layout other top-level keys are not entries.
            damaged.append(sid)
    if damaged:
        set_aside(path, damaged)
    return resumed


def load_pending_questions(path: Path = SESSIONS_PATH) -> dict[str, dict]:
    """The questions sessions were stopped on when the daemon last wrote.

    Separate from `load_sessions` — and read out of the same file — because the
    caller has to filter these against the sessions that survived its own
    startup prune, and against the state each one was restored in. Merging them
    into the state dict would hand the state machine a key it has no opinion
    about.

    Why persist at all: the transcript may hold the asking turn late (see
    `session_stats.ask_standing`), so the `PreToolUse` hook is the first
    source of the text while the dialog is up. Held in memory alone, a
    menu-bar restart — which the rebuild row in the panel invites — erased the
    one thing the row had to say, and the session went on blocking for as long
    as the human took to notice. Measured: a question raised at 00:23:19 and
    still standing at 00:31, drawn as the prose of the turn before it, because
    the app restarted at 00:26:40.

    Returns `{}` on anything unreadable; a missing or malformed key is a panel
    one line poorer, never a daemon that will not start.
    """
    try:
        data = json.loads(_read_text(path))
    except _UNREADABLE:
        return {}
    if not isinstance(data, dict):
        return {}
    raw = data.get("pending_questions")
    if not isinstance(raw, dict):
        return {}
    return {
        sid: q for sid, q in raw.items()
        if isinstance(sid, str) and sid and isinstance(q, dict) and q
    }


def _saved_ask(request_id: str, raw: object) -> Optional[dict]:
    """One `open_asks` entry made safe to use, or None."""
    if not request_id or not isinstance(raw, dict):
        return None
    ask = {key: raw.get(key) or "" for key in (
        "session_id", "agent_id", "call_id", "tool_name", "claim_sha")}
    asked_at = raw.get("asked_at")
    if isinstance(asked_at, bool) or not isinstance(asked_at, (int, float)):
        return None
    try:
        asked_at = float(asked_at)
    except OverflowError:  # a huge integer in a damaged file
        return None
    if (not all(isinstance(value, str) for value in ask.values())
            or not ask["session_id"]
            or not _DIGEST.match(ask["claim_sha"])
            # It becomes part of a path.
            or (ask["agent_id"] and not SAFE_ID.match(ask["agent_id"]))
            or not math.isfinite(asked_at)):
        return None
    return {**ask, "request_id": request_id,
            "call_id": ask["call_id"][:200], "tool_name": ask["tool_name"][:200],
            "asked_at": asked_at}


def load_open_asks(path: Path, hold_seconds: float,
                   now: float) -> dict[str, dict]:
    """The permission questions open when the daemon last wrote, by request
    id. Anything damaged is dropped, and so is one past its hold, except a
    helper's matched to its call: that one stays for the terminal."""
    try:
        data = json.loads(_read_text(path))
    except _UNREADABLE:
        return {}
    raw = data.get("open_asks") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return {}
    asks = {}
    for request_id, entry in raw.items():
        ask = _saved_ask(request_id, entry)
        if ask is None:
            continue
        if ((ask["agent_id"] and ask["call_id"])
                or now <= ask["asked_at"] + hold_seconds):
            asks[request_id] = ask
    return asks
