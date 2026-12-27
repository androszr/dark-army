"""The factory watch and the line to the Delivery Agent.

`FactoryMixin` is inherited by `BobDaemon`. Once a minute it reads how work
flows (`factory_flow.py`: the test line's record, the board, what waits for a
restart), publishes the `factory` section when a drawn line changed, and tells
somebody once a step has stayed the worst one. Reading costs no agent anything.

It types into one terminal only: the Delivery Agent's own, through the hand-off
path the Chief Agent's messages take (`_delegate_send`), so its report comes
back to him. With no Delivery Agent open the line goes to the Chief Agent. It
opens no session (`docs/delivery-lead.md`).
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import re
import time

from . import (board_queue, delivery, dispatch, factory_fix as ff,
               factory_flow as flow, merges, paths)

logger = logging.getLogger("dark-army.factory")

TICK_SECONDS = 60.0
#: How often what waits for a restart is read (it runs git).
RESTART_EVERY = 600.0
MAX_RECORD_BYTES = 4_000_000
#: From this local hour on, once a day, the report is asked for.
DAILY_HOUR = 17
MAX_LINES = 10
RUNS_PATH = paths.STATE_DIR / "suite-runs.jsonl"
LINE_FOLDER = paths.STATE_DIR / "heavy-suite.lock.queue"

#: Keys that move or interrupt and never leave words: Ctrl-C, Escape, arrows
#: and the emulator's own reports. A bracketed paste is words.
_CONTROL_KEYS = re.compile(
    rb"(?:\x03|\x1b\[(?!200~)[0-9;?<>=]*[ -/]*[@-~]|\x1bO[@-~]|\x1b)+")


def waiting_now(folder, now: float):
    """How long each run in the test line has stood there, from its ticket's
    name (`<order><nanoseconds>-<pid>`). A ticket whose program has gone does
    not count. None when the folder cannot be read. Blocking."""
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        return []
    except OSError:
        return None
    out = []
    for name in names:
        found = re.search(r"(\d{20})-(\d+)$", name)
        if not found or name.startswith("."):
            continue
        try:
            os.kill(int(found.group(2)), 0)
        except ProcessLookupError:
            continue
        except (OSError, OverflowError):
            pass
        out.append(max(0.0, now - int(found.group(1)) / 1e9))
    return out


class FactoryMixin:
    """Mixed into `BobDaemon`; everything runs on the loop but the reads."""

    _factory_section: dict = {}
    _factory_runs: tuple = (None, None)
    #: False from the record's read until what a restart cut off is settled.
    _factory_settled: bool = True

    # -- the snapshot ---------------------------------------------------------

    def factory_snapshot(self) -> dict:
        """The `factory` section. `available` is stated, never inferred."""
        section = self._factory_section
        return dict(section) if section else {
            "available": False, "open": False, "landing": False,
            "stations": [], "fixes": []}

    def _factory_state(self) -> dict:
        state = self.__dict__.get("_factory")
        if state is None:
            state = self.__dict__["_factory"] = ff.read_file(None)
        return state

    # -- the reads --------------------------------------------------------------

    def _factory_read_sync(self, now: float) -> tuple:
        """`(runs or None, waiting or None)`. The record is parsed again only
        when it changed. Executor."""
        try:
            info = os.stat(RUNS_PATH)
            stamp = (info.st_mtime_ns, info.st_size)
            if self._factory_runs[0] != stamp:
                with open(RUNS_PATH, "rb") as handle:
                    if info.st_size > MAX_RECORD_BYTES:
                        handle.seek(info.st_size - MAX_RECORD_BYTES)
                    text = handle.read(MAX_RECORD_BYTES)
                self._factory_runs = (
                    stamp, flow.parse_runs(text.decode("utf-8", "replace")))
            runs = self._factory_runs[1]
        except OSError:
            runs = None
        return runs, waiting_now(LINE_FOLDER, now)

    async def _factory_readings(self, now: float) -> tuple:
        """`(readings, usual)` for Dark Army's own checkout."""
        from .daemon_board import _find_own_checkout
        loop = asyncio.get_running_loop()
        runs, waiting = await loop.run_in_executor(
            None, self._factory_read_sync, now)
        root = await loop.run_in_executor(None, _find_own_checkout)
        root = dispatch.normalise_root(str(root)) if root else ""
        cards = await self._board_call("cards") \
            if root and self._board is not None else None
        readings = {key: flow.missing() for key, _label in flow.STATIONS}
        if cards is not None:
            waits = flow.card_waits(
                [c for c in cards if dispatch.normalise_root(
                    str(c.get("root") or "")) == root], now)
            readings.update({k: flow.reading(w) for k, w in waits.items()})
        readings["tests"] = flow.tests_reading(runs, waiting, now)
        readings["restart"] = await self._factory_restart_reading(now)
        history = self._factory_state()["history"]
        usual = {k: flow.usual_of(history, k, now) for k in flow.CANDIDATES}
        usual["tests"] = flow.tests_usual(runs, now)
        self._factory_last = (readings, usual, runs or [])
        return readings, usual

    async def _factory_restart_reading(self, now: float) -> dict:
        at, waits = self.__dict__.get("_factory_restart") or (0.0, None)
        if now - at >= RESTART_EVERY:
            waits = None
            try:
                facts = await self._standing_facts()
                self._factory_unlive = (now, frozenset(
                    c.get("sha", "") for c in facts["changes"])
                    if facts.get("known") else None)
                if facts.get("known"):
                    waits = [c["at"] for c in facts["changes"] if c["at"] > 0]
            except Exception:
                logger.debug("could not read what waits for a restart",
                             exc_info=True)
            self._factory_restart = (now, waits)
        return flow.missing() if waits is None \
            else flow.reading([now - a for a in waits])

    # -- the watch ----------------------------------------------------------------

    async def _factory_watch(self) -> None:
        """One look a minute; a raise is logged and the next look comes."""
        while self._running:
            try:
                await self._factory_look(time.time())
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("the factory watch failed", exc_info=True)
            await asyncio.sleep(TICK_SECONDS)

    async def _factory_look(self, now: float) -> None:
        state = self._factory_state()
        if self.factory_fixes_enabled and not state["first_on"]:
            # The two weeks in which the person says yes start here, once.
            state["first_on"] = now
            await self._factory_save()
        readings, usual = await self._factory_readings(now)
        worst = flow.bottleneck(readings, usual)
        before = state["history"]
        state["history"] = flow.add_history(before, readings, now)
        if len(state["history"]) != len(before):
            await self._factory_save()
        seen, due = flow.watch(self.__dict__.get("_factory_seen") or {},
                               worst, now)
        self._factory_seen = seen
        if due:
            if not self._factory_tell(due, readings[due], usual.get(due)):
                # Nobody was there to hear it: said once somebody is.
                seen["told"].pop(due, None)
        if self._factory_settled:
            await self._fix_tick(now)
        await self._factory_daily(readings, worst, now)
        self._factory_publish(readings, worst)
        await self._flush_factory()

    def _factory_publish(self, readings=None, worst: str = "") -> None:
        """Compose the section; a board push only when a drawn line moved."""
        if readings is None:
            readings = (self.__dict__.get("_factory_last") or ({},))[0]
            worst = (self.__dict__.get("_factory_seen") or {}).get("worst", "")
        section = flow.section(
            readings, worst, ff.shown(list(self._factory_state()[
                "fixes"].values())), landing=self._fix_switched_on(),
            open_=bool(self._delegate_pool(delivery.TARGET)))
        if section != self._factory_section:
            self._factory_section = section
            self._notify_board()

    def _factory_tell(self, station: str, got: dict, usual) -> bool:
        """Whether anybody was told."""
        line = flow.told_line(station, got, usual)
        if self._delegate_pool(delivery.TARGET):
            self._delivery_say(delivery.bottleneck_text(line))
        elif self._chief_session_id():
            self._chief_note(f"\u26a0 {line} The Delivery Agent is not open; "
                             "hand it this with dark_army_delegate, target "
                             "delivery.")
            self._chief_nudge()
        else:
            return False
        try:
            self.track_event("factory_bottleneck_found", {
                "station": station,
                "minutes": int(got.get("typical", 0) // 60)})
        except Exception:
            logger.debug("could not count a bottleneck", exc_info=True)
        return True

    async def _factory_daily(self, readings: dict, worst: str,
                             now: float) -> None:
        """Once a local day, after `DAILY_HOUR`, while it is open and the day
        had any work in it."""
        state, local = self._factory_state(), time.localtime(now)
        today = time.strftime("%Y-%m-%d", local)
        if local.tm_hour < DAILY_HOUR or state["daily"] == today \
                or not self._delegate_pool(delivery.TARGET):
            return
        runs = flow.runs_between(self._factory_last[2], now - flow.DAY, now)
        cards = await self._board_call("cards") or []
        landed = sum(1 for c in cards
                     if now - flow._num(c.get("done_at")) < flow.DAY
                     and not board_queue.merge_pending(c))
        state["daily"] = today
        await self._factory_save()
        if not runs and not landed:
            return
        lines = "; ".join(f"{label}: {flow.station_line(key, readings[key])}"
                          for key, label in flow.STATIONS)
        self._delivery_say(delivery.daily_text(
            f"{landed} cards finished and {len(runs)} test turns in 24 hours. "
            f"{lines}. Worst: {flow.LABELS.get(worst, 'none')}."))

    # -- saying something to it -----------------------------------------------------

    def _delivery_say(self, text: str) -> None:
        """Queue one line of Dark Army's own; `_flush_factory` types it once
        the tab is free. The oldest leaves past `MAX_LINES`."""
        lines = self.__dict__.setdefault("_delivery_lines", [])
        if text not in lines:
            lines.append(text)
            del lines[:-MAX_LINES]

    async def _flush_factory(self) -> None:
        lines = self.__dict__.get("_delivery_lines") or []
        if not lines or self.__dict__.get("_delivery_saying"):
            return
        entry = next(iter(self._delegate_pool(delivery.TARGET)), None)
        if entry is None or not self._delegate_free(entry, addressed=True):
            return
        self._delivery_saying = True
        try:
            text = lines[0][:self.MAX_REPLY_CHARS]
            bob = self._chief_session_id()
            if bob:
                ok, detail = await self._delegate_send(
                    bob, entry["session_id"], delivery.TARGET, text,
                    entry["label"], kind="handoff", cards=[])
            else:
                # Nobody to report to: said, and read in its own conversation.
                ok, detail = await self._lead_line(
                    entry["session_id"], text), "not typed"
            if ok:
                if lines and lines[0][:self.MAX_REPLY_CHARS] == text:
                    lines.pop(0)
            else:
                logger.info("a line for the Delivery Agent waits (%s)", detail)
        finally:
            self._delivery_saying = False

    # -- it is read, not written to -----------------------------------------------

    def delivery_reply_refusal(self, session_id: str) -> str:
        """Why the person's words may not go to this session, or `""`."""
        return (delivery.READ_ONLY_REFUSAL
                if self._is_delivery_session(session_id) else "")

    def _delivery_typing_refusal(self, handle: str, data) -> str:
        """The same for keys in its terminal. A permission prompt, or a
        terminal still on its folder-trust question (no hook has named a
        session there), is the person's to answer; Ctrl-C, Escape and arrows
        always pass."""
        entry = next((e for e in self._mission_extras() if e.get("delivery")
                      and str(e.get("handle") or "") == handle), None)
        if entry is None:
            return ""
        sids = {str(getattr(self._pty.get(handle), "session_id", "") or ""),
                str(entry.get("session_id") or "")} - {""}
        if not sids & set(self._session_states) \
                or sids & set(self._prompts_by_session()):
            return ""
        blob = data if isinstance(data, (bytes, bytearray)) \
            else str(data).encode("utf-8", "replace")
        return "" if _CONTROL_KEYS.fullmatch(bytes(blob)) \
            else delivery.READ_ONLY_REFUSAL

    # -- the record --------------------------------------------------------------

    async def _factory_save(self) -> None:
        data = ff.dump_file(self._factory_state())
        try:
            await asyncio.get_running_loop().run_in_executor(
                None, functools.partial(paths.atomic_write_json,
                                        paths.FACTORY_FIXES_PATH, data))
        except Exception:
            logger.warning("could not save the factory record", exc_info=True)

    @staticmethod
    def _factory_load_sync():
        try:
            with open(paths.FACTORY_FIXES_PATH, "rb") as handle:
                return json.loads(handle.read(4_000_000).decode("utf-8"))
        except (OSError, ValueError, RecursionError):
            return None

    async def _factory_load(self) -> None:
        """Read the record before anything can save over it. No fix moves
        until `_factory_restore` has settled the open ones."""
        self.__dict__["_factory"] = ff.read_file(
            await asyncio.get_running_loop().run_in_executor(
                None, self._factory_load_sync))
        self._factory_settled = False

    async def _factory_restore(self) -> None:
        """Settle what a restart cut off, before the first snapshot."""
        if self.__dict__.get("_factory") is None:
            await self._factory_load()
        for rec in list(self._factory_state()["fixes"].values()):
            if rec["stage"] in ff.OPEN_STAGES or rec["taking_back"]:
                try:
                    await self._fix_settle(rec["id"])
                except Exception:
                    logger.warning("%s not settled", rec["id"], exc_info=True)
        self._factory_settled = True


def carry_words(refusal: str) -> str:
    """Whether a refused move was about somebody's unsaved edits."""
    head = merges.OVERLAP_REFUSAL.split("{0}")[0]
    return "unsaved" if refusal.startswith(head) else "conflict"
