"""Unmerged branches — the pure half (docs/deploy.md, *Branches not merged*).

The board's Deploy group also lists, per project, the local branches that are
not yet part of the main line and that no card on the board owns: work left on
a branch or in a worktree by a session that never had a card (a card's own
branch has its own **Review & merge** on the card). One press, **REVIEW &
MERGE** on a branch, starts a review run in *merge mode* (`review_run` record
`mode == "merge"`): the assistant reviews the branch against the main line,
fixes the BLOCK and FIX findings on the branch itself (no picks pause), then
merges it into the main line with a merge commit. It never pushes: what lands
on the main line then shows in the same group as unpushed, for DEPLOY.

Pure module: stdlib plus `work_record`. It runs no git and holds no state;
`daemon_deploy.DeployVerbsMixin` runs the argv through `_git_blocking`.
"""

from __future__ import annotations

import re
from typing import Optional

from . import deploys
from . import merges
from . import work_record

#: The review run's mode for a branch merge.
MODE = "merge"

#: How many unmerged branches one project lists; past it `branches_more`
#: says how many were left out.
MAX_BRANCHES = 12

NO_TRUNK_REFUSAL = ("Dark Army cannot tell this project's main branch, so it "
                    "lists no branches to merge")
NOT_ON_TRUNK_REFUSAL = ("the project's checkout is on {branch}, not {trunk} — "
                        "switch it back to {trunk} to merge a branch")
NOT_LISTED_REFUSAL = ("that branch is not one waiting to be merged — it may "
                      "already be merged, or a card owns it")
BUSY_REFUSAL = deploys.BUSY_REFUSAL

_CARD_BRANCH_RE = re.compile(r"\Acard/([a-z0-9]{1,8})")


# --- the git readings ------------------------------------------------------------

def argv_unmerged(root: str, trunk: str) -> list:
    """Every local branch whose tip is not part of the trunk, newest commit
    first: `<name>\\x1f<sha>\\x1f<unix time>\\x1f<subject>\\x1e` each."""
    return work_record._git_read(root) + [
        "for-each-ref", f"--no-merged=refs/heads/{trunk}",
        "--sort=-committerdate",
        "--format=%(refname:short)%1f%(objectname)%1f"
        "%(committerdate:unix)%1f%(subject)%1e",
        "refs/heads/"]


def argv_ahead(root: str, trunk: str, branch: str) -> list:
    """How many commits the branch holds that the trunk has not got."""
    return work_record._git_read(root) + [
        "rev-list", "--count", f"refs/heads/{trunk}..refs/heads/{branch}", "--"]


def parse_refs(raw) -> list:
    """`[{name, sha, at, subject}]` off `argv_unmerged`'s output; a name that
    is not ref-safe (`deploys.safe_branch`) is dropped, never published."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) \
        else str(raw or "")
    out = []
    for record in text.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        parts = record.split("\x1f")
        if len(parts) < 4:
            continue
        name, sha, at, subject = (p.strip() for p in parts[:4])
        if not deploys.safe_branch(name) \
                or not re.fullmatch(r"[0-9a-f]{7,64}", sha):
            continue
        try:
            when = float(int(at))
        except ValueError:
            when = 0.0
        out.append({"name": name, "sha": sha, "at": when, "subject": subject})
    return out


def parse_worktrees(text) -> dict:
    """`{branch: folder}` off `git worktree list --porcelain`."""
    raw = text.decode("utf-8", "replace") if isinstance(text, bytes) \
        else str(text or "")
    out: dict = {}
    path = ""
    for line in raw.splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree "):].strip()
        elif line.startswith("branch refs/heads/") and path:
            out[line[len("branch refs/heads/"):].strip()] = path
        elif not line.strip():
            path = ""
    return out


def card_short_id(name) -> str:
    """The card id8 a `card/<id8>…` branch names, or `""`."""
    m = _CARD_BRANCH_RE.match(str(name or ""))
    return m.group(1) if m else ""


# --- the rows ----------------------------------------------------------------------

def build_rows(refs: list, *, trunk: str, current: str, worktrees: dict,
               ahead_by: dict, owned_shorts, hidden=()) -> tuple:
    """`(rows, more)`. A `review-batch/` branch in `hidden` (a live group's, or
    one still to be removed), the trunk and the branch the main checkout is on are
    never rows; a `card/<id8>` branch whose card is on the board is left to
    that card's own Review & merge. `ahead_by` maps a name to its count."""
    owned = set(owned_shorts or ())
    root_dir = worktrees.get(current, "") if current else ""
    kept = []
    for ref in refs:
        name = ref["name"]
        if name in (trunk, current):
            continue
        if name in hidden and name.startswith(merges.BATCH_BRANCH_PREFIX):
            continue  # a group's own branch while it lives
        short = card_short_id(name)
        if short and short in owned:
            continue
        kept.append(ref)
    rows = []
    for ref in kept[:MAX_BRANCHES]:
        folder = worktrees.get(ref["name"], "")
        rows.append({
            "name": ref["name"],
            "sha": ref["sha"][:12],
            "subject": deploys._clip(ref["subject"]),
            "at": float(ref.get("at") or 0.0),
            "ahead": max(0, int(ahead_by.get(ref["name"]) or 0)),
            "worktree": "" if folder == root_dir else folder,
        })
    return rows, max(0, len(kept) - MAX_BRANCHES)


# --- the run -----------------------------------------------------------------------

def steps_for(*, branch: str, trunk: str) -> list:
    """The merge run's one authorised step. `branch` and `trunk` have passed
    `deploys.safe_branch`; no board text is put in a step."""
    return [{
        "id": "merge", "label": f"Merge into {trunk}",
        "how": (f"in the project's main checkout, which is on {trunk}, run "
                f"git merge --no-ff --no-edit refs/heads/{branch} — never "
                "--squash, never a rebase, never a fast-forward of the branch "
                "over the main line; when git refuses because of uncommitted "
                "files in the main checkout, write STEP merge: failed with "
                "git's words and stop (never stash, discard, reset or check "
                "out anybody's files); after the merge run the tests that "
                "cover what changed, and when they fail write STEP merge: "
                "failed — <what failed>, leave the merge commit and stop"),
    }]


def prompt(run: dict) -> str:
    """The merge run's first user turn. Leads with `/review <branch>` (so
    `dispatch.prompt_refusal` reads it as a slash command), then the
    `Dark Army merge run:` block. No picks pause."""
    from . import review_run
    folder = f"~/.dark-army/review-runs/{run['id']}/"
    branch = str(run.get("branch") or "")
    trunk = str(run.get("trunk") or "main")
    worktree = str(run.get("worktree") or "")
    where = (f"It is checked out in its own folder, {worktree}: make every "
             "fix there." if worktree else
             f"No folder has it checked out: make one with git worktree add "
             f".worktrees/merge-{run['id']} {branch}, make every fix there, "
             "and remove that folder with git worktree remove (never "
             "--force) when you are finished.")
    lines = [
        f"/review {branch}",
        "",
        "Dark Army merge run:",
        f"- Run folder: {folder}",
        f"- Branch: {branch}, to be merged into {trunk}. Review everything on "
        f"it that {trunk} has not got (git log -p {trunk}..{branch}, git diff "
        f"{trunk}...{branch}).",
        f"- Write `{review_run.FINDINGS_NAME}` in that folder in the "
        "report's own format (VERDICT line first, then the graded findings). "
        "Do not wait for anything and do not ask anything.",
        f"- Then fix every BLOCK and FIX finding yourself, on the branch "
        f"{branch}, one commit per fix, keeping each fix as small as the "
        f"finding. {where} Leave WARN and NOTE findings alone. A FIX finding "
        "you judge wrong is not fixed: say why in one line of `steps.md` as "
        "`STEP fix: skipped — <why>`. Run the tests that cover what you "
        "touched.",
        "- When the branch's folder holds uncommitted changes, somebody may "
        "still be working there: change nothing, write `STEP merge: skipped "
        "— the branch's folder has unsaved work` and stop.",
        f"- When {trunk} has moved on and the branch conflicts with it, merge "
        f"{trunk} into the branch in the branch's folder, resolve the "
        "conflicts there and run the covering tests before going on.",
        "- Then perform exactly this authorised step:",
        review_run.authorised_block(list(run.get("steps") or [])),
        "- Any BLOCK left unfixed, for any reason — your own judgement "
        "included — is a failed merge: write `STEP merge: skipped — <the "
        "BLOCK>` and do not merge.",
        "- Any step not listed here is not authorised: do not push, delete "
        "a branch, install, restart, rebuild, tag, release, force anything "
        "or rewrite history.",
        f"- After each step append `STEP <id>: done|failed|skipped|started — "
        f"<one line>` to `{review_run.STEPS_NAME}` in the run folder. When "
        f"everything is complete, always write `DONE` as the last line of "
        f"`{review_run.STEPS_NAME}`.",
        "- Never signal the pty broker.",
    ]
    return "\n".join(lines)


def run_line(run: Optional[dict]) -> dict:
    """The deploy run line's shape, plus the branch the run merges."""
    line = deploys.run_line(run)
    if line:
        line["branch"] = str((run or {}).get("branch") or "")
    return line


__all__ = ["MODE", "MAX_BRANCHES", "argv_unmerged", "argv_ahead",
           "parse_refs", "parse_worktrees", "build_rows", "steps_for",
           "prompt", "run_line"]
