"""The phone usability pass of 3 Dec 2026, pinned from the source text.

Six comfort fixes (`plans/2026-12-03-phone-usability-pass.md`): a 44pt floor
on every tappable control, haptics from the central places, pull-to-refresh
and RETRY on the read screens, row actions without opening the row, a search
line on the long lists and an 11pt type floor. The pure rules (`ListSearch`,
`NeedsYouHaptic`, `BoardSearch`'s `#id`) are run by
`ios/BobPhoneTests/ListSearchTests.swift`; this file pins the wiring.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"


def _read(name):
    return (PHONE / name).read_text()


def _code(text):
    return re.sub(r"//[^\n]*", "", text)


def test_no_declared_minimum_under_44_on_a_control():
    # The controls the plan names, each at the floor.
    for name, needle in (("FleetView.swift", ".frame(minHeight: 44)"),
                         ("AgentDetailView.swift", ".frame(minHeight: 44)"),
                         ("TerminalsView.swift", ".frame(minHeight: 44)"),
                         ("PlansView.swift", "minHeight: 44, alignment: .leading"),
                         ("ScoutReportsView.swift", "minHeight: 44, alignment: .leading"),
                         ("ProjectChoice.swift", "minWidth: 44, minHeight: 44")):
        assert needle in _code(_read(name)), name
    board = _code(_read("BoardView.swift"))
    assert board.count("minHeight: 36") == 0
    for path in sorted(PHONE.glob("*.swift")):
        for line in _code(path.read_text()).splitlines():
            for m in re.finditer(r"minHeight: (\d+)", line):
                value = int(m.group(1))
                # Non-interactive floors (a pane, a text well) are allowed;
                # nothing at 30-43, the band the old chips and tabs sat in.
                assert not (30 <= value <= 43), f"{path.name}: {line.strip()}"


def test_haptics_come_from_the_central_places():
    haptics = _read("Haptics.swift")
    for call in ("UIImpactFeedbackGenerator(style: .light)",
                 "UIImpactFeedbackGenerator(style: .medium)",
                 "notificationOccurred(.success)", "notificationOccurred(.error)",
                 "notificationOccurred(.warning)"):
        assert call in haptics
    arm = _read("Arm.swift")
    assert "Haptics.light()" in arm.split("func confirm(")[0]
    assert "Haptics.medium()" in arm.split("func confirm(")[1]
    receipts = _read("Receipts.swift")
    assert "Haptics.success()" in receipts.split("func tapAccepted(")[1].split("func ")[0]
    assert "Haptics.error()" in receipts.split("func refuse(")[1].split("func holdOff(")[0]
    client = _read("Client.swift")
    assert "NeedsYouHaptic.rises(previous: liveNeedsYouCount" in client
    assert "Haptics.warning()" in client
    # One SwiftUI haptic on the Board, and only one (`test_phone_card_hold`).
    assert _read("BoardView.swift").count(".sensoryFeedback(") == 1
    # No other screen draws a haptic of its own.
    for path in PHONE.glob("*.swift"):
        if path.name in ("Haptics.swift", "BoardView.swift"):
            continue
        assert "UIImpactFeedbackGenerator" not in path.read_text(), path.name
        assert "UINotificationFeedbackGenerator" not in path.read_text(), path.name


def test_every_read_screen_pulls_and_every_failure_sentence_retries():
    for name in ("CommView", "TerminalsView", "ReviewView", "ReviewRunView",
                 "ManualChecksView", "PlansView", "ScoutReportsView", "KnowledgeView",
                 "RebuildView", "CardDetailView", "AgentDetailView", "ProjectScreen"):
        assert ".refreshable {" in _read(name + ".swift"), name
    for name in ("PlansView", "ScoutReportsView", "KnowledgeView",
                 "ManualChecksView", "ProjectScreen"):
        assert "RetryButton" in _read(name + ".swift"), name
    # The project screen's pull reloads the whole screen, not the worktrees alone.
    project = _read("ProjectScreen.swift")
    pull = project.split(".refreshable {")[1].split("}")[0]
    assert "client.refreshNow()" in pull and "loadWorktrees()" in pull


def test_row_actions_reuse_needs_yous_verbs_and_stay_two_press():
    tools = _read("ListTools.swift")
    assert "InboxAgentVerb.offered(" in tools and "for: agent" in tools
    assert "client.enqueue(" in tools
    assert "allowsFullSwipe: false" in tools
    # A menu item only sets `pending`; the dialog's button is the send.
    assert tools.count("press(verb)") == 2
    assert "pending = verb" in tools
    fleet = _read("FleetView.swift")
    assert fleet.count(".agentRowActions(") == 2
    needs = _read("NeedsYouView.swift")
    assert ".contextMenu {" in needs
    assert "closing = item" in needs.split(".contextMenu {")[1]
    assert ".contextMenu {" in _read("WorktreesView.swift")
    assert ".contextMenu" not in _read("BoardView.swift")
    assert "TerminalRowMenu" in _read("TerminalsView.swift")


def test_search_is_on_the_five_lists_and_says_when_nothing_matches():
    for name, token in (("FleetView.swift", "Search the fleet"),
                        ("NeedsYouView.swift", "Search Needs you"),
                        ("TerminalsView.swift", "Search the terminals"),
                        ("WorktreesView.swift", "Search the worktrees"),
                        ("ReviewView.swift", "Search the review runs")):
        text = _read(name)
        assert "ListSearchLine(" in text and token in text, name
        assert "ListSearch.noMatchLine(" in text, name
    search = _read("BoardSearch.swift")
    assert 'hasPrefix("#")' in search and "hasPrefix(prefix.lowercased())" in search
    assert "id: $0.id" in _read("BoardView.swift")


def test_the_type_floor_is_a_floor_on_the_base_size_and_no_ceiling():
    theme = _code(_read("Theme.swift"))
    assert "static let typeFloor: CGFloat = 11" in theme
    assert theme.count("let size = max(size, typeFloor)") == 2
    assert "min(" not in theme.split("static func mono(")[1].split("\n}")[0]


def test_a_failed_forced_card_read_keeps_the_full_read():
    card = _read("CardDetailView.swift")
    body = card.split("private func loadFull(")[1].split("// MARK: - Correcting")[0]
    assert "if answer != nil || !force { cardFull = answer }" in body


def test_needs_you_search_never_widens_dismiss_all_and_clears_on_leaving():
    needs = _read("NeedsYouView.swift")
    row = needs.split("private var dismissAllRow")[1].split("private func dismissAll")[0]
    assert "!ListSearch.isSearching(query)" in row
    assert "more hidden by the search" in needs
    assert ".onDisappear { query = \"\" }" in needs
    # One tap for the whole Dismiss all, not one per row.
    batch = needs.split("private func dismissAll")[1].split("private func ")[0]
    assert batch.count("Haptics.success()") == 1


def test_receipt_taps_only_on_a_real_first_press():
    receipts = _read("Receipts.swift")
    assert "func tapAccepted()" in receipts
    assert "func tapRefusal(" in receipts
    client = _read("Client.swift")
    post = client.split("func post(action:")[1].split("func enqueue(")[0]
    assert "let tap = firstPress && action != PhoneActions.terminalInput" in post
    assert post.count("if tap { receipts.tapAccepted() }") == 2
    assert post.count("receipts.tapRefusal(") == 3
    assert "AwayKeys.slowDown" in post.split("let tap")[1]


def test_the_needs_you_baseline_resets_with_the_client():
    client = _read("Client.swift")
    stop = client.split("    func stop() {")[1].split("\n    }\n")[0]
    assert "liveNeedsYouCount = nil" in stop
    forget = client.split("func forgetPairedState() {")[1].split("\n    }\n")[0]
    assert "liveNeedsYouCount = nil" in forget


def test_board_search_id_query_falls_back_and_takes_the_card_word():
    search = _read("BoardSearch.swift")
    assert '.hasPrefix("card ")' in search
    assert "isHexDigit" in search
    assert "return title.localizedStandardContains(n)" in search
