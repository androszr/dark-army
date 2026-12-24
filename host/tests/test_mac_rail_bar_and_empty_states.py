"""The Mac's sidebar rows, empty and loading states, centred first
run and Increase Contrast swap (`plans/2026-12-06-ui-audit-pass.md`,
B-mac-1: Q4, Q7, Q9, B5, B7).

Text pins over the Swift sources: the panel is another language, so reading
the files off disk is the cross-language guard. The Mac's inbox list is gone
(`test_chief_column_no_needs_you.py`).
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"


def _read(name: str) -> str:
    path = PANEL / name
    assert path.is_file(), f"missing file: {path}"
    return path.read_text(encoding="utf-8")


def _code(text: str) -> str:
    """`text` without its comments, so a pin judges code and not prose."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def _between(text: str, start: str, end: str) -> str:
    assert start in text, start
    tail = text[text.index(start):]
    assert end in tail, end
    return tail[:tail.index(end)]


# --- the sidebar -----------------------------------------------------


def test_every_sidebar_row_names_its_place_and_key_on_hover():
    side = _code(_read("WindowSidebar.swift"))
    assert 'hover: key.isEmpty ? tile.name : "\\(tile.name) — \\(key)"' in side
    assert 'hover: "\\(target.title) — \\(glyph)"' in side
    assert '.help("More projects — \\(WindowCommands.glyph(.pickProject))")' in side


def test_the_rail_draws_no_state_mark_of_its_own():
    """Q4 touches ink, size and hover only: the state mark on a tile is
    `plans/2026-12-06-project-tiles-wear-state-mark.md`'s."""
    rail = _code(_read("ProjectRail.swift"))
    assert "StateRule(" not in rail and "StateMark(" not in rail


# --- Q9: one empty state, a mark beside every loading sentence ---------------


def test_one_blankslate_is_drawn_by_terminals_and_board():
    slate = _code(_read("Blankslate.swift"))
    assert "struct Blankslate<Caption: View>: View {" in slate
    assert "case portrait(String)" in slate and "case symbol(String)" in slate
    assert ".buttonStyle(AlarmOutline(variant: .primary))" in slate
    for name in ("TerminalsPane.swift", "BoardView.swift"):
        assert "Blankslate(" in _code(_read(name)), name


def test_the_empty_states_say_the_plan_s_words():
    slate = _read("Blankslate.swift")
    assert 'static let boardUnavailableAction = "Open log"' in slate
    board = _code(_read("BoardView.swift"))
    unavailable = _between(board, "private var unavailable: some View {", "private var empty")
    assert "BlankslateCopy.boardUnavailableAction" in unavailable
    assert 'Panel.send(action: "open_log")' in unavailable


def test_every_loading_sentence_wears_the_mark_and_nothing_spins():
    """The plan's small spinner, drawn as the house caret: `ProgressView`
    stays at zero (`test_agent_chatter.py`, `docs/agent-chatter.md`)."""
    slate = _code(_read("Blankslate.swift"))
    line = _between(slate, "struct LoadingLine: View {", "enum BlankslateCopy")
    assert "AgentChatterView(.caret, wait: .opening, seed: text," in line
    assert ".id(text)" in line
    for name, words in (
        ("PageColumnHeader.swift", "LoadingLine(text: PageFreshness.words("),
        ("KnowledgeView.swift", 'LoadingLine(text: "loading…"'),
        ("ManualChecksView.swift", 'LoadingLine(text: "loading…"'),
        ("ProjectGitPane.swift", 'LoadingLine(text: "Reading the project\'s git…"'),
        ("ProjectGitPane.swift", 'LoadingLine(text: "Reading the diff…"'),
        ("ScoutReportsPane.swift", 'LoadingLine(text: "fetching…"'),
        ("ScoutReportsPane.swift", 'if emptyLine.hasSuffix("…") {'),
        ("AccessLogWindow.swift", 'LoadingLine(text: "Loading…"'),
        ("BoardView.swift", 'LoadingLine(text: "Reading the \\(doneCount) finished items…"'),
        ("BoardCardSheet.swift", 'LoadingLine(text: "Reading the branch…"'),
        ("BoardCardSheet.swift", 'LoadingLine(text: "Dark Army is fetching what it wrote down…"'),
        ("BoardCardSheet.swift", "LoadingLine(text: line, font: .system(size: 12), color: Theme.muted)"),
    ):
        assert words in _code(_read(name)), (name, words)
    # The card sheet's two file reads, and its run record while it loads
    # (`SessionRecordFormat.absenceLine`'s "Loading this run's record…").
    sheet = _code(_read("BoardCardSheet.swift"))
    assert sheet.count('LoadingLine(text: "Reading that file…"') == 2
    assert 'Text("Reading the branch…")' not in sheet
    assert 'Text("Reading that file…")' not in sheet
    assert "if runReport == nil && !runFetchFailed {" in sheet
    for path in sorted(PANEL.glob("*.swift")):
        assert "ProgressView" not in path.read_text(encoding="utf-8"), path.name


# --- B5: the first run, centred ----------------------------------------------


def test_the_checklist_is_centred_while_nothing_of_yours_is_enrolled():
    rules = _code(_read("FirstRunChecklist.swift"))
    centred = _between(rules, "static func centred(placement: Placement, enrollment: Enrollment)",
                       "\n    }\n")
    assert "placement == .checklist && candidates(enrollment: enrollment).isEmpty" in centred
    assert "static let centredWidth: CGFloat = 520" in rules
    counter = _between(rules, "static func stepCounter(_ progress: Progress) -> String {", "\n    }\n")
    assert '"Step \\(current.id + 1) of \\(progress.steps.count)"' in counter
    assert '"Step \\(index + 1) of \\(steps.count)"' in rules
    view = _between(rules, "struct FirstRunChecklistView: View {", "private func marker(")
    assert "var centred = false" in view
    assert "centred ? Theme.Text.body : Theme.Text.meta" in view
    assert "FirstRunChecklist.welcomeCounter(welcome)" in view
    assert "AlarmOutline(variant: .primary," in view
    assert '"Enrol a folder…"' in view


def test_the_wide_pane_draws_it_and_holds_the_board_back():
    view = _code(_read("PanelView.swift"))
    wide = _between(view, "private var widePane: some View {", "private var terminalEntries")
    assert "if checklistCentred, case .board = workspacePane {" in wide
    assert "checklistView(centred: true)" in wide
    assert ".frame(maxWidth: FirstRunChecklist.centredWidth)" in wide
    covered = _between(view, "private var boardCovered: Bool {", "\n    }\n")
    assert "if checklistCentred { return true }" in covered
    assert "FirstRunChecklist.centred(placement: onboarding.placement," in view


# --- B7: Increase Contrast ----------------------------------------------------


def test_increase_contrast_swaps_line_for_control_and_muted_for_text():
    theme = _code(_read("Theme.swift"))
    assert "static let muted = SignalTokens.muted.increasedContrast(SignalTokens.text)" in theme
    assert "static let line = SignalTokens.line.increasedContrast(SignalTokens.control)" in theme
    swap = _between(theme, "func increasedContrast(_ increased: Color) -> Color {", "\n    }\n}")
    assert ".accessibilityHighContrastDarkAqua" in swap
    assert "return high" in swap and "return base" in swap
    # The aliases follow their roles rather than reading the raw tokens.
    assert "static let dim = muted" in theme
    assert "static let hair = line" in theme and "static let rule = line" in theme
