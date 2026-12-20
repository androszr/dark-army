"""Split traffic's daemon half (`docs/local-model.md`, *Split traffic*).

`LocalSplitMixin` sits on `BobDaemon` beside `LocalModelMixin`. Its rules:

* **Off is off.** With the mode `off` (the default) no listener exists and no
  launch argv changes.
* **The proxy starts only when the mode is first not `off`**, on the loop
  (`off` never starts one) and, once started, **stays until daemon shutdown**:
  switching to `off` gives new starts no split lead but keeps serving running
  sessions, whose port another local process could otherwise bind. Applied
  when the preference changes (`set_local_split` is safe from any
  thread and schedules it); a port that is taken is logged and reads as
  `proxy: down`, never a retry loop.
* **Launch seams read memory only.** `_split_wrap` leads a Claude argv with the
  split environment only while the proxy is listening and Ollama's last
  reading lists the model; otherwise the start goes out unchanged, with one
  log line saying why.
* **Never raises into a caller.**
"""

import asyncio
import logging

from . import dispatch
from . import local_models
from . import split_proxy

logger = logging.getLogger(__name__)


class LocalSplitMixin:
    # --- the settings the menu bar pushes -------------------------------

    def set_local_split(self, mode, model="") -> None:
        """The mode and the model pick (`""` is the default). Whole-attribute
        swaps with no wait; the proxy is started or stopped on the loop. A bad
        shape reads as `off` / the default."""
        before = self.__dict__.get("_split_mode")
        self._split_mode = split_proxy.valid_mode(mode)
        if before is not None and before != self._split_mode:
            try:
                self._log_event("local_split_changed",
                                detail={"mode": self._split_mode})
            except Exception:
                logger.debug("could not log a split change", exc_info=True)
        text = str(model or "")
        self._split_choice = (
            text if local_models.LOCAL_TAG_RE.fullmatch(text) else "")
        loop = self.__dict__.get("_loop")
        if loop is None or loop.is_closed():
            return  # `run` applies it once the loop is up
        try:
            asyncio.run_coroutine_threadsafe(self._split_apply(), loop)
        except Exception:
            logger.debug("could not schedule the split proxy", exc_info=True)

    def _split_mode_now(self) -> str:
        return split_proxy.valid_mode(self.__dict__.get("_split_mode"))

    def _split_model_now(self) -> str:
        """The model the split runs on: the person's pick when Ollama lists
        it, else `DEFAULT_SPLIT_MODEL` when listed, else the first listed
        tag; `""` while nothing is known. Tags remembered from an earlier
        reading count while Ollama is quit, so a running session keeps its
        route."""
        tags = self._local_choice_tags()
        choice = self.__dict__.get("_split_choice") or ""
        if choice and choice in tags:
            return choice
        if split_proxy.DEFAULT_SPLIT_MODEL in tags:
            return split_proxy.DEFAULT_SPLIT_MODEL
        return tags[0] if tags else ""

    # --- the proxy ----------------------------------------------------------

    async def _split_apply(self) -> None:
        """Bring the listener in line with the mode. On the loop."""
        try:
            proxy = self.__dict__.get("_split_proxy")
            if self._split_mode_now() == "off":
                # Never stopped on `off`: running split sessions keep their
                # `ANTHROPIC_BASE_URL`, and a freed port could be bound by
                # another local process to collect their bearers. It is
                # stopped at shutdown only; new starts get no split lead.
                pass
            else:
                if proxy is None:
                    proxy = split_proxy.SplitProxy(
                        self._split_model_now,
                        get_known=self._local_choice_tags)
                    self._split_proxy = proxy
                if not proxy.serving:
                    await proxy.start()
        except Exception:
            logger.warning("split proxy could not be applied", exc_info=True)
        publish = getattr(self, "_publish_board", None)
        if publish is not None:
            try:
                await publish()
            except Exception:
                logger.debug("could not republish after the split change",
                             exc_info=True)

    async def _split_stop(self) -> None:
        proxy = self.__dict__.get("_split_proxy")
        self._split_proxy = None
        if proxy is not None:
            await proxy.stop()

    def _split_proxy_state(self) -> str:
        """`off` / `up` / `down` / `lingering`: down is a mode that is on with
        no listener; lingering is a mode switched off whose listener still
        serves the sessions started before."""
        proxy = self.__dict__.get("_split_proxy")
        serving = proxy is not None and proxy.serving
        if self._split_mode_now() == "off":
            return "lingering" if serving else "off"
        return "up" if serving else "down"

    # --- what the launch seams read ---------------------------------------

    def _split_wrap(self, argv: list) -> list:
        """A Claude argv led by the split environment when the mode is on, the
        proxy is listening and Ollama lists the model; else `argv` unchanged
        (everything on Anthropic), one log line naming why. Memory only."""
        mode = self._split_mode_now()
        if mode == "off":
            return argv
        if self._split_proxy_state() != "up":
            logger.info("split traffic skipped: the proxy is not listening")
            return argv
        model = self._split_model_now()
        if not model or model not in self._local_tags():
            logger.info("split traffic skipped: Ollama does not list the model")
            return argv
        return dispatch.split_argv(argv, mode, model)

    # --- the section --------------------------------------------------------

    def local_split_snapshot(self) -> dict:
        """The `local_split` section of `/api/state`. On the loop; memory
        only. Holds no URL, path or key."""
        mode = self._split_mode_now()
        proxy = self._split_proxy_state()
        model = self._split_model_now()
        up = model in self._local_tags() if model else False
        if mode == "off":
            headline = ("Everything new goes to Anthropic; the proxy still "
                        "serves sessions started before" if proxy == "lingering"
                        else "Everything goes to Anthropic")
        elif proxy != "up":
            headline = "The split proxy is not listening, so sessions use Anthropic only"
        elif not up:
            headline = "Ollama is not serving the model, so new sessions use Anthropic only"
        elif mode == "background":
            headline = f"Quick background turns run on {model}"
        else:
            headline = f"Background turns and helpers run on {model}"
        return {"mode": mode, "model": model,
                "choice": self.__dict__.get("_split_choice") or "",
                "proxy": proxy, "headline": headline}
