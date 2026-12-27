import XCTest
@testable import BobPanel

/// What the one message field offers, says and leaves out.
final class MessageFieldDeskTests: XCTestCase {
    private typealias Desk = MessageFieldDesk

    private func route(terminal: Bool = false, channel: Bool = false, stopped: Bool = true,
                       asking: Bool = false, reaches: Bool = false, gone: Bool = false,
                       note: String = "") -> MessageRoute {
        .of(terminal: terminal, channel: channel, replyVia: "channel", stopped: stopped,
            asking: asking, replyReaches: reaches, gone: gone, note: note)
    }

    func testWhereAMessageGoes() {
        XCTAssertEqual(route(terminal: true, asking: true), .terminal)
        XCTAssertEqual(route(channel: true), .reply(via: "channel"))
        XCTAssertEqual(route(channel: true, stopped: false), .later(reason: MessageRoute.working))
        XCTAssertEqual(route(channel: true, asking: true), .later(reason: MessageRoute.questionFirst))
        XCTAssertEqual(route(channel: true, asking: true, reaches: true), .reply(via: "channel"))
        XCTAssertEqual(route(), .none(reason: "This agent runs in another app — write to it there"))
        XCTAssertEqual(route(note: "Codex is busy."), .none(reason: "Codex is busy."))
        XCTAssertEqual(route(gone: true), .none(reason: "This agent has ended"))
    }

    func testTheButton() {
        func button(_ words: Bool, over: Bool = false, working: Bool = false,
                    _ route: MessageRoute = .terminal) -> Desk.Button {
            Desk.button(words: words, over: over, working: working, route: route)
        }
        XCTAssertEqual(button(false), .none)
        XCTAssertEqual(button(true), .send)
        XCTAssertEqual(button(true, working: true), .send)
        XCTAssertEqual(button(false, working: true), .stop)
        XCTAssertEqual(button(true, over: true), .waits)
        XCTAssertEqual(button(true, .none(reason: "x")), .waits)
        XCTAssertEqual(button(false, working: true, .reply(via: "")), .none,
                       "Stop is a key in a terminal Dark Army holds")
    }

    func testTheWordsInTheField() {
        func words(_ chat: Desk.Chat, _ name: String, _ route: MessageRoute = .terminal,
                   down: Bool = false, own: Bool = false) -> String {
            Desk.words(chat: chat, name: name, route: route, linkDown: down, ownWords: own)
        }
        XCTAssertEqual(words(.chief, "Chief Agent"), "Message the Chief, or / for phrases")
        XCTAssertEqual(words(.agent, "Vex · Claude"), "Message Vex, or / for phrases")
        XCTAssertEqual(words(.agent, "Vex", own: true), CommChat.ownWordsPlaceholder)
        XCTAssertEqual(words(.agent, "Vex", down: true),
                       "Not connected — a message now will be refused")
        XCTAssertEqual(words(.agent, "Vex", .none(reason: "why"), down: true), "why")
        XCTAssertEqual(Desk.overLine(length: 2140),
                       "140 characters over. Attach it as a file from the briefcase instead.")
        XCTAssertEqual(Desk.count(length: 612, scrolls: true), "612")
        XCTAssertEqual(Desk.count(length: 612, scrolls: false), "")
        XCTAssertEqual(Desk.count(length: 1840, scrolls: true), "1,840 / 2,000")
    }

    func testHowManyLines() {
        XCTAssertEqual(Desk.lines(column: true, pane: 900, line: 17, asking: false), 12)
        XCTAssertEqual(Desk.lines(column: false, pane: 900, line: 17, asking: false), 14)
        XCTAssertLessThan(Desk.lines(column: false, pane: 480, line: 17, asking: true), 14)
        XCTAssertEqual(Desk.lines(column: true, pane: 200, line: 17, asking: true), 3)
    }

    func testPhrasesPerChat() {
        XCTAssertEqual(Desk.phrases(chat: .chief).map(\.label), CommRules.chiefChips.map(\.label))
        XCTAssertEqual(Desk.phrases(chat: .chief).filter(\.fills).map(\.key), ["fix"])
        XCTAssertEqual(Desk.phrases(chat: .lead).map(\.label), ["Needs me", "Continue"])
        XCTAssertEqual(Desk.phrases(chat: .agent).map(\.label), ["Continue"])
        XCTAssertEqual(Desk.phrases(in: "/sta", caret: 4, chat: .chief).map(\.key), ["status"])
        XCTAssertTrue(Desk.phrases(in: "/sta", caret: 2, chat: .chief).isEmpty)
        XCTAssertTrue(Desk.phrases(in: "/ and more", caret: 10, chat: .chief).isEmpty,
                      "a phrase never throws other words away")
    }

    func testWhatStandsAboveAnEmptyField() {
        XCTAssertTrue(Desk.showsStatus(chat: .chief, empty: true, asking: false, route: .terminal))
        XCTAssertFalse(Desk.showsStatus(chat: .chief, empty: false, asking: false, route: .terminal))
        XCTAssertFalse(Desk.showsStatus(chat: .lead, empty: true, asking: false, route: .terminal))
        let four = ["Accept", "Iterate", "Stop", "Later"]
        XCTAssertEqual(Desk.answers(four, empty: true, asking: false, stopped: true,
                                    route: .reply(via: "")), ["Accept", "Iterate", "Stop"])
        XCTAssertTrue(Desk.answers(four, empty: true, asking: true, stopped: true,
                                   route: .terminal).isEmpty)
    }

    func testTheBriefcase() {
        XCTAssertEqual(Desk.briefcase(canPaste: false, drafts: []),
                       [.file, .picture, .paste(on: false)])
        let drafts = (0..<7).map { Desk.Draft(session: "\($0)", text: "Retry wording \($0)", who: "Vex") }
        let rows = Desk.briefcase(canPaste: true, drafts: drafts)
        XCTAssertEqual(rows.count, 10, "five drafts at most, under their heading")
        XCTAssertEqual(rows[5].title, "“Retry wording 0” — Vex")
        XCTAssertEqual(Desk.Row.draft(.init(session: "x", text: "Words", who: "")).title,
                       "“Words” — an agent that is gone")
    }
}
