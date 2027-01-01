# host/dark_army_menubar/pack_install.py
"""The only module in ``host/`` that writes into a project root.

(Its one writer beyond the pack is ``write_flags_file``: the single file
``.dark-army/flags.json``, outside ``PACK_DESTINATIONS``.)

One allowlist, re-checked at the instant of the write: the project is still
enrolled, the destination is still inside it, and it is not Dark Army's own
checkout. Content-compared first, then a unique temp sibling + ``os.replace``.
"""

from __future__ import annotations

import hashlib
import logging
import os
import stat
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

from dark_army_daemon import ask_rows, enrollment, paths, workspace
from dark_army_menubar import dev_build, pack_gitignore, pack_ledger, pack_render

logger = logging.getLogger("dark-army.menubar")

PACK_DESTINATIONS = (
    ".claude/leads/",
    ".claude/agents/",
    ".claude/skills/",
    ".claude/review.md",
    ".claude/settings.json",
    ".agents/skills/",
    ".codex/agents/",
    ".codex/config.toml",
    ".grok/agents/",
    ".grok/config.toml",
    ".github/workflows/",
    "scripts/",
    "design/",
    "docs/context.md",
    "CLAUDE.md",
    "AGENTS.md",
    "GEMINI.md",
    "plans/.gitkeep",
    ".gitignore",
)

#: The project's ignore file. Not rendered: the pack *offers* lines into it
#: (`_offer_gitignore`), once per line per project, and never rewrites it.
GITIGNORE_KEY = ".gitignore"

#: The one file outside `PACK_DESTINATIONS` this module writes: a project's
#: feature-flag answers (`feature_flags.project_file`), in the private
#: `.dark-army/` folder enrolment made, which ignores itself. Never a pack
#: file: it is not copied into card worktrees and never deleted as a stray.
FLAGS_FILE_KEY = ".dark-army/flags.json"

#: Written only where the project does not already have the file. The
#: project's own copy is never compared and never replaced.
#:
#: The knowledge skill is *seed material*, not managed text: a project answers
#: its own questions, and a resync that reinstated the shipped catalogue would
#: throw those edits away. The cost is the other half of that bargain — a later
#: fix to the shipped skill never reaches a project that already has it, and
#: the escape hatch is deleting the file so the next resync re-seeds it. The
#: skill's own header says so.
#:
#: The `.agents` mirror keys are listed because `pack_render.mirror_skills`
#: synthesises them from the `.claude` copy: without them a resync would
#: rewrite the mirror from the shipped text while leaving the canonical copy
#: alone, which is the same clobber one directory over.
SEED_ONCE_KEYS = frozenset({
    ".claude/skills/knowledge/SKILL.md",
    ".claude/skills/knowledge/questions.md",
    ".agents/skills/knowledge/SKILL.md",
    ".agents/skills/knowledge/questions.md",
    ".agents/skills/knowledge/agents/openai.yaml",
})

#: Whole folders written only when absent, file by file: the design kit
#: (`docs/agent-pack.md`, *The design kit*). A project that has its own look
#: deletes or edits these and the pack never puts them back over its work.
SEED_ONCE_PREFIXES = ("design/",)


def is_seed_once(key: str) -> bool:
    return key in SEED_ONCE_KEYS or key.startswith(SEED_ONCE_PREFIXES)


#: Folders a look-detection walk never enters: build output, dependencies,
#: the pack's own kit and Dark Army's card worktrees.
_LOOK_SKIP_DIRS = frozenset({
    ".git", ".build", "build", "DerivedData", "Pods", "Carthage", "node_modules",
    ".next", "dist", "out", ".worktrees", "design", "vendor", ".venv", ".swiftpm",
})
_LOOK_WALK_LIMIT = 20000


def _has_look(root: str, kit: str) -> bool:
    """Whether the project already defines its own look for ``kit``
    (``apple`` or ``web``): a `Theme.swift` or a `*Tokens*.swift` for Apple;
    a tailwind config with a theme, or a tokens / theme stylesheet, for web.
    Bounded and read-only; an unreadable file counts as no evidence."""
    seen = 0
    for here, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _LOOK_SKIP_DIRS]
        for name in files:
            seen += 1
            if seen > _LOOK_WALK_LIMIT:
                return False
            low = name.lower()
            if kit == "apple":
                if name == "Theme.swift" or (low.endswith(".swift") and "tokens" in low):
                    return True
            elif low.endswith(".css") and ("tokens" in low or "theme" in low):
                return True
            elif low.startswith("tailwind.config."):
                try:
                    text = (Path(here) / name).read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                if "theme" in text:
                    return True
    return False


def _kit_of(key: str) -> str:
    """``apple`` / ``web`` for a design-kit key, else ``""``."""
    parts = key.split("/")
    return parts[1] if len(parts) > 2 and parts[0] == "design" else ""


def _kit_marker(kit: str) -> str:
    return f"design-kit:{kit}"


SELF_MARKER = Path("host") / "build.sh"
SYNC_BUDGET_SECONDS = 20.0
_FILE_MODE = 0o644
_EXEC_MODE = 0o755
# Generated mirrors/shims a profile switch may prune. Canonical `.claude/`
# trees and `.github/workflows` are not in this list: a hand-added agent,
# a gitnexus-* skill, or a local workflow must survive a resync.
GENERATED_TREES = (
    ".agents/skills",
    ".codex/agents",
    ".grok/agents",
)
_RESYNC_LOCK = threading.Lock()
#: Set by a call that found a pass running; that pass then runs once more.
#: Read and written under `_RESYNC_GUARD`, with the release, so no request
#: lands in the gap between a pass's last check and its release.
_RESYNC_AGAIN = False
_RESYNC_GUARD = threading.Lock()
_ROOT_LOCKS_GUARD = threading.Lock()
_ROOT_LOCKS: dict[str, threading.Lock] = {}


def is_pack_path(key: str) -> bool:
    """Whether ``key`` is a pack-owned path (the daemon's card worktrees
    carry these, never the constant itself)."""
    return _admissible(key)


def is_carried_pack_path(key: str) -> bool:
    """Whether a card's worktree may carry ``key`` from the main checkout.

    A pack path, except the files the project fills in itself
    (`pack_render.PROJECT_FILLED_KEYS`): agents edit those as ordinary
    project docs, and a carried copy is skip-worktree, so an agent's edit
    to it would never be committed and would refuse the card's merge. The
    design kit is the same: the project's once seeded."""
    return (is_pack_path(key) and key not in pack_render.PROJECT_FILLED_KEYS
            and not key.startswith(SEED_ONCE_PREFIXES))


def pack_pathspecs() -> tuple:
    """Each destination with its trailing ``/`` stripped — the pathspecs a
    ``git status`` over the pack takes."""
    return tuple(d.rstrip("/") for d in PACK_DESTINATIONS)


def _admissible(key: str) -> bool:
    """Relative, no ``..``, no leading ``/``, and inside the allowlist."""
    if not key or key.startswith("/") or key.startswith("\\"):
        return False
    parts = Path(key).parts
    if ".." in parts or (parts and parts[0] == "/"):
        return False
    posix = Path(key).as_posix()
    for dest in PACK_DESTINATIONS:
        if dest.endswith("/"):
            if posix == dest.rstrip("/") or posix.startswith(dest):
                return True
        elif posix == dest:
            return True
    return False


def _destination(root: str, key: str) -> Optional[Path]:
    """Real path of ``root/key``, or None if it escapes the project."""
    joined = os.path.realpath(os.path.join(root, key))
    try:
        folder = enrollment.normalise(root)
    except (OSError, ValueError):
        return None
    if not workspace._contains(folder, joined):
        return None
    return Path(joined)


def _is_bobs_own(root: str) -> bool:
    """True when ``root`` is Dark Army's own checkout.

    Two checks because ``find_repo_root()`` returns None for an installed
    release with no source stamp, and the marker is that function's own rule.
    """
    try:
        here = Path(enrollment.normalise(root))
    except (OSError, ValueError):
        here = Path(root)
    if (here / SELF_MARKER).is_file():
        return True
    repo = dev_build.find_repo_root()
    if repo is None:
        return False
    try:
        return enrollment.normalise(str(here)) == enrollment.normalise(str(repo))
    except (OSError, ValueError):
        return here.resolve() == repo.resolve()


def self_roots(candidates=None) -> list[str]:
    """Enrolled (or supplied) roots the write path would refuse as its own."""
    if candidates is None:
        try:
            candidates = enrollment.enrolled_roots()
        except Exception:
            candidates = []
    out = []
    for raw in candidates:
        try:
            folder = enrollment.normalise(str(raw))
        except (OSError, ValueError):
            continue
        if folder and _is_bobs_own(folder):
            out.append(folder)
    return sorted(set(out))


def _root_lock(root: str) -> threading.Lock:
    with _ROOT_LOCKS_GUARD:
        lock = _ROOT_LOCKS.get(root)
        if lock is None:
            lock = threading.Lock()
            _ROOT_LOCKS[root] = lock
        return lock


def _begin_write(root: str, *, wait: bool) -> bool:
    lock = _root_lock(root)
    if wait:
        lock.acquire()
        return True
    return lock.acquire(blocking=False)


def _end_write(root: str) -> None:
    try:
        _root_lock(root).release()
    except RuntimeError:
        pass


def user_profiles_dir() -> Path:
    """Where the person's own profiles live, read at call time so a test's
    patched ``paths`` is the one used. Dark Army never writes here."""
    return Path(paths.USER_PROFILES_PATH)


def _looks_like_pack(path: Path) -> bool:
    return path.is_dir() and (path / "template" / "CLAUDE.md").is_file()


def pack_root() -> Optional[Path]:
    """The vendored tree: bundle Resources, then package data, then checkout.

    None means leave every project alone — same posture as a missing close-out
    script.
    """
    bundle = dev_build.bundle_path()
    if bundle is not None:
        hit = bundle / "Contents" / "Resources" / "agent_pack"
        if _looks_like_pack(hit):
            return hit
    try:
        import importlib.resources
        packaged = importlib.resources.files("dark_army_menubar") / "agent_pack"
        as_path = Path(str(packaged))
        if _looks_like_pack(as_path):
            return as_path
    except Exception:
        pass
    repo = dev_build.find_repo_root()
    if repo is not None:
        hit = repo / "host" / "dark_army_menubar" / "agent_pack"
        if _looks_like_pack(hit):
            return hit
    local = pack_render.vendor_dir()
    if _looks_like_pack(local):
        return local
    return None


def _atomic_write(dest: Path, data: bytes, mode: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        dir=str(dest.parent), prefix=dest.name + ".", suffix=".tmp")
    try:
        os.write(fd, data)
        os.fsync(fd)
        os.fchmod(fd, mode)
        os.close(fd)
        fd = -1
        os.replace(tmp, str(dest))
    except BaseException:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _already_current(dest: Path, data: bytes, mode: int) -> bool:
    try:
        if not dest.is_file() or dest.read_bytes() != data:
            return False
        current = dest.stat().st_mode & 0o777
        if current == mode:
            return True
        os.chmod(dest, mode)
        return True
    except OSError:
        return False


def _write_one(root: str, key: str, data: bytes, mode: int) -> bool:
    """Write ``key`` if it changed. True when a replace happened."""
    if not _admissible(key):
        logger.warning("agent pack refused a path outside the allowlist: %s", key)
        return False
    dest = _destination(root, key)
    if dest is None:
        logger.warning("agent pack refused a path that escaped %s: %s", root, key)
        return False
    if _already_current(dest, data, mode):
        return False
    _atomic_write(dest, data, mode)
    return True


def write_flags_file(root: str, data: bytes) -> str:
    """Write ``root``'s feature-flag answers: ``"written"``, ``"unchanged"``
    or a refusal word (``"not-enrolled"``, ``"home"``, ``"own-checkout"``, ``"no-folder"``,
    ``"escaped"``, ``"busy"``, ``"error"``).

    The one writer into a project root besides the pack. Called on the
    daemon's executor only. Every check is made now, at the write: the root is
    enrolled (``enrolled_roots()``, never ``root_enrolled``), it is not Dark
    Army's own checkout, and its ``.dark-army`` folder exists, is a real
    directory and is not a symlink — this function never creates it (enrolment
    does), so a project with only the legacy folder is skipped until the key
    folders migrate. A pack install holding the root wins; the write waits for
    the next tick.
    """
    try:
        folder = enrollment.normalise(root)
    except (OSError, ValueError):
        return "not-enrolled"
    if not folder or folder not in enrollment.enrolled_roots():
        return "not-enrolled"
    # The two roots migrate_key_folders refuses: a hand-edited ledger naming
    # them must not get a file written into the state folder.
    try:
        home = os.path.realpath(str(Path.home()))
    except (OSError, RuntimeError):
        home = ""
    if folder == os.sep or os.path.realpath(folder) in (os.sep, home):
        return "home"
    if _is_bobs_own(folder):
        return "own-checkout"
    key_dir = os.path.join(folder, os.path.dirname(FLAGS_FILE_KEY))
    if os.path.islink(key_dir) or not os.path.isdir(key_dir):
        return "no-folder"
    dest = _destination(folder, FLAGS_FILE_KEY)
    if dest is None or os.path.islink(os.path.join(folder, FLAGS_FILE_KEY)):
        return "escaped"
    if str(dest.parent) != os.path.realpath(key_dir):
        return "escaped"
    if not _begin_write(folder, wait=False):
        return "busy"
    try:
        if _already_current(dest, data, 0o600):
            return "unchanged"
        _atomic_write(dest, data, 0o600)
        return "written"
    except OSError:
        logger.warning("could not write %s into %s", FLAGS_FILE_KEY, folder,
                       exc_info=True)
        return "error"
    finally:
        _end_write(folder)


def _owned_for(root: str, field: str = "settings_allow_owned") -> list[str]:
    row = pack_ledger.entry(root)
    if not row:
        return []
    owned = row.get(field) or []
    return [str(item) for item in owned]


def _offered_for(root: str) -> list[str]:
    row = pack_ledger.entry(root)
    if not row:
        return []
    return [str(item) for item in (row.get("gitignore_offered") or [])]


def _offer_gitignore(folder: str, lines: list[str],
                     offered: list[str]) -> tuple[list[str], str]:
    """Append the starter ignore lines the project lacks and was never offered.

    Returns (the offered list to record, a note). Only where the folder is a
    git repository (``.git`` a folder or a worktree's file); anywhere else
    nothing is created and the list stays as it was, so a folder that later
    becomes a repository gets the block on its next resync. On any failure
    the list comes back **unchanged**, so the same lines are offered again
    next launch, and the note says what went wrong.
    """
    offered = [str(item) for item in offered]
    if not (Path(folder) / ".git").exists():
        logger.debug("agent pack: %s is not a git repository; no .gitignore", folder)
        return offered, ""
    # Never follow a link: `_destination` resolves one, and a committed
    # `.gitignore -> .git/hooks/pre-commit` would get the block appended to
    # an executable hook inside the project. Same rule as `_unlink_strays`.
    if (Path(folder) / GITIGNORE_KEY).is_symlink():
        logger.warning("agent pack: %s/.gitignore is a link; left alone", folder)
        return offered, "could not place .gitignore"
    dest = _destination(folder, GITIGNORE_KEY) if _admissible(GITIGNORE_KEY) else None
    if dest is None:
        return offered, "could not place .gitignore"
    existing = ""
    mode = _FILE_MODE
    try:
        if dest.exists() and not dest.is_file():
            return offered, "could not read .gitignore"
        if dest.is_file():
            existing = dest.read_text(encoding="utf-8")
            mode = dest.stat().st_mode & 0o777
    except (OSError, UnicodeDecodeError):
        return offered, "could not read .gitignore"
    new_text, appended, now = pack_gitignore.merge(existing, lines, set(offered))
    if appended:
        try:
            _atomic_write(dest, new_text.encode("utf-8"), mode)
        except OSError:
            logger.warning("agent pack could not write %s", dest)
            return offered, "could not write .gitignore"
    return sorted(set(offered) | set(now)), ""


def _with_note(result: str, note: str) -> str:
    return f"{result}; {note}" if note else result


def _is_gitnexus_skill(rel: str) -> bool:
    parts = Path(rel).parts
    return (
        len(parts) >= 3
        and parts[0] == ".agents"
        and parts[1] == "skills"
        and parts[2].startswith(pack_render.SKIP_SKILL_PREFIX)
    )


def _unlink_strays(root: str, mapping: dict[str, bytes],
                   digests: Optional[dict] = None,
                   older_pass_at: float = 0.0, prefix: str = "") -> None:
    """Drop generated mirrors the new profile no longer owns.

    Upstream's stray/orphan deletion for `.agents/skills`, `.codex/agents`
    and `.grok/agents` only. Never follows a symlink out of the project. A
    leftover is deleted only while it is still the pack's (`digests`, or the
    time rule), so one the project changed or added stays; the retired
    `/ship` mirror goes as before. With no ``digests`` nothing is deleted.
    """
    if digests is None:
        return
    expected = set(mapping)
    try:
        folder = enrollment.normalise(root)
    except (OSError, ValueError):
        return
    base = Path(folder)
    for tree in GENERATED_TREES:
        raw = base / tree
        if raw.is_symlink():
            continue
        dest = _destination(root, tree)
        if dest is None or not dest.is_dir() or dest.is_symlink():
            continue
        for dirpath, dirnames, filenames in os.walk(str(dest), followlinks=False):
            dirnames[:] = [
                name for name in dirnames
                if not Path(dirpath, name).is_symlink()
                and not (
                    tree == ".agents/skills"
                    and name.startswith(pack_render.SKIP_SKILL_PREFIX)
                )
            ]
            for name in filenames:
                path = Path(dirpath) / name
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    rel = path.resolve().relative_to(base).as_posix()
                except (ValueError, OSError):
                    continue
                if rel in expected or not _admissible(rel):
                    continue
                if _is_gitnexus_skill(rel):
                    continue
                admitted = _destination(root, rel)
                if admitted is None:
                    continue
                try:
                    if admitted.resolve() != path.resolve():
                        continue
                except OSError:
                    continue
                if not rel.startswith(RETIRED_MIRROR_DIR + "/"):
                    data = _read_current(path)
                    if data is None:
                        continue
                    if (pack_render.pack_digest(rel, data) != digests.get(rel)
                            and not _untouched_since(
                                root, rel, older_pass_at, prefix)):
                        continue
                try:
                    path.unlink()
                except OSError:
                    logger.warning(
                        "agent pack could not remove a leftover: %s", rel)
                    continue
                digests.pop(rel, None)


def _unlink_stale_leads(root: str, mapping: dict[str, bytes],
                        source: Optional[Path],
                        recorded: Optional[dict] = None) -> None:
    """Remove `.claude/leads/*.md` the new render no longer ships — only
    when the file's bytes are a brief the pack itself wrote
    (`pack_render.shipped_lead_digests`), or one this project's ledger
    records it wrote there (a mix's joined lead is in no shipped set). A lead
    somebody wrote or edited has other bytes and stays. Never follows a
    symlink."""
    try:
        folder = enrollment.normalise(root)
    except (OSError, ValueError):
        return
    base = Path(folder)
    leads = base / ".claude" / "leads"
    if leads.is_symlink() or (base / ".claude").is_symlink() or not leads.is_dir():
        return
    digests = None
    for path in sorted(leads.glob("*.md")):
        rel = f"{pack_render.LEADS_DIR}{path.name}"
        if rel in mapping or path.is_symlink() or not path.is_file():
            continue
        if digests is None:
            digests = pack_render.shipped_lead_digests(source, user_profiles_dir())
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if (hashlib.sha256(data).hexdigest() not in digests
                and (recorded or {}).get(rel)
                != pack_render.pack_digest(rel, data)):
            continue
        admitted = _destination(root, rel)
        if admitted is None or admitted != path.resolve():
            continue
        try:
            path.unlink()
        except OSError:
            logger.warning("agent pack could not remove a leftover lead: %s", rel)


#: The skill folder the pack wrote before 28 Nov 2026, when the skill was
#: renamed `/buildidea` because Claude Code took `/ship` for its own command.
#: `.agents/skills/ship/` is a generated mirror and `_unlink_strays` already
#: drops it; the canonical `.claude/` copy is not swept by that pass, and left
#: in place it would keep offering a second `/ship` beside Claude Code's.
RETIRED_SKILL_DIR = ".claude/skills/ship"
RETIRED_MIRROR_DIR = ".agents/skills/ship"
NEW_SKILL_DIR = ".claude/skills/buildidea"
#: Files the pack wrote there that no render carries any more. Deleted even
#: though the new folder has no counterpart: they were never the project's.
RETIRED_ONLY_FILES = frozenset({"references/scout.md", "agents/openai.yaml"})


def _unlink_retired_skill(root: str, mapping: dict[str, bytes]) -> None:
    """Retire the pre-rename `/ship` skill folder once `/buildidea` has landed.

    In `.claude/skills/ship/`, a file this render writes under
    `.claude/skills/buildidea/` is deleted (the new copy replaces it), as is
    one in `RETIRED_ONLY_FILES`. Anything else — a project's own preflight
    from a profile this Mac does not have, a banner the project added — is
    **moved** to the same place under `buildidea/`, never deleted, and left
    where it is when that place is taken. The `.agents` mirror's files are
    gone already (`_unlink_strays`); only its empty folders are removed.
    Regular files inside the project only, never through a symlink, and
    nothing at all unless this render carries the new skill.

    Not under the keep rule: the folder was renamed on 28 Nov 2026, no digest
    for it ever existed, a project installed since never had it, and keeping
    it would bring back a second `/ship`."""
    if f"{NEW_SKILL_DIR}/SKILL.md" not in mapping:
        return
    try:
        folder = enrollment.normalise(root)
    except (OSError, ValueError):
        return
    base = Path(folder)
    old = base / RETIRED_SKILL_DIR
    if _walkable(old):
        for path, rel in _regular_files(old):
            if _destination(root, f"{RETIRED_SKILL_DIR}/{rel}") != path.resolve():
                continue
            new_key = f"{NEW_SKILL_DIR}/{rel}"
            try:
                if new_key in mapping or rel in RETIRED_ONLY_FILES:
                    path.unlink()
                    continue
                target = _destination(root, new_key)
                if target is None or target.exists() or target.is_symlink():
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(path, target)
            except OSError:
                logger.warning(
                    "agent pack could not retire a skill file: %s", rel)
    for tree in (old, base / RETIRED_MIRROR_DIR):
        if _walkable(tree):
            _remove_empty_folders(tree)


def _walkable(tree: Path) -> bool:
    chain = (tree.parent.parent, tree.parent, tree)
    return tree.is_dir() and not any(p.is_symlink() for p in chain)


def _regular_files(tree: Path):
    for dirpath, dirnames, filenames in os.walk(str(tree), followlinks=False):
        dirnames[:] = [n for n in dirnames if not Path(dirpath, n).is_symlink()]
        for name in filenames:
            path = Path(dirpath) / name
            if not path.is_symlink() and path.is_file():
                yield path, path.relative_to(tree).as_posix()


def _remove_empty_folders(tree: Path) -> None:
    walked = [row[0] for row in os.walk(str(tree), followlinks=False)]
    for dirpath in sorted(walked, key=len, reverse=True):
        try:
            Path(dirpath).rmdir()
        except OSError:
            pass  # not empty: something the project put there stays


def _deleted_by_project(root: str, mapping: dict[str, bytes]) -> set[str]:
    """The pack keys absent from ``root`` that the project deleted in a commit.

    A pack file the project removed and committed the removal of is its
    decision, and the pack never writes it back: magpie dropped the web
    preflight profile and the web-app workflows (c9b3269, 20 Dec 2026) and
    the next resync re-seeded them and `commit_new_files` committed them on
    main, turning its own guard tests and CI red. A file deleted and not yet
    committed is still re-seeded (the fresh-copy escape hatch). Git is asked
    about the absent keys only: a failed history read holds nothing back, and
    a failed ``HEAD`` read holds every file the history named.
    """
    if not os.path.lexists(os.path.join(root, ".git")):
        return set()
    absent = set()
    for key in mapping:
        dest = _destination(root, key)
        if dest is not None and not os.path.lexists(dest):
            absent.add(key)
    if not absent:
        return set()
    got = enrollment._run_git(Path(root), [
        "--literal-pathspecs", "log", "--diff-filter=D", "--name-only",
        "--format=", "-z", "HEAD", "--", *sorted(absent)], timeout=20.0)
    if got is None or enrollment._timed_out(got) or got[0] != 0:
        return set()
    deleted = {name.strip() for name in got[1].split("\0")} & absent
    if not deleted:
        return set()
    # History also names a file deleted once and added again later; one that
    # HEAD still holds is not the project's decision to do without it.
    got = enrollment._run_git(Path(root), [
        "--literal-pathspecs", "ls-tree", "-z", "--name-only", "HEAD", "--",
        *sorted(deleted)], timeout=20.0)
    if got is None or enrollment._timed_out(got) or got[0] != 0:
        # Cannot tell which came back: hold every one, the safe way round.
        return deleted
    return deleted - {name.strip() for name in got[1].split("\0")}


#: Told how many kept files the kit has another version of, when that list
#: changes. Set by the app; called on the pack worker.
_KEPT_REPORTER = None


def set_kept_reporter(reporter) -> None:
    global _KEPT_REPORTER
    _KEPT_REPORTER = reporter


#: Told how each install press ended: ``(profile, outcome)`` with outcome
#: ``installed``, ``clash`` or ``failed``. Set by the app; called on the pack
#: worker, never by a launch resync.
_INSTALL_REPORTER = None


def set_install_reporter(reporter) -> None:
    global _INSTALL_REPORTER
    _INSTALL_REPORTER = reporter


def _report_install(profile: str, outcome: str) -> None:
    if _INSTALL_REPORTER is None:
        return
    try:
        _INSTALL_REPORTER(profile, outcome)
    except Exception:
        logger.exception("agent pack: the install reporter failed")


def older_pass_at(row) -> float:
    """When an older build last synced this project, or 0.0 when the last
    pass was one that records digests, or did not end well."""
    if not isinstance(row, dict):
        return 0.0
    try:
        last = float(row.get("last_sync_at") or 0.0)
        own = float(row.get("digests_sync_at") or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if last <= 0 or last == own:
        return 0.0
    if not str(row.get("last_result") or "").startswith("ok"):
        return 0.0
    return last


def _untouched_since(root: str, key: str, when: float, prefix: str) -> bool:
    """The one-time rule for a project installed before every file had a
    digest: not modified, moved or replaced since an older build's last pass.
    Never for a file those builds already protected, a link, or anything they
    did not ship."""
    if when <= 0:
        return False
    if (key in pack_render.PROJECT_FILLED_KEYS
            or pack_render.project_adapted(key) or is_seed_once(key)
            or not pack_render.pre_digest_scope(key, prefix)):
        return False
    try:
        info = os.lstat(os.path.join(root, key))
    except OSError:
        return False
    return (stat.S_ISREG(info.st_mode)
            and max(info.st_mtime, info.st_ctime) <= when)


def _read_current(path: Path) -> Optional[bytes]:
    """The bytes there now; None where there is nothing, or nothing that can
    be read."""
    try:
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


class _Plan:
    """What `_classify` decided: the bytes it saw, the keys it keeps and the
    keys replaced on the time rule alone."""

    def __init__(self) -> None:
        self.seen: dict[str, Optional[bytes]] = {}
        self.kept: set[str] = set()
        self.by_time: set[str] = set()
        self.pack: set[str] = set()


def _classify(root: str, mapping: dict[str, bytes], digests: dict,
              older: float, prefix: str, skipped: set) -> _Plan:
    """**The keep rule.** A pack file is replaced only while it is still the
    pack's: absent, equal to today's render, the bytes last recorded, or (one
    time) untouched since an older build's last pass. Anything else is the
    project's. A kept skill file also holds its twin, so the two copies never
    drift apart because of a refresh."""
    plan = _Plan()
    for key, data in mapping.items():
        if (key in skipped or is_seed_once(key)
                or key == pack_render.SETTINGS_KEY
                or key in pack_render.SETTINGS_OWNED_KEYS
                or key in pack_render.PROJECT_FILLED_KEYS):
            continue
        dest = _destination(root, key)
        if dest is None:
            continue
        if not dest.exists():
            plan.seen[key] = None
            continue
        current = _read_current(dest)
        if current is None:
            plan.kept.add(key)
            continue
        plan.seen[key] = current
        spliced = key in pack_render.SPLICED_KEYS
        have = pack_render.pack_digest(key, current)
        if spliced and not have:
            continue
        fresh = pack_render.pack_digest(
            key, pack_render.splice(b"", data) if spliced else data)
        if have == fresh:
            plan.pack.add(key)
        elif have == digests.get(key):
            continue
        elif _untouched_since(root, key, older, prefix):
            plan.by_time.add(key)
        else:
            plan.kept.add(key)
    for key in sorted(plan.kept):
        twin = pack_render.skill_twin(key)
        if (not twin or twin not in mapping or twin in plan.pack
                or twin in plan.kept or plan.seen.get(twin) is None):
            continue
        if twin in plan.by_time:
            # Judged the pack's this once: record it, or the next pass, with
            # the time rule off, would hold it for good.
            plan.by_time.discard(twin)
            digests[twin] = pack_render.pack_digest(twin, plan.seen[twin])
        plan.kept.add(twin)
    return plan


def _is_behind(key: str, data: bytes, digests: dict) -> bool:
    """Whether the kit has another version than the one ``key`` was edited
    from, or that cannot be known."""
    if key in pack_render.SPLICED_KEYS:
        data = pack_render.splice(b"", data)
    return digests.get(key) != pack_render.pack_digest(key, data)


def _ask_note(folder: str) -> str:
    """The project's ask rows that guard its own script and also stop reading,
    for Settings. A failure gives no note and never fails the pack."""
    try:
        found = ask_rows.wide_scripts(folder)
        if not found:
            return ""
        names = list(dict.fromkeys(name for _, name in found))
        shown = ", ".join(names[:3])
        if len(names) > 3:
            shown += f" and {len(names) - 3} more"
        rules = ("1 permission rule also stops" if len(found) == 1
                 else f"{len(found)} permission rules also stop")
        return f"{rules} reading: {shown}"
    except Exception:
        logger.debug("could not look at the ask rows", exc_info=True)
        return ""


def _kept_note(behind: list[str]) -> str:
    """The words Settings draws; a skill's two copies count once."""
    names = []
    listed = set(behind)
    for key in sorted(behind):
        twin = pack_render.skill_twin(key)
        if twin in listed:
            if key.startswith(".claude/"):
                names.append(f"{key} and its .agents copy")
            continue
        names.append(key)
    if not names:
        return ""
    shown = ", ".join(names[:3])
    if len(names) > 3:
        shown += f" and {len(names) - 3} more"
    how = "delete and re-sync to take it"
    # A spliced file holds the project's own text around the block, so all of
    # them are named, shown above or not.
    spliced = sorted(listed & pack_render.SPLICED_KEYS)
    if spliced:
        how += f"; in {', '.join(spliced)} delete only the Dark Army block"
    return (f"kept {len(names)} changed file(s), the agent pack has another version: "
            f"{shown} ({how})")


def _say_kept(folder: str, before: list, behind: list) -> None:
    if behind:
        logger.info("agent pack: %s keeps %d file(s) it has another "
                    "version of: %s", Path(folder).name, len(behind),
                    ", ".join(behind))
    if list(before) == list(behind) or _KEPT_REPORTER is None:
        return
    try:
        _KEPT_REPORTER(len(behind))
    except Exception:
        logger.debug("agent pack: the kept-files reporter failed",
                     exc_info=True)


def _write_render(
    root: str,
    mapping: dict[str, bytes],
    *,
    owned: list[str],
    owned_deny: Optional[list[str]] = None,
    digests: Optional[dict] = None,
    older_pass_at: float = 0.0,
    prefix: str = "",
    kept: Optional[dict] = None,
) -> tuple[int, list[str], list[str], str]:
    """Write ``mapping`` into ``root``.

    Returns (wrote, new_owned, new_owned_deny, note): the settings rows the
    pack owns after this write, allow and deny, for the ledger.

    ``digests`` is the ledger row's ``pack_digests`` (key -> what the pack
    last wrote there, `pack_render.pack_digest`), updated in place for every
    file the pack still owns. A file it no longer owns is left (`_classify`);
    ``kept``, when given, gets ``keys`` (left by the whole-file rule) and
    ``behind`` (those of them the kit has another version of).
    """
    executables = pack_render.executable_keys(mapping)
    wrote = 0
    note = ""
    new_owned = list(owned)
    new_owned_deny = list(owned_deny or [])
    if digests is None:
        digests = {}
    # The design kit is written once per project: the ledger remembers it
    # (`pack_digests["design-kit:<kit>"]`), so a project that deletes `design/`
    # never gets it back, and a project with a look of its own never gets one.
    kits = {k for k in map(_kit_of, mapping) if k}
    skip_kits = set()
    for kit in kits:
        if _kit_marker(kit) in digests:
            skip_kits.add(kit)
        elif _has_look(root, kit):
            skip_kits.add(kit)
            digests[_kit_marker(kit)] = "own-look"
    deleted = _deleted_by_project(root, mapping)
    skipped = deleted | {k for k in mapping if _kit_of(k) in skip_kits}
    plan = _classify(root, mapping, digests, older_pass_at, prefix, skipped)
    if kept is not None:
        kept["keys"] = set(plan.kept)
        kept["behind"] = sorted(
            k for k in plan.kept if _is_behind(k, mapping[k], digests))
    by_time = 0
    for key, data in mapping.items():
        if key in skipped:
            continue
        payload = data
        if key in pack_render.PROJECT_FILLED_KEYS:
            dest = _destination(root, key)
            existing = b""
            if dest is not None and dest.is_file():
                try:
                    existing = dest.read_bytes()
                except OSError:
                    # Unreadable is not "absent": writing over a file we
                    # could not look at is the clobber this rule prevents.
                    continue
            fresh = pack_render.managed_digest(pack_render.splice(b"", data))
            current = pack_render.managed_digest(existing)
            if current and current != fresh and current != digests.get(key):
                # The project filled the template in. Its answers stand.
                continue
            if not current and existing.strip():
                # No markers at all: the project wrote its own file, or took
                # the markers out to own it. Never splice the blanks back
                # above its text — magpie's resync did that on every pass
                # (19 Dec 2026), the dirty file was carried into each card
                # folder, swallowed the agents' own edits to it and refused
                # every autopilot merge. Deleting the file re-seeds it.
                digests.pop(key, None)
                continue
            # Absent, or still the bytes the pack last wrote: the pack
            # writes, and owns, it. Recorded only once the write went
            # through: a pass that raises saves these records, and a record
            # of bytes never written would read the old ones as the project's.
            if _write_one(root, key, pack_render.splice(existing, data),
                          _FILE_MODE):
                wrote += 1
            digests[key] = fresh
            continue
        if is_seed_once(key):
            # Above the splice and settings forks: seeding is a
            # decision about whether to write at all, and it must not be
            # reachable past a fork that has already merged something.
            #
            # `exists()` rather than `is_file()`: a directory sitting at that
            # path is also "already present" and must not be replaced.
            # `_destination` realpaths, so a *symlink* is judged by its target
            # — a link to a real file reads as present and is left alone. The
            # one gap that leaves is a **broken** link, which both predicates
            # call absent: there the seed proceeds and writes the link's
            # missing target, which `_destination` has already confirmed is
            # inside the project. Recorded rather than left accidental
            # (`test_knowledge_pack_seed.py`); a broken link in a skill folder
            # is already a project that needs a person.
            dest = _destination(root, key)
            if dest is None or dest.exists():
                continue
        if key in plan.seen or key in plan.kept:
            if key in plan.kept and not pack_render.is_brief(key):
                continue
            dest = _destination(root, key)
            if dest is None:
                continue
            existing = plan.seen.get(key)
            # Looked at again just before replacing: a file written since the
            # check waits for the next pass.
            if _read_current(dest) != existing:
                if kept is not None:
                    # Somebody else's bytes now: not to be committed as ours.
                    kept["keys"].add(key)
                continue
            if key in plan.kept:
                if existing is None:
                    continue
                payload = pack_render.carry_pins(key, existing, data)
                if payload != existing and _write_one(
                        root, key, payload, _FILE_MODE):
                    wrote += 1
                continue
            if key in pack_render.SPLICED_KEYS:
                payload = pack_render.splice(existing or b"", data)
        elif key in pack_render.SETTINGS_OWNED_KEYS:
            dest = _destination(root, key)
            existing = None if dest is None else _read_current(dest)
            if (existing is not None and existing != data
                    and key == pack_render.WORKERS_KEY
                    and pack_render.file_digest(existing) != digests.get(key)):
                logger.info("agent pack: replaced a changed %s; Settings "
                            "owns it", key)
        elif key == pack_render.SETTINGS_KEY:
            dest = _destination(root, key)
            if dest is not None and dest.is_file():
                try:
                    existing = dest.read_bytes()
                except OSError:
                    existing = b""
                try:
                    payload, new_owned, new_owned_deny = (
                        pack_render.merge_settings(
                            existing, data, owned, owned_deny))
                except pack_render.PackRenderError as exc:
                    note = str(exc)
                    continue
            else:
                new_owned = pack_render.settings_allow_rows(data)
                new_owned_deny = pack_render.settings_deny_rows(data)
        mode = _EXEC_MODE if key in executables else _FILE_MODE
        if _write_one(root, key, payload, mode):
            wrote += 1
            if key in plan.by_time:
                by_time += 1
        # Recorded only now, once the write went through or the bytes were
        # already right. A kept file never gets here, so its old record stays.
        if (key != pack_render.SETTINGS_KEY and not is_seed_once(key)
                and _admissible(key) and _destination(root, key) is not None):
            digests[key] = pack_render.pack_digest(
                key, pack_render.splice(b"", data)
                if key in pack_render.SPLICED_KEYS else data)
    if by_time:
        logger.info("agent pack: %s: replaced %d file(s) untouched since an "
                    "older sync", Path(root).name, by_time)
    for kit in kits - skip_kits:
        digests[_kit_marker(kit)] = "seeded"
    return wrote, new_owned, new_owned_deny, note



def _gitignore_change_is_the_packs(folder: str, lines: list[str]) -> bool:
    """Whether every uncommitted line in `.gitignore` is one the pack offers,
    its header or a blank — so committing it takes nothing of the person's."""
    added = enrollment.uncommitted_additions(folder, GITIGNORE_KEY)
    if not added:
        return False
    ours = {pack_gitignore.canonical(line) for line in lines} - {""}
    for line in added:
        text = line.strip()
        if not text or text == pack_gitignore.HEADER:
            continue
        if pack_gitignore.canonical(text) not in ours:
            return False
    return True


def _commit_new_pack_files(folder: str, mapping: dict,
                           lines: list[str], kept=()) -> str:
    """Commit what the pack added (`enrollment.commit_new_files`): the
    rendered paths now untracked, and `.gitignore` when the pack's lines are
    its only uncommitted change. A note, "" for nothing. Never raises: a
    failed commit leaves the pack written, as before. ``kept`` files are the
    project's and are never committed under Dark Army's message."""
    # Only the top of a work tree is committed into: no `.git` here means no
    # git is run at all (a plain folder, or one inside a bigger repository).
    if not os.path.lexists(os.path.join(folder, ".git")):
        return ""
    try:
        also = ((GITIGNORE_KEY,)
                if _gitignore_change_is_the_packs(folder, lines) else ())
        return enrollment.commit_new_files(
            folder, [key for key in mapping
                     if _admissible(key) and key not in kept], also=also)
    except Exception:
        logger.exception("agent pack: could not commit the new files in %s",
                         folder)
        return ""


def detect_app(folder: str) -> str:
    """The Xcode project's name under ``ios/``, or "" when there is none.

    The ``{{APP}}`` placeholder names the .xcodeproj, the scheme and the
    entitlements files, and the renderer's fallback is the title-cased folder
    name — which is wrong the moment the app is not called after its repo
    (``finance-demo`` holding ``Ledgerly.xcodeproj`` gets its CI rewritten to
    ``FinanceDemo``, as a resync did to a sibling project twice, 2026-09-20/21).
    One project under ``ios/`` is the answer; zero or several means the
    renderer's fallback stands.
    """
    try:
        found = sorted(
            path.stem for path in (Path(folder) / "ios").glob("*.xcodeproj")
            if path.is_dir())
    except OSError:
        return ""
    return found[0] if len(found) == 1 else ""

def install_pack(
    root: str,
    profile: str,
    prefix: str,
    project: str,
    app: str = "",
    gitnexus_repo: str = "",
    models=None,
    efforts=None,
) -> tuple[bool, str, list[str]]:
    """Render and write one project. Returns (ok, detail, owned allow rows).

    ``models`` is the resolved per-role model table for this project
    (``agent_models.resolve``), handed straight to ``pack_render.render``;
    the renderer stays pure and this module reads no preference. ``efforts``
    is the same shape for the per-role effort table
    (``agent_models.resolve_efforts``); ``None`` renders no effort lines beyond
    the Codex shipped one.

    A mix is stored under its one canonical id, and the install reporter is
    told how this one ended.
    """
    profile = (pack_render.profile_id(pack_render.profile_ids(profile))
               or profile)
    try:
        result, clashed = _install_pack(
            root, profile, prefix, project, app=app,
            gitnexus_repo=gitnexus_repo, models=models, efforts=efforts)
    except Exception:
        _report_install(profile, "failed")
        raise
    _report_install(profile, "clash" if clashed else
                    "installed" if result[0] else "failed")
    return result


def _install_pack(root, profile, prefix, project, *, app, gitnexus_repo,
                  models, efforts) -> tuple[tuple, bool]:
    """``(install_pack's answer, whether a clash refused it)``."""
    try:
        folder = enrollment.normalise(root)
    except (OSError, ValueError):
        return (False, "that folder is not a project Dark Army can write into", []), False
    if not folder or not Path(folder).is_dir():
        return (False, "that folder is not a project Dark Army can write into", []), False
    if enrollment.root_enrolled(folder) != folder:
        return (False, "that project is not enrolled", []), False
    if _is_bobs_own(folder):
        return (False, (
            "Dark Army does not install the pack into its own project"
        ), []), False
    source = pack_root()
    if source is None:
        logger.warning("agent pack is not in this install; wrote nothing")
        return (False, "the agent pack is not in this install", []), False
    app = app or detect_app(folder)
    try:
        mapping = pack_render.render(
            profile, prefix, project, app=app,
            gitnexus_repo=gitnexus_repo, source=source, models=models,
            user_dir=user_profiles_dir(), efforts=efforts)
    except pack_render.PackClashError as exc:
        return (False, str(exc), []), True
    except pack_render.PackRenderError as exc:
        return (False, str(exc), []), False
    try:
        pack_ledger.reserve(
            folder, profile=profile, prefix=prefix, project=project,
            app=app, gitnexus_repo=gitnexus_repo)
    except pack_ledger.PackLedgerError as exc:
        return (False, str(exc), []), False
    _begin_write(folder, wait=True)
    try:
        if pack_ledger.entry(folder) is None:
            return (False, "that project is no longer syncing", []), False
        owned = _owned_for(folder)
        owned_deny = _owned_for(folder, "settings_deny_owned")
        offered = _offered_for(folder)
        row = pack_ledger.entry(folder)
        digests = pack_ledger.digests_of(row)
        older = older_pass_at(row)
        behind_before = list((row or {}).get("pack_behind") or [])
        kept: dict = {}
        ignore_note = ""
        try:
            wrote, new_owned, new_owned_deny, note = _write_render(
                folder, mapping, owned=owned, owned_deny=owned_deny,
                digests=digests, older_pass_at=older, prefix=prefix,
                kept=kept)
            if not note:
                _unlink_strays(folder, mapping, digests, older, prefix)
                _unlink_stale_leads(folder, mapping, source, digests)
                _unlink_retired_skill(folder, mapping)
                lines = pack_render.gitignore_lines(
                    profile, source, user_profiles_dir())
                offered, ignore_note = _offer_gitignore(folder, lines, offered)
                commit_note = _commit_new_pack_files(
                    folder, mapping, lines, kept["keys"])
                ignore_note = "; ".join(
                    n for n in (ignore_note, commit_note) if n)
        except Exception as exc:
            logger.exception("agent pack install into %s failed", folder)
            pack_ledger.update(folder, last_result="install failed",
                               pack_digests=digests)
            return (False, str(exc), owned), False
        ok = not note
        behind = kept.get("behind") or []
        said = "; ".join(n for n in (
            _kept_note(behind), _ask_note(folder), ignore_note) if n)
        detail = _with_note(
            note or ("updated" if wrote else "already in step"), said)
        last = _with_note(note or "ok", said)
        pack_ledger.update(
            folder, settings_allow_owned=new_owned,
            settings_deny_owned=new_owned_deny,
            gitignore_offered=offered, pack_digests=digests,
            last_result=last, pack_behind=behind, stamp_digests=True,
            after_steps=pack_render.after_steps_for(
                profile, source, user_profiles_dir()))
        _say_kept(folder, behind_before, behind)
        return (ok, detail, new_owned), False
    finally:
        _end_write(folder)


OWN_MODEL_GLOBS = (".claude/agents/bc-*.md", ".codex/agents/bc-*.toml",
                   ".grok/agents/bc-*.md")


def pin_own_checkout(root: str, models, efforts=None) -> list[str]:
    """Pin the Agent models setting into Dark Army's own checkout, in place.

    The pack never renders into its own project (`_is_bobs_own`), so before
    22 Sep 2026 its ``bc-*`` briefs carried no ``model:`` line and every role
    — planner, implementer, verifier, reviewers, on Claude, Codex and Grok —
    ran on whatever the parent session ran. This rewrites only the model
    line of each existing ``bc-*`` brief and shim
    (`pack_render.pin_own_models`); it creates no file, follows no
    link and touches nothing else. ``efforts`` (the resolved effort table, or
    ``None``) pins the one ``effort`` line of each in the same pass. Returns
    the project-relative paths it rewrote. Never raises."""
    try:
        folder = enrollment.normalise(root)
    except (OSError, ValueError):
        return []
    if not folder or not _is_bobs_own(folder) or not isinstance(models, dict):
        return []
    base = Path(folder)
    mapping: dict[str, bytes] = {}
    paths: dict[str, Path] = {}
    try:
        found = [p for pattern in OWN_MODEL_GLOBS for p in base.glob(pattern)]
        for path in found:
            if path.is_symlink() or not path.is_file():
                continue
            key = path.relative_to(base).as_posix()
            mapping[key] = path.read_bytes()
            paths[key] = path
    except OSError:
        logger.exception("agent models: could not read %s's own briefs", folder)
        return []
    changed = pack_render.pin_own_models(mapping, models, efforts=efforts)
    if not changed:
        return []
    if not _begin_write(folder, wait=False):
        logger.info("agent models: %s is already being written; skipped", folder)
        return []
    wrote = []
    try:
        for key, data in sorted(changed.items()):
            path = paths[key]
            try:
                _atomic_write(path, data, path.stat().st_mode & 0o777)
                wrote.append(key)
            except OSError:
                logger.exception("agent models: could not pin %s", key)
    finally:
        _end_write(folder)
    logger.info("agent models pinned into Dark Army's own checkout: %d file(s)",
                len(wrote))
    return wrote


def resync_all(models_for=None, efforts_for=None) -> None:
    """Bring every pressed project back into step. Never raises.

    Single-flight: a second call while one is running is a no-op. Per-root
    locks skip a project an install is already writing. ``models_for`` is
    ``root -> {provider: {role: model}}`` — the caller's resolved Agent
    models table for that project — or ``None`` for a render carrying no
    model lines. ``efforts_for`` is the same for the effort table.
    """
    global _RESYNC_AGAIN
    with _RESYNC_GUARD:
        if not _RESYNC_LOCK.acquire(blocking=False):
            # A model press while a pass runs must not be lost: the running
            # pass goes round once more, reading the settings afresh.
            _RESYNC_AGAIN = True
            logger.info("agent pack resync already running; queued one more pass")
            return
        _RESYNC_AGAIN = False
    try:
        while True:
            _resync_all_locked(models_for, efforts_for)
            with _RESYNC_GUARD:
                if not _RESYNC_AGAIN:
                    _RESYNC_LOCK.release()
                    return
                _RESYNC_AGAIN = False
    except BaseException:
        with _RESYNC_GUARD:
            _RESYNC_AGAIN = False
            _RESYNC_LOCK.release()
        raise


def _resync_all_locked(models_for=None, efforts_for=None) -> None:
    # Dark Army's own checkout first: it is never rendered, so the one thing
    # the setting owes it is its model lines — and that needs no pack source.
    if models_for is not None:
        for own in self_roots():
            try:
                pin_own_checkout(
                    own, models_for(own),
                    efforts_for(own) if efforts_for is not None else None)
            except Exception:
                logger.exception("agent models: pinning %s failed", own)
    source = pack_root()
    if source is None:
        logger.info("agent pack is not in this install; skipped resync")
        return
    deadline = time.monotonic() + SYNC_BUDGET_SECONDS
    try:
        rows = pack_ledger.load().get("projects") or []
    except Exception:
        logger.exception("agent pack ledger could not be read")
        return
    for raw in rows:
        if time.monotonic() >= deadline:
            logger.info("agent pack resync hit its time budget; remainder next launch")
            return
        if not isinstance(raw, dict):
            continue
        root = str(raw.get("root") or "")
        if not root:
            continue
        try:
            models = None
            if models_for is not None:
                try:
                    models = models_for(root)
                except Exception:
                    logger.exception("agent pack: could not resolve the "
                                     "model table for %s", root)
            efforts = None
            if efforts_for is not None:
                try:
                    efforts = efforts_for(root)
                except Exception:
                    logger.exception("agent pack: could not resolve the "
                                     "effort table for %s", root)
            _resync_one(root, raw, source, models=models, efforts=efforts)
        except Exception:
            logger.exception("agent pack resync failed for %s", root)
            try:
                pack_ledger.update(root, last_result="resync failed")
            except Exception:
                logger.exception("could not record a failed pack resync")


def _resync_one(root: str, raw: dict, source: Path, models=None,
                efforts=None) -> None:
    live = pack_ledger.entry(root)
    if live is None:
        return
    try:
        folder = enrollment.normalise(root)
    except (OSError, ValueError):
        pack_ledger.update(root, last_result="not a folder")
        return
    if enrollment.root_enrolled(folder) != folder:
        logger.info("agent pack: %s is not enrolled; skipped", folder)
        pack_ledger.update(root, last_result="not enrolled")
        return
    if _is_bobs_own(folder):
        logger.info("agent pack: refusing Dark Army's own project")
        return
    profile = str((live.get("profile") or raw.get("profile") or ""))
    prefix = str((live.get("prefix") or raw.get("prefix") or ""))
    project = str(
        live.get("project") or raw.get("project")
        or Path(folder).name or "project")
    if not pack_render.valid_profile_id(profile) or not prefix:
        pack_ledger.update(root, last_result="incomplete record")
        return
    if not _begin_write(folder, wait=False):
        logger.info("agent pack: %s is already being written; skipped", folder)
        return
    try:
        if pack_ledger.entry(root) is None:
            return
        try:
            mapping = pack_render.render(
                profile, prefix, project,
                app=str(live.get("app") or raw.get("app") or detect_app(folder)),
                gitnexus_repo=str(
                    live.get("gitnexus_repo") or raw.get("gitnexus_repo") or ""),
                source=source, models=models, user_dir=user_profiles_dir(),
                efforts=efforts)
        except pack_render.PackClashError as exc:
            # A kind of your own edited since: every file stays, the status
            # line says why, and the saved mix is not rewritten.
            pack_ledger.update(root, last_result=str(exc))
            return
        if pack_ledger.entry(root) is None:
            return
        owned = [str(item) for item in (live.get("settings_allow_owned") or [])]
        owned_deny = [
            str(item) for item in (live.get("settings_deny_owned") or [])]
        offered = [str(item) for item in (live.get("gitignore_offered") or [])]
        digests = pack_ledger.digests_of(live)
        older = older_pass_at(live)
        kept: dict = {}
        ignore_note = ""
        try:
            _wrote, new_owned, new_owned_deny, note = _write_render(
                folder, mapping, owned=owned, owned_deny=owned_deny,
                digests=digests, older_pass_at=older, prefix=prefix,
                kept=kept)
            if pack_ledger.entry(root) is None:
                return
            if not note:
                _unlink_strays(folder, mapping, digests, older, prefix)
                _unlink_stale_leads(folder, mapping, source, digests)
                _unlink_retired_skill(folder, mapping)
                lines = pack_render.gitignore_lines(
                    profile, source, user_profiles_dir())
                offered, ignore_note = _offer_gitignore(folder, lines, offered)
                # Also the pack files an earlier build left uncommitted: the
                # launch resync is what heals a project installed before this.
                commit_note = _commit_new_pack_files(
                    folder, mapping, lines, kept["keys"])
                if commit_note:
                    logger.info("agent pack: %s: %s", Path(folder).name,
                                commit_note)
                ignore_note = "; ".join(
                    n for n in (ignore_note, commit_note) if n)
        except Exception:
            # What was written is on record, so the next pass still knows it.
            pack_ledger.update(root, pack_digests=digests,
                               last_result="resync failed")
            raise
        if pack_ledger.entry(root) is None:
            return
        behind = kept.get("behind") or []
        said = "; ".join(n for n in (
            _kept_note(behind), _ask_note(folder), ignore_note) if n)
        pack_ledger.update(
            root,
            settings_allow_owned=new_owned,
            settings_deny_owned=new_owned_deny,
            gitignore_offered=offered,
            pack_digests=digests,
            pack_behind=behind,
            stamp_digests=True,
            last_result=_with_note(note or "ok", said),
            after_steps=pack_render.after_steps_for(
                profile, source, user_profiles_dir()),
        )
        _say_kept(folder, live.get("pack_behind") or [], behind)
    finally:
        _end_write(folder)
