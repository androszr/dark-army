"""What this Mac still lacks before Dark Army can work, in words for a person.

The rows ride the panel context as `settings["setup_rows"]`
(`docs/first-run-checklist.md`, *Setup rows*). Each is looked at again on the
menu bar's 30 s worker, so a row goes away by itself once it is put right.
Nothing here runs `python3`: on a Mac without Apple's command line tools
`/usr/bin/python3` is a stub that opens a dialog.

**Blocking** (`rows`): worker threads only.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from dark_army_daemon import agents_poll, subprocess_env

from . import dev_build, launchd

APPLE_TOOLS = "apple_tools"
CLAUDE_CODE = "claude_code"
APP_LOCATION = "app_location"
DAEMON_PORT = "daemon_port"

OK = "ok"
PROBLEM = "problem"

APPLE_STUB = "/usr/bin/python3"
XCODE_SELECT = "/usr/bin/xcode-select"

#: Where a real Python sits when the app's own PATH does not say.
PYTHON_CANDIDATES = (
    "/opt/homebrew/bin/python3",
    "/usr/local/bin/python3",
    "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
)

_shell_python = subprocess_env.ShellAsk("python3")


def look_again() -> None:
    """A person opened Dark Army: the login shell may be asked once more for
    whatever it has not found."""
    agents_poll.claude_shell.look_again()
    _shell_python.look_again()


def _row(ident: str, problem: str = "", detail: str = "",
         command: str = "") -> dict:
    """One row. `problem` is the title when something is wrong."""
    return {"id": ident, "state": PROBLEM if problem else OK,
            "title": problem, "detail": detail, "command": command}


def _developer_folder() -> bool:
    """Whether `xcode-select` names a folder that is there. Asking opens no
    dialog."""
    try:
        proc = subprocess.run([XCODE_SELECT, "-p"], capture_output=True,
                              timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    folder = proc.stdout.decode("utf-8", "replace").strip()
    return proc.returncode == 0 and os.path.isdir(folder)


def _real_python(path: Optional[str]) -> bool:
    return bool(path) and path != APPLE_STUB and os.access(path, os.X_OK)


def apple_tools_missing() -> bool:
    """True when the only `python3` is Apple's stub with nothing behind it.
    The login shell is asked last, and only on such a Mac: its PATH is the one
    a session's hooks run with."""
    if _real_python(shutil.which("python3")):
        return False
    if any(_real_python(path) for path in PYTHON_CANDIDATES):
        return False
    if _developer_folder():
        return False
    return not _real_python(_shell_python.ask())


def location_problem(bundle: Optional[Path]) -> dict:
    """The row for an app run from outside Applications. A source run has no
    bundle and no problem."""
    if bundle is None:
        return _row(APP_LOCATION)
    if launchd.in_applications(bundle):
        return _row(APP_LOCATION)
    return _row(APP_LOCATION, "Move Dark Army to Applications",
                "Quit it, drag Dark Army into the Applications folder and open "
                "it from there. This copy cannot be set to start with your "
                "Mac.")


#: Where `find_claude_binary` looks whatever the shell.
LINK_CLAUDE = ('mkdir -p ~/.local/bin && '
               'ln -s "$(command -v claude)" ~/.local/bin/claude')


def claude_missing_row() -> dict:
    """The words depend on whether the login shell can be asked at all (zsh
    and bash only, `subprocess_env.user_shell`)."""
    title = "Claude Code was not found"
    if subprocess_env.user_shell():
        return _row(
            CLAUDE_CODE, title,
            "Install Claude Code (code.claude.com). In the usual place it is "
            "noticed within a minute. Elsewhere, open Dark Army again after "
            "five minutes, or relaunch it.")
    return _row(
        CLAUDE_CODE, title,
        "Install Claude Code (code.claude.com). Already installed? Dark Army "
        "cannot ask your shell where it is. To link it where Dark Army looks, "
        "run this in a new Terminal window, so no project's own claude is "
        "linked.", LINK_CLAUDE)


def rows() -> tuple:
    """The three rows the worker computes, in their fixed order."""
    tools = _row(APPLE_TOOLS)
    if apple_tools_missing():
        tools = _row(
            APPLE_TOOLS, "Apple's command line tools are missing",
            "Dark Army hears from a session through Python 3, which they "
            "bring. Run this in Terminal, then start a new session.",
            "xcode-select --install")
    claude = _row(CLAUDE_CODE)
    if not agents_poll.ask_login_shell_for_claude():
        claude = claude_missing_row()
    bundle = dev_build.bundle_path() if dev_build.is_frozen() else None
    return (tools, claude, location_problem(bundle))


def port_row(blocked: str) -> dict:
    """The row for a loopback port somebody else holds; `blocked` is the
    daemon's words or ""."""
    if not blocked:
        return _row(DAEMON_PORT)
    return _row(DAEMON_PORT, "Dark Army's address on this Mac is taken",
                blocked)


def found(current: tuple, ident: str) -> bool:
    """Whether the row `ident` has nothing to say."""
    return any(r["id"] == ident and r["state"] == OK for r in current)
