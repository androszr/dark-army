"""Standing loops' daemon half — `BobDaemon` inherits `LoopsMixin`
(`docs/standing-loops.md`).

`loops.py` is the pure rule; this mixin holds the state and the seams:

- `_loop_readings_now` — the readings ledger (`loop-readings.json`), loaded
  once and read by the reconcile and snapshot executors;
- `_record_loop_readings` — the daily analytics review's hook: one reading
  per number, project and local day, written on the review's own pool;
- `renew_loop` — the person's **Keep going for a week**, the one writer of a
  loop's week (`BoardStore.renew_loop`);
- `_loop_filing_refusal` — the filing gate the add-card handler asks for a
  loop pilot's planned card;
- `_loop_duplicate_refusal` — one loop per number per project.

`self._loop_readings` is **replaced, never mutated**: the decisions and the
decoration run on other executors and read the one reference once per pass.

This module must not import `daemon` at import time (`daemon.py` imports it
to build the class).
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import date, datetime, timedelta
from typing import Optional

from . import goals, loops, paths

logger = logging.getLogger("dark-army.loops")


def _local_day(now: float) -> str:
    return datetime.fromtimestamp(now).date().isoformat()


#: Guards the first load and the record's read-modify-assign of
#: `_loop_readings`, so a reader that loaded the old file can never
#: overwrite a ledger the review pool just assigned. Reentrant: the record
#: calls `_loop_readings_now` under it.
_READINGS_LOCK = threading.RLock()


class LoopsMixin:
    # --- the readings --------------------------------------------------------

    def _loop_readings_now(self) -> dict:
        """The readings ledger, loaded on first use. A missing or damaged
        file is an empty ledger, so a loop with no reading files nothing.
        Blocking on the first call (one small file read); executor only."""
        ledger = self.__dict__.get("_loop_readings")
        if ledger is None:
            with _READINGS_LOCK:
                ledger = self.__dict__.get("_loop_readings")
                if ledger is None:
                    ledger = loops.load(paths.LOOP_READINGS_PATH)
                    self._loop_readings = ledger
        return ledger

    def _record_loop_readings(self, number: str, counts: dict,
                              now: Optional[float] = None) -> int:
        """Store today's reading of `number` for each project in `counts`
        (`{project root: value}`). The first reading of a local day is kept
        and a second is ignored. Replaces the in-memory ledger in one step,
        saves it atomically and logs `loop_reading` only for projects that
        have a loop on that number. Returns how many readings were stored.
        Blocking; runs on the analytics review's own pool. Never raises."""
        try:
            now = time.time() if now is None else float(now)
            day = _local_day(now)
            stored = []
            with _READINGS_LOCK:
                ledger = self._loop_readings_now()
                for root, value in (counts or {}).items():
                    if isinstance(value, bool) or not isinstance(value, int):
                        continue
                    ledger, fresh = loops.with_reading(
                        ledger, number, str(root), day, value, now)
                    if fresh:
                        stored.append((str(root), value))
                if not stored:
                    return 0
                try:
                    loops.save(paths.LOOP_READINGS_PATH, ledger)
                except OSError:
                    logger.warning("loop readings could not be saved",
                                   exc_info=True)
                self._loop_readings = ledger
            self._log_loop_readings(number, stored)
            return len(stored)
        except Exception:
            logger.warning("loop readings could not be recorded",
                           exc_info=True)
            return 0

    def _log_loop_readings(self, number: str, stored: list) -> None:
        """One `loop_reading` diary line per running-or-waiting loop of
        `number` in a project that took a reading today."""
        board = self.__dict__.get("_board")
        if board is None:
            return
        by_root = {loops.root_key(root): value for root, value in stored}
        for card in board.cards():
            if (str(card.get("kind") or "") != goals.KIND_GOAL
                    or str(card.get("column_name") or "") == "done"):
                continue
            key = loops.root_key(str(card.get("root") or ""))
            if key not in by_root:
                continue
            charter = goals.read_charter(str(card.get("plan_path") or ""),
                                         str(card.get("root") or ""))
            if loops.number_of(charter) != number:
                continue
            self._log_loop_event(card, "loop_reading",
                                 {"kind": number, "count": by_root[key]})

    def _log_loop_event(self, card: dict, kind: str, detail: dict) -> None:
        """One diary line about a loop's card. `_log_card_event` takes the
        detail as keywords, and the reading's own `kind` key (the catalogue
        id, an analytics property) would collide with its positional one, so
        the detail rides as a dict. Any thread."""
        if self.__dict__.get("_event_log") is None:
            return
        self._log_event(
            kind, project=str(card.get("project") or ""),
            title=str(card.get("title") or ""),
            card_id=str(card.get("id") or ""), detail=dict(detail))

    # --- the filing gate -----------------------------------------------------

    def _loop_filing_refusal(self, goal: dict, charter: dict,
                             kids: list) -> tuple:
        """`(reason, words)` for a card the loop's pilot may not file now,
        `("", "")` when it may. Blocking (the first call reads the ledger);
        executor only."""
        readings = loops.readings_for(
            self._loop_readings_now(), loops.number_of(charter),
            str(goal.get("root") or ""))
        return loops.filing_refusal(goal, charter, kids, readings,
                                    time.time())

    def _loop_pilot_refusal(self, goal: dict, root: str = "") -> Optional[tuple]:
        """`(reason, words)` when `goal` is a standing loop whose pilot may
        not file another planned card now, `None` when it may (and for a
        goal that is no loop). Blocking; executor only."""
        board = self.__dict__.get("_board")
        if board is None:
            return None
        charter = goals.read_charter(str(goal.get("plan_path") or ""),
                                     str(goal.get("root") or root or ""))
        if not loops.is_loop(charter):
            return None
        if loops.check_loop(charter):
            # An unfit loop charter starts nothing and files nothing.
            return "other", goals.CHARTER_UNFIT
        kids = goals.goal_children(str(goal.get("id") or ""), board.cards())
        reason, words = self._loop_filing_refusal(goal, charter, kids)
        return (reason, words) if reason else None

    def _loop_duplicate_sync(self, root: str, number: str) -> bool:
        """Whether another goal card in this project that is not Done keeps
        `number`. Blocking; executor only."""
        board = self.__dict__.get("_board")
        if board is None:
            return False
        key = loops.root_key(root)
        for card in board.cards():
            if (str(card.get("kind") or "") != goals.KIND_GOAL
                    or str(card.get("column_name") or "") == "done"
                    or loops.root_key(str(card.get("root") or "")) != key):
                continue
            charter = goals.read_charter(str(card.get("plan_path") or ""),
                                         str(card.get("root") or ""))
            if loops.number_of(charter) == number:
                return True
        return False

    async def _loop_duplicate_refusal(self, root: str, charter: dict) -> str:
        """The refusal words when another non-Done goal in this project
        already keeps the charter's number, `""` when none does."""
        number = loops.number_of(charter)
        if not number:
            return ""
        loop = asyncio.get_running_loop()
        if await loop.run_in_executor(
                None, self._loop_duplicate_sync, root, number):
            return loops.duplicate_refusal(number)
        return ""

    # --- the person's renewal ------------------------------------------------

    def _renew_loop_sync(self, card_id: str, today: date) -> tuple:
        """`(card_or_None, detail, was_lapsed)`: the guards and the one write,
        on the executor. The store re-checks the card in the UPDATE's own
        WHERE; what is read here is only for the words."""
        board = self.__dict__.get("_board")
        if board is None:
            return None, "the board is not open", False
        card = board.get(card_id)
        if card is None:
            return None, "no such card", False
        if str(card.get("kind") or "") != goals.KIND_GOAL:
            return None, "that card is not a loop", False
        if str(card.get("column_name") or "") == "done":
            return None, "that loop is finished", False
        charter = goals.read_charter(str(card.get("plan_path") or ""),
                                     str(card.get("root") or ""))
        if not loops.is_loop(charter):
            return None, "that card is not a loop", False
        problems = loops.check_loop(charter)
        if problems:
            return None, goals.charter_problems_sentence(problems), False
        was_lapsed = loops.lapsed(card, charter, time.time())
        until = (today + timedelta(days=loops.WEEK_DAYS)).isoformat()
        updated, detail = board.renew_loop(card_id, until)
        if updated is None:
            return None, detail, False
        return updated, detail, was_lapsed

    async def renew_loop(self, card_id: str) -> tuple:
        """The person's **Keep going for a week**: the loop runs to a week
        from today. `(card_or_None, detail)`. Only the desk's verb reaches
        here (`board_loop_renew`, loopback, the desk token): no agent and no
        paired bot can renew a loop."""
        if self.__dict__.get("_board") is None:
            return None, "the board is not open"
        loop = asyncio.get_running_loop()
        today = datetime.fromtimestamp(time.time()).date()
        card, detail, was_lapsed = await loop.run_in_executor(
            None, self._renew_loop_sync, str(card_id or ""), today)
        if card is None:
            return None, detail
        if detail == "renewed":
            # A second press the same day writes nothing (the store's own
            # WHERE): it is no renewal, so it logs and publishes nothing.
            self._log_loop_event(card, "loop_renewed", {
                "status": "lapsed" if was_lapsed else "running"})
            await self._publish_board()
        until = card.get("loop_renewed_until") or ""
        try:
            words = datetime.strptime(until, "%Y-%m-%d").strftime("%-d %b")
        except ValueError:
            words = ""
        return card, (f"Kept going until {words}" if words else detail)
