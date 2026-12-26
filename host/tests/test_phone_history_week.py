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
    assert re.search(r"Text\(picture\.total\)[^\n]*\n(?:[^\n]*\n){0,4}[^\n]*\.privacySensitive\(\)",
                     view), "the total is not marked private"
    for word in ("Claude", "Grok", "Codex"):
        assert word in view or word in _read(MODEL), word
    assert "LedgerWeek.notPriced" in view
    assert re.search(r"Theme\.(amber|alarm|attention|danger)", view) is None
    assert 'AgentChatterView(.line, wait: .refreshing, seed: "history"' in view
    assert ".task { await load() }" in view
    # A pull re-reads the week, with the talking line shown while it does.
    assert re.search(r"\.refreshable \{\s*PhoneAnalytics\.shared\.pulled\(\)\s*pulling = true\s*await load\(\)\s*pulling = false\s*\}", view)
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


def test_the_screen_is_a_rebuilt_layout_on_the_same_sealed_read():
    """5 Dec 2026: a large title that scrolls away, a two-by-two tile grid,
    the seven-day chart with an axis and an average line, a bottom panel for
    a tapped day, the costliest cards, then the limit pressure — and still
    the sealed `history_week` payload, read-only, asked on appear and pull."""
    view = _read(VIEW)
    assert ".navigationBarTitleDisplayMode(.large)" in view
    assert "LazyVGrid(columns: columns" in view
    for tile in ('"cards worked"', '"busiest day"', '"usual day"', '"token cost"'):
        assert tile in view, tile
    # The axis (zero, half, the round maximum) and the dashed average.
    assert "HistoryWeekCards.niceMax(" in view
    assert "ForEach([0.0, 0.5, 1.0]" in view
    assert "private func averageLine(" in view and '"avg \\(' in view
    # A tapped day opens its cards in a panel from the bottom. It is drawn
    # in the view, not a second `.sheet(` (`test_phone_sheets.py` allows two).
    assert "private func dayPanel(" in view
    assert ".sheet(" not in _code(view)
    assert ".accessibilityAddTraits(.isModal)" in view
    assert "HistoryWeekCards.onDay(lines, key)" in view
    assert "HistoryWeekCards.costliest(lines)" in view
    # Reduce Motion: no slide.
    assert "accessibilityReduceMotion" in view
    # Accessibility sizes keep the stacked rows, and a tile is one column.
    assert view.count("dynamicTypeSize.isAccessibilitySize") >= 3
    assert "private func row(" in view
    # Nothing the payload does not carry: no title, column or token count.
    assert "tokensOut" not in view and ".title" not in view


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
    load = view.split("private func load() async {", 1)[1].split("\n    }\n", 1)[0]
    assert "client.historyWeek()" in load and "loadInsights()" in load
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
