#!/usr/bin/env python3
"""pycache_prune.py <store>: drop the bytecode of folders that no longer exist.

The host suite keeps every compiled file in one shared store
(`sys.pycache_prefix`, set by `host/tests/conftest.py`), which mirrors each
source file's full path. A finished card's folder, or a test's temporary one,
leaves its copy there: 9 GB by 24 Dec 2026. A copy whose real folder is gone
is removed; one whose folder exists stays warm, so a run in progress elsewhere
loses nothing. Only the store is ever touched, no link is followed, and it
works once a day (`.pruned` in the store). Stdlib only.
"""

from __future__ import annotations

import os
import shutil
import sys
import time

NAME = "dark-army-tests-pycache"
STAMP = ".pruned"
EVERY_S = 24 * 3600


def due(store: str, now: float) -> bool:
    try:
        return now - os.lstat(os.path.join(store, STAMP)).st_mtime >= EVERY_S
    except OSError:
        return True


def prune(store: str, real: str = os.sep) -> int:
    """Remove every copy under `store` whose folder under `real` is gone."""
    removed = 0
    todo = [(store, real)]
    while todo:
        folder, source = todo.pop()
        try:
            entries = [e for e in os.scandir(folder)
                       if e.is_dir(follow_symlinks=False)]
        except OSError:
            continue
        for entry in entries:
            original = os.path.join(source, entry.name)
            if os.path.isdir(original):
                todo.append((entry.path, original))
            else:
                shutil.rmtree(entry.path, ignore_errors=True)
                removed += 1
    return removed


def main(argv: "list[str]") -> int:
    if len(argv) != 1 or os.path.basename(argv[0]) != NAME or os.path.islink(argv[0]):
        print("usage: pycache_prune.py <...>/%s" % NAME, file=sys.stderr)
        return 2
    store = argv[0]
    if not os.path.isdir(store) or not due(store, time.time()):
        return 0
    # Stamped first, so runs starting together do the work once.
    with open(os.path.join(store, STAMP), "w", encoding="utf-8"):
        pass
    print("removed %d folder(s)" % prune(store))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
