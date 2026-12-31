"""The Flow view's daemon half — `BobDaemon` inherits `CardFlowMixin`
(`docs/fleet-map-contract.md`, *Flow*). `card_flow.py` is the pure rule; this
mixin writes the moments it stands on and gathers what it reads.

The recorders run inside the reconcile, on the executor, and write
`lifecycle_boundaries` alone, never `cards`; they report no change, so they buy
no frame. Nothing is composed until somebody asks.

This module must not import `daemon` at import time.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path

from . import board_lifecycle_store
from . import card_flow
from . import paths
from . import session_stats
from . import work_road
from .daemon_work_road import _alive

logger = logging.getLogger("dark-army.card-flow")

#: How long one answer stands for one set of projects. Shorter than the pane's
#: 3 s between asks, so a board change is never answered from before it.
ANSWER_TTL_S = 2.0
ANSWER_CACHE_MAX = 8
USUAL_TTL_S = 600.0
#: How far back a finished, unmerged card is still looked for.
_DONE_DAYS = 14
_DONE_LIMIT = 400
#: A waiting ticket's name ends in when it joined and the program's number.
_TICKET = re.compile(r"(\d{20})-(\d+)$")


def press_start(head: str, consults: dict, pending: dict, merging: dict,
                waiting: dict, meta: dict) -> float:
    """When the Review & merge press on `head` began, or 0. One press is a
    reviewer, then a wait to land, then the merge; each carries the first
    start as `review_since`, absent on state an older build saved."""
    entry = consults.get(head) or {}
    if entry.get("purpose") in ("review", "review_merge"):
        return work_road.number(entry.get("review_since") or entry.get("started"))
    held = pending.get(head)
    if held:
        return work_road.number(held.get("review_since"))
    running = merging.get(head)
    if running:
        return work_road.number(
            running.get("review_since") or running.get("since"))
    # Between two rounds, waiting for room: the press is still the same one.
    if (waiting.get(head) or {}).get("verb") == "review_merge":
        return work_road.number((meta.get(head) or {}).get("review_since"))
    return 0.0


def _unavailable(reason: str) -> dict:
    return {"available": False, "reason": reason}


class CardFlowMixin:
    # -- the moments ----------------------------------------------------

    def _flow_note_helpers(self, card: dict, session_id: str, since, until) -> None:
        """Say when checking and each repair began, off the session's timed
        helper starts. **Executor.** A helper that cannot be named yet ends the
        pass for this card; it is tried again next time and never guessed."""
        if str(card.get("tool") or "claude") != "claude":
            return
        cid = str(card.get("id") or "")
        since = since or work_road.number(card.get("dispatched_at"))
        state = self._session_states.get(session_id) or {}
        spawns = state.get("subagent_spawns")
        if not since or not isinstance(spawns, list):
            return
        transcript = str(state.get("transcript_path") or "")
        written = self.__dict__.setdefault("_flow_written", set())
        starts = sorted(
            (float(item[1]), str(item[0])) for item in list(spawns)
            if isinstance(item, (list, tuple)) and len(item) == 2
            and isinstance(item[1], (int, float)) and not isinstance(item[1], bool))
        last = ""
        for at, role in starts:
            if at < since or (until is not None and at >= until):
                continue
            name = self._flow_helper_type(session_id, transcript, role)
            if name is None:
                return
            found = card_flow.helper_class(name)
            if not found:
                continue
            self.__dict__.setdefault("_flow_reports", set()).add(cid)
            kind = ""
            if found == "check" and last == "build":
                kind = "flow_checking"
            elif found == "build" and last == "check":
                kind = "flow_repairing"
            last = found
            if kind and (cid, kind, at) not in written:
                if self._board.flow_moment(cid, kind, at, source="helpers",
                                           key=repr(at)):
                    written.add((cid, kind, at))

    def _flow_helper_type(self, session_id: str, transcript: str, role: str):
        """The helper's type, or None while its record is not readable."""
        if self._stage_name_ok(role):
            return role
        known = self.__dict__.setdefault("_flow_types", {})
        name = known.get((session_id, role))
        if name is None:
            info = session_stats.load_subagent_meta(transcript, role)
            name = info.subagent_type if info else ""
            if not name:
                return None
            known[(session_id, role)] = name
        return name

    def _flow_note_reviews(self, cards: list) -> None:
        """Say when each finished card's Review & merge began: kept nowhere
        else. A card reviewed with others has it under its head. **Executor.**"""
        # Copies first: the loop changes both while this reads them.
        consults = dict(list((self._consults or {}).items()))
        merging = dict(list((getattr(self, "_merging", None) or {}).items()))
        pending = dict(list(
            (getattr(self, "_review_merge_pending", None) or {}).items()))
        waiting = dict(getattr(self, "_card_press_waiting", None) or {})
        meta = dict(getattr(self, "_review_merge_meta", None) or {})
        written = self.__dict__.setdefault("_flow_written", set())
        for card in cards:
            if not work_road.unmerged(card):
                continue
            cid = str(card.get("id") or "")
            head = self._batch_head_id(cid)
            started = press_start(head, consults, pending, merging, waiting,
                                  meta)
            if not started:
                continue
            marks = [(str(int(started)), started, "")]
            # A later round of the same press is marked where it began, with
            # the press's start as its reason: a stop between the rounds then
            # takes nothing off the merge's length.
            entry = consults.get(head) or {}
            again = work_road.number(entry.get("started"))
            if entry.get("review_since") and again - started >= 1:
                marks.append((f"{int(started)}:{int(again)}", again,
                              repr(started)))
            for key, at, why in marks:
                if (cid, "flow_merge_review", key) not in written \
                        and self._board.flow_moment(
                            cid, "flow_merge_review", at, source="review",
                            key=key, reason=why):
                    written.add((cid, "flow_merge_review", key))

    # -- the answer -----------------------------------------------------

    async def card_flow_report(self, projects: list) -> dict:
        """The Flow view's answer for these project names (none is all).
        Held 2 s for one set, shared while it is being worked out."""
        names = tuple(sorted({str(p) for p in projects or () if p}))
        if self._board is None:
            return _unavailable("the board is not open")
        cache = self.__dict__.setdefault("_flow_cache", {})
        flights = self.__dict__.setdefault("_flow_flights", {})
        hit = cache.get(names)
        if hit is not None and time.monotonic() - hit[0] < ANSWER_TTL_S:
            return hit[1]
        flight = flights.get(names)
        if flight is None:
            flight = asyncio.ensure_future(asyncio.get_running_loop().run_in_executor(
                None, self._flow_compose_sync, names, self._flow_inputs(), time.time()))
            flights[names] = flight

            def _landed(fut, names=names):
                flights.pop(names, None)
                if fut.cancelled() or fut.exception() is not None \
                        or not fut.result().get("available"):
                    return
                cache.pop(names, None)
                cache[names] = (time.monotonic(), fut.result())
                while len(cache) > ANSWER_CACHE_MAX:
                    cache.pop(next(iter(cache)))

            flight.add_done_callback(_landed)
        return await asyncio.shield(flight)

    def _flow_inputs(self) -> dict:
        """What the loop owns, copied before the executor composes."""
        state = self.__dict__.get("_board_state") or {}
        rows = {}
        for group in (getattr(self, "_agents_snapshot_cache", None) or {}).values():
            if isinstance(group, list):
                for row in group:
                    if isinstance(row, dict) and row.get("session_id"):
                        rows[str(row["session_id"])] = str(row.get("nickname") or "")
        return {
            "available": state.get("available") is not False and "cards" in state,
            "cards": list(state.get("cards") or ()),
            "rows": rows,
            "consults": dict(self._consults or {}),
            "pending": dict(getattr(self, "_review_merge_pending", None) or {}),
            "merging": dict(getattr(self, "_merging", None) or {}),
            "waiting": dict(getattr(self, "_card_press_waiting", None) or {}),
            "meta": dict(getattr(self, "_review_merge_meta", None) or {}),
            "reported": set(self.__dict__.get("_flow_reports") or ()),
        }

    def _flow_compose_sync(self, names: tuple, inputs: dict, now: float) -> dict:
        """**Executor.** A failure answers in words and never raises."""
        store = self._board
        if store is None or not inputs.get("available"):
            return _unavailable("the board is not open")
        try:
            history = store.flow_history(now - card_flow.USUAL_DAYS * work_road.DAY)
            held = self.__dict__.get("_flow_usual")
            if held is None or time.monotonic() - held[0] >= USUAL_TTL_S:
                held = (time.monotonic(), card_flow.usual(history, now))
                self._flow_usual = held
            tickets = self._flow_tickets()
            facts = {
                "cards": self._flow_cards(store, inputs, history, now),
                "history": history,
                "rows": inputs["rows"],
                "reported": inputs["reported"],
                "tickets": tickets,
                "runs": self._flow_test_runs(),
                "projects": list(names),
            }
            return card_flow.compose(facts, usual=held[1], now=now)
        except Exception:
            logger.warning("the flow of work could not be worked out", exc_info=True)
            return _unavailable("the flow of work could not be read")

    def _flow_cards(self, store, inputs: dict, history: dict, now: float) -> list:
        """The board's own cards, with the finished ones the frame leaves off:
        unmerged for a fortnight, or merged in the last few minutes."""
        cards = {str(c.get("id") or ""): dict(c) for c in inputs["cards"]}
        extra = [c for c in store.done_since(now - _DONE_DAYS * work_road.DAY,
                                             _DONE_LIMIT)
                 if str(c.get("id") or "") not in cards and work_road.unmerged(c)]
        for mark in history["moments"]:
            if mark["kind"] == "flow_merged" \
                    and now - mark["ts"] <= card_flow.MERGED_SECONDS \
                    and mark["card_id"] not in cards:
                row = store.get(mark["card_id"])
                if row:
                    extra.append(row)
        for card in extra:
            cid = str(card.get("id") or "")
            if cid in cards:
                continue
            card = dict(card)
            if work_road.unmerged(card):
                # The frame carries these two on its own cards.
                try:
                    spot = self._merge_spot(card)
                except Exception:
                    logger.debug("merge_spot could not be composed", exc_info=True)
                    spot = None
                if spot:
                    card["merge_spot"] = spot
                head = inputs["consults"].get(self._batch_head_id(cid)) or {}
                card["review_session_id"] = head.get("session_id") or ""
            cards[cid] = card
        roots: dict = {}
        for card in cards.values():
            root = str(card.get("root") or "")
            if root not in roots:
                # The ledger's own spelling, so "usual" meets its project.
                roots[root] = board_lifecycle_store._root_of({"root": root})
            card["root_key"] = roots[root]
            if work_road.unmerged(card):
                head = self._batch_head_id(str(card.get("id") or ""))
                card["review_since"] = press_start(
                    head, inputs["consults"], inputs["pending"],
                    inputs["merging"], inputs["waiting"], inputs["meta"])
                card["round_started"] = work_road.number(
                    (inputs["consults"].get(head) or {}).get("started"))
        return list(cards.values())

    def _flow_tickets(self) -> list:
        """`(folder, when it joined)` of every test run waiting in line."""
        folder = paths.STATE_DIR / "heavy-suite.lock.queue"
        out = []
        try:
            names = os.listdir(folder)
        except OSError:
            return out
        for name in names:
            found = _TICKET.search(name)
            if name.startswith(".") or not found or not _alive(int(found.group(2))):
                continue
            try:
                cwd = json.loads((folder / name).read_text(encoding="utf-8")).get("cwd")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(cwd, str) and cwd:
                out.append((cwd, int(found.group(1)) / 1e9))
        return out

    def _flow_test_runs(self) -> list:
        """The test line's records (`suite-runs.jsonl`), memoised on the file."""
        record = paths.STATE_DIR / "suite-runs.jsonl"
        try:
            stat = record.stat()
        except OSError:
            return []
        stamp = (stat.st_mtime_ns, stat.st_size)
        memo = self.__dict__.get("_flow_runs")
        if memo and memo[0] == stamp:
            return memo[1]
        runs = []
        try:
            for text in record.read_text(encoding="utf-8",
                                         errors="replace").splitlines():
                try:
                    entry = json.loads(text)
                except ValueError:
                    continue
                if isinstance(entry, dict):
                    runs.append(entry)
        except OSError:
            return []
        self._flow_runs = (stamp, runs)
        return runs
