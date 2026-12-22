"""Keeps test runs and measuring tools out of the real state folder.

Stdlib only at import: conftest calls `check_start` before any `dark_army_*`
import, and a tool calls `isolate` before its first one. On 21 Dec 2026 a
`sitecustomize.py` imported `dark_army_daemon.paths` at interpreter start, so
`STATE_DIR` became the real folder and a suite rewrote the live relay address.
"""

import os
import pwd
import sys
import tempfile
from pathlib import Path

#: `paths.STATE_FENCE_ENV`, spelled here because importing it would be the
#: very thing `check_start` looks for. `test_state_fence.py` pins them equal.
FENCE_ENV = "DARK_ARMY_STATE_FENCE"
_NAMES = (".dark-army", ".bob-companion")


def _real_dirs() -> tuple:
    home = pwd.getpwuid(os.getuid()).pw_dir
    return tuple(os.path.realpath(os.path.join(home, name)) for name in _NAMES)


#: The folders no test may write. A test of the hook points these elsewhere.
ROOTS = _real_dirs()
#: `(event, running test)` for every refusal, swallowed or not.
REFUSED: list = []
#: How many of `REFUSED` a test or the session end has already reported.
accounted = 0
_installed = False


class RealStateRefused(RuntimeError):
    """A write under the real state folder."""


def _under(resolved: str) -> bool:
    return any(resolved == root or resolved.startswith(root + os.sep)
               for root in ROOTS)


def _hits(path, *, follow: bool = True) -> bool:
    """True when `path` is under a real folder. Cheap first: a path naming
    neither folder is never resolved. `follow=False` keeps the last
    component unresolved, so removing a link is judged by where it sits."""
    if isinstance(path, int) or path is None:
        return False
    try:
        text = os.fsdecode(path)
    except TypeError:
        return False
    if _NAMES[0] not in text and _NAMES[1] not in text:
        return False
    if follow:
        return _under(os.path.realpath(text))
    head, tail = os.path.split(os.path.abspath(text))
    return _under(os.path.join(os.path.realpath(head), tail))


_WRITE_FLAGS = (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC
                | os.O_APPEND)


def _refused(event: str, args: tuple) -> bool:
    if event == "open":
        path, mode, flags = args[0], args[1], args[2]
        writing = (any(c in mode for c in "wax+") if isinstance(mode, str)
                   else bool((flags or 0) & _WRITE_FLAGS))
        return writing and _hits(path)
    if event == "os.rename":
        return _hits(args[0], follow=False) or _hits(args[1], follow=False)
    if event in ("os.remove", "os.rmdir", "os.mkdir"):
        return _hits(args[0], follow=False)
    # `shutil.rmtree` is refused up front: on macOS it removes children by
    # bare name and a directory descriptor, which no path test can see.
    if event in ("os.chmod", "os.truncate", "os.utime", "shutil.rmtree"):
        return _hits(args[0])
    if event == "os.link":
        return _hits(args[0]) or _hits(args[1], follow=False)
    if event == "os.symlink":
        return _hits(args[1], follow=False)
    if event == "sqlite3.connect":
        target = args[0]
        if isinstance(target, str) and target.startswith("file:"):
            target = target[5:].split("?", 1)[0]
        return _hits(target)
    if event == "socket.connect":
        address = args[1]
        return isinstance(address, (str, bytes)) and _hits(address)
    return False


_EVENTS = frozenset((
    "open", "os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.chmod",
    "os.link", "os.symlink", "os.truncate", "os.utime", "sqlite3.connect",
    "socket.connect", "shutil.rmtree"))


def _hook(event: str, args: tuple) -> None:
    if event not in _EVENTS:
        return
    if not _refused(event, args):
        return
    test = os.environ.get("PYTEST_CURRENT_TEST", "(between tests)")
    REFUSED.append((event, test))
    raise RealStateRefused(
        f"refused {event} under the real Dark Army state folder ({test})")


def install() -> None:
    """One audit hook per process. It cannot be removed."""
    global _installed
    if _installed or getattr(sys, "_dark_army_state_fence", False):
        return
    _installed = True
    sys._dark_army_state_fence = True
    sys.addaudithook(_hook)


def check_start() -> None:
    """Stop the run if the daemon was imported before the tests could move
    its state folder."""
    mod = sys.modules.get("dark_army_daemon.paths")
    if mod is None or not _under(os.path.realpath(str(mod.STATE_DIR))):
        return
    import pytest
    pytest.exit(
        "Something imported dark_army_daemon before pytest, so its state "
        "folder is the real one. Nothing was run. To patch a missing "
        "attribute, use a -p plugin's pytest_sessionstart, never a "
        "sitecustomize that imports the daemon.", returncode=4)


def isolate(prefix: str) -> Path:
    """For a tool: fence this process and give it a temp folder. Call before
    the first `dark_army_*` import."""
    if "dark_army_daemon" in sys.modules:
        raise RuntimeError("isolate() must run before dark_army_daemon is "
                           "imported")
    os.environ["PYTEST_CURRENT_TEST"] = prefix
    os.environ[FENCE_ENV] = "1"
    install()
    return Path(tempfile.mkdtemp(prefix=prefix + "-"))
