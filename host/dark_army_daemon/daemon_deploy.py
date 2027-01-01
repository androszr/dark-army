"""The Deploy group's verbs and its reading — `BobDaemon` inherits
`DeployVerbsMixin` beside `ReviewVerbsMixin` (docs/deploy.md).

`_reconcile_deploy` (executor, its own guarded step beside
`_reconcile_review`) reads each enrolled project's unpushed state — a few
bounded git reads, reused for `deploys.REFRESH_SECONDS` — and keeps the
`deploy` dict the board snapshot publishes. `start_deploy` opens a review run
in deploy mode through `start_review`, so every launch rule (the launcher
switch, `dispatch.adhoc_guard`, the cooldown, one live run per project) is the
review run's own. `deploy_all` starts one per offered project, one after
another, the cooldown apart.

This module must not import `daemon` at import time, exactly as
`daemon_review.py` states.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import threading
import time
from collections.abc import Mapping
from types import MappingProxyType
from typing import Optional

from . import branch_merges
from . import cpu_watch
from . import deploys
from . import dispatch
from . import enrollment
from . import git_fingerprint
from . import live_cards
from . import merges
from . import paths
from . import releases
from . import review_run
from . import scout_report
from . import steering
from . import work_record
from . import worktrees
from . import fast_track
from .daemon_rebuild import HELD
from .daemon_review import (REVIEW_ENDED_REFUSAL, REVIEW_GONE_REFUSAL,
                            REVIEW_HOST_DOWN_REFUSAL, REVIEW_IDENTITY_REFUSAL,
                            REVIEW_NOT_BOUND_REFUSAL,
                            REVIEW_TERMINAL_GONE_REFUSAL)

logger = logging.getLogger("dark-army.deploy")

#: The assistant a deploy runs on.
DEPLOY_TOOL = "claude"
#: How many projects one reconcile pass reads afresh; the rest wait their
#: turn (oldest reading first), so ten projects never cost seventy git
#: calls in one pass.
MAX_REFRESH_PER_PASS = 3
DEPLOY_ALL_NOTHING = "Nothing to deploy."
#: How many times Deploy all tries one project against a transient refusal.
DEPLOY_RETRIES = 6
#: Merge all (`merge_all_branches`): how often the chain looks whether the
#: project is free for the next branch, and how long it waits a branch.
MERGE_ALL_POLL_SECONDS = 20.0
MERGE_ALL_WAIT_SECONDS = 3 * 3600.0
MERGE_ALL_NOTHING = "No branch is waiting to be merged."
MERGE_ALL_BUSY = "Merge all is already working through this project's branches"
#: The refusals Merge all waits out: the run before is still at work, or
#: its session is still busy in the terminal it left open.
MERGE_ALL_WAIT_REFUSALS = frozenset({
    deploys.BUSY_REFUSAL, deploys.TERMINAL_OPEN_REFUSAL,
    merges.BATCH_HELD_REFUSAL, merges.QUIET_BATCH_REFUSAL})


#: A Lead's note to a running deploy, and why one is turned down.
MAX_DEPLOY_NOTE_CHARS = 1500
DEPLOY_NOTE_EMPTY_REFUSAL = "give the note's words in text"
DEPLOY_NOTE_LONG_REFUSAL = (
    f"that note is longer than {MAX_DEPLOY_NOTE_CHARS} characters")
DEPLOY_CHOICE_REFUSAL = (
    f'text is "{deploys.CI_YES}" or "{deploys.CI_NO}", exactly')
DEPLOY_NOT_ASKING_REFUSAL = "that deploy is not waiting for an answer"
DEPLOY_NOT_PRESSER_REFUSAL = (
    "only the Lead tab that pressed this Deploy may answer it; it is the "
    "person's to answer")


class DeployVerbsMixin:
    """State it expects on the instance (set lazily here, so `__init__`
    needs nothing): `deploy_remotes`, `_deploy_cache`, `_deploy_section`."""

    # --- the setting -----------------------------------------------------------

    def set_deploy_ci_reruns(self, value) -> None:
        """How many times a deploy's watch (and Dark Army's own TestFlight
        step) re-runs a GitHub run no runner picked up — the
        `deploy_ci_reruns` preference, clamped here, the one bound."""
        self.deploy_ci_reruns = deploys.clamp_ci_reruns(value)

    def _ci_reruns(self) -> int:
        return deploys.clamp_ci_reruns(
            getattr(self, "deploy_ci_reruns", deploys.CI_RERUNS))

    def set_deploy_remotes(self, mapping) -> None:
        """The whole stored map at once — the startup feed. Replaced, never
        mutated, so a reader on another thread never sees half of it."""
        self.deploy_remotes = deploys.clean_settings(mapping)
        self._deploy_forget()

    def set_deploy_remote(self, root: str, entry) -> None:
        """One project's `{remote, public}`; `None` or nothing usable
        removes it. Re-reads that project on the next pass."""
        key = dispatch.normalise_root(str(root or ""))
        if not key:
            logger.info("ignoring a deploy remote with no project")
            return
        current = dict(getattr(self, "deploy_remotes", None) or {})
        cleaned = deploys.clean_entry(entry)
        if cleaned:
            current[key] = cleaned
        else:
            current.pop(key, None)
        self.deploy_remotes = current
        self._deploy_forget(key)

    def _deploy_setting(self, canonical: str) -> dict:
        table = getattr(self, "deploy_remotes", None) or {}
        for root, entry in table.items():
            if dispatch.normalise_root(root) == canonical:
                return dict(entry)
        return {}

    def _deploy_forget(self, canonical: Optional[str] = None) -> None:
        """Ask the next pass to read `canonical` (every project with None)
        afresh. A mark, not a cache edit: a pass already in flight on the
        executor rebinds the cache when it ends, and would put back a
        reading this had dropped."""
        lock = getattr(self, "_deploy_lock", None)
        if lock is None:
            lock = self._deploy_lock = threading.Lock()
        with lock:
            dirty = set(getattr(self, "_deploy_dirty", None) or ())
            dirty.add(canonical if canonical is not None else "*")
            self._deploy_dirty = dirty

    # --- the reading -----------------------------------------------------------

    def _deploy_reading_sync(self, canonical: str) -> dict:
        """One project's Deploy entry, its unmerged branches included.
        **Blocking**; executor only. Never raises."""
        entry = self._deploy_push_reading_sync(canonical)
        try:
            entry["next_version"] = self._release_next_sync(
                canonical, bool(entry.get("cards")))
        except Exception:
            logger.debug("next version unavailable", exc_info=True)
            entry["next_version"] = ""
        try:
            entry.update(self._branch_reading_sync(
                canonical, str(entry.get("branch") or "")))
        except Exception:
            logger.debug("branch reading failed", exc_info=True)
            entry.update(branches=[], branches_more=0, trunk="",
                         merge_offered=False,
                         merge_reason=branch_merges.NO_TRUNK_REFUSAL)
        return entry

    # --- versioned deploys (releases.py) ---------------------------------------

    def _release_state(self) -> dict:
        state = getattr(self, "_releases", None)
        if not isinstance(state, dict):
            state = releases.load(paths.RELEASES_PATH)
            self._releases = state
        return state

    def _release_next_sync(self, canonical: str, has_cards: bool) -> str:
        """The version the next deploy of `canonical` will carry: the last
        recorded release and the project's own `vX.Y.Z` tags, bumped
        (`releases.next_version`). **Blocking**; executor only."""
        ok, out, _why = self._git_blocking(
            work_record.argv_version_tags(canonical), canonical, truncate=True)
        tags = out.decode("utf-8", "replace").split() if ok else []
        return releases.next_version(
            releases.last_version(self._release_state(), canonical),
            tags, has_cards=has_cards)

    def _release_note(self, runs: dict) -> bool:
        """Record every deploy run whose push read done as a release, with
        the notes it wrote to its run folder. **Executor only**; never
        raises; never twice for one run."""
        try:
            found = [r for r in (runs or {}).values() if releases.released(r)]
            if not found:
                return False
            changed = False
            lock = self._deploy_lock_get()
            with lock:
                state = self._release_state()
                for run in found:
                    rid = str(run.get("id") or "")
                    if releases.has_run(state, rid):
                        continue
                    notes = []
                    folder = paths.REVIEW_RUNS_DIR / rid
                    try:
                        with open(folder / releases.NOTES_NAME, "r",
                                  encoding="utf-8", errors="replace") as fh:
                            notes = releases.parse_notes(fh.read(64 * 1024))
                    except OSError:
                        notes = []
                    state, added = releases.record(
                        state, root=dispatch.normalise_root(
                            str(run.get("root") or "")),
                        project=str(run.get("project") or ""),
                        version=str(run.get("release_version") or ""),
                        run_id=rid, notes=notes,
                        at=float(run.get("finished_at") or 0.0) or None)
                    changed |= added
                if not changed:
                    return False
                self._releases = state
            paths.atomic_write_json(paths.RELEASES_PATH, state)
            return True
        except Exception:
            logger.warning("release note failed", exc_info=True)
            return False

    def releases_snapshot(self) -> dict:
        """The board snapshot's `releases` key (`releases.section`)."""
        try:
            return releases.section(self._release_state())
        except Exception:
            logger.warning("releases snapshot failed", exc_info=True)
            return {"available": True, "releases": []}

    def _branch_reading_sync(self, canonical: str, current: str) -> dict:
        """The project's local branches not yet in the trunk that no card on
        the board owns (`branch_merges.build_rows`), and whether a merge
        can be offered: the main checkout must be on the trunk, because the
        merge lands there. Fails closed: no trunk, no rows."""
        empty = dict(branches=[], branches_more=0, trunk="",
                     merge_offered=False, merge_reason="")
        trunk = ""
        trunk_of = getattr(self, "_merge_trunk_sync", None)
        if trunk_of is not None:
            try:
                trunk = trunk_of(canonical)
            except Exception:
                trunk = ""
        if not trunk and trunk_of is not None \
                and getattr(self, "_trunk_why_sync", None) is not None:
            empty["merge_reason"] = self._trunk_why_sync(canonical)
        if not trunk or not deploys.safe_branch(trunk):
            return empty
        ok, raw, _why = self._git_blocking(
            branch_merges.argv_unmerged(canonical, trunk), canonical)
        refs = branch_merges.parse_refs(raw) if ok else []
        if not refs:
            return dict(empty, trunk=trunk)
        from . import worktrees as _worktrees
        ok, raw, _why = self._git_blocking(
            _worktrees.argv_worktree_list(canonical), canonical)
        folders = branch_merges.parse_worktrees(raw) if ok else {}
        shorts = [branch_merges.card_short_id(r["name"]) for r in refs]
        shorts = [x for x in shorts if x]
        owned: set = set()
        store = getattr(self, "_board", None)
        if shorts and store is not None:
            try:
                owned = set(store.cards_by_short_ids(shorts))
            except Exception:
                logger.debug("branch card lookup failed", exc_info=True)
                # Fail closed: an unread board means every card branch is
                # treated as owned, so none is offered past its card.
                owned = set(shorts)
        rows, more = branch_merges.build_rows(
            refs, trunk=trunk, current=current, worktrees=folders,
            ahead_by={}, owned_shorts=owned,
            hidden=getattr(self, "_batch_branches", frozenset)())
        for row in rows:
            ok, raw, _why = self._git_blocking(
                branch_merges.argv_ahead(canonical, trunk, row["name"]),
                canonical)
            try:
                row["ahead"] = int(raw.decode("utf-8", "replace").strip()) \
                    if ok else 0
            except ValueError:
                row["ahead"] = 0
        reason = "" if current == trunk else \
            branch_merges.NOT_ON_TRUNK_REFUSAL.format(
                branch=current or "no branch", trunk=trunk)
        return dict(branches=rows, branches_more=more, trunk=trunk,
                    merge_offered=bool(rows) and not reason,
                    merge_reason=reason)

    def _deploy_note_print(self, canonical: str, reading, read_at: float,
                           printed=None) -> None:
        """Remember the `.git` fingerprint a full reading was taken under,
        taken *before* the reading would be racy — so it is taken again
        after; a move in between, or a reading that failed, leaves no print
        and the next pass reads in full."""
        prints = getattr(self, "_deploy_prints", None)
        if not isinstance(prints, dict):
            prints = self._deploy_prints = {}
        after = git_fingerprint.fingerprint(canonical)
        failed = isinstance(reading, dict) and reading.get("read_failed")
        if after is None or printed != after or failed:
            prints.pop(canonical, None)
            return
        changed = reading.get("changed") if isinstance(reading, dict) else None
        prints[canonical] = (after, changed, read_at)
        self._deploy_status_seen(canonical, read_at)

    def _deploy_status_seen(self, canonical: str, at: float) -> None:
        """When `git status` last confirmed the uncommitted count."""
        seen = getattr(self, "_deploy_status_at", None)
        if not isinstance(seen, dict):
            seen = self._deploy_status_at = {}
        seen[canonical] = at

    def _deploy_reuse_sync(self, canonical: str, last: dict,
                           now: float) -> Optional[dict]:
        """The last full reading of `canonical`, if it still holds: the same
        `.git` fingerprint as when it was read, the same uncommitted count,
        and younger than `deploys.REUSE_MAX_SECONDS`. None means read in
        full. **Blocking**; executor only."""
        prints = getattr(self, "_deploy_prints", None)
        held = prints.get(canonical) if isinstance(prints, dict) else None
        if held is None:
            return None
        printed, changed, read_at = held
        if now - read_at > deploys.REUSE_MAX_SECONDS:
            return None
        if git_fingerprint.fingerprint(canonical) != printed:
            return None
        seen = getattr(self, "_deploy_status_at", None)
        asked_at = seen.get(canonical) if isinstance(seen, dict) else None
        if asked_at is not None and \
                0 <= now - asked_at < deploys.STATUS_RECHECK_SECONDS:
            # `git status` confirmed the count within the last minute and
            # `.git` has not moved since: no git at all this pass.
            cpu_watch.count("deploy.reading_reused_unasked")
            return last
        ok, raw, _why = self._git_blocking(
            work_record.argv_status(canonical), canonical)
        if not ok:
            return None
        from .daemon_review import _porcelain_count
        if _porcelain_count(raw) != changed:
            return None
        if git_fingerprint.fingerprint(canonical) != printed:
            return None
        self._deploy_status_seen(canonical, now)
        cpu_watch.count("deploy.reading_reused")
        return last

    def _deploy_push_reading_sync(self, canonical: str) -> dict:
        """One project's unpushed reading. **Blocking**; executor only. Never
        raises. A read of the outgoing work that fails is marked
        `read_failed`: its lists are then short, not empty."""
        label = enrollment.enrolled_label(canonical)
        setting = self._deploy_setting(canonical)
        vis = deploys.visibility(setting)

        def entry(**kw) -> dict:
            base = dict(root=canonical, project=label, branch="", remote="",
                        remote_url="", vis=vis, commits=[], total=0,
                        changed=0, cards_by_short={})
            base.update(kw)
            out = deploys.build_entry(**base)
            if base.get("refusal") == deploys.NO_REMOTE_REFUSAL:
                # Nowhere to send and nothing merged: not the Deploy
                # section's news, only the reason if asked.
                if self._no_card_merged_sync(canonical):
                    out["news"] = False
            return out

        ok, raw, _why = self._git_blocking(
            deploys.argv_head_branch(canonical), canonical)
        branch = raw.decode("utf-8", "replace").strip() if ok else ""
        ok, raw, _why = self._git_blocking(
            work_record.argv_status(canonical), canonical)
        from .daemon_review import _porcelain_count
        changed = _porcelain_count(raw) if ok else 0
        if not branch:
            return entry(changed=changed, refusal=deploys.NO_BRANCH_REFUSAL)
        if not deploys.safe_branch(branch):
            return entry(changed=changed, refusal=deploys.UNSAFE_NAME_REFUSAL)
        ok, raw, _why = self._git_blocking(
            deploys.argv_remotes(canonical), canonical)
        failed = not ok
        remotes = deploys.parse_remotes(
            raw.decode("utf-8", "replace") if ok else "")
        ok, raw, _why = self._git_blocking(
            work_record.argv_upstream(canonical), canonical)
        upstream = raw.decode("utf-8", "replace").strip() if ok else ""
        wanted = setting.get("remote", "")
        remote, refusal = deploys.resolve_remote(
            wanted, remotes, upstream, branch)
        if refusal:
            page = deploys.separate_page(wanted, remotes)
            if page and failed:
                # An unread list is not an empty one: nothing about the page.
                page, refusal = "", deploys.REMOTES_UNREAD_REFUSAL
            out = entry(branch=branch, changed=changed, refusal=refusal,
                        read_failed=failed)
            if page:
                # Published elsewhere: quiet like a project with no remote.
                if self._no_card_merged_sync(canonical):
                    out["news"] = False
                out["page"] = page
            return out
        url = remotes.get(remote, "")
        trunk = ""
        trunk_of = getattr(self, "_merge_trunk_sync", None)
        if trunk_of is not None:
            try:
                trunk = trunk_of(canonical)
            except Exception:
                trunk = ""
        tracked, _o, _w = self._git_blocking(
            deploys.argv_tracking(canonical, remote, branch), canonical)
        ok, raw, _why = self._git_blocking(
            deploys.argv_unpushed(canonical, remote, branch, bool(tracked)),
            canonical)
        failed |= not ok
        commits = deploys.parse_log(raw) if ok else []
        shas = deploys.batch_shas(commits)
        if shas:
            # A second read, so no group's body can crowd out the subjects.
            ok, raw, _why = self._git_blocking(
                deploys.argv_bodies(canonical, shas), canonical)
            failed |= not ok
            if ok:
                deploys.add_batch_cards(commits, raw)
        total = len(commits)
        if len(commits) > deploys.MAX_COMMITS:
            ok, raw, _why = self._git_blocking(
                deploys.argv_unpushed_count(canonical, remote, branch,
                                            bool(tracked)), canonical)
            try:
                total = int(raw.decode("utf-8", "replace").strip()) if ok \
                    else total
            except ValueError:
                pass
        shorts = [s for c in commits for s in deploys.commit_short_ids(c)]
        cards_by_short = {}
        store = getattr(self, "_board", None)
        if shorts and store is not None:
            try:
                cards_by_short = store.cards_by_short_ids(shorts)
            except Exception:
                logger.debug("deploy card lookup failed", exc_info=True)
                failed = True
        # Fails closed: a trunk Dark Army cannot name is main or master only.
        refusal = ""
        if not trunk:
            if branch not in ("main", "master"):
                refusal = deploys.TRUNK_UNKNOWN_REFUSAL.format(branch=branch)
        elif branch != trunk:
            refusal = deploys.NOT_TRUNK_REFUSAL.format(branch=branch,
                                                       trunk=trunk)
        # An address alone opens nothing: a setting that only matched a
        # remote by URL, with no upstream there, needs the page's branch to
        # be part of this one. A missing ref or a failed command refuses.
        address_only = False
        if (not refusal and wanted and wanted not in remotes
                and deploys.upstream_remote(upstream, remotes) != remote):
            ok, _raw, _why = self._git_blocking(
                deploys.argv_holds_remote(canonical, remote, branch),
                canonical)
            if not ok:
                address_only = True
                refusal = deploys.ADDRESS_ONLY_REFUSAL.format(remote=remote)
        out = entry(branch=branch, remote=remote, remote_url=url,
                    commits=commits, total=total, changed=changed,
                    cards_by_short=cards_by_short, refusal=refusal,
                    tracked=bool(tracked), read_failed=failed)
        if address_only:
            # On its main branch: the map needs its own words for this one.
            out["address_only"] = True
        return out

    def _no_card_merged_sync(self, root: str) -> bool:
        """Whether git says no card was ever merged here. **Executor.** The
        search reads the whole history, so its answer is remembered for the
        commit it was asked of; a yes to a merge is remembered for good."""
        ok, raw, _why = self._git_blocking(
            merges.argv_tip(root, "HEAD"), root)
        head = raw.decode("utf-8", "replace").strip() if ok else ""
        seen = (getattr(self, "_merged_card_seen", None) or {}).get(root)
        if seen is not None and (seen is True or seen == head):
            return seen is not True
        ok, raw, _why = self._git_blocking(
            deploys.argv_merged_card(root), root)
        if not ok:
            return False
        found = bool(raw.strip())
        # Replaced, never mutated: readings run on worker threads.
        table = dict(getattr(self, "_merged_card_seen", None) or {})
        table[root] = True if found else head
        self._merged_card_seen = table
        return not found

    def _deploy_runs_by_root(self, mode: str = deploys.MODE) -> dict:
        """The newest run of `mode` (a deploy by default) per root, as
        records."""
        lock = getattr(self, "_review_lock", None)
        if lock is None:
            return {}
        with lock:
            runs = [dict(r) for r in getattr(self, "_review_runs", []) or []
                    if r.get("mode") == mode]
        out: dict = {}
        for rec in sorted(runs, key=lambda r: float(r.get("started_at") or 0)):
            out[str(rec.get("root") or "")] = rec
        return out

    def _deploy_note_terminals(self) -> None:
        """**Loop only.** Which projects' newest run is `done` with its
        terminal still open and its session still active (working, or
        waiting on a person): `start_review` refuses those as busy, so the
        group must not offer them. A finished run whose session is idle or
        gone is *stale*: it keeps `held_run` (End still closes it) but holds
        nothing, and the next press closes it first. Read here because the
        pty table is the loop's; the executor pass reads the frozen maps,
        `{root: run id}`."""
        opened: dict = {}
        stale: dict = {}
        kinds: dict = {}

        def note(root: str, rec: dict) -> None:
            kind = self._review_hold_state(rec)
            if kind:
                if root not in opened:
                    stale.pop(root, None)
                    kinds[root] = kind
                opened.setdefault(root, str(rec.get("id") or ""))
            elif root not in opened:
                if root not in stale:
                    kinds[root] = "stale"
                stale.setdefault(root, str(rec.get("id") or ""))

        try:
            for root, rec in self._deploy_runs_by_root().items():
                if rec.get("state") == "done" and self._review_terminal_open(rec):
                    note(root, rec)
            lock = getattr(self, "_review_lock", None)
            if lock is not None:
                with lock:
                    others = [dict(r) for r in getattr(self, "_review_runs", [])
                              or [] if r.get("mode") != deploys.MODE
                              and r.get("state") == "done"]
                for rec in sorted(others, key=lambda r: float(
                        r.get("started_at") or 0)):
                    if self._review_terminal_open(rec):
                        note(str(rec.get("root") or ""), rec)
        except Exception:
            logger.debug("deploy terminal check failed", exc_info=True)
        self._deploy_open_terms = MappingProxyType(dict(opened))
        self._deploy_stale_terms = MappingProxyType(dict(stale))
        self._deploy_held_kinds = MappingProxyType(dict(kinds))

    def _deploy_refused(self, root: str, detail: str) -> None:
        """Keep a refusal a detached start met, so the row says it."""
        with self._deploy_lock_get():
            table = dict(getattr(self, "_deploy_refusals", None) or {})
            if detail:
                table[root] = detail
            else:
                table.pop(root, None)
            self._deploy_refusals = table

    def _deploy_lock_get(self) -> threading.Lock:
        lock = getattr(self, "_deploy_lock", None)
        if lock is None:
            lock = self._deploy_lock = threading.Lock()
        return lock

    def _reconcile_deploy(self, full: bool = False) -> bool:
        """Refresh the stalest readings and rebuild the published group.
        **Executor only**; returns whether the group changed. Never raises.
        Passes are serialised, so a slower older pass never publishes over a
        newer one. `full` reads every project that has no reading yet. When a
        reading or the group moved, the Map's road is worked out again, so one
        board frame carries both."""
        guard = getattr(self, "_deploy_pass_lock", None)
        if guard is None:
            guard = self._deploy_pass_lock = threading.Lock()
        try:
            with guard:
                before = self._deploy_readings()
                changed = self._reconcile_deploy_inner(full)
                moved = changed or before != self._deploy_readings()
        except Exception:
            logger.warning("deploy reconcile failed", exc_info=True)
            return False
        # Past the lock: the road may read a git log.
        redo = getattr(self, "_work_road_redo", None)
        if moved and redo is not None:
            redo()
        return changed

    def _deploy_readings(self) -> dict:
        return {root: hit[1] for root, hit
                in (getattr(self, "_deploy_cache", None) or {}).items()}

    def _reconcile_deploy_inner(self, full: bool = False) -> bool:
        lock = self._deploy_lock_get()
        with lock:
            dirty = set(getattr(self, "_deploy_dirty", None) or ())
            self._deploy_dirty = set()
            refusals = dict(getattr(self, "_deploy_refusals", None) or {})
        # A dirty root keeps its old reading until the new one replaces it:
        # it is read first, never dropped from the group meanwhile.
        cache = dict(getattr(self, "_deploy_cache", None) or {})
        roots = sorted({dispatch.normalise_root(r)
                        for r in enrollment.enrolled_roots() if r} - {""})
        runs = self._deploy_runs_by_root()
        merge_runs = self._deploy_runs_by_root(branch_merges.MODE)
        seen_runs = dict(getattr(self, "_deploy_run_seen", None) or {})
        opened = getattr(self, "_deploy_open_terms", None) or {}
        if not isinstance(opened, Mapping):
            opened = {}
        stale_terms = getattr(self, "_deploy_stale_terms", None) or {}
        if not isinstance(stale_terms, Mapping):
            stale_terms = {}
        kinds = getattr(self, "_deploy_held_kinds", None) or {}
        if not isinstance(kinds, Mapping):
            kinds = {}
        now = time.time()
        stale = []
        for root in roots:
            hit = cache.get(root)
            run_key = self._deploy_run_key(runs.get(root),
                                           merge_runs.get(root))
            if "*" in dirty or root in dirty or run_key != seen_runs.get(root):
                stale.append((-1.0, root))
            elif hit is None:
                stale.append((0.0, root))
            elif now - hit[0] > deploys.REFRESH_SECONDS:
                stale.append((hit[0], root))
        stale.sort()
        picked = stale if full else stale[:MAX_REFRESH_PER_PASS]
        left = {root for _at, root in stale[len(picked):] if _at < 0}
        checkout = getattr(self, "_git_checkout", None)
        fresh = []
        for _at, root in picked:
            if checkout is not None and not checkout(root):
                cache[root] = (now, None)
            else:
                read_at = time.time()
                hit = cache.get(root)
                reading = None
                if _at > 0 and hit is not None and hit[1] is not None:
                    # A timed refresh, nothing asked for it: reuse the last
                    # reading when nothing under `.git` moved and the dirty
                    # count is unchanged — one `git status` instead of ~ten.
                    reading = self._deploy_reuse_sync(root, hit[1], read_at)
                if reading is None:
                    before = git_fingerprint.fingerprint(root)
                    reading = self._deploy_reading_sync(root)
                    self._deploy_note_print(root, reading, read_at,
                                            printed=before)
                cache[root] = (now, reading)
                fresh.append((read_at, reading))
            seen_runs[root] = self._deploy_run_key(runs.get(root),
                                                   merge_runs.get(root))
        if left:
            with lock:
                self._deploy_dirty = set(self._deploy_dirty) | left
        cache = {k: v for k, v in cache.items() if k in roots}
        self._deploy_cache = cache
        self._deploy_run_seen = {k: v for k, v in seen_runs.items() if k in roots}
        projects = []
        for root in roots:
            hit = cache.get(root)
            entry = dict(hit[1]) if hit and hit[1] else None
            run = runs.get(root)
            live, recent = self._deploy_run_age(run, now)
            mrun = merge_runs.get(root)
            mlive, mrecent = self._deploy_run_age(mrun, now)
            if entry is None:
                if not (live or recent or mlive or mrecent):
                    continue
                last = run or mrun
                entry = deploys.build_entry(
                    root=root, project=str(last.get("project") or ""),
                    branch="", remote=str(last.get("remote") or ""),
                    remote_url="", vis=str(last.get("visibility") or "unset"),
                    commits=[], total=0, changed=0, cards_by_short={})
            entry.setdefault("branches", [])
            entry.setdefault("branches_more", 0)
            entry.setdefault("trunk", "")
            entry.setdefault("merge_offered", False)
            entry.setdefault("merge_reason", "")
            entry["held_run"] = ""
            entry["held_note"] = ""
            entry["held_stale"] = False
            if not (deploys.has_news(entry) or entry["branches"]
                    or live or recent or mlive or mrecent):
                continue
            if not deploys.has_news(entry) and not entry.get("offered") \
                    and entry.get("reason") == deploys.NOTHING_REFUSAL:
                # Listed for its branches only: nothing to deploy is not news.
                entry["reason"] = ""
            entry["run"] = deploys.run_line(run) if (live or recent) else {}
            if entry["run"]:
                entry["run"]["version"] = str(run.get("release_version") or "")
            entry.setdefault("next_version", "")
            entry["merge_run"] = (branch_merges.run_line(mrun)
                                  if (mlive or mrecent) else {})
            # Merge all's queue (`merge_all_branches`): the branches still
            # to start, and why a chain stopped.
            entry["merge_queue"] = list(
                (getattr(self, "_merge_all_queue", None) or {}).get(root) or [])
            entry["merge_all_note"] = str(
                (getattr(self, "_merge_all_note", None) or {}).get(root) or "")
            if live or mlive:
                entry["merge_offered"] = False
                entry["merge_reason"] = branch_merges.BUSY_REFUSAL
            elif root in opened and entry.get("merge_offered"):
                entry["merge_offered"] = False
                entry["merge_reason"] = deploys.TERMINAL_OPEN_REFUSAL
                entry["held_run"] = opened[root]
            if live or mlive:
                entry["offered"] = False
                entry["reason"] = deploys.BUSY_REFUSAL
            elif root in opened and entry.get("offered"):
                entry["offered"] = False
                entry["reason"] = deploys.TERMINAL_OPEN_REFUSAL
                entry["held_run"] = opened[root]
            elif refusals.get(root) and entry.get("offered"):
                entry["reason"] = refusals[root]
            if root in stale_terms and not entry["held_run"]:
                # A finished run's idle terminal: named so a client can say
                # what the next press closes, but it holds nothing.
                entry["held_run"] = stale_terms[root]
            if entry["held_run"]:
                kind = kinds.get(root) or "stale"
                entry["held_stale"] = kind == "stale"
                # Read after `offered` is final: only an offered row may
                # say what Deploy will do.
                note = "stale_closed" \
                    if kind == "stale" and not entry.get("offered") else kind
                entry["held_note"] = deploys.HELD_NOTES.get(
                    note, deploys.HELD_NOTES["stale"])
            projects.append(entry)
        projects = projects[:deploys.MAX_PROJECTS]
        section = {"available": True, "projects": projects}
        self._live_backfill_roots()
        live_changed = self._live_note(fresh)
        live_changed |= self._release_note(runs)
        with lock:
            changed = section != getattr(self, "_deploy_section", None)
            self._deploy_section = section
        return changed or live_changed

    # --- the Live group (live_cards.py) ----------------------------------------

    def _live_state(self) -> dict:
        state = getattr(self, "_live_cards", None)
        if not isinstance(state, dict):
            state = live_cards.load(paths.LIVE_CARDS_PATH)
            self._live_cards = state
        return state

    def _live_note(self, fresh) -> bool:
        """Record as deployed every recent merged Done card a fresh reading
        proves is on the remote. **Executor only**; never raises. Only a
        trustworthy reading judges: a tracked remote, the trunk checked out
        and the whole unpushed list read (`more == 0`, no `read_failed`)."""
        store = getattr(self, "_board", None)
        if store is None or not fresh:
            return False
        try:
            now = time.time()
            found = []
            candidates = None
            for read_at, reading in fresh:
                if not isinstance(reading, dict):
                    continue
                branch = str(reading.get("branch") or "")
                trunk = str(reading.get("trunk") or "")
                if not (branch and reading.get("remote")
                        and reading.get("tracked")
                        and not reading.get("read_failed")
                        and int(reading.get("more") or 0) == 0):
                    continue
                if (trunk and branch != trunk) or \
                        (not trunk and branch not in ("main", "master")):
                    continue
                if candidates is None:
                    candidates = store.merged_done_since(
                        now - live_cards.CANDIDATE_SECONDS)
                label = str(reading.get("project") or "")
                root = dispatch.normalise_root(str(reading.get("root") or ""))
                mine = [c for c in candidates
                        if str(c.get("project") or "") == label
                        or dispatch.normalise_root(
                            str(c.get("project") or "")) == root]
                unpushed = [c.get("id") for c in reading.get("cards") or ()]
                # Each record keeps its card's folder; a card with none
                # takes the reading's.
                found.extend(
                    dict(c, root=c.get("root") or root)
                    for c in live_cards.deployed_candidates(
                        mine, unpushed, read_at))
            if not found:
                return False
            lock = self._deploy_lock_get()
            with lock:
                state, changed = live_cards.mark(self._live_state(), found, now)
                if not changed:
                    return False
                state = live_cards.prune(state, now)
                self._live_cards = state
            paths.atomic_write_json(paths.LIVE_CARDS_PATH, state)
            return True
        except Exception:
            logger.warning("live cards note failed", exc_info=True)
            return False

    def _live_card_roots(self) -> dict:
        """`{card id: folder}` off the board for records that carry none.
        **Blocking** — taken outside the deploy lock."""
        store = getattr(self, "_board", None)
        if store is None:
            return {}
        out = {}
        for cid, rec in (self._live_state().get("cards") or {}).items():
            if rec.get("root"):
                continue
            card = store.get(cid)
            root = str((card or {}).get("root") or "")
            if root:
                out[cid] = root
        return out

    def _live_backfill_roots(self) -> None:
        """Fill records written before `root` from the board, once a run.
        **Executor only**; never raises."""
        if getattr(self, "_live_roots_filled", False) \
                or getattr(self, "_board", None) is None:
            return
        try:
            found = self._live_card_roots()
            if found:
                with self._deploy_lock_get():
                    cards = dict(self._live_state().get("cards") or {})
                    for cid, root in found.items():
                        rec = cards.get(cid)
                        if rec is not None and not rec.get("root"):
                            cards[cid] = dict(rec, root=root)
                    state = {"cards": cards}
                    paths.atomic_write_json(paths.LIVE_CARDS_PATH, state)
                    self._live_cards = state
            self._live_roots_filled = True
        except Exception:
            logger.warning("live card folders not filled", exc_info=True)

    def _live_scope_of(self, rec: dict, card_root: str = "",
                       roots=None) -> str:
        """The one enrolled project a Live record belongs to, or "": its own
        folder, else its card's, else its label when exactly one enrolled
        project carries it."""
        folder = str(rec.get("root") or "") or str(card_root or "")
        if folder:
            return enrollment.enrolled_owner(worktrees.checkout_root(folder))
        label = str(rec.get("project") or "")
        if roots is None:
            roots = enrollment.enrolled_roots()
        named = [r for r in roots
                 if label and os.path.basename(r.rstrip("/")) == label]
        return named[0] if len(named) == 1 else ""

    def _live_shown_scopes(self, state: dict, now: float) -> list:
        """`[{root, project, count}]` over the cards Live draws."""
        rows = live_cards.shown(state, now)
        if not rows:
            return []
        records = state.get("cards") or {}
        card_roots = self._live_card_roots()
        roots = enrollment.enrolled_roots()
        counts: dict = {}
        for row in rows:
            owner = self._live_scope_of(records.get(row["id"]) or {},
                                        card_roots.get(row["id"], ""), roots)
            if owner:
                counts[owner] = counts.get(owner, 0) + 1
        return sorted(
            ({"root": r, "project": os.path.basename(r.rstrip("/")) or r,
              "count": n} for r, n in counts.items()),
            key=lambda s: (s["project"].lower(), s["root"]))

    def live_snapshot(self, board_ids=()) -> dict:
        """The board snapshot's `live` key (`live_cards.section`)."""
        try:
            state = self._live_state()
            done_recorded = 0
            store = getattr(self, "_board", None)
            ids = list((state.get("cards") or {}).keys())
            if store is not None and ids:
                done_recorded = store.done_count_among(ids)
            now = time.time()
            return live_cards.section(state, now, board_ids, done_recorded,
                                      self._live_shown_scopes(state, now))
        except Exception:
            logger.warning("live snapshot failed", exc_info=True)
            return {"available": True, "days": 7, "cards": [], "off_done": [],
                    "done_recorded": 0, "scopes": []}

    async def clear_live(self, root: Optional[str] = None) -> tuple:
        """Clear: retire every card the Live group shows, or one enrolled
        project's. Hides only; no card is deleted. `(ok, detail)`."""
        loop = asyncio.get_running_loop()
        scope = "all" if root is None else "project"

        def work():
            """`(project root or None, refusal, how many)`."""
            wanted, card_roots = None, {}
            if root is not None:
                try:
                    wanted = dispatch.normalise_root(str(root or "").strip())
                except (OSError, ValueError):
                    wanted = ""
                if not wanted or wanted not in enrollment.enrolled_roots():
                    return None, ("that folder is not an enrolled project; "
                                  "nothing was hidden"), 0
                # Read before the deploy lock: the two locks never nest.
                card_roots = self._live_card_roots()
            lock = self._deploy_lock_get()
            with lock:
                state = self._live_state()
                only = None
                if wanted is not None:
                    enrolled = enrollment.enrolled_roots()
                    only = {
                        cid for cid, rec in (state.get("cards") or {}).items()
                        if self._live_scope_of(
                            rec, card_roots.get(cid, ""), enrolled) == wanted}
                state, n = live_cards.clear(state, time.time(), only=only)
                if not n:
                    return wanted, live_cards.NOTHING_TO_CLEAR, 0
                paths.atomic_write_json(paths.LIVE_CARDS_PATH, state)
                self._live_cards = state
                return wanted, "", n
        try:
            wanted, refusal, n = await loop.run_in_executor(None, work)
        except Exception:
            logger.warning("live clear failed", exc_info=True)
            self._track_live_hidden(scope, False, 0)
            return False, "Dark Army could not save that change"
        self._track_live_hidden(scope, not refusal, n)
        if refusal:
            return False, refusal
        await self._publish_board()
        if wanted is not None:
            return True, live_cards.CLEARED_PROJECT_NOTE.format(
                n=n, project=os.path.basename(wanted.rstrip("/")) or wanted)
        return True, live_cards.CLEARED_NOTE.format(n=n)

    def _track_live_hidden(self, scope: str, ok: bool, count: int) -> None:
        self.track_event("live_cards_hidden", {
            "scope": scope, "outcome": "done" if ok else "refused",
            "count": int(count or 0)})

    @staticmethod
    def _deploy_run_key(run, mrun) -> Optional[tuple]:
        """What a pass remembers of a project's newest deploy and merge
        runs: a change in either re-reads the project first."""
        if not run and not mrun:
            return None
        return tuple(str((r or {}).get(k) or "") for r in (run, mrun)
                     for k in ("id", "state"))

    @staticmethod
    def _deploy_run_age(run, now: float) -> tuple:
        """`(live, recent)`: still at work, or finished within
        `deploys.SHOW_FINISHED_SECONDS` and not ended by the person. A deploy
        whose check failed after its push landed stays
        `SHOW_FAILED_CHECK_SECONDS`, while `done` or once it closed itself;
        one still waiting for a GitHub machine `SHOW_WAITING_CHECK_SECONDS`."""
        live = bool(run) and run.get("state") in review_run.LIVE_STATES
        if not run or live:
            return live, False
        ended = run.get("state") == "ended"
        keep = deploys.SHOW_FINISHED_SECONDS
        shown = not ended
        if not ended and str(run.get("error") or "").startswith("stopped by"):
            # A Lead stopped it while nobody watched: the row says so until a
            # newer deploy.
            keep = deploys.SHOW_FAILED_CHECK_SECONDS
        if not ended or run.get("closed_itself"):
            if review_run.check_failed_after_push(run):
                keep = deploys.SHOW_FAILED_CHECK_SECONDS
                shown = True
            elif review_run.check_waiting_after_push(run):
                keep = deploys.SHOW_WAITING_CHECK_SECONDS
                shown = True
        return live, shown \
            and now - float(run.get("finished_at") or 0.0) < keep

    def deploy_snapshot(self) -> dict:
        """The board snapshot's `deploy` key: `{available, projects}`. The
        reading the last reconcile kept; nothing is computed here. Never a
        credential: every URL went through `deploys.redact_url`."""
        section = getattr(self, "_deploy_section", None)
        if not isinstance(section, dict):
            section = {"available": True, "projects": []}
        # Versioned deploys ride the same key (docs/deploy.md, *Versions*):
        # every finished deploy's version and notes, newest first.
        return dict(section,
                    releases=self.releases_snapshot().get("releases") or [])

    # --- the verbs -------------------------------------------------------------

    async def start_deploy(self, root, pressed: Optional[dict] = None) -> tuple:
        """Deploy one project: a fresh reading, then a review run in deploy
        mode. `(ok, detail)`; the run id on success. `pressed` (`{tab,
        terminal, label}`) is a Lead's press on a hand-off, never off the
        wire; `None` is the person's."""
        canonical = dispatch.normalise_root(str(root or ""))
        if not canonical:
            return False, "Dark Army needs an enrolled project"
        enrolled = {dispatch.normalise_root(r)
                    for r in enrollment.enrolled_roots() if r}
        if canonical not in enrolled:
            return False, "that folder is not one of Dark Army's projects"
        if self._fast_landing_in(canonical):
            return False, fast_track.DEPLOY_REFUSAL
        loop = asyncio.get_running_loop()
        reading = await loop.run_in_executor(
            None, self._deploy_reading_sync, canonical)
        if not reading.get("offered"):
            return False, reading.get("reason") or deploys.NOTHING_REFUSAL
        steps = deploys.steps_for(remote=reading["remote"],
                                  branch=reading["branch"],
                                  vis=reading["visibility"],
                                  tracked=bool(reading.get("tracked")),
                                  ci_reruns=self._ci_reruns(),
                                  repairs=bool(getattr(
                                      self, "deploy_repairs_enabled", False)))
        # Every deploy is a numbered release (`releases.py`): the version is
        # decided here, its notes written by the run ahead of the security
        # check, so the check reads them and the commit carries them.
        version = str(reading.get("next_version") or "")
        if releases.parse_version(version) is not None:
            day = time.strftime("%Y-%m-%d", time.localtime())
            steps = [releases.step(version, day)] + steps
        else:
            version = ""
        plan = {
            "steps": steps,
            "remote": reading["remote"],
            "visibility": reading["visibility"],
            "version": version,
            "pressed": dict(pressed or {}),
        }
        if self._quiet_hold():
            return True, self._quiet_keep_deploy(canonical, pressed)
        ok, detail = await self.start_review(canonical, DEPLOY_TOOL, [],
                                             deploy=plan)
        if ok:
            self._deploy_refused(canonical, "")
            self._deploy_forget(canonical)
            try:
                self._deploy_note_terminals()
                if await loop.run_in_executor(None, self._reconcile_deploy):
                    await self._publish_board()
            except Exception:
                logger.debug("deploy republish failed", exc_info=True)
        return ok, detail

    # --- a running Deploy: stop, note, answer (`docs/deploy.md`) ------------

    def _deploy_run_bound(self, run_id: str) -> tuple:
        """`(record, handle, session_id, refusal)` for a live deploy run,
        read now: the terminal at its handle wears the run's name and is bound
        to a session."""
        with self._review_lock:
            rec = self._review_find(run_id)
            rec = dict(rec) if rec is not None else None
        if rec is None or rec.get("mode") != deploys.MODE:
            return None, "", "", REVIEW_GONE_REFUSAL
        if rec.get("state") not in review_run.LIVE_STATES:
            return None, "", "", REVIEW_ENDED_REFUSAL
        if not self._pty.connected:
            return None, "", "", REVIEW_HOST_DOWN_REFUSAL
        handle = self._review_resolve_handle(run_id, rec)
        term = self._pty.get(handle) if handle else None
        if term is None or term.exited:
            return None, "", "", REVIEW_TERMINAL_GONE_REFUSAL
        if term.name != review_run.pty_name(run_id):
            return None, "", "", REVIEW_IDENTITY_REFUSAL
        session_id = str(term.session_id or rec.get("session_id") or "")
        if not session_id:
            return None, "", "", REVIEW_NOT_BOUND_REFUSAL
        return rec, handle, session_id, ""

    async def stop_deploy_run(self, run_id: str, by: str) -> tuple:
        """The person's own Stop on a running deploy's session, pressed by
        `by`. Nothing is discarded. `(ok, detail)`."""
        async with self._dispatch_lock:
            rec, _handle, session_id, refusal = self._deploy_run_bound(run_id)
            if refusal:
                return False, refusal
            self._review_set(run_id, stopped_by=by)
            try:
                ok, detail = await self.stop_session_recorded(session_id)
            except BaseException:
                self._review_set(run_id, stopped_by="")
                raise
            if not ok:
                self._review_set(run_id, stopped_by="")
                return False, str(detail)
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._review_save)

        def read():
            lines = review_run.parse_steps(scout_report.read_text(
                review_run.folder_for(run_id) / review_run.STEPS_NAME))["lines"]
            status = next((ln["status"] for ln in lines if ln["id"] == "push"),
                          "")
            return status, self._deploy_reading_sync(rec["root"])

        pushed = next((ln.get("status") for ln in rec.get("ledger") or []
                       if ln.get("id") == "push"), "")
        changed = None
        try:
            status, reading = await loop.run_in_executor(None, read)
            pushed = status or pushed
            changed = reading.get("changed")
        except Exception:
            logger.warning("could not read a stopped deploy", exc_info=True)
        if pushed == "done":
            words = "its push had landed"
        elif pushed in ("failed", "skipped"):
            words = "nothing was pushed"
        else:
            words = "whether anything was pushed is not known"
        files = ("the count of unsaved files could not be read"
                 if changed is None else
                 f"{changed} {'file' if changed == 1 else 'files'} not "
                 "committed, left in the project")
        return True, f"deploy {run_id} stopped; {words}; {files}"

    async def note_deploy_run(self, run_id: str, by: str, text: str) -> tuple:
        """One line typed into a running deploy under a head that says it is
        no answer. `(ok, detail)`."""
        text = " ".join(str(text or "").split())
        if not text:
            return False, DEPLOY_NOTE_EMPTY_REFUSAL
        if len(text) > MAX_DEPLOY_NOTE_CHARS:
            return False, DEPLOY_NOTE_LONG_REFUSAL
        _rec, handle, session_id, refusal = self._deploy_run_bound(run_id)
        if refusal:
            return False, refusal
        ok, why = await self._deploy_type(
            handle, session_id, deploys.note_line(by, text))
        return ok, why or "note sent"

    async def answer_deploy_run(self, run_id: str, session_id: str,
                                choice: str) -> tuple:
        """The Lead that pressed this Deploy answers its question. Every
        condition is read again inside the terminal's lane, so an answer the
        person gave first wins. `(ok, detail)`."""
        if choice not in (deploys.CI_YES, deploys.CI_NO):
            return False, DEPLOY_CHOICE_REFUSAL

        def refused():
            rec, handle, sid, refusal = self._deploy_run_bound(run_id)
            if refusal:
                return "", "", refusal
            if not review_run.asking(rec):
                return "", "", DEPLOY_NOT_ASKING_REFUSAL
            lead = self._lead_of(session_id)
            if (rec.get("pressed_by") != "lead" or lead is None
                    or not rec.get("pressed_terminal")
                    or lead[0] != rec.get("pressed_tab")
                    or lead[1] != rec.get("pressed_terminal")):
                return "", "", DEPLOY_NOT_PRESSER_REFUSAL
            # The drawn frame may be old: the live state must wait too, and
            # no line entered there may still be unconfirmed (the person's
            # own answer, its prompt hook not yet in).
            if (self._chief_row(sid)[1] != "waiting"
                    or self._reconciled_categories().get(sid) != "waiting"
                    or self._unheard_shown(sid)
                    or sid in self._typed_unconfirmed):
                return "", "", DEPLOY_NOT_ASKING_REFUSAL
            return handle, sid, ""

        handle, sid, refusal = refused()
        if refusal:
            return False, refusal
        line = deploys.answer_line(self._lead_of(session_id)[2], choice)
        ok, why = await self._deploy_type(
            handle, sid, line, still=lambda: refused()[2])
        return ok, why or "answer sent"

    async def _deploy_type(self, handle: str, session_id: str, line: str,
                           still=None) -> tuple:
        """Type `line` in the run's steering lane, memory-only, with every
        refusal of a phone's line (a permission prompt, an open pop-up, a
        person's draft, control characters)."""
        async def work():
            refusal = still() if still is not None else ""
            if refusal:
                return False, refusal
            return await self._terminal_line_input(
                handle, line, session_id, from_phone=True)

        with steering.composing():
            ok, why = await self._steer("terminal_line", session_id, {},
                                        key="pty:" + handle, work=work)
        return bool(ok), str(why or "")

    async def start_branch_merge(self, root, branch) -> tuple:
        """Review and merge one branch no card owns: a fresh reading, then a
        review run in merge mode. The branch must be one the fresh reading
        lists — a name off the wire is matched, never trusted. `(ok,
        detail)`; the run id on success."""
        if self._restart_hold() in HELD:
            return False, self._batch_held_refusal()
        with self._standing_starting():
            return await self._start_branch_merge_gated(root, branch)

    async def _start_branch_merge_gated(self, root, branch) -> tuple:
        canonical = dispatch.normalise_root(str(root or ""))
        if not canonical:
            return False, "Dark Army needs an enrolled project"
        enrolled = {dispatch.normalise_root(r)
                    for r in enrollment.enrolled_roots() if r}
        if canonical not in enrolled:
            return False, "that folder is not one of Dark Army's projects"
        name = str(branch or "")
        if not deploys.safe_branch(name):
            return False, deploys.UNSAFE_NAME_REFUSAL
        loop = asyncio.get_running_loop()
        reading = await loop.run_in_executor(
            None, self._deploy_reading_sync, canonical)
        row = next((b for b in reading.get("branches") or []
                    if b.get("name") == name), None)
        if row is None:
            return False, branch_merges.NOT_LISTED_REFUSAL
        if not reading.get("merge_offered"):
            return False, (reading.get("merge_reason")
                           or branch_merges.NOT_LISTED_REFUSAL)
        trunk = str(reading.get("trunk") or "")
        plan = {"steps": branch_merges.steps_for(branch=name, trunk=trunk),
                "branch": name, "trunk": trunk,
                "worktree": str(row.get("worktree") or "")}
        # A rebuild may have begun while the branch was being read.
        if self._restart_hold() in HELD:
            return False, self._batch_held_refusal()
        ok, detail = await self.start_review(canonical, DEPLOY_TOOL, [],
                                             merge=plan)
        if ok:
            self._deploy_forget(canonical)
            try:
                self._deploy_note_terminals()
                if await loop.run_in_executor(None, self._reconcile_deploy):
                    await self._publish_board()
            except Exception:
                logger.debug("merge republish failed", exc_info=True)
        return ok, detail

    async def merge_all_branches(self, root) -> tuple:
        """REVIEW & MERGE ALL on a project's unmerged branches: the first
        branch's merge run now, the rest one after another as each run
        finishes — a detached task that waits while the project is busy
        and moves on past a branch that is no longer listed. `(ok,
        detail)`."""
        canonical = dispatch.normalise_root(str(root or ""))
        if not canonical:
            return False, "Dark Army needs an enrolled project"
        queues = self._merge_all_queues()
        if queues.get(canonical):
            return False, MERGE_ALL_BUSY
        loop = asyncio.get_running_loop()
        reading = await loop.run_in_executor(
            None, self._deploy_reading_sync, canonical)
        names = [str(b.get("name") or "")
                 for b in reading.get("branches") or [] if b.get("name")]
        if not names:
            return False, MERGE_ALL_NOTHING
        ok, detail = await self.start_branch_merge(canonical, names[0])
        if not ok:
            return False, detail
        rest = names[1:]
        self._merge_all_notes().pop(canonical, None)
        self._log_event("branch_merge_all",
                        project=os.path.basename(canonical) or "",
                        detail={"count": len(names)})
        if rest:
            queues[canonical] = list(rest)
            task = asyncio.ensure_future(self._merge_all_rest(canonical))
            tasks = getattr(self, "_deploy_tasks", None)
            if tasks is None:
                tasks = self._deploy_tasks = set()
            tasks.add(task)
            task.add_done_callback(tasks.discard)
            await self._merge_all_republish()
            return True, (f"Merging {names[0]}; then {len(rest)} more, "
                          "one after another.")
        return True, f"Merging {names[0]}."

    def _merge_all_queues(self) -> dict:
        """`{root: [branch names still to start]}` for Merge all."""
        queues = getattr(self, "_merge_all_queue", None)
        if queues is None:
            queues = self._merge_all_queue = {}
        return queues

    def _merge_all_notes(self) -> dict:
        """`{root: why Merge all stopped}`, kept until the next press."""
        notes = getattr(self, "_merge_all_note", None)
        if notes is None:
            notes = self._merge_all_note = {}
        return notes

    async def _merge_all_republish(self) -> None:
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(
                None, functools.partial(self._reconcile_deploy, True))
            await self._publish_board()
        except Exception:
            logger.debug("merge-all republish failed", exc_info=True)

    async def _merge_all_rest(self, canonical: str) -> None:
        """Start each queued branch once the project is free. A busy
        project is waited on (at most `MERGE_ALL_WAIT_SECONDS` a branch);
        a branch no longer listed is skipped; any other refusal stops the
        chain and is kept, so the group says why."""
        queues = self._merge_all_queues()
        try:
            while queues.get(canonical):
                name = queues[canonical][0]
                waited = 0.0
                ok, detail = False, ""
                while waited < MERGE_ALL_WAIT_SECONDS:
                    await asyncio.sleep(MERGE_ALL_POLL_SECONDS)
                    # Quiet time is no part of the wait.
                    if not self._quiet_hold():
                        waited += MERGE_ALL_POLL_SECONDS
                    if canonical not in queues:
                        return
                    try:
                        self._deploy_note_terminals()
                        ok, detail = await self.start_branch_merge(
                            canonical, name)
                    except Exception:
                        logger.warning("merge of %s failed to start", name,
                                       exc_info=True)
                        ok, detail = False, "the merge could not be started"
                    if ok or not (detail in MERGE_ALL_WAIT_REFUSALS
                                  or dispatch.is_transient(detail)):
                        break
                left = queues.get(canonical) or []
                if left and left[0] == name:
                    left.pop(0)
                if ok or detail == branch_merges.NOT_LISTED_REFUSAL:
                    await self._merge_all_republish()
                    continue
                logger.info("merge all in %s stopped at %s: %s",
                            canonical, name, detail)
                self._merge_all_notes()[canonical] = (
                    f"Merge all stopped at {name}: "
                    f"{detail or 'it waited too long'}")
                break
        finally:
            queues.pop(canonical, None)
            await self._merge_all_republish()

    def merge_all_stop(self, root) -> tuple:
        """Drop the branches Merge all has not started yet; a run already
        under way carries on."""
        canonical = dispatch.normalise_root(str(root or ""))
        left = self._merge_all_queues().pop(canonical, None)
        if not left:
            return False, "nothing is queued for this project"
        return True, f"{len(left)} queued {'merge' if len(left) == 1 else 'merges'} dropped."

    async def deploy_all(self, roots=None) -> tuple:
        """Deploy every project the group offers, one after another, the
        launch cooldown apart. Answers at once with what will be deployed;
        the rest is a detached task. `(ok, detail)`. `roots`, when given,
        narrows the press to those projects — the ones the panel's project
        rail is showing; None (an older client) means every offered one."""
        loop = asyncio.get_running_loop()
        self._deploy_note_terminals()
        # Every project with no reading yet is read now: a project the
        # per-pass cap had not reached is never left out without a word.
        await loop.run_in_executor(
            None, functools.partial(self._reconcile_deploy, True))
        offered = [p for p in self.deploy_snapshot().get("projects") or []
                   if p.get("offered")]
        if roots is not None:
            chosen = {dispatch.normalise_root(str(r)) for r in roots if r}
            offered = [p for p in offered
                       if dispatch.normalise_root(p["root"]) in chosen]
        if not offered:
            return False, DEPLOY_ALL_NOTHING
        roots = [p["root"] for p in offered]
        names = [p.get("project") or p["root"] for p in offered]
        first_ok, first_detail = await self.start_deploy(roots[0])
        if not first_ok:
            self._deploy_refused(roots[0], first_detail)
        rest = roots[1:]
        if rest:
            task = asyncio.ensure_future(self._deploy_rest(rest))
            tasks = getattr(self, "_deploy_tasks", None)
            if tasks is None:
                tasks = self._deploy_tasks = set()
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        if first_ok and self._quiet_hold():
            return True, first_detail    # kept, not started
        head = (f"Deploying {names[0]}" if first_ok
                else f"{names[0]} was not deployed: {first_detail}")
        if rest:
            head += ("; then " + ", ".join(names[1:])
                     + ", one after another")
        return bool(first_ok or rest), head + "."

    async def _deploy_rest(self, roots: list) -> None:
        """The later projects of Deploy all. A transient refusal (the
        cooldown, the machine or project busy) is retried a bounded number
        of times; a lasting one is kept, so the project's row says it."""
        for root in roots:
            detail = ""
            for _attempt in range(DEPLOY_RETRIES):
                await asyncio.sleep(dispatch.DISPATCH_COOLDOWN + 1.0)
                try:
                    ok, detail = await self.start_deploy(root)
                except Exception:
                    logger.warning("deploy of %s failed to start", root,
                                   exc_info=True)
                    ok, detail = False, "the deploy could not be started"
                if ok or not dispatch.is_transient(detail):
                    break
            if not ok:
                logger.info("deploy of %s not started: %s", root, detail)
                self._deploy_refused(dispatch.normalise_root(root), detail)
                self._deploy_forget(dispatch.normalise_root(root))


__all__ = ["DeployVerbsMixin", "DEPLOY_TOOL"]
