"""Clearing the scratch folders agents leave behind in the temporary area.

Every Claude Code session gets a scratch folder under
``<temp>/claude-<uid>/``, where ``<temp>`` is ``/private/tmp`` unless the
person moved it with Claude Code's ``CLAUDE_CODE_TMPDIR`` (`claude_temp_dir`),
and agents fill it with build copies — Xcode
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
  session by the ``environment`` attachment record in the session's
  transcripts (``snapshot.scratchpadDirectory``). Every transcript of a live
  session, under every account, is read, and a folder any of them names is
  its own. While a live Claude session is not *placed* that way, no numbered
  folder is touched. A session Claude Code still lists as running, under any
  account, is owned even after Dark Army forgot it; while a list or a
  transcript folder cannot be read, nothing is touched;
- ``/private/tmp/da-dd-*`` — loose DerivedData written straight into the
  shared temporary folder, which belongs to nobody.

A tree holding a ``.worktrees`` entry, or anything named ``.git`` that is not a
folder (a git worktree's marker), is never deleted. ``.git`` folders are not
protected: nearly all of those found here are package checkouts that can be
downloaded again.

**The guard is ownership plus disuse, re-checked at the moment of deletion**
(`docs/session-state-contract.md`, *A finished session's scratch folder*):
the target is one of those shapes and not a symlink; no live session owns it;
no process of this user has a cwd or an open file inside it, from a scan in
the same pass (a failed scan deletes nothing); a person's press walks the
folder and looks at the processes again just before each delete, and finds a
running Claude session no list shows (`claude_processes`,
`unlisted_sessions`); it has been quiet for long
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
import pwd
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

from . import process_table

from .session_registry import RegistryReading, read_registry_strict
from .session_stats import TranscriptIndex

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
#: worktree under it is somebody's work. `survey` also refuses anything named
#: ``.git`` that is not a folder; that name is not here, since `_target_ok` and
#: `owned_folder` match this set by name alone. ``.git`` folders are deleted
#: with their tree: protecting them would keep about 29 GB of package checkouts.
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
    """Where the two shapes live: ``claude`` is ``<temp>/claude-<uid>``
    (`claude_temp_dir`), ``tmp`` the shared temporary folder the loose glob
    is matched in."""
    claude: Path
    tmp: Path


#: Where Claude Code keeps its temporary folders unless the person moved them.
DEFAULT_TEMP_DIR = "/private/tmp"
#: Claude Code's own setting that moves them: it then puts ``claude-<uid>/``
#: (and ``cc-socks/``) inside this folder instead, in the same layout.
TEMP_DIR_ENV = "CLAUDE_CODE_TMPDIR"


def _user_settings_path() -> Path:
    """`~/.claude/settings.json` of the real account, whatever ``$HOME`` says."""
    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".claude" / "settings.json"


def claude_temp_dir(environ: Optional[dict] = None,
                    settings_path: Optional[Path] = None) -> Path:
    """The folder Claude Code puts ``claude-<uid>/`` in, resolved.

    ``CLAUDE_CODE_TMPDIR`` from this process's environment first, then from
    the ``env`` block of the person's ``~/.claude/settings.json`` — the app
    is started by launchd and rarely inherits a shell's variables, while
    every Claude Code session reads that block — else ``/private/tmp``. A
    value that is not an absolute path to an existing folder, or a settings
    file that cannot be read, falls back to the default: the sweep then
    looks where it always did, and deletes nothing it could not before."""
    env = os.environ if environ is None else environ
    value = env.get(TEMP_DIR_ENV) or ""
    if not value:
        try:
            with open(settings_path or _user_settings_path(), "rb") as f:
                data = json.loads(f.read(1024 * 1024))
            block = data.get("env") if isinstance(data, dict) else None
            raw = block.get(TEMP_DIR_ENV) if isinstance(block, dict) else None
            value = raw if isinstance(raw, str) else ""
        except (OSError, ValueError):
            value = ""
    if value and os.path.isabs(value) and os.path.isdir(value):
        return Path(os.path.realpath(value))
    return Path(DEFAULT_TEMP_DIR)


def default_roots() -> Optional[Roots]:
    """The real roots, or None under pytest — mirroring `paths._home()`, so no
    test that builds a daemon can reach the running fleet's scratch folders.
    Read once, at the daemon's start: moving the folder takes a restart."""
    if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    return Roots(claude_temp_dir() / ("claude-%d" % os.getuid()),
                 Path(DEFAULT_TEMP_DIR))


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
    from byte `start`, and the offset to resume from. Any failure answers
    ``("", start)``."""
    value, offset, _ = _read_claim(path, start)
    return value, offset


def _read_claim(path: str, start: int = 0) -> tuple[str, int, bool]:
    """`scratch_from_transcript` plus whether the read is complete: it reached
    the end of the file and the held-back partial line names no record. A
    failed open, a non-regular file or a spent `MAX_TRANSCRIPT_SCAN_BYTES` is
    not complete.

    The transcript is not Dark Army's file and its path is a hook's claim, so
    the open is `background_watch`'s: ``O_RDONLY | O_NONBLOCK`` and the
    regular-file test on the opened descriptor — a FIFO at that name would
    otherwise hang the worker for ever. A trailing partial line is held back
    for the next read."""
    if not isinstance(path, str) or not path or "\0" in path:
        return "", start, False
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        st = os.fstat(fd)
        if not stat_mod.S_ISREG(st.st_mode):
            return "", start, False
        if start < 0 or start > st.st_size:
            start = 0
        os.lseek(fd, start, os.SEEK_SET)
        found = ""
        offset = start
        carry = b""
        budget = MAX_TRANSCRIPT_SCAN_BYTES
        ended = False
        while budget > 0:
            block = os.read(fd, min(_READ_CHUNK, budget))
            if not block:
                ended = True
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
        return found, offset, ended and _RECORD_NEEDLE not in carry
    except (OSError, ValueError):
        return "", start, False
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


def _is_numbered(folder, roots: Roots) -> bool:
    """Is `folder` a ``<claude root>/s/<digits>``?"""
    try:
        real = os.path.realpath(folder)
        newer = os.path.join(os.path.realpath(roots.claude), _NEWER_LAYOUT)
    except (OSError, ValueError, TypeError):
        return False
    return (os.path.dirname(real) == newer
            and bool(_S_NUMBER.match(os.path.basename(real))))


def _usable(value: str, owned: Optional[Path], roots: Roots) -> bool:
    """Does a record's value say where its session writes? Yes when it names
    a folder `owned_folder` answers, or lies outside ``<root>/s``; a value
    inside ``<root>/s`` of any other shape is a layout this build does not
    know."""
    if owned is not None:
        return True
    try:
        claimed = os.path.realpath(value)
        newer = os.path.join(os.path.realpath(roots.claude), _NEWER_LAYOUT)
    except (OSError, ValueError):
        return False
    return not _contains(newer, claimed)


def _has_scratchpad(sid: str, roots: Roots) -> bool:
    """The older layout's ``<component>/<sid>/scratchpad``, a real folder."""
    for folder in session_folders(sid, roots):
        pad = folder / _SCRATCHPAD
        if os.path.isdir(pad) and not os.path.islink(pad):
            return True
    return False


# ── disuse ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Survey:
    newest: float       # the newest lstat mtime seen
    size: int           # bytes seen (lstat sizes)
    forbidden: bool     # a `.worktrees` entry or a git worktree was met
    complete: bool      # the whole tree was walked without an error


def survey(path, cutoff: float, stop: Optional[threading.Event] = None,
           measure: bool = False) -> Survey:
    """Walk `path` with lstat (symlinks never followed), stopping early at an
    entry newer than `cutoff`, a forbidden name or a ``.git`` that is not a
    folder. Never raises.

    With `measure` the walk never stops early: a young entry or a forbidden
    name is noted and the walk goes on, so `size` is the whole tree's and
    `complete` is false only when `stop` cut it short or an entry could not
    be read (`report`, which needs every folder's size)."""
    newest = 0.0
    size = 0
    forbidden = False
    ok = True
    try:
        st = os.lstat(path)
    except OSError:
        return Survey(0.0, 0, False, False)
    newest = st.st_mtime
    if newest > cutoff and not measure:
        return Survey(newest, 0, False, False)
    pending = [os.fspath(path)]
    while pending:
        if stop is not None and stop.is_set():
            return Survey(newest, size, forbidden, False)
        here = pending.pop()
        try:
            with os.scandir(here) as entries:
                for entry in entries:
                    if entry.name in _FORBIDDEN_NAMES:
                        forbidden = True
                        if not measure:
                            return Survey(newest, size, True, False)
                    try:
                        est = entry.stat(follow_symlinks=False)
                    except OSError:
                        if not measure:
                            return Survey(newest, size, False, False)
                        ok = False
                        continue
                    # A file or a link named `.git` marks a git worktree.
                    if entry.name == ".git" and not stat_mod.S_ISDIR(est.st_mode):
                        forbidden = True
                        if not measure:
                            return Survey(newest, size, True, False)
                    if est.st_mtime > newest:
                        newest = est.st_mtime
                    if newest > cutoff and not measure:
                        return Survey(newest, size, False, False)
                    size += est.st_size
                    if stat_mod.S_ISDIR(est.st_mode):
                        pending.append(entry.path)
        except OSError:
            if not measure:
                return Survey(newest, size, False, False)
            ok = False
    return Survey(newest, size, forbidden, ok)


def held_paths() -> Optional[frozenset[str]]:
    """The resolved cwd and open files of every process of this user, or None
    when the scan itself failed — and None means nothing is deleted. A process
    that vanished or will not be inspected is skipped — psutil's macOS
    `open_files` raises a bare `RuntimeError` when `proc_pidinfo` refuses one
    process, and that process is skipped too (its cwd, already read, is kept)
    rather than failing the whole scan."""
    uid = os.getuid()
    held: set[str] = set()
    try:
        for proc in process_table.my_processes():
            try:
                if proc.uids().real != uid:
                    continue
                cwd = proc.cwd()
                if cwd:
                    held.add(os.path.realpath(cwd))
                for f in proc.open_files():
                    if f.path:
                        held.add(os.path.realpath(f.path))
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess,
                    RuntimeError):
                continue
    except Exception:
        logger.warning("Scratch: the process scan failed; nothing removed this pass",
                       exc_info=True)
        return None
    return frozenset(held)


#: The words Claude Code's own service processes carry after ``claude``: its
#: daemon, its pty host and the two Chrome bridges. None of them runs a
#: session. ``--bg-spare`` and ``--daemon-worker`` are not here: a claimed
#: spare can be one. Apart from `dispatch._SUBCOMMANDS`, which judges a
#: card's prompt.
_SERVICE_WORDS = frozenset({
    "daemon", "--bg-pty-host", "bg-pty-host", "--chrome-native-host",
    "--claude-in-chrome-mcp",
})


def _is_claude_session(words: list, commands: frozenset) -> bool:
    """Is this command line a Claude session? Its first or second word has the
    file name ``claude`` (the second covers ``node …/claude``) and the word
    after that is neither one of `commands` nor a service process's. Narrower than
    `pid_resolver.looks_like_claude` on purpose, which matches a ``claude``
    path anywhere in a line: one false match here turns the Free button off."""
    for i, word in enumerate(words[:2]):
        if os.path.basename(word) == "claude":
            if i + 1 >= len(words):
                return True
            after = words[i + 1]
            return after not in commands and after not in _SERVICE_WORDS
    return False


def claude_processes(commands: frozenset = frozenset()
                     ) -> Optional[dict[int, str]]:
    """``{pid: its CLAUDE_CONFIG_DIR or ""}`` for every process of this user
    that is a Claude session, or None when that cannot be told — and None
    means nothing is deleted. A process that is gone is skipped. One that
    cannot be read is skipped only when its name is not ``claude``; a session
    whose environment cannot be read is never skipped."""
    uid = os.getuid()
    found: dict[int, str] = {}
    try:
        for proc in process_table.my_processes():
            session = False
            try:
                if proc.uids().real != uid:
                    continue
                words = proc.cmdline()
                if not words:       # nothing to judge: as good as refused
                    raise psutil.AccessDenied(proc.pid)
                if not _is_claude_session(words, commands):
                    continue
                session = True
                found[proc.pid] = proc.environ().get("CLAUDE_CONFIG_DIR") or ""
            except psutil.NoSuchProcess:        # gone, or a zombie
                continue
            except (psutil.Error, OSError, SystemError, RuntimeError):
                if session:
                    raise
                try:
                    name = proc.name()
                except psutil.NoSuchProcess:
                    continue
                if name == "claude":
                    raise
    except Exception:
        logger.warning("Scratch: could not look for running Claude sessions",
                       exc_info=True)
        return None
    return found


def unlisted_sessions(processes: Optional[dict], listed: Iterable,
                      alive: Callable[..., bool]) -> Optional[frozenset[str]]:
    """The session ids of the running Claude processes, read from each one's
    own account folder. An entry of `listed` only excuses a pid whose own
    folder names nothing: a file a crashed session left may carry a pid since
    reused. None when a pid can be neither read nor excused while it is still
    `alive`, or when `processes` is None."""
    if processes is None:
        return None
    known = {entry.pid for entry in listed}
    found: set[str] = set()
    for pid, folder in processes.items():
        ids: set[str] = set()
        complete = True
        # An empty or relative folder names no account to read.
        if os.path.isabs(folder):
            reading = read_registry_strict([os.path.join(folder, "sessions")])
            complete = reading.complete
            ids = {e.session_id for e in reading.entries
                   if e.pid == pid and _SID.match(e.session_id)}
        if ids:
            found |= ids
        elif pid in known and complete:
            continue
        elif alive(pid, "claude"):
            logger.warning("Scratch: the running Claude process %d is in no "
                           "session list; every folder stays", pid)
            return None
    return frozenset(found)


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
    why: str            # "session ended" | "idle 12h" | "idle 5 min"
    size: int
    sid: str            # the ended session, or "" for an orphan
    survey: "Survey"    # what the walk saw; the verdict is asked again at removal
    cutoff: float       # the quiet the walk was measured against


@dataclass(frozen=True)
class SpaceReport:
    """What the scratch folders take, split by the sweeper's own verdict: what
    a person's press would free now and what stays. Figures only — no path,
    session id or folder name rides it (`as_dict` is the wire shape)."""
    available: bool = False
    measured_at: float = 0.0        # wall clock, seconds since the epoch
    total_bytes: int = 0
    kept_bytes: int = 0
    kept_count: int = 0
    freeable_bytes: int = 0
    freeable_count: int = 0
    processes_checked: bool = True
    complete: bool = True

    def as_dict(self) -> dict:
        return {
            "available": self.available,
            "measured_at": self.measured_at,
            "total_bytes": self.total_bytes,
            "kept_bytes": self.kept_bytes,
            "kept_count": self.kept_count,
            "freeable_bytes": self.freeable_bytes,
            "freeable_count": self.freeable_count,
            "processes_checked": self.processes_checked,
            "complete": self.complete,
        }


def _unresolved(sid: str) -> str:
    """The default resolver: a sweeper built without one finds no transcript,
    so it keeps folders instead of guessing which account to search."""
    return ""


def _every_session(sid: str) -> bool:
    """The default `needs_record`: any live session may have a numbered folder."""
    return True


def _no_running() -> RegistryReading:
    """The default `running`: no running-session lists to read."""
    return RegistryReading((), True, "")


def _no_unlisted() -> Optional[frozenset]:
    """The default `unlisted`: no process table to read."""
    return frozenset()


@dataclass
class _Claim:
    """What one transcript of one live session has said about its
    scratchpad."""
    transcript: str
    offset: int = 0
    folder: Optional[Path] = None
    named: Optional[bool] = None    # None: no value yet; else is the last usable
    complete: bool = False          # the last read reached the end of the file
    gone: bool = False              # no such file any more: no longer a record


class ScratchSweeper:
    """The pending queue of sessions that really ended, plus one pass that
    clears what is safe to clear. `note_ended` runs on the daemon's loop and
    is one locked append; `run_pass` runs on the dedicated worker."""

    def __init__(self, roots: Optional[Roots],
                 owner_alive: Callable[..., bool],
                 held: Callable[[], Optional[frozenset]] = held_paths,
                 clock: Callable[[], float] = time.time,
                 mono: Callable[[], float] = time.monotonic,
                 resolve: Callable[[str], str] = _unresolved,
                 needs_record: Callable[[str], bool] = _every_session,
                 running: Callable[[], RegistryReading] = _no_running,
                 records: Optional[Callable] = None,
                 unlisted: Callable[[], Optional[frozenset]] = _no_unlisted):
        self.roots = roots
        self._owner_alive = owner_alive
        self._held = held
        self._clock = clock
        self._mono = mono
        self._resolve = resolve
        self._needs_record = needs_record
        self._running = running
        # The running sessions no list shows (`unlisted_sessions`).
        self._unlisted = unlisted
        # (sids, index) -> ({sid: every transcript}, complete); `resolve`'s one
        # answer for a sweeper built without it.
        self._records = records or self._resolved_records
        # The unplaced sessions the timer last logged.
        self._held_logged: frozenset = frozenset()
        # Why the timer last found the running-session lists incomplete.
        self._lists_logged = ""
        self._lock = threading.Lock()
        self._pending: deque[_Ended] = deque(maxlen=MAX_PENDING)
        self._stop = threading.Event()
        # sid -> transcript -> the live sessions' own scratchpads, read
        # incrementally so a long transcript is read once.
        self._scratch_by_sid: dict[str, dict[str, _Claim]] = {}
        # path -> wall-clock time before which a young orphan is not re-walked.
        self._next_look: dict[str, float] = {}
        # path -> wall-clock time before which a candidate refused as held, or
        # whose delete failed, is not walked or tried again (either path).
        self._deferred: dict[str, float] = {}
        # True when the last pass stopped because a process look failed.
        self.last_unchecked = False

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

    def run_pass(self, live_ids: Callable[[], Iterable[str]],
                 idle_seconds: float = IDLE_SECONDS,
                 recent_owners: Iterable = ()
                 ) -> list[tuple[str, str, int]]:
        """One sweep. Answers ``(path, why, bytes)`` for each removal.

        `idle_seconds` is the quiet a folder no session owns must show; the
        timer's call leaves it at `IDLE_SECONDS`, a person's press passes
        `SETTLE_SECONDS` (`docs/session-state-contract.md`, *On a person's
        press*). Below `IDLE_SECONDS` the pass leaves `_next_look` and
        `_deferred` alone, read or written: they memoise the 12-hour answer.
        `recent_owners` is ``(sid, pid, provider)`` for sessions Dark Army
        forgot without a real end; one whose process is still its harness is
        owned, whatever `live_ids` says; so is one `running` lists."""
        self.last_unchecked = False
        if self.roots is None or self._stop.is_set():
            return []
        recent_owners = tuple(recent_owners or ())
        with self._lock:
            entries = list(self._pending)
            self._pending.clear()
        now_mono = self._mono()
        entries = [e for e in entries if now_mono - e.at <= PENDING_MAX_SECONDS]
        keep: list[_Ended] = []
        try:
            removed = self._pass(entries, keep, live_ids, idle_seconds,
                                 recent_owners)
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

    def _alive_recent(self, recent_owners: Iterable) -> frozenset:
        """The sids among `recent_owners` whose recorded process is still its
        harness — guard 5 extended to a session that was forgotten without a
        real end. Unknown is alive."""
        out: set[str] = set()
        for item in recent_owners or ():
            try:
                sid, pid, provider = item
            except (TypeError, ValueError):
                continue
            if (not isinstance(sid, str) or not isinstance(pid, int)
                    or isinstance(pid, bool) or pid <= 0):
                continue
            try:
                alive = bool(self._owner_alive(pid, provider or None))
            except Exception:
                alive = True
            if alive:
                out.add(sid)
        return frozenset(out)

    def _owners(self, recent_owners: tuple
                ) -> tuple[frozenset, frozenset, str]:
        """The sids that are running whatever `live_ids` says (recent
        tombstones and every account's own list, read afresh), those among
        them an account's list shows alive, and why that list may be short
        ("" when it is complete)."""
        try:
            reading = self._running()
            listed = [(e.session_id, e.pid, "claude") for e in reading.entries]
            problem = "" if reading.complete else (reading.reason or "unknown")
        except Exception:
            logger.debug("Scratch: running sessions unavailable", exc_info=True)
            listed, problem = [], "the lists could not be read"
        running = self._alive_recent(listed)
        # A running session no folder or transcript can be matched to.
        if not problem and not all(_SID.match(sid) for sid in running):
            problem = "an entry had no usable id or pid"
        return running | self._alive_recent(recent_owners), running, problem

    def _look(self, press: bool) -> tuple[Optional[frozenset], frozenset]:
        """The process scan and, on a press, the running sessions no list
        shows. A failure of either answers ``(None, frozenset())``."""
        try:
            held = self._held()
            extra = self._unlisted() if press else frozenset()
        except Exception:
            logger.warning("Scratch: the process look failed", exc_info=True)
            return None, frozenset()
        if held is None or extra is None:
            return None, frozenset()
        return held, extra

    def _verdict(self, folder, live: frozenset, held: Optional[frozenset],
                 s: Survey, cutoff: float, sid: str = "",
                 protected: frozenset = frozenset(),
                 problem: str = "",
                 listed: frozenset = frozenset()) -> Optional[str]:
        """The one decision on one folder, for the pass and the report alike:
        None means it may go, otherwise the reason it stays. Every condition
        lives here and nowhere else. `held` is the process scan (None: it
        failed, so everything stays). The pass first asks with ``frozenset()``
        while it collects, then asks again at removal with a real scan: the
        timer's one for the pass, a press's one per folder."""
        if (sid and sid in live) or self._owned_by_live(Path(folder), live):
            return "live_owner"
        real = os.path.realpath(folder)
        if real in protected:
            return "owner_alive"
        # Whether or not an ended session named it (`sid`), it may be a
        # running session's too: one a short list or search does not show,
        if problem:
            return "lists_unreadable"
        # or one whose record was not found.
        if _is_numbered(folder, self.roots) and self._unplaced(live, listed):
            return "unplaced_owner"
        if s.forbidden:
            return "forbidden"
        if not _target_ok(folder, self.roots):
            return "bad_target"
        if not (s.complete and s.newest <= cutoff):
            return "recent"
        if held is None or any(_contains(real, h) for h in held):
            return "held"
        return None

    def _protected(self, entries: list[_Ended], live: frozenset,
                   index: Optional[TranscriptIndex] = None
                   ) -> tuple[frozenset, str]:
        """Real paths of the folders of ended sessions whose own process is
        still its harness, named by any of its records: guard 5 holds for the
        folder at any quiet, so the orphan step never takes one at 5 minutes.
        And why the search may be short ("" when it is complete)."""
        out: set[str] = set()
        alive = [e for e in entries if e.sid not in live and self._alive(e)]
        if not alive:
            return frozenset(), ""
        found, problem = self._find([e.sid for e in alive], index)
        for e in alive:
            out.update(os.path.realpath(f) for f in self._ended_folders(e))
            for path in found.get(e.sid, ()):
                value, _ = scratch_from_transcript(path)
                owned = owned_folder(value, e.sid, self.roots) if value else None
                if owned is not None:
                    out.add(os.path.realpath(owned))
        return frozenset(out), problem

    def _pass(self, entries: list[_Ended], keep: list[_Ended],
              live_ids, idle_seconds: float = IDLE_SECONDS,
              recent_owners: tuple = ()
              ) -> list[tuple[str, str, int]]:
        roots = self.roots
        press = idle_seconds < IDLE_SECONDS
        try:
            live = frozenset(live_ids())
            alive_recent, listed, problem = self._owners(recent_owners)
            live |= alive_recent
        except Exception:
            logger.debug("Scratch: live ids unavailable; nothing removed", exc_info=True)
            keep.extend(entries)
            return []
        # One per pass: each folder is listed once, and the searches before
        # each delete look again only at what moved.
        index = TranscriptIndex()
        search_problem = self._refresh_memo(live, index=index)
        now = self._clock()
        settle_cutoff = now - SETTLE_SECONDS
        idle_cutoff = now - idle_seconds
        candidates: list[_Candidate] = []
        seen: set[str] = set()
        waiting: dict[str, list[Path]] = {}
        protected, protected_problem = self._protected(entries, live, index)
        problem = problem or search_problem or protected_problem
        self._log_lists(problem, press)

        # Ended sessions first.
        for e in entries:
            if e.sid in live:
                if e.sid in alive_recent:
                    keep.append(e)          # forgotten, not ended: stays queued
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
                if not press and now < self._deferred.get(key, 0.0):
                    continue
                s = survey(folder, settle_cutoff, self._stop)
                reason = self._verdict(folder, live, frozenset(), s,
                                       settle_cutoff, e.sid, protected,
                                       problem, listed)
                if reason == "forbidden":
                    # Logged once and let go: the idle sweep logs it at most
                    # every 12 hours after this.
                    logger.info("Scratch: skipped %s (holds a git worktree or "
                                "a .worktrees folder)", folder)
                    waiting[e.sid].remove(folder)
                elif reason == "bad_target":
                    if not press:
                        self._deferred[key] = now + DEFER_SECONDS
                elif reason is None:
                    seen.add(key)
                    candidates.append(_Candidate(folder, "session ended", s.size,
                                                 e.sid, s, settle_cutoff))

        # Orphans: the whitelisted shapes no live session owns, quiet for
        # `idle_seconds` (12 hours on the timer).
        found = orphan_candidates(roots)
        found_keys = {str(p) for p in found}
        for memo in (self._next_look, self._deferred):
            for key in [k for k in memo if k not in found_keys]:
                del memo[key]
        unplaced = self._unplaced(live, listed)
        held_back = 0
        for folder in found:
            key = str(folder)
            if problem or key in seen or self._owned_by_live(folder, live):
                continue
            # Asked before the walk, and no memo set: it goes on the first
            # pass after the session is placed or ends.
            if unplaced and _is_numbered(folder, roots):
                held_back += 1
                continue
            if not press and now < max(self._next_look.get(key, 0.0),
                                       self._deferred.get(key, 0.0)):
                continue
            if self._stop.is_set():
                break
            s = survey(folder, idle_cutoff, self._stop)
            reason = self._verdict(folder, live, frozenset(), s, idle_cutoff,
                                   "", protected, problem, listed)
            if reason == "forbidden":
                logger.info("Scratch: skipped %s (holds a git worktree or "
                            "a .worktrees folder)", folder)
                if not press:
                    self._next_look[key] = now + IDLE_SECONDS
                continue
            if reason is None:
                seen.add(key)
                candidates.append(_Candidate(
                    folder, "idle 12h" if not press else "idle %d min" % (idle_seconds // 60),
                    s.size, "", s, idle_cutoff))
            elif not press and s.newest > idle_cutoff:
                self._next_look[key] = s.newest + IDLE_SECONDS

        self._log_held_back(held_back, unplaced, press)

        removed: list[tuple[str, str, int]] = []
        # The timer takes one scan for the whole pass; a press looks again
        # just before each delete.
        held: Optional[frozenset] = frozenset()
        extra: frozenset = frozenset()
        if candidates and not press:
            held, extra = self._look(press)
            if held is None:
                self.last_unchecked = True
                candidates = []
        if candidates:
            for c in candidates:
                if self._stop.is_set():
                    break
                walk = c.survey
                if press:
                    walk = survey(c.path, c.cutoff, self._stop)
                    held, extra = self._look(press)
                    if held is None:
                        self.last_unchecked = True
                        break
                try:
                    now_live = frozenset(live_ids())
                    running, now_listed, now_problem = self._owners(
                        recent_owners)
                    now_live |= running | alive_recent | extra
                    now_listed |= listed | extra
                except Exception:
                    logger.info("Scratch: kept %s (live sessions unknown)", c.path)
                    continue
                search_problem = self._refresh_memo(now_live, only_new=True,
                                                    index=index)
                now_problem = now_problem or search_problem
                if now_problem and not problem:
                    problem = now_problem
                    self._log_lists(problem, press)
                reason = self._verdict(c.path, now_live, held, walk,
                                       c.cutoff, c.sid, protected,
                                       now_problem, now_listed)
                if reason == "held":
                    if not press:
                        self._deferred[str(c.path)] = now + DEFER_SECONDS
                    continue
                if reason is not None:
                    continue
                freed = remove(c.path, roots, self._stop,
                               walk.size if press else c.size)
                if os.path.lexists(c.path):
                    # Failed (or stopped): logged by `remove`, once per deferral.
                    if not press:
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

    def _log_lists(self, problem: str, press: bool) -> None:
        """One line for a pass whose running-session lists or transcript
        search are incomplete: on
        a press always, on the timer only when the reason changes."""
        if not press:
            if problem == self._lists_logged:
                return
            self._lists_logged = problem
        if problem:
            logger.info("Scratch: kept every folder: a running-session list or "
                        "transcript folder is incomplete (%s)", problem)

    def _log_held_back(self, count: int, unplaced: frozenset,
                       press: bool) -> None:
        """One line for a pass that held numbered folders back: on a press
        always, on the timer only when the unplaced sessions change."""
        ids = unplaced if count else frozenset()
        if not press:
            if ids == self._held_logged:
                return
            self._held_logged = ids
        if ids:
            logger.info("Scratch: kept %d numbered folder(s): no scratchpad "
                        "record yet for live session(s) %s", count,
                        ", ".join(sorted(sid[:8] for sid in ids)))

    # -- the report -------------------------------------------------------

    def report(self, live_ids: Callable[[], Iterable[str]],
               recent_owners: Iterable = ()) -> SpaceReport:
        """How much the scratch folders take and how much a press would free
        now: the pass's own enumeration, survey (whole trees) and `_verdict`,
        at `SETTLE_SECONDS`. Removes nothing and does not drain the pending
        queue; asks `live_ids` once and looks at the processes once. Raises what
        `live_ids` raises (the caller answers "unavailable")."""
        if self.roots is None:
            return SpaceReport(available=False, measured_at=self._clock())
        live = frozenset(live_ids())
        alive_recent, listed, problem = self._owners(
            tuple(recent_owners or ()))
        live |= alive_recent
        held, extra = self._look(True)
        live |= extra
        listed |= extra
        index = TranscriptIndex()                 # this report's alone
        search_problem = self._refresh_memo(live, index=index)
        now = self._clock()
        cutoff = now - SETTLE_SECONDS
        now_mono = self._mono()
        entries = [e for e in self.pending() if now_mono - e.at <= PENDING_MAX_SECONDS]
        protected, protected_problem = self._protected(entries, live, index)
        problem = problem or search_problem or protected_problem

        # key -> (folder, ended sid); the ended sessions' folders first.
        items: dict[str, tuple[Path, str]] = {}
        for e in entries:
            if e.sid in live or self._alive(e):
                continue
            for folder in self._ended_folders(e):
                items.setdefault(str(folder), (folder, e.sid))
        for folder in orphan_candidates(self.roots):
            items.setdefault(str(folder), (folder, ""))

        kept_bytes = freeable_bytes = kept_count = freeable_count = 0
        complete = True
        for folder, sid in items.values():
            if self._stop.is_set():
                complete = False
                break
            s = survey(folder, cutoff, self._stop, measure=True)
            if not s.complete:
                complete = False
            if self._verdict(folder, live, held, s, cutoff, sid, protected,
                             problem, listed) is None:
                freeable_bytes += s.size
                freeable_count += 1
            else:
                kept_bytes += s.size
                kept_count += 1
        return SpaceReport(
            available=True, measured_at=now,
            total_bytes=kept_bytes + freeable_bytes,
            kept_bytes=kept_bytes, kept_count=kept_count,
            freeable_bytes=freeable_bytes, freeable_count=freeable_count,
            processes_checked=held is not None, complete=complete)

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

    def _resolved_records(self, sids, index=None) -> tuple[dict, bool]:
        """`records` for a sweeper built with `resolve` alone."""
        found = {sid: self._safe_resolve(sid) for sid in sids}
        return {sid: (path,) for sid, path in found.items() if path}, True

    def _find(self, sids, index: Optional[TranscriptIndex] = None
              ) -> tuple[dict, str]:
        """Every transcript of `sids`, and why some may be missing ("" when
        the search is complete)."""
        try:
            found, complete = self._records(tuple(sids), index)
        except Exception:
            logger.debug("Scratch: transcript search failed", exc_info=True)
            return {}, "the transcripts could not be searched"
        return found, "" if complete else "a transcript folder could not be listed"

    def _refresh_memo(self, live: frozenset, only_new: bool = False,
                      index: Optional[TranscriptIndex] = None) -> str:
        """Search again for every live session's transcripts and read what
        they name; answers why the search may be short. With `only_new` (before
        a delete) a record read short is not read on."""
        sids = [s for s in live if isinstance(s, str) and _SID.match(s)]
        found, problem = self._find(sids, index)
        for sid in sids:
            claims = self._scratch_by_sid.get(sid, {})
            paths = found.get(sid, ())
            for path in paths:
                if path not in claims:
                    claims[path] = _Claim(path)
                elif only_new and not claims[path].complete:
                    continue
                self._read_record(sid, claims[path])
            # Known before and not found now: still a record while the file
            # is there, and its folder stays the session's either way.
            for path, claim in claims.items():
                if path in paths or (only_new and not claim.complete):
                    continue
                self._read_record(sid, claim)
            if claims:
                self._scratch_by_sid[sid] = claims
        return problem

    def _read_record(self, sid: str, claim: _Claim) -> None:
        value, claim.offset, claim.complete = _read_claim(claim.transcript,
                                                          claim.offset)
        try:
            os.stat(claim.transcript)
            claim.gone = False
        except FileNotFoundError:
            claim.gone = True
        except (OSError, ValueError):
            claim.gone = False
        if value:
            owned = owned_folder(value, sid, self.roots)
            claim.folder = owned or claim.folder
            claim.named = _usable(value, owned, self.roots)

    def _unplaced(self, live: frozenset,
                  listed: frozenset = frozenset()) -> frozenset:
        """The live sessions that may own a numbered folder nothing names yet:
        each needs a record (every id in `listed` does) and is not *placed*.
        Placed: it has a record and every one of them was read to the end and
        either names a usable scratchpad, or names none while the session's
        older-layout scratchpad exists."""
        out: set[str] = set()
        for sid in live:
            if not isinstance(sid, str) or not _SID.match(sid):
                continue
            # An account's list shows a live process, whatever a roster row
            # without a pid says.
            try:
                needs = sid in listed or bool(self._needs_record(sid))
            except Exception:
                needs = True
            if not needs:
                continue
            records = [c for c in self._scratch_by_sid.get(sid, {}).values()
                       if not c.gone]
            if not records or not all(self._placed(sid, c) for c in records):
                out.add(sid)
        return frozenset(out)

    def _placed(self, sid: str, claim: _Claim) -> bool:
        if not claim.complete:
            return False
        if claim.named is None:
            return _has_scratchpad(sid, self.roots)
        return claim.named

    def _prune_memo(self, live: frozenset, keep: list[_Ended]) -> None:
        wanted = set(live) | {e.sid for e in keep}
        for sid in [s for s in self._scratch_by_sid if s not in wanted]:
            del self._scratch_by_sid[sid]

    def _owned_by_live(self, folder: Path, live: frozenset) -> bool:
        """A live session's own per-session folder, or a scratchpad any of a
        live session's transcripts names."""
        if folder.name in live:
            return True
        real = os.path.realpath(folder)
        for sid in live:
            for claim in self._scratch_by_sid.get(sid, {}).values():
                if (claim.folder is not None
                        and os.path.realpath(claim.folder) == real):
                    return True
        return False
