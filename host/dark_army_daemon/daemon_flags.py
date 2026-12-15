"""The daemon half of feature flags (`docs/feature-flags.md`).

`BobDaemon` inherits `FlagsMixin`. The **loop** owns the store and the
published section: `save_flag` / `delete_flag` validate on the loop under one
lock, write `feature-flags.json` through the executor and rebuild the section
from the facts already held, so a saved flag rides the next frame without
waiting for git. The **executor** owns git and the project files:
`_flags_refresh` is its own single-flight job (never the agents-snapshot hop,
which a slow `git` would delay for the whole fleet), visits at most
`MAX_GIT_ROOTS_PER_PASS` roots a pass, and hands the facts back to the loop.

Nothing on a request path spawns a process or reads a file:
`flags_snapshot()` and `flag_report()` return what was composed last.
"""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import time
from typing import Optional

from . import enrollment
from . import feature_flags as ff
from . import paths

logger = logging.getLogger("dark-army.flags")


class _FlagsState:
    """What the mixin holds. Built lazily: tests build `BobDaemon` with
    `__new__`. Every field is rebound, never mutated in place, except the
    small bookkeeping sets that only the loop touches."""

    def __init__(self):
        self.store = ff.empty_store()
        self.facts: dict = {}
        self.checked_at: dict = {}
        # root -> the generation of its last save-made dirty mark
        self.dirty: dict = {}
        self.dirty_gen = 0
        self.cursor = 0
        self.own_root = ""
        self.names: dict = {}
        self.section: Optional[dict] = None
        self.fingerprint = ""
        self.inflight = False
        self.files_pending = True
        self.lock: Optional[asyncio.Lock] = None


class FlagsMixin:
    # --- state -------------------------------------------------------------

    def _flags_state(self) -> _FlagsState:
        state = self.__dict__.get("_flags_held")
        if state is None:
            state = self.__dict__.setdefault("_flags_held", _FlagsState())
        return state

    def _flags_load(self) -> None:
        """Read the store and compose the first section. Constructor time,
        before the loop runs, so a first frame already carries the flags."""
        state = self._flags_state()
        state.store = ff.load(paths.FEATURE_FLAGS_PATH)
        try:
            roots = sorted(enrollment.enrolled_roots())
        except Exception:
            logger.debug("flags: enrolled roots unreadable", exc_info=True)
            roots = []
        state.facts = {r: ff.unchecked_fact(r) for r in roots}
        state.names = self._flags_device_names()
        self._flags_compose(announce=False)

    def _flags_device_names(self) -> dict:
        from . import devices
        try:
            return {f"phone:{d.get('id')}": str(d.get("name") or "iPhone")
                    for d in devices.paired() if d.get("id")}
        except Exception:
            logger.debug("flags: devices unreadable", exc_info=True)
            return {}

    def _flags_compose(self, *, announce: bool = True,
                       store: Optional[dict] = None,
                       facts: Optional[dict] = None) -> dict:
        """Rebuild the section from the store and the held facts, publish it
        to `feature_flags.enabled`, and announce it when it changed. Pure
        composition; the loop only (or the constructor)."""
        state = self._flags_state()
        sec = ff.section(store if store is not None else state.store,
                         facts if facts is not None else state.facts,
                         state.own_root, state.names)
        fingerprint = _fingerprint(sec)
        changed = fingerprint != state.fingerprint
        state.section = sec
        state.fingerprint = fingerprint
        ff.publish(sec)
        if changed:
            state.files_pending = True
            if announce:
                self._flags_notify()
        return sec

    def _flags_notify(self) -> None:
        """Announce the moved section: `state()` carries it. Loop only."""
        try:
            self._notify_board()
        except Exception:
            logger.debug("flags notify failed", exc_info=True)

    # --- reads (never spawn, never read a file) -----------------------------

    def flags_snapshot(self) -> dict:
        """The `flags` section of the frame: `available` is stated, no secret
        and no moving clock ride here."""
        sec = self._flags_state().section
        if sec is None:
            return {"available": False, "reason": "Dark Army is starting",
                    "revision": 0, "max_flags": ff.MAX_FLAGS, "own_root": "",
                    "projects": [], "flags": []}
        return sec

    def flag_report(self, root: Optional[str] = None) -> Optional[dict]:
        """`GET /api/flags`: every project with each flag's `on` and `why`;
        with `root`, that project's file body (as a dict), or None when the
        root is not one of the enrolled projects the section holds."""
        sec = self.flags_snapshot()
        if root is None:
            return ff.report(sec)
        for project in sec.get("projects") or []:
            if project.get("root") == root:
                return json.loads(ff.project_file(sec, root))
        return None

    # --- writes --------------------------------------------------------------

    def _flags_lock(self) -> asyncio.Lock:
        state = self._flags_state()
        if state.lock is None:
            state.lock = asyncio.Lock()
        return state.lock

    def _flags_find(self, store: dict, key: str) -> Optional[dict]:
        for flag in store.get("flags") or []:
            if flag.get("key") == key:
                return flag
        return None

    async def _flags_commit(self, new_store: dict) -> str:
        """Write `new_store`, then adopt it. `""` or a refusal. Under the
        lock, on the loop."""
        state = self._flags_state()
        facts = self._flags_facts_view()
        names = self._flags_device_names()
        sec = ff.section(new_store, facts, state.own_root, names)
        if ff.section_bytes(sec) > ff.SECTION_MAX_BYTES:
            return ff.TOO_BIG
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(
                None, ff.save, paths.FEATURE_FLAGS_PATH, new_store)
        except OSError as exc:
            logger.warning("flags: could not write the store: %s", exc)
            return "Dark Army could not write feature-flags.json"
        state.store = new_store
        state.names = names
        state.facts = facts
        if any(f.get("from_commit") for f in new_store.get("flags") or []):
            state.dirty_gen += 1
            for root in facts:
                state.dirty[root] = state.dirty_gen
        self._flags_compose()
        return ""

    def _flags_facts_view(self) -> dict:
        """The held facts widened to every enrolled root (an unchecked fact
        for one the refresh has not reached)."""
        state = self._flags_state()
        try:
            roots = enrollment.enrolled_roots()
        except Exception:
            logger.debug("flags: enrolled roots unreadable", exc_info=True)
            roots = set(state.facts)
        return {r: state.facts.get(r) or ff.unchecked_fact(r)
                for r in sorted(roots)}

    def _flags_devices(self) -> set:
        from . import devices
        try:
            return {str(d.get("id")) for d in devices.paired() if d.get("id")}
        except Exception:
            logger.debug("flags: devices unreadable", exc_info=True)
            return set()

    async def save_flag(self, payload: dict) -> dict:
        """Create or update one flag. `{"ok", "detail", "current"}`; `current`
        is the flag as stored when a refusal concerns an existing one."""
        state = self._flags_state()
        async with self._flags_lock():
            store = state.store
            if not store.get("available", True):
                return _refused(store.get("reason") or "the flag store is "
                                "unavailable")
            flag, refusal = ff.validate(
                payload, enrolled=_enrolled(), devices=self._flags_devices())
            if flag is None:
                return _refused(refusal)
            existing = self._flags_find(store, flag["key"])
            expected = payload.get("expected_revision")
            if expected in (None, ""):
                if existing is not None:
                    return _refused("a flag with this key already exists",
                                    existing)
                if len(store.get("flags") or []) >= ff.MAX_FLAGS:
                    return _refused(f"Dark Army keeps at most {ff.MAX_FLAGS} "
                                    "flags — delete one first")
                revision = 1
                merged = dict(flag)
            else:
                try:
                    want = int(expected)
                except (TypeError, ValueError):
                    return _refused("expected_revision must be a number")
                if existing is None:
                    return _refused("that flag no longer exists")
                if existing.get("revision") != want:
                    return _refused("somebody changed this flag since you "
                                    "opened it", existing)
                revision = want + 1
                merged = dict(existing)
                merged.update(flag)
            merged["revision"] = revision
            merged["updated_at"] = time.time()
            flags = [f for f in store["flags"] if f.get("key") != flag["key"]]
            flags.append(ff._flag_from_raw(merged))
            flags.sort(key=lambda f: f["key"])
            new_store = dict(store, flags=flags,
                             revision=int(store.get("revision") or 0) + 1)
            problem = await self._flags_commit(new_store)
            if problem:
                return _refused(problem)
            return {"ok": True, "detail": "saved",
                    "current": self._flags_find(state.store, flag["key"])}

    async def delete_flag(self, key: str, expected_revision: int) -> dict:
        """Delete one flag, guarded by the revision the panel last drew and
        re-checked under the lock at the moment of deletion."""
        state = self._flags_state()
        async with self._flags_lock():
            store = state.store
            if not store.get("available", True):
                return _refused(store.get("reason") or "the flag store is "
                                "unavailable")
            existing = self._flags_find(store, key)
            if existing is None:
                return _refused("that flag no longer exists")
            if existing.get("revision") != expected_revision:
                return _refused("somebody changed this flag since you opened "
                                "it", existing)
            new_store = dict(
                store,
                flags=[f for f in store["flags"] if f.get("key") != key],
                revision=int(store.get("revision") or 0) + 1)
            problem = await self._flags_commit(new_store)
            if problem:
                return _refused(problem)
            return {"ok": True, "detail": "deleted", "current": None}

    # --- the tick ----------------------------------------------------------

    async def _flags_tick(self) -> None:
        """Every `FLAGS_TICK_SECONDS`: one single-flight refresh on the
        executor. The first pass runs at once."""
        while True:
            try:
                await self._flags_pass()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("flags tick failed; continuing", exc_info=True)
            await asyncio.sleep(ff.FLAGS_TICK_SECONDS)

    async def _flags_pass(self) -> None:
        state = self._flags_state()
        if state.inflight:
            return
        state.inflight = True
        loop = asyncio.get_running_loop()
        try:
            commits = self._flags_commits_by_root()
            result = await loop.run_in_executor(
                None, self._flags_refresh, dict(state.facts), dict(state.dirty),
                dict(state.checked_at), state.cursor, commits)
            self._flags_publish(result)
            # Every pass: a write is a content compare, so a file the person
            # deleted, or a folder that appeared since, is put right within
            # a tick, and a root that refused is tried again.
            state.files_pending = False
            retry = await loop.run_in_executor(
                None, self._flags_write_files, state.section)
            state.files_pending = state.files_pending or retry
        finally:
            state.inflight = False

    def _flags_commits_by_root(self) -> dict:
        """The commits each root must answer ancestry for, from the held
        store. Loop only; the executor reads the copy."""
        state = self._flags_state()
        out = {}
        for root in state.facts or self._flags_facts_view():
            wanted = set()
            for flag in state.store.get("flags") or []:
                commit = flag.get("from_commit")
                projects = flag.get("projects") or []
                if commit and (not projects or root in projects):
                    wanted.add(commit)
            out[root] = wanted
        return out

    def _flags_git(self, argv: list, root: str) -> tuple:
        """Run one git argv: `(returncode, stdout)`. Argv only, `cwd=root`,
        a clean environment and a timeout. Raises `subprocess.TimeoutExpired`
        or `OSError`; the caller records those as "not checked yet"."""
        from . import subprocess_env
        proc = subprocess.run(
            argv, cwd=root, env=subprocess_env.clean_env(),
            capture_output=True, timeout=ff.GIT_TIMEOUT_SECONDS, check=False)
        return proc.returncode, proc.stdout

    def _flags_refresh(self, facts: dict, dirty: dict, checked_at: dict,
                       cursor: int, commits: dict) -> dict:
        """Executor: read git for the roots that are due. Returns
        `{"facts", "checked_at", "dirty_done", "cursor", "own_root",
        "names"}`; never raises."""
        now = time.monotonic()
        try:
            roots = sorted(enrollment.enrolled_roots())
        except Exception:
            logger.debug("flags: enrolled roots unreadable", exc_info=True)
            roots = sorted(facts)
        try:
            from . import daemon_board
            own_root = daemon_board._find_own_checkout()
        except Exception:
            logger.debug("flags: own checkout unreadable", exc_info=True)
            own_root = ""
        new_facts = {r: facts.get(r) or ff.unchecked_fact(r) for r in roots}
        due = [r for r in roots
               if r in dirty or not new_facts[r].get("checked")
               or now - checked_at.get(r, -1e9) > ff.FLAGS_GIT_INTERVAL]
        # Round-robin: start after the last root visited.
        if due:
            start = cursor % len(roots)
            order = roots[start:] + roots[:start]
            due = [r for r in order if r in due][:ff.MAX_GIT_ROOTS_PER_PASS]
        new_checked = dict(checked_at)
        done = {}
        last = cursor
        for root in due:
            new_facts[root] = self._flags_probe(
                root, new_facts[root], commits.get(root) or set())
            new_checked[root] = now
            done[root] = dirty.get(root)
            last = roots.index(root) + 1
        return {"facts": new_facts, "checked_at": new_checked,
                "dirty_done": done, "cursor": last, "own_root": own_root,
                "names": self._flags_device_names()}

    def _flags_probe(self, root: str, prev: dict, commits: set) -> dict:
        """One root's facts: HEAD, the highest merged `vX.Y.Z` tag (every
        probe) and the ancestry of each wanted commit (once per HEAD and
        commit). A timeout or a missing `git` keeps the last facts, or reads
        "not checked yet" when there are none."""
        try:
            code, out = self._flags_git(ff.argv_head(root), root)
            head = ff.parse_head(out) if code == 0 else ""
            if not head:
                if code in (128, 129):
                    return {"root": root, "checked": True, "repo": False,
                            "version": "", "head": "", "ancestry": {}}
                return prev if prev.get("checked") else ff.unchecked_fact(root)
            same = prev.get("checked") and prev.get("repo") \
                and prev.get("head") == head
            # Tags are read on every due probe: a release tag lands on the
            # commit already checked out. Only ancestry is cached.
            code, out = self._flags_git(ff.argv_tags_merged(root), root)
            if code != 0:
                return prev if prev.get("checked") else ff.unchecked_fact(root)
            version = ff.highest_version(ff.parse_tags(out))
            old = (prev.get("ancestry") or {}) if same else {}
            ancestry = {}
            for commit in sorted(commits):
                known = old.get(commit)
                if known is not None:
                    ancestry[commit] = known
                    continue
                code, _ = self._flags_git(ff.argv_is_ancestor(root, commit),
                                          root)
                ancestry[commit] = ff.parse_ancestor(code)
            return {"root": root, "checked": True, "repo": True,
                    "version": version, "head": head, "ancestry": ancestry}
        except (subprocess.TimeoutExpired, OSError):
            logger.debug("flags: git did not answer for %s", root,
                         exc_info=True)
            return prev if prev.get("checked") else ff.unchecked_fact(root)

    def _flags_publish(self, result: dict) -> None:
        """Loop: adopt the executor's facts, rebuild the section against the
        *current* store (a save may have landed meanwhile) and announce it
        only when it changed."""
        state = self._flags_state()
        state.facts = result["facts"]
        state.checked_at = result["checked_at"]
        # Clear a mark only if it is the one the executor saw: a save that
        # landed during the probe re-dirtied the root and stays dirty.
        for root, seen in result["dirty_done"].items():
            if seen is not None and state.dirty.get(root) == seen:
                del state.dirty[root]
        state.cursor = result["cursor"]
        state.own_root = result["own_root"]
        state.names = result["names"]
        self._flags_compose()

    def _flags_write_files(self, sec: Optional[dict]) -> bool:
        """Executor: write each enrolled project's file. True when a root was
        refused for a reason that may pass (retry on the next tick). `write_flags_file` makes
        every safety check itself."""
        if sec is None:
            return False
        from dark_army_menubar import pack_install
        retry = False
        for project in sec.get("projects") or []:
            root = project.get("root", "")
            try:
                verdict = pack_install.write_flags_file(
                    root, ff.project_file(sec, root))
            except Exception:
                logger.debug("flags: file write failed for %s", root,
                             exc_info=True)
                continue
            if verdict not in ("written", "unchanged", "own-checkout",
                               "not-enrolled", "home"):
                retry = True
        return retry


def _enrolled() -> set:
    try:
        return set(enrollment.enrolled_roots())
    except Exception:
        logger.debug("flags: enrolled roots unreadable", exc_info=True)
        return set()


def _refused(detail: str, current: Optional[dict] = None) -> dict:
    return {"ok": False, "detail": detail, "current": current}


def _fingerprint(sec: dict) -> str:
    return json.dumps(sec, sort_keys=True)
