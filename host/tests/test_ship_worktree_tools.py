"""A card's folder tests its own code, never the main checkout's.

A card worktree borrows the main checkout's `host/.venv` (`gate.sh venv`,
`docs/card-worktrees.md`). That is only safe while the venv holds no install
that points at the main checkout's `host/`: then pytest, run from the card's
`host/`, imports the card's own source. This fails if it ever does not.
"""
from __future__ import annotations

import glob
import os
import site
from pathlib import Path


def test_suite_imports_this_checkouts_own_source():
    import dark_army_daemon
    import dark_army_menubar
    host = Path(__file__).resolve().parents[1]
    for mod in (dark_army_daemon, dark_army_menubar):
        assert Path(mod.__file__).resolve().is_relative_to(host)
    for sp in site.getsitepackages():
        for pth in glob.glob(os.path.join(sp, "*.pth")):
            for line in Path(pth).read_text(errors="replace").splitlines():
                if line and not line.startswith(("#", "import")):
                    assert not (Path(line) / "dark_army_daemon").exists(), pth
