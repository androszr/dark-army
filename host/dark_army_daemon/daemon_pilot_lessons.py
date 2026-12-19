"""The pilots' shared lessons, daemon half — `BobDaemon` inherits
`PilotLessonsMixin` (`docs/pilot-lessons.md`).

`pilot_lessons.py` is the store; this mixin answers the two channel verbs and
the person's Settings page:

- `_handle_pilot_lessons_read_request` — any session the daemon can place in
  an enrolled project (`_knowledge_place`) may read;
- `_handle_pilot_lessons_write_request` — only the session bound to a kind
  `goal` card In progress in that root may write (`_pilot_goal_card`);
- `pilot_lessons_report` / `pilot_lessons_save` / `pilot_lessons_restore` —
  the loopback API's three calls, desk token only.

All file work is on the executor; the store's module lock serialises the
pilot's write and the person's Save. This module must not import `daemon` at
import time (`daemon.py` imports it to build the class).
"""

from __future__ import annotations

import asyncio
import functools
import sys
import time

from . import paths
from . import pilot_lessons


def _refusal_words() -> str:
    return sys.modules["dark_army_daemon.daemon"].PILOT_LESSONS_NOT_PILOT_REFUSAL


class PilotLessonsMixin:
    async def _lessons_run(self, fn, *args, **kwargs):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, functools.partial(fn, *args, **kwargs))

    @staticmethod
    def _lessons_write_now(by, text, based_on, author=""):
        """Executor body: `(ok, detail, version, reason)`."""
        ok, detail, version = pilot_lessons.write(
            paths.PILOT_LESSONS_PATH, text, by, based_on, now=time.time(),
            author=author)
        return ok, detail, version, pilot_lessons.last_reason()

    @staticmethod
    def _lessons_restore_now(version, based_on):
        ok, detail, new = pilot_lessons.restore(
            paths.PILOT_LESSONS_PATH, version, based_on, now=time.time())
        return ok, detail, new, pilot_lessons.last_reason()

    def _lessons_outcome(self, by: str, ok: bool, detail: str, version: int,
                         reason: str, chars: int = 0) -> None:
        if ok:
            self.analytics().track("pilot_lessons_written", {
                "by": by,
                "status": "unchanged" if detail == "unchanged" else "saved",
                "chars": int(chars), "version": int(version)})
        else:
            self.analytics().track("pilot_lessons_write_failed", {
                "by": by, "reason": reason or "store"})

    # --- the two channel verbs ---------------------------------------------

    async def _handle_pilot_lessons_read_request(self, msg: dict) -> dict:
        """A placed session reading the page. The message names no project and
        this reads none: see `_knowledge_place`."""
        _root, refusal = await self._knowledge_place(msg)
        if refusal:
            return {"ok": False, "detail": refusal}
        got = await self._lessons_run(pilot_lessons.load,
                                      paths.PILOT_LESSONS_PATH)
        if not got["available"]:
            return {"ok": False, "detail": got["problem"]}
        top = got["versions"][0] if got["versions"] else None
        self.analytics().track("pilot_lessons_read", {
            "version": int(got["version"]), "chars": len(got["text"]),
            "empty": not got["text"].strip()})
        return {"ok": True, "version": got["version"], "text": got["text"],
                "label": pilot_lessons.version_label(top) if top else "",
                "limit": pilot_lessons.LIMIT_CHARS}

    async def _handle_pilot_lessons_write_request(self, msg: dict) -> dict:
        """The bound pilot of a running goal rewriting the page."""
        root, refusal = await self._knowledge_place(msg)
        if refusal:
            self.analytics().track("pilot_lessons_write_failed", {
                "by": "pilot", "reason": "unplaced"})
            return {"ok": False, "detail": refusal}
        session_id = (await self._board_request_session_fresh(
            int(msg.get("port") or 0)) or "")
        if not await self._pilot_goal_card(session_id, root):
            self.analytics().track("pilot_lessons_write_failed", {
                "by": "pilot", "reason": "not_pilot"})
            return {"ok": False, "detail": _refusal_words()}
        based_on = msg.get("based_on")
        if isinstance(based_on, bool) or not isinstance(based_on, int):
            self.analytics().track("pilot_lessons_write_failed", {
                "by": "pilot", "reason": "stale"})
            return {"ok": False, "detail": (
                "based_on must be the version number the read reported; "
                "read the lessons again.")}
        text = str(msg.get("text") or "")
        ok, detail, version, reason = await self._lessons_run(
            self._lessons_write_now, "pilot", text, based_on, session_id)
        self._lessons_outcome("pilot", ok, detail, version, reason,
                              len(text))
        return {"ok": bool(ok), "detail": detail, "version": version}

    # --- the person's page --------------------------------------------------

    async def pilot_lessons_report(self) -> dict:
        got = await self._lessons_run(pilot_lessons.load,
                                      paths.PILOT_LESSONS_PATH)
        current = got["version"]
        versions = [{
            "version": int(v["version"]),
            "label": pilot_lessons.version_label(v),
            "chars": len(str(v["text"])), "text": str(v["text"]),
            "current": int(v["version"]) == current,
        } for v in got["versions"]]
        return {"available": got["available"], "version": current,
                "text": got["text"], "limit": pilot_lessons.LIMIT_CHARS,
                "keep": pilot_lessons.KEEP_VERSIONS, "versions": versions,
                "problem": got["problem"]}

    async def pilot_lessons_save(self, text: str, based_on: int) -> tuple:
        """`(ok, detail, version)` for the person's Save."""
        text = str(text)
        ok, detail, version, reason = await self._lessons_run(
            self._lessons_write_now, "person", text, int(based_on))
        self._lessons_outcome("person", ok, detail, version, reason,
                              len(text))
        return ok, detail, version

    async def pilot_lessons_restore(self, version: int, based_on: int) -> tuple:
        """`(ok, detail, version)` for the person's Restore."""
        ok, detail, new, reason = await self._lessons_run(
            self._lessons_restore_now, int(version), int(based_on))
        chars = 0
        if ok:
            got = await self._lessons_run(pilot_lessons.load,
                                          paths.PILOT_LESSONS_PATH)
            chars = len(got["text"])
        self._lessons_outcome("restore", ok, detail, new, reason, chars)
        return ok, detail, new
