"""Claude Code's own live-session registry, read from disk.

Claude Code writes one file per running session to ``~/.claude/sessions/<pid>.json``
and rewrites it as the session's status changes:

    {"pid": 41588, "sessionId": "78be5105-…", "kind": "interactive",
     "cwd": "/…/dark-army", "status": "busy", "version": "2.1.232",
     "name": "dark-army-6c", "nameSource": "derived",
     "messagingSocketPath": "/tmp/cc-socks/41588.sock",
     "waitingFor": "permission prompt", "statusUpdatedAt": 1798758470000}

``waitingFor`` (beside ``status: waiting``) says what the session is stopped
on and ``statusUpdatedAt`` (milliseconds) since when; `unheard_ask` reads both.
A version that writes neither reads as ``""`` and 0.0.

Three things Dark Army wants are in there and nowhere else:

* **``nameSource``.** ``derived`` until the user runs ``/rename``, then
  ``explicit``. That makes ``/rename`` a naming override with no UI to build —
  and it is the only way to tell a name the user *chose* from the default slug,
  which ``_session_name`` already goes out of its way to reject.
* **``messagingSocketPath``.** Whether the session can be reached by another
  agent's ``SendMessage`` at all. Dark Army cannot send one (that socket is not a
  public API, and the own-child rule it relies on is documented as unreliable on
  macOS) — but "this one is unreachable" is worth saying, because otherwise it is
  discovered by trying.
* **``status``**, for interactive sessions, without forking anything.

That last point matters beyond convenience: ``claude agents --json`` forks a Bun
runtime and was the most expensive thing this app did. This is a directory of
small JSON files. It does **not** replace the reconciler — the CLI is still the
only source for background agents and for sessions on other machines — so it is
an additional cheap signal, not a substitute.

Read-only, always. Nothing here writes to another program's state directory.
"""
from __future__ import annotations

import json
import logging
import math
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple, Optional

logger = logging.getLogger("dark-army")

SESSIONS_DIR = Path.home() / ".claude" / "sessions"

# A guard, not a limit anyone should reach: one file per *live* session, and the
# directory is cleaned as sessions exit. If it ever holds thousands, something is
# wrong upstream and the snapshot path must not pay for it.
MAX_FILES = 256
# The strict reading's bound on one file; a real one is a few hundred bytes.
MAX_FILE_BYTES = 1024 * 1024


@dataclass(frozen=True)
class RegistryEntry:
    """One live session as Claude Code describes it."""

    session_id: str = ""
    pid: Optional[int] = None
    name: str = ""
    name_source: str = ""          # "derived" | "explicit"
    status: str = ""               # e.g. "busy", "idle"
    kind: str = ""                 # "interactive" | …
    cwd: str = ""
    socket_path: str = ""
    version: str = ""
    waiting_for: str = ""          # e.g. "permission prompt"
    status_at: float = 0.0         # epoch seconds; 0.0 where unknown

    @property
    def named_by_user(self) -> bool:
        """True only when the user actually chose this name. A derived name is
        the project slug plus two hex characters, which says nothing a row does
        not already say in its project column."""
        return self.name_source == "explicit" and bool(self.name)

    @property
    def addressable(self) -> bool:
        """Whether another agent's SendMessage could reach this session."""
        return bool(self.socket_path)


def _seconds(value) -> float:
    """A millisecond stamp as epoch seconds; 0.0 for anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    try:
        seconds = value / 1000.0
    except OverflowError:
        return 0.0
    return seconds if math.isfinite(seconds) else 0.0


def _entry_from(raw: dict) -> Optional[RegistryEntry]:
    sid = str(raw.get("sessionId") or "")
    if not sid:
        return None                     # without an id it cannot be matched up
    pid = raw.get("pid")
    return RegistryEntry(
        session_id=sid,
        pid=int(pid) if isinstance(pid, int) else None,
        name=str(raw.get("name") or ""),
        name_source=str(raw.get("nameSource") or ""),
        status=str(raw.get("status") or ""),
        kind=str(raw.get("kind") or ""),
        cwd=str(raw.get("cwd") or ""),
        socket_path=str(raw.get("messagingSocketPath") or ""),
        version=str(raw.get("version") or ""),
        waiting_for=str(raw.get("waitingFor") or ""),
        status_at=_seconds(raw.get("statusUpdatedAt")),
    )


def read_registry(sessions_dir: Path = SESSIONS_DIR,
                  extra_dirs=()) -> dict[str, RegistryEntry]:
    """Every live session Claude Code has registered, keyed by session id.

    `extra_dirs` are the other accounts' `<config_dir>/sessions` folders. A
    session id seen twice keeps the first folder's entry, and `MAX_FILES`
    bounds each folder on its own. Only `*.json` is opened: an account folder
    also holds keys.

    Never raises: this is a best-effort read of another program's files, on the
    snapshot path. A missing directory (Claude Code too old, or never run) is the
    normal empty case, not an error worth logging every few seconds.
    """
    out: dict[str, RegistryEntry] = {}
    for folder in (sessions_dir, *extra_dirs):
        for session_id, entry in _read_folder(Path(folder)).items():
            out.setdefault(session_id, entry)
    return out


def _read_folder(sessions_dir: Path) -> dict[str, RegistryEntry]:
    out: dict[str, RegistryEntry] = {}
    try:
        paths = sorted(sessions_dir.glob("*.json"))[:MAX_FILES]
    except OSError:
        return out
    for path in paths:
        try:
            raw = json.loads(path.read_text())
        except (OSError, ValueError):
            # A file caught mid-rewrite parses as garbage. It will be there again
            # in three seconds; there is nothing useful to say about it.
            continue
        if not isinstance(raw, dict):
            continue
        entry = _entry_from(raw)
        if entry is not None:
            out[entry.session_id] = entry
    return out


class RegistryReading(NamedTuple):
    """Every entry found, and whether that is every session there is."""

    entries: tuple
    complete: bool
    reason: str        # why not, in words that name no path; "" when complete


def read_registry_strict(folders) -> RegistryReading:
    """`read_registry` for a caller about to delete: it must know whether a
    session could be missing. Not complete when a folder that exists cannot be
    listed, a file cannot be read or parsed, an entry has no usable id or pid,
    or a folder holds more than `MAX_FILES`. A missing folder is empty, and a
    file gone between listing and reading is a session that ended. An id found
    twice keeps both entries. Never raises for what is on disk."""
    entries: list[RegistryEntry] = []
    problems: set[str] = set()
    for folder in folders:
        try:
            names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
        except FileNotFoundError:
            continue
        except OSError:
            problems.add("a list could not be listed")
            continue
        if len(names) > MAX_FILES:
            problems.add("a list holds more files than are read")
        for name in names[:MAX_FILES]:
            try:
                raw = json.loads(_read_regular(os.path.join(folder, name)))
            except FileNotFoundError:
                continue
            except OSError:
                problems.add("a file could not be read")
                continue
            except (ValueError, RecursionError):
                problems.add("a file could not be parsed")
                continue
            entry = _entry_from(raw) if isinstance(raw, dict) else None
            if (entry is None or not isinstance(raw.get("sessionId"), str)
                    or isinstance(raw.get("pid"), bool)
                    or entry.pid is None or entry.pid <= 0):
                problems.add("an entry had no usable id or pid")
                continue
            entries.append(entry)
    return RegistryReading(tuple(entries), not problems,
                           "; ".join(sorted(problems)))


def _read_regular(path: str) -> bytes:
    """The bytes of a regular file of bounded size; OSError otherwise. Opened
    ``O_NONBLOCK`` so a FIFO cannot stall the caller."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        # Before `fdopen`, which refuses a directory without closing it.
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file")
        handle = os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise
    with handle:
        data = handle.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise OSError("file too large")
    return data


__all__ = ["RegistryEntry", "RegistryReading", "read_registry",
           "read_registry_strict", "SESSIONS_DIR", "MAX_FILES"]
