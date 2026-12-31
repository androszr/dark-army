"""The merge train: finished cards that wait to land go in together
(`docs/card-worktrees.md`, *The merge train*).

Only the **landing** is shared. Each card keeps its own press, its own review
and its own rounds; the card whose turn it is lands as it always does, in its
own folder, and the other SHIPs waiting in the line are merged on top of it,
one ordinary merge commit each. The landing check runs once, on the last of
them, and main moves once. Main moves in `_merge_commit_and_move`, not here.

A card that does not fit is left in the line untouched: sooner or later it is
the first one, and lands, or stops, alone. So nothing here records a stop of
its own except for the card a red check was traced to.
"""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import logging
import os
import re
import shutil

from . import dispatch, feature_flags, merges, worktrees
from .daemon_review_batch import OFF_FLAG

logger = logging.getLogger("dark-army.merge-train")

#: The most cards in one landing. A red check runs its failing tests once per
#: card, and everybody aboard waits for that.
TRAIN_MOST = 8
_LOG_TAIL_BYTES = 256_000
#: What `tools/landing_check.py` says about a red train.
_BLAMED = re.compile(r"^merge check: at fault: ([0-9a-f]{40,64})$",
                     re.MULTILINE)
_MAYBE = re.compile(r"^merge check: may be at fault: ([0-9a-f]{40,64})$",
                    re.MULTILINE)


@dataclasses.dataclass
class Rider:
    """One card riding another's landing."""
    cid: str
    card: dict
    tip: str
    entry: dict
    token: str
    commit: str = ""
    landed: bool = False
    #: How its ride ended short of main, for `_lane_after_landing`. The
    #: default puts it back in the line as it was.
    result: tuple = ("again", {})


def _without(table, key) -> dict:
    return {k: v for k, v in (table or {}).items() if k != key}


class MergeTrainMixin:
    """Mixed into `BobDaemon` beside `MergeLanesMixin`."""

    # -- who rides --

    def _train_refusal_sync(self, card, holds, members, tip="") -> str:
        """Why this card lands alone, or `""`. Everybody aboard was pressed
        for merge already, so these keep a card out of company, never out of
        main. With a `tip`, the gate of a landing is asked first and the
        card's folder has to be clean. **Executor.**"""
        if not isinstance(card, dict) or not card:
            return merges.NO_CARD_REFUSAL
        if tip:
            refusal, _root, _branch, path = self._merge_gate_sync(
                card, expected_tip=tip, landing_ok=True)
            if refusal:
                return refusal
            if path and os.path.isdir(path):
                ok, status, _why = self._git_blocking(
                    merges.argv_status(path), path)
                if not ok or status.strip():
                    return merges.DIRTY_FOLDER_REFUSAL
        if self._limits_yes(str(card.get("id") or "")):
            return "the person's yes to more tests is for this card alone"
        if merges.one_way_ship(card):
            return merges.REVIEW_BATCH_ONE_WAY_REFUSAL
        return self._batch_card_broken_sync(card, "train", holds, "final", (),
                                            set(members))

    async def _train_couple(self, job) -> None:
        """Merge the other waiting SHIPs on top of `job`'s merge commit, in
        the line's order. `job.riders` holds those that fit."""
        landing = (self._review_merge_landing or {}).get(job.cid) or {}
        if not (job.lanes and job.check_landing) or landing.get("batch") \
                or landing.get("alone") or feature_flags.enabled(OFF_FLAG):
            return
        waiting = [
            (cid, entry) for cid, entry in
            list((self._review_merge_pending or {}).items())
            if entry.get("lanes") and not entry.get("batch")
            and not entry.get("alone") and dispatch.normalise_root(
                str(entry.get("root") or "")) == job.root]
        if not waiting:
            return
        holds = self._batch_holds()
        card = await self._board_call("get", job.cid)
        if await asyncio.get_running_loop().run_in_executor(
                None, self._train_refusal_sync, card, holds, ()):
            return
        await self._line_facts_refresh()
        for cid, entry in self._landing_order(waiting):
            if len(job.riders) + 1 >= TRAIN_MOST:
                break
            await self._train_board(job, cid, entry, holds)
        if job.riders:
            together = len(job.riders) + 1
            self._merging = {
                cid: ({**held, "train": together, "head": job.cid}
                      if cid == job.cid or any(cid == r.cid
                                               for r in job.riders)
                      else held)
                for cid, held in self._merging.items()}
            # On disk before the check: a restart takes every SHIP back.
            await self._save_review_merge_state()
            await self._publish_board()
            logger.info("%d cards land together: %s", together, " ".join(
                [job.cid[:8]] + [r.cid[:8] for r in job.riders]))

    async def _train_board(self, job, cid: str, entry: dict, holds) -> None:
        """Take one card aboard, or leave it in the line. One that needs its
        second look (something related landed since its review) goes for it
        now instead of waiting for this landing to end."""
        loop = asyncio.get_running_loop()
        tip = str(entry.get("tip") or "")
        if not merges.is_tip(tip):
            return
        aboard = [(job.cid, job.tip)] + [(r.cid, r.tip) for r in job.riders]
        card = await self._board_call("get", cid)
        if await loop.run_in_executor(None, functools.partial(
                self._train_refusal_sync, card, holds,
                [c for c, _t in aboard], tip)):
            return
        inside, _o, _w = await self._run_git(
            worktrees.argv_is_ancestor(job.root, tip, job.base_tip), job.root)
        if inside:
            return  # on main already: its own turn records it
        title = await self._lane_landed_first(job.root, job.base_tip, tip)
        for _other, other_tip in aboard if title is None else ():
            if (await loop.run_in_executor(
                    None, self._lane_related_sync, job.root, job.base_tip,
                    other_tip, tip))[0]:
                return
        # No await between this look and the claim.
        if (self._review_merge_pending or {}).get(cid) is not entry \
                or cid in (self._merging or {}) \
                or cid in (self._consults or {}) \
                or job.cid not in (self._merging or {}):
            return
        self._drop_review_merge_pending(cid)
        round_ = int(entry.get("round") or 0)
        if title is not None:
            await self._lane_after_landing(cid, entry, ("related", title),
                                           round_)
            return
        host = self._merging[job.cid]
        rider = Rider(cid, card, tip, entry, f"{host['token']}-{cid[:8]}")
        self._merging = {**self._merging, cid: {
            "root": job.root, "since": host["since"], "token": rider.token,
            "lanes": True, "title": str(card.get("title") or ""),
            # Its own press's clock, not the host's (the Flow view).
            **({"review_since": entry["review_since"]}
               if entry.get("review_since") else {})}}
        self._review_merge_landing = {
            **(self._review_merge_landing or {}), cid: dict(entry)}
        self._review_merge_auto = {
            **(getattr(self, "_review_merge_auto", None) or {}), cid: round_}
        last = await self._merge_tip(job.path, "HEAD")
        job.riders.append(rider)
        ok, _o, _why = await self._run_git(
            merges.argv_merge(job.path, tip, merges.merge_subject(card),
                              body=merges.merge_body(card, tip)),
            job.path, timeout=merges.MERGE_TIMEOUT_SECONDS,
            env=merges.merge_env())
        if ok:
            rider.commit = await self._merge_tip(job.path, "HEAD")
        if not rider.commit:
            # It clashes with a card aboard: back to the line, as it was. The
            # folder has to stand on the last card that fitted, or nothing of
            # this landing goes on.
            await self._run_git(merges.argv_merge_abort(job.path), job.path)
            job.riders.remove(rider)
            await self._train_leave(rider)
            stood, _o, why = await self._run_git(
                merges.argv_checkout_detach(job.path, last), job.path,
                timeout=worktrees.WORKTREE_ADD_TIMEOUT_SECONDS)
            if not stood or await self._merge_tip(job.path, "HEAD") != last:
                raise RuntimeError(f"the train's folder is unsure: {why}")

    # -- the end of the ride --

    async def _train_leave(self, rider) -> None:
        """One card's bookkeeping once its ride is over: what a landing of its
        own would do next."""
        self._pop_merging(rider.cid, rider.token)
        if not rider.landed:
            self._lane_landing_set(rider.cid, rider.result)
        await self._review_merge_after_merge(rider.cid)

    async def _train_done(self, job) -> None:
        """Every rider still aboard gets off. Never raises."""
        for rider in job.riders:
            try:
                await self._train_leave(rider)
            except Exception:
                logger.warning("card %s could not leave its train",
                               rider.cid[:8], exc_info=True)

    async def _train_recheck(self, job) -> bool:
        """The last look at every rider before main moves. False when one may
        not go: what was tested then is not what may land."""
        holds = self._batch_holds()
        loop = asyncio.get_running_loop()
        members = [job.cid] + [r.cid for r in job.riders]
        for rider in job.riders:
            card = await self._board_call("get", rider.cid)
            if await loop.run_in_executor(
                    None, self._merge_recheck_sync, card, rider.tip) \
                    or await loop.run_in_executor(
                        None, self._train_refusal_sync, card, holds, members):
                return False  # in its own turn it says why
        return True

    async def _train_land(self, job) -> None:
        """Main holds them all: each rider is recorded on its own commit. One
        that could not be recorded goes back to the line, where its turn finds
        it on main already."""
        for rider in job.riders:
            try:
                self._landing_checked = {
                    **(self._landing_checked or {}),
                    rider.cid: (self._landing_checked or {}).get(job.cid, 0)}
                await self._merge_land(
                    rider.card, job.root,
                    str(rider.card.get("worktree_path") or ""),
                    str(rider.card.get("worktree_branch") or ""), job.trunk,
                    merges.MERGED_NOTE.format(job.trunk, rider.commit[:8]),
                    branch_tip=rider.tip, merge_tip=rider.commit)
                rider.landed = True
            except Exception:
                logger.warning("could not record card %s as merged",
                               rider.cid[:8], exc_info=True)

    async def _train_red(self, job, head_commit: str, failure: str,
                         log: str) -> bool:
        """The check of a train is red. A card it was traced to gets its own
        repair round and the others go back to the line for one more whole
        run. True when the head itself is at fault: its caller stops it as any
        red card.

        Always ends: every red train loses a card, or sends cards to land
        alone, or (once per card) tries a failure that did not repeat."""
        loop = asyncio.get_running_loop()
        fault, maybe = await loop.run_in_executor(
            None, self._train_blamed_sync, log)
        everyone = [head_commit] + [r.commit for r in job.riders]
        landing = (self._review_merge_landing or {}).get(job.cid) or {}
        marks: dict = {}
        if not (fault | maybe) & set(everyone):
            again = landing.get("unrepeated") or any(
                r.entry.get("unrepeated") for r in job.riders)
            marks = dict.fromkeys(
                everyone, {"alone": True} if again else {"unrepeated": True})
        else:
            marks = {c: {"alone": True} for c in maybe}
        for rider in job.riders:
            if rider.commit not in fault:
                rider.result = ("again", marks.get(rider.commit) or {})
                continue
            own = await loop.run_in_executor(
                None, self._train_log_copy_sync, log,
                merges.merge_log_path(job.root, rider.cid))
            said, landing_note = await loop.run_in_executor(
                None, self._lane_red_notes_sync, log, failure, own)
            await self._merge_stop(
                rider.cid, "checks_failed", said, reason="red")
            rider.result = ("red", landing_note)
        logger.info("a train of %d is red: %d at fault, %d alone next",
                    len(everyone), len(fault & set(everyone)),
                    sum(1 for m in marks.values() if m.get("alone")))
        if head_commit in fault:
            return True
        self._lane_landing_set(
            job.cid, ("again", marks.get(head_commit) or {}))
        return False

    @staticmethod
    def _train_blamed_sync(log: str) -> tuple:
        """`(at fault, may be at fault)`: merge commits, from the check's last
        lines alone: a test's output stands above them. **Executor.**"""
        try:
            fd = os.open(log, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as handle:
                size = os.fstat(handle.fileno()).st_size
                handle.seek(max(0, size - _LOG_TAIL_BYTES))
                text = handle.read().decode("utf-8", "replace")
        except OSError:
            return set(), set()
        last = []
        for line in reversed(text.rstrip("\n").split("\n")):
            if not (_BLAMED.match(line) or _MAYBE.match(line)):
                break
            last.append(line)
        text = "\n".join(last)
        fault = set(_BLAMED.findall(text))
        return fault, set(_MAYBE.findall(text)) - fault

    @staticmethod
    def _train_log_copy_sync(log: str, own: str) -> str:
        """The check's log under the card's own name: the next landing writes
        over the head's. **Executor.**"""
        try:
            fd = os.open(own, os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                         | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as out, open(log, "rb") as src:
                shutil.copyfileobj(src, out)
            return own
        except OSError:
            return log
