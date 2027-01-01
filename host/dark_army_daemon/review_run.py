"""Review runs — the pure half (docs/review-runs.md).

A review run is a chore, not a card: pick a project, a provider and the
after-steps, press Start, read the findings as a checklist, tick the fixes,
press Continue, and one terminal fixes exactly those and performs exactly the
ticked steps. This module holds every *decision* about that: the closed lists
of steps, the two parsers, the scope sentence, the prompt and the Continue
line, the record's shape and its bounds. It opens no pty, runs no git and
holds no loop state; `daemon_review.ReviewVerbsMixin` is the verbs.

Pure module: stdlib plus `paths`. **Nothing here is ever written under a
project** — the run folder is `paths.REVIEW_RUNS_DIR / <run id>`: Dark Army
writes `run.json` at Start and `picks.json` at Continue; the assistant writes
`findings.md` and `steps.md` there (a known exact path).

**The tick is the permission.** `prompt` names the ticked steps as the only
authorised ones; an unticked person-only step (commit, push, install,
restart, ship) is stated as not authorised.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Optional

from . import paths

logger = logging.getLogger("dark-army.review")

STATES = ("reviewing", "picks", "fixing", "done", "exited", "ended")
#: States in which the run still occupies a project (one live run per root).
LIVE_STATES = ("reviewing", "picks", "fixing")

GRADES = ("BLOCK", "FIX", "WARN", "NOTE")

MAX_RUNS = 20
MAX_PUBLISHED_RUNS = 8
MAX_FINDINGS = 40
MAX_LINE_CHARS = 200
MAX_FIX_CHARS = 400
#: Eight mixed kinds with four checks each offer 34 steps, and every offered
#: step must keep its own ledger line.
MAX_STEPS = 48
MAX_LEDGER_LINES = MAX_STEPS

FINDINGS_NAME = "findings.md"
PICKS_NAME = "picks.json"
STEPS_NAME = "steps.md"
RUN_NAME = "run.json"

#: How long a finished run stays listed (and its folder kept) so the reports
#: can be read, and the longest a run record is kept at all.
KEEP_FINISHED_SECONDS = 7 * 24 * 3600.0

_RESTART_HOW = (
    "osascript -e 'quit app \"Dark Army\"', wait until the app's pid is gone "
    "(up to 15 seconds; then kill -TERM the 'Dark Army.app/Contents/MacOS/"
    "Dark Army' parent and wait again, up to 15 seconds, until its pid is "
    "gone: it closes cleanly on that signal), sleep 2, open -a \"/Applications/Dark Army.app\", "
    "then wait for curl -s http://127.0.0.1:19874/api/state to answer. Never "
    "signal the pty broker: it holds this terminal and this run continues "
    "after the app comes back"
)

def _testflight_how(reruns) -> str:
    """Dark Army's own TestFlight step: start the workflow, then follow it
    to its end and re-run it when no runner picked it up, as many times as
    the `deploy_ci_reruns` preference says (`deploys.rerun_rule`)."""
    from . import deploys
    return (
        "first, when the repository has tools/ci_rerun_dropped.py, run "
        "python3 tools/ci_rerun_dropped.py --status --commit <the full sha of "
        "origin/main>: when its TestFlight line says RUNNING or WAITING FOR A "
        "GITHUB MACHINE, start no build beside it — follow a running one to "
        "its end, and report a waiting one as STEP testflight: waiting. "
        "When the command exits 1 or that line says UNKNOWN, GitHub could "
        "not be asked: start no build, and write STEP testflight: failed — "
        "the TestFlight status could not be read, with the reason it gave. "
        "Otherwise "
        "gh workflow run testflight.yml --ref main, then gh run list "
        "--workflow testflight.yml --limit 1 for the run URL, and follow it "
        "to its end (gh run watch <id> --exit-status, in a background shell "
        "or repeated short waits). "
        + deploys.rerun_rule(reruns, step="testflight") + " Write "
        "STEP testflight: done — <the run URL> when it passed, STEP "
        "testflight: failed — <the step and the run URL> otherwise; if gh is "
        "absent the step is failed in words, never done"
    )


#: Dark Army's own five. Each is `{id, label, how}`.
OWN_STEPS = (
    {"id": "rebuild", "label": "Rebuild",
     "how": "cd host && ./build.sh --allow-untagged --install"},
    {"id": "restart", "label": "Restart", "how": _RESTART_HOW},
    {"id": "commit", "label": "Commit",
     "how": "make one commit of the working tree in the repository's "
            "whole-sentence style"},
    {"id": "push", "label": "Push to the remote",
     "how": "git push to the upstream branch"},
    {"id": "testflight", "label": "TestFlight",
     "how": _testflight_how(2)},
)

#: What a project with no profile offers. Byte-equal to
#: `dark_army_menubar.review_steps.GENERIC_STEPS` (pinned by test_review_run).
GENERIC_STEPS = (
    {"id": "commit", "label": "Commit",
     "how": "make one commit of the working tree in the repository's "
            "whole-sentence style"},
    {"id": "push", "label": "Push to the remote",
     "how": "git push to the upstream branch"},
)

_STEP_ID_RE = re.compile(r"\A[a-z][a-z0-9_-]{0,23}\Z")


# --- the offer --------------------------------------------------------------

def _clean_step(raw) -> Optional[dict]:
    """One `{id, label, how}` from a dict or an `[id, label, how]` triple;
    None when it is not a well-formed step."""
    if isinstance(raw, dict):
        sid, label, how = raw.get("id"), raw.get("label"), raw.get("how")
    elif isinstance(raw, (list, tuple)) and len(raw) >= 3:
        sid, label, how = raw[0], raw[1], raw[2]
    else:
        return None
    if not isinstance(sid, str) or not _STEP_ID_RE.match(sid):
        return None
    if not isinstance(how, str) or not how.strip():
        return None
    label = label if isinstance(label, str) and label.strip() else sid
    return {"id": sid, "label": label.strip()[:MAX_LINE_CHARS],
            "how": how.strip()[:MAX_FIX_CHARS * 2]}


def steps_for(*, own: bool, after_steps, has_upstream: bool,
              ci_reruns: int = 2) -> list:
    """The after-steps a project offers: Dark Army's own five for its own
    checkout; else the pack ledger row's `after_steps`; else the generic
    commit and push. `push` is dropped without an upstream. Ids are unique."""
    if own:
        base = [dict(s) for s in OWN_STEPS]
        for step in base:
            if step["id"] == "testflight":
                step["how"] = _testflight_how(ci_reruns)
    else:
        base = []
        for raw in after_steps if isinstance(after_steps, list) else []:
            step = _clean_step(raw)
            if step is not None:
                base.append(step)
        if not base:
            base = [dict(s) for s in GENERIC_STEPS]
    seen: set = set()
    out = []
    for step in base[:MAX_STEPS]:
        if step["id"] in seen:
            continue
        if step["id"] == "push" and not has_upstream:
            continue
        seen.add(step["id"])
        out.append(step)
    return out


def scope_for(upstream: str, ahead: int, changed: int) -> tuple:
    """`(scope, line)`: `remote` with a sentence naming the commits ahead and
    the changed files, or `working-tree` when there is no remote branch."""
    upstream = str(upstream or "")
    ahead = max(0, int(ahead or 0))
    changed = max(0, int(changed or 0))
    if not upstream:
        return "working-tree", "no remote branch, uncommitted changes only"
    commits = f"{ahead} commit" + ("" if ahead == 1 else "s")
    files = f"{changed} changed file" + ("" if changed == 1 else "s")
    return "remote", f"everything not on the remote branch, {commits} ahead and {files}"


def pty_name(run_id: str) -> str:
    """The terminal's name: longer than any card's `title[:40]` and carrying
    the run id, so End's identity test can tell it from every other pty."""
    return f"review {run_id} — Dark Army's review run"


def folder_for(run_id: str) -> Path:
    return Path(str(paths.REVIEW_RUNS_DIR)) / str(run_id)


# --- the parsers ------------------------------------------------------------

_GRADE_RE = re.compile(
    r"\A\s*(?:[-*#>\s]*)(?:\*\*)?(BLOCK|FIX|WARN|NOTE)(?:\*\*)?\s*[·\-—:|]\s*(.+?)\s*\Z")
#: The report's closing "Do next" list repeats FIX lines; it is not findings.
_DO_NEXT_RE = re.compile(r"\A\s*[#*>\s]*Do next\b", re.IGNORECASE)
_FIELD_RE = re.compile(
    r"\A\s*(?:[-*]\s*)?(?:\*\*)?(Why it matters|Where|Fix|Confidence)"
    r"(?:\*\*)?\s*:\s*(?:\*\*)?\s*(.*?)\s*\Z", re.IGNORECASE)
_VERDICT_RE = re.compile(r"\A\s*VERDICT:\s*(SHIP|STOP)\b", re.IGNORECASE)


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def parse_findings(text: str) -> Optional[dict]:
    """The report `/review` writes (`SKILL.md`, step 6) as
    `{verdict, findings: [{index, grade, line, where, fix, confidence}],
    truncated}`, or None when the first non-blank line is not `VERDICT:`.
    Indices are 1-based in file order; every text is clamped; past
    `MAX_FINDINGS` the list stops and `truncated` is True."""
    lines = str(text or "").splitlines()
    first = next((ln for ln in lines if ln.strip()), "")
    m = _VERDICT_RE.match(first)
    if not m:
        return None
    verdict = m.group(1).upper()
    cands: list = []
    current: Optional[dict] = None
    for ln in lines[lines.index(first) + 1:]:
        g = _GRADE_RE.match(ln)
        if g:
            current = {"grade": g.group(1),
                       "line": _clip(g.group(2), MAX_LINE_CHARS),
                       "where": "", "fix": "", "confidence": "",
                       "_fields": False}
            cands.append(current)
            continue
        if _DO_NEXT_RE.match(ln) or ln.lstrip().startswith("#"):
            # A heading ends the block above it; what follows is not part of
            # it (the "Do next" list repeats FIX lines with no fields).
            current = None
            continue
        if current is None:
            continue
        f = _FIELD_RE.match(ln)
        if not f:
            continue
        current["_fields"] = True
        name = f.group(1).lower()
        value = f.group(2)
        if name == "where":
            current["where"] = _clip(value, MAX_LINE_CHARS)
        elif name == "fix":
            current["fix"] = _clip(value, MAX_FIX_CHARS)
        elif name == "confidence":
            current["confidence"] = _clip(value, 24)
    # A grade line is a finding only when a field line follows it: a summary
    # bullet list, or the closing "Do next" list, is not findings and must
    # not shift the numbering.
    real = [c for c in cands if c.pop("_fields")]
    truncated = len(real) > MAX_FINDINGS
    findings = []
    for n, c in enumerate(real[:MAX_FINDINGS], 1):
        findings.append({"index": n, **c})
    return {"verdict": verdict, "findings": findings, "truncated": truncated}


_STEP_LINE_RE = re.compile(
    r"\A\s*STEP\s+([a-z][a-z0-9_-]{0,23})\s*:\s*"
    r"(done|failed|skipped|started|waiting)\b\s*(?:[—\-:]\s*)?(.*?)\s*\Z",
    re.IGNORECASE)


#: The one link a step's words may carry to a client: a GitHub Actions run,
#: its job or attempt. The words are written by an agent, so no other host,
#: query or user part ever becomes a link.
_RUN_URL_RE = re.compile(
    r"https://github\.com/[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}"
    r"/actions/runs/[0-9]{1,20}(?:/(?:job|attempts)/[0-9]{1,20})?"
    r"(?![A-Za-z0-9_])")


def step_url(text) -> str:
    """The last GitHub Actions run link in `text`, `""` with none."""
    found = _RUN_URL_RE.findall(str(text or ""))
    return found[-1] if found else ""


def parse_steps(text: str) -> dict:
    """`{lines: [{id, status, words, url}], done}` from `STEP <id>: done|failed|
    skipped|started|waiting — <words>` lines; a later line for the same id
    replaces an earlier one in place (`started` then `done` reads as `done`). `done`
    is True when a line reading `DONE` follows. Bounded by
    `MAX_LEDGER_LINES`. `url` is `step_url` of the whole line's words,
    read before they are clipped."""
    order: list = []
    by_id: dict = {}
    done = False
    for ln in str(text or "").splitlines():
        if ln.strip().upper() == "DONE":
            done = True
            continue
        m = _STEP_LINE_RE.match(ln)
        if not m:
            continue
        sid = m.group(1).lower()
        row = {"id": sid, "status": m.group(2).lower(),
               "words": _clip(m.group(3), MAX_LINE_CHARS),
               "url": step_url(m.group(3))}
        if sid not in by_id:
            if len(order) >= MAX_LEDGER_LINES:
                continue
            order.append(sid)
        by_id[sid] = row
    return {"lines": [by_id[s] for s in order], "done": done}


# --- the words the terminal is given ---------------------------------------

def authorised_block(steps) -> str:
    """The ticked steps, each with its `how`, in order."""
    out = []
    for i, step in enumerate(steps or [], 1):
        out.append(f"{i}. {step['id']} — {step['label']}: {step['how']}")
    return "\n".join(out)


_PERSON_ONLY = ("commit", "push", "rebuild", "restart", "testflight")


def prompt(run: dict) -> str:
    """The first user turn. Leads with `/review remote` (so
    `dispatch.prompt_refusal` reads it as a slash command), then the
    `Dark Army review run:` block. A deploy run's is `deploys.prompt`."""
    if run.get("mode") == "deploy":
        from . import deploys
        return deploys.prompt(run)
    if run.get("mode") == "merge":
        from . import branch_merges
        return branch_merges.prompt(run)
    folder = f"~/.dark-army/review-runs/{run['id']}/"
    steps = list(run.get("steps") or [])
    ticked = {s["id"] for s in steps}
    lines = [
        "/review remote",
        "",
        "Dark Army review run:",
        f"- Run folder: {folder}",
        f"- Scope: {run.get('scope_line') or ''}",
        f"- Write `{FINDINGS_NAME}` in that folder in the report's own format "
        "(VERDICT line first, then the graded findings) and end the turn; "
        "do not ask anything, Dark Army shows the checklist.",
        "- Then wait for the Continue line from Dark Army. Do nothing else "
        "until it arrives.",
        f"- When it arrives, read `{PICKS_NAME}` in the same folder, fix the "
        "findings it lists and no others.",
    ]
    if steps:
        lines += ["- Then perform exactly these authorised steps, in order:",
                  authorised_block(steps)]
    else:
        lines += ["- No after-steps are authorised."]
    lines += [
        "- Any step not listed here is not authorised: do not commit, push, "
        "install, restart or ship.",
    ]
    unticked = [s for s in _PERSON_ONLY if s not in ticked]
    if unticked:
        lines.append("- Not authorised in this run: " + ", ".join(unticked) + ".")
    lines += [
        "- After each step append "
        "`STEP <id>: done|failed|skipped|started|waiting — "
        f"<one line>` to `{STEPS_NAME}` in the run folder. Once the fixes and "
        f"any steps are complete, always write `DONE` as the last line of "
        f"`{STEPS_NAME}`, even when no step was authorised.",
        "- `picks.json` lists each picked finding's number, grade and line "
        "under `fixes`; match the picks on that text, not on the number alone.",
        "- Never signal the pty broker; a restart keeps this terminal alive.",
    ]
    return "\n".join(lines)


def continue_line(run: dict, picks) -> str:
    """One printable line typed into the terminal at Continue. It names the
    picks file rather than the picks, and says no others."""
    n = len(list(picks or []))
    folder = f"~/.dark-army/review-runs/{run['id']}/"
    tail = (f"then perform the authorised steps in order and write a line per "
            f"step to {STEPS_NAME}" if run.get("steps")
            else "and perform no other step")
    line = (f"Dark Army: continue. Read {folder}{PICKS_NAME}, fix those "
            f"{n} finding{'' if n == 1 else 's'} and no others (match on the "
            f"grade and line text), {tail}, then write DONE last in "
            f"{STEPS_NAME}.")
    return "".join(c if 32 <= ord(c) < 127 or ord(c) > 160 else " "
                   for c in line)


def drift_key(run: dict) -> tuple:
    """What a client would redraw for this run: state, finding and ledger
    counts, picks and the end stamp."""
    return (str(run.get("state") or ""), len(run.get("findings") or []),
            len(run.get("ledger") or []), tuple(run.get("picks") or ()),
            str(run.get("session_id") or ""), bool(run.get("ended_at")),
            float(run.get("finished_at") or 0.0), str(run.get("error") or ""))


def digest_of(findings) -> str:
    raw = json.dumps(findings or [], sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


# --- the record --------------------------------------------------------------

RECORD_DEFAULTS = {
    "id": "", "root": "", "project": "", "tool": "", "state": "reviewing",
    "scope": "", "scope_line": "", "upstream": "", "handle": "",
    "session_id": "", "started_at": 0.0, "findings_at": 0.0,
    "decided_at": 0.0, "finished_at": 0.0, "verdict": "", "error": "",
    "findings_digest": "", "truncated": False,
    # A deploy run (`deploys.MODE`) skips the picks pause; `""` is a review.
    # The remote and its visibility ride the prompt and the Deploy group.
    "mode": "", "remote": "", "visibility": "",
    # The version a deploy run releases (`releases.py`); `""` for a run
    # started before versioned deploys, or any other mode.
    "release_version": "",
    # A merge run (`branch_merges.MODE`) reviews one branch with no card,
    # fixes it and merges it into the trunk; never pushes.
    "branch": "", "trunk": "", "worktree": "",
    # A finished deploy somebody typed into afterwards: its terminal is
    # theirs now, and Dark Army never closes it by itself.
    "keep_open": False,
    # A finished deploy whose terminal Dark Army closed (unasked, or ahead
    # of another run's start), so a failed check outlives it on the Deploy
    # row (a person's End never sets it).
    "closed_itself": False,
    # Who pressed Deploy (`"lead"` or `"person"`, `""` reads as the person)
    # and, for a Lead, the tab, terminal and name it was.
    "pressed_by": "", "pressed_tab": "", "pressed_terminal": "",
    "pressed_label": "",
    # Who stopped the run; the digest of the question its Lead was told; when
    # the run first asked. None of these rides a snapshot.
    "stopped_by": "", "told_lead": "", "asked_at": 0.0,
}

#: The first words of a deploy's `ci` line while it waits for an answer. The
#: step stays `started`, so the run stays open (`docs/deploy.md`).
ASK_WORDS = "waiting for an answer"


def ci_line(run: dict) -> dict:
    """The run's `ci` ledger line, `{}` with none."""
    for line in run.get("ledger") or []:
        if isinstance(line, dict) and line.get("id") == "ci":
            return line
    return {}


def asking(run: dict) -> bool:
    """Whether this deploy run's red check waits for an answer."""
    line = ci_line(run)
    return (run.get("mode") == "deploy" and run.get("state") == "fixing"
            and line.get("status") == "started"
            and str(line.get("words") or "").startswith(ASK_WORDS))

#: The modes that fix their own BLOCK and FIX findings: no picks pause, so
#: no `review_picks` Needs you entry and no picks buzz.
AUTO_FIX_MODES = ("deploy", "merge")


def _landed_deploy_statuses(run: dict) -> Optional[dict]:
    """`{step id: status}` for a deploy whose push is `done` and whose every
    authorised step has a ledger line; None for anything else. It reads no
    state."""
    if run.get("mode") != "deploy":
        return None
    status = {str(ln.get("id") or ""): ln.get("status")
              for ln in run.get("ledger") or []}
    wanted = {str(s.get("id") or "") for s in run.get("steps") or []}
    if status.get("push") != "done" or not wanted <= set(status):
        return None
    return status


def finished_clean(run: dict) -> bool:
    """Whether a `done` deploy leaves nothing for a person to read in its
    terminal: the push is `done` and every authorised step and every ledger
    line is `done` or `skipped`. A failed, unsettled or missing step, or a
    push that was skipped, is False."""
    if run.get("state") != "done":
        return False
    status = _landed_deploy_statuses(run)
    return status is not None \
        and all(v in ("done", "skipped") for v in status.values())


def _landed_check_is(run: dict, word: str) -> bool:
    """Whether a deploy landed, its GitHub check (`ci`) reads `word` and
    every other line is `done` or `skipped`. It reads no state."""
    status = _landed_deploy_statuses(run)
    return status is not None and status.get("ci") == word \
        and all(v in ("done", "skipped")
                for sid, v in status.items() if sid != "ci")


def check_failed_after_push(run: dict) -> bool:
    """Whether a deploy landed and only its GitHub check failed. It still
    holds once the run is `ended`."""
    return _landed_check_is(run, "failed")


def check_waiting_after_push(run: dict) -> bool:
    """`check_failed_after_push`'s twin for a check that was still waiting
    for a GitHub machine when the run last looked."""
    return _landed_check_is(run, "waiting")


def finished_check_failed(run: dict) -> bool:
    """`check_failed_after_push` of a `done` run: its terminal closes itself
    too, and the Deploy row keeps the failure."""
    return run.get("state") == "done" and check_failed_after_push(run)


def finished_check_waiting(run: dict) -> bool:
    """`check_waiting_after_push` of a `done` run: its terminal closes
    itself and the Deploy row keeps the wait."""
    return run.get("state") == "done" and check_waiting_after_push(run)


def merge_finished_clean(run: dict) -> bool:
    """Whether a `done` merge run (`branch_merges.MODE`) left nothing to
    read: its merge step is `done` and every authorised step and every
    ledger line is `done` or `skipped`. Only Merge all acts on it — a
    chain waiting on the project closes such a terminal so the next branch
    can start; a lone merge keeps its terminal for the person."""
    if run.get("mode") != "merge" or run.get("state") != "done":
        return False
    status = {str(ln.get("id") or ""): ln.get("status")
              for ln in run.get("ledger") or []}
    wanted = {str(s.get("id") or "") for s in run.get("steps") or []}
    return (status.get("merge") == "done" and wanted <= set(status)
            and all(v in ("done", "skipped") for v in status.values()))


def new_record(*, run_id: str, root: str, project: str, tool: str, scope: str,
               scope_line: str, upstream: str, steps: list, now: float) -> dict:
    rec = dict(RECORD_DEFAULTS)
    rec.update({"id": run_id, "root": root, "project": project, "tool": tool,
                "scope": scope, "scope_line": scope_line,
                "upstream": upstream, "started_at": float(now)})
    rec["steps"] = [dict(s) for s in steps]
    rec["findings"] = []
    rec["picks"] = []
    rec["ledger"] = []
    return rec


def _normalise(raw) -> Optional[dict]:
    if not isinstance(raw, dict):
        return None
    out = dict(raw)
    for key, default in RECORD_DEFAULTS.items():
        value = out.get(key)
        if isinstance(default, bool):
            out[key] = value if isinstance(value, bool) else default
        elif isinstance(default, float):
            try:
                out[key] = float(value) if value is not None else default
            except (TypeError, ValueError):
                out[key] = default
        else:
            out[key] = value if isinstance(value, str) else default
    for key in ("steps", "findings", "ledger"):
        value = out.get(key)
        out[key] = [v for v in value if isinstance(v, dict)] \
            if isinstance(value, list) else []
    picks = out.get("picks")
    out["picks"] = [int(p) for p in picks if isinstance(p, int)
                    and not isinstance(p, bool)] \
        if isinstance(picks, list) else []
    if not out["id"]:
        return None
    if out["state"] not in STATES:
        out["state"] = "exited"
    return out


def load_records(path) -> list:
    """The records at `path`: unknown keys kept, missing keys defaulted, a
    corrupt or missing file `[]` — never a raise (this runs in `__init__`)."""
    try:
        raw = Path(str(path)).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError:
        logger.warning("could not read %s", path, exc_info=True)
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("ignoring corrupt %s", path)
        return []
    items = data.get("runs") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    out = []
    for item in items:
        rec = _normalise(item)
        if rec is not None:
            out.append(rec)
    return out[-MAX_RUNS:]


def save_records(path, records: list) -> None:
    """Write atomically at 0600. `OSError` is logged, never raised."""
    path = Path(str(path))
    try:
        paths.ensure_state_dir()
        os.makedirs(path.parent, exist_ok=True)
        paths.atomic_write_json(path, {"version": 1, "runs": list(records or [])},
                                mode=0o600, indent=2)
    except OSError:
        logger.warning("could not write %s", path, exc_info=True)


def prune(records: list, now: float) -> tuple:
    """`(kept, dropped)`: finished runs older than `KEEP_FINISHED_SECONDS`
    are dropped, then the oldest past `MAX_RUNS`; live runs are never
    dropped."""
    kept = []
    dropped = []
    for rec in records:
        finished = float(rec.get("finished_at") or 0.0)
        if rec.get("state") not in LIVE_STATES and finished \
                and now - finished > KEEP_FINISHED_SECONDS:
            dropped.append(rec)
        else:
            kept.append(rec)
    while len(kept) > MAX_RUNS:
        victim = next((r for r in kept if r.get("state") not in LIVE_STATES),
                      None)
        if victim is None:
            break
        kept.remove(victim)
        dropped.append(victim)
    return kept, dropped
