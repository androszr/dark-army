"""Dark Army's product analytics: anonymous usage events to PostHog.

The contract is ``docs/analytics.md``; the event catalogue is
``analytics/events.md``. The daemon is the one sender. The panel posts its
events to the loopback ``track_event`` action, the phone's presses are
counted where they land (``_sealed_run``), the phone's own events arrive
through ``phone_analytics`` (the sealed ``analytics`` kind) and the diary's
moments are mapped here by :func:`event_from_diary`, so no other surface
talks to PostHog.

Safe by construction:

- Nothing is sent until ``~/.dark-army/analytics.json`` names a
  ``project_api_key``, and nothing at all when the person switches
  *Share anonymous usage analytics* off, or ``DARK_ARMY_ANALYTICS=0``.
- A property is a bool, a number, or an enum-like short string
  (``[A-Za-z0-9_.:-]``, at most 64 characters). Free text has a space and
  is dropped, so a title, a prompt, a path or a question never leaves the
  Mac. The diary mapping also passes only the detail keys it names.
- One random anonymous id, made on first use. Never an identify call.
- The sender is a daemon thread that batches. ``track`` never blocks and
  never raises into the caller.
"""
from __future__ import annotations

import json
import logging
import os
import plistlib
import re
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger("dark-army.analytics")

APP_ID = "dark-army"
DEFAULT_HOST = "https://eu.i.posthog.com"
FLUSH_SECONDS = 30.0
FLUSH_AT = 20
MAX_QUEUE = 500
MAX_PROPS = 20
MAX_STRING = 64
SEND_TIMEOUT = 10.0

EVENT_NAME = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)+$")
PROP_NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
ENUM_VALUE = re.compile(r"^[A-Za-z0-9_.:-]{1,%d}$" % MAX_STRING)

#: Where a panel or phone event may say it came from.
SOURCES = ("daemon", "panel", "phone_home", "phone_away", "menubar")

#: Diary kind (`event_log.KINDS`) → analytics event. A kind not listed is
#: not sent.
DIARY_EVENTS = {
    "terminal_host_stopped": "terminal_host_stopped",
    "session_start": "session_started",
    "session_end": "session_ended",
    "session_error": "session_errored",
    "permission_ask": "permission_asked",
    "permission_resolved": "permission_answered",
    "card_dispatched": "card_started",
    "card_done": "card_finished",
    "card_manual": "manual_check_flagged",
    "card_manual_outcome": "manual_check_recorded",
    "card_decision": "card_decision_requested",
    "card_decision_answered": "card_decision_answered",
    "card_decisions": "card_decisions_recorded",
    "card_decision_reopened": "card_decision_reopened",
    "card_reopened": "card_reopened",
    "card_dispatch_failed": "card_start_failed",
    "card_plan_attached": "card_plan_attached",
    "card_plan_approved": "card_plan_approved",
    "card_no_work": "card_nothing_to_plan",
    "card_split": "card_split",
    "card_work_recorded": "card_work_recorded",
    "access_burst": "access_alert_raised",
    "card_merged": "card_merged",
    "card_merge_blocked": "card_merge_blocked",
    "card_merge_check": "merge_check_ran",
    "card_review_verdict": "card_review_finished",
    "card_cleanup_filed": "cleanup_card_filed",
    "card_cleanup_skipped": "cleanup_card_skipped",
    "card_cleanup_failed": "cleanup_card_failed",
    "merge_body_scrubbed": "merge_text_scrubbed",
    "action_interrupted": "action_interrupted",
    "steer_not_delivered": "steer_dropped",
    "steer_replayed": "steer_replayed",
    "steer_cancelled": "waiting_message_cancelled",
    "steer_resent": "waiting_message_resent",
    "autopilot_pilot_swapped": "autopilot_pilot_swapped",
    "autopilot_merge_refused": "autopilot_merge_refused",
    "autopilot_merge_started": "autopilot_merge_started",
    "autopilot_card_superseded": "autopilot_card_superseded",
    # Sent by the pass itself, with its step (`SENT_AT_SOURCE`).
    "card_scouting_cleared": "scouting_tidied",
    "autopilot_pilot_woken": "autopilot_pilot_woken",
    "autopilot_route_filed": "autopilot_route_filed",
    "goal_thread_post": "goal_thread_posted",
    "goal_thread_refused": "goal_thread_post_refused",
    "goal_thread_wake": "goal_thread_wake_landed",
    "session_handed_off": "session_handed_off",
    "session_handoff_failed": "session_handoff_failed",
    "session_moved_early": "session_moved_early",
    "session_switched_local": "session_switched_local",
    "session_switch_local_failed": "session_switch_local_failed",
    # The local model (`docs/local-model.md`): counts, a status and speeds,
    # never a model name or a money amount.
    "local_run_ended": "local_run_ended",
    "local_launch_refused": "local_launch_refused",
    "mission_tab_opened": "mission_tab_opened",
    # The Chief Agent (`daemon_chief.py`): enums and counts only.
    "chief_card_started": "chief_card_started",
    "chief_card_reviewed": "chief_card_reviewed",
    "chief_card_done": "chief_card_done",
    "chief_card_cancelled": "chief_card_cancelled",
    "chief_waits_changed": "chief_waits_changed",
    "chief_delegated": "chief_delegated",
    "chief_briefing_sent": "chief_briefing_sent",
    # A Lead Agents hand-off press: the verb sends this itself, with its
    # `action` enum (`daemon_handoff_verbs`), so the diary line sends nothing
    # (`SENT_AT_SOURCE`).
    "handoff_action": "handoff_action_used",
    # A fast track's verbs send their own events (`daemon_fast_track`); the
    # line holds the person's word and sends nothing (`SENT_AT_SOURCE`).
    "fast_track_asked": "fast_track_started",
    # Sent by `daemon_rebuild` with the outcome and the wait.
    "app_rebuilt": "app_rebuild_ended",
    "local_speed_tested": "local_speed_tested",
    # The model router (`docs/local-model.md`): enums and counts only, never
    # a model name, key or address.
    "model_router_changed": "model_router_changed",
    "router_launch_started": "router_launch_started",
    "router_launch_refused": "router_launch_refused",
    "local_split_changed": "local_split_changed",
    "analytics_review": "analytics_review_ran",
    "analytics_proposal": "analytics_card_proposed",
    "papercut_report": "papercut_reported",
    "card_diff_notes": "diff_notes_sent",
    "card_seeded": "card_folder_seeded",
    "card_taste_canvas": "taste_canvas_made",
    "card_partner_switched": "card_partner_switched",
    "card_partner_handoffs": "card_partner_handoffs_recorded",
    "card_helper_accounts": "helper_accounts_recorded",
    "merge_trip": "merge_trip_raised",
    "branch_merge_all": "branch_merge_all_started",
    "merge_trip_resumed": "merge_trip_resumed",
    "merge_trip_healed": "merge_trip_healed",
    "board_tidy": "board_cards_tidied",
    "queue_rescored": "queued_card_rescored",
    # Standing loops (`docs/standing-loops.md`).
    "loop_renewed": "loop_renewed",
    "loop_lapsed": "loop_lapsed",
    "loop_reading": "loop_reading_taken",
    "loop_card_refused": "loop_card_refused",
}

#: The only diary detail keys that may become properties, each still
#: subject to the enum/number rule. `tool` on a permission is the tool's
#: name (Bash, Edit); on a card it is the assistant (claude, codex).
DIARY_DETAIL_KEYS = frozenset({
    "provider", "tool", "via", "outcome", "closed_by", "verdict", "door",
    "status", "phase", "state", "session_kind", "step", "mode", "end_reason",
    "kind", "count", "files", "added", "removed", "delegations", "research",
    "duration_seconds", "window_seconds", "batch", "reason",
    "projects", "skipped", "taste", "pruned",
    "done", "stuck", "budget", "refused", "failed", "turns", "cost_bucket",
    "opted_in", "on_account", "fallbacks", "busy_retries",
    "procedure", "procedure_missed",
    "woken", "told", "unmatched", "capped", "poster", "running",
    "risk", "tries", "tok_s", "ttft_ms", "tokens_k",
    "backend", "models", "source", "mirror", "assumed", "restart",
    "beside", "rounds", "ready_seconds", "review_seconds", "own_project",
    "with_words", "another_pass", "rerun_tests", "carried_suites",
    "train", "kept", "window", "margin", "over_seconds",
    "tests_new", "tests_proven", "tests_weak", "mistakes", "caught",
})

#: A refusal's sentence (`dispatch.*_REFUSAL`) → a stable reason. The
#: sentence itself is never sent; an unknown one becomes ``other``.
_REFUSAL_REASONS = (
    ("give it a moment", "cooldown"),
    ("sessions are already", "machine_busy"),
    ("already starting", "project_busy"),
    ("still preparing", "worktree_preparing"),
    ("close it, then start the card again", "folder_occupied"),
    ("which assistant", "no_tool"),
    ("not installed", "not_installed"),
    ("effort", "effort"),
    ("no plan to refine", "scout_refine"),
    ("waiting on your decision", "decision_pending"),
    ("place to open a terminal", "launcher"),
    ("not allowed", "not_allowed"),
    ("timed out", "timeout"),
)


def refusal_reason(text) -> str:
    low = str(text or "").lower()
    for needle, reason in _REFUSAL_REASONS:
        if needle in low:
            return reason
    return "other" if low else "none"


def clean_props(props: Optional[dict]) -> dict:
    """Keep only safe properties: bools, finite numbers, enum-like strings."""
    out: dict = {}
    if not isinstance(props, dict):
        return out
    for key, value in props.items():
        if len(out) >= MAX_PROPS:
            break
        if not isinstance(key, str) or not PROP_NAME.match(key):
            continue
        if isinstance(value, bool) or value is None:
            out[key] = value
        elif isinstance(value, (int, float)):
            if value == value and abs(value) < 1e12:  # not NaN, not absurd
                out[key] = round(value, 3) if isinstance(value, float) else value
        elif isinstance(value, str) and ENUM_VALUE.match(value):
            out[key] = value
    return out


#: Diary kinds whose event their own verb sends, with properties the diary
#: line does not carry; mapped above for the catalogue, never sent from here.
SENT_AT_SOURCE = frozenset({"handoff_action", "chief_card_cancelled",
                            "chief_waits_changed", "app_rebuilt",
                            "fast_track_asked", "card_scouting_cleared"})


#: Diary kinds sent with no properties at all.
BARE_EVENTS = frozenset({"steer_cancelled", "steer_resent"})


def event_from_diary(kind: str, fields: dict) -> Optional[tuple]:
    """``(event, props)`` for one diary line, or None when it is not sent."""
    event = DIARY_EVENTS.get(kind)
    if event is None or kind in SENT_AT_SOURCE:
        return None
    detail = fields.get("detail") if isinstance(fields, dict) else None
    detail = detail if isinstance(detail, dict) else {}
    if kind in BARE_EVENTS:
        return event, {}
    props = {k: v for k, v in detail.items() if k in DIARY_DETAIL_KEYS}
    if kind == "card_dispatch_failed":
        props["reason"] = refusal_reason(detail.get("error") or fields.get("error"))
    if (kind in ("session_handoff_failed", "session_switch_local_failed")
            or (kind == "session_moved_early" and "reason" in props)):
        from . import account_handoff
        props["reason"] = (props.get("reason")
                           if props.get("reason") in account_handoff.FAIL_REASONS
                           else "other")
    elif kind == "session_error":
        # A closed set; a line with no reason sends none.
        if props.get("reason") not in ("usage_limit", "api_error"):
            props.pop("reason", None)
    elif kind == "analytics_review":
        # The review's own enum (`analytics_review.REASONS`); a sentence is
        # never sent.
        from . import analytics_review
        props["reason"] = (props.get("reason")
                           if props.get("reason") in analytics_review.REASONS
                           else "other")
    elif kind == "local_launch_refused":
        # Two words (`daemon_board`'s refusal sites); a sentence is never sent.
        props["reason"] = (props.get("reason")
                           if props.get("reason") in ("down", "missing")
                           else "down")
    elif kind == "router_launch_refused":
        props["reason"] = (props.get("reason")
                           if props.get("reason") in ("off", "down", "missing")
                           else "down")
    elif kind == "loop_card_refused":
        # A closed set (`loops.REFUSAL_REASONS`); a sentence is never sent.
        from . import loops
        props["reason"] = (props.get("reason")
                           if props.get("reason") in loops.REFUSAL_REASONS
                           else "other")
    elif kind == "card_cleanup_failed":
        # Two words (`daemon_board._file_cleanup_card`); never a sentence.
        props["reason"] = (props.get("reason")
                           if props.get("reason") in ("refused", "error")
                           else "error")
    elif kind == "card_cleanup_skipped":
        # Two words (`merge_cleanup.already_waiting`); anything else dropped.
        if props.get("reason") not in ("run_filed", "same_title"):
            props.pop("reason", None)
    elif kind == "terminal_host_stopped":
        # The stop record's closed set (`broker_stop.CAUSES`).
        from . import broker_stop
        props["reason"] = (props.get("reason")
                           if props.get("reason") in broker_stop.CAUSES
                           else "unknown")
    elif kind != "card_dispatch_failed":
        # `reason` is a refusal's or a hand-off's alone; another kind's
        # `reason` may be a sentence, never sent.
        props.pop("reason", None)
    if "backend" in props and props["backend"] not in ("ollama", "router"):
        props["backend"] = "ollama"
    if kind == "local_split_changed":
        if props.get("mode") not in ("off", "background", "helpers"):
            props["mode"] = "off"
    if kind == "model_router_changed":
        if props.get("state") not in ("off", "down", "needs_key", "no_model",
                                       "up"):
            props["state"] = "down"
        if props.get("source") not in ("listed", "typed", "none"):
            props["source"] = "none"
        count = props.get("models")
        props["models"] = (max(0, min(50, int(count)))
                           if isinstance(count, (int, float))
                           and not isinstance(count, bool) else 0)
    if "duration_seconds" in props and isinstance(props["duration_seconds"], (int, float)):
        props["duration_seconds"] = int(props["duration_seconds"])
    return event, clean_props(props)


def app_version() -> str:
    """The bundle's version when frozen, otherwise ``dev``."""
    try:
        exe = Path(sys.executable).resolve()
        for parent in exe.parents:
            if parent.suffix == ".app":
                with open(parent / "Contents" / "Info.plist", "rb") as fh:
                    info = plistlib.load(fh)
                return str(info.get("CFBundleShortVersionString") or "dev")
    except Exception:  # noqa: BLE001 - a version is a nicety
        pass
    return "dev"


def read_config(path: Path) -> dict:
    """`analytics.json` as it is on disk now; `{}` when missing or damaged."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _post(url: str, payload: dict) -> None:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=SEND_TIMEOUT) as resp:  # noqa: S310 - configured https host
        resp.read()


class Analytics:
    """The daemon's one analytics sender. Thread-safe; ``track`` is cheap."""

    def __init__(self, config_path: Path, id_path: Path, *,
                 enabled: bool = True,
                 sender: Optional[Callable[[str, dict], None]] = None,
                 version: Optional[str] = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._config_path = Path(config_path)
        self._id_path = Path(id_path)
        self._enabled = bool(enabled)
        self._sender = sender or _post
        self._version = version
        self._clock = clock
        self._queue: list = []
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._config: Optional[dict] = None
        self._distinct: Optional[str] = None

    # --- configuration ------------------------------------------------------

    def _load_config(self) -> dict:
        if self._config is None:
            self._config = read_config(self._config_path)
        return self._config

    def reload(self) -> None:
        """Forget the cached configuration (a key written while running)."""
        self._config = None

    def configured(self) -> bool:
        key = self._load_config().get("project_api_key")
        return isinstance(key, str) and key.startswith("phc_")

    def active(self) -> bool:
        return (self._enabled and os.environ.get("DARK_ARMY_ANALYTICS") != "0"
                and self.configured())

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            with self._lock:
                self._queue.clear()

    def distinct_id(self) -> str:
        if self._distinct:
            return self._distinct
        try:
            text = self._id_path.read_text(encoding="utf-8").strip()
            uuid.UUID(text)
            self._distinct = text
        except (OSError, ValueError):
            self._distinct = str(uuid.uuid4())
            try:
                self._id_path.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(str(self._id_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(self._distinct + "\n")
            except OSError:
                logger.debug("analytics id not saved", exc_info=True)
        return self._distinct

    # --- the public verbs ---------------------------------------------------

    def track(self, event: str, props: Optional[dict] = None, *,
              source: str = "daemon", at: Optional[float] = None) -> bool:
        """Queue one event. False when it was not queued (off, or unsafe).

        ``at`` (epoch seconds) stamps the row with that moment at
        millisecond precision, for a phone event that happened before its
        batch arrived; without it the row carries the moment of the call."""
        try:
            if not isinstance(event, str) or not EVENT_NAME.match(event):
                return False
            if not self.active():
                return False
            clean = clean_props(props)
            clean.update({
                "app": APP_ID,
                "app_version": self._version or app_version(),
                "platform": "macos" if source != "phone_home" and source != "phone_away" else "ios",
                "source": source if source in SOURCES else "daemon",
                "build": "release" if getattr(sys, "frozen", False) else "debug",
                "$process_person_profile": False,
            })
            if at is not None and isinstance(at, (int, float)) and at == at:
                millis = int(round(float(at) * 1000))
                stamp = "%s.%03dZ" % (
                    time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(millis // 1000)),
                    millis % 1000)
            else:
                stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._clock()))
            row = {"event": event, "properties": clean, "timestamp": stamp}
            with self._lock:
                self._queue.append(row)
                if len(self._queue) > MAX_QUEUE:
                    del self._queue[: len(self._queue) - MAX_QUEUE]
                full = len(self._queue) >= FLUSH_AT
            if full:
                self._wake.set()
            return True
        except Exception:  # noqa: BLE001 - analytics never breaks the caller
            logger.debug("analytics track failed", exc_info=True)
            return False

    def track_diary(self, kind: str, fields: dict) -> None:
        mapped = event_from_diary(kind, fields)
        if mapped is not None:
            self.track(mapped[0], mapped[1])

    def flush(self) -> int:
        """Send what is queued, now. Returns how many events were sent."""
        with self._lock:
            batch, self._queue = self._queue, []
        if not batch or not self.active():
            return 0
        cfg = self._load_config()
        host = str(cfg.get("host") or DEFAULT_HOST).rstrip("/")
        if not host.startswith("https://") and not host.startswith("http://127.0.0.1"):
            logger.warning("analytics host must be https; nothing sent")
            return 0
        distinct = self.distinct_id()
        for row in batch:
            row["properties"]["distinct_id"] = distinct
        try:
            self._sender(host + "/batch/", {"api_key": cfg["project_api_key"], "batch": batch})
            return len(batch)
        except Exception:  # noqa: BLE001 - offline is ordinary; the batch is dropped
            logger.debug("analytics batch not sent", exc_info=True)
            return 0

    # --- the worker ---------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="dark-army-analytics", daemon=True)
        self._thread.start()

    def stop(self, flush: bool = True) -> None:
        self._stop.set()
        self._wake.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=SEND_TIMEOUT + 1)
        if flush:
            self.flush()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(FLUSH_SECONDS)
            self._wake.clear()
            if self._stop.is_set():
                break
            self.flush()
