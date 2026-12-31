import AppKit
import XCTest
@testable import BobPanel

/// The composer that keeps up with the terminal (13 Dec 2026): `/` and `@`
/// triggers, what an insertion does to the draft, ↑ recall, the picture
/// tiles' token handling and Escape reaching the composer first.
final class CommCompletionTests: XCTestCase {
    func testSlashTriggersOnlyAtTheStartOfTheField() {
        XCTAssertEqual(CommComplete.trigger(in: "/co", caret: 3)?.kind, .slash)
        XCTAssertEqual(CommComplete.trigger(in: "/co", caret: 3)?.query, "co")
        XCTAssertNil(CommComplete.trigger(in: "run /co", caret: 7))
        XCTAssertNil(CommComplete.trigger(in: "/compact now", caret: 12),
                     "a second word is no command")
        XCTAssertEqual(CommComplete.trigger(in: "/", caret: 1)?.query, "")
    }

    func testAtTriggersAfterWhitespaceAndNotInsideAWord() {
        let t = CommComplete.trigger(in: "look at @src/ma", caret: 15)
        XCTAssertEqual(t?.kind, .file)
        XCTAssertEqual(t?.query, "src/ma")
        XCTAssertEqual(t?.range, NSRange(location: 8, length: 7))
        XCTAssertNotNil(CommComplete.trigger(in: "@x", caret: 2))
        XCTAssertNil(CommComplete.trigger(in: "mail me@x", caret: 9))
        XCTAssertNil(CommComplete.trigger(in: "@x ", caret: 3), "the word ended")
    }

    func testInsertionReplacesTheWordAndPutsTheCaretAfterIt() {
        let slash = CommComplete.trigger(in: "/co", caret: 3)!
        let done = CommComplete.applying(CommCompletionItem(name: "/compact", detail: ""),
                                         trigger: slash, to: "/co")
        XCTAssertEqual(done.text, "/compact ")
        XCTAssertEqual(done.caret, 9)
        let file = CommComplete.trigger(in: "see @sr and more", caret: 7)!
        let f = CommComplete.applying(CommCompletionItem(name: "src/app.py", detail: ""),
                                      trigger: file, to: "see @sr and more")
        XCTAssertEqual(f.text, "see @src/app.py  and more")
        // A folder keeps the walk going: no space after its slash.
        XCTAssertEqual(CommComplete.insertion(CommCompletionItem(name: "src/", detail: ""),
                                              kind: .file), "@src/")
    }

    func testTheSelectionWrapsBothWays() {
        XCTAssertEqual(CommComplete.moved(0, by: -1, count: 3), 2)
        XCTAssertEqual(CommComplete.moved(2, by: 1, count: 3), 0)
        XCTAssertEqual(CommComplete.moved(0, by: 1, count: 0), 0)
    }

    @MainActor
    func testUpRecallsTheLastMessageOnlyInAnEmptyFieldAndDownEmptiesIt() {
        CommRecall.reset()
        XCTAssertNil(CommRecall.step(.up, draft: "", session: "s"), "nothing sent yet")
        CommRecall.set("s", "check the build")
        XCTAssertEqual(CommRecall.step(.up, draft: "", session: "s"), "check the build")
        XCTAssertNil(CommRecall.step(.up, draft: "typing", session: "s"))
        XCTAssertEqual(CommRecall.step(.down, draft: "check the build", session: "s"), "")
        XCTAssertNil(CommRecall.step(.down, draft: "something else", session: "s"))
        XCTAssertNil(CommRecall.step(.up, draft: "", session: "other"), "per chat")
    }

    @MainActor
    func testPictureTokensComeOutOfTheDraftWithTheirSpace() {
        XCTAssertEqual(CommThumbs.numbers(in: "a [image-2] b [image-1] [image-2]"), [2, 1])
        XCTAssertEqual(CommThumbs.removing(1, from: "look [image-1] here"), "look here")
        XCTAssertEqual(CommThumbs.removing(1, from: "[image-1] here"), "here")
        XCTAssertEqual(CommThumbs.removing(1, from: "[image-1]"), "")
        XCTAssertEqual(CommThumbs.removing(1, from: "[image-12]"), "[image-12]",
                       "image-1 never eats image-12")
    }

    @MainActor
    func testAHeldPictureNamesItsFileAndEscapingIsUndone() {
        XCTAssertEqual(CommImageRefs.unescaped("/a/two\\ x.png"), "/a/two x.png")
        XCTAssertEqual(CommImageRefs.unescaped("'/a/it'\\''s.png'"), "/a/it's.png")
        XCTAssertEqual(CommImageRefs.unescaped("/plain.png"), "/plain.png")
    }

    func testEscapeReachesTheComposerBeforeTheLadder() {
        let field = CyberNSTextView(frame: .zero)
        XCTAssertFalse(field.onEscape(), "a field with no handler leaves Escape to the ladder")
        var took = 0
        field.onEscape = { took += 1; return true }
        XCTAssertTrue(field.onEscape())
        XCTAssertEqual(took, 1)
        // The monitor offers the key to the focused composer before the rung
        // table, and only a taken key stops there.
        let monitor = try? String(contentsOfFile: #filePath
            .replacingOccurrences(of: "Tests/BobPanelTests/CommCompletionTests.swift",
                                  with: "Sources/BobPanel/KeyMonitor.swift"), encoding: .utf8)
        let source = monitor ?? ""
        let ask = source.range(of: "as? CyberNSTextView")
        let rung = source.range(of: "switch RailLayout.escapeRung(")
        XCTAssertNotNil(ask)
        XCTAssertNotNil(rung)
        if let ask, let rung { XCTAssertLessThan(ask.lowerBound, rung.lowerBound) }
    }

    private func command(_ name: String) -> CommCompletionItem {
        CommCompletionItem(name: name, detail: "")
    }

    private func phrase(_ label: String, key: String) -> CommCompletionItem {
        CommCompletionItem(name: label, detail: "line", phrase: key)
    }

    private var sixPhrases: [CommCompletionItem] {
        CommRules.chiefChips.map { phrase($0.label, key: $0.key) }
    }

    func testPhrasesStandFirstAndACommandTypedInFullStandsAboveThem() {
        let commands = ["/compact", "/status", "/clear", "/cost"].map(command)
        let some = [phrase("Status & next", key: "status")]
        XCTAssertEqual(CommComplete.merged(phrases: some, commands: commands, query: "s").map(\.name),
                       ["Status & next", "/compact", "/status", "/clear", "/cost"])
        XCTAssertEqual(CommComplete.merged(phrases: some, commands: commands, query: "Status").map(\.name),
                       ["/status", "Status & next", "/compact", "/clear", "/cost"])
        let many = CommComplete.merged(phrases: sixPhrases, commands: commands, query: "")
        XCTAssertEqual(many.count, 8)
        XCTAssertEqual(many.prefix(6).map(\.phrase),
                       ["status", "waiting", "go", "fix", "leads", "lineup"])
        XCTAssertEqual(many.suffix(2).map(\.name), ["/compact", "/status"])
        // A command a phrase already names is listed once, as the phrase,
        // so it is sent and never only put in the field.
        let waiting = [phrase("/waiting", key: "waiting")]
        let commanded = ["/waiting", "/review"].map(command)
        let part = CommComplete.merged(phrases: waiting, commands: commanded, query: "wa")
        XCTAssertEqual(part.map(\.name), ["/waiting", "/review"])
        XCTAssertEqual(part.first?.phrase, "waiting")
        XCTAssertEqual(CommComplete.merged(phrases: waiting, commands: commanded, query: "waiting"),
                       part, "typed in full, still the phrase and never the command")
    }

    @MainActor
    private func settled(_ model: CommCompletionModel) async throws {
        for _ in 0..<100 {
            if model.isOpen { return }
            try await Task.sleep(for: .milliseconds(20))
        }
    }

    @MainActor
    func testTheListOpensOnThePhrasesWhenTheReadComesBackEmpty() async throws {
        let model = CommCompletionModel()
        var publishes: [[CommCompletionItem]] = []
        let watch = model.$items.dropFirst().sink { publishes.append($0) }
        defer { watch.cancel() }
        model.update(text: "/", caret: 1, phrases: sixPhrases) { _, _ in [] }
        XCTAssertFalse(model.isOpen, "nothing is shown before the read")
        try await settled(model)
        XCTAssertEqual(model.items, sixPhrases)
        XCTAssertEqual(publishes.count, 1, "phrases and commands arrive together")
    }

    @MainActor
    func testAFileWordNeverShowsThePhrases() async throws {
        let model = CommCompletionModel()
        model.update(text: "@a", caret: 2, phrases: sixPhrases) { _, _ in
            [CommCompletionItem(name: "a.py", detail: "")]
        }
        try await settled(model)
        XCTAssertEqual(model.items.map(\.name), ["a.py"])
    }

    func testTabNeverSendsAPhrase() {
        let go = phrase("Go", key: "go")
        XCTAssertFalse(CommComplete.accepts(.tab, go))
        XCTAssertTrue(CommComplete.accepts(.enter, go))
        XCTAssertTrue(CommComplete.accepts(.tab, command("/compact")))
        XCTAssertTrue(CommComplete.accepts(.enter, command("/compact")))
    }

    @MainActor
    func testTheSameWordGainsThePhrasesWhenTheyBecomeAskable() async throws {
        let model = CommCompletionModel()
        model.update(text: "/", caret: 1) { _, _ in [] }
        try await Task.sleep(for: .milliseconds(200))
        XCTAssertFalse(model.isOpen)
        model.update(text: "/", caret: 1, phrases: sixPhrases) { _, _ in [] }
        try await settled(model)
        XCTAssertEqual(model.items, sixPhrases)
    }

    @MainActor
    func testTheFootSaysSendOnlyForAPhraseThatGoes() {
        var fix = phrase("Fix it", key: "fix")
        fix.fills = true
        XCTAssertEqual(CommCompletionPopover.verb(for: phrase("Go", key: "go")), "send")
        XCTAssertEqual(CommCompletionPopover.verb(for: fix), "insert")
        XCTAssertEqual(CommCompletionPopover.verb(for: command("/compact")), "insert")
        XCTAssertEqual(CommCompletionPopover.verb(for: nil), "insert")
        XCTAssertTrue(CommComplete.accepts(.tab, fix))
    }

    func testAHeadingStandsWhereANewKindBegins() {
        let rows = [phrase("Go", key: "go"), phrase("Lineup", key: "lineup"), command("/compact")]
        XCTAssertEqual(rows.indices.map { CommComplete.heading(rows, at: $0, kind: .slash) },
                       ["Phrases", nil, "Commands"])
        XCTAssertEqual(CommComplete.heading([command("a.swift")], at: 0, kind: .file), "Files")
    }

    /// A word nothing matches is said, and Escape puts that away too.
    @MainActor
    func testNoMatchIsSaid() async throws {
        let model = CommCompletionModel()
        model.update(text: "/deplo", caret: 6) { _, _ in [] }
        XCTAssertFalse(model.isEmptyHanded, "not before the read is back")
        for _ in 0..<100 where !model.isEmptyHanded {
            try await Task.sleep(for: .milliseconds(20))
        }
        XCTAssertTrue(model.isEmptyHanded)
        XCTAssertEqual(CommComplete.noMatch(try XCTUnwrap(model.trigger)),
                       "No phrase, command or file matches “/deplo”")
        model.dismiss()
        XCTAssertFalse(model.isEmptyHanded)
    }

    func testTheChiefAgentsIconIsABriefcaseThatExists() {
        XCTAssertEqual(ChiefAgent.railSymbol, "briefcase")
        XCTAssertNotNil(NSImage(systemSymbolName: ChiefAgent.railSymbol,
                                accessibilityDescription: nil))
    }
}
