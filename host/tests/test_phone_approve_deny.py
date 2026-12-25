# host/tests/test_phone_approve_deny.py
"""Approve and deny on the phone, the widget and the Live Activity (UI audit
Q2, Q3, B3 — `plans/2026-12-06-ui-audit-pass.md`, *B-phone-1*).

Grep-shaped pins over the Swift sources, the pattern every `test_phone_*.py`
follows: the layout rules a person reads off the screen, stated as source.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
WIDGET = ROOT / "ios" / "BobPhoneWidget"


def _read(path: Path) -> str:
    assert path.is_file(), path
    return path.read_text()


# --- Q2: Needs you and Comm permission rows -------------------------------------


def _verdict_pair(text: str) -> str:
    return text.split("HStack(spacing: PermissionVerdictRow.spacing) {")[1].split("\n            }")[0]


def test_the_verdict_pair_is_one_geometry_twelve_points_apart():
    needs = _read(PHONE / "NeedsYouView.swift")
    assert "enum PermissionVerdictRow {\n    static let spacing: CGFloat = 12\n}" in needs
    comm = _read(PHONE / "CommChatView.swift")
    for text in (needs, comm):
        assert text.count("HStack(spacing: PermissionVerdictRow.spacing) {") == 1


def test_deny_is_danger_and_leading_allow_is_primary_and_trailing():
    for name in ("NeedsYouView.swift", "CommChatView.swift"):
        pair = _verdict_pair(_read(PHONE / name))
        deny = pair.index('"deny"')
        allow = pair.index('"allow"')
        assert deny < allow, name
        assert ".buttonStyle(AlarmOutline(variant: .danger))" in pair, name
        assert ".buttonStyle(AlarmOutline(variant: .primary))" in pair, name
        assert "Theme.alarm" not in pair, name


def test_each_label_fills_an_equal_half_so_a_changed_label_moves_nothing():
    for name in ("NeedsYouView.swift", "CommChatView.swift"):
        assert "Text(label).frame(maxWidth: .infinity)" in _read(PHONE / name), name


def test_the_chrome_floor_is_forty_eight_points():
    theme = _read(PHONE / "Theme.swift")
    assert "static let minHeight: CGFloat = SignalTokens.Size.phoneControl" in theme
    assert ".frame(minHeight: AlarmOutline.minHeight)" in theme
    assert "static let phoneControl: CGFloat = 48" in _read(
        PHONE / "SignalTokens.generated.swift")


# --- B2: Allow and Deny fire on the press, held five seconds behind Undo -----


def test_allow_and_deny_hold_five_seconds_and_undo_cancels_unsent():
    """UI audit B2: no "Really allow?" second press on the same spot. The
    press is the verdict; the daemon has no verb that takes it back, so the
    `permission_verdict` waits five seconds client-side and Undo — the other
    half of the same pair, so no width changes — drops it unsent."""
    inbox = _read(PHONE / "Inbox.swift")
    assert 'behavior == "allow" ? "Allowing…" : "Denying…"' in inbox
    assert 'static let undoLabel = "Undo"' in inbox
    for name in ("NeedsYouView.swift", "CommChatView.swift"):
        text = _read(PHONE / name)
        assert "VerdictHold.shared" in text, name
        assert "arm.confirm(.permission" not in text, name
        assert "PhoneInboxVerdict.label(behavior, armed:" not in text, name
        assert "verdicts.hold(requestId: requestId, behavior: behavior) {" in text, name
        assert "verdicts.undo(requestId: requestId)" in text, name
        assert "PhoneInboxVerdict.heldLabel(behavior)" in text, name
        assert ".disabled(inPlay != nil || held == behavior)" in text, name
    # The Lock Screen and widget buttons are App Intents and stay as they were.
    assert "VerdictHold" not in _read(WIDGET / "WriteButtonViews.swift")


def test_the_agent_screen_holds_its_verdict_on_the_same_pair():
    """UI audit B2/Q2 on the agent screen: Allow and Deny are Needs you's
    pair — `VerdictHold`, Deny `.danger` leading, Allow `.primary` trailing,
    equal halves — never an arm whose second press on the same button reads
    "Really allow?". A held verdict is dropped when the ask is answered
    elsewhere."""
    detail = _read(PHONE / "AgentDetailView.swift")
    assert "@ObservedObject private var verdicts = VerdictHold.shared" in detail
    assert detail.count("HStack(spacing: PermissionVerdictRow.spacing) {") == 1
    pair = _verdict_pair(detail)
    assert pair.index('"deny"') < pair.index('"allow"')
    assert ".buttonStyle(AlarmOutline(variant: .danger))" in pair
    assert ".buttonStyle(AlarmOutline(variant: .primary))" in pair
    assert "Theme.alarm" not in pair
    button = detail.split("private func permissionButton(", 1)[1].split("\n    }\n", 1)[0]
    assert "Text(label).frame(maxWidth: .infinity)" in button
    assert "PhoneInboxVerdict.heldLabel(behavior)" in button
    assert "PhoneInboxVerdict.undoLabel" in button
    assert "held == behavior)" in button
    press = detail.split("private func pressPermission(", 1)[1].split("\n    }\n", 1)[0]
    assert "if held != behavior { verdicts.undo(requestId: requestId) }" in press
    assert press.index("verdicts.hold(requestId: requestId, behavior: behavior) {") < press.index(
        "PhoneActions.permissionVerdict")
    assert "arm.permission" not in detail and "arm.confirm(.permission" not in detail
    assert "verdicts.keep(only: ids)" in detail
    # The armed word table is retired everywhere on the phone.
    for path in sorted(PHONE.glob("*.swift")):
        text = path.read_text()
        assert "Really allow?" not in text and "Really deny?" not in text, path.name
        assert "PhoneInboxVerdict.label(" not in text, path.name


def test_the_phone_end_confirms_with_an_inline_pair_away_from_the_arming_spot():
    """UI audit B2: ending Lead Agents cannot be undone, so End arms and
    the confirm is `[Cancel] [End]` on its own line under the header — the
    agent screen's `quietConfirm` — never "Really end?" on the same button."""
    comm = _read(PHONE / "CommView.swift")
    assert "Really end?" not in comm
    controls = comm.split("private func controls(for id: String)", 1)[1].split(
        "private var endConfirm", 1)[0]
    assert "DecryptButton(action: { arm.arm(.missionEnd) }) {" in controls
    assert "Text(CommRules.endVerb)" in controls
    assert ".disabled(armed)" in controls
    assert "end()" not in controls
    confirm = comm.split("private var endConfirm: some View {", 1)[1].split("\n    }\n", 1)[0]
    assert confirm.index("Text(CommRules.endQuestion)") < confirm.index('DecryptButton("Cancel")')
    assert confirm.index('DecryptButton("Cancel")') < confirm.index("DecryptButton(CommRules.endVerb) { end() }")
    assert ".buttonStyle(AlarmOutline(variant: .quiet))" in confirm
    assert ".buttonStyle(AlarmOutline(variant: .danger))" in confirm
    header = comm.split("private func pageHeader(_ id: String)", 1)[1].split(
        "private func pageHeaderLine(", 1)[0]
    assert header.index("pageHeaderLine(id)") < header.index("endConfirm")
    end = comm.split("private func end() {", 1)[1].split("\n    }\n", 1)[0]
    assert "guard arm.confirm(.missionEnd) else { return }" in end
    assert "arm.arm(.missionEnd)" not in end
    rules = _read(PHONE / "CommRules.swift")
    assert 'static let endVerb = "End"' in rules
    assert 'static let endQuestion = "End Lead Agents?"' in rules


def test_dismiss_holds_five_seconds_before_it_is_queued():
    """UI audit B2: the row leaves at
    once, Undo stands five seconds, and the `inbox_ack` is enqueued only
    when the time is up and Undo did not cancel it."""
    needs = _read(PHONE / "NeedsYouView.swift")
    hold = needs.split("    private func dismiss(_ item: PhoneInboxItem) {", 1)[1].split(
        "\n    }\n", 1)[0]
    assert "heldDismisses.insert(item.id)" in hold
    assert hold.index("Task.sleep(") < hold.index("cancelledDismisses.remove(seq)")
    assert hold.index("cancelledDismisses.remove(seq)") < hold.index("sendDismiss(item, fields: fields)")
    assert "PhoneActions.inboxAck" not in hold
    # Stamped at the press, before the hold's sleep.
    assert hold.index("let fields = ackFields(item)") < hold.index("Task.sleep(")
    send = needs.split("    private func sendDismiss(_ item: PhoneInboxItem, fields: [String: String]) {", 1)[1].split(
        "\n    }\n", 1)[0]
    assert "PhoneActions.inboxAck" in send
    assert "cancelledDismisses.insert(offer.seq)" in needs
    assert "if dismissUndo?.itemId == item.id { dismissUndoLine }" in needs


# --- Q3: the Lock Screen card and the medium tile's button row ------------------


def test_the_widget_row_is_full_width_44pt_and_12pt_apart_deny_first():
    row = _read(WIDGET / "WriteButtonViews.swift")
    assert "static let minHeight: CGFloat = 44" in row
    assert "static let spacing: CGFloat = 12" in row
    assert "HStack(spacing: Self.spacing)" in row
    assert ".frame(maxWidth: .infinity, minHeight: Self.minHeight)" in row
    assert "buttons.filter { $0 == .deny } + buttons.filter { $0 != .deny }" in row
    assert "ForEach(ordered," in row


def test_the_lock_screen_card_drops_the_prompt_line_and_leads_a_decision_with_the_ask():
    views = _read(WIDGET / "NeedsYouActivityViews.swift")
    lock = views.split("struct NeedsYouLockScreenView")[1].split("struct IslandCompactLeading")[0]
    assert "WidgetPromptLine" not in lock and "~/fleet" not in lock
    decision = lock.split("if let row = state.buttonRow(stale: stale,")[1].split("} else {")[0]
    # The face, the ask, the card title, then the row; no counts, no figures.
    assert decision.index("NeedsYouWords(") < decision.index("Text(state.work)") \
        < decision.index("\n                row\n")
    assert "workingLine" not in decision and "standingByLine" not in decision
    # The words are one spoken element; the buttons stand outside it, so
    # VoiceOver finds and presses each.
    assert decision.index(".accessibilityElement(children: .ignore)") \
        < decision.index("\n                row\n")
    assert ".accessibilityElement(children: .contain)" in lock


# --- B3: the card says what the ask wants; the medium tile is one hero ----------


def test_the_card_reads_name_wants_to_and_the_spoken_sentence_matches():
    views = _read(WIDGET / "NeedsYouActivityViews.swift")
    words = views.split("struct NeedsYouWords")[1].split("struct NeedsYouClock")[0]
    assert "Text(state.askLine)" in words
    assert "state.kindWord" not in words
    spoken = views.split("enum NeedsYouSpoken")[1]
    assert '+ " " + state.askLine' in spoken
    shared = _read(ROOT / "ios" / "Shared" / "NeedsYouActivity.swift")
    assert 'return "wants to \\(phrase)"' in shared
    assert 'return "wants permission"' in shared


def test_the_medium_tile_is_one_hero_and_one_usage_block():
    views = _read(WIDGET / "WidgetViews.swift")
    medium = views.split("struct MediumFleetView")[1].split("struct LargeFleetView")[0]
    assert "Text(summary.heroLine)" in medium
    assert medium.count("ProviderMeter(bar: bar)") == 1
    assert "WidgetFaceColumn" not in views and "WidgetSlogans" not in views
    assert "NeedsYouAttributes.ContentState(kind: top.kind, toolClass: top.toolClass)" in medium
    summary = _read(ROOT / "ios" / "Shared" / "FleetSummary.swift")
    assert 'case toolClass = "tool_class"' in summary
    assert "name = (try? c.decodeIfPresent(String.self, forKey: .name)) ??" in summary
    client = _read(PHONE / "Client.swift")
    top = client.split("private func widgetTop()")[1].split("\n    }")[0]
    assert "toolClass: subject.toolClass" in top
    assert "subject.nickname.prefix(FleetSummary.maxNameChars)" in top
