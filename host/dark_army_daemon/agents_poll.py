"""Ground truth about live sessions, straight from Claude Code.

`claude agents --json` is the supported way to enumerate sessions, and it knows
things the hook stream cannot:

  * **background agents**, which never emit the terminal-shaped events the rest of
    the daemon is built around, and so were previously invisible — including the
    ``blocked`` ones, i.e. exactly the sessions a human has forgotten about;
  * the session's real ``name`` (what ``--name`` / ``/rename`` set), where the
    daemon otherwise guesses a title out of the transcript (see ai_title.py);
  * whether a session is alive at all, without inferring it from PID liveness.

This module is deliberately read-only and failure-tolerant: it returns None on any
problem rather than an empty list, so a caller can tell "Claude says there are no
sessions" apart from "we could not ask". Nothing here evicts or mutates session
state — reconciliation is additive enrichment.
"""

import asyncio
import json
import logging
import os
import shutil
import signal
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import subprocess_env


def _monotonic() -> float:
    # One seam for the clock, so a test can age the poller without sleeping.
    return time.monotonic()

logger = logging.getLogger("dark-army.agents")

# A .app launched from Finder inherits a minimal PATH (/usr/bin:/bin:/usr/sbin:
# /sbin), and `claude` is on none of it — verified on this machine, where it lives
# in Homebrew. Without these fallbacks the poller would simply never find the
# binary inside the bundle, and would do it silently.
CLAUDE_CANDIDATES = (
    "~/.claude/local/claude",
    "/opt/homebrew/bin/claude",
    "/usr/local/bin/claude",
    "~/.local/bin/claude",
    "~/.bun/bin/claude",
    "~/.npm-global/bin/claude",
)

POLL_INTERVAL_SECONDS = 10.0
QUERY_TIMEOUT_SECONDS = 8.0
# How long the cleanup after a timeout may wait for the pipes to close. A helper
# that left the group (its own `setsid`) must not hold the poll any longer.
REAP_TIMEOUT_SECONDS = 2.0

# Polling `claude agents --json` means forking the Claude Code CLI — a Bun
# runtime — and at one spawn per 10s that is 8,640 launches a day costing about
# 240ms of CPU each: ~2.4% of a core, burnt continuously, to re-read a listing
# that changes a handful of times an hour.
#
# So the interval backs off once the listing stops moving, up to
# POLL_MAX_INTERVAL_SECONDS. Responsiveness does not depend on the interval: six
# call sites already `poll_soon()` on the events that matter (session start and
# end, state changes, the panel opening), and any of them resets the backoff. The
# interval only bounds how late we notice a change *nothing told us about* — a
# background agent finishing on its own, or a `claude` session started elsewhere.
POLL_MAX_INTERVAL_SECONDS = 60.0
POLL_BACKOFF_AFTER = 3          # unchanged polls before slowing down

# How long one whole poll may take. The query's own path is bounded end to end
# (QUERY_TIMEOUT_SECONDS + REAP_TIMEOUT_SECONDS): the timeout kills the CLI's
# whole process group and the reap that follows has its own limit. This deadline
# stays as the backstop for a child exit the loop never hears of, which would
# park the only task that ever refreshes the roster. Seen for real: the
# roster froze for a week with no error, so sessions that had long gone kept
# their cards "live" and every merge on them was refused.
POLL_DEADLINE_SECONDS = QUERY_TIMEOUT_SECONDS + 7.0
# A poller with no attempt for this long is stuck or dead, and is restarted on
# the next `poll_soon()` (`AgentsPoller.stale` / `restart_if_stale`, below).
POLL_STALE_SECONDS = POLL_MAX_INTERVAL_SECONDS * 3 + POLL_DEADLINE_SECONDS

# How long a background agent may sit `blocked` before it stops being an alert and
# becomes ambient. `claude agents --json` lists abandoned sessions indefinitely —
# on this machine two have been blocked for 13 and 20 days, with no transcript
# write since. Treating those as "needs you" would pin a warning to the menu bar
# forever, which teaches the eye to ignore the warning that matters.
STALE_BLOCKED_SECONDS = 12 * 3600.0

# Background sessions report `state`, interactive ones report `status`. Both are
# free-form as far as we are concerned: we normalise the two we act on and pass
# anything else through rather than dropping a session we don't recognise.
BLOCKED = "blocked"
BUSY = "busy"
IDLE = "idle"


@dataclass
class AgentRecord:
    """One row of `claude agents --json`, normalised."""

    session_id: str
    name: str = ""
    kind: str = ""              # "interactive" | "background"
    activity: str = ""          # normalised `status`/`state`
    pid: Optional[int] = None
    cwd: str = ""
    started_at: Optional[float] = None   # epoch seconds
    short_id: str = ""
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def is_background(self) -> bool:
        return self.kind == "background"

    @property
    def needs_attention(self) -> bool:
        """A background agent parked on `blocked` is waiting for a human and will
        wait forever — it has no terminal to catch anyone's eye."""
        return self.activity == BLOCKED

    @property
    def project(self) -> str:
        return Path(self.cwd).name if self.cwd else ""


#: What the login shell answered when the list missed, and when it was asked.
_from_shell = ""
_shell_asked_at: Optional[float] = None
_shell_lock = threading.Lock()

#: A miss is asked again no sooner than this (installed since).
SHELL_ASK_AGAIN_SECONDS = 300.0


def ask_login_shell_for_claude() -> Optional[str]:
    """`find_claude_binary`, asking the login shell when the list misses.

    **Blocking: worker threads only.** The answer is kept, and every later
    `find_claude_binary` reads it, so a session starts from it too. Its folder
    is appended to this process's PATH: an npm install is a `node` script and
    `node` sits beside it."""
    global _from_shell, _shell_asked_at
    with _shell_lock:
        found = find_claude_binary()
        if found:
            return found
        now = time.monotonic()
        if _shell_asked_at is not None \
                and now - _shell_asked_at < SHELL_ASK_AGAIN_SECONDS:
            return None
        _shell_asked_at = now
        _from_shell = subprocess_env.login_shell_which("claude")
        if _from_shell:
            os.environ["PATH"] = subprocess_env.with_login_path(
                os.environ.get("PATH", ""), [os.path.dirname(_from_shell)])
            logger.info("Claude Code found through the login shell at %s",
                        _from_shell)
        return _from_shell or None


def find_claude_binary() -> Optional[str]:
    """Absolute path to the `claude` CLI, or None. Resolved fresh each call: the
    Homebrew cask path carries a version number, so a Claude Code upgrade moves the
    target — only the symlink is stable, and a cached miss would outlive the fix."""
    found = shutil.which("claude")
    if found:
        return found
    for candidate in CLAUDE_CANDIDATES:
        path = os.path.expanduser(candidate)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    # Never asks here: this is called on the event loop.
    if _from_shell and os.path.isfile(_from_shell) \
            and os.access(_from_shell, os.X_OK):
        return _from_shell
    return None


def parse_agents_json(payload: str) -> Optional[list[AgentRecord]]:
    """Parse the CLI's JSON array. None if it isn't the shape we expect — a future
    CLI that changes the contract should make us go quiet, not make us invent
    sessions."""
    try:
        data = json.loads(payload)
    except (json.JSONDecodeError, TypeError):
        logger.debug("agents --json returned non-JSON")
        return None
    if not isinstance(data, list):
        logger.debug("agents --json returned %s, expected a list", type(data).__name__)
        return None

    records = []
    for item in data:
        if not isinstance(item, dict):
            continue
        session_id = item.get("sessionId") or ""
        if not session_id:
            continue  # nothing we could correlate it with
        started = item.get("startedAt")
        records.append(AgentRecord(
            session_id=session_id,
            name=item.get("name") or "",
            kind=item.get("kind") or "",
            # Interactive rows carry `status`, background rows carry `state`.
            activity=(item.get("status") or item.get("state") or "").lower(),
            pid=item.get("pid") if isinstance(item.get("pid"), int) else None,
            cwd=item.get("cwd") or "",
            started_at=started / 1000.0 if isinstance(started, (int, float)) else None,
            short_id=item.get("id") or session_id[:8],
            raw=item,
        ))
    return records


def _kill_own_group(proc) -> str:
    """SIGKILL the process group `query_agents` created for `proc`; never raises.

    An identity guard in the sense of CLAUDE.md's destructive-verb rule, re-checked
    at the moment of signalling. Returns the arm taken: "group", "child",
    "orphaned-group" or "none".

    Arm 1, leader unreaped (returncode None, so its pid cannot be recycled): kill
    the group only if the leader is its own group leader and that group is not
    Dark Army's own; otherwise kill just the child.
    Arm 2, leader already reaped: if getpgid(pid) still succeeds the number was
    recycled, so signal nothing. If no process holds the number but a group with
    that id exists, POSIX never reuses a pid while a group has it, so the group
    can only be the orphaned one this call created.
    Residual: the leader may be reaped between the check and the signal in arm 1;
    the group id stays valid while any member lives, as in every pid-based guard
    here."""
    pid = proc.pid
    own = os.getpgrp()
    if proc.returncode is None:
        try:
            pgid = os.getpgid(pid)
        except ProcessLookupError:
            return "none"
        except OSError:
            pgid = None
        if pgid is not None and pgid == pid and pgid != own:
            try:
                os.killpg(pgid, signal.SIGKILL)
                return "group"
            except ProcessLookupError:
                return "none"
            except PermissionError:
                pass
            except OSError:
                pass
        try:
            proc.kill()
        except (ProcessLookupError, OSError):
            pass
        return "child"
    try:
        os.getpgid(pid)
        return "none"          # the number was recycled: not ours
    except ProcessLookupError:
        pass
    except OSError:
        return "none"
    if pid == own:
        return "none"
    try:
        os.killpg(pid, 0)
        os.killpg(pid, signal.SIGKILL)
        return "orphaned-group"
    except (ProcessLookupError, PermissionError, OSError):
        return "none"


async def query_agents(
    timeout: float = QUERY_TIMEOUT_SECONDS,
    on_error: Optional[Callable[[str], None]] = None,
) -> Optional[list[AgentRecord]]:
    """Run `claude agents --json` once. None on any failure at all.

    `on_error` receives a short reason for the failure. Every path here used to be
    a debug log, which made an unavailable reconciler completely undiagnosable in
    a built app: background agents simply never appeared and nothing said why."""
    def fail(reason: str) -> None:
        if on_error is not None:
            on_error(reason)

    binary = find_claude_binary()
    if not binary:
        fail("the `claude` CLI was not found on PATH or in the usual locations")
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            binary, "agents", "--json",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            # Never inherit the parent's working directory. The menu bar app runs
            # from inside its own bundle, and `build.sh` does `rm -rf build dist`
            # before recreating it — so after a rebuild-and-relaunch the process
            # holds a cwd pointing at a deleted inode, and every child it spawns
            # dies on it. Claude Code is a Bun binary and reports that as a bare
            # "ENOENT: Bun could not find a file", which names neither the file
            # nor the cwd. Home always exists, and `agents --json` is global —
            # it lists every session regardless of where it runs.
            cwd=str(Path.home()),
            env=subprocess_env.clean_env(),
            # A fresh process group: the CLI leads it, so everything it starts can
            # be ended together when the query times out.
            start_new_session=True,
        )
    except OSError as exc:
        fail(f"could not run {binary}: {exc}")
        return None

    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        holder = False
        try:
            _kill_own_group(proc)
            # reap it; a zombie every 10s adds up. Bounded: a holder that left
            # the group must not hold the poll.
            await asyncio.wait_for(proc.wait(), REAP_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            holder = True
        except (ProcessLookupError, OSError):
            pass
        # `Process.wait()` returns as soon as the leader is reaped, pipes or no
        # pipes, so look for a pipe a helper still holds. `_transport` and
        # `_pipes` are private stdlib API: best effort, and if a Python renames
        # them the only cost is an fd held until the holder exits.
        transport = getattr(proc, "_transport", None)
        try:
            pipes = getattr(transport, "_pipes", {}) or {}
            if any(p is not None and not p.disconnected for p in pipes.values()):
                holder = True
        except Exception:  # best effort: private stdlib API
            pass
        if holder:
            try:
                if transport is not None:
                    transport.close()
            except Exception:  # best effort: private stdlib API
                pass
            fail(f"`claude agents --json` timed out after {timeout:.0f}s and a "
                 "helper it started is still holding its output")
            return None
        fail(f"`claude agents --json` timed out after {timeout:.0f}s")
        return None

    if proc.returncode != 0:
        detail = (stderr or b"")[:200].decode("utf-8", "replace").strip()
        fail(f"`claude agents --json` exited {proc.returncode}: {detail or 'no output'}")
        return None

    records = parse_agents_json((stdout or b"").decode("utf-8", "replace"))
    if records is None:
        fail("`claude agents --json` returned something this build cannot parse")
    return records


class AgentsPoller:
    """Polls `claude agents --json` on an interval and hands the result to a
    callback. Owns no state beyond the task itself."""

    def __init__(
        self,
        on_records: Callable[[list[AgentRecord]], None],
        interval: float = POLL_INTERVAL_SECONDS,
    ):
        self._on_records = on_records
        self._interval = interval
        self._task: Optional[asyncio.Task] = None
        self._wake = asyncio.Event()
        self.available: Optional[bool] = None   # None until the first attempt
        self.last_error: str = ""
        # Monotonic time of the last attempt to start, None before the first.
        self.last_attempt_at: Optional[float] = None
        self._started_at: Optional[float] = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._started_at = _monotonic()
            self._task = asyncio.ensure_future(self._loop())
            self._task.add_done_callback(self._on_task_done)

    @staticmethod
    def _on_task_done(task: "asyncio.Task") -> None:
        # The loop never returns on its own: any end but a cancel is a bug that
        # used to be silent. Say so; `poll_soon` starts it again.
        if task.cancelled():
            return
        exc = task.exception()
        logger.warning("agents poller stopped: %r", exc)

    def stale(self, now: Optional[float] = None) -> bool:
        """Whether the poller has stopped making attempts: its task ended, or
        nothing has been tried for `POLL_STALE_SECONDS` since it started or
        last tried. Never true before `start()`."""
        if self._task is None:
            return False
        if self._task.done():
            return True
        now = _monotonic() if now is None else now
        last = self.last_attempt_at if self.last_attempt_at is not None \
            else self._started_at
        return last is not None and now - last > POLL_STALE_SECONDS

    def restart_if_stale(self) -> bool:
        """Cancel a stuck loop and start a fresh one. True when it did."""
        if not self.stale():
            return False
        logger.warning("agents poller made no attempt for %.0fs; restarting it",
                       _monotonic() - (self.last_attempt_at or self._started_at
                                       or _monotonic()))
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = None
        self.start()
        return True

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    def poll_soon(self) -> None:
        """Ask for a refresh before the next tick — e.g. the panel just opened.
        A poller that has gone stuck or died is restarted here, so the next
        session start or end brings the roster back."""
        if self.restart_if_stale():
            return
        self._wake.set()

    async def poll_once(self) -> Optional[list[AgentRecord]]:
        self.last_attempt_at = _monotonic()
        try:
            records = await asyncio.wait_for(
                query_agents(on_error=self._record_error),
                timeout=POLL_DEADLINE_SECONDS)
        except asyncio.TimeoutError:
            self._record_error(
                f"`claude agents --json` did not finish within "
                f"{POLL_DEADLINE_SECONDS:.0f}s")
            records = None
        self.available = records is not None
        if records is not None:
            if self.last_error:
                logger.info("`claude agents --json` is working again")
                self.last_error = ""
            try:
                self._on_records(records)
            except Exception:
                logger.warning("agents poll callback failed", exc_info=True)
        return records

    def _record_error(self, reason: str) -> None:
        """Log a poll failure once per distinct reason. Once per 10s forever would
        be noise, but staying silent is how this went undiagnosable in the first
        place — the reason is also surfaced through the API."""
        if reason != self.last_error:
            logger.warning("Background agents unavailable: %s", reason)
        self.last_error = reason

    @staticmethod
    def _fingerprint(records: Optional[list]) -> Optional[tuple]:
        """What counts as "the listing moved". Deliberately not the whole record:
        `started_at` is fixed and `raw` carries fields that jitter without meaning
        anything to us, so comparing those would defeat the backoff entirely."""
        if records is None:
            return None
        return tuple(sorted(
            (r.session_id, r.kind, r.activity, r.pid) for r in records
        ))

    async def _loop(self) -> None:
        idle_rounds = 0
        last_fp: Optional[tuple] = None
        while True:
            try:
                records = await self.poll_once()
                fingerprint = self._fingerprint(records)
                # A failed poll (None) is not "unchanged" — it is no reading at
                # all, and backing off on it would slow recovery exactly when the
                # CLI has started working again.
                if fingerprint is not None and fingerprint == last_fp:
                    idle_rounds += 1
                else:
                    idle_rounds = 0
                last_fp = fingerprint
            except asyncio.CancelledError:
                raise
            except Exception:
                # One bad poll must never end the loop — this task is the only
                # thing keeping background agents visible.
                logger.warning("agents poll failed", exc_info=True)
                idle_rounds = 0

            interval = self._interval
            if idle_rounds >= POLL_BACKOFF_AFTER:
                interval = min(
                    POLL_MAX_INTERVAL_SECONDS,
                    self._interval * 2 ** (idle_rounds - POLL_BACKOFF_AFTER + 1),
                )
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass
            else:
                # Someone asked for freshness, so the listing is interesting again.
                idle_rounds = 0
            self._wake.clear()
