"""The Scouting page's verbs — `BobDaemon` inherits `ScoutingVerbsMixin`
(`docs/scouting.md`).

Four verbs: `scouting_view` (the read), `scouting_add` (a link becomes a scout
card that starts), `scouting_plan` (ticked ideas become Prep cards and are
refined, one planning session for two or more) and `scouting_delete` (ticked
ideas are hidden). Every start goes through the verbs that already guard a
start (`dispatch_card`, `refine_card`, `refine_cards`: the `board_dispatch`
switch, `_dispatch_lock`, `dispatch.guard`, the parallel limit and the queue).
Nothing here moves a card's column, types into a session or closes one.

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

from . import board
from . import paths
from . import scouting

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
