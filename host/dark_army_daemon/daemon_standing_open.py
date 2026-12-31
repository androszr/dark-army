"""The Scout Agent and the Delivery Agent open when the Chief Agent is started.

`StandingOpenMixin` is inherited by `BobDaemon`. A newly opened Chief Agent
marks both agents as **owed** one opening (`_standing_owe`). A start of Dark
Army marks nothing, and neither does a Chief Agent found again, renewed on new
rules, cleared or moved to another account. The watch then opens the ones that
are not there, one at a time, through the one door every standing tab has
(`open_mission_tab`), with a greeting and no work (`QUIET_PROMPT`). A mark is
spent by one opening, by the agent being found alive, by its Close or by the
Chief Agent's end; nothing else ever makes one, so an agent the person closed,
or one that stopped, stays closed until the Chief Agent is next started or
somebody opens it.

Memory only, and it changes no setting: the Scout Agent's daily reading is
switched on by the person's own first visit (`docs/scout-agent.md`), never here.
"""

from __future__ import annotations

import asyncio
import logging
import time

from . import daemon_board, delivery, dispatch, scout_agent

logger = logging.getLogger("dark-army.standing")

#: How often it looks while an opening is owed. What it waits for (room on an
#: account, the pause between two openings) sends no event.
LOOK_SECONDS = 15.0
AGENTS = {"delivery": delivery, "scout": scout_agent}
#: Refusals that pass by themselves; any other drops the agent until the
#: Chief Agent is next started.
PASSING = (dispatch.COOLDOWN_REFUSAL,
           daemon_board.MISSION_HOST_RECONNECTING_REFUSAL,
           daemon_board.MISSION_ALL_AT_LIMIT_REFUSAL)


class StandingOpenMixin:

    # -- what is owed --------------------------------------------------------

    def _standing_owe(self, cause: str) -> None:
        """Both agents should be open: `cause` is `chief`, a new start of
        his. Marks only, so it may be called under `_dispatch_lock`."""
        now = time.time()
        owed = self.__dict__.setdefault("_standing_owed", {})
        for kind in AGENTS:
            owed.setdefault(kind, {"cause": cause, "since": now})
        self._standing_event().set()

    def _standing_event(self) -> asyncio.Event:
        return self.__dict__.setdefault("_standing_wake", asyncio.Event())

    def _standing_settle(self, kind: str, outcome: str) -> None:
        """The mark is spent: `opened`, `already_open` or `dropped`."""
        mark = (self.__dict__.get("_standing_owed") or {}).pop(kind, None)
        if mark is None:
            return
        try:
            self.track_event("standing_agent_opened", {
                "agent": kind, "cause": mark["cause"], "outcome": outcome,
                "waited_minutes": int(
                    max(0.0, time.time() - mark["since"]) // 60)})
        except Exception:
            logger.debug("could not count an opening", exc_info=True)

    # -- the look ------------------------------------------------------------

    async def _standing_watch(self) -> None:
        """Asleep while nothing is owed. Started by the run path alone."""
        while self._running:
            if not self.__dict__.get("_standing_owed"):
                self._standing_event().clear()
                await self._standing_event().wait()
            try:
                await self._standing_look()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("could not open a standing agent",
                               exc_info=True)
            await asyncio.sleep(LOOK_SECONDS)

    async def _standing_look(self) -> None:
        """Settle the ones that are there, then open at most one."""
        if self._quiet_hold():
            return
        owed = self.__dict__.get("_standing_owed") or {}
        if not owed:
            return
        if self._pty.connected and not self._standing_chief_there():
            # He ended before both were open: nothing is owed any more.
            for kind in list(owed):
                self._standing_settle(kind, "dropped")
            return
        why = self._standing_held()
        if why != self.__dict__.get("_standing_why", ""):
            # Said once for each reason, never on every look.
            self._standing_why = why
            if why:
                logger.info("The Scout Agent and the Delivery Agent wait to "
                            "be opened: %s", why)
        if why:
            return
        for kind in list(owed):
            entry = next((e for e in self._mission_extras() if e.get(kind)),
                         None)
            if self._standing_coming_back(entry):
                continue
            term = self._pty.get(str((entry or {}).get("handle") or ""))
            if term is not None and not term.exited:
                self._standing_settle(kind, "already_open")
                continue
            if time.time() - self._mission_attempt < dispatch.DISPATCH_COOLDOWN:
                # Asked here, so a wait is never counted as a refusal.
                return
            ok, detail = await self.open_mission_tab(
                quiet=True, **{kind: True})
            if not ok and self.board_dispatch_enabled \
                    and detail not in PASSING:
                logger.info("%s stays closed until the Chief Agent is "
                            "next started: %s",
                            AGENTS[kind].NAME, detail)
                self._standing_settle(kind, "dropped")
            return

    def _standing_held(self) -> str:
        """Why nothing may open now, or `""`. Before the terminals are back
        every tab reads as gone, so that comes first."""
        if not self._pty.connected:
            return "the terminals are not back yet"
        if not self.board_dispatch_enabled:
            return "Dark Army is not allowed to start sessions"
        if self._scout_usage_holds({"tool": "claude"}) \
                or self._mission_tab_account()[0] is None:
            return "no account has room"
        return ""

    def _standing_chief_there(self) -> bool:
        """The Chief Agent's tab is open, or on its way back."""
        entry = next((e for e in self._mission_extras() if e.get("chief")),
                     None)
        term = self._pty.get(str((entry or {}).get("handle") or ""))
        return ((term is not None and not term.exited)
                or self._standing_coming_back(entry))

    def _standing_coming_back(self, entry) -> bool:
        """Its tab is being renewed on new rules or moved to another
        account."""
        tab = str((entry or {}).get("id") or "")
        if not tab:
            return False
        return (tab in (self.__dict__.get("_rules_running") or {})
                or any(ep.lineage == f"tab:{tab}"
                       for ep in self._handoff_policy().handing_off()))
