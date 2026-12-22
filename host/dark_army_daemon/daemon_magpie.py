"""Magpie on the phone — `BobDaemon` inherits `MagpieMixin`
(`docs/phone-contract.md`, *Magpie*; the pure half is `magpie_bridge.py`).

Two phone verbs: `magpie_add` (a link joins Magpie's own queue through
`magpie enqueue`, exactly as a link pasted into Magpie's popover) and
`magpie_ask` (one question answered from the knowledge base by `magpie ask`).
Both run Magpie's own command from the installed app's plist, as an argument
list and never a shell, and neither names a file. The last 20 sends are kept
in `magpie-sends.json` (`paths.MAGPIE_SENDS_PATH`: links, states and titles,
no path), so a restart keeps them; the asks live in memory only.

**Each link reaches Magpie once.** A phone mints a `send_id` per tap; the row
that carries it goes into the list *before* Magpie's command is awaited, and a
second copy of the same id is answered from that row without running anything.

Threading: the verbs are `async` and run on the daemon loop; the plist and
history reads hop to the executor and are cached (30 s, 3 s). The saved sends
are read once at start-up and written on a one-worker executor, so writes land
in the order they were made. The ask runs as
a background task so the phone's request returns at once. This module must not
import `daemon` (`daemon.py` imports it to build the class).

`magpie_enabled` is a plain bool the menu-bar app sets from the AppKit thread
and the loop only reads.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import datetime
import logging
import time
import uuid
from typing import Optional

from . import magpie_bridge as bridge
from . import paths
from .subprocess_env import clean_env

logger = logging.getLogger("dark-army.magpie")

DETECT_TTL_SECONDS = 30.0
HISTORY_TTL_SECONDS = 3.0
_OPEN_STATES = ("waiting", "queued", "running")


class _NoCount:
    def track(self, *_a, **_k) -> bool:
        return False


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().replace(
        microsecond=0).isoformat()


def _refusal(status: int, code: str, detail: str) -> tuple:
    return status, {"ok": False, "error": code, "detail": detail}


class MagpieMixin:
    magpie_enabled: bool = True

    # --- plumbing -----------------------------------------------------------

    def _mg(self) -> dict:
        held = self.__dict__.get("_magpie_held")
        if held is None:
            held = {
                "detection": None, "detected_at": 0.0, "sends": [],
                "asks": [], "tasks": set(), "times": [],
                "history": [], "history_at": 0.0, "refreshing": False,
                "digest": None, "loop": None, "ask_times": [], "writer": None,
            }
            self.__dict__["_magpie_held"] = held
        return held

    async def _magpie_detection(self, fresh: bool = False):
        held = self._mg()
        stale = (time.monotonic() - held["detected_at"]) > DETECT_TTL_SECONDS
        if (held["detection"] is None or stale
                or (fresh and not held["detection"].installed)):
            loop = asyncio.get_running_loop()
            held["detection"] = await loop.run_in_executor(
                None, bridge.detect)
            held["detected_at"] = time.monotonic()
        return held["detection"]

    def magpie_installed_hint(self) -> Optional[bool]:
        """What the last look found, for the Settings row; `None` before the
        first look. A dict read, never I/O."""
        found = self._mg()["detection"]
        return None if found is None else bool(found.installed)

    async def _magpie_run(self, argv: list, cwd: str, timeout: float) -> tuple:
        """`(exit code, stdout)`; a timeout kills the child and reads as 124,
        a program that will not start as 127. Never a shell."""
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, cwd=cwd or None, env=clean_env(),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL)
        except OSError:
            return 127, b""
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            await self._magpie_reap(proc)
            return 124, b""
        except asyncio.CancelledError:
            # A daemon stop: the child dies with its caller, then the
            # cancellation goes on.
            await self._magpie_reap(proc)
            raise
        return int(proc.returncode or 0), out or b""

    @staticmethod
    async def _magpie_reap(proc) -> None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        try:
            await asyncio.shield(proc.wait())
        except Exception:
            logger.debug("magpie child not reaped", exc_info=True)

    async def _magpie_stop(self) -> None:
        """Daemon stop: cancel and wait for every held task."""
        tasks = list(self._mg()["tasks"])
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        writer = self._mg()["writer"]
        if writer is not None:
            # Queued writes still finish; nothing here waits for them.
            writer.shutdown(wait=False)
            self._mg()["writer"] = None

    def _magpie_start(self) -> None:
        """Daemon start-up, on the loop: remember it, read the saved sends
        and take a first look."""
        held = self._mg()
        held["loop"] = asyncio.get_running_loop()
        if not held["sends"]:
            held["sends"] = self._magpie_load()
        self._magpie_refresh_soon()

    @staticmethod
    def _magpie_load() -> list:
        """At most 20 small rows, read once before the first verb can
        arrive; anything unreadable is an empty list, never a failed start."""
        try:
            path = paths.MAGPIE_SENDS_PATH
            if path.stat().st_size > bridge.SENDS_MAX_BYTES:
                return []
            return bridge.decode_sends(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            return []

    @staticmethod
    def _magpie_write(path, document: dict) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_json(path, document)
        except OSError:
            logger.warning("magpie sends not saved", exc_info=True)

    async def _magpie_save(self) -> None:
        """Save the sends as they are now. The copy is taken here, on the
        loop; the one writer thread keeps the writes in that order."""
        held = self._mg()
        if held["writer"] is None:
            held["writer"] = concurrent.futures.ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="magpie-sends")
        write = asyncio.get_running_loop().run_in_executor(
            held["writer"], self._magpie_write, paths.MAGPIE_SENDS_PATH,
            bridge.sends_document(held["sends"]))
        await asyncio.shield(write)

    def _magpie_repeat(self, send_id: str) -> Optional[tuple]:
        """The answer for a `send_id` a row already carries: nothing runs,
        nothing is counted. A failed row answers its failure again."""
        if not send_id:
            return None
        for row in self._mg()["sends"]:
            if row.get("send_id") != send_id:
                continue
            if row["state"] in ("failed", "refused"):
                return _refusal(502, "enqueue_failed", row.get("detail", ""))
            return 200, {"ok": True, "id": row["id"],
                         "detail": row.get("detail", "")}
        return None

    def _magpie_analytics(self):
        """The one sender, or a stand-in that drops the event: a failed
        count never fails a verb."""
        try:
            return self.analytics()
        except Exception:
            logger.debug("magpie analytics not sent", exc_info=True)
            return _NoCount()

    async def _magpie_gate(self) -> tuple:
        """`(detection, None)` when Magpie may be used, else
        `(None, (status, body))`."""
        if not self.magpie_enabled:
            return None, _refusal(409, "magpie_off", bridge.OFF_DETAIL)
        found = await self._magpie_detection(fresh=True)
        if not found.installed:
            return None, _refusal(409, "magpie_missing", bridge.MISSING_DETAIL)
        return found, None

    def _magpie_background(self, coro) -> None:
        """Run `coro` as a held task, so the reply never waits for it."""
        held = self._mg()
        task = asyncio.get_running_loop().create_task(coro)
        held["tasks"].add(task)
        task.add_done_callback(held["tasks"].discard)

    def _magpie_keep(self, rows: list) -> None:
        del rows[bridge.KEEP:]

    # --- the verbs ----------------------------------------------------------

    async def magpie_add(self, url, surface: str = "phone",
                         send_id=None) -> tuple:
        held = self._mg()
        send_id = bridge.validate_send_id(send_id)
        repeat = self._magpie_repeat(send_id)
        if repeat is not None:
            return repeat

        def refused(code: str, status: int, detail: str) -> tuple:
            self._magpie_analytics().track("magpie_link_sent", {
                "outcome": "refused", "refusal_code": code,
                "surface": surface})
            return _refusal(status, code, detail)

        found, no = await self._magpie_gate()
        # A second copy may have taken its row while this one waited; from
        # here to the insert there is no await.
        repeat = self._magpie_repeat(send_id)
        if repeat is not None:
            return repeat
        if no is not None:
            return refused(no[1]["error"], no[0], no[1]["detail"])
        ok, link, detail = bridge.validate_link(url)
        if not ok:
            return refused("bad_link", 400, detail)
        now = time.monotonic()
        held["times"] = [t for t in held["times"]
                         if now - t < bridge.SEND_WINDOW_SECONDS]
        if len(held["times"]) >= bridge.MAX_SENDS_PER_WINDOW:
            return refused("too_many", 429, bridge.TOO_MANY_DETAIL)
        held["times"].append(now)
        held["loop"] = asyncio.get_running_loop()
        row = {"id": "s-" + uuid.uuid4().hex[:10], "send_id": send_id,
               "url": link, "at": _now_iso(), "title": "",
               "since": time.time(), "sent_mono": time.monotonic(),
               "magpie_id": "", "state": "waiting",
               "detail": "Waiting for Magpie to pick it up.",
               "reserved": True}
        held["sends"].insert(0, row)
        self._magpie_keep(held["sends"])
        try:
            # Saved before the command runs: a restart between the two still
            # knows this id.
            await self._magpie_save()
            code, out = await self._magpie_run(
                bridge.enqueue_argv(found.pipeline, link), found.repo,
                bridge.ENQUEUE_TIMEOUT_SECONDS)
        finally:
            row.pop("reserved", None)
        result = bridge.parse_enqueue(out, code)
        row.update(magpie_id=result["id"], sent_mono=time.monotonic())
        if not result["ok"]:
            reason = result["detail"] if code in (0, 1, 2) else (
                "Magpie did not answer in time." if code == 124
                else "Magpie could not be started.")
            row.update(state="refused" if code in (1, 2) else "failed",
                       detail=reason)
            self._magpie_analytics().track("magpie_link_sent", {
                "outcome": "failed", "refusal_code": "enqueue_failed",
                "surface": surface})
            self._magpie_changed()
            await self._magpie_save()
            return _refusal(502, "enqueue_failed", reason)
        row.update(state="waiting", detail="Waiting for Magpie to pick it up.")
        # A closed Magpie opens in the background and takes the link up; an
        # open one ignores it. Best effort: the file waits in the inbox.
        self._magpie_background(
            self._magpie_run(bridge.open_argv(found.app_path), "", 10))
        self._magpie_analytics().track("magpie_link_sent", {
            "outcome": "ok", "refusal_code": "none", "surface": surface})
        self._magpie_changed()
        await self._magpie_save()
        return 200, {"ok": True, "id": row["id"], "detail": result["detail"]}

    async def magpie_ask(self, question, surface: str = "phone") -> tuple:
        held = self._mg()

        def refused(code: str, status: int, detail: str) -> tuple:
            self._magpie_analytics().track("magpie_question_asked", {
                "outcome": "refused", "sources_count": 0, "seconds": 0})
            return _refusal(status, code, detail)

        found, no = await self._magpie_gate()
        if no is not None:
            return refused(no[1]["error"], no[0], no[1]["detail"])
        ok, text, detail = bridge.validate_question(question)
        if not ok:
            return refused("bad_question", 400, detail)
        if any(a["state"] == "running" for a in held["asks"]):
            return refused("ask_busy", 409, bridge.BUSY_DETAIL)
        now = time.monotonic()
        held["ask_times"] = [t for t in held["ask_times"]
                             if now - t < bridge.ASK_WINDOW_SECONDS]
        if len(held["ask_times"]) >= bridge.MAX_ASKS_PER_HOUR:
            return refused("too_many", 429, bridge.TOO_MANY_ASKS_DETAIL)
        held["ask_times"].append(now)
        held["loop"] = asyncio.get_running_loop()
        row = {"id": "a-" + uuid.uuid4().hex[:10], "question": text,
               "at": _now_iso(), "state": "running", "answer_markdown": "",
               "sources": [], "not_covered": [],
               "detail": "Magpie is reading your notes."}
        held["asks"].insert(0, row)
        self._magpie_keep(held["asks"])
        self._magpie_background(self._magpie_answer(row, found))
        self._magpie_changed()
        return 200, {"ok": True, "id": row["id"]}

    async def _magpie_answer(self, row: dict, found) -> None:
        started = time.monotonic()
        outcome, count = "failed", 0
        try:
            code, out = await self._magpie_run(
                bridge.ask_argv(found.pipeline, row["question"]), found.repo,
                bridge.ASK_TIMEOUT_SECONDS)
            if code == 124:
                outcome = "timed_out"
                row.update(state="failed",
                           detail="Magpie took too long to answer.")
            else:
                parsed = bridge.parse_ask(out, code)
                row.update(parsed)
                if parsed["state"] == "answered":
                    outcome, count = "answered", len(parsed["sources"])
        except Exception:
            logger.warning("magpie ask failed", exc_info=True)
            row.update(state="failed", detail="Magpie could not answer that.")
        finally:
            if row["state"] == "running":
                row.update(state="failed",
                           detail="Magpie could not answer that.")
            self._magpie_analytics().track("magpie_question_asked", {
                "outcome": outcome, "sources_count": count,
                "seconds": int(time.monotonic() - started)})
            self._magpie_changed()

    # --- the section --------------------------------------------------------

    def magpie_snapshot(self) -> dict:
        """The `magpie` section of `/api/state`: dict reads only. No path of
        any kind: a send carries its link, a source its number and title."""
        held = self._mg()
        self._magpie_refresh_soon()
        found = held["detection"]
        on = bool(self.magpie_enabled)
        asks = []
        for i, a in enumerate(held["asks"] if on else []):
            old = i >= bridge.FULL_ANSWERS
            asks.append({
                "id": a["id"],
                "question": a["question"][:300] if old else a["question"],
                "at": a["at"], "state": a["state"],
                "answer_markdown": a["answer_markdown"][:bridge.PREVIEW_CHARS]
                if old else a["answer_markdown"],
                "sources": [{"n": s["n"], "title": s["title"]}
                            for s in a["sources"][:5 if old else 20]],
                "not_covered": [] if old else list(a["not_covered"]),
                "detail": a["detail"]})
        return {
            "supported": True,
            "enabled": on,
            "installed": bool(found and found.installed),
            "takes_send_id": True,
            "sends": [{k: s.get(k, "") for k in
                       ("id", "send_id", "url", "at", "state", "title",
                        "detail")}
                      for s in (held["sends"] if on else [])],
            "asks": asks,
            "busy": any(a["state"] == "running" for a in held["asks"]),
        }

    def _magpie_changed(self) -> None:
        """Wake the surfaces; the board's wake is the daemon's one."""
        try:
            self._notify_board()
        except Exception:
            logger.debug("magpie wake failed", exc_info=True)

    def _magpie_refresh_soon(self) -> None:
        held = self._mg()
        if held["refreshing"]:
            return
        now = time.monotonic()
        open_sends = any(s["state"] in _OPEN_STATES for s in held["sends"])
        due = (held["detection"] is None
               or now - held["detected_at"] > DETECT_TTL_SECONDS
               or (open_sends
                   and now - held["history_at"] > HISTORY_TTL_SECONDS))
        if not due:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # Off the loop (the AppKit thread): hand it to the daemon's own.
            loop = held["loop"]
            if loop is None or loop.is_closed():
                return
            held["refreshing"] = True
            loop.call_soon_threadsafe(self._magpie_spawn_refresh)
            return
        held["refreshing"] = True
        self._magpie_spawn_refresh()

    def _magpie_spawn_refresh(self) -> None:
        task = asyncio.get_running_loop().create_task(self._magpie_refresh())
        held = self._mg()
        held["tasks"].add(task)
        task.add_done_callback(held["tasks"].discard)

    def _magpie_read_progress(self, sends: list) -> tuple:
        """Executor only: `({magpie id: inbox still holds it}, history jobs)`.
        The inbox is read first: a file Magpie takes between the two reads
        then shows up in the history read after it, never in neither."""
        held = {s["magpie_id"]: bridge.inbox_holds(s["magpie_id"])
                for s in sends if s.get("magpie_id")}
        return held, bridge.read_history()

    async def _magpie_refresh(self) -> None:
        held = self._mg()
        try:
            before = repr(self._magpie_digest())
            loop = asyncio.get_running_loop()
            if (held["detection"] is None or time.monotonic()
                    - held["detected_at"] > DETECT_TTL_SECONDS):
                held["detection"] = await loop.run_in_executor(
                    None, bridge.detect)
                held["detected_at"] = time.monotonic()
            # A row whose command is still out is left to its own verb.
            open_rows = [s for s in held["sends"]
                         if s["state"] in _OPEN_STATES
                         and not s.get("reserved")]
            if open_rows:
                inbox, jobs = await loop.run_in_executor(
                    None, self._magpie_read_progress, list(open_rows))
                held["history_at"] = time.monotonic()
                saved = bridge.encode_sends(held["sends"])
                for s in open_rows:
                    still_there = inbox.get(s.get("magpie_id"), False)
                    state, title, detail = bridge.send_state(
                        s["url"], still_there, jobs, since=s.get("since"))
                    # A row read back from the file has no monotonic stamp,
                    # so its age is the wall clock's.
                    age = (time.monotonic() - s["sent_mono"]
                           if "sent_mono" in s
                           else time.time() - s.get("since", 0.0))
                    if (state == "waiting" and not still_there
                            and age > bridge.SEND_STALE_SECONDS):
                        state, detail = "failed", bridge.STALE_SEND_DETAIL
                    s.update(state=state, detail=detail)
                    if title:
                        s["title"] = title
                if bridge.encode_sends(held["sends"]) != saved:
                    await self._magpie_save()
            if repr(self._magpie_digest()) != before:
                self._magpie_changed()
        except Exception:
            logger.warning("magpie refresh failed", exc_info=True)
        finally:
            held["refreshing"] = False

    def _magpie_digest(self) -> tuple:
        held = self._mg()
        found = held["detection"]
        return (bool(found and found.installed),
                [(s["id"], s["state"], s.get("title", ""))
                 for s in held["sends"]],
                [(a["id"], a["state"]) for a in held["asks"]])
