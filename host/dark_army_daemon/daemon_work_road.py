"""The road's daemon half — `BobDaemon` inherits `WorkRoadMixin`
(`docs/fleet-map-contract.md`, *The road*). `work_road.py` is the pure rule;
this mixin reads what it needs on the executor, holds the answer in
`_work_road` (replaced, never mutated) and publishes it as `work_road`.

This module must not import `daemon` at import time.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from . import dispatch
from . import enrollment
from . import merge_trip
from . import paths
from . import work_road

logger = logging.getLogger("dark-army.work-road")

#: How long one answer stands. The agents pass asks far more often.
REFRESH_SECONDS = 15.0
#: main's log is one git call a project.
LOG_SECONDS = 60.0
_GIT_TIMEOUT_S = 3.0
#: No further log is read in a refresh that has already taken this long: the
#: agents push waits for it.
_GIT_BUDGET_S = 3.0
_DONE_LIMIT = 400
#: The least a finished card's wait is looked for: older ones left the board.
_DONE_DAYS = 14


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


class WorkRoadMixin:
    def work_road_snapshot(self) -> dict:
        """The `work_road` section of `/api/state`. Loop; no I/O."""
        held = self.__dict__.get("_work_road")
        return held if isinstance(held, dict) else {"available": False, "projects": []}

    def _work_road_card_ids(self) -> list:
        """The finished cards the road lists at Review & merge: the board
        frame keeps them, however old, so a press opens the card."""
        return [row["id"] for road in self.work_road_snapshot()["projects"]
                for row in road["merge"]["cards"]]

    def _work_road_refresh(self) -> None:
        """Recompute at most every `REFRESH_SECONDS`. **Executor only.** A
        failure keeps the last answer."""
        now = time.time()
        if now - float(self.__dict__.get("_work_road_at") or 0) < REFRESH_SECONDS:
            return
        self._work_road_at = now
        try:
            self._work_road = self._work_road_now(now)
            self._work_road_failed = False
        except Exception:
            # Said once a spell: an empty road looks like a quiet day.
            level = logging.DEBUG if self.__dict__.get("_work_road_failed") \
                else logging.WARNING
            self._work_road_failed = True
            logger.log(level, "could not work out the road", exc_info=True)

    def _work_road_redo(self) -> None:
        """Work it out now: the Deploy group just read something new.
        **Executor only.**"""
        self._work_road_at = 0
        self._work_road_refresh()

    def _work_road_now(self, now: float) -> dict:
        state = self.__dict__.get("_board_state") or {}
        store = self.__dict__.get("_board")
        if store is None or state.get("available") is False or "cards" not in state:
            return {"available": False, "projects": []}
        cards = list(state.get("cards") or ())
        done = store.done_since(now - _DONE_DAYS * work_road.DAY, _DONE_LIMIT)
        runs, ahead, holder = self._test_line_now()
        roads = []
        slowed = self._slowed_cards()
        until = time.monotonic() + _GIT_BUDGET_S
        lines = list(state.get("queue_lines") or ())
        # A project whose window is closed still has its pile.
        named = {str(line.get("project") or "") for line in lines}
        for card in done:
            name = str(card.get("project") or "")
            if name and name not in named and card.get("root") and work_road.unmerged(card):
                named.add(name)
                lines.append({"project": name, "root": card["root"]})
        # The Deploy group's own readings: the Map and the board say one number.
        readings = self.__dict__.get("_deploy_cache") or {}
        runs_of = getattr(self, "_deploy_runs_by_root", None)
        deploying = {root for root, run in (runs_of() if runs_of else {}).items()
                     if self._deploy_run_age(run, now)[0]}
        for root, hit in readings.items():
            name = str(hit[1].get("project") or "") \
                if work_road.outgoing(hit)["count"] else ""
            if name and name not in named:
                named.add(name)
                lines.append({"project": name, "root": root})
        for places in lines:
            name, root = str(places.get("project") or ""), str(places.get("root") or "")
            if not name or not root:
                continue
            key = dispatch.normalise_root(root)
            trips = self.__dict__.get("_merge_trips") or {}
            paused = (merge_trip.queue_reason(trips.get(key))
                      if merge_trip.held(trips, key) else "")
            roads.append(work_road.compose(
                name, cards, done, places=places,
                held=self._auto_start_hold(root),
                holds_queue=self._waiting_to_merge(key) > merge_trip.WAITING_MOST,
                paused=paused, log_lines=self._main_log(key, now, until),
                test_line=work_road.tests(runs, ahead, holder, key, now), slowed=slowed,
                deploy=work_road.outgoing(readings.get(key), key in deploying),
                now=now))
        return {"available": True, "projects": roads}

    def _main_log(self, root: str, now: float, until: float):
        """The last day of the project's own branch, one line a commit; None
        while it has never been read."""
        memo = self.__dict__.setdefault("_work_road_logs", {})
        at, lines = memo.get(root, (0.0, None))
        if now - at < LOG_SECONDS or time.monotonic() > until:
            return lines
        found = enrollment._run_git(
            Path(root), ["log", "--first-parent", "--since=1.day", "-n", "300",
                   "--format=%ct%x09%s", "HEAD"], _GIT_TIMEOUT_S)
        if found and found is not enrollment._TIMEOUT and found[0] == 0:
            lines = found[1].splitlines()
        memo[root] = (now, lines)
        return lines

    def _slowed_cards(self) -> frozenset:
        """The short ids of the cards the test line says are slowed while a
        merge is tested (`tools/quiet_mac.py`'s record). Any doubt is none."""
        try:
            data = json.loads((paths.STATE_DIR / "heavy-suite.lock.slowed")
                              .read_text(encoding="utf-8"))
            if not data.get("slowed") or not _alive(int(data.get("pid") or 0)):
                return frozenset()
            return frozenset(c for c in data.get("cards") or ()
                             if isinstance(c, str) and len(c) == 8)
        except (OSError, ValueError, TypeError, AttributeError, OverflowError):
            return frozenset()

    def _test_line_now(self) -> tuple:
        """`(records, runs waiting, the run going or None)` of the shared test
        line (`tools/suite_lock.py`), read from its own files."""
        folder = paths.STATE_DIR
        record = folder / "suite-runs.jsonl"
        runs: list = []
        try:
            stat = record.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            memo = self.__dict__.get("_work_road_runs")
            if memo and memo[0] == stamp:
                runs = memo[1]
            else:
                for text in record.read_text(encoding="utf-8", errors="replace").splitlines():
                    try:
                        entry = json.loads(text)
                    except ValueError:
                        continue
                    if isinstance(entry, dict):
                        runs.append(entry)
                self._work_road_runs = (stamp, runs)
        except OSError:
            return [], 0, None
        ahead = 0
        try:
            for name in os.listdir(folder / "heavy-suite.lock.queue"):
                tail = name.rsplit("-", 1)[-1]
                ahead += tail.isdigit() and _alive(int(tail))
        except OSError:
            pass
        holder = None
        try:
            entry = json.loads((folder / "heavy-suite.lock").read_text(encoding="utf-8"))
            if isinstance(entry, dict) and _alive(int(entry.get("pid") or 0)):
                holder = entry
        except (OSError, ValueError, TypeError, OverflowError):
            pass
        return runs, ahead, holder
