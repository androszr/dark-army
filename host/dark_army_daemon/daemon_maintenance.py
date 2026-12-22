"""Scheduled maintenance's verbs — `BobDaemon` inherits
`MaintenanceVerbsMixin` beside `ReviewVerbsMixin` (docs/maintenance-runs.md).

The daemon is the clock: `_maintenance_scheduler` wakes every minute, asks
`maintenance.due` about each chore and starts at most one per tick through
`start_maintenance`, which re-runs the rulebook under `_dispatch_lock`, writes
the day to the ledger **before** the spawn and opens a read-only session with
`dispatch.spawn_local`. Nothing here types into a session, closes one or
answers a prompt.

This module must not import `daemon` at import time (`daemon.py` imports it
to build the class), exactly as `daemon_review.py` states.

State it expects on the instance (set by `BobDaemon.__init__`):
`maintenance_enabled`, `maintenance_hour`, `maintenance_chores` (a dict,
replaced whole, never mutated), `_maintenance_runs` (the ledger),
`_maintenance_reading`, `_maintenance_attempt`, `_maintenance_drift`, and
`_crew_grades` (Crew check's grades ledger, made on first use from
`paths.CREW_GRADES_PATH` on the executor; replaced whole, never mutated in
place from two threads).
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
import uuid
from datetime import datetime
from pathlib import Path

from . import card_prepare
from . import crew_check
from . import dispatch
from . import enrollment
from . import launch_accounts
from . import maintenance
from . import origin
from . import paths

logger = logging.getLogger("dark-army.maintenance")

MAINTENANCE_NO_CHECKOUT_REFUSAL = (
    "Dark Army could not find its own checkout to run maintenance in")
MAINTENANCE_NOT_ENROLLED_REFUSAL = (
    "Dark Army's own checkout is not enrolled with Dark Army")
MAINTENANCE_HOST_DOWN_REFUSAL = (
    "the terminal host is not reachable right now")
MAINTENANCE_PREPARE_REFUSAL = (
    "Dark Army could not prepare tonight's input for this chore")
MAINTENANCE_UNKNOWN_REFUSAL = (
    "A maintenance run files only for a chore Dark Army knows")
MAINTENANCE_PREP_ONLY_REFUSAL = maintenance.MAINTENANCE_PREP_ONLY_REFUSAL
MAINTENANCE_CARD_CAP_REFUSAL = maintenance.MAINTENANCE_CARD_CAP_REFUSAL


class MaintenanceVerbsMixin:
    # --- the clock and the readings ---------------------------------------

    def _maintenance_now(self) -> datetime:
        """The local wall clock, read fresh. A seam for the tests."""
        return datetime.now()

    def _maintenance_prefs(self) -> dict:
        return maintenance.prefs(self.maintenance_enabled,
                                 self.maintenance_hour,
                                 self.maintenance_chores)

    def _maintenance_terminal_open(self, chore_id: str) -> bool:
        """Whether a run of this chore still has a live terminal. Dict reads
        only (`PtyHost.get`)."""
        for run in maintenance.runs_of(self._maintenance_runs, chore_id):
            handle = str(run.get("handle") or "")
            if not handle:
                continue
            try:
                term = self._pty.get(handle)
            except Exception:
                logger.debug("terminal lookup failed", exc_info=True)
                term = None
            if term is not None and not term.exited:
                return True
        return False

    def _maintenance_read_window(self) -> tuple:
        """`(pct, resets_at)`: the live five-hour reading, remembered while
        one exists and **remembered across the night** when none does — its
        reset has usually passed by then, which reads as 0%. Nothing seen
        since Dark Army started is `(None, None)`, which holds with words.
        Loop only (it reads the cached agents snapshot)."""
        pct, resets_at = self._goal_window_reading()
        if pct is not None:
            self._maintenance_reading = (pct, resets_at)
        return self._maintenance_reading or (None, None)

    def _maintenance_holds(self, now_local: datetime, reading) -> dict:
        prefs = self._maintenance_prefs()
        dispatch_on = bool(self.board_dispatch_enabled)
        return {
            c.id: maintenance.due(
                c, prefs, self._maintenance_runs, now_local, reading,
                self._maintenance_terminal_open(c.id), dispatch_on)
            for c in maintenance.CHORES
        }

    # --- the section -------------------------------------------------------

    def maintenance_snapshot(self) -> dict:
        """The `maintenance` section of `/api/state`: dict reads only, from
        the last reading the scheduler remembered. Never a handle, path or
        run id."""
        try:
            holds = self._maintenance_holds(
                self._maintenance_now(), self._maintenance_reading)
            return maintenance.snapshot(
                self._maintenance_prefs(), self._maintenance_runs, holds)
        except Exception:
            logger.warning("maintenance snapshot failed", exc_info=True)
            return {"available": False, "enabled": False,
                    "hour": maintenance.DEFAULT_HOUR,
                    "window_hours": maintenance.WINDOW_HOURS, "chores": []}

    def _maintenance_notify(self) -> None:
        """Wake the surfaces when a line or the ledger changed
        (`maintenance.drift_key`), never on the clock."""
        section = self.maintenance_snapshot()
        key = maintenance.drift_key(
            self._maintenance_runs,
            [c.get("line", "") for c in section.get("chores", [])]
            + [str(section.get("enabled")), str(section.get("hour"))])
        if key == self._maintenance_drift:
            return
        self._maintenance_drift = key
        self._notify_board()

    # --- the scheduler -----------------------------------------------------

    async def _maintenance_scheduler(self) -> None:
        """Every `TICK_SECONDS`, one look at the clock. A raise is logged and
        the next tick still comes (`_sweep_forever`'s rule)."""
        while self._running:
            await asyncio.sleep(maintenance.TICK_SECONDS)
            try:
                await self._maintenance_tick()
            except Exception:
                logger.warning("The maintenance check failed; trying again "
                               "next tick", exc_info=True)

    async def _maintenance_tick(self) -> str:
        """One pass: the id of the chore started, `""` for none. At most one
        start per tick, so two chores never race the cooldown."""
        started = ""
        if self.maintenance_enabled:
            reading = self._maintenance_read_window()
            holds = self._maintenance_holds(self._maintenance_now(), reading)
            for chore in maintenance.CHORES:
                if holds.get(chore.id) == "" and not started:
                    ok, _detail = await self.start_maintenance(chore.id)
                    if ok:
                        started = chore.id
        self._maintenance_notify()
        return started

    # --- the start ---------------------------------------------------------

    async def _maintenance_save(self) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None, maintenance.save_ledger, paths.MAINTENANCE_PATH,
            self._maintenance_runs)

    async def start_maintenance(self, chore_id: str) -> tuple:
        """Open one chore's session. `(ok, detail)`; `detail` is the hold or
        refusal in words, `""` on success. Under `_dispatch_lock` for its
        whole body, the rulebook re-run at the moment of the start, so the
        one-per-project bound is real against `dispatch.guard` in both
        directions. Holds **no parallel slot**: a chore is not a card.

        The day is written **before** the spawn. A transient refusal removes
        it so the next tick retries inside the window; a lasting one keeps it
        and stores the words as the run's `line`."""
        from .daemon_board import _find_own_checkout
        chore = maintenance.chore_by_id(chore_id)
        if chore is None:
            return False, "no such chore"
        async with self._dispatch_lock:
            now_local = self._maintenance_now()
            hold = self._maintenance_holds(
                now_local, self._maintenance_read_window())[chore.id]
            if hold:
                return False, hold
            if not self._pty.connected:
                return False, MAINTENANCE_HOST_DOWN_REFUSAL
            loop = asyncio.get_running_loop()
            day = maintenance.window_day(now_local, self.maintenance_hour)
            run_id = secrets.token_hex(4)
            run = {"id": run_id, "chore": chore.id, "day": day,
                   "started_at": now_local.timestamp(), "handle": "",
                   "state": "starting", "line": ""}

            async def settle(detail: str) -> tuple:
                """The start failed: forget a transient day mark, keep a
                lasting one with the words."""
                if dispatch.is_transient(detail):
                    self._maintenance_runs = maintenance.without_run(
                        self._maintenance_runs, run_id)
                else:
                    self._maintenance_runs = maintenance.with_run(
                        self._maintenance_runs,
                        {**run, "state": "failed", "line": detail})
                await self._maintenance_save()
                return False, detail

            # Both refusals below are lasting: they keep the night's mark and
            # their words, so the line says why nothing ran instead of
            # "Ready" while every tick is refused (the module docstring).
            root = await loop.run_in_executor(None, _find_own_checkout)
            if not root:
                return await settle(MAINTENANCE_NO_CHECKOUT_REFUSAL)
            canonical = await loop.run_in_executor(
                None, dispatch.normalise_root, str(root))
            enrolled = await loop.run_in_executor(
                None, enrollment.enrolled_roots)
            roots = {dispatch.normalise_root(r) for r in enrolled if r}
            roots.discard("")
            if canonical not in roots:
                return await settle(MAINTENANCE_NOT_ENROLLED_REFUSAL)
            label = await loop.run_in_executor(
                None, enrollment.enrolled_label, canonical)

            all_cards = await self._board_call("cards") or []
            ok, detail = dispatch.adhoc_guard(
                root=canonical, project=label, roots=roots,
                in_flight=self._launch_inflight(all_cards), tool="claude",
                now=time.time(),
                last_attempt=self._maintenance_attempt or None)
            if not ok:
                if dispatch.is_transient(detail):
                    return False, detail
                self._maintenance_runs = maintenance.with_run(
                    self._maintenance_runs, run)
                return await settle(detail)
            executable = await loop.run_in_executor(
                None, dispatch.resolve_executable, "claude")
            if not executable:
                self._maintenance_runs = maintenance.with_run(
                    self._maintenance_runs, run)
                return await settle(
                    dispatch.NOT_INSTALLED_REFUSAL.format(tool="claude"))

            if chore.prepares_input:
                # The input folder is written before the day mark: a night
                # with nothing to grade opens no session. Whatever it says,
                # the night is spent (a lasting line), or every tick in the
                # window would re-read the board and the transcripts.
                self._maintenance_runs = maintenance.with_run(
                    self._maintenance_runs, run)
                try:
                    prepared, detail = await self._maintenance_prepare(
                        chore, canonical, label, day)
                except Exception:
                    logger.warning("maintenance input for %s failed",
                                   chore.id, exc_info=True)
                    self._crew_count(lambda: self.analytics().track(
                        "crew_check_prepared", {
                            "outcome": "failed", "available": 0,
                            "sampled": 0, "truncated": 0}))
                    return await settle(MAINTENANCE_PREPARE_REFUSAL)
                if not prepared:
                    return await settle(detail)
            # The day mark, BEFORE the spawn: a crash between this write and
            # the spawn costs tonight's run and never causes a second one.
            self._maintenance_runs = maintenance.with_run(
                self._maintenance_runs, run)
            await self._maintenance_save()
            name = f"dark-army-maintenance-{chore.id}"
            # `--allowed-tools` only adds to the project's own allow list,
            # which pre-approves `git commit`, wildcard pytest and every
            # channel verb; the deny list outranks all of it.
            project_allow = await loop.run_in_executor(
                None, maintenance.project_allow_rules, canonical)
            mt_model, mt_effort, mt_fallback, mt_picked = self._role_launch(
                canonical, "claude", "main")
            argv = dispatch.mission_argv(
                executable,
                card_prepare.agents_json(name, chore.description, chore.brief),
                chore.allowed_tools(canonical), name, chore.opening_prompt,
                display_name=f"Maintenance: {chore.title}",
                session_id=str(uuid.uuid4()),
                disallowed_tools=maintenance.disallowed_tools(project_allow),
                model=mt_model, effort=mt_effort, fallback=mt_fallback)
            self._note_launch_plan(
                origin.stamp("maintenance", run_id, chore.id), slot="main",
                model=mt_model, effort=mt_effort, fallback=mt_fallback,
                picked=mt_picked)
            # Runs on Main, so it takes Main's Remote Control rule.
            argv = self._remote_wrap(argv, launch_accounts.main_account())
            spawned, spawn_detail, pid = await dispatch.spawn_local(
                canonical, argv, maintenance.pty_name(run_id),
                stamp=origin.stamp("maintenance", run_id, chore.id))
            if not spawned:
                return await settle(spawn_detail)
            now = time.time()
            self._maintenance_attempt = now
            handle = self._pty.owns(pid) or ""
            self._maintenance_runs = maintenance.with_run(
                self._maintenance_runs,
                {**run, "state": "started", "handle": handle})
            await self._maintenance_save()
            # Swept by `_launch_inflight`, the one reader: the bound holds
            # against `dispatch.guard` in both directions and nothing new
            # can leak (its docstring).
            self._adhoc_launches[run_id] = {
                "project": label, "root": canonical, "handle": handle,
                "at": now, "pid": int(pid or 0)}
            logger.info("opened maintenance run %s (%s)", run_id, chore.id)
            self._maintenance_notify()
            return True, ""

    # --- the card rung -----------------------------------------------------

    def _maintenance_stamped(self, session_id: str) -> bool:
        """Whether the session carries the maintenance stamp. A stamp only
        ever restricts (`origin.py`): callers use it to refuse, never to
        grant."""
        stamped = origin.parse(
            (self._session_states.get(session_id) or {}).get("origin") or "")
        return stamped.get("by") == "maintenance"

    def _maintenance_card_rung(self, session_id: str, msg: dict) -> tuple:
        """`(refusal, chore_id)` for a card request from a session. `("", "")`
        for any session that does not carry the maintenance stamp. A forged
        stamp only restricts the forger (`origin.py`): nothing here grants.

        Runs before the plan and charter rungs, so a maintenance session's
        `plan` creates nothing and a goal is refused outright."""
        stamped = origin.parse(
            (self._session_states.get(session_id) or {}).get("origin") or "")
        if stamped.get("by") != "maintenance":
            return "", ""
        if str(msg.get("plan") or "").strip() or str(
                msg.get("kind") or "").strip().lower() == "goal":
            return MAINTENANCE_PREP_ONLY_REFUSAL, ""
        chore_id = str(stamped.get("stage") or "")
        if maintenance.chore_by_id(chore_id) is None:
            return MAINTENANCE_UNKNOWN_REFUSAL, ""
        if not self._maintenance_card_open(chore_id):
            return MAINTENANCE_CARD_CAP_REFUSAL, ""
        return "", chore_id

    def _maintenance_card_open(self, chore_id: str) -> bool:
        day = maintenance.card_day(self._maintenance_runs, chore_id,
                                   self._maintenance_now(),
                                   self.maintenance_hour)
        return maintenance.card_allowed(self._maintenance_runs, chore_id, day)

    def _maintenance_card_reserve(self, chore_id: str) -> tuple:
        """`(refusal, previous)`: take today's one card **synchronously**
        (check and mark with no await between), so two concurrent requests
        cannot both pass. `previous` is what `_maintenance_card_release`
        restores when the create fails."""
        if not self._maintenance_card_open(chore_id):
            return MAINTENANCE_CARD_CAP_REFUSAL, None
        previous = self._maintenance_runs.get("cards", {}).get(chore_id)
        day = maintenance.card_day(self._maintenance_runs, chore_id,
                                   self._maintenance_now(),
                                   self.maintenance_hour)
        self._maintenance_runs = maintenance.with_card(
            self._maintenance_runs, chore_id, day)
        return "", previous

    def _maintenance_card_release(self, chore_id: str, previous) -> None:
        """The create failed: put the day back as it was."""
        cards = dict(self._maintenance_runs.get("cards", {}))
        if previous is None:
            cards.pop(chore_id, None)
        else:
            cards[chore_id] = previous
        self._maintenance_runs = {**self._maintenance_runs, "cards": cards}

    async def _maintenance_card_commit(self, chore_id: str = "",
                                       card_id: str = "") -> None:
        """The card exists: write the day (executor) and wake the surfaces.
        A Crew check card is also entered in the grades ledger as `open`, so
        its fate (merged or deleted) is counted."""
        await self._maintenance_save()
        if chore_id == "crew" and card_id:
            try:
                await self._crew_record_filed(str(card_id))
            except Exception:
                logger.warning("could not record the Crew card",
                               exc_info=True)
        self._maintenance_notify()

    # --- Crew check ---------------------------------------------------------

    def _crew_count(self, send) -> None:
        """One anonymous count (`send` calls `analytics().track`); never
        raises (`docs/analytics.md`)."""
        try:
            send()
        except Exception:  # pragma: no cover - a count never breaks a run
            logger.debug("crew check count failed", exc_info=True)

    async def _crew_ledger(self) -> dict:
        """The grades ledger, loaded on the executor on first use."""
        ledger = self.__dict__.get("_crew_grades")
        if ledger is None:
            loop = asyncio.get_running_loop()
            ledger = await loop.run_in_executor(
                None, crew_check.load_ledger, paths.CREW_GRADES_PATH)
            self._crew_grades = ledger
        return ledger

    async def _crew_record_filed(self, card_id: str) -> None:
        """Enter the card a Crew run just filed (loop), save on the executor."""
        ledger = await self._crew_ledger()
        day = maintenance.card_day(self._maintenance_runs, "crew",
                                   self._maintenance_now(),
                                   self.maintenance_hour)
        self._crew_grades = crew_check.record_filed(ledger, card_id, day)
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None, crew_check.save_ledger, paths.CREW_GRADES_PATH,
            self._crew_grades)

    async def _maintenance_prepare(self, chore, root: str, label: str,
                                   day: str) -> tuple:
        """`(ok, detail)` for a chore that prepares input. Called under
        `_dispatch_lock` before the day mark; a raise is the caller's to
        settle."""
        if chore.id == "crew":
            return await self._crew_prepare(root, label, day)
        return True, ""

    async def _crew_prepare(self, root: str, label: str, day: str) -> tuple:
        """Read the board for yesterday's finished runs, then do everything
        that blocks in **one** executor hop (`crew_check.prepare_folder`)."""
        loop = asyncio.get_running_loop()
        since, until = crew_check.window(day, self.maintenance_hour)
        rows = await self._board_call(
            "finished_runs_between", since, until, label)
        if rows is None:
            # No board is open: nothing to grade, and nothing to settle
            # (an unreadable card is never read as a deleted one).
            return False, maintenance.NO_RUNS_LINE
        ledger = await self._crew_ledger()
        cards = await self._board_call("cards") or []
        open_titles = [str(c.get("title") or "") for c in cards
                       if str(c.get("title") or "").startswith("Crew:")
                       and c.get("column_name") != "done"]
        cards_by_id = {}
        for entry in ledger.get("filed", []):
            if entry.get("state") == "open":
                cid = entry["card_id"]
                cards_by_id[cid] = await self._board_call("get", cid)
        home = str(Path.home())
        ok, detail, counts = await loop.run_in_executor(
            None, lambda: crew_check.prepare_folder(
                root, day, rows, self._claude_transcript,
                paths.CREW_GRADES_PATH, cards_by_id, home, time.time(),
                open_titles=open_titles))
        self._crew_grades = await loop.run_in_executor(
            None, crew_check.load_ledger, paths.CREW_GRADES_PATH)
        self._crew_count(lambda: self.analytics().track(
            "crew_check_prepared", {
                "outcome": "prepared" if ok else "no_runs",
                "available": int(counts["available"]),
                "sampled": int(counts["sampled"]),
                "truncated": int(counts["truncated"])}))
        for night in counts["ingested"]:
            self._crew_count(lambda night=night: self.analytics().track(
                "crew_grades_recorded", {
                    k: night[k] for k in (
                        "runs", "pass_efficiency", "pass_tests",
                        "pass_verbosity", "pass_procedure", "groups",
                        "dropped", "card_filed")}))
        for item in counts["settled"]:
            self._crew_count(lambda item=item: self.analytics().track(
                "crew_card_settled", {
                    "state": item["state"], "days": int(item["days"])}))
        return ok, detail
