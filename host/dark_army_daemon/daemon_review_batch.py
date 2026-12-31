"""Several finished cards as one review and one landing
(`docs/card-worktrees.md`, *Several cards as one review*).

A group rides the Review & merge line as its **first card**: only that card
(the head) is in `_card_press_waiting`, `_consults`, `_review_merge_pending`
and `_review_merge_landing`, so the line's order, the places, the usage-limit
repeat, the retries, the rounds and the restart are the single card's, not a
copy. The other cards are held by `_review_batches` alone, which is replaced
whole, never mutated: the snapshot reads it on the executor.

A group lives only where the landing check is in place (`_side_by_side`).
Its cards' branches are merged into a branch of its own in a folder of its
own, one reviewer judges them, and the joined work reaches main through the
single card's `_merge_commit_and_move`. Main moves in one place, and it is
not here.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import secrets
import time

from . import (board, board_queue, dispatch, feature_flags, goals, merges,
               trust_marks, work_record, worktrees)
from .daemon_board import (_LandJob, _bring_crew_output_home,
                           _crew_output_is_copied)
from .daemon_review_limits import MAX_SLOW_LINE_REPEATS

logger = logging.getLogger("dark-army.review-batch")

#: The existing feature flag that switches joining off. An unknown flag reads
#: off, so cards are joined by default.
OFF_FLAG = "merge-one-by-one"
#: A group whose head has been in no stage for this long is taken apart.
LOST_SECONDS = 60.0
#: Answers without a usable verdict before a group is taken apart.
UNJUDGED_MOST = 2
#: Refused removals of a group's folder before Dark Army stops asking.
CLEANUP_TRIES = 5
#: The wait after a refused removal, times the tries so far.
CLEANUP_RETRY_SECONDS = 60.0
#: Words a person's coordination record starts with to hold a card's merge.
HOLD_PREFIX = "Hold the merge:"

#: The gate's rungs a finished assistant still going away trips.
_GOING = (merges.CARD_LIVE_REFUSAL, merges.SESSION_INSIDE_REFUSAL,
          merges.RELEASE_PENDING_REFUSAL, merges.PREPARING_REFUSAL)
#: A landing waits on these, as a single card's does.
_LAND_WAITING = _GOING + (merges.REVIEW_RUNNING_REFUSAL,
                          merges.PROJECT_MERGING_REFUSAL)


#: Why a group whose branch was rebuilt is taken apart.
_NOT_HELD = "the group's branch no longer holds every card"


def _without(table, *keys) -> dict:
    return {k: v for k, v in (table or {}).items() if k not in keys}


class ReviewBatchMixin:
    """Mixed into `BobDaemon` beside the board verbs."""

    def _init_review_batches(self) -> None:
        #: token -> the group's record. Replaced whole.
        self._review_batches: dict = {}
        #: folder token -> a group folder and branch still to take away.
        self._batch_cleanup: dict = {}
        #: folder tokens being combined right now: the cleanup leaves them.
        self._batch_building: frozenset = frozenset()
        #: the group being combined and given its reviewer right now, or "".
        self._batch_starting = ""
        #: card -> tip of a SHIP a dropped group wrote, still to clear.
        self._batch_unwrite: dict = {}
        self._batch_cleanup_task = None
        #: token -> when its head was first found in no stage.
        self._batch_absent_since: dict = {}
        #: token -> how the landing under way ended.
        self._batch_results: dict = {}

    # -- the table --

    def _batch_of(self, card_id: str) -> "dict | None":
        """The group holding this card, or None. Any thread."""
        cid = str(card_id or "")
        for batch in (getattr(self, "_review_batches", None) or {}).values():
            if cid in batch["cards"]:
                return batch
        return None

    def _batch_head_id(self, card_id: str) -> str:
        """The card a member reads as: its group's head, else itself."""
        batch = self._batch_of(card_id)
        return batch["head"] if batch else str(card_id or "")

    def _batch_put(self, batch: dict) -> None:
        self._review_batches = {**self._review_batches,
                                batch["token"]: batch}

    def _batch_drop(self, token: str) -> None:
        self._review_batches = _without(self._review_batches, token)
        self._batch_absent_since = _without(self._batch_absent_since, token)

    @staticmethod
    def _batch_without(batch: dict, gone) -> dict:
        cards = [c for c in batch["cards"] if c not in set(gone)]
        return {**batch, "cards": cards,
                "head": cards[0] if cards else "",
                "left": int(batch.get("left") or 0)
                + len(batch["cards"]) - len(cards)}

    def _batch_others(self, batch: dict, cid: str) -> str:
        """`"B", "C"`: the other members' titles."""
        titles = batch.get("titles") or {}
        return ", ".join(
            f'"{merges.lane_title(titles.get(c))}"'
            for c in batch["cards"] if c != cid)

    def _batch_clear_stages(self, cards) -> None:
        """Take every member out of the line, the pending SHIPs and the
        landings. The consult is its caller's to pop."""
        self._card_press_waiting = _without(self._card_press_waiting, *cards)
        self._review_merge_pending = _without(self._review_merge_pending,
                                              *cards)
        self._review_merge_landing = _without(self._review_merge_landing,
                                              *cards)
        self._landing_result = _without(self._landing_result, *cards)
        self._review_merge_auto = _without(
            getattr(self, "_review_merge_auto", None), *cards)
        self._review_merge_rounds = _without(
            getattr(self, "_review_merge_rounds", None), *cards)

    def _batch_line_entry(self, cid: str, root: str, since: float,
                          **extra) -> None:
        self._card_press_waiting = {
            **(self._card_press_waiting or {}),
            cid: {"verb": "review_merge", "tip": "", "since": float(since),
                  "why": "queued", "round": 0, "root": root, **extra}}

    async def _batch_note(self, cid: str, text: str) -> None:
        if not text:
            return
        await asyncio.get_running_loop().run_in_executor(
            None, self._note_on_card, cid,
            text[:board.MAX_MESSAGE_CHARS])

    async def _batch_cards(self, batch: dict) -> list:
        found = []
        for cid in batch["cards"]:
            card = await self._board_call("get", cid)
            found.append(card or {"id": cid})
        return found

    def _batch_track(self, batch: dict, outcome: str) -> None:
        self.track_event("review_batch_ended", {
            "outcome": outcome, "cards": int(batch.get("size") or 0),
            "left": int(batch.get("left") or 0),
            "rounds": int(batch.get("round") or 0)})

    # -- the rules --

    def _batch_holds(self) -> frozenset:
        """Cards somebody asked to hold: an open item of the person's queue
        naming the card, or a coordination record starting `Hold the
        merge:`. Loop."""
        state = self._chief_state()
        held = {str(a.get("card_id") or "")
                for a in state.get("open_asks") or ()
                if isinstance(a, dict) and not a.get("gone")}
        for cid, rec in (state.get("coordinating") or {}).items():
            if str((rec or {}).get("brief") or "").startswith(HOLD_PREFIX):
                held.add(str(cid))
        held.discard("")
        return frozenset(held)

    def _batch_refusal_sync(self, cards, token: str = "",
                            holds=frozenset()) -> str:
        """The first broken rule of joining `cards`, with the card's title,
        or `""`. **Executor.**"""
        cid, words = self._batch_broken_sync(cards, token, holds)
        return self._batch_words(cards, cid, words)

    @staticmethod
    def _batch_words(cards, cid: str, words: str) -> str:
        if not words or not cid:
            return words
        title = next((str(c.get("title") or "") for c in cards
                      if str(c.get("id") or "") == cid), "")
        return f'"{merges.lane_title(title)}": {words}'

    def _batch_broken_sync(self, cards, token: str = "",
                           holds=frozenset(), *, stage: str = "",
                           switch: bool = True, going=frozenset(),
                           closable=frozenset()) -> tuple:
        """`(card id, words)` of the first broken rule; `("", "")` when none,
        and no card id for a rule about the whole group. **Executor.**

        `stage` is `press` (the default with no `token`), `start`, `land` or
        `final` (inside the landing, where the busy gate is the landing's
        own). `going` names cards whose finished assistant was just closed:
        their going-away rungs are waited for at the start; `closable` names
        every card while the press asks whether closing would be enough."""
        stage = stage or ("start" if token else "press")
        if switch and stage in ("press", "start") \
                and feature_flags.enabled(OFF_FLAG):
            return "", merges.REVIEW_BATCH_OFF_REFUSAL
        if not 2 <= len(cards) <= merges.MAX_BATCH_MERGE:
            return "", merges.REVIEW_BATCH_SIZE_REFUSAL
        for card in cards:
            if str(card.get("column_name") or "") != "done":
                return str(card.get("id") or ""), merges.NOT_DONE_REFUSAL
        root = dispatch.normalise_root(str(cards[0].get("root") or ""))
        for card in cards[1:]:
            if dispatch.normalise_root(str(card.get("root") or "")) != root:
                return (str(card.get("id")),
                        merges.REVIEW_BATCH_PROJECTS_REFUSAL)
        if not self._side_by_side_sync(root):
            return "", merges.REVIEW_BATCH_NO_LANDING_REFUSAL
        members = {str(c.get("id") or "") for c in cards}
        for card in cards:
            cid = str(card.get("id") or "")
            tolerated = (_GOING if cid in going
                         else self._FINISHED_HOLD_REFUSALS
                         if cid in closable else ())
            words = self._batch_card_broken_sync(
                card, token, holds, stage, tolerated, members)
            if words:
                return cid, words
        return "", ""

    def _batch_card_broken_sync(self, card: dict, token: str, holds,
                                stage: str, tolerated,
                                members: set) -> str:
        cid = str(card.get("id") or "")
        if str(card.get("column_name") or "") != "done":
            return merges.NOT_DONE_REFUSAL
        if stage != "final":
            refusal = self._merge_gate_sync(
                card, landing_ok=stage != "land", batch_token=token)[0]
            if refusal and refusal not in tolerated:
                return refusal
        if str(card.get("merge_state") or "") in (
                ("blocked",) + merges.FIX_STATES):
            return merges.REVIEW_BATCH_STOPPED_REFUSAL
        if str(card.get("review_verdict") or "") == "stop":
            branch = str(card.get("worktree_branch") or "")
            root = dispatch.normalise_root(str(card.get("root") or ""))
            ok, tip, _why = self._git_blocking(
                merges.argv_tip(root, f"refs/heads/{branch}"), root)
            if not ok or tip.decode("utf-8", "replace").strip() \
                    == str(card.get("review_tip") or ""):
                return merges.REVIEW_BATCH_VERDICT_REFUSAL
        if str(card.get("decision_question") or "").strip():
            return merges.REVIEW_BATCH_DECISION_REFUSAL
        if str(card.get("manual_steps") or "").strip():
            return merges.MANUAL_OPEN_REFUSAL
        gid = str(card.get("goal_id") or "")
        if gid:
            goal = self._board.cards_by_id([gid]).get(gid)
            if goals.goal_running(goal) or goals.goal_finishing(goal):
                return merges.REVIEW_BATCH_GOAL_REFUSAL
        # After a SHIP of the group's own, the stored one-way verdict is its.
        if stage in ("press", "start") and merges.one_way_ship(card):
            return merges.REVIEW_BATCH_ONE_WAY_REFUSAL
        held = self._batch_of(cid)
        if held and held["token"] != token:
            return merges.REVIEW_BATCH_ELSEWHERE_REFUSAL
        if not token:
            if cid in (self._review_merge_pending or {}) \
                    or cid in (self._review_merge_landing or {}):
                return merges.REVIEW_MERGE_PENDING_REFUSAL
            waiting = (self._card_press_waiting or {}).get(cid) or {}
            if waiting.get("alone"):
                return merges.REVIEW_BATCH_ALONE_REFUSAL
            if waiting and waiting.get("verb") != "review_merge":
                return merges.REVIEW_MERGE_PENDING_REFUSAL
        if cid in holds:
            return merges.REVIEW_BATCH_HELD_REFUSAL
        behind = [i for i in board.parse_ids(card.get("blocked_by"))
                  if i not in members]
        if behind:
            found = self._board.cards_by_id(behind)
            if any(not board_queue.dependency_met(found.get(i), False)
                   for i in behind):
                return merges.REVIEW_BATCH_WAITS_REFUSAL
        return ""

    async def _batch_broken(self, batch: dict, cards: list, stage: str,
                            **kw) -> tuple:
        holds = self._batch_holds()
        return await asyncio.get_running_loop().run_in_executor(
            None, functools.partial(
                self._batch_broken_sync, cards, batch["token"], holds,
                stage=stage, **kw))

    # -- the press --

    @staticmethod
    def _batch_order(cards: list) -> list:
        """The ids' order, with a card another waits for moved in front."""
        by_id = {str(c["id"]): c for c in cards}
        placed: list = []
        seen: set = set()

        def place(cid: str) -> None:
            if cid in seen:
                return
            seen.add(cid)
            for dep in board.parse_ids(by_id[cid].get("blocked_by")):
                if dep in by_id:
                    place(dep)
            placed.append(cid)

        for card in cards:
            place(str(card["id"]))
        return placed

    async def review_merge_batch(self, ids, reason: str = "",
                                 by: str = "lead") -> tuple:
        """One Review & merge press naming several finished cards. `(ok,
        detail)`; a refusal joins nothing."""
        if self._board is None:
            return False, merges.BOARD_CLOSED_REFUSAL
        ids = [str(i or "").strip() for i in ids or ()]
        if not 2 <= len(ids) <= merges.MAX_BATCH_MERGE \
                or len(set(ids)) != len(ids) or not all(ids):
            return False, merges.REVIEW_BATCH_SIZE_REFUSAL
        if feature_flags.enabled(OFF_FLAG):
            return False, merges.REVIEW_BATCH_OFF_REFUSAL
        cards = [await self._board_call("get", cid) for cid in ids]
        if not all(cards):
            return False, merges.NO_CARD_REFUSAL
        root = dispatch.normalise_root(str(cards[0].get("root") or ""))
        for card in cards[1:]:
            if dispatch.normalise_root(str(card.get("root") or "")) != root:
                return False, self._batch_words(
                    cards, str(card["id"]),
                    merges.REVIEW_BATCH_PROJECTS_REFUSAL)
        if not await self._side_by_side(root):
            return False, merges.REVIEW_BATCH_NO_LANDING_REFUSAL
        loop = asyncio.get_running_loop()
        # Every rule first: a press that is refused closes no terminal.
        cid, words = await loop.run_in_executor(
            None, functools.partial(
                self._batch_broken_sync, cards, "", self._batch_holds(),
                closable=frozenset(ids)))
        if words:
            return False, self._batch_words(cards, cid, words)
        going, stuck, words = await self._batch_close_finished(cards)
        if words:
            return False, self._batch_words(cards, stuck, words)
        cards = [await self._board_call("get", cid) or {} for cid in ids]
        cid, words = await loop.run_in_executor(
            None, functools.partial(
                self._batch_broken_sync, cards, "", self._batch_holds(),
                going=frozenset(going)))
        if words:
            return False, self._batch_words(cards, cid, words)
        for card in cards:
            if str(card.get("merge_state") or "") == "merged":
                # The gate let it through: its branch holds commits main
                # lacks, so the mark is stale (the single press's lift).
                await self._board_call("record_merge", str(card["id"]), "")
                card["merge_state"] = card["merge_note"] = ""
        # No await from here until the group holds its cards.
        for card in cards:
            one = str(card["id"])
            if self._batch_of(one) or one in self._consults \
                    or one in (self._review_merge_pending or {}) \
                    or one in (getattr(self, "_merging", None) or {}):
                return False, self._batch_words(
                    cards, one, merges.REVIEW_MERGE_PENDING_REFUSAL)
        now = time.time()
        order = self._batch_order(cards)
        waiting = self._card_press_waiting or {}
        since_by = {c: (self._press_since(waiting[c]) if c in waiting
                        else now) for c in order}
        token = secrets.token_hex(8)
        batch = {
            "token": token, "root": root, "cards": order, "head": order[0],
            "titles": {str(c["id"]): str(c.get("title") or "")
                       for c in cards},
            "tips": {}, "branch": "", "path": "", "base": "", "kept": [],
            "reason": merges.public_text(reason, merges.BATCH_REASON_MAX),
            "by": "chief" if by == "chief" else "lead",
            "since": min(since_by.values()), "since_by": since_by,
            "from_line": sum(1 for c in order if c in waiting),
            "size": len(order), "left": 0, "round": 0, "unjudged": 0,
            "red": "", "again": "", "pressed_at": now}
        for one in order:
            self._drop_card_press_waiting(one)
            self._lane_meta_drop(one)
            self._lane_meta_set(one, pressed_at=now)
        self._review_merge_rounds = _without(
            getattr(self, "_review_merge_rounds", None), *order)
        self._batch_put(batch)
        self._batch_line_entry(batch["head"], root, batch["since"],
                               batch=token)
        await self._batch_tips_note(batch, cards)
        who = "the Chief Agent" if batch["by"] == "chief" else "Lead Agents"
        why = f": {batch['reason']}" if batch["reason"] else ""
        for one in order:
            await self._batch_note(one, merges.REVIEW_BATCH_JOIN_NOTE.format(
                self._batch_others(batch, one), who, why))
        await self._save_review_merge_state()
        await self._publish_board()
        ok, detail = await self._batch_start(token)
        return ok, detail

    async def _batch_tips_note(self, batch: dict, cards: list) -> None:
        """Remember each member's tip as joined, so a branch that moves while
        the group waits is noticed."""
        tips = {}
        for card in cards:
            branch = str(card.get("worktree_branch") or "")
            tips[str(card["id"])] = await self._merge_tip(
                batch["root"], f"refs/heads/{branch}")
        current = self._review_batches.get(batch["token"])
        if current:
            self._batch_put({**current, "tips": tips})

    async def _batch_close_finished(self, cards: list) -> tuple:
        """Close the finished assistants still sitting in members' terminals,
        as a single press does. `(ids whose terminal is going away, "", "")`,
        or `(set(), card id, words)` with nothing closed when one card's
        hold is nothing closing would clear."""
        loop = asyncio.get_running_loop()
        going: set = set()
        closing: list = []
        for card in cards:
            refusal = (await loop.run_in_executor(
                None, functools.partial(self._merge_gate_sync, card,
                                        landing_ok=True)))[0]
            if refusal not in self._FINISHED_HOLD_REFUSALS:
                continue
            sids = await loop.run_in_executor(
                None, self._finished_card_sessions_sync, card)
            if sids:
                closing.append((card, sids))
            elif await loop.run_in_executor(
                    None, self._card_link_gone_sync, card):
                going.add(str(card["id"]))
            else:
                return set(), str(card["id"]), refusal
        for card, sids in closing:
            closed = True
            for sid in sids:
                result = await self._close_finished_agent(card, sid)
                closed = closed and bool(result and result[0])
            if closed:
                going.add(str(card["id"]))
        return going, "", ""

    # -- the start: combine and one reviewer --

    async def _batch_start(self, token: str) -> tuple:
        """Start the waiting group's one reviewer, if it is its turn.
        `(ok, detail)`."""
        batch = self._review_batches.get(token)
        if batch is None:
            return False, ""
        head, root = batch["head"], batch["root"]
        queued_note = merges.REVIEW_BATCH_QUEUED_NOTE.format(
            len(batch["cards"]))
        if head not in (self._card_press_waiting or {}):
            return True, queued_note
        await self._line_facts_refresh()
        await self._lane_prepare(head, root)
        async with self._dispatch_lock:
            batch = self._review_batches.get(token)
            if batch is None or batch["head"] not in (
                    self._card_press_waiting or {}):
                return True, queued_note
            head = batch["head"]
            round_ = int(batch.get("round") or 0)
            if await self._review_merge_turn_taken(head, root) \
                    or self._restart_hold():
                self._press_turn_taken = self._press_turn_taken | {head}
                self._queue_review_merge(head, dispatch.PROJECT_BUSY_REFUSAL,
                                         round_, root=root)
                await self._publish_board()
                return True, queued_note
            if self._review_account()[0] is None:
                self._queue_review_merge(
                    head, merges.REVIEW_NO_ROOM_REFUSAL, round_, root=root,
                    room=True, room_until=self._review_account()[2])
                await self._publish_board()
                return True, merges.REVIEW_NO_ROOM_NOTE
            cards = await self._batch_cards(batch)
            # The off switch stops new groups, never one already under way.
            cid, words = await self._batch_broken(
                batch, cards, "start",
                switch=not (batch.get("started") or batch.get("path")))
            if words:
                return await self._batch_start_refused(batch, cid, words)
            if batch.get("path") and await asyncio.get_running_loop() \
                    .run_in_executor(None, self._session_inside,
                                     batch["path"]):
                # An earlier reviewer is still in the folder: one at a time.
                return await self._batch_start_refused(
                    batch, "", merges.SESSION_INSIDE_REFUSAL)
            if await self._lane_landing_missing(root):
                await self._batch_stop_all(batch, "blocked",
                                           merges.LANDING_SCRIPT_NOTE)
                return False, merges.LANDING_SCRIPT_NOTE
            self._batch_starting = token
            try:
                with self._standing_starting():
                    ok, detail = await self._batch_launch(batch, cards)
            finally:
                self._batch_starting = ""
        if ok:
            return True, detail
        batch = self._review_batches.get(token)
        if batch is None:
            return False, detail
        if dispatch.is_transient(detail) \
                or detail == merges.REVIEW_NO_ROOM_REFUSAL:
            await self._publish_board()
            return True, queued_note
        await self._batch_stop_all(
            batch, "blocked", merges.REVIEW_MERGE_REFUSED_NOTE.format(detail))
        return False, detail

    async def _batch_start_refused(self, batch: dict, cid: str,
                                   words: str) -> tuple:
        """A rule broke at the start: wait for a going assistant, else that
        card leaves, or the group is taken apart."""
        head = batch["head"]
        queued_note = merges.REVIEW_BATCH_QUEUED_NOTE.format(
            len(batch["cards"]))
        if words in (merges.MERGE_RUNNING_REFUSAL,
                     merges.PROJECT_MERGING_REFUSAL):
            return True, queued_note
        if words in _GOING:
            entry = self._card_press_waiting[head]
            began = entry.get("held_since") or time.time()
            self._card_press_waiting = {
                **self._card_press_waiting,
                head: {**entry, "held_since": began}}
            if time.time() - float(began) \
                    <= merges.CLOSING_FINISHED_WAIT_SECONDS:
                return True, queued_note
            words = merges.CLOSING_FINISHED_TIMEOUT_NOTE
        if not cid:
            await self._batch_split(batch, words)
            return False, words
        cards = await self._batch_cards(batch)
        await self._batch_member_out(batch, cid, words)
        return True, self._batch_words(cards, cid, words)

    async def _batch_launch(self, batch: dict, cards: list) -> tuple:
        """Combine (once per group) and open the reviewer. The caller holds
        `_dispatch_lock`."""
        if not batch.get("path"):
            batch, detail = await self._batch_combine(batch, cards)
            if batch is None:
                return (not detail), detail or merges.REVIEW_MERGE_QUEUED_NOTE
        token, head, root = batch["token"], batch["head"], batch["root"]
        path, branch = batch["path"], batch["branch"]
        card = await self._board_call("get", head)
        if card is None:
            return False, merges.NO_CARD_REFUSAL
        trunk = await self._landing_trunk(root)
        tip = await self._merge_tip(root, f"refs/heads/{branch}")
        if not trunk or not tip:
            return False, await self._trunk_why(root)
        refusal = await self._merge_uncarry(path)
        if refusal:
            return False, refusal
        loop = asyncio.get_running_loop()
        roots = await loop.run_in_executor(None, self._known_project_roots)
        items, head_rubric = [], {}
        for one in await self._batch_cards(batch):
            rubric = await self._plan_rubric_for(one, roots)
            if str(one["id"]) == head:
                head_rubric = rubric
            items.append({
                "id8": worktrees.short_id(one["id"]),
                "title": merges.public_text(one.get("title"),
                                            merges.MAX_TITLE_CHARS),
                "plan": str(one.get("plan_path") or ""),
                "tip": batch["tips"].get(str(one["id"])) or "",
                "rubric": dispatch.rubric_orders(rubric)})
        meta = self._lane_meta(head)
        resumed = bool(meta.get("resumed"))
        waited = str(meta.get("waited_tip") or "")
        plain = await self._lacks_skill(path, "claude", "review")
        prompt = dispatch.review_batch_prompt(
            items, skill_missing=plain, branch=branch, trunk=trunk, worktree=path,
            round_=int(batch.get("round") or 0),
            retry_note=str(batch.get("again") or ""),
            red_note=str(batch.get("red") or ""), kept=batch.get("kept") or (),
            resumed_note=(merges.REVIEW_RESUMED_ORDERS if resumed else ""),
            waited_note=(merges.REVIEW_WAITED_ORDERS.format(waited)
                         if waited else ""))
        ok, detail = await self._launch_reviewer(
            card, prompt=prompt, path=path, root=root,
            round_=int(batch.get("round") or 0), tip=tip,
            plan_rubric=head_rubric, line_since=float(batch["since"]),
            extra={"batch": token, "lanes": True})
        if not ok:
            return False, detail
        if resumed:
            self._lane_meta_set(head, resumed=False)
        if waited:
            self._lane_meta_set(head, waited_tip="")
        self._batch_put({**batch, "started": True})
        for one in batch["cards"]:
            self._lane_suite_skipped_set(one, True)
        others = self._lane_reviewing(root, but=head)
        if others:
            for one in list(batch["cards"]) + [c for c, _e in others]:
                self._lane_meta_set(one, beside=True)
        self._drop_card_press_waiting(head)
        self._drop_hold(head)
        await self._save_review_merge_state()
        self.track_event("review_batch_started", {
            "cards": len(batch["cards"]), "by": batch["by"],
            "from_line": int(batch.get("from_line") or 0)})
        await self._publish_board()
        logger.info("started one review of %d joined cards (%s)",
                    len(batch["cards"]), token[:8])
        return True, merges.REVIEW_BATCH_STARTED_NOTE.format(
            len(batch["cards"]))

    async def _batch_combine(self, batch: dict, cards: list) -> tuple:
        """Merge the members' branches into the group's own branch, in its own
        folder. `(batch, "")`; `(None, "")` when the group changed and waits
        again; `(None, words)` when it cannot be made."""
        root, token = batch["root"], batch["token"]
        trunk = await self._landing_trunk(root)
        base = await self._merge_tip(root, f"refs/heads/{trunk}") \
            if trunk else ""
        if not base:
            return None, await self._trunk_why(root)
        tips: dict = {}
        for card in cards:
            cid = str(card["id"])
            branch = str(card.get("worktree_branch") or "")
            tips[cid] = await self._merge_tip(root, f"refs/heads/{branch}")
            if not tips[cid]:
                await self._batch_member_out(batch, cid,
                                             merges.NO_BRANCH_REFUSAL)
                return None, ""
            folder = str(card.get("worktree_path") or "")
            if folder and await asyncio.get_running_loop().run_in_executor(
                    None, os.path.isdir, folder):
                ok, status, _why = await self._run_git(
                    merges.argv_status(folder), folder)
                if ok and status:
                    await self._batch_member_out(
                        batch, cid, merges.DIRTY_FOLDER_REFUSAL)
                    return None, ""
        folder = token
        if folder in self._batch_cleanup \
                or await asyncio.get_running_loop().run_in_executor(
                    None, os.path.lexists,
                    worktrees.worktree_dir(root, folder)) \
                or await self._merge_tip(
                    root,
                    f"refs/heads/{merges.BATCH_BRANCH_PREFIX}{folder[:8]}"):
            # A leftover of an interrupted try stands there: never reuse it.
            folder = secrets.token_hex(8)
        self._batch_building = self._batch_building | {folder}
        try:
            return await self._batch_build(batch, cards, folder, trunk, base,
                                           tips)
        finally:
            self._batch_building = self._batch_building - {folder}

    async def _batch_build(self, batch: dict, cards: list, folder: str,
                           trunk: str, base: str, tips: dict) -> tuple:
        """`_batch_combine`'s git half. The group is marked combined only
        once every merge is in; until then the folder and branch stand in the
        cleanup list, saved before either exists, so a restart, a cancel or a
        failed setup script leaves nothing behind."""
        root, token = batch["root"], batch["token"]
        branch = f"{merges.BATCH_BRANCH_PREFIX}{folder[:8]}"
        planned = worktrees.worktree_dir(root, folder)
        self._batch_cleanup = {**self._batch_cleanup, folder: {
            "root": root, "path": planned, "branch": branch, "base": base,
            "tips": sorted(tips.values()), "tries": 0}}
        await self._save_review_merge_state()
        ok, _o, why = await self._run_git(
            merges.argv_branch_create(root, branch, base), root)
        if not ok:
            return None, merges.FOLDER_FAILED_REFUSAL.format(why)
        stand_in = {"id": folder, "worktree_branch": branch, "root": root,
                    "tool": str(cards[0].get("tool") or ""),
                    "title": f"{len(cards)} joined cards"}
        path, _branch, error = await self._prepare_worktree(stand_in, root)
        if error:
            return None, merges.FOLDER_FAILED_REFUSAL.format(error)
        refusal = await self._merge_uncarry(path)
        if refusal:
            return None, refusal
        joined: list = []
        clashed: list = []
        waiting_on: list = []
        out: set = set()
        for card in cards:
            cid = str(card["id"])
            if out & set(board.parse_ids(card.get("blocked_by"))):
                # It waits for a card that did not join: it cannot either.
                out.add(cid)
                waiting_on.append(cid)
                continue
            ok, _o, why = await self._run_git(
                merges.argv_merge(
                    path, tips[cid], merges.merge_subject(card),
                    body=f"Card: {cid}\nBatch: {token[:8]}"),
                path, timeout=merges.MERGE_TIMEOUT_SECONDS,
                env=merges.merge_env())
            if ok:
                joined.append(cid)
                continue
            _r, listing, _w = await self._run_git(
                merges.argv_unmerged(path), path)
            files = merges.parse_paths_z(listing)
            await self._run_git(merges.argv_merge_abort(path), path)
            if not files:
                return None, merges.MERGE_FAILED_REFUSAL.format(why, trunk)
            out.add(cid)
            clashed.append((cid, files))
        built = {"folder": folder, "branch": branch, "path": path,
                 "base": base, "tips": tips}
        if not clashed:
            batch = {**batch, **built}
            self._batch_put(batch)
            self._batch_cleanup = _without(self._batch_cleanup, folder)
            await self._save_review_merge_state()
            return batch, ""
        kept = self._batch_without(batch, out)
        named = ", ".join(f'"{merges.lane_title(batch["titles"].get(c))}"'
                          for c in joined) or "the main line"
        for cid, files in clashed:
            await self._batch_note(cid, merges.REVIEW_BATCH_CLASH_NOTE.format(
                named, merges.listed(files)))
        for cid in waiting_on:
            await self._batch_note(cid, merges.REVIEW_BATCH_LEFT_NOTE.format(
                merges.REVIEW_BATCH_WAITS_REFUSAL))
        for cid in out:
            self._batch_line_entry(cid, root,
                                   batch["since_by"].get(cid) or time.time(),
                                   alone=True)
        if len(kept["cards"]) >= 2:
            # The group's folder already holds exactly the cards that stay.
            # A clashed first card keeps the entry just written for it.
            kept = {**kept, **built}
            self._batch_put(kept)
            self._batch_line_entry(kept["head"], root, kept["since"],
                                   batch=token)
            self._batch_cleanup = _without(self._batch_cleanup, folder)
            await self._save_review_merge_state()
            return kept, ""
        self._batch_drop(token)
        self._batch_clear_stages(kept["cards"])
        for cid in kept["cards"]:
            self._batch_line_entry(cid, root,
                                   batch["since_by"].get(cid) or time.time())
        self._batch_track(kept, "split")
        await self._save_review_merge_state()
        await self._publish_board()
        return None, ""

    # -- changing who is in --

    def _batch_retire(self, batch: dict) -> None:
        """The group's folder and branch are to be taken away."""
        if not batch.get("path"):
            return
        self._batch_cleanup = {**self._batch_cleanup,
                               batch.get("folder") or batch["token"]: {
            "root": batch["root"], "path": batch["path"],
            "branch": batch["branch"], "base": batch.get("base") or "",
            "tips": sorted(t for t in (batch.get("tips") or {}).values() if t),
            "tries": 0}}

    async def _batch_own_work(self, batch: dict) -> tuple:
        """`(the group branch when it holds the reviewer's own commits else
        "", the short ids its `Repairs:` lines name)`."""
        if not batch.get("path") or not batch.get("base"):
            return "", set()
        tips = [t for t in (batch.get("tips") or {}).values() if t]
        trunk = await self._merge_trunk(batch["root"])
        if trunk:
            # The reviewer brings main in: its commits are not the group's.
            tips.append(f"refs/heads/{trunk}")
        ok, out, _why = await self._run_git(
            merges.argv_batch_own(batch["root"], batch["base"],
                                  batch["branch"], tips), batch["root"])
        if not ok or not out.strip():
            return "", set()
        return batch["branch"], merges.parse_repairs(out)

    async def _batch_requeue(self, batch: dict, gone=(), *,
                             round_: "int | None" = None, again: str = "",
                             red: str = "") -> None:
        """What stays of a group goes back to the line. With a `round_` it is
        Dark Army's own next round, at the front. A group already combined is
        combined again under a new token."""
        old = batch
        # A regrouped branch is not the one an earlier "wait" reviewed.
        self._lane_meta_set(old["head"], waited_tip="")
        kept = self._batch_without(old, gone)
        kept_branch, repaired = await self._batch_own_work(old)
        stays = {worktrees.short_id(c) for c in kept["cards"]}
        self._batch_clear_stages(old["cards"])
        self._batch_retire(old)
        self._batch_drop(old["token"])
        root = old["root"]
        since_by = old.get("since_by") or {}
        if len(kept["cards"]) < 2:
            for cid in kept["cards"]:
                self._batch_line_entry(cid, root,
                                       since_by.get(cid) or time.time())
            self._batch_track(kept, "split")
        else:
            token = old["token"]
            if old.get("path"):
                token = secrets.token_hex(8)
                kept.update(token=token, path="", branch="", base="",
                            folder="")
                if kept_branch and repaired & stays:
                    kept["kept"] = list(old.get("kept") or []) + [kept_branch]
            kept["round"] = int(old.get("round") or 0) \
                if round_ is None else int(round_)
            kept.update(again=again, red=red, unjudged=0)
            self._batch_put(kept)
            self._batch_line_entry(
                kept["head"], root,
                0.0 if round_ is not None else kept["since"], batch=token)
            self._card_press_waiting[kept["head"]]["round"] = kept["round"]
        # Also for the card taken out: a later press must review it again.
        await self._batch_forget_ship(old, old["cards"])
        if old["token"] in self._review_batches \
                or kept.get("token") in self._review_batches:
            self._batch_put({**self._review_batches[kept["token"]],
                             "wrote": {}})
        await self._save_review_merge_state()
        await self._publish_board()
        self._schedule_agents_push()

    async def _batch_member_out(self, batch: dict, cid: str,
                                words: str) -> None:
        """One card's own refusal: it leaves, saying why; the rest go on."""
        await self._batch_block(cid,
                                merges.REVIEW_BATCH_LEFT_NOTE.format(words))
        await self._batch_requeue(batch, [cid])

    async def _batch_block(self, cid: str, note: str) -> None:
        card = await self._board_call("get", cid)
        if card is not None and str(card.get("column_name") or "") == "done" \
                and str(card.get("merge_state") or "") != "merged":
            await self._board_call("record_merge", cid, "blocked", note)
        await self._batch_note(cid, note)

    async def _batch_forget_ship(self, batch: dict, cards) -> None:
        """A SHIP given to a group that did not land covers the joined work,
        never a card's own branch: it must not merge that card later. Only a
        verdict this group wrote is cleared."""
        wrote = batch.get("wrote") or {}
        for cid in cards:
            if cid in wrote:
                await self._batch_clear_ship(cid, wrote[cid])

    async def _batch_clear_ship(self, cid: str, tip: str) -> None:
        card = await self._board_call("get", cid)
        if card and str(card.get("review_verdict") or "") == "ship" \
                and str(card.get("review_tip") or "") == tip:
            await self._board_call("record_review_verdict", cid, "", "", "")

    async def _batch_split(self, batch: dict, why: str) -> None:
        """Take the group apart: each card back to the line with its own
        place, judged alone."""
        self._lane_meta_set(batch["head"], waited_tip="")
        kept_branch, _repaired = await self._batch_own_work(batch)
        self._batch_clear_stages(batch["cards"])
        self._batch_retire(batch)
        self._batch_drop(batch["token"])
        note = merges.REVIEW_BATCH_SPLIT_NOTE.format(why.rstrip("."))
        if kept_branch:
            note += merges.REVIEW_BATCH_KEPT_BRANCH_NOTE.format(kept_branch)
        await self._batch_forget_ship(batch, batch["cards"])
        for cid in batch["cards"]:
            card = await self._board_call("get", cid)
            if card and str(card.get("column_name") or "") == "done":
                self._batch_line_entry(
                    cid, batch["root"],
                    (batch.get("since_by") or {}).get(cid) or time.time(),
                    alone=True)
            await self._batch_note(cid, note)
        self._batch_track(batch, "split")
        await self._save_review_merge_state()
        await self._publish_board()
        self._schedule_agents_push()

    async def _batch_stop_all(self, batch: dict, state: str,
                              note: str) -> None:
        """The machine is in the way: the same words on every card and a
        stop, because one by one would meet the same wall."""
        kept_branch, _repaired = await self._batch_own_work(batch)
        self._batch_clear_stages(batch["cards"])
        self._batch_retire(batch)
        self._batch_drop(batch["token"])
        await self._batch_forget_ship(batch, batch["cards"])
        for cid in batch["cards"]:
            card = await self._board_call("get", cid)
            if card is not None \
                    and str(card.get("merge_state") or "") != "merged":
                await self._board_call("record_merge", cid, state, note)
            if kept_branch:
                await self._batch_note(
                    cid, note + merges.REVIEW_BATCH_KEPT_BRANCH_NOTE.format(
                        kept_branch))
        self._batch_track(batch, "stopped")
        await self._save_review_merge_state()
        await self._publish_board()

    async def _batch_take_out(self, card_id: str, words: str = "") -> bool:
        """Take one card out of a group that still waits, with a note when
        there are `words`. False, with nothing changed, when the group is
        being combined or has left the line: a card said to be out then would
        be reviewed and merged all the same. Under the lock the start holds,
        so neither ever works on the other's half."""
        batch = self._batch_of(card_id)
        if batch is None or batch["token"] == self._batch_starting:
            return False
        async with self._dispatch_lock:
            batch = self._batch_of(card_id)
            if batch is None or batch["head"] not in (
                    self._card_press_waiting or {}):
                return False
            if words:
                await self._batch_note(
                    card_id, merges.REVIEW_BATCH_LEFT_NOTE.format(words))
            await self._batch_requeue(batch, [card_id])
        return True

    # -- the line's own pass --

    async def _batch_flush_waiting(self, cid: str, entry: dict) -> bool:
        """The queued head on the agents push. True when something moved that
        nothing else published."""
        batch = self._review_batches.get(str(entry.get("batch") or ""))
        if batch is None or batch["head"] != cid:
            self._card_press_waiting = {
                **self._card_press_waiting,
                cid: {k: v for k, v in entry.items() if k != "batch"}}
            return True
        if batch["token"] == self._batch_starting:
            return False  # a press is combining it right now
        for one in batch["cards"]:
            card = await self._board_call("get", one)
            if card is None or str(card.get("column_name") or "") != "done":
                return await self._batch_take_out(one,
                                                  merges.NOT_DONE_REFUSAL)
        head_card = await self._board_call("get", cid)
        kept = self._press_held_marks.get(cid)
        loop = asyncio.get_running_loop()
        mark = await loop.run_in_executor(
            None, self._press_line_mark_sync, cid, head_card)
        if kept is not None and mark is not None and kept[0] == mark \
                and time.monotonic() - kept[1] < self.PRESS_RETRY_SECONDS \
                and not entry.get("room"):
            return False
        if not batch.get("path"):
            for one in batch["cards"]:
                card = await self._board_call("get", one) or {}
                now_tip = await self._merge_tip(
                    batch["root"],
                    f"refs/heads/{card.get('worktree_branch') or ''}")
                was = batch["tips"].get(one)
                if now_tip and was and now_tip != was:
                    return await self._batch_take_out(
                        one, merges.TIP_CHANGED_REFUSAL)
        self._press_turn_taken = self._press_turn_taken - {cid}
        await self._batch_start(batch["token"])
        if mark is not None and cid in self._press_turn_taken:
            self._press_held_marks = {**self._press_held_marks,
                                      cid: (mark, time.monotonic())}
        return False

    # -- the answer --

    async def _batch_from_answer(self, card_id: str, entry: dict,
                                 text: str) -> None:
        """The one reviewer's answer: a verdict for every card at its own
        tip, before anything of the head's is touched."""
        self._drop_hold(card_id)
        batch = self._review_batches.get(str(entry.get("batch") or ""))
        if batch is None:
            return
        session_id = str(entry.get("session_id") or "")
        try:
            await self._batch_judge(batch, card_id, entry, text)
        finally:
            # Also after no usable verdict: the repeat opens its own.
            if session_id:
                try:
                    await self.close_session_terminal(session_id,
                                                      check_stopped=False)
                except Exception:
                    logger.debug("group review: closing the reviewer failed",
                                 exc_info=True)

    async def _batch_judge(self, batch: dict, card_id: str, entry: dict,
                           text: str) -> None:
        if merges.asked_to_wait(text):
            await self._batch_waiting(batch, entry)
            return
        self._lane_meta_set(batch["head"], slow_line=0)
        by_short = {worktrees.short_id(c): c for c in batch["cards"]}
        answer = merges.parse_batch_answer(text, list(by_short))
        verdict = answer["verdict"]
        if not verdict:
            await self._batch_unjudged(
                batch, entry, "the helper answered without a verdict")
            return
        missing = {by_short[s]: m for s, m in answer["missing"].items() if m}
        if missing:
            said = "; ".join(
                f"CARD {worktrees.short_id(c)} ({', '.join(m)})"
                for c, m in missing.items())
            await self._batch_unjudged(
                batch, entry,
                f"the review said SHIP without a full form for {said}")
            return
        held = (self._card_press_waiting or {}).get(card_id)
        if held and held.get("repeat"):
            self._drop_card_press_waiting(card_id)
        began = float(entry.get("started") or time.time())
        for cid in batch["cards"]:
            meta = self._lane_meta(cid)
            self._lane_meta_set(
                cid, rounds=int(meta.get("rounds") or 0) + 1,
                review_seconds=float(meta.get("review_seconds") or 0.0)
                + max(0.0, time.time() - began))
        # What a member itself no longer allows, whatever the reviewer said.
        own: dict = {}
        for cid in batch["cards"]:
            card = await self._board_call("get", cid)
            if card is None or str(card.get("column_name") or "") != "done":
                own[cid] = merges.NOT_DONE_REFUSAL
                continue
            tip = await self._merge_tip(
                batch["root"],
                f"refs/heads/{card.get('worktree_branch') or ''}")
            if tip != batch["tips"].get(cid):
                own[cid] = merges.TIP_CHANGED_REFUSAL
        if verdict == "stop":
            await self._batch_answer_stop(batch, answer, by_short, own)
        else:
            await self._batch_answer_ship(batch, entry, answer, by_short,
                                          own, text)

    async def _batch_answer_stop(self, batch: dict, answer: dict,
                                 by_short: dict, own: dict) -> None:
        faults = {by_short[s]: why for s, why in answer["faults"].items()}
        for cid, why in faults.items():
            if cid in own:
                continue
            why = merges.public_text(why or answer["reason"])
            await self._board_call("record_review_verdict", cid, "stop",
                                   batch["tips"].get(cid) or "", "")
            await self._batch_block(
                cid, merges.REVIEW_BATCH_AT_FAULT_NOTE.format(why))
            self._chief_review_stopped(cid)
            card = await self._board_call("get", cid)
            if card is not None:
                self._log_card_event(card, "card_review_verdict",
                                     verdict="stop", door="",
                                     risk=await self._stored_change_risk(cid))
        gone = set(faults) | set(own)
        reason = merges.public_text(answer["reason"]) or "no reason given"
        if not gone:
            await self._batch_split(
                batch, f"the review said STOP and blamed no card: {reason}")
            return
        for cid, words in own.items():
            await self._batch_block(
                cid, merges.REVIEW_BATCH_LEFT_NOTE.format(words))
        await self._batch_next_round(
            batch, gone, again=f"cards were taken out: {reason}")

    async def _batch_next_round(self, batch: dict, gone=(), *,
                                again: str = "", red: str = "") -> None:
        """Dark Army's own next round of a group, inside the rounds a single
        card has; past them the group is taken apart."""
        next_round = int(batch.get("round") or 0) + 1
        if next_round >= merges.REVIEW_MERGE_MAX_ROUNDS:
            kept = self._batch_without(batch, gone)
            # A card leaving here may be the one holding the group's stage.
            self._batch_clear_stages(gone)
            await self._batch_forget_ship(batch, gone)
            await self._batch_split(
                kept, "it used all its rounds" if not red
                else f"the checks still fail: {red}")
            return
        await self._batch_requeue(batch, gone, round_=next_round,
                                  again=again, red=red)

    async def _batch_answer_ship(self, batch: dict, entry: dict,
                                 answer: dict, by_short: dict, own: dict,
                                 text: str) -> None:
        for short, cid in by_short.items():
            if cid in own:
                continue
            card = await self._board_call("get", cid)
            if card is None:
                continue
            tip = batch["tips"].get(cid) or ""
            # Remembered before it is written, so a restart can take it back.
            batch = {**batch, "wrote": {**(batch.get("wrote") or {}),
                                        cid: tip}}
            self._batch_put(batch)
            await self._save_review_merge_state()
            plan_door = str((await self._plan_rubric_for(card)).get("door")
                            or "")
            settled = merges.settle_door(answer["rubrics"][short], plan_door)
            stored = merges.rubric_json(settled, tip, plan_door)
            await self._board_call("record_review_verdict", cid, "ship", tip,
                                   stored)
            self._log_merge_scrub(card, "VERDICT: SHIP\n"
                                  + answer["blocks"][short])
            await self._batch_note(
                cid, f"VERDICT: SHIP\n{answer['blocks'][short]}")
            self._log_card_event(
                card, "card_review_verdict", verdict="ship",
                door=str(settled.get("door") or ""),
                risk=await self._stored_change_risk(cid))
        if own:
            for cid, words in own.items():
                await self._batch_block(
                    cid, merges.REVIEW_BATCH_LEFT_NOTE.format(words))
            await self._batch_next_round(
                batch, set(own),
                again="a card left after the review, so the rest are joined "
                      "again")
            return
        tip = await self._merge_tip(batch["root"],
                                    f"refs/heads/{batch['branch']}")
        if not tip:
            await self._batch_stop_all(
                batch, "blocked", merges.REVIEW_MERGE_TIP_UNREAD_NOTE)
            return
        head = batch["head"]
        pressed = entry.get("review_since") or entry.get("started")
        self._review_merge_pending = {
            **(self._review_merge_pending or {}), head: {
                **({"review_since": pressed} if pressed else {}),
                "tip": tip,
                "session_id": str(entry.get("session_id") or ""),
                "since": time.time(),
                "round": int(batch.get("round") or 0),
                "root": batch["root"], "lanes": True,
                "title": str(batch["titles"].get(head) or ""),
                "batch": batch["token"]}}
        await self._save_review_merge_state()

    async def _batch_unjudged(self, batch: dict, entry: dict,
                              why: str) -> None:
        """An end with no usable verdict: one more try, then apart."""
        tries = int(batch.get("unjudged") or 0) + 1
        await self._batch_note(batch["head"], why + ".")
        if tries >= UNJUDGED_MOST:
            await self._batch_split(batch, why)
            return
        head = batch["head"]
        since = entry.get("line_since")
        self._batch_put({**batch, "unjudged": tries})
        self._batch_line_entry(
            head, batch["root"],
            float(batch["since"] if since is None else since),
            batch=batch["token"], repeat=True)
        await self._save_review_merge_state()
        await self._publish_board()
        self._schedule_agents_push()

    async def _batch_waiting(self, batch: dict, entry: dict) -> None:
        """The group's reviewer answered `VERDICT: WAIT`: the group keeps its
        folder and its place, inside a single card's bound."""
        head = batch["head"]
        repeats = int(self._lane_meta(head).get("slow_line") or 0) + 1
        self._lane_meta_set(head, slow_line=repeats)
        if repeats > MAX_SLOW_LINE_REPEATS:
            self._track_review_unjudged("slow_line", "stopped", repeats)
            await self._batch_stop_all(batch, "blocked",
                                       merges.REVIEW_SLOW_LINE_NOTE)
            return
        since = entry.get("line_since")
        self._batch_line_entry(
            head, batch["root"],
            float(batch["since"] if since is None else since),
            batch=batch["token"], repeat=True)
        tip = await self._merge_tip(batch["root"],
                                    f"refs/heads/{batch['branch']}")
        self._lane_meta_set(head, waited_tip=tip)
        await self._batch_note(head, merges.REVIEW_SLOW_LINE_REQUEUED_NOTE)
        self._track_review_unjudged("slow_line", "requeued", repeats)
        await self._save_review_merge_state()
        await self._publish_board()
        self._schedule_agents_push()

    async def _batch_review_ended(self, cid: str, entry: dict, card) -> bool:
        """A group's consult marked ended with no answer
        (`daemon_review_limits`). A usage limit keeps the group and its
        place, as a single card's."""
        batch = self._review_batches.get(str(entry.get("batch") or ""))
        if batch is None:
            self._pop_review(cid)
            return True
        if self._review_card_gone(card):
            self._pop_review(cid)
            await self._batch_requeue(batch, [cid])
            return True
        sid = str(entry.get("session_id") or "")
        stop = self._review_limit_stops.get(sid) if sid else None
        if stop:
            return await self._repeat_stopped_review(cid, entry, sid, stop)
        self._pop_review(cid)
        await self._batch_unjudged(batch, entry,
                                   "the helper left without answering")
        return True

    # -- the landing --

    async def _batch_flush_pending(self, cid: str, entry: dict) -> bool:
        """The group's pending SHIP on the agents push. True when something
        changed."""
        batch = self._review_batches.get(str(entry.get("batch") or ""))
        if batch is None or batch["head"] != cid:
            await self._review_merge_stop(cid,
                                          merges.REVIEW_MERGE_TIP_MOVED_NOTE)
            return True
        loop = asyncio.get_running_loop()
        tip = await self._merge_tip(batch["root"],
                                    f"refs/heads/{batch['branch']}")

        def timed_out() -> bool:
            began = entry.get("held_since") \
                or self._lane_hold_pending(cid, entry)
            return time.time() - float(began) \
                > merges.REVIEW_MERGE_WAIT_SECONDS

        if not tip:
            if not timed_out():
                return False
            await self._batch_stop_all(
                batch, "blocked", merges.REVIEW_MERGE_TIP_UNREAD_NOTE)
            return True
        if tip != str(entry.get("tip") or ""):
            await self._batch_stop_all(
                batch, "blocked", merges.REVIEW_MERGE_TIP_MOVED_NOTE)
            return True
        trunk = await self._merge_trunk(batch["root"])
        if trunk:
            base = await self._merge_tip(batch["root"], f"refs/heads/{trunk}")
            held, _o, _w = await self._run_git(
                worktrees.argv_is_ancestor(batch["root"], tip, base),
                batch["root"])
            if base and held:
                # Main already holds the group (a restart between the move
                # and the records): record the cards, judge nothing again.
                if await self._batch_missing(batch, tip):
                    await self._batch_split(batch, _NOT_HELD)
                    return True
                self._drop_review_merge_pending(cid)
                await self._batch_land(batch, trunk, "", "", False)
                await self._batch_after_landing(batch)
                return True
        cards = await self._batch_cards(batch)
        one, words = await self._batch_broken(batch, cards, "land")
        # Whose folder to ask who is in the way: the broken member's own,
        # else the group's.
        stuck = next((c for c in cards
                      if str(c.get("id")) == (one or cid)), {"id": cid})
        where = str((one and stuck.get("worktree_path")) or batch["path"])
        if not words and (await loop.run_in_executor(
                None, self._folder_holder_sync, batch["path"]))[0] is not None:
            words = merges.SESSION_INSIDE_REFUSAL
        forgot = False
        if words in ("", merges.PROJECT_MERGING_REFUSAL):
            forgot = self._forget_merge_holder(cid)
            entry = self._lane_unhold_pending(cid, entry)
        if words == merges.PROJECT_MERGING_REFUSAL:
            return forgot
        if words in _LAND_WAITING:
            late = timed_out()
            holder = await loop.run_in_executor(
                None, self._merge_holder_sync,
                stuck, words, where,
                str(entry.get("session_id") or ""))
            changed = self._note_merge_holder(cid, holder)
            if not late:
                return changed
            await self._batch_stop_all(
                batch, "blocked", merges.review_merge_timeout_note(holder))
            self._forget_merge_holder(cid)
            self.analytics().track("merge_wait_timed_out", {
                "holder": holder[0], "joined": True})
            return True
        if words:
            if one:
                await self._batch_block(
                    one, merges.REVIEW_BATCH_LEFT_NOTE.format(words))
                await self._batch_next_round(
                    batch, [one], again=f"a card was taken out: {words}")
            else:
                await self._batch_stop_all(
                    batch, "blocked",
                    merges.REVIEW_MERGE_REFUSED_NOTE.format(words))
            return True
        self._drop_review_merge_pending(cid)
        # On disk before the merge starts, so a restart lands it again.
        self._review_merge_landing = {
            **(self._review_merge_landing or {}), cid: dict(entry)}
        await self._save_review_merge_state()
        started = False
        try:
            with self._standing_starting():
                started = await self._merge_batch_start(batch)
        finally:
            if not started:
                # Another merge got in first, or the board could not be
                # written: the SHIP keeps its place and lands on a later pass.
                self._review_merge_landing = _without(
                    self._review_merge_landing, cid)
                self._review_merge_pending = {
                    **(self._review_merge_pending or {}), cid: entry}
        return True

    async def _merge_batch_start(self, batch: dict) -> bool:
        """Put every member under one merge and start the landing task. False
        when another merge of the project got in first."""
        root, head = batch["root"], batch["head"]
        landed = (self._review_merge_landing or {}).get(head) or {}
        reviewed = str(landed.get("tip") or "")
        pressed = landed.get("review_since")
        if any(self._merging_refusal(cid, root) for cid in batch["cards"]):
            return False
        token = secrets.token_hex(8)
        merging = dict(getattr(self, "_merging", None) or {})
        now = time.time()
        for cid in batch["cards"]:
            merging[cid] = {"root": root, "since": now, "token": token,
                            "lanes": True, "batch": batch["token"],
                            "title": str(batch["titles"].get(cid) or "")}
            if pressed:
                merging[cid]["review_since"] = pressed
        self._merging = merging
        auto = dict(getattr(self, "_review_merge_auto", None) or {})
        for cid in batch["cards"]:
            auto[cid] = int(batch.get("round") or 0)
        self._review_merge_auto = auto
        try:
            for cid in batch["cards"]:
                await self._board_call("record_merge", cid, "", "")
            await self._publish_board()
        except BaseException:
            for cid in batch["cards"]:
                self._pop_merging(cid, token)
            raise
        task = asyncio.ensure_future(
            self._merge_batch_land(batch, head, token, reviewed))
        self._merge_tasks.add(task)
        task.add_done_callback(self._merge_tasks.discard)
        return True

    async def _merge_batch_land(self, batch: dict, head: str, token: str,
                                reviewed: str) -> None:
        """The detached landing. Never raises."""
        cancelled = False
        try:
            await self._merge_batch_run(batch, reviewed)
        except asyncio.CancelledError:
            cancelled = True
            raise
        except Exception:
            logger.warning("the merge of group %s failed",
                           batch["token"][:8], exc_info=True)
            self._batch_results[batch["token"]] = (
                "stop", "blocked", merges.GIT_FAILED_REFUSAL.format(
                    "an unexpected error"))
        finally:
            for cid in batch["cards"]:
                self._pop_merging(cid, token)
            try:
                if not cancelled:
                    await self._batch_after_landing(batch)
            except Exception:
                logger.warning("group %s: its landing could not be settled",
                               batch["token"][:8], exc_info=True)
            self._schedule_agents_push()
            try:
                await self._publish_board()
            except Exception:
                logger.debug("could not publish after a merge", exc_info=True)

    async def _batch_missing(self, batch: dict, tip: str) -> list:
        """The members whose joined commit the group's `tip` no longer holds:
        a rebuilt branch never records them."""
        missing = []
        for cid in batch["cards"]:
            own = batch["tips"].get(cid) or ""
            held = False
            if own and tip:
                held, _o, _w = await self._run_git(
                    worktrees.argv_is_ancestor(batch["root"], own, tip),
                    batch["root"])
            if not held:
                missing.append(cid)
        return missing

    async def _merge_batch_run(self, batch: dict, reviewed: str) -> None:
        """The group's folder, then `_merge_commit_and_move` with the group's
        stops, last look and bookkeeping."""
        root, head, token = batch["root"], batch["head"], batch["token"]
        branch, path = batch["branch"], batch["path"]
        loop = asyncio.get_running_loop()

        def stop(state: str, note: str) -> None:
            self._batch_results.setdefault(token, ("stop", state, note))

        card = await self._board_call("get", head)
        if card is None:
            stop("blocked", merges.NO_CARD_REFUSAL)
            return
        if not await loop.run_in_executor(None, os.path.isdir, path):
            path, _b, error = await self._prepare_worktree(
                {"id": batch.get("folder") or token,
                 "worktree_branch": branch, "root": root,
                 "tool": str(card.get("tool") or "")}, root)
            if error:
                stop("blocked", merges.FOLDER_FAILED_REFUSAL.format(error))
                return
        if await self._merge_markers(path, merges.MID_MERGE_MARKERS):
            stop("blocked", merges.MID_MERGE_REFUSAL)
            return
        ok, status, _why = await self._run_git(merges.argv_status(path), path)
        if not ok:
            stop("blocked", merges.GIT_FAILED_REFUSAL.format(
                work_record.GIT_FAILED_REASON))
            return
        if status:
            stop("blocked", merges.DIRTY_FOLDER_REFUSAL)
            return
        trunk = await self._landing_trunk(root)
        if not trunk:
            stop("blocked", await self._trunk_why(root))
            return
        base_tip = await self._merge_tip(root, f"refs/heads/{trunk}")
        tip = await self._merge_tip(root, f"refs/heads/{branch}")
        if not base_tip or not tip:
            stop("blocked", merges.GIT_FAILED_REFUSAL.format(
                work_record.GIT_FAILED_REASON))
            return
        if tip != reviewed:
            stop("blocked", merges.TIP_CHANGED_REFUSAL)
            return
        if await self._batch_missing(batch, tip):
            self._batch_results[token] = ("split", _NOT_HELD)
            return

        async def abandon(state: str, note: str, reason: str = "") -> None:
            if await self._merge_back_to_branch(path, branch):
                stop(state, note)
            else:
                stop("blocked", merges.DETACHED_NOTE.format(path))

        async def put_back() -> None:
            if not await self._merge_back_to_branch(path, branch):
                self._landing_result = _without(self._landing_result, head)
                stop("blocked", merges.DETACHED_NOTE.format(path))

        async def recheck() -> str:
            if await self._merge_tip(root, f"refs/heads/{branch}") != reviewed:
                stop("blocked", merges.TIP_CHANGED_REFUSAL)
                return merges.TIP_CHANGED_REFUSAL
            cards = await self._batch_cards(batch)
            for one in cards:
                cid = str(one["id"])
                words = await loop.run_in_executor(
                    None, self._merge_recheck_sync, one,
                    batch["tips"].get(cid) or "")
                if words:
                    self._batch_results[token] = ("member", cid, words)
                    return words
            cid, words = await self._batch_broken(batch, cards, "final")
            if words:
                self._batch_results[token] = ("member", cid, words)
            return words

        async def land(merge_tip: str, carried: str, unchecked: bool) -> None:
            await self._batch_land(batch, trunk, merge_tip, carried,
                                   unchecked)

        cards = await self._batch_cards(batch)
        contained, _o, _w = await self._run_git(
            worktrees.argv_is_ancestor(root, tip, base_tip), root)
        if contained:
            await self._batch_land(batch, trunk, "", "", False)
            return
        bodies = [(c, batch["tips"].get(str(c["id"])) or "") for c in cards]
        await self._merge_commit_and_move(_LandJob(
            cid=head, card=card, root=root, path=path, branch=branch,
            tip=tip, trunk=trunk, base_tip=base_tip,
            subject=merges.batch_subject(token, len(cards)),
            body=merges.batch_body(bodies), lanes=True, check_landing=True,
            abandon=abandon, put_back=put_back, recheck=recheck, land=land))

    async def _batch_land(self, batch: dict, trunk: str, merge_tip: str,
                          carried: str, unchecked: bool) -> None:
        """Main holds the group: every card is recorded merged, one card's
        bookkeeping never stopping the next."""
        self._batch_results[batch["token"]] = ("merged",)
        root = batch["root"]
        main = await self._merge_tip(root, f"refs/heads/{trunk}")
        for cid in batch["cards"]:
            try:
                card = await self._board_call("get", cid)
                if card is None \
                        or str(card.get("merge_state") or "") == "merged":
                    continue
                name = str(card.get("worktree_branch") or "")
                now_tip = await self._merge_tip(root, f"refs/heads/{name}") \
                    if name else ""
                # A branch already deleted leaves the joined commit to judge
                # by; one that only fails to read keeps the card out.
                gone = not name or (not now_tip and await self._batch_gone(
                    root, name))
                own = batch["tips"].get(cid) or ""
                held = bool(main and own and (now_tip or gone))
                for tip in (own, now_tip):
                    if held and tip:
                        held, _o, _w = await self._run_git(
                            worktrees.argv_is_ancestor(root, tip, main), root)
                if not held:
                    # Main lacks something of this card: never read merged.
                    await self._batch_block(
                        cid, merges.REVIEW_BATCH_LEFT_NOTE.format(
                            merges.TIP_CHANGED_REFUSAL))
                    continue
                note = (merges.MERGED_NOTE.format(trunk, merge_tip[:8])
                        + carried if merge_tip
                        else merges.ALREADY_MERGED_NOTE)
                note += merges.REVIEW_BATCH_MERGED_SUFFIX.format(
                    self._batch_others(batch, cid))
                await self._merge_land(
                    card, root, str(card.get("worktree_path") or ""),
                    str(card.get("worktree_branch") or ""), trunk, note,
                    unchecked=unchecked,
                    branch_tip=batch["tips"].get(cid) or "",
                    merge_tip=merge_tip, batch=len(batch["cards"]))
            except Exception:
                logger.warning("group %s: could not record card %s as merged",
                               batch["token"][:8], cid[:8], exc_info=True)

    async def _batch_gone(self, root: str, branch: str) -> bool:
        """True only when git answers and lists no such branch."""
        ok, out, _why = await self._run_git(
            work_record._git_read(root) + [
                "for-each-ref", "--format=%(refname)",
                f"refs/heads/{branch}"], root)
        return ok and not out.strip()

    async def _batch_after_landing(self, batch: dict) -> None:
        """What the landing came to, for the group as a whole."""
        token, head = batch["token"], batch["head"]
        landing = (self._review_merge_landing or {}).get(head) or {}
        lane = (self._landing_result or {}).get(head)
        self._review_merge_landing = _without(self._review_merge_landing, head)
        self._landing_result = _without(self._landing_result, head)
        self._landing_checked = _without(self._landing_checked, head)
        self._review_merge_auto = _without(
            getattr(self, "_review_merge_auto", None), *batch["cards"])
        result = self._batch_results.pop(token, None)
        kind = result[0] if result else ""
        if kind == "merged":
            self._batch_retire(batch)
            self._batch_drop(token)
            for cid in batch["cards"]:
                self._lane_meta_drop(cid)
            self._batch_track(batch, "merged")
            await self._save_review_merge_state()
            return
        if kind == "split":
            await self._batch_split(batch, result[1])
            return
        if kind == "member":
            _kind, cid, words = result
            if cid:
                await self._batch_block(
                    cid, merges.REVIEW_BATCH_LEFT_NOTE.format(words))
                await self._batch_next_round(
                    batch, [cid], again=f"a card was taken out: {words}")
            else:
                await self._batch_stop_all(
                    batch, "blocked",
                    merges.REVIEW_MERGE_REFUSED_NOTE.format(words))
            return
        if lane and lane[0] == "busy":
            tries = int(landing.get("tries") or 0) + 1
            if tries >= merges.LANDING_RETRIES:
                await self._batch_stop_all(
                    batch, "blocked",
                    merges.LANDING_BUSY_NOTE if lane[1] == "lock"
                    else merges.LANDING_MOVED_NOTE)
                return
            entry = {k: v for k, v in landing.items() if k != "held_since"}
            self._review_merge_pending = {
                **(self._review_merge_pending or {}),
                head: {**entry, "tries": tries}}
            await self._save_review_merge_state()
            return
        next_round = int(batch.get("round") or 0) + 1
        overtaken = bool(
            (lane and lane[0] == "related")
            or (kind == "stop" and (result[1] == "conflict"
                                    or merges.trunk_moved(result[2]))))
        if overtaken:
            if next_round >= merges.REVIEW_MERGE_MAX_ROUNDS:
                await self._batch_stop_all(
                    batch, "blocked",
                    result[2] if kind == "stop"
                    else merges.LANDING_ROUNDS_NOTE)
                return
            again = (merges.LANDED_FIRST_NOTE.format(
                merges.lane_title(lane[1])) if lane else result[2])
            await self._batch_requeue(batch, round_=next_round, again=again)
            return
        if lane and lane[0] == "red":
            await self._batch_next_round(batch, red=lane[1])
            return
        if kind == "stop":
            await self._batch_stop_all(batch, result[1], result[2])
            return
        await self._batch_stop_all(
            batch, "blocked", merges.GIT_FAILED_REFUSAL.format(
                work_record.GIT_FAILED_REASON))

    # -- the sweep --

    async def _batch_sweep(self) -> None:
        """From the agents push: a group whose head is in no stage for
        `LOST_SECONDS` is taken apart, and retired folders are removed."""
        if self._board is None:
            return
        now = time.time()
        for token, batch in list(self._review_batches.items()):
            head = batch["head"]
            if head not in (getattr(self, "_merging", None) or {}) \
                    and not self._dispatch_lock.locked() \
                    and await self._board_call("get", head) is None:
                # The first card was deleted: the others carry on.
                await self._batch_requeue(batch, [head])
                continue
            staged = any(head in (table or {}) for table in (
                self._card_press_waiting, self._consults,
                self._review_merge_pending, self._review_merge_landing,
                getattr(self, "_merging", None))) \
                or self._dispatch_lock.locked()
            if staged:
                self._batch_absent_since = _without(self._batch_absent_since,
                                                    token)
                continue
            since = self._batch_absent_since.get(token)
            if since is None:
                self._batch_absent_since = {
                    **self._batch_absent_since, token: now}
            elif now - since >= LOST_SECONDS:
                await self._batch_split(batch, "Dark Army lost track of it")
        for cid, tip in list(self._batch_unwrite.items()):
            await self._batch_clear_ship(cid, tip)
            self._batch_unwrite = _without(self._batch_unwrite, cid)
        # Removing a folder can take minutes: never on the agents push.
        task = self._batch_cleanup_task
        if (task is None or task.done()) and any(
                token not in self._batch_building
                and float(row.get("not_before") or 0) <= now
                for token, row in self._batch_cleanup.items()):
            self._batch_cleanup_task = asyncio.ensure_future(
                self._batch_clean())

    async def _batch_clean(self) -> None:
        """Every retired folder, one after another. Never raises."""
        for token, row in list(self._batch_cleanup.items()):
            # A removal before this one can take minutes: only a row that
            # still stands as listed is acted on.
            if token in self._batch_building \
                    or self._batch_cleanup.get(token) is not row \
                    or float(row.get("not_before") or 0) > time.time():
                continue
            try:
                await self._batch_remove_folder(token, row)
            except Exception:
                logger.warning("could not remove group folder %s",
                               token[:8], exc_info=True)
        await self._save_review_merge_state()

    def _batch_branches(self) -> frozenset:
        """The branches of live groups and of folders still to remove: the
        only `review-batch/` ones the Worktrees read hides."""
        rows = list((self._review_batches or {}).values()) \
            + list((self._batch_cleanup or {}).values())
        return frozenset(r["branch"] for r in rows if r.get("branch"))

    def _batch_live_paths(self) -> set:
        return {os.path.realpath(p) for p in [
                    b.get("path") for b in
                    (self._review_batches or {}).values()] + [
                    worktrees.worktree_dir(row["root"], token)
                    for token, row in (self._batch_cleanup or {}).items()
                    if token in self._batch_building] if p}

    def _batch_folder_state_sync(self, token: str, row: dict) -> str:
        """`busy`, `gone` (no folder), `foreign` or `ours`. **Executor.**"""
        root, path = row["root"], row["path"]
        if not os.path.lexists(path):
            return "gone"
        if os.path.islink(path) or not worktrees.inside(root, path) \
                or os.path.realpath(path) != os.path.realpath(
                    worktrees.worktree_dir(root, token)):
            return "foreign"
        return "busy" if self._session_inside(path) else "ours"

    async def _batch_remove_folder(self, token: str, row: dict) -> None:
        """Take a retired group's folder away as a card's is: identity
        re-checked, never `--force`; then its branch, kept where it holds the
        reviewer's own commits and main does not."""
        loop = asyncio.get_running_loop()
        root, path, branch = row["root"], row["path"], row["branch"]
        state = await loop.run_in_executor(
            None, self._batch_folder_state_sync, token, row)
        if state == "busy":
            return

        def live() -> bool:
            """A live group holds this folder or branch: never touched."""
            real = os.path.realpath(path)
            return any(
                b.get("branch") == branch
                or (b.get("path") and os.path.realpath(b["path"]) == real)
                for b in (self._review_batches or {}).values())

        def forget() -> None:
            self._batch_cleanup = _without(self._batch_cleanup, token)

        def again() -> None:
            tries = int(row.get("tries") or 0) + 1
            if tries >= CLEANUP_TRIES:
                logger.info("kept the group folder %s", path)
                forget()
                return
            self._batch_cleanup = {**self._batch_cleanup, token: {
                **row, "tries": tries,
                "not_before": time.time() + CLEANUP_RETRY_SECONDS * tries}}

        if state == "foreign" or live():
            forget()
            return
        if state == "ours":
            ok, out, _why = await self._run_git(
                worktrees.argv_worktree_list(root), root)
            if not ok:
                return again()
            held = merges.parse_worktree_branches(
                out.decode("utf-8", "replace"))
            real = await loop.run_in_executor(None, os.path.realpath, path)
            if real not in held or held[real] not in ("", branch):
                forget()
                return
            if await self._merge_markers(path, merges.MID_MERGE_MARKERS):
                # Cut mid-combine: its own merge is undone, nothing else.
                await self._run_git(merges.argv_merge_abort(path), path)
            if await self._merge_uncarry(path):
                return again()
            # The card folder's own gate: a report or a check git ignores is
            # brought home first, or the folder stays.
            read, listing, _why = await self._run_git(
                worktrees.argv_crew_output(path), path)
            if not read or (worktrees.holds_crew_output(listing)
                            and not await loop.run_in_executor(
                                None, _crew_output_is_copied,
                                listing, path, root)
                            and not await loop.run_in_executor(
                                None, _bring_crew_output_home,
                                listing, path, root)):
                return again()
            pack = self._pack_card_id(path)
            unmarked = await loop.run_in_executor(
                None, self._unskip_edited_pack_copies, root, path, pack)
            if unmarked is None:
                return again()
            await loop.run_in_executor(None, self._restore_managed_ignore,
                                       path)
            if live():
                return forget()
            removed, _o, why = await self._run_git(
                worktrees.argv_worktree_remove(root, path), root,
                timeout=worktrees.WORKTREE_ADD_TIMEOUT_SECONDS)
            if not removed:
                logger.info("kept the group folder %s (%s)", path, why)
                return again()
            await loop.run_in_executor(None, trust_marks.unmark, path)
            try:
                os.unlink(worktrees.pack_manifest_path(root, pack))
            except OSError:
                pass  # no manifest was written
        forget()
        tip = await self._merge_tip(root, f"refs/heads/{branch}")
        if not tip:
            return
        trunk = await self._merge_trunk(root)
        if live():
            return
        if trunk and await self._merge_delete_branch(root, branch, tip,
                                                     trunk):
            return
        ok, out, _why = await self._run_git(
            merges.argv_batch_own(
                root, row.get("base") or tip, branch,
                list(row.get("tips") or ())
                + ([f"refs/heads/{trunk}"] if trunk else [])), root)
        if ok and not out.strip() and not live():
            await self._run_git(
                merges.argv_branch_delete_ref(root, branch, tip), root)

    # -- surviving a restart --

    def _restore_review_batches(self, raw: dict) -> None:
        """The saved groups, every key defaulted. A group that does not read
        leaves its head an ordinary entry, and drops a consult or a SHIP that
        was the group's: nothing of it may merge as one card's."""
        got = raw.get("batches")
        table = dict(self._review_batches)
        for token, batch in (got if isinstance(got, dict) else {}).items():
            try:
                cards = batch["cards"]
                if not isinstance(cards, list) \
                        or not 2 <= len(cards) <= merges.MAX_BATCH_MERGE \
                        or not all(isinstance(c, str) and c for c in cards):
                    continue
                now = time.time()
                since = float(batch.get("since") or now)
                since_by = batch.get("since_by") or {}
                table[str(token)] = {
                    "token": str(token), "root": str(batch["root"]),
                    "cards": list(cards), "head": cards[0],
                    "titles": dict(batch.get("titles") or {}),
                    "tips": dict(batch.get("tips") or {}),
                    "branch": str(batch.get("branch") or ""),
                    "folder": str(batch.get("folder") or ""),
                    "started": bool(batch.get("started")),
                    "wrote": {str(k): str(v) for k, v in
                              (batch.get("wrote") or {}).items()},
                    "path": str(batch.get("path") or ""),
                    "base": str(batch.get("base") or ""),
                    "kept": [str(k) for k in batch.get("kept") or ()],
                    "reason": str(batch.get("reason") or ""),
                    "by": str(batch.get("by") or "lead"),
                    "since": since,
                    "since_by": {c: float(since_by.get(c) or since)
                                 for c in cards},
                    "from_line": int(batch.get("from_line") or 0),
                    "size": int(batch.get("size") or len(cards)),
                    "left": int(batch.get("left") or 0),
                    "round": int(batch.get("round") or 0),
                    "unjudged": int(batch.get("unjudged") or 0),
                    "red": str(batch.get("red") or ""),
                    "again": str(batch.get("again") or ""),
                    "pressed_at": float(batch.get("pressed_at") or now)}
            except (KeyError, TypeError, ValueError, AttributeError):
                wrote = batch.get("wrote") if isinstance(batch, dict) else None
                if isinstance(wrote, dict):
                    self._batch_unwrite = {
                        **self._batch_unwrite,
                        **{str(k): str(v) for k, v in wrote.items()}}
                continue
        self._review_batches = table
        # A group dropped by a shape check above (not an exception) too.
        for token, batch in (got if isinstance(got, dict) else {}).items():
            if str(token) not in table and isinstance(batch, dict) \
                    and isinstance(batch.get("wrote"), dict):
                self._batch_unwrite = {
                    **self._batch_unwrite,
                    **{str(k): str(v) for k, v in batch["wrote"].items()}}
        unwrite = raw.get("batch_forget")
        if isinstance(unwrite, dict):
            self._batch_unwrite = {
                **{str(k): str(v) for k, v in unwrite.items()},
                **self._batch_unwrite}
        cleanup = raw.get("batch_cleanup")
        if isinstance(cleanup, dict):
            self._batch_cleanup = {
                **{str(k): dict(v) for k, v in cleanup.items()
                   if isinstance(v, dict) and all(
                       isinstance(v.get(f), str)
                       for f in ("root", "path", "branch"))},
                **self._batch_cleanup}

        def lost(cid: str, entry: dict) -> bool:
            token = str((entry or {}).get("batch") or "")
            batch = self._review_batches.get(token)
            return bool(token) and (batch is None or batch["head"] != cid)

        self._card_press_waiting = {
            cid: ({k: v for k, v in e.items() if k != "batch"}
                  if lost(cid, e) else e)
            for cid, e in (self._card_press_waiting or {}).items()}
        self._review_merge_pending = {
            cid: e for cid, e in (self._review_merge_pending or {}).items()
            if not lost(cid, e)}
        for cid, entry in list(self._consults.items()):
            if lost(cid, entry):
                self._consults.pop(cid, None)
