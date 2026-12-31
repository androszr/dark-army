"""The merge-conflict trip's daemon half — `BobDaemon` inherits
`MergeTripMixin` (`docs/card-worktrees.md`, *Merges that keep stopping pause a
project's automatic starts*).

`merge_trip.py` is the pure rule; this mixin holds the state and the seam:

- `_note_merge_outcome` — the counter, called from `_merge_stop` and
  `_merge_land` on the loop; a landing may end a pause there;
- `_consider_merge_trips` / `_flush_merge_trip_landings` — landings of a
  cause card the counter never heard, read off the board;
- `_merge_trip_took_back` — a taken-back change leaves `landed`;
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
(a `threading.Lock`; the executor has several workers) and
`_merge_trip_looks` (a list).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time

from . import dispatch
from . import feature_flags
from . import merge_trip
from . import merges
from . import paths
from . import suite_line

logger = logging.getLogger("dark-army.merge-trip")


class MergeTripMixin:
    # --- the seam -----------------------------------------------------------

    def _auto_start_hold(self, root, cards=None, unmerged=None) -> str:
        """Why Dark Army must not start this project's next card **by
        itself**, or `""`. The one seam every automatic start asks.

        Rung one is the merge-conflict trip (`merge_trip.queue_reason`); its
        words win. Rung two: more than `merge_trip.WAITING_MOST` finished
        cards of the project wait to merge. Rung three, for every project: a
        landing of Dark Army's own checkout runs its main or Mac app tests,
        and a new agent would load the Mac under them (`_landing_hold`). The
        last two end by themselves. `cards` and `unmerged` are unused. Any
        thread: it reads each reference once, and does no git and no file
        read.
        """
        quiet = self._quiet_words()
        if quiet:
            return quiet
        trips = self.__dict__.get("_merge_trips")
        key = dispatch.normalise_root(str(root or ""))
        if trips and key and merge_trip.held(trips, key):
            return merge_trip.queue_reason(trips.get(key))
        if key:
            waiting = self._waiting_to_merge(key)
            if waiting > merge_trip.WAITING_MOST:
                return merge_trip.WAITING_REASON.format(
                    n=waiting, most=merge_trip.WAITING_MOST)
        return self._landing_hold()

    def _landing_under_way(self) -> bool:
        """Whether a landing of Dark Army's own checkout is under way. Any
        thread."""
        lanes = self.__dict__.get("_lane_roots") or {}
        return any(
            isinstance(entry, dict) and lanes.get(
                dispatch.normalise_root(str(entry.get("root") or "")))
            for entry in list((self.__dict__.get("_merging") or {}).values()))

    def _landing_hold(self) -> str:
        """Why the landing under way holds starts, or `""`, from the reading
        `_merge_tests_drifted` last took. Any thread."""
        if not self._landing_under_way():
            return ""
        kind, _at = self.__dict__.get("_merge_tests") or ("", 0.0)
        return merge_trip.landing_reason(
            kind, feature_flags.enabled(merge_trip.PAUSE_WHOLE_FLAG))

    def _merge_tests_drifted(self) -> bool:
        """Read which tests the landing under way runs; whether what a held
        card is told has changed since the last read. Executor only."""
        if self._landing_under_way():
            try:
                found = suite_line.merge_run()
            except Exception:
                logger.debug("test line unreadable", exc_info=True)
                found = "unknown"
            self._merge_tests = merge_trip.tests_seen(
                self.__dict__.get("_merge_tests") or ("", 0.0), found,
                time.monotonic())
        else:
            self._merge_tests = ("", 0.0)
        told = self._landing_hold()
        changed = told != self.__dict__.get("_merge_tests_told", "")
        self._merge_tests_told = told
        return changed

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
        one diary line, a published board. A paused project records the
        result too, and a landing may end its pause."""
        if state not in merge_trip.COUNTED_STATES or not isinstance(card, dict):
            return
        root = dispatch.normalise_root(str(card.get("root") or ""))
        cid = str(card.get("id") or "")
        if not root or not cid:
            return
        before = self.__dict__.get("_merge_trips") or {}
        now = time.time()
        # One synchronous step on the one reference: a Resume finds the
        # project paused or not, never half ended.
        trips, tripped = merge_trip.note(before, root, cid, state, now)
        if state == "merged" and merge_trip.landed_here(card):
            trips = merge_trip.saw_landed(trips, root, [cid])
        trips, ended = merge_trip.end_if_healed(trips, root, now)
        if trips == before:
            return
        self._merge_trips = trips
        await self._save_merge_trips()
        if ended is not None:
            await self._merge_trip_healed(root, ended)
            return
        if not tripped:
            if merge_trip.held(trips, root):
                await self._publish_board()      # the line may have changed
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

    # --- landings the counter did not hear ------------------------------------

    def _consider_merge_trips(self, cards) -> None:
        """Name what the counter has not heard about a paused project's cause
        cards, for `_flush_merge_trip_landings`: landings Dark Army made, and
        counted landings since taken back. **Executor**, on the cards
        `_reconcile_board` has read; writes only the list."""
        trips = self.__dict__.get("_merge_trips") or {}
        if not any(merge_trip.held(trips, root) for root in trips):
            return
        try:
            by_id = {str(c.get("id") or ""): c for c in cards or ()
                     if isinstance(c, dict)}
            looks = []
            for root, entry in trips.items():
                if not merge_trip.held(trips, root):
                    continue
                heard = set(entry.get("landed") or ())
                ids = []
                for cid in entry.get("cards") or ():
                    card = by_id.get(cid)
                    undone = self._merge_trip_undone(cid, card)
                    if (undone if cid in heard
                            else not undone
                            and self._merge_trip_landed_in(root, card)):
                        ids.append(cid)
                if ids:
                    looks.append((root, ids))
            self._merge_trip_looks = looks
        except Exception:
            logger.debug("merge trip look failed", exc_info=True)

    def _merge_trip_landed_in(self, root: str, card) -> bool:
        """Whether Dark Army landed this card **in the paused project**: a
        card moved to another root and merged there says nothing about
        `root`. Any thread."""
        return (merge_trip.landed_here(card) and dispatch.normalise_root(
            str(card.get("root") or "")) == root)

    def _merge_trip_undone(self, cid: str, card) -> bool:
        """Whether this card's landing was taken back: the board's note says
        so, or the fast track's record does while the board still shows that
        same landing (a quit between the two writes). A later landing names
        another commit, so it counts. Any thread."""
        if merge_trip.taken_back(card):
            return True
        rec = self._fast_rec(cid)
        commit = str(rec.get("commit") or "")
        return (rec.get("stage") == "taken_back" and bool(commit)
                and merges.sha8(commit) in str(
                    (card or {}).get("merge_note") or ""))

    async def _merge_trip_took_back(self, root, cid: str) -> None:
        """A landed change was taken off the main line: it no longer counts
        towards ending a pause. Loop."""
        before = self.__dict__.get("_merge_trips") or {}
        trips = merge_trip.took_back(
            before, dispatch.normalise_root(str(root or "")), [cid])
        if trips == before:
            return
        self._merge_trips = trips
        await self._save_merge_trips()
        await self._publish_board()

    async def _flush_merge_trip_landings(self) -> None:
        """Count what `_consider_merge_trips` named. Loop, holding no lock:
        an ended pause drains the queue. Each card is read again, since a
        merged mark can have been lifted since the pass."""
        looks = self.__dict__.get("_merge_trip_looks")
        if not looks:
            return
        self._merge_trip_looks = []
        for root, ids in looks:
            landed, undone = [], []
            for cid in ids:
                card = await self._board_call("get", cid)
                if self._merge_trip_undone(cid, card):
                    undone.append(cid)
                elif self._merge_trip_landed_in(root, card):
                    landed.append(cid)
            before = self.__dict__.get("_merge_trips") or {}
            trips = merge_trip.took_back(before, root, undone)
            trips = merge_trip.saw_landed(trips, root, landed)
            trips, ended = merge_trip.end_if_healed(trips, root, time.time())
            if trips == before:
                continue
            self._merge_trips = trips
            await self._save_merge_trips()
            if ended is not None:
                await self._merge_trip_healed(root, ended)
            else:
                await self._publish_board()

    async def _merge_trip_healed(self, root: str, entry: dict) -> None:
        logger.info("merges in %s land again: automatic starts resumed by "
                    "themselves", os.path.basename(root.rstrip("/")) or root)
        await self._merge_trip_over(root, entry, "merge_trip_healed")

    async def _merge_trip_over(self, root: str, entry: dict,
                               kind: str) -> None:
        """A pause has ended, by Resume or by itself: one diary line, a
        published board, the queue drained."""
        waiting = 0
        try:
            for card in await self._board_call("cards") or []:
                if (str(card.get("queue_state") or "") == "queued"
                        and dispatch.normalise_root(
                            str(card.get("root") or "")) == root):
                    waiting += 1
        except Exception:
            logger.debug("could not count the waiting cards", exc_info=True)
        self._log_event(
            kind,
            project=os.path.basename(root.rstrip("/")) or "",
            detail={"duration_seconds": max(
                0, int(time.time() - float(entry.get("tripped_at") or 0))),
                "count": waiting})
        await self._publish_board()
        await self._drain_queue_now()

    # --- the published list -------------------------------------------------

    def _merge_trips_snapshot(self, projects, cards) -> list:
        """The paused projects as the clients draw them: `{root, project,
        tripped_at, bad, window, cards: [{id, title, state}], line}`, oldest
        pause first. Executor; no clock in it, so it changes only on a trip,
        a counted result or the pause's end. A cause card the published list
        no longer holds is read off the store before it is called deleted."""
        trips = self.__dict__.get("_merge_trips") or {}
        out = []
        try:
            names = {}
            for row in projects or ():
                if isinstance(row, dict) and row.get("root"):
                    names[dispatch.normalise_root(str(row["root"]))] = str(
                        row.get("name") or "")
            published = {str(c.get("id") or ""): c
                         for c in cards or () if isinstance(c, dict)}
            for root, entry in trips.items():
                if not merge_trip.held(trips, root):
                    continue
                states = {r.get("card"): r.get("state")
                          for r in entry.get("results") or ()}
                states.update(
                    {cid: "merged" for cid in entry.get("landed") or ()})
                known, by_hand = {}, []
                for cid in entry.get("cards") or ():
                    card = published.get(cid)
                    # A published card carries no `merge_note`, so one that
                    # reads merged is read off the store to tell whose merge.
                    if self._board is not None and (
                            card is None
                            or str(card.get("merge_state") or "") == "merged"):
                        card = self._board.get(cid)
                    if card is None:
                        continue
                    known[cid] = str(card.get("title") or "")
                    if (str(card.get("merge_state") or "") == "merged"
                            and not merge_trip.landed_here(card)):
                        by_hand.append(cid)
                rows = [{"id": cid,
                         "title": known.get(cid, "a deleted card")
                         or "an untitled card",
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
                    "line": merge_trip.line(entry, known, by_hand),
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
        await self._merge_trip_over(key, entry, "merge_trip_resumed")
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
