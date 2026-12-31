"""Fast track: one Lead plans, makes and commits a small change in one run.

The daemon's half of `docs/fast-track.md`: start, land, stop, take back, the
work clock and the restart. The rules (what is small, what a refusal says)
are `fast_track.py`; this module runs git, the checks and the reader, and
moves the card. It never pushes, never stashes and never edits the person's
unsaved work: the last move is `_merge_checkout_gate(carry=False)`.

Every verb runs on the loop. A record is replaced whole, never mutated in
place, because the board's executor reads which cards are on a fast track.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import secrets
import time

from . import (dispatch, factory_fix, fast_track as ft, goals, lead_permission, merges,
               origin, paths, work_record, worktrees)
from .daemon_rebuild import HELD

logger = logging.getLogger("dark-army.fast-track")


def _git_line(out: bytes) -> str:
    return (out or b"").decode("utf-8", "replace").strip()


class FastTrackMixin:
    """`dark_army_fast_track` and everything behind it."""

    #: The person's switch (`fast_track`), off until they turn it on.
    fast_track_enabled: bool = False
    #: How often a waiting hand-in looks again.
    _FAST_POLL_SECONDS = 5.0
    #: How long the reader may take, and how long it may wait for a place.
    _FAST_READER_SECONDS = 20 * 60
    #: How long a tab may be missing before its run goes back.
    _FAST_GONE_SECONDS = 120.0

    # -- state -------------------------------------------------------------

    def _fast_now(self) -> float:
        return time.time()

    def _fast_all(self) -> dict:
        return self.__dict__.get("_fast_tracks") or {}

    def _fast_rec(self, card_id) -> dict:
        if factory_fix.is_fix(card_id):
            # The Delivery Agent's lane shares the reader (`_fast_run_reader`),
            # which reads in the fresh copy, never the agent's own.
            rec = self._fix_rec(card_id)
            return {**rec, "path": rec.get("check_path") or ""} if rec else {}
        return dict(self._fast_all().get(str(card_id or "")) or {})

    def fast_running_ids(self) -> frozenset:
        """Cards with a fast track under way. Safe from the executor."""
        return frozenset(c for c, r in self._fast_all().items()
                         if r.get("stage") in ft.OPEN_STAGES)

    def _fast_card_held(self, card_id) -> str:
        """The refusal for Start, Refine, move and delete of a card on a
        fast track."""
        return (ft.CARD_HELD_REFUSAL
                if str(card_id or "") in self.fast_running_ids() else "")

    def _fast_landing_in(self, root: str) -> bool:
        return any(r.get("root") == root and not r.get("on_main")
                   and r.get("stage") in ("checking", "landing")
                   for r in self._fast_all().values())

    async def _fast_put(self, rec: dict) -> None:
        self._fast_tracks = {**self._fast_all(), rec["card"]: dict(rec)}
        data = ft.dump_records(self._fast_tracks)
        try:
            await asyncio.get_running_loop().run_in_executor(
                None, functools.partial(paths.atomic_write_json,
                                        paths.FAST_TRACKS_PATH, data))
        except Exception:
            logger.warning("could not save the fast-track record",
                           exc_info=True)

    def _fast_worked(self, rec: dict) -> float:
        """Seconds of work so far; checks and waiting do not count."""
        since = rec.get("working_since") or 0
        live = self._fast_now() - since \
            if rec.get("stage") == "working" and since else 0
        return float(rec.get("worked") or 0) + max(0.0, live)

    def _fast_spawn(self, coroutine) -> None:
        tasks = self.__dict__.setdefault("_fast_tasks", set())
        task = asyncio.ensure_future(coroutine)
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    def _fast_disarm(self, cid: str) -> None:
        handle = self.__dict__.setdefault("_fast_timers", {}).pop(cid, None)
        if handle is not None:
            handle.cancel()

    def _fast_arm(self, cid: str) -> None:
        self._fast_disarm(cid)
        rec = self._fast_rec(cid)
        if rec.get("stage") != "working":
            return
        delay = max(0.0, ft.WORK_SECONDS - self._fast_worked(rec))
        self._fast_timers[cid] = asyncio.get_running_loop().call_later(
            delay, lambda: self._fast_spawn(self._fast_time_up(cid)))

    async def _fast_time_up(self, cid: str) -> None:
        await self._quiet_uncount(time.time())
        rec = self._fast_rec(cid)
        if rec.get("stage") != "working":
            return
        if self._quiet_hold():
            # No limit ends during quiet time: looked at again in a minute.
            self._fast_disarm(cid)
            self._fast_timers[cid] = asyncio.get_running_loop().call_later(
                60.0, lambda: self._fast_spawn(self._fast_time_up(cid)))
            return
        if self._fast_worked(rec) < ft.WORK_SECONDS - 0.5:
            self._fast_arm(cid)
            return
        await self._fast_return(cid, "time", "the 20 minutes of work are up.")

    def _fast_switched_on(self) -> bool:
        return bool(self.fast_track_enabled and self.board_dispatch_enabled)

    def _fast_ended(self, rec: dict, outcome: str, reason: str) -> None:
        self.analytics().track("fast_track_ended", {
            "outcome": outcome,
            "reason": reason if reason in ft.REASONS else "none",
            "minutes": int(rec.get("minutes") or 0),
            "check_seconds": int(rec.get("check_seconds") or 0),
            "wait_seconds": int(rec.get("wait_seconds") or 0),
            "product_lines": int(rec.get("product_lines") or 0),
            "attempts": int(rec.get("attempts") or 0)})

    # -- telling the Lead ----------------------------------------------------

    def _fast_lead_session(self, rec: dict) -> str:
        """The session on the record's tab now: a fresh start keeps the tab."""
        for entry in self._delegate_pool("mission"):
            if entry["tab"] == rec.get("tab") and entry["session_id"]:
                return entry["session_id"]
        return str(rec.get("session_id") or "")

    async def _fast_say(self, rec: dict, text: str) -> None:
        sid = self._fast_lead_session(rec)
        pushed = bool(sid) and await self.push_channel_event(
            sid, text, {"kind": "fleet"})
        pending = self.__dict__.setdefault("_fast_pending_says", {})
        if not pushed:
            pending[rec["card"]] = text
            return
        pending.pop(rec["card"], None)
        # Dark Army wrote into this tab: an old hand-down's count is moved
        # past, so that line's own turn is not read as the person's.
        submits = int(self._prompt_submits.get(sid, 0))
        handed = self._chief_state().setdefault("handed", {})
        if sid in handed:
            handed[sid] = {**handed[sid], "submits": submits - 1,
                           "peers": self._peers(sid)}

    # -- who asks ------------------------------------------------------------

    def _fast_wrote(self, session_id: str, *, pushed: bool = False) -> None:
        """Dark Army is putting a line of its own in front of this session,
        or starting it with one: what it has of the person's is no longer the
        latest. The mark is spent by the next prompt's hook. A channel push
        (`pushed`) may fire no hook, so the person's own Enter clears it."""
        if not session_id:
            return
        self.__dict__.setdefault("_fast_person", set()).discard(session_id)
        name = "_fast_pushes" if pushed else "_fast_lines"
        self.__dict__.setdefault(name, set()).add(session_id)

    def _fast_bot_keys(self, handle: str, session_id: str = "") -> None:
        """The paired bot's raw keys are going into this terminal. One burst
        can send several prompts, so the mark outlives a prompt and is spent
        only by the person's own Enter (`_lead_person_words`)."""
        term = self._pty.get(handle)
        for sid in {session_id, str(getattr(term, "session_id", "") or "")}:
            if sid:
                self.__dict__.setdefault("_fast_person", set()).discard(sid)
                self.__dict__.setdefault("_fast_bots", set()).add(sid)

    def _fast_marks(self, session_id: str) -> tuple:
        """What `_fast_wrote` is about to change, for `_fast_unwrote`."""
        return (session_id in (self.__dict__.get("_fast_lines") or ()),
                session_id in (self.__dict__.get("_fast_person") or ()))

    def _fast_unwrote(self, session_id: str, marks: tuple) -> None:
        """The line `_fast_wrote` announced was never typed: put `marks` back,
        or the person's next prompt would be read as Dark Army's."""
        marked, person = marks
        if not marked:
            self.__dict__.setdefault("_fast_lines", set()).discard(session_id)
        if person:
            self.__dict__.setdefault("_fast_person", set()).add(session_id)

    def _fast_prompted(self, session_id: str, who: str) -> None:
        """A prompt nothing but a person or Dark Army sends (never a helper's
        hand-back) started a turn; `who` is `_lead_note_turn`'s reading, or
        `peer` for another session's message."""
        if who == "peer":
            # Not the person, and it uses up no mark of Dark Army's own line.
            self.__dict__.get("_fast_person", set()).discard(session_id)
            return
        ours = session_id in (self.__dict__.get("_fast_bots") or ())
        for name in ("_fast_lines", "_fast_pushes"):
            marks = self.__dict__.get(name) or set()
            ours = ours or session_id in marks
            marks.discard(session_id)
        person = self.__dict__.setdefault("_fast_person", set())
        if ours or who != "person":
            person.discard(session_id)
        else:
            person.add(session_id)

    def _fast_typed(self, session_id: str) -> bool:
        """`_person_wrote_last`, in a Lead tab they speak to directly."""
        return (self._may_start_directly(session_id)
                and self._person_wrote_last(session_id))

    def _person_wrote_last(self, session_id: str) -> bool:
        """The latest prompt in this tab is the person's own, by the door it
        came through and never by what it says. Unknown (a restart, no prompt
        seen) is no."""
        return (session_id in (self.__dict__.get("_fast_person") or ())
                and not self._woken_by_dark_army(session_id))

    async def _handle_fast_track_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = ((await self._board_request_session_fresh(port)) or ""
                      ) if port else ""
        if not session_id or not self._channel_proved(msg):
            return {"ok": False,
                    "detail": "Dark Army could not tell which session asked"}
        action = str(msg.get("action") or "")
        card_id = str(msg.get("card_id") or "")[:64]
        word = str(msg.get("persons_word") or "").strip()[:ft.MAX_WORD_CHARS]
        if action == "start":
            files = msg.get("files")
            ok, detail = await self.fast_track_start(
                session_id, card_id, msg.get("plan"),
                files if isinstance(files, list) else [], word)
        elif action == "land":
            ok, detail = await self.fast_track_land(session_id, card_id)
        elif action == "stop":
            ok, detail = await self.fast_track_stop(session_id, card_id)
        elif action == "take_back":
            ok, detail = await self.fast_track_take_back(
                session_id, card_id, word)
        else:
            ok, detail = False, "action is start, land, stop or take_back"
        return {"ok": bool(ok), "detail": detail}

    # -- start ---------------------------------------------------------------

    async def fast_track_start(self, session_id: str, card_id: str, plan,
                               files, persons_word: str = "") -> tuple:
        if self._board is None:
            return False, "the board is not open"
        if not self._fast_switched_on():
            return False, ft.OFF_REFUSAL
        lead = self._lead_of(session_id)
        if lead is None or not lead[1]:
            return False, ft.NOT_LEAD_REFUSAL
        async with self._dispatch_lock:
            return await self._fast_start_locked(
                session_id, str(card_id or ""), plan, files,
                str(persons_word or "").strip()[:ft.MAX_WORD_CHARS], lead[0])

    def _fast_who(self, session_id: str, card, word: str) -> str:
        if self._fast_typed(session_id):
            return "person"
        if word and self._lead_may(session_id, card)[0]:
            return "hand_off"
        return ""

    def _fast_who_takes_back(self, session_id: str, card, word: str) -> str:
        """As `_fast_who` for a card already in Done: a hand-off has to
        cover this card. `_lead_may` cannot say so, since it refuses every
        finished card."""
        if self._fast_typed(session_id):
            return "person"
        lead = self._lead_of(session_id)
        live = self._live_record(session_id)
        cid = str((card or {}).get("id") or "")
        if not word or not cid or lead is None or not live \
                or live.get("kind", "handoff") not in ("handoff", "answer") \
                or cid in (live.get("taken") or ()):
            return ""
        grant = self._grants().get(cid)
        if grant and grant.get("state") == lead_permission.TAKEN_BACK \
                and grant.get("tab") == lead[0]:
            return ""
        listed = live.get("cards")
        return "hand_off" if listed is None or cid in listed else ""

    def _fast_diary(self, action: str, card, session_id: str, who: str,
                    word: str) -> None:
        """The person's word, beside the act, in the diary (and the owner-only
        record): the kind has no analytics event and the word reaches no
        reader."""
        try:
            self._log_event(
                "fast_track_asked", project=str(card.get("project") or ""),
                title=str(card.get("title") or ""),
                card_id=str(card.get("id") or "")[:64],
                session_id=session_id, nickname="",
                detail={"action": action, "handoff": who == "hand_off",
                        "persons_word": word})
        except Exception:
            logger.debug("could not log a fast track", exc_info=True)

    def _fast_busy(self, tab: str, root: str) -> str:
        for rec in self._fast_all().values():
            if rec.get("stage") not in ft.OPEN_STAGES:
                continue
            if tab and rec.get("tab") == tab:
                return ft.TAB_BUSY_REFUSAL
            if root and rec.get("root") == root:
                return ft.PROJECT_BUSY_REFUSAL
        return ""

    def _fast_unmet_sync(self, card: dict, cards: list, snapshot) -> list:
        return self._unmet_dependencies(
            card, {c.get("id"): c for c in cards if c.get("id")},
            self._dependency_running_ids(snapshot), fetch=False)

    async def _fast_card_refusal(self, card: dict) -> str:
        if (str(card.get("column_name") or "") not in ("prep", "backlog")
                or str(card.get("queue_state") or "")
                or str(card.get("link_state") or "") in ("live", "dispatching")
                or str(card.get("refine_state") or "")
                or str(card.get("batch_id") or "")
                or str(card.get("kind") or "") in (goals.KIND_GOAL, "scout")
                or str(card.get("goal_id") or "")):
            return ft.CARD_REFUSAL
        cards = await self._board_call("cards") or []
        unmet = await asyncio.get_running_loop().run_in_executor(
            None, self._fast_unmet_sync, card, cards,
            self._agents_snapshot_cache)
        return ft.CARD_REFUSAL if unmet else ""

    async def _fast_start_locked(self, session_id, cid, plan, files, word,
                                 tab) -> tuple:
        card = await self._board_call("get", cid)
        if not card:
            return False, ft.NO_CARD_REFUSAL
        held = await self.scout_start_refusal(card)
        if held:
            return False, held
        who = self._fast_who(session_id, card, word)
        if not who:
            return False, ft.WHO_REFUSAL
        prior = self._fast_rec(cid)
        if prior.get("landed_at") and (
                prior.get("stage") == "landed"
                or self._fast_now() - prior["landed_at"] < ft.DAY_SECONDS):
            return False, ft.ALREADY_LANDED_REFUSAL
        root = dispatch.normalise_root(str(card.get("root") or ""))
        busy = self._fast_busy(tab, root)
        if busy:
            return False, busy
        if not root or not await self._side_by_side(root):
            return False, ft.OWN_ONLY_REFUSAL
        refusal = await self._enrollment_refusal(card) \
            or await self._fast_card_refusal(card)
        if refusal:
            return False, refusal
        plan = str(plan or "").strip()
        if not plan or len(plan) > ft.MAX_PLAN_CHARS:
            return False, ft.PLAN_REFUSAL
        if not isinstance(files, list) \
                or not 0 < len(files) <= ft.MAX_DECLARED_FILES \
                or not all(isinstance(f, str) and f.strip() for f in files):
            return False, ft.FILES_REFUSAL
        declared = [f.strip() for f in files]
        rules = await asyncio.get_running_loop().run_in_executor(
            None, ft.load_rules, root)
        verdict = ft.judge([ft.Change(f) for f in declared], rules,
                           ft.recent_of(self._fast_all(), root,
                                        self._fast_now()), declared=True)
        if not verdict.ok:
            await self._lead_note(
                cid, f"Not a fast track: {verdict.words} It takes the full "
                "route.")
            await self._publish_board()
            return False, verdict.words
        # Judged again with no await before the record below.
        if not self._fast_switched_on():
            return False, ft.OFF_REFUSAL
        busy = self._fast_busy(tab, root)
        if busy:
            return False, busy
        rec = ft.read_record({
            "card": cid, "root": root, "tab": tab, "session_id": session_id,
            "asked_by": who, "stage": "preparing", "created": self._fast_now(),
            "word": word, "title": str(card.get("title") or "")})
        await self._fast_put(rec)
        notes = str(card.get("prompt") or "")
        update = {"column_name": "in_progress", "session_id": "",
                  "link_state": "", "dispatch_error": "",
                  "session_ended_at": None,
                  "prompt": (notes + "\n\n## Fast track plan\n" + plan).strip()}
        async with self._board_write_lock:
            moved, detail = await self._board_call(
                "update", cid, update, bump=False)
            if moved is None:
                # The notes may be full; the move matters, the plan is also
                # on the thread.
                update.pop("prompt")
                moved, detail = await self._board_call(
                    "update", cid, update, bump=False)
        if moved is None:
            await self._fast_put({**rec, "stage": "returned",
                                  "end_reason": "none"})
            return False, detail
        self._fast_diary("start", card, session_id, who, word)
        await self._lead_note(cid, ft.NOTE_STARTED.format(plan))
        self.analytics().track("fast_track_started",
                               {"asked_by": who, "files": len(declared)})
        await self._publish_board()
        self._fast_spawn(self._fast_prepare(cid))
        return True, ("Fast track accepted. Dark Army is preparing the card's "
                      "folder and will tell this tab where it is.")

    async def _fast_prepare(self, cid: str) -> None:
        try:
            rec = self._fast_rec(cid)
            card = await self._board_call("get", cid)
            if rec.get("stage") != "preparing":
                return
            if not card:
                # An open record would hold the tab and the project for good.
                await self._fast_return(cid, "person", "its card is gone.")
                return
            root = rec["root"]
            path = await self._reusable_worktree(card)
            branch, error = str(card.get("worktree_branch") or ""), ""
            if not path:
                path, branch, error = await self._prepare_worktree(card, root)
            if error:
                await self._fast_return(
                    cid, "none", f"its folder could not be made: {error}")
                return
            await self._board_call("record_worktree", cid, path, branch)
            rec = self._fast_rec(cid)
            if rec.get("stage") != "preparing":
                return
            now = self._fast_now()
            rec.update(path=path, branch=branch, stage="working",
                       started=now, working_since=now)
            await self._fast_put(rec)
            self._fast_arm(cid)
            await self._publish_board()
            await self._fast_say(rec, (
                f"Fast track on card {cid}: work only in {path} (branch "
                f"{branch}). Use absolute paths and `git -C`; do not change "
                "your folder into it. Run the covering tests, commit on that "
                "branch, never on main, then call dark_army_fast_track with "
                "action land. You have 20 minutes of work."))
        except Exception:
            logger.warning("fast track %s could not be prepared", cid[:8],
                           exc_info=True)
            await self._fast_return(cid, "none",
                                    "its folder could not be made.")

    # -- hand in -------------------------------------------------------------

    def _fast_own(self, session_id: str, cid: str) -> dict:
        """The open record this tab runs on this card, else `{}`."""
        lead = self._lead_of(session_id)
        rec = self._fast_rec(cid)
        if lead is None or not rec or rec.get("tab") != lead[0] \
                or rec.get("stage") not in ft.OPEN_STAGES:
            return {}
        return rec

    async def fast_track_land(self, session_id: str, card_id: str) -> tuple:
        cid = str(card_id or "")
        rec = self._fast_own(session_id, cid)
        if not rec:
            return False, ft.NOT_RUNNING_REFUSAL
        if rec["stage"] != "working" or rec.get("taking_back"):
            return False, ft.NOT_WORKING_REFUSAL
        if self._fast_worked(rec) >= ft.WORK_SECONDS:
            await self._fast_return(cid, "time",
                                    "the 20 minutes of work are up.")
            return False, "The 20 minutes are up; the card went back to Prep."
        path, branch, root = rec["path"], rec["branch"], rec["root"]
        if not await self._folder_on_branch(path, branch):
            return False, merges.FOLDER_OFF_BRANCH_REFUSAL.format(path)
        ok, status, _why = await self._run_git(merges.argv_status(path), path)
        if not ok or status:
            return False, ft.DIRTY_REFUSAL
        trunk = await self._merge_trunk(root)
        main = await self._merge_tip(root, f"refs/heads/{trunk}") \
            if trunk else ""
        tip = await self._merge_tip(root, f"refs/heads/{branch}")
        if not main or not tip:
            return False, merges.GIT_FAILED_REFUSAL.format("no main line")
        ahead, _o, _w = await self._run_git(
            worktrees.argv_is_ancestor(root, tip, main), root)
        if ahead:
            return False, ft.EMPTY_REFUSAL
        # Judged again with no await before the stage changes: two hand-ins
        # of one card must start one check.
        rec = self._fast_own(session_id, cid)
        if not rec or rec["stage"] != "working":
            return False, ft.NOT_WORKING_REFUSAL
        worked = self._fast_worked(rec)
        rec.update(stage="checking", worked=worked, working_since=0,
                   handed_in=self._fast_now())
        self._fast_disarm(cid)
        self.__dict__.setdefault("_fast_stops", set()).discard(cid)
        await self._fast_put(rec)
        await self._lead_note(cid, ft.NOTE_HANDED_IN)
        await self._publish_board()
        self._fast_spawn(self._fast_check_and_land(cid))
        return True, ("Handed in. Dark Army is checking it; the result "
                      "reaches this tab.")

    async def fast_track_stop(self, session_id: str, card_id: str) -> tuple:
        cid = str(card_id or "")
        rec = self._fast_own(session_id, cid)
        if not rec or rec.get("taking_back"):
            return False, ft.NOT_RUNNING_REFUSAL
        if rec.get("on_main"):
            return False, "Main already holds it; take it back instead."
        if rec["stage"] in ("checking", "landing"):
            self.__dict__.setdefault("_fast_stops", set()).add(cid)
            return True, ("It goes back once the running check ends; nothing "
                          "will reach main.")
        await self._fast_return(cid, "person", "it was stopped.",
                                outcome="stopped")
        return True, "Stopped. The card is back in Prep with the work kept."

    # -- the check and the landing --------------------------------------------

    async def _fast_changes(self, root: str, base: str, tip: str):
        """Every file `tip` changes against `base`, or None when the diff
        cannot be read whole."""
        ok, raw, _why = await self._run_git(
            merges.argv_raw_diff(root, base, tip), root)
        if not ok:
            return None
        entries = ft.parse_raw_z(raw)
        if entries is None or len(entries) > ft.MAX_DIFF_FILES:
            return None
        out = []
        for path, status, old, new in entries:
            ok, patch, _why = await self._run_git(
                merges.argv_file_patch(root, base, tip, path), root)
            if not ok:
                return None
            binary, added, removed = ft.parse_patch(patch)
            out.append(ft.Change(path, status, old, new, binary, added,
                                 removed))
        return out

    async def _fast_judge(self, root: str, base: str, tip: str) -> ft.Verdict:
        changes = await self._fast_changes(root, base, tip)
        rules = await asyncio.get_running_loop().run_in_executor(
            None, ft.load_rules, root)
        return ft.judge(changes, rules, ft.recent_of(
            self._fast_all(), root, self._fast_now()))

    def _fast_wait_reason(self, cid: str, root: str) -> str:
        """Why the landing slot is not free: a restart, a deploy or a merge."""
        if self._restart_hold() in HELD:
            return "restart"
        now = self._fast_now()
        for where, run in self._deploy_runs_by_root().items():
            if where == root and self._deploy_run_age(run, now)[0]:
                return "deploy"
        others = {c: e for c, e in
                  (getattr(self, "_merging", None) or {}).items() if c != cid}
        if any((e or {}).get("root") == root for e in others.values()):
            return "merge"
        return ""

    def _fast_abort_reason(self, cid: str) -> str:
        """Why a check or landing under way must not reach main."""
        if factory_fix.is_fix(cid):
            return self._fix_abort_reason(cid)
        if not self.board_dispatch_enabled:
            return "starting sessions was switched off."
        rec = self._fast_rec(cid)
        if not rec.get("taking_back") and not self.fast_track_enabled:
            return "fast track was switched off."
        if cid in (self.__dict__.get("_fast_stops") or set()):
            return "it was stopped."
        return ""

    async def _fast_take_slot(self, cid: str, root: str) -> tuple:
        """`(token, refusal)`: the project's one landing slot, after any
        merge, deploy or restart has finished."""
        began = self._fast_now()
        while True:
            why = self._fast_abort_reason(cid)
            if why:
                return "", ("person", why)
            busy = self._fast_wait_reason(cid, root) \
                or await self._merge_markers(root, merges.ROOT_BUSY_MARKERS)
            # No await between this look and the entry below.
            if not busy and not self._fast_wait_reason(cid, root):
                token = secrets.token_hex(8)
                self._merging = {
                    **(getattr(self, "_merging", None) or {}),
                    cid: {"root": root, "since": time.time(), "token": token}}
                rec = self._fast_rec(cid)
                rec["wait_seconds"] = int(
                    (rec.get("wait_seconds") or 0) + self._fast_now() - began)
                await self._fast_put(rec)
                return token, None
            if self._quiet_hold():
                began = self._fast_now()    # no part of the half hour
            if self._fast_now() - began >= ft.WAIT_SECONDS:
                return "", ("waited", "a merge, deploy or restart did not "
                            "finish within 30 minutes.")
            await asyncio.sleep(self._FAST_POLL_SECONDS)

    async def _fast_commit(self, root: str, parent: str, tree: str,
                           subject: str, body: str) -> str:
        ok, out, _why = await self._run_git(
            merges.argv_commit_tree(root, tree, parent, subject, body), root,
            env=merges.merge_env())
        commit = _git_line(out)
        return commit if ok and merges.is_sha(commit) else ""

    async def _fast_tree(self, root: str, commit: str) -> str:
        ok, out, _why = await self._run_git(
            work_record._git_read(root) + ["rev-parse", f"{commit}^{{tree}}"],
            root)
        return _git_line(out) if ok else ""

    async def _fast_detach(self, path: str, commit: str) -> str:
        """Put the card's folder on `commit`, detached. `""` or the words."""
        refusal = await self._merge_uncarry(path)
        if refusal:
            return refusal
        ok, _o, why = await self._run_git(
            merges.argv_checkout_detach(path, commit), path,
            timeout=worktrees.WORKTREE_ADD_TIMEOUT_SECONDS)
        return "" if ok else f"git would not check it out ({why})."

    async def _fast_check_and_land(self, cid: str) -> None:
        token = ""
        try:
            token = await self._fast_check_run(cid)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("fast track %s failed", cid[:8], exc_info=True)
            await self._fast_return(cid, "none", "Dark Army could not finish "
                                    "the check.")
        finally:
            merging = getattr(self, "_merging", None) or {}
            if cid in merging and (not token or merging[cid]["token"] == token):
                self._pop_merging(cid, merging[cid]["token"])

    async def _fast_check_run(self, cid: str) -> str:
        rec = self._fast_rec(cid)
        card = await self._board_call("get", cid)
        if not card:
            await self._fast_return(cid, "person", "its card is gone.")
            return ""
        root, path, branch = rec["root"], rec["path"], rec["branch"]
        trunk = await self._merge_trunk(root)
        tip = await self._merge_tip(root, f"refs/heads/{branch}")
        main = await self._merge_tip(root, f"refs/heads/{trunk}")
        ok, out, _why = await self._run_git(
            merges.argv_merge_base(root, main, tip), root)
        base = _git_line(out)
        if not ok or not merges.is_sha(base):
            await self._fast_return(cid, "conflict",
                                    "git could not compare it with main.")
            return ""
        verdict = await self._fast_judge(root, base, tip)
        if not verdict.ok:
            await self._fast_refused(cid, verdict)
            return ""
        # The judged tip: what may move on the card's branch, and no more.
        rec = self._fast_rec(cid)
        rec["tip"] = tip
        await self._fast_put(rec)
        token = ""
        for _round in range(ft.MAX_REBUILDS + 1):
            if not token:
                token, refusal = await self._fast_take_slot(cid, root)
                if refusal:
                    await self._fast_return(cid, *refusal)
                    return ""
            main = await self._merge_tip(root, f"refs/heads/{trunk}")
            ok, out, _why = await self._run_git(
                merges.argv_trial_merge(root, main, tip), root,
                timeout=merges.MERGE_TIMEOUT_SECONDS)
            tree = _git_line(out).split("\n")[0]
            if not ok or not merges.is_sha(tree):
                await self._fast_return(cid, "conflict",
                                        "it conflicts with what is on main.")
                return token
            if tree == await self._fast_tree(root, main):
                await self._fast_return(cid, "conflict",
                                        "main already has all of it.")
                return token
            commit = await self._fast_commit(
                root, main, tree, merges.merge_subject(card),
                merges.fast_body(card, tree))
            if not commit:
                await self._fast_return(cid, "conflict",
                                        "git could not build the commit.")
                return token
            verdict = await self._fast_judge(root, main, commit)
            if not verdict.ok:
                await self._fast_refused(cid, verdict)
                return token
            refusal = await self._fast_detach(path, commit)
            if refusal:
                await self._fast_return(cid, "none", refusal)
                return token
            unproved = await self._fast_unproved(path, commit)
            if unproved:
                await self._fast_not_green(cid, "untested", unproved)
                return token
            figures = verdict.figures
            rec = self._fast_rec(cid)
            rec.update(commit=commit, base=main,
                       files=figures["product_files"],
                       files_count=figures["files"],
                       product_lines=figures["product_lines"],
                       total_lines=figures["total_lines"])
            await self._fast_put(rec)
            began = self._fast_now()
            kind, words = await self._fast_run_checks(cid, card, main, commit)
            rec = self._fast_rec(cid)
            rec["check_seconds"] = int(
                (rec.get("check_seconds") or 0) + self._fast_now() - began)
            await self._fast_put(rec)
            why = self._fast_abort_reason(cid)
            if why:
                await self._fast_return(cid, "person", why)
                return token
            if kind == "green":
                unproved = await self._fast_unproved(path, commit)
                if unproved:
                    kind, words = "untested", unproved
            if kind != "green":
                await self._fast_not_green(cid, kind, words)
                return token
            if await self._merge_tip(root, f"refs/heads/{branch}") != tip:
                await self._fast_return(cid, "conflict", ft.BRANCH_MOVED)
                return token
            if await self._merge_tip(root, f"refs/heads/{trunk}") != main:
                continue
            status, words = await self._fast_move_main(
                cid, root, trunk, main, commit, path)
            if status == "moved":
                continue
            if status:
                await self._fast_return(cid, status, words)
                return token
            await self._fast_landed(cid, trunk, commit)
            return token
        await self._fast_return(cid, "conflict",
                                "main kept moving while it was checked.")
        return token

    async def _fast_unproved(self, path: str, commit: str) -> str:
        """Why the folder's files cannot be taken for `commit`'s, else `""`:
        the tests and the reader must see exactly what may land."""
        ok, out, _why = await self._run_git(
            work_record._git_read(path) + ["rev-parse", "HEAD"], path)
        head = _git_line(out) if ok else ""
        if head != commit:
            return ("the card's folder left the checked commit (now at "
                    f"{merges.sha8(head) or 'unknown'})")
        ok, status, _why = await self._run_git(merges.argv_status(path), path)
        if not ok or status:
            return "the card's folder changed while it was checked"
        return ""

    async def _fast_refused(self, cid: str, verdict: ft.Verdict) -> None:
        rec = self._fast_rec(cid)
        if verdict.figures:
            rec.update(files_count=verdict.figures["files"],
                       product_lines=verdict.figures["product_lines"],
                       total_lines=verdict.figures["total_lines"])
            await self._fast_put(rec)
        await self._fast_return(cid, verdict.code, verdict.words)

    async def _fast_run_checks(self, cid, card, base, commit) -> tuple:
        """The tests and the reader side by side: `("green", "")`,
        `("tests" | "reader", words)` or `("untested", words)`."""
        tests, reader = await asyncio.gather(
            self._fast_run_tests(cid, commit),
            self._fast_run_reader(cid, card, base, commit))
        if tests[0] == "red":
            return "tests", tests[1]
        if reader[0] == "stop":
            return "reader", reader[1]
        for kind, words in (tests, reader):
            if kind == "untested":
                return "untested", words
        return "green", ""

    async def _fast_run_tests(self, cid: str, commit: str) -> tuple:
        rec = self._fast_rec(cid)
        root, path, branch = rec["root"], rec["path"], rec["branch"]
        loop = asyncio.get_running_loop()
        script = await loop.run_in_executor(
            None, self._setup_script_file_check, root,
            merges.MERGE_CHECK_SCRIPT)
        if script is None or not await self._side_by_side(root):
            return "red", "the landing check is not in place."
        limit = merges.LANDING_CHECK_TIMEOUT_SECONDS
        refusal, failure, log = await loop.run_in_executor(
            None, functools.partial(
                self._exec_setup_script, root, path, cid, branch,
                rel=merges.MERGE_CHECK_SCRIPT,
                log_path=merges.merge_log_path(root, cid), timeout=limit,
                extra_env={"DARK_ARMY_CHECK_SCOPE": "fast",
                           "DARK_ARMY_CHECK_SECONDS": str(int(limit))}))
        if refusal:
            return "red", refusal
        if failure in (f"exit {merges.LANDING_LOCK_EXIT}", "timed out"):
            return "untested", "the test queue did not let the tests finish"
        if failure:
            return "red", f"the tests failed ({failure}); the log is {log}."
        return "green", ""

    async def _fast_run_reader(self, cid, card, base, commit) -> tuple:
        """A fresh session that only reads the change and answers
        `VERDICT: SHIP` or `VERDICT: STOP`."""
        rec = self._fast_rec(cid)
        root, path = rec["root"], rec["path"]
        ok, diff, _why = await self._run_git(
            work_record._git_read(root) + [
                "diff", *work_record.DIFF_HARDENING, "--no-renames",
                "--no-color", base, commit, "--"], root)
        if not ok:
            return "stop", "the change could not be read whole."
        prompt = dispatch.fast_check_prompt(
            card, commit=commit, diff=diff.decode("utf-8", "replace"))
        loop = asyncio.get_running_loop()
        verdicts = self.__dict__.setdefault("_fast_verdicts", {})
        answered = verdicts[cid] = (commit, loop.create_future())
        began = self._fast_now()
        reader: dict = {}
        try:
            while True:
                if self._quiet_hold():
                    # The reader waits for the end rather than failing.
                    if self._fast_abort_reason(cid):
                        return "untested", "the check was stopped"
                    await asyncio.sleep(self._FAST_POLL_SECONDS)
                    began = self._fast_now()
                    continue
                async with self._dispatch_lock:
                    # Read inside the lock: the switches may have gone off
                    # while this waited for it.
                    if self._fast_abort_reason(cid):
                        return "untested", "the check was stopped"
                    spawned, detail = await self._fast_spawn_reader(
                        cid, card, root, path, commit, prompt)
                if spawned:
                    reader = self._consults.get(cid) or {}
                    break
                if detail not in (
                        dispatch.COOLDOWN_REFUSAL,
                        dispatch.PROJECT_BUSY_REFUSAL,
                        dispatch.MACHINE_BUSY_REFUSAL,
                        "a helper is already looking at this card") \
                        or self._fast_now() - began \
                        >= self._FAST_READER_SECONDS:
                    return "untested", f"the reader could not start: {detail}"
                await asyncio.sleep(self._FAST_POLL_SECONDS)
            future = answered[1]
            while not future.done():
                if self._fast_abort_reason(cid):
                    return "untested", "the check was stopped"
                await asyncio.wait({future}, timeout=self._FAST_POLL_SECONDS)
                if future.done():
                    break
                if self._quiet_hold():
                    began = self._fast_now()    # a resting reader is not late
                entry = self._consults.get(cid) or {}
                if entry.get("commit") != commit:
                    return "untested", "the reader left without answering"
                if self._fast_now() - began >= self._FAST_READER_SECONDS:
                    return "untested", "the reader did not answer in time"
            words, session_id = future.result()
            reader = {**reader, "session_id": session_id}
        finally:
            verdicts.pop(cid, None)
            if (self._consults.get(cid) or {}).get("purpose") == "fast_check":
                self._consults.pop(cid, None)
            if reader:
                await self._fast_close_reader(reader, path)
        said = merges.parse_verdict(words)
        if said == "ship":
            return "green", ""
        if said == "stop":
            return "stop", "the reader stopped it: " + " ".join(
                words.split())[:400]
        return "untested", "the reader gave no verdict"

    async def _fast_spawn_reader(self, cid, card, root, path, commit,
                                 prompt) -> tuple:
        """`(ok, detail)`; the caller holds `_dispatch_lock`."""
        loop = asyncio.get_running_loop()
        roots = await loop.run_in_executor(None, self._known_project_roots)
        in_flight = self._launch_inflight(
            await self._board_call("cards") or [])
        ok, detail = dispatch.helper_guard(
            card, roots=roots, in_flight=in_flight, now=time.time(),
            last_attempt=None, key="consult", tool="claude", prompt=prompt)
        if not ok:
            return False, detail
        executable = await loop.run_in_executor(
            None, dispatch.resolve_executable, "claude")
        if not executable:
            return False, dispatch.not_installed("claude")
        model, effort, fallback, picked = self._role_launch(
            root, "claude", "review")
        argv = dispatch.with_fallback(dispatch.argv_for(
            "claude", executable, prompt, model=model, effort=effort),
            fallback)
        name = ("fast check: " + (card.get("title") or "card"))[:40]
        self._note_launch_plan(
            origin.stamp("card-review", cid), slot="review", model=model,
            effort=effort, fallback=fallback, picked=picked, launch_name=name)
        argv = dispatch.fast_check_argv(
            dispatch.with_session_name("claude", argv, name))
        argv, _account = await self._account_wrap("claude", argv)
        baseline = self._live_session_ids()
        if self._fast_abort_reason(cid):
            return False, "the check was stopped"
        spawner = dispatch.spawner(self._launcher_for(cid, None))
        where = {"cwd": path} if path and path != root else {}
        ok, spawn_detail, shell_pid = await spawner(
            root, argv, name, stamp=origin.stamp("card-review", cid), **where)
        if not ok:
            return False, spawn_detail
        self._consults[cid] = {
            "card_id": cid, "project": card.get("project") or "",
            "root": root, "tool": "claude", "baseline": baseline,
            "started": time.time(), "session_id": "",
            "shell_pid": shell_pid, "purpose": "fast_check",
            "commit": commit}
        await self._publish_board()
        return True, spawn_detail

    def _fast_verdict(self, cid: str, entry: dict, text: str) -> None:
        """The answer of the session bound to this check, for this commit."""
        waiting = (self.__dict__.get("_fast_verdicts") or {}).get(cid)
        if not waiting or waiting[0] != entry.get("commit") \
                or waiting[1].done():
            return
        waiting[1].set_result((str(text or ""),
                               str(entry.get("session_id") or "")))

    async def _fast_close_reader(self, reader: dict, path: str) -> None:
        """Close the reader's terminal, however its check ended, so nothing
        is left reading and the card's folder can be freed."""
        try:
            session_id = str(reader.get("session_id") or "")
            if session_id:
                await self.close_session_terminal(session_id,
                                                  check_stopped=False)
            else:
                pid = reader.get("shell_pid")
                handle = (self._pty.owns(pid) or "") if pid else ""
                if handle:
                    await self._pty.close(handle)
                return
            loop = asyncio.get_running_loop()
            for _ in range(20):
                if not await loop.run_in_executor(
                        None, self._session_inside, path):
                    return
                await asyncio.sleep(1.0)
        except Exception:
            logger.debug("could not close the fast check's terminal",
                         exc_info=True)

    def _fast_last_look(self, cid: str, root: str, column: str) -> tuple:
        """Why main must not move right now, as `(reason, words)`; `()` when
        it may, `("wait", …)` for a deploy, rebuild or merge to sit out.
        Synchronous: the merge gate asks it right before the move."""
        why = self._fast_abort_reason(cid)
        if why:
            return "person", why
        card = self._board.get(cid) if self._board is not None else None
        if not card or str(card.get("column_name") or "") != column:
            return "person", "its card was moved while it was checked."
        busy = self._fast_wait_reason(cid, root)
        return ("wait", busy) if busy else ()

    async def _fast_move_main(self, cid, root, trunk, main, commit,
                              path) -> tuple:
        """`("", "")` when main holds the commit; `("moved", "")` when the
        main line moved; else `(reason, words)`."""
        began = self._fast_now()
        while True:
            rec = self._fast_rec(cid)
            rec.update(stage="landing", commit=rec["commit"]
                       if rec.get("taking_back") else commit)
            if rec.get("taking_back"):
                rec["reversal"] = commit
            await self._fast_put(rec)
            column = "done" if rec.get("taking_back") else "in_progress"
            stopped = self._fast_last_look(cid, root, column)

            def last_look(column=column) -> str:
                nonlocal stopped
                stopped = self._fast_last_look(cid, root, column)
                return stopped[1] if stopped else ""

            if not stopped:
                refusal = await self._merge_checkout_gate(
                    root, trunk, main, commit, carry=False,
                    last_look=last_look)
                if not refusal:
                    return "", ""
                if not stopped:
                    if refusal == merges.TRUNK_MOVED_REFUSAL.format(trunk):
                        return "moved", ""
                    if refusal != merges.ROOT_BUSY_REFUSAL:
                        head = merges.OVERLAP_REFUSAL.split("{0}")[0]
                        return ("unsaved" if refusal.startswith(head)
                                else "conflict"), refusal
            if stopped and stopped[0] != "wait":
                return stopped
            if self._quiet_hold():
                began = self._fast_now()    # no part of the half hour
            if self._fast_now() - began >= ft.WAIT_SECONDS:
                return "waited", "main could not be moved within 30 minutes."
            await asyncio.sleep(self._FAST_POLL_SECONDS)

    async def _fast_move_branch(self, root: str, path: str, branch: str,
                                commit: str, old: str) -> bool:
        """Put the card's branch on the landed commit and its folder back on
        it, so the folder's release and the branch's delete work unchanged.
        Only from `old`, the tip that was judged: a commit added since stays,
        and the branch is left as it is."""
        now = await self._merge_tip(root, f"refs/heads/{branch}")
        # Already moved, or already deleted: a landing being finished again.
        ok = not now or now == commit
        if not ok and old:
            ok, _o, why = await self._run_git(
                merges.argv_update_ref(root, branch, commit, old), root)
            if not ok:
                logger.info("could not move %s to %s (%s)", branch, commit,
                            why)
        if path and await asyncio.get_running_loop().run_in_executor(
                None, os.path.isdir, path):
            await self._merge_back_to_branch(path, branch)
        return ok

    async def _fast_landed(self, cid: str, trunk: str, commit: str) -> None:
        """Main has the commit. The record says so while still open, then the
        branch, then the card, and only then `landed`: a crash or a refused
        card update leaves something the restart or the sweep finishes."""
        finishing = self.__dict__.setdefault("_fast_finishing", set())
        if cid in finishing:
            return
        finishing.add(cid)
        try:
            await self._fast_finish(cid, trunk, commit)
        finally:
            finishing.discard(cid)

    async def _fast_finish(self, cid: str, trunk: str, commit: str) -> None:
        rec = self._fast_rec(cid)
        now = self._fast_now()
        landed_at = rec.get("landed_at") if rec.get("on_main") else 0
        landed_at = landed_at or now
        minutes = max(1, int(round(
            (landed_at - (rec.get("started") or landed_at)) / 60)))
        rec.update(stage="landing", on_main=1, commit=commit,
                   landed_at=landed_at, minutes=minutes, end_reason="none")
        await self._fast_put(rec)
        root, path, branch = rec["root"], rec["path"], rec["branch"]
        moved = await self._fast_move_branch(root, path, branch, commit,
                                             rec.get("tip") or "")
        note = ft.NOTE_LANDED.format(trunk, merges.sha8(commit), minutes)
        card = await self._board_call("get", cid)
        done = card
        if card and str(card.get("column_name") or "") != "done":
            async with self._board_write_lock:
                done, detail = await self._board_call(
                    "update", cid,
                    {"column_name": "done", "done_at": landed_at}, bump=False)
            if done is None:
                logger.warning("fast track %s: card not moved yet (%s)",
                               cid[:8], detail)
                return
        if done and moved:
            await self._merge_land(done, root, path, branch, trunk, note,
                                   branch_tip=commit)
        elif done:
            note += ft.NOTE_BRANCH_KEPT
            await self._board_call(
                "record_merge", cid, "merged",
                note + merges.FOLDER_KEPT_SUFFIX)
        rec = self._fast_rec(cid)
        rec.update(stage="landed", on_main=0)
        await self._fast_put(rec)
        await self._lead_note(cid, note)
        self._fast_ended(rec, "landed", "none")
        await self._publish_board()
        await self._fast_say(rec, (
            f"{note} Nothing was pushed. To take it back, call "
            "dark_army_fast_track with action take_back."))

    async def _fast_not_green(self, cid: str, kind: str, words: str) -> None:
        rec = self._fast_rec(cid)
        if kind != "untested":
            rec["attempts"] = int(rec.get("attempts") or 0) + 1
            await self._fast_put(rec)
            if rec["attempts"] >= ft.MAX_ATTEMPTS:
                await self._fast_return(cid, kind, words)
                return
        if self._fast_worked(rec) >= ft.WORK_SECONDS:
            await self._fast_return(
                cid, "time" if kind == "untested" else kind, words)
            return
        await self._merge_back_to_branch(rec["path"], rec["branch"])
        rec = self._fast_rec(cid)
        rec.update(stage="working", working_since=self._fast_now())
        await self._fast_put(rec)
        self._fast_arm(cid)
        note = (ft.NOTE_UNTESTED if kind == "untested"
                else ft.NOTE_AGAIN).format(words)
        await self._lead_note(cid, note)
        await self._publish_board()
        await self._fast_say(rec, note)

    # -- going back ------------------------------------------------------------

    async def _fast_return(self, cid: str, reason: str, words: str,
                           outcome: str = "returned") -> None:
        """Put the card back in Prep with the work kept and the reason on it."""
        rec = self._fast_rec(cid)
        if rec.get("stage") not in ft.OPEN_STAGES or rec.get("on_main"):
            # Main already holds it: the bookkeeping is finished, never
            # undone into Prep.
            return
        if rec.get("taking_back"):
            await self._fast_take_back_refused(cid, words)
            return
        self._fast_disarm(cid)
        if (self._consults.get(cid) or {}).get("purpose") == "fast_check":
            self._consults.pop(cid, None)
        now = self._fast_now()
        rec.update(stage="returned", end_reason=reason, working_since=0,
                   minutes=int(round((now - (rec.get("started") or now)) / 60)))
        await self._fast_put(rec)
        path, branch = rec.get("path"), rec.get("branch")
        if path and await asyncio.get_running_loop().run_in_executor(
                None, os.path.isdir, path):
            await self._merge_back_to_branch(path, branch)
        card = await self._board_call("get", cid)
        if card and str(card.get("column_name") or "") == "in_progress":
            async with self._board_write_lock:
                await self._board_call(
                    "update", cid, {"column_name": "prep", "session_id": "",
                                    "link_state": ""}, bump=False)
        figures = ""
        if rec.get("total_lines"):
            figures = (f" It was {int(rec.get('files_count') or 0)} product "
                       f"files, {int(rec.get('product_lines') or 0)} product "
                       f"lines, {int(rec.get('total_lines') or 0)} lines.")
        note = ft.NOTE_RETURNED.format(words, figures)
        if card:
            await self._lead_note(cid, note)
        self._fast_ended(rec, outcome, reason)
        await self._publish_board()
        await self._fast_say(rec, note)

    # -- taking back ------------------------------------------------------------

    async def _fast_reversal(self, root: str, commit: str, main: str) -> tuple:
        """`(tree, refusal)`: main with `commit` undone, computed in the
        object store alone."""
        ok, out, _why = await self._run_git(
            work_record._git_read(root) + ["rev-parse", "--verify",
                                           f"{commit}^"], root)
        parent = _git_line(out)
        if not ok or not merges.is_sha(parent):
            return "", "Git could not read the commit to take back."
        ok, out, _why = await self._run_git(
            merges.argv_carry_check(root, commit, main, parent), root,
            timeout=merges.MERGE_TIMEOUT_SECONDS)
        lines = [ln for ln in _git_line(out).split("\n") if ln]
        if not ok:
            files = merges.listed(lines[1:]) if len(lines) > 1 else \
                "files git could not name"
            return "", (f"Later work changed the same lines in {files}, so "
                        "nothing was changed.")
        return (lines[0] if lines else ""), ""

    def _fast_taken_back_event(self, outcome: str, rec: dict) -> None:
        since = self._fast_now() - (rec.get("landed_at") or self._fast_now())
        self.analytics().track("fast_track_taken_back", {
            "outcome": outcome, "hours_since": round(max(0.0, since) / 3600, 1)})

    async def fast_track_take_back(self, session_id: str, card_id: str,
                                   persons_word: str = "") -> tuple:
        cid = str(card_id or "")
        lead = self._lead_of(session_id)
        if lead is None or not lead[1]:
            return False, ft.NOT_LEAD_REFUSAL
        if not self.board_dispatch_enabled:
            return False, ft.OFF_REFUSAL
        word = str(persons_word or "").strip()[:ft.MAX_WORD_CHARS]
        card = await self._board_call("get", cid)
        if not self._fast_who_takes_back(session_id, card, word):
            return False, ft.WHO_REFUSAL
        rec = self._fast_rec(cid)
        if rec.get("stage") != "landed":
            return False, ft.NOT_LANDED_REFUSAL
        if not card or str(card.get("column_name") or "") != "done":
            return False, ft.NOT_LANDED_REFUSAL
        root = rec["root"]
        busy = self._fast_busy(lead[0], root)
        if busy:
            return False, busy
        trunk = await self._merge_trunk(root)
        main = await self._merge_tip(root, f"refs/heads/{trunk}") \
            if trunk else ""
        on_main, _o, _w = await self._run_git(
            worktrees.argv_is_ancestor(root, rec["commit"], main or "HEAD"),
            root)
        if not main or not on_main:
            return False, "Main no longer holds that commit."
        _tree, refusal = await self._fast_reversal(root, rec["commit"], main)
        if refusal:
            self._fast_taken_back_event("refused", rec)
            await self._lead_note(cid, "Not taken back: " + refusal)
            await self._publish_board()
            return False, refusal
        # Judged again with no await before the record below.
        who = self._fast_who_takes_back(session_id, card, word)
        if not who:
            return False, ft.WHO_REFUSAL
        rec = self._fast_rec(cid)
        if rec.get("stage") != "landed" or self._fast_busy(lead[0], root):
            return False, ft.NOT_LANDED_REFUSAL
        rec.update(stage="checking", taking_back=1, tab=lead[0],
                   session_id=session_id, reversal="", wait_seconds=0)
        self.__dict__.setdefault("_fast_stops", set()).discard(cid)
        self._fast_diary("take_back", card, session_id, who, word)
        await self._fast_put(rec)
        self._fast_spawn(self._fast_take_back_run(cid))
        return True, ("Taking it back: Dark Army is checking the reversal; "
                      "the result reaches this tab.")

    async def _fast_take_back_run(self, cid: str) -> None:
        try:
            await self._fast_take_back_steps(cid)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("taking back %s failed", cid[:8], exc_info=True)
            await self._fast_take_back_refused(
                cid, "Dark Army could not finish it.")
        finally:
            merging = getattr(self, "_merging", None) or {}
            if cid in merging:
                self._pop_merging(cid, merging[cid]["token"])

    async def _fast_take_back_steps(self, cid: str) -> None:
        rec = self._fast_rec(cid)
        card = await self._board_call("get", cid)
        root, commit = rec["root"], rec["commit"]
        _token, refusal = await self._fast_take_slot(cid, root)
        if refusal:
            await self._fast_take_back_refused(cid, refusal[1])
            return
        trunk = await self._merge_trunk(root)
        for _round in range(ft.MAX_REBUILDS + 1):
            main = await self._merge_tip(root, f"refs/heads/{trunk}")
            tree, why = await self._fast_reversal(root, commit, main)
            if why:
                await self._fast_take_back_refused(cid, why)
                return
            reversal = await self._fast_commit(
                root, main, tree, merges.take_back_subject(card),
                merges.fast_body(card, tree, takes_back=commit))
            if not reversal:
                await self._fast_take_back_refused(
                    cid, "Git could not build the commit.")
                return
            path = await self._reusable_worktree(card)
            branch = str(card.get("worktree_branch") or "")
            if not path:
                path, branch, error = await self._prepare_worktree(card, root)
                if error:
                    await self._fast_take_back_refused(cid, error)
                    return
                await self._board_call("record_worktree", cid, path, branch)
            # Only a branch with nothing of its own may be moved afterwards.
            old = await self._merge_tip(root, f"refs/heads/{branch}")
            if old:
                merged, _o, _w = await self._run_git(
                    worktrees.argv_is_ancestor(root, old, main), root)
                old = old if merged else ""
            rec = self._fast_rec(cid)
            rec.update(path=path, branch=branch, tip=old)
            await self._fast_put(rec)
            why = await self._fast_detach(path, reversal) \
                or await self._fast_unproved(path, reversal)
            if why:
                await self._fast_take_back_refused(cid, why)
                return
            kind, words = await self._fast_run_tests(cid, reversal)
            if kind == "green":
                words = await self._fast_unproved(path, reversal)
                kind = "untested" if words else kind
            if kind != "green":
                await self._fast_take_back_refused(cid, words)
                return
            if await self._merge_tip(root, f"refs/heads/{trunk}") != main:
                continue
            status, words = await self._fast_move_main(
                cid, root, trunk, main, reversal, path)
            if status == "moved":
                continue
            if status:
                await self._fast_take_back_refused(cid, words)
                return
            await self._fast_took_back(cid, trunk, reversal)
            return
        await self._fast_take_back_refused(
            cid, "Main kept moving while it was checked.")

    async def _fast_tidy(self, rec: dict, trunk: str) -> None:
        """Free the folder a take back made, and its branch, through the
        release's own gates."""
        cid, root = rec["card"], rec["root"]
        path, branch = rec.get("path"), rec.get("branch")
        if not path or not branch:
            return
        await self._merge_back_to_branch(path, branch)
        await self._maybe_release_worktree({"id": cid}, merging=True)
        after = await self._board_call("get", cid) or {}
        if str(after.get("worktree_path") or ""):
            return
        tip = await self._merge_tip(root, f"refs/heads/{branch}")
        if tip and await self._merge_delete_branch(root, branch, tip, trunk):
            await self._board_call("clear_worktree", cid, branch=True)

    async def _fast_took_back(self, cid: str, trunk: str,
                              reversal: str) -> None:
        rec = self._fast_rec(cid)
        self._fast_taken_back_event("landed", rec)
        rec.update(stage="taken_back", taking_back=0, reversal=reversal)
        await self._fast_put(rec)
        # A paused project stops counting this landing (`daemon_merge_trip`).
        await self._merge_trip_took_back(rec["root"], cid)
        await self._fast_move_branch(rec["root"], rec["path"], rec["branch"],
                                     reversal, rec.get("tip") or "")
        note = ft.NOTE_TAKEN_BACK.format(trunk, merges.sha8(reversal))
        await self._fast_tidy(rec, trunk)
        await self._board_call("record_merge", cid, "merged", note)
        await self._lead_note(cid, note)
        await self._publish_board()
        await self._fast_say(rec, note + " Nothing was pushed.")

    async def _fast_take_back_refused(self, cid: str, words: str) -> None:
        rec = self._fast_rec(cid)
        if rec.get("stage") not in ft.OPEN_STAGES:
            return
        self._fast_taken_back_event("refused", rec)
        rec.update(stage="landed", taking_back=0, reversal="")
        await self._fast_put(rec)
        trunk = await self._merge_trunk(rec["root"])
        if trunk:
            await self._fast_tidy(rec, trunk)
        note = "Not taken back: " + words
        await self._lead_note(cid, note)
        await self._publish_board()
        await self._fast_say(rec, note)

    # -- the sweep and the restart --------------------------------------------

    async def _flush_fast_tracks(self) -> None:
        """On the agents push: a Lead tab that has gone, and lines that did
        not reach their tab yet."""
        gone = self.__dict__.setdefault("_fast_gone_since", {})
        now = self._fast_now()
        for cid, rec in list(self._fast_all().items()):
            if rec.get("on_main") and rec.get("stage") == "landing" \
                    and cid not in self.__dict__.get("_fast_finishing", ()) \
                    and cid not in (getattr(self, "_merging", None) or {}):
                trunk = await self._merge_trunk(rec["root"])
                if trunk:
                    await self._fast_landed(cid, trunk, rec["commit"])
                continue
            if rec.get("stage") != "working" \
                    or self._delegate_tab_handle(rec.get("tab")):
                gone.pop(cid, None)
                continue
            if now - gone.setdefault(cid, now) >= self._FAST_GONE_SECONDS:
                gone.pop(cid, None)
                await self._fast_return(cid, "none", "its Lead tab is gone.")
        for cid, text in list(
                (self.__dict__.get("_fast_pending_says") or {}).items()):
            rec = self._fast_rec(cid)
            if rec:
                await self._fast_say(rec, text)

    @staticmethod
    def _fast_read_sync():
        try:
            with open(paths.FAST_TRACKS_PATH, "rb") as handle:
                return json.loads(handle.read(2_000_000).decode("utf-8"))
        except (OSError, ValueError, RecursionError):
            return None

    async def _fast_restore(self) -> None:
        """Settle every open record before the first snapshot."""
        data = await asyncio.get_running_loop().run_in_executor(
            None, self._fast_read_sync)
        self._fast_tracks = ft.read_records(data)
        for cid in list(self.fast_running_ids()):
            try:
                await self._fast_settle(cid)
            except Exception:
                logger.warning("fast track %s not settled", cid[:8],
                               exc_info=True)

    async def _fast_holds(self, root: str, trunk: str, commit: str):
        """Whether the main line holds `commit`; None when git cannot say."""
        tip = await self._merge_tip(root, f"refs/heads/{trunk}") \
            if trunk else ""
        if not tip:
            return None
        ok, out, _why = await self._run_git(
            merges.argv_merge_base(root, tip, commit), root)
        base = _git_line(out)
        return base == commit if ok and merges.is_sha(base) else None

    async def _fast_settle(self, cid: str) -> None:
        rec = self._fast_rec(cid)
        stage, taking_back = rec["stage"], rec.get("taking_back")
        if stage == "preparing":
            self._fast_spawn(self._fast_prepare(cid))
            return
        if stage == "working":
            self._fast_arm(cid)
            return
        root = rec["root"]
        trunk = await self._merge_trunk(root)
        landing = rec.get("reversal") if taking_back else rec.get("commit")
        if stage == "landing" and landing:
            on_main = await self._fast_holds(root, trunk, landing)
            if on_main is None and rec.get("on_main"):
                # Main was seen to hold it and cannot be read now: it stays
                # open for the sweep, never back to work.
                return
            if on_main:
                if taking_back:
                    await self._fast_took_back(cid, trunk, landing)
                else:
                    await self._fast_landed(cid, trunk, landing)
                return
        if taking_back:
            await self._fast_take_back_refused(
                cid, "Dark Army restarted; ask again.")
            return
        await self._merge_back_to_branch(rec["path"], rec["branch"])
        rec.update(stage="working", working_since=self._fast_now(), on_main=0,
                   landed_at=0)
        await self._fast_put(rec)
        self._fast_arm(cid)
        await self._lead_note(cid, "Dark Army restarted during the check; "
                              "hand in again.")
        await self._fast_say(rec, f"Dark Army restarted while card {cid} was "
                             "being checked. Hand in again (action land).")
