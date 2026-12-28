"""Which sessions are compacting right now, and since when.

Memory only: a restart forgets, so a line can never outlive the daemon that
heard it start. It is a drawing fact alone: no bucket, count, card or alert
reads it (`docs/session-state-contract.md`, *Compacting shows in the chat*).
"""

from __future__ import annotations

#: The end never comes from an interrupted or failed compaction, so it is
#: dropped after this. The longest real one measured took 83 s.
LIMIT_SECONDS = 300.0

#: The session's own events that prove it goes on or stopped. An `add` counts
#: too unless it is the idle reminder, which can arrive mid-compaction.
_ENDS = frozenset({"session_start", "tool_use", "tool_done", "tool_failed",
                   "permission", "dismiss"})


class Compactions:
    def __init__(self) -> None:
        self._since: dict[str, float] = {}

    def note(self, session_id: str, event: str, hook: str, agent_id: str,
             now: float) -> bool:
        """Apply one hook event; True when a compaction just started. A
        helper's own event (`agent_id`) says nothing about the session."""
        if agent_id:
            return False
        if event == "compact":
            self._since[session_id] = now
            return True
        if event in _ENDS or (event == "add" and hook != "Notification"):
            self.forget(session_id)
        return False

    def since(self, session_id: str, now: float) -> float:
        """Epoch seconds it began, or 0.0 when the session is not compacting."""
        since = self._since.get(session_id, 0.0)
        if since and now - since >= LIMIT_SECONDS:
            self.forget(session_id)
            return 0.0
        return since

    def forget(self, session_id: str) -> None:
        self._since.pop(session_id, None)
