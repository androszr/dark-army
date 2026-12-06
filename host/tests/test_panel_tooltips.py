"""The panel's tooltip allowlist: twenty-seven keepers, named files, spoken replacements.

Text pins in `test_inbox_surface.py`'s shape: the panel is another language,
so the only cross-language guard available is to read the Swift off disk.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"

EXPECTED = {
    "AgentDetailPane.swift": 1,
    "BoardCardView.swift": 3,
    "DraftsSheet.swift": 2,
    "BoardProjectControls.swift": 2,
    "InboxView.swift": 2,
    "ProcessTable.swift": 4,
    "DashboardView.swift": 1,
    "ProjectRail.swift": 4,
    "ProviderSwitch.swift": 2,
    "RowBars.swift": 3,
    "SettingsRows.swift": 4,
    "SettingsSection.swift": 5,
    "SettingsSidebar.swift": 1,
    "TerminalsPane.swift": 1,
}

HELP = ".help("


def _read(name):
    return (PANEL / name).read_text()


def _help_counts():
    counts = {}
    for path in sorted(PANEL.glob("*.swift")):
        n = path.read_text().count(HELP)
        if n:
            counts[path.name] = n
    return counts


def test_tooltip_allowlist_is_exactly_the_named_survivors():
    counts = _help_counts()
    # 25 since 3 Oct 2026: the brand bar's Rebuild button names its failure
    # (or that the build is older than the source) in its tooltip. 26 since
    # 5 Dec 2026: Terminals' session tabs are one width, so a cut title is
    # whole on hover. 27 since 6 Dec 2026: each agent-detail tab names its
    # key, ⌥⌘1 / ⌥⌘2 (`plans/2026-12-06-remember-detail-tab.md`). 31 since
    # 6 Dec 2026: every project-rail tile names its whole project and its
    # key (`dark-army — ⌘1`), plus ALL, + and Mission Control (UI audit, Q4).
    # 32 since 6 Dec 2026: the brand bar's fleet-rail button is a glyph
    # alone, and its hover names the verb and its chord, ⌥⌘0 (UI audit, B4).
    # 33 since 6 Dec 2026: the brand bar's ‹ back-to-dashboard arrow is a
    # glyph alone, so its hover says "Back to dashboard"
    # (`plans/2026-12-06-dashboard-live-control.md`).
    # 34 since 6 Dec 2026: the session row's estimated-progress ring is a
    # glyph alone, and its hover gives the estimate's words (`RunEstimate`).
    # 35 the same day: the dashboard's live fleet wears the same ring.
    assert sum(EXPECTED.values()) == 35
    assert sum(counts.values()) == 35, (
        f"whole-tree {HELP} count is {sum(counts.values())}, not 35: {counts}"
    )
    assert counts == EXPECTED, (
        f"{HELP} sites drifted from the allowlist.\n"
        f"expected {EXPECTED}\n"
        f"got      {counts}"
    )


def test_every_file_outside_the_allowlist_has_zero_tooltips():
    for path in sorted(PANEL.glob("*.swift")):
        if path.name in EXPECTED:
            continue
        n = path.read_text().count(HELP)
        assert n == 0, f"{path.name} has {n} {HELP} sites; it is not on the allowlist"


def test_each_keeper_still_carries_its_text():
    row_bars = _read("RowBars.swift")
    # Low priority still presses twice; Close terminal confirms with the
    # inline pair (UI audit B2), so its tooltip says it asks once more.
    assert row_bars.count("Press twice to confirm.") == 1
    assert row_bars.count("Asks once more first.") == 1
    assert "sendHelp(replyVia:" in row_bars

    provider = _read("ProviderSwitch.swift")
    assert "helpText(entry.provider)" in provider
    assert "Leave the assistant unchosen" in provider

    card = _read("BoardCardView.swift")
    assert "toolChipLabel" in card
    assert "names one it no longer offers" in card
    assert "on a terminal Dark Army itself opens" in card

    # The settings window's five moved with its rows on 26 Sep 2026: the row
    # shell, a segment, a models pop-up and a fact (`SettingsRows.swift`),
    # and the kill switch in the sidebar's foot (`SettingsSidebar.swift`).
    settings_rows = _read("SettingsRows.swift")
    assert ".help(tooltip)" in settings_rows
    assert ".help(entry.row.tooltip)" in settings_rows
    assert ".help(row.tooltip)" in settings_rows
    assert ".help(row.tooltip)" in _read("SettingsSidebar.swift")
    assert HELP not in _read("SettingsView.swift")

    settings_section = _read("SettingsSection.swift")
    assert "helpText" in settings_section
    assert "client.context.build" in settings_section

    controls = _read("BoardProjectControls.swift")
    assert "How many agents may work at once in this project" in controls
    assert "Start every planned card in this project" in controls

    process = _read("ProcessTable.swift")
    assert "before sending" in process
    assert ".help(agent.areaLine)" in process
    assert 'if !agent.areaLine.isEmpty { text += ", " + agent.areaLine }' in process
    assert '.help(RunEstimate.line(estimate) ?? "")' in process
    # The CMD cell cuts a long title to two lines; the hover gives it whole
    # (25 Sep 2026).
    assert '.help(lines.top.isEmpty ? lines.title : "\\(lines.top) · \\(lines.title)")' in process

    drafts = _read("DraftsSheet.swift")
    assert "Throw away every draft here, and the files they " in drafts
    assert "Throw this draft away, and the files attached to it." in drafts

    # The detail's tab cells: the tab's word and its key, from the key
    # monitor's own chord list (`DetailTabBar.tooltip`).
    detail = _read("AgentDetailPane.swift")
    assert ".help(Self.tooltip(item))" in detail
    assert "TriageKeys.detailChords" in detail

    inbox = _read("InboxView.swift")
    assert "Hide every entry here until it changes. " in inbox
    # The row's Dismiss is a quiet × (Q1): the hover names it, the hint
    # keeps the sentence for VoiceOver.
    assert '.help("Dismiss")' in inbox
    assert "Hides this until it changes. Nothing is answered, moved or closed." in inbox

    rail = _read("ProjectRail.swift")
    assert ".help(ProjectRailRules.tooltip(tile))" in rail
    assert '"\\(tile.name) — ⌘\\($0)"' in rail


def test_icon_only_controls_keep_a_spoken_label():
    panel_view = _read("PanelView.swift")
    assert 'accessibilityLabel("Clear the filter")' in panel_view

    settings = _read("SettingsRows.swift")
    assert 'accessibilityLabel("Clear the search")' in settings

    card = _read("BoardCardView.swift")
    assert "accessibilityLabel(CrewBand.caption(" in card
    assert "accessibilityLabel(help)" in card

    # The History tiles moved with the rebuild (5 Dec 2026): their words are
    # `HistoryDesk`'s and their drawing `HistoryDeskViews`'s. "On the cards"
    # (a run-on time figure that read as a bare dash) is retired; the cards
    # lens is the "Cards worked" tile. Every tile still speaks one sentence.
    history = _read("HistoryView.swift")
    desk = _read("HistoryDesk.swift")
    views = _read("HistoryDeskViews.swift")
    for label in ('"Token cost"', '"Tokens out"', '"Cards worked"', '"Waiting on you"'):
        assert label in desk, label
    assert '"On the cards"' not in desk + views + history
    assert r'.accessibilityLabel("\(tile.label), \(tile.value), \(tile.sub)")' in views
    assert 'accessibilityLabel("Person")' in history
    assert r'accessibilityLabel("Copy `\(command)`")' in views
    assert HELP not in history
    assert HELP not in views
