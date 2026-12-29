# host/dark_army_daemon/backups.py
"""The board's daily copy, and the one safe way to put a copy back.

``board.db`` is the only state under ``~/.dark-army`` whose truth cannot be
rebuilt from the machine: every card, knowledge note, run ledger and outcome
record lives in it. Once per local calendar day the daemon's keeper
(``BobDaemon._backup_keeper``, on its own one-worker executor) calls
``take_daily``, which writes a checked, compressed copy into
``paths.BACKUPS_DIR/<YYYY-MM-DD>/`` beside a copy of ``preferences.json``,
and ``prune`` keeps the newest ``BACKUP_KEEP_DAYS``. ``restore`` puts a day
back, only while Dark Army is closed. The contract, and the restore procedure
a person follows, is ``docs/backups.md``.

Rules this module keeps (each one is a test in ``tests/test_backups.py``):

- **Pure over paths.** Every function takes its paths as arguments, with the
  defaults read from ``paths`` at call time; it imports nothing from the
  daemon, so a test or the CLI drives it without one. Importing the module
  touches no disk.
- **The copy's own connection, read-only.** ``VACUUM INTO`` runs on a short
  ``file:…?mode=ro`` URI connection, never on ``BoardStore``'s, so the store's
  lock is never held across a multi-second copy, and WAL gives the reader a
  consistent snapshot while writers carry on. Not the query-only pragma:
  ``VACUUM INTO`` fails under it and leaves an empty file behind. Being
  read-only it writes no WAL, so ``board.WAL_SIZE_LIMIT_BYTES`` does not
  apply; a read-write opener here would need that pragma.
- **Private from the first byte.** Every folder is 0700 and every file 0600,
  created that way (``O_EXCL``) rather than narrowed afterwards; never
  ``os.umask``, which is process-wide in a threaded daemon.
- **A copy is checked before it is kept**, and a failed one leaves nothing
  behind and prunes nothing.
- **Deletions are whitelisted, never sanitised**: a direct child of the
  backups folder whose name matches one of the three shapes below, not a
  symlink, re-checked at the moment it is removed.
- **A restore holds the daemon's own lock across the whole swap**, so a Dark
  Army launch during a restore refuses to start and never opens the board.
  It keeps the old ``board.db`` (a hard link), moves ``board.db-wal`` /
  ``-shm`` aside **before** the board changes, then renames the checked copy
  into place in one step: a stale WAL beside a restored file would be
  replayed onto it.
- **Two takers never share a day.** ``take_daily`` and ``prune`` hold
  ``TAKE_LOCK`` inside the backups folder, non-blocking; a second taker
  (the ``backup`` command beside the keeper) changes nothing.
- **A restore never brings back a consent switch** (``CONSENT_PREFERENCE_KEYS``):
  with ``--preferences`` those keys keep their live values.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import sys
import time
from pathlib import Path
from typing import NamedTuple, Optional
from urllib.parse import quote

from filelock import FileLock, Timeout as FileLockTimeout

from . import paths

logger = logging.getLogger("dark-army")

#: Complete daily copies kept; the oldest past this are pruned.
BACKUP_KEEP_DAYS = 7
#: The folders a restore moved the replaced files into, newest kept.
BEFORE_RESTORE_KEEP = 2
#: A ``<day>.partial`` folder older than this was left by a quit mid-copy.
STALE_PARTIAL_SECONDS = 3600

#: The three names that may ever be deleted from the backups folder.
DAY_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PARTIAL_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}\.partial$")
BEFORE_RESTORE_NAME = re.compile(r"^before-restore-\d{8}T\d{6}$")

BOARD_GZ = "board.db.gz"
PREFS_COPY = "preferences.json"
MANIFEST = "manifest.json"
#: Held across a take and a prune, so the daemon's keeper and the `backup`
#: command never work on the same day's folders at once. A file, so neither
#: `prune` nor `list_backups` (folders of the three shapes only) sees it.
TAKE_LOCK = ".take.lock"
RESTORING_NAME = "board.db.restoring"
#: The live store's two sidecars, moved aside by a restore before the board
#: changes: a WAL beside a different board would be replayed onto it.
_SIDECARS = ("-wal", "-shm")

#: Preference keys a restore never takes from a copy. Each one is a consent
#: switch (which doors are open to the phone and the relay, whether Dark
#: Army may type into or start sessions), and the person's current answer
#: outranks a day-old one. Named as in `dark_army_menubar/preferences.py`'s
#: `DEFAULTS`; `test_backups.py` pins that every name is there.
CONSENT_PREFERENCE_KEYS = ("lan_access", "remote_access", "relay_ws",
                           "phone_push", "channel_enabled", "typed_reply",
                           "board_dispatch", "account_early_move_enabled")

RESTORE_WHILE_RUNNING_REFUSAL = (
    "Dark Army is running. Quit it first (the panel's Quit, or the kill "
    "switch), then run this again.")

_CHUNK = 1 << 20
#: SQLite virtual-machine steps between two looks at the stop flag.
_PROGRESS_STEPS = 10_000

TAKEN, EXISTS, SKIPPED, FAILED, STOPPED = (
    "taken", "exists", "skipped", "failed", "stopped")


class _Stopped(Exception):
    """The daemon is quitting; the partial copy is abandoned."""


class RestoreOutcome(NamedTuple):
    ok: bool
    message: str
    #: Where the replaced files went (`before-restore-*`), on success only.
    aside: Optional[Path] = None


# ── small helpers ──────────────────────────────────────────────────────────


def today_local() -> str:
    """The local calendar day, the unit of "once a day"."""
    return time.strftime("%Y-%m-%d")


def _ro_uri(path: Path) -> str:
    return f"file:{quote(str(path))}?mode=ro"


def _quick_check(conn: sqlite3.Connection) -> str:
    """`PRAGMA quick_check`'s first row. A seam: the failure path is tested
    by replacing it."""
    row = conn.execute("PRAGMA quick_check").fetchone()
    return str(row[0]) if row else ""


def _schema_version(conn: sqlite3.Connection) -> Optional[int]:
    try:
        row = conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'version'").fetchone()
    except sqlite3.DatabaseError:
        return None
    if row is None:
        return None
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return None


def _check_copy(path: Path) -> tuple[bool, Optional[int], str]:
    """Open `path` read-only and require `quick_check == ok` and a
    `schema_meta` version row. `(ok, version, reason)`."""
    conn = sqlite3.connect(_ro_uri(path), uri=True)
    try:
        verdict = _quick_check(conn)
        if verdict != "ok":
            return False, None, f"quick_check said {verdict!r}"
        version = _schema_version(conn)
        if version is None:
            return False, None, "no schema_meta version row"
        return True, version, ""
    finally:
        conn.close()


def _private_dir(path: Path) -> None:
    """Make `path` a 0700 folder, refusing a symlink in its place."""
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        raise OSError(f"{path} is not a plain folder")
    if st.st_mode & 0o777 != 0o700:
        os.chmod(path, 0o700)


def _create_private(path: Path) -> int:
    """A new 0600 file, failing if anything already has the name."""
    return os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _remove_child(backups_dir: Path, name: str, shape: re.Pattern) -> bool:
    """Delete one direct child of `backups_dir`, re-checking at the moment of
    deletion that its name has `shape` and it is a real folder, not a link."""
    if "/" in name or not shape.fullmatch(name):
        return False
    target = backups_dir / name
    try:
        st = os.lstat(target)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        return False
    shutil.rmtree(target)
    return True


# ── taking the copy ────────────────────────────────────────────────────────


def take_daily(*, board_path: Optional[Path] = None,
               prefs_path: Optional[Path] = None,
               backups_dir: Optional[Path] = None,
               today: Optional[str] = None,
               stop=None) -> str:
    """Take today's copy unless one exists. Never raises.

    Returns `"taken"`, `"exists"` (today already has a complete copy),
    `"skipped"` (no board, not enough free disk, or another copy being
    taken right now: the take lock was held, and nothing was touched),
    `"failed"` (logged once with the day and the reason; no `.partial` left
    behind) or `"stopped"` (`stop`, a `threading.Event`, was set mid-copy by
    a quit).
    """
    board_path = Path(board_path or paths.BOARD_PATH)
    prefs_path = Path(prefs_path or paths.PREFS_PATH)
    backups_dir = Path(backups_dir or paths.BACKUPS_DIR)
    day = today or today_local()
    if not DAY_NAME.fullmatch(day):
        logger.warning("board backup: %r is not a day; nothing taken", day)
        return FAILED
    day_dir = backups_dir / day
    if (day_dir / MANIFEST).exists():
        return EXISTS
    if not board_path.exists():
        logger.warning("board backup for %s skipped: %s does not exist",
                       day, board_path)
        return SKIPPED
    partial = backups_dir / f"{day}.partial"
    # Only the holder of the take lock may touch `<day>.partial` or `<day>`:
    # a second taker (the `backup` command beside the keeper) changes nothing.
    taker = None
    try:
        live = board_path.stat().st_size
        wal = Path(f"{board_path}-wal")
        if wal.exists():
            live += wal.stat().st_size
        free = shutil.disk_usage(backups_dir.parent).free
        if free < 2 * live:
            logger.warning(
                "board backup for %s skipped: %d MB free, %d MB needed",
                day, free >> 20, (2 * live) >> 20)
            return SKIPPED
        _private_dir(backups_dir)
        taker = _take_lock(backups_dir)
        if taker is None:
            logger.info("board backup for %s skipped: another copy is being "
                        "taken", day)
            return SKIPPED
        if (day_dir / MANIFEST).exists():
            return EXISTS
        # A quit mid-copy leaves this; nothing in it was ever kept.
        _remove_child(backups_dir, partial.name, PARTIAL_NAME)
        _private_dir(partial)
        _copy_into(board_path, prefs_path, partial, stop)
        if (day_dir / MANIFEST).exists():
            # Never replace a kept copy, whoever wrote it.
            _discard(backups_dir, partial)
            return EXISTS
        # A folder under today's name with no manifest is not a copy.
        _remove_child(backups_dir, day, DAY_NAME)
        os.replace(partial, day_dir)
        _fsync_dir(backups_dir)
    except _Stopped:
        _discard(backups_dir, partial)
        logger.info("board backup for %s stopped by a quit", day)
        return STOPPED
    except Exception as exc:
        if taker is not None:
            _discard(backups_dir, partial)
        logger.warning("board backup for %s failed: %s", day, exc)
        return FAILED
    finally:
        if taker is not None:
            taker.release()
    logger.info("board backup taken for %s", day)
    return TAKEN


def _take_lock(backups_dir: Path) -> Optional[FileLock]:
    """The take lock, held, or None when somebody else holds it. Never waits."""
    lock = FileLock(str(backups_dir / TAKE_LOCK), mode=0o600)
    try:
        lock.acquire(blocking=False)
    except FileLockTimeout:
        return None
    return lock


def _discard(backups_dir: Path, partial: Path) -> None:
    try:
        _remove_child(backups_dir, partial.name, PARTIAL_NAME)
    except OSError:
        logger.warning("board backup: could not remove %s", partial)


def _copy_into(board_path: Path, prefs_path: Path, partial: Path, stop) -> None:
    """Fill `partial` with board.db.gz, preferences.json and manifest.json.
    Raises on any failure; `take_daily` cleans up."""
    def stopping() -> bool:
        return stop is not None and stop.is_set()

    copy = partial / "board.db"
    # Created 0600 and empty before SQLite sees it: `VACUUM INTO` accepts an
    # empty file and would otherwise create a 0644 one.
    os.close(_create_private(copy))
    src = sqlite3.connect(_ro_uri(board_path), uri=True)
    try:
        src.execute("PRAGMA busy_timeout = 5000")
        src.set_progress_handler(lambda: 1 if stopping() else 0,
                                 _PROGRESS_STEPS)
        try:
            src.execute("VACUUM INTO ?", (str(copy),))
        except sqlite3.OperationalError:
            if stopping():
                raise _Stopped()
            raise
    finally:
        src.close()
    os.chmod(copy, 0o600)
    if stopping():
        raise _Stopped()

    ok, version, reason = _check_copy(copy)
    if not ok:
        raise ValueError(f"the copy failed its check ({reason})")
    board_bytes = copy.stat().st_size

    gz_path = partial / BOARD_GZ
    with os.fdopen(_create_private(gz_path), "wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=1,
                           filename="board.db") as gz, open(copy, "rb") as f:
            for chunk in iter(lambda: f.read(_CHUNK), b""):
                if stopping():
                    raise _Stopped()
                gz.write(chunk)
        raw.flush()
        os.fsync(raw.fileno())
    copy.unlink()

    has_prefs = prefs_path.is_file()
    if has_prefs:
        data = prefs_path.read_bytes()
        with os.fdopen(_create_private(partial / PREFS_COPY), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())

    paths.atomic_write_json(partial / MANIFEST, {
        "taken_at": time.time(),
        "schema_version": version,
        "board_bytes": board_bytes,
        "gz_sha256": _sha256(gz_path),
        "check": "ok",
        "preferences": has_prefs,
    }, mode=0o600, indent=2)
    _fsync_dir(partial)


# ── retention ──────────────────────────────────────────────────────────────


def prune(backups_dir: Optional[Path] = None, keep: int = BACKUP_KEEP_DAYS, *,
          now: Optional[float] = None) -> list:
    """Keep the newest `keep` day folders and `BEFORE_RESTORE_KEEP`
    before-restore folders, and sweep `.partial` folders over an hour old.
    Call only after a `"taken"` copy. Returns the names removed."""
    backups_dir = Path(backups_dir or paths.BACKUPS_DIR)
    now = time.time() if now is None else now
    try:
        st = os.lstat(backups_dir)
    except FileNotFoundError:
        return []
    if not stat.S_ISDIR(st.st_mode):
        return []
    taker = _take_lock(backups_dir)
    if taker is None:
        return []
    try:
        return _prune_locked(backups_dir, keep, now)
    finally:
        taker.release()


def _prune_locked(backups_dir: Path, keep: int, now: float) -> list:
    days, befores, stale = [], [], []
    with os.scandir(backups_dir) as entries:
        for entry in entries:
            if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                continue
            name = entry.name
            if DAY_NAME.fullmatch(name):
                days.append(name)
            elif BEFORE_RESTORE_NAME.fullmatch(name):
                befores.append(name)
            elif PARTIAL_NAME.fullmatch(name):
                age = now - entry.stat(follow_symlinks=False).st_mtime
                if age > STALE_PARTIAL_SECONDS:
                    stale.append(name)
    doomed = ([(n, DAY_NAME) for n in sorted(days, reverse=True)[max(keep, 1):]]
              + [(n, BEFORE_RESTORE_NAME)
                 for n in sorted(befores, reverse=True)[BEFORE_RESTORE_KEEP:]]
              + [(n, PARTIAL_NAME) for n in stale])
    removed = []
    for name, shape in doomed:
        try:
            if _remove_child(backups_dir, name, shape):
                removed.append(name)
        except OSError as exc:
            logger.warning("board backup: could not prune %s: %s", name, exc)
    if removed:
        logger.info("board backups pruned: %s", ", ".join(sorted(removed)))
    return removed


def list_backups(backups_dir: Optional[Path] = None) -> list:
    """Every complete day, newest first: its manifest plus `day`, `path` and
    `gz_bytes`. A `.partial` folder or an unreadable manifest is not a copy."""
    backups_dir = Path(backups_dir or paths.BACKUPS_DIR)
    if not backups_dir.is_dir():
        return []
    found = []
    for child in backups_dir.iterdir():
        if not DAY_NAME.fullmatch(child.name) or child.is_symlink():
            continue
        try:
            manifest = json.loads((child / MANIFEST).read_text("utf-8"))
            gz_bytes = (child / BOARD_GZ).stat().st_size
        except (OSError, ValueError):
            continue
        if not isinstance(manifest, dict):
            continue
        found.append({**manifest, "day": child.name, "path": str(child),
                      "gz_bytes": gz_bytes})
    found.sort(key=lambda m: m["day"], reverse=True)
    return found


# ── putting a copy back ────────────────────────────────────────────────────


def restore(day: str, *, board_path: Optional[Path] = None,
            prefs_path: Optional[Path] = None,
            backups_dir: Optional[Path] = None,
            lock_path: Optional[Path] = None,
            with_preferences: bool = False,
            now: Optional[float] = None) -> RestoreOutcome:
    """Put `day`'s copy back in place of the live board, only while Dark
    Army is closed. Refusals change nothing; the replaced files are moved
    into `before-restore-<stamp>/` so the restore can itself be undone."""
    board_path = Path(board_path or paths.BOARD_PATH)
    prefs_path = Path(prefs_path or paths.PREFS_PATH)
    backups_dir = Path(backups_dir or paths.BACKUPS_DIR)
    lock_path = Path(lock_path or paths.LOCK_PATH)

    if not isinstance(day, str) or not DAY_NAME.fullmatch(day):
        return RestoreOutcome(False, f"{day!r} is not a day (YYYY-MM-DD).")
    day_dir = backups_dir / day
    try:
        st = os.lstat(day_dir)
    except FileNotFoundError:
        return RestoreOutcome(False, f"There is no copy for {day}.")
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        return RestoreOutcome(False, f"The copy for {day} is not a folder.")
    try:
        manifest = json.loads((day_dir / MANIFEST).read_text("utf-8"))
    except (OSError, ValueError):
        return RestoreOutcome(False, f"The copy for {day} has no readable manifest.")
    if not isinstance(manifest, dict) or manifest.get("check") != "ok":
        return RestoreOutcome(False, f"The copy for {day} was never checked.")
    gz_path = day_dir / BOARD_GZ
    try:
        digest = _sha256(gz_path)
    except OSError:
        return RestoreOutcome(False, f"The copy for {day} has no board file.")
    if digest != manifest.get("gz_sha256"):
        return RestoreOutcome(
            False, f"The copy for {day} does not match its manifest; not using it.")
    prefs = None
    if with_preferences:
        if not manifest.get("preferences"):
            return RestoreOutcome(False, f"The copy for {day} holds no settings.")
        try:
            prefs = json.loads((day_dir / PREFS_COPY).read_text("utf-8"))
        except (OSError, ValueError):
            prefs = None
        if not isinstance(prefs, dict):
            return RestoreOutcome(
                False, f"The settings in the copy for {day} cannot be read.")

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(lock_path))
    try:
        lock.acquire(blocking=False)
    except FileLockTimeout:
        return RestoreOutcome(False, RESTORE_WHILE_RUNNING_REFUSAL)
    try:
        return _swap(day, manifest, gz_path, prefs, board_path, prefs_path,
                     backups_dir, now)
    finally:
        lock.release()


def _swap(day, manifest, gz_path, prefs, board_path, prefs_path, backups_dir,
          now) -> RestoreOutcome:
    """The part of `restore` that runs under the daemon lock."""
    from .board import SCHEMA_VERSION

    restoring = board_path.parent / RESTORING_NAME
    notes = []
    try:
        if restoring.exists() or restoring.is_symlink():
            restoring.unlink()
        with os.fdopen(_create_private(restoring), "wb") as out:
            with gzip.open(gz_path, "rb") as gz:
                for chunk in iter(lambda: gz.read(_CHUNK), b""):
                    out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        ok, version, reason = _check_copy(restoring)
        if not ok:
            raise ValueError(f"the copy failed its check ({reason})")
        if version > SCHEMA_VERSION:
            notes.append(
                f"Warning: the copy is schema {version}, newer than this "
                f"build's {SCHEMA_VERSION}; it is read anyway, as an older "
                "build reads a newer board.")
        _private_dir(backups_dir)
        stamp = time.strftime("%Y%m%dT%H%M%S",
                              time.localtime(time.time() if now is None else now))
        aside = backups_dir / f"before-restore-{stamp}"
        aside.mkdir(mode=0o700)
        os.chmod(aside, 0o700)
    except BaseException as exc:
        _unlink_quietly(restoring)
        if not isinstance(exc, Exception):
            raise
        return RestoreOutcome(False, f"Nothing was changed: {exc}")

    kept = []
    if prefs is not None:
        prefs, kept = _keep_live_consent(prefs, _read_prefs(prefs_path))

    # The order is the safety: the live board stays where it is (a hard link
    # puts it in `aside`), its -wal and -shm go aside next, and one atomic
    # rename puts the checked copy in place. Whatever stops the process,
    # there is never a board.db missing, nor a WAL beside a board it does not
    # belong to; `aside` always holds the old trio whole.
    moved = []
    linked = linked_prefs = None
    try:
        if os.path.lexists(board_path):
            os.link(board_path, aside / board_path.name)
            linked = aside / board_path.name
        for suffix in _SIDECARS:
            live = Path(f"{board_path}{suffix}")
            if os.path.lexists(live):
                os.replace(live, aside / live.name)
                moved.append((aside / live.name, live))
        if prefs is not None and prefs_path.is_file():
            linked_prefs = aside / prefs_path.name
            with os.fdopen(_create_private(linked_prefs), "wb") as f:
                f.write(prefs_path.read_bytes())
        os.replace(restoring, board_path)
    except BaseException as exc:
        # Put back whatever was moved before the swap went wrong, then let
        # an interrupt carry on being one.
        for there, here in reversed(moved):
            try:
                os.replace(there, here)
            except OSError:
                logger.warning("restore: could not put %s back", here)
        for extra in (linked, linked_prefs):
            if extra is not None:
                _unlink_quietly(extra)
        _unlink_quietly(restoring)
        try:
            aside.rmdir()
        except OSError:
            pass
        if not isinstance(exc, Exception):
            raise
        return RestoreOutcome(
            False, f"Nothing was changed: {exc}. The live files are where "
                   f"they were (or, if not, in {aside}).")
    if prefs is not None:
        try:
            paths.atomic_write_json(prefs_path, prefs, mode=0o600, indent=2)
        except OSError as exc:
            notes.append(f"The settings could not be written ({exc}); the "
                         f"old ones are in {aside}.")
    _fsync_dir(board_path.parent)
    what = "the board and its settings" if prefs is not None else "the board"
    lines = [f"Put back {what} from {day}. The files it replaced are in {aside}."]
    if kept:
        lines.append(
            "Kept this Mac's current value for " + ", ".join(kept) + " (the "
            "copy's differed): a restore never changes who may reach Dark "
            "Army or what it may do in a session.")
    return RestoreOutcome(True, "\n".join(lines + notes), aside)


def _read_prefs(prefs_path: Path) -> dict:
    """The live preferences, or {} when there are none or they do not parse."""
    try:
        live = json.loads(prefs_path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return live if isinstance(live, dict) else {}


def _keep_live_consent(restored: dict, live: dict) -> tuple[dict, list]:
    """`restored` with every consent key set as it is live (absent live means
    absent, so the default applies). Returns it and the keys that differed."""
    merged = dict(restored)
    kept = []
    for key in CONSENT_PREFERENCE_KEYS:
        if key in restored and (key not in live or live[key] != restored[key]):
            kept.append(key)
        elif key in live and key not in restored:
            kept.append(key)
        if key in live:
            merged[key] = live[key]
        else:
            merged.pop(key, None)
    return merged, kept


def _unlink_quietly(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        logger.warning("restore: could not remove %s", path)


# ── the command line ───────────────────────────────────────────────────────


def _describe(entry: dict) -> str:
    when = entry.get("taken_at")
    taken = (time.strftime("%H:%M", time.localtime(when))
             if isinstance(when, (int, float)) else "--:--")
    checked = "checked" if entry.get("check") == "ok" else "unchecked"
    size = f"{entry.get('gz_bytes', 0) / (1 << 20):.1f} MB"
    prefs = "board + settings" if entry.get("preferences") else "board"
    return f"{entry['day']}  {taken}  {checked}  {size}  {prefs}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m dark_army_daemon.backups",
        description="Dark Army's daily board copies (docs/backups.md).")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list the copies, newest first")
    sub.add_parser("backup",
                   help="take today's copy now (safe while Dark Army runs)")
    put_back = sub.add_parser(
        "restore", help="put a day's copy back (Dark Army must be closed)")
    put_back.add_argument("day", help="the day to put back, YYYY-MM-DD")
    put_back.add_argument("--preferences", action="store_true",
                          help="put that day's settings back as well")
    args = parser.parse_args(argv)

    paths.ensure_state_dir()
    if args.command == "list":
        entries = list_backups()
        if not entries:
            print(f"No copies yet in {paths.BACKUPS_DIR}.")
        for entry in entries:
            print(_describe(entry))
        return 0
    if args.command == "backup":
        result = take_daily()
        if result == TAKEN:
            prune()
        print(f"{today_local()}: {result}")
        return 0 if result in (TAKEN, EXISTS) else 1
    outcome = restore(args.day, with_preferences=args.preferences)
    print(outcome.message, file=sys.stdout if outcome.ok else sys.stderr)
    return 0 if outcome.ok else 1


if __name__ == "__main__":
    logging.basicConfig(format="%(levelname)s: %(message)s", level=logging.INFO)
    sys.exit(main())
