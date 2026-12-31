"""Where the money went, the daemon half: `BobDaemon` inherits `CostsMixin`.

`costs_report` answers the costs page: the replies of one range out of
`history.db` (executor), one `board.db` read about their sessions
(`_board_call`) and the pure composer (`cost_breakdown`, executor). The loop
only gathers live names and the noted roles and does no I/O itself. Memoised
60 seconds per (range, local day) with one shared in-flight future; a failure
answers `{"available": False, "reason": ...}` and is never held. Nothing is
computed while no page asks. This module must not import `daemon`.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time

from . import cost_breakdown, enrollment
from .history import local_day

logger = logging.getLogger("dark-army.costs")

REPORT_TTL_S = 60.0
#: `cost_facts` refuses a wider span: seven days, plus the hour a clock change
#: adds.
MAX_SPAN_S = 7 * 86400 + 3600


def _unavailable(reason: str, range_key: str) -> dict:
    return {"available": False, "reason": reason, "range": range_key}


class CostsMixin:
    """The one read the costs page, and any later card, stands on."""

    async def costs_report(self, range_key: str) -> dict:
        if range_key not in cost_breakdown.RANGES:
            return _unavailable("unknown range", range_key)
        cache = self.__dict__.setdefault("_costs_cache", {})
        flights = self.__dict__.setdefault("_costs_flights", {})
        key = (range_key, local_day(time.time()))
        hit = cache.get(key)
        if hit is not None and time.monotonic() - hit[0] < REPORT_TTL_S:
            return hit[1]
        flight = flights.get(key)
        if flight is None:
            flight = asyncio.ensure_future(self._costs_compute(range_key))
            flights[key] = flight

            def _landed(fut, key=key):
                flights.pop(key, None)
                if fut.cancelled() or fut.exception() is not None:
                    return
                result = fut.result()
                if not result.get("available"):
                    return
                for old in [k for k in cache if k[1] != key[1]]:
                    cache.pop(old)
                cache[key] = (time.monotonic(), result)

            flight.add_done_callback(_landed)
        return await asyncio.shield(flight)

    async def cost_facts(self, since: float, until: float) -> dict:
        """`{"rows", "as_of", "counting"}`: the priced slices of
        `[since, until)`, one per ten minutes, session, role, card, step and
        helper. For daemon code, not a door; not memoised; refused over seven
        days (no rows)."""
        now = time.time()
        counting = self._costs_counting()
        if not 0 < until - since <= MAX_SPAN_S:
            return {"rows": [], "as_of": now, "counting": counting}
        found = await self._costs_gather(since, until)
        return {"rows": found["rows"] if found else [], "as_of": now,
                "counting": counting}

    def _costs_counting(self) -> bool:
        return bool((self.__dict__.get("_spend") or {}).get("counting"))

    def _costs_live_titles(self) -> dict:
        """`{session_id: the name its row wears}`; a live name wins over the
        stored one."""
        out = {}
        snapshot = self.__dict__.get("_agents_snapshot_cache") or {}
        for rows in snapshot.values():
            if not isinstance(rows, list):
                continue
            for row in rows:
                sid = row.get("session_id") if isinstance(row, dict) else None
                name = str(row.get("name") or "").strip() if sid else ""
                if name and name != cost_breakdown.UNTITLED \
                        and name != "New session":
                    out[sid] = name
        return out

    async def _costs_gather(self, since: float, until: float):
        """The priced slices with their titles, or None without a store."""
        store = self.__dict__.get("_history")
        if store is None:
            return None
        loop = asyncio.get_running_loop()
        live = self._costs_live_titles()
        standing = dict(self.__dict__.get("_standing_role_ids") or {})

        def read():
            rows, codex = store.cost_rows(since, until)
            return rows, codex, store.session_roles()

        rows, codex, noted = await loop.run_in_executor(None, read)
        noted.update(standing)
        sessions = sorted({r["session_id"] for r in rows if r["session_id"]})
        shorts = sorted({s for s in (cost_breakdown.card_folder_short(
            r.get("cwd")) for r in rows) if s})
        board = await self._board_call("cost_run_facts", sessions, shorts)

        def build():
            # Folders of the person's own projects: a title from any other is
            # never sent (an untitled transcript's is its first prompt).
            enrolled = {cwd for cwd in {str(r.get("cwd") or "") for r in rows}
                        if enrollment.root_enrolled(cwd)}
            found = cost_breakdown.facts(
                rows, noted=noted, board=board or {}, live_titles=live,
                enrolled=enrolled)
            found["codex_turns"] = codex
            return found

        return await loop.run_in_executor(None, build)

    async def _costs_compute(self, range_key: str) -> dict:
        try:
            now = time.time()
            since = cost_breakdown.range_start(range_key, now)
            salt = self.__dict__.setdefault("_costs_salt", os.urandom(16))
            found = await self._costs_gather(since, now + 3600)
            if found is None:
                return _unavailable("the records are not open yet", range_key)
            found["counting"] = self._costs_counting()
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(
                None, cost_breakdown.compose, found, range_key, now, salt)
        except Exception:
            logger.warning("costs report failed", exc_info=True)
            return _unavailable("the costs could not be read", range_key)
