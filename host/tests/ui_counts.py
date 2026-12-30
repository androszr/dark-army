# host/tests/ui_counts.py
"""The counts a deliberate screen change has to bump, in one place.

`plans/2026-12-06-retire-swift-text-pins.md`. Several host tests read the
Mac panel's and the phone's Swift as text and hold a number against it — how
many hover hints a file carries, how many loading lines each app draws, how
many caps the phone allows, which keyboard calls happen exactly once. Each
number lives here, once: a change that adds or removes a tooltip, a key route
or a chatter line edits one line of this file, and the test that went red
names the key to edit.

Not a test module: no `test_` prefix, so pytest never collects it. Its own
checks are `test_ui_counts.py`; the rules behind the numbers stay in their
home files (`test_panel_tooltips.py`, `test_agent_chatter.py`,
`test_phone_text_in_full.py`, `test_panel_keyboard_reach.py`,
`test_detail_tabs.py`). Imported as `from tests.ui_counts import …`, never
from `conftest.py`.
"""
from __future__ import annotations

import re
from pathlib import Path

#: Where each `folder` key below lives, relative to the repository root.
FOLDERS = {
    "panel": Path("panel") / "Sources" / "BobPanel",
    "phone": Path("ios") / "BobPhone",
}

#: The panel's `.help(` sites per file (`test_panel_tooltips.py`). A file not
#: named here must carry none. History of the total: 25 since 3 Oct 2026 —
#: the brand bar's Rebuild button names its failure (or that the build is
#: older than the source) in its tooltip. 26 since 5 Dec 2026: Terminals'
#: session tabs are one width, so a cut title is whole on hover. 27 since
#: 6 Dec 2026: each agent-detail tab names its key, ⌥⌘1 / ⌥⌘2
#: (`plans/2026-12-06-remember-detail-tab.md`). 31 since 6 Dec 2026: every
#: project-rail tile names its whole project and its key (`dark-army — ⌘1`),
#: plus ALL, + and Lead Agents (UI audit, Q4). 32 since 6 Dec 2026: the
#: brand bar's fleet-rail button is a glyph alone, and its hover names the verb
#: and its chord, ⌥⌘0 (UI audit, B4). 33 since 6 Dec 2026: the brand bar's
#: ‹ back-to-dashboard arrow is a glyph alone, so its hover says "Back to
#: dashboard" (`plans/2026-12-06-dashboard-live-control.md`). 34 since 6 Dec
#: 2026: the session row's estimated-progress ring is a glyph alone, and its
#: hover gives the estimate's words (`RunEstimate`). 35 the same day: the
#: dashboard's live fleet wears the same ring. 36 the same day: Mission
#: Control's extra terminal tab names its close verb on hover (`CommRail`,
#: `MissionTabRules.closeVerb`). 37 since 7 Dec 2026: the brand bar's Flags
#: button is a glyph alone, so its hover says "Feature flags"
#: (`plans/2026-12-06-feature-flags.md`). 38 since 16 Dec 2026: the card
#: window's Waits on row's Open link says on hover why it is dimmed ("Save or
#: discard your changes first") (`DependencyEditor`). 39 since 17 Dec 2026:
#: the session row's Delete card & close terminal button says on hover what
#: it deletes and closes (`RowBars`). 40 since 20 Dec 2026: the dashboard's
#: what-is-using-this-Mac box names its Expand / Collapse chevron on hover
#: (`DashboardView`). 41 the same day: the right panel's Chief Agent banner
#: says what a press opens (`ChiefBanner`). 39 since 21 Dec 2026: the
#: Mac's inbox list is gone (`InboxView`, two hover helps).
HELP_SITES = {
    # One tooltip per agent in the list beside the Chief Agent: the full
    # words, the project, the provider and the quiet time the tile cuts.
    "AgentsColumn.swift": 1,
    # The row on top of an agent's half cuts a long title; hover has it whole.
    "AgentPaneBar.swift": 1,
    # The answer card's one icon button, "Open this agent".
    "AskCards.swift": 1,
    # A card's title, which its row may cut, whole on hover (27 Dec 2026).
    "BoardCardView.swift": 1,
    # The project line's folders switch: what it changes, in one sentence. A
    # finished card's title, which its line may cut.
    "BoardLines.swift": 2,
    # The queued line's three icon buttons share one builder: the verb and
    # the card's title, spoken the same way. The title itself is the second.
    "BoardQueueRow.swift": 2,
    # The card window (27 Dec 2026): what typing straight into a terminal
    # does and how the answer box widens; what a picker's words mean and why
    # Save waits; the key beside the footer's one verb; a changed file's and a
    # drawing's whole path, which their rows cut; and the Terminal button's key.
    "CardConversation.swift": 2,
    "CardEditMode.swift": 5,
    "CardSessionDoors.swift": 1,
    "CardWindowView.swift": 1,
    "CardWorkTab.swift": 1,
    "PlanDiagram.swift": 1,
    # A chat card's quiet `{}` shows what was received, and the button to the
    # newest message names its key (27 Dec 2026).
    "ChatCardView.swift": 1,
    "ChatNewest.swift": 1,
    "ChiefBanner.swift": 1,
    # One tooltip on the dashboard rows' icon buttons: the action and the
    # card, which an icon cannot say (the person asked for it, 22 Dec 2026).
    "DashboardStack.swift": 1,
    "DashboardView.swift": 1,
    "DependencyEditor.swift": 1,
    # A branch's line in the Deploy group: what it cuts, the hash and the
    # folder (27 Dec 2026).
    "DeployGroupView.swift": 1,
    "ProcessTable.swift": 3,
    # A changed file's path, which its row cuts, and what is staged of it
    # (27 Dec 2026).
    # The second: the whole path of the file on show, whose line is cut too.
    "ProjectGitPane.swift": 2,
    "ProviderSwitch.swift": 2,
    "RowBars.swift": 4,
    "SettingsRows.swift": 4,
    # The slim line over a terminal: its size and title, never drawn (27 Dec 2026).
    "TerminalFrame.swift": 1,
    # A terminal tab's whole name on hover, and its × says which terminal it
    # closes (25 Dec 2026: these two moved from `TerminalsPane` and
    # `CommRail`).
    "TerminalTabView.swift": 2,
    "UsageChip.swift": 1,
    # The top bar's speed-up: a narrow bar cuts its line or its refusal, and
    # the hover text keeps the whole of it (23 Dec 2026).
    # 2026-12-23 the new look's quiet icon buttons say what they do.
    # The "+" among the usage rings says "+ Terminal".
    "LookToolbar.swift": 2,
    # One hover text on a segmented choice: an agent's tab and its key.
    "LookControls.swift": 1,
    # Needs you's Dismiss (an x, which an icon cannot say) and Dismiss all,
    # which says on hover what it hides and what it leaves (card c00a7fec).
    "NeedsYouDismiss.swift": 2,
    # The sidebar's glyph rows name themselves: a place or a project folded
    # to its icon, and the Projects "+".
    "WindowSidebar.swift": 3,
    # A place's menu drawn as its icon alone names itself (30 Dec 2026).
    "WindowToolbar.swift": 1,
}

#: `AgentChatterView(` call sites outside the shared file, per app
#: (`test_agent_chatter.py`, `docs/agent-chatter.md`).
#:
#: panel — 7 (Comm's rail left with its view, 27 Dec 2026), plus the card window's refining caret (3 Oct 2026), plus
#: `LoadingLine`'s caret beside every loading sentence (Q9, 6 Dec 2026). Comm's
#: chat drew Lead Agents thinking under the replies (MissionChatPane,
#: 5 Dec 2026); the cyber composer took it out the same day. +1 the session
#: row's Delete card & close terminal `.closing` caret (RowBars, 17 Dec 2026).
#: -1 History's typed line, which `FetchedPage` replaced (27 Dec 2026).
#:
#: phone — 4 non-action waits (BoardView `.clearingDone`, BrandBar
#: `.connecting`, CatchUpView `.readingHistory` — the same call speaks
#: `.refreshing` during a pull — and `.opening`); 16 concurrent action chatter
#: and pull-to-refresh sites (BoardView `unavailable` and `page(for:)`,
#: PipelineView, NeedsYouView, FleetView, UsageView; BoardView `.starting` /
#: `.refining` / `.deleting`, CardDetailView `.starting` / `.refining` /
#: `.deleting`, AgentDetailView `.closing`, AnswerBox `.sending`, and the Usage
#: report screens); +1 Comm's chat pull-to-refresh (CommChatView, 5 Dec 2026);
#: +1 ConversationScreen's catching-up caret; +1 Comm's helper tab caret
#: (CommView); +1 ConversationScreen's "now doing" line; +1 the History
#: screen's "Checking with the Mac" (HistoryWeekView); +1 the Files screen's
#: pull-to-refresh (ProjectGitView); +1 the project screen's pull-to-refresh
#: (ProjectScreen); +10 the usability pass's pull-to-refresh lines (3 Dec 2026:
#: Comm, Terminals, Rebuild, the card screen, both agent pages, Plans, Scout
#: reports, Knowledge, Checks); +1 the scout report reader's pull-to-refresh
#: (ScoutReportReaderView, 5 Dec 2026). AgentDetailView's `.sending` left with
#: the terminal's one-line send box, and Comm's "thinking" row left with the
#: cyber composer (5 Dec 2026); +1 the Flags screen's 'Checking with the Mac'
#: (FlagsView, 8 Dec 2026); +1 the Scouting ideas list's pull
#: (ScoutingScreen, 16 Dec 2026); -3 ConversationScreen's fetching line,
#: catching-up caret and "now doing" line, which left with the agent chat
#: becoming `CommChatView` (20 Dec 2026).
#: phone 43 to 40 (23 Dec 2026, the redesign's step 3): the Dashboard's
#: typed line, Needs you's and the usage sheet's left with the new pages.
#: phone 34 to 25 (24 Dec 2026, the redesign's step 9): the Library, the
#: project page and its pages, the goals and the ideas load through
#: `FetchedPage`, which draws no typed line.
#: Phone 25 to 22 (25 Dec 2026, step 10a): the Accounts, Rebuild and Flags
#: pages became parts of Your Mac, which draws no typed line.
#: Phone 22 to 21 (26 Dec 2026, step 8b): Checks for you pulls with the
#: system's spinner, as the other redesigned pages do.
#: Then to 18 (27 Dec 2026, step 4b): the agent's pages do the same.
#: Then to 17 (step 10c): History is one redesigned page, no typed line.
#: Panel 9 to 8: an agent's page and the card window joined (27 Dec 2026).
#: Then to 13 (27 Dec 2026, step 4d): Catch up, Recently and both reports
#: draw no typed line.
CHATTER_CALL_SITES = {"panel": 8, "phone": 13}

#: How many `.lineLimit(` caps each phone file may carry
#: (`test_phone_text_in_full.py`, which pairs each with its reason). A file
#: absent from this table must carry none.
PHONE_LINE_LIMIT_CEILING = {
    "LookForm.swift": 1,
    "ChiefAgent.swift": 1,
    "FleetView.swift": 1,
    "Theme.swift": 1,
    "BrandBar.swift": 2,
    "ComposerView.swift": 2,
    "CommView.swift": 1,
    "ChatHeader.swift": 2,
    "AgentFactsView.swift": 1,
    "Markdown.swift": 3,
    "FleetMapScreen.swift": 13,
}

#: The floor of `.fixedSize(horizontal: false, vertical: true)` under each
#: phone file the no-clip sweep touched (`test_phone_text_in_full.py`).
PHONE_FIXED_SIZE_FLOOR = {
    "LookCards.swift": 5,
    "ProfileView.swift": 3,
    "UsageView.swift": 2,
    "ComposerView.swift": 2,
    "AgentFactsView.swift": 5,
    "AgentSheetViews.swift": 5,
}

#: Every `.navigationTitle` argument on the phone, as written
#: (`test_phone_text_in_full.py`); a new screen adds its title here.
PHONE_NAVIGATION_TITLES = {
    '"agents"', '"timing"',
    '"usage"', '"ideas"', '"Checks for you"',
    '"Design system"', '"history"', '"changes"',
    '"magpie"', '"Decide"', '"library"', '"project"', '"goals"', '"comm"', '"map"'}

#: Exactly-n counts over one Swift file: `(folder, file, block_start, needle,
#: n, strip_comments)`. `block_start` scopes the count to the braces-balanced
#: block opening at that text (None: the whole file); `strip_comments` counts
#: over code with `//` and `/* */` comments removed. Each row keeps the scope
#: the assertion it replaced used — changing either changes the number.
EXACT_COUNTS = (
    # The key monitor (`test_panel_keyboard_reach.py`; `docs/panel-window-contract.md`).
    ("panel", "KeyMonitor.swift", None, "TriageKeys.intent(", 1, True),
    # Also `test_detail_tabs.py`'s one chord rung.
    ("panel", "KeyMonitor.swift", None, "TriageKeys.detailChord(", 1, True),
    ("panel", "KeyMonitor.swift", None, "TriageKeys.handsToControl(", 2, True),
    ("panel", "Triage.swift", None, "case toggleKeys", 1, True),
    ("panel", "AgentVerbBars.swift", None, "StopBar(", 1, True),
    ("panel", "AgentVerbBars.swift", None, "DeleteBar(", 1, True),
    # Two notes, one claim: focus gained and focus lost (a block count).
    ("panel", "KeyboardFocus.swift", "struct ClaimsKeyboardFocus: ViewModifier {",
     "FocusedControls.shared.note(", 2, True),
    # The agent detail pane (`test_detail_tabs.py`).
    ("panel", "AgentDetailPane.swift", None, "TerminalPane(", 1, False),
    ("panel", "AgentDetailPane.swift", None, "GeometryReader", 1, True),
    # An agent's words are never capped.
    ("panel", "AgentDetailPane.swift", None, ".lineLimit(", 0, False),
    ("panel", "AgentSummary.swift", None, ".lineLimit(", 0, False),
    ("panel", "AgentCardTab.swift", None, ".lineLimit(", 0, False),
)

HELP = ".help("


def code(text: str) -> str:
    """`text` with its comments removed (`tests/swift_source.code`'s rule)."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def block(text: str, start: str) -> str | None:
    """The braces-balanced block opening at the first `start`, or None."""
    if start not in text:
        return None
    i = text.index(start)
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[i:j + 1]
    return None


def _count(root: Path, entry: tuple) -> int | str:
    """The count `entry` measures under `root`, or why it cannot be counted."""
    folder, name, start, needle, _, strip = entry
    path = root / FOLDERS[folder] / name
    if not path.is_file():
        return f"{FOLDERS[folder] / name} is missing"
    text = path.read_text(encoding="utf-8")
    if strip:
        text = code(text)
    if start is not None:
        scoped = block(text, start)
        if scoped is None:
            return f"no balanced block {start!r} in {name}"
        text = scoped
    return text.count(needle)


def drift(root: Path, entries=EXACT_COUNTS) -> list[str]:
    """One line per count that no longer holds under `root` (a repository
    root, or a copy laid out like one), each naming the table key to edit.

    Always checks `HELP_SITES` over the panel folder, then each of `entries`
    (`EXACT_COUNTS` by default). An empty list means every count holds.
    """
    root = Path(root)
    lines: list[str] = []
    panel = root / FOLDERS["panel"]
    found = {}
    for path in sorted(panel.glob("*.swift")):
        n = path.read_text(encoding="utf-8").count(HELP)
        if n:
            found[path.name] = n
    for name in sorted(set(found) | set(HELP_SITES)):
        have, want = found.get(name, 0), HELP_SITES.get(name, 0)
        if have != want:
            lines.append(f"HELP_SITES[{name!r}]: {FOLDERS['panel'] / name} carries "
                         f"{have} {HELP} site(s), the table says {want}")
    for index, entry in enumerate(entries):
        folder, name, start, needle, want, _ = entry
        have = _count(root, entry)
        if have != want:
            scope = f" in {start!r}" if start is not None else ""
            lines.append(f"EXACT_COUNTS[{index}] ({name}{scope}, {needle!r}): "
                         f"counted {have}, the table says {want}")
    return lines
