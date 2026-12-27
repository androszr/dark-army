"""When a finished scouting may close its terminal and leave Done
(`docs/scouting.md`, *A finished page card leaves Done by itself*).

`decide` is the pure rule; the disk is asked by `home_report` and
`home_line`, on the executor. `daemon_scouting.py` acts on the answer. In any
doubt the card stays: a delete is final, and the report has to be readable in
the main checkout before its card goes.
"""

from __future__ import annotations

import os

from . import board_queue, scout_index, scout_report, scouting, scouting_findings

#: How long a finished scouting stands quiet before its terminal closes.
SETTLE_SECONDS = 120.0
#: The least time between two passes: each may read `scout/`.
PASS_SECONDS = 20.0
#: Refused closes of one card before this process stops asking.
MAX_CLOSE_TRIES = 3

REPORT_HEAD = "From report: "


def is_candidate(card) -> bool:
    """A Scouting page card in Done with a report. The root is the caller's."""
    return (scouting.is_page_card(card)
            and str(card.get("column_name") or "") == "done"
            and bool(str(card.get("report_path") or "").strip())
            and not str(card.get("goal_id") or ""))


def decide(card, facts: dict) -> tuple:
    """`(act, reason)`: `close` its terminal, `clear` the card, `wait` for
    the next look, `keep` it until something changes, or `("", "")` for a card
    this is not about.

    `facts`: `person_words`, `dependency`, `coordinated`, `open`, `listed`
    (Dark Army still knows the session), `setting`, `hosted`, `typed`,
    `watched`, `busy`, `permission`, `question`, `looking`, `planning`,
    `quiet` (seconds) and `home` (`home_report`'s answer, `None` while
    nobody has looked). A missing fact reads as the one that keeps the card."""
    if not is_candidate(card):
        return "", ""
    if (str(card.get("manual_steps") or "").strip()
            or board_queue.decision_pending(card)
            or str(card.get("dispatch_error") or "").strip()):
        return "keep", "note"
    for key in ("person_words", "dependency", "coordinated"):
        if facts.get(key, True):
            return "keep", key
    if facts.get("open", True):
        if not facts.get("listed"):
            # Closed a moment ago, or not read yet after a restart.
            return "wait", "busy"
        if not facts.get("setting"):
            return "keep", "setting_off"
        if not facts.get("hosted"):
            return "keep", "not_hosted"
        if facts.get("typed", True):
            return "keep", "typed"
        if not facts.get("watched"):
            return "keep", "unknown_typing"
        for key in ("busy", "permission", "question", "looking", "planning"):
            if facts.get(key, True):
                return "wait", key
        if float(facts.get("quiet") or 0.0) < SETTLE_SECONDS:
            return "wait", "settling"
        return "close", ""
    if str(card.get("worktree_path") or ""):
        # The ordinary release brings the folder home, or keeps it when its
        # copy differs from the main checkout's.
        return "wait", "folder"
    home = facts.get("home")
    if home is None:
        return "wait", "home"
    return ("keep", home) if home else ("clear", "")


def folder_of(report_path) -> str:
    """`<folder>` of a path ending `scout/<folder>/report.md`, else `""`."""
    parts = str(report_path or "").split("/")
    if len(parts) < 3 or parts[-1] != "report.md" or parts[-3] != "scout" \
            or not scout_index.FOLDER_RE.match(parts[-2]):
        return ""
    return parts[-2]


def _home(root: str, report_path) -> tuple:
    """`(report path in the main checkout, reason)`; **executor only**. The
    stored path is never tested: it names the side folder the run wrote in."""
    folder = folder_of(report_path)
    found = next((s for s in scouting.scan(root) if s["folder"] == folder),
                 None) if folder else None
    base = os.path.join(os.path.realpath(root), "scout", folder)
    if found is None:
        readable = folder and scout_report.read_text(
            os.path.join(base, "report.md")).strip()
        return "", "findings_invalid" if readable else "report_missing"
    if not found["report_path"] or not scout_report.read_text(
            found["report_path"]).strip():
        return "", "report_missing"
    source, ideas, dropped = scouting_findings.parse(
        scouting_findings.load(os.path.join(base, "findings.json")))
    if source is None or not ideas or dropped:
        return "", "findings_invalid"
    return found["report_path"], ""


def home_report(root: str, report_path) -> str:
    """`""` when the report and its whole idea list are in the main checkout
    and readable, else why not: `report_missing` or `findings_invalid`."""
    return _home(root, report_path)[1]


def home_line(root: str, prompt) -> str:
    """An idea card's notes with their first line naming the report where it
    is now; `""` when nothing is to be mended. **Executor only.** Only a path
    in one of `root`'s side folders that is gone, with a good copy at home."""
    first, sep, rest = str(prompt or "").partition("\n")
    if not first.startswith(REPORT_HEAD):
        return ""
    old = first[len(REPORT_HEAD):].strip()
    side = os.path.join(os.path.normpath(str(root or "")), ".worktrees") + os.sep
    if not root or not os.path.normpath(old).startswith(side) \
            or os.path.lexists(old):
        return ""
    home, _reason = _home(root, old)
    return REPORT_HEAD + home + sep + rest if home else ""
