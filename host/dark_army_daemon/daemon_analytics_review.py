"""The daily analytics review's daemon half — `BobDaemon` inherits
`AnalyticsReviewMixin` (`docs/analytics.md`, *The daily review*).

Once a local day, after nine, when Lead Agents is already open, idle and
has been quiet for ten minutes, the keeper gathers the usage numbers for every
enrolled project that keeps an analytics list, opens the review window,
serves the digest at `GET /api/analytics-review` and types one line into
Lead Agents. Lead Agents answers with at most three
`dark_army_propose_card` calls per app; each lands in Prep and nothing else.

**This is not a fifth place the daemon acts on a session**: it is the
autopilot wake's own argument (`docs/session-state-contract.md`). The line is
one fixed sentence with no numbers or names, typed through the steering lane
into an idle terminal behind `INPUT_LINE_CLEAR`, gated again at its turn, and
it starts, moves, merges and pushes nothing. The keeper never opens Lead
Agents, never calls `dispatch`, and a closed Lead Agents means the day
passes and the next morning's diary says so.

The loop only sleeps, decides and awaits; every disk read, query and ledger
write runs on the review's own one-worker executor. This module must not
import `daemon` at import time (`daemon_board.py`'s rule).
"""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from typing import Optional

from . import analytics_review as ar
from . import board
from . import card_source
from . import enrollment
from . import mission
from . import session_io
from . import steering
from .daemon_board import _D

logger = logging.getLogger("dark-army.analytics-review")

#: The URL the typed line names. Loopback, ungated, a path (a `?` cannot ride
#: Lead Agents' `curl` grant).
REVIEW_URL = mission.API_URL + "/api/analytics-review"


def _end_of_local_day(now: float) -> float:
    t = time.localtime(now)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday + 1, 0, 0, 0, 0, 0, -1))


class AnalyticsReviewMixin:
    """State it expects on the instance (all set lazily, so `__init__` needs
    nothing and a daemon built with `__new__` still works)."""

    #: Settings ▸ Analytics ▸ *Review the numbers daily and suggest cards*.
    _analytics_review_enabled = True
    _analytics_review_task = None
    _analytics_review_executor = None
    _analytics_review_window = None
    _analytics_review_text_cache = ""
    _analytics_review_last_skip = ""
    _analytics_review_last_reason = "other"
    _analytics_review_seen_day = ""
    _analytics_review_retry_at = 0.0
    _analytics_review_failed_day = ""
    _analytics_review_ledger_obj = None

    # --- the switch ------------------------------------------------------------

    def set_analytics_review_enabled(self, enabled: bool) -> None:
        """The Settings switch, off the menu bar's preference. A plain bool
        the keeper reads per pass; never blocks."""
        self._analytics_review_enabled = bool(enabled)

    def _analytics_review_consented(self) -> bool:
        return bool(self._analytics_review_enabled
                    and self.__dict__.get("_analytics_enabled", True))

    # --- the executor and the keeper ------------------------------------------

    def _analytics_review_pool(self):
        """The review's own one-worker executor, made on first use: a query
        with a 60 s timeout must never park a shared worker."""
        if self._analytics_review_executor is None:
            from concurrent.futures import ThreadPoolExecutor
            self._analytics_review_executor = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="analytics-review")
        return self._analytics_review_executor

    def _start_analytics_review_keeper(self) -> None:
        """Start the keeper on the loop, only when the board opened (nothing
        could be filed without it). `run` calls it once."""
        if self._board is not None:
            self._analytics_review_task = asyncio.create_task(
                self._analytics_review_keeper())

    async def _analytics_review_keeper(self) -> None:
        """Every `REVIEW_CHECK_SECONDS`: one pass. A failed pass is a warning
        and the next one tries again."""
        while self._running:
            try:
                await self._analytics_review_pass()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("The analytics review pass failed; trying "
                               "again later", exc_info=True)
            await asyncio.sleep(ar.REVIEW_CHECK_SECONDS)

    async def _in_review_pool(self, fn, *args):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._analytics_review_pool(), functools.partial(fn, *args))

    async def _analytics_review_ledger(self) -> "ar.Ledger":
        if self._analytics_review_ledger_obj is None:
            self._analytics_review_ledger_obj = await self._in_review_pool(
                ar.Ledger.load)
        return self._analytics_review_ledger_obj

    # --- the window ------------------------------------------------------------

    def analytics_review_text(self) -> str:
        """The open review's digest, or `""` when none is open. In memory;
        `GET /api/analytics-review` serves it with no I/O."""
        self._expire_analytics_review_window(time.time())
        if self._analytics_review_window is None:
            return ""
        return self._analytics_review_text_cache

    def _expire_analytics_review_window(self, now: float) -> None:
        window = self._analytics_review_window
        if window is None or now < float(window.get("ends_at") or 0):
            return
        self._close_analytics_review_window()

    def _close_analytics_review_window(self, log: bool = True) -> None:
        window, self._analytics_review_window = self._analytics_review_window, None
        self._analytics_review_text_cache = ""
        if window is not None and log:
            self._log_event("analytics_review", detail={
                "status": "closed", "count": int(window.get("filed") or 0),
                "projects": len(window.get("apps") or {})})

    # --- the keeper's pass -----------------------------------------------------

    def _review_skip(self, reason: str, note: str) -> str:
        self._analytics_review_last_reason = (
            reason if reason in ar.REASONS else "other")
        self._analytics_review_last_skip = note
        return note

    async def _analytics_review_pass(self, now: Optional[float] = None) -> str:
        """One decision. Returns `"sent"`, or the reason nothing was sent (also
        kept in `_analytics_review_last_skip`). Starts nothing."""
        if self._quiet_hold():
            return self._review_skip("other", "quiet time")
        now = time.time() if now is None else float(now)
        day = ar.local_day(now)
        self._expire_analytics_review_window(now)
        if not self._analytics_review_consented():
            return self._review_skip("other", "switched off")
        pull = await self._in_review_pool(ar.pull_module)
        ready = await self._in_review_pool(ar.credentials_ready, pull)
        if not ready:
            return self._review_skip("no_credentials", "no read credentials")
        ledger = await self._analytics_review_ledger()
        if not ledger.first_day:
            ledger.first_day = day
            await self._in_review_pool(ledger.save)
        await self._note_missed_review(ledger, day)
        if time.localtime(now).tm_hour < ar.REVIEW_EARLIEST_HOUR:
            return self._review_skip("other", "before nine")
        if ledger.last_day == day:
            return self._review_skip("other", "already reviewed today")
        if self._analytics_review_window is not None:
            return self._review_skip("other", "a review is open")
        if now < self._analytics_review_retry_at:
            return self._review_skip("other", "waiting to retry")
        snap = self.mission_snapshot() or {}
        sid = str(snap.get("session_id") or "")
        if not snap.get("alive") or not sid:
            return self._review_skip("mission_off", "Lead Agents is not open")
        recorded = str((self._mission or {}).get("brief_digest") or "")
        current = await asyncio.get_running_loop().run_in_executor(
            None, self._current_brief_digest)
        if not current or recorded != current:
            return self._review_skip(
                "mission_stale", "Lead Agents runs an older brief")
        busy = self._review_mission_busy(sid, now)
        if busy:
            return self._review_skip("mission_busy", busy)
        try:
            gathered = await self._in_review_pool(self._review_gather, pull)
        except Exception:
            logger.warning("analytics review: the numbers could not be read",
                           exc_info=True)
            self._analytics_review_retry_at = now + ar.REVIEW_RETRY_SECONDS
            self._review_failed(day, "query_failed")
            return self._review_skip("query_failed", "the query failed")
        if not gathered:
            self._analytics_review_retry_at = now + ar.REVIEW_RETRY_SECONDS
            return self._review_skip("no_catalogue", "no project has an analytics list")
        # The day's silent-event count is a standing loop's reading
        # (`docs/standing-loops.md`): taken from the numbers already in hand,
        # before the typing, so a later failure does not lose the day's
        # reading. A raise is one log line and never blocks the review.
        try:
            await self._in_review_pool(
                self._record_loop_readings, "silent_events",
                {str(data["root"]): len(ar.silent_events(data))
                 for data in gathered.values()})
        except Exception:
            logger.warning("analytics review: the loop readings were not "
                           "recorded", exc_info=True)
        text = ar.digest(day, gathered)
        self._analytics_review_text_cache = text
        self._analytics_review_window = {
            "day": day,
            "apps": {app: data["root"] for app, data in gathered.items()},
            "opened_at": now,
            "ends_at": min(now + ar.REVIEW_WINDOW_SECONDS,
                           _end_of_local_day(now)),
            "session_id": sid,
            "filed": 0,
        }
        typed = await self._type_analytics_review(sid, ar.line(day, REVIEW_URL))
        if not typed:
            self._close_analytics_review_window(log=False)
            self._analytics_review_retry_at = now + ar.REVIEW_CHECK_SECONDS
            self._review_failed(day, "mission_busy")
            return self._review_skip("mission_busy", "the line was not typed")
        ledger.last_day = day
        await self._in_review_pool(ledger.save)
        self._analytics_review_last_skip = ""
        self._log_event("analytics_review", detail={
            "status": "sent", "projects": len(gathered)})
        return "sent"

    def _review_failed(self, day: str, reason: str) -> None:
        """One `failed` line a local day, however many retries follow."""
        if self._analytics_review_failed_day == day:
            return
        self._analytics_review_failed_day = day
        self._log_event("analytics_review",
                        detail={"status": "failed", "reason": reason})

    async def _note_missed_review(self, ledger: "ar.Ledger", day: str) -> None:
        """The first pass of a new local day notes, once, that yesterday had
        no review while the switch and credentials were on."""
        if self._analytics_review_seen_day == day:
            return
        self._analytics_review_seen_day = day
        yesterday = ar.yesterday(day)
        if (ledger.first_day and yesterday and ledger.first_day <= yesterday
                and ledger.last_day != yesterday
                and ledger.missed_logged != yesterday):
            ledger.missed_logged = yesterday
            await self._in_review_pool(ledger.save)
            self._log_event("analytics_review", detail={
                "status": "missed",
                "reason": self._analytics_review_last_reason})

    def _review_mission_busy(self, sid: str, now: float) -> str:
        """Why Lead Agents is not quiet, or `""`. The idle test reads
        `_reconciled_categories()` (the one bucket reading), never a second."""
        if self._reconciled_categories().get(sid) != "sleeping":
            return "Lead Agents is working"
        if (sid in self._prompts_by_session()
                or self._questions.get(sid)
                or self._pending_questions.get(sid)):
            return "Lead Agents is waiting on a prompt"
        state = self._session_states.get(sid) or {}
        last = float(state.get("last_event") or 0.0)
        if last and now - last < ar.REVIEW_IDLE_SECONDS:
            return "Lead Agents was active in the last ten minutes"
        return ""

    def _review_gather(self, pull) -> dict:
        """Executor. Enrolled roots the daemon also knows, whose catalogue
        names an App id, and their numbers."""
        roots = set(enrollment.enrolled_roots()) & set(
            self._known_project_roots())
        projects = ar.projects_for(roots)
        if not projects:
            return {}
        return ar.gather(projects, pull)

    # --- the typing ------------------------------------------------------------

    async def _type_analytics_review(self, session_id: str, line: str) -> bool:
        """Type the review's one line into Lead Agents' own terminal, in
        its steering lane. `True` when typed. Never raises."""
        try:
            text = " ".join("".join(
                c if ord(c) >= 32 and ord(c) != 127 else " "
                for c in str(line or "")).split())[:self.MAX_REPLY_CHARS]
            if not text:
                return False
            ok, detail = await self._steer(
                "analytics_review", session_id, {},
                work=lambda: self._analytics_review_now(session_id, text))
            if not ok:
                logger.info("analytics review: could not type the line (%s)",
                            detail)
            return bool(ok)
        except Exception:
            logger.warning("analytics review could not type its line",
                           exc_info=True)
            return False

    async def _analytics_review_now(self, session_id: str, text: str) -> tuple:
        """`_type_analytics_review`'s typing, at its turn in the lane: the idle
        gates again (a prompt or a person's typing may have arrived while it
        waited), then the words behind `INPUT_LINE_CLEAR`, the Enter held back
        if a dialog opens in between. `(ok, detail)`."""
        def clear() -> bool:
            return not (session_id in self._prompts_by_session()
                        or self._questions.get(session_id)
                        or self._pending_questions.get(session_id))

        if self._reconciled_categories().get(session_id) != "sleeping":
            return False, "Lead Agents is working"
        if not clear():
            return False, _D.PROMPT_BLOCKED_REFUSAL
        pid = None
        st = self._session_states.get(session_id)
        if st:
            pid = self._ensure_session_pid(session_id, st)
        if pid is None:
            pid = self._roster_pid(session_id)
        if not pid:
            return False, _D.CARD_MESSAGE_NO_PID_REFUSAL
        if not await self._input_line_ready(session_id):
            return False, _D.TERMINAL_DRAFT_REFUSAL
        self._fast_wrote(session_id)
        with steering.composing():
            result = await session_io.send_text(
                pid, "", _D.INPUT_LINE_CLEAR + text, still_clear=clear)
        if not (result and result.get("sent")):
            return False, (_D._typed_nothing_refusal(result)
                           or _D.NO_TYPING_WINDOW_REFUSAL)
        return True, "sent"

    # --- the verb --------------------------------------------------------------

    async def propose_analytics_card(self, session_id: str, msg: dict) -> tuple:
        """`dark_army_propose_card`. `(card_or_None, detail, status)`, status
        one of `filed`, `duplicate`, `capped`, `refused`.

        Every bound is enforced here, in this order, never only in the brief.
        The card lands in Prep through `create_card` (every card guard runs)
        and starts nothing."""
        msg = msg if isinstance(msg, dict) else {}
        mission_sid = str((self.mission_snapshot() or {}).get("session_id") or "")
        if not session_id or not mission_sid or session_id != mission_sid:
            return None, ("only Lead Agents can file a card from the "
                          "analytics review"), "refused"
        if not self._analytics_review_consented():
            return None, ("the daily analytics review is switched off in "
                          "Settings"), "refused"
        now = time.time()
        self._expire_analytics_review_window(now)
        window = self._analytics_review_window
        if window is None:
            return None, "no analytics review is open right now", "refused"
        app = str(msg.get("app") or "").strip().lower()
        root = (window.get("apps") or {}).get(app)
        if not root:
            return None, ("that app is not in today's review — use an app "
                          "id from the review"), "refused"
        kind = str(msg.get("kind") or "").strip().lower()
        if kind not in card_source.FINDING_KINDS:
            return None, ("kind must be one of: "
                          + ", ".join(card_source.FINDING_KINDS)), "refused"
        event = str(msg.get("event") or "").strip().lower()
        key = card_source.finding_key(kind, event)
        if not key:
            return None, ("name the one event in snake case this is about, "
                          "e.g. board_viewed"), "refused"
        title = " ".join(str(msg.get("title") or "").split())
        if not title:
            return None, "give the card a title", "refused"
        title = title[:board.MAX_TITLE_CHARS]
        summary = str(msg.get("summary") or "").strip()[:board.MAX_SUMMARY_CHARS]
        notes = str(msg.get("notes") or "").strip()
        day = str(window.get("day") or ar.local_day(now))
        lead = "From analytics: %s · %s · %s" % (day, kind, event)
        prompt = lead if not notes else lead + "\n\n" + notes
        prompt = prompt[:board.MAX_PROMPT_CHARS]
        if self._board is None:
            return None, "the board is not open", "refused"

        loop = asyncio.get_running_loop()
        labels = await loop.run_in_executor(None, self._board_projects)
        by_root = {p["root"]: p["name"] for p in labels if p.get("root")}
        ledger = await self._analytics_review_ledger()
        async with self._board_write_lock:
            cards = await self._board_call("cards") or []
            filed_today = sum(
                1 for c in cards
                if c.get("filed_by") == card_source.FILED_BY_ANALYTICS
                and str(c.get("root") or "") == root
                and ar.local_day(float(c.get("created_at") or 0)) == day)
            filed_today = max(filed_today, ledger.count_today(root, day))
            if filed_today >= ar.MAX_CARDS_PER_PROJECT_PER_DAY:
                return None, ("three analytics cards are already filed for "
                              "this project today — stop here"), "capped"
            for c in cards:
                if (str(c.get("root") or "") == root
                        and c.get("finding_key") == key
                        and c.get("column_name") != "done"):
                    return None, ("that finding is already on the board: «%s»"
                                  % str(c.get("title") or "")), "duplicate"
            if ledger.has_key(root, key, day):
                existing = next((c for c in cards
                                 if str(c.get("root") or "") == root
                                 and c.get("finding_key") == key), None)
                where = (": «%s»" % str(existing.get("title") or "")
                         if existing else "")
                return None, ("that finding was suggested in the last "
                              "thirty days%s" % where), "duplicate"
            card, detail = await self.create_card({
                "title": title,
                "summary": summary,
                "prompt": prompt,
                "project": by_root.get(root, ""),
                "root": root,
                "column_name": "prep",
                "author": session_id,
                "filed_by": card_source.FILED_BY_ANALYTICS,
                "finding_key": key,
            })
            if card is None:
                return None, detail, "refused"
            ledger.add(root, key, day, str(card.get("id") or ""))
            window["filed"] = int(window.get("filed") or 0) + 1
        try:
            await self._in_review_pool(ledger.save)
        except Exception:
            logger.warning("analytics review: the ledger was not saved",
                           exc_info=True)
        return card, "filed in Prep", "filed"

    async def _handle_board_propose_request(self, msg: dict) -> dict:
        """`dark_army_propose_card`, through Dark Army's channel. The caller
        is resolved from the port, never taken from the message, and must be
        Lead Agents (`propose_analytics_card`)."""
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id:
            return {"ok": False,
                    "detail": "Dark Army could not tell which session asked"}
        if self._board is None:
            return {"ok": False, "detail": "the board is not open"}
        card, detail, status = await self.propose_analytics_card(session_id, msg)
        kind = str(msg.get("kind") or "").strip().lower()
        fields = {"status": status}
        if kind in card_source.FINDING_KINDS:
            fields["kind"] = kind
        self._log_event("analytics_proposal", detail=fields)
        if card is None:
            return {"ok": False, "detail": detail}
        logger.info("Lead Agents proposed analytics card %s",
                    str(card.get("id") or "")[:8])
        return {"ok": True, "detail": detail, "card_id": card.get("id"),
                "column": card.get("column_name"), "title": card.get("title")}
