"""The Review section's verbs — `BobDaemon` inherits `ReviewVerbsMixin`
beside `BoardVerbsMixin` (docs/review-runs.md).

A review run is a chore with no card: `start_review` opens the chosen
provider on Dark Army's own pty with a prompt naming the scope, the ticked
steps (the only authorised ones) and the run folder; the assistant writes
`findings.md` there; `_observe_review_runs` reads it and the run waits on
the person's picks; `continue_review` writes `picks.json` and types one line;
the assistant fixes exactly those, performs exactly the ticked steps and
appends a `STEP` line per step to `steps.md`.

This module must not import `daemon` at import time (`daemon.py` imports it
to build the class), exactly as `daemon_board.py` states. Every read of
`self._pty` is loop-only: the executor pass is handed `pty_facts`, composed
on the loop by `_review_compose_facts`.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Optional

from . import branch_merges
from . import deploys
from . import dispatch
from . import enrollment
from . import origin
from . import paths
from . import plain_prompts
from . import review_run
from . import steering
from . import scout_report
from . import work_record

logger = logging.getLogger("dark-army.review")

# Held across `_review_publish`'s build and rebind (see there).
_PUBLISH_LOCK = threading.Lock()

DISPATCH_OFF_REFUSAL = "Dark Army is not allowed to start sessions (turn it on under Settings ▸ Board)"
REVIEW_BUSY_REFUSAL = "a review of this project is already running"
REVIEW_STEPS_REFUSAL = "that step is not one this project offers"
REVIEW_NOT_PICKS_REFUSAL = "this review is not waiting on your picks"
REVIEW_PICK_REFUSAL = "that finding is not on the list"
REVIEW_GONE_REFUSAL = "no such review"
REVIEW_ENDED_REFUSAL = "that review has already ended"
REVIEW_CLOSE_FAILED_REFUSAL = ("Dark Army could not confirm the review's "
                               "terminal closed — try End again")
REVIEW_HOST_DOWN_REFUSAL = ("the terminal host is not reachable right now — "
                            "try End again in a moment")
REVIEW_NOT_BOUND_REFUSAL = ("the review's session has not connected yet — "
                            "press Continue again in a moment")
#: How long a run may hold no terminal handle after Start before it is read
#: as exited (the CLI died at spawn and nothing wears the run's name).
HANDLE_BIND_SECONDS = 30.0
#: How long a cleanly finished deploy's session must have been idle before
#: Dark Army closes its terminal: room for the closing report and for a
#: person to start typing.
DEPLOY_CLOSE_IDLE_SECONDS = 30.0
REVIEW_IDENTITY_REFUSAL = "that terminal is not this review's"
REVIEW_TERMINAL_GONE_REFUSAL = "this review's terminal has ended"
REVIEW_ROOT_REFUSAL = "that folder is not one of Dark Army's projects"

_RUN_ID_RE = re.compile(r"\A[0-9a-f]{8}\Z")
_PTY_NAME_RE = re.compile(r"\Areview ([0-9a-f]{8}) — Dark Army's review run\Z")


def _porcelain_count(raw: bytes) -> int:
    """How many changed or untracked paths a `status --porcelain -z` output
    names (a rename or copy carries its source as one more field)."""
    count = 0
    fields = raw.split(b"\0")
    i = 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        if len(entry) < 4:
            continue
        count += 1
        if entry[:1] in (b"R", b"C") or entry[1:2] in (b"R", b"C"):
            i += 1
    return count


class ReviewVerbsMixin:
    """State it expects on the instance (set by `BobDaemon.__init__`):
    `_review_runs` (list of records), `_review_launches`, `_review_attempt`,
    `_review_seen`, `_review_lock`, `_review_busy`, `_review_pty_facts`."""

    # --- the offer -------------------------------------------------------

    def _pack_after_steps(self, canonical: str) -> list:
        """The pack ledger row's `after_steps` for `canonical`, `[]` when the
        project has none. Stdlib JSON, memoised on (mtime_ns, size): the
        daemon imports nothing from the menu-bar package for this."""
        path = Path(str(paths.AGENT_PACK_PATH))
        try:
            st = path.stat()
        except OSError:
            return []
        key = (st.st_mtime_ns, st.st_size)
        memo = getattr(self, "_review_pack_memo", None)
        if memo is not None and memo[0] == key:
            data = memo[1]
        else:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                return []
            self._review_pack_memo = (key, data)
        rows = data.get("projects") if isinstance(data, dict) else None
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            if dispatch.normalise_root(str(row.get("root") or "")) == canonical:
                steps = row.get("after_steps")
                return list(steps) if isinstance(steps, list) else []
        return []

    def review_offer(self, root) -> dict:
        """What a review of `root` would cover and may do afterwards.
        **Blocking** (three git reads); executor only. `available` is False
        with a `reason` in words for a folder Dark Army does not watch."""
        canonical = dispatch.normalise_root(str(root or ""))
        out = {"available": False, "root": canonical, "project": "",
               "scope": "", "scope_line": "", "upstream": "", "ahead": 0,
               "changed": 0, "steps": [], "reason": ""}
        if not canonical:
            out["reason"] = "no folder named"
            return out
        enrolled = {dispatch.normalise_root(r)
                    for r in enrollment.enrolled_roots() if r}
        if canonical not in enrolled:
            out["reason"] = REVIEW_ROOT_REFUSAL
            return out
        out["project"] = enrollment.enrolled_label(canonical)
        ok, raw, _why = self._git_blocking(
            work_record.argv_upstream(canonical), canonical)
        upstream = raw.decode("utf-8", "replace").strip() if ok else ""
        ahead = 0
        if upstream:
            ok, raw, _why = self._git_blocking(
                work_record.argv_ahead(canonical, upstream), canonical)
            try:
                ahead = int(raw.decode("utf-8", "replace").strip()) if ok else 0
            except ValueError:
                ahead = 0
        ok, raw, _why = self._git_blocking(
            work_record.argv_status(canonical), canonical)
        changed = _porcelain_count(raw) if ok else 0
        scope, line = review_run.scope_for(upstream, ahead, changed)
        from .daemon_board import _find_own_checkout
        own_root = _find_own_checkout()
        own = bool(own_root) and dispatch.normalise_root(own_root) == canonical
        steps = review_run.steps_for(
            own=own, after_steps=self._pack_after_steps(canonical),
            has_upstream=bool(upstream),
            ci_reruns=getattr(self, "deploy_ci_reruns", 2))
        # Whether this project's own after-steps let a push happen at all,
        # upstream or not — the Deploy press reaches no further than that.
        push_allowed = any(s["id"] == "push" for s in review_run.steps_for(
            own=own, after_steps=self._pack_after_steps(canonical),
            has_upstream=True))
        out.update({"available": True, "scope": scope, "scope_line": line,
                    "upstream": upstream, "ahead": ahead, "changed": changed,
                    "steps": steps, "push_allowed": push_allowed})
        return out

    # --- records -----------------------------------------------------------

    def _review_find(self, run_id: str) -> Optional[dict]:
        for rec in self._review_runs:
            if rec.get("id") == run_id:
                return rec
        return None

    @staticmethod
    def _review_app_title(rec: dict) -> str:
        """What the Claude app calls a run's session: the words Needs you
        and the row use, with the project so a list of them reads apart."""
        project = str(rec.get("project") or "").strip()
        mode = str(rec.get("mode") or "")
        if mode == deploys.MODE:
            version = str(rec.get("release_version") or "").strip()
            words = " ".join(w for w in (
                project, f"v{version}" if version else "") if w)
            return f"Deploy: {words}" if words else "Deploy"
        head = "Merge" if mode == branch_merges.MODE else "Review"
        return f"{head} · {project}" if project else head

    def _review_run_name(self, run_id: str) -> str:
        """What an unnamed session a run opened is called: `Deploy: <project>
        v<version>` (the version only when the deploy carries one), `Merge
        session` or `Review session`; "" for no such run."""
        lock = getattr(self, "_review_lock", None)
        if lock is None or not run_id:
            return ""
        with lock:
            rec = self._review_find(str(run_id))
            mode = str(rec.get("mode") or "") if rec is not None else None
            project = str(rec.get("project") or "") if rec is not None else ""
            version = (str(rec.get("release_version") or "")
                       if rec is not None else "")
        if mode is None:
            return ""
        if mode == deploys.MODE:
            words = " ".join(w for w in (
                project.strip(),
                f"v{version.strip()}" if version.strip() else "") if w)
            return f"Deploy: {words}" if words else "Deploy"
        if mode == branch_merges.MODE:
            return "Merge session"
        return "Review session"

    def _review_stamp_for_session(self, session_id: str) -> str:
        """The `review` origin stamp of the run that opened `session_id`, or
        "". The stamp rides the hook's environment, so a session whose state
        was rebuilt without it (forgotten past the quiet timeout, then found
        again by the roster scan) arrives bare; the run record still names
        the session it opened, and that is the recovery."""
        lock = getattr(self, "_review_lock", None)
        if lock is None or not session_id:
            return ""
        with lock:
            for rec in self._review_runs:
                if str(rec.get("session_id") or "") == str(session_id):
                    return origin.stamp("review", str(rec.get("id") or ""))
        return ""

    def _review_save(self) -> None:
        """Write the records. Safe on the loop or the executor; the path is
        read off the module at call time so a test can point it elsewhere."""
        with self._review_lock:
            snapshot = [dict(r) for r in self._review_runs]
        review_run.save_records(paths.REVIEW_RUNS_PATH, snapshot)

    def _review_set(self, run_id: str, expect_state: Optional[str] = None,
                    **fields) -> bool:
        """Set fields on one record under the lock; with `expect_state` the
        write lands only when the record still wears that state (the
        executor pass never overrides a press that landed first)."""
        with self._review_lock:
            rec = self._review_find(run_id)
            if rec is None:
                return False
            if expect_state is not None and rec.get("state") != expect_state:
                return False
            rec.update(fields)
        # Outside the lock (`review_snapshot` takes it): the alert gate and
        # the Live Activity read the published list, which must move with
        # the writer, not only when a client happens to ask for `state()`.
        self._review_publish()
        return True

    def _review_notify(self) -> None:
        """Announce the moved section: `state()` carries it. Loop only."""
        try:
            self._notify_board()
        except Exception:
            logger.debug("review notify failed", exc_info=True)

    def _review_write_file(self, run_id: str, name: str, obj: dict) -> None:
        folder = review_run.folder_for(run_id)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        paths.atomic_write_json(folder / name, obj, mode=0o600, indent=2)

    # --- Start -------------------------------------------------------------

    async def start_review(self, root, tool, steps, *,
                           deploy: Optional[dict] = None,
                           merge: Optional[dict] = None) -> tuple:
        """Open a review run. `(ok, detail)`; `detail` is the run id on
        success (loopback and the doors alike: it is not a handle).

        `open_adhoc_terminal`'s shape, under `_dispatch_lock` for the whole
        body, through `dispatch.adhoc_guard` (the card-less sibling of
        `guard`: same refusal constants, cooldown, bounds and folder test) so
        the one-per-project launch bound holds against `dispatch.guard` in
        both directions through `_launch_inflight`.

        `deploy` (from `start_deploy` alone, never off the wire) makes it a
        deploy run: `{steps, remote, visibility}`; its steps replace the
        ticked ones and the record carries `mode == "deploy"`. `merge` (from
        `start_branch_merge` alone, never off the wire) is a merge run:
        `{steps, branch, trunk, worktree}`, `mode == "merge"`."""
        if not self.board_dispatch_enabled:
            return False, DISPATCH_OFF_REFUSAL
        if not isinstance(steps, list) or any(
                not isinstance(s, str) for s in steps):
            return False, REVIEW_STEPS_REFUSAL
        async with self._dispatch_lock:
            loop = asyncio.get_running_loop()
            offer = await loop.run_in_executor(None, self.review_offer, root)
            canonical = offer["root"]
            if not offer["available"]:
                return False, offer["reason"] or REVIEW_ROOT_REFUSAL
            label = offer["project"]
            if deploy is not None:
                if not offer.get("push_allowed"):
                    return False, deploys.NO_PUSH_STEP_REFUSAL
                chosen = [dict(s) for s in deploy.get("steps") or []]
            elif merge is not None:
                chosen = [dict(s) for s in merge.get("steps") or []]
            else:
                ticked = set(steps)
                offered = {s["id"] for s in offer["steps"]}
                if not ticked <= offered:
                    return False, REVIEW_STEPS_REFUSAL
                chosen = [s for s in offer["steps"] if s["id"] in ticked]
            with self._review_lock:
                mine = [dict(r) for r in self._review_runs
                        if r.get("root") == canonical]
            # A `done` run whose terminal is still open still has an
            # assistant in this working tree: a second run would share it.
            # Only an *active* holder (its session working or waiting on a
            # person) is busy; a finished run whose session is idle or gone
            # is stale, and this press closes its terminal first.
            stale: list = []
            busy = False
            for r in mine:
                if r.get("state") in review_run.LIVE_STATES:
                    busy = True
                elif r.get("state") == "done" and self._review_terminal_open(r):
                    if self._review_hold_active(r):
                        busy = True
                    else:
                        stale.append(r)
            if busy:
                return False, (deploys.BUSY_REFUSAL
                               if deploy is not None or merge is not None
                               else REVIEW_BUSY_REFUSAL)
            for r in stale:
                # Nobody asked to dismiss a failed check: it outlives this
                # close too, until a newer deploy replaces it. Not counted
                # as `deploy_closed_itself`.
                keep = {"closed_itself": True} \
                    if review_run.check_failed_after_push(r) \
                    or review_run.check_waiting_after_push(r) else {}
                ok, detail = await self._review_close_run(
                    str(r.get("id") or ""), r, **keep)
                if not ok:
                    return False, detail
            roots = {dispatch.normalise_root(r)
                     for r in await loop.run_in_executor(
                         None, enrollment.enrolled_roots) if r}
            roots.discard("")
            all_cards = (await self._board_call("cards") or []
                         if self._board is not None else [])
            ok, detail = dispatch.adhoc_guard(
                root=canonical, project=label, roots=roots,
                in_flight=self._launch_inflight(all_cards),
                tool=str(tool or ""), now=time.time(),
                last_attempt=self._review_attempt or None)
            if not ok:
                return False, detail
            # A review's report comes in the review skill's format, which
            # Dark Army waits for; a deploy and a branch merge spell out
            # their own steps and need none.
            if deploy is None and merge is None \
                    and await self._lacks_skill(canonical, str(tool), "review",
                                                personal=True):
                return False, plain_prompts.NEEDS_PACK
            executable = await loop.run_in_executor(
                None, dispatch.resolve_executable, str(tool))
            if not executable:
                return False, dispatch.not_installed(tool)
            run_id = secrets.token_hex(4)
            now = time.time()
            rec = review_run.new_record(
                run_id=run_id, root=canonical, project=label, tool=str(tool),
                scope=offer["scope"], scope_line=offer["scope_line"],
                upstream=offer["upstream"], steps=chosen, now=now)
            if deploy is not None:
                rec.update(mode=deploys.MODE,
                           remote=str(deploy.get("remote") or ""),
                           visibility=str(deploy.get("visibility") or ""),
                           release_version=str(deploy.get("version") or ""))
                pressed = deploy.get("pressed") or {}
                rec.update(
                    pressed_by="lead" if pressed else "person",
                    pressed_tab=str(pressed.get("tab") or ""),
                    pressed_terminal=str(pressed.get("terminal") or ""),
                    pressed_label=str(pressed.get("label") or ""))
            elif merge is not None:
                rec.update(mode=branch_merges.MODE,
                           branch=str(merge.get("branch") or ""),
                           trunk=str(merge.get("trunk") or ""),
                           worktree=str(merge.get("worktree") or ""),
                           scope_line=(f"the branch {merge.get('branch')}, "
                                       f"not yet in {merge.get('trunk')}"))
            text = review_run.prompt(rec)
            refusal = dispatch.prompt_refusal(str(tool), text)
            if refusal:
                return False, refusal
            try:
                await loop.run_in_executor(None, functools.partial(
                    self._review_write_file, run_id, review_run.RUN_NAME, {
                        "version": 1, "id": run_id,
                        "steps": [s["id"] for s in chosen],
                        "mode": rec.get("mode") or "",
                        "scope_line": rec.get("scope_line")
                        or offer["scope_line"],
                        "started_at": now}))
            except OSError:
                logger.warning("could not write the review folder",
                               exc_info=True)
                return False, "Dark Army could not write the review folder"
            rv_model, rv_effort, rv_fallback, rv_picked = self._role_launch(
                canonical, str(tool), "review")
            argv = dispatch.with_fallback(dispatch.argv_for(
                str(tool), executable, text, rv_model, rv_effort), rv_fallback)
            title = self._review_app_title(rec)
            self._note_launch_plan(
                origin.stamp("review", run_id), slot="review",
                model=rv_model, effort=rv_effort, fallback=rv_fallback,
                picked=rv_picked, provider=str(tool), launch_name=title)
            argv = dispatch.with_session_name(str(tool), argv, title)
            # Which Claude account the review runs on; Codex and Grok come
            # back untouched (`docs/launch-accounts.md`).
            argv, _account = await self._account_wrap(str(tool), argv)
            spawned, spawn_detail, pid = await dispatch.spawn_local(
                canonical, argv, review_run.pty_name(run_id),
                stamp=origin.stamp("review", run_id))
            if not spawned:
                await loop.run_in_executor(
                    None, self._review_remove_folder, run_id)
                return False, spawn_detail
            self._review_attempt = now
            handle = self._pty.owns(pid) or self._review_named_handle(run_id)
            rec["handle"] = handle
            with self._review_lock:
                self._review_runs.append(rec)
                kept, dropped = review_run.prune(self._review_runs, now)
                self._review_runs[:] = kept
            for gone in dropped:
                await loop.run_in_executor(
                    None, self._review_remove_folder, str(gone.get("id")))
            self._review_launches[run_id] = {
                "project": label, "root": canonical, "handle": handle,
                "at": now}
            await loop.run_in_executor(None, self._review_save)
            self._review_notify()
            logger.info("opened a %s review run %s in %s", tool, run_id,
                        canonical)
            return True, run_id

    def _review_remove_folder(self, run_id: str) -> None:
        """Remove one run's folder, only a direct child of the runs folder
        whose name is a run id."""
        if not _RUN_ID_RE.match(str(run_id or "")):
            return
        folder = review_run.folder_for(run_id)
        try:
            if folder.parent == Path(str(paths.REVIEW_RUNS_DIR)) \
                    and folder.is_dir() and not folder.is_symlink():
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            logger.debug("could not remove %s", folder, exc_info=True)

    def _review_named_handle(self, run_id: str) -> str:
        """The handle of the one live terminal wearing `pty_name(run_id)`,
        else `""` (also when two wear it: never a guess). Loop only. The
        fallback for a spawn whose pid `owns` could not place."""
        name = review_run.pty_name(run_id)
        hits = [t for t in self._pty.terminals()
                if getattr(t, "name", "") == name
                and not getattr(t, "exited", False)]
        return str(hits[0].handle) if len(hits) == 1 else ""

    def _review_terminal_open(self, rec: dict) -> bool:
        """Whether the run's own terminal is still open: the recorded handle,
        else the one wearing its name. Loop only."""
        handle = str(rec.get("handle") or "") \
            or self._review_named_handle(str(rec.get("id") or ""))
        term = self._pty.get(handle) if handle else None
        return term is not None and not getattr(term, "exited", False)

    def _review_hold_state(self, rec: dict) -> str:
        """`"running"` or `"waiting"` when a `done` run's session is still at
        work or parked on a person (`_reconciled_categories`, the one bucket
        source): only such a run holds its project. `""` for an idle,
        sleeping or absent session, or a terminal that never had one: stale.
        Loop only."""
        handle = str(rec.get("handle") or "") \
            or self._review_named_handle(str(rec.get("id") or ""))
        term = self._pty.get(handle) if handle else None
        sid = str(rec.get("session_id") or "") \
            or str(getattr(term, "session_id", "") or "")
        if not sid:
            return ""
        try:
            cat = self._reconciled_categories().get(sid)
        except Exception:
            # Cannot tell: the conservative reading is that it is active.
            logger.debug("review hold category failed", exc_info=True)
            return "running"
        return cat if cat in ("running", "waiting") else ""

    def _review_hold_active(self, rec: dict) -> bool:
        return bool(self._review_hold_state(rec))

    def _review_resolve_handle(self, run_id: str, rec: dict) -> str:
        """The record's handle, or - when it holds none - the terminal found
        by name, written back so every later read has it. Loop only."""
        handle = str(rec.get("handle") or "")
        if handle:
            return handle
        handle = self._review_named_handle(run_id)
        if handle:
            self._review_set(run_id, handle=handle)
            # The save is a file write: hand it to the executor, never the
            # loop this runs on.
            asyncio.get_running_loop().run_in_executor(None, self._review_save)
        return handle

    # --- Continue ----------------------------------------------------------

    async def continue_review(self, run_id, fix) -> tuple:
        """The second deliberate press: write the picks, type one line."""
        run_id = str(run_id or "")
        with self._review_lock:
            rec = self._review_find(run_id)
            rec = dict(rec) if rec is not None else None
        if rec is None:
            return False, REVIEW_GONE_REFUSAL
        if rec["state"] == "ended":
            return False, REVIEW_ENDED_REFUSAL
        if rec["state"] != "picks" or run_id in self._review_busy:
            return False, REVIEW_NOT_PICKS_REFUSAL
        indices = {int(f.get("index") or 0) for f in rec["findings"]}
        if not isinstance(fix, list) or any(
                isinstance(i, bool) or not isinstance(i, int) or i not in indices
                for i in fix):
            return False, REVIEW_PICK_REFUSAL
        fix = sorted(set(fix))
        handle = self._review_resolve_handle(run_id, rec)
        term = self._pty.get(handle) if handle else None
        if term is None or term.exited:
            return False, REVIEW_TERMINAL_GONE_REFUSAL
        session_id = str(term.session_id or rec.get("session_id") or "")
        if not session_id and rec.get("tool") != "codex":
            # No session to look a permission prompt up by: the line plus
            # Enter could land in an open approval dialog. Wait for the bind;
            # Codex alone is typed by handle (its prompts are never tracked).
            return False, REVIEW_NOT_BOUND_REFUSAL
        self._review_busy.add(run_id)
        try:
            loop = asyncio.get_running_loop()
            now = time.time()
            skip = sorted(indices - set(fix))
            await loop.run_in_executor(None, functools.partial(
                self._review_write_file, run_id, review_run.PICKS_NAME, {
                    "version": 1, "fix": fix, "skip": skip,
                    "fixes": [{"index": f["index"], "grade": f["grade"],
                               "line": f["line"]}
                              for f in rec["findings"]
                              if f.get("index") in fix],
                    "decided_at": now}))
            line = review_run.continue_line(rec, fix)
            # Typed by the handle it recorded, in that terminal's steering
            # lane and memory-only: a Continue is never replayed after a
            # restart (`docs/steering-queue.md`).
            dropped: list = []

            async def removed() -> None:
                # The phone that pressed was removed while the line waited,
                # perhaps after the press was answered "queued": nobody was
                # told to fix anything, so the run goes back to its picks.
                dropped.append(True)
                if self._review_set(run_id, expect_state="fixing",
                                    state="picks",
                                    decided_at=rec.get("decided_at", 0.0),
                                    picks=rec.get("picks", [])):
                    await loop.run_in_executor(None, self._review_save)
                    self._review_notify()

            with steering.composing():
                ok, why = await self._steer(
                    "terminal_line", session_id, {}, key="pty:" + handle,
                    work=lambda: self._terminal_line_input(
                        handle, line, session_id),
                    on_removed=removed)
            if not ok:
                return False, why
            if dropped:
                return False, steering.STEER_REMOVED_REFUSAL
            if not self._review_set(run_id, expect_state="picks",
                                    state="fixing", decided_at=now, picks=fix):
                # The run left `picks` while the line was typed (its
                # terminal exited, or End): not a success.
                return False, REVIEW_NOT_PICKS_REFUSAL
            await loop.run_in_executor(None, self._review_save)
            self._review_notify()
            return True, ""
        finally:
            self._review_busy.discard(run_id)

    # --- End ---------------------------------------------------------------

    async def end_review(self, run_id) -> tuple:
        """Close the run's terminal and nothing else. The identity is
        re-checked at the moment it fires (`end_mission`'s rule): the
        terminal at the recorded handle must wear `pty_name(run_id)`."""
        run_id = str(run_id or "")
        async with self._dispatch_lock:
            with self._review_lock:
                rec = self._review_find(run_id)
                rec = dict(rec) if rec is not None else None
            if rec is None:
                return False, REVIEW_GONE_REFUSAL
            if rec["state"] == "ended":
                return False, REVIEW_ENDED_REFUSAL
            return await self._review_close_run(run_id, rec)

    async def _review_close_run(self, run_id: str, rec: dict,
                                **fields) -> tuple:
        """Close the run's terminal and mark it `ended`, the identity
        re-checked at the moment it fires. The body of `end_review`, shared
        with `start_review`'s stale-holder close; the caller holds
        `_dispatch_lock`. `fields` are written with `ended`, so only after a
        confirmed close."""
        if not self._pty.connected:
            # Nothing can be looked up or closed: say so, never "ended".
            return False, REVIEW_HOST_DOWN_REFUSAL
        handle = self._review_resolve_handle(run_id, rec)
        term = self._pty.get(handle) if handle else None
        if term is not None and not term.exited:
            if term.name != review_run.pty_name(run_id):
                return False, REVIEW_IDENTITY_REFUSAL
            if not await self._pty.close(handle):
                logger.warning("review close unconfirmed (%s)", handle)
                return False, REVIEW_CLOSE_FAILED_REFUSAL
        # Else the link is up and neither the handle nor the name finds a
        # live terminal: it is already gone, and the run is ended truly.
        finished = float(rec.get("finished_at") or 0.0) or time.time()
        if self._review_set(run_id, state="ended", finished_at=finished,
                            **fields) \
                and rec.get("state") in review_run.LIVE_STATES:
            self._note_question_ended(run_id)
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._review_save)
        self._review_notify()
        logger.info("ended review run %s", run_id)
        return True, "ended"

    def _closes_itself(self, rec: dict) -> bool:
        """A clean deploy always, and one whose only failure is the GitHub
        check after a landed push, or whose check is waiting for a GitHub
        machine; a clean merge only while Merge all has
        branches queued for its project — the chain waits on this very
        terminal (`deploys.TERMINAL_OPEN_REFUSAL`), and nothing else would
        ever close it."""
        if review_run.finished_clean(rec) \
                or review_run.finished_check_failed(rec) \
                or review_run.finished_check_waiting(rec):
            return True
        if not review_run.merge_finished_clean(rec):
            return False
        queues = getattr(self, "_merge_all_queue", None) or {}
        return bool(queues.get(dispatch.normalise_root(
            str(rec.get("root") or ""))))

    def _deploy_close_ready(self, rec: dict, now: float) -> bool:
        """Whether a finished deploy's terminal may be closed unasked: one
        `_closes_itself` names, its terminal open, its session neither
        working nor waiting for `DEPLOY_CLOSE_IDLE_SECONDS`, and nobody typed
        into it since it finished. A later prompt is remembered on the record
        (`keep_open`), so a restart does not forget it. Loop only."""
        run_id = str(rec.get("id") or "")
        idle = self.__dict__.setdefault("_deploy_idle_since", {})
        if rec.get("keep_open") or not self._closes_itself(rec) \
                or not self._review_terminal_open(rec):
            idle.pop(run_id, None)
            return False
        term = self._pty.get(str(rec.get("handle") or "")
                             or self._review_named_handle(run_id))
        sid = str(rec.get("session_id") or "") \
            or str(getattr(term, "session_id", "") or "")
        buckets = getattr(self, "_agents_snapshot_cache", None) or {}
        for row in (r for rows in buckets.values()
                    if isinstance(rows, list) for r in rows):
            if sid and row.get("session_id") == sid and float(
                    row.get("prompt_at") or 0.0) \
                    > float(rec.get("finished_at") or 0.0):
                self._review_set(run_id, keep_open=True)
                asyncio.get_running_loop().run_in_executor(
                    None, self._review_save)
                idle.pop(run_id, None)
                return False
        if self._review_hold_active(rec):
            idle.pop(run_id, None)
            return False
        return now - idle.setdefault(run_id, now) >= DEPLOY_CLOSE_IDLE_SECONDS

    async def _flush_finished_deploys(self) -> None:
        """Close the terminal of every deploy `_closes_itself` names, so the
        next one is not held by it. Detached and single-flight: a close waits
        for the process to go, and the snapshot push must not. Loop only."""
        task = getattr(self, "_deploy_close_task", None)
        if (task is not None and not task.done()) or not self._pty.connected:
            return
        now = time.time()
        with self._review_lock:
            done = [dict(r) for r in self._review_runs
                    if r.get("state") == "done"]
        ready = [r["id"] for r in done if self._deploy_close_ready(r, now)]
        if ready:
            self._deploy_close_task = asyncio.create_task(
                self._close_finished_deploys(ready))

    async def _close_finished_deploys(self, run_ids: list) -> None:
        """`end_review`'s close for each, every condition read again under
        `_dispatch_lock` at the moment it fires."""
        for run_id in run_ids:
            try:
                async with self._dispatch_lock:
                    with self._review_lock:
                        rec = self._review_find(run_id)
                        rec = dict(rec) if rec is not None else None
                    if rec is None or not self._deploy_close_ready(
                            rec, time.time()):
                        continue
                    deploy = rec.get("mode") == "deploy"
                    outcome = "clean"
                    if review_run.finished_check_failed(rec):
                        outcome = "check_failed"
                    elif review_run.finished_check_waiting(rec):
                        outcome = "check_waiting"
                    ok, detail = await self._review_close_run(
                        run_id, rec,
                        **({"closed_itself": True} if deploy else {}))
                    if ok and deploy:
                        self.analytics().track("deploy_closed_itself",
                                               {"outcome": outcome})
                # Closed, or asked again only after another idle spell.
                self._deploy_idle_since.pop(run_id, None)
                if ok:
                    logger.info("closed the terminal of finished deploy %s",
                                run_id)
                else:
                    logger.warning("finished deploy %s stays open: %s",
                                   run_id, detail)
            except Exception:
                logger.warning("closing finished deploy %s failed", run_id,
                               exc_info=True)

    # --- observation -------------------------------------------------------

    def _review_compose_facts(self) -> dict:
        """`{handle: (exited, session_id)}` for every live run, and `None`
        for a handle the host no longer lists while the link is up. Loop
        only: the executor never touches the host. While the broker link is
        down nothing is said about any handle."""
        facts: dict = {}
        pty = getattr(self, "_pty", None)
        if pty is None or not pty.connected:
            return facts
        with self._review_lock:
            live = [(r["id"], dict(r)) for r in self._review_runs
                    if r.get("state") in review_run.LIVE_STATES]
        now = time.time()
        for rid, rec in live:
            handle = self._review_resolve_handle(rid, rec)
            if not handle:
                # No terminal found by handle or name: past the bind window
                # that is a run whose CLI never came up, reported as gone.
                if now - float(rec.get("started_at") or 0.0) \
                        > HANDLE_BIND_SECONDS:
                    facts["run:" + rid] = None
                continue
            term = pty.get(handle)
            facts[handle] = None if term is None else (
                bool(term.exited), str(term.session_id or ""))
        return facts

    def _observe_review_runs(self, pty_facts: dict) -> bool:
        """Read each live run's files and the loop's facts; move the state.
        **Executor only**; returns whether anything changed. Writes land
        only on a record still in the state this pass read it in."""
        facts = pty_facts or {}
        with self._review_lock:
            live = [dict(r) for r in self._review_runs
                    if r.get("state") in review_run.LIVE_STATES]
        changed = False
        now = time.time()
        for rec in live:
            run_id = rec["id"]
            state = rec["state"]
            folder = review_run.folder_for(run_id)
            fact = facts.get(rec.get("handle") or "run:" + run_id, "absent")
            if isinstance(fact, tuple) and fact[1] \
                    and fact[1] != rec.get("session_id"):
                changed |= self._review_set(run_id, expect_state=state,
                                            session_id=fact[1])
            if state == "reviewing":
                parsed = review_run.parse_findings(scout_report.read_text(
                    folder / review_run.FINDINGS_NAME))
                # A deploy run fixes its own BLOCK and FIX findings: it goes
                # straight on to `fixing`, never waits on picks, and so
                # raises no Needs you entry.
                after = ("fixing" if rec.get("mode")
                         in review_run.AUTO_FIX_MODES else "picks")
                if parsed is None and after == "fixing" and review_run.parse_steps(
                        scout_report.read_text(
                            folder / review_run.STEPS_NAME))["lines"]:
                    # A deploy whose findings file never parsed but whose
                    # steps are being reported has moved on all the same.
                    parsed = {"findings": [], "verdict": "",
                              "truncated": False}
                if parsed is not None:
                    if self._review_set(
                            run_id, expect_state="reviewing", state=after,
                            findings_at=now, findings=parsed["findings"],
                            verdict=parsed["verdict"],
                            truncated=bool(parsed["truncated"]),
                            findings_digest=review_run.digest_of(
                                parsed["findings"])):
                        changed = True
                        state = after
            elif state == "picks" and run_id not in self._review_busy:
                # The file can grow after its VERDICT line (an Edit adding
                # the rest): until a person decides, the checklist follows
                # it, and a new digest re-raises the Needs you entry.
                parsed = review_run.parse_findings(scout_report.read_text(
                    folder / review_run.FINDINGS_NAME))
                digest = review_run.digest_of(parsed["findings"]) \
                    if parsed is not None else ""
                if digest and digest != rec.get("findings_digest") \
                        and self._review_set(
                            run_id, expect_state="picks",
                            findings_at=now, findings=parsed["findings"],
                            verdict=parsed["verdict"],
                            truncated=bool(parsed["truncated"]),
                            findings_digest=digest):
                    changed = True
            elif state == "fixing":
                if rec.get("mode") in review_run.AUTO_FIX_MODES:
                    # Nobody picks on a deploy, so the report may still be
                    # growing after its VERDICT line: follow it.
                    parsed = review_run.parse_findings(scout_report.read_text(
                        folder / review_run.FINDINGS_NAME))
                    digest = review_run.digest_of(parsed["findings"]) \
                        if parsed is not None else ""
                    if digest and digest != rec.get("findings_digest") \
                            and self._review_set(
                                run_id, expect_state="fixing",
                                findings=parsed["findings"],
                                verdict=parsed["verdict"],
                                truncated=bool(parsed["truncated"]),
                                findings_digest=digest):
                        changed = True
                ledger = review_run.parse_steps(scout_report.read_text(
                    folder / review_run.STEPS_NAME))
                lines = ledger["lines"]
                settled = {ln["id"] for ln in lines
                           if ln["status"] != "started"}
                wanted = {s["id"] for s in rec.get("steps") or []}
                finished = ledger["done"] or (bool(wanted) and wanted <= settled)
                fields = {}
                if lines != rec.get("ledger"):
                    fields["ledger"] = lines
                if not rec.get("asked_at") and not finished and review_run.asking(
                        dict(rec, state="fixing", ledger=lines)):
                    fields["asked_at"] = now
                if finished:
                    fields.update(state="done", finished_at=now)
                if fields and self._review_set(
                        run_id, expect_state="fixing", **fields):
                    changed = True
                    if finished:
                        state = "done"
                        self._note_question_ended(run_id)
                        if rec.get("mode") == branch_merges.MODE:
                            # A branch with no card landed: the running app
                            # may be behind it (`daemon_rebuild`).
                            self._standing_merge_landed()
            if state in review_run.LIVE_STATES and (
                    fact is None or (isinstance(fact, tuple) and fact[0])):
                with self._review_lock:
                    stopped = str((self._review_find(run_id) or {}).get(
                        "stopped_by") or "")
                if self._review_set(
                        run_id, expect_state=state, state="exited",
                        finished_at=now,
                        error=(f"stopped by {stopped}" if stopped
                               else "terminal closed")):
                    changed = True
                    self._note_question_ended(run_id)
        if changed:
            self._review_save()
        return changed

    def _note_question_ended(self, run_id: str) -> None:
        """A deploy run that asked is over: count it, once (a run leaves
        `LIVE_STATES` only once)."""
        with self._review_lock:
            rec = dict(self._review_find(run_id) or {})
        if not rec.get("asked_at"):
            return
        status = review_run.ci_line(rec).get("status")
        if status == "done":
            outcome = "passed"
        elif rec.get("stopped_by") or (rec.get("state") != "done"
                                       and status != "failed"):
            outcome = "stopped"
        else:
            outcome = "left_red"
        self.analytics().track("deploy_question_ended", {
            "pressed_by": rec.get("pressed_by") or "person",
            "outcome": outcome,
            "waited_minutes": int(max(0.0, float(
                rec.get("finished_at") or 0.0) - rec["asked_at"]) // 60)})

    def _review_drifted(self) -> bool:
        """Buy a frame when any run's drawn facts moved since the last
        pass (`_manual_due_drifted`'s shape). Executor only."""
        with self._review_lock:
            keys = {r["id"]: review_run.drift_key(r)
                    for r in self._review_runs}
        last = self._review_seen
        changed = keys != last
        self._review_seen = keys
        return changed

    # --- the section -------------------------------------------------------

    def review_snapshot(self) -> dict:
        """The `review` section of `/api/state`. **Never a handle, a digest
        or a path to the run folder**; the newest `MAX_PUBLISHED_RUNS` runs
        with the bounded fields."""
        return self._review_publish()

    def _review_publish(self) -> dict:
        """Build the `review` section and rebind `_review_published` to its
        runs, whole. Called by `review_snapshot` and by the writer
        (`_review_set`, `_reconcile_review` on the executor), so the picks
        buzz and the Lock Screen card read a list that is current with no
        client connected. Build and rebind are one step under a publish lock,
        so an executor reconcile and a loop verb racing cannot land an older
        list last; `_review_lock` is taken inside it and never the other way
        round (`_review_set` publishes after releasing it)."""
        with _PUBLISH_LOCK:
            return self._review_publish_locked()

    def _review_publish_locked(self) -> dict:
        with self._review_lock:
            newest = sorted(self._review_runs,
                            key=lambda r: float(r.get("started_at") or 0.0),
                            reverse=True)
            # Every live run is always published; finished ones fill what is
            # left of the bound, newest first.
            live = [r for r in newest
                    if r.get("state") in review_run.LIVE_STATES]
            rest = [r for r in newest
                    if r.get("state") not in review_run.LIVE_STATES]
            room = max(0, review_run.MAX_PUBLISHED_RUNS - len(live))
            keep = {id(r) for r in live + rest[:room]}
            runs = [dict(r) for r in newest if id(r) in keep]
        out = []
        for rec in runs:
            ledger = {ln.get("id"): ln for ln in rec.get("ledger") or []}
            out.append({
                "id": rec["id"], "root": rec["root"],
                "project": rec["project"], "tool": rec["tool"],
                "mode": str(rec.get("mode") or ""),
                "state": rec["state"], "scope": rec["scope"],
                "scope_line": rec["scope_line"], "upstream": rec["upstream"],
                "session_id": rec["session_id"],
                "started_at": float(rec["started_at"]),
                "findings_at": float(int(rec["findings_at"])),
                "decided_at": float(rec["decided_at"]),
                "finished_at": float(rec["finished_at"]),
                "verdict": rec["verdict"], "error": rec["error"],
                "truncated": bool(rec.get("truncated")),
                "findings": [
                    {"index": int(f.get("index") or 0),
                     "grade": str(f.get("grade") or ""),
                     "line": str(f.get("line") or ""),
                     "where": str(f.get("where") or ""),
                     "fix": str(f.get("fix") or ""),
                     "confidence": str(f.get("confidence") or "")}
                    for f in rec.get("findings") or []],
                "picks": list(rec.get("picks") or []),
                "steps": [
                    {"id": s.get("id"), "label": s.get("label"),
                     "status": str((ledger.get(s.get("id")) or {})
                                   .get("status") or ""),
                     "words": str((ledger.get(s.get("id")) or {})
                                  .get("words") or ""),
                     "url": str((ledger.get(s.get("id")) or {})
                                .get("url") or "")}
                    for s in rec.get("steps") or []],
                "ledger": [
                    {"id": ln.get("id"), "status": ln.get("status"),
                     "words": ln.get("words"),
                     "url": str(ln.get("url") or "")}
                    for ln in rec.get("ledger") or []],
            })
        # The published list, rebound whole: the alert gate (executor) and
        # the Live Activity (loop) read it lock-free for the picks buzz.
        self._review_published = list(out)
        return {"available": True, "runs": out}

    # --- the launch bound, the handle, restart -----------------------------

    def _review_inflight_entries(self) -> list:
        """`_launch_inflight`'s review leg: one pseudo-entry per run still
        binding, swept here as the ad-hoc entries are (spent when the
        terminal has gone, been named after a session, or the bind window
        ran out; an entry with no handle is held for the whole window).
        Loop only — it reads the host."""
        now = time.time()
        out = []
        for lid, entry in list(self._review_launches.items()):
            handle = str(entry.get("handle") or "")
            spent = now - float(entry.get("at") or 0.0) \
                > dispatch.DISPATCH_BIND_WINDOW
            if handle and not spent:
                term = self._pty.get(handle)
                spent = term is None or bool(term.session_id)
            if spent:
                self._review_launches.pop(lid, None)
                continue
            out.append({"id": f"review:{lid}",
                        "project": entry.get("project") or ""})
        return out

    def _review_handle_if_named(self, session_id: str) -> Optional[str]:
        """The recorded handle of the live run whose last-bound session is
        `session_id`, when the terminal there is alive and not named for a
        different session — else None. Resolves only, never binds."""
        if not session_id:
            return None
        with self._review_lock:
            recs = [dict(r) for r in self._review_runs
                    if r.get("session_id") == session_id]
        for rec in recs:
            handle = str(rec.get("handle") or "")
            term = self._pty.get(handle) if handle else None
            if term is None or term.exited:
                continue
            if term.name != review_run.pty_name(rec["id"]):
                continue
            if term.session_id and term.session_id != session_id:
                continue
            return handle
        return None

    def _adopt_review_terminals(self) -> None:
        """After the startup broker attach, before the first snapshot: a
        live run whose handle the host still holds is kept (and its launch
        entry re-created while the terminal is unnamed); a live run whose
        handle is gone becomes `exited`; a terminal wearing a run's name
        that no record names is adopted from the run's folder."""
        pty = getattr(self, "_pty", None)
        if pty is None:
            return
        now = time.time()
        changed = False
        with self._review_lock:
            known = {r["id"] for r in self._review_runs}
            live = [dict(r) for r in self._review_runs
                    if r.get("state") in review_run.LIVE_STATES]
        for rec in live:
            handle = str(rec.get("handle") or "")
            term = pty.get(handle) if handle else None
            if term is None or term.exited:
                stopped = str(rec.get("stopped_by") or "")
                if pty.connected and self._review_set(
                        rec["id"], state="exited", finished_at=now,
                        error=(f"stopped by {stopped}" if stopped
                               else "terminal closed")):
                    changed = True
                    self._note_question_ended(rec["id"])
                continue
            if not term.session_id and now - float(
                    rec.get("started_at") or 0.0) \
                    < dispatch.DISPATCH_BIND_WINDOW:
                self._review_launches.setdefault(rec["id"], {
                    "project": rec.get("project") or "",
                    "root": rec.get("root") or "", "handle": handle,
                    "at": float(rec.get("started_at") or now)})
        for term in pty.terminals():
            m = _PTY_NAME_RE.match(str(getattr(term, "name", "") or ""))
            if not m or term.exited or m.group(1) in known:
                continue
            adopted = self._review_adopt_from_folder(m.group(1), term, now)
            if adopted is not None:
                with self._review_lock:
                    self._review_runs.append(adopted)
                changed = True
        if changed:
            self._review_save()

    def _review_adopt_from_folder(self, run_id: str, term, now: float):
        """A record rebuilt from `run.json` for a terminal no record names;
        None when the folder says nothing about it."""
        try:
            raw = json.loads((review_run.folder_for(run_id)
                              / review_run.RUN_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            return None
        if not isinstance(raw, dict):
            return None
        known = {s["id"]: s for s in (*review_run.OWN_STEPS,
                                      *review_run.GENERIC_STEPS)}
        steps = []
        for sid in raw.get("steps") or []:
            if isinstance(sid, str):
                steps.append(dict(known.get(sid) or {
                    "id": sid, "label": sid, "how": ""}))
        root = dispatch.normalise_root(str(getattr(term, "root", "") or ""))
        rec = review_run.new_record(
            run_id=run_id, root=root,
            project=enrollment.enrolled_label(root), tool="",
            scope="", scope_line=str(raw.get("scope_line") or ""),
            upstream="", steps=steps,
            now=float(raw.get("started_at") or now))
        rec["handle"] = str(term.handle)
        rec["session_id"] = str(term.session_id or "")
        return rec


__all__ = ["ReviewVerbsMixin", "REVIEW_BUSY_REFUSAL", "REVIEW_STEPS_REFUSAL",
           "REVIEW_NOT_PICKS_REFUSAL", "REVIEW_PICK_REFUSAL",
           "REVIEW_GONE_REFUSAL", "REVIEW_ENDED_REFUSAL",
           "REVIEW_CLOSE_FAILED_REFUSAL", "REVIEW_IDENTITY_REFUSAL",
           "REVIEW_TERMINAL_GONE_REFUSAL", "DISPATCH_OFF_REFUSAL"]
