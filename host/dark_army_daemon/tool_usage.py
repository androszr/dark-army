"""Which tool servers a project's sessions actually use, and the one
suggestion a server that fell out of use earns (`docs/context-host.md`,
*tool_usage.py*).

Only MCP servers count (`mcp__<server>__<tool>` in a tool call): hooks and
transcripts do not say reliably which servers were available, so a server
**counts once a session of the project used it**, and is suggested for
turning off after `UNUSED_SESSIONS` qualifying sessions in a row that did not
use it. Built-in tools are never suggested, and Dark Army's own channel
server is never one (`OWN_PREFIXES`).

Pure policy and a small store (`tool-usage.json`, 0600). Dark Army never
changes any settings itself: the suggestion is a Prep card a person may act on
or ignore, at most one a day per project, and a `(project, server)` pair is
suggested once, ever.
"""

from __future__ import annotations

import json
import os
import re
import stat as stat_mod
from typing import Optional

VERSION = 1
#: A session with fewer tool calls says nothing about what a project uses.
MIN_TOOL_CALLS = 3
#: Qualifying sessions in a row that did not use a server it once used.
UNUSED_SESSIONS = 5
MAX_SERVERS_PER_PROJECT = 64
MAX_SEEN = 200
MAX_SUGGESTED = 200
MAX_FILE_BYTES = 1024 * 1024
#: Dark Army's own channel server answers to both of its names, and cards
#: need it: its tools are never a candidate.
OWN_PREFIXES = ("mcp__dark-army__", "mcp__dark_army__", "mcp__bob__")

_SERVER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")


def server_of(tool_name) -> str:
    """The server for `mcp__<server>__<tool>`, else `""`."""
    name = str(tool_name or "")
    if not name.startswith("mcp__") or name.startswith(OWN_PREFIXES):
        return ""
    rest = name[5:]
    cut = rest.find("__")
    if cut <= 0 or not rest[cut + 2:]:
        return ""
    server = rest[:cut]
    if not _SERVER_RE.match(server):
        return ""
    return server


def _num(value, default=0.0) -> float:
    return float(value) if isinstance(value, (int, float)) \
        and not isinstance(value, bool) else default


class Store:
    """`{"version": 1, "projects": {root: {"servers": {name: {"unused": n,
    "last_used": ts}}, "suggested": [name, ...], "last_filed_day": "",
    "seen": [sid, ...]}}}`. Loop-only; forward compatible (unknown keys kept,
    bad rows dropped)."""

    def __init__(self, data: Optional[dict] = None):
        self.data: dict = data if isinstance(data, dict) else {}
        self.data.setdefault("version", VERSION)
        projects = self.data.get("projects")
        clean = {}
        for root, entry in (projects if isinstance(projects, dict) else {}).items():
            if isinstance(root, str) and isinstance(entry, dict):
                clean[root] = self._clean_project(entry)
        self.data["projects"] = clean

    @staticmethod
    def _clean_project(entry: dict) -> dict:
        entry = dict(entry)
        servers = {}
        raw = entry.get("servers")
        for name, row in (raw if isinstance(raw, dict) else {}).items():
            if isinstance(name, str) and _SERVER_RE.match(name) \
                    and isinstance(row, dict):
                row = dict(row)
                row["unused"] = max(0, int(_num(row.get("unused"))))
                row["last_used"] = _num(row.get("last_used"))
                servers[name] = row
        entry["servers"] = servers
        for key in ("suggested", "seen"):
            raw = entry.get(key)
            entry[key] = [s for s in (raw if isinstance(raw, list) else [])
                          if isinstance(s, str)]
        day = entry.get("last_filed_day")
        entry["last_filed_day"] = day if isinstance(day, str) else ""
        return entry

    @classmethod
    def load(cls, path) -> "Store":
        fd = None
        try:
            fd = os.open(str(path), os.O_RDONLY | os.O_NONBLOCK)
            if not stat_mod.S_ISREG(os.fstat(fd).st_mode):
                return cls()
            raw = os.read(fd, MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES:
                return cls()
            return cls(json.loads(raw.decode("utf-8", "replace")))
        except (OSError, ValueError, TypeError):
            return cls()
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def to_dict(self) -> dict:
        return json.loads(json.dumps(self.data))

    def _project(self, root: str) -> dict:
        projects = self.data["projects"]
        if root not in projects:
            projects[root] = self._clean_project({})
        return projects[root]

    # --- learning ---------------------------------------------------------

    def fold(self, root: str, sid: str, used_servers, tool_calls: int,
             now: float = 0.0) -> bool:
        """Fold one finished session in. Ignored (False) below
        `MIN_TOOL_CALLS` and for a session id already folded."""
        if not root or not sid or int(tool_calls or 0) < MIN_TOOL_CALLS:
            return False
        project = self._project(root)
        if sid in project["seen"]:
            return False
        used = {s for s in (used_servers or ()) if s}
        servers = project["servers"]
        for name in used:
            row = servers.get(name)
            if row is None:
                if len(servers) >= MAX_SERVERS_PER_PROJECT:
                    oldest = min(servers, key=lambda n: servers[n]["last_used"])
                    servers.pop(oldest)
                row = servers[name] = {"unused": 0, "last_used": 0.0}
            row["unused"] = 0
            row["last_used"] = float(now)
        for name, row in servers.items():
            if name not in used:
                row["unused"] += 1
        project["seen"].append(sid)
        del project["seen"][:-MAX_SEEN]
        return True

    def due(self, root: str, today: str) -> str:
        """A server to suggest now, or `""`: used before, unused for
        `UNUSED_SESSIONS`, never suggested, and nothing filed today."""
        return self.due_detail(root, today)[0]

    def due_detail(self, root: str, today: str) -> tuple:
        """`(server, "")` when one is due, `("", "capped_today")` when one
        would be but a card was filed today, else `("", "")`."""
        project = self.data["projects"].get(root)
        if not project:
            return "", ""
        waiting = sorted(
            (name for name, row in project["servers"].items()
             if row["unused"] >= UNUSED_SESSIONS
             and name not in project["suggested"]),
            key=lambda n: (-project["servers"][n]["unused"], n))
        if not waiting:
            return "", ""
        if project["last_filed_day"] == today:
            return "", "capped_today"
        return waiting[0], ""

    def unused(self, root: str, server: str) -> int:
        project = self.data["projects"].get(root) or {}
        return int(((project.get("servers") or {}).get(server) or {})
                   .get("unused") or 0)

    def record_filed(self, root: str, server: str, today: str) -> None:
        """A suggestion was made (or found already made): never again for
        this pair, and none more today for this project."""
        project = self._project(root)
        if server not in project["suggested"]:
            project["suggested"].append(server)
            del project["suggested"][:-MAX_SUGGESTED]
        project["last_filed_day"] = str(today)

    def mark_suggested(self, root: str, server: str) -> None:
        """Never suggest this pair, without spending today's one card."""
        project = self._project(root)
        if server not in project["suggested"]:
            project["suggested"].append(server)
            del project["suggested"][:-MAX_SUGGESTED]


def card_fields(root: str, project: str, server: str, sessions: int) -> dict:
    """The card's words: a title, a plain summary and a prompt. It says what
    was seen, what turning a server off does, how, and that Dark Army changed
    nothing."""
    title = "Turn off %s in this project's settings" % server
    summary = ("Sessions in this project used %s before, but the last %d "
               "sessions with real work did not. Every session still loads "
               "its tools, which costs context. Dark Army changed nothing."
               % (server, sessions))
    prompt = (
        "Dark Army noticed that the tool server %s was used in this project "
        "before, and then went unused for the last %d sessions that did "
        "real work.\n\n"
        "Every Claude Code session in this project still loads that "
        "server's tools into its context, which costs tokens each time.\n\n"
        "To turn it off for this project only: open this project's Claude "
        "settings (the project's .claude/settings.local.json, or the "
        "project's entry in the MCP server list) and remove or disable "
        "the %s server. Check first that nothing in this project still "
        "needs it.\n\n"
        "Dark Army never changes any settings itself. This card is a "
        "suggestion: close it if the server is still wanted."
        % (server, sessions, server))
    return {"title": title, "summary": summary, "prompt": prompt}
