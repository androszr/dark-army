"""The Delivery Agent's repair lane: start, a yes, land, measure, take back.

The rules are `factory_fix.py`; this module runs git, the checks and the
reader. It has no card and no place in the start queue: every fix has its own
id (`fix-<id8>`), its own copy of the code (`.worktrees/factory-<id8>`), a
second copy it is checked in (`.worktrees/fixcheck-*`, *a fresh copy*) and one
row in `factory-fixes.json`. The git steps, the reader and the last move onto
main are the fast track's own helpers, called with that id
(`daemon_fast_track.py`), so there is one way main moves.

Unlike a fast track the **whole** landing check runs, on a two-parent commit,
so `tools/landing_check.py` picks the suites as it does for a card. It never
pushes, never stashes and never touches the person's unsaved work.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import secrets
import time

from . import (chief, chief_rebuild, delivery, dispatch, factory_fix as ff,
               factory_flow as flow, merges, work_record, worktrees)
from .daemon_factory import carry_words
from .daemon_fast_track import _git_line

logger = logging.getLogger("dark-army.factory-fix")

BRANCH_PREFIX = "factory/"
#: How long one fix may be worked on before it ends with its work kept.
WORK_SECONDS = 2 * 3600.0
#: How long a landing waits for a merge, deploy or restart to finish.
WAIT_SECONDS = 30 * 60.0
#: Times the commit is built again because main moved; the last one holds the
#: merge slot first, so main cannot move under it.
ROUNDS = 3
#: A yes that nobody gives: said again hourly, given up after a day.
TELL_AGAIN_SECONDS = 3600.0
ASK_SECONDS = 24 * 3600.0
NO_CHIEF_SECONDS = 180.0
BUSY_WORDS = "a merge, deploy or restart began just before it could land"
#: Its folder is not one the agent's grant names (`delivery.allowed_tools`).
CHECK_PREFIX = "fixcheck-"


class FactoryFixMixin:
    """Mixed into `BobDaemon` beside `FactoryMixin`; everything on the loop."""

    #: The person's switch (`factory_fixes`), off until they turn it on.
    factory_fixes_enabled: bool = False
    _FIX_POLL_SECONDS = 5.0

    # -- state ------------------------------------------------------------------

    def _fix_now(self) -> float:
        return time.time()

    def _fix_rec(self, fid) -> dict:
        return dict(self._factory_state()["fixes"].get(str(fid or "")) or {})

    async def _fix_put(self, rec: dict) -> None:
        """Replace one record whole and save: the snapshot reads the map."""
        state = self._factory_state()
        state["fixes"] = {**state["fixes"], rec["id"]: dict(rec)}
        await self._factory_save()
        self._factory_publish()

    def _fix_switched_on(self) -> bool:
        return bool(self.factory_fixes_enabled and self.board_dispatch_enabled)

    def _fix_abort_reason(self, fid: str) -> str:
        """Why nothing of this fix may reach main now, or `""`."""
        if not self.board_dispatch_enabled:
            return "starting sessions was switched off."
        if not self.factory_fixes_enabled:
            return "putting fixes on main was switched off."
        if fid in (self.__dict__.get("_fix_stops") or ()):
            return "it was stopped."
        return ""

    def _fix_card(self, rec: dict) -> dict:
        """What the shared reader takes in place of a card."""
        return {"id": rec["id"], "title": rec["title"], "root": rec["root"],
                "project": "dark-army", "tool": "claude"}

    def _fix_tell(self, text: str) -> None:
        """The outcome, to the Delivery Agent."""
        self._delivery_say(f"{delivery.WAKE_HEAD}: {text}")

    def _fix_chief(self, line: str) -> None:
        if self._chief_session_id():
            self._chief_note(line)
            self._chief_nudge()

    # -- who asks -----------------------------------------------------------------

    async def _handle_factory_fix_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = ((await self._board_request_session_fresh(port)) or ""
                      ) if port else ""
        if not session_id or not self._channel_proved(msg):
            return {"ok": False,
                    "detail": "Dark Army could not tell which session asked"}
        ok, detail = await self.factory_fix(
            session_id, str(msg.get("action") or ""), msg)
        return {"ok": bool(ok), "detail": detail}

    async def factory_fix(self, session_id: str, action: str,
                          args: dict) -> tuple:
        """`dark_army_factory_fix`: the Delivery Agent's verbs, and the Chief
        Agent's `allow`, `refuse` and `resume`. `(ok, detail)`."""
        if not self._factory_settled:
            return False, ff.STARTING_REFUSAL
        fid = str(args.get("fix") or "").strip()[:16]
        if action in ("allow", "refuse", "resume"):
            if not self._is_chief_session(session_id):
                return False, "only the Chief Agent can do that"
            if action == "resume":
                return await self._fix_resume(
                    str(args.get("persons_word") or "").strip())
            return await self._fix_decided(fid, action == "allow")
        if not self._is_delivery_session(session_id):
            return False, delivery.ONLY_REFUSAL
        if action == "start":
            return await self._fix_start(args)
        if action == "land":
            return await self._fix_land()
        if action == "stop":
            return await self._fix_stop()
        if action == "take_back":
            return await self._fix_take_back(fid)
        return False, "action is start, land, stop or take_back"

    # -- start ----------------------------------------------------------------------

    async def _fix_start(self, args: dict) -> tuple:
        title = " ".join(str(args.get("title") or "").split())
        cause = " ".join(str(args.get("cause") or "").split())
        station = str(args.get("station") or "").strip()
        expect = args.get("expect_percent")
        if not title or len(title) > ff.MAX_TITLE or not cause \
                or len(cause) > ff.MAX_CAUSE \
                or station not in flow.CANDIDATES \
                or not isinstance(expect, int) or isinstance(expect, bool) \
                or not ff.EXPECT[0] <= expect <= ff.EXPECT[1]:
            return False, ff.CLAIM_REFUSAL
        files, refusal, needs_yes = ff.declared(args.get("files"))
        if refusal:
            return False, refusal
        from .daemon_board import _find_own_checkout
        loop = asyncio.get_running_loop()
        root = await loop.run_in_executor(None, _find_own_checkout)
        root = dispatch.normalise_root(str(root)) if root else ""
        if not root:
            return False, "Dark Army's own checkout was not found"
        clash = await self._fix_overlap(root, files)
        if clash:
            return False, clash
        now = self._fix_now()
        state = self._factory_state()
        # Judged and taken with no await between: one fix at a time.
        refusal = ff.start_refusal(
            list(state["fixes"].values()), now,
            landing=self._fix_switched_on(), resumed_at=state["resumed_at"])
        if refusal:
            return False, refusal
        state["first_on"] = state["first_on"] or now
        readings, _usual, runs = self.__dict__.get("_factory_last") \
            or ({}, {}, [])
        before = ff.sample(flow.runs_between(runs, now - flow.DAY, now + 60))
        got = readings.get(station) or flow.missing()
        rec = ff.read_record({
            "id": "fix-" + secrets.token_hex(4), "title": title,
            "cause": cause, "station": station, "root": root,
            "files": list(files), "created": now, "since": now,
            "expect_pct": expect,
            "stage": "asking" if needs_yes else "preparing",
            "wait_before": before["wait"] if station == "tests"
            else got["typical"],
            "red_before": before["red"],
            "n_before": before["n"] if station == "tests" else got["count"]})
        await self._fix_put(rec)
        if needs_yes:
            await self._fix_ask_again(rec["id"], now)
            return True, (f"{rec['id']} needs a yes first. Dark Army asks the "
                          "Chief Agent, or the person while he is closed; end "
                          "your turn, and Dark Army tells you the answer.")
        self._fast_spawn(self._fix_prepare(rec["id"]))
        return True, (f"{rec['id']} accepted. Dark Army is making a copy of "
                      "the code and tells you where it is; end your turn.")

    async def _fix_overlap(self, root: str, files) -> str:
        """The refusal when a running card changes one of these files, `""`
        when none does. A card whose folder cannot be read refuses too."""
        wanted, trunk = set(files), await self._merge_trunk(root)
        for card in await self._board_call("cards") or []:
            path = str(card.get("worktree_path") or "")
            if str(card.get("column_name") or "") != "in_progress" \
                    or not path or dispatch.normalise_root(
                        str(card.get("root") or "")) != root:
                continue
            if not await asyncio.get_running_loop().run_in_executor(
                    None, os.path.isdir, path):
                continue
            ok, base, _w = await self._run_git(
                merges.argv_merge_base(path, trunk, "HEAD"), path)
            ok2, named, _w = await self._run_git(
                work_record._git_read(path) + [
                    "diff", *work_record.DIFF_HARDENING, "--name-only", "-z",
                    _git_line(base) or "HEAD", "--"], path)
            ok3, status, _w = await self._run_git(
                merges.argv_status(path), path)
            if not (ok and ok2 and ok3):
                return ("Dark Army could not read what a running card "
                        "changes; try again shortly.")
            theirs = set(merges.parse_paths_z(named)) \
                | set(merges.parse_status_paths(status))
            both = sorted(wanted & theirs)
            if both:
                return (f"A running card is changing {both[0]}: "
                        f"{str(card.get('title') or '')[:80]}. Wait for it, "
                        "or pick another fix.")
        return ""

    # -- the yes ------------------------------------------------------------------------

    async def _fix_ask_again(self, fid: str, now: float) -> None:
        """A fix that waits for a yes: the Chief Agent hears it, and again
        every hour. While he is closed the person is asked directly."""
        rec = self._fix_rec(fid)
        if rec["ask_id"] and any(
                a.get("id") == rec["ask_id"]
                for a in self._chief_state().get("open_asks") or []):
            return
        if not self._chief_session_id():
            # A look or two of patience: after a restart he is found late.
            missing = self.__dict__.setdefault("_fix_no_chief", now)
            if rec["ask_id"] and now - rec["told_at"] < TELL_AGAIN_SECONDS:
                return      # the person put it aside a moment ago
            if now - missing >= NO_CHIEF_SECONDS:
                rec["told_at"] = now
                self._fix_put_question(rec, "")
            return
        self.__dict__.pop("_fix_no_chief", None)
        if rec["told_at"] and now - rec["told_at"] < TELL_AGAIN_SECONDS:
            return
        rec["told_at"] = now
        await self._fix_put(rec)
        how = (f"ask the person with dark_army_queue_ask, card_id {fid}"
               if ff.persons_yes(self._factory_state()["first_on"], now)
               else "decide it with dark_army_factory_fix, allow or refuse, "
               f"fix {fid}")
        self._fix_chief(
            f"\u26a0 The Delivery Agent needs a yes to change "
            f"{', '.join(rec['files'])} ({rec['title']}). Why: "
            f"{rec['cause']} Now {how}.")

    def _fix_question_answer(self, ask_id: str, answer: str) -> bool:
        """Whether this is an answer to a fix's own question that needs no
        Chief Agent to arrive: `_fix_answered` acts on it."""
        # A press carries the answer's detail; the bare words were typed.
        label, dash, _detail = answer.partition(" \u2014 ")
        return bool(ask_id and dash and self._factory_settled) \
            and label in (ff.YES, ff.NO) and any(
            r["ask_id"] == ask_id and r["stage"] == "asking"
            for r in self._factory_state()["fixes"].values())

    def _fix_file_question(self, session_id: str, fid: str,
                           words: str) -> tuple:
        """The Chief Agent puts an ask-first fix to the person. The two
        answers, the lane and the facts are Dark Army's own, so the recorded
        yes is a yes to exactly this."""
        if not self._is_chief_session(session_id):
            return False, "only the Chief Agent can do that"
        rec = self._fix_rec(fid)
        if rec.get("stage") != "asking":
            return False, ff.NOT_ASKING_REFUSAL
        state = self._chief_state()
        if rec["ask_id"] and any(a.get("id") == rec["ask_id"]
                                 for a in state.get("open_asks") or []):
            return False, "that question is already waiting for the person"
        return True, self._fix_put_question(rec, words)

    def _fix_put_question(self, rec: dict, words: str) -> str:
        state = self._chief_state()
        extra = " ".join(str(words or "").split())[:200]
        # Every file that needs the yes is named, first.
        asks = [f for f in rec["files"] if ff.ask_first(f)]
        rest = len(rec["files"]) - len(asks)
        question = (f"The Delivery Agent asks to change {', '.join(asks)}"
                    + (f" and {rest} more that need no yes" if rest else "")
                    + f": {rec['title']}. {extra}").strip()
        item = {"id": secrets.token_hex(4),
                "session_id": self._chief_session_id(),
                "target": "", "who": "the Chief Agent", "question": question,
                "about": f"For the Delivery Agent: {rec['cause']}"[:200],
                "options": [
                    {"label": ff.YES, "detail": "It is tested and read by a "
                     "second agent before it goes on main."},
                    {"label": ff.NO, "detail": "Nothing changes."}],
                "at": self._fix_now(), "lane": "risky", "source": "chief",
                "group": "chief", "group_label": "the Chief Agent",
                "expires_at": 0.0, "card_id": "", "reminded": False,
                "questions": [], "ready": "", "link": "", "ready_key": ""}
        self._queue_add(state, item)
        rec["ask_id"] = item["id"]
        self._fast_spawn(self._fix_put(rec))
        return item["id"]

    def _fix_answered(self, ask_id: str, *, option: int, typed: bool,
                      bulk: bool) -> None:
        """The person answered a queued question. Only a press on the first
        answer of this fix's own question, or one risky code for it that Dark
        Army carried in (`docs/chief-agent.md`, *Risky ones*), is a yes, and
        the same on the second a no; free words are neither and go to the
        Chief Agent as any answer."""
        rec = next((r for r in self._factory_state()["fixes"].values()
                    if ask_id and r["ask_id"] == ask_id
                    and r["stage"] == "asking"), None)
        if rec is None or typed or bulk or option not in (1, 2) \
                or not self._factory_settled:
            return
        self._fast_spawn(self._fix_settled(rec["id"], option == 1, "person"))

    async def _fix_decided(self, fid: str, yes: bool) -> tuple:
        rec = self._fix_rec(fid)
        if rec.get("stage") != "asking":
            return False, ff.NOT_ASKING_REFUSAL
        if yes and ff.persons_yes(self._factory_state()["first_on"],
                                  self._fix_now()):
            return False, ff.PERSON_REFUSAL.format(fid)
        await self._fix_settled(fid, yes, "chief")
        return True, "allowed" if yes else "refused"

    async def _fix_settled(self, fid: str, yes: bool, by: str) -> None:
        rec = self._fix_rec(fid)
        if rec.get("stage") != "asking":
            return
        if not yes:
            await self._fix_end(fid, "person", "the answer was no")
            return
        rec.update(stage="preparing", allowed_by=by, since=self._fix_now())
        await self._fix_put(rec)
        await self._fix_prepare(fid)

    async def _fix_resume(self, word: str) -> tuple:
        if not word:
            return False, "quote the person's words in persons_word"
        logger.warning("the Delivery Agent was set going again on: %s",
                       word[:200])
        self._fix_tell("You may put fixes on main again. The person said: "
                       + word[:200])
        self._factory_state()["resumed_at"] = self._fix_now()
        await self._factory_save()
        return True, "the Delivery Agent may put fixes on main again"

    # -- the copy of the code ---------------------------------------------------------------

    async def _fix_prepare(self, fid: str) -> None:
        try:
            words = await self._fix_make_folder(fid)
        except Exception:
            logger.warning("%s could not be prepared", fid, exc_info=True)
            words = "its copy of the code could not be made"
        if fid in (self.__dict__.get("_fix_stops") or ()):
            await self._fix_end(fid, "person", "it was stopped")
        elif words:
            await self._fix_end(fid, "none", words)

    async def _fix_make_folder(self, fid: str) -> str:
        rec = self._fix_rec(fid)
        if rec.get("stage") != "preparing":
            return ""
        root, short = rec["root"], fid[len("fix-"):]
        folder = os.path.join(root, worktrees.WORKTREES_DIR)
        path = os.path.join(folder, delivery.FIX_FOLDER_PREFIX + short)
        branch = f"{BRANCH_PREFIX}{short}-{worktrees.slug(rec['title'])}"
        loop = asyncio.get_running_loop()
        if await loop.run_in_executor(None, os.path.islink, folder):
            return worktrees.WORKTREES_SYMLINK_REFUSAL.format(folder)
        trunk = await self._merge_trunk(root)
        if not trunk:
            return "git named no main line"
        if not await loop.run_in_executor(None, os.path.isdir, path):
            held = await self._merge_tip(root, f"refs/heads/{branch}")
            ok, _o, why = await self._run_git(
                worktrees.argv_worktree_add(root, path, branch, trunk,
                                            existing=bool(held)), root,
                timeout=worktrees.WORKTREE_ADD_TIMEOUT_SECONDS)
            if not ok:
                return f"git could not make its copy of the code ({why})"
        refusal, failure, _log = await loop.run_in_executor(
            None, functools.partial(
                self._exec_setup_script, root, path, fid, branch,
                log_path=path + ".setup.log"))
        if refusal or failure:
            return f"its copy could not be set up ({refusal or failure})"
        rec = self._fix_rec(fid)
        if rec.get("stage") != "preparing":
            return ""
        if fid in (self.__dict__.get("_fix_stops") or ()):
            await self._fix_put({**rec, "path": path, "branch": branch})
            return ""
        rec.update(path=path, branch=branch, stage="working",
                   since=self._fix_now())
        await self._fix_put(rec)
        self._fix_tell(
            f"{fid} is ready to build in {path}. Change only "
            f"{', '.join(rec['files'])} and their tests there, with absolute "
            f"paths. Run the covering tests with {root}/host/.venv/bin/pytest."
            " Do not commit: call dark_army_factory_fix with action land and "
            "Dark Army commits, checks and lands it.")
        return ""

    async def _fix_drop_folder(self, rec: dict, trunk: str = "",
                               landed: str = "") -> None:
        """Free the copy. Git refuses while anything in it is unsaved, and
        that stays. The branch goes only when its work is on main."""
        root, path, branch = rec["root"], rec["path"], rec["branch"]
        if path and await asyncio.get_running_loop().run_in_executor(
                None, os.path.isdir, path):
            ok, _o, why = await self._run_git(
                worktrees.argv_worktree_remove(root, path), root)
            if not ok:
                logger.info("kept %s (%s)", path, why)
                return
        if landed and branch:
            tip = await self._merge_tip(root, f"refs/heads/{branch}")
            if tip and tip == rec["tip"]:
                await self._merge_delete_branch(root, branch, tip, trunk)

    # -- landing ------------------------------------------------------------------------------

    def _fix_open(self, *stages) -> dict:
        return next((dict(r) for r in self._factory_state()["fixes"].values()
                     if r["stage"] in stages), {})

    async def _fix_land(self) -> tuple:
        rec = self._fix_open("working")
        if not rec:
            return False, ff.NOT_WORKING_REFUSAL
        fid = rec["id"]
        self.__dict__.setdefault("_fix_stops", set()).discard(fid)
        why = self._fix_abort_reason(fid)
        if why:
            return False, "Not handed in: " + why
        now = self._fix_now()
        if ff.tries(list(self._factory_state()["fixes"].values()), now) \
                >= ff.MAX_PER_DAY:
            return False, ff.DAY_REFUSAL
        if not await self._folder_on_branch(rec["path"], rec["branch"]):
            return False, merges.FOLDER_OFF_BRANCH_REFUSAL.format(rec["path"])
        rec = self._fix_open("working")
        if rec.get("id") != fid:
            return False, ff.NOT_WORKING_REFUSAL
        rec.update(stage="checking", tried=now,
                   attempts=rec["attempts"] + 1)
        await self._fix_put(rec)
        self._fast_spawn(self._fix_check_and_land(fid))
        return True, ("Handed in. Dark Army runs every test and has a fresh "
                      "agent read it; end your turn, the result reaches you.")

    async def _fix_save_work(self, rec: dict) -> str:
        """Commit what the folder holds on the fix's own branch."""
        path = rec["path"]
        ok, status, why = await self._run_git(merges.argv_status(path), path)
        if not ok:
            return f"git could not read its copy ({why})"
        if not status:
            return ""
        for argv in (["add", "-A"],
                     ["commit", "--quiet", "-m", rec["title"], "-m",
                      f"Factory-Fix: {rec['id']}"]):
            ok, _o, why = await self._run_git(
                work_record._git(path) + [
                    "-c", "core.hooksPath=/dev/null",
                    "-c", "core.fsmonitor=false"] + argv, path,
                env=merges.merge_env(),
                timeout=merges.MERGE_TIMEOUT_SECONDS)
            if not ok:
                return f"git could not save its work ({why})"
        return ""

    # -- a fresh copy -------------------------------------------------------------------------

    async def _fix_fresh_copy(self, fid: str, commit: str) -> str:
        """A copy of exactly `commit` that the agent never wrote in: its own
        folder can hold git-ignored files (a test runner, settings, compiled
        code) that would answer for the check. `""`, else why not."""
        await self._fix_drop_fresh(fid)
        rec = self._fix_rec(fid)
        root = rec["root"]
        path = os.path.join(
            root, worktrees.WORKTREES_DIR,
            f"{CHECK_PREFIX}{fid[4:]}-{secrets.token_hex(4)}")
        rec["check_path"] = path
        await self._fix_put(rec)
        ok, _o, why = await self._run_git(
            work_record._git(root) + [
                "-c", "core.hooksPath=/dev/null",
                "worktree", "add", "--detach", path, commit], root,
            timeout=worktrees.WORKTREE_ADD_TIMEOUT_SECONDS)
        if not ok:
            return f"git could not make a copy to check ({why})"
        refusal, failure, _log = await asyncio.get_running_loop(
            ).run_in_executor(None, functools.partial(
                self._exec_setup_script, root, path, fid, rec["branch"],
                log_path=os.path.join(root, worktrees.WORKTREES_DIR,
                                      f"{CHECK_PREFIX}{fid[4:]}.setup.log")))
        if refusal or failure:
            return f"the copy to check could not be set up ({refusal or failure})"
        return await self._fast_unproved(path, commit)

    async def _fix_drop_fresh(self, fid: str) -> None:
        rec = self._fix_rec(fid)
        path = rec.get("check_path") or ""
        if not path:
            return
        if await asyncio.get_running_loop().run_in_executor(
                None, os.path.isdir, path):
            ok, _o, why = await self._run_git(
                worktrees.argv_worktree_remove(rec["root"], path), rec["root"])
            if not ok:
                # A test left a file behind. The folder is Dark Army's own and
                # holds nobody's work, so git may force it.
                ok, _o, why = await self._run_git(
                    work_record._git(rec["root"]) + [
                        "worktree", "remove", "--force", path], rec["root"])
            if not ok:
                logger.warning("kept %s (%s)", path, why)
        rec = self._fix_rec(fid)
        rec["check_path"] = ""
        await self._fix_put(rec)

    async def _fix_check_and_land(self, fid: str) -> None:
        try:
            code, words = await self._fix_check_run(fid)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("%s failed", fid, exc_info=True)
            code, words = "none", "Dark Army could not finish the check"
        finally:
            self._fix_free_slot(fid)
        await self._fix_drop_fresh(fid)
        if words:
            await self._fix_back(fid, code, words)

    def _fix_free_slot(self, fid: str) -> None:
        held = (getattr(self, "_merging", None) or {}).get(fid)
        if held:
            self._pop_merging(fid, held["token"])

    async def _fix_commit(self, root: str, tree: str, main: str, other: str,
                          subject: str, body: str) -> str:
        """A merge commit of `tree` on `main`, made in the object store."""
        ok, out, _why = await self._run_git(
            work_record._git(root) + [
                "commit-tree", tree, "-p", main, "-p", other, "-m", subject,
                "-m", body], root, env=merges.merge_env())
        commit = _git_line(out)
        return commit if ok and merges.is_sha(commit) else ""

    async def _fix_judge(self, rec: dict, base: str, tip: str):
        changes = await self._fast_changes(rec["root"], base, tip)
        guarded = await asyncio.get_running_loop().run_in_executor(
            None, ff.guard_tests, rec["root"])
        return changes, ff.judge(changes, rec["files"], guarded)

    async def _fix_check_run(self, fid: str) -> tuple:
        """`("", "")` once main holds it, else `(code, words)`."""
        rec = self._fix_rec(fid)
        root, branch = rec["root"], rec["branch"]
        words = await self._fix_save_work(rec)
        if words:
            return "none", words
        trunk = await self._merge_trunk(root)
        tip = await self._merge_tip(root, f"refs/heads/{branch}")
        main = await self._merge_tip(root, f"refs/heads/{trunk}")
        ok, out, _w = await self._run_git(
            merges.argv_merge_base(root, main, tip), root)
        base = _git_line(out)
        if not ok or not merges.is_sha(base):
            return "conflict", "git could not compare it with main"
        changes, verdict = await self._fix_judge(rec, base, tip)
        if not verdict.ok:
            return verdict.code, verdict.words
        clash = await self._fix_overlap(root, [c.path for c in changes])
        if clash:
            return "conflict", clash
        rec["tip"] = tip
        await self._fix_put(rec)
        for turn in range(ROUNDS):
            if turn == ROUNDS - 1:
                words = await self._fix_take_slot(fid, root)
                if words:
                    return "waited", words
            main = await self._merge_tip(root, f"refs/heads/{trunk}")
            ok, out, _w = await self._run_git(
                merges.argv_trial_merge(root, main, tip), root,
                timeout=merges.MERGE_TIMEOUT_SECONDS)
            tree = _git_line(out).split("\n")[0]
            if not ok or not merges.is_sha(tree):
                return "conflict", "it conflicts with what is on main"
            if tree == await self._fast_tree(root, main):
                return "conflict", "main already has all of it"
            commit = await self._fix_commit(
                root, tree, main, tip, f"Factory fix: {rec['title']}",
                f"Factory-Fix: {fid}\nReview: ship\nChecked-Tree: {tree}")
            if not commit:
                return "conflict", "git could not build the commit"
            _changes, verdict = await self._fix_judge(rec, main, commit)
            if not verdict.ok:
                return verdict.code, verdict.words
            words = await self._fix_fresh_copy(fid, commit)
            if words:
                return "none", words
            code, words = await self._fix_checks(fid, rec, main, commit)
            words = words or self._fix_abort_reason(fid)
            if words:
                return code or "person", words
            words = await self._fast_unproved(
                self._fix_rec(fid)["check_path"], commit)
            if words:
                return "untested", words
            if await self._merge_tip(root, f"refs/heads/{branch}") != tip:
                return "conflict", "its branch changed while it was checked"
            code, words = await self._fix_move_main(
                fid, root, trunk, main, commit)
            if code == "moved":
                self._fix_free_slot(fid)
                rec = self._fix_rec(fid)
                rec.update(stage="checking", commit="", base="")
                await self._fix_put(rec)
                continue
            if code:
                return code, words
            await self._fix_landed(fid, trunk, commit)
            return "", ""
        return "conflict", "main kept moving while it was checked"

    async def _fix_checks(self, fid, rec, main, commit) -> tuple:
        """The whole landing check and a fresh reader, side by side."""
        tests, reader = await asyncio.gather(
            self._fix_run_tests(rec, commit),
            self._fast_run_reader(fid, self._fix_card(rec), main, commit))
        if tests[0] == "red":
            return "tests", tests[1]
        if reader[0] == "stop":
            return "reader", reader[1]
        for kind, words in (tests, reader):
            if kind == "untested":
                return "untested", words
        return "", ""

    async def _fix_run_tests(self, rec: dict, commit: str) -> tuple:
        loop, root = asyncio.get_running_loop(), rec["root"]
        script = await loop.run_in_executor(
            None, self._setup_script_file_check, root,
            merges.MERGE_CHECK_SCRIPT)
        if script is None:
            return "red", "the landing check is not in place"
        limit = merges.LANDING_CHECK_TIMEOUT_SECONDS
        log_path = os.path.join(
            root, worktrees.WORKTREES_DIR,
            delivery.FIX_FOLDER_PREFIX + rec["id"][4:] + ".merge.log")
        refusal, failure, log = await loop.run_in_executor(
            None, functools.partial(
                self._exec_setup_script, root,
                self._fix_rec(rec["id"])["check_path"], rec["id"],
                rec["branch"], rel=merges.MERGE_CHECK_SCRIPT,
                log_path=log_path, timeout=limit,
                extra_env={"DARK_ARMY_CHECK_SECONDS": str(int(limit))}))
        if refusal:
            return "red", refusal
        if failure in (f"exit {merges.LANDING_LOCK_EXIT}", "timed out"):
            return "untested", "the test line did not let the tests finish"
        if failure:
            return "red", f"the tests failed ({failure}); the log is {log}"
        return "green", ""

    async def _fix_take_slot(self, fid: str, root: str) -> str:
        """The project's one landing slot, after any merge, deploy or restart.
        `""` once held, else the words."""
        began = self._fix_now()
        while True:
            why = self._fix_abort_reason(fid)
            if why:
                return why
            busy = self._fast_wait_reason(fid, root) \
                or await self._merge_markers(root, merges.ROOT_BUSY_MARKERS)
            # No await between this look and the entry below.
            if not busy and not self._fast_wait_reason(fid, root):
                if fid in (getattr(self, "_merging", None) or {}):
                    return ""
                self._merging = {
                    **(getattr(self, "_merging", None) or {}),
                    fid: {"root": root, "since": time.time(),
                          "token": secrets.token_hex(8)}}
                return ""
            if self._quiet_hold():
                began = self._fix_now()    # no part of the half hour
            if self._fix_now() - began >= WAIT_SECONDS:
                return ("a merge, deploy or restart did not finish within "
                        "30 minutes")
            await asyncio.sleep(self._FIX_POLL_SECONDS)

    async def _fix_move_main(self, fid, root, trunk, main, commit) -> tuple:
        """`("", "")` when main holds the commit, `("moved", "")` when main
        moved first, else `(code, words)`. The record says `landing` and which
        commit before anything moves, so a restart can tell."""
        words = await self._fix_take_slot(fid, root)
        if words:
            return "waited", words
        rec = self._fix_rec(fid)
        rec.update({"stage": rec["stage"], "reversal": commit}
                   if rec["taking_back"]
                   else {"stage": "landing", "commit": commit, "base": main})
        await self._fix_put(rec)
        refusal = await self._merge_checkout_gate(
            root, trunk, main, commit, carry=False,
            last_look=lambda: self._fix_abort_reason(fid) or (
                BUSY_WORDS if self._fast_wait_reason(fid, root) else ""))
        if not refusal:
            return "", ""
        if BUSY_WORDS in refusal:
            return "waited", BUSY_WORDS
        if refusal == merges.TRUNK_MOVED_REFUSAL.format(trunk):
            return "moved", ""
        return carry_words(refusal), refusal

    async def _fix_landed(self, fid: str, trunk: str, commit: str) -> None:
        rec, now = self._fix_rec(fid), self._fix_now()
        app = any(f.startswith(p.rstrip("/")) for f in rec["files"]
                  for p in chief_rebuild.APP_PATHS)
        rec.update(stage="landed", commit=commit, landed_at=now, ended_at=now,
                   result="", code="", live_at=0.0 if app else now)
        await self._fix_put(rec)
        self._fix_free_slot(fid)
        await self._fix_detach_and_drop(rec, trunk, commit)
        if app:
            self._standing_merge_landed()
        self._fix_ended(rec, "landed")
        live = (" It reaches the app at the next Rebuild & restart, which the "
                "Chief Agent decides." if app else "")
        self._fix_tell(f"{fid} is on {trunk} as {merges.sha8(commit)}. "
                       f"Nothing was pushed.{live} Dark Army measures whether "
                       "it helped and tells you.")
        self._fix_chief(
            f"\u2713 The Delivery Agent put a fix on {trunk}: {rec['title']} "
            f"(aims at: {flow.LABELS[rec['station']]}).")
        await self._publish_board()

    async def _fix_detach_and_drop(self, rec, trunk, commit) -> None:
        try:
            await self._fix_drop_folder(rec, trunk, commit)
        except Exception:
            logger.warning("%s's copy was not freed", rec["id"], exc_info=True)

    # -- not landing ----------------------------------------------------------------------------

    async def _fix_back(self, fid: str, code: str, words: str) -> None:
        """Back to work with the reason, or ended when the lane is closed to
        it: a stop, the switch, or no try left today."""
        rec = self._fix_rec(fid)
        if rec.get("stage") not in ("checking", "landing"):
            return
        state = self._factory_state()
        if self._fix_abort_reason(fid):
            # The person's doing, whatever the interrupted check said.
            code = "person"
        if code not in ("person", "waited"):
            rec["failed"] = 1       # stays, however the fix ends (`misses`)
            await self._fix_put(rec)
        if code == "person" or ff.tries(
                list(state["fixes"].values()), self._fix_now()) \
                >= ff.MAX_PER_DAY:
            await self._fix_end(fid, code, words)
            return
        if not await self._merge_back_to_branch(rec["path"], rec["branch"]):
            await self._fix_end(fid, code, words)
            return
        rec.update(stage="working", words=words, code=code,
                   since=self._fix_now())
        await self._fix_put(rec)
        self._fix_tell(f"{fid} did not land: {words}. Nothing reached main. "
                       "Correct it and hand it in again, or stop it.")

    async def _fix_stop(self) -> tuple:
        rec = self._fix_open(*ff.OPEN_STAGES)
        if not rec:
            return False, ff.NOT_WORKING_REFUSAL
        if rec["stage"] in ("preparing", "checking", "landing"):
            self.__dict__.setdefault("_fix_stops", set()).add(rec["id"])
            return True, ("It ends once the running step does; nothing will "
                          "reach main.")
        # Given up after a hand-in that failed is still a failure (`misses`).
        await self._fix_end(rec["id"], rec["code"] or "person",
                            "it was stopped" + (
                                f" after: {rec['words']}" if rec["code"]
                                else ""))
        return True, "Stopped. Its work is kept on its own branch."

    async def _fix_end(self, fid: str, code: str, words: str) -> None:
        rec = self._fix_rec(fid)
        if rec.get("stage") not in ff.OPEN_STAGES:
            return
        path = rec["path"]
        # Ended first, so no hand-in passes while its folder is put away.
        rec.update(stage="ended", words=words, code=code,
                   ended_at=self._fix_now())
        self.__dict__.setdefault("_fix_stops", set()).discard(fid)
        await self._fix_put(rec)
        if rec["ask_id"]:
            self._fix_withdraw(rec["ask_id"])
        if path and await asyncio.get_running_loop().run_in_executor(
                None, os.path.isdir, path):
            await self._merge_back_to_branch(path, rec["branch"])
            await self._fix_save_work(rec)
            await self._fix_detach_and_drop(rec, "", "")
        self._fix_ended(rec, "ended")
        self._fix_tell(f"{fid} ended without landing: {words}.")
        if rec["tried"]:
            self._fix_chief(f"{chief.FIX_FAILED_HEAD}{rec['title']}. {words}.")

    def _fix_withdraw(self, ask_id: str) -> None:
        """Take its question out of the person's queue: no answer to it can
        do anything now."""
        state = self._chief_state()
        asks = state.get("open_asks") or []
        if any(a.get("id") == ask_id for a in asks):
            state["open_asks"] = [a for a in asks if a.get("id") != ask_id]
            state.setdefault("snoozed", {}).pop(ask_id, None)
            self._queue_save()
            self._notify_board()

    def _fix_ended(self, rec: dict, outcome: str) -> None:
        try:
            self.track_event("factory_fix_ended", {
                "outcome": outcome, "station": rec["station"],
                "files": len(rec["files"]),
                "minutes": int(max(0, self._fix_now() - rec["created"])
                               // 60)})
        except Exception:
            logger.debug("could not count a fix", exc_info=True)

    # -- did it help --------------------------------------------------------------------------------

    async def _fix_tick(self, now: float) -> None:
        """From the minute's look: a fix worked on too long, and landed ones
        whose result is due."""
        await self._quiet_uncount(time.time())
        for rec in list(self._factory_state()["fixes"].values()):
            if rec["stage"] == "working" and self._quiet_hold():
                continue
            if rec["stage"] == "working" and now - rec["since"] > WORK_SECONDS:
                await self._fix_end(rec["id"], "time",
                                    "two hours of work were up")
            elif rec["stage"] == "asking":
                if now - rec["created"] > ASK_SECONDS:
                    await self._fix_end(rec["id"], "unanswered",
                                        "nobody answered within a day")
                else:
                    await self._fix_ask_again(rec["id"], now)
            elif rec["stage"] == "landed" and not rec["live_at"]:
                await self._fix_look_live(rec["id"], now)
            elif rec["stage"] == "landed" and not rec["result"] \
                    and not rec["taking_back"] \
                    and now - rec["live_at"] >= ff.MEASURE_AFTER:
                await self._fix_measure(dict(rec), now)

    async def _fix_look_live(self, fid: str, now: float) -> None:
        """A change to the app helps nobody before the restart that runs it,
        so its measuring starts there. The reading must be newer than the
        landing (`_factory_restart_reading`)."""
        at, waiting = self.__dict__.get("_factory_unlive") or (0.0, None)
        rec = self._fix_rec(fid)
        if waiting is None or at <= rec["landed_at"] \
                or rec["commit"] in waiting:
            return
        rec["live_at"] = now
        await self._fix_put(rec)

    async def _fix_measure(self, rec: dict, now: float) -> None:
        readings, _usual, runs = self._factory_last
        after = ff.sample(flow.runs_between(runs, rec["live_at"], now + 60))
        want = ff.MIN_SAMPLE
        if rec["station"] != "tests":
            got = readings.get(rec["station"]) or flow.missing()
            after = {**after, "wait": got["typical"], "n": got["count"]}
            want = ff.MIN_CARDS
        if min(after["n"], rec["n_before"]) < want:
            if rec["n_before"] >= want \
                    and now - rec["live_at"] < ff.MEASURE_UNTIL:
                return
            said, pct = "unknown", 0
        else:
            said, pct = ff.result({"wait": rec["wait_before"],
                                   "red": rec["red_before"]}, after)
        rec.update(result=said, wait_after=after["wait"], change_pct=pct)
        await self._fix_put(rec)
        line = (f"{rec['title']}. {ff.result_line(rec)}. It was expected to "
                f"be {int(rec['expect_pct'])}% shorter.")
        self._delivery_say(delivery.measured_text(
            f"{rec['id']} was measured: {line}"))
        self._fix_chief(f"\u2713 The Delivery Agent's fix was measured: {line}")
        try:
            self.track_event("factory_fix_measured",
                             {"result": said, "change_pct": pct})
        except Exception:
            logger.debug("could not count a measured fix", exc_info=True)

    # -- taking back ---------------------------------------------------------------------------------

    async def _fix_take_back(self, fid: str) -> tuple:
        rec = self._fix_rec(fid)
        if rec.get("stage") != "landed" or rec["taking_back"]:
            return False, "no landed fix has that id"
        if self._fix_open(*ff.BUSY_STAGES):
            return False, "Finish or stop the fix you have open first."
        self.__dict__.setdefault("_fix_stops", set()).discard(fid)
        why = self._fix_abort_reason(fid)
        if why:
            return False, "Not taken back: " + why
        rec.update(taking_back=1, reversal="")
        await self._fix_put(rec)
        self._fast_spawn(self._fix_take_back_run(fid))
        return True, "Taking it back; the result reaches you."

    async def _fix_take_back_run(self, fid: str) -> None:
        words = "Dark Army could not finish it"
        try:
            words = await self._fix_take_back_steps(fid)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("taking back %s failed", fid, exc_info=True)
        finally:
            self._fix_free_slot(fid)
        await self._fix_drop_fresh(fid)
        rec = self._fix_rec(fid)
        if words:
            rec.update(taking_back=0, reversal="")
            await self._fix_put(rec)
            self._fix_tell(f"{fid} was not taken back: {words}.")

    async def _fix_take_back_steps(self, fid: str) -> str:
        rec = self._fix_rec(fid)
        root, commit = rec["root"], rec["commit"]
        trunk = await self._merge_trunk(root)
        for _turn in range(ROUNDS):
            words = await self._fix_take_slot(fid, root)
            if words:
                return words
            main = await self._merge_tip(root, f"refs/heads/{trunk}")
            if not await self._fast_holds(root, trunk, commit):
                return "main no longer holds it"
            tree, words = await self._fast_reversal(root, commit, main)
            if words:
                return words
            back = await self._fix_commit(
                root, tree, main, commit,
                f"Take back factory fix: {rec['title']}",
                f"Factory-Fix: {fid}\nTakes-Back: {commit}\n"
                f"Checked-Tree: {tree}")
            if not back:
                return "git could not build the commit"
            # Main exactly as it was before the fix was proved then, so it
            # goes back even when the test line itself is what broke.
            if tree != await self._fast_tree(root, f"{commit}^1"):
                words = await self._fix_fresh_copy(fid, back)
                if words:
                    return words
                kind, words = await self._fix_run_tests(rec, back)
                if kind != "green":
                    return words
                words = await self._fast_unproved(
                    self._fix_rec(fid)["check_path"], back)
                if words:
                    return words
            code, words = await self._fix_move_main(
                fid, root, trunk, main, back)
            if code == "moved":
                continue
            if code:
                return words
            await self._fix_took_back(fid, trunk, back)
            return ""
        return "main kept moving"

    async def _fix_took_back(self, fid: str, trunk: str, back: str) -> None:
        rec = self._fix_rec(fid)
        rec.update(stage="taken_back", taking_back=0, reversal=back,
                   ended_at=self._fix_now())
        await self._fix_put(rec)
        self._standing_merge_landed()
        self._fix_ended(rec, "taken_back")
        self._fix_tell(f"{fid} was taken back on {trunk} as "
                       f"{merges.sha8(back)}.")
        self._fix_chief(f"\u2713 The Delivery Agent took its fix back: "
                        f"{rec['title']}.")
        await self._publish_board()

    # -- the restart ------------------------------------------------------------------------------------

    async def _fix_settle(self, fid: str) -> None:
        """One open record after a restart: what main holds decides."""
        await self._fix_drop_fresh(fid)
        rec = self._fix_rec(fid)
        root = rec["root"]
        if rec["taking_back"]:
            trunk = await self._merge_trunk(root)
            if rec["reversal"] and await self._fast_holds(
                    root, trunk, rec["reversal"]):
                await self._fix_took_back(fid, trunk, rec["reversal"])
                return
            rec.update(taking_back=0, reversal="")
            await self._fix_put(rec)
            self._fix_tell(f"Dark Army restarted before {fid} was taken back; "
                           "ask again.")
            return
        if rec["stage"] in ("preparing", "allowed"):
            rec["stage"] = "preparing"
            await self._fix_put(rec)
            self._fast_spawn(self._fix_prepare(fid))
            return
        if rec["stage"] not in ("checking", "landing"):
            return
        if rec["stage"] == "landing" and rec["commit"]:
            trunk = await self._merge_trunk(root)
            held = await self._fast_holds(root, trunk, rec["commit"])
            if held:
                await self._fix_landed(fid, trunk, rec["commit"])
                return
            if held is None:
                await self._fix_end(fid, "none", "git could not say after a "
                                    "restart whether main holds it")
                return
        await self._merge_back_to_branch(rec["path"], rec["branch"])
        # The restart was not its fault: the try is given back.
        rec.update(stage="working", since=self._fix_now(),
                   attempts=max(0, rec["attempts"] - 1))
        await self._fix_put(rec)
        self._fix_tell(f"Dark Army restarted while {fid} was checked. Hand it "
                       "in again.")
