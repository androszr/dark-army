import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The one message field on a window of its own, with a sender that only
/// writes down what it was given.
@MainActor
final class MessageFieldTests: XCTestCase {
    private let session = "field-one"
    private var suite = ""
    private var window: NSWindow?
    private var sent: [String] = []
    private var pressed: [String] = []

    override func setUp() async throws {
        try await super.setUp()
        suite = "message-field-\(UUID().uuidString)"
        CommDrafts.defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        CommDrafts.reset()
        CommImageRefs.reset()
        sent = []
        pressed = []
    }

    override func tearDown() async throws {
        window?.contentView = nil
        window?.close()
        window = nil
        CommDrafts.defaults.removePersistentDomain(forName: suite)
        CommDrafts.defaults = .standard
        CommDrafts.reset()
        CommImageRefs.reset()
        try await super.tearDown()
    }

    private final class Stage: ObservableObject {
        @Published var asking = false
        @Published var width: CGFloat = 520
        @Published var working = false
        @Published var route = MessageRoute.terminal
    }

    private struct Host: View {
        @ObservedObject var stage: Stage
        let session: String
        let chat: MessageFieldDesk.Chat
        let handle: FieldHandle
        let press: (String) -> Void
        let send: (String) -> Bool
        var body: some View {
            VStack(spacing: 0) {
                Color.clear
                ChatFoot(handle: handle, onHeight: {}, above: { EmptyView() },
                         line: { EmptyView() }, unsent: { EmptyView() }, question: { EmptyView() }) {
                    MessageField(session: session, name: "Vex", chat: chat, route: stage.route,
                                 working: stage.working, asking: stage.asking, placeholder: "Message Vex",
                                 pane: 700, handle: handle, onInputFocus: { _ in },
                                 press: press, send: send)
                        .equatable()
                }
            }
            .frame(width: stage.width, height: 700)
        }
    }

    private func open(_ stage: Stage = Stage(), chat: MessageFieldDesk.Chat = .agent)
        throws -> (Stage, FieldHandle, CyberFieldNSView) {
        let handle = FieldHandle()
        let host = NSHostingView(rootView: Host(
            stage: stage, session: session, chat: chat, handle: handle,
            press: { self.pressed.append($0) }, send: { self.sent.append($0); return true }))
        host.sizingOptions = []
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 520, height: 700),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        self.window = window
        XCTAssertTrue(PumpWait.until { self.field(in: host) != nil }, "the field never drew")
        let field = try XCTUnwrap(field(in: host))
        XCTAssertTrue(window.makeFirstResponder(field.textView))
        settle(field)
        return (stage, handle, field)
    }

    private func field(in view: NSView) -> CyberFieldNSView? {
        if let hit = view as? CyberFieldNSView { return hit }
        for sub in view.subviews { if let hit = field(in: sub) { return hit } }
        return nil
    }

    private func settle(_ field: CyberFieldNSView) {
        XCTAssertTrue(PumpWait.quiet(host: window?.contentView, hold: 0.1) {
            [Int(field.frame.width), Int(field.frame.height), field.textView.string.count]
        }, "the field never held still")
    }

    private func type(_ words: String, _ field: CyberFieldNSView) {
        field.textView.insertText(words, replacementRange: field.textView.selectedRange())
        settle(field)
    }

    /// One text view, its caret, its words and its undo history through every
    /// shape and size.
    func testNothingIsLostThroughShapesAndSizes() throws {
        let (stage, handle, field) = try open()
        let view = field.textView
        type("one line", field)
        let small = field.frame.height
        let beside = field.frame.width
        type(" that goes on until it needs a second line of its own, and then some more words", field)
        XCTAssertGreaterThan(field.frame.height, small)
        XCTAssertGreaterThan(field.frame.width, beside, "the words take the full width")
        view.setSelectedRange(NSRange(location: 3, length: 0))
        let words = view.string
        func same(_ what: String) {
            XCTAssertTrue(self.field(in: window!.contentView!)?.textView === view, what)
            XCTAssertEqual(view.string, words, what)
            XCTAssertEqual(view.selectedRange().location, 3, what)
            XCTAssertEqual(CommDrafts.text(session), words, what)
        }
        let grown = field.frame.height
        handle.expand()
        settle(field)
        same("large")
        XCTAssertEqual(field.frame.height, 700 * 0.6 - MessageShape.edges, accuracy: 2)
        handle.expand()
        settle(field)
        same("small again")
        XCTAssertEqual(field.frame.height, grown, accuracy: 1)
        // An arriving question ends the large field.
        handle.expand()
        settle(field)
        stage.asking = true
        settle(field)
        same("a question")
        XCTAssertLessThan(field.frame.height, 300)
        handle.expand()
        settle(field)
        XCTAssertLessThan(field.frame.height, 300, "and it cannot be made large over one")
        // A narrow column.
        stage.width = 300
        settle(field)
        same("narrow")
        XCTAssertEqual(field.frame.width, 300 - 2 * ChatColumn.side - 2 * MessageShape.side, accuracy: 1)
        XCTAssertTrue(view.undoManager?.canUndo == true, "the undo history is kept")
    }

    /// What a chat puts in the field never costs a word already there.
    func testAPhraseAndAQuoteKeepTheDraft() throws {
        let (_, handle, field) = try open(chat: .lead)
        field.textView.insertText("My words", replacementRange: field.textView.selectedRange())
        settle(field)
        handle.phrase("continue")
        settle(field)
        XCTAssertEqual(pressed.count, 1)
        XCTAssertEqual(sent, [])
        XCTAssertEqual(field.textView.string, "My words")
        handle.quote("his words")
        settle(field)
        XCTAssertEqual(field.textView.string, "My words\n> his words\n\n")
        XCTAssertFalse(handle.empty)
        XCTAssertFalse(handle.wordsAfterCaret)
    }

    /// Escape: the list or the large field first, one thing a press, and a
    /// turn is stopped only from an empty small field.
    func testEscapeDoesOneThing() throws {
        let stage = Stage()
        stage.working = true
        let (_, handle, field) = try open(stage)
        field.textView.onEngage()
        handle.expand()
        settle(field)
        XCTAssertTrue(field.textView.onEscape())
        settle(field)
        XCTAssertEqual(pressed, [], "the first press only makes it small")
        XCTAssertLessThan(field.frame.height, 60)
        XCTAssertTrue(field.textView.onEscape())
        XCTAssertEqual(pressed, [CommRules.stopKey])
    }

    /// Refused words come back above what was typed since, on any route.
    func testAnEditedMessageComesBackAfterWhatIsTyped() throws {
        let stage = Stage()
        stage.route = .reply(via: "channel")
        let (_, handle, field) = try open(stage)
        type("Keep the old wording", field)
        field.textView.onSubmit()
        settle(field)
        XCTAssertEqual(sent, ["Keep the old wording"])
        XCTAssertEqual(field.textView.string, "")
        type("and one more", field)
        CommDrafts.append(session, "Keep the old wording")
        handle.say("The tab is gone.", over: CommDrafts.text(session))
        XCTAssertTrue(PumpWait.until {
            field.textView.string == "and one more\nKeep the old wording"
        }, "the words never came back: \(field.textView.string)")
        settle(field)
        XCTAssertEqual(handle.note?.words, "The tab is gone.", "the reason stands until the next key")
        type("!", field)
        XCTAssertTrue(PumpWait.until { handle.note == nil })
    }

    private final class Probe {}

    /// The field gone, what it gave is gone too: nothing it held stays alive.
    func testAFieldThatIsGoneIsLetGo() throws {
        let handle = FieldHandle()
        weak var probe: Probe?
        try autoreleasepool {
            let held = Probe()
            probe = held
            let host = NSHostingView(rootView: AnyView(Host(
                stage: Stage(), session: session, chat: .agent, handle: handle,
                press: { _ in _ = held }, send: { _ in _ = held; return true })))
            let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 520, height: 700),
                                  styleMask: [.titled], backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            window.contentView = host
            window.orderFront(nil)
            self.window = window
            XCTAssertTrue(PumpWait.until { handle.drop != nil }, "the field never came")
            host.rootView = AnyView(Color.clear)
            XCTAssertTrue(PumpWait.until { handle.drop == nil }, "it still gives its closures")
            window.contentView = nil
        }
        XCTAssertTrue(PumpWait.until { probe == nil }, "something still holds the field")
    }

    /// A message put back during a hold of the microphone is not written over.
    func testAnEditDuringAHoldIsKept() throws {
        #if DEBUG
        let listener = MicListener()
        listener.transcript = "half a"
        MessageMicModel.listenerForTests = { listener }
        defer { MessageMicModel.listenerForTests = nil }
        CommDrafts.set(session, "typed")
        let (_, _, field) = try open()
        func probe(_ view: NSView) -> HoldProbeView? {
            if let hit = view as? HoldProbeView { return hit }
            return view.subviews.lazy.compactMap(probe).first
        }
        let mic = try XCTUnwrap(probe(window!.contentView!))
        mic.onDown?()
        XCTAssertTrue(PumpWait.until { CommDrafts.text(self.session) == "typed half a" })
        CommDrafts.append(session, "Keep the old wording")
        XCTAssertTrue(PumpWait.until { field.textView.string.hasSuffix("Keep the old wording") })
        mic.onUp?()
        settle(field)
        XCTAssertEqual(CommDrafts.text(session), "typed half a\nKeep the old wording")
        XCTAssertEqual(sent, [])
        #endif
    }

    /// The keys belong to a field with the caret, and to nobody after it.
    func testTheKeysFollowTheCaret() throws {
        let (_, _, field) = try open()
        XCTAssertTrue(PumpWait.until { MessageFieldFocus.shared.active })
        XCTAssertTrue(window!.makeFirstResponder(nil))
        XCTAssertTrue(PumpWait.until { !MessageFieldFocus.shared.active })
        _ = field
        var state = WindowCommandState()
        XCTAssertFalse(state.enabled(.expandField))
        XCTAssertFalse(state.enabled(.attachFile))
        state.messageField = true
        XCTAssertTrue(state.enabled(.expandField))
        XCTAssertNil(WindowCommands.command(keyCode: 14, characters: "e", command: true, option: true,
                                            control: false, shift: false, terminal: true),
                     "a terminal keeps ⌥⌘E")
    }

    /// Where nothing can be written the words stay and cannot be changed.
    func testAFieldThatCannotBeWrittenKeepsItsWords() throws {
        CommDrafts.set(session, "half a thought")
        let stage = Stage()
        stage.route = .none(reason: MessageRoute.elsewhere)
        let (_, handle, field) = try open(stage)
        XCTAssertEqual(field.textView.string, "half a thought")
        XCTAssertFalse(field.textView.isEditable)
        XCTAssertNil(handle.drop)
    }

    /// The briefcase's menu says its rows and shows the key they have.
    func testTheBriefcasesMenu() {
        let menu = BriefcaseMenu().build(MessageFieldDesk.briefcase(canPaste: false, drafts: [
            .init(session: "b", text: "Ask Mira about iCloud", who: "Mira")]))
        XCTAssertEqual(menu.items.map(\.title), ["Attach a file…", "Add a picture…",
                                                 "Paste screenshot", "", "Drafts",
                                                 "“Ask Mira about iCloud” — Mira"])
        XCTAssertEqual(menu.items.map(\.isEnabled), [true, true, false, false, false, true])
    }
}
