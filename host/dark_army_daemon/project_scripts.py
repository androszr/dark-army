"""Dark Army's own default scripts for an enrolled project (`docs/card-worktrees.md`,
*The setup script* and *Review and merge*).

Every enrolled project gets, in its private `.dark-army` folder, a default
`worktree-setup.sh` (installs a card folder's packages from the lockfile) and
a default `merge-check.sh` (runs the gates the project's `docs/context.md`
Identity table declares). They are written **only where no file is there**:
a person's own script is never touched, and an edited default becomes the
person's own and is never overwritten.

**Trust.** A script byte-identical to one of Dark Army's own texts
(`managed`) in an enrolled project runs without the person's trust decision
in the assistant (`daemon_board._setup_script_refusal`): enrolment is the
person's decision that Dark Army may run agents there, and these texts run
nothing a card's agent does not already run (installs from the lockfile and
the declared gates). Every other rule of the gate — APFS, a real private
folder, an untracked regular file the person owns — still applies. An
edited script is the person's own and keeps the trust rule.

Executor only (file I/O); never raises out of `ensure` / `ensure_all`.
"""

import logging
import os
import secrets
from pathlib import Path

logger = logging.getLogger("dark-army.project-scripts")

#: Where the two scripts live, relative to the project root. The same strings
#: as `worktrees.SETUP_SCRIPT` and `merges.MERGE_CHECK_SCRIPT` (a test keeps
#: them equal; importing those modules here would pull git helpers into the
#: menu-bar app's start-up thread for no reason).
SETUP_REL = ".dark-army/worktree-setup.sh"
MERGE_CHECK_REL = ".dark-army/merge-check.sh"

_HEADER = """\
# Dark Army's default {what}, written at enrolment.
# Edit it freely: an edited copy is yours, Dark Army never overwrites it, and
# from then on it runs only in a project you trusted in the assistant.
# Delete it and Dark Army writes the default again on its next launch.
"""

SETUP_TEXT = "#!/bin/bash\n" + _HEADER.format(what="worktree setup script") + """\
# Runs once in each new card folder, before the agent starts: installs the
# folder's packages from the lockfile when they are not there yet.
set -euo pipefail
cd "${DARK_ARMY_WORKTREE:-.}"
if [ -f package.json ] && [ ! -d node_modules ]; then
  if [ -f pnpm-lock.yaml ] && command -v pnpm >/dev/null 2>&1; then
    pnpm install --frozen-lockfile
  elif [ -f yarn.lock ] && command -v yarn >/dev/null 2>&1; then
    yarn install --frozen-lockfile
  elif [ -f package-lock.json ] && command -v npm >/dev/null 2>&1; then
    npm ci
  fi
fi
echo "worktree setup: done"
"""

_MERGE_CHECK_TEXT_V1 = "#!/bin/bash\n" + _HEADER.format(what="merge check") + """\
# Runs in the card's folder at the merge commit, before main moves: every
# gate the docs/context.md Identity table declares (a row whose key ends in
# _gate, with a filled `command`), in the order listed. A gate naming a
# project file that is not there yet (an Xcode project, a check script) is
# skipped and said so, and while the table's src_dir folder is not there
# yet there is nothing to check and every gate is skipped. Any gate failing
# stops the merge.
set -uo pipefail
ctx="docs/context.md"
if [ ! -f "$ctx" ]; then
  echo "merge check: no docs/context.md, so no gates are declared; nothing was checked"
  exit 0
fi
src="$(head -n 200 "$ctx" | awk -F'|' '
  /^[[:space:]]*\\|/ {
    key=$2; gsub(/[`[:space:]]/, "", key)
    if (key != "src_dir") next
    val=$3; if (index(val, "`") == 0) next
    sub(/^[^`]*`/, "", val); sub(/`.*$/, "", val)
    gsub(/^[[:space:]]+|[[:space:]]+$/, "", val)
    print val; exit
  }')"
if [ -n "$src" ] && [ "${src#<}" = "$src" ] && [ ! -e "$src" ]; then
  echo "merge check: $src is not there yet, so there is nothing to check; every gate skipped"
  exit 0
fi
gates="$(head -n 200 "$ctx" | awk -F'|' '
  /^[[:space:]]*\\|/ {
    key=$2; gsub(/[`[:space:]]/, "", key)
    if (key !~ /_gate$/) next
    val=$3
    if (index(val, "`") == 0) next
    sub(/^[^`]*`/, "", val); sub(/`.*$/, "", val)
    gsub(/^[[:space:]]+|[[:space:]]+$/, "", val)
    if (val == "" || substr(val, 1, 1) == "<" || index(val, "{{") > 0) next
    print key "\\t" val
  }')"
if [ -z "$gates" ]; then
  echo "merge check: docs/context.md declares no gates; nothing was checked"
  exit 0
fi
ran=0
while IFS=$'\\t' read -r key cmd; do
  [ -z "$key" ] && continue
  missing=""
  for path in $(printf '%s\\n' "$cmd" | grep -oE '[A-Za-z0-9_./-]+\\.(xcodeproj|xcworkspace|py|sh)' || true); do
    if [ ! -e "$path" ]; then missing="$path"; break; fi
  done
  if [ -n "$missing" ]; then
    echo "merge check: skipped $key ($missing is not there yet)"
    continue
  fi
  echo "merge check: $key"
  if ! /bin/bash -c "$cmd"; then
    echo "merge check: $key failed"
    exit 1
  fi
  ran=$((ran + 1))
done <<< "$gates"
echo "merge check: $ran gate(s) passed"
"""

#: The current merge check: the first text, which also says how many gates
#: it will run before the first, so the card can draw "check 3 of 8" while
#: they run (`merges.CheckProgress`). An unedited first text is replaced.
MERGE_CHECK_TOTAL_LINE = (
    'echo "merge check: $(printf \'%s\\n\' "$gates" | grep -c .) gate(s) to check"\n')
MERGE_CHECK_TEXT = _MERGE_CHECK_TEXT_V1.replace(
    "ran=0\n", MERGE_CHECK_TOTAL_LINE + "ran=0\n", 1)

#: Dark Army's own checkout's merge check (`ensure_landing`): the whole
#: host suite on the merge commit itself, run by `tools/landing_check.py` of
#: that very commit. Never written into any other project.
LANDING_TEXT = "#!/bin/bash\n" + _HEADER.format(what="landing check") + """\
# Runs in the card's folder at the merge commit, before main moves: every
# test of Dark Army's own checkout, on exactly the version that goes in.
tool="${DARK_ARMY_WORKTREE:-.}/tools/landing_check.py"
if [ ! -f "$tool" ]; then
  echo "merge check: $tool is missing"
  exit 1
fi
exec python3 "$tool"
"""

#: Every landing text shipped, newest last.
_LANDING_TEXTS = (LANDING_TEXT,)

#: Every text Dark Army has shipped for each script, newest last. A file
#: equal to an older one is replaced by the newest; equal to any is managed.
_TEXTS = {
    SETUP_REL: (SETUP_TEXT,),
    MERGE_CHECK_REL: (_MERGE_CHECK_TEXT_V1, MERGE_CHECK_TEXT),
}

#: The most of a script `managed` reads: one byte over the longest text.
_READ_CAP = max(len(t.encode("utf-8"))
                for ts in (*_TEXTS.values(), _LANDING_TEXTS) for t in ts) + 1


def _read(path: str) -> bytes:
    """The file's bytes, never through a link, at most `_READ_CAP`; `b""`
    when it cannot be read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return b""
    try:
        with os.fdopen(fd, "rb") as fh:
            return fh.read(_READ_CAP)
    except OSError:
        return b""


def managed(root: str, rel: str) -> bool:
    """Whether `<root>/<rel>` is byte-for-byte one of Dark Army's own texts
    for that script (the current one or an older one)."""
    texts = _TEXTS.get(rel)
    if not texts or not root:
        return False
    data = _read(os.path.join(str(root), rel))
    if not data:
        return False
    if any(data == t.encode("utf-8") for t in texts):
        return True
    # The landing text is Dark Army's own only in its own checkout.
    return rel == MERGE_CHECK_REL and _is_self_root(root) \
        and any(data == t.encode("utf-8") for t in _LANDING_TEXTS)


def _is_self_root(root) -> bool:
    from . import enrollment
    own = enrollment.self_root()
    try:
        return bool(own) and enrollment.normalise(str(root)) == own
    except (OSError, ValueError):
        return False


def landing_managed(root: str) -> bool:
    """Whether `<root>`'s merge check is, byte for byte, a landing check Dark
    Army wrote (the current one or an older one)."""
    if not root:
        return False
    data = _read(os.path.join(str(root), MERGE_CHECK_REL))
    return bool(data) and any(data == t.encode("utf-8") for t in _LANDING_TEXTS)


def ensure_landing(root: str) -> list:
    """Give Dark Army's own checkout its landing check where it has no merge
    check, and bring an unedited older one up to date. `[]` otherwise; an
    empty root does nothing. Never raises."""
    out: list = []
    if not root:
        return out
    try:
        base = Path(str(root))
        if not _folder_ok(base / ".dark-army"):
            return out
        path = base / MERGE_CHECK_REL
        current = _LANDING_TEXTS[-1]
        if not os.path.lexists(str(path)):
            if _write(path, current, replace=False):
                out.append(f"{base.name}: wrote Dark Army's landing check")
        elif not os.path.islink(str(path)) and path.is_file():
            older = [t.encode("utf-8") for t in _LANDING_TEXTS[:-1]]
            if _read(str(path)) in older \
                    and _write(path, current, replace=True):
                out.append(f"{base.name}: updated Dark Army's landing check")
    except Exception:
        logger.info("could not write the landing check in %s", root,
                    exc_info=True)
    return out


def _folder_ok(folder: Path) -> bool:
    """The private `.dark-army` folder enrolment made: a real directory (not
    a link) the person owns, writable by nobody else, ignoring itself."""
    try:
        info = os.lstat(str(folder))
    except OSError:
        return False
    import stat as stat_mod
    if not stat_mod.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        return False
    if info.st_mode & 0o022:
        return False
    if os.path.lexists(str(folder / ".git")):
        return False
    return (folder / ".gitignore").is_file()


def _write(path: Path, text: str, replace: bool) -> bool:
    """Write `text` at 0700. A new file is created exclusively (never over
    anything, never through a link); `replace` swaps a managed older text by
    a temp sibling and `os.replace`."""
    data = text.encode("utf-8")
    if not replace:
        try:
            fd = os.open(str(path),
                         os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                         0o700)
        except FileExistsError:
            return False
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
        os.chmod(str(path), 0o700)
        return True
    tmp = path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    try:
        fd = os.open(str(tmp), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o700)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
        os.chmod(str(tmp), 0o700)
        os.replace(str(tmp), str(path))
        return True
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def ensure(root: str) -> list:
    """Give one enrolled project Dark Army's default scripts where it has
    none, and bring an unedited older default up to date. The lines written,
    for the log; `[]` when nothing changed or the folder is not fit."""
    out = []
    try:
        base = Path(str(root))
        folder = base / ".dark-army"
        if not _folder_ok(folder):
            return out
        for rel, texts in _TEXTS.items():
            path = base / rel
            current = texts[-1]
            if not os.path.lexists(str(path)):
                if _write(path, current, replace=False):
                    out.append(f"{base.name}: wrote Dark Army's default {path.name}")
                continue
            if os.path.islink(str(path)) or not path.is_file():
                continue
            data = _read(str(path))
            older = [t.encode("utf-8") for t in texts[:-1]]
            if data in older and _write(path, current, replace=True):
                out.append(f"{base.name}: updated Dark Army's default {path.name}")
    except Exception:
        logger.info("could not write the default scripts in %s", root,
                    exc_info=True)
    return out


def ensure_all(roots, skip=()) -> list:
    """`ensure` for every enrolled root except those in `skip` (Dark Army's
    own checkout, whose merges follow its own rules)."""
    skipped = {str(s) for s in skip if s}
    out = []
    for root in sorted({str(r) for r in roots if r}):
        if root in skipped:
            continue
        out.extend(ensure(root))
    return out
