"""The daemon's side of a terminal keeper stop.

One stop becomes one saved record (`broker_stop`), one diary line, one log
line and, when live terminals were cut off, one notice. Two ways in: the link
dropping while Dark Army runs (`_on_broker_stop`), and a stop found at the
next start (`_look_for_missed_stops` before the attach, `_report_missed_stops`
once the diary is open). File work runs on the default executor; the system
log is read by a child process that is killed on timeout or cancel.
"""
from __future__ import annotations

import asyncio
import functools
import logging
import os
import time

import psutil

from . import broker_stop, event_log, paths, ptyhost

logger = logging.getLogger("dark-army.broker_stop")

#: The system log window around a stop that was watched.
LIVE_BEFORE_SECONDS = 10.0
LIVE_AFTER_SECONDS = 2.0
#: And around the last sign of life of a daemon that was cut off with it.
STARTUP_BEFORE_SECONDS = 15.0
STARTUP_AFTER_SECONDS = 75.0
#: The log is written a moment after the event.
LOG_SETTLE_SECONDS = 3.0
LOG_TIMEOUT_SECONDS = 20.0

NOTICE_TITLE = "Your agents' terminals were cut off"


class BrokerStopMixin:
    """Mixed into `BobDaemon`."""

    def _broker_stops_path(self) -> str:
        return broker_stop.beside(self._pty.pid_path or str(paths.PTY_PID_PATH))

    def _broker_stop_task(self, coroutine) -> None:
        tasks = self.__dict__.setdefault("_broker_stop_tasks", set())
        task = asyncio.get_running_loop().create_task(coroutine)
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    async def _wait_broker_stop_tasks(self) -> None:
        tasks = list(self.__dict__.get("_broker_stop_tasks", ()))
        if tasks:
            await asyncio.gather(*tasks)

    async def _cancel_broker_stop_tasks(self) -> None:
        tasks = list(self.__dict__.get("_broker_stop_tasks", ()))
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _off_loop(self, call, *args):
        return await asyncio.get_running_loop().run_in_executor(
            None, functools.partial(call, *args))

    # ── a stop seen as it happens ────────────────────────────────────────────

    def _on_broker_stop(self, stop: dict) -> None:
        """`PtyHost.on_broker_stop`: the keeper is gone."""
        signal, exit_code = stop.get("signal"), stop.get("exit_code")
        entry = {
            "pid": stop.get("pid"), "at": stop.get("at"), "via": "live",
            "cause": broker_stop.cause_of(None, signal, exit_code),
            "signal": signal, "exit_code": exit_code,
            "terminals": stop.get("terminals"), "app": "", "noted": False}
        if self._shutdown_event.is_set():
            # Quitting: keep it, and let the next start tell it.
            asyncio.get_running_loop().run_in_executor(
                None, self._save_broker_stop, entry)
            return
        self._broker_stop_task(self._report_broker_stop(
            entry, (entry["at"] - LIVE_BEFORE_SECONDS,
                    entry["at"] + LIVE_AFTER_SECONDS)))

    def _save_broker_stop(self, entry: dict) -> dict:
        try:
            return broker_stop.record(self._broker_stops_path(), entry)
        except OSError:
            logger.warning("could not write the terminal host's stop",
                           exc_info=True)
            return entry

    # ── a stop nobody was watching ───────────────────────────────────────────

    def _is_broker(self, pid: int):
        """True, False (gone, or the number names something else) or None."""
        try:
            proc = psutil.Process(pid)
            if proc.status() == psutil.STATUS_ZOMBIE:
                return False
            argv = list(proc.cmdline() or [])
        except psutil.NoSuchProcess:
            return False
        except (psutil.Error, OSError):
            return None
        return bool(ptyhost.stray_broker_pids(
            [(pid, argv)], self._pty.sock_path, set()))

    def _find_missed_stops(self, leftover: bool):
        """Executor. The findings, and when the last daemon last wrote."""
        hint = None
        if leftover:
            # Read before this run writes either file.
            stamps = []
            for path in (paths.EVENT_LOG_PATH, paths.CPU_WATCH_PATH):
                try:
                    stamps.append(os.stat(path).st_mtime)
                except OSError:
                    pass
            hint = max(stamps, default=None)
        found = broker_stop.find_missed(
            self._pty.pid_path or str(paths.PTY_PID_PATH),
            self._broker_stops_path(), self._is_broker, psutil.boot_time())
        return found, hint

    async def _look_for_missed_stops(self, leftover: bool) -> None:
        """Before the attach: a new keeper overwrites the pid file.
        `leftover` is the daemon's own pid file still being there, which means
        the last daemon was cut off and not quit."""
        self._missed_stops = []
        try:
            found, hint = await self._off_loop(self._find_missed_stops, leftover)
        except Exception:
            logger.warning("could not look for a missed terminal host stop",
                           exc_info=True)
            return
        # The count is the agents last saved as hosted: the terminals went.
        hosted = sum(
            1 for states in (self._session_states, self._quiet_at_restart)
            for entry in states.values() if entry.get("hosted"))
        for entry in found:
            window = None
            at = entry.get("at")
            if entry.get("estimated"):
                if hint is not None and entry.get("cause") == "unknown":
                    entry["at"] = max(at or 0.0, hint)
                    entry["about"] = True
                    window = (hint - STARTUP_BEFORE_SECONDS,
                              hint + STARTUP_AFTER_SECONDS)
            elif isinstance(at, (int, float)):
                window = (at - LIVE_BEFORE_SECONDS, at + LIVE_AFTER_SECONDS)
            if entry.get("terminals") is None:
                entry["terminals"] = hosted
            entry["via"] = "startup"
            self._missed_stops.append((entry, window))

    def _report_missed_stops(self) -> None:
        """After the diary is open, as tasks: startup never waits."""
        missed, self._missed_stops = self.__dict__.get("_missed_stops", []), []
        live = self._pty._broker_pid if self._pty._broker_pid > 0 else None
        for entry, window in missed:
            if live is not None and entry.get("pid") == live:
                self._broker_stop_task(self._off_loop(
                    broker_stop.discard, self._broker_stops_path(), live))
                continue
            self._broker_stop_task(self._report_broker_stop(entry, window))

    # ── one record, one line, one notice ─────────────────────────────────────

    async def _read_force_quit(self, start: float, end: float) -> str:
        argv = broker_stop.force_quit_argv(start, end)
        if not argv:
            return ""
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL)
            out, _ = await asyncio.wait_for(proc.communicate(),
                                            LOG_TIMEOUT_SECONDS)
        except (asyncio.TimeoutError, OSError):
            logger.info("the system log could not be read in time")
            return ""
        finally:
            if proc is not None and proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                else:
                    await proc.wait()
        return broker_stop.parse_force_quit(out.decode("utf-8", "replace"))

    async def _report_broker_stop(self, entry: dict, window) -> None:
        saved = await self._off_loop(self._save_broker_stop, entry)
        cause = saved.get("cause")
        if window is not None and (
                cause == "unknown"
                or (cause == "signal" and saved.get("signal") == 9)):
            if saved.get("via") == "live":
                await asyncio.sleep(LOG_SETTLE_SECONDS)
            app = await self._read_force_quit(*window)
            if app:
                saved.update(cause="force_quit", app=app)
        saved["noted"] = True
        saved = await self._off_loop(self._save_broker_stop, saved)
        self._tell_broker_stop(saved)

    def _tell_broker_stop(self, entry: dict) -> None:
        tell = broker_stop.should_tell(entry)
        logger.log(
            logging.WARNING if tell else logging.INFO,
            "terminal host stopped: pid %s, cause %s, signal %s, exit status "
            "%s, %s terminal(s), seen %s", entry.get("pid"),
            entry.get("cause"), entry.get("signal"), entry.get("exit_code"),
            entry.get("terminals"), entry.get("via"))
        detail = {
            "reason": entry.get("cause"), "count": entry.get("terminals"),
            "via": entry.get("via"), "signal": entry.get("signal"),
            "exit_code": entry.get("exit_code"),
            "app_name": entry.get("app") or "",
            "when": self._broker_stop_when(entry)}
        self._log_event("terminal_host_stopped", detail=detail)
        if tell and self._observers_implementing("on_alerts"):
            self._notify_observers("on_alerts", [{
                "id": "terminal-host-%s-%d" % (entry.get("pid"),
                                               int(entry.get("at") or 0)),
                "kind": "notice", "session_id": "", "title": NOTICE_TITLE,
                "body": event_log.sentence("terminal_host_stopped",
                                           detail=detail)}])

    @staticmethod
    def _broker_stop_when(entry: dict) -> str:
        """The clock time (and the day, when it was not today), `about` it
        when estimated, or nothing when the estimate says nothing about the
        stop."""
        at = entry.get("at")
        if not isinstance(at, (int, float)) \
                or (entry.get("estimated") and not entry.get("about")):
            return ""
        then = time.localtime(at)
        clock = time.strftime("%H:%M", then)
        if then[:3] != time.localtime()[:3]:
            clock += time.strftime(" on %-d %b", then)
        return "about " + clock if entry.get("estimated") else clock
