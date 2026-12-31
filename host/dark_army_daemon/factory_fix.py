"""The Delivery Agent's repair lane: the pure rules (`docs/delivery-lead.md`).

What it may change, what needs a yes, how many, what a refusal says, how the
record on disk reads and whether a fix helped. No git, no clock, no I/O;
`daemon_factory_fix.py` does the work and asks here.

**The protected list is code, not configuration.** No map, brief or answer
widens it, and it holds the lane's own rules. Anything unreadable is refused.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Sequence

from . import factory_flow as flow
from . import fast_track as ft
from . import project_pace

DAY_SECONDS = 86_400.0
#: Hand-ins in 24 hours; a failed one counts.
MAX_PER_DAY = 3
MAX_FILES = 10
MAX_LINES = 600
#: After this many failed or taken-back fixes in a row it only watches.
MAX_MISSES = 2
#: For this long after the switch first went on, an ask-first change needs the
#: person's own yes; after that the Chief Agent decides.
PERSON_SECONDS = 14 * DAY_SECONDS
MAX_TEXT = 600
MAX_CAUSE = 400
#: How much shorter the step should get, in percent, said before the work.
EXPECT = (5, 95)
MAX_TITLE = 80
MAX_DECLARED = 10
MAX_RECORDS = 200
#: How many past fixes the clients draw.
SHOWN = 5

STAGES = ("asking", "allowed", "preparing", "working", "checking", "landing",
          "landed", "ended", "taken_back")
OPEN_STAGES = ("asking", "allowed", "preparing", "working", "checking",
               "landing")
#: Stages that hold the lane's one copy of the code.
BUSY_STAGES = ("preparing", "working", "checking", "landing")

# -- measuring ---------------------------------------------------------------

#: A change smaller than this is noise.
MATTERS_PCT = 15
#: Test turns wanted on both sides, the shortest wait before a result, and
#: when a result that never came is "cannot tell".
MIN_SAMPLE = 30
#: Cards wanted on both sides for the other steps.
MIN_CARDS = 5
MEASURE_AFTER = 12 * 3600.0
MEASURE_UNTIL = 3 * DAY_SECONDS
#: More red landings than this (share of runs) is worse, whatever the wait.
RED_ROSE = 0.10
RESULTS = ("better", "same", "worse", "unknown")

# -- what it may touch -------------------------------------------------------

#: The only areas this lane knows at all; any other path is never touched.
#: Product code is named file by file, so a new module starts protected.
_AREAS = ("tools/", "docs/", "host/tests/", ".claude/skills/",
          ".claude/agents/", ".agents/", ".codex/", ".grok/",
          "host/dark_army_daemon/board_queue.py",
          "host/dark_army_daemon/run_health.py",
          "host/dark_army_daemon/run_estimate.py",
          "host/dark_army_daemon/readiness.py",
          "host/dark_army_daemon/merge_overlap.py",
          "host/dark_army_daemon/merge_trip.py",
          "host/dark_army_daemon/card_size.py",
          "host/dark_army_daemon/review_run.py",
          "host/dark_army_daemon/procedure_check.py",
          "host/dark_army_daemon/crew_check.py",
          "host/dark_army_daemon/tests_first.py",
          "host/dark_army_daemon/scratch_sweep.py",
          "host/dark_army_daemon/samples.py")

#: Never, whoever says yes. Lower case, whole paths or folders ending in `/`.
_NEVER = (
    # The lane's own rules, limits, brief and measuring.
    "host/dark_army_daemon/factory_fix.py",
    "host/dark_army_daemon/daemon_factory_fix.py",
    "host/dark_army_daemon/factory_flow.py",
    "host/dark_army_daemon/daemon_factory.py",
    "host/dark_army_daemon/delivery.py",
    "docs/delivery-lead.md", "docs/delivery-lead-brief.md",
    # How a landing is judged.
    "tools/full_run.py", "tools/landing_check.py", "tools/other_mac.py", "tools/touched_tests.py",
    "tools/other_mac_projects.py", "host/dark_army_daemon/machine_wall.py",
    "host/dark_army_daemon/machine_projects.py",
    "tools/train_blame.py",
    # What says a test may be taken out and pay for nothing.
    "tools/flaky_list.py",
    "host/tests/guard_tier.py", "host/tests/slow_tier.py",
    "host/tests/ui_counts.py", "host/tests/swift_pin_keep.py",
    "tools/suite_budget.py", "host/tests/budget/",
    "host/tests/budget_watch.py", "host/dark_army_daemon/daemon_test_limits.py",
    ".dark-army/", ".claude/skills/buildidea/gate.sh",
    ".claude/skills/buildidea/inherited.py",
    ".claude/settings.json", ".claude/settings.local.json", ".claude/hooks/",
    "docs/agent-context.json", "claude.md", "agents.md", "docs/decisions/",
    "host/dark_army_daemon/merges.py", "host/dark_army_daemon/fast_track.py",
    "host/dark_army_daemon/daemon_fast_track.py",
    # Doors, keys, pairing, enrolment and permissions.
    "host/dark_army_daemon/api_server.py",
    "host/dark_army_daemon/enrollment.py", "host/dark_army_daemon/devices.py",
    "host/dark_army_daemon/daemon_board.py",
    "host/dark_army_daemon/launch_accounts.py",
    "host/dark_army_daemon/trust_marks.py",
    "host/dark_army_daemon/daemon_rebuild.py",
    "host/dark_army_daemon/chief_rebuild.py",
    "host/dark_army_daemon/channel_server.py",
    "host/dark_army_daemon/lead_permission.py",
    "host/dark_army_daemon/daemon_lead_permission.py",
    "host/dark_army_daemon/dispatch.py", "host/dark_army_daemon/chief.py",
    "host/dark_army_daemon/daemon_chief.py",
    "host/dark_army_daemon/daemon.py",
    "host/dark_army_daemon/mission.py", "host/dark_army_daemon/origin.py",
    "host/dark_army_menubar/hooks.py", "relay/",
    # Saved data and the program that keeps terminals alive.
    "host/dark_army_daemon/paths.py", "host/dark_army_daemon/board.py",
    "host/dark_army_menubar/preferences.py",
    # Building, signing, releasing, and what runs on somebody else's machine.
    ".github/", ".githooks/", "host/build.sh", "host/setup.py",
    ".claude/skills/releasing/",
)
#: A name anywhere holding one of these is never touched either.
_NEVER_WORDS = ("ptyhost", "pty_broker", "ptybroker", "pairing", "sealed",
                "secret", "token", "relay", "launchd", "self_restart", "signing", "release", "semgrep",
                "entitlements", ".xcodeproj", "conftest", "factory_fix",
                "factory_flow", "delivery_lead", "guard", "hook", "tools/ci_",
                "baseline", "frozen", "deploy", "security", "transport",
                "kill-switch", "pty-broker", "fast-track", "delivery-lead",
                "landing_check", "enrol", "crypto", "kill_switch")

#: Allowed with a recorded yes: a mistake here slows or misleads every agent.
_ASK_FIRST = ("tools/suite_lock.py", "tools/run_tmp.py", "tools/quiet_mac.py",
              "tools/panel_tests.py",
              "tools/suite_line_report.py", ".claude/skills/",
              ".claude/agents/", ".agents/", ".codex/", ".grok/",
              "host/dark_army_daemon/board_queue.py",
              "docs/chief-agent-brief.md", "docs/mission-control-brief.md",
              "docs/machine-load.md", "docs/chief-agent.md",
              "docs/channel-tools.md", "docs/card-worktrees.md",
              "tools/skill_lint.py", "tools/swift_pin_audit.py",
              "tools/touched_tests.py",
              "host/dark_army_daemon/merge_trip.py",
              "host/dark_army_daemon/scratch_sweep.py")
#: The contracts every agent reads, by the start of their names.
_ASK_FIRST_STARTS = ("docs/context-", "docs/agent")


def _under(path: str, rules: Sequence[str]) -> bool:
    return any(path.startswith(r) if r.endswith("/") else path == r
               for r in rules)


def never(path) -> bool:
    """Whether no answer may allow this path. Judged without case: the Mac's
    filesystem does not tell `Claude.md` from `CLAUDE.md`."""
    low = str(path or "").casefold()
    if not low.isascii():
        return True
    parts = low.split("/")
    if not low or low.startswith(("/", "~")) or "\\" in low \
            or any(p in ("", ".", "..") for p in parts):
        return True
    if not _under(low, _AREAS) or _under(low, _NEVER) or any(w in low for w in _NEVER_WORDS):
        return True
    # The names no fast track may touch either (lock files, project files,
    # test configuration); its folders are judged above, not here.
    return ft.always_never("x/" + parts[-1])


def ask_first(path) -> bool:
    low = str(path or "").casefold()
    return _under(low, _ASK_FIRST) or low.startswith(_ASK_FIRST_STARTS)


NEVER_REFUSAL = ("{} guards how work is checked, kept or let in, so this lane "
                 "never changes it. File a card instead.")
OFF_REFUSAL = ("Putting fixes on main is switched off. Only the person turns "
               "it on. Report what you would do instead.")
STARTING_REFUSAL = "Dark Army is still starting. Try again in a minute."
OPEN_REFUSAL = "One fix at a time: {} is still open."
DAY_REFUSAL = ("Three hand-ins were already made in the last 24 hours. Report "
               "the next fix instead.")
MISSED_REFUSAL = ("The last two fixes failed or were taken back, so this lane "
                  "only watches until the Chief Agent sets it going again on "
                  "the person's word.")
FILES_REFUSAL = "Name one to ten files the fix will change."
CLAIM_REFUSAL = ("Say in title what the fix does, in cause why the step is "
                 "stuck, in station the step whose wait should fall, and in "
                 "expect_percent how much shorter it should get (5 to 95).")
PERSON_REFUSAL = ("For the first two weeks this needs the person's own yes. "
                  "Ask them with dark_army_queue_ask, card_id {}; Dark Army "
                  "adds the two answers.")
NOT_ASKING_REFUSAL = "no fix with that id is waiting for a yes"
NOT_WORKING_REFUSAL = "no fix of yours is being worked on"
#: The two answers Dark Army puts on such a question; only the first is a yes.
YES, NO = "Yes, allow it", "No, leave it"


def is_fix(ident) -> bool:
    return bool(re.fullmatch(r"fix-[0-9a-f]{8}", str(ident or "")))


def guard_tests(root) -> Optional[frozenset]:
    """The test files every small run holds (`host/tests/guard_tier.py`), read
    from the main checkout. None when it cannot be read, which refuses any
    test change. Blocking; executor."""
    try:
        text = (Path(str(root)) / "host/tests/guard_tier.py").read_text(
            encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    names = frozenset(re.findall(r'"(test_\w+\.py)(?:::[^"]*)?"', text))
    return names or None


def declared(files) -> tuple:
    """`(files, refusal, needs a yes)` for the files a fix says it will
    change."""
    if not isinstance(files, (list, tuple)) \
            or not 0 < len(files) <= MAX_DECLARED \
            or not all(isinstance(f, str) and f.strip() for f in files):
        return (), FILES_REFUSAL, False
    names = tuple(dict.fromkeys(f.strip() for f in files))
    for name in names:
        if never(name):
            return names, NEVER_REFUSAL.format(name), False
    return names, "", any(ask_first(n) for n in names)


#: What may come unnamed: a test itself, never the data or helpers beside it.
_TEST_FILE = re.compile(r"(?:^|/)(?:test_\w+\.py|\w+Tests\.swift)$")


def judge(changes, named: Sequence[str] = (),
          guarded: Optional[frozenset] = frozenset()) -> ft.Verdict:
    """The whole diff. `named` are the files the fix said it would change,
    ask-first ones with their yes; only a plain test may come beside them.
    `guarded` are the guard tests,
    which this lane never edits."""
    if changes is None:
        return ft.Verdict(False, "area",
                          ("Dark Army could not read the whole change.",))
    if not changes:
        return ft.Verdict(False, "area", ("There is no change to land.",))
    figures = {"files": len(changes),
               "lines": sum(len(c.added) + len(c.removed) for c in changes)}

    def no(code: str, words: str) -> ft.Verdict:
        return ft.Verdict(False, code, (words,), figures)

    for change in changes:
        if never(change.path):
            return no("area", NEVER_REFUSAL.format(change.path))
        if change.path not in named and (
                ask_first(change.path) or not _TEST_FILE.search(change.path)):
            return no("area", f"{change.path} was not named when the fix was "
                      "started; start it again and name it.")
        if ft.is_test(change.path) and (
                guarded is None or change.path.split("/")[-1] in guarded):
            return no("area", NEVER_REFUSAL.format(change.path))
        words = ft._kind_refusal(change)
        if words and not (change.status == "M" and not change.binary
                          and change.old_mode == change.new_mode
                          and change.new_mode in ("100644", "100755")):
            return no("file_kind", words)
        if any(ft._SECURITY.search(line)
               for line in change.added + change.removed):
            return no("words", f"{change.path} changes a line about who is "
                      "let in or what is kept private.")
    words = ft._weakened(changes)
    if words:
        return no("tests_weakened", words)
    if figures["files"] > MAX_FILES:
        return no("size", f"Too big: {figures['files']} files (limit "
                  f"{MAX_FILES}). File a card.")
    if figures["lines"] > MAX_LINES:
        return no("size", f"Too big: {figures['lines']} lines (limit "
                  f"{MAX_LINES}). File a card.")
    return ft.Verdict(True, figures=figures)


# -- the limits --------------------------------------------------------------

def misses(records: Sequence[dict], since: float = 0.0) -> int:
    """How many of the newest finished fixes in a row failed or were taken
    back, counting from `since` (when it was last set going again)."""
    count = 0
    for rec in sorted(records, key=lambda r: -r.get("ended_at", 0)):
        if rec.get("stage") in OPEN_STAGES or not rec.get("tried") \
                or rec.get("ended_at", 0) <= since \
                or (rec.get("stage") == "ended" and not rec.get("failed")
                    and rec.get("code") in ("person", "waited")):
            # Stopped, switched off or kept out: not the fix's failure.
            continue
        if rec.get("stage") == "landed" and rec.get("result") != "worse":
            break
        count += 1
    return count


def tries(records: Sequence[dict], now: float) -> int:
    """Hand-ins of the last 24 hours, failed ones included."""
    return int(sum(r.get("attempts", 0) for r in records if r.get("tried")
                   and now - r["tried"] < DAY_SECONDS))


def start_refusal(records: Sequence[dict], now: float, *, landing: bool,
                  resumed_at: float = 0.0) -> str:
    """Why no fix may start now, or `""`."""
    if not landing:
        return OFF_REFUSAL
    for rec in records:
        if rec.get("stage") in OPEN_STAGES:
            return OPEN_REFUSAL.format(rec["id"])
    if tries(records, now) >= MAX_PER_DAY:
        return DAY_REFUSAL
    if misses(records, resumed_at) >= MAX_MISSES:
        return MISSED_REFUSAL
    return ""


def persons_yes(first_on: float, now: float) -> bool:
    """Whether an ask-first change still needs the person's own yes. A clock
    that reads before the start keeps asking."""
    return not first_on or now - first_on < PERSON_SECONDS


# -- did it help -------------------------------------------------------------

def sample(runs: Sequence[dict]) -> dict:
    """The typical wait and the share of red runs of some test turns. A turn
    that proved nothing (75, 76) is neither."""
    proved = [r for r in runs if r.get("code") in (0, None)
              or r.get("code") not in (75, 76)]
    red = sum(1 for r in proved if r.get("code") not in (0, None))
    got = flow.reading([flow._num(r.get("wait_s")) for r in runs])
    return {"n": len(runs), "wait": got["typical"],
            "red": red / len(proved) if proved else 0.0}


def result(before: dict, after: dict) -> tuple:
    """`(result, change in percent)`: better or worse only past
    `MATTERS_PCT`; more red runs is worse whatever the wait did."""
    if after.get("red", 0) - before.get("red", 0) > RED_ROSE:
        return "worse", change_pct(before, after)
    was = flow._num(before.get("wait"))
    if was <= 0:
        return "unknown", 0
    pct = change_pct(before, after)
    if pct <= -MATTERS_PCT:
        return "better", pct
    return ("worse", pct) if pct >= MATTERS_PCT else ("same", pct)


def change_pct(before: dict, after: dict) -> int:
    was = flow._num(before.get("wait"))
    if was <= 0:
        return 0
    return int(round(100 * (flow._num(after.get("wait")) - was) / was))


RESULT_WORDS = {"better": "It helped", "same": "No real difference",
                "worse": "It got worse", "unknown": "Cannot tell"}


#: Why a fix did not land, as the clients say it: one fixed sentence per code,
#: because the full words hold paths, commits and the reader's own text.
ENDED_WORDS = {
    "person": "it was stopped or switched off",
    "unanswered": "nobody answered within a day",
    "time": "its two hours were up",
    "tests": "the tests failed", "reader": "the second reader stopped it",
    "untested": "the check could not finish",
    "waited": "main was busy for too long",
    "conflict": "it no longer fitted what is on main",
    "unsaved": "somebody has unsaved edits in the same files",
    "area": "it changed a file it may not", "size": "it grew too big",
    "words": "it touched a line about access",
    "file_kind": "it changed a kind of file it may not",
    "tests_weakened": "it weakened a test"}


def ended_words(rec: dict) -> str:
    return ENDED_WORDS.get(rec.get("code"), "it could not be finished")


def _plain_title(rec: dict) -> str:
    """The agent's title with anything that reads as a path or a commit taken
    out: it goes to the phone."""
    text = re.sub(r"\S*/\S*", "a file", str(rec.get("title") or ""))
    return re.sub(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b", "a commit", text)


def result_line(rec: dict) -> str:
    """`Helped: 24 min to 15 min` for a measured fix, else where it stands."""
    if rec.get("stage") == "taken_back":
        return "Taken back"
    if rec.get("stage") == "ended":
        return "Not landed: " + ended_words(rec)
    if rec.get("stage") == "landed":
        said = rec.get("result") or ""
        if not said:
            return ("On main, being measured" if rec.get("live_at")
                    else "On main, waits for a restart")
        if said == "unknown":
            return "On main. Too little work since to tell"
        return (f"{RESULT_WORDS[said]}: "
                f"{flow.span(flow._num(rec.get('wait_before')))} before, "
                f"{flow.span(flow._num(rec.get('wait_after')))} after")
    return {"asking": "Waiting for a yes", "allowed": "Allowed",
            "preparing": "Getting ready", "working": "Being built",
            "checking": "Being checked", "landing": "Going on main"}.get(
                rec.get("stage"), "")


def shown(records: Sequence[dict]) -> list:
    """The newest fixes as the clients draw them."""
    rows = sorted(records, key=lambda r: -r.get("created", 0))[:SHOWN]
    return [{"id": r["id"], "title": _plain_title(r),
             "station": flow.LABELS.get(r.get("station"), ""),
             "line": result_line(r)} for r in rows]


# -- the record --------------------------------------------------------------

_TEXT = ("id", "title", "cause", "station", "root", "path", "branch", "stage",
         "base", "commit", "tip", "reversal", "words", "code", "result",
         "ask_id", "allowed_by", "check_path")
_NUMBERS = ("created", "tried", "landed_at", "ended_at", "wait_before",
            "wait_after", "red_before", "n_before", "change_pct", "on_main",
            "taking_back", "attempts", "since", "live_at", "told_at",
            "expect_pct", "failed")


def read_record(raw) -> Optional[dict]:
    """One record, every field its own type; None when it cannot be placed."""
    if not isinstance(raw, dict):
        return None
    out: dict = {k: str(raw.get(k) or "")[:MAX_TEXT] for k in _TEXT}
    out.update({k: flow._num(raw.get(k)) for k in _NUMBERS})
    files = raw.get("files")
    out["files"] = [str(f)[:300] for f in files[:MAX_DECLARED]
                    if isinstance(f, str)] if isinstance(files, list) else []
    if not out["id"].startswith("fix-") or out["stage"] not in STAGES:
        return None
    return out


def read_file(data) -> dict:
    """The record file. A damaged file reads as nothing, which asks the
    person again (`first_on` 0) and never lands more."""
    data = data if isinstance(data, dict) else {}
    raw = data.get("fixes")
    fixes = [r for r in map(read_record, raw if isinstance(raw, list) else ())
             if r]
    history = data.get("history")
    return {"fixes": {r["id"]: r for r in fixes[-MAX_RECORDS:]},
            "first_on": flow._num(data.get("first_on")),
            "resumed_at": flow._num(data.get("resumed_at")),
            "daily": str(data.get("daily") or "")[:10],
            "history": history if isinstance(history, list) else [],
            "pace": project_pace.read_pace(data.get("pace"))}


def dump_file(state: dict) -> dict:
    fixes = sorted((state.get("fixes") or {}).values(),
                   key=lambda r: r.get("created", 0))
    return {"v": 1, "fixes": fixes[-MAX_RECORDS:],
            "first_on": state.get("first_on") or 0,
            "resumed_at": state.get("resumed_at") or 0,
            "daily": state.get("daily") or "",
            "history": state.get("history") or [],
            "pace": project_pace.read_pace(state.get("pace"))}
