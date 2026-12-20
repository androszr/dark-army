"""History's insights, the daemon half — `BobDaemon` inherits `InsightsMixin`.

`insights_report` gathers three things and hands them to the pure composer
(`insights.compose`): the lifecycle ledger's facts for the range and the range
before it (one `board.db` read each, through `_board_call`, the store's lock
held for the read alone), the token history's facts for those cards' sessions
(`history.db`, on the executor) and the projects' release markers (bounded
read-only git calls, on the executor). The composer itself runs on the executor
too: a 90-day range sweeps up to ~10^5 spans. Nothing blocks the loop.

The answer is memoised 30 seconds per (range, project, local day, the board
cards that matter) with a shared in-flight future, `_history_report`'s pattern;
a failure answers ``{"available": False, "reason": …}`` and never raises onto
the loop. This module must not import `daemon` at import time.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from pathlib import Path

from . import enrollment
from . import insights

logger = logging.getLogger("dark-army.insights")

REPORT_TTL_S = 30.0
REPORT_CACHE_MAX = 8
RELEASE_TTL_S = 600.0
MAX_RELEASE_ROOTS = 12
_GIT_TIMEOUT_S = 8.0


def _unavailable(reason: str, range_key: str = "") -> dict:
    return {"available": False, "reason": reason, "range": range_key}


def _board_signature(cards) -> str:
    """Only what the findings read of the board, so an unrelated card edit
    does not defeat the memo and a merge does."""
    h = hashlib.sha1()
    for c in sorted((c for c in cards or () if isinstance(c, dict)),
                    key=lambda c: str(c.get("id") or "")):
        h.update("|".join((
            str(c.get("id") or ""), str(c.get("column") or c.get("column_name") or ""),
            str(c.get("root") or ""), "1" if c.get("review_merge_offered") else "0",
            "1" if c.get("review_merge_running") else "0",
            "1" if c.get("worktree_branch") else "0")).encode())
    return h.hexdigest()[:16]


class InsightsMixin:
    """The one read History's insights stand on."""

    async def insights_report(self, range_key: str, root: str = "",
                              board_cards=None) -> dict:
        if range_key not in insights.RANGES:
            return _unavailable("unknown range", range_key)
        cards = [c for c in (board_cards or ()) if isinstance(c, dict)]
        cache = self.__dict__.setdefault("_insights_cache", {})
        flights = self.__dict__.setdefault("_insights_flights", {})
        from .history import local_day
        key = (range_key, root, local_day(time.time()), _board_signature(cards))
        hit = cache.get(key)
        if hit is not None and time.monotonic() - hit[0] < REPORT_TTL_S:
            return hit[1]
        flight = flights.get(key)
        if flight is None:
            flight = asyncio.ensure_future(
                self._insights_compute(range_key, root, cards))
            flights[key] = flight

            def _landed(fut, key=key):
                flights.pop(key, None)
                if fut.cancelled() or fut.exception() is not None:
                    return
                result = fut.result()
                # A failed read is never held: the next ask tries again.
                if not isinstance(result, dict) or not result.get("available"):
                    return
                cache[key] = (time.monotonic(), result)
                while len(cache) > REPORT_CACHE_MAX:
                    cache.pop(next(iter(cache)))

            flight.add_done_callback(_landed)
        return await asyncio.shield(flight)

    async def _insights_compute(self, range_key: str, root: str, cards) -> dict:
        try:
            days = insights.RANGES[range_key]
            now = time.time()
            from_ts, to_ts, prior_from, _names = insights.window(now, days)
            facts = await self._board_call(
                "lifecycle_insight_facts", root=root, since=from_ts, until=to_ts)
            if facts is None:
                return _unavailable("the board is not open", range_key)
            prior = await self._board_call(
                "lifecycle_insight_facts", root=root, since=prior_from, until=from_ts)
            loop = asyncio.get_running_loop()
            sessions = [a["session_id"] for rows in facts["attempts"].values()
                        for a in rows if a.get("session_id")]
            store = getattr(self, "_history", None)
            turns = None
            if store is not None and sessions:
                turns = await loop.run_in_executor(
                    None, store.insight_turn_facts, sessions)
            elif store is not None:
                turns = {"tokens": [], "compactions": [], "kept_since": ""}
            roots = [root] if root else sorted(enrollment.enrolled_roots())
            releases = await loop.run_in_executor(
                None, self._insight_releases_sync, roots[:MAX_RELEASE_ROOTS])
            scope = Path(root).name if root else "All projects"

            def compose():
                return insights.compose(
                    facts=facts, prior_facts=prior or {"finished": []}, turns=turns,
                    board_cards=cards, releases=releases, range_key=range_key,
                    days=days, root=root, scope_name=scope or "Project", now=now)

            return await loop.run_in_executor(None, compose)
        except Exception:
            logger.warning("history insights failed", exc_info=True)
            return _unavailable("the insights could not be read", range_key)

    def _insight_releases_sync(self, roots) -> list:
        """`{ts, label, project}` rows from each root's release tags, or from
        its `Release X.Y.Z:` commits when it has none. Read-only, bounded git;
        a slow or absent git yields no rows. Memoised 10 minutes per root and
        HEAD."""
        memo = self.__dict__.setdefault("_insight_release_memo", {})
        out = []
        for root in roots:
            path = Path(root)
            head = enrollment._run_git(path, ["rev-parse", "HEAD"], _GIT_TIMEOUT_S)
            if not head or head is enrollment._TIMEOUT or head[0] != 0:
                continue
            sha = head[1].strip()
            hit = memo.get((root, sha))
            if hit is not None and time.monotonic() - hit[0] < RELEASE_TTL_S:
                out += hit[1]
                continue
            rows = self._insight_release_rows(path)
            memo[(root, sha)] = (time.monotonic(), rows)
            while len(memo) > 64:
                memo.pop(next(iter(memo)))
            out += rows
        return out

    @staticmethod
    def _insight_release_rows(path: Path) -> list:
        project = path.name
        tags = enrollment._run_git(
            path, ["for-each-ref", "--sort=creatordate",
                   "--format=%(creatordate:unix)%09%(refname:short)", "refs/tags"],
            _GIT_TIMEOUT_S)

        def parse(result):
            rows = []
            if not result or result is enrollment._TIMEOUT or result[0] != 0:
                return rows
            for line in result[1].splitlines():
                ts, _, label = line.partition("\t")
                try:
                    rows.append({"ts": float(ts), "label": label.strip(),
                                 "project": project})
                except ValueError:
                    continue
            return rows

        found = [r for r in parse(tags) if insights.release_markers([r], cap=1)]
        if found:
            return found
        log = enrollment._run_git(
            path, ["log", "--first-parent", "-n", "300", "--format=%ct%x09%s", "HEAD"],
            _GIT_TIMEOUT_S)
        return [r for r in parse(log) if r["label"].startswith("Release")
                and insights.release_markers([r], cap=1)]
