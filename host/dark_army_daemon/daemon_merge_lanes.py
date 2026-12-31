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

from . import quiet_time
from . import (card_source, dispatch, enrollment, git_fingerprint,
               goals, merge_order, merge_overlap, merges, papercut, project_scripts,
               subprocess_env, work_record)

logger = logging.getLogger("dark-army.merge-lanes")

#: The code map's one query is given this long (0.8 s measured).
MAP_TIMEOUT_SECONDS = 20.0
#: And all the queries of one pair together.
MAP_BUDGET_SECONDS = 30.0
#: How long a comparison that failed is believed before it is asked again.
UNSURE_SECONDS = 60
#: A pair that timed out waits twice as long each time, up to this.
SLOW_WAIT_MAX_SECONDS = 3600
#: Answers that are a failure rather than a fact about the two cards.
_ASK_AGAIN = (merge_overlap.MAP_FAILED, merge_overlap.UNREAD)
#: Reasons counted as `merge_pair_unsure`.
_UNSURE = (merge_overlap.TOO_BIG, merge_overlap.TOO_MANY,
           merge_overlap.MAP_FAILED, merge_overlap.UNREAD)
#: The most card ids a hand order may name.
_HAND_MAX = 50
#: The longest reason a Lead may give a card's place (`merges.public_text`).
_REASON_MAX = 80
#: Where `node` lives when the app's own PATH is launchd's short one.
_TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")
#: How long a waiting card may be passed by cards it could not be compared with.
PASSED_SECONDS = 4 * 3600.0
#: Answers remembered by both tips and the main line's.
_CACHE_MAX = 200
#: Cards remembered as reviewed without the whole suite, oldest dropped.
_SKIPPED_MAX = 500
_LOG_TAIL_BYTES = 256_000
_CARRIED = (b"merge check: skipped ", b"merge check: carried ")
_RERUN_PASSED = re.compile(r"^merge check: passed on rerun: (\S.*)$",
                           re.MULTILINE)
_TIMING_RED = re.compile(r"^merge check: timing test failed, not counted: "
                         r"(\S.*)$", re.MULTILINE)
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
        #: The same key -> (verdict, until) of a comparison that failed.
        self._lane_unsure: dict = {}
        #: root -> when its code map last ran out of time.
        self._lane_map_down: dict = {}
        #: The same key -> how often this pair ran the map out of time.
        self._lane_map_slow: dict = {}
        self._lane_clock = time.monotonic
        #: card -> (other, why) last written to the log.
        self._lane_said: dict = {}
        #: (pair, reason) already counted.
        self._lane_tracked: set = set()
        #: root -> (its refs' fingerprint, {ref: tip}). Loop only.
        self._lane_tips: dict = {}
        self._lane_titles: dict = {}
        #: card -> why its press was just held (`_queue_review_merge`).
        self._lane_held: dict = {}
        #: card -> (cards waiting for it, its priority, what it waits for),
        #: and root -> the ids a Lead put in order. Replaced whole: the
        #: snapshot reads them on the executor.
        self._line_facts: dict = {}
        self._merge_hand_order: dict = {}
        #: card -> the Lead's words for why its place waits. Replaced whole.
        self._merge_hold_reasons: dict = {}
        #: Whether the Chief Agent is open, so a Lead can be told. Composed on
        #: the loop (`_publish_board`), read by the snapshot.
        self._merge_chief_open = False
        #: SHIPs whose merge is under way, for a restart.
        self._review_merge_landing: dict = {}
        #: card -> pressed_at, rounds, review_seconds, beside, the next
        #: round's note.
        self._review_merge_meta: dict = {}
        #: card -> True while its reviewer was told the landing runs the
        #: whole suite. Such a card reaches main only through the landing
        #: check, by any merge.
        self._review_merge_suite_skipped: dict = {}
        #: card -> the cause, the reviewed tip and the note of a stop that
        #: was the machine's (`merges.kept_review`).
        self._review_merge_kept: dict = {}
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

    async def _lane_keep_review(self, cid: str, cause: str, tip: str) -> None:
        """The stop now standing on the card was the machine's: its passed
        review still counts. Called **after** the stop was recorded, because
        the record holds the note that stands."""
        card = await self._board_call("get", cid) or {}
        record = {"cause": cause, "tip": str(tip or ""),
                  "note": str(card.get("merge_note") or "")}
        table = _without(self._review_merge_kept, cid)
        kept = merges.kept_review(card, record)
        if kept:
            table[cid] = record
        while len(table) > _SKIPPED_MAX:
            table.pop(next(iter(table)))
        self._review_merge_kept = table
        await self._save_review_merge_state()
        if kept:
            self.track_event("merge_review_kept", {"cause": cause})

    def _lane_drop_kept(self, cid: str) -> None:
        self._review_merge_kept = _without(self._review_merge_kept, cid)

    async def _lane_land_kept(self, card: dict, root: str, cause: str,
                              now_tip: str) -> "tuple | None":
        """A press on a card whose review was kept: `(ok, detail)`, or None
        when it needs a full review after all. Never a merge without `lanes`:
        the reviewer left the whole suite to the landing check."""
        cid = str(card.get("id") or "")
        record = self._review_merge_kept.get(cid)
        if now_tip != str(card.get("review_tip") or "") \
                or not await self._side_by_side(root) \
                or await asyncio.get_running_loop().run_in_executor(
                    None, self._merge_manual_refusal, card):
            self._lane_drop_kept(cid)
            await self._save_review_merge_state()
            self.track_event("merge_kept_review_pressed",
                             {"outcome": "reviewed_again", "cause": cause})
            return None
        # Under the lock a reviewer opens under, so two presses at once make
        # one landing and never a landing beside a review.
        async with self._dispatch_lock:
            if record is None or self._review_merge_kept.get(cid) != record:
                # Another press used it while this one was on its way.
                return False, merges.REVIEW_MERGE_PENDING_REFUSAL
            refusal = self._arm_reviewed_tip(card, root, now_tip)
            if refusal:
                return False, refusal
            self._lane_drop_kept(cid)
        # On disk before the stop goes: a crash in between leaves a landing.
        await self._save_review_merge_state()
        if merges.kept_review(await self._board_call("get", cid), record):
            await self._board_call("record_merge", cid, "", "")
        await self._publish_board()
        self._schedule_agents_push()
        self.track_event("merge_kept_review_pressed",
                         {"outcome": "landing", "cause": cause})
        return True, merges.KEPT_REVIEW_PRESS_NOTE

    def _arm_reviewed_tip(self, card: dict, root: str, tip: str) -> str:
        """Put a version that was already reviewed in the landing line, with
        the landing's own checks. `""`, or the refusal when the card got
        there, or to a review or a merge, meanwhile. No `await`: the look and
        the write are one step."""
        cid = str(card.get("id") or "")
        if cid in (self._review_merge_pending or {}) \
                or cid in (self._review_merge_landing or {}):
            return merges.REVIEW_MERGE_PENDING_REFUSAL
        if cid in (self._consults or {}):
            return merges.REVIEW_RUNNING_REFUSAL
        if cid in (getattr(self, "_merging", None) or {}):
            return merges.MERGE_RUNNING_REFUSAL
        if self._batch_of(cid):
            return merges.REVIEW_BATCH_MEMBER_REFUSAL
        self._review_merge_pending = {
            **(self._review_merge_pending or {}),
            cid: {"tip": tip, "session_id": "", "since": time.time(),
                  "round": 0, "root": root, "lanes": True,
                  "title": str(card.get("title") or "")}}
        return ""

    async def _lane_landing_missing(self, root: str) -> bool:
        """Whether `<root>`'s merge check is, right now, not the landing
        check Dark Army wrote."""
        return not await asyncio.get_running_loop().run_in_executor(
            None, project_scripts.landing_managed, root)

    # -- related or not --

    def _lane_work_sync(self, root: str, base: str, tip: str) -> tuple:
        """`(work, why)`: the `merge_overlap.Work` from `base` to `tip`, or
        None with the reason git could not say. **Executor.**"""
        def failed(why) -> tuple:
            return None, (merge_overlap.TOO_BIG
                          if why == work_record.TOO_MUCH_REASON
                          else merge_overlap.UNREAD)

        ok, paths, why = self._git_blocking(
            merges.argv_incoming(root, base, tip), root)
        if not ok:
            return failed(why)
        ok, diff, why = self._git_blocking(
            merges.argv_changed_lines(root, base, tip), root,
            limit=merge_overlap.MAX_DIFF_BYTES)
        if not ok:
            return failed(why)
        return merge_overlap.work(merges.parse_paths_z(paths),
                                  diff.decode("utf-8", "replace")), ""

    def _lane_map_sync(self, root: str, query: str,
                       timeout: float = MAP_TIMEOUT_SECONDS):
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
                stderr=subprocess.DEVNULL, timeout=timeout,
                env={**env, "PATH": path})
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        if done.returncode != 0:
            return None
        return merge_overlap.parse_answer(done.stdout)

    def _lane_pair_sync(self, root: str, a, b, why: str = "",
                        hold: bool = False,
                        slow: "list | None" = None) -> tuple:
        """`merge_overlap.related` for two `Work`s, asking the map only when
        the files do not already answer. `why` is what a side that could not
        be read said. With `hold`, a map that ran out of time for this root
        under `UNSURE_SECONDS` ago is not asked. A failure that was a timeout
        or a spent budget starts that hold and is noted in `slow`; a fast one
        does neither. **Executor.**"""
        answer: "list | None" = []
        if a is not None and b is not None and a.files and b.files \
                and not a.files & b.files:
            queries, why = merge_overlap.map_queries(a, b)
            if why:
                answer = None
            down = self._lane_map_down.get(root)
            if hold and queries and down is not None \
                    and self._lane_clock() - down < UNSURE_SECONDS:
                answer, why, queries = None, merge_overlap.MAP_FAILED, []
            deadline = time.monotonic() + MAP_BUDGET_SECONDS
            for query in queries:
                left = deadline - time.monotonic()
                given = min(MAP_TIMEOUT_SECONDS, left)
                began = self._lane_clock()
                got = self._lane_map_sync(root, query, timeout=given) \
                    if left > 0 else None
                if got is None:
                    answer, why = None, merge_overlap.MAP_FAILED
                    if left <= 0 or self._lane_clock() - began >= given:
                        self._lane_map_down = {
                            **self._lane_map_down, root: self._lane_clock()}
                        if slow is not None:
                            slow.append(True)
                    break
                answer += got
        return merge_overlap.related(a, b, answer, why)

    def _lane_related_sync(self, root: str, main_tip: str, tip_a: str,
                           tip_b: str) -> tuple:
        """Two cards' branches, each from where it left the main line. A
        comparison that failed is asked again after `UNSURE_SECONDS`. A map
        that ran out of time is not asked about any other pair of the root
        until then, so a hanging map costs one `MAP_BUDGET_SECONDS`, not one
        per pair; the pair it ran out on waits longer than the root does,
        twice as long each time, so the others get asked. **Executor.**"""
        if not (main_tip and tip_a and tip_b):
            return True, merge_overlap.UNREAD
        key = (tip_a, tip_b, main_tip)
        held = self._lane_cache.get(key)
        if held is not None:
            return held
        unsure = self._lane_unsure.get(key)
        if unsure is not None and self._lane_clock() < unsure[1]:
            return unsure[0]
        sides, whys = [], []
        for tip in (tip_a, tip_b):
            ok, base, _why = self._git_blocking(
                merges.argv_merge_base(root, main_tip, tip), root)
            base = base.decode("utf-8", "replace").strip() if ok else ""
            work, why = self._lane_work_sync(root, base, tip) \
                if merges.is_tip(base) else (None, merge_overlap.UNREAD)
            sides.append(work)
            whys.append(why)
        slow: list = []
        verdict = self._lane_pair_sync(
            root, *sides, why=next(filter(None, whys), ""), hold=True,
            slow=slow)
        again = verdict[1] in _ASK_AGAIN
        table = self._lane_unsure if again else self._lane_cache
        table = dict(table) if len(table) < _CACHE_MAX else {}
        if again:
            table[key] = (verdict, self._lane_ask_again_at(
                root, key, verdict[1], bool(slow)))
        else:
            table[key] = verdict
        if again:
            self._lane_unsure = table
        else:
            self._lane_cache = table
        return verdict

    def _lane_ask_again_at(self, root: str, key: tuple, why: str,
                           slow: bool) -> float:
        """When a failed comparison is asked again, on `_lane_clock`."""
        now = self._lane_clock()
        if slow:
            table = dict(self._lane_map_slow) \
                if len(self._lane_map_slow) < _CACHE_MAX else {}
            table[key] = times = table.get(key, 0) + 1
            self._lane_map_slow = table
            return now + min(UNSURE_SECONDS * 2 ** min(times, 10),
                             SLOW_WAIT_MAX_SECONDS)
        down = self._lane_map_down.get(root)
        if why == merge_overlap.MAP_FAILED and down is not None \
                and now - down < UNSURE_SECONDS:
            # Held with the root (or failed fast while it was): no longer
            # than the root is.
            return down + UNSURE_SECONDS
        return now + UNSURE_SECONDS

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
        # A joined group is related to another card when any pair of their
        # members is (`daemon_review_batch`).
        group = getattr(self, "_batch_of", lambda _cid: None)
        ours = [mine]
        for member in (group(cid) or {}).get("cards", ())[1:] if others else ():
            ours.append(await self._lane_card_tip(member, root, titles, refs))
        for other in others:
            theirs = (group(other) or {}).get("cards") or [other]
            for one in theirs:
                tip = await self._lane_card_tip(one, root, titles, refs)
                if tip is None:
                    continue  # another project's card
                for own in ours:
                    verdict = await loop.run_in_executor(
                        None, self._lane_related_sync, root, main_tip,
                        own or "", tip)
                    held = found.get((cid, other))
                    if held is None or not held[0]:
                        found[(cid, other)] = verdict
        for (_cid, other), verdict in found.items():
            self._lane_count_unsure(cid, other, verdict[1])
        self._lane_titles = titles
        self._lane_relations = {
            **{k: v for k, v in self._lane_relations.items() if k[0] != cid},
            **found}
        return True

    def _lane_count_unsure(self, cid: str, other: str, reason: str) -> None:
        """`merge_pair_unsure`, once per pair and reason. Loop."""
        if reason not in _UNSURE:
            return
        seen = (frozenset((cid, other)), reason)
        if seen in self._lane_tracked:
            return
        if len(self._lane_tracked) >= _CACHE_MAX:
            self._lane_tracked = set()
        self._lane_tracked.add(seen)
        self.track_event("merge_pair_unsure", {"reason": reason})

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
        the line (`_lane_ahead_holding` says which of those ahead)."""
        def held(other: str, reason: str, why: str = "") -> dict:
            entry = (self._consults or {}).get(other) \
                or (self._review_merge_pending or {}).get(other) \
                or (self._merging or {}).get(other) or {}
            found = {"id": other, "reason": reason,
                     "title": self._lane_titles.get(other)
                     or str(entry.get("title") or "")}
            if why:
                found["why"] = why
                self._lane_say(cid, other, why)
            return found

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
        if cid not in line:
            if (getattr(self, "_review_merge_rounds", None) or {}).get(cid):
                line = [cid]  # Dark Army's own next round goes to the front
            else:
                line = self._review_merge_line(root, joining=cid)
        ahead = line[:line.index(cid)]
        for other in ([c for c, _e in reviewing] + [c for c, _e in pending]
                      + merging + self._lane_ahead_holding(cid, ahead)):
            verdict = self._lane_relations.get((cid, other))
            if verdict is None or verdict[0]:
                return held(other, "related",
                            "not_compared" if verdict is None
                            else verdict[1])
        return None

    def _lane_ahead_holding(self, cid: str, ahead: list) -> list:
        """The cards of `ahead` that hold this one although they only wait.
        One that could merely not be compared (`merge_overlap.CERTAIN`) holds
        nobody: whichever goes first, the other brings the main line in and is
        compared with it before it lands. Never passed: one placed by hand, one
        this card waits for, and one that has waited `PASSED_SECONDS`. (The
        line's order may still put a later card ahead of it, until
        `merge_order.DAY_SECONDS`.)"""
        now = time.time()
        by_hand = {i for ids in (self._merge_hand_order or {}).values()
                   for i in ids}
        waits_for = (self._line_facts.get(cid) or (0, 0, ()))[2]

        def holds(other: str) -> bool:
            if other in by_hand or other in waits_for:
                return True
            verdict = self._lane_relations.get((cid, other))
            if verdict is None or not verdict[0] \
                    or verdict[1] in merge_overlap.CERTAIN:
                return True
            since = self._press_since(
                (self._card_press_waiting or {}).get(other))
            return now - since >= PASSED_SECONDS

        return [other for other in ahead if holds(other)]

    def _lane_say(self, cid: str, other: str, why: str) -> None:
        """One line per change of why a card waits. Short ids only."""
        if self._lane_said.get(cid) == (other, why):
            return
        if len(self._lane_said) >= _CACHE_MAX:
            self._lane_said = {}
        self._lane_said[cid] = (other, why)
        logger.info("review+merge: card %s waits for %s (%s)", cid[:8],
                    other[:8], why)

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

    async def _line_facts_refresh(self) -> None:
        """Read what the order needs off the board: for every card, how many
        cards not in Done name it in `blocked_by`, its priority and what it
        waits for. Loop; the count runs on the executor."""
        if self._board is None:
            return
        cards = await self._board_call("cards") or []
        self._line_facts = await asyncio.get_running_loop().run_in_executor(
            None, self._line_facts_count, cards)

    def _line_facts_count(self, cards: list) -> dict:
        """Pure. A priority that is not a number is 0."""
        waiting: dict = {}
        behind: dict = {}
        for card in cards:
            cid = str(card.get("id") or "")
            behind[cid] = tuple(self._lane_blockers(card))
            if str(card.get("column_name") or "") != "done":
                for other in set(behind[cid]):
                    waiting[other] = waiting.get(other, 0) + 1
        found: dict = {}
        for card in cards:
            cid = str(card.get("id") or "")
            try:
                priority = int(card.get("priority") or 0)
            except (TypeError, ValueError):
                priority = 0
            found[cid] = (waiting.get(cid, 0), priority, behind[cid])
        return found

    def _line_row(self, cid: str, entry, root: str = "",
                  since: "float | None" = None,
                  hand: "dict | None" = None) -> "merge_order.Row":
        """One card as `merge_order` reads it, from its entry in the line or
        among the SHIPs. A card with no facts counts as (0, 0)."""
        entry = entry if isinstance(entry, dict) else {}
        since = self._press_since(entry) if since is None else since
        try:
            again = int(entry.get("round") or 0) > 0 or since == 0.0
        except (TypeError, ValueError):
            again = since == 0.0
        where = str(entry.get("root") or root)
        if hand is None:
            hand = getattr(self, "_merge_hand_order", None) or {}
        hand = hand.get(where) or ()
        facts = getattr(self, "_line_facts", None) or {}
        waiting, priority, behind = facts.get(cid) or (0, 0, ())
        batch = getattr(self, "_batch_of", lambda _cid: None)(cid)
        if batch:
            # A group counts as its most urgent card, and waits for what any
            # of its cards waits for outside it.
            rows = [facts.get(c) or (0, 0, ()) for c in batch["cards"]]
            waiting = max(r[0] for r in rows)
            priority = max(r[1] for r in rows)
            behind = tuple(dict.fromkeys(
                i for r in rows for i in r[2] if i not in batch["cards"]))
        return merge_order.Row(
            str(cid), since=since, again=again,
            hand=hand.index(cid) if cid in hand else None,
            waiting=waiting, priority=priority, behind=behind)

    def _landing_order(self, pending: list) -> list:
        """`[(card, entry)]` of SHIPs, in the line's order."""
        table = dict(pending)
        return [(cid, table[cid]) for cid in merge_order.order(
            [self._line_row(c, e) for c, e in table.items()], time.time())]

    async def _lane_landing_order(self, pending: list) -> list:
        """The pending SHIPs with the side-by-side ones in the line's order.
        Everything else keeps its own order, ahead of them."""
        side = [(c, e) for c, e in pending if (e or {}).get("lanes")]
        if not side:
            return pending
        await self._line_facts_refresh()
        return [(c, e) for c, e in pending if not (e or {}).get("lanes")] \
            + self._landing_order(side)

    @staticmethod
    def _lane_blockers(card: dict) -> list:
        from . import board
        return board.parse_ids(card.get("blocked_by"))

    def _landing_place(self, cid: str, root: str) -> int:
        """This SHIP's place to land, the landing under way counting first."""
        def here(entry) -> bool:
            return bool((entry or {}).get("lanes")) and dispatch.normalise_root(
                str((entry or {}).get("root") or "")) == root

        line = self._landing_order(
            [(c, e) for c, e in
             list((self._review_merge_pending or {}).items()) if here(e)])
        place = [c for c, _e in line].index(cid) + 1
        return place + (1 if any(
            here(e) for e in list((self._merging or {}).values())) else 0)

    # -- the order a Lead set --

    def _merge_under_way(self, cid: str) -> bool:
        """This card's review, landing or merge is running, or it waits in a
        batch merge. A press waiting its turn is not under way."""
        head = getattr(self, "_batch_head_id", lambda c: c)(cid)
        for attr in ("_merging", "_review_merge_pending",
                     "_review_merge_landing"):
            if head in (getattr(self, attr, None) or {}):
                return True
        entry = (getattr(self, "_consults", None) or {}).get(head) or {}
        if entry.get("purpose") in ("review", "review_merge"):
            return True
        return cid in ((getattr(self, "_merge_batch", None) or {})
                       .get("queue") or [])

    def _merge_pressed(self, cid: str) -> bool:
        head = getattr(self, "_batch_head_id", lambda c: c)(cid)
        return head in (getattr(self, "_card_press_waiting", None) or {})

    def _merge_holdable(self, card) -> bool:
        """A finished card nobody pressed that can take a place in line: in
        Done, on a branch, not merged, not stopped and not under way."""
        card = card or {}
        cid = str(card.get("id") or "")
        if not cid or str(card.get("column_name") or "") != "done" \
                or not str(card.get("worktree_branch") or "") \
                or str(card.get("merge_state") or ""):
            return False
        if self._merge_under_way(cid) or self._merge_pressed(cid):
            return False
        if str(card.get("review_verdict") or "") != "stop":
            return True
        word = card.get("limits_stop") or self._limits_stop(card)
        return not merges.stopped({**card, "limits_stop": word})

    def _merge_eligible(self, card, frame: "dict | None" = None) -> bool:
        """The one rule for a held card's place, shown line and order:
        holdable, no hand check open, and Review & merge can be offered (the
        project's running merge aside). **Executor** (the gate); the gate's
        answer is remembered in `frame`."""
        if not self._merge_holdable(card) \
                or str(card.get("manual_steps") or "").strip():
            return False
        memo = frame.setdefault("eligible", {}) if frame is not None else {}
        cid = str(card.get("id") or "")
        if cid not in memo:
            memo[cid] = self._merge_offer(card)
        return memo[cid]

    def _merge_goal_runs(self, card) -> bool:
        """A running goal's finished card: Dark Army's own to merge, so no
        Lead is asked for it, until its goal will not press it again.
        **Executor** (reads the goal card)."""
        gid = str((card or {}).get("goal_id") or "")
        if (card or {}).get("goal_merging"):
            return True
        if not gid or self._board is None:
            return False
        goal = self._board.get(gid)
        return (goals.goal_merges_on(goal) and goals.auto_merge_ready(card)
                and not self._goal_merge_left_to_person(card))

    def _merge_root(self, cid: str, card) -> str:
        """The project a card's place in line is in."""
        held = (getattr(self, "_card_press_waiting", None) or {}).get(cid)
        where = str((held or {}).get("root") or "")
        return where or dispatch.normalise_root(
            str((card or {}).get("root") or ""))

    def _merge_shown_line(self, root: str, cards: dict,
                          hand: "dict | None" = None,
                          frame: "dict | None" = None) -> list:
        """The line as a person reads it: the pressed cards in their own
        order, then the cards a Lead placed that nobody pressed. `cards` is
        `{id: card}` for the placed ids. A held card holds nobody back:
        `_review_merge_line` alone decides who starts."""
        if hand is None:
            hand = getattr(self, "_merge_hand_order", None) or {}
        line = self._review_merge_line(root, hand=hand)
        return line + [cid for cid in hand.get(root) or ()
                       if cid not in line and self._merge_eligible(
                           (cards or {}).get(cid), frame)]

    def _merge_placed_cards(self, frame: "dict | None" = None) -> dict:
        """`{id: card}` for every id in the hand order, read once a frame."""
        if frame is not None and "placed" in frame:
            return frame["placed"]
        ids = [i for row in (getattr(self, "_merge_hand_order", None)
                             or {}).values() for i in row]
        cards = self._board.cards_by_id(ids) if ids and self._board else {}
        if frame is not None:
            frame["placed"] = cards
        return cards

    def _merge_first_in_line(self, cid: str, root: str, cards: dict,
                             frame: "dict | None" = None) -> bool:
        """Whether moving this waiting card to the front of the hand order
        would make it the next one: Dark Army's own next round, a dependency
        or, for a held card, any pressed card rules it out."""
        hand = getattr(self, "_merge_hand_order", None) or {}
        line = self._merge_shown_line(root, cards, frame=frame)
        if cid not in line or line[0] == cid:
            return False
        moved = {**hand, root: (cid,) + tuple(
            i for i in hand.get(root) or () if i != cid)}
        if self._merge_shown_line(root, cards, hand=moved,
                                  frame=frame)[:1] != [cid]:
            return False
        behind = ((getattr(self, "_line_facts", None) or {}).get(cid)
                  or (0, 0, ()))[2]
        return not any(other in line for other in behind)

    def _merge_why(self, cid: str) -> str:
        """Why a pressed card still waits, in a few words, or `""`."""
        held_by = self._restart_hold()
        if held_by == "quiet":
            record = self._quiet_record
            return ("waits until " + quiet_time.clock(record["until"])
                    if self._quiet_hold() == "quiet"
                    else "waits for quiet time to end")
        if held_by:
            return "waits for the restart"
        held = (getattr(self, "_card_press_waiting", None) or {}).get(cid) or {}
        if held.get("room"):
            return "waits for an account with room"
        other = str((held.get("held_by") or {}).get("title") or "")
        return f'waits for "{merges.lane_title(other)}"' if other else ""

    def _merge_spot(self, card: dict,
                    frame: "dict | None" = None) -> "dict | None":
        """A finished card's one status on the way into main, or None for a
        card that is ready, stopped or merged (their words are right
        already). **Executor** (a held card asks the gate)."""
        cid = str((card or {}).get("id") or "")
        if not cid or str(card.get("column_name") or "") != "done" \
                or str(card.get("merge_state") or "") == "merged":
            return None
        head = getattr(self, "_batch_head_id", lambda c: c)(cid)

        def spot(state, place=0, step="", since=0.0, why="", action=""):
            return {"state": state, "place": place, "step": step,
                    "since": since, "why": why, "action": action}

        merging = (getattr(self, "_merging", None) or {}).get(head)
        if merging is not None:
            note = (getattr(self, "_merge_check_notes", None) or {}).get(
                merging.get("head") or head)
            return spot("merging", step=merges.check_step(note),
                        since=float(merging.get("since") or 0.0))
        pending = (getattr(self, "_review_merge_pending", None) or {}).get(head)
        if pending is not None:
            return spot("merging", step="waits to land",
                        since=float(pending.get("since") or 0.0))
        entry = (getattr(self, "_consults", None) or {}).get(head) or {}
        if entry.get("purpose") in ("review", "review_merge"):
            return spot("reviewing",
                        since=float(entry.get("started") or 0.0))
        place = self._review_merge_place(card)
        if place:
            root = self._merge_root(head, card)
            first = self._merge_first_in_line(
                head, root, self._merge_placed_cards(frame), frame)
            return spot("line", place=place, why=self._merge_why(head),
                        action="next" if first else "")
        if not self._merge_eligible(card, frame):
            return None
        lead = (getattr(self, "_card_leads", None) or {}).get(cid)
        root = self._merge_root(cid, card)
        placed = cid in ((getattr(self, "_merge_hand_order", None) or {})
                         .get(root) or ())
        if not placed and not lead:
            return None
        cards = self._merge_placed_cards(frame)
        line = self._merge_shown_line(root, cards, frame=frame) \
            if placed else []
        place = line.index(cid) + 1 if cid in line else 0
        why, action = "", ""
        if lead:
            why = (getattr(self, "_merge_hold_reasons", None) or {}).get(cid, "")
            if place and getattr(self, "_merge_chief_open", False) \
                    and not self._merge_goal_runs(card) \
                    and self._merge_first_in_line(cid, root, cards, frame):
                action = "next"
        elif place:
            action = "review_merge"
        return spot("held", place=place, why=why, action=action)

    def _merge_offer(self, card: dict) -> bool:
        """Whether Review & merge could be offered on a card nobody pressed,
        from the gate's remembered answers (no git). Another card's merge in
        the project does not count: a place in line outlasts it.
        **Executor.**"""
        try:
            return self._merge_gate_sync(
                card, busy=False, cached=True, open_ok=True,
                landing_ok=True)[0] in ("", merges.PROJECT_MERGING_REFUSAL)
        except Exception:
            logger.debug("review_merge_offered could not be decided",
                         exc_info=True)
            return False

    async def set_merge_order(self, ids, reasons=None) -> tuple:
        """`order_merges`: finished cards, first to last, by hand, pressed or
        not, with a short reason each where given; an empty list goes back to
        the rule. Starts nothing. `(ok, detail)`; a refusal changes
        nothing."""
        if not isinstance(ids, list) or len(ids) > _HAND_MAX \
                or not all(isinstance(i, str) and 0 < len(i) <= 64
                           for i in ids):
            return False, (f"give card_ids: up to {_HAND_MAX} card ids, first "
                           "to last, or an empty list to go back to the rule")
        reasons = [] if reasons is None else reasons
        if not isinstance(reasons, list) or len(reasons) > len(ids) \
                or not all(isinstance(r, str) for r in reasons):
            return False, ("reasons is a list of short lines beside card_ids, "
                           "no longer than it; nothing was changed")
        if not ids:
            self._merge_hand_order = {}
            self._merge_hold_reasons = {}
            return await self._hand_order_done(
                0, "the merge line is back to its own order", 0, 0)
        if len(set(ids)) != len(ids):
            return False, "a card is named twice; nothing was changed"
        roots: set = set()
        held: list = []
        for cid in ids:
            card = await self._board_call("get", cid) or {}
            name = str(card.get("title") or cid)
            entry = (self._card_press_waiting or {}).get(cid) or {}
            if entry.get("verb") == "review_merge" \
                    and entry.get("why") == "queued":
                roots.add(str(entry.get("root") or "")
                          or dispatch.normalise_root(
                              str(card.get("root") or "")))
                continue
            if cid in (self._review_merge_pending or {}) \
                    or cid in (self._merging or {}):
                return False, (f"'{name}' is landing already; nothing was "
                               "changed")
            if ((self._consults or {}).get(cid) or {}).get("purpose") \
                    in ("review", "review_merge"):
                return False, (f"'{name}' is being reviewed already; nothing "
                               "was changed")
            if not await asyncio.get_running_loop().run_in_executor(
                    None, self._merge_eligible, card):
                return False, (f"'{name}' is not waiting in the merge line and "
                               "is no finished card that can take a place; "
                               "nothing was changed")
            held.append(cid)
            roots.add(dispatch.normalise_root(str(card.get("root") or "")))
        if len(roots) != 1:
            return False, ("those cards are of two projects; name one "
                           "project's cards. Nothing was changed")
        root = roots.pop()
        # Asked again with no await before the store: a card may have started
        # or left while the others were read.
        now_waiting = set(self._review_merge_line())
        if not all(self._merge_under_way(cid) is False
                   and not self._merge_pressed(cid) if cid in held
                   else cid in now_waiting for cid in ids):
            return False, ("a card left the merge line while this was being "
                           "read; nothing was changed. Try again")
        hand = dict(self._merge_hand_order or {})
        # Another Lead's placed cards keep their places behind these; a
        # pressed card not named falls back to the rule.
        kept = [i for i in hand.get(root) or ()
                if i not in ids and not self._merge_pressed(i)]
        hand[root] = (tuple(ids) + tuple(kept))[:_HAND_MAX]
        words_by_id = {k: v for k, v in
                       (self._merge_hold_reasons or {}).items()
                       if k not in ids}
        given = 0
        for n, cid in enumerate(ids):
            reason = merges.public_text(
                reasons[n] if n < len(reasons) else "", _REASON_MAX)
            if reason and cid in held:
                words_by_id[cid] = reason
                given += 1
        self._merge_hand_order = hand
        self._merge_hold_reasons = words_by_id
        await self._line_facts_refresh()
        cards = await self._board_call("cards_by_id", list(hand[root])) or {}
        line = await asyncio.get_running_loop().run_in_executor(
            None, self._merge_shown_line, root, cards, None, {})
        names: dict = {}
        for cid in line:
            card = await self._board_call("get", cid) or {}
            names[cid] = merges.lane_title(card.get("title"))
        words = "the merge line is now: " + "; ".join(
            f"{n}. {names[cid]}" for n, cid in enumerate(line, 1))
        for cid in line:
            for other in (self._line_facts.get(cid) or (0, 0, ()))[2]:
                if other in line and cid in ids \
                        and line.index(other) < line.index(cid) \
                        and (other not in ids
                             or ids.index(other) > ids.index(cid)):
                    words += (f". {names[cid]} stays behind {names[other]}, "
                              "which it waits for")
        return await self._hand_order_done(len(ids), words, len(held), given)

    async def _hand_order_done(self, count: int, words: str, held: int,
                               reasons: int) -> tuple:
        await self._save_review_merge_state()
        await self._publish_board()
        self.track_event("merge_line_ordered",
                         {"cards": count, "cleared": not count,
                          "held": held, "reasons": reasons})
        return True, words

    # -- Do next --

    async def merge_card_next(self, card_id: str, before_id: str = "first",
                              by: str = "mac") -> tuple:
        """Do next: a waiting finished card goes to the front of the line.
        Reorders only; presses nothing. A held card's Lead is told once
        (`_coordination_pass`), so the paired bot (`by`) may not move one.
        `(ok, detail)`."""
        if before_id != "first":
            return False, "a finished card can only be moved to the front"
        card = await self._board_call("get", card_id)
        if card is None:
            return False, "no such card"
        await self._line_facts_refresh()
        name = merges.lane_title(card.get("title"))
        cid = getattr(self, "_batch_head_id", lambda c: c)(str(card_id))
        compose = getattr(self, "_compose_card_leads", None)
        if compose is not None:
            self._card_leads = compose()
        chief_open = getattr(self, "_chief_session_id", None)
        self._merge_chief_open = bool(chief_open and chief_open())
        loop = asyncio.get_running_loop()
        spot = await loop.run_in_executor(None, self._merge_spot, card, {})
        goal_runs = await loop.run_in_executor(
            None, self._merge_goal_runs, card)
        # Read after the awaits: nothing below yields before the store.
        pressed = self._merge_pressed(str(card_id))
        place = min(int((spot or {}).get("place") or 0), 9)
        held = not pressed

        def answer(ok: bool, words: str) -> tuple:
            self.track_event("merge_next_pressed", {
                "held": held, "place": place,
                "outcome": "moved" if ok else "refused"})
            return ok, words

        if str(card.get("column_name") or "") != "done":
            return answer(False, f"'{name}' left the Done column; nothing "
                                 "was moved")
        if self._merge_under_way(str(card_id)):
            return answer(False, f"'{name}' has started already; nothing "
                                 "was moved")
        if held and by == "bot":
            return answer(False, f"only the person may move '{name}': nobody "
                                 "has pressed it, and its Lead would be told "
                                 "to; nothing was moved")
        if held and str(card.get("manual_steps") or "").strip():
            return answer(False, f"'{name}' has a hand check open; settle it "
                                 "first. Nothing was moved")
        if held and goal_runs:
            return answer(False, f"'{name}' belongs to a running goal, which "
                                 "merges it itself; nothing was moved")
        if spot is None or not spot["place"]:
            return answer(False, f"'{name}' is not waiting in the merge line; "
                                 "nothing was moved")
        if spot["place"] == 1:
            return answer(False, f"'{name}' is next already")
        if spot["action"] != "next":
            return answer(False, f"'{name}' cannot go next: somebody is ahead "
                                 "of it by the line's own rule, or its Lead "
                                 "cannot be told; nothing was moved")
        rec = None
        if held:
            rec = self._chief_state().get("coordinating", {}).get(cid)
            if rec is None:
                return answer(False, f"'{name}' has no Lead to tell; nothing "
                                     "was moved")
        root = self._merge_root(cid, card)
        hand = dict(self._merge_hand_order or {})
        hand[root] = ((cid,) + tuple(
            i for i in hand.get(root) or () if i != cid))[:_HAND_MAX]
        self._merge_hand_order = hand
        if rec is not None:
            rec["merge_first"] = "1"
            self._chief_save_lines()
        await self._save_review_merge_state()
        await self._publish_board()
        return answer(True, f"'{name}' goes next" + (
            "; its Lead is told" if held else ""))

    async def _merge_order_tidy(self) -> None:
        """Drop the placed cards that no longer qualify, with their reasons.
        Loop; only while an order exists."""
        order = self._merge_hand_order or {}
        ids = [i for row in order.values() for i in row]
        if not ids:
            return
        cards = await self._board_call("cards_by_id", ids)
        if cards is None:
            return  # unread: nothing is dropped

        asked = set(ids)

        def keeps(cid: str) -> bool:
            head = getattr(self, "_batch_head_id", lambda c: c)(cid)
            entry = (getattr(self, "_consults", None) or {}).get(head) or {}
            # Placed during the read, or only being reviewed: left alone.
            return cid not in asked or entry.get("purpose") == "review" \
                or self._merge_pressed(cid) \
                or self._merge_holdable(cards.get(cid))

        order = self._merge_hand_order or {}
        hand = {root: tuple(i for i in row if keeps(i))
                for root, row in order.items()}
        hand = {root: row for root, row in hand.items() if row}
        placed = {i for row in hand.values() for i in row}
        reasons = {k: v for k, v in (self._merge_hold_reasons or {}).items()
                   if k in placed and not self._merge_pressed(k)}
        if hand == order and reasons == self._merge_hold_reasons:
            return
        self._merge_hand_order = hand
        self._merge_hold_reasons = reasons
        await self._save_review_merge_state()
        await self._publish_board()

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
            line = merges.LANDING_WAITING_LINE.format(merges.ordinal(place))
            holder = (getattr(self, "_merge_holders", None) or {}).get(cid)
            if holder and holder[0] != "reviewer":
                line += merges.LANDING_HELD_SUFFIX.format(
                    merges.merge_holder_words(holder)[0])
            return line
        held = (self._card_press_waiting or {}).get(cid)
        if held:
            why = held.get("held_by") or {}
            if held.get("why") != "queued":
                return ""
            if why.get("reason") == "related":
                if why.get("why") == "not_compared":
                    return merges.REVIEW_WAITING_UNCOMPARED_LINE.format(
                        merges.lane_title(why.get("title")))
                unsure = merges.REVIEW_UNSURE_WORDS.get(why.get("why"))
                if unsure:
                    return merges.REVIEW_WAITING_UNSURE_LINE.format(
                        merges.lane_title(why.get("title")), unsure)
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
        card, card_why = self._lane_work_sync(root, seen, branch_tip)
        landed, why = self._lane_work_sync(root, seen, base_tip)
        if not self._lane_pair_sync(root, card, landed, card_why or why)[0]:
            return None
        ok, out, _why = self._git_blocking(
            merges.argv_first_parents(root, seen, base_tip), root)
        landings = merges.parse_landings(out) if ok else []
        for sha, title in landings:
            one, why = self._lane_work_sync(root, sha + "^1", sha)
            if title and self._lane_pair_sync(
                    root, card, one, card_why or why)[0]:
                return title
        return next((t for _s, t in landings if t), "another change")

    @staticmethod
    def _lane_reruns_sync(log_path: str) -> tuple:
        """`(failed tests that did not stop the merge, those that need a card
        of their own)`, off the end of a passed check's log. **Executor.**"""
        try:
            fd = os.open(log_path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as handle:
                size = os.fstat(handle.fileno()).st_size
                handle.seek(max(0, size - _LOG_TAIL_BYTES))
                text = handle.read().decode("utf-8", "replace")
        except OSError:
            return [], []
        passed, needs = (
            list(dict.fromkeys(found.findall(text)))[:_RERUNS_MOST]
            for found in (_RERUN_PASSED, _RERUN_CARD))
        return passed + [name + " (a timing test)" for name in dict.fromkeys(
            _TIMING_RED.findall(text))], needs

    @staticmethod
    def _lane_carried_sync(log_path: str) -> int:
        """How many suites a check did not run whole, because they had passed
        on this branch before. **Executor.**"""
        try:
            fd = os.open(log_path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as handle:
                return min(9, sum(1 for line in handle
                                  if line.startswith(_CARRIED)))
        except OSError:
            return 0

    @staticmethod
    def _lane_over_time_sync(log_path: str) -> tuple:
        """`(what the test gate said of each suite it let run over, those
        seconds together)`. The whole log is read, since the gate prints near
        its top. A suite that was run is told by its last measured line; one
        that was not, by the gate's line for each card judged. **Executor.**"""
        gate: dict = {}
        run: dict = {}
        try:
            fd = os.open(log_path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as handle:
                for line in handle:
                    found = merges.OVER_TIME_LINE.match(line)
                    if not found:
                        continue
                    said = found.group(1).decode("utf-8", "replace")
                    row = (said, float(found.group(3)))
                    if said.endswith(merges.OVER_TIME_RUN):
                        run[found.group(2)] = [row]
                    else:
                        gate.setdefault(found.group(2), []).append(row)
        except OSError:
            return [], 0
        rows = [row for held in {**gate, **run}.values() for row in held
                if row[1] > 0]
        return ([said for said, _over in rows],
                round(sum(over for _said, over in rows), 2))

    async def _lane_note_over_time(self, cards: list, said: list) -> None:
        """Each card of the landing says by how much its tests ran over, once.
        Never the reason a landing fails."""
        if not said:
            return
        try:
            words = merges.OVER_TIME_TRAIN_NOTE if len(cards) > 1 \
                else merges.OVER_TIME_NOTE
            note = words.format(". ".join(said))
            for card in cards:
                cid = str(card.get("id") or "")
                thread = await self._board_call("messages", cid) or []
                if all(m.get("text") != note for m in thread):
                    await self._board_call(
                        "add_message", cid, "bob", note, "note")
        except Exception:
            logger.warning("could not note the test time over", exc_info=True)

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
    def _lane_red_notes_sync(log_path: str, failure: str,
                             shown: str = "") -> tuple:
        """`merges.red_notes` of a log, `shown` being the path to name in them.
        **Executor.**"""
        text = ""
        try:
            fd = os.open(log_path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as handle:
                size = os.fstat(handle.fileno()).st_size
                handle.seek(max(0, size - _LOG_TAIL_BYTES))
                text = handle.read().decode("utf-8", "replace")
        except OSError:
            pass
        return merges.red_notes(text, failure, shown or log_path)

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
                                  result: tuple, done_round: int) -> bool:
        """What a landing that did not reach main does next, for this card
        alone: back into the line, or its own next round, or a stop in
        words. Answers whether it scheduled a round."""
        card = await self._board_call("get", cid)
        if card is None or str(card.get("column_name") or "") != "done":
            return False
        kind = result[0]
        if kind == "again":
            # A train it was on did not land, and not because of this card:
            # back to its place, with what the train said about it.
            self._review_merge_pending = {
                **(self._review_merge_pending or {}),
                cid: {**landing, **result[1]}}
            return False
        if kind == "timed_out":
            # Its stop is recorded, and it is not retried.
            await self._lane_keep_review(cid, kind, landing.get("tip"))
            return False
        if kind == "busy":
            tries = int(landing.get("tries") or 0) + 1
            if tries >= merges.LANDING_RETRIES:
                lock = result[1] == "lock"
                await self._merge_stop(
                    cid, "blocked",
                    merges.LANDING_BUSY_NOTE if lock
                    else merges.LANDING_MOVED_NOTE,
                    reason="lock_wait" if lock else "")
                await self._lane_keep_review(cid, result[1],
                                             landing.get("tip"))
                return False
            entry = {k: v for k, v in landing.items() if k != "held_since"}
            entry["tries"] = tries
            self._review_merge_pending = {
                **(self._review_merge_pending or {}), cid: entry}
            return False
        next_round = done_round + 1
        if next_round >= merges.REVIEW_MERGE_MAX_ROUNDS:
            logger.info("review+merge: card %s used its %d rounds; the stop "
                        "stands", cid[:8], next_round)
            if kind == "related":
                await self._merge_stop(cid, "blocked",
                                       merges.LANDING_ROUNDS_NOTE,
                                       reason="rounds")
            return False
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
        return True
