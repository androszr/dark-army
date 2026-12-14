"""Comments must not describe the editor extension `c4499fe` removed.

The extension's focus poll and its window versions are gone: the only
automatic alert suppression is the panel's own terminal pane, and a session is
reachable only through a terminal Dark Army hosts. This reads the swept code
files off disk (no daemon import) and fails if the retired phrases return, or
if `report_pending`, the helper only the poll used, comes back.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

_SWEPT = (
    "host/dark_army_daemon/daemon.py",
    "host/dark_army_daemon/alerts.py",
    "host/dark_army_menubar/app.py",
    "host/dark_army_daemon/session_stats.py",
)
_PHRASES = ("frontmost poll", "frontmost suppression", "0.1.6+")

RETIRED = tuple((path, phrase) for path in _SWEPT for phrase in _PHRASES) + (
    ("host/dark_army_menubar/app.py", "hooks, the extension and the"),
)


def _flat(path):
    """The file with every run of whitespace, comment markers included,
    folded to one space, so a phrase wrapped across lines still matches."""
    text = (REPO_ROOT / path).read_text(encoding="utf-8")
    return re.sub(r"\s*\n\s*#?\s*", " ", text)


def test_retired_comment_wording_is_absent():
    hits = [(path, phrase) for path, phrase in RETIRED
            if phrase in _flat(path)]
    assert not hits, f"extension-era wording is back: {hits}"


def test_report_pending_stays_deleted():
    from dark_army_daemon import alerts

    assert "def report_pending" not in (
        REPO_ROOT / "host/dark_army_daemon/alerts.py").read_text(
            encoding="utf-8")
    assert "report_pending" not in alerts.__all__
