"""The trial of the cheaper model for builders the person's own terminals send
(`docs/agents.md`, *Own-terminal builders: the trial*).

The stored shape, whose turn it is, what a build's transcripts and commits
say, the verdict and the result card's words. No daemon, no board and no
loop: `daemon_builder_trial.py` owns those.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import os
import re
import subprocess
from pathlib import Path

from . import agent_models, work_record

logger = logging.getLogger("dark-army")

BUILDS = 6
TRIAL_DAYS = 21
MIN_SAVING = 0.30
MIN_EVIDENCE = 2
QUIET_SECONDS = 6 * 3600
GIVE_UP_SECONDS = 72 * 3600
#: A spawn whose helper never appears is given its turn back after this.
APPEAR_SECONDS = 3600
#: Bounds on what a hook message may make the stored file hold.
MAX_SPAWNS = 32
MAX_ID_CHARS = 128
MAX_FOLDER_CHARS = 80

ARMS = ("cheaper", "dearer")
STATES = ("running",) + ARMS
#: The model each arm's replies must be on, off the approved table. The
#: cheaper arm is the builder brief's own pin: nothing is named for it,
#: because `sonnet` resolves to another one.
ARM_MODEL = {"cheaper": agent_models.ROLE_TABLE["implementer"][0],
             "dearer": agent_models.ROLE_TABLE["planner"][0]}
#: What the hook is told to add to a dearer build's spawn.
DEARER = "opus"

STOP_WORDS = ("STOP", "BLOCK", "FAIL", "ITERATE")
# One reply may carry `VERDICT:` and `VERIFY VERDICT:`; each label is read.
_VERDICT_RE = re.compile(
    r"(?i:\b(verify\s+)?verdict\b)[\s*_:`—–-]*"
    r"(PASS-WITH-MANUAL|PASS|FAIL|SHIP|ITERATE|BLOCK|WARN|CLEAN|STOP)\b")
_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]+$")
MIN_SUBJECT_CHARS = 15
MAX_TRANSCRIPT_BYTES = 64 * 1024 * 1024


# -- the stored shape ------------------------------------------------------

def _number(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    try:
        number = float(value)
    except OverflowError:
        return 0.0
    return number if math.isfinite(number) else 0.0


def _strings(value) -> list:
    return [str(v) for v in value if v] if isinstance(value, list) else []


def _build(raw: dict) -> dict:
    out = dict(raw)
    out["session_id"] = str(raw.get("session_id") or "")
    out["sessions"] = _strings(raw.get("sessions")) or _strings(
        [out["session_id"]])
    out["folders"] = _strings(raw.get("folders"))
    out["spawns"] = _strings(raw.get("spawns"))
    out["at"] = _number(raw.get("at"))
    out["closed_at"] = _number(raw.get("closed_at"))
    out["void"] = bool(raw.get("void"))
    out["landed"] = bool(raw.get("landed"))
    out["stops"] = int(_number(raw.get("stops")))
    out["reviews"] = int(_number(raw.get("reviews")))
    cost = raw.get("cost")
    out["cost"] = None if cost is None else _number(cost)
    return out


def clean(data) -> dict:
    """The stored file as this build reads it: unknown keys kept, missing ones
    defaulted, anything damaged a new trial."""
    data = data if isinstance(data, dict) else {}
    out = dict(data)
    out["v"] = 1
    out["started_at"] = _number(data.get("started_at"))
    out["rules"] = str(data.get("rules") or "")
    state = data.get("state")
    out["state"] = state if state in STATES else "running"
    out["reason"] = str(data.get("reason") or "")
    out["card_filed"] = bool(data.get("card_filed"))
    builds = data.get("builds")
    out["builds"] = [
        _build(b) for b in (builds if isinstance(builds, list) else [])
        if isinstance(b, dict) and b.get("arm") in ARMS
    ]
    return out


# -- turns -----------------------------------------------------------------

def align(state: dict, now: float, rules: str) -> dict:
    """Only builds checked under the same review rules are compared: a
    running trial whose rules differ from today's starts its six again. A
    settled one is never reopened."""
    if state["state"] != "running":
        return state
    if state["started_at"] and state["rules"] == rules:
        return state
    out = dict(state, started_at=now, rules=rules)
    if state["started_at"]:
        out["builds"] = []
    return out


def _model_for(arm: str) -> str:
    return DEARER if arm == "dearer" else ""


def assign(state: dict, now: float, session_id: str, tool_use_id: str,
           folders: list) -> tuple:
    """`(new_state, model)` for one builder about to be sent; `""` leaves the
    spawn as written."""
    if state["state"] != "running":
        return state, _model_for(state["state"])
    if not tool_use_id:
        return state, ""
    state = copy.deepcopy(state)
    for build in state["builds"]:
        if tool_use_id in build["spawns"]:
            return state, _model_for(build["arm"])
    shared = set(folders)
    for build in state["builds"]:
        if (not build["void"] and not build["closed_at"]
                and shared.intersection(build["folders"])):
            if len(build["spawns"]) >= MAX_SPAWNS:
                return state, _model_for(build["arm"])
            build["spawns"].append(tool_use_id)
            if session_id not in build["sessions"]:
                build["sessions"].append(session_id)
            return state, _model_for(build["arm"])
    counted = [b for b in state["builds"] if not b["void"]]
    if len(counted) >= BUILDS:
        # Six are in and nothing has been switched over yet.
        return state, DEARER
    taken = [b["arm"] for b in counted]
    arm = ("cheaper" if taken.count("cheaper") <= taken.count("dearer")
           else "dearer")
    state["builds"].append(_build({
        "arm": arm, "session_id": session_id, "spawns": [tool_use_id],
        "folders": list(folders), "at": now}))
    return state, _model_for(arm)


# -- reading a build back --------------------------------------------------

def helpers(dirs, session_id: str) -> list:
    """`(meta, agent_id, transcript_path)` for every helper of a session, in
    every account's projects folder."""
    if not _SESSION_RE.match(session_id or ""):
        return []
    found = []
    for folder in dirs:
        for meta_path in Path(folder).glob(
                "*/%s/subagents/agent-*.meta.json" % session_id):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(meta, dict):
                continue
            stem = meta_path.name[:-len(".meta.json")]
            found.append((meta, stem[len("agent-"):],
                          str(meta_path.with_name(stem + ".jsonl"))))
    return found


def _epoch(stamp) -> float:
    from datetime import datetime
    try:
        return datetime.fromisoformat(
            str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _blocks(entry: dict) -> list:
    message = entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] \
        if isinstance(content, list) else []


def read_transcript(path: str, cache: dict) -> dict:
    """What one helper's transcript says: when it began, what it was asked,
    the text of its commit commands and written files, and the verdict word of
    each report. Read again only when its file time has moved."""
    empty = {"mtime": 0.0, "first": 0.0, "prompt": "", "texts": [],
             "verdicts": [], "replied": False}
    try:
        stat = os.stat(path)
    except OSError:
        return empty
    held = cache.get(path)
    if held and held["mtime"] == stat.st_mtime:
        return held
    out = dict(empty, mtime=stat.st_mtime, texts=[], verdicts=[])
    if stat.st_size > MAX_TRANSCRIPT_BYTES:
        out["replied"] = True  # too big to read, and only a reply grows it
        return out
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict):
                    _read_entry(entry, out)
    except OSError:
        return empty
    cache[path] = out
    return out


def _read_entry(entry: dict, out: dict) -> None:
    if not out["first"]:
        out["first"] = _epoch(entry.get("timestamp"))
    if entry.get("type") == "user" and not out["prompt"]:
        out["prompt"] = "\n".join(
            str(b.get("text") or "") for b in _blocks(entry))
    if entry.get("type") != "assistant":
        return
    message = entry.get("message")
    model = message.get("model") if isinstance(message, dict) else None
    if not str(model or "").startswith("<"):  # `<synthetic>`: no model ran
        out["replied"] = True
    for block in _blocks(entry):
        if block.get("type") != "tool_use":
            continue
        name = block.get("name")
        given = block.get("input")
        given = given if isinstance(given, dict) else {}
        if name == "Bash":
            command = str(given.get("command") or "")
            if "commit" in command:
                out["texts"].append(command)
        elif name in ("Write", "Edit"):
            out["texts"].append(str(
                given.get("content") or given.get("new_string") or ""))
        elif name == "SubagentHandback":
            # The last word under each label; the reply is one review, and
            # a stop if either of them says so.
            last = {}
            for label, word in _VERDICT_RE.findall(
                    str(given.get("message") or "")):
                last[bool(label)] = word
            if last:
                words = list(last.values())
                out["verdicts"].append(next(
                    (w for w in words if w in STOP_WORDS), words[-1]))


def commit_subjects(root: str, since: float):
    """`(committed_at, subject)` for every commit on `main` since then, or
    None when git would not answer."""
    try:
        done = subprocess.run(
            work_record.argv_main_since(root, int(since)),
            env=work_record.git_env(), stdin=subprocess.DEVNULL,
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=30, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("builder trial: could not read main's commits: %s", exc)
        return None
    out = []
    for line in done.stdout.split("\n"):
        when, _, subject = line.partition("\x1f")
        if when.isdigit():
            out.append((int(when), subject))
    return out


def _names(prompt: str, folder: str) -> bool:
    paths = [r"(?:\.worktrees|direct)/" + re.escape(folder)]
    if folder.startswith("direct-"):
        # A direct run's folder `direct-x` holds the branch `direct/x`.
        paths.append("direct/" + re.escape(folder[len("direct-"):]))
    return bool(re.search(
        r"(?:%s)(?![A-Za-z0-9_-])" % "|".join(paths), prompt))


def follow(builds: list, now: float, dirs, suffixes: tuple, root: str,
           costs, cache: dict) -> dict:
    """What has changed about each open build, keyed by its first spawn:
    `{"void": True}`, or the closing figures once it is over. A build still
    going is absent. `costs(agent_ids)` is `HistoryStore.agent_costs`, or
    None while the ledger is shut. **Blocking**; executor only."""
    open_builds = [b for b in builds
                   if not b["void"] and not b["closed_at"] and b["spawns"]]
    if not open_builds or costs is None:
        return {}
    commits = commit_subjects(root, min(b["at"] for b in open_builds))
    if commits is None:
        return {}
    named = {f for b in builds if not b["void"] for f in b["folders"]}
    seen: dict = {}
    out = {}
    for build in open_builds:
        rows = []
        for session in build["sessions"]:
            if session not in seen:
                seen[session] = helpers(dirs, session)
            rows.extend(seen[session])
        found = _follow_one(build, rows, now, suffixes, named, commits,
                            costs, cache)
        if found:
            out[build["spawns"][0]] = found
    return out


def _follow_one(build, rows, now, suffixes, named, commits, costs, cache):
    spawns = set(build["spawns"])
    builders = [(agent, path) for meta, agent, path in rows
                if str(meta.get("toolUseId") or "") in spawns]
    if not builders:
        return {"void": True} if now - build["at"] >= APPEAR_SECONDS else None
    spent = costs([agent for agent, _ in builders])
    models = {m for row in spent.values() for m in row["models"]}
    if models - {ARM_MODEL[build["arm"]]}:
        return {"void": True}
    read = {agent: read_transcript(path, cache) for agent, path in builders}
    touched = [r["mtime"] for r in read.values()]
    answered = [agent for agent, r in read.items()
                if r["replied"] or spent.get(agent, {}).get("models")]
    if not answered:
        # Cancelled or refused: nothing was built, so the turn is free again.
        quiet = now - max([build["at"], *touched])
        return {"void": True} if quiet >= APPEAR_SECONDS else None
    if not all(spent.get(agent, {}).get("models") for agent in answered):
        # It replied and the ledger has no row yet: stays open. The trial's
        # end date still ends it.
        return None
    texts = [t for r in read.values() for t in r["texts"]]
    landed = any(
        len(subject) >= MIN_SUBJECT_CHARS and when >= int(build["at"])
        and any(subject in text for text in texts)
        for when, subject in commits)
    reviews = stops = 0
    for meta, _, path in rows:
        if not str(meta.get("agentType") or "").endswith(suffixes):
            continue
        review = read_transcript(path, cache)
        if review["first"] < int(build["at"]):
            continue
        mine = any(_names(review["prompt"], f) for f in build["folders"])
        if not mine and any(_names(review["prompt"], f) for f in named):
            continue
        touched.append(review["mtime"])
        reviews += len(review["verdicts"])
        stops += sum(1 for w in review["verdicts"] if w in STOP_WORDS)
    quiet = now - max(touched)
    if not (landed and quiet >= QUIET_SECONDS) and quiet < GIVE_UP_SECONDS:
        return None
    known = not any(spent[agent]["unpriced"] for agent in answered)
    cost = sum(spent[a]["cost"] for a in answered) if known else None
    return {"closed_at": now, "landed": landed, "stops": stops,
            "reviews": reviews, "cost": cost}


# -- the verdict -----------------------------------------------------------

def _closed(state: dict, arm: str = "") -> list:
    return [b for b in state["builds"]
            if not b["void"] and b["closed_at"] and (not arm or b["arm"] == arm)]


def figures(state: dict, arm: str) -> dict:
    """One model's closed builds, added up. `per_landed` is None when nothing
    landed or a cost is unknown."""
    builds = _closed(state, arm)
    landed = sum(1 for b in builds if b["landed"])
    known = all(b["cost"] is not None for b in builds)
    return {
        "builds": len(builds),
        "landed": landed,
        "reviewed": sum(1 for b in builds if b["reviews"]),
        "stops": sum(b["stops"] for b in builds),
        "cost_known": known,
        "per_landed": (sum(b["cost"] for b in builds) / landed
                       if known and landed else None),
    }


def verdict(state: dict, now: float):
    """`(answer, reason)` once six builds are closed or the three weeks are
    up, else None. Missing evidence counts as not passed."""
    ended = (state["started_at"]
             and now - state["started_at"] >= TRIAL_DAYS * 86400)
    if len(_closed(state)) < BUILDS and not ended:
        return None
    cheap, dear = figures(state, "cheaper"), figures(state, "dearer")
    both = (cheap, dear)
    if any(f["builds"] < BUILDS // 2 for f in both):
        return "dearer", "too_few"
    if any(f["landed"] < MIN_EVIDENCE for f in both):
        return "dearer", "not_landed"
    if any(f["reviewed"] < MIN_EVIDENCE for f in both):
        return "dearer", "no_reviews"
    if not all(f["cost_known"] for f in both):
        return "dearer", "cost_unknown"
    if cheap["stops"] / cheap["reviewed"] > dear["stops"] / dear["reviewed"]:
        return "dearer", "more_stops"
    if (not dear["per_landed"] or cheap["per_landed"]
            > dear["per_landed"] * (1 - MIN_SAVING) + 1e-9):
        return "dearer", "not_cheaper"
    return "cheaper", "passed"


def _clear_split(state: dict) -> bool:
    """Every cheaper build that landed cost less than every dearer one, three
    of each. Changes the words only, never the verdict."""
    cheap, dear = ([b["cost"] for b in _closed(state, arm)
                    if b["landed"] and b["cost"] is not None] for arm in ARMS)
    return (len(cheap) >= BUILDS // 2 and len(dear) >= BUILDS // 2
            and max(cheap) < min(dear))


_WHY = {
    "passed": "Reviews stopped its builds no more often, and each finished "
              "build cost at least 30% less.",
    "too_few": "Too few builds finished to compare the two.",
    "not_landed": "Too few of the builds reached the main line.",
    "no_reviews": "Too few of the builds had a review that could be read.",
    "cost_unknown": "The cost of a build could not be read.",
    "more_stops": "Reviews stopped the cheaper builds more often.",
    "not_cheaper": "Each finished build did not cost at least 30% less.",
}
_RULES = {
    "one": "the one-checker review rules",
    "three": "the three-checker review rules",
}


def _count(number: int, noun: str) -> str:
    return "%d %s%s" % (number, noun, "" if number == 1 else "s")


def words(state: dict) -> tuple:
    """The result card's title, summary and notes."""
    cheaper = state["state"] == "cheaper"
    came = sum(1 for b in state["builds"] if not b["void"])
    finished = len(_closed(state))
    counts = "%d of %d builds came in" % (came, BUILDS)
    if finished < came:
        counts += " and %d of them finished in time" % finished
    split = _clear_split(state)
    if finished < BUILDS:
        first = ("Only %s, so a saving is not proven and the dearer model is "
                 "used from now on." % counts)
    elif cheaper and split:
        first = ("The cheaper model stays: each of its builds that landed "
                 "cost less than each of the dearer ones.")
    elif cheaper:
        first = ("The cheaper model stays, but the saving is not proven: six "
                 "builds could show it by luck.")
    elif split:
        first = "The dearer model is used from now on."
    else:
        first = ("The dearer model is used from now on, and a saving from the "
                 "cheaper one is not proven.")
    title = ("Builder trial: the cheaper model stays" if cheaper else
             "Builder trial: your terminals' builders use the dearer model")
    summary = "%s %s" % (first, _WHY.get(state["reason"], ""))
    lines = [
        "Nothing to build. There is nothing for you to do: builders sent from "
        "your own terminals follow this answer by themselves.",
        "",
        summary,
        "",
    ]
    for arm, label in (("cheaper", "Cheaper model"), ("dearer", "Dearer model")):
        got = figures(state, arm)
        if got["per_landed"] is not None:
            each = "$%.2f" % got["per_landed"]
        else:
            each = "unknown" if not got["cost_known"] else "none landed"
        lines.append(
            "%s: %s, %d landed, %s per landed build, %s in %s."
            % (label, _count(got["builds"], "finished build"), got["landed"],
               each, _count(got["stops"], "review stop"),
               _count(got["reviewed"], "reviewed build")))
    lines += [
        "",
        "%s, all checked under %s."
        % (counts, _RULES.get(state["rules"], "one set of review rules")),
        "Prices are list prices, not a bill. Six builds is a small sample and "
        "can show a saving by luck.",
    ]
    return title, summary.strip(), "\n".join(lines)
