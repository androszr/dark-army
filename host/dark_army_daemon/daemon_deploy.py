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
import threading
import time
from typing import Optional

from . import deploys
from . import dispatch
from . import enrollment
from . import review_run
from . import work_record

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


class DeployVerbsMixin:
    """State it expects on the instance (set lazily here, so `__init__`
    needs nothing): `deploy_remotes`, `_deploy_cache`, `_deploy_section`."""

    # --- the setting -----------------------------------------------------------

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
        """One project's Deploy entry. **Blocking**; executor only. Never
        raises: a git read that fails is a refusal in words."""
        label = enrollment.enrolled_label(canonical)
        setting = self._deploy_setting(canonical)
        vis = deploys.visibility(setting)

        def entry(**kw) -> dict:
            base = dict(root=canonical, project=label, branch="", remote="",
                        remote_url="", vis=vis, commits=[], total=0,
                        changed=0, cards_by_short={})
            base.update(kw)
            return deploys.build_entry(**base)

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
        remotes = deploys.parse_remotes(
            raw.decode("utf-8", "replace") if ok else "")
        ok, raw, _why = self._git_blocking(
            work_record.argv_upstream(canonical), canonical)
        upstream = raw.decode("utf-8", "replace").strip() if ok else ""
        remote, refusal = deploys.resolve_remote(
            setting.get("remote", ""), remotes, upstream, branch)
        if refusal:
            return entry(branch=branch, changed=changed, refusal=refusal)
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
        commits = deploys.parse_log(raw) if ok else []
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
        shorts = [deploys.card_short_id(c["subject"]) for c in commits]
        shorts = [s for s in shorts if s]
        cards_by_short = {}
        store = getattr(self, "_board", None)
        if shorts and store is not None:
            try:
                cards_by_short = store.cards_by_short_ids(shorts)
            except Exception:
                logger.debug("deploy card lookup failed", exc_info=True)
        # Fails closed: a trunk Dark Army cannot name is main or master only.
        refusal = ""
        if not trunk:
            if branch not in ("main", "master"):
                refusal = deploys.TRUNK_UNKNOWN_REFUSAL.format(branch=branch)
        elif branch != trunk:
            refusal = deploys.NOT_TRUNK_REFUSAL.format(branch=branch,
                                                       trunk=trunk)
        return entry(branch=branch, remote=remote, remote_url=url,
                     commits=commits, total=total, changed=changed,
                     cards_by_short=cards_by_short, refusal=refusal,
                     tracked=bool(tracked))

    def _deploy_runs_by_root(self) -> dict:
        """The newest deploy-mode run per root, as records."""
        lock = getattr(self, "_review_lock", None)
        if lock is None:
            return {}
        with lock:
            runs = [dict(r) for r in getattr(self, "_review_runs", []) or []
                    if r.get("mode") == deploys.MODE]
        out: dict = {}
        for rec in sorted(runs, key=lambda r: float(r.get("started_at") or 0)):
            out[str(rec.get("root") or "")] = rec
        return out

    def _deploy_note_terminals(self) -> None:
        """**Loop only.** Which projects' newest run is `done` with its
        terminal still open: `start_review` refuses those as busy, so the
        group must not offer them. Read here because the pty table is the
        loop's; the executor pass reads the frozen set."""
        opened = set()
        try:
            for root, rec in self._deploy_runs_by_root().items():
                if rec.get("state") == "done" and self._review_terminal_open(rec):
                    opened.add(root)
            lock = getattr(self, "_review_lock", None)
            if lock is not None:
                with lock:
                    others = [dict(r) for r in getattr(self, "_review_runs", [])
                              or [] if r.get("mode") != deploys.MODE
                              and r.get("state") == "done"]
                for rec in others:
                    if self._review_terminal_open(rec):
                        opened.add(str(rec.get("root") or ""))
        except Exception:
            logger.debug("deploy terminal check failed", exc_info=True)
        self._deploy_open_terms = frozenset(opened)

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
        newer one. `full` reads every project that has no reading yet."""
        guard = getattr(self, "_deploy_pass_lock", None)
        if guard is None:
            guard = self._deploy_pass_lock = threading.Lock()
        try:
            with guard:
                return self._reconcile_deploy_inner(full)
        except Exception:
            logger.warning("deploy reconcile failed", exc_info=True)
            return False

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
        seen_runs = dict(getattr(self, "_deploy_run_seen", None) or {})
        opened = getattr(self, "_deploy_open_terms", None) or frozenset()
        now = time.time()
        stale = []
        for root in roots:
            hit = cache.get(root)
            run = runs.get(root)
            run_key = (str(run.get("id")), str(run.get("state"))) if run else None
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
        for _at, root in picked:
            if checkout is not None and not checkout(root):
                cache[root] = (now, None)
            else:
                cache[root] = (now, self._deploy_reading_sync(root))
            run = runs.get(root)
            seen_runs[root] = ((str(run.get("id")), str(run.get("state")))
                               if run else None)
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
            live = bool(run) and run.get("state") in review_run.LIVE_STATES
            recent = bool(run) and not live and run.get("state") != "ended" \
                and now - float(run.get("finished_at") or 0.0) \
                < deploys.SHOW_FINISHED_SECONDS
            if entry is None:
                if not (live or recent):
                    continue
                entry = deploys.build_entry(
                    root=root, project=str(run.get("project") or ""),
                    branch="", remote=str(run.get("remote") or ""),
                    remote_url="", vis=str(run.get("visibility") or "unset"),
                    commits=[], total=0, changed=0, cards_by_short={})
            if not (deploys.has_news(entry) or live or recent):
                continue
            entry["run"] = deploys.run_line(run) if (live or recent) else {}
            if live:
                entry["offered"] = False
                entry["reason"] = deploys.BUSY_REFUSAL
            elif root in opened and entry.get("offered"):
                entry["offered"] = False
                entry["reason"] = deploys.TERMINAL_OPEN_REFUSAL
            elif refusals.get(root) and entry.get("offered"):
                entry["reason"] = refusals[root]
            projects.append(entry)
        projects = projects[:deploys.MAX_PROJECTS]
        section = {"available": True, "projects": projects}
        with lock:
            changed = section != getattr(self, "_deploy_section", None)
            self._deploy_section = section
        return changed

    def deploy_snapshot(self) -> dict:
        """The board snapshot's `deploy` key: `{available, projects}`. The
        reading the last reconcile kept; nothing is computed here. Never a
        credential: every URL went through `deploys.redact_url`."""
        section = getattr(self, "_deploy_section", None)
        if not isinstance(section, dict):
            return {"available": True, "projects": []}
        return section

    # --- the verbs -------------------------------------------------------------

    async def start_deploy(self, root) -> tuple:
        """Deploy one project: a fresh reading, then a review run in deploy
        mode. `(ok, detail)`; the run id on success."""
        canonical = dispatch.normalise_root(str(root or ""))
        if not canonical:
            return False, "Dark Army needs an enrolled project"
        enrolled = {dispatch.normalise_root(r)
                    for r in enrollment.enrolled_roots() if r}
        if canonical not in enrolled:
            return False, "that folder is not one of Dark Army's projects"
        loop = asyncio.get_running_loop()
        reading = await loop.run_in_executor(
            None, self._deploy_reading_sync, canonical)
        if not reading.get("offered"):
            return False, reading.get("reason") or deploys.NOTHING_REFUSAL
        plan = {
            "steps": deploys.steps_for(remote=reading["remote"],
                                       branch=reading["branch"],
                                       vis=reading["visibility"],
                                       tracked=bool(reading.get("tracked"))),
            "remote": reading["remote"],
            "visibility": reading["visibility"],
        }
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
