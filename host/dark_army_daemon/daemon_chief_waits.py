"""`dark_army_change_waits`: the Chief Agent changes one card's Waits on list
at the person's word (`docs/chief-agent.md`, *Changing what a card waits on*).

One verb, `chief_change_waits`: named cards added to or removed from the
card's `blocked_by`, all or nothing, with the person's words left on the
card's thread. The store refuses what it refuses for a person's edit (a
self-wait, a loop, another project, a card changed meanwhile); the checks a
client makes for the person, and a running card, are made here. Nothing is
started or queued: a queued card with nothing left to wait for is started by
the ordinary reconcile when its turn comes.
"""

from __future__ import annotations

import asyncio
import logging

from . import board, board_queue, board_workflow
from .daemon_board import MAX_DEPENDENCY_REF_CHARS
from .daemon_chief import CHIEF_ONLY_REFUSAL
from .daemon_handoff_verbs import MAX_WORD_CHARS, WORD_REFUSAL

logger = logging.getLogger("dark-army.chief")

#: The note left on the card's thread. The words come first, so the store's
#: clamp can only cut titles.
WAITS_NOTE = ("Waits on changed by the Chief Agent on your word: "
              "“{word}”.")
NOTHING_NAMED_REFUSAL = "name at least one card to add or remove"
TOO_MANY_REFUSAL = (f"a card waits on at most {board.MAX_BLOCKERS} cards, so "
                    f"name at most {board.MAX_BLOCKERS} to add or remove")
UNREADABLE_REFUSAL = ("add and remove are lists of card ids or exact titles, "
                      "and one of them could not be read")
LONG_NAME_REFUSAL = (f"a card's name is at most {MAX_DEPENDENCY_REF_CHARS} "
                     "characters")
BOTH_REFUSAL = "a card is named both to add and to remove"
SELF_REFUSAL = "a card cannot wait on itself"
STATE_REFUSAL = ("that card is {state}, so what it waits on can no longer be "
                 "changed")
DONE_REFUSAL = "a card in Done cannot be added: there is nothing to wait for"
UNMERGED_REFUSAL = ("a card in Done cannot be added, and {names} is in Done "
                    "with its work not merged yet: merge it before this card "
                    "starts")
DELETED_TITLE = "a deleted card"


def _refs(value) -> tuple:
    """`(names, refusal)`: the names a call gave, stripped, repeats dropped.
    A value that cannot be read is refused rather than left out, or half of
    an all-or-nothing call would land. It stops at one name too many, which
    `_waits_refusal` then refuses, so a huge list costs nothing."""
    if value is None:
        return [], ""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return [], UNREADABLE_REFUSAL
    out: list = []
    for item in value:
        text = item.strip() if isinstance(item, str) else ""
        if not text:
            return [], UNREADABLE_REFUSAL
        if len(text) > MAX_DEPENDENCY_REF_CHARS:
            # The resolver would cut it and match what is left.
            return [], LONG_NAME_REFUSAL
        if text not in out:
            out.append(text)
        if len(out) > board.MAX_BLOCKERS:
            break
    return out, ""


def _quoted(titles) -> str:
    return ", ".join(f'"{t}"' for t in titles)


class ChiefWaitsMixin:
    """The Chief Agent's change of waits. Mixed into `BobDaemon`."""

    async def chief_change_waits(self, session_id: str, card_id: str,
                                 add, remove, word: str) -> tuple:
        """Change one card's Waits on list. `(card_or_None, answer or
        refusal)`. Only the Chief Agent, only with the person's word, and a
        refusal writes nothing."""
        if not self._is_chief_session(session_id):
            return None, CHIEF_ONLY_REFUSAL
        word = str(word or "").strip()[:MAX_WORD_CHARS]
        if not word:
            return None, WORD_REFUSAL
        if self._board is None:
            return None, "the board is not open"
        card_id = str(card_id or "").strip()
        if not card_id or len(card_id) > 64:
            return None, "name the card by its id"
        card = await self._board_call("get", card_id)
        if not card:
            return None, "no card has that id"
        card_id = str(card.get("id") or card_id)
        add, unread_add = _refs(add)
        remove, unread_remove = _refs(remove)
        refusal = (unread_add or unread_remove
                   or self._waits_refusal(card, add, remove))
        plan = None
        if not refusal:
            plan = await asyncio.get_running_loop().run_in_executor(
                None, self._waits_plan_sync, card, add, remove)
            refusal = plan["refusal"]
        if not refusal and (plan["added"] or plan["removed"]):
            # A start or a finish is written without stepping the revision,
            # so the card is read again after the hop. The revision stays the
            # one read first, which a person's change in between fails.
            now = await self._board_call("get", card_id)
            if not now:
                refusal = "no card has that id"
            else:
                refusal = self._waits_refusal(now, add, remove)
                if (not refusal and board.parse_ids(now.get("blocked_by"))
                        != board.parse_ids(card.get("blocked_by"))):
                    refusal = "its list changed meanwhile; ask again"
        if not refusal and (plan["added"] or plan["removed"]):
            moved, detail = await self.update_card(card_id, {
                "blocked_by": board.join_ids(plan["ids"]),
                "expected_revision": card.get("revision")})
            if moved is None:
                refusal = str(detail or "Dark Army refused the change")
            else:
                card = moved
        if refusal:
            self._count_waits("refused", 0, 0)
            return None, refusal
        self._count_waits("done", len(plan["added"]), len(plan["removed"]))
        if not (plan["added"] or plan["removed"]):
            await self._publish_board()
            return card, (f"Nothing changed: it already waits that way. "
                          f"{self._waits_now(card_id)}")
        return card, await self._waits_changed(session_id, card, plan, word)

    def _waits_refusal(self, card: dict, add: list, remove: list) -> str:
        """What refuses the call before any name is resolved; `""`."""
        if not add and not remove:
            return NOTHING_NAMED_REFUSAL
        if max(len(add), len(remove)) > board.MAX_BLOCKERS:
            return TOO_MANY_REFUSAL
        if {r.lower() for r in add} & {r.lower() for r in remove}:
            return BOTH_REFUSAL
        column = str(card.get("column_name") or "")
        if column == "in_progress":
            return STATE_REFUSAL.format(state="In progress")
        if column == "done":
            return STATE_REFUSAL.format(state="finished")
        if self._cancel_preparing(card):
            return STATE_REFUSAL.format(state="starting")
        return ""

    def _waits_plan_sync(self, card: dict, add: list, remove: list) -> dict:
        """The list as it would be: `{refusal, ids, added, removed, titles,
        planned}`. `titles` names the added and removed ids, `planned` the
        removed ones the card's plan still names and that still hold it. **Executor.**"""
        cid = str(card.get("id") or "")
        root = str(card.get("root") or "")
        current = board.parse_ids(card.get("blocked_by"))
        out = {"refusal": "", "ids": current, "added": [], "removed": [],
               "titles": {}, "planned": []}
        if cid in add or cid in remove:
            out["refusal"] = SELF_REFUSAL
            return out
        # An id already on the list is taken as it is: its card may be gone.
        removed = [r for r in remove if r in current]
        adding: list = []
        own = str(card.get("title") or "").strip().lower()
        for refs, into in (([r for r in remove if r not in current], removed),
                           (add, adding)):
            ids, refusal = self._resolve_dependency_refs(refs, root, cid)
            if refusal:
                # The resolver leaves the card itself out, so its own title
                # would read as no card at all.
                named_self = any(
                    r.lower() == own
                    and refusal == f'no card in this project is called "{r}"'
                    for r in refs)
                out["refusal"] = SELF_REFUSAL if named_self else refusal
                return out
            into.extend(i for i in ids if i not in into)
        if set(adding) & set(removed):
            out["refusal"] = BOTH_REFUSAL
            return out
        if any(i not in current for i in removed):
            out["refusal"] = "a card named to remove is not on its list"
            return out
        added = [i for i in adding if i not in current]
        found = {i: self._board.get(i) for i in added + removed}
        out["titles"] = {
            i: str((c or {}).get("title") or "").strip() or DELETED_TITLE
            for i, c in found.items()}
        finished = [i for i in added
                    if str((found[i] or {}).get("column_name") or "") == "done"]
        if finished:
            # Done with its branch still unmerged is not finished work
            # (`board_queue.dependency_met`), so it is not said to be.
            unmerged = [i for i in finished
                        if board_queue.merge_pending(found[i])]
            out["refusal"] = (
                UNMERGED_REFUSAL.format(
                    names=_quoted(out["titles"][i] for i in unmerged))
                if unmerged else DONE_REFUSAL)
            return out
        ids = [i for i in current if i not in removed] + added
        if len(ids) > board.MAX_BLOCKERS:
            out["refusal"] = (f"that would make {len(ids)} cards, and a card "
                              f"waits on at most {board.MAX_BLOCKERS}")
            return out
        out.update(ids=ids, added=added, removed=removed,
                   planned=self._waits_planned_sync(card, removed))
        return out

    def _waits_planned_sync(self, card: dict, removed: list) -> list:
        """The removed ids the plan's `Depends on:` line still names and that
        still hold it, so a new press of Start stops on them
        (`_press_dependency_prelude`). One already met stops nothing."""
        path = str(card.get("plan_path") or "")
        if not removed or not path:
            return []
        try:
            refs = board_workflow.read_plan_depends_on(path)
            named = self._match_dependency_refs(
                refs, str(card.get("root") or ""),
                str(card.get("id") or ""))["ids"]
            unmet = {e["id"] for e in self._unmet_dependencies(
                {"blocked_by": board.join_ids(
                    [i for i in removed if i in named])}, {},
                self._dependency_running_ids(self._agents_snapshot_cache))}
        except Exception:  # noqa: BLE001 — an unreadable plan warns of nothing
            logger.debug("could not read a plan's waits", exc_info=True)
            return []
        return [i for i in removed if i in unmet]

    def _waits_now(self, card_id: str) -> str:
        """The card's published `dependency_line`, so the answer and the tile
        cannot disagree."""
        line = next((c.get("dependency_line") for c in self._board_cards()
                     if c.get("id") == card_id), "")
        return f"{line}." if line else "It waits on nothing now."

    def _waits_start_words(self, card: dict) -> str:
        """What may start the card from here. Several things press Start
        without a person, so only the queue's own drain is promised."""
        if str(card.get("queue_state") or "") == "queued":
            # `_queue_decision`'s two switches.
            if self.board_dispatch_enabled and self.board_autostart_enabled:
                return "It is queued, so it starts when its turn comes."
            return ("It is queued, but starting queued cards is switched off, "
                    "so it waits for a press of Start.")
        why = ""
        if str(card.get("goal_id") or ""):
            why = "its goal's autopilot may start it"
        elif str(card.get("batch_id") or ""):
            why = "it may start with its batch"
        elif (str(card.get("column_name") or "") == "prep"
              and str(card.get("start_when_planned") or "") == "1"):
            why = "it is set to start once it is planned"
        said = "It is not queued, and this change itself starts nothing"
        return f"{said}; {why}." if why else f"{said}."

    def _count_waits(self, outcome: str, added: int, removed: int) -> None:
        try:
            self.track_event("chief_waits_changed",
                             {"outcome": outcome, "added": added,
                              "removed": removed})
        except Exception:
            logger.debug("could not count a change of waits", exc_info=True)

    async def _waits_changed(self, session_id: str, card: dict, plan: dict,
                             word: str) -> str:
        """Record a change that landed and word the answer."""
        cid = str(card.get("id") or "")
        titles = plan["titles"]
        added = _quoted(titles[i] for i in plan["added"])
        removed = _quoted(titles[i] for i in plan["removed"])
        note = [WAITS_NOTE.format(word=word)]
        said = []
        if added:
            note.append(f"Added: {added}.")
            said.append(f"Added {added}.")
        if removed:
            note.append(f"Removed: {removed}.")
            said.append(f"Removed {removed}.")
        await self._chief_card_note(cid, " ".join(note))
        await self._publish_board()
        try:
            self._log_event("chief_waits_changed",
                            project=str(card.get("project") or ""),
                            title=str(card.get("title") or ""), card_id=cid,
                            session_id=session_id, nickname="",
                            detail={"added": len(plan["added"]),
                                    "removed": len(plan["removed"]),
                                    "persons_word": word})
        except Exception:
            logger.debug("could not log a change of waits", exc_info=True)
        logger.info("the Chief Agent changed what card %s waits on", cid[:8])
        said.append(self._waits_now(cid))
        said.append(self._waits_start_words(card))
        if plan["planned"]:
            names = _quoted(titles[i] for i in plan["planned"])
            said.append(f"Its plan still names {names} on its Depends on: "
                        "line, so a new press of Start will stop on it again "
                        "until a Lead takes it off that line.")
        return " ".join(said)

    async def _handle_chief_waits_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id or not self._channel_proved(msg):
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        card, detail = await self.chief_change_waits(
            session_id, str(msg.get("card_id") or ""),
            msg.get("add"), msg.get("remove"),
            str(msg.get("persons_word") or ""))
        if card is None:
            return {"ok": False, "detail": detail}
        return {"ok": True, "detail": detail, "title": card.get("title"),
                "project": card.get("project")}
