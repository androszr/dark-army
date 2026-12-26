"""Side-by-side Review & merge (`docs/card-worktrees.md`, *Review and
merge*): who may start a review beside another, who lands next, what a
landing does when it cannot, and the sentences the card draws meanwhile.

Only for a project that is *side by side* (`_side_by_side_sync`): Dark Army's
own checkout with the landing check Dark Army wrote, so the whole host suite
runs on the very commit the main line moves to. Everywhere else every method
here answers "nothing to add" and the one-at-a-time line stands.

The decisions about the same part of the code are `merge_overlap`'s. The
relation is worked out on the executor **before** `_dispatch_lock` is taken
(`_lane_prepare`); under the lock only the remembered answer is read, and a
missing answer means related. Every map here is replaced, never mutated: the
snapshot reads them on the executor.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import shutil
import subprocess
import time

from . import (card_source, dispatch, enrollment, git_fingerprint,
               merge_overlap, merges, papercut, project_scripts,
               subprocess_env)

logger = logging.getLogger("dark-army.merge-lanes")

#: The code map's one query is given this long (0.8 s measured).
MAP_TIMEOUT_SECONDS = 20.0
#: Where `node` lives when the app's own PATH is launchd's short one.
_TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")
#: How long a waiting card may be passed by cards it could not be compared with.
PASSED_SECONDS = 4 * 3600.0
#: Answers remembered by both tips and the main line's.
_CACHE_MAX = 200
#: Cards remembered as reviewed without the whole suite, oldest dropped.
_SKIPPED_MAX = 500
_FAILED_CHECK = re.compile(r"^merge check: ([A-Za-z0-9_.-]+) failed\b",
                           re.MULTILINE)
_LOG_TAIL_BYTES = 256_000
_RERUN_PASSED = re.compile(r"^merge check: passed on rerun: (\S.*)$",
                           re.MULTILINE)
_RERUN_CARD = re.compile(r"^merge check: needs its own card: (\S.*)$",
                         re.MULTILINE)
_RERUNS_MOST = 20


def _without(table, key) -> dict:
    return {k: v for k, v in (table or {}).items() if k != key}


class MergeLanesMixin:
    """Mixed into `BobDaemon` beside the board verbs."""

    def _init_merge_lanes(self) -> None:
        #: root -> whether it was side by side at the last look.
        self._lane_roots: dict = {}
        #: (card, other card) -> (related, reason).
        self._lane_relations: dict = {}
        #: (tip, tip, main tip) -> (related, reason).
        self._lane_cache: dict = {}
        #: root -> (its refs' fingerprint, {ref: tip}). Loop only.
        self._lane_tips: dict = {}
        self._lane_titles: dict = {}
        #: card -> why its press was just held (`_queue_review_merge`).
        self._lane_held: dict = {}
        #: Cards another unfinished card waits on: they land first.
        self._lane_waited_for: frozenset = frozenset()
        #: SHIPs whose merge is under way, for a restart.
        self._review_merge_landing: dict = {}
        #: card -> pressed_at, rounds, review_seconds, beside, the next
        #: round's note.
        self._review_merge_meta: dict = {}
        #: card -> True while its reviewer was told the landing runs the
        #: whole suite. Such a card reaches main only through the landing
        #: check, by any merge.
        self._review_merge_suite_skipped: dict = {}
        #: card -> how its last landing ended short of main.
        self._landing_result: dict = {}
        #: card -> seconds its passed check took, for the landing's figures.
        self._landing_checked: dict = {}

    # -- which projects --

    def _side_by_side_sync(self, root: str) -> bool:
        """Dark Army's own checkout with Dark Army's landing check in place.
        **Executor.**"""
        own = enrollment.self_root()
        if not own or not root:
            return False
        if dispatch.normalise_root(str(root)) != dispatch.normalise_root(own):
            return False
        return project_scripts.landing_managed(own)

    async def _side_by_side(self, root: str) -> bool:
        side = await asyncio.get_running_loop().run_in_executor(
            None, self._side_by_side_sync, root)
        if root:
            self._lane_roots = {**self._lane_roots, root: side}
        return side

    def _lane_suite_skipped_set(self, cid: str, skipped: bool) -> None:
        table = _without(self._review_merge_suite_skipped, cid)
        if skipped:
            table[cid] = True
        while len(table) > _SKIPPED_MAX:
            table.pop(next(iter(table)))
        self._review_merge_suite_skipped = table

    async def _lane_landing_missing(self, root: str) -> bool:
        """Whether `<root>`'s merge check is, right now, not the landing
        check Dark Army wrote."""
        return not await asyncio.get_running_loop().run_in_executor(
            None, project_scripts.landing_managed, root)

    # -- related or not --

    def _lane_work_sync(self, root: str, base: str, tip: str):
        """The `merge_overlap.Work` from `base` to `tip`, or None when git
        could not say. **Executor.**"""
        ok, paths, _why = self._git_blocking(
            merges.argv_incoming(root, base, tip), root)
        if not ok:
            return None
        ok, diff, _why = self._git_blocking(
            merges.argv_changed_lines(root, base, tip), root,
            limit=merge_overlap.MAX_DIFF_BYTES)
        if not ok:
            return None
        return merge_overlap.work(merges.parse_paths_z(paths),
                                  diff.decode("utf-8", "replace"))

    def _lane_map_sync(self, root: str, query: str):
        """The code map's answer to `query`, or None: no map, no node, a
        timeout or anything that does not parse. An argument list, no shell.
        **Executor.**"""
        script = os.path.join(root, ".gitnexus", "run.cjs")
        if not os.path.isfile(script):
            return None
        env = subprocess_env.clean_env()
        path = os.pathsep.join(
            [p for p in (env.get("PATH", ""), *_TOOL_DIRS) if p])
        node = shutil.which("node", path=path)
        if not node:
            return None
        try:
            done = subprocess.run(
                [node, script, "cypher", query, "--repo", root], cwd=root,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=MAP_TIMEOUT_SECONDS,
                env={**env, "PATH": path})
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        if done.returncode != 0:
            return None
        return merge_overlap.parse_answer(done.stdout)

    def _lane_pair_sync(self, root: str, a, b) -> tuple:
        """`merge_overlap.related` for two `Work`s, asking the map only when
        the files do not already answer. **Executor.**"""
        answer: "list | None" = []
        if a is not None and b is not None and a.files and b.files \
                and not a.files & b.files:
            query = merge_overlap.map_query(a, b)
            if query is None:
                answer = None
            elif query:
                answer = self._lane_map_sync(root, query)
        return merge_overlap.related(a, b, answer)

    def _lane_related_sync(self, root: str, main_tip: str, tip_a: str,
                           tip_b: str) -> tuple:
        """Two cards' branches, each from where it left the main line.
        **Executor.**"""
        if not (main_tip and tip_a and tip_b):
            return True, merge_overlap.NO_MAP
        key = (tip_a, tip_b, main_tip)
        held = self._lane_cache.get(key)
        if held is not None:
            return held
        sides = []
        for tip in (tip_a, tip_b):
            ok, base, _why = self._git_blocking(
                merges.argv_merge_base(root, main_tip, tip), root)
            base = base.decode("utf-8", "replace").strip() if ok else ""
            sides.append(self._lane_work_sync(root, base, tip)
                         if merges.is_tip(base) else None)
        verdict = self._lane_pair_sync(root, *sides)
        cache = dict(self._lane_cache) if len(self._lane_cache) < _CACHE_MAX \
            else {}
        cache[key] = verdict
        self._lane_cache = cache
        return verdict

    def _lane_others(self, cid: str) -> list:
        """Every other card in flight or in a line, of any project."""
        others: list = []
        for other, entry in list((self._consults or {}).items()):
            if isinstance(entry, dict) \
                    and entry.get("purpose") == "review_merge":
                others.append(other)
        others += list(self._review_merge_pending or {})
        others += list(self._merging or {})
        others += self._review_merge_line()
        return [o for o in dict.fromkeys(others) if o != cid]

    async def _lane_prepare(self, cid: str, root: str) -> bool:
        """Work out, before the lock, how this card relates to every other
        card of its project in flight or in line. False where the project is
        not side by side."""
        if not root or not await self._side_by_side(root):
            return False
        loop = asyncio.get_running_loop()
        others = self._lane_others(cid)
        found: dict = {}
        titles = dict(self._lane_titles)
        # Taken before any tip is read, so a branch that moves later is
        # read again at the next look (`_lane_tip`).
        refs = await loop.run_in_executor(
            None, git_fingerprint.fingerprint, root)
        main_tip = mine = ""
        if others:
            trunk = await self._merge_trunk(root)
            if trunk:
                main_tip = await self._lane_tip(
                    root, f"refs/heads/{trunk}", refs)
            mine = await self._lane_card_tip(cid, root, titles, refs)
        for other in others:
            tip = await self._lane_card_tip(other, root, titles, refs)
            if tip is None:
                continue  # another project's card
            found[(cid, other)] = await loop.run_in_executor(
                None, self._lane_related_sync, root, main_tip, mine or "", tip)
        self._lane_titles = titles
        self._lane_relations = {
            **{k: v for k, v in self._lane_relations.items() if k[0] != cid},
            **found}
        return True

    async def _lane_tip(self, root: str, ref: str, refs) -> str:
        """`_merge_tip`, remembered while the repository's refs stand still
        (`refs`, the caller's `git_fingerprint`): each card in the line asks
        for every other card's tip. For the relation only; a merge reads its
        tips fresh."""
        held = self._lane_tips.get(root)
        if refs is None or held is None or held[0] != refs:
            held = (refs, {})
            if refs is not None:
                self._lane_tips = {**self._lane_tips, root: held}
        tip = held[1].get(ref)
        if not tip:
            tip = await self._merge_tip(root, ref)
            if tip:
                held[1][ref] = tip
        return tip

    async def _lane_card_tip(self, cid: str, root: str, titles: dict, refs):
        """The card's branch tip, `""` when unreadable, None for a card of
        another project. Notes its title on the way."""
        card = await self._board_call("get", cid) or {}
        where = dispatch.normalise_root(str(card.get("root") or ""))
        if where and where != root:
            return None
        titles[cid] = str(card.get("title") or "")
        branch = str(card.get("worktree_branch") or "")
        return await self._lane_tip(root, f"refs/heads/{branch}", refs) \
            if branch else ""

    # -- who may start --

    def _lane_reviewing(self, root: str, but: str = "") -> list:
        """`[(card, consult)]` of the Review & merge helpers at work in
        `root`."""
        return [
            (cid, entry) for cid, entry in list((self._consults or {}).items())
            if cid != but and isinstance(entry, dict)
            and entry.get("purpose") == "review_merge"
            and dispatch.normalise_root(str(entry.get("root") or "")) == root]

    def _lane_block(self, cid: str, root: str) -> "dict | None":
        """Why this press waits, or None when it may start now. Reads the
        remembered relations only; a missing one is related.

        It waits while a card in flight came from a build without lanes, while
        `merges.REVIEW_LANES` helpers are reviewing, or while it is related to
        a card that is reviewing, waiting to land, landing or ahead of it in
        the line."""
        def held(other: str, reason: str) -> dict:
            entry = (self._consults or {}).get(other) \
                or (self._review_merge_pending or {}).get(other) \
                or (self._merging or {}).get(other) or {}
            return {"id": other, "reason": reason,
                    "title": self._lane_titles.get(other)
                    or str(entry.get("title") or "")}

        reviewing = self._lane_reviewing(root, but=cid)
        pending = [
            (other, entry) for other, entry in
            list((self._review_merge_pending or {}).items())
            if other != cid and dispatch.normalise_root(
                str((entry or {}).get("root") or "") or root) == root]
        for other, entry in reviewing + pending:
            if not (entry or {}).get("lanes"):
                return held(other, "old")
        if len(reviewing) >= merges.REVIEW_LANES:
            return held("", "places")
        merging = [
            other for other, entry in list((self._merging or {}).items())
            if other != cid and dispatch.normalise_root(
                str((entry or {}).get("root") or "")) == root]
        line = self._review_merge_line(root)
        if cid in line:
            ahead = line[:line.index(cid)]
        elif (getattr(self, "_review_merge_rounds", None) or {}).get(cid):
            ahead = []  # Dark Army's own next round goes to the front
        else:
            ahead = line
        for other in ([c for c, _e in reviewing] + [c for c, _e in pending]
                      + merging + self._lane_ahead_holding(cid, ahead)):
            verdict = self._lane_relations.get((cid, other))
            if verdict is None or verdict[0]:
                return held(other, "related")
        return None

    def _lane_ahead_holding(self, cid: str, ahead: list) -> list:
        """The cards of `ahead` that hold this one although they only wait.
        One that could merely not be compared (`merge_overlap.CERTAIN`) holds
        nobody: whichever goes first, the other brings the main line in and is
        compared with it before it lands. After `PASSED_SECONDS` of waiting it
        is passed no more, so a big card always gets its turn."""
        now = time.time()

        def holds(other: str) -> bool:
            verdict = self._lane_relations.get((cid, other))
            if verdict is None or not verdict[0] \
                    or verdict[1] in merge_overlap.CERTAIN:
                return True
            since = self._press_since(
                (self._card_press_waiting or {}).get(other))
            return now - since >= PASSED_SECONDS

        return [other for other in ahead if holds(other)]

    # -- what is remembered about a press --

    def _lane_meta(self, cid: str) -> dict:
        return dict((self._review_merge_meta or {}).get(cid) or {})

    def _lane_meta_set(self, cid: str, **fields) -> None:
        self._review_merge_meta = {
            **(self._review_merge_meta or {}),
            cid: {**self._lane_meta(cid), **fields}}

    def _lane_meta_drop(self, cid: str) -> None:
        self._review_merge_meta = _without(self._review_merge_meta, cid)

    def _lane_note_press(self, cid: str, round_: int) -> None:
        """A person's press starts the clock and the figures afresh; a held
        press pressed again by Dark Army keeps them."""
        if int(round_ or 0) > 0 \
                or cid in (self._card_press_waiting or {}) \
                or cid in (self._review_merge_pending or {}) \
                or cid in (self._consults or {}):
            return
        self._review_merge_meta = {
            **(self._review_merge_meta or {}),
            cid: {"pressed_at": time.time()}}

    def _lane_figures(self, cid: str) -> dict:
        """`card_merged`'s four figures for a Review & merge landing, `{}`
        for any other merge."""
        if cid not in (getattr(self, "_review_merge_auto", None) or {}):
            return {}
        meta = self._lane_meta(cid)
        pressed = meta.get("pressed_at")
        if not isinstance(pressed, (int, float)) or pressed <= 0:
            return {}
        return {"beside": bool(meta.get("beside")),
                "rounds": int(meta.get("rounds") or 0),
                "ready_seconds": int(max(0.0, time.time() - pressed)),
                "review_seconds": int(meta.get("review_seconds") or 0)}

    async def _lane_log_timing(self, cid: str, root: str,
                               figures: dict) -> None:
        """One line in the app's log for a merge of Dark Army's own checkout.
        The diary keeps a day; the log keeps a week, which is what
        `tools/review_timing.py --landing` needs for twenty merges."""
        loop = asyncio.get_running_loop()
        own = await loop.run_in_executor(None, enrollment.self_root)
        if not own or dispatch.normalise_root(root) \
                != dispatch.normalise_root(own):
            return
        since = float(((self._merging or {}).get(cid) or {}).get("since")
                      or time.time())
        logger.info(
            "landing timing: card=%s at=%d ready_seconds=%d "
            "review_seconds=%d landing_seconds=%d check=%s", cid[:8],
            int(time.time()), figures.get("ready_seconds", -1),
            figures.get("review_seconds", -1),
            int(max(0.0, time.time() - since)),
            "passed" if cid in (self._landing_checked or {}) else "none")

    # -- who lands next --

    def _landing_key(self, item) -> tuple:
        cid, entry = item
        return (0 if cid in self._lane_waited_for else 1,
                self._press_since(entry))

    async def _lane_landing_order(self, pending: list) -> list:
        """The pending SHIPs with the side-by-side ones in landing order: a
        card another unfinished card waits for first, then by when its SHIP
        came. Everything else keeps its own order, ahead of them."""
        side = [(c, e) for c, e in pending if (e or {}).get("lanes")]
        if not side:
            return pending
        waited: set = set()
        for card in await self._board_call("cards") or []:
            if str(card.get("column_name") or "") != "done":
                waited.update(self._lane_blockers(card))
        self._lane_waited_for = frozenset(waited)
        return [(c, e) for c, e in pending if not (e or {}).get("lanes")] \
            + sorted(side, key=self._landing_key)

    @staticmethod
    def _lane_blockers(card: dict) -> list:
        from . import board
        return board.parse_ids(card.get("blocked_by"))

    def _landing_place(self, cid: str, root: str) -> int:
        """This SHIP's place to land, the landing under way counting first."""
        def here(entry) -> bool:
            return bool((entry or {}).get("lanes")) and dispatch.normalise_root(
                str((entry or {}).get("root") or "")) == root

        line = sorted(
            ((c, e) for c, e in list((self._review_merge_pending or {}).items())
             if here(e)), key=self._landing_key)
        place = [c for c, _e in line].index(cid) + 1
        return place + (1 if any(
            here(e) for e in list((self._merging or {}).values())) else 0)

    # -- the card's words --

    def _lane_line(self, card: dict) -> str:
        """The side-by-side sentence this card draws, or `""`. **Executor.**"""
        cid = str(card.get("id") or "")
        pending = (self._review_merge_pending or {}).get(cid)
        if pending and pending.get("lanes"):
            try:
                place = self._landing_place(cid, dispatch.normalise_root(
                    str(pending.get("root") or "")))
            except ValueError:
                return ""  # it left the line while the card was drawn
            return merges.LANDING_WAITING_LINE.format(merges.ordinal(place))
        held = (self._card_press_waiting or {}).get(cid)
        if held:
            why = held.get("held_by") or {}
            if held.get("why") != "queued":
                return ""
            if why.get("reason") == "related":
                return merges.REVIEW_WAITING_RELATED_LINE.format(
                    merges.lane_title(why.get("title")))
            if why.get("reason") == "places":
                return merges.REVIEW_WAITING_PLACE_LINE
            return ""
        entry = (self._consults or {}).get(cid) or {}
        if entry.get("purpose") != "review_merge" or not entry.get("lanes"):
            return ""
        again = self._lane_meta(cid).get("again")
        if again:
            return merges.LANDED_FIRST_NOTE.format(merges.lane_title(again))
        root = dispatch.normalise_root(str(entry.get("root") or ""))
        for _other, beside in self._lane_reviewing(root, but=cid):
            return merges.REVIEW_BESIDE_LINE.format(
                merges.lane_title(beside.get("title")))
        return ""

    # -- the landing --

    async def _lane_landed_first(self, root: str, base_tip: str,
                                 branch_tip: str) -> "str | None":
        """The title of what landed since the review and changed the same
        part as this card, or None when nothing did. The review saw the main
        line up to where the branch now leaves it."""
        ok, out, _why = await self._run_git(
            merges.argv_merge_base(root, base_tip, branch_tip), root)
        seen = out.decode("utf-8", "replace").strip() if ok else ""
        if seen == base_tip:
            return None
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, self._lane_landed_sync, root, seen, base_tip, branch_tip)

    def _lane_landed_sync(self, root: str, seen: str, base_tip: str,
                          branch_tip: str) -> "str | None":
        if not merges.is_tip(seen):
            return "another change"
        card = self._lane_work_sync(root, seen, branch_tip)
        landed = self._lane_work_sync(root, seen, base_tip)
        if not self._lane_pair_sync(root, card, landed)[0]:
            return None
        ok, out, _why = self._git_blocking(
            merges.argv_first_parents(root, seen, base_tip), root)
        landings = merges.parse_landings(out) if ok else []
        for sha, title in landings:
            one = self._lane_work_sync(root, sha + "^1", sha)
            if title and self._lane_pair_sync(root, card, one)[0]:
                return title
        return next((t for _s, t in landings if t), "another change")

    @staticmethod
    def _lane_reruns_sync(log_path: str) -> tuple:
        """`(tests that passed only when run again, those that need a card of
        their own)`, off the end of a passed check's log. **Executor.**"""
        try:
            fd = os.open(log_path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as handle:
                size = os.fstat(handle.fileno()).st_size
                handle.seek(max(0, size - _LOG_TAIL_BYTES))
                text = handle.read().decode("utf-8", "replace")
        except OSError:
            return [], []
        return tuple(
            list(dict.fromkeys(found.findall(text)))[:_RERUNS_MOST]
            for found in (_RERUN_PASSED, _RERUN_CARD))

    async def _lane_note_reruns(self, card: dict, passed: list,
                                needs_card: list) -> None:
        """The card says which tests passed only when run again, and a test
        that keeps needing it gets a Prep card, once while that is open.
        Never the reason a landing fails."""
        if not passed:
            return
        try:
            await self._board_call(
                "add_message", str(card.get("id") or ""), "bob",
                merges.RERUN_NOTE.format(", ".join(passed)), "note")
            cards = await self._board_call("cards") or []
            open_keys = {c.get("finding_key") for c in cards
                         if c.get("column_name") != "done"}
            for name in needs_card:
                key = papercut.subject_key("tool", "busy-mac-test-" + hashlib
                                           .sha256(name.encode()).hexdigest()[:12])
                if key in open_keys:
                    continue
                filed, detail = await self.create_card({
                    "title": merges.RERUN_CARD_TITLE.format(
                        name.rsplit("/", 1)[-1])[:120],
                    "summary": merges.RERUN_CARD_SUMMARY,
                    "prompt": merges.RERUN_CARD_PROMPT.format(name),
                    "project": str(card.get("project") or ""),
                    "root": str(card.get("root") or ""),
                    "column_name": "prep",
                    "author": card_source.AUTHOR_DARK_ARMY,
                    "filed_by": card_source.FILED_BY_PAPERCUT,
                    "finding_key": key,
                })
                if filed is None:
                    logger.warning("no card for a test run again: %s", detail)
        except Exception:
            logger.warning("could not note the tests run again", exc_info=True)

    @staticmethod
    def _lane_failed_check_sync(log_path: str, fallback: str) -> str:
        """Which check the log says failed first, in words. **Executor.**"""
        try:
            fd = os.open(log_path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as handle:
                size = os.fstat(handle.fileno()).st_size
                handle.seek(max(0, size - _LOG_TAIL_BYTES))
                text = handle.read().decode("utf-8", "replace")
        except OSError:
            return fallback
        found = _FAILED_CHECK.search(text)
        return merges.check_label(found.group(1)) if found else fallback

    async def _lane_put_back(self, cid: str, path: str, branch: str) -> None:
        """The folder back on its branch after a landing that records no
        stop; only a folder git will not move records one."""
        if not await self._merge_back_to_branch(path, branch):
            self._landing_result = _without(self._landing_result, cid)
            await self._merge_stop(cid, "blocked",
                                   merges.DETACHED_NOTE.format(path))

    def _lane_landing_set(self, cid: str, result: tuple) -> None:
        self._landing_result = {**(self._landing_result or {}), cid: result}

    async def _lane_after_landing(self, cid: str, landing: dict,
                                  result: tuple, done_round: int) -> None:
        """What a landing that did not reach main does next, for this card
        alone: back into the line, or its own next round, or a stop in
        words."""
        card = await self._board_call("get", cid)
        if card is None or str(card.get("column_name") or "") != "done":
            return
        kind = result[0]
        if kind == "busy":
            tries = int(landing.get("tries") or 0) + 1
            if tries >= merges.LANDING_RETRIES:
                lock = result[1] == "lock"
                await self._merge_stop(
                    cid, "blocked",
                    merges.LANDING_BUSY_NOTE if lock
                    else merges.LANDING_MOVED_NOTE,
                    reason="lock_wait" if lock else "")
                return
            entry = {k: v for k, v in landing.items() if k != "held_since"}
            entry["tries"] = tries
            self._review_merge_pending = {
                **(self._review_merge_pending or {}), cid: entry}
            return
        next_round = done_round + 1
        if next_round >= merges.REVIEW_MERGE_MAX_ROUNDS:
            logger.info("review+merge: card %s used its %d rounds; the stop "
                        "stands", cid[:8], next_round)
            if kind == "related":
                await self._merge_stop(cid, "blocked",
                                       merges.LANDING_ROUNDS_NOTE,
                                       reason="rounds")
            return
        if kind == "related":
            self._lane_meta_set(
                cid, again=result[1], red="",
                note=merges.LANDED_FIRST_NOTE.format(
                    merges.lane_title(result[1])))
        else:
            self._lane_meta_set(cid, again="", note="", red=result[1])
        task = asyncio.ensure_future(self._review_merge_next_round(
            cid, next_round, stop_if_refused=kind == "related"))
        self._merge_tasks.add(task)
        task.add_done_callback(self._merge_tasks.discard)
