"""The merge-conflict trip's daemon half — `BobDaemon` inherits
`MergeTripMixin` (`docs/card-worktrees.md`, *Merges that keep stopping pause a
project's automatic starts*).

`merge_trip.py` is the pure rule; this mixin holds the state and the seam:

- `_note_merge_outcome` — the counter, called from `_merge_stop` and
  `_merge_land` on the loop;
- `_auto_start_hold` — **the one seam every automatic start asks** (the queue
  drain, goal starts and auto Review & merge, `start_when_planned`, the
  decoration of a queued card). The trip is its first rung; a sibling rung
  (the review-backlog hold) goes after it, and its words come second;
- `_merge_trips_snapshot` — the board's `merge_trips` list;
- `resume_merge_trip` — the person's Resume;
- `_restore_merge_trips` / `_save_merge_trips` — `merge-trip.json`.

`self._merge_trips` is **replaced, never mutated**: the decisions and the
decoration run on the executor and read the one reference once per call.
Nothing here is a refusal: the trip is decided before a start, never by
refusing one, so it never reaches `dispatch.guard` or `_slot_refusal`.

This module must not import `daemon` at import time (`daemon.py` imports it
to build the class). State it expects on the instance (set by
`BobDaemon.__init__`): `_merge_trips` (a dict) and `_merge_trip_file_lock`
(a `threading.Lock`; the executor has several workers).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time

from . import dispatch
from . import merge_trip
from . import paths

logger = logging.getLogger("dark-army.merge-trip")


class MergeTripMixin:
    # --- the seam -----------------------------------------------------------

    def _auto_start_hold(self, root, cards=None, unmerged=None) -> str:
        """Why Dark Army must not start this project's next card **by
        itself**, or `""`. The one seam every automatic start asks.

        Rung one is the merge-conflict trip (`merge_trip.queue_reason`); its
        words win. Rung two: more than `merge_trip.WAITING_MOST` finished
        cards of the project wait to merge. Rung three, for every project: a
        landing of Dark Army's own checkout is testing, and a new agent would
        load the Mac under it. The last two end by themselves. `cards` and
        `unmerged` are unused. Any thread: it reads each dict reference once,
        and does no git and no file read.
        """
        trips = self.__dict__.get("_merge_trips")
        key = dispatch.normalise_root(str(root or ""))
        if trips and key and merge_trip.held(trips, key):
            return merge_trip.queue_reason(trips.get(key))
        if key:
            waiting = self._waiting_to_merge(key)
            if waiting > merge_trip.WAITING_MOST:
                return merge_trip.WAITING_REASON.format(
                    n=waiting, most=merge_trip.WAITING_MOST)
        lanes = self.__dict__.get("_lane_roots") or {}
        for entry in list((self.__dict__.get("_merging") or {}).values()):
            if isinstance(entry, dict) and lanes.get(
                    dispatch.normalise_root(str(entry.get("root") or ""))):
                return merge_trip.LANDING_REASON
        return ""

    def _waiting_to_merge(self, root: str) -> int:
        """How many pressed cards of `root` wait: in the line, or reviewed
        and waiting to land."""
        waiting = {
            cid for cid, entry in
            list((self.__dict__.get("_card_press_waiting") or {}).items())
            if isinstance(entry, dict) and entry.get("verb") == "review_merge"
            and entry.get("why") == "queued" and entry.get("root") == root}
        waiting |= {
            cid for cid, entry in
            list((self.__dict__.get("_review_merge_pending") or {}).items())
            if isinstance(entry, dict) and entry.get("root") == root}
        return len(waiting)

    async def _auto_start_hold_for_card(self, card_id: str) -> str:
        """`_auto_start_hold` for a card read now, at the moment of a start.
        Loop."""
        card = await self._board_call("get", card_id)
        if not isinstance(card, dict):
            return ""
        return self._auto_start_hold(card.get("root"))

    # --- the counter --------------------------------------------------------

    async def _note_merge_outcome(self, card: dict, state: str) -> None:
        """One merge attempt reached `state` for `card`. Loop. A state the
        rule does not count (`blocked`) changes nothing. On a fresh trip:
        one diary line, a published board."""
        if state not in merge_trip.COUNTED_STATES or not isinstance(card, dict):
            return
        root = dispatch.normalise_root(str(card.get("root") or ""))
        cid = str(card.get("id") or "")
        if not root or not cid:
            return
        before = self.__dict__.get("_merge_trips") or {}
        trips, tripped = merge_trip.note(before, root, cid, state, time.time())
        if trips == before:
            return
        self._merge_trips = trips
        await self._save_merge_trips()
        if not tripped:
            return
        entry = trips.get(root) or {}
        logger.info("merges in %s keep stopping: automatic starts paused",
                    os.path.basename(root) or root)
        self._log_event(
            "merge_trip",
            project=str(card.get("project") or "")
            or os.path.basename(root) or "",
            detail={"count": merge_trip.bad_count(entry),
                    "state": merge_trip.trip_state(entry)})
        await self._publish_board()

    # --- the published list -------------------------------------------------

    def _merge_trips_snapshot(self, projects, cards) -> list:
        """The paused projects as the clients draw them: `{root, project,
        tripped_at, bad, window, cards: [{id, title, state}], line}`, oldest
        pause first. Executor; no clock in it, so it changes only on a trip
        or a Resume."""
        trips = self.__dict__.get("_merge_trips") or {}
        out = []
        try:
            names = {}
            for row in projects or ():
                if isinstance(row, dict) and row.get("root"):
                    names[dispatch.normalise_root(str(row["root"]))] = str(
                        row.get("name") or "")
            titles = {str(c.get("id") or ""): str(c.get("title") or "")
                      for c in cards or () if isinstance(c, dict)}
            for root, entry in trips.items():
                if not merge_trip.held(trips, root):
                    continue
                states = {r.get("card"): r.get("state")
                          for r in entry.get("results") or ()}
                rows = [{"id": cid,
                         "title": titles.get(cid) or "a deleted card",
                         "state": str(states.get(cid) or "")}
                        for cid in entry.get("cards") or ()]
                out.append({
                    "root": root,
                    "project": names.get(root) or os.path.basename(
                        root.rstrip("/")) or root,
                    "tripped_at": float(entry.get("tripped_at") or 0),
                    "bad": merge_trip.bad_count(entry),
                    "window": merge_trip.WINDOW,
                    "cards": rows,
                    "line": merge_trip.line(entry, titles),
                })
            out.sort(key=lambda r: (r["tripped_at"], r["root"]))
        except Exception:
            logger.debug("merge trips snapshot failed", exc_info=True)
            return []
        return out

    # --- Resume -------------------------------------------------------------

    async def resume_merge_trip(self, root) -> tuple:
        """The person's Resume: `(ok, detail)`. Loop. Lets automatic starts
        carry on at once and starts the window afresh, then drains the
        queue. A project that is not paused is refused in words."""
        root = root if isinstance(root, str) else ""
        key = dispatch.normalise_root(root.strip())
        if not key:
            return False, merge_trip.RESUME_NO_ROOT_REFUSAL
        before = self.__dict__.get("_merge_trips") or {}
        if not merge_trip.held(before, key):
            return False, merge_trip.RESUME_NOT_TRIPPED_REFUSAL
        trips, entry = merge_trip.resume(before, key, time.time())
        if entry is None:
            return False, merge_trip.RESUME_NOT_TRIPPED_REFUSAL
        self._merge_trips = trips
        await self._save_merge_trips()
        waiting = 0
        try:
            for card in await self._board_call("cards") or []:
                if (str(card.get("queue_state") or "") == "queued"
                        and dispatch.normalise_root(
                            str(card.get("root") or "")) == key):
                    waiting += 1
        except Exception:
            logger.debug("could not count the waiting cards", exc_info=True)
        self._log_event(
            "merge_trip_resumed",
            project=os.path.basename(key.rstrip("/")) or "",
            detail={"duration_seconds": max(
                0, int(time.time() - float(entry.get("tripped_at") or 0))),
                "count": waiting})
        await self._publish_board()
        await self._drain_queue_now()
        return True, "Automatic starts in this project will carry on."

    # --- the file -----------------------------------------------------------

    def _restore_merge_trips(self) -> None:
        """Take the file back at start (`run()`, beside the review-merge
        state). A missing or damaged file reads as nothing paused."""
        try:
            with self._merge_trip_file_lock:
                self._merge_trips = merge_trip.load(paths.MERGE_TRIP_PATH)
        except Exception:
            logger.debug("merge trips unreadable", exc_info=True)
            self._merge_trips = {}

    def _write_merge_trips(self) -> None:
        """Executor only. Writes the table as it stands **when the lock is
        taken**, never a copy handed over at submit time: two saves queued on
        different workers may take the lock in either order, and a stale copy
        written last would drop a fresh pause from the file."""
        with self._merge_trip_file_lock:
            try:
                trips = self.__dict__.get("_merge_trips") or {}
                path = paths.MERGE_TRIP_PATH
                path.parent.mkdir(parents=True, exist_ok=True)
                paths.atomic_write_json(path, merge_trip.to_json(trips))
            except OSError:
                logger.debug("merge trips unwritable", exc_info=True)

    async def _save_merge_trips(self) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._write_merge_trips)
