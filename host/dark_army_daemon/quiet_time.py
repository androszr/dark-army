"""Quiet time: the pure half (`docs/quiet-time.md`).

One record, `quiet-time.json`, says from when to when Dark Army starts nothing
by itself and every working Claude agent is paused at its next step. This
module reads that record and works out the instants; the daemon half is
`daemon_quiet_time.py`, and `NOTIFY_SCRIPT` carries its own copy of
`active`. Standard library only.
"""

from __future__ import annotations

import contextvars
import json
import math
import re
import time

#: A record that ends further ahead than this is not believed.
MAX_SECONDS = 24 * 3600

#: The queue stays held this long at most while paused agents are woken.
EASING_SECONDS = 15 * 60
#: How many paused agents are woken at once, and how far apart.
WAKE_AT_ONCE = 2
WAKE_GAP_SECONDS = 45
#: Tries at the carry-on line before the row asks the person.
WAKE_TRIES = 6
#: A kept press the launcher keeps refusing for a passing reason is given up
#: this long after the end.
REPLAY_SECONDS = 30 * 60
#: The paired phone the press being served came from; `""` for this Mac.
PRESSED_BY: contextvars.ContextVar = contextvars.ContextVar(
    "quiet_pressed_by", default="")
#: Set while a kept Deploy is being run at the end.
REPLAYING: contextvars.ContextVar = contextvars.ContextVar(
    "quiet_replaying", default=False)

LENGTHS = {"1h": 3600, "2h": 2 * 3600, "4h": 4 * 3600, "8h": 8 * 3600}
CHOICES = (*LENGTHS, "morning", "between")
MORNING_HOUR = 8

#: The carry-on line. Its opening is in `_OWN_PROMPTS` (the hook and
#: `protocol.py`), so typing it is not read as the person's prompt.
OPENING = "Quiet time is over"
CARRY_ON = (OPENING + ". Carry on where you stopped. A helper or command that "
            "came back empty or was ended had been paused, not finished: run "
            "it again.")
UNREACHED_LINE = ("Quiet time is over, but Dark Army could not type the "
                  "carry-on line. Type \"carry on\" here.")

#: Everything that starts something by itself, and whether quiet time holds it.
#: `test_quiet_time.py` checks the names against the code: every flush and tick
#: of the agents push, every task `run` makes, every function that makes a
#: helper process, and every steering kind.
STARTERS = {
    # the agents push
    "_close_ready_merge_fixers": "runs",
    "_close_superseded": "runs",
    "_flush_account_handoffs": "held",
    "_flush_auto_compacts": "held",
    "_flush_branch_backfill": "runs",
    "_flush_card_press_waiting": "held",
    "_flush_card_priorities": "held",
    "_flush_epic_regroups": "held",
    "_flush_factory": "held",
    "_flush_fast_tracks": "runs",
    "_flush_finished_deploys": "runs",
    "_flush_goal_merges": "held",
    "_flush_goal_starts": "held",
    "_flush_goal_thread_wakes": "held",
    "_flush_limit_resumes": "held",
    "_flush_merge_trip_landings": "runs",
    "_flush_pending_merge_checks": "runs",
    "_flush_queue_dispatches": "held",
    "_flush_readiness": "runs",
    "_flush_review_merge_pending": "held",
    "_flush_scoutings_done": "runs",
    "_flush_session_titles": "held",
    "_flush_speed_up": "held",
    "_flush_stuck_nudges": "held",
    "_flush_work_records": "runs",
    "_quiet_tick": "runs",
    "_settle_ended_reviews": "runs",
    "_standing_offer_tick": "held",
    # the tasks `run` makes
    "_builder_trial_keeper": "runs",
    "_chief_briefer": "held",
    "_factory_watch": "held",
    "_flags_tick": "runs",
    "_grok_leader_watcher": "runs",
    "_history_pruner": "runs",
    "_lead_recheck_open_asks": "runs",
    "_liveness_checker": "runs",
    "_maintenance_scheduler": "held",
    "_scout_watch": "held",
    "_scratch_sweeper": "runs",
    "_snapshot_refresher": "runs",
    "_staleness_checker": "runs",
    "_standing_watch": "runs",
    "_transcript_scanner": "runs",
    # helper processes
    "agents_poll.query_agents": "runs",
    "boxed_browser._start": "runs",
    "daemon._make_title": "held",
    "daemon._play_notification_sound": "runs",
    "daemon_board._exec_setup_script": "runs",
    "daemon_board._prepare_card_text_locked": "held",
    "daemon_board._run_epic_helper_in": "held",
    "daemon_board._score_card": "held",
    "daemon_broker_stop._read_force_quit": "runs",
    "daemon_issues._run_gh": "runs",
    "daemon_magpie._magpie_run": "runs",
    "daemon_maintenance._full_run_spawn": "held",
    "daemon_repo_economy._run_stuck_judge": "held",
    "daemon_test_machines._child": "runs",
    "daemon_test_machines._listen": "runs",
    "grok_leader.connect": "runs",
    "machine_runner.__init__": "runs",
    "machine_runner.pip": "runs",
    "machine_wall.check": "runs",
    "ptyhost._spawn_broker": "runs",
    "ptyhost.start": "held",
    "subprocess_env.login_shell_which": "runs",
    "terminal_app._osascript": "runs",
    "terminal_carrier._launchctl": "runs",
    # lines typed into a session
    "steer:account_handoff": "held",
    "steer:analytics_review": "held",
    "steer:answer": "runs",
    "steer:autocompact": "held",
    "steer:card_ask": "runs",
    "steer:card_message": "runs",
    "steer:chief_briefing": "held",
    "steer:goal_thread_wake": "held",
    "steer:goal_wake": "held",
    "steer:lead_nudge": "held",
    "steer:limit_resume": "held",
    "steer:line_finish": "runs",
    "steer:low_priority": "runs",
    "steer:permission_key": "runs",
    "steer:quiet_resume": "held",
    "steer:raw": "runs",
    "steer:reply": "runs",
    "steer:stuck_nudge": "held",
    "steer:terminal_line": "runs",
    "steer:wrap_up": "runs",
}


def _number(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def note_name(session_id) -> str:
    """The hook's file name for a session, as `NOTIFY_SCRIPT` builds it."""
    return re.sub("[^A-Za-z0-9_-]", "", str(session_id))[:128]


def valid(record) -> bool:
    """Whether the record names a window at all."""
    return (isinstance(record, dict) and _number(record.get("start"))
            and _number(record.get("until")))


def active(record, now: float) -> bool:
    """Whether it is quiet at `now`. Anything missing, damaged, past or ending
    more than a day ahead is not. `NOTIFY_SCRIPT` carries the same rule."""
    return (valid(record)
            and record["start"] <= now < record["until"]
            and record["until"] - now <= MAX_SECONDS)


def read(path):
    """The record on disk, or `None` where there is none to believe."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        return None
    return record if valid(record) else None


def clock(instant: float) -> str:
    return time.strftime("%H:%M", time.localtime(instant))


def until_words(instant: float) -> str:
    return "Quiet until " + clock(instant)


def refusal(path, now: float = 0.0) -> str:
    """Why nothing new may start, or `""`."""
    now = now or time.time()
    record = read(path)
    return until_words(record["until"]) if active(record, now) else ""


def _wall(now: float, days: int, hour: int, minute: int) -> float:
    """The instant the local clock reads `hour:minute`, `days` after today."""
    day = time.localtime(now)
    return time.mktime((day.tm_year, day.tm_mon, day.tm_mday + days, hour,
                        minute, 0, 0, 0, -1))


def _hhmm(text):
    try:
        hour, minute = (int(part) for part in str(text).split(":"))
    except ValueError:
        return None
    return (hour, minute) if 0 <= hour < 24 and 0 <= minute < 60 else None


def until_from(choice: str, now: float, start: str = "", end: str = ""):
    """`(start, until)` for one of the choices, or `None`. Wall-clock choices
    are stored as instants, so a clock change does not move the end."""
    if choice in LENGTHS:
        return now, now + LENGTHS[choice]
    if choice == "morning":
        until = _wall(now, 0, MORNING_HOUR, 0)
        if until <= now:
            until = _wall(now, 1, MORNING_HOUR, 0)
        # A night the clocks go back can make it a longer day than is believed.
        return now, min(until, now + MAX_SECONDS)
    first, last = _hhmm(start), _hhmm(end)
    if choice != "between" or first is None or last is None:
        return None
    # Yesterday's window may still be open (22:00 to 06:00, asked at 01:00).
    for day in (-1, 0, 1):
        begins = _wall(now, day, *first)
        ends = _wall(now, day + (1 if last <= first else 0), *last)
        if ends > now:
            begins = max(begins, now)
            if ends - now > MAX_SECONDS:
                return None
            return begins, ends
    return None
