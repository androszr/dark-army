"""The person's yes to more tests (`docs/test-budget.md`, *Raising a limit*).

`TestLimitsMixin` turns the line `tools/suite_budget.py ask-raise` prints into
one question in the person's queue, in Dark Army's own words, and remembers a
press on its first answer. A merge check is handed the raises of its own card
from this memory, never from anything in the branch, and the tool there counts
the change again: other tests, or more than was named, stay red. A landed
branch uses its yes up. A branch without a card has no landing of Dark Army's,
so its yes goes at a later card's landing, once main has the branch.

The record (`paths.TEST_LIMITS_PATH`) only carries this across a restart. A
program running as the same user could write it, as it could any file here.
"""
from __future__ import annotations

import asyncio
import functools
import json
import logging
import math
import re
import secrets
import time
import unicodedata

from . import chief, merges, paths

logger = logging.getLogger(__name__)

#: What the Chief Agent files the question under, in place of a card's id.
CARD_ID = "test-limits"
#: `tools/suite_budget.py` reads this name (`RAISES_ENV`).
RAISES_ENV = "DARK_ARMY_TEST_RAISES"
#: In place of a card's id, for a branch without a card. No card id has a space.
NO_CARD = "no card"
YES, NO = "Yes, raise it", "No, keep the limit"
MAX_RAISES = 50
PARTS = merges.LIMIT_PARTS
_WISH = re.compile(
    r"(host|panel|phone|other) \+(\d{1,4}) tests \+(\d{1,4}\.\d\d) s "
    r"on (\S{1,200}) as ([0-9a-f]{64}) because (.+)")
WISH_REFUSAL = ("give the line that `python3 tools/suite_budget.py ask-raise` "
                "printed in the card's folder, unchanged, as the question")


def plain(words) -> str:
    """An agent's words for the person's question: one line, no quote marks to
    close ours, nothing unseen that turns or hides text."""
    kept = "".join(
        " " if unicodedata.category(c)[0] in "CZ" else c for c in str(words or "")
        if unicodedata.category(c) != "Cf"
        and (c in "'\u2019" or not (
            c in "\"`\u2033\u2036\uff02" or unicodedata.category(c) in ("Pi", "Pf")
            or "QUOTATION" in unicodedata.name(c, ""))))
    return " ".join(kept.split())


def read_raises(data) -> list:
    """The record's rows; anything damaged is no yes."""
    rows = data.get("raises") if isinstance(data, dict) else None
    return [r for r in rows if isinstance(r, dict)
            and all(isinstance(r.get(k), str) and r[k] for k in (
                "id", "card", "branch", "tests", "suite", "stage"))
            and r["suite"] in PARTS and r["stage"] in ("asking", "allowed")
            and all(type(r.get(k)) in (int, float) and math.isfinite(r[k])
                    and r[k] >= 0
                    for k in ("cases", "seconds"))][-MAX_RAISES:] \
        if isinstance(rows, list) else []


#: Checked with a card's or a fix's id, so a yes without a card never counts.
OWN_BRANCHES = ("card/", "factory/", "review-batch/")
NO_BRANCH_REFUSAL = (
    "no card has that branch, and Dark Army's own checkout has no branch of "
    "exactly that name with work main lacks that may be asked for without one")


class TestLimitsMixin:
    """A mixin of `BobDaemon`. Every change is on the loop; `_limits_env` reads
    one whole list from the executor."""

    __test__ = False  # not a test, whatever its name says

    def _limits(self) -> list:
        return self.__dict__.get("_limit_raises") or []

    async def _limits_load(self) -> None:
        def read():
            try:
                with open(paths.TEST_LIMITS_PATH, "rb") as handle:
                    return json.loads(handle.read(1_000_000))
            except (OSError, ValueError, RecursionError):
                return None
        self.__dict__["_limit_raises"] = read_raises(
            await asyncio.get_running_loop().run_in_executor(None, read))

    async def _limits_save(self, rows: list) -> None:
        self.__dict__["_limit_raises"] = rows[-MAX_RAISES:]
        try:
            # One write at a time, of what holds then: never an older one last.
            async with self.__dict__.setdefault("_limits_lock", asyncio.Lock()):
                await asyncio.get_running_loop().run_in_executor(
                    None, functools.partial(paths.atomic_write_json,
                                            paths.TEST_LIMITS_PATH,
                                            {"v": 1, "raises": self._limits()}))
        except Exception:
            logger.warning("could not save the test limits", exc_info=True)

    async def _limits_unmerged(self) -> set | None:
        """The local branches of Dark Army's own checkout with work main has
        not got, or None when git cannot say."""
        # Imported here: `daemon_board` would be a circular import.
        from . import branch_merges, dispatch
        from .daemon_board import _find_own_checkout
        root = dispatch.normalise_root(await asyncio.get_running_loop()
                                       .run_in_executor(None, _find_own_checkout))
        trunk = await self._merge_trunk(root) if root else ""
        if not trunk:
            return None
        ok, out, _why = await self._run_git(
            branch_merges.argv_unmerged(root, trunk), root)
        return {r["name"] for r in branch_merges.parse_refs(out)} if ok else None

    async def _limits_file(self, session_id: str, wish: str) -> tuple:
        """The Chief Agent files one wish. The words, the two answers and the
        lane are Dark Army's, so a yes is a yes to exactly these numbers."""
        if not self._is_chief_session(session_id):
            return False, "only the Chief Agent can do that"
        said = _WISH.fullmatch(" ".join(str(wish or "").split()))
        if said is None or not (int(said[2]) or float(said[3])):
            return False, WISH_REFUSAL
        suite, branch, reason = said[1], said[4], said[6]
        card = next((c for c in await self._board_call("cards") or []
                     if c.get("worktree_branch") == branch), None)
        # A name is matched exactly against the listing and never given to git.
        if card is None and (
                branch.startswith(OWN_BRANCHES)
                or branch not in (await self._limits_unmerged() or ())):
            return False, NO_BRANCH_REFUSAL
        # Read after the await, and used with none before it is stored.
        state = self._chief_state()
        mine = [r for r in self._limits()
                if (r["branch"], r["suite"]) == (branch, suite)]
        if any(r["stage"] == "asking" and r["id"] == a.get("id")
               for r in mine for a in state.get("open_asks") or []):
            return False, "that question is already waiting for the person"
        row = {"id": secrets.token_hex(4),
               "card": NO_CARD if card is None else str(card["id"]),
               "branch": branch, "suite": suite, "cases": int(said[2]),
               "seconds": float(said[3]), "tests": said[5],
               "stage": "asking", "at": time.time()}
        if card is None:
            named = f"the branch \u201c{branch}\u201d, which has no card"
            other = "The branch takes other tests out."
        else:
            named = f"\u201c{chief._clip(plain(card.get('title')), 100)}\u201d"
            other = "The card takes other tests out."
        try:
            self.track_event("test_limit_asked", {
                "suite": suite, "owner": "branch" if card is None else "card"})
        except Exception:
            logger.debug("could not count a limit question", exc_info=True)
        self._queue_add(state, {
            "id": row["id"], "session_id": session_id, "target": "",
            "who": chief.NAME, "question": (
                f"Raise the test limit for {PARTS[suite]} by {row['cases']} "
                f"tests and {row['seconds']:g} seconds, for {named}?"),
            # Its own line under the question, in both apps.
            "about": chief._clip(f"The agent's reason: {plain(reason)}",
                                 chief.GIST_CHARS),
            "options": [
                {"label": YES, "detail": "Once, for these tests only."},
                {"label": NO, "detail": other}],
            "at": row["at"], "lane": "risky", "source": "chief",
            "group": "chief", "group_label": chief.NAME, "expires_at": 0.0,
            "card_id": "", "reminded": False, "questions": [], "ready": "",
            "link": "", "ready_key": ""})
        await self._limits_save(
            [r for r in self._limits() if r not in mine] + [row])
        return True, row["id"]

    async def _limits_answered(self, ask_id: str, *, option: int, typed: bool,
                               bulk: bool) -> None:
        """Only a press on the first answer is a yes; a typed line is none."""
        if not any(r["id"] == ask_id for r in self._limits()):
            return
        yes = option == 1 and not typed and not bulk
        await self._limits_save([
            {**r, "stage": "allowed", "at": time.time()} if r["id"] == ask_id
            else r for r in self._limits() if yes or r["id"] != ask_id])

    def _limits_yes(self, card_id: str) -> bool:
        """Whether this card holds a yes: its merge is then judged alone."""
        return any(r["stage"] == "allowed" and r["card"] == card_id
                   for r in self._limits())

    def _limits_env(self, card_id: str, branch: str) -> dict:
        """What a merge check of this card's branch is told: always the name,
        so the check never looks anywhere else."""
        return {RAISES_ENV: json.dumps([
            {k: r[k] for k in ("suite", "cases", "seconds", "tests")}
            for r in self._limits() if r["stage"] == "allowed" and branch
            and (r["card"], r["branch"]) == (str(card_id), str(branch))])}

    async def _limits_sweep(self) -> None:
        """A yes without a card goes once its branch is on main or gone."""
        # Taken before the reading, so a row filed meanwhile is never dropped.
        ids = {r["id"] for r in self._limits() if r["card"] == NO_CARD}
        if not ids:
            return
        unmerged = await self._limits_unmerged()
        if unmerged is None:
            return
        left = [r for r in self._limits()
                if r["id"] not in ids or r["branch"] in unmerged]
        if len(left) != len(self._limits()):
            await self._limits_save(left)

    async def _limits_used(self, branch: str) -> None:
        """This branch is on main: its yes is used up."""
        left = [r for r in self._limits() if r["branch"] != branch]
        if len(left) != len(self._limits()):
            await self._limits_save(left)
        await self._limits_sweep()
