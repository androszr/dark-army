"""How ready a project is for work nobody is watching (`docs/goal-readiness.md`).

Pure and stdlib only: nothing here reads a file, runs a command or touches
git. The daemon gathers the facts on the executor (`_measure_readiness`) and
hands them to `compose`, which writes **every sentence a client draws** — the
Mac card, the Mac card window, the phone and Settings show these words
verbatim and re-derive nothing.

Seven items, each `pass`, `missing`, `fail`, `unknown` or `n/a`. `n/a` items
are left out of the list and the count. A low score **warns and never
gates**: nothing in `dispatch.py` reads this module.
"""

import re
from typing import Optional

#: The states an item can be in.
PASS = "pass"
MISSING = "missing"
FAIL = "fail"
UNKNOWN = "unknown"
NOT_APPLICABLE = "n/a"

#: The three items that protect the main line. Any of them not passing turns
#: the card's line amber; the other four only lower the score.
WARN_KEYS = ("start", "tests", "merge_check")

#: Tracked files with unsaved changes a project may carry and still count as
#: a clean enough starting point. A few edits on main are normal; many mean a
#: MERGE is likely to stop on its overlap refusal.
DIRTY_ENOUGH_PATHS = 10

#: How long a measurement is trusted before the next one.
TTL_SECONDS = 600

#: The most a fix sentence may run (pinned by a test).
MAX_FIX_CHARS = 140

#: The words `merges.MERGED_UNCHECKED_NOTE` carries; a test keeps them equal.
UNCHECKED_MARK = "No checks ran"

#: Lines of `docs/context.md` read for the Identity table.
CONTEXT_LINES = 200

#: The remote item's words when there is none: it passes, because a remote
#: is optional (work stays on this Mac and merges land on local main).
NO_REMOTE_DETAIL = "None yet (optional): finished work stays on this Mac"

_OWN_FILE_FIX = "Make it your own untracked file that nobody else can write"

#: `(key, label, {state: fix sentence})`, in the order the clients draw them.
ITEMS = (
    ("start", "Clean starting point", {
        MISSING: "Commit or stash your edits and finish any merge or rebase "
                 "so main is tidy",
        UNKNOWN: "Dark Army could not read git here; check the folder is a "
                 "working git project",
    }),
    ("remote", "A remote", {
        MISSING: "Add an origin remote (git remote add origin <address>) so "
                 "finished work has somewhere to go",
        UNKNOWN: "Dark Army could not read the remotes; check git works in "
                 "the folder",
    }),
    ("setup", "Worktree setup script", {
        MISSING: "Add .dark-army/worktree-setup.sh (your own file, not "
                 "committed) to prepare each card's copy",
        FAIL: _OWN_FILE_FIX,
        UNKNOWN: "Dark Army could not check the setup script; check git "
                 "works in the folder",
    }),
    ("tests", "Test command", {
        MISSING: "Add a test row to docs/context.md, or a "
                 ".dark-army/merge-check.sh that runs your tests",
        FAIL: "Fix what the last merge check found, then merge again",
        UNKNOWN: "Dark Army could not read the test command; check "
                 "docs/context.md is a plain file",
    }),
    ("merge_check", "Merge check", {
        MISSING: "Add .dark-army/merge-check.sh (your own file, not "
                 "committed) so MERGE runs your tests before main moves",
        FAIL: _OWN_FILE_FIX,
        UNKNOWN: "Dark Army could not check the merge check; check git "
                 "works in the folder",
    }),
    ("knowledge", "Knowledge notes", {
        MISSING: "Save what an agent should know with /knowledge so runs "
                 "start informed",
        UNKNOWN: "Dark Army could not read the knowledge notes; try again "
                 "in a moment",
    }),
    ("pack", "Agent pack", {
        MISSING: "Sync the agent pack from Settings, Projects, so the "
                 "project carries the current agents",
        FAIL: "Sync the agent pack again from Settings, Projects; the last "
              "sync did not finish",
        UNKNOWN: "Dark Army could not read the agent pack's record; try "
                 "again in a moment",
    }),
)

KEYS = tuple(key for key, _label, _fixes in ITEMS)


def parse_test_gate(text) -> str:
    """The test command a `docs/context.md` Identity table declares, or `""`.

    The first `CONTEXT_LINES` lines only; a row whose key (first cell) holds
    `test` and whose value (second cell) is a filled backticked command: not
    `<…>`, not `{{…}}`, not empty.
    """
    if not isinstance(text, str):
        return ""
    for line in text.splitlines()[:CONTEXT_LINES]:
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2:
            continue
        key = cells[0].strip("`").strip().lower()
        if "test" not in key:
            continue
        value = cells[1]
        if value.count("`") < 2:
            continue
        command = value.split("`")[1].strip()
        if not command or command.startswith("<") or "{{" in command:
            continue
        return command
    return ""


def last_check_outcome(cards) -> str:
    """What the newest merge in these cards (one project's) says about its
    checks: `"passed"`, `"failed"`, `"unchecked"` (it merged with no check
    script) or `""` (no merge has settled). Newest by `updated_at`."""
    best: Optional[tuple] = None
    for card in cards or []:
        if not isinstance(card, dict):
            continue
        state = str(card.get("merge_state") or "")
        if state not in ("merged", "checks_failed"):
            continue
        try:
            stamp = float(card.get("updated_at") or 0.0)
        except (TypeError, ValueError):
            stamp = 0.0
        if best is None or stamp > best[0]:
            best = (stamp, state, str(card.get("merge_note") or ""))
    if best is None:
        return ""
    if best[1] == "checks_failed":
        return "failed"
    return "unchecked" if UNCHECKED_MARK in best[2] else "passed"


def git_item(checkout: bool, commit: Optional[bool], busy,
             dirty: Optional[int]) -> tuple:
    """`(state, detail)` for the starting point. `None` for a git read that
    failed: unknown, never a pass."""
    if not checkout:
        return MISSING, "Not a git project"
    if commit is None or busy is None or dirty is None:
        return UNKNOWN, "Git could not be read"
    if not commit:
        return MISSING, "No commit yet"
    if busy:
        return MISSING, "A %s is in progress" % _plain_marker(busy[0])
    if dirty > DIRTY_ENOUGH_PATHS:
        return MISSING, "%d tracked files have unsaved changes" % dirty
    if dirty:
        return PASS, "%d tracked file%s with unsaved changes" % (
            dirty, "" if dirty == 1 else "s")
    return PASS, "Nothing unsaved"


def _plain_marker(name: str) -> str:
    return {"MERGE_HEAD": "merge", "rebase-merge": "rebase",
            "rebase-apply": "rebase", "CHERRY_PICK_HEAD": "cherry-pick",
            "REVERT_HEAD": "revert", "BISECT_LOG": "bisect"}.get(
                str(name), "git operation")


def tests_item(command: str, merge_check_present: bool, outcome: str,
               readable: bool = True) -> tuple:
    """`(state, detail)` for the test command: declared (a context row or a
    merge check) and not last seen failing."""
    if not readable:
        return UNKNOWN, "docs/context.md could not be read"
    if not command and not merge_check_present:
        return MISSING, "No test command declared"
    if outcome == "failed":
        return FAIL, "The last merge check failed"
    # Never the command itself: a row like `TOKEN=… pytest` must not ride
    # the snapshot or the phone's picture.
    where = ("declared in docs/context.md" if command
             else "a merge check is present")
    if outcome == "passed":
        return PASS, "%s; the last merge check passed" % where
    return PASS, "%s; not yet seen run" % where


#: `pack_install._kept_note`'s shape, at the head of the tail: relative kit
#: paths and fixed words.
_KEPT_NOTE = re.compile(
    r"kept \d+ changed file\(s\), the (?:kit|agent pack) has another version: "
    r"[^;()]*\(delete and re-sync [^()]*\)")


def pack_item(row) -> tuple:
    """`(state, detail)` from the agent-pack ledger row (or `None`)."""
    if not isinstance(row, dict):
        return MISSING, "The agent pack is not installed"
    result = str(row.get("last_result") or "")
    if result.startswith("ok"):
        # Only the composed kept-files note goes further: the rest of the
        # tail can be git's own words, absolute paths and all, and this row
        # reaches the phone.
        note = _KEPT_NOTE.match(result.partition("ok; ")[2])
        return PASS, "Synced; " + note.group(0) if note else "Synced"
    if not result:
        return MISSING, "Never synced"
    return FAIL, "Last sync: " + result[:80]


def compose(items: dict, root: str = "", checked_at: float = 0.0,
            rules: Optional[dict] = None) -> dict:
    """The summary every client draws.

    `items` maps an item key to `(state, detail)`; a key absent reads as
    `unknown`. `n/a` items are left out of `items` and `total`; `score`
    counts `pass`; `warn` is any of `WARN_KEYS` not passing. `rules`, when
    given, is added as the `rules` key and changes none of those.
    """
    rows = []
    for key, label, fixes in ITEMS:
        state, detail = UNKNOWN, ""
        got = (items or {}).get(key)
        if isinstance(got, (tuple, list)) and got:
            state = str(got[0])
            detail = str(got[1]) if len(got) > 1 else ""
        if state == NOT_APPLICABLE:
            continue
        if state not in (PASS, MISSING, FAIL, UNKNOWN):
            state = UNKNOWN
        fix = ""
        if state != PASS:
            fix = fixes.get(state) or fixes.get(MISSING) or ""
        rows.append({"key": key, "label": label, "state": state,
                     "detail": detail[:300], "fix": fix})
    score = sum(1 for r in rows if r["state"] == PASS)
    warn = any(r["state"] != PASS for r in rows if r["key"] in WARN_KEYS)
    summary = {"root": str(root or ""), "score": score, "total": len(rows),
               "warn": warn, "line": "", "checked_at": float(checked_at or 0.0),
               "items": rows}
    summary["line"] = line(summary)
    # The hard rules' counts ride beside the score, never in it
    # (`hard_rules.summary`): `score`, `total`, `warn` and `line` are
    # untouched, and `same()` sees a changed count.
    if isinstance(rules, dict) and rules:
        summary["rules"] = dict(rules)
    return summary


def line(summary: dict) -> str:
    """`READY 5 of 7 · missing: merge check, knowledge notes`."""
    rows = summary.get("items") or []
    text = "READY %d of %d" % (summary.get("score", 0),
                               summary.get("total", len(rows)))
    gone = [str(r.get("label") or "").lower() for r in rows
            if r.get("state") != PASS]
    if gone:
        text += " · missing: " + ", ".join(gone)
    return text


def same(a, b) -> bool:
    """Whether two summaries say the same thing, `checked_at` aside — or a
    steady project would publish a frame at every re-measure."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return a is b
    return ({k: v for k, v in a.items() if k != "checked_at"}
            == {k: v for k, v in b.items() if k != "checked_at"})
