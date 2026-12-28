"""Launch at login: Dark Army's per-user LaunchAgent.

The login item is one plist under `~/Library/LaunchAgents`. An installed app's
item opens the app bundle (`/usr/bin/open`): the bundle's own interpreter finds
no module when launchd runs it bare, so `-m` there always exited 1. A source
run's item runs the module from `host/`. Every `launchctl` call goes through the
module's own `subprocess`, so a test stands in for all of them at once.

**Writing never loads.** The job is `RunAtLoad` and the app writing it is
running, so a `bootstrap` would start a second copy, which takes over from the
first. The item takes effect at the next login.
"""

import logging
import os
import plistlib
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple, Optional

from . import dev_build

logger = logging.getLogger("dark-army.launchd")

PLIST_LABEL = "com.dark-army.menubar"
#: The app's own bundle id (`setup.py`). Named in the installed app's item so
#: that System Settings can show it as Dark Army and not as `open`.
BUNDLE_ID = "com.bob-companion.menubar"
PLIST_PATH = Path.home().joinpath("Library", "LaunchAgents", PLIST_LABEL + ".plist")


def _launchctl(verb: str, plist: Path):
    """`launchctl <verb> gui/<uid> <plist>`, output captured, never raised on."""
    return subprocess.run(["launchctl", verb, f"gui/{os.getuid()}", str(plist)],
                          capture_output=True)


def _job_pid(label: str):
    """The pid launchd says is running `label`, or None when it says none or
    cannot be read. `launchctl print` is the one place that names it."""
    try:
        proc = subprocess.run(
            ["launchctl", "print", f"gui/{os.getuid()}/{label}"],
            capture_output=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if getattr(proc, "returncode", 1) != 0:
        return None
    out = proc.stdout or b""
    if isinstance(out, bytes):
        out = out.decode("utf-8", "replace")
    for line in out.splitlines():
        key, _, value = line.strip().partition("=")
        if key.strip() == "pid":
            try:
                return int(value.strip())
            except ValueError:
                return None
    return None


def is_enabled() -> bool:
    """True while our login item's plist is on disk (loaded or not)."""
    return PLIST_PATH.exists()


class EnableResult(NamedTuple):
    """What `enable()` actually did. `written` is the plist on disk; `deferred`
    is an app outside Applications (a disk image, Downloads, a translocated
    copy), whose path is not recorded until it has been moved. `detail` is one
    safe sentence."""

    written: bool
    detail: str
    deferred: bool = False


#: What a source run's login item runs after the interpreter.
SOURCE_ARGUMENTS_TAIL = ("-m", "dark_army_menubar.app")

#: The folder a source run's item starts in: `host/`, where the module is.
SOURCE_DIRECTORY = Path(__file__).resolve().parent.parent

#: The panel's launch line draws a `changed` detail naming the next login
#: verbatim (`FirstRunChecklist.launchLine`), so it never reads "enabled".
SET_UP_DETAIL = "login item set up, starts at your next login"
REPAIRED_DETAIL = "login item updated, starts at your next login"
MOVE_FIRST_DETAIL = "move Dark Army to Applications first"


def in_applications(bundle: Path) -> bool:
    """Under `/Applications` or `~/Applications`: a place that stays."""
    homes = (Path("/Applications"), Path.home() / "Applications")
    return any(home in bundle.parents for home in homes)


def _job() -> Optional[dict]:
    """What the login item should run, or None where no path may be recorded:
    an app outside Applications (a disk image above all) may be gone at the
    next login, and an item already there is then left alone. `open` brings a copy
    already running forward and never starts a second; `-g` keeps it in the
    background."""
    bundle = dev_build.bundle_path() if dev_build.is_frozen() else None
    if bundle is None:
        return {"ProgramArguments": [sys.executable, *SOURCE_ARGUMENTS_TAIL],
                "WorkingDirectory": str(SOURCE_DIRECTORY)}
    if not in_applications(bundle):
        return None
    return {"ProgramArguments": ["/usr/bin/open", "-g", "-a", str(bundle)],
            "AssociatedBundleIdentifiers": [BUNDLE_ID]}


def _write_plist(job: dict) -> None:
    """The login item's plist, loaded by nobody."""
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    plist = {"Label": PLIST_LABEL, **job, "RunAtLoad": True, "KeepAlive": False}
    PLIST_PATH.write_bytes(plistlib.dumps(plist))


def _pending_path() -> Path:
    """Left when launch at login was wanted and could not be recorded."""
    return PLIST_PATH.with_suffix(".pending")


def is_pending() -> bool:
    return _pending_path().exists()


def enable() -> EnableResult:
    """Write the login item. Never loads it (the module's note)."""
    job = _job()
    if job is None:
        _pending_path().parent.mkdir(parents=True, exist_ok=True)
        _pending_path().touch()
        return EnableResult(False, MOVE_FIRST_DETAIL, deferred=True)
    _write_plist(job)
    _pending_path().unlink(missing_ok=True)
    return EnableResult(True, SET_UP_DETAIL)


def repair_stale_login_item() -> EnableResult:
    """Rewrite a login item that would start something else.

    Called from the first launch after an app move, a package rename or the
    move to `open`. **Never `launchctl enable` and never `bootstrap`, and the
    label stays**: an item the person switched off is remembered by macOS
    against it, and rewriting the plist is not switching it on. The old job is booted out — unless its running pid is this
    process, which a bootout would end — and the new plist is written."""
    job = _job()
    if job is None:
        return EnableResult(False, MOVE_FIRST_DETAIL, deferred=True)
    if _job_pid(PLIST_LABEL) != os.getpid():
        _launchctl("bootout", PLIST_PATH)
    else:
        logger.info("Not booting out %s: it is this process", PLIST_LABEL)
    _write_plist(job)
    return EnableResult(True, REPAIRED_DETAIL)


def _recorded_job() -> Optional[dict]:
    """Our plist as it stands, or None when there is no plist, it cannot be
    read, or it names nothing to run."""
    try:
        recorded = plistlib.loads(PLIST_PATH.read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    if not isinstance(recorded, dict) or not recorded.get("ProgramArguments"):
        return None
    return recorded


def is_stale() -> bool:
    """True when the login item would start something other than what this
    app would write now. No plist is never stale, and neither is one a copy
    that may record nothing is looking at."""
    recorded = _recorded_job()
    job = _job()
    if recorded is None or job is None:
        return False
    return any(recorded.get(key) != job.get(key)
               for key in ("ProgramArguments", "WorkingDirectory",
                           "AssociatedBundleIdentifiers"))


def disable() -> None:
    """Unload the login item and delete its plist; nothing to do without one."""
    _pending_path().unlink(missing_ok=True)
    if PLIST_PATH.exists():
        _launchctl("bootout", PLIST_PATH)
        PLIST_PATH.unlink(missing_ok=True)
