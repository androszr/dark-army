"""The Autopilot page in the new look (`docs/panel-window-contract.md`, *The
Autopilot page*): what only the source can say. What it draws and sends is
`AutopilotRulesTests`, `AutopilotPageTests` and `AutopilotFrameTests`.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "panel" / "Sources" / "BobPanel"
PAGES = ("AutopilotPane.swift", "AutopilotGoalPage.swift", "AutopilotPageState.swift",
         "AutopilotRules.swift", "PilotLessonsEditor.swift", "GoalMission.swift")


def _read(name: str) -> str:
    return (MAC / name).read_text(encoding="utf-8")


def test_the_pages_wear_the_new_look_and_confirm_one_way():
    for name in PAGES:
        text = _read(name)
        for gone in ("Theme.", "LoadingLine(", "Blankslate(", "PageColumnHeader(",
                     "armed", "SlideToConfirm"):
            assert gone not in text, (name, gone)


def test_one_path_answers_a_question():
    for name in ("AutopilotGoalPage.swift", "GoalMission.swift"):
        text = _read(name)
        assert "AskCard(ask: ask, from: .goal" in text, name
        assert "answerQuestion" not in text and "sendAnswer" not in text, name


def test_each_read_and_each_timer_has_only_the_callers_named_here():
    sources = {p.name: p.read_text(encoding="utf-8") for p in MAC.glob("*.swift")}
    for call, callers in {
        ".autopilotList(": {"AutopilotPane.swift"},
        ".autopilotPage(": {"AutopilotPane.swift", "GoalMission.swift", "BoardLines.swift"},
        ".pilotLessons(": {"PilotLessonsEditor.swift"},
        ".autopilotFix(": {"AutopilotPane.swift"},
        ".renewLoop(": {"AutopilotPane.swift"},
    }.items():
        assert {n for n, text in sources.items() if call in text} == callers, call
    for name, wait in (("AutopilotPane.swift", "Self.pollSeconds"),
                       ("GoalMission.swift", "GoalMap.pollSeconds")):
        text = _read(name)
        assert text.count(wait + " * 1_000_000_000") == 1, name
        assert "client.visible else { return }" in text, name


def test_the_lessons_left_settings_and_an_old_way_still_arrives():
    for name in ("SettingsActions.swift", "SettingsMenuModel.swift", "SettingsPages.swift",
                 "SettingsSections.swift"):
        assert not re.search(r"pilot.?lessons", _read(name), re.I), name
    main = _read("main.swift")
    assert "SettingsHomes.isPilotLessons(word) { return self.openLessons() }" in main
    assert "SettingsHomes.isPilotLessons(rowId) { return self.openLessons() }" in main
    assert "onLessons: { openLessons() }" in _read("PanelView.swift")
