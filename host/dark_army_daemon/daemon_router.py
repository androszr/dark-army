"""The model router's daemon half (`docs/local-model.md`, *The model router*).

`RouterModelMixin` sits on `BobDaemon` beside `LocalModelMixin`. Its rules:

* **The router is asked on the snapshot executor, never on the loop**, and
  **only while the person has switched it on**: with the switch off no probe
  is made at all. `_router_refresh` is memoised for
  `router_models.PROBE_INTERVAL_SECONDS` on both clocks and the reading is
  rebound whole; a raising probe keeps the last reading.
* **Launch seams read memory only.** `_router_choices_if_answering()` is `[]`
  unless the switch is on and the last reading answered, which is what makes
  `dispatch.guard` refuse a router card in words.
* **The client key is read on the executor and never stored on the daemon
  beyond the probe call**; it rides no snapshot, no log and no argv.
* **Never raises into a caller.**
"""

import asyncio
import json
import logging
import time

from . import dispatch
from . import paths
from . import router_models

logger = logging.getLogger(__name__)

#: How long a launch waits for its session's first status line to claim it.
ROUTER_CLAIM_SECONDS = 600.0
ROUTER_SIDS_CAP = 512


class RouterModelMixin:
    # --- the settings the menu bar pushes -------------------------------

    def set_model_router(self, enabled, models=None, key_set=None) -> None:
        """The Settings switch and the typed names, a whole-attribute swap
        with no wait (the menu bar's `set_helpers_local_model` precedent).
        A bad shape reads as off / no names."""
        typed = []
        if isinstance(models, (list, tuple)):
            for name in models:
                if router_models.valid_name(name) and name not in typed:
                    typed.append(name)
                if len(typed) >= router_models.MAX_MODELS:
                    break
        self._router_typed = typed
        self._router_enabled = bool(enabled) is True
        if key_set is not None:
            self._router_key_set = bool(key_set)
        # The next snapshot pass re-probes at once.
        self._router_reading_at = None
        self._router_publish_soon()

    # --- the reading ----------------------------------------------------

    def _router_on(self) -> bool:
        return bool(self.__dict__.get("_router_enabled"))

    def _router_read_key(self) -> str:
        """The client key out of the private settings file, `""` when there
        is none or it is not well formed. Executor only."""
        try:
            with open(paths.ROUTER_SETTINGS_PATH, "r", encoding="utf-8") as fh:
                body = json.load(fh)
            key = (body.get("env") or {}).get("ANTHROPIC_AUTH_TOKEN")
        except (OSError, ValueError, AttributeError):
            return ""
        return key if router_models.valid_key(key) else ""

    def _router_refresh(self) -> dict:
        """The router's reading, re-probed at most once per interval and
        only while switched on. Executor only. Never raises.
        The global-takeover check runs whatever the switch says."""
        self._router_takeover_refresh()
        if not self._router_on():
            if self.__dict__.get("_router_diaried_state") not in (None, "off"):
                self._router_diary_state()
            return self._router_reading_now()
        cache = self.__dict__.get("_router_reading")
        at = self.__dict__.get("_router_reading_at")
        wall_at = self.__dict__.get("_router_reading_wall")
        now = time.monotonic()
        wall = time.time()
        interval = router_models.PROBE_INTERVAL_SECONDS
        if (cache is not None and at is not None and wall_at is not None
                and 0 <= now - at < interval and 0 <= wall - wall_at < interval):
            return cache
        try:
            key = self._router_read_key()
            reading = router_models.probe(key=key)
            self._router_key_set = bool(key)
        except Exception:
            logger.debug("model router probe failed", exc_info=True)
            return cache if cache is not None else router_models.unavailable()
        before = (self._router_choices(), self._router_state())
        self._router_reading = reading
        self._router_reading_at = now
        self._router_reading_wall = wall
        after = (self._router_choices(), self._router_state())
        if after != before:
            self._router_publish_soon()
        self._router_diary_state()
        return reading

    def _router_takeover_refresh(self) -> list:
        """Whether a router has rewritten Claude Code's or Codex's own
        settings to send every session through it, re-read at most once per
        probe interval. Executor only. Never raises; a change is logged and
        republished."""
        at = self.__dict__.get("_router_takeover_at")
        now = time.monotonic()
        cached = self.__dict__.get("_router_takeover")
        if (cached is not None and at is not None
                and 0 <= now - at < router_models.PROBE_INTERVAL_SECONDS):
            return cached
        try:
            found = router_models.takeover()
        except Exception:
            logger.debug("router takeover check failed", exc_info=True)
            found = cached or []
        self._router_takeover_at = now
        # Both spawners read it: no ordinary start runs on a router that
        # took the agent's settings over (`dispatch.takeover_refusal`).
        dispatch.ROUTER_TAKEOVER = list(found)
        if found != (cached or []):
            self._router_takeover = found
            if found:
                logger.warning("Model router takeover: every %s session goes "
                               "through %s", " and ".join(found),
                               router_models.ROUTER_URL)
            elif cached:
                logger.info("Model router takeover cleared")
            self._router_publish_soon()
        else:
            self._router_takeover = found
        return found

    def _router_reading_now(self) -> dict:
        reading = self.__dict__.get("_router_reading")
        return reading if isinstance(reading, dict) else router_models.unavailable()

    def _router_state(self) -> str:
        return router_models.compose_section(
            self._router_on(), self._router_reading_now(),
            self.__dict__.get("_router_typed") or [],
            bool(self.__dict__.get("_router_key_set")))["state"]

    def _router_diary_state(self) -> None:
        """One `model_router_changed` line per change of state."""
        section = self.model_router_snapshot()
        if section["state"] == self.__dict__.get("_router_diaried_state"):
            return
        self._router_diaried_state = section["state"]
        try:
            self._log_event(
                "model_router_changed",
                detail={"state": section["state"],
                        "models": min(len(section["models"]),
                                      router_models.MAX_MODELS),
                        "source": section["source"]})
        except Exception:
            logger.debug("could not log a router change", exc_info=True)

    def _router_publish_soon(self) -> None:
        """The board's model list moved: republish it. Safe from any thread;
        a daemon with no loop yet (a test) does nothing."""
        loop = self.__dict__.get("_loop")
        publish = getattr(self, "_publish_board", None)
        if loop is None or publish is None or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(publish(), loop)
        except Exception:
            logger.debug("could not republish the board", exc_info=True)

    # --- what the launch seams read ---------------------------------------

    def _router_choices(self) -> list:
        """The names the choosers list: the listed names then the typed ones,
        `[]` while the switch is off. Memory only."""
        return router_models.choices(
            self._router_on(), self._router_reading_now(),
            self.__dict__.get("_router_typed") or [])

    def _router_answering(self) -> bool:
        reading = self._router_reading_now()
        return bool(self._router_on() and reading.get("up")
                    and not reading.get("needs_key"))

    def _router_choices_if_answering(self) -> list:
        """What `dispatch.guard` accepts: the choices while the router is on
        and answered at the last reading, else `[]`."""
        return self._router_choices() if self._router_answering() else []

    def _router_session_for(self, sid: str, model_id) -> bool:
        """Whether this status line is a session Dark Army launched through
        the router. Never by a name match alone: a Claude session whose model
        happens to share a name the router lists is not a router session.
        Sticky per session id (a router that goes down or relists changes
        nothing), and a first sight is claimed from a launch this daemon made
        a moment ago under that very name. Memory only; after a daemon
        restart a router session is not recognised (`docs/local-model.md`)."""
        sid = str(sid or "")
        if not sid:
            return False
        sids = self.__dict__.setdefault("_router_sids", set())
        if sid in sids:
            return True
        name = model_id if isinstance(model_id, str) else ""
        if not name:
            return False
        pending = self.__dict__.get("_router_pending") or []
        now = time.time()
        pending = [p for p in pending
                   if now - p[1] < ROUTER_CLAIM_SECONDS]
        for i, (pname, _at) in enumerate(pending):
            if pname == name:
                del pending[i]
                self._router_pending = pending
                sids.add(sid)
                return True
        self._router_pending = pending
        return False

    def _router_forget_session(self, sid: str) -> None:
        sids = self.__dict__.get("_router_sids")
        if sids:
            sids.discard(sid)

    # --- the section --------------------------------------------------------

    def model_router_snapshot(self) -> dict:
        """The `model_router` section of `/api/state`. On the loop; memory
        only, never a wait on the router."""
        return router_models.compose_section(
            self._router_on(), self._router_reading_now(),
            self.__dict__.get("_router_typed") or [],
            bool(self.__dict__.get("_router_key_set")),
            self.__dict__.get("_router_takeover") or [])

    # --- launches -----------------------------------------------------------

    def _router_launch_refused(self, kind: str) -> None:
        """Diary the refusal of a start through the router: `off`, `down`
        (not answering) or `missing` (answering, name not offered)."""
        if not self._router_on():
            reason = "off"
        elif not self._router_answering():
            reason = "down"
        else:
            reason = "missing"
        try:
            self._log_event("router_launch_refused",
                            detail={"reason": reason, "kind": kind})
        except Exception:
            logger.debug("could not log a router refusal", exc_info=True)

    def _router_launch_started(self, kind: str, name: str,
                               sid: str = "") -> None:
        """Remember a launch through the router so the session it produces is
        recognised: by its minted session id when known (a switch), else by a
        short-lived claim the first status line carrying that name takes up.
        Diary it."""
        launched = set(self.__dict__.get("_router_launched") or ())
        launched.add(str(name))
        self._router_launched = launched
        if sid:
            sids = self.__dict__.setdefault("_router_sids", set())
            if len(sids) >= ROUTER_SIDS_CAP:
                sids.clear()
            sids.add(str(sid))
        else:
            pending = list(self.__dict__.get("_router_pending") or [])
            pending.append((str(name), time.time()))
            self._router_pending = pending[-16:]
        try:
            self._log_event("router_launch_started", detail={"kind": kind})
        except Exception:
            logger.debug("could not log a router start", exc_info=True)
