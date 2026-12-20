"""The Mac's rail badges, top bar, empty and loading states, centred first
run and Increase Contrast swap (`plans/2026-12-06-ui-audit-pass.md`,
B-mac-1: Q4, Q7, Q9, B5, B7).

Text pins over the Swift sources, `test_inbox_drawing.py`'s shape: the panel
is another language, so reading the files off disk is the cross-language
guard. The inbox's own Q1 pins live in `test_inbox_drawing.py`.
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


# --- Q4: the project rail -----------------------------------------------------


def test_the_rail_badge_is_the_shared_mark_on_a_bar_notch():
    # Superseded Q4's red disc (6 Dec 2026): the rail draws the shared state
    # mark, so the red is `StateMarkView`'s alone and no disc is drawn.
    rail = _code(_read("ProjectRail.swift"))
    tile = _between(rail, "private func projectTile(", "private var missionTile")
    assert "waitingBadge(" in tile
    badge = _between(rail, "private func waitingBadge(", "private var busyMark")
    assert ".foregroundStyle(Theme.text)" in badge
    assert ".background(Capsule().fill(Theme.bar))" in badge
    assert "Color.white" not in tile
    assert "Theme.alarm" not in tile
    assert "Theme.needsYou" not in rail


def test_no_rail_caption_is_below_the_micro_role():
    rail = _code(_read("ProjectRail.swift"))
    assert "static let captionSize: CGFloat = Theme.Text.micro.size" in rail
    assert "Theme.mono(8" not in rail
    # The project caption, Mission Control's and Support Control's.
    assert rail.count("Theme.mono(ProjectRailRules.captionSize)") == 3


def test_every_rail_tile_names_its_project_and_key_on_hover():
    rail = _code(_read("ProjectRail.swift"))
    rule = _between(rail, "static func tooltip(_ tile: Tile) -> String {", "\n    }\n")
    assert 'tile.number.map { "\\(tile.name) — ⌘\\($0)" } ?? tile.name' in rule
    assert ".help(ProjectRailRules.tooltip(tile))" in rail
    for words in ('.help("All projects")', '.help("Mission Control")',
                  '.help("More projects — ⌘P")'):
        assert words in rail, words


def test_the_rail_draws_no_state_mark_of_its_own():
    """Q4 touches ink, size and hover only: the state mark on a tile is
    `plans/2026-12-06-project-tiles-wear-state-mark.md`'s."""
    rail = _code(_read("ProjectRail.swift"))
    assert "StateRule(" not in rail and "StateMark(" not in rail


# --- Q7: the top bar ----------------------------------------------------------


def test_the_bar_prompt_is_the_path_alone():
    bar = _code(_read("SettingsSection.swift"))
    body = _between(bar, "struct BrandBar: View {", "private var statusTally")
    assert 'PromptLine(path: shown.path + "/", size: 12, closes: false,\n' in body
    assert body.count("host: false") == 2
    assert 'Text("$")' not in body
    theme = _code(_read("Theme.swift"))
    prompt = _between(theme, "struct PromptLine: View {", "struct ScanlineOverlay")
    assert "var host: Bool = true" in prompt
    assert "if host {" in prompt
    # The host is still spelled where a caller asks for it.
    assert '"root@darkarmy:"' in prompt


def test_the_view_switch_segments_are_26pt_at_12pt():
    rules = _code(_read("BrandBarRules.swift"))
    assert "static let segmentHeight: CGFloat = 26" in rules
    assert "static let segmentType: CGFloat = 12" in rules
    bar = _code(_read("SettingsSection.swift"))
    segment = _between(bar, "private func segment(", "struct WindowDragArea")
    assert ".font(Theme.mono(BrandBarRules.segmentType))" in segment
    assert ".frame(height: BrandBarRules.segmentHeight)" in segment
    assert ".frame(height: 22)" not in segment
    # The bar itself is tall enough to hold the segment.
    main = _code(_read("main.swift"))
    height = int(re.search(r"static let brandBar: CGFloat = (\d+)", main).group(1))
    assert height - 2 >= 26


def test_the_settings_press_is_28_square():
    bar = _code(_read("SettingsSection.swift"))
    button = _between(bar, "struct SettingsButton: View {", "enum UsageChipText")
    assert "static let hit: CGFloat = 28" in button
    assert ".frame(width: Self.hit, height: Self.hit)" in button
    assert ".frame(width: SettingsButton.hit, height: SettingsButton.hit)" in bar
    assert ".frame(width: 20, height: 18)" not in bar


# --- Q9: one empty state, a mark beside every loading sentence ---------------


def test_one_blankslate_is_drawn_by_inbox_agents_terminals_and_board():
    slate = _code(_read("Blankslate.swift"))
    assert "struct Blankslate<Caption: View>: View {" in slate
    assert "case portrait(String)" in slate and "case symbol(String)" in slate
    assert ".buttonStyle(AlarmOutline(variant: .primary))" in slate
    for name in ("InboxView.swift", "PanelView.swift", "TerminalsPane.swift",
                 "BoardView.swift"):
        assert "Blankslate(" in _code(_read(name)), name


def test_the_empty_states_say_the_plan_s_words():
    slate = _read("Blankslate.swift")
    assert 'static let inboxHeading = "All clear — nobody is waiting"' in slate
    assert 'static let inboxAction = "Open board"' in slate
    assert 'static let boardUnavailableAction = "Open log"' in slate
    board = _code(_read("BoardView.swift"))
    unavailable = _between(board, "private var unavailable: some View {", "private var empty")
    assert "BlankslateCopy.boardUnavailableAction" in unavailable
    assert 'Panel.send(action: "open_log")' in unavailable
    agents = _code(_read("PanelView.swift"))
    empty = _between(agents, "private var empty: some View {", "private var overwatchCaption")
    assert 'Blankslate(mark: .portrait("overwatch")' in empty
    assert "overwatchCaption" in empty
    inbox = _code(_read("PanelView.swift"))
    assert "onOpenBoard: { showBoard() }" in inbox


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
    view = _between(rules, "struct FirstRunChecklistView: View {", "private func marker(")
    assert "var centred = false" in view
    assert "centred ? Theme.Text.body : Theme.Text.meta" in view
    assert "FirstRunChecklist.stepCounter(progress)" in view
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
    band = _between(view, "private var checklistBand: some View {", "\n    }\n")
    assert "onboarding.placement != .none, !checklistCentred" in band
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
