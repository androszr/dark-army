"""`ChiefConfirmMixin`: the confirming entry's hold, press and drop
(`docs/chief-agent.md`, *The confirming entry*).

The entry lives in `state["confirm"]`, beside `open_asks` and never in it, so
no sweep, withdrawal or agent verb reaches it. Only `chief_queue_answer` and
`chief_ask_dismiss`, the person's two doors, act on it. Everything here runs
on the daemon loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import replace

from . import chief, chief_confirm, chief_waiting, steering

logger = logging.getLogger("dark-army.chief")

#: How many settled presses answer their repeat with the same words.
SETTLED_KEPT = 20
GONE_REFUSAL = "that question is no longer waiting"
PRESS_REFUSAL = "press Yes or No"
CHAT_REFUSAL = "press it on the Mac or iPhone"
LEFT_OPEN = "left open; the questions still wait"
CHANGED_REFUSAL = "that question changed or is no longer waiting"


class ChiefConfirmMixin:
    """The person's one press. Mixed into `BobDaemon`."""

    def _confirm_item(self, ask_id: str):
        return next((a for a in self._chief_state().get("open_asks") or []
                     if a.get("id") == ask_id), None)

    def _confirm_rows(self) -> list:
        """`[(member, live item)]` of the members that still ask what was
        picked."""
        rows = []
        for member in (self._chief_state().get("confirm") or {}).get(
                "members") or []:
            item = self._confirm_item(member["ask_id"])
            if item is not None \
                    and chief_waiting.digest(item) == member["digest"]:
                rows.append((member, item))
        return rows

    def _confirm_prune(self, save: bool = True) -> None:
        """Drop members whose question was answered, has gone or has changed.
        One being delivered stays until its ending; a card's question is not
        missed until the board has been read."""
        state = self._chief_state()
        confirm = state.get("confirm")
        if not confirm:
            return
        keep = []
        for member in confirm["members"]:
            item = self._confirm_item(member["ask_id"])
            if item is None:
                if (member["ask_id"] in (state.get("answering") or ())
                        or (member["card"]
                            and not state.get("cards_baselined"))):
                    keep.append(member)
            elif chief_waiting.digest(item) == member["digest"]:
                keep.append(member)
        if len(keep) == len(confirm["members"]):
            return
        if keep:
            state["confirm"] = {**confirm, "members": keep}
        else:
            state.pop("confirm", None)
            self._confirm_count("gone", "none", confirm,
                                len(confirm["members"]))
        if save:
            self._queue_save()
            self._notify_board()

    def _confirm_drop(self, ask_ids=None) -> list:
        """Take these questions (every one with None) off the entry: the
        person took the answer back or said something unclear about it.
        Returns the numbers that went."""
        state = self._chief_state()
        confirm = state.get("confirm")
        if not confirm:
            return []
        keep, gone = [], []
        for member in confirm["members"]:
            if ask_ids is None or member["ask_id"] in ask_ids:
                gone.append(member["number"])
            else:
                keep.append(member)
        if not gone:
            return []
        if keep:
            state["confirm"] = {**confirm, "members": keep}
        else:
            state.pop("confirm")
            self._confirm_count("no", "none", confirm, len(gone))
        self._queue_save()
        self._notify_board()
        return gone

    def _confirm_hold(self, members: list) -> set:
        """Put picks on the entry, each replacing its question's earlier one.
        One banner and buzz when an entry first opens, none when it grows.
        Returns the ids a full entry had no room for."""
        if not members:
            return set()
        state = self._chief_state()
        held = state.get("confirm")
        new = {m["ask_id"] for m in members}
        kept = [m for m in (held or {}).get("members") or []
                if m["ask_id"] not in new]
        together = kept + members
        state["confirm"] = {
            "at": held["at"] if held else time.time(),
            "members": together[:chief_confirm.MAX_MEMBERS]}
        self._queue_save()
        self._notify_board()
        if not held:
            self._confirm_announce()
        return {m["ask_id"] for m in together[chief_confirm.MAX_MEMBERS:]}

    def _confirm_announce(self) -> None:
        sid = self._chief_session_id() or ""
        policy = self.__dict__.get("_alert_policy")
        try:
            if sid in self._quiet_session_ids([sid]) or (
                    policy is not None and policy.is_muted(sid)):
                return
            self._queue_raise(
                {"session_id": sid, "who": chief_confirm.WHO,
                 "question": chief_confirm.HEAD,
                 "notify_key": chief_confirm.entry_id(
                     self._chief_state()["confirm"],
                     self._chief_state()["confirm"]["members"])},
                sid, time.time())
        except Exception:
            logger.warning("could not announce a waiting press",
                           exc_info=True)

    def _confirm_remember(self, ask_id: str, ending) -> None:
        settled = self.__dict__.setdefault("_confirm_settled", {})
        settled[ask_id] = ending
        while len(settled) > SETTLED_KEPT:
            del settled[next(iter(settled))]

    def _confirm_take(self, ask_id: str):
        """The rows of the entry `ask_id` names, taken out and saved, with the
        entry; None when it is not the one open now."""
        state = self._chief_state()
        rows = self._confirm_rows()
        if not rows or chief_confirm.entry_id(
                state["confirm"], [m for m, _i in rows]) != ask_id:
            return None
        confirm = state.pop("confirm")
        # A card's question the board has not loaded yet was not drawn on this
        # press: it stays for the next one.
        unread = [m for m in confirm["members"]
                  if m["card"] and not state.get("cards_baselined")
                  and self._confirm_item(m["ask_id"]) is None]
        if unread:
            state["confirm"] = {**confirm, "members": unread}
        self._queue_save()
        self._notify_board()
        return confirm, rows

    def _confirm_dismiss(self, ask_id: str) -> tuple:
        taken = self._confirm_take(ask_id)
        if taken is None:
            return False, GONE_REFUSAL
        confirm, rows = taken
        self._confirm_remember(ask_id, (True, LEFT_OPEN))
        self._confirm_count("no", "mac", confirm, len(rows))
        return True, "dismissed"

    async def _confirm_press(self, ask_id: str, option: int, surface: str,
                             other: bool) -> tuple:
        """The person's press on the entry: option 1 does every member, 2
        leaves them open. `other` is a press carrying text, parts or a
        group."""
        if surface == "chat":
            return False, CHAT_REFUSAL
        if other:
            return False, PRESS_REFUSAL
        ending = self.__dict__.get("_confirm_settled", {}).get(ask_id)
        if ending is not None:
            # Shielded: a repeat that goes away must not cancel the press.
            return (await asyncio.shield(ending)
                    if isinstance(ending, asyncio.Future) else ending)
        if option not in (1, 2):
            return False, "pick one of the options"
        taken = self._confirm_take(ask_id)
        if taken is None:
            return False, GONE_REFUSAL
        confirm, rows = taken
        ending = asyncio.get_running_loop().create_future()
        self._confirm_remember(ask_id, ending)
        result = (False, "Dark Army could not deliver that answer")
        try:
            if option == 2:
                self._confirm_count("no", surface, confirm, len(rows))
                result = (True, LEFT_OPEN)
            else:
                result = await self._confirm_run(confirm, rows, surface)
        finally:
            ending.set_result(result)
        return result

    async def _confirm_run(self, confirm: dict, rows: list,
                           surface: str) -> tuple:
        press = steering.pressing()
        typed, waiting, refused, last = 0, 0, 0, ""
        for member, _seen in rows:
            item = self._confirm_item(member["ask_id"])
            if item is None \
                    or chief_waiting.digest(item) != member["digest"]:
                refused, last = refused + 1, CHANGED_REFUSAL
                continue
            if self._queue_with_him(item, time.time()):
                refused, last = refused + 1, self._queue_refusal(item)
                continue
            # A mark of its own for each, or the second reads as a repeat.
            mine = contextlib.nullcontext()
            if press.dedupe:
                mine = steering.calling(replace(
                    press, dedupe=steering.entry_mark(
                        press.dedupe, "member", member["ask_id"], {})))
            with mine:
                ok, detail = await self._queue_answer_item(
                    item, member["option"], member["text"], surface,
                    picks=[tuple(p) for p in member["parts"]] or None)
            if not ok:
                refused, last = refused + 1, detail
            elif (detail == steering.STEER_QUEUED_NOTE
                    or chief.HANDS_OVER in str(detail or "")):
                waiting += 1
            else:
                typed += 1
        self._confirm_count("yes", surface, confirm, len(rows), typed, refused)
        if refused == len(rows):
            return False, last
        return True, chief.group_answered(typed, waiting, last)

    def _confirm_count(self, outcome: str, surface: str, confirm: dict,
                       answers: int, typed: int = 0, refused: int = 0) -> None:
        """Closed words and numbers only."""
        try:
            self.track_event("waiting_confirm_settled", {
                "outcome": outcome, "surface": surface, "answers": answers,
                "typed": typed, "refused": refused,
                "age_minutes": max(0, int(
                    (time.time() - float(confirm.get("at") or 0)) / 60))})
        except Exception:
            logger.debug("could not count a settled press", exc_info=True)
