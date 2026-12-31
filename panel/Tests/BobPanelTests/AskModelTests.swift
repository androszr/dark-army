import XCTest
@testable import BobPanel

final class AskModelTests: XCTestCase {
    private let wires: [InboxWireKind] = [
        .permission, .question, .endedWork, .manualCheck, .waiting, .startAsked,
        .reviewPicks, .mergeTrip, .settingProposed, .decision]

    func testEveryKindIsOneAskWithTheOrderKept() throws {
        let snapshot = try AskFixtures.snapshot()
        let items = wires.enumerated().map {
            AskFixtures.item($0.element, "t\($0.offset)", card: "c\($0.offset)")
        }
        let asks = AskModel.asks(items, in: snapshot)
        XCTAssertEqual(asks.map(\.itemID), items.map(\.id))
        XCTAssertTrue(asks.allSatisfy { !$0.answerableHere })
        XCTAssertEqual(Set(asks.map(\.id)).count, items.count)
    }

    func testAQuestionAndAPermissionAreAnswerable() throws {
        let snapshot = try AskFixtures.snapshot()
        let asks = AskModel.asks([AskFixtures.question, AskFixtures.permission,
                                  AskFixtures.check], in: snapshot)
        XCTAssertEqual(asks[0].id, .question(session: "cipher-1"))
        XCTAssertEqual(asks[0].proof, "q-forecast")
        XCTAssertTrue(asks[0].answerableHere && asks[0].takesWords)
        XCTAssertEqual(asks[0].options.map(\.label).first, "Open-Meteo")
        XCTAssertTrue(asks[0].options[0].recommended)
        XCTAssertEqual(asks[0].place,
                       "pocket-weather · Weather widget for the Home Screen")
        XCTAssertEqual(asks[0].since, 100)
        XCTAssertEqual(asks[1].id, .permission(request: "perm-1"))
        XCTAssertEqual(asks[1].permission?.block, "npm run migrate -- --env staging")
        XCTAssertTrue(asks[1].answerableHere)
        XCTAssertEqual(asks[2].shape, .row)
        // Two asks in the same words are still two, each by its request.
        let twice = try AskFixtures.snapshot { root in
            var all = root["permissions"] as? [[String: Any]] ?? []
            var again = all.first { $0["request_id"] as? String == "perm-1" } ?? [:]
            again["request_id"] = "perm-2"
            all.append(again)
            root["permissions"] = all
        }
        var second = AskFixtures.permission
        second.requestId = "perm-2"
        XCTAssertEqual(AskModel.asks([AskFixtures.permission, second], in: twice).map(\.id),
                       [.permission(request: "perm-1"), .permission(request: "perm-2")])
    }

    private func question(_ edit: @escaping (inout [String: Any]) -> Void) throws -> Ask {
        let snapshot = try AskFixtures.snapshot {
            AskFixtures.editAgent(&$0, "cipher-1", edit)
        }
        return AskModel.asks([AskFixtures.question], in: snapshot)[0]
    }

    func testWhatCannotBeAnsweredHere() throws {
        let noID = try question { row in
            var q = row["question"] as? [String: Any] ?? [:]
            q["id"] = ""
            row["question"] = q
        }
        XCTAssertFalse(noID.answerableHere)
        let locked = try question { $0["can_type"] = false }
        XCTAssertFalse(locked.answerableHere)
        XCTAssertEqual(locked.shape, .readOnly(note: AskModel.cannotType))
        XCTAssertEqual(locked.note, AskModel.cannotType)
        XCTAssertTrue(locked.note.contains("terminal"))
        XCTAssertFalse(locked.note.lowercased().contains("at the mac"), "the reader sits at it")
        let said = try question { $0["can_type"] = false; $0["interaction_note"] = "Use Codex." }
        XCTAssertEqual(said.note, "Use Codex.", "the daemon's own words win")
        let several = try question { row in
            let q = row["question"] as? [String: Any] ?? [:]
            row["questions"] = [q, q]
        }
        XCTAssertFalse(several.answerableHere)
        XCTAssertEqual(several.shape, .openAgent(parts: 2))
        var queued = ChiefAsk(id: "a1", who: "Vex", question: "Ship it?")
        queued.options = [.init(label: "Yes"), .init(label: "No")]
        XCTAssertTrue(AskModel.ask(queue: queued).answerableHere)
        queued.snoozedUntil = 99
        XCTAssertFalse(AskModel.ask(queue: queued).answerableHere)

        func parked(_ picture: Snapshot) -> Ask {
            AskModel.asks([AskFixtures.parkedItem], in: picture)[0]
        }
        let choosing = parked(try AskFixtures.parked())
        XCTAssertEqual(choosing.id, .decision(card: "c-store"))
        XCTAssertTrue(choosing.answerableHere && choosing.takesWords && choosing.more)
        XCTAssertEqual(choosing.proof, AskFixtures.parkedQuestion)
        XCTAssertEqual(choosing.answers, ["Use SQLite", "Use files"])
        XCTAssertEqual(parked(try AskFixtures.parked(choices: false)).shape, .row)
        // The card's own agent is stopped on a permission: that comes first.
        let blocked = parked(try AskFixtures.parked(session: "ledger-1"))
        XCTAssertFalse(blocked.answerableHere)
        XCTAssertEqual(blocked.shape, .row)
    }

    /// One session with both a permission and a question open: the permission
    /// is its ask whatever the question looks like, and can be typed or not.
    /// Beside that, neither a working agent nor one out of reach changes what
    /// may be pressed.
    func testAPermissionGoesFirstAndButtonsFollowReachNotRest() throws {
        func cipher(prompt: Bool = false, working: Bool = false,
                    _ edit: @escaping (inout [String: Any]) -> Void) throws -> Ask? {
            var snapshot = try AskFixtures.snapshot {
                AskFixtures.editAgent(&$0, "cipher-1", edit)
            }
            if prompt {
                var asked = try XCTUnwrap(snapshot.permissions.first)
                asked.sessionId = "cipher-1"
                snapshot.permissions = [asked]
            }
            if working {
                let at = try XCTUnwrap(snapshot.agents.waiting
                    .firstIndex { $0.sessionId == "cipher-1" })
                snapshot.agents.running.append(snapshot.agents.waiting.remove(at: at))
            }
            return AskModel.ask(session: "cipher-1", in: snapshot)
        }
        let plain: (inout [String: Any]) -> Void = { _ in }
        let locked: (inout [String: Any]) -> Void = { $0["can_type"] = false }
        let several: (inout [String: Any]) -> Void = { row in
            let q = row["question"] as? [String: Any] ?? [:]
            row["questions"] = [q, q]
        }
        let many: (inout [String: Any]) -> Void = { row in
            var q = row["question"] as? [String: Any] ?? [:]
            q["multi_select"] = true
            row["question"] = q
        }
        let asked = Ask.Key.permission(request: "perm-1")
        XCTAssertEqual(try cipher(prompt: true, plain)?.id, asked, "over one question")
        XCTAssertEqual(try cipher(prompt: true, locked)?.id, asked, "over one it cannot type into")
        XCTAssertEqual(try cipher(prompt: true, several)?.id, asked, "over several")
        XCTAssertEqual(try cipher(prompt: true, many)?.id, asked, "over several choices")

        XCTAssertEqual(try cipher(working: true, plain)?.answerableHere, true, "still working")
        XCTAssertEqual(try cipher(working: true, several)?.shape, .openAgent(parts: 2),
                       "several, still working")
        XCTAssertEqual(try cipher(working: true, many)?.shape, .openAgent(parts: 1),
                       "several choices, still working")

        func offers(_ channel: Bool) -> (inout [String: Any]) -> Void {
            { $0["question"] = nil; $0["channel"] = channel; $0["reply_options"] = ["Accept", "Iterate"] }
        }
        XCTAssertEqual(try cipher(offers(true))?.options.map(\.label), ["Accept", "Iterate"])
        XCTAssertNil(try cipher(offers(false)), "nothing would carry the answer")
    }

    func testTheChiefAndALeadAreReadBySession() throws {
        let snapshot = try AskFixtures.snapshot {
            $0["mission"] = [
                "available": true, "alive": true, "session_id": "cipher-1",
                "tabs": [["id": "c", "session_id": "ledger-1", "chief": true,
                          "alive": true, "name": "Chief"]],
            ]
        }
        let lead = try XCTUnwrap(AskModel.ask(session: "cipher-1", in: snapshot))
        XCTAssertEqual(lead.id, .question(session: "cipher-1"))
        XCTAssertEqual(lead.who, LeadFacts.name(session: "cipher-1", in: snapshot))
        // The Chief Agent is no Lead, and is read by his session all the same.
        XCTAssertEqual(LeadFacts.name(session: "ledger-1", in: snapshot), "")
        let chief = try XCTUnwrap(AskModel.ask(session: "ledger-1", in: snapshot))
        XCTAssertEqual(chief.session, "ledger-1")
        XCTAssertTrue(chief.answerableHere)
        XCTAssertNil(AskModel.ask(session: "vex-1", in: snapshot))
    }

    func testCurrentFollowsTheQuestion() throws {
        let same = try AskFixtures.snapshot()
        let key = Ask.Key.question(session: "cipher-1")
        XCTAssertEqual(AskModel.current(key, in: same)?.proof, "q-forecast")
        let changed = try AskFixtures.snapshot {
            AskFixtures.editAgent(&$0, "cipher-1") { row in
                var q = row["question"] as? [String: Any] ?? [:]
                q["id"] = "q-next"
                row["question"] = q
            }
        }
        XCTAssertEqual(AskModel.current(key, in: changed)?.proof, "q-next")
        let gone = try AskFixtures.snapshot {
            AskFixtures.editAgent(&$0, "cipher-1") { $0["question"] = nil }
        }
        XCTAssertNil(AskModel.current(key, in: gone))
    }

    func testNamedChoicesOfAnIdleAgentAreAnswerable() throws {
        let snapshot = try AskFixtures.snapshot {
            AskFixtures.editAgent(&$0, "cipher-1") {
                $0["question"] = nil
                $0["reply_options"] = ["Merge it (Recommended)", "Keep the branch"]
            }
        }
        let item = AskFixtures.item(.waiting, "Cipher", session: "cipher-1")
        let ask = AskModel.asks([item], in: snapshot)[0]
        XCTAssertEqual(ask.id, .choices(session: "cipher-1"))
        XCTAssertTrue(ask.answerableHere && ask.isChoices)
        XCTAssertEqual(ask.options.map(\.label), ["Merge it", "Keep the branch"])
    }
}
