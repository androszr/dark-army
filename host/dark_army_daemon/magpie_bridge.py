"""Magpie on the phone: the pure half (`docs/phone-contract.md`, *Magpie*).

Magpie is the separate menu-bar app that files a link into the knowledge base.
This module finds it on this Mac, validates what the phone sends, builds the
argument lists for Magpie's own two commands (`magpie enqueue`, `magpie ask`),
reads their one-line JSON answers and matches a sent link against Magpie's own
history file. Nothing here starts a process or touches the loop: the daemon's
`MagpieMixin` (`daemon_magpie.py`) does that. Every folder is a module
constant or an argument so tests use a temporary one and never the real
`~/Library`.

No absolute path leaves this module on the wire: a result carries words, ids,
states and note titles only.
"""

from __future__ import annotations

import json
import math
import os
import plistlib
import re
import unicodedata
from pathlib import Path
from typing import NamedTuple, Optional

APP_NAME = "Magpie.app"
PIPELINE_KEY = "MagpiePipelinePath"
REPO_KEY = "MagpieRepoPath"

SUPPORT_DIR = Path.home() / "Library" / "Application Support" / "Magpie"
HISTORY_PATH = SUPPORT_DIR / "app-history.json"
INBOX_DIR = SUPPORT_DIR / "inbox"
HISTORY_MAX_BYTES = 1_000_000

OPEN_BINARY = "/usr/bin/open"
ENQUEUE_TIMEOUT_SECONDS = 15
ASK_TIMEOUT_SECONDS = 330

MAX_LINK_CHARS = 2048
MAX_QUESTION_CHARS = 2000
MAX_SENDS_PER_WINDOW = 30
MAX_ASKS_PER_HOUR = 20
ASK_WINDOW_SECONDS = 3600
MAX_ANSWER_CHARS = 8000
FULL_ANSWERS = 5
PREVIEW_CHARS = 200
SEND_STALE_SECONDS = 120
SKEW_SECONDS = 5
SEND_WINDOW_SECONDS = 600
KEEP = 20
MAX_SEND_ID_CHARS = 64
SENDS_VERSION = 1
SENDS_MAX_BYTES = 1_000_000

OFF_DETAIL = "Magpie is switched off in Dark Army's Settings on the Mac."
MISSING_DETAIL = "Magpie is not installed on this Mac."
BUSY_DETAIL = "Magpie is still answering the last question."
TOO_MANY_DETAIL = "That is a lot of links at once; try again in a few minutes."
TOO_MANY_ASKS_DETAIL = (
    "That is a lot of questions for one hour; each uses your Claude usage "
    "on the Mac. Try again later.")
STALE_SEND_DETAIL = "Magpie did not take the link."
ASK_COST_NOTE = "Each question uses your Claude usage on the Mac."



class Detection(NamedTuple):
    installed: bool
    app_path: str = ""
    pipeline: str = ""
    repo: str = ""


NOT_FOUND = Detection(False)


def app_candidates(home: Optional[Path] = None) -> list:
    home = Path(home) if home else Path.home()
    return [Path("/Applications") / APP_NAME, home / "Applications" / APP_NAME]


def _is_executable_file(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def detect(candidates: Optional[list] = None) -> Detection:
    """Installed = the app and the command it records about itself both exist.
    The recorded path must be absolute and end in `magpie`. Blocking (two
    small plist reads): the daemon calls it on the executor."""
    for app in (candidates if candidates is not None else app_candidates()):
        app = Path(app)
        try:
            with open(app / "Contents" / "Info.plist", "rb") as fh:
                info = plistlib.load(fh)
        except (OSError, ValueError, plistlib.InvalidFileException):
            continue
        if not isinstance(info, dict):
            continue
        pipeline = info.get(PIPELINE_KEY)
        if (not isinstance(pipeline, str) or not os.path.isabs(pipeline)
                or os.path.basename(pipeline) != "magpie"
                or not _is_executable_file(pipeline)):
            continue
        repo = info.get(REPO_KEY)
        if not (isinstance(repo, str) and os.path.isdir(repo)):
            # Never the daemon's own folder: the parent of the command's bin.
            repo = os.path.dirname(os.path.dirname(pipeline))
        return Detection(True, str(app), pipeline, repo)
    return NOT_FOUND


# --- what the phone sends ---------------------------------------------------


def validate_link(value) -> tuple:
    """`(ok, link, detail)`: http(s), no whitespace or control characters, no
    user-info, at most 2,048 characters."""
    text = value.strip() if isinstance(value, str) else ""
    bad = (False, "", "That is not a web link Magpie can read.")
    if not text or len(text) > MAX_LINK_CHARS or any(
            ch.isspace() or unicodedata.category(ch).startswith("C")
            for ch in text):
        return bad
    match = re.match(r"^(https?)://([^/?#]*)", text, re.IGNORECASE)
    if not match or not match.group(2):
        return bad
    if "@" in match.group(2):
        return bad
    return True, text, ""


def validate_question(value) -> tuple:
    """`(ok, question, detail)`: not empty, at most 2,000 characters."""
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        return False, "", "Type a question first."
    if len(text) > MAX_QUESTION_CHARS:
        return (False, "", "Keep the question under %d characters. %s" % (
            MAX_QUESTION_CHARS, ASK_COST_NOTE))
    return True, text, ""


def enqueue_argv(pipeline: str, link: str) -> list:
    """`--` first, so a link that starts with `-` is never an option."""
    return [pipeline, "enqueue", "--json", "--", link]


def ask_argv(pipeline: str, question: str) -> list:
    return [pipeline, "ask", "--json", "--", question]


def open_argv(app_path: str) -> list:
    """Wake a closed Magpie without bringing it to the front."""
    return [OPEN_BINARY, "-g", "-a", app_path]


# --- what Magpie answers ------------------------------------------------------


def _last_json_object(stdout) -> dict:
    text = stdout.decode("utf-8", "replace") if isinstance(
        stdout, (bytes, bytearray)) else str(stdout or "")
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return {}


def parse_enqueue(stdout, code: int) -> dict:
    """`{"ok", "id", "detail"}` from `magpie enqueue --json`."""
    obj = _last_json_object(stdout)
    if code == 0 and obj.get("status") == "ok":
        ident = str(obj.get("id") or "")
        safe = ident if re.fullmatch(r"[A-Za-z0-9._-]{1,80}", ident) else ""
        return {"ok": True, "id": safe, "detail": "Sent to Magpie's queue."}
    why = scrub(obj.get("error"), 300) or "Magpie did not take the link."
    return {"ok": False, "id": "", "detail": why}


def _source_rows(value) -> list:
    rows = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        n = item.get("n")
        if isinstance(n, bool) or not isinstance(n, int):
            continue
        rows.append({"n": n, "title": scrub(item.get("title"), 200)})
    return rows[:20]


_MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"(?:[A-Za-z][A-Za-z0-9+.-]*://|file:)\S+")
_ABS_PATH = re.compile(r"(?<![\w.])/(?:Users|Volumes|private|var|tmp|Library"
                       r"|Applications|System|opt|etc|home)/\S*")


def scrub(text, limit: int = 2000) -> str:
    """Words only: a markdown link keeps its label and loses its target, and
    a bare URL or absolute path is dropped, so nothing from the Mac's disk
    rides a reply."""
    out = _MD_LINK.sub(r"\1", str(text or ""))
    out = _URL.sub("", out)
    out = _ABS_PATH.sub("", out)
    return " ".join(out.split())[:limit]


def _paragraph_markdown(paragraphs, uncited) -> str:
    """The answer, rebuilt on this side from Magpie's `paragraphs`: each
    paragraph's words and its `[n]` markers. Magpie's own `answer_markdown`
    ends in a Sources list of absolute links and is never used."""
    lines = []
    for item in paragraphs if isinstance(paragraphs, list) else []:
        if not isinstance(item, dict):
            continue
        text = scrub(item.get("text"), 4000)
        if not text:
            continue
        marks = "".join("[%d]" % n for n in item.get("sources", [])
                        if isinstance(n, int) and not isinstance(n, bool)
                        ) if isinstance(item.get("sources"), list) else ""
        lines += [(text + " " + marks).strip(), ""]
    loose = [scrub(x, 300) for x in uncited[:10]] if isinstance(
        uncited, list) else []
    loose = [x for x in loose if x]
    if loose:
        lines.append("**Not backed by a note:**")
        lines += ["- " + x for x in loose]
        lines.append("")
    return "\n".join(lines).strip()[:MAX_ANSWER_CHARS]


def parse_ask(stdout, code: int) -> dict:
    """The answer, rebuilt from Magpie's paragraphs with sources stripped to
    `n` + `title`, or a failure in words. Garbage in is `failed`."""
    obj = _last_json_object(stdout)
    markdown = _paragraph_markdown(obj.get("paragraphs"), obj.get("uncited")) \
        if code == 0 and obj.get("status") == "ok" else ""
    if markdown:
        not_covered = obj.get("not_covered")
        return {
            "state": "answered",
            "answer_markdown": markdown,
            "sources": _source_rows(obj.get("sources")),
            "not_covered": [scrub(x, 300) for x in not_covered[:10]]
            if isinstance(not_covered, list) else [],
            "detail": "",
        }
    why = scrub(obj.get("error"), 300) or "Magpie could not answer that."
    return {"state": "failed", "answer_markdown": "", "sources": [],
            "not_covered": [], "detail": why}


# --- a sent link's progress ---------------------------------------------------

_STATE_WORDS = {
    "queued": ("queued", "Waiting in Magpie's queue."),
    "running": ("running", "Magpie is reading it."),
    "succeeded": ("filed", "Filed into the knowledge base."),
    "failed": ("failed", "Magpie could not file it."),
}


def read_history(path: Optional[Path] = None) -> list:
    """Magpie's own history file, tolerantly, at most 1 MB, never written."""
    path = Path(path) if path is not None else HISTORY_PATH
    try:
        if path.stat().st_size > HISTORY_MAX_BYTES:
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    jobs = data.get("jobs") if isinstance(data, dict) else None
    return [j for j in jobs if isinstance(j, dict)] if isinstance(
        jobs, list) else []


def inbox_holds(ident: str, inbox: Optional[Path] = None) -> bool:
    """Whether Magpie's inbox still holds the file this id names (the file
    stem). Blocking: executor only."""
    if not ident:
        return False
    inbox = Path(inbox) if inbox is not None else INBOX_DIR
    try:
        return any(p.stem == ident for p in inbox.iterdir()
                   if p.suffix == ".json" and not p.name.startswith(".tmp-"))
    except OSError:
        return False


def _same_link(a: str, b: str) -> bool:
    return a == b or a.rstrip("/") == b.rstrip("/")


def _stamp(value) -> Optional[float]:
    """Magpie's `createdAt` as epoch seconds: a number (Swift's reference
    date counts from 2001) or an ISO string; `None` when unreadable."""
    import datetime
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        # Seconds since 2001 (Foundation's default) or since 1970.
        return float(value) + (978307200.0 if value < 1.0e9 else 0.0)
    if isinstance(value, str):
        try:
            return datetime.datetime.fromisoformat(
                value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def _not_older(job: dict, since: Optional[float]) -> bool:
    """A job made before this send (less a clock skew) is an earlier send of
    the same link, never this one. An unreadable stamp is let through."""
    if since is None:
        return True
    made = _stamp(job.get("createdAt"))
    return made is None or made >= since - SKEW_SECONDS


def send_state(link: str, held: bool, jobs: list,
               since: Optional[float] = None) -> tuple:
    """`(state, title, detail)` for one sent link. `waiting` while the inbox
    still holds it; then the newest history job whose input equals the link
    (exact, then without a trailing slash); with neither, `waiting`."""
    if held:
        return "waiting", "", "Waiting for Magpie to pick it up."
    chosen = None
    for same in (lambda t: t == link, lambda t: _same_link(t, link)):
        matches = [j for j in jobs if isinstance(j.get("input"), str)
                   and same(j["input"]) and _not_older(j, since)]
        if matches:
            # The newest by Magpie's own stamp; the file's order breaks a tie.
            chosen = max(reversed(matches),
                         key=lambda j: _stamp(j.get("createdAt")) or 0.0)
            break
    if chosen is None:
        return "waiting", "", "Waiting for Magpie to pick it up."
    state = chosen.get("state")
    kind = state.get("type") if isinstance(state, dict) else state
    mapped = _STATE_WORDS.get(kind if isinstance(kind, str) else "")
    title = scrub(chosen.get("title"), 200)
    if mapped is None:
        return "running", title, "Magpie is working on it."
    return mapped[0], title, mapped[1]


# --- the send id and the saved sends -----------------------------------------

_SEND_ID = re.compile(r"[A-Za-z0-9-]{1,%d}\Z" % MAX_SEND_ID_CHARS)
_SAVED_TEXT = ("id", "send_id", "url", "at", "state", "title", "detail",
               "magpie_id")


def validate_send_id(value) -> str:
    """The id a phone minted for one link, or `""` when it is not one."""
    if isinstance(value, str) and _SEND_ID.match(value):
        return value
    return ""


def _finite(value) -> float:
    """A saved age as a finite number, else 0.0: a huge integer overflows,
    and NaN or infinity would never age out."""
    if not isinstance(value, (int, float)):
        return 0.0
    try:
        number = float(value)
    except OverflowError:
        return 0.0
    return number if math.isfinite(number) else 0.0


def sends_document(rows: list) -> dict:
    """What is kept across a restart: named keys only, so the monotonic
    stamp and the in-flight mark never reach the file."""
    kept = []
    for row in rows[:KEEP]:
        out = {k: row[k] for k in _SAVED_TEXT if isinstance(row.get(k), str)}
        out["since"] = row.get("since")
        kept.append(out)
    return {"version": SENDS_VERSION, "sends": kept}


def encode_sends(rows: list) -> str:
    return json.dumps(sends_document(rows))


def decode_sends(text: str) -> list:
    """The saved rows; a damaged or newer file reads empty, and a row with no
    id, link or state is dropped."""
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        return []
    if not isinstance(doc, dict) or doc.get("version") != SENDS_VERSION:
        return []
    rows = doc.get("sends")
    if not isinstance(rows, list):
        return []
    out = []
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        row = {k: raw[k] if isinstance(raw.get(k), str) else ""
               for k in _SAVED_TEXT}
        if not (row["id"] and row["url"] and row["state"]):
            continue
        row["since"] = _finite(raw.get("since"))
        out.append(row)
    return out[:KEEP]
