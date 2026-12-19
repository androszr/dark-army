"""How the inbox is *drawn*, pinned in `test_inbox_surface.py`'s shape.

Text pins over `InboxView.swift`: the panel is another language, so reading
the file off disk is the only cross-language guard there is. Every judgment
still lives in `Inbox.swift`, which this file never opens.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VIEW = (ROOT / "panel/Sources/BobPanel/InboxView.swift").read_text()


def test_the_link_idiom_is_gone_from_this_file():
    assert "buttonStyle(.link)" not in VIEW


def test_no_small_control_size():
    assert "controlSize(.small)" not in VIEW


def test_the_two_drawn_buttons_use_the_shared_style():
    """Q1 (6 Dec 2026): the entry's `.primary` verb and `Dismiss all`
    (`.quiet`, `.danger` once armed) are `AlarmOutline`; the row's Dismiss
    is a quiet × drawn with the shared hover fill, not a third outline."""
    assert VIEW.count("AlarmOutline(") == 2
    assert "AlarmOutline(variant: .primary, size: InboxLayout.actionSize)" in VIEW
    assert "AlarmOutline(variant: InboxLayout.dismissAllVariant(armed: dismissAllArmed)" in VIEW
    assert "armed ? .danger : .quiet" in VIEW
    assert 'Image(systemName: "xmark")' in VIEW
    assert '.help("Dismiss")' in VIEW


def test_a_rule_exists_and_decoration_is_hidden_from_voiceover():
    assert "Theme.rule" in VIEW
    assert VIEW.count("accessibilityHidden(true)") >= 2


def test_bobs_line_is_drawn_only_where_bob_spoke():
    # Pinned by the exact expression: `Theme.dim` still inks nothing here,
    # so its mere absence would be the wrong assertion.
    assert "if !line.isEmpty {" in VIEW
    assert "refusal(item).isEmpty ? Theme.phosphor" in VIEW
    assert "nextAction" not in VIEW


def test_the_row_is_the_press_and_its_verb_does_the_same():
    """The whole row is the press; Q1 draws that press once more as a
    `.primary` button named by kind, which calls the very same `onOpen` —
    never a second route, and the title is still not a button."""
    assert "contentShape(Rectangle())" in VIEW
    assert "Button { onOpen(item) } label:" not in VIEW
    assert "Button(InboxLayout.verb(for: item.wire)) { onOpen(item) }" in VIEW
    verbs = VIEW[VIEW.index("static func verb(for wire: InboxWireKind)"):]
    verbs = verbs[:verbs.index("\n    }\n")]
    assert 'case .permission, .question, .startAsked: return "Answer"' in verbs
    assert 'case .endedWork, .reviewPicks: return "Review"' in verbs
    assert 'case .manualCheck: return "Check"' in verbs
    assert 'case .waiting: return "Open"' in verbs


def test_rows_light_under_the_pointer_and_the_empty_inbox_is_a_blankslate():
    entry = VIEW[VIEW.index("private func entry(_ item: InboxItem"):]
    entry = entry[:entry.index(".buttonStyle(.plain)")]
    assert ".quietHover()" in entry
    assert "Blankslate(" in VIEW
    assert "BlankslateCopy.inboxHeading" in VIEW
    assert "BlankslateCopy.inboxAction" in VIEW
    assert "Nothing is waiting on you." not in VIEW


def test_the_inbox_routes_and_does_not_answer():
    """One verb on a row (Dismiss), one above the list (Dismiss all), and
    neither answers, moves, closes or deletes: every board verb left with
    the buttons that carried it."""
    for gone in ("markDone", "sendBack", "markChecked", "markReviewed",
                 "boardUpdate", "boardReset", "boardManualClear", "boardReview",
                 "doneArmed", "Acknowledge", "Clear all", "Inbox.clearable",
                 "blockingCount", "acknowledgeAlert", "accessAlertAck"):
        assert gone not in VIEW, gone
    assert VIEW.count("client.inboxAck(") == 1
    assert '"Dismiss"' in VIEW
    assert '"Dismiss all"' in VIEW
    assert "onChange(of: dismissable.count)" in VIEW
    assert "item.wire.dismissable" in VIEW
    assert "client.snapshot.inbox.available" in VIEW
    assert "write(refusalSlot(item))" in VIEW


def test_one_number_and_a_heading_only_where_there_are_two_projects():
    assert '"\\(items.count) WAITING ON YOU"' in VIEW
    assert "BLOCKING" not in VIEW
    assert "if groups.count > 1 { heading(group) }" in VIEW


def test_the_rail_measures_nothing():
    assert "GeometryReader" not in VIEW


def test_the_band_the_inbox_replaced_is_not_named_here():
    assert "NeedsYouCardsBand" not in VIEW


def test_a_waiting_decision_reads_answer_on_its_own_line():
    """The decision's verb is its own `case` line, so the three-wire
    "Answer" pin above stays byte-for-byte."""
    verbs = VIEW[VIEW.index("static func verb(for wire: InboxWireKind)"):]
    verbs = verbs[:verbs.index("\n    }\n")]
    assert 'case .decision: return "Answer"' in verbs
