import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The new idea as the person meets it, in a window: plus, type, Save. The
/// client is never started, so nothing leaves the simulator, and the draft
/// and the waiting cards live in a temporary folder.
@MainActor
final class IdeaFlowTests: XCTestCase {
    private var folder: URL!
    private var client: PhoneClient!
    private var outbox: OutboxStore!
    private var window: UIWindow?
    private var spokenBefore: Bool?
    private var presses: LookPresses!
    private var linkBefore: (via: PhoneClient.Via, lease: Double)?

    override func setUp() async throws {
        spokenBefore = SpokenScreen.set(true)
        // The plus is offered only where the phone may act: at home, whatever
        // an earlier case left the shared standing on.
        linkBefore = (AwayState.shared.via, AwayState.shared.leaseExpiresAt)
        AwayState.shared.via = .lan
        folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("idea-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: folder,
                                                withIntermediateDirectories: true)
        client = PhoneClient()
        client.receipts.forget()
        outbox = OutboxStore(root: folder)
        outbox.remember(board: board())
        presses = LookPresses(hold: VerdictHold(seconds: 30))
        CardPress.presses = presses
        CardPress.isAway = { _ in false }
    }

    override func tearDown() async throws {
        close()
        presses.undo()
        CardPress.presses = .shared
        CardPress.isAway = { $0.knowsItIsAway }
        client.receipts.forget()
        client = nil
        outbox = nil
        try? FileManager.default.removeItem(at: folder)
        SpokenScreen.set(spokenBefore ?? false)
        if let linkBefore {
            AwayState.shared.via = linkBefore.via
            AwayState.shared.leaseExpiresAt = linkBefore.lease
        }
    }

    // MARK: - the board and the window

    private func board() -> Board {
        var board = Board()
        board.available = true
        board.tools = ["claude"]
        var project = BoardProject()
        project.name = "alpha"
        project.root = "/sample/alpha"
        board.projects = [project]
        board.prepareEnabled = true
        board.dispatchEnabled = true
        board.objectiveOnCreateSupported = true
        board.areasSupported = true
        board.prioritySupported = true
        board.dependenciesSupported = true
        board.scoutSupported = true
        return board
    }

    private func record() throws -> PairingRecord {
        try JSONDecoder().decode(PairingRecord.self, from: Data(
            #"{"token":"t","host":"127.0.0.1","port":1,"deviceId":"d"}"#.utf8))
    }

    private func spin(_ seconds: TimeInterval = 0.8) {
        RunLoop.current.run(until: Date().addingTimeInterval(seconds))
    }

    /// Until it is so, at most 30 s: the first screen on a fresh phone comes up
    /// late on a busy Mac. The Mac keeps being heard meanwhile, or the bar
    /// would rightly offer "Check again" in the plus's place.
    private func spin(until done: () throws -> Bool) rethrows {
        let deadline = Date().addingTimeInterval(30)
        while try !done(), Date() < deadline {
            client.clock.lastHeard = Date()
            spin(0.1)
        }
    }

    private func mount<V: View>(_ view: V) throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let made = UIWindow(windowScene: scene)
        made.frame = CGRect(x: 0, y: 0, width: 402, height: 874)
        made.windowLevel = .alert + 1
        made.rootViewController = UIHostingController(rootView: view)
        made.makeKeyAndVisible()
        window = made
        spin()
    }

    private func close() {
        window?.rootViewController?.dismiss(animated: false)
        window?.isHidden = true
        window?.rootViewController = nil
        window = nil
        spin(0.3)
    }

    private func composer() throws {
        try mount(NavigationStack {
            ComposerView(client: client, outbox: outbox, tab: .board)
        })
    }

    private func topBar() throws {
        try mount(NavigationStack {
            Color.clear.modifier(PhoneTopBar(
                tab: .board, client: client, outbox: outbox,
                pairing: PairingStore(), onForget: {}, onMask: {}))
        })
    }

    /// The sheet's screen where one is up, else the window's.
    private var screen: UIView? {
        window?.rootViewController?.presentedViewController?.view
            ?? window
    }

    private func elements(_ visit: (NSObject) -> Void) {
        if let screen { BoardStageScreenTests.elements(screen, visit) }
    }

    private func button(_ label: String) -> NSObject? {
        var found: NSObject?
        elements { object in
            if found == nil, object.accessibilityLabel == label,
               object.accessibilityTraits.contains(.button) { found = object }
        }
        return found
    }

    private func press(_ label: String) throws {
        spin(until: { button(label) != nil })
        let found = try XCTUnwrap(button(label), "no button \(label): \(said())")
        XCTAssertTrue(found.accessibilityActivate(), label)
        spin()
    }

    private func said() -> [String] {
        var out: [String] = []
        elements { object in
            if let label = object.accessibilityLabel, !label.isEmpty {
                out.append(label)
            }
            if let value = object.accessibilityValue, !value.isEmpty {
                out.append(value)
            }
        }
        return out
    }

    private func firstResponder(_ view: UIView?) -> UIView? {
        guard let view else { return nil }
        if view.isFirstResponder { return view }
        for child in view.subviews {
            if let found = firstResponder(child) { return found }
        }
        return nil
    }

    private func type(_ words: String) throws {
        spin(until: { firstResponder(screen) is UIKeyInput })
        let field = try XCTUnwrap(firstResponder(screen) as? UIKeyInput,
                                  "the keyboard is not up")
        field.insertText(words)
        spin()
    }

    private func draftFile() throws -> ComposerDraft {
        outbox.flushDraftNow()
        let data = try Data(contentsOf: folder.appendingPathComponent("draft.json"))
        return try JSONDecoder().decode(ComposerDraft.self, from: data)
    }

    private func written(_ action: String = PhoneActions.boardCreate) -> [Receipt] {
        client.receipts.receipts.filter { $0.action == action }
    }

    private func stash(_ change: (inout ComposerDraft) -> Void) {
        var draft = ComposerDraft(
            id: "a1b2c3d4-idea", tab: PhoneTab.board.rawValue, title: "A title",
            summary: "What it is", prompt: "Do the whole thing.", tool: "claude",
            model: "", projectRoot: "/sample/alpha", workflow: "", idea: "",
            staged: [], localPhotos: [], open: true, expanded: true)
        change(&draft)
        outbox.stashDraft(draft)
    }

    // MARK: - two taps

    func testPlusThenSaveKeepsTheWholeThought() throws {
        let thought = "Count the marbles in the jar. Then paint them all blue."
        try topBar()
        try press("New card")
        try type(thought)
        try press("Save")
        XCTAssertEqual(outbox.entries.count, 1)
        let entry = try XCTUnwrap(outbox.entries.first)
        XCTAssertEqual(entry.title, "Count the marbles in the jar")
        XCTAssertEqual(entry.prompt, thought)
        XCTAssertNil(outbox.draft)
    }

    // MARK: - the largest text

    func testAtTheLargestTextNothingCoversTheIdea() throws {
        stash {
            $0.title = ""
            $0.summary = ""
            $0.prompt = ""
            $0.expanded = false
            $0.idea = "Show the sync age on every card."
        }
        try composer()
        XCTAssertNil(button("Save for later"))
        window?.traitOverrides.preferredContentSizeCategory
            = .accessibilityExtraExtraExtraLarge
        spin(1.2)
        spin(until: {
            said().contains("Your idea") && button("Save") != nil
                && said().contains(IdeaBarRule.savedHere)
        })
        var field: CGRect?
        var others: [(String, CGRect)] = []
        elements { object in
            guard let label = object.accessibilityLabel else { return }
            if label == "Your idea" { field = object.accessibilityFrame }
            if label == "Save" || label == IdeaBarRule.savedHere {
                others.append((label, object.accessibilityFrame))
            }
        }
        let words = try XCTUnwrap(field, "\(said())")
        XCTAssertEqual(Set(others.map(\.0)), ["Save", IdeaBarRule.savedHere], "\(said())")
        for (label, frame) in others {
            XCTAssertFalse(frame.intersects(words.insetBy(dx: 0, dy: 1)),
                           "\(label) is drawn over the idea: \(frame) \(words)")
        }
    }

    // MARK: - drafts

    func testAnOldFormDraftOpensWithEveryBox() throws {
        let old = """
        {"id":"0f0e0d0c-old","tab":"board","title":"Old title",
         "summary":"Old summary","prompt":"Old notes","tool":"claude",
         "model":"","projectRoot":"/sample/alpha","workflow":"",
         "idea":"Old thought","beneficiary":"Old who",
         "intendedBenefit":"Old good","successCriterion":"Old check",
         "priority":"70","area":"","kind":"","staged":[],"localPhotos":[],
         "open":true,"updatedAt":1}
        """
        try Data(old.utf8).write(to: folder.appendingPathComponent("draft.json"))
        outbox.load()
        client.snapshot.board = board()
        try composer()
        spin(until: {
            button("Save") != nil && said().contains { $0.contains("Old title") }
        })
        XCTAssertNotNil(button("Save"), "\(said())")
        XCTAssertTrue(said().contains { $0.contains("Old title") }, "\(said())")
        var edit: NSObject?
        spin(until: {
            elements { object in
                if edit == nil, object.accessibilityLabel?.hasPrefix("Edit details") == true {
                    edit = object
                }
            }
            return edit != nil
        })
        XCTAssertTrue(try XCTUnwrap(edit).accessibilityActivate())
        spin()
        spin(until: { said().contains { $0.contains("Next, 70") } })
        let words = said()
        for value in ["Old title", "Old summary", "Old notes", "Old who",
                      "Old good", "Old check", "Next, 70"] {
            XCTAssertTrue(words.contains { $0.contains(value) },
                          "\(value) is not on the page: \(words)")
        }
    }

    func testClosingKeepsTheDraftClosed() throws {
        try topBar()
        try press("New card")
        try type("Keep me")
        try press("Close")
        // The bar appearing is the sign the close has happened; it stays only
        // 5 s, so no long step goes between this wait and its assertion.
        spin(until: { button("Delete") != nil })
        let draft = try draftFile()
        XCTAssertEqual(draft.idea, "Keep me")
        XCTAssertFalse(draft.open)
        XCTAssertNotNil(button("Delete"), "\(said())")
    }

    func testASwipeDownKeepsTheDraftClosed() throws {
        try topBar()
        try press("New card")
        try type("Keep me too")
        // The system's own dismissal, which a swipe ends in.
        window?.rootViewController?.presentedViewController?.dismiss(animated: false)
        spin()
        let draft = try draftFile()
        XCTAssertEqual(draft.idea, "Keep me too")
        XCTAssertFalse(draft.open)
    }

    func testALockKeepsTheDraftOpen() throws {
        try topBar()
        try press("New card")
        try type("Still here")
        outbox.flushDraftNow()
        outbox.locking = true
        close()
        let draft = try draftFile()
        XCTAssertEqual(draft.idea, "Still here")
        XCTAssertTrue(draft.open)
    }

    /// Finish on a kept draft, then a lock before a word is changed.
    func testAReopenedDraftIsOpenBeforeAnythingIsTyped() throws {
        stash { $0.open = false }
        XCTAssertNotNil(outbox.keptDraft)
        try composer()
        XCTAssertNil(outbox.keptDraft)
        XCTAssertTrue(try draftFile().open)
    }

    /// Add details, a title and nothing else, Back: Plan it says what it needs.
    func testPlanItWithoutAThoughtSaysSo() throws {
        client.standForTests(record: try record())
        client.snapshot.board = board()
        client.status = .live
        try composer()
        try press("Add details")
        spin(until: { field(named: "Title") != nil })
        let title = try XCTUnwrap(field(named: "Title"))
        XCTAssertTrue(title.becomeFirstResponder())
        spin(0.5)
        try type("Only a title")
        try press("Back")
        // The stand-in Mac has no port to answer on: it is back for this look.
        client.status = .live
        spin(0.3)
        try press("Plan it")
        spin(until: { said().contains(IdeaBarRule.needsThought) })
        XCTAssertTrue(said().contains(IdeaBarRule.needsThought), "\(said())")
    }

    // MARK: - Plan it now

    private func planning() throws {
        client.standForTests(record: try record())
        client.snapshot.board = board()
        client.status = .live
        stash { _ in }
        try composer()
    }

    func testUndoSendsNothing() throws {
        try planning()
        try press("Plan it now")
        XCTAssertNotNil(presses.current)
        XCTAssertFalse(try draftFile().open)
        try press("Undo")
        XCTAssertNil(presses.current)
        presses.flush()
        XCTAssertEqual(written().count, 0)
        XCTAssertTrue(try draftFile().open)
    }

    func testThePageTakenAwayStillSendsTheTypedWordsOnce() throws {
        try planning()
        try press("Plan it now")
        close()
        presses.flush()
        XCTAssertEqual(written().count, 1)
        let fields = try XCTUnwrap(written().first?.fields)
        XCTAssertEqual(fields["title"], "A title")
        XCTAssertEqual(fields["prompt"], "Do the whole thing.")
        XCTAssertEqual(fields["refine"], "true")
        XCTAssertEqual(fields["create_token"], "a1b2c3d4-idea")
        XCTAssertNotNil(outbox.draft, "kept until the Mac has the card")
        XCTAssertFalse(outbox.settleDraft(receipts: client.receipts.receipts, cards: []))
        let id = try XCTUnwrap(written().first?.id)
        client.receipts.accept(id, now: Date().timeIntervalSince1970)
        XCTAssertTrue(outbox.settleDraft(receipts: client.receipts.receipts, cards: []))
        XCTAssertNil(outbox.draft)
    }

    func testARefusalGivesTheBoxesBack() throws {
        try planning()
        try press("Plan it now")
        presses.flush()
        spin()
        spin(until: { !written().isEmpty })
        let id = try XCTUnwrap(written().first?.id)
        client.receipts.refuse(id, detail: "The Mac will not take it.", surfaced: false)
        // The stand-in Mac has no port to answer on: it is back for this look.
        client.status = .live
        spin()
        spin(until: {
            said().contains("The Mac will not take it.") && button("Save for later") != nil
        })
        XCTAssertTrue(said().contains("The Mac will not take it."), "\(said())")
        XCTAssertNotNil(button("Save for later"))
        try press("Plan it now")
        XCTAssertFalse(said().contains("The Mac will not take it."))
    }

    // MARK: - the thought is never dropped

    /// Changed after the write-up, then the page reopened: Save sends it.
    func testAChangedThoughtSurvivesReopeningAndIsSaved() throws {
        stash {
            $0.idea = "Make it blue, and louder."
            $0.writtenFrom = "Make it blue."
        }
        try composer()
        try press("Save")
        let entry = try XCTUnwrap(outbox.entries.first)
        XCTAssertEqual(entry.prompt, "Do the whole thing.\n\nMake it blue, and louder.")
    }

    /// A thought, then Add details, instructions, Back, Save.
    func testDetailsTypedBesideAThoughtKeepBoth() throws {
        stash {
            $0.title = ""
            $0.summary = ""
            $0.prompt = ""
            $0.expanded = false
            $0.idea = "A long thought worth keeping."
        }
        try composer()
        try press("Add details")
        spin(until: { said().contains("Instructions") })
        XCTAssertTrue(said().contains("Instructions"), "\(said())")
        // What the Instructions box would hold, typed on that page.
        spin(until: { self.field(named: "Instructions") != nil })
        let field = try XCTUnwrap(field(named: "Instructions"))
        XCTAssertTrue(field.becomeFirstResponder())
        spin(0.5)
        try type("Start with the list.")
        try press("Back")
        spin(until: { said().contains("New idea") })
        XCTAssertTrue(said().contains("New idea"), "back to the idea: \(said())")
        try press("Save")
        let entry = try XCTUnwrap(outbox.entries.first)
        XCTAssertEqual(entry.prompt,
                       "Start with the list.\n\nA long thought worth keeping.")
    }

    private func field(named name: String) -> UIView? {
        func inputs(_ view: UIView) -> [UIView] {
            (view is UITextInput && view.canBecomeFirstResponder ? [view] : [])
                + view.subviews.flatMap(inputs)
        }
        // Title, What it is, Instructions: the page's order.
        let found = screen.map(inputs) ?? []
        let order = ["Title", "What it is", "Instructions"]
        guard let index = order.firstIndex(of: name), found.count > index else { return nil }
        return found.sorted {
            $0.convert($0.bounds, to: nil).minY < $1.convert($1.bounds, to: nil).minY
        }[index]
    }

    // MARK: - another sheet

    /// The app's own screen, driven by the router as a link drives it.
    private func app() throws {
        client.snapshot = try DemoShotsTests.mainFrame()
        client.status = .live
        client.clock.lastHeard = Date()
        PhoneRouter.shared.forgetSheets()
        try mount(ContentView(client: client, pairing: PairingStore(), outbox: outbox))
        spin(2)
    }

    /// Everything on the sheet in front.
    private func front() -> [String] {
        var top = window?.rootViewController
        while let next = top?.presentedViewController { top = next }
        var out: [String] = []
        if let view = top?.view, top !== window?.rootViewController {
            BoardStageScreenTests.elements(view) {
                if let label = $0.accessibilityLabel { out.append(label) }
            }
        }
        return out
    }

    private func agentLink() throws -> URL {
        let id = try XCTUnwrap(client.snapshot.agents.waiting.first).sessionId
        return try XCTUnwrap(URL(string: "\(FleetLinks.scheme)://fleet?session=\(id)"))
    }

    func testNewCardOverAnOpenSheetWaitsForItAndOpens() throws {
        try app()
        PhoneRouter.shared.open(try agentLink())
        spin(2)
        spin(until: { !front().isEmpty })
        XCTAssertFalse(front().isEmpty, "the agent's sheet is not up")
        XCTAssertFalse(front().contains("New idea"))
        PhoneRouter.shared.openComposer()
        spin(3)
        spin(until: { front().contains("New idea") })
        XCTAssertTrue(front().contains("New idea"), "\(front())")
    }

    func testALinkOverTheNewIdeaKeepsItAndShowsItsScreen() throws {
        try app()
        PhoneRouter.shared.openComposer()
        spin(2)
        spin(until: { front().contains("New idea") })
        XCTAssertTrue(front().contains("New idea"), "\(front())")
        try type("Keep me")
        PhoneRouter.shared.open(try agentLink())
        spin(3)
        spin(until: { !front().isEmpty && !front().contains("New idea") })
        XCTAssertFalse(front().isEmpty, "the link's screen is not up")
        XCTAssertFalse(front().contains("New idea"), "\(front())")
        let draft = try draftFile()
        XCTAssertEqual(draft.idea, "Keep me")
        XCTAssertFalse(draft.open)
    }

    // MARK: - a presenter that goes

    /// The plus on the Menu page: the link closes the Menu under the sheet,
    /// and its own screen must still come, this time and the next.
    func testALinkOverTheMenusNewIdeaStillShowsItsScreen() throws {
        try app()
        PhoneRouter.shared.open(try XCTUnwrap(URL(string: "\(FleetLinks.scheme)://menu")))
        var plus: [NSObject] = []
        try spin(until: {
            plus = []
            BoardStageScreenTests.elements(try XCTUnwrap(window)) {
                if $0.accessibilityLabel == "New card" { plus.append($0) }
            }
            return plus.count == 1
                && said().contains { $0.contains("Open terminals on your Mac") }
        })
        // The root under the Menu is out of the tree: this plus is the Menu's.
        XCTAssertEqual(plus.count, 1)
        XCTAssertTrue(said().contains { $0.contains("Your Mac") },
                      "the Menu is not up: \(said())")
        XCTAssertTrue(try XCTUnwrap(plus.last).accessibilityActivate())
        spin(until: { front().contains("New idea") })
        XCTAssertTrue(front().contains("New idea"), "\(front())")
        spin(1)
        PhoneRouter.shared.open(try agentLink())
        spin(until: { !front().isEmpty && !front().contains("New idea") })
        spin(1)
        XCTAssertFalse(front().isEmpty, "the link's screen is not up")
        XCTAssertFalse(front().contains("New idea"), "\(front())")
        XCTAssertFalse(PhoneRouter.shared.heldSheets.contains(PhoneRouter.ideaSheet),
                       "\(PhoneRouter.shared.heldSheets)")
    }

    func testForgettingThePhoneLetsGoOfTheSheets() throws {
        try app()
        PhoneRouter.shared.openComposer()
        spin(2)
        spin(until: { PhoneRouter.shared.heldSheets.contains(PhoneRouter.ideaSheet) })
        XCTAssertTrue(PhoneRouter.shared.heldSheets.contains(PhoneRouter.ideaSheet))
        PhoneRouter.shared.forget()
        XCTAssertTrue(PhoneRouter.shared.heldSheets.isEmpty)
        var opened = false
        PhoneRouter.shared.whenSheetGone { opened = true }
        XCTAssertTrue(opened)
    }

    // MARK: - an idea and nothing else

    func testDetailsOnlyOpenedStillReopensOnTheThought() throws {
        stash {
            $0.title = ""
            $0.summary = ""
            $0.prompt = ""
            $0.expanded = true
            $0.idea = "Only a thought"
        }
        try composer()
        spin(until: { said().contains("New idea") && said().contains("Only a thought") })
        XCTAssertTrue(said().contains("New idea"), "\(said())")
        XCTAssertTrue(said().contains("Only a thought"), "\(said())")
        XCTAssertNil(button("Save for later"))
    }
}
