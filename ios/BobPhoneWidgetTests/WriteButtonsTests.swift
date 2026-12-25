import AppIntents
import SwiftUI
import XCTest

/// Buttons without opening the app, the widget's half: which buttons a
/// summary or a card offers, the tolerant decode of the new `request_id` and
/// `top`, the unlock every write intent demands, and the Lock Screen card's
/// height with a button row in it.
///
/// No `import BobPhone`: `Shared/WriteIntents.swift` and the widget's own
/// sources are compiled into this bundle.
@MainActor
final class WriteButtonsTests: XCTestCase {

    func testWhichButtonForWhichCard() {
        typealias B = NeedsYouButtons
        XCTAssertEqual(B.offered(kind: "permission", sessionId: "s1", requestId: "r1"),
                       [.allow, .deny])
        // A relay that predates `request_id`: the card updates, no buttons.
        XCTAssertEqual(B.offered(kind: "permission", sessionId: "s1", requestId: ""), [])
        XCTAssertEqual(B.offered(kind: "question", sessionId: "s1", requestId: ""), [.acknowledge])
        XCTAssertEqual(B.offered(kind: "attention", sessionId: "s1", requestId: "r1"), [.acknowledge])
        XCTAssertEqual(B.offered(kind: "attention", sessionId: "", requestId: ""), [])
        XCTAssertEqual(B.offered(kind: "picks", sessionId: "s1", requestId: ""), [])
        XCTAssertEqual(B.offered(kind: "nonsense", sessionId: "s1", requestId: "r1"), [])
        XCTAssertEqual(B.offered(kind: "permission", sessionId: "s 1", requestId: "r1"), [])
    }

    func testTheCardDecodesAndKeepsTheRequestId() throws {
        let state = try JSONDecoder().decode(
            NeedsYouAttributes.ContentState.self,
            from: Data(#"{"kind":"permission","session_id":"s1","request_id":"r9"}"#.utf8))
        XCTAssertEqual(state.requestId, "r9")
        XCTAssertEqual(state.buttons, [.allow, .deny])
        let again = try JSONDecoder().decode(
            NeedsYouAttributes.ContentState.self, from: JSONEncoder().encode(state))
        XCTAssertEqual(again, state)
        let old = try JSONDecoder().decode(
            NeedsYouAttributes.ContentState.self,
            from: Data(#"{"kind":"permission","session_id":"s1"}"#.utf8))
        XCTAssertEqual(old.requestId, "")
        XCTAssertEqual(old.buttons, [])
        let bad = try JSONDecoder().decode(
            NeedsYouAttributes.ContentState.self,
            from: Data(#"{"kind":"permission","session_id":"s1","request_id":7}"#.utf8))
        XCTAssertEqual(bad.requestId, "")
        let encoded = String(data: try JSONEncoder().encode(old), encoding: .utf8) ?? ""
        XCTAssertFalse(encoded.contains("request_id"), "absent stays absent")
    }

    func testTheSummaryDecodesTheTopItemAndAnOlderNoteHasNone() throws {
        let note = try JSONDecoder().decode(FleetSummary.self, from: Data("""
        {"needsYou":1,"top":{"kind":"permission","session_id":"s1","request_id":"r1"}}
        """.utf8))
        XCTAssertEqual(note.top?.buttons, [.allow, .deny])
        XCTAssertEqual(note.actionTop, note.top)
        let old = try JSONDecoder().decode(FleetSummary.self, from: Data(#"{"needsYou":1}"#.utf8))
        XCTAssertNil(old.top)
        XCTAssertNil(old.actionTop)
        let junk = try JSONDecoder().decode(FleetSummary.self,
                                            from: Data(#"{"needsYou":1,"top":"x"}"#.utf8))
        XCTAssertNil(junk.top)
        // A review run's top item has no button, so it is not a reload term.
        var picks = FleetSummary()
        picks.top = FleetSummary.Top(kind: "picks", sessionId: "s1")
        XCTAssertNil(picks.actionTop)
        // The round trip keeps it.
        var kept = FleetSummary(needsYou: 2)
        kept.top = FleetSummary.Top(kind: "attention", sessionId: "s2")
        XCTAssertEqual(try JSONDecoder().decode(FleetSummary.self,
                                                from: JSONEncoder().encode(kept)).top, kept.top)
    }

    func testEveryWriteIntentDemandsTheUnlock() {
        XCTAssertEqual(AllowAskIntent.authenticationPolicy, .requiresAuthentication)
        XCTAssertEqual(DenyAskIntent.authenticationPolicy, .requiresAuthentication)
        XCTAssertEqual(AcknowledgeAgentIntent.authenticationPolicy, .requiresAuthentication)
    }

    func testTheWriteMapsToTheBannersVerbs() {
        let allow = NeedsYouButtons.write(.allow, sessionId: "s1", requestId: "r1")
        XCTAssertEqual(allow.action, "permission_verdict")
        XCTAssertEqual(allow.fields, ["request_id": "r1", "behavior": "allow"])
        XCTAssertEqual(NeedsYouButtons.write(.deny, sessionId: "s1", requestId: "r1")
                        .fields["behavior"], "deny")
        let ack = NeedsYouButtons.write(.acknowledge, sessionId: "s1", requestId: "")
        XCTAssertEqual(ack.action, "dismiss")
        XCTAssertEqual(ack.fields, ["session_id": "s1"])
    }

    func testTheRowIsDrawnOnlyWhileFresh() {
        let card = NeedsYouAttributes.ContentState(kind: "permission", sessionId: "s1",
                                                   requestId: "r1")
        XCTAssertNotNil(card.buttonRow(stale: false))
        XCTAssertNil(card.buttonRow(stale: true))
        XCTAssertNil(NeedsYouAttributes.ContentState(kind: "picks", sessionId: "s1")
            .buttonRow(stale: false))
        var note = FleetSummary(needsYou: 1)
        note.top = FleetSummary.Top(kind: "attention", sessionId: "s1")
        XCTAssertNotNil(note.buttonRow(stale: false))
        XCTAssertNil(note.buttonRow(stale: true))
        XCTAssertNil(FleetSummary(needsYou: 1).buttonRow(stale: false))
    }

    func testTheRowIsFullWidthDenyFirstAndTallEnoughForAThumb() {
        // UI audit Q3: at least 44pt, at least 12pt apart, Allow trailing.
        XCTAssertGreaterThanOrEqual(NeedsYouButtonRow.minHeight, 44)
        XCTAssertGreaterThanOrEqual(NeedsYouButtonRow.spacing, 12)
        let row = NeedsYouButtonRow(buttons: [.allow, .deny], sessionId: "s1", requestId: "r1")
            .frame(width: 307)
        let size = UIHostingController(rootView: row)
            .sizeThatFits(in: CGSize(width: 307, height: CGFloat.greatestFiniteMagnitude))
        XCTAssertGreaterThanOrEqual(size.height, 44)
        XCTAssertEqual(size.width, 307)
    }

    @available(iOS 18.0, *)
    func testTheControlSaysTheCount() {
        // With nobody waiting the control carries its name and no number.
        XCTAssertEqual(NeedsYouControl.title(0), "Needs you")
        XCTAssertEqual(NeedsYouControl.title(1), "1 needs you")
        XCTAssertEqual(NeedsYouControl.title(12), "12 need you")
    }

    func testTheLockScreenCardWithButtonsFitsTheSystemHeight() {
        let states: [(String, NeedsYouAttributes.ContentState)] = [
            ("permission-buttons", .init(
                nickname: "Nyx", slug: "nyx", kind: "permission",
                work: String(repeating: "Rename the strip ladder and every label ", count: 2)
                    .prefix(80).description,
                since: Date().timeIntervalSince1970 - 4500, sessionId: "s-2",
                requestId: "r-2", working: 12, needsYou: 11, standingBy: 10,
                costUsd: 1234.56, tokensK: 98_765, costUsdHour: 42.1, tokensKHour: 9_999,
                updatedAt: Date().timeIntervalSince1970)),
            ("permission-buttons-connected-tool", .init(
                nickname: "Androll", slug: "androll", kind: "permission",
                work: String(repeating: "Rename the strip ladder and every label ", count: 2)
                    .prefix(80).description,
                since: Date().timeIntervalSince1970 - 4500, sessionId: "s-3",
                requestId: "r-3", toolClass: "mcp", working: 12, needsYou: 11,
                updatedAt: Date().timeIntervalSince1970)),
            ("acknowledge-buttons", .init(
                nickname: "Canon", slug: "canon", kind: "attention",
                work: "Test and fix dark army rename",
                since: Date().timeIntervalSince1970 - 100, sessionId: "s-1",
                working: 2, needsYou: 3, standingBy: 0, costUsd: 7.15, tokensK: 690,
                updatedAt: Date().timeIntervalSince1970)),
        ]
        for (name, state) in states {
            XCTAssertFalse(state.buttons.isEmpty, name)
            for width: CGFloat in [343, 360, 400] {
                let view = NeedsYouLockScreenView(state: state, stale: false)
                    .background(WidgetTheme.bg)
                let size = UIHostingController(rootView: view)
                    .sizeThatFits(in: CGSize(width: width, height: .greatestFiniteMagnitude))
                XCTAssertLessThanOrEqual(size.height, 160, "\(name) at \(width)pt is \(size.height)pt")
            }
        }
    }
}
