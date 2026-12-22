"""`dark_army_cancel_card`: the Chief Agent calls a card off at the person's
word (`docs/chief-agent.md`, *Cancelling a card*).

One verb, `chief_cancel_card`. It looks at the card as it is now, does the one
thing that fits, and looks again, at most `CANCEL_ROUNDS` times: out of the
start queue or the line for Review & merge; else its agent is stopped; else the
card is put down in Prep. A card already merged or merging, a running goal and
a card sharing its agent are refused in words. Nothing here merges, pushes,
removes a branch or a folder, or finishes a card: the close of the terminal is
never the person's own press (which would file the card as finished), and no
merge is ever pressed.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time

import psutil

from . import chief, goals, merges, pid_resolver, work_record
from .daemon_chief import CHIEF_ONLY_REFUSAL
from .daemon_handoff_verbs import MAX_WORD_CHARS, WORD_REFUSAL

logger = logging.getLogger("dark-army.chief")

#: Looks at the card one cancel may take.
CANCEL_ROUNDS = 4
#: The longest a cancel waits for a card that is just starting.
CANCEL_SETTLE_SECONDS = 20
#: The longest it waits for a stopped agent's process to go.
CANCEL_STOP_SECONDS = 10

MERGED_REFUSAL = "that card is already merged; cancelling cannot undo it"
MERGING_REFUSAL = "its merge is under way, so nothing was stopped"
GOAL_REFUSAL = ("that is a running goal; pause it by moving it to Backlog")
SHARED_REFUSAL = ("{n} cards share that agent, so stopping it would end them "
                  "all")
BATCH_REFUSAL = SHARED_REFUSAL + "; take the card out with Leave batch first"
STARTING_REFUSAL = "it is just starting; ask again in a minute"
STOP_REFUSAL = ("Dark Army could not stop its agent, so the card is left as "
                "it is")
BUSY_REFUSAL = "that card is already being cancelled"
MOVING_REFUSAL = "the card kept changing; ask again in a minute"

#: The note left on the card's thread.
CANCEL_NOTE = ("Cancelled by the Chief Agent on your word: "
               "\u201c{word}\u201d.")
#: Said only of a card with a branch of its own: one that ran in the project
#: folder may have committed there.
NOTHING_MERGED = "Nothing was merged."
#: What is left of a card with no branch.
FOLDER_DONE = ("It ran in the project folder itself, so anything it committed "
               "is already on that folder's branch and nothing was undone.")
FOLDER_EDITS = "Its edits stay in the project folder."

_PUT_DOWN = {"column_name": "prep", "queue_state": "", "queued_at": None,
             "start_when_planned": ""}


class ChiefCancelMixin:
    """The Chief Agent's cancel. Mixed into `BobDaemon`."""

    async def chief_cancel_card(self, session_id: str, card_id: str,
                                word: str) -> tuple:
        """Cancel one card. `(card_or_None, answer or refusal)`. Only the
        Chief Agent, only with the person's word. The kill switch does not
        stop it: a cancel only ever ends work."""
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
        was = self._cancel_was(card)
        running = self.__dict__.setdefault("_chief_cancelling", set())
        if card_id in running:
            self._count_cancel(was, "refused")
            return None, BUSY_REFUSAL
        running.add(card_id)
        try:
            done, detail = await self._cancel_rounds(card_id)
            if done is None:
                self._count_cancel(was, "refused")
                return None, detail
            answer = await self._cancelled(session_id, done, was, detail, word)
            return done, answer
        finally:
            running.discard(card_id)

    async def _cancel_rounds(self, card_id: str) -> tuple:
        """`(put-down card, facts)` or `(None, refusal)`. `facts` is
        `{stopped, nick, column, branch_card}` about the card as it was."""
        stopped: set = set()
        facts = {"stopped": False, "nick": "", "column": "", "card": None}
        deadline = None
        for _round in range(CANCEL_ROUNDS):
            card = await self._board_call("get", card_id)
            if not card:
                return None, "no card has that id"
            if facts["card"] is None:
                facts["card"] = card
                facts["column"] = str(card.get("column_name") or "")
            refusal = await self._cancel_refusal(card)
            if refusal:
                return None, refusal
            if (str(card.get("queue_state") or "") == "queued"
                    or self._review_merge_phase(card_id) == "waiting"):
                # A queue that started it in between is seen next round.
                await self.unqueue_card(card_id)
                continue
            if self._cancel_starting(card):
                if deadline is None:
                    deadline = time.monotonic() + CANCEL_SETTLE_SECONDS
                while (card and self._cancel_starting(card)
                       and time.monotonic() < deadline):
                    await asyncio.sleep(1)
                    card = await self._board_call("get", card_id)
                if card and self._cancel_starting(card):
                    return None, STARTING_REFUSAL
                continue
            sid = self._cancel_live_sid(card)
            if sid and sid not in stopped:
                nick = self._cancel_nick(sid)
                outcome = await self._cancel_stop(card_id, sid)
                if outcome is None:                 # the session changed
                    continue
                if not outcome:
                    return None, STOP_REFUSAL
                stopped.add(sid)
                facts.update(stopped=True, nick=nick)
                continue
            # Stop first, unlink second: never an agent building with no card.
            moved, detail = await self.reset_card(card_id, dict(_PUT_DOWN))
            if moved is None:
                return None, str(detail or "Dark Army refused to move it")
            after = await self._board_call("get", card_id)
            if (after and after.get("column_name") == "prep"
                    and not after.get("queue_state")
                    and not after.get("session_id")
                    and not after.get("refine_session_id")):
                return after, facts
        return None, MOVING_REFUSAL

    # --- reading the card ----------------------------------------------------

    def _cancel_preparing(self, card: dict) -> bool:
        return str(card.get("id") or "") in (
            getattr(self, "_worktree_preparing", None) or {})

    def _cancel_starting(self, card: dict) -> bool:
        """Starting, with no session yet to stop."""
        if self._cancel_preparing(card):
            return True
        return any(str(card.get(state) or "") == "dispatching"
                   and not str(card.get(sid) or "")
                   for state, sid in (("link_state", "session_id"),
                                      ("refine_state", "refine_session_id")))

    @staticmethod
    def _cancel_live_sid(card: dict) -> str:
        """The session on the card: its run's, else its planner's."""
        for state, key in (("link_state", "session_id"),
                           ("refine_state", "refine_session_id")):
            if (str(card.get(state) or "") in ("live", "dispatching")
                    and str(card.get(key) or "")):
                return str(card.get(key))
        return ""

    def _cancel_was(self, card: dict) -> str:
        """What the card was: `queued` / `running` / `planning` / `starting` /
        `finished` / `waiting` (anything not yet running)."""
        column = str(card.get("column_name") or "")
        queued = str(card.get("queue_state") or "") == "queued"
        if queued:
            return "queued"
        if self._review_merge_phase(str(card.get("id") or "")) == "waiting":
            return "waiting"
        if self._cancel_starting(card):
            return "starting"
        if str(card.get("link_state") or "") == "live":
            return "running"
        if str(card.get("refine_state") or "") == "live":
            return "planning"
        if column == "done":
            return "finished"
        return "running" if column == "in_progress" else "waiting"

    async def _cancel_refusal(self, card: dict) -> str:
        """What cannot be undone or must not be touched, in words; `""`."""
        cid = str(card.get("id") or "")
        if str(card.get("merge_state") or "") == "merged":
            return MERGED_REFUSAL
        if (cid in (getattr(self, "_merging", None) or {})
                or cid in ((getattr(self, "_merge_batch", None) or {})
                           .get("queue") or [])
                or self._review_merge_phase(cid) in ("reviewing", "approved")):
            return MERGING_REFUSAL
        if (str(card.get("kind") or "") == goals.KIND_GOAL
                and str(card.get("column_name") or "") == "in_progress"):
            return GOAL_REFUSAL
        batch = str(card.get("batch_id") or "")
        sid = self._cancel_live_sid(card)
        if not batch and not sid:
            return ""
        cards = await self._board_call("cards") or []
        members = {str(c.get("id") or "") for c in cards
                   if batch and str(c.get("batch_id") or "") == batch}
        # A finished batch keeps its mark: it is shared only while a member
        # still waits or this card's own agent is on it.
        waiting = any(
            str(c.get("id") or "") in members
            and str(c.get("column_name") or "") == "backlog"
            and not str(c.get("session_id") or "") for c in cards)
        if batch and (waiting or str(card.get("link_state") or "")
                      in ("live", "dispatching")):
            return BATCH_REFUSAL.format(n=len(members))
        if batch and sid and sid != str(card.get("session_id") or ""):
            # A planning batch binds its cards one by one: a sibling with no
            # session id yet shares the planner all the same.
            planning = sum(
                1 for c in cards
                if str(c.get("id") or "") in members
                and str(c.get("id") or "") != cid
                and str(c.get("refine_state") or "")
                in ("live", "dispatching"))
            if planning:
                return SHARED_REFUSAL.format(n=planning + 1)
        if sid:
            # `_card_shares_session`'s rule, for a run or a planner.
            key = ("session_id"
                   if sid == str(card.get("session_id") or "")
                   else "refine_session_id")
            others = sum(1 for c in cards if str(c.get(key) or "") == sid
                         and str(c.get("id") or "") != cid)
            if others:
                return SHARED_REFUSAL.format(n=others + 1)
        return ""

    def _cancel_nick(self, sid: str) -> str:
        try:
            return str(self._identities.peek(sid) or "")
        except Exception:
            return ""

    # --- stopping ------------------------------------------------------------

    def _cancel_pid(self, sid: str):
        state = self._session_states.get(sid)
        pid = self._ensure_session_pid(sid, state) if state else None
        if pid is None:
            pid = self._roster_pid(sid)
        if pid is None:
            record = self._codex_records.get(sid)
            identity = getattr(record, "process_identity", None)
            pid = getattr(identity, "pid", None)
        return pid

    @staticmethod
    def _cancel_process_alive(pid: int, provider: str) -> bool:
        """Whether the recorded process may still be that session's.
        **Executor.** A process that cannot be read (macOS raises
        `SystemError` from cmdline() on an exiting one) is not yet known, so
        the caller looks again; it is never read as gone on that alone.
        Nothing is signalled on this answer."""
        if not psutil.pid_exists(pid):
            return False
        if provider == "codex":
            return True
        try:
            proc = psutil.Process(pid)
            return pid_resolver.looks_like_session(
                proc.name(), " ".join(proc.cmdline() or []),
                provider or None)
        except psutil.NoSuchProcess:                  # a zombie too
            return False
        except (psutil.Error, OSError, SystemError):
            return True

    async def _cancel_stop(self, card_id: str, sid: str):
        """Stop `sid`'s run: `True` once its process is gone, `False` when it
        could not be stopped, `None` when the card now names another session.
        Both closes check identity as they fire; an open permission prompt is
        left unanswered and ends with the session."""
        card = await self._board_call("get", card_id)
        if not card or self._cancel_live_sid(card) != sid:
            return None
        from .daemon import PROCESS_UNREADABLE_REFUSAL

        pid = self._cancel_pid(sid)
        provider = self._session_provider(sid) or ""
        try:
            ok, detail = await self._close_session_terminal(
                sid, check_stopped=False)
        except SystemError:
            ok, detail = False, PROCESS_UNREADABLE_REFUSAL
        if not ok:
            ok, detail = await self._cancel_signal(sid)
        loop = asyncio.get_running_loop()
        deadline = time.monotonic() + CANCEL_STOP_SECONDS
        while True:
            if not ok and detail != PROCESS_UNREADABLE_REFUSAL:
                break
            if pid is None:
                if ok:
                    return True
            elif not await loop.run_in_executor(
                    None, self._cancel_process_alive, pid, provider):
                return True
            if time.monotonic() >= deadline:
                break
            await asyncio.sleep(0.5)
            if not ok:                  # unreadable: nothing was signalled
                ok, detail = await self._cancel_signal(sid)
        logger.info("a cancel could not stop %s (%s)", sid[:12], detail)
        return False

    async def _cancel_signal(self, sid: str) -> tuple:
        from .daemon import PROCESS_UNREADABLE_REFUSAL

        try:
            return await self.stop_session_recorded(sid)
        except SystemError:
            return False, PROCESS_UNREADABLE_REFUSAL

    # --- after -----------------------------------------------------------------

    def _count_cancel(self, was: str, outcome: str) -> None:
        try:
            self.track_event("chief_card_cancelled",
                             {"was": was, "outcome": outcome})
        except Exception:
            logger.debug("could not count a cancel", exc_info=True)

    async def _cancelled(self, session_id: str, card: dict, was: str,
                         facts: dict, word: str) -> str:
        """Record a cancel that landed, tell the Lead following the card, and
        word the answer."""
        cid = str(card.get("id") or "")
        title = str(card.get("title") or "")
        state = self._chief_state()
        cancelled = dict(state.get("cancelled") or {})
        cancelled[cid] = time.time()
        state["cancelled"] = chief.clean_cancelled(cancelled)
        self._chief_save_lines()
        self._queue_drop_ready(cid)
        # The card as put down keeps the branch a start gave it in between.
        branch = str(card.get("worktree_branch") or "")
        before = facts["card"] or {}
        column = facts["column"]
        ran = facts["stopped"] or (column == "in_progress" and bool(
            str(before.get("session_id") or "")))
        folder = ""
        if not branch:
            folder = (FOLDER_DONE if column == "done"
                      else FOLDER_EDITS if ran else "")
        note = NOTHING_MERGED if branch else folder
        await self._chief_card_note(
            cid, " ".join(x for x in (CANCEL_NOTE.format(word=word), note)
                          if x))
        await self._publish_board()
        self._cancel_tell_lead(session_id, cid, title, word)
        try:
            self._log_event("chief_card_cancelled",
                            project=str(card.get("project") or ""),
                            title=title, card_id=cid, session_id=session_id,
                            nickname="",
                            detail={"was": was, "persons_word": word})
        except Exception:
            logger.debug("could not log a cancel", exc_info=True)
        self._count_cancel(was, "done")
        logger.info("the Chief Agent cancelled board card %s", cid[:8])
        work = folder
        if branch:
            work = await asyncio.get_running_loop().run_in_executor(
                None, self._cancel_work_words, card)
        return " ".join(x for x in (
            f"Cancelled: {self._cancel_what(was, facts, branch)}.",
            "Nothing merged." if branch else "", work) if x)

    @staticmethod
    def _cancel_what(was: str, facts: dict, branch: str) -> str:
        who = facts["nick"] or "its agent"
        if facts["stopped"]:
            doing = {"planning": "planned", "starting": "started",
                     "queued": "started"}.get(was, "built")
            return f"it was being {doing} by {who}, now stopped"
        if was == "queued":
            return "it was waiting in the queue and is out of it"
        if facts["column"] == "done":
            if was == "waiting":
                return ("it was finished and waiting for Review & merge, and "
                        "is out of that line")
            return ("it was finished and not merged" if branch
                    else "it was finished")
        if facts["column"] == "in_progress":
            return "its run had already stopped"
        return "it had not started"

    def _cancel_root_ok(self, root: str) -> bool:
        return bool(root) and os.path.isdir(root)

    def _cancel_work_words(self, card: dict) -> str:
        """What is left on the card's own branch. **Executor.** Whether there
        is any work comes from `_card_built_nothing_sync`; what cannot be read
        is said as kept."""
        branch = str(card.get("worktree_branch") or "")
        try:
            if self._card_built_nothing_sync(card):
                return "Its branch holds no work."
            root = str(card.get("root") or "")
            parts = []
            trunk = (self._merge_trunk_sync(root)
                     if self._cancel_root_ok(root) else "")
            if trunk:
                ok, out, _why = self._git_blocking(
                    merges.argv_ahead_behind(root, trunk, branch), root)
                ahead = int(out.split()[1]) if ok else 0
                if ahead:
                    parts.append(f"{ahead} commit" + ("s" if ahead > 1 else ""))
                tree = str(card.get("worktree_path") or "")
                if tree and os.path.isdir(tree):
                    ok, out, _why = self._git_blocking(
                        work_record._git_read(tree) + ["status", "--porcelain"],
                        tree)
                    if ok and out.strip():
                        parts.append("unsaved edits")
            if parts:
                return f"Its branch keeps {' and '.join(parts)}."
        except Exception:
            logger.debug("could not read a cancelled card's work",
                         exc_info=True)
        return "Its branch and folder are kept."

    def _cancel_tell_lead(self, session_id: str, cid: str, title: str,
                          word: str) -> None:
        """End the card's permission, drop its coordination and its waiting
        milestones, and tell the Lead that followed it and the one that held
        it, first in its line."""
        rec = self._chief_state().setdefault("coordinating", {}).get(cid)
        holder = self._permission_take_back(cid, "")
        tabs = []
        for tab in ((rec or {}).get("tab"), holder):
            if tab and tab not in tabs:
                tabs.append(tab)
        for tab in tabs:
            entry = next((p for p in self._delegate_pool("mission")
                          if p["tab"] == tab), None)
            if entry is None or not entry["session_id"]:
                continue
            ok, detail = self._delegate_queue(
                session_id, "mission", entry["tab"],
                chief.coordination_text("cancelled", title, cid, word),
                entry["label"], kind="milestone", card=cid, now=True)
            if not ok:
                logger.info("the Lead was not told of a cancel (%s)", detail)
                continue
            try:
                self.track_event("lead_coordination_routed",
                                 {"kind": "cancelled"})
            except Exception:
                logger.debug("could not count a coordination", exc_info=True)

    async def _handle_chief_cancel_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id or not self._channel_proved(msg):
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        card, detail = await self.chief_cancel_card(
            session_id, str(msg.get("card_id") or ""),
            str(msg.get("persons_word") or ""))
        if card is None:
            return {"ok": False, "detail": detail}
        return {"ok": True, "detail": detail, "title": card.get("title"),
                "project": card.get("project")}
