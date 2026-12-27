# host/tests/test_agent_report_surface.py
"""The wire agreement between the daemon and its two clients.

`AgentReportView.swift` is deliberately **not** joined to the byte-pinned set
(`Theme.swift`, `Markdown.swift`, `Specialists.swift`, `AgentChatter.swift`,
`OutcomeViews.swift`, `DetailTab`): the desk draws a wide table and the phone
draws a stacked list, so a byte-identical pair would be a lie. What is pinned
here instead is the drift that actually breaks a client — **a key one side
names and the other never sends**, which decodes to a default for ever and
shows a confident zero nobody can trace.

The direction matters. A client may legitimately decline to decode a field it
does not draw (the phone shows no token counts), so the assertion is that
every key a client *names* is a key the daemon *sends*, plus a small core set
both must carry.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

from dark_army_daemon import agent_report
from dark_army_daemon.history import HistoryStore

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "panel/Sources/BobPanel/History.swift"
PHONE = REPO / "ios/BobPhone/AgentReportView.swift"


# --- what the daemon actually emits -----------------------------------------


@pytest.fixture
def payload(tmp_path):
    store = HistoryStore(tmp_path / "history.db")
    store.connect()
    try:
        store.add_turn("s1", time.time(), message_id="m1",
                       model="claude-sonnet-4-6", input_tokens=100,
                       output_tokens=50, cache_read=100, cache_creation=10,
                       duration_ms=900, tool_name="Bash", agent_id="a1",
                       attr_agent="bc-implementer")
        agents = store.by_agent(30)
        dispatches = store.top_dispatches(30)
        efficiency = store.session_efficiency(["s1"])
    finally:
        store.close()
    runs = [{"card_id": "c1", "provider": "claude", "session_id": "s1",
             "phase": "implementation", "root": "/p", "bound_at": 1.0}]
    joined = agent_report.join(
        runs, agents, efficiency,
        {"accepted_outcomes": 1, "submitted_cards": 2, "reworked_cards": 1,
         "rework_rate": 0.5, "observed_card_hours": 1.5},
        {"c1": {"title": "A card", "accepted": True, "rework_count": 1,
                "manual_steps": "1. Open it."}})
    return {
        "agent": set(joined["agents"][0]),
        "dispatch": set(dispatches[0]),
        "card": set(joined["cards"][0]),
        "summary": set(joined["summary"]),
        "envelope": {"supported", "available", "reason", "outcomes_available",
                     "outcomes_reason", "sessions_truncated", "range_days",
                     "agents", "cards", "summary", "root", "from", "to",
                     "generated_at", "measurements_available", "coverage",
                     "next_offset", "offset", "agent_scope",
                     "agents_truncated", "cards_truncated",
                     "codex_history_partial"},
    }


def _coding_keys(source: str, struct: str) -> set:
    """The wire names one Swift struct's `CodingKeys` declares.

    `case a, b` names a key spelled the same on both sides; `case a = "b"`
    names `b`. Both forms count, because both reach the decoder.
    """
    block = source.split(f"struct {struct}:", 1)
    assert len(block) == 2, f"{struct} is not in this file"
    body = block[1].split("enum CodingKeys", 1)[1].split("}", 1)[0]
    names = set()
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith("case "):
            continue
        for part in line[len("case "):].split(","):
            part = part.strip()
            if "=" in part:
                names.add(part.split("=", 1)[1].strip().strip('"'))
            elif part:
                names.add(part)
    return names


# --- the panel ---------------------------------------------------------------


@pytest.mark.parametrize("struct,section", [
    ("HistoryAgent", "agent"),
    ("HistoryDispatch", "dispatch"),
    ("HistoryOutcomeCard", "card"),
    ("HistoryEffectivenessSummary", "summary"),
])
def test_the_panel_names_no_key_the_daemon_never_sends(payload, struct, section):
    named = _coding_keys(PANEL.read_text(), struct)
    assert named <= payload[section], sorted(named - payload[section])


def test_the_panel_effectiveness_envelope_is_served(payload):
    named = _coding_keys(PANEL.read_text(), "HistoryEffectiveness")
    assert named <= payload["envelope"], sorted(named - payload["envelope"])


# --- the phone ---------------------------------------------------------------


@pytest.mark.parametrize("struct,section", [
    ("AgentReportRow", "agent"),
    ("AgentReportCard", "card"),
    ("AgentReportSummary", "summary"),
])
def test_the_phone_names_no_key_the_daemon_never_sends(payload, struct, section):
    named = _coding_keys(PHONE.read_text(), struct)
    assert named <= payload[section], sorted(named - payload[section])


def test_the_phone_envelope_is_served(payload):
    named = _coding_keys(PHONE.read_text(), "AgentReport")
    assert named <= payload["envelope"], sorted(named - payload["envelope"])


# --- the core both must carry ------------------------------------------------


def test_both_clients_name_the_figures_the_report_exists_for():
    panel = PANEL.read_text()
    phone = PHONE.read_text()
    for key in ("dispatches", "cost_usd", "cache_hit_ratio", "duration_ms",
                "accepted_outcomes", "rework_rate",
                "manual_checks_outstanding"):
        assert key in panel, f"the desk does not name {key}"
        assert key in phone, f"the phone does not name {key}"


# --- the reversal is recorded, not deleted -----------------------------------


def test_history_swift_records_the_reversed_judgment():
    text = PANEL.read_text()
    header = text.split("struct HistoryReport", 1)[0]
    # The old reasoning is quoted rather than deleted…
    assert "curiosities nobody acted on twice" in header
    assert "honest minimum" in header
    # …and recorded as reversed on purpose, with the reason.
    assert re.search(r"reversed", header, re.I)
    assert re.search(r"no longer holds|superseded", header, re.I)
    assert "goal" in header
    # It must not still read as current policy.
    assert "What survives is the honest minimum" not in header


def test_the_panel_decodes_the_sections_it_used_to_withhold():
    named = _coding_keys(PANEL.read_text(), "HistoryReport")
    assert named >= {"by_model", "waiting", "limits", "hourly", "context",
                     "by_agent", "top_dispatches", "effectiveness"}


# --- what each client does with the report's own hedges -----------------------

PANEL_VIEW = REPO / "panel/Sources/BobPanel/HistoryView.swift"
PANEL_FETCH = REPO / "panel/Sources/BobPanel/Fetchers.swift"


def test_the_desk_gates_acceptance_on_whether_it_was_measured():
    """`available` says a report was produced; `outcomes_available` says
    somebody computed acceptance. Gating the acceptance sentence on the
    first is how "0 accepted" appears under a period nobody measured."""
    fold = (REPO / "panel/Sources/BobPanel/LedgerFold.swift").read_text()
    body = fold.split("static func acceptanceSentence", 1)[1]
    body = body.split("\n    static func ", 1)[0]
    assert "outcomesAvailable" in body
    assert "if effectiveness.available" not in body
    assert "not computed" in body


def test_the_desk_can_ask_about_one_project():
    """Acceptance is per project, so the desk needs a way to name one — the
    half of the report that turns spend into value-per-spend is otherwise
    reachable from the phone alone."""
    assert "client.historyRoot" in PANEL_VIEW.read_text()
    panel = (REPO / "panel/Sources/BobPanel/PanelView.swift").read_text()
    assert "ProjectRailRules.follow(selected: chosen" in panel  # the sidebar names it
    fetchers = PANEL_FETCH.read_text()
    assert "func loadHistory(range: String, root: String" in fetchers
    assert "&root=" in fetchers


def test_the_phone_says_when_the_report_was_cut_short():
    """A trimmed list that says nothing reads as a complete one — and a
    complete list that says it was trimmed is the same lie the other way up.

    The offset is shared between `agents` and `cards`; `cards` is routinely
    the long one and this screen never draws it, so the note is keyed on
    whether the **helper list** was reached."""
    phone = PHONE.read_text()
    assert "agents_truncated" in phone
    assert "report.agentsTruncated" in phone
    assert "report.nextOffset != nil" not in phone, (
        "a shared offset does not say the helper list was cut")


def test_the_desk_does_not_draw_the_helper_table():
    """The bug this retires: a machine-wide helper list under a project
    caption. The ledger does not draw that table from either list. The
    decoder still carries `agents`, so an older payload still loads."""
    view = PANEL_VIEW.read_text()
    assert "helperRows" not in view
    assert "agentTable" not in view
    assert "report.byAgent" not in view
    assert "agents" in _coding_keys(PANEL.read_text(), "HistoryEffectiveness")


def test_the_desk_does_not_hide_acceptance_behind_the_helper_table():
    """Acceptance is a sentence of its own. There is no helper table for it
    to be the last row of, and it is still gated on outcomes, not on
    whether a report merely loaded."""
    view = PANEL_VIEW.read_text()
    assert "agentTable" not in view
    assert "helperRows" not in view
    fold = (REPO / "panel/Sources/BobPanel/LedgerFold.swift").read_text()
    assert "outcomesAvailable" in fold
    assert "picture.acceptance" in view or "acceptanceSentence" in fold




def test_the_per_day_card_list_and_its_cost_drill_in_are_gone():
    """History is the insights page (`plans/2026-12-20-history-insights.md`):
    no day panel, no per-card rows, no costliest-cards list, no person switch
    and no run to open under a row. The card window's own timeline stays."""
    sources = "".join(p.read_text() for p in (REPO / "panel/Sources/BobPanel").glob("*.swift"))
    for gone in ("DeskDayPanel", "DeskCardRow", "DeskLeaderboard", "closeHistoryDay",
                 "closeHistoryRun", "DeskPinnedColumn", "DeskChartView", "DeskTilesRow"):
        assert gone not in sources, gone
    view = PANEL_VIEW.read_text()
    assert "personPicker" not in view and "LedgerLens" not in view
    assert "private func dock(" not in view and "opensUnderRow" not in view


def test_the_window_bar_is_the_one_home_of_range_and_assistants():
    """Range and assistants are the window's bar's, the project is the
    sidebar's; the page draws no picker of its own."""
    view = PANEL_VIEW.read_text()
    rail, pane = view.split("struct LedgerPane: View {", 1)
    for gone in ("filterBar", "rangeChip", "providerToggle", "projectPicker", "Menu {",
                 "client.historyRoot = ", "client.historyClaude = "):
        assert gone not in view, gone
    panel = (REPO / "panel/Sources/BobPanel/PanelView.swift").read_text()
    bar = panel.split("private func fillHistoryBar(", 1)[1].split("\n    }\n", 1)[0]
    assert "Insights.ranges.map" in bar and "HistoryAssistants.menu(" in bar
    assert '"history_range_changed"' in bar
    assert "personList" not in view and "Back to the board" not in view
    assert "personPicker" not in view and 'accessibilityLabel("Person")' not in view
    assert "acceptance(folded.spent.acceptance)" in pane
    # The pane fetches nothing: the page wrapper's task alone asks the daemon,
    # for the report and for the insights.
    assert "loadHistory" in rail and "loadInsights" in rail
    assert "loadHistory" not in pane and "loadInsights" not in pane


def test_the_history_page_folds_once_per_report():
    """The folds are cached on everything they read, so neither an SSE frame
    nor a scroll frame re-folds the report."""
    view = PANEL_VIEW.read_text()
    pane = view.split("struct LedgerPane: View {", 1)[1]
    assert "cache.folds(key)" in pane
    folds = pane.split("cache.folds(key) {", 1)[1].split("\n        }\n", 1)[0]
    assert folds.count("LedgerFold.picture(") == 1  # inside the cache
    assert folds.count("HistoryDesk.prepare(") == 1
    fetchers = (REPO / "panel/Sources/BobPanel/Fetchers.swift").read_text()
    assert "historyStamp &+= 1\n            historyLoad = state" in fetchers


def test_the_trend_chart_is_one_equatable_canvas_with_two_lines_and_release_lines():
    views = (REPO / "panel/Sources/BobPanel/HistoryInsightsViews.swift").read_text()
    chart = views.split("struct InsightsChart: View, Equatable {", 1)[1].split("\n}\n", 1)[0]
    assert "Canvas { context, size in" in chart
    assert "Insights.Layout.points(" in chart  # a day without three cards breaks the line
    assert "chart.markers" in chart and "dash: [2, 4]" in chart  # releases, dotted
    assert "chart.spans" in chart  # where a rule fired
    assert "InsightsInk.waiting" in chart and "InsightsInk.working" in chart
    assert ".accessibilityLabel(spoken)" in chart
    assert "InsightsChart(chart: report.chart).equatable()" in views


def test_coral_is_the_waiting_line_and_money_is_never_a_warning():
    desk = (REPO / "panel/Sources/BobPanel/HistoryDesk.swift").read_text()
    assert "amber" not in desk
    views = (REPO / "panel/Sources/BobPanel/HistoryDeskViews.swift").read_text()
    for money in ("DeskBars", "DeskModelMix"):
        body = views.split(f"struct {money}", 1)[1].split("\n}\n", 1)[0]
        assert "Look.warning" not in body and "Look.needsYou" not in body, money
    insights = (REPO / "panel/Sources/BobPanel/HistoryInsightsViews.swift").read_text()
    assert "static let waiting = Look.needsYou" in insights
    assert insights.count("Look.needsYou") == 1  # and nothing else is coral


def test_the_helper_list_is_the_projects_own_under_a_project():
    """The Helpers panel is drawn again, and the retired bug stays retired:
    a machine-wide list is never drawn under a project caption."""
    desk = (REPO / "panel/Sources/BobPanel/HistoryDesk.swift").read_text()
    assert "report.effectiveness.root.isEmpty ? report.byAgent : report.effectiveness.agents" in desk
    assert 'desk.helperScope = scoped ? "every project on this Mac"' in desk
    assert '"this project\'s sessions"' in desk


def test_history_redraws_only_for_what_it_draws():
    """The page folds once per report and filter, observes `HistoryFeed`,
    never the whole client; keeps its view state off `PanelView`; and shows a
    held report at once while it is read again."""
    view = (REPO / "panel/Sources/BobPanel/HistoryView.swift").read_text()
    pane = view.split("struct LedgerPane: View {", 1)[1]
    assert "@ObservedObject var client" not in pane.split("var body", 1)[0]
    assert "@ObservedObject var feed: HistoryFeed" in pane
    assert "@ObservedObject var page: HistoryPageState" in pane
    key = view.split("struct Key: Equatable {", 1)[1].split("}", 1)[0]
    assert "day" not in key and "run" not in key and "query" not in key
    assert "DeskBreakdowns(" in pane and ".equatable()" in pane.split("DeskBreakdowns(", 1)[1][:600]
    assert "client.$insightsLoad" in view  # the feed redraws for the insights too
    panel = (REPO / "panel/Sources/BobPanel/PanelView.swift").read_text()
    assert "@State private var history = HistoryPageState()" in panel
    for gone in ("@State private var historyDay", "@State private var historyRun",
                 "@State private var historyLens", "@State private var historyPerson",
                 "history.run", "history.day", "history.person"):
        assert gone not in panel
    fetchers = (REPO / "panel/Sources/BobPanel/Fetchers.swift").read_text()
    assert "historyHeld.last { $0.key == key }" in fetchers
    assert "historyRefreshing = true" in fetchers
    assert fetchers.count("if case .failed(let why) = state, held != nil {") == 2
    assert "HistoryHold.flags(after:" in fetchers
    history = (REPO / "panel/Sources/BobPanel/HistoryView.swift").read_text()
    assert "HistoryHold.needsFetch(" in history and "stale: client.historyStale" in history
