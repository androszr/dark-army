import XCTest
@testable import BobPhone

/// The new idea's rules: what a bare thought is sent as, the bar's buttons,
/// the status line and where a planned idea stands.
final class IdeaRulesTests: XCTestCase {
    // MARK: titles

    func testATitleFromOneWordAndOneSentence() {
        XCTAssertEqual(IdeaCard.title(from: "Widgets"), "Widgets")
        XCTAssertEqual(IdeaCard.title(from: "Add a dark icon."), "Add a dark icon")
        XCTAssertEqual(IdeaCard.title(from: "Why is it slow? Look at the poll."),
                       "Why is it slow?")
    }

    func testOnlyTheFirstNonEmptyLineNamesTheCard() {
        XCTAssertEqual(IdeaCard.title(from: "\n\n  A   calmer page  \nwith more air"),
                       "A calmer page")
    }

    func testAnAbbreviationAndAWebAddressDoNotEndTheSentence() {
        XCTAssertEqual(IdeaCard.title(from: "Use a picture, e.g. A fox. Then stop."),
                       "Use a picture, e.g. A fox")
        XCTAssertEqual(IdeaCard.title(from: "Read example.com/a.b today. Please."),
                       "Read example.com/a.b today")
    }

    func testEmojiAndPolishTextAreKept() {
        XCTAssertEqual(IdeaCard.title(from: "Zażółć gęślą jaźń 🦊. Dalej."),
                       "Zażółć gęślą jaźń 🦊")
    }

    func testALongIdeaIsCutAtAWord() {
        let eightyOne = String(repeating: "abcdefg ", count: 10) + "h"
        let title = IdeaCard.title(from: eightyOne)
        XCTAssertLessThanOrEqual(title.count, 80)
        XCTAssertTrue(title.hasSuffix("abcdefg\u{2026}"), title)
        let comma = String(repeating: "word, ", count: 30)
        XCTAssertTrue(IdeaCard.title(from: comma).hasSuffix("word\u{2026}"))
        let huge = String(repeating: "a", count: 8001)
        XCTAssertEqual(IdeaCard.title(from: huge).count, 80)
    }

    func testTheWholeIdeaIsKeptAsInstructions() {
        let idea = "Count the marbles. All of them, twice."
        let sent = IdeaCard.words(title: "", prompt: "", idea: idea,
                                  writtenFrom: "")
        XCTAssertEqual(sent.title, "Count the marbles")
        XCTAssertEqual(sent.prompt, idea)
    }

    func testTypedTitleAndInstructionsWin() {
        // Written up from this very thought: it is not sent a second time.
        let sent = IdeaCard.words(title: "Mine", prompt: "Do it.",
                                  idea: "Something else.",
                                  writtenFrom: "Something else.")
        XCTAssertEqual(sent.title, "Mine")
        XCTAssertEqual(sent.prompt, "Do it.")
    }

    func testAChangedIdeaBesideInstructionsIsSentOnce() {
        let first = IdeaCard.words(title: "T", prompt: "Do it.",
                                   idea: "Also blue.", writtenFrom: "Paint it.")
        XCTAssertEqual(first.prompt, "Do it.\n\nAlso blue.")
        let again = IdeaCard.words(title: "T", prompt: first.prompt,
                                   idea: "Also blue.", writtenFrom: "")
        XCTAssertEqual(again.prompt, first.prompt)
    }

    func testTheStoreSentences() {
        XCTAssertEqual(IdeaCard.refusal(title: " ", prompt: "", summary: ""),
                       "a card needs a title")
        XCTAssertNotNil(IdeaCard.refusal(title: String(repeating: "a", count: 201),
                                         prompt: "", summary: ""))
        XCTAssertNotNil(IdeaCard.refusal(
            title: "a", prompt: String(repeating: "a", count: 8001), summary: ""))
        XCTAssertNil(IdeaCard.refusal(
            title: "a", prompt: String(repeating: "a", count: 8000), summary: "s"))
    }

    // MARK: the bar

    private func facts(_ change: (inout IdeaFacts) -> Void = { _ in }) -> IdeaFacts {
        var facts = IdeaFacts()
        facts.hasWords = true
        facts.hasTool = true
        facts.hasProject = true
        facts.writeUpOffered = true
        facts.launcherOn = true
        change(&facts)
        return facts
    }

    func testEveryRowOfTheBarTable() {
        XCTAssertEqual(IdeaBarRule.face(.idea, facts()),
                       IdeaBarFace(main: .writeUp, second: .save, enabled: true))
        XCTAssertEqual(IdeaBarRule.face(.idea, facts { $0.offline = true
            $0.phoneCanWrite = true }).main, .writeUp)
        let away = IdeaBarRule.face(.idea, facts { $0.offline = true })
        XCTAssertEqual(away, IdeaBarFace(main: .save, second: .writeUp, enabled: true))
        let off = IdeaBarRule.face(.idea, facts { $0.writeUpOffered = false })
        XCTAssertEqual(off, IdeaBarFace(main: .planNow, second: .save, enabled: true))
        XCTAssertEqual(IdeaBarRule.label(.planNow, page: .idea, face: off), "Plan it")
        let neither = IdeaBarRule.face(.idea, facts {
            $0.writeUpOffered = false
            $0.launcherOn = false
        })
        XCTAssertEqual(neither, IdeaBarFace(main: .save, second: nil, enabled: true))
        let written = IdeaBarRule.face(.written, facts())
        XCTAssertEqual(written, IdeaBarFace(main: .planNow, second: .save, enabled: true))
        XCTAssertEqual(IdeaBarRule.label(.planNow, page: .written, face: written),
                       "Plan it now")
        XCTAssertEqual(IdeaBarRule.label(.save, page: .written, face: written),
                       "Save for later")
        for held: (inout IdeaFacts) -> Void in [
            { $0.offline = true }, { $0.launcherOn = false }, { $0.scout = true },
            { $0.pictureOnPhone = true }] {
            let face = IdeaBarRule.face(.written, facts(held))
            XCTAssertEqual(face.main, .save)
            XCTAssertNil(face.second)
        }
    }

    func testNoWordsDimsBoth() {
        XCTAssertFalse(IdeaBarRule.face(.idea, facts { $0.hasWords = false }).enabled)
        XCTAssertFalse(IdeaBarRule.face(.idea, facts { $0.busy = .saving }).enabled)
    }

    func testTheOrderOfTheStatusLine() {
        let all = facts {
            $0.offline = true
            $0.hasProject = false
            $0.busy = .keepingPictures
        }
        XCTAssertEqual(IdeaBarRule.status(.idea, all, note: "no")?.text, "no")
        XCTAssertEqual(IdeaBarRule.status(.idea, all, note: "")?.text,
                       IdeaBarRule.keepingPictures)
        var next = all
        next.busy = nil
        XCTAssertEqual(IdeaBarRule.status(.idea, next, note: "")?.text,
                       IdeaBarRule.savedHere)
        next.offline = false
        XCTAssertEqual(IdeaBarRule.status(.idea, next, note: "")?.text,
                       IdeaBarRule.waitingForProjects)
        XCTAssertEqual(IdeaBarRule.status(.idea, facts { $0.busy = .writing
            $0.away = true }, note: "")?.text, IdeaBarRule.writingAway)
        XCTAssertNil(IdeaBarRule.status(.idea, facts(), note: ""))
        XCTAssertEqual(IdeaBarRule.status(.idea, facts(),
                                          note: IdeaBarRule.needsMac)?.addKey, true)
    }

    // MARK: landing

    func testEveryLandingCase() {
        func press(_ state: String) -> IdeaPress {
            IdeaPress(state: state, word: "QUEUED", error: "the Mac said no")
        }
        XCTAssertEqual(IdeaLanding.of(held: false, press: nil, onBoard: false), .none)
        XCTAssertEqual(IdeaLanding.of(held: true, press: press("refused"),
                                      onBoard: false), .held)
        // A copy that went out with no answer is not the Mac having it: the
        // queue's own word is never drawn for a new idea.
        XCTAssertEqual(IdeaLanding.of(held: false, press: IdeaPress(
            state: "sent", word: "NO ANSWER", error: ""), onBoard: false),
            .waiting(IdeaBarRule.waitingForMac))
        XCTAssertEqual(IdeaBarRule.waitingWord("NO ANSWER"), IdeaBarRule.waitingForMac)
        XCTAssertEqual(IdeaBarRule.waitingWord("QUEUED"), "QUEUED")
        for state in ["queued", "sending"] {
            XCTAssertEqual(IdeaLanding.of(held: false, press: press(state),
                                          onBoard: false), .waiting("QUEUED"))
        }
        for state in ["accepted", "done"] {
            XCTAssertEqual(IdeaLanding.of(held: false, press: press(state),
                                          onBoard: false), .landed)
        }
        for state in ["stuck", "refused"] {
            XCTAssertEqual(IdeaLanding.of(held: false, press: press(state),
                                          onBoard: false),
                           .refused("the Mac said no"))
        }
        // A card with the token and no receipt at all has arrived.
        XCTAssertEqual(IdeaLanding.of(held: false, press: nil, onBoard: true), .landed)
    }
}
