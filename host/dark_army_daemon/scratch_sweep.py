"""Clearing the scratch folders agents leave behind in the temporary area.

Every Claude Code session gets a scratch folder under
``/private/tmp/claude-<uid>/``, and agents fill it with build copies — Xcode
DerivedData, copies of the panel, probe trees — at 0.7–1.5 GB apiece. Nothing
cleared them when the session ended: on 5 Dec 2026 there were about 13 GB
under the per-project layout, 3.5 GB under the newer ``s/<number>`` layout and
4.6 GB of loose ``/private/tmp/da-dd-*`` DerivedData.

This module is the one place that deletes any of it, after `jobs_store.py`'s
shape: the targets are **whitelisted, never sanitised**, every path is resolved
before it is compared, a symlink is refused at the top and never followed
inside, and every check is re-run at the moment of deletion. What may go:

- ``claude-<uid>/<one component>/<session uuid>`` — the per-session folder
  (``scratchpad/`` in the older layout, ``tasks/``, ``started/``, ``images/``
  in both);
- ``claude-<uid>/s/<digits>`` — the newer layout's scratchpad, tied to its
  session by the ``environment`` attachment record in the session's own
  transcript (``snapshot.scratchpadDirectory``);
- ``/private/tmp/da-dd-*`` — loose DerivedData written straight into the
  shared temporary folder, which belongs to nobody.

**The guard is ownership plus disuse, re-checked at the moment of deletion**
(`docs/session-state-contract.md`, *A finished session's scratch folder*):
the target is one of those shapes and not a symlink; no live session owns it;
no process of this user has a cwd or an open file inside it, from a scan in
the same pass (a failed scan deletes nothing); it has been quiet for long
enough (`SETTLE_SECONDS` after a real end, `IDLE_SECONDS` for an orphan); and
on the end path the session's own recorded pid is no longer its harness.

It imports nothing from `daemon.py`: the daemon hands it callables, and all of
its file and process work runs on the daemon's dedicated one-worker executor,
never the loop and never the shared default executor. Under pytest
`default_roots()` answers None and the sweeper never touches the disk.
"""

from __future__ import annotations

import fnmatch
import json
import logging
import os
import re
import shutil
import stat as stat_mod
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

import psutil

logger = logging.getLogger("dark-army.scratch")

#: Quiet required of a finished session's folder before it goes: a SessionEnd
#: arrives before the process exits, and an orphaned build child can still be
#: writing for a moment after its harness died.
SETTLE_SECONDS = 300
#: Quiet required of a folder no live session owns.
IDLE_SECONDS = 12 * 3600
#: An ended entry still waiting this long is dropped; the idle sweep is its
#: backstop.
PENDING_MAX_SECONDS = 24 * 3600
#: The pending queue's bound; the oldest entry is dropped first.
MAX_PENDING = 256
#: How far into a transcript the scratchpad record is looked for. The first
#: one sits anywhere from ~30 KB to ~890 KB in, so the head alone is not
#: enough; this bound keeps a pathological file from costing the worker more.
MAX_TRANSCRIPT_SCAN_BYTES = 64 * 1024 * 1024
#: Loose DerivedData in the shared temporary folder.
LOOSE_GLOB = "da-dd-*"

# Whitelists, never sanitising. `\Z`, not `$`: `$` also matches before a
# trailing newline, and the whole job of a whitelist is to be exact.
_SID = re.compile(r"\A[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")
_S_NUMBER = re.compile(r"\A[0-9]{1,32}\Z")
#: A folder holding one of these is skipped and logged, never deleted: a git
#: worktree under it is somebody's work.
_FORBIDDEN_NAMES = frozenset({".worktrees"})
#: The per-session folder's scratchpad child, in the older layout and the newer.
_SCRATCHPAD = "scratchpad"
_NEWER_LAYOUT = "s"
_RECORD_NEEDLE = b'"scratchpadDirectory"'
#: How long a candidate refused as held, or whose delete failed, is left
#: alone before it is walked and tried again.
DEFER_SECONDS = 3600
_READ_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class Roots:
    """Where the two shapes live: ``claude`` is ``/private/tmp/claude-<uid>``,
    ``tmp`` the shared temporary folder the loose glob is matched in."""
    claude: Path
    tmp: Path


def default_roots() -> Optional[Roots]:
    """The real roots, or None under pytest — mirroring `paths._home()`, so no
    test that builds a daemon can reach the running fleet's scratch folders."""
    if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    return Roots(Path("/private/tmp/claude-%d" % os.getuid()), Path("/private/tmp"))


def _contains(folder: str, path: str) -> bool:
    """Is `path` inside `folder` (or equal to it)? Component-aware — `/a/bo`
    does not contain `/a/bob`. The same rule as `workspace._contains`."""
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def _strictly_inside(folder: str, path: str) -> bool:
    return path != folder and _contains(folder, path)


def _uid() -> int:
    """This user's id; a function so a test can stand in another owner."""
    return os.getuid()


def _mine(st: os.stat_result) -> bool:
    """Owned by this user. `/private/tmp` is world-writable (sticky), so a
    `da-dd-*` another account planted there is never ours to delete — and
    the sticky bit is what stops that account renaming a folder we own."""
    return st.st_uid == _uid()


# ── the transcript tie ─────────────────────────────────────────────────────


def scratch_from_transcript(path: str, start: int = 0) -> tuple[str, int]:
    """The last ``scratchpadDirectory`` the transcript at `path` names, read
    from byte `start`, and the offset to resume from.

    The transcript is not Dark Army's file and its path is a hook's claim, so
    the open is `background_watch`'s: ``O_RDONLY | O_NONBLOCK`` and the
    regular-file test on the opened descriptor — a FIFO at that name would
    otherwise hang the worker for ever. A trailing partial line is held back
    for the next read. Any failure answers ``("", start)``."""
    if not isinstance(path, str) or not path or "\0" in path:
        return "", start
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        st = os.fstat(fd)
        if not stat_mod.S_ISREG(st.st_mode):
            return "", start
        if start < 0 or start > st.st_size:
            start = 0
        os.lseek(fd, start, os.SEEK_SET)
        found = ""
        offset = start
        carry = b""
        budget = MAX_TRANSCRIPT_SCAN_BYTES
        while budget > 0:
            block = os.read(fd, min(_READ_CHUNK, budget))
            if not block:
                break
            budget -= len(block)
            data = carry + block
            lines = data.split(b"\n")
            carry = lines.pop()
            for line in lines:
                offset += len(line) + 1
                if _RECORD_NEEDLE not in line:
                    continue
                value = _scratchpad_of(line)
                if value:
                    found = value
        return found, offset
    except (OSError, ValueError):
        return "", start
    finally:
        if fd is not None:
            os.close(fd)


def _scratchpad_of(line: bytes) -> str:
    """The ``snapshot.scratchpadDirectory`` of one ``environment`` attachment
    record, or ""."""
    try:
        obj = json.loads(line)
    except ValueError:
        return ""
    if not isinstance(obj, dict) or obj.get("type") != "attachment":
        return ""
    attachment = obj.get("attachment")
    if not isinstance(attachment, dict) or attachment.get("type") != "environment":
        return ""
    snapshot = attachment.get("snapshot")
    value = snapshot.get("scratchpadDirectory") if isinstance(snapshot, dict) else None
    return value if isinstance(value, str) else ""


# ── the two shapes ─────────────────────────────────────────────────────────


def owned_folder(scratchpad: str, sid: str, roots: Roots) -> Optional[Path]:
    """The folder a session's claimed scratchpad makes deletable, or None.

    Exactly two shapes, relative to the resolved ``claude`` root:
    ``<one component>/<sid>/scratchpad`` answers ``<component>/<sid>`` and
    ``s/<digits>/scratchpad`` answers ``s/<digits>``. Another depth, a
    different session's id, a ``..`` or anything outside the root is None."""
    if (not isinstance(scratchpad, str) or not scratchpad or "\0" in scratchpad
            or not _SID.match(sid or "")):
        return None
    try:
        root = os.path.realpath(roots.claude)
        claimed = os.path.realpath(scratchpad)
    except (OSError, ValueError):
        return None
    if not _strictly_inside(root, claimed):
        return None
    parts = os.path.relpath(claimed, root).split(os.sep)
    if len(parts) != 3 or parts[2] != _SCRATCHPAD or ".." in parts:
        return None
    first, second = parts[0], parts[1]
    if first == _NEWER_LAYOUT and _S_NUMBER.match(second):
        return Path(root) / first / second
    if second == sid and first not in ("", ".") and first not in _FORBIDDEN_NAMES:
        return Path(root) / first / second
    return None


def session_folders(sid: str, roots: Roots) -> list[Path]:
    """Every ``<component>/<sid>`` real directory under the ``claude`` root;
    [] for anything that is not a session uuid."""
    if not isinstance(sid, str) or not _SID.match(sid):
        return []
    try:
        found = list(Path(roots.claude).glob("*/%s" % sid))
    except (OSError, ValueError):
        return []
    return [p for p in found
            if not os.path.islink(p) and os.path.isdir(p)
            and p.parent.parent == Path(roots.claude)]


def _shape_ok(rel_parts: list[str]) -> bool:
    if len(rel_parts) != 2:
        return False
    first, second = rel_parts
    if first in ("", ".", "..") or first in _FORBIDDEN_NAMES:
        return False
    if first == _NEWER_LAYOUT and _S_NUMBER.match(second):
        return True
    return bool(_SID.match(second))


def _target_ok(path, roots: Roots) -> bool:
    """Re-checked at the moment of use: a real directory, not a symlink, in
    one of the whitelisted shapes, with no forbidden component."""
    try:
        path = os.fspath(path)
        st = os.lstat(path)
        if not stat_mod.S_ISDIR(st.st_mode) or not _mine(st):
            return False
        resolved = os.path.realpath(path)
        if os.path.islink(resolved):
            return False
        if any(part in _FORBIDDEN_NAMES for part in resolved.split(os.sep)):
            return False
        claude = os.path.realpath(roots.claude)
        if _strictly_inside(claude, resolved):
            return _shape_ok(os.path.relpath(resolved, claude).split(os.sep))
        tmp = os.path.realpath(roots.tmp)
        name = os.path.basename(resolved)
        return (os.path.dirname(resolved) == tmp
                and fnmatch.fnmatchcase(name, LOOSE_GLOB))
    except (OSError, ValueError, TypeError):
        return False


def orphan_candidates(roots: Roots) -> list[Path]:
    """Every folder of a whitelisted shape that exists now: depth-two
    ``<x>/<uuid>`` and ``s/<digits>`` under ``claude``, and ``tmp/da-dd-*``."""
    found: list[Path] = []
    claude = Path(roots.claude)
    try:
        with os.scandir(claude) as top:
            firsts = [e for e in top if e.is_dir(follow_symlinks=False)]
    except OSError:
        firsts = []
    for first in firsts:
        if first.name in _FORBIDDEN_NAMES:
            continue
        try:
            with os.scandir(first.path) as inner:
                for e in inner:
                    if (e.is_dir(follow_symlinks=False)
                            and _shape_ok([first.name, e.name])
                            and _mine(e.stat(follow_symlinks=False))):
                        found.append(claude / first.name / e.name)
        except OSError:
            continue
    try:
        with os.scandir(roots.tmp) as tmp:
            for e in tmp:
                if (fnmatch.fnmatchcase(e.name, LOOSE_GLOB)
                        and e.is_dir(follow_symlinks=False)
                        and _mine(e.stat(follow_symlinks=False))):
                    found.append(Path(roots.tmp) / e.name)
    except OSError:
        pass
    return found


# ── disuse ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Survey:
    newest: float       # the newest lstat mtime seen
    size: int           # bytes seen (lstat sizes)
    forbidden: bool     # a `.worktrees` entry was met
    complete: bool      # the whole tree was walked without an error


def survey(path, cutoff: float, stop: Optional[threading.Event] = None) -> Survey:
    """Walk `path` with lstat (symlinks never followed), stopping early at an
    entry newer than `cutoff` or a forbidden name. Never raises."""
    newest = 0.0
    size = 0
    try:
        st = os.lstat(path)
    except OSError:
        return Survey(0.0, 0, False, False)
    newest = st.st_mtime
    if newest > cutoff:
        return Survey(newest, 0, False, False)
    pending = [os.fspath(path)]
    while pending:
        if stop is not None and stop.is_set():
            return Survey(newest, size, False, False)
        here = pending.pop()
        try:
            with os.scandir(here) as entries:
                for entry in entries:
                    if entry.name in _FORBIDDEN_NAMES:
                        return Survey(newest, size, True, False)
                    try:
                        est = entry.stat(follow_symlinks=False)
                    except OSError:
                        return Survey(newest, size, False, False)
                    if est.st_mtime > newest:
                        newest = est.st_mtime
                    if newest > cutoff:
                        return Survey(newest, size, False, False)
                    size += est.st_size
                    if stat_mod.S_ISDIR(est.st_mode):
                        pending.append(entry.path)
        except OSError:
            return Survey(newest, size, False, False)
    return Survey(newest, size, False, True)


def held_paths() -> Optional[frozenset[str]]:
    """The resolved cwd and open files of every process of this user, or None
    when the scan itself failed — and None means nothing is deleted. A process
    that vanished or will not be inspected is skipped."""
    uid = os.getuid()
    held: set[str] = set()
    try:
        for proc in psutil.process_iter():
            try:
                if proc.uids().real != uid:
                    continue
                cwd = proc.cwd()
                if cwd:
                    held.add(os.path.realpath(cwd))
                for f in proc.open_files():
                    if f.path:
                        held.add(os.path.realpath(f.path))
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
    except Exception:
        logger.warning("Scratch: the process scan failed; nothing removed this pass",
                       exc_info=True)
        return None
    return frozenset(held)


def remove(path, roots: Roots, stop: Optional[threading.Event] = None,
           size: int = 0) -> int:
    """Delete `path` after re-running `_target_ok`, **through a handle on the
    folder** and never by its name again: the folder is opened
    ``O_DIRECTORY | O_NOFOLLOW``, its owner and type re-read off the handle,
    and each immediate child deleted relative to it (`rmtree(name, dir_fd=)`
    for a real directory — fd-based, so a link inside is unlinked, never
    followed — `unlink(name, dir_fd=)` otherwise), checking `stop` between
    children. A top swapped for a link after the check therefore cannot aim
    the delete anywhere else. The emptied folder is `rmdir`'d only while the
    name still names the same inode. Answers `size` (the survey's figure)
    once the folder is gone, else 0."""
    if not _target_ok(path, roots):
        logger.info("Scratch: refused %s (not a whitelisted folder)", path)
        return 0
    path = os.fspath(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        logger.warning("Scratch: could not open %s: %s", path, exc)
        return 0
    try:
        held = os.fstat(fd)
        if not stat_mod.S_ISDIR(held.st_mode) or not _mine(held):
            logger.info("Scratch: refused %s (changed under the check)", path)
            return 0
        with os.scandir(fd) as entries:
            children = [(e.name, e.is_dir(follow_symlinks=False)) for e in entries]
        for name, is_dir in children:
            if stop is not None and stop.is_set():
                return 0
            if is_dir:
                shutil.rmtree(name, dir_fd=fd)
            else:
                os.unlink(name, dir_fd=fd)
    except OSError as exc:
        logger.warning("Scratch: could not finish removing %s: %s", path, exc)
        return 0
    finally:
        os.close(fd)
    try:
        now = os.lstat(path)
        if ((now.st_dev, now.st_ino) != (held.st_dev, held.st_ino)
                or not stat_mod.S_ISDIR(now.st_mode)):
            logger.info("Scratch: left %s (replaced while it was emptied)", path)
            return 0
        os.rmdir(path)
    except OSError as exc:
        logger.warning("Scratch: could not finish removing %s: %s", path, exc)
        return 0
    return size


# ── the sweeper ────────────────────────────────────────────────────────────


@dataclass
class _Ended:
    sid: str
    pid: Optional[int]
    provider: str
    transcript: str
    reason: str
    at: float           # monotonic


@dataclass
class _Candidate:
    path: Path
    why: str            # "session ended" | "idle 12h"
    size: int
    sid: str            # the ended session, or "" for an orphan


def _resolve_transcript(sid: str) -> str:
    from . import session_stats
    return session_stats.resolve_transcript(sid)


class ScratchSweeper:
    """The pending queue of sessions that really ended, plus one pass that
    clears what is safe to clear. `note_ended` runs on the daemon's loop and
    is one locked append; `run_pass` runs on the dedicated worker."""

    def __init__(self, roots: Optional[Roots],
                 owner_alive: Callable[..., bool],
                 held: Callable[[], Optional[frozenset]] = held_paths,
                 clock: Callable[[], float] = time.time,
                 mono: Callable[[], float] = time.monotonic,
                 resolve: Callable[[str], str] = _resolve_transcript):
        self.roots = roots
        self._owner_alive = owner_alive
        self._held = held
        self._clock = clock
        self._mono = mono
        self._resolve = resolve
        self._lock = threading.Lock()
        self._pending: deque[_Ended] = deque(maxlen=MAX_PENDING)
        self._stop = threading.Event()
        # sid -> (transcript, offset, folder): the live sessions' own
        # scratchpads, read incrementally so a long transcript is read once.
        self._scratch_by_sid: dict[str, tuple[str, int, Optional[Path]]] = {}
        # path -> wall-clock time before which a young orphan is not re-walked.
        self._next_look: dict[str, float] = {}
        # path -> wall-clock time before which a candidate refused as held, or
        # whose delete failed, is not walked or tried again (either path).
        self._deferred: dict[str, float] = {}

    @property
    def active(self) -> bool:
        return self.roots is not None

    def stop(self) -> None:
        self._stop.set()

    def pending(self) -> list[_Ended]:
        with self._lock:
            return list(self._pending)

    def note_ended(self, sid: str, pid, provider: str, transcript_path: str,
                   reason: str) -> None:
        """Remember a session that really ended. Constant time, no I/O."""
        if self.roots is None or provider not in ("", "claude"):
            return
        if not isinstance(sid, str) or not _SID.match(sid):
            return
        pid = pid if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 else None
        entry = _Ended(sid, pid, provider,
                       transcript_path if isinstance(transcript_path, str) else "",
                       reason, self._mono())
        with self._lock:
            self._pending.append(entry)

    # -- the pass --------------------------------------------------------

    def run_pass(self, live_ids: Callable[[], Iterable[str]]
                 ) -> list[tuple[str, str, int]]:
        """One sweep. Answers ``(path, why, bytes)`` for each removal."""
        if self.roots is None or self._stop.is_set():
            return []
        with self._lock:
            entries = list(self._pending)
            self._pending.clear()
        now_mono = self._mono()
        entries = [e for e in entries if now_mono - e.at <= PENDING_MAX_SECONDS]
        keep: list[_Ended] = []
        try:
            removed = self._pass(entries, keep, live_ids)
        except Exception:
            keep = entries
            raise
        finally:
            self._requeue(keep)
        return removed

    def _requeue(self, keep: list[_Ended]) -> None:
        if not keep:
            return
        with self._lock:
            newer = list(self._pending)
            self._pending.clear()
            for e in keep + newer:
                self._pending.append(e)

    def _pass(self, entries: list[_Ended], keep: list[_Ended],
              live_ids) -> list[tuple[str, str, int]]:
        roots = self.roots
        try:
            live = frozenset(live_ids())
        except Exception:
            logger.debug("Scratch: live ids unavailable; nothing removed", exc_info=True)
            keep.extend(entries)
            return []
        self._refresh_memo(live)
        now = self._clock()
        candidates: list[_Candidate] = []
        seen: set[str] = set()
        waiting: dict[str, list[Path]] = {}

        # Ended sessions first.
        for e in entries:
            if e.sid in live:
                continue                    # it came back; a later end re-queues it
            if self._alive(e):
                keep.append(e)
                continue
            folders = self._ended_folders(e)
            if not folders:
                continue
            waiting[e.sid] = list(folders)
            keep.append(e)                  # dropped below once its folders are gone
            for folder in folders:
                key = str(folder)
                if key in seen or self._owned_by_live(folder, live):
                    continue
                if now < self._deferred.get(key, 0.0):
                    continue
                s = survey(folder, now - SETTLE_SECONDS, self._stop)
                if s.forbidden:
                    # Logged once and let go: the idle sweep logs it at most
                    # every 12 hours after this.
                    logger.info("Scratch: skipped %s (holds a .worktrees folder)", folder)
                    waiting[e.sid].remove(folder)
                    continue
                if s.complete and s.newest <= now - SETTLE_SECONDS:
                    seen.add(key)
                    candidates.append(_Candidate(folder, "session ended", s.size, e.sid))

        # Orphans: the whitelisted shapes no live session owns, idle 12 hours.
        found = orphan_candidates(roots)
        found_keys = {str(p) for p in found}
        for memo in (self._next_look, self._deferred):
            for key in [k for k in memo if k not in found_keys]:
                del memo[key]
        for folder in found:
            key = str(folder)
            if key in seen or self._owned_by_live(folder, live):
                continue
            if now < max(self._next_look.get(key, 0.0),
                         self._deferred.get(key, 0.0)):
                continue
            if self._stop.is_set():
                break
            s = survey(folder, now - IDLE_SECONDS, self._stop)
            if s.forbidden:
                logger.info("Scratch: skipped %s (holds a .worktrees folder)", folder)
                self._next_look[key] = now + IDLE_SECONDS
                continue
            if s.complete and s.newest <= now - IDLE_SECONDS:
                seen.add(key)
                candidates.append(_Candidate(folder, "idle 12h", s.size, ""))
            elif s.newest > now - IDLE_SECONDS:
                self._next_look[key] = s.newest + IDLE_SECONDS

        removed: list[tuple[str, str, int]] = []
        if candidates:
            held = self._held()
            if held is None:
                return []
            for c in candidates:
                if self._stop.is_set():
                    break
                try:
                    now_live = frozenset(live_ids())
                except Exception:
                    logger.info("Scratch: kept %s (live sessions unknown)", c.path)
                    continue
                self._refresh_memo(now_live, only_new=True)
                if (c.sid and c.sid in now_live) or self._owned_by_live(c.path, now_live):
                    continue
                real = os.path.realpath(c.path)
                if any(_contains(real, h) for h in held):
                    self._deferred[str(c.path)] = now + DEFER_SECONDS
                    continue
                freed = remove(c.path, roots, self._stop, c.size)
                if os.path.lexists(c.path):
                    # Failed (or stopped): logged by `remove`, once per deferral.
                    self._deferred[str(c.path)] = now + DEFER_SECONDS
                else:
                    self._next_look.pop(str(c.path), None)
                    self._deferred.pop(str(c.path), None)
                    logger.info("Scratch: removed %s (%.1f MB; %s)",
                                c.path, freed / (1024 * 1024), c.why)
                    removed.append((str(c.path), c.why, freed))

        # An ended entry stays pending while any of its folders remains.
        keep[:] = [e for e in keep
                   if e.sid not in waiting
                   or any(os.path.lexists(f) for f in waiting[e.sid])]
        self._prune_memo(live, keep)
        return removed

    # -- helpers ----------------------------------------------------------

    def _alive(self, e: _Ended) -> bool:
        if e.pid is None:
            return False
        try:
            return bool(self._owner_alive(e.pid, e.provider or None))
        except Exception:
            return True                     # unknown is alive: nothing deleted

    def _ended_folders(self, e: _Ended) -> list[Path]:
        roots = self.roots
        folders: list[Path] = []
        transcript = e.transcript or self._safe_resolve(e.sid)
        if transcript:
            value, _ = scratch_from_transcript(transcript)
            owned = owned_folder(value, e.sid, roots) if value else None
            if owned is not None and os.path.isdir(owned) and not os.path.islink(owned):
                folders.append(owned)
        for folder in session_folders(e.sid, roots):
            if os.path.realpath(folder) not in {os.path.realpath(f) for f in folders}:
                folders.append(folder)
        return folders

    def _safe_resolve(self, sid: str) -> str:
        try:
            value = self._resolve(sid)
        except Exception:
            return ""
        return value if isinstance(value, str) else ""

    def _refresh_memo(self, live: frozenset, only_new: bool = False) -> None:
        for sid in live:
            if not isinstance(sid, str) or not _SID.match(sid):
                continue
            memo = self._scratch_by_sid.get(sid)
            if only_new and memo is not None:
                continue
            transcript, offset, folder = memo or ("", 0, None)
            if not transcript:
                transcript = self._safe_resolve(sid)
                offset = 0
            if not transcript:
                continue
            value, offset = scratch_from_transcript(transcript, offset)
            if value:
                folder = owned_folder(value, sid, self.roots) or folder
            self._scratch_by_sid[sid] = (transcript, offset, folder)

    def _prune_memo(self, live: frozenset, keep: list[_Ended]) -> None:
        wanted = set(live) | {e.sid for e in keep}
        for sid in [s for s in self._scratch_by_sid if s not in wanted]:
            del self._scratch_by_sid[sid]

    def _owned_by_live(self, folder: Path, live: frozenset) -> bool:
        """A live session's own per-session folder, or the scratchpad a live
        session's transcript names."""
        if folder.name in live:
            return True
        real = os.path.realpath(folder)
        for sid in live:
            memo = self._scratch_by_sid.get(sid)
            if memo and memo[2] is not None and os.path.realpath(memo[2]) == real:
                return True
        return False
