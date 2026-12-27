"""The Scouting page's verbs — `BobDaemon` inherits `ScoutingVerbsMixin`
(`docs/scouting.md`).

Four verbs: `scouting_view` (the read), `scouting_add` (a link becomes a scout
card that starts), `scouting_plan` (ticked ideas become Prep cards and are
refined, one planning session for two or more) and `scouting_delete` (ticked
ideas are hidden). Every start goes through the verbs that already guard a
start (`dispatch_card`, `refine_card`, `refine_cards`: the `board_dispatch`
switch, `_dispatch_lock`, `dispatch.guard`, the parallel limit and the queue).
Nothing here moves a card's column or types into a session.

The pass at the end tidies a finished scouting (`scouting_tidy.decide`): its
terminal closes, then its card leaves Done, once the report is home.

The three writes run on the daemon loop under `_scouting_lock`; every file
read and write hops to the executor, and the state file is also guarded by
`_scouting_file_lock` (the executor has several workers). Both writes
**re-read** the list and the record at the moment of the press and refuse the
whole press unless every key is open right then: the category re-check, never
against what a client last drew.

This module must not import `daemon` at import time (`daemon.py` imports it
to build the class), as `daemon_maintenance.py` states.

State it expects on the instance (set by `BobDaemon.__init__`):
`_scouting_lock` (an `asyncio.Lock`) and `_scouting_file_lock` (a
`threading.Lock`).
"""

from __future__ import annotations

import asyncio
import datetime
import logging
import time

from . import attachments
from . import board
from . import chief
from . import dispatch
from . import paths
from . import scouting
from . import scouting_tidy as tidy

logger = logging.getLogger("dark-army.scouting")

SCOUTING_NO_CHECKOUT_REFUSAL = "Dark Army could not find its own checkout"
SCOUTING_NO_BOARD_REFUSAL = "the board is not open"
SCOUTING_NO_KEYS_REFUSAL = "tick at least one idea"
SCOUTING_TOO_MANY_REFUSAL = "pick at most %d ideas at a time" % (
    board.MAX_BATCH_CARDS)


def _stale_refusal(key: str) -> str:
    return ("that idea is no longer open on the page — read the page again "
            "(%s)" % key.rsplit("/", 1)[-1])


class ScoutingVerbsMixin:
    # --- plumbing -----------------------------------------------------------

    async def _scouting_root(self) -> str:
        from .daemon_board import _find_own_checkout
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, _find_own_checkout)

    def _scouting_state_read(self) -> dict:
        """Executor only."""
        with self._scouting_file_lock:
            return scouting.load_state(paths.SCOUTING_STATE_PATH)

    def _scouting_read(self, root: str, side_roots=()) -> tuple:
        """`(sources, state)` — files and record, **executor only**.
        `side_roots` are the page cards' work folders, whose lists have not
        come home to the main checkout yet (`scouting.scan`)."""
        return (scouting.scan(root, side_roots),
                self._scouting_state_read())

    async def _scouting_cards(self) -> list:
        """The board's cards; a queued page card is decorated with the
        snapshot's own `queue_reason` (`_decorate_card_for_snapshot`, not a
        copy of its sentence)."""
        cards = list(await self._board_call("cards") or [])
        if not any(str(c.get("queue_state") or "") == "queued"
                   and scouting.is_page_card(c) for c in cards):
            return cards
        try:
            from . import board_queue
            active = self._claiming_session_ids()
            running: dict = {}
            for row in cards:
                if board_queue.holds(row, active):
                    key = str(row.get("project") or "")
                    running[key] = running.get(key, 0) + 1
            by_id = {c["id"]: c for c in cards if c.get("id")}
            return [
                self._decorate_card_for_snapshot(c, by_id, active, running)
                if (str(c.get("queue_state") or "") == "queued"
                    and scouting.is_page_card(c)) else c
                for c in cards]
        except Exception:
            logger.debug("scouting queue reasons unavailable", exc_info=True)
            return cards

    # --- the read ------------------------------------------------------------

    async def scouting_view(self) -> dict:
        root = await self._scouting_root()
        if not root:
            return {"available": False,
                    "detail": SCOUTING_NO_CHECKOUT_REFUSAL}
        loop = asyncio.get_running_loop()
        cards = await self._scouting_cards()
        sources, state = await loop.run_in_executor(
            None, self._scouting_read, root, scouting.side_roots_of(cards))
        return await loop.run_in_executor(
            None, lambda: scouting.listing(root, state, cards,
                                           sources=sources))

    # --- add a page ----------------------------------------------------------

    async def scouting_add(self, url, *, surface: str = "desk") -> tuple:
        """`(status, body)`. 400 for a refused link, 409 for a missing
        checkout or board, else 200 `{"ok", "card_id", "started", "detail"}`.
        The card is made first and **started the normal way**; a refused start
        writes its words onto the card and the card stays in Prep."""
        words = scouting.url_refusal(url)
        if words:
            return 400, {"ok": False, "detail": words}
        root = await self._scouting_root()
        if not root:
            return 409, {"ok": False, "detail": SCOUTING_NO_CHECKOUT_REFUSAL}
        if self._board is None:
            return 409, {"ok": False, "detail": SCOUTING_NO_BOARD_REFUSAL}
        async with self._scouting_lock:
            today = datetime.date.today().isoformat()
            fields = dict(scouting.page_card_fields(url, today), root=root)
            card, detail = await self.create_card(fields)
            if card is None:
                self.analytics().track("scouting_page_added", {
                    "ok": False, "started": False, "surface": surface,
                    "source": scouting.source_kind(url)})
                return 409, {"ok": False, "detail": detail or
                             "Dark Army could not add that page"}
            card_id = str(card.get("id") or "")
            started, why = await self.dispatch_card(card_id)
            if not started:
                await self._board_call("update", card_id,
                                       {"dispatch_error": why})
                await self._publish_board()
        self.analytics().track("scouting_page_added", {
            "ok": True, "started": bool(started), "surface": surface,
            "source": scouting.source_kind(url)})
        return 200, {"ok": True, "card_id": card_id, "started": bool(started),
                     "detail": "" if started else str(why or "")}

    # --- the two ways to act on ticked ideas ---------------------------------

    async def _scouting_open_ideas(self, root: str, keys: list) -> tuple:
        """`(ideas_by_key, state, refusal)` re-read now, **loop side**: the
        files and the record are read on the executor. A key not listed and
        open right now refuses the whole press."""
        loop = asyncio.get_running_loop()
        cards = list(await self._board_call("cards") or [])
        sources, state = await loop.run_in_executor(
            None, self._scouting_read, root, scouting.side_roots_of(cards))
        found: dict = {}
        for item in sources:
            for idea in item["ideas"]:
                key = scouting.idea_key(item["folder"], idea["id"])
                found[key] = (item, idea)
        for key in keys:
            if key not in found or scouting.state_of(state, key):
                return {}, state, _stale_refusal(key)
        return found, state, ""

    async def scouting_delete(self, keys, *, surface: str = "desk") -> tuple:
        keys = scouting.parse_keys(keys) if isinstance(keys, str) else []
        if not keys:
            return 400, {"ok": False, "detail": SCOUTING_NO_KEYS_REFUSAL}
        root = await self._scouting_root()
        if not root:
            return 409, {"ok": False, "detail": SCOUTING_NO_CHECKOUT_REFUSAL}
        async with self._scouting_lock:
            _found, state, refusal = await self._scouting_open_ideas(
                root, keys)
            if refusal:
                return 409, {"ok": False, "detail": refusal}
            loop = asyncio.get_running_loop()

            def write():
                with self._scouting_file_lock:
                    fresh = scouting.load_state(paths.SCOUTING_STATE_PATH)
                    scouting.save_state(
                        paths.SCOUTING_STATE_PATH,
                        scouting.marked(fresh, keys, "deleted"))
            try:
                await loop.run_in_executor(None, write)
            except OSError:
                logger.warning("scouting record not written", exc_info=True)
                return 409, {"ok": False, "detail":
                             "Dark Army could not save that just now"}
        for key in keys:
            bar = _found[key][1].get("bar")
            if bar:
                self.track_event("scout_find_dismissed", {"bar": bar})
        self.analytics().track("scouting_ideas_deleted", {
            "ideas": len(keys), "surface": surface})
        return 200, {"ok": True, "deleted": len(keys)}

    async def scouting_plan(self, keys, *, surface: str = "desk",
                            filed_by: str = "") -> tuple:
        """`filed_by` is the Scout Agent's stamp on the cards he orders
        (`daemon_scout.py`); no door can send it."""
        keys = scouting.parse_keys(keys) if isinstance(keys, str) else []
        if not keys:
            return 400, {"ok": False, "detail": SCOUTING_NO_KEYS_REFUSAL}
        if len(keys) > board.MAX_BATCH_CARDS:
            return 409, {"ok": False, "detail": SCOUTING_TOO_MANY_REFUSAL}
        root = await self._scouting_root()
        if not root:
            return 409, {"ok": False, "detail": SCOUTING_NO_CHECKOUT_REFUSAL}
        if self._board is None:
            return 409, {"ok": False, "detail": SCOUTING_NO_BOARD_REFUSAL}
        loop = asyncio.get_running_loop()
        async with self._scouting_lock:
            found, _state, refusal = await self._scouting_open_ideas(
                root, keys)
            if refusal:
                return 409, {"ok": False, "detail": refusal}
            card_ids: list = []
            for key in keys:
                item, idea = found[key]
                fields = dict(scouting.idea_card_fields(
                    scouting.idea_source(item["source"], idea), idea,
                    item["report_path"]), root=root)
                if filed_by:
                    fields["filed_by"] = filed_by
                card, detail = await self.create_card(fields)
                if card is None:
                    break
                card_id = str(card.get("id") or "")
                card_ids.append(card_id)

                # Marked planned straight after each card is written, so a
                # failure part-way never files an idea twice.
                def write(key=key, card_id=card_id):
                    with self._scouting_file_lock:
                        fresh = scouting.load_state(paths.SCOUTING_STATE_PATH)
                        scouting.save_state(
                            paths.SCOUTING_STATE_PATH,
                            scouting.marked(fresh, [key], "planned",
                                            {key: card_id}))
                try:
                    await loop.run_in_executor(None, write)
                except OSError:
                    logger.warning("scouting record not written",
                                   exc_info=True)
            if not card_ids:
                return 409, {"ok": False, "detail":
                             detail or "Dark Army could not file those ideas"}
            if len(card_ids) == 1:
                ok, why = await self.refine_card(card_ids[0])
            else:
                ok, why = await self.refine_cards(card_ids)
            if not ok:
                for card_id in card_ids:
                    await self._board_call("update", card_id,
                                           {"dispatch_error": why})
                await self._publish_board()
        for key in keys[:len(card_ids)]:
            bar = found[key][1].get("bar")
            if bar:
                self.track_event("scout_find_planned", {
                    "bar": bar, "by": "scout" if filed_by else "person"})
        self.analytics().track("scouting_plans_created", {
            "ideas": len(card_ids), "refine_ok": bool(ok),
            "surface": surface})
        return 200, {"ok": True, "created": len(card_ids),
                     "card_ids": card_ids, "refine_ok": bool(ok),
                     "detail": "" if ok else str(why or "")}

    # --- a finished scouting tidies itself -----------------------------------

    def _consider_scoutings_done(self, cards) -> None:
        """Name the finished scoutings for `_flush_scoutings_done`. Executor,
        at the end of `_reconcile_board`; columns only, no file read."""
        self._scoutings_done = [str(c.get("id") or "") for c in cards or ()
                                if tidy.is_candidate(c)]

    async def _flush_scoutings_done(self) -> None:
        """Start the pass, detached and one at a time: a close waits for the
        process to go, and the snapshot push must not. Loop only."""
        self._typed_settle()
        task = self.__dict__.get("_scouting_tidy_task")
        ids = self.__dict__.get("_scoutings_done") or []
        if (task is not None and not task.done()) or not self._pty.connected:
            return
        now = time.monotonic()
        if now - self.__dict__.get("_scouting_tidied_at", -tidy.PASS_SECONDS) \
                < tidy.PASS_SECONDS:
            return
        if ids or not self.__dict__.get("_scouting_lines_mended"):
            self._scouting_tidied_at = now
            self._scouting_tidy_task = asyncio.create_task(
                self._tidy_scoutings(list(ids)))

    async def _tidy_scoutings(self, ids: list) -> None:
        try:
            root = await self._scouting_root()
            if not root or self._board is None:
                return
            if not self.__dict__.get("_scouting_lines_mended"):
                await self._mend_report_lines(root)
                self._scouting_lines_mended = True
        except Exception:
            logger.warning("mending the ideas' report links failed",
                           exc_info=True)
            return
        for card_id in ids:
            try:
                await self._tidy_scouting(root, card_id)
            except Exception:
                logger.warning("tidying scouting %s failed", card_id[:8],
                               exc_info=True)

    async def _tidy_scouting(self, root: str, card_id: str) -> None:
        """One card, every condition read again under the locks, in
        `scouting_plan`'s order."""
        loop = asyncio.get_running_loop()
        async with self._scouting_lock, self._dispatch_lock:
            card = await self._board_call("get", card_id)
            if card is None or dispatch.normalise_root(
                    str(card.get("root") or "")) != dispatch.normalise_root(root):
                return
            words = await self._board_call("has_person_words", card_id)
            cards = list(await self._board_call("cards") or [])
            facts = self._scouting_facts(card, cards, bool(words), None)
            act, reason = tidy.decide(card, facts)
            if (act, reason) == ("wait", "home"):
                # The report first, then every other fact once more.
                home = await loop.run_in_executor(
                    None, tidy.home_report, root, card.get("report_path"))
                facts = self._scouting_facts(card, cards, bool(words), home)
                act, reason = tidy.decide(card, facts)
            # From the last reading to the close nothing is awaited.
            quiet = self.__dict__.setdefault("_scouting_quiet", {})
            if act == "close":
                now = time.time()
                since = max(quiet.setdefault(card_id, now),
                            float(card.get("done_at") or 0.0))
                act, reason = tidy.decide(card, {**facts, "quiet": now - since})
            else:
                quiet.pop(card_id, None)
            if act == "close":
                await self._close_scouting_terminal(card)
            elif act == "clear":
                await self._mend_report_lines(root)
                await self._clear_scouting(card)
            elif act == "keep":
                self._scouting_kept(card_id, reason)

    def _scouting_open(self, card: dict) -> bool:
        """Whether its terminal still stands: the board's link, or a hosted
        terminal that has not exited."""
        if board.has_live_run(card):
            return True
        handle = self._pty.for_session(str(card.get("session_id") or ""))
        term = self._pty.get(handle) if handle else None
        return term is not None and not term.exited

    def _scouting_facts(self, card: dict, cards: list, words: bool,
                        home) -> dict:
        """`tidy.decide`'s facts, off memory only."""
        cid = str(card.get("id") or "")
        sid = str(card.get("session_id") or "")
        state = self._session_states.get(sid) or {}
        lead = (self._chief_state().get("coordinating") or {}).get(cid) or {}
        handle = self._pty_handle_for(sid) if sid else None
        bucket = self._reconciled_categories().get(sid)
        side = str(card.get("worktree_path") or "").rstrip("/")
        return {
            "person_words": words or bool(
                attachments.folders_of(card.get("attachments"))),
            "dependency": any(
                cid in str(c.get("blocked_by") or "") for c in cards
                if str(c.get("column_name") or "") != "done"),
            "coordinated": bool(lead) and time.time() - float(
                lead.get("at") or 0.0) <= chief.COORDINATE_TTL_SECONDS,
            "open": self._scouting_open(card),
            "listed": bucket is not None and sid in self._session_states,
            "setting": bool(self.board_close_terminal_enabled),
            "hosted": bool(handle) and self._pty.connected,
            "typed": bool(state.get("person_typed_at"))
            or handle in (self.__dict__.get("_typed_handles") or ()),
            "watched": state.get("typing_watched") is True,
            "busy": bucket != "sleeping" or bool(state.get("subagents"))
            or bool(state.get("turn_parked_at")),
            "permission": sid in self._prompts_by_session(),
            "question": bool(self._questions.get(sid)
                             or self._pending_questions.get(sid)),
            "looking": sid in self._panel_focused_sessions() or bool(
                (self.__dict__.get("_watched") or {}).get(handle)),
            # A planner sent to this folder's report still reads it.
            "planning": bool(side) and any(
                board.has_live_run(c) and side + "/" in str(c.get("prompt") or "")
                for c in cards if c.get("id") != cid),
            "quiet": tidy.SETTLE_SECONDS, "home": home}

    async def _close_scouting_terminal(self, card: dict) -> None:
        cid, sid = str(card["id"]), str(card.get("session_id") or "")
        tries = self.__dict__.setdefault("_scouting_close_tries", {})
        if tries.get(cid, 0) >= tidy.MAX_CLOSE_TRIES:
            return
        tries[cid] = tries.get(cid, 0) + 1
        ok, detail = await self._close_session_terminal(
            sid, check_stopped=False)
        # A refused close is asked again only after another quiet spell.
        self._scouting_quiet.pop(cid, None)
        if ok:
            logger.info("closed the terminal of finished scouting %s", cid[:8])
            self.track_event("scouting_tidied",
                             {"step": "closed", "reason": "none"})
        else:
            logger.warning("the terminal of finished scouting %s stays: %s",
                           cid[:8], detail)

    async def _clear_scouting(self, card: dict) -> None:
        cid = str(card["id"])
        async with self._board_write_lock:
            ok, why = await self._board_call(
                "clear_scouted", cid, str(card.get("session_id") or ""),
                card.get("done_at"), str(card.get("report_path") or ""),
                card.get("revision"))
        if not ok:
            logger.info("finished scouting %s stays: %s", cid[:8], why)
            return
        self._forget_deleted_card(cid)
        await self._publish_board()
        self._log_event("card_scouting_cleared",
                        project=str(card.get("project") or ""),
                        title=str(card.get("title") or ""))
        self.track_event("scouting_tidied",
                         {"step": "cleared", "reason": "none"})

    def _scouting_kept(self, card_id: str, reason: str) -> None:
        """Said once for each card and reason in this process."""
        said = self.__dict__.setdefault("_scouting_kept_said", set())
        if (card_id, reason) in said:
            return
        said.add((card_id, reason))
        logger.info("finished scouting %s stays in Done: %s", card_id[:8],
                    reason)
        self.track_event("scouting_tidied", {"step": "kept", "reason": reason})

    async def _mend_report_lines(self, root: str) -> None:
        """Idea cards that name a report in a side folder that is gone name
        the main checkout's copy instead: Dark Army's own correction, so no
        revision steps."""
        loop = asyncio.get_running_loop()
        mended = 0
        for card in await self._board_call("cards") or []:
            old = str(card.get("prompt") or "")
            if (str(card.get("column_name") or "") == "done"
                    or not old.startswith(tidy.REPORT_HEAD)):
                continue
            new = await loop.run_in_executor(None, tidy.home_line, root, old)
            if new and await self._board_call(
                    "repoint_report_line", str(card["id"]), old, new):
                mended += 1
        if mended:
            logger.info("mended the report link of %d idea cards", mended)
            await self._publish_board()

    # --- what the person typed into a hosted terminal -------------------------

    def _note_typed(self, session_id: str, handle: str) -> None:
        """The person's keys or message reached a session: its terminal is
        theirs (`tidy.decide`'s `typed`). Written once; kept in
        `sessions.json`."""
        if not session_id and handle:
            term = self._pty.get(handle)
            session_id = str(getattr(term, "session_id", "") or "")
        state = self._session_states.get(session_id or "")
        if state is None:
            if handle:
                self.__dict__.setdefault("_typed_handles", set()).add(handle)
            return
        if not state.get("person_typed_at"):
            state["person_typed_at"] = time.time()
            self._persist_sessions()

    def _typed_settle(self) -> None:
        """Keys typed before a terminal had a session go on its session."""
        waiting = self.__dict__.get("_typed_handles") or set()
        for handle in list(waiting):
            term = self._pty.get(handle)
            if term is None:
                if self._pty.connected:
                    waiting.discard(handle)
                continue
            state = self._session_states.get(
                str(getattr(term, "session_id", "") or ""))
            if state is not None:
                waiting.discard(handle)
                if not state.get("person_typed_at"):
                    state["person_typed_at"] = time.time()
                    self._persist_sessions()
