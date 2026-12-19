"""A project checkout's own git state — the pure half of the Files view.

The Mac's Terminals view (its **git** switch) and the phone's Files screen
read one page per enrolled project: the branch the checkout is on, how far it
is from its upstream, a merge or rebase in progress, every changed file with
its status letters and line counts, the last commits and the stash count —
and, on request, one file's diff against `HEAD`, chosen by the listing's
integer **index**, never by a path the caller sends (`card_changes`' rule).

This module builds argv lists and parses git's answers; it reads no file and
runs no git. `BoardVerbsMixin.project_git_report` / `project_git_diff` run
the calls, bounded, on the executor, on demand only — never on the snapshot
path.
"""

from __future__ import annotations

from . import work_record

#: At most this many changed files are listed; the rest are counted.
MAX_FILES = 300
#: The last commits shown under the files when the branch has no upstream.
MAX_COMMITS = 15
#: With an upstream: every commit not yet pushed, up to this many …
MAX_UNPUSHED = 200
#: … then this many of the commits the upstream already holds.
MAX_PUSHED = 3
#: An untracked file is shown as all-added text up to this many bytes.
MAX_UNTRACKED_BYTES = 200_000

#: The page's keys, every one present on every answer.
PAGE_KEYS = ("available", "root", "project", "branch", "detached", "upstream",
             "ahead", "behind", "operation", "files", "files_total",
             "truncated", "commits", "stash", "clean", "generated_at",
             "reason")
#: One file's diff: `merges.DIFF_KEYS` plus the index it was asked by.
DIFF_KEYS = ("available", "index", "path", "text", "truncated", "reason")

NOT_ENROLLED_REASON = "That folder is not a project Dark Army knows."
NOT_GIT_REASON = "This project is not a git checkout."
NO_SUCH_FILE_REASON = "That file is no longer changed — read the list again."
BINARY_REASON = "This file is not text."

#: The words a status pair is drawn with, most specific first.
_CONFLICT = {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}


def argv_status(root: str) -> list:
    """Branch header and every changed path, untracked ones included,
    NUL-separated (`parse_status`)."""
    return work_record._git_read(root) + [
        "status", "--porcelain=v1", "-z", "--branch", "--untracked-files=all"]


def argv_numstat(root: str) -> list:
    """Added and removed line counts for tracked changes against `HEAD`,
    staged and unstaged together."""
    return work_record._git_read(root) + [
        "diff", *work_record.DIFF_HARDENING, "HEAD", "--numstat", "-z",
        "--no-renames"]


_LOG_FORMAT = "--format=%h%x1f%s%x1f%ct%x1f%an"


def argv_log(root: str) -> list:
    """The last commits: short hash, subject, commit time, author — unit
    separated, one per line. Used when the branch has no upstream."""
    return work_record._git_read(root) + [
        "log", "-n", str(MAX_COMMITS), _LOG_FORMAT]


def argv_log_unpushed(root: str) -> list:
    """Every commit on `HEAD` its upstream does not hold yet — the local
    ones, newest first. `@{upstream}` is git's own spelling, so no branch
    name from the status line ever reaches argv."""
    return work_record._git_read(root) + [
        "log", "-n", str(MAX_UNPUSHED), _LOG_FORMAT, "@{upstream}..HEAD"]


def argv_merge_base(root: str) -> list:
    """The newest commit both `HEAD` and its upstream hold."""
    return work_record._git_read(root) + ["merge-base", "HEAD", "@{upstream}"]


def argv_log_pushed(root: str, base: str) -> list:
    """The last commits the upstream already holds, from the merge base
    down — so a branch that is behind never lists the remote's own new
    commits as if they were here. `base` is `argv_merge_base`'s hash."""
    return work_record._git_read(root) + [
        "log", "-n", str(MAX_PUSHED), _LOG_FORMAT, base]


def is_sha(text: str) -> bool:
    """A full or short hex object name, nothing else."""
    text = str(text or "").strip()
    return 4 <= len(text) <= 64 and all(c in "0123456789abcdef" for c in text)


def argv_stash(root: str) -> list:
    return work_record._git_read(root) + ["stash", "list", "--format=%h"]


def argv_operation(root: str) -> list:
    """Where git keeps its in-progress markers, one per line, in order:
    a merge, a rebase (both kinds), a cherry-pick."""
    return work_record._git_read(root) + [
        "rev-parse", "--git-path", "MERGE_HEAD", "--git-path", "rebase-merge",
        "--git-path", "rebase-apply", "--git-path", "CHERRY_PICK_HEAD"]


OPERATIONS = ("merging", "rebasing", "rebasing", "cherry-picking")


def argv_file_diff(root: str, rel: str) -> list:
    """One tracked file's changes against `HEAD`, staged and unstaged.
    `--literal-pathspecs` so a file named `:(glob)…` is a name, not magic."""
    return work_record._git_read(root) + [
        "--literal-pathspecs", "diff", *work_record.DIFF_HARDENING, "HEAD", "--no-color", "--", rel]


def word(x: str, y: str) -> str:
    """The status pair as one plain word."""
    pair = (x or " ") + (y or " ")
    if pair == "??":
        return "untracked"
    if pair in _CONFLICT:
        return "conflict"
    if "R" in pair:
        return "renamed"
    if "A" in pair:
        return "added"
    if "D" in pair:
        return "deleted"
    if "M" in pair or "T" in pair:
        return "modified"
    return "changed"


def parse_branch(header: str) -> dict:
    """`## main...origin/main [ahead 1, behind 2]` → branch, upstream and the
    two counts; `## HEAD (no branch)` → detached."""
    out = {"branch": "", "detached": False, "upstream": "", "ahead": 0,
           "behind": 0}
    text = header[3:] if header.startswith("## ") else header
    if text.startswith("HEAD (no branch)"):
        out["detached"] = True
        return out
    if text.startswith("No commits yet on "):
        out["branch"] = text[len("No commits yet on "):].split("...")[0].strip()
        return out
    counts = ""
    if " [" in text and text.endswith("]"):
        text, counts = text.split(" [", 1)
        counts = counts[:-1]
    branch, _sep, upstream = text.partition("...")
    out["branch"] = branch.strip()
    out["upstream"] = upstream.strip()
    for part in counts.split(","):
        part = part.strip()
        if part.startswith("ahead "):
            out["ahead"] = _int(part[6:])
        elif part.startswith("behind "):
            out["behind"] = _int(part[7:])
    return out


def parse_status(raw: bytes) -> tuple:
    """`(branch_info, entries)` from `argv_status`'s answer. Each entry is
    `{path, x, y, word}`; a rename names its new path."""
    parts = bytes(raw or b"").split(b"\0")
    info = parse_branch("")
    entries: list = []
    i = 0
    while i < len(parts):
        item = parts[i].decode("utf-8", "replace")
        i += 1
        if not item:
            continue
        if item.startswith("## "):
            info = parse_branch(item)
            continue
        if len(item) < 4:
            continue
        x, y, path = item[0], item[1], item[3:]
        if x in "RC":
            i += 1  # the old path follows a rename or copy
        entries.append({"path": path, "x": x.strip(), "y": y.strip(),
                        "word": word(x, y)})
    return info, entries


def parse_numstat(raw: bytes) -> dict:
    """`{path: (added, removed)}`; a binary file counts `-1` both ways."""
    out: dict = {}
    for item in bytes(raw or b"").split(b"\0"):
        text = item.decode("utf-8", "replace")
        fields = text.split("\t")
        if len(fields) != 3 or not fields[2]:
            continue
        added = -1 if fields[0] == "-" else _int(fields[0])
        removed = -1 if fields[1] == "-" else _int(fields[1])
        out[fields[2]] = (added, removed)
    return out


def parse_log(raw: bytes, pushed=None) -> list:
    """Each commit `{sha, subject, at, author}`; with `pushed` given, each
    also carries `pushed` (True: the upstream holds it; False: local only).
    Without an upstream the key is left off — nobody can say."""
    out = []
    for line in bytes(raw or b"").decode("utf-8", "replace").splitlines():
        fields = line.split("\x1f")
        if len(fields) != 4:
            continue
        row = {"sha": fields[0], "subject": fields[1][:120],
               "at": float(_int(fields[2])), "author": fields[3][:60]}
        if pushed is not None:
            row["pushed"] = bool(pushed)
        out.append(row)
    return out


def untracked_text(data: bytes) -> tuple:
    """`(text, truncated, binary)` for an untracked file shown as all-added
    lines."""
    raw = bytes(data or b"")
    truncated = len(raw) > MAX_UNTRACKED_BYTES
    raw = raw[:MAX_UNTRACKED_BYTES]
    if b"\0" in raw:
        return "", False, True
    body = raw.decode("utf-8", "replace")
    lines = body.splitlines()
    head = f"new file, {len(lines)} lines\n"
    return head + "\n".join("+" + line for line in lines), truncated, False


def _int(text) -> int:
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return 0
