"""History and Scouting in the new look (`docs/panel-window-contract.md`,
*The History tab's layout*; `docs/scouting.md`, *The pages*): what only the
source can say. What they draw and send is `HistoryPageTests`,
`ScoutingPageTests` and `HistoryScoutingFrameTests`.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "panel" / "Sources" / "BobPanel"
PAGES = ("HistoryView.swift", "HistoryInsightsViews.swift", "HistoryDeskViews.swift",
         "ScoutingPane.swift", "ScoutingPageState.swift", "ScoutingWords.swift")


def _read(name: str) -> str:
    return (MAC / name).read_text(encoding="utf-8")


def test_the_two_pages_wear_the_new_look_and_confirm_one_way():
    for name in PAGES:
        text = _read(name)
        for gone in ("Theme.", "LoadingLine(", "Blankslate(", "PageColumnHeader(",
                     "armedSource", "page.armed", "ScoutingRules.createTitle",
                     "ScoutingRules.deleteTitle"):
            assert gone not in text, (name, gone)
        assert not re.search(r"really\?|Press again", text), name
    assert "Theme." not in _read("ScoutPlace.swift")


def test_what_to_do_next_stands_above_every_chart():
    block = _read("HistoryInsightsViews.swift").split("struct InsightsBlock: View {", 1)[1]
    order = [block.index(part) for part in (
        "InsightsHeadline(", "InsightsFindings(", "InsightsFigures(", "InsightsThroughput(",
        "InsightsChart(", "InsightsBreakdown(")]
    assert order == sorted(order)


def test_each_read_has_only_the_callers_named_here():
    sources = {p.name: p.read_text(encoding="utf-8") for p in MAC.glob("*.swift")}
    for call, callers in {
        ".loadHistory(": {"HistoryView.swift"},
        ".loadInsights(": {"HistoryView.swift"},
        ".refreshHistory(": {"HistoryView.swift", "PanelView.swift"},
        ".scoutingList(": {"ScoutingPane.swift"},
        ".scoutingPlan(": {"ScoutingPane.swift"},
        ".scoutingDelete(": {"ScoutingPane.swift"},
    }.items():
        assert {n for n, text in sources.items() if call in text} == callers, call


def _function(text: str, head: str) -> str:
    body = text.split(head, 1)[1]
    return body[:body.index("\n    }\n")]


def test_the_words_on_an_idea_are_the_phones():
    mac, phone = _read("ScoutingWords.swift"), (
        ROOT / "ios" / "BobPhone" / "BorrowRules.swift").read_text(encoding="utf-8")
    for head in ("static func size(_ effort: String) -> String {",
                 "static func kind(_ kind: String) -> String {",
                 "static func onBoard(_ count: Int) -> String {",
                 "static func deleteTitle(_ count: Int) -> String {"):
        assert _function(mac, head) == _function(phone, head), head
