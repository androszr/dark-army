"""A clear gives a Chief, Lead or Support chat its current rules.

A chat's brief, agent name, grant and denials are fixed on the command line at
launch, and `/clear` keeps the process, so an update never reaches it. Every
spawn records `mission.rules_digest` beside the terminal. When a clear lands on
a terminal whose value differs from the files', the chat is replaced: the new
one is opened first and the old one closed only after that worked, on the same
record entry (tab id, name, queue, permissions, face). This is the replacement
`open_mission` already makes, fired only by a clear that has happened
(`docs/chief-agent.md`, *New rules at a clear*).

Anything typed again, an open question or permission request, the start switch
off, a refused spawn or a silent new chat keeps the old one; the next clear
tries again.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time

from . import (account_handoff, chief, daemon_board, delivery, dispatch,
               mission, scout_agent)

logger = logging.getLogger("dark-army")

#: How often the briefing pass rereads the files while the Chief Agent has not
#: been told his rules are old.
RULES_CHECK_SECONDS = 60


class RulesMixin:
    """Which chats run on old rules, and their replacement. Mixed into
    `BobDaemon`; everything runs on the loop."""

    # --- the fingerprint ---------------------------------------------------

    @staticmethod
    def _rules_kind(entry: dict) -> str:
        if entry.get("chief"):
            return "chief"
        if entry.get("scout"):
            return "scout"
        if entry.get("delivery"):
            return "delivery"
        return "support" if entry.get("support") else "lead"

    def _rules_digest_for(self, kind: str, brief_digest: str, root) -> str:
        """The rules a `kind` spawned in `root` with that brief holds. The
        grants are built for **no** projects, so enrolling one is not a rule
        change."""
        if kind in ("chief", "delivery", "scout"):
            who = {"chief": chief, "delivery": delivery}.get(kind, scout_agent)
            if kind == "scout":
                # His closed tool list and his reader are rules too.
                brief_digest += scout_agent.agents_json("")
            return mission.rules_digest(
                brief_digest, who.AGENT_NAME, who.AGENT_DESCRIPTION,
                who.allowed_tools(root, ()), who.DISALLOWED_TOOLS)
        return mission.rules_digest(
            brief_digest, mission.AGENT_NAME, mission.AGENT_DESCRIPTION,
            mission.allowed_tools(root, ()), ())

    def _current_rules_digest(self, kind: str) -> str:
        """The rules on disk now, `""` with no checkout or a refused brief.
        Blocking; executor only."""
        root = daemon_board._find_own_checkout()
        if not root:
            return ""
        root = dispatch.normalise_root(str(root))
        read = {"chief": chief.read_brief, "delivery": delivery.read_brief,
                "scout": scout_agent.read_brief}.get(
            kind, mission.read_brief)
        brief, refusal = read(root)
        if refusal:
            return ""
        return self._rules_digest_for(kind, mission.brief_digest(brief), root)

    async def _rules_stale(self, entry: dict) -> bool:
        """An unreadable brief is never stale; an absent fingerprint always
        is."""
        current = await asyncio.get_running_loop().run_in_executor(
            None, self._current_rules_digest, self._rules_kind(entry))
        return bool(current) and entry.get("rules_digest") != current

    async def _rules_line_due(self, state: dict, bob: str,
                              now: float) -> list:
        """`[chief.RULES_LINE]` while the Chief Agent runs on old rules and
        has not been told in this daemon run, else `[]`."""
        if (state.get("rules_told") or chief.RULES_LINE in state["lines"]
                or bob in self.__dict__.get("_rules_reopening", ())):
            return []
        checked = state.get("rules_checked") or ("", 0.0)
        if checked[0] == bob and now - checked[1] < RULES_CHECK_SECONDS:
            return []
        state["rules_checked"] = (bob, now)
        entry = next((e for e in self._mission_extras() if e.get("chief")),
                     None)
        if entry is None or not await self._rules_stale(entry):
            return []
        return [chief.RULES_LINE]

    def _rules_still_opening(self, sid: str) -> bool:
        """Whether `sid` is a replacement whose opening turn is not over: it
        reports in before its prompt is even submitted, and nothing of a
        waiting line may be typed into it until then."""
        opening = self.__dict__.get("_rules_opening") or {}
        deadline = opening.get(sid)
        if deadline is None:
            return False
        if (time.time() < deadline
                and not (self._chief_row(sid)[0] or {}).get("last_text")
                and not (self.__dict__.get("_prompt_submits", {}).get(sid)
                         and self._turn_over(sid))):
            return True
        opening.pop(sid, None)
        return False

    # --- the clear ----------------------------------------------------------

    def _rules_entry(self, tab: str):
        """The record entry of `tab` (`main` or an extra's id), or None."""
        if tab == "main":
            return dict(getattr(self, "_mission", None) or {}) or None
        return next((e for e in self._mission_extras() if e.get("id") == tab),
                    None)

    def _rules_after_clear(self, sid: str, pid) -> None:
        """A SessionStart with source `clear` from `pid`. Only the terminal's
        own program counts: a nested assistant inherits the stamp, not the
        pid. The new id is marked at once, before anything can be typed at
        it, and so is the recorded one: the tab answers to it until its
        terminal is named for the cleared chat."""
        pty = getattr(self, "_pty", None)
        if pty is None or not sid:
            return
        try:
            handle = pty.owns(pid)
            term = pty.get(handle) if handle else None
            if term is None or term.exited or term.pid != int(pid):
                return
        except (AttributeError, TypeError, ValueError):
            return
        tab, recorded = next(
            ((t, str(entry.get("session_id") or ""))
             for t, entry, _term, _sid in self._open_lead_tabs()
             if str(entry.get("handle") or "") == handle), ("", ""))
        if not tab:
            return
        self.__dict__.setdefault("_rules_reopening", set()).update(
            {sid, recorded} - {""})
        self.__dict__.setdefault("_rules_latest", {})[tab] = sid
        running = self.__dict__.setdefault("_rules_running", {})
        if tab in running:
            # Cleared again while the replacement opens: the task in flight
            # follows the newest id.
            running[tab].add(sid)
            return
        running[tab] = {sid}
        tasks = self.__dict__.setdefault("_rules_tasks", set())
        task = asyncio.ensure_future(self._reopen_after_clear(
            tab, handle, recorded))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    def _rules_blocked(self, tab: str, handle: str) -> str:
        """`""` while the cleared chat may still be replaced, else the
        outcome that keeps it: `typed` or `refused`. Read of the newest
        cleared conversation in that terminal."""
        sid = self.__dict__.get("_rules_latest", {}).get(tab) or ""
        entry = self._rules_entry(tab)
        term = self._pty.get(handle)
        if (not self.board_dispatch_enabled or not self._pty.connected
                or entry is None or entry.get("handle") != handle
                or not sid
                or not self._is_mission_terminal(term)
                or str(term.session_id or "") not in ("", sid)):
            return "refused"
        if (self.__dict__.get("_prompt_submits", {}).get(sid)
                or sid in self.__dict__.get("_typed_unconfirmed", {})
                or sid in self.__dict__.get("_answering", ())
                # Half-typed words would go with the chat that is closed.
                or self._input_draft(handle=handle)):
            return "typed"
        if (sid in self._prompts_by_session()
                or self.__dict__.get("_questions", {}).get(sid)
                or self.__dict__.get("_pending_questions", {}).get(sid)):
            return "refused"
        return ""

    def _rules_spawn_args(self, entry: dict):
        """`_spawn_mission_terminal`'s arguments for this entry's own kind,
        or None when the model it ran on is no longer offered."""
        kind = self._rules_kind(entry)
        args = {"least_used": True, "extra_tab": "id" in entry}
        if kind == "chief":
            args.update(chief=True, extra_tab=False,
                        prompt=chief.REOPEN_PROMPT)
            return args
        if kind == "scout":
            args.update(scout=True, prompt=scout_agent.REOPEN_PROMPT)
            return args
        if kind == "delivery":
            args.update(delivery=True, prompt=delivery.REOPEN_PROMPT)
            return args
        if kind == "support":
            args["prompt"] = mission.SUPPORT_OPENING_PROMPT
        router = str(entry.get("router_model") or "")
        local = str(entry.get("local_model") or "")
        if router:
            if router not in self._router_choices_if_answering():
                return None
            args["router"] = router
        elif local:
            if (kind != "support"
                    and not self.__dict__.get("_mission_local_enabled")):
                return None
            tag = dispatch.local_tag(dispatch.LOCAL_PREFIX + local)
            if not tag or tag not in self._local_tags():
                return None
            args["local"] = tag
        return args

    async def _reopen_after_clear(self, tab: str, handle: str,
                                  recorded: str) -> None:
        entry = self._rules_entry(tab)
        kind, outcome, new_handle, new_sid = "", "", "", ""
        spawned_set = self.__dict__.setdefault("_rules_spawned", set())
        swapped = False
        try:
            if entry is None or not await self._rules_stale(entry):
                return
            kind = self._rules_kind(entry)
            outcome = "refused"
            async with self._dispatch_lock:
                blocked = self._rules_blocked(tab, handle)
                if blocked:
                    outcome = blocked
                    return
                entry = self._rules_entry(tab)
                args = self._rules_spawn_args(entry)
                if args is None:
                    logger.info("kept the cleared chat: its model is no "
                                "longer offered")
                    return
                ok, detail, spawned = await self._spawn_mission_terminal(
                    **args)
                if not ok:
                    logger.info("kept the cleared chat: %s", detail)
                    return
                new_handle, canonical, label, digest, new_sid = spawned
                if not new_handle:
                    logger.info("kept the cleared chat: the new one has no "
                                "terminal")
                    return
                spawned_set.add(new_handle)
                rules = self._rules_digest_for(kind, digest, canonical)
            deadline = time.time() + account_handoff.NEW_SESSION_TIMEOUT_SECONDS
            while new_sid not in self._session_states:
                if time.time() >= deadline:
                    logger.info("kept the cleared chat: the new one stayed "
                                "silent")
                    return
                await asyncio.sleep(0.5)
            async with self._dispatch_lock:
                blocked = self._rules_blocked(tab, handle)
                term = self._pty.get(new_handle)
                if blocked or term is None or term.exited:
                    outcome = blocked or "refused"
                    logger.info("kept the cleared chat (%s)", outcome)
                    return
                # No await from here until the record names the new one.
                sid = self._rules_latest[tab]
                self._rules_swap(tab, sid, handle, new_handle, new_sid,
                                 canonical, rules, digest)
                swapped = True
                outcome = "close_unconfirmed"
                await asyncio.get_running_loop().run_in_executor(
                    None, self._save_mission)
                self._adhoc_launches[secrets.token_hex(4)] = {
                    "project": label, "root": canonical,
                    "handle": new_handle, "at": time.time()}
                outcome = await self._rules_close_old(sid, handle)
            logger.info("reopened a cleared chat on the current rules")
        except Exception:
            logger.warning("could not reopen a cleared chat", exc_info=True)
        finally:
            # Released before any await: a later clear starts its own task.
            held = self.__dict__.get("_rules_running", {}).pop(tab, set())
            try:
                # A handle stays unadoptable until its close is confirmed, or
                # the record names it.
                if new_handle and (
                        swapped
                        or await self._rules_drop_new(new_handle, new_sid)):
                    spawned_set.discard(new_handle)
            finally:
                self.__dict__.get("_rules_reopening", set()).difference_update(
                    held | {recorded})
                if outcome:
                    self._rules_count(kind, outcome)

    def _rules_swap(self, tab, sid, handle, new_handle, new_sid, root, rules,
                    digest) -> None:
        """Move the entry and everything keyed on the old chat. Synchronous:
        nothing may look between the two."""
        fields = {"handle": new_handle, "session_id": new_sid, "root": root,
                  "opened_at": time.time(), "rules_digest": rules}
        if tab == "main":
            self._mission = {**dict(self._mission or {}), **fields,
                             "brief_digest": digest, "ended": False,
                             "ended_at": 0.0}
        else:
            self._set_mission_extras(
                [{**e, **fields} if e.get("id") == tab else e
                 for e in self._mission_extras()])
        state = self._chief_state()
        held = self.__dict__.get("_rules_running", {}).get(tab) or {sid}
        # Lines that waited behind this clear were meant for the new chat.
        for item in (state.get("queued") or {}).get(tab) or ():
            if item.get("conv") in held:
                item["conv"] = new_sid
        meta = (state.get("pending_meta") or {}).get(tab)
        if meta:
            meta["fresh"] = True
        if state.get("sid") and (self._rules_entry(tab) or {}).get("chief"):
            # The same Chief to the briefing: nothing gathered is dropped, and
            # the new one has no old rules to reread.
            state["sid"] = new_sid
            state["lines"] = [x for x in state["lines"]
                              if x != chief.RULES_LINE]
        self._permission_move(tab, handle, new_handle, new_sid)
        # Only the opening prompt is Dark Army's own, whether or not its hook
        # has landed yet: the count it is measured from is zero.
        state.setdefault("handed", {})[new_sid] = {
            "text": "", "submits": 0, "peers": 0}
        self.__dict__.setdefault("_rules_opening", {})[new_sid] = (
            time.time() + chief.DELIVERY_WAIT_SECONDS)
        identities = self.__dict__.get("_identities")
        if identities is not None and not identities.hand_over(sid, new_sid):
            if identities.assigned().get(sid):
                identities.forget(new_sid)
                identities.hand_over(sid, new_sid)

    async def _rules_close_old(self, sid: str, handle: str) -> str:
        """Close the replaced terminal by its own handle, identity checked
        now. The row leaves no "recently finished" entry."""
        spawned = self.__dict__.setdefault("_rules_spawned", set())
        spawned.add(handle)
        term = self._pty.get(handle)
        if term is not None and not term.exited:
            if (not self._is_mission_terminal(term)
                    or not await self._pty.close(handle)):
                logger.warning("the replaced chat's close was unconfirmed "
                               "(%s)", handle)
                return "close_unconfirmed"
        spawned.discard(handle)
        self._forget_session(sid)
        self._finished.pop(sid, None)
        self._notify_activity()
        self._schedule_agents_push()
        return "reopened"

    async def _rules_drop_new(self, handle: str, sid: str) -> bool:
        """Close the unused replacement, only while it is still its own.
        False while the close is unconfirmed."""
        term = self._pty.get(handle)
        if term is not None and not term.exited:
            if str(term.session_id or "") not in ("", sid):
                return False
            if not await self._pty.close(handle):
                logger.warning("could not close the unused chat (%s)", handle)
                return False
        self._forget_session(sid)
        self._finished.pop(sid, None)
        return True

    def _rules_count(self, kind: str, outcome: str) -> None:
        try:
            self.track_event("mission_tab_reopened",
                             {"kind": kind, "outcome": outcome})
        except Exception:
            logger.debug("could not count a reopened chat", exc_info=True)
