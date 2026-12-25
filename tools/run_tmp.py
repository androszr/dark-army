#!/usr/bin/env python3
"""run_tmp.py: one run's own temporary folder, removed when the run ends.

The Mac's shared temporary folder holds tens of thousands of entries, and
tests that list a parent of their own folder read all of them again and again.
So a run started through ``suite_lock.py``, and a pytest run started by hand
(``host/tests/conftest.py``), gets a short folder under ``/tmp``, hands it on
as ``TMPDIR`` and removes it at the end. The contract is
``docs/machine-load.md``, *A run's own temporary folder*.

- **One per outermost run.** ``DARK_ARMY_RUN_TMPDIR`` equal to ``TMPDIR``
  means the folder is somebody else's: use it, never remove it. Setting it by
  hand (``DARK_ARMY_RUN_TMPDIR="$TMPDIR"``) keeps a run's files.
- **The deliberate caches stay shared**: ``DARK_ARMY_SHARED_TMPDIR`` names the
  folder they live in.
- **A helper outlives a cut-off run.** ``--keep`` waits on a pipe: one byte
  means the owner removed the folder, end of file means every holder is gone.
  Its own session and ``/dev/null`` outputs, so ending the run does not end it
  and it never holds the run's output open.
- **Only the folder this run made is ever removed**: not a link, this user's,
  the same device and inode, the name's prefix.

Stdlib only and Python 3.9-compatible, like ``suite_lock.py``.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from typing import Dict, Optional

PARENT = "/tmp"
PREFIX = "da-run-"
RUN_ENV = "DARK_ARMY_RUN_TMPDIR"
SHARED_ENV = "DARK_ARMY_SHARED_TMPDIR"
KEEP = "--keep"
#: How long the helper goes on trying once every holder is gone.
RETRY_FOR = 30.0


def shared() -> str:
    """The folder every run shares: where the caches and Swift's locks live."""
    value = os.environ.get(SHARED_ENV, "")
    if value and os.path.isdir(value):
        return value
    return tempfile.gettempdir()


def inherited() -> bool:
    """Whether ``TMPDIR`` is already an outer run's folder."""
    value = os.environ.get(RUN_ENV, "")
    return bool(value) and value == os.environ.get("TMPDIR") and os.path.isdir(value)


def _mine(path: str, dev: int, ino: int) -> "Optional[bool]":
    """Whether `path` is still the folder that was made; None when it is gone."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError:
        return False
    return (stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid()
            and (st.st_dev, st.st_ino) == (dev, ino)
            and os.path.basename(path).startswith(PREFIX))


def _remove(path: str, dev: int, ino: int) -> bool:
    """True when the folder is gone. Checked again right before deleting."""
    mine = _mine(path, dev, ino)
    if not mine:
        return mine is None
    shutil.rmtree(path, ignore_errors=True)
    if not os.path.lexists(path):
        return True
    if not _mine(path, dev, ino):
        return False
    # A test can leave a folder it may not write into. Top down, so each is
    # opened before the walk descends; links are never followed.
    _open_up(path)
    for root, folders, _files in os.walk(path):
        for name in folders:
            _open_up(os.path.join(root, name))
    shutil.rmtree(path, ignore_errors=True)
    return not os.path.lexists(path)


def _open_up(path: str) -> None:
    try:
        st = os.lstat(path)
        if stat.S_ISDIR(st.st_mode):
            os.chmod(path, stat.S_IMODE(st.st_mode) | 0o700)
    except OSError:
        pass  # what cannot be opened is left for the system's own cleaner


def _flat(path: str) -> str:
    """A path as SwiftPM writes it into a lock file's name."""
    return os.path.realpath(path).replace("/", "_")


class RunFolder:
    """A folder this process made, and the pipe its helper waits on."""

    def __init__(self, path: str, dev: int, ino: int, shared_dir: str) -> None:
        self.path = path
        self.dev = dev
        self.ino = ino
        self.shared = shared_dir
        self.pid = os.getpid()
        #: Write end of the helper's pipe. A command handed it (`pass_fds`)
        #: keeps the folder alive should this process be killed.
        self.fd: Optional[int] = None

    def env(self) -> "Dict[str, str]":
        return {"TMPDIR": self.path, RUN_ENV: self.path, SHARED_ENV: self.shared}

    def start_keeper(self) -> None:
        read, write = os.pipe()  # neither end is inherited unless handed over
        try:
            # The direct child forks and leaves at once, so this wait is short
            # and no zombie is left behind.
            subprocess.Popen(
                [sys.executable, os.path.abspath(__file__), KEEP, self.path,
                 str(self.dev), str(self.ino)],
                stdin=read, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                cwd="/").wait()
        except OSError:
            os.close(write)
            raise
        finally:
            os.close(read)
        self.fd = write

    def remove(self) -> bool:
        """Remove the folder and let the helper go. Only its maker may; a
        folder that would not go is left to the helper."""
        if os.getpid() != self.pid or not _remove(self.path, self.dev, self.ino):
            return False
        if self.fd is not None:
            try:
                os.write(self.fd, b"x")
            except OSError:
                pass
            os.close(self.fd)
            self.fd = None
        return True

    def link_swift_locks(self, cwd: str) -> None:
        """SwiftPM keeps its turn-taking lock files in ``TMPDIR``. Linked back
        to the shared folder, two builds of one build folder still wait for
        each other. A link that cannot be made is skipped: the build runs."""
        home = _flat(os.path.expanduser("~"))
        here = _flat(cwd)
        prefixes = (home + "_.swiftpm", home + "_Library_", here + "_")
        try:
            names = {name for name in os.listdir(self.shared)
                     if name.endswith(".lock") and name.startswith(prefixes)}
        except OSError:
            names = set()
        # Made on first use, so linked whether or not they are there yet.
        names.add(home + "_.swiftpm.lock")
        caches = home + "_Library_Caches_org.swift.swiftpm_"
        names.add(caches + "manifests_manifest.db.lock")
        names.add(caches + "repositories.lock")
        for package in (here, _flat(os.path.join(cwd, "panel"))):
            for tail in ("_.build.lock", "_.build_Package.resolved.lock",
                         "_.build_workspace-state.json.lock"):
                names.add(package + tail)
        for name in names:
            try:
                os.symlink(os.path.join(self.shared, name), os.path.join(self.path, name))
            except OSError:
                pass


def make(parent: "Optional[str]" = None) -> "Optional[RunFolder]":
    """A new folder with its helper, or None with one line: the run then goes
    on in the shared folder, as before."""
    folder = None
    try:
        was = shared()
        path = tempfile.mkdtemp(prefix=PREFIX, dir=parent or PARENT)
        st = os.lstat(path)
        folder = RunFolder(path, st.st_dev, st.st_ino, was)
        folder.start_keeper()
    except OSError as err:
        if folder is not None:
            folder.remove()
        print("run folder: cannot make one (%s); using the shared one"
              % (err.strerror or err), file=sys.stderr, flush=True)
        return None
    return folder


def keep(path: str, dev: int, ino: int) -> None:
    """The helper's life: wait for the owner's byte, or for every holder to go."""
    if os.fork():
        os._exit(0)
    os.setsid()
    if os.read(0, 1):
        return
    deadline = time.monotonic() + RETRY_FOR
    while not _remove(path, dev, ino):
        if not _mine(path, dev, ino) or time.monotonic() >= deadline:
            return
        time.sleep(0.5)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == KEEP:
        keep(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
    else:
        sys.exit("usage: run_tmp.py %s <path> <device> <inode>" % KEEP)
