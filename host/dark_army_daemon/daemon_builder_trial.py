"""The daemon's half of the own-terminal builder trial (`builder_trial.py`,
`docs/agents.md`): who is in it, the answer to a spawn, the half-hourly look
and the one result card.

Answering a hook types nothing, stops nothing and removes nothing.
"""

from __future__ import annotations

import asyncio
import copy
import functools
import json
import logging
import os
import threading
import time

from . import (builder_trial, card_source, enrollment, origin, paths,
               session_stats)

logger = logging.getLogger("dark-army")

LOOK_SECONDS = 1800
FIRST_LOOK_SECONDS = 60
CARD_TOKEN = "builder-trial-result-1"


def _read_state() -> dict:
    try:
        with open(paths.BUILDER_TRIAL_PATH, encoding="utf-8") as handle:
            return builder_trial.clean(json.load(handle))
    except (OSError, ValueError):
        return builder_trial.clean({})


def _rules(root: str) -> str:
    """Which review rules builds are checked under today."""
    checker = os.path.join(root, ".claude", "skills", "buildidea",
                           "promises.py")
    return "one" if os.path.isfile(checker) else "three"


class BuilderTrialMixin:
    #: The stored trial, read on first use.
    _builder_trial = None
    #: Saves are numbered so a slow earlier write never lands over a later one.
    _builder_trial_saved = 0
    _builder_trial_seq = 0
    _builder_trial_lock = threading.Lock()
    _builder_trial_cache = None

    def _builder_trial_state(self) -> dict:
        if self._builder_trial is None:
            self._builder_trial = _read_state()
        return self._builder_trial

    def _builder_trial_write(self, state: dict, seq: int) -> None:
        with self._builder_trial_lock:
            if seq <= self._builder_trial_saved:
                return
            try:
                paths.ensure_state_dir()
                paths.atomic_write_json(paths.BUILDER_TRIAL_PATH, state,
                                        mode=0o600, indent=2)
                self._builder_trial_saved = seq
            except OSError:
                logger.warning("could not save the builder trial",
                               exc_info=True)

    def _builder_trial_save(self) -> asyncio.Future:
        """Hand the trial as it stands to the executor. Loop."""
        self._builder_trial_seq += 1
        return asyncio.get_running_loop().run_in_executor(
            None, self._builder_trial_write,
            copy.deepcopy(self._builder_trial_state()),
            self._builder_trial_seq)

    def _builder_trial_origin(self, sid: str, home: str) -> str:
        """Who opened the session: its stamp, else the same `cli_name`
        recovery the rows use for a Team tab that lost it."""
        from .daemon import _origin_raw, _row_cwd

        by = self._session_origin_by(sid)
        if by:
            return by
        state = self._session_states.get(sid) or {}
        record = self._agent_records.get(sid)
        stub = {"provider": state.get("provider") or "claude",
                "cli_name": record.name if record else "",
                "cwd": _row_cwd(record.cwd if record else "",
                                state.get("cwd") or "")}
        return str(origin.parse(_origin_raw("", stub, home)).get("by") or "")

    def _builder_trial_spawn(self, msg: dict) -> dict:
        """The answer to a `builder_spawn`: `{"model": "opus"}`, or `{}` to
        leave it as written. Only a builder sent by the person's own terminal
        in Dark Army's own checkout is in the trial. Synchronous on in-memory
        state, so two spawns arriving together cannot take one turn."""
        home = enrollment.self_root()
        sid = str(msg.get("session_id") or "")
        if (not home
                or enrollment.normalise(self._enrolled_root(msg)) != home
                or sid not in self._session_states
                or self._builder_trial_origin(sid, home) not in ("", "adhoc")
                or sid in self._card_roles_by_session()):
            return {}
        folders = msg.get("folders")
        folders = [str(f)[:builder_trial.MAX_FOLDER_CHARS]
                   for f in folders[:8]] if isinstance(folders, list) else []
        now = time.time()
        before = self._builder_trial_state()
        state, model = builder_trial.assign(
            builder_trial.align(before, now, _rules(home)), now, sid,
            str(msg.get("tool_use_id") or "")[:builder_trial.MAX_ID_CHARS],
            folders)
        if state != before:
            self._builder_trial = state
            self._builder_trial_save()
        return {"model": model} if model else {}

    async def _builder_trial_keeper(self) -> None:
        """A look every half hour until the result card is filed."""
        loop = asyncio.get_running_loop()
        if not await loop.run_in_executor(None, enrollment.self_root):
            return
        held = await loop.run_in_executor(None, _read_state)
        if self._builder_trial is None:
            self._builder_trial = held
        wait = FIRST_LOOK_SECONDS
        while self._running:
            await asyncio.sleep(wait)
            wait = LOOK_SECONDS
            try:
                if await self._builder_trial_look():
                    return
            except Exception:
                logger.warning("the builder trial's look failed",
                               exc_info=True)

    async def _builder_trial_look(self) -> bool:
        """Follow the open builds, settle the trial when it is due and file
        its card. True once there is nothing left to do."""
        home = enrollment.self_root()
        if not home:
            return True
        now = time.time()
        before = self._builder_trial_state()
        self._builder_trial = builder_trial.align(before, now, _rules(home))
        if self._builder_trial is not before:
            await self._builder_trial_save()
        if self._builder_trial["state"] == "running":
            await self._builder_trial_follow(home, now)
            state = self._builder_trial
            answer = (builder_trial.verdict(state, now)
                      if state["state"] == "running" else None)
            if answer:
                self._builder_trial = dict(state, state=answer[0],
                                           reason=answer[1])
                # Settled on disk before the card: a restart files the card,
                # never a second trial.
                await self._builder_trial_save()
        state = self._builder_trial
        if state["state"] == "running":
            return False
        if not state["card_filed"]:
            await self._builder_trial_file_card(home)
        return self._builder_trial["card_filed"]

    async def _builder_trial_follow(self, home: str, now: float) -> None:
        from dark_army_menubar.hooks import SHUNT_REVIEWER_SUFFIXES

        if self._builder_trial_cache is None:
            self._builder_trial_cache = {}
        dirs = [session_stats.CLAUDE_PROJECTS_DIR,
                *self._account_dirs("projects")]
        history = getattr(self, "_history", None)
        seen = await asyncio.get_running_loop().run_in_executor(
            None, functools.partial(
                builder_trial.follow,
                copy.deepcopy(self._builder_trial["builds"]), now, dirs,
                SHUNT_REVIEWER_SUFFIXES, home,
                history.agent_costs if history is not None else None,
                self._builder_trial_cache))
        if not seen:
            return
        # Applied to the trial as it is now: a spawn may have joined or
        # restarted it while the look was reading.
        state = copy.deepcopy(self._builder_trial)
        for build in state["builds"]:
            found = seen.get(build["spawns"][0]) if build["spawns"] else None
            if found:
                build.update(found)
        self._builder_trial = state
        await self._builder_trial_save()

    async def _builder_trial_file_card(self, home: str) -> None:
        state = self._builder_trial
        title, summary, notes = builder_trial.words(state)
        async with self._board_write_lock:
            card, detail = await self.create_card({
                "title": title, "summary": summary, "prompt": notes,
                "column_name": "prep", "root": home,
                "project": os.path.basename(home), "kind": "",
                "author": card_source.AUTHOR_DARK_ARMY,
                "create_token": CARD_TOKEN,
            })
        if card is None:
            logger.warning("builder trial: result card refused: %s", detail)
            return
        self._builder_trial = dict(self._builder_trial, card_filed=True)
        await self._builder_trial_save()
        from .board import ALREADY_CREATED
        if detail == ALREADY_CREATED:
            return
        cheap = builder_trial.figures(state, "cheaper")
        dear = builder_trial.figures(state, "dearer")
        self.track_event("builder_trial_ended", {
            "outcome": state["state"], "reason": state["reason"],
            "builds": cheap["builds"] + dear["builds"],
            "landed_cheaper": cheap["landed"],
            "landed_dearer": dear["landed"],
            "stops_cheaper": cheap["stops"],
            "stops_dearer": dear["stops"],
        })
