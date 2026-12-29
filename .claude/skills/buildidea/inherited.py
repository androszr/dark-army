"""What a restarted card's earlier run left behind, and whose it is.

`gate.sh` calls this twice. `baseline`, inside `snapshot`, settles the scope,
the commit the run is measured from and the files that are this card's though
they were here before it. `record`, at `dispatch` and at every `run`, notes the files a shared-folder run
changed, so a later start can tell them from somebody else's; at
`baseline --remove` it only prunes that note.

A card's own folder (a linked worktree directly under `.worktrees/`, on a
`card/` branch, not running a batch) holds one card's work, so everything past
the trunk is the card's. Anywhere else a file is the card's only when the
record names it and it has not changed since; anything doubtful is named
UNSURE and stays outside the delta.

Standard library only, Python 3.9. The record holds paths and fingerprints.
"""

from __future__ import annotations

import argparse
import codecs
import json
import os
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tests_first import INHERITED_NAME, _plan_paths, file_digest  # noqa: E402

SCOPE_NAME = "pre-ship-scope.txt"
HEAD_NAME = "pre-ship-head.txt"
STATUS_NAME = "pre-ship-status.txt"
DELTA_NAME = "ship-delta-paths.txt"
#: NUL-separated pathspecs `gate.sh` adds to the baseline patches and status.
EXCLUDE_NAME = ".snapshot-exclude"
RECORD_VERSION = 1


def _git(root, *args) -> str:
    """Git's output; a failure raises, so `gate.sh` takes the plain snapshot."""
    done = subprocess.run(["git", "-C", root] + list(args), capture_output=True,
                          timeout=120, check=True)
    return done.stdout.decode("utf-8", "surrogateescape")


def _ask(root, *args) -> str:
    try:
        return _git(root, *args).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _nul(text) -> list:
    return [p for p in text.split("\0") if p]


def _write(path, text) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".inherited-",
                               dir=os.path.dirname(path) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _lines(path) -> list:
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as fh:
            return fh.read().split("\n")
    except OSError:
        return []


def _dirty(root) -> set:
    out = _git(root, "status", "--porcelain", "-z", "--no-renames",
               "--untracked-files=all")
    return {entry[3:] for entry in _nul(out) if len(entry) > 3}


def _unquote(text) -> str:
    if len(text) > 1 and text.startswith('"') and text.endswith('"'):
        raw = codecs.escape_decode(text[1:-1].encode("utf-8"))[0]
        return raw.decode("utf-8", "surrogateescape")
    return text


def _dirty_at_start(scratch) -> set:
    found = set()
    for line in _lines(os.path.join(scratch, STATUS_NAME)):
        for part in line[3:].split(" -> "):
            if part:
                found.add(_unquote(part))
    return found


def _head_blob(root, path) -> str:
    out = _git(root, "--literal-pathspecs", "ls-tree", "-z", "HEAD", "--", path)
    fields = out.split("\t", 1)[0].split()
    return fields[2] if len(fields) > 2 else ""


def _record_file(plan) -> str:
    stem = plan[:-3] if plan.endswith(".md") else plan
    return stem + ".run.json"


def _load_record(plan, root):
    """`(files, unreadable)`. `files` is None when there is nothing to go by:
    no record, or another checkout's. An empty one of ours still says a run
    happened."""
    path = _record_file(plan)
    if not os.path.lexists(path):
        return None, False
    try:
        with open(path, encoding="utf-8") as fh:
            record = json.load(fh)
        if os.path.realpath(record["root"]) != os.path.realpath(root):
            return None, False
        if record["v"] != RECORD_VERSION:
            return {}, True
        files = {str(k): (str(v["digest"]), str(v["base"]))
                 for k, v in record["files"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}, True
    return files, False


# --- baseline ----------------------------------------------------------------------

def _is_card_folder(root) -> bool:
    gitdir = _git(root, "rev-parse", "--absolute-git-dir").strip()
    common = _git(root, "rev-parse", "--path-format=absolute",
                  "--git-common-dir").strip()
    if os.path.realpath(gitdir) == os.path.realpath(common):
        return False
    main = os.path.dirname(os.path.realpath(common))
    if os.path.dirname(os.path.realpath(root)) != os.path.join(main, ".worktrees"):
        return False
    return _ask(root, "symbolic-ref", "--short", "HEAD").startswith("card/")


def _trunk_commit(root) -> str:
    """Where this folder split off: of the merge-bases with `origin/HEAD` and
    the local `main`, the one with the fewest commits up to `HEAD`."""
    best = None
    for ref in ("refs/remotes/origin/HEAD", "refs/heads/main"):
        base = _ask(root, "merge-base", "HEAD", ref)
        if not base:
            continue
        count = int(_git(root, "rev-list", "--count", base + "..HEAD").strip())
        if best is None or count < best[0]:
            best = (count, base)
    return best[1] if best else ""


def _inherited_report(count, base) -> None:
    print("INHERITED: %d file(s) an earlier run of this card left are this "
          "card's work: they belong in the delta, the reviews and the commit. "
          "Baseline %s." % (count, base[:8]))


def _sort_shared(root, plan):
    """`(inherited paths, [(unsure path, why)])` for a shared folder."""
    if not plan:
        return [], []
    files, unreadable = _load_record(plan, root)
    if files is None:
        return [], []
    planned = _plan_paths(plan)
    inherited, unsure = [], []
    for path in sorted(_dirty(root)):
        entry = files.get(path)
        if entry is None:
            if path not in planned:
                continue
            why = ("the earlier run's record could not be read" if unreadable
                   else "the earlier run's record does not name it")
        elif file_digest(root, path) != entry[0]:
            why = "it changed after the earlier run last noted it"
        elif _head_blob(root, path) != entry[1]:
            why = "it was committed since the earlier run"
        elif "\n" in path:
            why = "its name cannot be listed"
        else:
            inherited.append(path)
            continue
        unsure.append((path, why))
    return inherited, unsure


def cmd_baseline(args) -> int:
    root, scratch = args.repo, args.scratch
    card = not args.shared and _is_card_folder(root)
    unsure = []
    if card:
        base = _trunk_commit(root)
        if not base:
            print("gate.sh: no trunk to split from was found, so the card "
                  "folder is measured from HEAD", file=sys.stderr)
            base = _git(root, "rev-parse", "HEAD").strip()
        changed = set(_nul(_git(root, "diff", "-z", "--name-only",
                                "--no-renames", base)))
        changed.update(_nul(_git(root, "ls-files", "-z", "--others",
                                 "--exclude-standard")))
        inherited = sorted(p for p in changed if "\n" not in p)
        exclude = []
    else:
        base = _git(root, "rev-parse", "HEAD").strip()
        inherited, unsure = _sort_shared(root, args.plan)
        exclude = [":(top,exclude,literal)" + p for p in inherited]
    listed = "".join("%s  %s\n" % (file_digest(root, p), p) for p in inherited)
    _write(os.path.join(scratch, HEAD_NAME), base + "\n")
    _write(os.path.join(scratch, INHERITED_NAME), listed)
    _write(os.path.join(scratch, EXCLUDE_NAME),
           "".join(p + "\0" for p in exclude))
    _write(os.path.join(scratch, SCOPE_NAME),
           "%s\n%s\n" % ("card" if card else "shared", args.plan))
    if inherited:
        _inherited_report(len(inherited), base)
    for path, why in unsure:
        print("UNSURE: %s — %s. Not counted as this card's. Put this line in "
              "every packet's scope questions and in the report, and never "
              "stage the file. If the plan needs it changed, leave the card "
              "open and say so." % (path, why))
    return 0


# --- record ------------------------------------------------------------------------

def _write_files(path, root, files) -> None:
    record = {"v": RECORD_VERSION, "root": root,
              "files": {p: {"digest": d, "base": b}
                        for p, (d, b) in files.items()}}
    _write(path, json.dumps(record, indent=2, sort_keys=True) + "\n")


def _prune(root, plan) -> None:
    """The close-out: drop entries no longer dirty, and the record with the
    last one; an already-empty record stays, the proof that a run happened.
    It never adds a file or takes a new fingerprint, so an edit made
    after the run's last gate is never stored as the run's own."""
    files, unreadable = _load_record(plan, root)
    if not files or unreadable:
        return
    dirty = _dirty(root)
    left = {p: entry for p, entry in files.items() if p in dirty}
    if left:
        _write_files(_record_file(plan), root, left)
    else:
        os.unlink(_record_file(plan))


def cmd_record(args) -> int:
    root, scratch = args.repo, args.scratch
    scope = _lines(os.path.join(scratch, SCOPE_NAME)) + ["", ""]
    if scope[0] != "shared" or not scope[1]:
        return 0
    plan = scope[1]
    if args.remove:
        _prune(root, plan)
        return 0
    named = set(_plan_paths(plan))
    named.update(p for p in _lines(os.path.join(scratch, DELTA_NAME)) if p)
    named.update(line.split("  ", 1)[1]
                 for line in _lines(os.path.join(scratch, INHERITED_NAME))
                 if "  " in line)
    mine = sorted((_dirty(root) - _dirty_at_start(scratch)) & named)
    _write_files(_record_file(plan), root,
                 {p: (file_digest(root, p), _head_blob(root, p)) for p in mine})
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="inherited.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("baseline", "record"):
        one = sub.add_parser(name)
        one.add_argument("--repo", required=True)
        one.add_argument("--scratch", required=True)
        if name == "baseline":
            one.add_argument("--plan", default="")
            one.add_argument("--shared", action="store_true")
        else:
            one.add_argument("--remove", action="store_true")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(errors="backslashreplace")
    return {"baseline": cmd_baseline, "record": cmd_record}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
