"""The person's yes to more tests (`docs/test-budget.md`, *Raising a limit*).

`TestLimitsMixin` turns the line `tools/suite_budget.py ask-raise` prints into
one question in the person's queue, in Dark Army's own words, and remembers a
press on its first answer, or the person's own line in the Chief Agent's chat
(`docs/chief-agent.md`, *A test limit in the chat*). A merge check is handed the raises of its own card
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

from . import chief, dispatch, git_fingerprint, merges, paths
from . import chief_waiting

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
#: A raise's life: asked, then the person's yes or no.
STAGES = ("asking", "allowed", "refused")
STOP_CAUSE = merges.STOP_CAUSE
_WISH = chief.RAISE_WISH
#: What the tool prints for a suite still over, and a STOP copies.
_OWED = re.compile(
    r"test budget: (host|panel|phone|other) is over: still owes "
    r"(\d{1,4}) tests and (\d{1,4}\.\d\d) s")
#: In place of a digest where the STOP names what is owed and asks for
#: nothing: no raise on record ever matches it.
OWED = "owed"
#: The tool's other lines, pasted with those and passed over.
_TOOL_ADVICE = ("test budget: commit ", "test budget: python3 ",
                "test budget: the ", "test budget: only ",
                "test budget: this branch ")
#: How old the person's sentence may be and still open a question.
QUOTE_SECONDS = 48 * 3600
_DENIAL = re.compile(
    r"\b(?:no|not|never|stop|without|dont|cannot)\b|n['\u2019]t\b", re.I)
WISH_REFUSAL = ("give the line that `python3 tools/suite_budget.py ask-raise` "
                "printed in the branch's folder, unchanged, as the question")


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


def stop_wishes(text, branch) -> list:
    """What a STOP on the test limits alone names, or `[]`: one `STOP_CAUSE`
    line, and every line under it to the first blank one the tool's "still
    owes" line or an `ask-raise` line for this branch (a review already
    running may still write one), one a suite. The tool's advice printed with
    them is passed over. Prose is never read."""
    if merges.parse_verdict(text) != "stop":
        return []
    lines = [line.strip() for line in str(text or "").splitlines()]
    at = [i for i, line in enumerate(lines)
          if line.lower().startswith("stop cause")]
    if len(at) != 1 or lines[at[0]] != STOP_CAUSE:
        return []
    wishes: list = []
    for line in lines[at[0] + 1:]:
        if not line:
            break
        if line.startswith(_TOOL_ADVICE):
            continue
        flat = " ".join(line.split())
        owed = _OWED.fullmatch(flat)
        said = owed or _WISH.fullmatch(flat)
        if (said is None or (not owed and said[4] != branch)
                or not (int(said[2]) or float(said[3]))
                or any(w["suite"] == said[1] for w in wishes)):
            return []
        wishes.append({"suite": said[1], "cases": int(said[2]),
                       "seconds": float(said[3]),
                       "tests": OWED if owed else said[5]})
    return wishes


def _amount(value, kinds=(int, float)) -> bool:
    return type(value) in kinds and math.isfinite(value) and value >= 0


def declared(card) -> list:
    """The stored STOP's own raises, or `[]`; one damaged entry voids all."""
    if str(card.get("review_verdict") or "") != "stop":
        return []
    try:
        record = json.loads(str(card.get("review_rubric") or ""))
    except (ValueError, RecursionError):
        return []
    tip = str(card.get("review_tip") or "")
    if not tip or not isinstance(record, dict) or record.get("tip") != tip:
        return []
    rows = record.get("limits")
    if not isinstance(rows, list) or not all(
            isinstance(r, dict) and isinstance(r.get("suite"), str)
            and r["suite"] in PARTS and isinstance(r.get("tests"), str)
            and r["tests"] and _amount(r.get("cases"), (int,))
            and _amount(r.get("seconds")) for r in rows):
        return []
    return rows


def stop_state(card, raises, open_ids, tip) -> str:
    """What a stopped card's limits wait for (`merges.LIMITS_STOP_WORDS`), or
    `""` for an ordinary stop. `tip` is the branch as it stands. Pure."""
    wishes = declared(card)
    if not wishes:
        return ""
    if tip != card.get("review_tip"):      # "" (unreadable) included
        return "changed"
    found = set()
    for wish in wishes:
        row = next((r for r in raises
                    if (r["card"], r["branch"], r["suite"], r["tests"])
                    == (str(card.get("id")), str(card.get("worktree_branch")),
                        wish["suite"], wish["tests"])
                    and wish["tests"] != OWED
                    and r["cases"] >= wish["cases"]
                    and r["seconds"] >= wish["seconds"]), None)
        stage = row["stage"] if row else ""
        # No question of the person's stands for it: the answer is no.
        found.add({"allowed": "approved"}.get(stage)
                  or ("waiting" if stage == "asking" and row["id"] in open_ids
                      else "refused"))
    return next(s for s in ("refused", "waiting", "approved") if s in found)


def quoted_raise(quote, lines, offered, now) -> tuple:
    """`(sentence, line)` where `quote` stands in a line the person typed
    lately that asks for a higher test limit and denies nothing, else
    `("", None)`. A button's text is not the person's. Pure."""
    quote = chief_waiting.folded_words(quote).casefold()
    if not quote:
        return "", None
    wanted = re.compile(r"(?<!\w)" + re.escape(quote) + r"(?!\w)")
    for line in reversed(lines):
        age = now - line.at
        if not (-chief_waiting.FUTURE_SLACK_SECONDS <= age <= QUOTE_SECONDS):
            continue
        if chief_waiting.folded_words(line.text).casefold() in offered:
            continue
        parts = [chief_waiting.folded_words(s)
                 for s in chief.sentences(line.text)]
        spans, at = [], 0
        for part in parts:
            spans.append((at, at + len(part.casefold())))
            at = spans[-1][1] + 1
        for found in wanted.finditer(" ".join(p.casefold() for p in parts)):
            around = " ".join(
                part for part, (start, end) in zip(parts, spans)
                if start < found.end() and end > found.start())
            if not _DENIAL.search(around) and chief.raise_question(around):
                return around, line
    return "", None


def read_raises(data) -> list:
    """The record's rows; anything damaged is no yes."""
    rows = data.get("raises") if isinstance(data, dict) else None
    return [r for r in rows if isinstance(r, dict)
            and all(isinstance(r.get(k), str) and r[k] for k in (
                "id", "card", "branch", "tests", "suite", "stage"))
            and r["suite"] in PARTS and r["stage"] in STAGES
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

    def _limits_asking(self, ask_id) -> bool:
        """Whether `ask_id` is a limit question still waiting."""
        return bool(ask_id) and any(
            r["id"] == ask_id and r["stage"] == "asking"
            for r in self._limits())

    def _limits_chat(self, item: dict, option: int, picks, text: str,
                     heard) -> bool:
        """Whether this chat pick may answer a limit question: the exact pick
        a line Dark Army carried in was allowed, option 1 or 2, spent here."""
        ident = item.get("id")
        if not (isinstance(heard, chief_waiting.Heard) and heard.counts
                and option in (1, 2) and not text and not picks
                and heard.allowed.get(ident) == (option, "", ())
                and self._limits_asking(ident)):
            return False
        del heard.allowed[ident]
        return True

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

    def _refuse_raise(self, via: str) -> str:
        """The one answer to a request for a higher limit, counted."""
        try:
            self.track_event("test_limit_refused", {"via": via})
        except Exception:
            logger.debug("could not count a refused raise", exc_info=True)
        return chief.RAISE_REFUSAL

    async def _limits_quote(self, session_id: str, word: str) -> tuple:
        """`(sentence, digest)` of the person's own words in the Chief Agent's
        chat, `("", "")` where they are not there or it cannot be read."""
        def look():
            data = self._chief_waiting_bytes(session_id)
            if data is None:
                return "", ""
            lines = data.split(b"\n")
            offered = chief_waiting.offered_choices(chief_waiting.said_text(
                chief_waiting.said_records(lines, 0, len(data) + 1), 0))
            sentence, line = quoted_raise(
                word, list(chief_waiting.person_lines(lines)), offered,
                time.time())
            return (sentence, chief_waiting.words_digest(
                line.ident + "|" + line.text)) if line else ("", "")

        try:
            return await asyncio.get_running_loop().run_in_executor(None, look)
        except Exception:
            logger.warning("could not read the person's words", exc_info=True)
            return "", ""

    async def _limits_file(self, session_id: str, wish: str,
                           persons_word: str = "") -> tuple:
        """The Chief Agent files one wish. The answer is no
        (`chief.RAISE_REFUSAL`) unless the person's own sentence asking for it
        stands in his chat, or it was let in before. That sentence opens only
        the question; the words, the two answers and the lane are Dark
        Army's, so a yes is a yes to exactly these numbers. A refusal changes
        nothing."""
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
        sentence, digest = (await self._limits_quote(session_id, persons_word)
                            if persons_word.strip() else ("", ""))
        # Read after the awaits, and used with none before it is stored.
        state = self._chief_state()
        mine = [r for r in self._limits()
                if (r["branch"], r["suite"]) == (branch, suite)]
        if any(r["stage"] == "asking" and r["id"] == a.get("id")
               for r in mine for a in state.get("open_asks") or []):
            return False, "that question is already waiting for the person"
        card_id = NO_CARD if card is None else str(card["id"])
        same = next((r for r in mine
                     if (r["card"], r["tests"]) == (card_id, said[5])), None)
        covered = bool(same) and (same["cases"] >= int(said[2])
                                  and same["seconds"] >= float(said[3]))
        if covered and same["stage"] == "allowed":
            return False, ("the person already said yes to exactly this; "
                           "nothing to file")
        lower = bool(same) and same["stage"] == "asking" and (
            int(said[2]) <= same["cases"]
            and float(said[3]) <= same["seconds"])
        # Sentences the person has already said no over.
        spent = [w for r in mine for w in [
            r.get("word") if r["stage"] == "refused" else "",
            *(r.get("spent") or ())] if w]
        if not lower:
            if not sentence or digest in spent or any(
                    r.get("word") == digest
                    and (r["branch"] != branch or r["stage"] == "refused")
                    or digest in (r.get("spent") or ())
                    for r in self._limits()):
                return False, self._refuse_raise("filed")
        row = {"id": secrets.token_hex(4), "card": card_id,
               "branch": branch, "suite": suite, "cases": int(said[2]),
               "seconds": float(said[3]), "tests": said[5],
               "stage": "asking", "at": time.time()}
        word = digest or str((same or {}).get("word") or "")
        if word:
            row["word"] = word
        if spent:
            row["spent"] = spent[-20:]
        about = f"The agent's reason: {plain(reason)}"
        if sentence:
            about = f"You wrote: {chief._clip(plain(sentence), 110)} {about}"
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
            "about": chief._clip(about, chief.GIST_CHARS),
            "options": [
                {"label": YES, "detail": "Once, for these tests only."},
                {"label": NO, "detail": other}],
            "at": row["at"], "lane": "risky", "source": "chief",
            "group": "chief", "group_label": chief.NAME, "expires_at": 0.0,
            "card_id": "", "reminded": False, "questions": [], "ready": "",
            "link": "", "ready_key": ""})
        await self._limits_save(
            [r for r in self._limits() if r not in mine] + [row])
        await self._publish_board()
        return True, row["id"]

    def _limits_dismissed(self, ask_id: str) -> None:
        """A Dismiss is a no, kept at once: the question is never filed again
        as a lost one."""
        if not self._limits_asking(ask_id):
            return
        self.__dict__["_limit_raises"] = [
            {**r, "stage": "refused", "at": time.time()}
            if r["id"] == ask_id else r for r in self._limits()]

        async def save():
            # The list as it stands then: a later yes or no is kept.
            await self._limits_save(self._limits())

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self.__dict__["_limits_dismiss_task"] = loop.create_task(save())

    async def _limits_answered(self, ask_id: str, *, option: int, typed: bool,
                               bulk: bool) -> None:
        """Only the first answer, by a press or by the person's own line in
        the chat (`_limits_chat`), is a yes; typed words are none. Anything
        else is kept as `refused`, so the card can say so."""
        if not any(r["id"] == ask_id for r in self._limits()):
            return
        yes = option == 1 and not typed and not bulk
        stage = "allowed" if yes else "refused"
        await self._limits_save([
            {**r, "stage": stage, "at": time.time()} if r["id"] == ask_id
            else r for r in self._limits()])
        await self._publish_board()

    def _limits_stop(self, card: dict) -> str:
        """`stop_state` of one card now, for the snapshot. Executor: at most
        two ref files and, before the Chief Agent's state is loaded, the
        queue's file; only for a stop that named its raises."""
        if str(card.get("merge_state") or "") == "merged" or not declared(card):
            return ""
        state = self.__dict__.get("_chief")
        asks = (list(state.get("open_asks") or []) if state is not None
                else chief.load_queue(paths.CHIEF_QUEUE_PATH))
        root = str(card.get("root") or "")
        return stop_state(
            card, self._limits(),
            {a.get("id") for a in asks if isinstance(a, dict)},
            git_fingerprint.branch_tip(
                dispatch.normalise_root(root) if root else "",
                str(card.get("worktree_branch") or "")))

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
