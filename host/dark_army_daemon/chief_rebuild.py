"""The Chief Agent's Rebuild & restart: the pure rules and the record.

`daemon_rebuild.StandingRebuildMixin` gathers the facts and acts; this module
decides what counts as an app change, which refusal comes first, what each
line says and what `~/.dark-army/chief-rebuild.json` holds. No git, no daemon
(`docs/chief-agent.md`, *He decides on Rebuild & restart*).
"""

from __future__ import annotations

import json
import logging
import re
import time

from . import chief, paths

logger = logging.getLogger(__name__)

#: The shortest time between two attempts.
MIN_BETWEEN_SECONDS = 3600
#: Merges are offered once none has landed for this long, ...
SETTLE_SECONDS = 600
#: ... or this long after the first one.
SETTLE_MAX_SECONDS = 1800
#: How long the merge line is held for a gap.
LINE_WAIT_SECONDS = 1800
#: How long a finished build waits for a quiet moment.
QUIET_WAIT_SECONDS = 300
#: Input newer than this while the panel is in front counts as typing.
TYPING_IDLE_SECONDS = 60
#: A rebuild stamp this fresh at start is the person's own restart.
FRESH_STAMP_SECONDS = 600

#: The paths whose change is a change to the running app. The path decides,
#: never the file type: the agent pack's `.md` files ship. Everything else,
#: `ios/` included, does not count.
APP_PATHS = (
    "host/dark_army_daemon",
    "host/dark_army_menubar",
    "host/launcher.py",
    "host/setup.py",
    "host/build.sh",
    "host/AppIcon.icns",
    "panel/Sources",
    "panel/Package.swift",
    "panel/Package.resolved",
    "assets/portraits",
    ".claude/skills/buildidea/close-out.sh",
)

#: Refusals that pass by themselves: the offer is made again.
PASSING = frozenset({"busy", "too_soon", "unsaved_edits", "prompt_open",
                     "unknown_build"})

WORDS = {
    "unavailable": ("Dark Army cannot rebuild itself here: it is not running "
                    "from a source checkout."),
    "switched_off": ("The person has switched this off in Settings (The Chief "
                     "Agent may rebuild and restart Dark Army)."),
    "busy": "A rebuild is already under way.",
    "unknown_build": ("Dark Army could not tell which version is running, so "
                      "it will not guess what is new."),
    "not_on_main": ("The project folder is not on its main line, or the "
                    "running app was built from another line, so nothing is "
                    "rebuilt."),
    "nothing_new": ("Nothing that changes the app has been merged since this "
                    "version was built."),
    "same_failed": ("The same work already failed to build; it is not tried "
                    "again until something new is merged or the person "
                    "rebuilds."),
    "too_soon": ("The last attempt was under an hour ago; try again in {0} "
                 "minutes."),
    "unsaved_edits": ("There are unsaved edits in the app's code ({0}), so "
                      "nothing is rebuilt."),
    "prompt_open": ("A permission question is open; try again once it is "
                    "answered."),
}

ACCEPTED = ("Accepted, not done yet: Dark Army rebuilds once the merges under "
            "way finish, and restarts at a quiet moment.")

#: The states a record passes through; `waiting`, `building` and `ready` are
#: cut short by a restart, `restarting` ends in one.
CUT_SHORT_STATES = frozenset({"waiting", "building", "ready"})

_SHA_RE = re.compile(r"^[0-9a-f]{4,40}$")


def is_app_path(path: str) -> bool:
    value = str(path or "").strip()
    return any(value == p or value.startswith(p + "/") for p in APP_PATHS)


def is_sha(ref: str) -> bool:
    return bool(_SHA_RE.match(str(ref or "")))


def commit_of(version: str) -> str:
    """The commit a running version names: the short id after `@`, or a tag,
    without `-dirty`; `""` when unknown."""
    value = str(version or "").strip()
    if value.endswith("-dirty"):
        value = value[:-len("-dirty")]
    if not value or value == "unknown":
        return ""
    if "@" in value:
        sha = value.rsplit("@", 1)[1]
        return sha if _SHA_RE.match(sha) else ""
    # A tag. It goes to git as an argument, so never one reading as a flag.
    if value.startswith("-") or any(c.isspace() for c in value):
        return ""
    return value


def verdict(facts: dict) -> tuple:
    """The first refusal as `(reason, words)`, or `("", "")`. An absent fact
    reads as the refusing one for what must be known."""
    if not facts.get("available"):
        return "unavailable", WORDS["unavailable"]
    if not facts.get("enabled"):
        return "switched_off", WORDS["switched_off"]
    if facts.get("busy"):
        return "busy", WORDS["busy"]
    if not facts.get("known"):
        return "unknown_build", WORDS["unknown_build"]
    if not facts.get("on_main"):
        return "not_on_main", WORDS["not_on_main"]
    if not facts.get("changes"):
        return "nothing_new", WORDS["nothing_new"]
    if facts.get("failed_same"):
        return "same_failed", WORDS["same_failed"]
    now = float(facts.get("now") or time.time())
    last = float(facts.get("last_attempt_at") or 0.0)
    if last and now - last < MIN_BETWEEN_SECONDS:
        left = int((MIN_BETWEEN_SECONDS - (now - last)) // 60) + 1
        return "too_soon", WORDS["too_soon"].format(left)
    dirty = list(facts.get("dirty") or [])
    if dirty:
        # A file name is data in a briefing line: one line, clipped.
        named = ", ".join(chief._one_line(f) for f in dirty[:5])
        if len(dirty) > 5:
            named += f" and {len(dirty) - 5} more"
        return "unsaved_edits", WORDS["unsaved_edits"].format(named)
    if facts.get("prompt_open"):
        return "prompt_open", WORDS["prompt_open"]
    return "", ""


# -- the lines ----------------------------------------------------------------

def _named(titles, count: int) -> str:
    # A title or a commit subject is data: flattened, so a newline in it can
    # never forge a second briefing line.
    shown = [chief._one_line(t) for t in list(titles or [])[:5]]
    text = "; ".join(shown) or "merged work"
    if count > len(shown) and shown:
        text += f"; and {count - len(shown)} more"
    return text


def offer_line(titles, count: int) -> str:
    """The press comes before the titles, so clipping cannot cut it."""
    return (
        f"\u27f3 {count} merged change(s) are waiting for a restart of Dark "
        "Army. Rebuild & restart is yours to decide, the person's standing "
        "decision of 22 Dec 2026: do not ask them. Hand a Lead this press "
        "with dark_army_delegate (cards []): dark_army_handoff_action with "
        "action \"rebuild\" and standing_decision true. New: "
        f"{_named(titles, count)}.")


def restarted_line(at: float, titles, count: int) -> str:
    clock = time.strftime("%H:%M", time.localtime(at))
    return (f"\u27f3 Dark Army restarted at {clock}. New: "
            f"{_named(titles, count)}. Tell the person in one line.")


def failed_line(what: str) -> str:
    return (f"\u26a0 Dark Army's {what} failed; the running app stays. Tell "
            "the person once. It is not tried again until something new is "
            "merged or they press Rebuild & restart.")


OLD_BUILD_LINE = (
    "\u26a0 Dark Army restarted but still runs the old version. Tell the "
    "person once. It is not tried again until something new is merged or they "
    "press Rebuild & restart.")

INTERRUPTED_LINE = (
    "\u26a0 Dark Army restarted before the rebuild you decided on was "
    "installed; nothing is retried by itself. Tell the person in one line.")


def no_gap_line(reason: str) -> str:
    why = {"line": "the merge line never made room",
           "prompt": "a permission question stayed open",
           "typing": "the person kept typing in Dark Army",
           "launch": "an agent kept starting"}.get(reason, "no quiet moment")
    return (f"\u26a0 No restart this time: {why}. Nothing was installed; it is "
            "offered again later.")


MOVED_LINE = (
    "\u26a0 The code changed while Dark Army was being built, so nothing was "
    "installed. It is offered again later.")


# -- the record ---------------------------------------------------------------

def record_defaults() -> dict:
    return {
        "state": "",            # waiting / building / ready / restarting / done
        "outcome": "",
        "decided_by": "",       # chief / person_word / person
        "from_commit": "",
        "to_commit": "",
        "titles": [],
        "cards": 0,
        "asked_at": 0.0,
        "oldest_at": 0.0,
        "pressed_at": 0.0,
        "last_attempt_at": 0.0,
        "failed_commit": "",
        "offered_commit": "",
        "line": "",             # the line still owed to the Chief Agent
        "told": False,
        "diaried_at": 0.0,
    }


def normalise(raw) -> dict:
    """Every key with its default and its type; unknown keys are kept."""
    record = record_defaults()
    if not isinstance(raw, dict):
        return record
    for key, value in raw.items():
        if key not in record:
            record[key] = value
            continue
        default = record[key]
        if isinstance(default, bool):
            if isinstance(value, bool):
                record[key] = value
        elif isinstance(default, (int, float)):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                record[key] = value
        elif isinstance(value, type(default)):
            record[key] = value
    return record


def load(path=None) -> dict:
    """A missing or damaged file reads as empty."""
    try:
        with open(path or paths.CHIEF_REBUILD_PATH, "r",
                  encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        raw = None
    return normalise(raw)


def save(record: dict, path=None) -> None:
    try:
        paths.atomic_write_json(path or paths.CHIEF_REBUILD_PATH,
                                record, mode=0o600)
    except OSError:
        logger.warning("could not write the rebuild record", exc_info=True)
