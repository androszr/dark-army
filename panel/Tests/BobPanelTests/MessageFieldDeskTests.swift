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
        func reaches(_ shape: AskShape?, words: Bool = false, permission: Bool = false) -> Bool {
            MessageRoute.replyReaches(permission: permission, ownWords: words, shape: shape)
        }
        XCTAssertTrue(reaches(.readOnly(note: "x")), "choices only read here are answered in words")
        XCTAssertTrue(reaches(.row, words: true) && reaches(.pickOne, words: true))
        XCTAssertFalse(reaches(.pickOne) || reaches(.openAgent(parts: 2)) || reaches(nil))
        XCTAssertFalse(reaches(.readOnly(note: "x"), words: true, permission: true),
                       "no words answer a permission")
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

    func testWhereTheChatStands() {
        XCTAssertEqual(Desk.status(.working, steps: 12, elapsed: 102), "Working · step 12 · 1 min 42 s")
        XCTAssertEqual(Desk.status(.working), "Working")
        XCTAssertEqual(Desk.status(.needsYou, permission: true), "Waiting for you · a command")
        XCTAssertEqual(Desk.status(.needsYou), "Waiting for you · a question")
        XCTAssertEqual(Desk.status(.ended), "Ended · terminal closed")
        XCTAssertFalse(Desk.saysStatus(chat: .agent, phase: .working), "its page says it")
        XCTAssertFalse(Desk.saysStatus(chat: .chief, phase: .needsYou), "his question says it")
        XCTAssertTrue(Desk.saysStatus(chat: .lead, phase: .needsYou))
        XCTAssertEqual(Desk.showing(loaded: false, linkDown: false, empty: true), .loading)
        XCTAssertEqual(Desk.showing(loaded: false, linkDown: true, empty: true), .failed)
        XCTAssertEqual(Desk.showing(loaded: true, linkDown: true, empty: false), .talk)
        XCTAssertEqual(Desk.showing(loaded: true, linkDown: false, empty: true), .empty)
        XCTAssertEqual(Desk.starters(chat: .chief, route: .terminal).map(\.key),
                       ["status", "leads", "lineup"])
        XCTAssertTrue(Desk.starters(chat: .chief, route: .none(reason: "why")).isEmpty)
        XCTAssertTrue(Desk.starters(chat: .agent, route: .terminal).isEmpty)
        XCTAssertEqual(Desk.emptyTitle(chat: .agent, name: "Vex · claude", running: true,
                                       asking: false, steps: 34, carded: false), "Vex is working")
        XCTAssertEqual(Desk.emptyTitle(chat: .agent, name: "Vex"), "Nothing said here yet")
        XCTAssertEqual(Desk.emptyTitle(chat: .lead, name: "Lead Agents", running: true),
                       "Ask Lead Agents anything")
        XCTAssertEqual(Desk.emptyTitle(chat: .chief, name: "Chief", running: true),
                       "Ask the Chief Agent anything")
    }

    func testAQuoteGoesAfterWhatIsWritten() {
        XCTAssertEqual(Desk.quoting("one\ntwo", after: ""), "> one\n> two\n\n")
        XCTAssertEqual(Desk.quoting("one", after: "My words"), "My words\n> one\n\n")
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
        XCTAssertEqual(Desk.phrases(in: "/wa", caret: 3, chat: .chief).map(\.key), ["waiting"])
        XCTAssertTrue(Desk.phrases(in: "/ and more", caret: 10, chat: .chief).isEmpty,
                      "a phrase never throws other words away")
    }

    func testWhatStandsAboveAnEmptyField() {
        XCTAssertTrue(Desk.showsStatus(chat: .chief, empty: true, asking: false, route: .terminal))
        XCTAssertFalse(Desk.showsStatus(chat: .chief, empty: false, asking: false, route: .terminal))
        XCTAssertFalse(Desk.showsStatus(chat: .chief, empty: true, asking: false, route: .terminal,
                                        silent: true), "an empty chat offers it as a starter")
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

    func testAConversationThatIsNotUpHoldsTheMessage() {
        let chief = MessageRoute.opening(who: "the Chief Agent")
        XCTAssertTrue(chief.sends && chief.writes)
        XCTAssertEqual(Desk.button(words: true, over: false, working: true, route: chief), .send)
        XCTAssertEqual(Desk.button(words: false, over: false, working: true, route: chief), .none)
        XCTAssertEqual(Desk.words(chat: .chief, name: "x", route: chief, linkDown: false, ownWords: false),
                       "Write to wake him")
        XCTAssertEqual(Desk.words(chat: .lead, name: "x", route: .opening(who: "Lead Agents"),
                                  linkDown: false, ownWords: false),
                       "Write now — it goes in when Lead Agents is ready")
    }

    func testTheClosedLeadPage() {
        func page(_ loaded: Bool = true, _ available: Bool = true, _ starting: Bool = false,
                  _ refused: String = "") -> ClosedChat {
            .lead(loaded: loaded, available: available, starting: starting, refused: refused)
        }
        XCTAssertEqual(page(false, false), .connecting, "never off before the first picture")
        XCTAssertEqual(page().title, "Lead Agents is off")
        XCTAssertEqual(page().verb, "Open Lead Agents")
        XCTAssertNil(page().target)
        XCTAssertEqual(page(true, true, true).title, "Starting Lead Agents")
        XCTAssertEqual(page(true, true, true).target, .lead(""))
        XCTAssertEqual(page(true, false), .tooOld)
        XCTAssertEqual(page(true, false).verb, "")
        XCTAssertEqual(page(true, true, false, "Agents are paused.").verb, "Try again")
        XCTAssertEqual(ClosedChat.chief.verb, "Start him now")
    }
}
