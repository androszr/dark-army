"""The pilots' shared lessons about running a goal (`docs/pilot-lessons.md`).

One JSON file, `~/.dark-army/pilot-lessons.json`, holding the current text and
the last `KEEP_VERSIONS` versions in a single atomic write, newest first; the
current text is `versions[0]`. The daemon owns it: pilots reach it through two
channel verbs, the person through Settings, and every writer goes through
`write` or `restore` here, serialised on one module lock so two read-modify-
writes never interleave.

Pure but for that one file; nothing here imports the rest of the package
beyond `paths`.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from . import paths

LIMIT_CHARS = 8000
KEEP_VERSIONS = 30
BY = ("pilot", "person", "restore")

_LOCK = threading.Lock()
_LOCAL = threading.local()

_HEADING = re.compile(r"^###\s+(\d{4}-\d{2}-\d{2})", re.MULTILINE)


def last_reason() -> str:
    """The machine reason of this thread's last refusal, `""` after a success.
    Thread-local, so a writer on the executor reads its own."""
    return str(getattr(_LOCAL, "reason", ""))


def _refuse(reason: str, detail: str, version: int = 0) -> tuple:
    _LOCAL.reason = reason
    return False, detail, version


def _ok(detail: str, version: int) -> tuple:
    _LOCAL.reason = ""
    return True, detail, version


def _entry_defaults(entry) -> dict:
    """One version row with defaults for a key an older build never wrote;
    unknown keys ride along untouched."""
    out = dict(entry) if isinstance(entry, dict) else {}
    out.setdefault("version", 0)
    out.setdefault("at", 0)
    out.setdefault("by", "person")
    out.setdefault("author", "")
    out.setdefault("text", "")
    return out


def _read_raw(path) -> tuple:
    """`(document, problem)`. Missing file is an empty document."""
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"versions": []}, ""
    except (OSError, UnicodeDecodeError):
        return None, ("Dark Army could not read the pilot lessons file; "
                      "nothing was changed.")
    try:
        doc = json.loads(raw)
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or not isinstance(doc.get("versions"), list):
        return None, ("The pilot lessons file is not in a shape Dark Army "
                      "understands; the next save keeps a copy aside and "
                      "starts again.")
    return doc, ""


def _versions(doc: dict) -> list:
    return [_entry_defaults(e) for e in doc["versions"]]


def load(path) -> dict:
    """`{available, version, text, versions, problem}`; see the module doc."""
    doc, problem = _read_raw(path)
    if doc is None:
        return {"available": False, "version": 0, "text": "",
                "versions": [], "problem": problem}
    versions = _versions(doc)
    top = versions[0] if versions else None
    return {"available": True,
            "version": int(top["version"]) if top else 0,
            "text": str(top["text"]) if top else "",
            "versions": versions, "problem": ""}


def dated_today(text: str, now: float) -> bool:
    """True when some `### YYYY-MM-DD` heading is the daemon's local today or
    yesterday (a goal finishing across midnight)."""
    allowed = {time.strftime("%Y-%m-%d", time.localtime(now)),
               time.strftime("%Y-%m-%d", time.localtime(now - 86400))}
    return any(m.group(1) in allowed for m in _HEADING.finditer(str(text)))


def version_label(entry: dict) -> str:
    entry = _entry_defaults(entry)
    when = time.strftime("%-d %b %Y, %H:%M",
                         time.localtime(float(entry["at"] or 0)))
    by = entry["by"]
    if by == "pilot":
        who = "by a pilot"
    elif by == "restore":
        who = f"restored from version {entry.get('restored_from', '?')}"
    else:
        who = "by you"
    return f"Version {entry['version']} · {who} · {when}"


def _commit(path: Path, doc: dict, versions: list, entry: dict) -> tuple:
    """Append `entry` as the newest version and write atomically. The caller
    holds the lock and has refused everything refusable."""
    versions.insert(0, entry)
    doc["versions"] = versions[:KEEP_VERSIONS]
    try:
        paths.ensure_state_dir()
        path.parent.mkdir(parents=True, exist_ok=True)
        paths.atomic_write_json(path, doc, 0o600)
    except OSError:
        return _refuse("store", "Dark Army could not save the pilot lessons "
                       "- nothing was written.")
    return _ok("saved", int(entry["version"]))


def _set_aside(path: Path) -> None:
    """Rename an unreadable file to `pilot-lessons.corrupt-<epoch>.json`."""
    aside = path.with_name(f"{path.stem}.corrupt-{int(time.time())}.json")
    try:
        path.rename(aside)
        aside.chmod(0o600)
    except OSError:
        pass


def write(path, text, by, based_on, *, now, author="") -> tuple:
    """`(ok, detail, version)`. Refusals write nothing; see
    `docs/pilot-lessons.md` for their order."""
    path = Path(path)
    text = str(text)
    if by not in BY:
        return _refuse("bad_by", "Dark Army does not know who is writing.")
    if len(text) > LIMIT_CHARS:
        return _refuse(
            "over_cap", f"The lessons are {len(text)} characters; the limit "
            f"is {LIMIT_CHARS:,} — shorten them and write again.")
    with _LOCK:
        doc, problem = _read_raw(path)
        current = 0
        if doc is not None:
            vs = _versions(doc)
            current = int(vs[0]["version"]) if vs else 0
        if based_on != current:
            return _refuse(
                "stale", "The lessons changed since you read them (now "
                f"version {current}) — read them again, merge, and write "
                f"based on {current}.", current)
        if by == "pilot":
            if not text.strip():
                return _refuse("empty", "The lessons are empty; write the "
                               "whole page with a new dated entry.", current)
            if not dated_today(text, now):
                return _refuse(
                    "undated", "The lessons have no entry dated today — add "
                    "one headed '### YYYY-MM-DD — <goal title>' and write "
                    "again.", current)
        if doc is not None:
            vs = _versions(doc)
            if vs and vs[0]["text"] == text:
                return _ok("unchanged", current)
        if doc is None:
            doc = {"versions": []}
            _set_aside(path)
        versions = doc["versions"] = list(doc["versions"])
        entry = {"version": current + 1, "at": float(now), "by": by,
                 "author": str(author or ""), "text": text}
        return _commit(path, doc, versions, entry)


def restore(path, version, based_on, *, now) -> tuple:
    """The named version's text as a new version, `by="restore"`."""
    path = Path(path)
    with _LOCK:
        doc, problem = _read_raw(path)
        if doc is None:
            return _refuse("store", problem)
        versions = _versions(doc)
        current = int(versions[0]["version"]) if versions else 0
        if based_on != current:
            return _refuse(
                "stale", "The lessons changed since you read them (now "
                f"version {current}) — read them again, merge, and write "
                f"based on {current}.", current)
        match = next((v for v in versions if v["version"] == version), None)
        if match is None:
            return _refuse("unknown_version",
                           f"Version {version} is no longer kept.", current)
        entry = {"version": current + 1, "at": float(now), "by": "restore",
                 "restored_from": int(version), "author": "",
                 "text": match["text"]}
        doc["versions"] = list(doc["versions"])
        return _commit(Path(path), doc, doc["versions"], entry)
