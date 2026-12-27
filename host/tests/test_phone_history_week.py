"""The phone's History screen, pinned by grep (`test_scout_reports_surface.py`'s
idiom): the Menu tile lights on the Mac's marker, the week is fetched by one
function from one screen and never by the poll, the background refresh or
the widget, and the screen keeps the phone's text, colour and money rules.
The fold itself is `test_ledger_week.py`'s.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
WIDGET = ROOT / "ios" / "BobPhoneWidget"
VIEW = PHONE / "HistoryWeekView.swift"
MODEL = PHONE / "HistoryWeek.swift"
MENU = PHONE / "MenuView.swift"
MODELS = PHONE / "Models.swift"
CLIENT = PHONE / "Client.swift"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def _code(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


def test_the_menu_has_a_history_tile_lit_by_the_marker():
    menu = _read(MENU)
    assert "case usage, history, scouting, checks, plans, rebuild, designSystem" in menu
    assert 'case .history: return "History"' in menu
    assert 'case .history: return "calendar"' in menu
    assert "case .history: return historyWeek" in menu
    # History and Magpie draw their own bar.
    assert "case .history, .magpie: return true" in menu
    assert "historyWeek: client.snapshot.board.historyWeekSupported" in menu
    assert "HistoryWeekView(client: client)" in menu
    assert 'FetchedNotYet(title: "History\'s figures"' in menu


def test_the_marker_decodes_false_by_default():
    models = _read(MODELS)
    assert "var historyWeekSupported = false" in models
    assert 'case historyWeekSupported = "history_week_supported"' in models
    assert "historyWeekSupported = c.value(.historyWeekSupported, false)" in models


def test_one_fetch_one_caller_never_the_poll():
    client = _read(CLIENT)
    assert len(re.findall(r"func historyWeek\(", client)) == 1
    region = client[client.index("func historyWeek("):]
    region = region[:region.index("\n    }\n")]
    assert "guard let record, !backgroundRun" in region
    assert 'kind: "history_week"' in region
    assert "knowsItIsAway" in region
    callers = []
    for path in list(PHONE.glob("*.swift")) + list(WIDGET.glob("*.swift")):
        if path == CLIENT:
            continue
        if "historyWeek()" in _code(path.read_text()):
            callers.append(path.name)
    assert callers == ["HistoryWeekView.swift"]
    for name in ("BackgroundRefresh.swift", "Outbox.swift"):
        assert "history_week" not in _read(PHONE / name), name
    # Not from the poll, the push or the background leg inside the client.
    for fn in ("func pollOnce(", "func tookPush(", "func backgroundRefresh("):
        if fn in client:
            body = client[client.index(fn):]
            body = body[:body.index("\n    }\n")]
            assert "historyWeek(" not in body, fn


def test_the_screen_keeps_the_phone_rules():
    view = _read(VIEW)
    assert '.navigationTitle("history")' in view
    assert ".lineLimit(" not in view
    assert "ProgressView" not in view
    assert ".dynamicTypeSize(" not in view
    assert "dynamicTypeSize.isAccessibilitySize" in view
    assert ".privacySensitive()" in view
    assert re.search(r"Text\(HistoryRules\.weekSentence\((?:[^\n]*\n){1,9}?\s*\.privacySensitive\(\)",
                     view), "the week's dollars are not marked private"
    for word in ("Claude", "Grok", "Codex"):
        assert word in view or word in _read(MODEL), word
    assert "LedgerWeek.notPriced" in view
    assert re.search(r"Theme\.(amber|alarm|attention|danger)", view) is None
    assert re.search(r"\.task \{[\s\S]{0,200}?await load\(\)\n\s*\}", view)
    # A pull re-reads the week under the system's own spinner.
    assert re.search(r"\.refreshable \{\s*PhoneAnalytics\.shared\.pulled\(\)\s*await load\(asked: true\)\s*\}", view)
    assert "LedgerWeek.picture(" in view
    assert ".pressure()" in view


def test_the_model_keeps_absent_money_absent():
    model = _read(MODEL)
    assert "tokenCostUsd = c.maybe(.tokenCostUsd)" in model
    assert "reportedCostUsd = c.maybe(.reportedCostUsd)" in model
    assert 'case tokenCostUsd = "token_cost_usd"' in model
    assert 'case reportedCostUsd = "reported_cost_usd"' in model
    assert "func asLedgerInput()" in model
    assert "case limits" in model
    assert '"not priced"' in _read(PHONE / "LedgerWeek.swift")


def test_the_screen_is_one_page_on_the_same_sealed_read():
    """10c: one choice of time, the week in one sentence and seven bars, the
    day's cards by name, a half sheet for a pressed day — still the sealed
    `history_week` payload, read-only, with titles looked up by id."""
    view = _code(_read(VIEW))
    assert "LookSegments(items: Insights.ranges.map" in view
    assert "HistoryRules.opening(insights: true)" in view
    assert "HistoryRules.keeps(asked: asked, chosen: range)" in view
    assert "historyRangeChanged(range: next)" in view
    assert "HistoryRules.names(" in view and "client.boardCard(id: id)" in view
    assert view.count(".sheet(") == 1 and ".sheet(item: $openDay" in view
    assert ".lookSheet()" in view
    assert "HistoryWeekCards.onDay(fold.lines" in view
    assert "HistoryWeekCards.costliest(fold.lines)" in view
    assert "HistoryWeekWords.spoken(column)" in view
    assert view.count("dynamicTypeSize.isAccessibilitySize") >= 3
    assert "tokensOut" not in view


def test_the_day_cards_are_folded_from_the_shared_money_only():
    model = _read(MODEL)
    cards = model.split("enum HistoryWeekCards {", 1)[1]
    assert "LedgerWeek.work(card:" in cards and "LedgerWeek.pin(" in cards
    assert "LedgerWeek.dayKeys(" in cards
    # The shared fold itself is untouched by the rebuild.
    assert "struct HistoryWeekCardLine" in model
    assert "tokenCost" in model
    shared = _read(PHONE / "LedgerWeek.swift")
    assert "HistoryWeekCard" not in shared


def test_the_insights_section_rides_the_weeks_own_load_and_pull():
    """History's insights (`plans/2026-12-20-history-insights.md`): the section
    is hosted by `HistoryWeekView`, behind the Mac's marker; its one `load()`
    fetches both reads; the section adds no pull of its own, no bare `Button(`
    and its only button is the one that opens the Board tab."""
    view = _code(_read(VIEW))
    assert "HistoryInsightsSection(" in view
    assert "client.snapshot.board.historyInsightsSupported" in view
    load = view.split("private func load(asked: Bool = false) async {", 1)[1].split("\n    }\n", 1)[0]
    assert "client.historyWeek()" in load and "loadFigures()" in load
    assert view.count(".refreshable") == 1
    assert "client.historyInsights(range:" in view
    section = _code(_read(PHONE / "HistoryInsightsSection.swift"))
    assert ".refreshable" not in section
    assert not re.search(r"(?<![A-Za-z])Button\(", section)
    assert section.count('finding.verb == "open_board"') == 1
    assert 'URL(string: "bobphone://board")' in _read(PHONE / "HistoryInsightsSection.swift")
    assert "historyInsightsSupported = false" in _read(MODELS)
    assert 'case historyInsightsSupported = "history_insights_supported"' in _read(MODELS)
    client = _read(CLIENT)
    assert 'kind: "history_insights"' in client
    # Never on the poll, the background refresh or the widget.
    for path in WIDGET.glob("*.swift"):
        assert "historyInsights" not in path.read_text(), path.name
