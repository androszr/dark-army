"""A permission rule that keeps asking is named to the Chief Agent
(`docs/goal-readiness.md`, *An ask row that also stops reading*).

`AskRuleMixin` counts, per project and local day, the questions one row
caused at a step that only looks. At the third it tells the Chief Agent once
that day. It answers no prompt and writes no settings; a command's words are
never kept, logged or sent.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time

from . import ask_rows, chief, enrollment

logger = logging.getLogger(__name__)

#: Questions from one rule in a day before it is named.
ASK_RULE_ASKS = 3


class AskRuleMixin:
    def _ask_rule_today(self) -> str:
        return time.strftime("%Y-%m-%d")

    def _watch_ask_rule(self, row: dict) -> None:
        """Look at one accepted ask. Loop only; parses the row and starts a
        task. Never raises."""
        try:
            # A Claude channel row carries no `via`; Codex and Grok do not
            # read these settings files.
            if (str(row.get("tool_name") or "") != "Bash"
                    or row.get("via") not in (None, "", "channel", "hook")
                    or row.get("provider") not in (None, "", "claude")):
                return
            loop = asyncio.get_running_loop()
            cwd = self._session_place(str(row.get("session_id") or ""))[0]
            if not cwd:
                return
            command, whole = ask_rows.visible(row.get("input_preview"),
                                              row.get("description"))
            task = loop.create_task(
                self._count_ask_rule(cwd, command, whole))
            tasks = self.__dict__.setdefault("_ask_rule_tasks", set())
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        except Exception:
            logger.debug("could not look at an ask's rule", exc_info=True)

    async def _ask_rule_done(self) -> None:
        """Wait for the looks in flight (the tests)."""
        while self.__dict__.get("_ask_rule_tasks"):
            await asyncio.gather(*list(self.__dict__["_ask_rule_tasks"]),
                                 return_exceptions=True)

    def _ask_rule_judge(self, cwd: str, command: str, whole: bool):
        """`(root, folder, only_read, [(name, [(row, file)])])` for the names
        this ask counts for, else None. Executor only."""
        root = enrollment.root_enrolled(cwd)
        if not root:
            return None
        folder = enrollment.normalise(cwd)
        while not os.path.isfile(
                os.path.join(folder, ".claude", "settings.json")):
            up = os.path.dirname(folder)
            if folder == root or up == folder:
                return None
            folder = up
        steps, understood = ask_rows.steps(command, whole)
        if (whole and not understood) or any(
                ask_rows.feeds_interpreter(s) for s in steps):
            return None
        guards: dict = {}
        seen: set = set()
        for label, data in self._settings_texts(folder):
            # The person's own rules are not the project's to repair.
            if label.startswith("~"):
                continue
            perms = data.get("permissions")
            rows = perms.get("ask") if isinstance(perms, dict) else None
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, str) or row.strip() in seen:
                    continue
                seen.add(row.strip())
                name = ask_rows.guarded(row.strip())
                if name:
                    guards.setdefault(name, []).append((row.strip(), label))
        hits = []
        for name, rows in guards.items():
            got = [s for s in steps
                   if any(ask_rows.catches(r, s) for r, _ in rows)]
            if (got and all(ask_rows.only_reads(s) for s in got)
                    and not any(ask_rows.is_secret(name, r) for r, _ in rows)):
                hits.append((name, rows))
        only_read = whole and all(ask_rows.only_reads(s) for s in steps)
        return root, folder, only_read, hits

    async def _count_ask_rule(self, cwd: str, command: str,
                              whole: bool) -> None:
        try:
            loop = asyncio.get_running_loop()
            got = await loop.run_in_executor(
                None, self._ask_rule_judge, cwd, command, whole)
            if not got:
                return
            root, folder, only_read, hits = got
            today = self._ask_rule_today()
            if self.__dict__.get("_ask_rule_day") != today:
                self.__dict__["_ask_rule_day"] = today
                self.__dict__["_ask_rule_counts"] = {}
            counts = self.__dict__["_ask_rule_counts"]
            for name, rows in hits:
                count = counts.setdefault((root, name), [0, True])
                count[0] += 1
                count[1] = count[1] and only_read
                if count[0] >= ASK_RULE_ASKS:
                    await self._name_ask_rule(root, folder, name, rows,
                                              tuple(count), today)
        except Exception:
            logger.debug("could not count an ask's rule", exc_info=True)

    async def _name_ask_rule(self, root: str, folder: str, name: str,
                             rows: list, count: tuple, today: str) -> None:
        digest = hashlib.sha256(
            (root + "\0" + name).encode("utf-8", "replace")).hexdigest()[:16]
        state = self._chief_state()
        if state.setdefault("ask_rules_told", {}).get(digest) == today:
            return
        texts = [row for row, _ in rows]
        offer = await asyncio.get_running_loop().run_in_executor(
            None, ask_rows.narrower, name, texts, folder)
        told = state["ask_rules_told"]
        if told.get(digest) == today:
            return
        again = digest in told
        told.pop(digest, None)
        told[digest] = today
        while len(told) > chief.MAX_ASK_RULES_TOLD:
            del told[next(iter(told))]
        asks, only_read = count
        self._chief_tell(chief.ask_rule_line(
            os.path.basename(root), name, texts, rows[0][1], asks, only_read,
            offer))
        self._chief_save_lines()
        self.track_event("ask_rule_named", {
            "asks": asks, "rows": len(texts), "only_read": only_read,
            "offer": "narrower" if offer else "none", "again": again})
