import XCTest
@testable import BobPanel

/// The rules copied from the iPhone, run on the Mac: which ask leads, how one
/// is answered and the words.
final class AskRulesTests: XCTestCase {
    private func entry(_ id: String, since: Double,
                       wire: InboxWireKind = .question) -> PhoneInboxItem {
        PhoneInboxItem(wire: wire, id: id, requestId: "r", since: since)
    }

    func testTheLongestWaitingAnswerableAskLeads() {
        let items = [entry("late", since: 200), entry("early", since: 100),
                     entry("undated", since: 0)]
        XCTAssertEqual(AskRules.lead(items) { _ in .pickOne }?.id, "early")
        XCTAssertEqual(AskRules.lead([items[2], items[0]]) { _ in .pickOne }?.id, "late")
        XCTAssertEqual(AskRules.lead([entry("b", since: 5), entry("a", since: 5)]) { _ in
            .permission }?.id, "a")
        XCTAssertNil(AskRules.lead(items) { _ in .row })
        XCTAssertEqual(AskRules.lead(items) { $0.id == "late" ? .pickOne : .row }?.id, "late")
    }

    private func question(_ options: [String] = ["One", "Two"], multi: Bool = false)
        -> AgentQuestion {
        var question = AgentQuestion()
        question.text = "Which?"
        question.options = options
        question.multiSelect = multi
        return question
    }

    func testEveryShape() {
        let asked = entry("q", since: 0)
        XCTAssertEqual(AskRules.shape(asked, question: question(), parts: 1, canType: true),
                       .pickOne)
        XCTAssertEqual(AskRules.shape(asked, question: question(), parts: 3, canType: true),
                       .openAgent(parts: 3))
        XCTAssertEqual(AskRules.shape(asked, question: question(multi: true), parts: 1,
                                      canType: true), .openAgent(parts: 1))
        XCTAssertEqual(AskRules.shape(asked, question: question(), parts: 1, canType: false,
                                      note: "Locked."), .readOnly(note: "Locked."))
        XCTAssertEqual(AskRules.shape(asked, question: question([]), parts: 1, canType: true),
                       .row)
        var permission = entry("p", since: 0, wire: .permission)
        XCTAssertEqual(AskRules.shape(permission, question: nil, parts: 0, canType: false),
                       .permission)
        permission.answerable = false
        permission.answerNote = "No."
        XCTAssertEqual(AskRules.shape(permission, question: nil, parts: 0, canType: false),
                       .readOnly(note: "No."))
        permission.requestId = ""
        XCTAssertEqual(AskRules.shape(permission, question: nil, parts: 0, canType: false),
                       .row)
        var parked = entry("d", since: 0, wire: .decision)
        parked.choices = 3
        XCTAssertEqual(AskRules.shape(parked, question: nil, parts: 0, canType: false),
                       .pickOne)
        parked.choices = 0
        XCTAssertEqual(AskRules.shape(parked, question: nil, parts: 0, canType: false),
                       .row)
    }

    func testPermissionWordsAndHeadline() {
        let run = AskRules.permission(tool: "Bash", detail: "ls -la", preview: "ls -la")
        XCTAssertEqual(run.question, "Run this command?")
        XCTAssertEqual(run.block, "ls -la")
        XCTAssertEqual(run.preview, "")
        XCTAssertEqual(run.cut, "")
        XCTAssertFalse(AskRules.permission(tool: "Write", detail: "a long…", preview: "").cut
            .isEmpty)
        XCTAssertEqual(AskRules.headline(count: 0, offline: false), "Nothing needs you")
        XCTAssertEqual(AskRules.headline(count: 1, offline: false), "One thing needs you")
        XCTAssertEqual(AskRules.headline(count: 3, offline: false), "3 things need you")
        XCTAssertEqual(AskRules.heldAnswer(label: "WeatherKit"), "You answered: WeatherKit")
        XCTAssertEqual(AskRules.heldPermission(behavior: "deny", tool: "Bash"),
                       "You denied: run a command")
    }
}
