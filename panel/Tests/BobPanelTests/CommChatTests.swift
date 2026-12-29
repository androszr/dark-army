import XCTest
@testable import BobPanel

/// Comm's chat (`CommChat`, 5 Dec 2026): the rules the Mac and the phone
/// share byte for byte, and the Mac's switch.
final class CommChatTests: XCTestCase {
    func testTheSwitchIsOnByDefaultAndAFlipShowsTheOtherView() {
        XCTAssertTrue(DaemonClient.Settings().commChat)
        XCTAssertTrue(CommChat.showsChat(preference: true, phone: false))
        XCTAssertFalse(CommChat.showsChat(preference: false, phone: false))
        XCTAssertFalse(CommChat.showsChat(preference: true, phone: false, flipped: true))
        XCTAssertTrue(CommChat.showsChat(preference: false, phone: false, flipped: true))
        XCTAssertTrue(CommChat.showsChat(preference: false, phone: true))
    }

    func testTheSettingsRowSitsUnderHostedTerminal() {
        XCTAssertTrue(SettingsMenuModel.toggleActions.contains(CommChat.preferenceAction))
        let rows = SettingsMenuModel.rows(settings: DaemonClient.Settings(),
                                          context: DaemonClient.PanelContext(),
                                          enrollment: Enrollment(),
                                          recordingShortcut: false)
        guard let group = rows.first(where: { $0.id == "submenu:terminal" }),
              case .submenu(_, let nested) = group.kind else {
            return XCTFail("no Hosted terminal group")
        }
        XCTAssertTrue(nested.contains { $0.id == "toggle:\(CommChat.preferenceAction)" })
    }

    func testAPageDecodesLenientlyAndToleratesAbsentKeys() {
        let page = CommChatPage(json: [
            "available": true, "key": "k1", "next_seq": 3, "total": 3, "more": false,
            "turns": [["seq": 0, "kind": "user", "ts": 1.5, "text": "hi"],
                      ["seq": 1, "kind": "agent"]],
        ])
        XCTAssertTrue(page.available)
        XCTAssertEqual(page.nextSeq, 3)
        XCTAssertEqual(page.turns.map(\.kind), ["user", "agent"])
        XCTAssertEqual(page.turns[1].text, "")
        let empty = CommChatPage(json: [:])
        XCTAssertFalse(empty.available)
        XCTAssertTrue(empty.turns.isEmpty)
    }

    func testThePersonsPastedPicturesRideTheirBubble() {
        let turns = [
            CommChat.Turn(seq: 0, kind: "user", ts: 1, text: "look\n[Image #1]",
                          files: ["/p/a.png"]),
            CommChat.Turn(seq: 1, kind: "user", ts: 2, text: "  ", files: ["/p/b.png"]),
            CommChat.Turn(seq: 2, kind: "user", ts: 3, text: ""),
        ]
        let bubbles = CommChat.chatBubbles(turns)
        XCTAssertEqual(bubbles.map(\.role), [.person, .person])
        XCTAssertEqual(bubbles.map(\.files), [["/p/a.png"], ["/p/b.png"]])
        XCTAssertTrue(CommChat.drawsBubble(kind: "user", text: "", hasFiles: true))
        XCTAssertFalse(CommChat.drawsBubble(kind: "user", text: ""))
    }

    func testOnlyNewAnswersFadeIn() {
        let late = CommChat.Bubble(id: 10, role: .agent, text: "x", ts: 0, lastSeq: 10)
        XCTAssertTrue(CommChat.animates(late, baseline: 4))
        XCTAssertFalse(CommChat.animates(late, baseline: 10))
        XCTAssertFalse(CommChat.animates(late, baseline: -1))
    }

    func testTheSpeakerIsNamedOncePerRun() {
        let b = { (id: Int, role: CommChat.Role) in
            CommChat.Bubble(id: id, role: role, text: "x", ts: 0, lastSeq: id)
        }
        let rows = [b(0, .agent), b(1, .steps), b(2, .agent), b(3, .person),
                    b(4, .steps), b(5, .agent), b(6, .note), b(7, .agent)]
        XCTAssertEqual(rows.indices.filter { CommChat.opensRun(rows, at: $0) }, [0, 4, 7])
        XCTAssertFalse(CommChat.opensRun(rows, at: 99))
    }

    @MainActor
    func testARefusedEchoStaysUntilTheNextSend() {
        let feed = CommChatFeed()
        let first = CommChat.Echo(id: "a", text: "one", sentAt: Date().timeIntervalSince1970)
        feed.addEcho(first, session: "s")
        feed.settleEcho("a", session: "s", refusal: "Lead Agents is off")
        XCTAssertEqual(feed.pending("s").map(\.id), ["a"])
        feed.addEcho(CommChat.Echo(id: "b", text: "two", sentAt: Date().timeIntervalSince1970),
                     session: "s")
        XCTAssertEqual(feed.pending("s").map(\.id), ["b"])
        feed.settleEcho("b", session: "s", refusal: "")
        XCTAssertEqual(feed.pending("s").first?.taken, true)
        // A message that arrived changed is kept past a later send, a refused
        // resend leaves its mark, and "It is fine" takes it away.
        let changed = CommChat.Echo(id: "c", text: "as typed", sentAt: 1, taken: true,
                                    turn: 4, changedSeq: 4, arrived: "typed as")
        feed.addEcho(changed, session: "s")
        feed.addEcho(CommChat.Echo(id: "d", text: "again", sentAt: Date().timeIntervalSince1970),
                     session: "s")
        feed.settleEcho("d", session: "s", refusal: "no")
        XCTAssertEqual(feed.changed("s").map(\.id), ["c"])
        XCTAssertFalse(feed.pending("s").contains { $0.id == "c" })
        feed.keepChanged("c", session: "s")
        XCTAssertTrue(feed.changed("s").isEmpty)
    }

    func testABriefingFoldsWithItsChangeCount() {
        let text = "BRIEFING from Dark Army \u{2014} tell the person what changed.\n\u{FF0B} a\n\u{21A9} b"
        let fold = CommChat.fold(text)
        XCTAssertEqual(fold?.kind, .briefing)
        XCTAssertEqual(fold.map(CommChat.foldLine), "Briefing \u{00B7} 2 changes")
        let tail = "BRIEFING from Dark Army \u{2014} x\n\u{FF0B} a\n\u{2026} and 5 more"
        XCTAssertEqual(CommChat.fold(tail)?.changes, 6)
    }

    func testAPersonsOwnMentionOfABriefingIsNeverFolded() {
        XCTAssertNil(CommChat.fold("please read the BRIEFING from Dark Army above"))
        XCTAssertNil(CommChat.fold("BRIEFING: my notes"))
        XCTAssertNil(CommChat.fold("continue"))
    }

    func testFoldLineWordsForZeroOneAndTwoChanges() {
        XCTAssertEqual(CommChat.foldLine(CommChat.Fold(kind: .briefing, changes: 0)), "Briefing")
        XCTAssertEqual(CommChat.foldLine(CommChat.Fold(kind: .briefing, changes: 1)), "Briefing \u{00B7} 1 change")
        XCTAssertEqual(CommChat.foldLine(CommChat.Fold(kind: .briefing, changes: 2)), "Briefing \u{00B7} 2 changes")
        XCTAssertEqual(CommChat.foldLine(CommChat.Fold(kind: .milestone, changes: 0)), "Card milestone")
    }
}
