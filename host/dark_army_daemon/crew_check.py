"""Crew check: yesterday's finished card runs, condensed and safe to read, and
the ledger of what the nightly grading came to (docs/maintenance-runs.md,
*The crew check*).

Pure and stdlib-only beyond Dark Army's own `skill_costs`, `tool_trail`,
`session_stats`, `issue_report` and `paths`: no loop, no board. The daemon
(`daemon_maintenance.py`) reads the board and calls `prepare_folder` in one
executor hop; the model that grades never sees a raw transcript and never
writes to a ledger. Its `grades.json` is validated here the next night
(`validate_grades`, `ingest`).

Privacy rules this file keeps, each pinned by a test:

- **No tool output text** leaves a transcript: a result contributes its
  `is_error` flag and `tool_trail.failure_class`, nothing else. A `user` row
  the harness wrote (a `!` command's output, a background task's result, a
  compaction summary) is not a user turn (`session_stats._is_person_prompt`).
- Every string passes `issue_report.redact` (secrets and the home folder).
- A non-shell tool's input is reduced to its path-like keys, never a file's
  body.
- A file with a NUL byte is refused, and a read stops at
  `MAX_TRANSCRIPT_BYTES`.
- Failed calls and the procedure result are card 22df3091's and card
  491313f8's figures, quoted from the run-health ledger and the `card_runs`
  row. The per-call trail is evidence for the grader, never a second total.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

from . import issue_report
from . import paths
from . import session_stats
from . import skill_costs
from . import tool_trail
from .maintenance import NO_RUNS_LINE

logger = logging.getLogger("dark-army.crew-check")

MAX_SAMPLED = 8
MAX_TRANSCRIPT_BYTES = 32 * 1024 * 1024
RUN_CHARS = 24_000
#: The shunt guard refuses a whole-file read over 1200 lines inside the run
#: and the run cannot use the shunt skill, so a run file stays far below it.
RUN_FILE_LINES = 500
USER_TURN_CHARS = 600
COMMAND_CHARS = 200
FINAL_MESSAGE_CHARS = 1500
MAX_USER_TURNS = 12
MAX_TRAIL = 5000
MAX_REDACT_CHARS = 200_000
NIGHTS_MAX = 30
_VERSION_RE = re.compile(r"^[0-9a-f]{0,16}$")
SCORES = (1.0, 0.8, 0.4, 0.2)
PASS_SCORE = 0.8
RUBRICS = ("efficiency", "procedure", "tests", "verbosity")
LEDGER_MAX = 500
LEDGER_DAYS = 90
INGEST_DAYS = 14
BEFORE_AFTER_DAYS = 7
SETTLED_WINDOW_DAYS = 14
FILE_READ_BYTES = 2 * 1024 * 1024
RULE_LINE = ("A mistake a skill, brief line or check would have prevented "
             "still counts: name that file.")
FOLDER_SUFFIX = "-maintenance-crew"
BLAME_PREFIXES = (".claude/", "docs/")
BLAME_FILES = ("CLAUDE.md", "AGENTS.md")
_TYPE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PATHY_KEYS = ("file_path", "path", "pattern", "skill", "subagent_type",
               "description")
_NOT_RECORDED = "not recorded"


# ── the window and the sample ──────────────────────────────────────────


def _day_start(day: str, hour: int = 0) -> float:
    y, m, d = (int(x) for x in day.split("-"))
    return datetime(y, m, d, int(hour)).timestamp()


def window(day: str, hour: int) -> tuple:
    """`(since, until)`: the 24 hours ending when the night window of `day`
    opened (local time)."""
    until = _day_start(day, hour)
    return until - 24 * 3600, until


def sample(rows: list, day: str) -> list:
    """All rows when there are `MAX_SAMPLED` or fewer; else the
    `MAX_SAMPLED` with the smallest `sha256(card_id + day)` (deterministic and
    not biased to the newest), returned in `recorded_at` order."""
    rows = list(rows)
    if len(rows) <= MAX_SAMPLED:
        return rows

    def key(row):
        return hashlib.sha256(
            (str(row.get("card_id")) + str(day)).encode("utf-8")).hexdigest()

    chosen = sorted(rows, key=key)[:MAX_SAMPLED]
    return sorted(chosen, key=lambda r: (float(r.get("recorded_at") or 0.0),
                                         str(r.get("card_id"))))


# ── condensing a transcript ────────────────────────────────────────────


def _safe(text, limit: int, root: str, home: str) -> str:
    """Clip, redact, clip: nothing leaves a transcript raw."""
    # Redact the whole string first: a secret cut at a clip boundary would
    # escape its token pattern.
    text = str(text if text is not None else "")[:MAX_REDACT_CHARS]
    out, _n = issue_report.redact(text, root=root, home=home)
    return " ".join(str(out).split())[:limit]


def _lines_of(path):
    """`(lines, readable, truncated)`: whole lines of a regular file, up to
    `MAX_TRANSCRIPT_BYTES`. A NUL byte anywhere read refuses the file."""
    fd, size = tool_trail.open_regular(path)
    if fd is None:
        return [], False, False
    chunks = []
    total = 0
    truncated = False
    try:
        while True:
            want = min(262144, MAX_TRANSCRIPT_BYTES - total)
            if want <= 0:
                truncated = size > total
                break
            block = os.read(fd, want)
            if not block:
                break
            if b"\x00" in block:
                return [], False, False
            chunks.append(block)
            total += len(block)
    except OSError:
        return [], False, False
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    data = b"".join(chunks)
    if truncated or not data.endswith(b"\n"):
        end = data.rfind(b"\n")
        data = data[:end + 1] if end >= 0 else b""
    return data.decode("utf-8", "replace").split("\n"), True, truncated


def _text_blocks(content) -> list:
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [b["text"] for b in content
                if isinstance(b, dict) and b.get("type") == "text"
                and isinstance(b.get("text"), str)]
    return []


def _command(name, given, root, home) -> str:
    given = given if isinstance(given, dict) else {}
    if name == "Bash":
        # The raw command, never `tool_trail.command_text`: that one clips
        # and joins lines first, which hides a cut token or an assignment
        # line from the redaction.
        text = given.get("command")
        text = text if isinstance(text, str) else ""
    else:
        text = " ".join(f"{k}={given[k]}" for k in _PATHY_KEYS
                        if isinstance(given.get(k), str))
    return _safe(text, COMMAND_CHARS, root, home)


def _scan(path, root: str, home: str, *, main: bool) -> dict:
    lines, readable, truncated = _lines_of(path)
    out = {"readable": readable, "truncated": truncated, "user_turns": [],
           "trail": [], "skills": [], "briefs": [], "assistant_chars": 0,
           "longest_message_chars": 0, "final_message": ""}
    if not readable:
        return out
    by_id: dict = {}
    skill_lines: list = []
    last_text = ""
    for raw in lines:
        if not raw.strip():
            continue
        if main and (skill_costs.LOAD_MARKER in raw or '"Skill"' in raw):
            skill_lines.append(raw)
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        message = row.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        kind = row.get("type")
        calls, results = tool_trail.blocks_of(row)
        for call in calls:
            if len(out["trail"]) >= MAX_TRAIL:
                break
            entry = {"tool": str(call["name"])[:64],
                     "kind": tool_trail.tool_kind(call["name"]),
                     "command": _command(call["name"], call["input"], root,
                                         home),
                     "is_error": False, "class": ""}
            out["trail"].append(entry)
            by_id[call["id"]] = entry
            if call["name"] in ("Agent", "Task"):
                kind_name = (call["input"] or {}).get("subagent_type")
                if isinstance(kind_name, str) and _TYPE_RE.match(kind_name):
                    _add_brief(out, kind_name, root)
        for result in results:
            entry = by_id.get(result["tool_use_id"])
            if entry is not None and result["is_error"]:
                entry["is_error"] = True
                entry["class"] = tool_trail.failure_class(result["text"])
        if kind == "user" and not calls and not results:
            if main and session_stats._is_person_prompt(row, content) \
                    and len(out["user_turns"]) < MAX_USER_TURNS:
                for text in _text_blocks(content):
                    if text.strip():
                        out["user_turns"].append(
                            _safe(text, USER_TURN_CHARS, root, home))
        elif kind == "assistant":
            for text in _text_blocks(content):
                out["assistant_chars"] += len(text)
                out["longest_message_chars"] = max(
                    out["longest_message_chars"], len(text))
                if text.strip():
                    last_text = text
    out["final_message"] = _safe(last_text, FINAL_MESSAGE_CHARS, root, home)
    if skill_lines:
        seen = set()
        for inv in skill_costs.parse_invocations(skill_lines):
            key = (inv["skill"], inv["version"])
            if key not in seen:
                seen.add(key)
                out["skills"].append({"name": inv["skill"],
                                      "version": inv["version"]})
    return out


def _add_brief(out: dict, type_name: str, root: str) -> None:
    if any(b["type"] == type_name for b in out["briefs"]):
        return
    version = ""
    try:
        text = (Path(root) / ".claude" / "agents" / f"{type_name}.md"
                ).read_text(encoding="utf-8", errors="replace")
        version = skill_costs.file_version(text)
    except OSError:
        pass
    out["briefs"].append({"type": type_name, "version": version})


def _sub_type(path) -> str:
    """The subagent's type from the meta file written beside its journal."""
    p = str(path)
    if not p.endswith(".jsonl"):
        return ""
    try:
        meta = json.loads(Path(p[:-len(".jsonl")] + ".meta.json").read_text(
            encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    kind = meta.get("agentType") if isinstance(meta, dict) else ""
    return kind if isinstance(kind, str) and _TYPE_RE.match(kind) else ""


def condense(transcript_path, subagent_paths, *, root: str, home: str) -> dict:
    """The safe summary of one run: `{readable, truncated, user_turns, trail,
    skills, briefs, assistant_chars, longest_message_chars, final_message,
    subagents}`. **Blocking** (file reads); no tool output text survives."""
    root = str(root or "")
    home = str(home or "")
    out = _scan(transcript_path, root, home, main=True)
    out["subagents"] = []
    for path in subagent_paths or ():
        sub = _scan(path, root, home, main=False)
        if not sub["readable"]:
            continue
        kind = _sub_type(path)
        if kind:
            _add_brief(out, kind, root)
        out["truncated"] = out["truncated"] or sub["truncated"]
        out["subagents"].append({"type": kind, "trail": sub["trail"]})
    return out


# ── the run file ───────────────────────────────────────────────────────


def procedure_score(result) -> Optional[float]:
    """The band for card 491313f8's procedure result (`procedure_check`'s
    `{kept, applicable}`): every applicable step kept 1, one missed 0.8, two
    0.4, more 0.2. `None` where nothing was recorded, never 0."""
    if not isinstance(result, dict):
        return None
    try:
        missed = int(result.get("applicable")) - int(result.get("kept"))
    except (TypeError, ValueError):
        return None
    if missed <= 0:
        return 1.0
    return {1: 0.8, 2: 0.4}.get(missed, 0.2)


def _num(value) -> str:
    return f"{value:g}"


def render_run(n, meta: dict, condensed: dict, figures: dict) -> str:
    """One markdown file per run, cut to `RUN_FILE_LINES` and `RUN_CHARS`
    with a stated `… cut here` line. A figure Dark Army did not record says
    `not recorded`."""
    figures = figures or {}
    failed = figures.get("failed_calls")
    failed_line = (_NOT_RECORDED if failed is None else (
        f"{failed}" + (f" (top class: {figures['failed_kind']})"
                       if figures.get("failed_kind") else "")))
    proc = figures.get("procedure")
    score = figures.get("procedure_score")
    if isinstance(proc, dict) and score is not None:
        proc_line = f"kept {proc.get('kept')} of {proc.get('applicable')} applicable"
    else:
        proc_line = _NOT_RECORDED
    head = [
        f"# Run {n}: {str(meta.get('title') or '')[:120]}",
        "",
        f"- card: {meta.get('card_id')}",
        "",
        "## Figures (Dark Army's own; quote them, never recount)",
        "",
        f"- failed calls: {failed_line}",
        f"- procedure result: {proc_line}",
        f"- procedure score: {_NOT_RECORDED if score is None else _num(score)}",
        f"- assistant characters: {condensed.get('assistant_chars', 0)}"
        f"; longest message: {condensed.get('longest_message_chars', 0)}",
        f"- read in full: {'no, cut at the byte cap' if condensed.get('truncated') else 'yes'}",
        "",
        "## What the person asked",
        "",
    ]
    for i, turn in enumerate(condensed.get("user_turns") or [], 1):
        head.append(f"{i}. {_one_line(turn)}")
    head += ["", "## Skills and briefs loaded", ""]
    loaded = [f"- skill {s['name']} ({s['version'] or 'no digest'})"
              for s in condensed.get("skills") or []]
    loaded += [f"- brief {b['type']} ({b['version'] or 'no file'})"
               for b in condensed.get("briefs") or []]
    head += loaded or ["- none"]
    head += ["", "## Final message", "",
             _one_line(condensed.get("final_message") or "")[
                 :FINAL_MESSAGE_CHARS] or "- none", ""]
    trail = condensed.get("trail") or []
    head += ["## Tool trail (evidence only; a failed call shows its class)", ""]
    body = []
    for i, entry in enumerate(trail, 1):
        mark = (f" — FAILED ({entry.get('class') or 'other'})"
                if entry.get("is_error") else "")
        body.append(f"{i}. {entry.get('tool')}: {entry.get('command')}{mark}")
    for sub in condensed.get("subagents") or []:
        body.append(f"- helper {sub.get('type') or 'unknown'}: "
                    f"{len(sub.get('trail') or [])} calls")
    cut = "… cut here"
    lines = list(head)
    chars = sum(len(line) + 1 for line in lines)
    shown = 0
    for line in body:
        if len(lines) + 2 > RUN_FILE_LINES or chars + len(line) + 1 + 40 > RUN_CHARS:
            break
        lines.append(line)
        chars += len(line) + 1
        shown += 1
    if shown < len(body):
        lines.append(f"{cut} ({len(body) - shown} more entries not shown)")
    text = "\n".join(lines[:RUN_FILE_LINES]) + "\n"
    if len(text) > RUN_CHARS:
        text = text[:RUN_CHARS - len(cut) - 2] + "\n" + cut + "\n"
    return text


def _one_line(text) -> str:
    return " ".join(str(text).split())


# ── the ledger ─────────────────────────────────────────────────────────


def empty_ledger() -> dict:
    return {"version": 1, "grades": {}, "filed": [], "ingested": [],
            "nights": {}}


def _float(value, default=0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return out if out == out and abs(out) != float("inf") else default


def clean_loaded(items) -> list:
    """`[{kind, name, version}]` and nothing else: kind `skill` or `brief`,
    a name of the brief-type shape, a hex version. Anything else is dropped,
    so a forged file can store no free text."""
    out = []
    for item in items if isinstance(items, list) else ():
        if not isinstance(item, dict):
            continue
        kind, name = item.get("kind"), item.get("name")
        version = item.get("version", "")
        if kind in ("skill", "brief") and isinstance(name, str) \
                and _TYPE_RE.match(name) and isinstance(version, str) \
                and _VERSION_RE.match(version):
            out.append({"kind": kind, "name": name, "version": version})
    return out[:64]


def _clean_night(night) -> Optional[dict]:
    """One night's authoritative record, as the daemon wrote it."""
    if not isinstance(night, dict) or not isinstance(night.get("nonce"), str):
        return None
    runs = []
    for run in night.get("runs") if isinstance(night.get("runs"), list) else ():
        if not isinstance(run, dict) or not isinstance(run.get("card_id"), str):
            continue
        score = run.get("procedure_score")
        runs.append({"card_id": run["card_id"], "at": _float(run.get("at")),
                     "procedure_score": float(score) if isinstance(
                         score, (int, float)) and not isinstance(score, bool)
                     and float(score) in SCORES else None,
                     "loaded": clean_loaded(run.get("loaded"))})
    return {"nonce": night["nonce"], "runs": runs[:MAX_SAMPLED * 4]}


def normalise_ledger(data, now: Optional[float] = None) -> dict:
    """The ledger as it is willing to be held: unknown keys kept, missing
    keys defaulted, a non-mapping reads empty, bounded at `LEDGER_MAX` (and
    `LEDGER_DAYS` when a clock is given). Newest kept."""
    if not isinstance(data, dict):
        return empty_ledger()
    out = dict(data)
    out["version"] = 1
    grades = {}
    raw = data.get("grades")
    for cid, entry in (raw.items() if isinstance(raw, dict) else ()):
        if not isinstance(cid, str) or not isinstance(entry, dict):
            continue
        grades[cid] = {**entry,
                       "day": str(entry.get("day") or ""),
                       "at": _float(entry.get("at")),
                       "scores": entry.get("scores")
                       if isinstance(entry.get("scores"), dict) else {},
                       "loaded": clean_loaded(entry.get("loaded")),
                       "blame": [x for x in entry.get("blame") or []
                                 if isinstance(x, str)]
                       if isinstance(entry.get("blame"), list) else []}
    if now is not None:
        floor = now - LEDGER_DAYS * 86400
        grades = {k: v for k, v in grades.items() if v["at"] >= floor}
    if len(grades) > LEDGER_MAX:
        keep = sorted(grades, key=lambda k: grades[k]["at"])[-LEDGER_MAX:]
        grades = {k: grades[k] for k in keep}
    out["grades"] = grades
    filed = []
    raw_filed = data.get("filed")
    for item in raw_filed if isinstance(raw_filed, list) else ():
        if not isinstance(item, dict) or not item.get("card_id"):
            continue
        state = str(item.get("state") or "open")
        filed.append({**item, "card_id": str(item["card_id"]),
                      "day": str(item.get("day") or ""),
                      "group": str(item.get("group") or ""),
                      "state": state if state in ("open", "merged", "gone")
                      else "open",
                      "settled_at": _float(item.get("settled_at"))})
    out["filed"] = filed[-LEDGER_MAX:]
    raw_ingested = data.get("ingested")
    ingested = [d for d in raw_ingested if isinstance(d, str)] \
        if isinstance(raw_ingested, list) else []
    out["ingested"] = ingested[-LEDGER_DAYS:]
    nights = {}
    raw_nights = data.get("nights")
    for day in sorted(raw_nights) if isinstance(raw_nights, dict) else ():
        clean = _clean_night(raw_nights[day])
        if clean is not None and isinstance(day, str) and _DAY_RE.match(day):
            nights[day] = clean
    out["nights"] = {d: nights[d] for d in sorted(nights)[-NIGHTS_MAX:]}
    return out


def load_ledger(path) -> dict:
    try:
        fd, size = tool_trail.open_regular(str(path))
        if fd is None or size > FILE_READ_BYTES:
            if fd is not None:
                os.close(fd)
            return empty_ledger()
        with os.fdopen(fd, "r", encoding="utf-8") as f:
            return normalise_ledger(json.load(f))
    except (OSError, ValueError):
        return empty_ledger()


def save_ledger(path, ledger: dict, now: Optional[float] = None) -> None:
    """Atomically, at 0600. `OSError` is logged, never raised."""
    path = Path(str(path))
    try:
        os.makedirs(path.parent, exist_ok=True)
        paths.atomic_write_json(path, normalise_ledger(dict(ledger), now),
                                mode=0o600, indent=2)
    except OSError:
        logger.warning("could not write %s", path, exc_info=True)


def record_filed(ledger: dict, card_id: str, day: str) -> dict:
    """A card a crew run filed, open until it settles."""
    ledger = normalise_ledger(ledger)
    if not any(e["card_id"] == card_id for e in ledger["filed"]):
        ledger["filed"].append({"card_id": str(card_id), "day": str(day),
                                "group": "", "state": "open",
                                "settled_at": 0.0})
    return ledger


# ── grades: validation and ingestion ───────────────────────────────────


def _blame_ok(path, root: str) -> bool:
    if not isinstance(path, str) or not path or path.startswith("/"):
        return False
    parts = path.split("/")
    if ".." in parts or "" in parts or "." in parts:
        return False
    if not (path in BLAME_FILES or path.startswith(BLAME_PREFIXES)):
        return False
    try:
        return (Path(root) / path).is_file()
    except OSError:
        return False


def validate_grades(doc, night, root: str) -> dict:
    """What of a model's `grades.json` is willing to be stored. `night` is
    the daemon's own record of that night (`ledger["nights"][day]`), never
    the folder's `input.json`, which the run can rewrite. Keeps card ids the
    night listed, scores in `SCORES`, Dark Army's own `procedure` score and
    blame paths that are relative, free of `..`, existing under `.claude/`,
    `docs/`, `CLAUDE.md` or `AGENTS.md`. No reason text is kept. `dropped`
    counts every refused entry. Every field is type-checked."""
    dropped = 0
    doc = doc if isinstance(doc, dict) else {}
    out = {"nonce": str(doc.get("nonce") or ""), "grades": {},
           "filed_group": "", "dropped": 0}
    runs = {r.get("card_id"): r for r in (night or {}).get("runs") or []
            if isinstance(r, dict)}
    raw = doc.get("grades")
    if raw is not None and not isinstance(raw, dict):
        dropped += 1
        raw = None
    for cid, entry in (raw.items() if raw else ()):
        run = runs.get(cid)
        if run is None or not isinstance(entry, dict):
            dropped += 1
            continue
        given = entry.get("scores") if isinstance(entry.get("scores"), dict) \
            else {}
        scores = {}
        for rubric in RUBRICS:
            if rubric == "procedure":
                scores[rubric] = run.get("procedure_score")
                continue
            value = given.get(rubric)
            ok = isinstance(value, (int, float)) and not isinstance(value, bool) \
                and float(value) in SCORES
            if value is not None and not ok:
                dropped += 1
            scores[rubric] = float(value) if ok else None
        blame = []
        listed = entry.get("blame")
        if listed is not None and not isinstance(listed, list):
            dropped += 1
            listed = []
        for path in listed or []:
            if _blame_ok(path, root):
                if path not in blame:
                    blame.append(path)
            else:
                dropped += 1
        out["grades"][cid] = {"scores": scores, "blame": blame}
    group = doc.get("filed_group")
    if group:
        if _blame_ok(group, root):
            out["filed_group"] = group
        else:
            dropped += 1
    out["dropped"] = dropped
    return out


def _ingest_one(ledger: dict, day: str, night: dict, grades: dict,
                root: str) -> dict:
    valid = validate_grades(grades, night, root)
    passes = {r: 0 for r in RUBRICS}
    groups = set()
    for run in night["runs"]:
        entry = valid["grades"].get(run["card_id"])
        if entry is None:
            continue
        ledger["grades"][run["card_id"]] = {
            "day": day, "at": run["at"], "scores": entry["scores"],
            "loaded": run["loaded"], "blame": entry["blame"]}
        for rubric in RUBRICS:
            value = entry["scores"].get(rubric)
            if value is not None and value >= PASS_SCORE:
                passes[rubric] += 1
        groups.update(entry["blame"])
    filed = False
    for item in ledger["filed"]:
        if item["day"] == day:
            filed = True
            if valid["filed_group"] and not item["group"]:
                item["group"] = valid["filed_group"]
    return {"day": day, "runs": len(valid["grades"]),
            "pass_efficiency": passes["efficiency"],
            "pass_tests": passes["tests"],
            "pass_verbosity": passes["verbosity"],
            "pass_procedure": passes["procedure"],
            "groups": len(groups), "dropped": valid["dropped"],
            "card_filed": filed}


def ingest(ledger: dict, folder_docs: Iterable, root: str) -> tuple:
    """Fold the nights' `grades.json` files into the ledger, judged against
    **the daemon's own record of the night** (`ledger["nights"]`, written by
    `prepare_folder`), never the folder's `input.json`, which the run can
    rewrite. A folder is ingested only when its `grades.json` carries that
    night's nonce and its day is not already in `ingested`. A folder that
    fails to parse is marked ingested with one dropped entry, so the next
    night moves on. Returns `(ledger, counts)`, one dict per night folded."""
    ledger = normalise_ledger(ledger)
    counts = []
    for folder in folder_docs:
        try:
            day = str(folder.get("day") or "")
            night = ledger["nights"].get(day)
            grades = folder.get("grades")
            if not day or day in ledger["ingested"] or night is None \
                    or not isinstance(grades, dict):
                continue
            if not night["nonce"] or grades.get("nonce") != night["nonce"]:
                continue
        except Exception:
            logger.debug("crew folder unreadable", exc_info=True)
            continue
        try:
            counts.append(_ingest_one(ledger, day, night, grades, root))
        except Exception:
            logger.warning("crew grades for %s did not parse", day,
                           exc_info=True)
            counts.append({"day": day, "runs": 0, "pass_efficiency": 0,
                           "pass_tests": 0, "pass_verbosity": 0,
                           "pass_procedure": 0, "groups": 0, "dropped": 1,
                           "card_filed": False})
        ledger["ingested"].append(day)
    return ledger, counts


def settle_filed(ledger: dict, cards_by_id: dict, now: float) -> tuple:
    """Move an `open` filed card to `merged` (its `merge_state` says so) or
    `gone` (the board no longer has it). `cards_by_id` maps an id to its card
    or to `None`; an id missing from it is left alone. The state is sticky.
    Returns `(ledger, [{state, days}])` for what changed now."""
    ledger = normalise_ledger(ledger)
    settled = []
    for item in ledger["filed"]:
        if item["state"] != "open" or item["card_id"] not in cards_by_id:
            continue
        card = cards_by_id[item["card_id"]]
        if card is None:
            state, at = "gone", now
        elif card.get("merge_state") == "merged":
            state = "merged"
            # `record_merge` stamps `updated_at`; `done_at` is the close,
            # which can be days before the edit landed.
            at = _float(card.get("updated_at") or card.get("done_at"), now)
            item["merged_at"] = at
        else:
            continue
        item["state"] = state
        item["settled_at"] = now
        try:
            days = max(int((now - _day_start(item["day"])) // 86400), 0)
        except (ValueError, TypeError):
            days = 0
        settled.append({"state": state, "days": days})
    return ledger, settled


def approval(ledger: dict) -> dict:
    """How many Crew cards were filed, merged, deleted and are still open,
    with the sentence a report opens with."""
    filed = normalise_ledger(ledger)["filed"]
    merged = sum(1 for e in filed if e["state"] == "merged")
    gone = sum(1 for e in filed if e["state"] == "gone")
    open_ = sum(1 for e in filed if e["state"] == "open")
    if not filed:
        line = "Crew cards: none filed yet."
    else:
        line = (f"Crew cards: {merged} merged, {gone} deleted, "
                f"{open_} still open ({len(filed)} filed).")
    return {"filed": len(filed), "merged": merged, "gone": gone,
            "open": open_, "line": line}


def _matches(group: str, loaded: list) -> bool:
    if group in BLAME_FILES:
        return True
    for item in loaded or ():
        name = str(item.get("name") or "")
        if item.get("kind") == "skill" and group == \
                f".claude/skills/{name}/SKILL.md":
            return True
        if item.get("kind") == "brief" and group == f".claude/agents/{name}.md":
            return True
    return False


def _rate(passed: int, total: int) -> Optional[float]:
    return None if total == 0 else passed / total


def before_after(ledger: dict, group: str, merged_at: float,
                 days: int = BEFORE_AFTER_DAYS) -> dict:
    """The efficiency pass rate (`PASS_SCORE` or better) over runs that
    loaded `group`, in the `days` before `merged_at` against the `days`
    from it. A side with no graded runs is `None` with `n` 0, never 0%."""
    span = days * 86400
    sides = {"before": [0, 0], "after": [0, 0]}
    for entry in normalise_ledger(ledger)["grades"].values():
        value = entry["scores"].get("efficiency")
        if value is None or not _matches(group, entry["loaded"]):
            continue
        at = entry["at"]
        if merged_at - span <= at < merged_at:
            side = "before"
        elif merged_at <= at < merged_at + span:
            side = "after"
        else:
            continue
        sides[side][1] += 1
        sides[side][0] += 1 if value >= PASS_SCORE else 0
    return {"before_rate": _rate(*sides["before"]), "before_n": sides["before"][1],
            "after_rate": _rate(*sides["after"]), "after_n": sides["after"][1]}


def _pct(rate, n) -> str:
    return "no graded runs" if rate is None else f"{round(rate * 100)}% of {n}"


def _before_after_rows(ledger: dict, now: float) -> list:
    rows = []
    for item in ledger["filed"]:
        merged_at = _float(item.get("merged_at"))
        if item["state"] != "merged" or not item["group"] or not merged_at \
                or now - merged_at > SETTLED_WINDOW_DAYS * 86400:
            continue
        figures = before_after(ledger, item["group"], merged_at)
        merged_day = datetime.fromtimestamp(merged_at).strftime("%Y-%m-%d")
        rows.append({
            "group": item["group"], "card_id": item["card_id"],
            "merged_day": merged_day, **figures,
            "line": (f"{item['group']} was edited on {merged_day}: runs that "
                     f"loaded it passed efficiency "
                     f"{_pct(figures['before_rate'], figures['before_n'])} "
                     f"the week before and "
                     f"{_pct(figures['after_rate'], figures['after_n'])} "
                     f"the week after.")})
    return rows


def input_doc(day: str, prepared_at: float, nonce: str, runs: list,
              open_titles: Iterable, ledger: dict) -> dict:
    ledger = normalise_ledger(ledger)
    return {"version": 1, "day": day, "prepared_at": prepared_at,
            "nonce": nonce, "runs": runs,
            "open_crew_titles": [str(t) for t in open_titles or ()][:50],
            "approval": approval(ledger),
            "before_after": _before_after_rows(ledger, prepared_at)}


# ── preparing the folder ───────────────────────────────────────────────


def load_folders(root: str, today: str) -> list:
    """The `scout/*-maintenance-crew/` folders of the last `INGEST_DAYS`
    days, each `{day, input, grades}` (a missing or unreadable file is
    `None`). **Blocking.**"""
    base = Path(str(root)) / "scout"
    docs = []
    try:
        names = sorted(p.name for p in base.iterdir() if p.is_dir())
    except OSError:
        return docs
    try:
        floor = _day_start(today) - INGEST_DAYS * 86400
    except (ValueError, TypeError):
        return docs
    for name in names:
        day = name[:-len(FOLDER_SUFFIX)] if name.endswith(FOLDER_SUFFIX) else ""
        if not _DAY_RE.match(day):
            continue
        try:
            if _day_start(day) < floor or day >= today:
                continue
        except ValueError:
            continue
        docs.append({"day": day, "input": _read_json(base / name / "input.json"),
                     "grades": _read_json(base / name / "grades.json")})
    return docs


def _read_json(path):
    try:
        fd, size = tool_trail.open_regular(str(path))
        if fd is None or size > FILE_READ_BYTES:
            if fd is not None:
                os.close(fd)
            return None
        with os.fdopen(fd, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_private(path: Path, text: str) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                 | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(text)


def _subagent_files(transcript: str) -> list:
    base = Path(transcript).parent / Path(transcript).stem / "subagents"
    try:
        found = sorted(p for p in base.iterdir()
                       if p.name.startswith("agent-") and p.suffix == ".jsonl")
    except OSError:
        return []
    return [str(p) for p in found[:tool_trail.MAX_HELPER_FILES]]


def _figures(card_id: str, row: dict, health: Callable) -> dict:
    entry = None
    try:
        entry = health(card_id)
    except Exception:
        logger.debug("run-health reading failed", exc_info=True)
    reading = entry.get("reading") if isinstance(entry, dict) else None
    reading = reading if isinstance(reading, dict) else {}
    failed = reading.get("failed_calls")
    proc = row.get("procedure") if isinstance(row.get("procedure"), dict) else None
    return {"failed_calls": failed if isinstance(failed, int)
            and not isinstance(failed, bool) else None,
            "failed_kind": str(reading.get("failed_kind") or ""),
            "procedure": proc, "procedure_score": procedure_score(proc)}


def _default_health(card_id: str):
    from . import run_health
    return run_health.Ledger.load().entry_for(card_id)


def prepare_folder(root, day: str, rows: list, transcripts: Callable,
                   ledger_path, cards_by_id: dict, home: str, now: float, *,
                   open_titles: Iterable = (), health: Optional[Callable] = None,
                   nonce: Optional[str] = None) -> tuple:
    """Everything that blocks, in one executor hop: fold in the earlier
    nights (`ingest`, `settle_filed`), resolve and condense the sampled runs
    and write `scout/<day>-maintenance-crew/` (0700) with `runs/<n>.md` and
    `input.json` (0600), then save the ledger. Returns `(ok, detail, counts)`.

    `transcripts` maps a session id to its transcript path (`""` when it
    cannot be found). On no runs nothing is written under `scout/` and the
    detail is `NO_RUNS_LINE`; the ledger is still updated."""
    root = str(root)
    health = health or _default_health
    ledger = load_ledger(ledger_path)
    ledger, settled = settle_filed(ledger, cards_by_id, now)
    ledger, ingested = ingest(ledger, load_folders(root, day), root)
    counts = {"available": len(rows), "sampled": 0, "truncated": 0,
              "settled": settled, "ingested": ingested}
    resolved = []
    for row in rows:
        try:
            path = transcripts(row.get("session_id"))
        except Exception:
            logger.debug("transcript lookup failed", exc_info=True)
            path = ""
        if path:
            resolved.append((row, path))
    chosen = sample([r for r, _p in resolved], day)
    paths_by_card = {r.get("card_id"): p for r, p in resolved}
    if not chosen:
        save_ledger(ledger_path, ledger, now)
        return False, NO_RUNS_LINE, counts
    folder = Path(root) / "scout" / f"{day}{FOLDER_SUFFIX}"
    runs_dir = folder / "runs"
    os.makedirs(str(runs_dir), exist_ok=True)
    os.chmod(str(folder), 0o700)
    os.chmod(str(runs_dir), 0o700)
    run_docs = []
    for n, row in enumerate(chosen, 1):
        cid = row.get("card_id")
        transcript = paths_by_card[cid]
        condensed = condense(transcript, _subagent_files(transcript),
                             root=root, home=home)
        if condensed.get("truncated"):
            counts["truncated"] += 1
        figures = _figures(cid, row, health)
        _write_private(runs_dir / f"{n}.md", render_run(
            n, {"card_id": cid, "title": _safe(row.get("title"), 120, root, home)},
            condensed, figures))
        loaded = ([{"kind": "skill", "name": s["name"], "version": s["version"]}
                   for s in condensed["skills"]]
                  + [{"kind": "brief", "name": b["type"], "version": b["version"]}
                     for b in condensed["briefs"]])
        run_docs.append({"n": n, "card_id": cid,
                         "title": _safe(row.get("title"), 120, root, home),
                         "file": f"runs/{n}.md",
                         "procedure_score": figures["procedure_score"],
                         "at": _float(row.get("recorded_at")),
                         "loaded": loaded})
    counts["sampled"] = len(run_docs)
    doc = input_doc(day, now, nonce or secrets.token_hex(8), run_docs,
                    open_titles, ledger)
    _write_private(folder / "input.json", json.dumps(doc, indent=2))
    # The authoritative copy: ingestion trusts this, never the folder.
    ledger["nights"][day] = {"nonce": doc["nonce"], "runs": [
        {k: r[k] for k in ("card_id", "at", "procedure_score", "loaded")}
        for r in run_docs]}
    save_ledger(ledger_path, ledger, now)
    return True, "", counts
