#!/usr/bin/env python3
"""Pictures of the phone's new look, beside the drawings they came from.

Takes a simulator of its own, made for this run and removed after it
(`gate.sh simulator-own`, `docs/machine-load.md`), builds the phone's tests
once, runs one pictures entry for each variant (`--test`:
`LookPicturesTests`, the New look page, unless `TabsPicturesTests`, the tabs,
the Menu and Search, or `OutsidePictures`, the pages before the app and the
tiles, is named) and writes `index.html` with each picture beside its
drawing. The `contrast` and `text` variants are set on the simulator itself
and put back afterwards. `--device` names the model to copy (default
`iPhone 17`); that phone is not touched. Never make a phone for this tool
with `simctl create`: it brings its own.

    python3 tools/suite_lock.py -- python3 tools/phone_look_pictures.py \\
        --device 'iPhone 17' --derived-data <dir> --drawings <dir> --out <dir>

Each entry's pictures go to a folder of its own, `<out>/<entry>`. Two ways to
run it need no simulator: `--list` prints the entries that count, one a line,
and `--coverage <map.tsv> --drawings <dir> --out <dir>` names every drawing of
the map with no light picture beside it (exit 1) and writes `<out>/index.html`,
each drawing beside its picture, dark and light. `--also <prefix>` adds the
drawings of a folder whose names start so (`--also <dir>/fz-a-`).
"""

from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "ios/BobPhone.xcodeproj"
GATE = ROOT / ".claude/skills/buildidea/gate.sh"
VARIANTS = ("glass", "solid", "contrast", "text")
LARGEST_TEXT = "accessibility-extra-extra-extra-large"

#: shot -> the drawings it was built from (the plan's table).
DRAWINGS = {
    "ask": ("agents-dashboard", "agents-agent-main"),
    "ask-undo": ("undo-rule", "agents-needs-you-verdict-hold"),
    "act": ("agents-brand-bar", "board-card-summary"),
    "act-question": ("agents-confirmations",),
    "lists": ("agents-dashboard",),
    "empty": ("shared-empty",),
    "look": (),
}
#: The same for `TabsPicturesTests`; a name with no drawing is marked.
TABS_DRAWINGS = {
    "dashboard": ("agents-dashboard", "agents-brand-bar"),
    "chief": ("chat-chief-tab",),
    "board": ("board-tab",),
    "agents": ("agents-fleet",),
    "search-empty": ("board-search",),
    "search-results": ("board-search",),
    "search-nothing": ("shared-empty",),
    "menu": ("menu-grid",),
    "link-panel": ("agents-link-details",),
    "not-sent": ("agents-queued-presses",),
    "label-clear": ("agents-brand-bar",),
    "label-not-sent": ("agents-brand-bar",),
    "label-away": ("agents-brand-bar",),
    "label-not-answering": ("agents-dashboard-offline",),
    "confirm": ("agents-confirmations",),
}

#: The same for `ChiefPicturesTests` (the chat drawings, and the message
#: field's own from `field-round-2`, handed in one folder).
CHIEF_DRAWINGS = {
    "chief-tab": ("chat-chief-tab",),
    # The field's second round replaced the first drawing of it.
    "draft-keyboard-down": ("fz-a-rest", "chat-composer"),
    "field-short": ("fz-a-short",),
    "field-long": ("fz-a-typing", "fz-a-ax"),
    "field-past-eight": ("fz-a-long",),
    "field-full": ("fz-a-full",),
    "refused": ("fz-a-photo",),
    "field-long-375": ("fz-a-375",),
    "slash-list": ("chat-composer-more",),
    "voice": ("chat-voice",),
    "mic-off": ("chat-voice-refused",),
    "photos": ("chat-photos",),
    "off": ("chat-chief-off",),
    "starting": ("chat-chief-starting",),
    "empty": ("chat-empty",),
    "offline": ("chat-offline",),
    "questions": ("chat-chief-queue",),
    "questions-parts": ("chat-queue-parts",),
    "questions-sending": ("chat-queue-sending",),
    "questions-empty": ("chat-queue-empty",),
    "queue-snoozed": (),
    "queue-his-question": (),
    "queue-offline": (),
    "ask-question": ("chat-question-dock",),
    "ask-permission": ("chat-permission-card",),
    "card-question": ("chat-question-card",),
    "card-briefing": ("chat-briefing-card",),
    "card-report": ("chat-report-card",),
    "folded-lines": ("chat-system-folds",),
    "reply": ("chat-reply",),
    "sent-message": ("chat-sent-message",),
    "working": ("chat-working",),
    "what-he-is-doing": ("chat-helper",),
    "history": ("chat-history",),
    "loading": ("chat-loading",),
    "failed": ("chat-loading-failed",),
    "lead-chat": ("chat-lead-agents",),
    "lead-picker": ("chat-lead-pages",),
    "no-lead": ("chat-lead-closed",),
    "scrolled-up": (),
    "scrolled-up-keyboard": (),
}

#: The same for the pages before the app, the tiles and the Lock Screen card.
OUTSIDE_DRAWINGS = {
    "lock": ("setup-lock",),
    "connecting": ("setup-connecting",),
    "pairing": ("setup-pairing",),
    "camera-off": ("setup-pairing-camera-off",),
    "bad-code": ("setup-pairing-error",),
    "notification-page": ("setup-permissions",),
    "un-paired": ("setup-unpaired",),
    "small-asking-permission": ("out-widget-small",),
    "small-asking-question": ("out-widget-small",),
    "small-quiet-several": ("out-widget-small",),
    "small-quiet-one": ("out-widget-small",),
    "small-nobody": ("out-widget-states",),
    "small-no-limits": ("out-widget-states",),
    "small-old": ("out-widget-states",),
    "small-not-connected": ("out-widget-states",),
    "medium-asking-permission": ("out-widget-medium",),
    "medium-asking-question": ("out-widget-medium",),
    "medium-quiet-several": ("out-widget-medium",),
    "medium-quiet-one": ("out-widget-medium",),
    "medium-nobody": ("out-widget-states",),
    "medium-no-limits": ("out-widget-states",),
    "medium-old": ("out-widget-states",),
    "medium-not-connected": ("out-widget-states",),
    "large-asking-permission": ("out-widget-large",),
    "large-asking-question": ("out-widget-large",),
    "large-quiet-several": ("out-widget-large",),
    "large-quiet-one": ("out-widget-large",),
    "large-nobody": ("out-widget-states",),
    "large-no-limits": ("out-widget-states",),
    "large-old": ("out-widget-states",),
    "large-not-connected": ("out-widget-states",),
    "circle-asking": ("out-widget-circular",),
    "circle-quiet": ("out-widget-circular",),
    "circle-nobody": ("out-widget-circular",),
    "circle-old": ("out-widget-circular",),
    "circle-not-connected": ("out-widget-circular",),
    "wide-asking": ("out-widget-circular",),
    "wide-quiet": ("out-widget-circular",),
    "wide-nobody": ("out-widget-circular",),
    "wide-old": ("out-widget-circular",),
    "wide-not-connected": ("out-widget-circular",),
    "chief-questions": ("out-chief-widget",),
    "chief-none": ("out-chief-widget",),
    "chief-old": ("out-chief-widget",),
    "chief-not-connected": ("out-chief-widget",),
    "card-permission": ("out-live-lock-ask",),
    "island-expanded-permission": ("out-island-expanded",),
    "card-question": ("out-live-lock-ask",),
    "island-expanded-question": ("out-island-expanded",),
    "card-quiet": ("out-live-lock-fleet",),
    "island-expanded-quiet": ("out-island-expanded",),
    "card-old-quiet": ("out-live-lock-fleet",),
    "island-expanded-old-quiet": ("out-island-expanded",),
    "card-old-asking": ("out-live-lock-ask",),
    "island-expanded-old-asking": ("out-island-expanded",),
    "island-compact-asking": ("out-island-compact",),
    "island-minimal-asking": ("out-island-compact",),
    "island-compact-quiet": ("out-island-compact",),
    "island-minimal-quiet": ("out-island-compact",),
    "island-compact-old": ("out-island-compact",),
    "island-minimal-old": ("out-island-compact",),
}

#: What no test can draw: named in the index beside its drawing.
DRAWN_BY_IOS = {
    "OutsidePictures": ("out-notification", "out-notification-actions", "out-controls",
                        "out-lease-reminder", "out-siri"),
}

#: The system's own menus: a test cannot open one. The rows are checked by test.
OPENED_BY_IOS = {
    "agents-fleet-row-actions": "a row's long-press menu",
    "agents-agent-actions": "the sheet's three-dot menu",
    "chat-queue-snooze": "the Snooze menu",
    "chat-reply-menu": "a message's long-press menu",
}

#: The same for `CardPicturesTests`, step 5's card screen.
CARD_DRAWINGS = {
    "summary": ("board-card-summary", "board-card-bar"),
    "idea": ("board-card-bar-menus",),
    "running": ("board-card-running",),
    "decision": ("board-card-decision", "board-card-messages"),
    "check": ("board-card-check", "agents-outcome-card"),
    "ended": ("board-card-ended",),
    "merge": ("board-card-merge",),
    "merge-stop": ("board-card-merge-stop",),
    "scout": ("board-card-scout",),
    "plan": ("board-card-plan",),
    "plan-reader": ("board-plan-reader",),
    "work": ("agents-work-record",),
    "files": ("agents-work-record", "agents-work-file"),
    "details": (),
    "crew": ("agents-crew-band",),
    "edit": ("board-card-edit",),
    "conflict": ("board-card-conflict",),
    "confirm": ("agents-confirmations",),
    "decision-long": ("board-card-decision",),
    "parked": ("board-card-decision",),
    "open-agent": ("board-card-decision",),
    "answer-own": ("board-card-decision",),
    "holding": ("board-card-bar",),
    "refused": ("board-card-bar",),
    "in-line": ("board-card-bar",),
    "starting": ("board-card-bar",),
    "check-result": ("board-card-check",),
    "failed": ("board-card-check",),
    "not-quite": ("agents-outcome-card",),
    "merged": ("board-card-merge",),
    "live": ("board-card-merge",),
    "reopen": ("board-card-merge",),
    "reopen-typed": ("board-card-merge",),
    "waiting-words": ("board-card-summary",),
}

#: The same for `DashboardPicturesTests`.
DASHBOARD_DRAWINGS = {
    "dashboard": ("agents-dashboard",),
    "dashboard-speed-up": ("agents-dashboard", "agents-speed-up-strip"),
    "dashboard-nothing": (),
    "dashboard-held": ("agents-needs-you-verdict-hold",),
    "dashboard-offline": ("agents-dashboard-offline",),
    "needs-you": ("agents-needs-you",),
    "needs-you-held": ("agents-needs-you-verdict-hold",),
    "needs-you-dismissed": ("agents-needs-you-dismiss",),
    "needs-you-menu": ("agents-needs-you",),
    "needs-you-empty": ("agents-needs-you-empty",),
    "usage": ("menu-usage",),
    "usage-not-loaded": (),
    "not-sent": ("agents-queued-presses",),
    "notification": ("agents-notification-opening",),
    "mac": (),
}

#: The same for `BoardPicturesTests`, step 6's Board.
BOARD_DRAWINGS = {
    "prep": ("board-tab",),
    "backlog": ("board-swipe", "board-row-menu"),
    "queue": ("board-pipeline",),
    "active": ("board-tab",),
    "done": ("board-deploy",),
    "merge-result": ("board-merge-all",),
    "empty-prep": ("board-empty",),
    "empty-backlog": ("board-empty",),
    "empty-queue": ("board-empty",),
    "empty-active": ("board-empty",),
    "empty-done": ("board-empty",),
    "unavailable": ("board-unavailable",),
    "older-mac": ("board-tab",),
    "select-prep": ("board-select",),
    "select-backlog": ("board-select",),
    "select-done": ("board-select",),
    "epic": ("board-epics",),
    "ship": ("board-deploy",),
    "project-chosen": ("board-project-strip",),
    "queue-waiting": ("board-pipeline",),
    "ship-question": ("agents-confirmations",),
    "swipe-next": ("board-swipe",),
    "swipe-rest": ("board-swipe",),
    "undo-bar": ("undo-rule",),
}

#: The same for `LibraryPicturesTests`.
LIBRARY_DRAWINGS = {
    "library-plans": ("board-plans",),
    "library-reports": ("board-reports",),
    "library-notes": ("board-knowledge",),
    "library-empty": ("shared-empty",),
    "library-failed": ("chat-loading-failed",),
    "library-old": ("board-plans",),
    "plan": ("board-plan-reader",),
    "report": ("board-card-scout",),
    "report-unclear": ("board-card-scout",),
    "report-undo": ("undo-rule",),
    "articles": ("menu-scouting-ideas",),
    "ideas": ("menu-scouting-ideas",),
    "ideas-chosen": ("menu-scouting-selection",),
    "ideas-result": ("menu-scouting-selection",),
    "project": ("board-project-page", "board-project-strip"),
    "project-paused": ("board-project-page",),
    "changes": ("board-files",),
    "change": ("board-files",),
    "notes": ("board-knowledge",),
    "results": ("board-outcomes",),
    "results-none": ("board-outcomes",),
    "goals": ("board-autopilot",),
    "goal": ("board-card-goal", "board-autopilot"),
    "goal-paused": ("board-card-goal",),
    "goal-failed": ("chat-loading-failed",),
    "not-yet": ("menu-not-yet", "board-unavailable"),
}

#: The same for `IdeaPicturesTests`, step 8a's new idea.
IDEA_DRAWINGS = {
    "idea": ("chat-new-card",),
    "idea-away": ("chat-new-card-offline",),
    "idea-no-projects": ("chat-new-card",),
    "write-up-failed": ("chat-new-card",),
    "written": ("chat-new-card-full",),
    "written-undo": ("chat-new-card-full",),
    "written-queued": ("chat-new-card-full",),
    "written-refused": ("chat-new-card-full",),
    "details": ("chat-new-card-full",),
    "details-older-mac": ("chat-new-card-full",),
    "assistant": ("chat-new-card-full",),
    "pictures": ("chat-new-card-full",),
    "leave": ("chat-new-card-leave",),
}

#: The same for `MenuPicturesTests`, step 10a's Menu and Your Mac.
MENU_DRAWINGS = {
    "menu": ("menu-grid",),
    "menu-older-mac": ("menu-grid",),
    "your-mac": ("your-mac",),
    "your-mac-away": ("your-mac",),
    "your-mac-silent": ("your-mac",),
    "your-mac-one-account": ("your-mac",),
    "mac-now": (),
    "rebuild-question": ("menu-rebuild-confirm",),
    "rebuild-progress": ("menu-rebuild-running",),
    "rebuild-failed": ("menu-rebuild-running",),
    "maintenance": ("menu-maintenance",),
    "maintenance-read-only": ("menu-maintenance",),
    "advanced": ("menu-flags",),
    "flag": ("menu-flags",),
    "not-yet": ("menu-not-yet",),
}

#: The same for `DecidePicturesTests`, step 8b's Quick decisions and checks.
DECIDE_DRAWINGS = {
    "decide-finished": ("agents-quick-decisions",),
    "decide-planned": ("agents-quick-decisions",),
    "decide-undo": ("agents-quick-decisions",),
    "decide-refused": ("agents-quick-decisions",),
    "decide-away": ("agents-quick-decisions",),
    "decide-done": ("agents-quick-decisions-empty",),
    "decide-empty": ("agents-quick-decisions-empty",),
    "checks": ("agents-manual-checks",),
    "checks-search": ("agents-manual-checks",),
    "checks-failed-load": ("agents-manual-checks",),
    "checks-empty": ("agents-manual-checks",),
    "check": ("agents-manual-check-reader",),
    "check-failed": ("agents-manual-check-reader",),
    "check-queued": ("agents-manual-check-reader",),
    "check-older-mac": ("agents-manual-check-reader",),
}

#: The same for `AgentsPicturesTests`, step 4a's Agents list.
AGENTS_DRAWINGS = {
    "list": ("agents-fleet",),
    "list-foot": ("agents-fleet",),
    "list-held": ("undo-rule",),
    "list-refused": ("agents-fleet",),
    "list-project": ("agents-fleet",),
    "list-terminals": ("agents-fleet",),
    "list-empty": ("shared-empty",),
    "list-connecting": (),
    "list-away": ("agents-fleet",),
    "list-older-mac": ("agents-fleet",),
}

#: The same for `CatchUpPicturesTests`, step 4d's Catch up and reports.
CATCH_UP_DRAWINGS = {
    "catch-up": ("agents-catch-up",),
    "decision": ("agents-decision-record",),
    "report-agents": ("menu-agents-report",),
    "report-timing": ("menu-timing-report",),
    "catch-up-filter": ("agents-catch-up",),
    "catch-up-done": ("agents-catch-up",),
    "catch-up-empty": ("shared-empty",),
    "catch-up-failed": ("chat-loading-failed",),
    "catch-up-away": ("agents-catch-up",),
    "catch-up-loading": ("chat-loading-failed",),
    "decision-gone": ("shared-empty",),
    "report-failed": ("chat-loading-failed",),
    "report-timing-project": ("menu-timing-report",),
    "report-timing-empty": ("shared-empty",),
}

#: The same for `AgentSheetPicturesTests`, step 4b's agent sheet.
AGENT_SHEET_DRAWINGS = {
    "question": ("agents-agent-question",),
    "question-held": ("undo-rule",),
    "permission": ("agents-agent-permission",),
    "working": ("agents-agent-working",),
    "details": ("agents-agent-details",),
    "chat": ("agents-agent-chat",),
    "question-part": ("agents-agent-question",),
    "question-own": ("agents-agent-question",),
    "question-long": ("agents-agent-question",),
    "waiting": ("agents-agent-main",),
    "resting": ("agents-agent-main",),
    "chat-question": ("agents-agent-chat",),
    "chat-failed": ("chat-loading-failed",),
    "terminal": ("agents-agent-raw-terminal",),
    "terminal-ask": ("chat-raw-states",),
    "terminal-lost": ("chat-raw-states",),
    "terminal-ended": ("chat-raw-states",),
    "new-terminal": ("chat-new-terminal",),
    "new-terminal-held": ("chat-new-terminal",),
    "older-mac": ("agents-agent-chat",),
    "away": ("agents-agent-question",),
}

#: The same for `OldPartsPicturesTests`, step 12a's old parts; a shot with no
#: drawing of its own is marked.
OLD_PARTS_DRAWINGS = {
    "old-names": (),
    "old-buttons": (),
    "old-fields": (),
    "helper-screens": (),
    "faces": (),
    # The card's times stand under the journey's stops, not in a list of their own.
    "journey": ("agents-agent-details", "menu-timing-card"),
    # The drawn Map was called off (27 Dec 2026): today's Map stands for it.
    "map": ("agents-map", "agents-map--helpers", "agents-map--sheet",
            "agents-map--large", "agents-map--375", "agents-map--helpers--375"),
    "typing": (),
    "terminal": ("agents-agent-raw-terminal",),
    "picture": ("chat-picture",),
}

#: The same for `SettingsPicturesTests`, step 10b's Settings and access log.
SETTINGS_DRAWINGS = {
    "settings": ("menu-profile",),
    "settings-alert": ("menu-profile",),
    "settings-unsent": ("menu-profile",),
    "settings-away": ("menu-profile",),
    "settings-silent": ("menu-profile",),
    "settings-older-mac": ("menu-profile",),
    "forget-question": (),
    "connection-details": (),
    "look": ("menu-classic-look",),
    "widget": (),
    "about": (),
    "bot": ("menu-profile-bot-access",),
    "bot-off": ("menu-profile-bot-access",),
    "bot-refused": ("menu-profile-bot-access",),
    "key": ("menu-profile-key",),
    "key-saved": ("menu-profile-key",),
    "key-refused": ("menu-profile-key",),
    "access-log": ("menu-access-log",),
    "access-log-held": ("menu-access-log",),
    "access-log-empty": ("menu-access-log",),
    "access-log-failed": ("menu-access-log",),
    "access-log-older-mac": ("menu-access-log",),
}

#: The same for `HistoryMagpiePicturesTests`, step 10c's History and Magpie.
HISTORY_MAGPIE_DRAWINGS = {
    "history-week": ("menu-history-week",),
    "history-week-only": ("menu-history-week",),
    "history-empty": ("menu-history-week",),
    "history-month": ("menu-history-insights",),
    "history-quarter": ("menu-history-insights",),
    "history-day": ("menu-history-day",),
    "history-counted": (),
    "history-failed": ("menu-history-failed",),
    "history-held-failed": ("menu-history-failed",),
    "history-older-mac": ("menu-not-yet",),
    "magpie": ("menu-magpie-send",),
    "magpie-link": ("menu-magpie-send",),
    "magpie-nearly-link": ("menu-magpie-send",),
    "magpie-away": ("menu-magpie-send",),
    "magpie-empty": ("menu-magpie-send",),
    "magpie-question": ("menu-magpie-ask",),
    "magpie-answer": ("menu-magpie-ask",),
    "magpie-refused": ("menu-magpie-ask",),
    "magpie-off": ("menu-magpie-unavailable",),
    "usage-rows": ("menu-usage",),
}

#: entry -> its shots and the index's heading.
TESTS = {
    "CatchUpPicturesTests": (CATCH_UP_DRAWINGS, "Catch up in one list, both reports, step 4d"),
    "AgentSheetPicturesTests": (AGENT_SHEET_DRAWINGS, "An agent opens as a short sheet, "
                                "step 4b. The menu is the system's and is not drawn; "
                                "its rows are checked by test"),
    "DecidePicturesTests": (DECIDE_DRAWINGS, "Your checks and Quick decisions, step 8b"),
    "AgentsPicturesTests": (AGENTS_DRAWINGS, "Agents, the waiting one first, step 4a. "
                            "The Map button comes with stage 4c; the row menu is the "
                            "system's and is not drawn"),
    "OldPartsPicturesTests": (OLD_PARTS_DRAWINGS, "Light colours behind the old names, step 12a"),
    "SettingsPicturesTests": (SETTINGS_DRAWINGS, "Settings and alerts, step 10b"),
    "HistoryMagpiePicturesTests": (HISTORY_MAGPIE_DRAWINGS,
                                   "History in one page and one field for Magpie, 10c"),
    "MenuPicturesTests": (MENU_DRAWINGS, "The Menu and Your Mac, step 10a"),
    "IdeaPicturesTests": (IDEA_DRAWINGS, "A new idea, saved in two taps, step 8a"),
    "LookPicturesTests": (DRAWINGS, "New look, step 1"),
    "TabsPicturesTests": (TABS_DRAWINGS, "Tabs, Menu and search, step 2"),
    "ChiefPicturesTests": (CHIEF_DRAWINGS, "Chief Agent and leads, step 7. The keyboard "
                           "is a plain block: a test cannot draw it. The plus menu, "
                           "Snooze and the long-press menus are the system's and are "
                           "not drawn; their rows are checked by test"),
    "CardPicturesTests": (CARD_DRAWINGS, "A card, its state first, step 5"),
    "DashboardPicturesTests": (DASHBOARD_DRAWINGS, "Dashboard and Needs you, step 3"),
    "LibraryPicturesTests": (LIBRARY_DRAWINGS, "Library, projects and goals, step 9"),
    "BoardPicturesTests": (BOARD_DRAWINGS, "The Board, one stage at a time, step 6"),
    "OutsidePictures": (OUTSIDE_DRAWINGS, "Lock, widgets and notifications, step 11"),
}

#: An entry whose classes stand in more than one target; every other entry is
#: one class of its own name in the app's tests.
TARGETS = {
    "OutsidePictures": ("BobPhoneTests/OutsidePicturesTests",
                        "BobPhoneWidgetTests/OutsideTilePicturesTests"),
}

#: variant -> the drawing of the whole look it stands beside.
VARIANT_DRAWINGS = {"solid": "acc-solid", "contrast": "acc-contrast", "text": "acc-text"}

_NAME = re.compile(r"^(?P<shot>.+?)--(?P<scheme>dark|light)--(?P<variant>[a-z]+)"
                   r"(?:-(?P<page>\d+))?\.png$")


def run(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(list(args), check=True, **kwargs)


def read(*args: str) -> str:
    return run(*args, capture_output=True, text=True).stdout.strip()


def xcodebuild(action: str, udid: str, derived: Path, *extra: str,
               env: dict | None = None) -> None:
    run("xcodebuild", action, "-project", str(PROJECT), "-scheme", "BobPhone",
        "-destination", f"platform=iOS Simulator,id={udid}",
        "-derivedDataPath", str(derived), "-skipPackagePluginValidation",
        # One phone, never a clone of it: cloning switches ours off, and
        # `simctl ui` answers no switched-off phone.
        "-parallel-testing-enabled", "NO",
        "-quiet", *extra, env={**os.environ, **(env or {})})


#: entries whose test sets more contrast and the largest text on its own
#: window, so the simulator is never asked (`simctl ui increase_contrast`
#: breaks CoreSimulator on some Macs).
SETS_ITS_OWN_TRAITS = frozenset({"AgentSheetPicturesTests"})

#: (entry, shot) -> a sentence the index prints under that shot's pictures.
NOTES = {
    ("AgentSheetPicturesTests", "away"):
        "The sheet draws the same away from home as at home; Face ID is asked "
        "at the press.",
}


def shoot(udid: str, derived: Path, out: Path, variant: str, test: str) -> None:
    xcodebuild("test-without-building", udid, derived,
               *(f"-only-testing:{name}"
                 for name in TARGETS.get(test, (f"BobPhoneTests/{test}",))),
               env={"TEST_RUNNER_DARK_ARMY_LOOK_OUT": str(out),
                    "TEST_RUNNER_DARK_ARMY_LOOK_VARIANT": variant})


def take(udid: str, derived: Path, out: Path, variant: str,
         test: str = "LookPicturesTests") -> None:
    if test in SETS_ITS_OWN_TRAITS:
        shoot(udid, derived, out, variant, test)
        return
    contrast = read("xcrun", "simctl", "ui", udid, "increase_contrast")
    size = read("xcrun", "simctl", "ui", udid, "content_size")
    try:
        if variant == "contrast":
            run("xcrun", "simctl", "ui", udid, "increase_contrast", "enabled")
        if variant == "text":
            run("xcrun", "simctl", "ui", udid, "content_size", LARGEST_TEXT)
        shoot(udid, derived, out, variant, test)
    finally:
        if variant == "contrast":
            run("xcrun", "simctl", "ui", udid, "increase_contrast",
                contrast if contrast in ("enabled", "disabled") else "disabled")
        if variant == "text":
            run("xcrun", "simctl", "ui", udid, "content_size",
                size if size and size != "unknown" else "large")


def keep_drawing(source: Path, out: Path) -> str:
    """A copy of one drawing beside the pictures, and its link: the folder
    the drawings came from may be a scratch one that is cleared later."""
    kept = out / "drawn" / source.name
    kept.parent.mkdir(exist_ok=True)
    shutil.copyfile(source, kept)
    return f"drawn/{source.name}"


def write_index(out: Path, drawings: Path,
                test: str = "LookPicturesTests") -> None:
    shots, title = TESTS[test]
    pictures: dict = {}
    for path in sorted(out.glob("*.png")):
        match = _NAME.match(path.name)
        if match:
            key = (match["shot"], match["variant"], match["scheme"])
            pictures.setdefault(key, []).append((int(match["page"] or 1), path.name))

    def figure(src: str, caption: str) -> str:
        return (f'<figure><img loading="lazy" src="{html.escape(src)}">'
                f"<figcaption>{html.escape(caption)}</figcaption></figure>")

    body = [f"<!doctype html><meta charset=utf-8><title>{title}</title>",
            "<style>body{font:14px system-ui;background:#777;margin:16px}"
            "div{display:flex;gap:12px;flex-wrap:wrap;align-items:flex-start}"
            "figure{margin:0;width:268px}img{width:100%;border-radius:20px}"
            "h2{margin:28px 0 8px}</style>",
            "<h1>Built beside drawn</h1>"]
    for shot, names in shots.items():
        for variant in VARIANTS:
            for scheme in ("dark", "light"):
                pages = pictures.get((shot, variant, scheme))
                if not pages:
                    continue
                body.append(f"<h2>{shot} · {variant} · {scheme}</h2><div>")
                body += [figure(name, f"built, page {page}") for page, name in sorted(pages)]
                suffix = "--light.webp" if scheme == "light" else ".webp"
                extra = VARIANT_DRAWINGS.get(variant)
                for drawing in (*names, *((extra,) if extra else ())):
                    source = drawings / f"{drawing}{suffix}"
                    if source.is_file():
                        body.append(figure(keep_drawing(source, out), f"drawn: {drawing}"))
                if note := NOTES.get((test, shot)):
                    body.append(f"<p>{html.escape(note)}</p>")
                if not any((drawings / f"{d}{suffix}").is_file() for d in names):
                    body.append("<p>No exact drawing.</p>")
                body.append("</div>")
    for drawing in DRAWN_BY_IOS.get(test, ()):
        source = drawings / f"{drawing}.webp"
        body.append(f"<h2>{drawing}</h2><div><p>drawn by iOS, see the hand check</p>")
        if source.is_file():
            body.append(figure(os.path.relpath(source, out), f"drawn: {drawing}"))
        body.append("</div>")
    (out / "index.html").write_text("\n".join(body) + "\n")


def entries() -> list[str]:
    """The entries that count: the New look page is a sample, not a screen."""
    return sorted(name for name in TESTS if name != "LookPicturesTests")


def drawings_of(map_file: Path) -> list[str]:
    """The drawings the map names, once each. Its second column is a name or
    a list, `name,name=caption`."""
    names: dict = {}
    for line in map_file.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        columns = line.split("|")
        if len(columns) < 2:
            raise ValueError(f"no drawing on this line of the map: {line}")
        for part in columns[1].split(","):
            # A caption may hold a comma: what follows it is no drawing.
            name = part.split("=")[0].strip()
            if re.fullmatch(r"[a-z0-9]+(-+[a-z0-9]+)*", name):
                names[name] = True
    return list(names)


def coverage(names: list[str], drawings: list[Path], out: Path) -> list[str]:
    """The drawings with no light picture, and `<out>/index.html`."""
    shots: dict = {}
    for entry in entries():
        for shot, drawn in TESTS[entry][0].items():
            for name in drawn:
                shots.setdefault(name, []).append((entry, shot))
    by_ios = {name for drawn in DRAWN_BY_IOS.values() for name in drawn}
    gaps, body = [], ["<!doctype html><meta charset=utf-8><title>Light beside drawn</title>",
                      "<style>body{font:14px system-ui;background:#777;margin:16px}"
                      "div{display:flex;gap:12px;flex-wrap:wrap;align-items:flex-start}"
                      "figure{margin:0;width:268px}img{width:100%;border-radius:20px}</style>",
                      "<h1>Every drawing beside its picture</h1>"]

    def figure(path: Path, caption: str) -> str:
        link = html.escape(os.path.relpath(path, out))
        return (f'<figure><img loading="lazy" src="{link}">'
                f"<figcaption>{html.escape(caption)}</figcaption></figure>")

    for name in names:
        taken = [(entry, shot) for entry, shot in shots.get(name, ())
                 if (out / entry / f"{shot}--light--glass.png").is_file()]
        why = ("drawn by iOS" if name in by_ios else OPENED_BY_IOS.get(name, ""))
        body.append(f"<h2>{html.escape(name)}</h2><div>")
        for scheme, suffix in (("light", "--light.webp"), ("dark", ".webp")):
            for folder in drawings:
                if (folder / f"{name}{suffix}").is_file():
                    copy = out / keep_drawing(folder / f"{name}{suffix}", out)
                    body.append(figure(copy, f"drawn, {scheme}"))
                    break
            for entry, shot in taken:
                picture = out / entry / f"{shot}--{scheme}--glass.png"
                if picture.is_file():
                    body.append(figure(picture, f"{entry}: {shot}, {scheme}"))
        if not taken:
            body.append(f"<p>{html.escape(why or 'NO PICTURE')}</p>")
            if not why:
                gaps.append(name)
        body.append("</div>")
    (out / "index.html").write_text("\n".join(body) + "\n")
    return gaps


def main(argv: list | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--device", help="the simulator model to copy")
    parser.add_argument("--derived-data", type=Path)
    parser.add_argument("--drawings", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--test", choices=sorted(TESTS), default="LookPicturesTests")
    parser.add_argument("--list", action="store_true", help="print the entries that count")
    parser.add_argument("--coverage", type=Path, metavar="MAP",
                        help="name every drawing of this map with no light picture")
    parser.add_argument("--also", type=Path, action="append", default=[], metavar="PREFIX",
                        help="with --coverage: more drawings, a folder and how names start")
    args = parser.parse_args(argv)
    if args.list:
        print("\n".join(entries()))
        return 0
    if not args.drawings or not args.out:
        parser.error("--drawings and --out are needed")
    if args.coverage:
        names = drawings_of(args.coverage)
        for prefix in args.also:
            found = sorted({p.name.removesuffix(".webp").removesuffix("--light")
                            for p in prefix.parent.glob(f"{prefix.name}*.webp")})
            if not found:
                parser.error(f"no drawing starts with {prefix}")
            names += found
        out = args.out.resolve()
        out.mkdir(parents=True, exist_ok=True)
        gaps = coverage(names, [args.drawings.resolve(),
                                *(p.parent.resolve() for p in args.also)], out)
        for name in gaps:
            print(f"no light picture: {name}")
        print(f"{len(names)} drawings, {len(gaps)} without a picture; {out / 'index.html'}")
        return 1 if gaps else 0
    if not args.derived_data:
        parser.error("--derived-data is needed")
    udid = os.environ.get("DARK_ARMY_SIMULATOR_OWN")
    if not udid:
        # Run again, on a phone the helper makes, watches and removes.
        like = ["--like", args.device] if args.device else []
        return subprocess.run(["bash", str(GATE), "simulator-own", *like, "--",
                               sys.executable, str(Path(__file__).resolve()),
                               *argv]).returncode
    out = args.out.resolve() / args.test
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.png"):
        if _NAME.match(old.name):
            old.unlink()
    derived = args.derived_data.resolve()
    xcodebuild("build-for-testing", udid, derived)
    for variant in VARIANTS:
        print(f"pictures: {variant}", flush=True)
        take(udid, derived, out, variant, args.test)
    write_index(out, args.drawings.resolve(), args.test)
    print(f"{len(list(out.glob('*.png')))} pictures and index.html in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
