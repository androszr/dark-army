"""A started Claude that has not reported in.

Claude's own first screens (theme, sign-in, folder trust) fire no hook, so a
terminal Dark Army opened shows no row at all. The launches are remembered
here until their terminal is named for a session or ends; after `QUIET_AFTER`
they ride `enrollment_snapshot()["quiet"]`, and the panel opens that very
terminal by the row's id. Memory only, loop only, dict lookups only.
"""

from __future__ import annotations

import secrets
import time

#: The head of the id a terminal with no session is read and typed by.
PREFIX = "launch:"
#: How long a launch may go unreported before the window says so.
QUIET_AFTER = 20.0


def note(daemon, pid, tool: str, project: str, card_id: str = "",
         title: str = "") -> None:
    """Remember a Claude just started on a terminal Dark Army owns."""
    if tool != "claude" or not pid:
        return
    handle = daemon._pty.owns(pid)
    if not handle:
        return
    table = daemon.__dict__.setdefault("_quiet_launches", {})
    table[PREFIX + secrets.token_hex(4)] = {
        "handle": handle, "project": str(project or ""),
        "card_id": str(card_id or ""), "title": str(title or "")[:80],
        "at": time.time()}


def rows(daemon) -> list:
    """The launches quiet for long enough, dropping the answered and ended."""
    table = daemon.__dict__.get("_quiet_launches") or {}
    out = []
    now = time.time()
    for token, entry in list(table.items()):
        term = daemon._pty.get(entry["handle"])
        if term is None or term.exited or term.session_id:
            del table[token]
        elif now - entry["at"] >= QUIET_AFTER:
            out.append({"id": token, "project": entry["project"],
                        "card_id": entry["card_id"], "title": entry["title"]})
    return out


def handle_for(daemon, session_id: str):
    """The terminal a `launch:` id names, or None."""
    entry = (daemon.__dict__.get("_quiet_launches") or {}).get(session_id)
    return entry["handle"] if entry else None
