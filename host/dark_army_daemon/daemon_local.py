"""The local model's daemon verbs (`docs/local-model.md`).

`LocalModelMixin` sits on `BobDaemon` the way `daemon_handoff.HandoffMixin`
does, so `daemon.py` grows only the call sites. Four rules hold throughout:

* **Ollama is asked on the snapshot executor, never on the loop.**
  `_local_refresh` is memoised for `local_models.PROBE_INTERVAL_SECONDS` on
  both clocks (`_vitals_refresh`'s shape: the memo is rebound whole, a raising
  probe keeps the last reading); the loop reads copies.
* **Launch seams read memory only.** `_local_tags()` is the last reading's
  tool-capable tags, `[]` while Ollama is down, which is what makes `guard`
  refuse a local card in words.
* **The ledger is written when `observe` says it changed**, on the executor.
* **Never raises into a caller.** A broken ledger or probe reads as empty.
"""

import asyncio
import logging
import threading
import time
from typing import Optional

from . import dispatch
from . import local_models
from . import local_usage
from . import paths

logger = logging.getLogger(__name__)


class LocalModelMixin:
    def _local_lock(self):
        """The one lock over every read-modify-write of the ledger: the
        executor (`_observe_local_usage`, `_local_refresh`) and the loop
        (`_record_local_helper`, the speed test) both write it. Re-entrant,
        never held across network I/O or an await."""
        lock = self.__dict__.get("_local_usage_lock")
        if lock is None:
            lock = self.__dict__.setdefault("_local_usage_lock",
                                            threading.RLock())
        return lock

    # --- Ollama's state ---------------------------------------------------

    def _local_ledger_path(self):
        return self.__dict__.get("_local_usage_path") or paths.LOCAL_USAGE_PATH

    def _local_ledger(self) -> dict:
        """The in-memory ledger, loaded from disk the first time it is asked
        for on the executor. A test that set `_local_usage` is never read
        over."""
        state = self.__dict__.get("_local_usage")
        if state is None:
            state = local_usage.load(self._local_ledger_path())
            self._local_usage = state
        return state

    def _local_refresh(self) -> dict:
        """Ollama's reading, re-probed at most once per
        `PROBE_INTERVAL_SECONDS`. Executor only: `probe` makes up to three
        short HTTP requests. Never raises."""
        cache = self.__dict__.get("_local_reading")
        at = self.__dict__.get("_local_reading_at")
        wall_at = self.__dict__.get("_local_reading_wall")
        now = time.monotonic()
        wall = time.time()
        interval = local_models.PROBE_INTERVAL_SECONDS
        if (cache is not None and at is not None and wall_at is not None
                and 0 <= now - at < interval and 0 <= wall - wall_at < interval):
            return cache
        try:
            reading = local_models.probe()
        except Exception:
            logger.debug("local model probe failed", exc_info=True)
            return cache if cache is not None else local_models.unavailable()
        before = self._local_choice_tags()
        self._local_reading = reading
        self._local_reading_at = now
        self._local_reading_wall = wall
        try:
            names = [m["name"] for m in reading.get("models") or []]
            with self._local_lock():
                state = self._local_ledger()
                remembered = local_usage.remember_models(state, names)
                moved = (remembered is not state
                         and remembered["known_models"]
                         != state.get("known_models"))
                if moved:
                    self._local_usage = remembered
                self._local_known = list(self._local_usage.get("known_models")
                                         or [])
            if moved:
                self._local_save()
        except Exception:
            logger.debug("local model ledger failed", exc_info=True)
        if self._local_choice_tags() != before:
            self._local_publish_soon()
        return reading

    def _local_publish_soon(self) -> None:
        """The board's model list moved: republish it. Safe from the
        executor; a daemon with no loop yet (a test) does nothing."""
        loop = self.__dict__.get("_loop")
        publish = getattr(self, "_publish_board", None)
        if loop is None or publish is None or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(publish(), loop)
        except Exception:
            logger.debug("could not republish the board", exc_info=True)

    def _local_save(self) -> None:
        # The disk write holds only its own lock, never the ledger's: the
        # snapshot is taken after that lock is won, so a later save always
        # writes a state at least as new as an earlier one's. The ledger is
        # replaced, never mutated, so the reference is a stable snapshot.
        try:
            save_lock = self.__dict__.get("_local_save_lock")
            if save_lock is None:
                save_lock = self.__dict__.setdefault(
                    "_local_save_lock", threading.Lock())
            with save_lock:
                with self._local_lock():
                    snapshot = (self.__dict__.get("_local_usage")
                                or local_usage.empty())
                local_usage.save(self._local_ledger_path(), snapshot)
        except Exception:
            logger.debug("could not save the local-usage ledger",
                         exc_info=True)

    def _local_reading_now(self) -> dict:
        reading = self.__dict__.get("_local_reading")
        return reading if isinstance(reading, dict) else local_models.unavailable()

    def _local_tags(self) -> list:
        """The tool-capable tags Ollama reported at the last reading, `[]`
        while it is down. What `dispatch.guard` accepts. Memory only."""
        reading = self._local_reading_now()
        if not reading.get("up"):
            return []
        return [m["name"] for m in reading.get("models") or []]

    def _local_choice_tags(self) -> list:
        """The tags the choosers list: what Ollama reports while it is up and
        has models, else the last list remembered, so a choice stays listed
        while Ollama is quit and after a restart."""
        tags = self._local_tags()
        if tags:
            return tags
        return list(self.__dict__.get("_local_known") or [])

    # --- the catalogue the pickers read -------------------------------------

    def _model_catalogue(self) -> dict:
        """`dispatch.MODELS` plus each local choice, then each model router
        choice, appended to `claude`."""
        models = {t: list(m) for t, m in dispatch.MODELS.items()}
        choices = [dispatch.LOCAL_PREFIX + t for t in self._local_choice_tags()]
        choices += [dispatch.ROUTER_PREFIX + n for n in self._router_choices()]
        if choices:
            models["claude"] = models.get("claude", []) + choices
        return models

    def _effort_catalogue(self) -> dict:
        """`dispatch.effort_catalogue()` plus `[]` per local choice."""
        efforts = dispatch.effort_catalogue()
        for tag in self._local_choice_tags():
            efforts.setdefault("claude", {})[dispatch.LOCAL_PREFIX + tag] = []
        for name in self._router_choices():
            efforts.setdefault("claude", {})[dispatch.ROUTER_PREFIX + name] = []
        return efforts

    # --- the section ---------------------------------------------------------

    def local_model_snapshot(self) -> dict:
        """The `local_model` section of `/api/state`. On the loop; copies of
        the executor's memos, never a wait on Ollama."""
        state = self.__dict__.get("_local_usage") or local_usage.empty()
        speed = dict(state.get("speed_test") or {})
        if self.__dict__.get("_local_speed_running"):
            speed["running"] = True
        now = time.time()
        figures = local_usage.figures(state, None, now)
        return local_models.compose_section(
            self._local_reading_now(), figures, speed,
            self._local_choice_tags(), now)

    # --- the ledger -----------------------------------------------------------

    def _observe_local_usage(self, snapshot: dict) -> None:
        """Fold this pass's live local rows into the ledger and log the runs
        that ended. Executor only (a file write when it changed)."""
        rows = []
        try:
            mission_local = {
                str(e.get("session_id") or "")
                for e in list((self.__dict__.get("_mission") or {}).get(
                    "extras") or [])
                if isinstance(e, dict) and e.get("local_model")}
            mission_local.discard("")
        except Exception:
            mission_local = set()
        for category, entries in (snapshot or {}).items():
            if category == "abandoned":
                continue
            for entry in entries or []:
                # `_enrich_agent_stubs` promotes a live-but-quiet row into
                # `finished` with `alive=True`: still live. Only a real
                # tombstone (not alive) is skipped.
                if (category == "finished" and isinstance(entry, dict)
                        and entry.get("alive") is not True):
                    continue
                if isinstance(entry, dict) and entry.get("local_model"):
                    rows.append({
                        "session_id": entry.get("session_id") or "",
                        "local_model": entry.get("local_model"),
                        "stop_failures": entry.get("stop_failures") or 0,
                        "metrics": entry.get("metrics") or {},
                        "mission": (entry.get("session_id")
                                    in mission_local)})
        self._live_local_rows = rows
        with self._local_lock():
            state = self._local_ledger()
            idle = not rows and not any(e.get("status") == "live"
                                        for e in state.get("entries") or [])
        if idle:
            return
        try:
            cards = self._card_ids_by_session()
        except Exception:
            cards = {}
        with self._local_lock():
            state = self._local_ledger()
            new, ended, changed = local_usage.observe(
                state, rows, time.time(), card_by_sid=cards)
            self._local_usage = new
        if changed:
            self._local_save()
        for entry in ended:
            speed = 0
            if entry.get("api_ms"):
                speed = int(round(entry.get("output_tokens", 0)
                                  / (entry["api_ms"] / 1000.0)))
            self._log_event(
                "local_run_ended", session_id=entry.get("id") or "",
                detail={"status": entry.get("status"),
                        "kind": entry.get("kind") or "other",
                        "duration_seconds": int(
                            (entry.get("wall_ms") or 0) / 1000),
                        "tokens_k": int((entry.get("input_tokens", 0)
                                         + entry.get("output_tokens", 0))
                                        / 1000),
                        "tok_s": speed})

    def _local_line_for_card(self, card_id: str) -> str:
        """The card's one line about a local run, `""` when it had none."""
        state = self.__dict__.get("_local_usage")
        if not state:
            return ""
        return local_usage.card_line(
            local_usage.latest_for_card(state, card_id))

    # --- the helpers ----------------------------------------------------------

    def set_helpers_local_model(self, value) -> None:
        """Dark Army's own small helpers run on the local model (`""` is
        Claude). A whole attribute swap, no wait; a bad shape reads as Claude."""
        self._helpers_local_choice = (
            str(value or "") if dispatch.local_tag(value) else "")

    # --- Mission Control's extra conversations ------------------------------

    def set_mission_local_enabled(self, value) -> None:
        """Comm's + may offer the local model. A whole attribute swap."""
        self._mission_local_enabled = bool(value)

    def set_mission_local_model(self, value) -> None:
        """The person's chosen model for Support Control (`""` is the
        suggestion): `local:<tag>` (Ollama) or `router:<name>` (the model
        router). A bad shape reads as unpicked."""
        self._mission_local_choice = (
            str(value or "") if (dispatch.local_tag(value)
                                 or dispatch.router_name(value)) else "")

    def _mission_router_choice(self) -> str:
        """The router name Support Control runs on, `""` unless the choice is
        `router:<name>` and the router currently lists that name."""
        name = dispatch.router_name(
            str(self.__dict__.get("_mission_local_choice") or ""))
        return name if name and name in self._router_choices() else ""

    def _mission_local_offer(self) -> dict:
        """The + choice, composed once for both clients. Loop, memory only.
        A listed router choice replaces the Ollama model (`router` true)."""
        choice = dispatch.local_tag(
            str(self.__dict__.get("_mission_local_choice") or ""))
        offer = local_models.mission_offer(
            self.__dict__.get("_mission_local_enabled", False),
            self._local_tags(), self._local_choice_tags(), choice)
        name = self._mission_router_choice()
        if name:
            offer.update({"model": name, "label": f"Router \u00b7 {name}",
                          "router": True})
        return offer

    def _helper_local_tag(self) -> str:
        """The tag a helper runs on right now, `""` for Claude: the Settings
        choice, but only while Ollama's last reading is up and lists it, so
        quitting Ollama sends the helpers back to Claude on their own. One
        log line per change of reason."""
        choice = str(self.__dict__.get("_helpers_local_choice") or "")
        tag = dispatch.local_tag(choice)
        if not tag:
            return ""
        up = tag in self._local_tags()
        reason = "" if up else "ollama is not serving it"
        if reason != self.__dict__.get("_helpers_local_reason"):
            self._helpers_local_reason = reason
            if reason:
                logger.info("helpers use Claude: %s", reason)
        return tag if up else ""

    def _helper_launch(self, helper: str, argv: list, timeout: float):
        """`(argv, timeout, tag)` for one helper call: untouched with the tag
        `""` unless the Settings choice is live."""
        tag = self._helper_local_tag()
        if not tag:
            return list(argv), timeout, ""
        return (local_models.helper_argv(argv, tag),
                max(timeout, local_models.HELPER_TIMEOUT_SECONDS), tag)

    def _record_local_helper(self, helper: str, ok: bool, seconds: float,
                             tag: str) -> None:
        """Count one local helper call: number, time and success. Loop-side
        memory update; the write goes to the executor."""
        if not tag:
            return
        with self._local_lock():
            state = self.__dict__.get("_local_usage") or local_usage.empty()
            self._local_usage = local_usage.record_helper(
                state, helper, ok, seconds, tag, time.time())
        loop = self.__dict__.get("_loop")
        if loop is None:
            return
        try:
            loop.run_in_executor(None, self._local_save)
        except Exception:
            logger.debug("could not queue the ledger write", exc_info=True)

    # --- the speed test ---------------------------------------------------------

    async def run_local_speed_test(self) -> tuple:
        """Measure the model's speed and time to first word. `(ok, detail)`.
        Refused in words while Ollama is down, while a test is running or
        while a local session is working (it would measure the contention).
        Answers at once; the result lands in the ledger and rides the next
        `local_model` section."""
        if self.__dict__.get("_local_speed_running"):
            return False, "a speed test is already running"
        reading = self._local_reading_now()
        if not reading.get("up") or not self._local_tags():
            return False, ("Ollama is not running on this Mac, or has no "
                           "model to test.")
        if self.__dict__.get("_live_local_rows"):
            return False, ("a session on the local model is working right "
                           "now; test again when it is done")
        loaded = [m["name"] for m in reading.get("loaded") or []]
        tag = next((t for t in loaded if t in self._local_tags()),
                   self._local_tags()[0])
        self._local_speed_running = True
        loop = asyncio.get_running_loop()

        async def run() -> None:
            result = {"ok": False}
            try:
                result = await loop.run_in_executor(
                    None, local_models.speed_test, tag)
            except Exception:
                logger.debug("speed test failed", exc_info=True)
            finally:
                self._local_speed_running = False
            stored = {**result, "model": tag, "at": time.time()}
            with self._local_lock():
                state = self.__dict__.get("_local_usage") or local_usage.empty()
                self._local_usage = local_usage.with_speed_test(state, stored)
            await loop.run_in_executor(None, self._local_save)
            self._log_event(
                "local_speed_tested",
                detail={"status": "ok" if result.get("ok") else "failed",
                        "tok_s": int(result.get("tok_s") or 0),
                        "ttft_ms": int(result.get("ttft_ms") or 0)})
            try:
                self._schedule_agents_push()
            except Exception:
                logger.debug("could not push after the speed test",
                             exc_info=True)

        self._speed_task = asyncio.ensure_future(run())
        return True, "started"

    def _local_launch_refused(self, kind: str, tag: str) -> None:
        """Diary the refusal of a local start: `down` while Ollama is not
        up, `missing` while it is up and does not list the tag."""
        reason = "down" if not self._local_reading_now().get("up") else "missing"
        try:
            self._log_event("local_launch_refused",
                            detail={"reason": reason, "kind": kind})
        except Exception:
            logger.debug("could not log a local refusal", exc_info=True)
