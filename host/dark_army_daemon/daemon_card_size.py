"""A card that is too big: measuring its plan, saying so, and splitting it
into ordered stages (`docs/card-size.md`). The rule itself is `card_size`.

`CardSizeMixin` is part of `BobDaemon`. Plan files are read on the executor:
the board pass and the card decoration already run there, and the verbs cross
with `run_in_executor`.
"""
from __future__ import annotations

import asyncio
import functools
import logging
import os
import time
from typing import Optional

from . import (board_workflow, card_size, daemon_board, dispatch, goals,
               loops)

logger = logging.getLogger("dark-army")

#: How long a card ticked *Start when planned* waits for its stages before it
#: starts whole, as it would have.
SIZE_WAIT_SECONDS = 30 * 60

#: The longest title and summary a stage may carry over the socket.
_MAX_TITLE = 120
_MAX_SUMMARY = 400

_NOBODY = "Dark Army could not tell which session asked"
_NO_CARD = ("no Backlog card holds the plan these stages name in `Split "
            "from:` for this session")


class CardSizeMixin:
    # --- reading ----------------------------------------------------------

    def _card_size(self, card: dict) -> Optional[card_size.Size]:
        """The size of a card's plan, memoised on path, mtime and size.
        `None` for no plan, a card with a `kind`, or a file that is missing,
        too large or unreadable. **Blocking** — executor only."""
        card = card or {}
        if str(card.get("kind") or ""):
            return None
        path = str(card.get("plan_path") or "").strip()
        if not path:
            return None
        cache = self.__dict__.setdefault("_card_size_cache", {})
        try:
            stat = os.stat(path)
        except OSError:
            return None
        stamp = (stat.st_mtime_ns, stat.st_size)
        hit = cache.get(path)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        size = None
        if os.path.isfile(path) and stat.st_size <= board_workflow.MAX_PLAN_BYTES:
            text = board_workflow.read_plan_text(path)
            if text:
                size = card_size.measure(text)
        if len(cache) > 2000:
            cache.clear()
        cache[path] = (stamp, size)
        return size

    def _size_note(self, card: dict) -> str:
        """The split orders for a card just attached, `""` when its plan is
        small, excepted or already a stage. **Blocking** — executor only."""
        size = self._card_size(card)
        if not card_size.too_big(size) or size.split_from:
            return ""
        return card_size.split_orders(size, str(card.get("plan_path") or ""))

    # --- the board pass ----------------------------------------------------

    def _size_now(self) -> float:
        return time.monotonic()

    def _size_held(self) -> dict:
        """`{card_id: since}` for ticked cards waiting for their stages.
        Memory only, so a restart counts the wait afresh."""
        return self.__dict__.setdefault("_size_held_cards", {})

    def _consider_size(self, card: dict) -> bool:
        """One Backlog card in the reconcile (executor): count it, and keep or
        let go of a ticked card that is waiting for its stages. Whether the
        card's words moved since the last pass (a plan edited in place), so
        a still board buys no frame."""
        cid = str((card or {}).get("id") or "")
        held = self._size_held()
        if (str(card.get("column_name") or "") != "backlog"
                or not str(card.get("plan_path") or "")
                or str(card.get("kind") or "")):
            held.pop(cid, None)
            return False
        size = self._card_size(card)
        lines = self.__dict__.setdefault("_size_lines", {})
        line = card_size.card_line(size)
        moved = cid in lines and lines[cid] != line
        lines[cid] = line
        if not self.__dict__.get("_size_first_done"):
            totals = self.__dict__.setdefault(
                "_size_totals",
                {"total": 0, "over": 0, "excepted": 0, "unreadable": 0})
            totals["total"] += 1
            if size is None or size.steps is None:
                totals["unreadable"] += 1
            elif card_size.over(size):
                totals["over"] += 1
                if size.reason:
                    totals["excepted"] += 1
        if card_size.over(size):
            self._count_over_size(card, size)
        ticked = (str(card.get("start_when_planned") or "") == "1"
                  and not str(card.get("queue_state") or "")
                  and not str(card.get("batch_id") or "")
                  and not str(card.get("session_id") or ""))
        if not ticked:
            held.pop(cid, None)
        elif card_size.too_big(size):
            now = self._size_now()
            if now - held.setdefault(cid, now) >= SIZE_WAIT_SECONDS:
                held.pop(cid, None)
                self._release_held(cid)
        elif held.pop(cid, None) is not None:
            # The plan shrank or gained a reason while the card waited.
            self._release_held(cid)
        return moved

    def _count_over_size(self, card: dict, size: card_size.Size) -> None:
        """`card_over_size`, once per version of a plan first seen over."""
        path = str(card.get("plan_path") or "")
        stamp = self.__dict__.get("_card_size_cache", {}).get(path, (None,))[0]
        seen = self.__dict__.setdefault("_size_seen", set())
        if (path, stamp) in seen:
            return
        seen.add((path, stamp))
        self.track_event("card_over_size", {
            "trigger": card_size.trigger(size), "steps": size.steps,
            "chars_k": round(size.chars / 1000, 1),
            "excepted": bool(size.reason),
            "own_project": self._is_own_project(card.get("root"))})

    def _finish_size_pass(self) -> None:
        """After the first board pass of a start: one total, the one-time
        look at the cards already there."""
        if self.__dict__.get("_size_first_done"):
            return
        self._size_first_done = True
        self.track_event("card_size_checked", self.__dict__.pop(
            "_size_totals",
            {"total": 0, "over": 0, "excepted": 0, "unreadable": 0}))

    def _is_own_project(self, root) -> bool:
        """Whether `root` is Dark Army's own checkout. **Blocking.**"""
        if "_size_own_root" not in self.__dict__:
            own = daemon_board._find_own_checkout()
            self._size_own_root = (dispatch.normalise_root(str(own))
                                   if own else "")
        return bool(self._size_own_root) and dispatch.normalise_root(
            str(root or "")) == self._size_own_root

    # --- start when planned ------------------------------------------------

    async def _start_unless_too_big(self, card: dict) -> None:
        """`_schedule_auto_start`'s task: a card over the limit waits for its
        stages, any other starts now."""
        card_id = str(card.get("id") or "")
        try:
            loop = asyncio.get_running_loop()
            size = await loop.run_in_executor(None, self._card_size, card)
        except Exception:
            logger.warning("could not measure card %s", card_id[:8],
                           exc_info=True)
            size = None
        if card_size.too_big(size):
            self._size_held().setdefault(card_id, self._size_now())
            return
        await self._auto_start_after_refine(card_id)

    def _release_held(self, card_id: str) -> None:
        """Start a card that stopped waiting. Called from the executor."""
        loop = getattr(self, "_loop", None)
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(self._spawn_released, card_id)

    def _spawn_released(self, card_id: str) -> None:
        task = asyncio.ensure_future(self._start_released(card_id))
        self._auto_start_tasks.add(task)
        task.add_done_callback(self._auto_start_tasks.discard)

    async def _start_released(self, card_id: str) -> None:
        """Start a released card only if, on the row as it is **now**, it is
        still waiting in Backlog with its tick: the board pass judged a copy a
        person may have acted on since."""
        card = await self._board_call("get", card_id)
        if (card is None
                or str(card.get("column_name") or "") != "backlog"
                or str(card.get("start_when_planned") or "") != "1"
                or str(card.get("queue_state") or "")
                or str(card.get("batch_id") or "")
                or str(card.get("session_id") or "")
                or str(card.get("link_state") or "")):
            return
        await self._auto_start_after_refine(card_id)

    async def _spend_size_tick(self, card: Optional[dict]) -> None:
        """A person took the card in hand (Start, queue, unqueue, reset, a
        move): their gesture replaces the standing start, so the tick is
        spent and the wait dropped. Only a planned card can be waiting; a
        Prep card keeps its tick until it has a plan. `bump=False`, as the
        standing start's own spend is."""
        if not card:
            return
        card_id = str(card.get("id") or "")
        self._size_held().pop(card_id, None)
        if (str(card.get("start_when_planned") or "") != "1"
                or not str(card.get("plan_path") or "")):
            return
        await self._board_call("update", card_id,
                               {"start_when_planned": ""}, bump=False)

    def _spawn_stage_starts(self, card_ids: list) -> None:
        """Press the standing start for each card in order, without anything
        waiting on it. Loop thread."""
        async def run() -> None:
            for card_id in card_ids:
                await self._auto_start_after_refine(card_id)

        task = asyncio.ensure_future(run())
        self._auto_start_tasks.add(task)
        task.add_done_callback(self._auto_start_tasks.discard)

    # --- the split ----------------------------------------------------------

    def _split_find(self, backlog: list, first_plan: str) -> tuple:
        """`(cards holding the whole plan the first stage names, refusal)`.
        The file selects; the caller authorises. **Blocking.**"""
        found: list = []
        problem = ""
        checked: dict = {}
        for card in backlog:
            root = str(card.get("root") or "")
            if root not in checked:
                resolved, refusal = self._plan_path_refusal(root, first_plan)
                if refusal:
                    problem = problem or f"stage 1: {refusal}"
                    checked[root] = None
                else:
                    checked[root] = card_size.measure(
                        board_workflow.read_plan_text(resolved)).split_from
            source = checked[root]
            if source is None:
                continue
            if not source:
                problem = ("every stage needs a `- **Split from:**` line "
                           "naming the whole plan")
                continue
            if self._same_file(root, source, str(card.get("plan_path") or "")):
                found.append(card)
        return found, "" if found else (problem or _NO_CARD)

    @staticmethod
    def _same_file(root: str, named: str, path: str) -> bool:
        base = dispatch.normalise_root(root)
        text = os.path.expanduser(str(named or ""))
        if not text or not path or not base:
            return False
        if not os.path.isabs(text):
            text = os.path.join(base, text)
        return os.path.realpath(text) == os.path.realpath(path)

    def _split_check(self, card: dict, stages: list, cards: list) -> tuple:
        """`(payload, status, refusal)` for `BoardStore.split_card`.
        **Blocking.**"""
        root = str(card.get("root") or "")
        whole_path = str(card.get("plan_path") or "")
        whole = card_size.measure(board_workflow.read_plan_text(whole_path))
        if whole.split_from:
            return None, "refused_card", (
                "that card is itself a stage, and a stage is never split "
                "again")
        if not card_size.over(whole):
            return None, "refused_card", "that card's plan is not too big"
        texts, sizes, paths = [], [], []
        for place, stage in enumerate(stages, 1):
            resolved, refusal = self._plan_path_refusal(root, stage["plan"])
            if refusal:
                return None, "refused_shape", f"stage {place}: {refusal}"
            if self._same_file(root, resolved, whole_path):
                return None, "refused_shape", (
                    f"stage {place} is the whole plan's own file; write a "
                    "new file for it")
            if any(self._same_file(root, resolved, seen) for seen in paths):
                return None, "refused_shape", "two stages name one plan file"
            text = board_workflow.read_plan_text(resolved)
            size = card_size.measure(text) if text else None
            if size is not None and not self._same_file(
                    root, size.split_from, whole_path):
                return None, "refused_shape", (
                    f"stage {place} needs the header line `- **Split from:** "
                    f"{whole_path}`")
            texts.append(text)
            sizes.append(size)
            paths.append(resolved)
        refusal = card_size.check_stages(whole, sizes)
        if refusal:
            status = ("refused_size"
                      if any(card_size.over(s) for s in sizes)
                      else "refused_shape")
            return None, status, refusal
        mine = dispatch.normalise_root(root)
        open_titles = {
            str(c.get("title") or "").strip().casefold() for c in cards
            if str(c.get("column_name") or "") != "done"
            and dispatch.normalise_root(str(c.get("root") or "")) == mine}
        earlier: list = []
        for place, (stage, text) in enumerate(zip(stages, texts), 1):
            for ref in board_workflow.parse_header_depends_on(text):
                if ref.casefold() in earlier:
                    continue
                if self._match_dependency_refs([ref], root, "")["missing"]:
                    return None, "refused_shape", (
                        f"stage {place} depends on \"{ref[:80]}\", which is "
                        "neither a card nor an earlier stage's title")
            title = stage["title"].casefold()
            # The last stage lands on the whole card, which keeps its title.
            if place < len(stages):
                if title in open_titles or title in earlier:
                    return None, "refused_shape", (
                        f"an open card of this project is already called "
                        f"\"{stage['title'][:80]}\"")
                earlier.append(title)
        payload = [dict(stage, plan=path)
                   for stage, path in zip(stages, paths)]
        return payload, "split", ""

    def _split_cap_refusal(self, card: dict, extra: int) -> str:
        """`""`, or why `extra` more cards would pass a cap of the goal the
        card belongs to: the lifetime cap, and for a standing loop its
        open-card and weekly caps. **Blocking.**"""
        goal_id = str(card.get("goal_id") or "")
        goal = self._board.get(goal_id) if goal_id else None
        if goal is None:
            return ""
        kids = goals.goal_children(goal_id, self._board.cards())
        charter = goals.read_charter(str(goal.get("plan_path") or ""),
                                     str(goal.get("root") or ""))
        if not loops.is_loop(charter):
            if len(kids) + extra > goals.MAX_GOAL_CARDS:
                return (f"this goal has {len(kids)} cards and the split adds "
                        f"{extra}; one goal may file {goals.MAX_GOAL_CARDS}")
            return ""
        held, cap = len(loops.open_cards(kids)), loops.open_limit(charter)
        if held + extra > cap:
            return (f"this loop has {held} of {cap} cards open and the split "
                    f"adds {extra}")
        week = loops._filed_this_week(kids, time.time())
        if week + extra > loops.MAX_LOOP_CARDS_PER_WEEK:
            return (f"this loop filed {week} cards in the last 7 days and the "
                    f"split adds {extra}; it may file "
                    f"{loops.MAX_LOOP_CARDS_PER_WEEK} a week")
        return ""

    async def split_card_by_session(self, session_id: str, stages: list, *,
                                    _author_guard=None) -> tuple:
        """Make the stages of a too-big card in one go. `(cards, detail)`;
        `cards` is `None` on a refusal, which changes nothing."""
        if self._board is None:
            return None, "the board is not open"
        if not session_id:
            return None, _NOBODY
        if self._maintenance_stamped(session_id):
            return None, daemon_board._MAINTENANCE_PREP_ONLY
        loop = asyncio.get_running_loop()

        async def refuse(status: str, detail: str, card=None) -> tuple:
            own = bool(card) and await loop.run_in_executor(
                None, self._is_own_project, card.get("root"))
            self._log_card_event(card or {}, "card_split",
                                 session_id=session_id, status=status,
                                 count=len(stages), own_project=own)
            return None, detail

        if (not 1 <= len(stages) <= card_size.MAX_STAGES
                or not all(s["title"] and s["plan"] for s in stages)):
            return await refuse(
                "refused_shape",
                f"send 2 to {card_size.MAX_STAGES} stages, each with a title "
                "and a plan")
        cards = await self._board_call("cards") or []
        backlog = [c for c in cards
                   if str(c.get("column_name") or "") == "backlog"
                   and str(c.get("plan_path") or "")
                   and not str(c.get("kind") or "")]
        found, refusal = await loop.run_in_executor(
            None, self._split_find, backlog, stages[0]["plan"])
        if refusal:
            return await refuse("refused_card", refusal)

        def authorised(card: dict) -> bool:
            if str(card.get("refine_session_id") or "") == session_id:
                return True
            may = getattr(self, "_lead_may", None)
            return bool(may and may(session_id, card)[0])

        mine = [c for c in found if authorised(c)]
        if len(mine) != 1:
            return await refuse(
                "refused_card",
                "more than one Backlog card holds that plan — a person has "
                "to sort that out on the board" if mine else _NO_CARD)
        card = mine[0]
        payload, status, refusal = await loop.run_in_executor(
            None, self._split_check, card, stages, cards)
        if refusal:
            return await refuse(status, refusal, card)
        async with self._dispatch_lock:
            capped = await loop.run_in_executor(
                None, self._split_cap_refusal, card, len(payload) - 1)
            if capped:
                return await refuse("refused_card", capped, card)
            row = await self._board_call("get", card["id"])
            # Asked again after the last await: a take-back may have landed.
            if row is None or not authorised(row):
                return await refuse("refused_card", _NO_CARD, card)
            if _author_guard is not None and not _author_guard():
                return await refuse("refused_card", _NOBODY, card)
            if card["id"] in (getattr(self, "_worktree_preparing", None) or ()):
                return await refuse(
                    "refused_card",
                    "that card is being started, so nothing was split", card)
            ticked = str(row.get("start_when_planned") or "") == "1"
            result, detail = await self._board_call(
                "split_card", card["id"], str(card.get("plan_path") or ""),
                payload, "bob", time.time()) or (None, "the board is not open")
        if result is None:
            return await refuse("refused_card", detail, card)
        self._size_held().pop(card["id"], None)
        seeded = []
        for stage, made in zip(payload, result):
            try:
                made = await self._seed_from_plan(made, stage["plan"],
                                                  links=False)
                self._log_card_event(
                    made, "card_plan_attached", session_id=session_id,
                    plan_path=os.path.basename(stage["plan"]))
            except Exception:
                logger.info("stage %s was filed but its plan could not be "
                            "read for area and objective",
                            str(made.get("id"))[:8], exc_info=True)
            seeded.append(made)
        if str(row.get("refine_session_id") or "") != session_id:
            for made in seeded[:-1]:
                self._permission_filed(session_id, str(made["id"]))
        own = await loop.run_in_executor(
            None, self._is_own_project, card.get("root"))
        self._log_card_event(row, "card_split", session_id=session_id,
                             status="split", count=len(seeded),
                             own_project=own)
        await self._publish_board()
        if ticked:
            self._spawn_stage_starts([str(c["id"]) for c in seeded])
        return seeded, "split"

    async def _handle_board_split_request(self, msg: dict) -> dict:
        """`dark_army_split_card`, through Dark Army's channel.

        The attach verb's attribution, **and** the channel's own inbound
        secret for every caller (`_channel_proved`): a split makes cards that
        autopilot may start and may spend a Lead's hold, so a port number is
        never enough. **No card id and no session id
        cross the wire**: the stage files name the whole plan, and the card
        holding it must be one this session refined or, as a Lead Agents
        conversation, may press. Every string is clipped here, since the
        socket authenticates nothing."""
        port = int(msg.get("port") or 0)
        session_id = ((await self._board_request_session_fresh(port) or "")
                      if port else "")
        if not session_id or not self._channel_proved(msg):
            return {"ok": False, "detail": _NOBODY}
        raw = msg.get("stages")
        stages = [{
            "title": " ".join(str(s.get("title") or "").split())[:_MAX_TITLE],
            "summary": str(s.get("summary") or "").strip()[:_MAX_SUMMARY],
            "plan": str(s.get("plan") or "").strip()[:1024],
        } for s in raw[:card_size.MAX_STAGES + 1] if isinstance(s, dict)] \
            if isinstance(raw, list) else []
        cards, detail = await self.split_card_by_session(
            session_id, stages,
            _author_guard=self._board_author_guard(port))
        if cards is None:
            return {"ok": False, "detail": detail}
        logger.info("session %s split board card %s into %d stages",
                    session_id[:12], cards[-1]["id"][:8], len(cards))
        return {"ok": True, "detail": "split",
                "stages": [str(c.get("title") or "") for c in cards]}
