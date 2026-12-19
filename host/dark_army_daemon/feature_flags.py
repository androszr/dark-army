"""Feature flags: the pure half (`docs/feature-flags.md`).

One store of switches on this Mac, a rule that says whether each is on in
each enrolled project, and the one composition (`section`) every reader
draws: the panel, the phone, `GET /api/flags`, each project's own
`.dark-army/flags.json` and `enabled()`. Nobody recomputes `on`.

Stdlib only and no I/O but `load` / `save`; the git argv builders and parsers
are here so the daemon's executor only has to run them. Nothing here spawns a
process, which is what lets `enabled()` be called from any thread.

Version targeting parses its own `vX.Y.Z` (`releases.parse_version` is
Deploy's, and this module must not depend on it).
"""
from __future__ import annotations

import json
import re
import types
from pathlib import Path
from typing import Iterable, Optional

from . import work_record

MAX_FLAGS = 64
KEY_RE = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,63}\Z")
COMMIT_RE = re.compile(r"\A[0-9a-f]{7,40}\Z")
MAX_DESCRIPTION_CHARS = 200
MAX_LOCATION_CHARS = 200
MAX_PROJECTS_PER_FLAG = 16
MAX_AUDIENCES = 8
MAX_PERSON_CHARS = 64
SECTION_MAX_BYTES = 96_000
SCHEMA = 1

FLAGS_TICK_SECONDS = 15.0
FLAGS_GIT_INTERVAL = 60.0
MAX_GIT_ROOTS_PER_PASS = 4
GIT_TIMEOUT_SECONDS = 5

FLAGS_FILE_SCHEMA = 1

WHY_OFF = "switched off"
WHY_PROJECT = "not one of this flag's projects"
WHY_NO_TAG = "no release tag yet"
WHY_UNCHECKED = "not checked yet"
WHY_NOT_GIT = "not a git checkout"
WHY_ON = "on"

TOO_BIG = ("too many flags and projects to publish — remove a flag or a "
           "project first")

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_VERSION_RE = re.compile(r"\Av?(\d{1,6})\.(\d{1,6})\.(\d{1,6})\Z")
_TAG_RE = re.compile(r"\Av(\d{1,6})\.(\d{1,6})\.(\d{1,6})\Z")

#: The stored fields every flag carries, with the default a missing one reads.
FLAG_DEFAULTS = {
    "key": "", "description": "", "location": "", "enabled": False,
    "projects": [], "from_version": "", "from_commit": "", "audiences": [],
    "revision": 0, "updated_at": 0.0,
}


# ── versions ───────────────────────────────────────────────────────────────────

def parse_version(text) -> Optional[tuple]:
    """`(major, minor, patch)` for `1.2.3` or `v1.2.3`, else None."""
    m = _VERSION_RE.match(str(text or "").strip())
    if not m:
        return None
    return tuple(int(g) for g in m.groups())


def fmt_version(version: tuple) -> str:
    return ".".join(str(int(n)) for n in version)


def highest_version(tag_lines) -> str:
    """The highest tag spelt exactly `vX.Y.Z`, as `"X.Y.Z"`, or `""`.
    `v1.2`, `v1.2.3-rc1` and `release-1` are ignored."""
    best = None
    for line in tag_lines or ():
        m = _TAG_RE.match(str(line or "").strip())
        if not m:
            continue
        found = tuple(int(g) for g in m.groups())
        if best is None or found > best:
            best = found
    return fmt_version(best) if best else ""


# ── git argv and parsers ───────────────────────────────────────────────────────

# The head of every call is `work_record._git` (no optional locks, no path
# quoting), the one place a git argv starts (`test_merge_card.py` pins it).

def argv_head(root: str) -> list:
    return work_record._git_read(root) + ["rev-parse", "HEAD"]


def argv_tags_merged(root: str) -> list:
    return work_record._git_read(root) + ["tag", "--merged", "HEAD", "--list", "v*"]


def argv_is_ancestor(root: str, sha: str) -> list:
    return work_record._git_read(root) + ["merge-base", "--is-ancestor", sha, "HEAD"]


def parse_head(out) -> str:
    """The 40-character commit `rev-parse HEAD` printed, or `""`."""
    text = out.decode("utf-8", "replace") if isinstance(out, bytes) else str(out or "")
    text = text.strip().lower()
    return text if re.match(r"\A[0-9a-f]{40}\Z", text) else ""


def parse_tags(out) -> list:
    text = out.decode("utf-8", "replace") if isinstance(out, bytes) else str(out or "")
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def parse_ancestor(returncode) -> Optional[bool]:
    """Exit 0 yes, 1 no, anything else unknown."""
    if returncode == 0:
        return True
    if returncode == 1:
        return False
    return None


# ── facts ──────────────────────────────────────────────────────────────────────

def unchecked_fact(root: str) -> dict:
    return {"root": root, "checked": False, "repo": False, "version": "",
            "head": "", "ancestry": {}}


# ── the store ──────────────────────────────────────────────────────────────────

def _flag_from_raw(raw: dict) -> dict:
    """A stored flag with every field defaulted and unknown keys kept."""
    flag = dict(raw)
    for name, default in FLAG_DEFAULTS.items():
        if name not in flag or flag[name] is None:
            flag[name] = list(default) if isinstance(default, list) else default
    flag["key"] = str(flag["key"])
    flag["enabled"] = flag["enabled"] is True
    for name in ("projects", "audiences"):
        value = flag[name]
        flag[name] = [str(x) for x in value] if isinstance(value, list) else []
    for name in ("description", "location", "from_version", "from_commit"):
        flag[name] = str(flag[name])
    try:
        flag["revision"] = int(flag["revision"])
    except (TypeError, ValueError):
        flag["revision"] = 0
    try:
        flag["updated_at"] = float(flag["updated_at"])
    except (TypeError, ValueError):
        flag["updated_at"] = 0.0
    return flag


def empty_store() -> dict:
    return {"available": True, "reason": "", "revision": 0, "flags": [],
            "extra": {}}


def _damaged(why: str) -> dict:
    store = empty_store()
    store["available"] = False
    store["reason"] = why
    return store


def load(path) -> dict:
    """The store at `path`. A missing file is an empty store; an unreadable or
    damaged one is `available: False` and refuses every write, so the person's
    flags are never overwritten by a bad edit. Unknown keys on the file and on
    each flag are kept for `save`."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return empty_store()
    except (OSError, UnicodeDecodeError):
        return _damaged("Dark Army could not read feature-flags.json, so it "
                        "will not change it")
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    flags = data.get("flags") if isinstance(data, dict) else None
    if not isinstance(data, dict) or not isinstance(flags, list) or any(
            not isinstance(f, dict) for f in flags):
        return _damaged("feature-flags.json is damaged, so Dark Army will "
                        "not overwrite it — repair or remove the file")
    try:
        revision = int(data.get("revision") or 0)
    except (TypeError, ValueError):
        revision = 0
    store = empty_store()
    store["revision"] = revision
    store["flags"] = [_flag_from_raw(f) for f in flags]
    store["extra"] = {k: v for k, v in data.items()
                      if k not in ("schema", "revision", "flags")}
    return store


def store_json(store: dict) -> dict:
    out = dict(store.get("extra") or {})
    out["schema"] = SCHEMA
    out["revision"] = int(store.get("revision") or 0)
    out["flags"] = [dict(f) for f in store.get("flags") or []]
    return out


def save(path, store: dict) -> None:
    """Write the store atomically at 0600. Raises `OSError`; refuses an
    unavailable store."""
    from . import paths
    if not store.get("available", True):
        raise OSError(store.get("reason") or "the flag store is unavailable")
    paths.atomic_write_json(path, store_json(store), mode=0o600, indent=2)


# ── validation ─────────────────────────────────────────────────────────────────

def _clean_text(value) -> str:
    return _CONTROL_RE.sub("", str(value if value is not None else "")).strip()


def _as_list(value, sep: str):
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str):
        return [p.strip() for p in value.split(sep) if p.strip()]
    return None


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    return None


def validate(payload, *, enrolled: Iterable, devices: Iterable) -> tuple:
    """`(flag, "")` for a payload that may be stored, else `(None, words)`.

    `payload` is the panel's string form (`enabled` `"true"`/`"false"`,
    `projects` newline-joined, `audiences` comma-joined) or real lists.
    `enrolled` is the normalised enrolled roots and `devices` the paired
    device ids, both read by the caller at the moment of the write. Over-long
    text is refused, never truncated. Revision and `updated_at` are the
    caller's to set."""
    if not isinstance(payload, dict):
        return None, "a flag must be an object"
    key = payload.get("key")
    if not isinstance(key, str) or not KEY_RE.match(key.strip()):
        return None, ("a flag's key is 1 to 64 characters: lowercase letters, "
                      "digits, dots, dashes and underscores, starting with a "
                      "letter or digit")
    key = key.strip()
    description = _clean_text(payload.get("description"))
    if len(description) > MAX_DESCRIPTION_CHARS:
        return None, (f"the description is over {MAX_DESCRIPTION_CHARS} "
                      "characters")
    location = _clean_text(payload.get("location"))
    if len(location) > MAX_LOCATION_CHARS:
        return None, (f"the code location is over {MAX_LOCATION_CHARS} "
                      "characters")
    on = _as_bool(payload.get("enabled", False))
    if on is None:
        return None, "enabled must be true or false"
    projects = _as_list(payload.get("projects"), "\n")
    if projects is None:
        return None, "projects must be a list of folders"
    known = set(enrolled or ())
    seen = []
    for root in projects:
        if root not in known:
            return None, f"{root} is not an enrolled project"
        if root not in seen:
            seen.append(root)
    if len(seen) > MAX_PROJECTS_PER_FLAG:
        return None, (f"a flag names at most {MAX_PROJECTS_PER_FLAG} projects; "
                      "leave the list empty for every project")
    raw_version = _clean_text(payload.get("from_version"))
    version = ""
    if raw_version:
        parsed = parse_version(raw_version)
        if parsed is None:
            return None, "the version must look like 1.2.3"
        version = fmt_version(parsed)
    commit = _clean_text(payload.get("from_commit")).lower()
    if commit and not COMMIT_RE.match(commit):
        return None, "the commit must be 7 to 40 hexadecimal characters"
    audiences = _as_list(payload.get("audiences"), ",")
    if audiences is None:
        return None, "audiences must be a list"
    paired = set(devices or ())
    kept = []
    for aud in audiences:
        if aud == "mac":
            pass
        elif aud.startswith("phone:"):
            if aud[len("phone:"):] not in paired:
                return None, "that phone is not paired with Dark Army"
        elif aud.startswith("person:"):
            label = aud[len("person:"):]
            if (not label or len(label) > MAX_PERSON_CHARS
                    or "," in label or _CONTROL_RE.search(label)
                    or label != label.strip()):
                return None, (f"a person's label is 1 to {MAX_PERSON_CHARS} "
                              "characters, with no comma")
        else:
            return None, ("an audience is this Mac, a paired phone or a "
                          "person's label")
        if aud not in kept:
            kept.append(aud)
    if len(kept) > MAX_AUDIENCES:
        return None, f"a flag names at most {MAX_AUDIENCES} audiences"
    return {
        "key": key, "description": description, "location": location,
        "enabled": on, "projects": seen, "from_version": version,
        "from_commit": commit, "audiences": kept,
    }, ""


# ── evaluation ─────────────────────────────────────────────────────────────────

def evaluate(flag: dict, fact: Optional[dict]) -> tuple:
    """`(on, why)` for one flag in the project `fact` describes.

    Off when disabled; off when the flag names projects and this is not one;
    `from_version` needs a known version at or above it; `from_commit` needs a
    known ancestor; both set means both hold. Audiences do not enter `on`."""
    root = (fact or {}).get("root", "")
    if not flag.get("enabled"):
        return False, WHY_OFF
    projects = flag.get("projects") or []
    if projects and root not in projects:
        return False, WHY_PROJECT
    want_version = flag.get("from_version") or ""
    want_commit = flag.get("from_commit") or ""
    if not want_version and not want_commit:
        return True, WHY_ON
    if not fact or not fact.get("checked"):
        return False, WHY_UNCHECKED
    if not fact.get("repo"):
        return False, WHY_NOT_GIT
    if want_version:
        have = fact.get("version") or ""
        if not have:
            return False, WHY_NO_TAG
        wanted = parse_version(want_version)
        if wanted is None or parse_version(have) < wanted:
            return False, f"before {want_version} (this project is {have})"
    if want_commit:
        verdict = (fact.get("ancestry") or {}).get(want_commit)
        if verdict is None:
            return False, WHY_UNCHECKED
        if verdict is not True:
            return False, f"commit {want_commit[:7]} not in this checkout"
    return True, WHY_ON


def summary(flag: dict, names: Optional[dict] = None) -> str:
    """One line both clients draw verbatim. `names` maps `phone:<id>` to a
    phone's name."""
    if not flag.get("enabled"):
        return "off"
    names = names or {}
    parts = ["on"]
    if flag.get("from_version"):
        parts.append(f"from {flag['from_version']}")
    if flag.get("from_commit"):
        parts.append(f"from commit {flag['from_commit'][:7]}")
    count = len(flag.get("projects") or [])
    parts.append("every project" if not count else
                 f"{count} project" + ("" if count == 1 else "s"))
    auds = []
    for aud in flag.get("audiences") or []:
        if aud == "mac":
            auds.append("this Mac")
        elif aud.startswith("phone:"):
            auds.append(names.get(aud) or "a phone")
        elif aud.startswith("person:"):
            auds.append(aud[len("person:"):])
    if auds:
        parts.append(", ".join(auds))
    return " · ".join(parts)


def _short(head: str) -> str:
    return (head or "")[:12]


def section(store: dict, facts: dict, own_root: str,
            names: Optional[dict] = None) -> dict:
    """The one composition. `facts` maps each enrolled root to its fact; the
    projects are those roots, sorted. No clock that ages: `updated_at` moves
    only on a save, and `head` moves only with a commit."""
    roots = sorted(facts)
    projects = [{
        "root": r,
        "project": Path(r).name or r,
        "version": (facts[r] or {}).get("version") or "",
        "head": _short((facts[r] or {}).get("head")),
    } for r in roots]
    flags = []
    for flag in store.get("flags") or []:
        row = dict(flag)
        row["summary"] = summary(flag, names)
        on, why = [], []
        for index, root in enumerate(roots):
            verdict, reason = evaluate(flag, facts[root] or unchecked_fact(root))
            if verdict:
                on.append(index)
            why.append(reason)
        row["on"] = on
        row["why"] = why
        flags.append(row)
    return {
        "available": bool(store.get("available", True)),
        "reason": store.get("reason") or "",
        "revision": int(store.get("revision") or 0),
        "max_flags": MAX_FLAGS,
        "own_root": own_root or "",
        "projects": projects,
        "flags": flags,
    }


def section_bytes(sec: dict) -> int:
    return len(json.dumps(sec, sort_keys=True).encode("utf-8"))


def report(sec: dict) -> dict:
    """`GET /api/flags`: each project with every flag's `on` and `why`."""
    projects = []
    for index, project in enumerate(sec.get("projects") or []):
        rows = []
        for flag in sec.get("flags") or []:
            whys = flag.get("why") or []
            rows.append({"key": flag.get("key", ""),
                         "on": index in (flag.get("on") or []),
                         "why": whys[index] if index < len(whys) else ""})
        projects.append(dict(project, flags=rows))
    return {"available": bool(sec.get("available")),
            "reason": sec.get("reason") or "",
            "revision": int(sec.get("revision") or 0),
            "projects": projects}


def project_file(sec: dict, root: str) -> bytes:
    """What `<root>/.dark-army/flags.json` holds: sorted keys, indented, and
    no clock, so the bytes change only when an answer does."""
    index = -1
    for i, project in enumerate(sec.get("projects") or []):
        if project.get("root") == root:
            index = i
            break
    project = (sec.get("projects") or [{}])[index] if index >= 0 else {}
    rows = []
    for flag in sec.get("flags") or []:
        whys = flag.get("why") or []
        rows.append({
            "key": flag.get("key", ""),
            "on": index >= 0 and index in (flag.get("on") or []),
            "why": whys[index] if 0 <= index < len(whys) else WHY_PROJECT,
            "audiences": list(flag.get("audiences") or []),
            "location": flag.get("location", ""),
            "description": flag.get("description", ""),
        })
    body = {
        "schema": FLAGS_FILE_SCHEMA,
        "generated_by": "Dark Army",
        "root": root,
        "project": project.get("project", ""),
        "version": project.get("version", ""),
        "head": project.get("head", ""),
        "flags": rows,
    }
    return (json.dumps(body, sort_keys=True, indent=2) + "\n").encode("utf-8")


# ── the in-process helper ──────────────────────────────────────────────────────

_PUBLISHED = None


def publish(sec: dict) -> None:
    """Rebind the holder `enabled()` reads: an immutable mapping, built here
    on the loop so a reader on any thread takes no lock."""
    global _PUBLISHED
    roots = [p.get("root", "") for p in sec.get("projects") or []]
    by_key = {}
    for flag in sec.get("flags") or []:
        on_roots = frozenset(
            roots[i] for i in flag.get("on") or [] if 0 <= i < len(roots))
        by_key[flag.get("key", "")] = (
            tuple(flag.get("audiences") or ()), on_roots)
    _PUBLISHED = types.MappingProxyType({
        "own_root": sec.get("own_root") or "",
        "flags": types.MappingProxyType(by_key),
    })


def reset() -> None:
    """Forget what was published (tests)."""
    global _PUBLISHED
    _PUBLISHED = None


def enabled(key: str, *, audience: str = "mac",
            root: Optional[str] = None) -> bool:
    """Whether `key` is on here: Dark Army's own checkout unless `root` names
    another, for `audience` (`"mac"`, `"phone:<device id>"`). Callable from
    any thread; reads one reference, spawns nothing, reads no file. Unknown
    key, unknown root or nothing published yet answer `False`."""
    held = _PUBLISHED
    if held is None:
        return False
    entry = held["flags"].get(key)
    if entry is None:
        return False
    audiences, on_roots = entry
    where = held["own_root"] if root is None else root
    if where not in on_roots:
        return False
    return not audiences or audience in audiences
