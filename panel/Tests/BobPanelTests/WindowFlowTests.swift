import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// What the frame does with a press, on the mounted view with a client that
/// was never started: Escape, Back, the opening rule, ⌘F, a refused open.
@MainActor
final class WindowFlowTests: XCTestCase {
    private var client: DaemonClient!
    private var keys: KeyRouter!
    private var focus: FocusRouter!
    private var nav: WindowNav!
    private var window: DemoWindow!
    private var chosen = ""

    override func setUp() async throws {
        _ = NSApplication.shared
        chosen = MissionTabChoice.shared.selected
        MissionTabChoice.shared.selected = ""
    }

    override func tearDown() async throws {
        window?.close()
        window = nil
        FirstVisitGate.shared.pending = nil
        MissionTabChoice.shared.selected = chosen
        MissionTabChoice.shared.flipped = false
        CommandPaletteKeys.isOpen = false
        DemoWindow.stopAccessibility()
    }

    private func mount(width: CGFloat = 1_280, height: CGFloat = 800) throws {
        client = try crowdedClient()
        client.snapshot.mission.tabs = [
            MissionTab(id: "chief", alive: true, chief: true),
            MissionTab(id: "support", alive: true, support: true),
        ]
        keys = KeyRouter()
        focus = FocusRouter()
        nav = WindowNav()
        nav.go(.board)
        let client = client!, keys = keys!, focus = focus!, nav = nav!
        window = DemoWindow(size: NSSize(width: width, height: height)) {
            PanelView(client: client, keys: keys, focus: focus, board: BoardState(), nav: nav)
        }
        window.settle(0.4)
    }

    private func press(_ intent: TriageIntent) {
        keys.send(intent)
        window.settle(0.3)
    }

    private var openAgentId: String { client.snapshot.agents.running.first?.sessionId ?? "" }

    private func openAgent() {
        nav.openAgent(client.snapshot.agents.running[0].id)
        window.settle(0.3)
    }

    func testEscapeTwiceNeverOpensTheClosedAgentAgain() throws {
        try mount()
        openAgent()
        press(.deselect)
        XCTAssertEqual(nav.spot, WindowSpot(.board))
        for _ in 0..<3 {
            press(.leavePlace)
            XCTAssertNil(nav.spot.agent)
        }
        // …and Escape settles: it does not swing between two places.
        let resting = nav.spot
        press(.leavePlace)
        XCTAssertEqual(nav.spot, resting)
    }

    func testBackToAnAgentThenEscapeClosesItForGood() throws {
        try mount()
        openAgent()
        press(.window(.go(.history)))
        press(.window(.back))
        XCTAssertNotNil(nav.spot.agent)
        press(.deselect)
        XCTAssertNil(nav.spot.agent)
        press(.leavePlace)
        XCTAssertNil(nav.spot.agent)
    }

    /// A real press on a sidebar row: outside a view update, where the tab
    /// choice is heard the moment it is written.
    private func clickRow(_ title: String) throws {
        let row = try XCTUnwrap(window.elements().first {
            $0.accessibilityRole?() == .button
                && ((($0.accessibilityLabel?() ?? nil) ?? "")).hasPrefix(title)
        }, title)
        _ = row.accessibilityPerformPress?()
        window.settle(0.3)
    }

    func testBackFromLeadsReturnsToTheChiefAgent() throws {
        try mount()
        client.snapshot.mission.chiefAsks = [
            ChiefAsk(id: "q1", who: "Vex", question: "Which search do we keep?",
                     options: [.init(label: "Zebra plan")], lane: "blocking"),
        ]
        try clickRow("Chief Agent")
        XCTAssertEqual(nav.spot.place, .chief)
        // His page: Queue and Chat stand in the middle, under the bar.
        let queue = try XCTUnwrap(switchSide("Queue"), "no Queue in the middle")
        XCTAssertEqual(middleChatSelected(), true)
        XCTAssertFalse(asksShown())
        press(queue)
        XCTAssertTrue(asksShown(), "Queue did not show the question")
        try clickRow("Lead Agents")
        XCTAssertEqual(nav.spot.place, .leads)
        press(.window(.back))
        XCTAssertEqual(nav.spot.place, .chief)
        XCTAssertEqual(MissionTabChoice.shared.selected, "chief")
        XCTAssertTrue(asksShown(), "the side picked was not kept")
        // The toolbar's Chat goes back to the conversation.
        press(try XCTUnwrap(chatButtons().first, "no Chat in the bar"))
        XCTAssertFalse(asksShown())
        XCTAssertEqual(middleChatSelected(), true)
    }

    private func labelled(_ match: (String) -> Bool) -> [AnyObject] {
        window.elements().filter {
            $0.accessibilityRole?() == .button
                && match((($0.accessibilityLabel?() ?? nil) ?? ""))
        }.sorted { top($0) > top($1) }
    }

    private func top(_ element: AnyObject) -> CGFloat {
        let frame: NSRect? = element.accessibilityFrame?()
        return frame?.maxY ?? 0
    }

    /// Every "Chat", the highest first: the bar's, then the one over the page.
    private func chatButtons() -> [AnyObject] { labelled { $0 == "Chat" } }

    private func switchSide(_ name: String) -> AnyObject? {
        labelled { $0.hasPrefix(name) }.first
    }

    private func middleChatSelected() -> Bool? {
        let all = chatButtons()
        return all.count == 2 ? all[1].isAccessibilitySelected?() : false
    }

    private func asksShown() -> Bool { !labelled { $0.contains("Zebra plan") }.isEmpty }

    private func press(_ element: AnyObject) {
        _ = element.accessibilityPerformPress?()
        window.settle(0.3)
    }

    /// Picked over Lead Agents, an agent opens where it can be drawn and one
    /// Back returns: the trail holds no step that would send Back forward again.
    func testBackFromAnAgentPickedOverLeadsReturnsToLeads() throws {
        try mount()
        try clickRow("Lead Agents")
        for hosted in [true, false] {
            client.snapshot.agents.running[0].ownTerminal = hosted
            window.settle(0.2)
            requestShowSession(openAgentId)
            window.settle(0.4)
            XCTAssertEqual(nav.spot, WindowSpot(hosted ? .terminals : .board,
                                                agent: client.snapshot.agents.running[0].id))
            press(.window(.back))
            XCTAssertEqual(nav.spot, WindowSpot(.leads))
        }
        // A card's Terminal, then its Chat over the terminal it opened: the
        // page shows the chat, not the terminal asked for before.
        client.snapshot.agents.running[0].ownTerminal = true
        window.settle(0.2)
        func jump(_ door: CardSessionDoors.Door, opens place: WindowPlace) {
            NotificationCenter.default.post(name: .panelShowSession, object: openAgentId,
                                            userInfo: CardSessionDoors.userInfo(door))
            window.settle(0.4)
            XCTAssertEqual(nav.spot, WindowSpot(place, agent: openAgentId))
        }
        jump(.terminal, opens: .terminals)
        jump(.chat, opens: .board)
        XCTAssertEqual(tabShown(), "Chat")
    }

    /// The tab an agent's page has chosen.
    private func tabShown() -> String? {
        window.elements().first {
            let label = ($0.accessibilityLabel?() ?? nil) ?? ""
            return DetailTab.allCases.map(\.title).contains(label)
                && ($0.isAccessibilitySelected?() ?? false)
        }.flatMap { $0.accessibilityLabel?() ?? nil }
    }

    // MARK: - every press opens the session it names

    /// One session a press can name, and where the window must then be.
    private struct Named {
        let name: String
        let session: String
        /// The conversation's tab, `""` for the main one; nil for a plain row.
        let tab: String?
        let place: WindowPlace
    }

    private static let named = [
        Named(name: "Mainlead", session: "s-main", tab: "", place: .leads),
        Named(name: "Charlie", session: "s-charlie", tab: "charlie", place: .leads),
        Named(name: "Chiefly", session: "s-chief", tab: "chief", place: .chief),
        Named(name: "Helpdesk", session: "s-support", tab: "support", place: .support),
        Named(name: "Scoutly", session: "s-scout", tab: "scout", place: .scout),
        Named(name: "Postie", session: "s-delivery", tab: "delivery", place: .delivery),
        Named(name: "Cardy", session: "s-card", tab: nil, place: .board),
    ]

    private func mountEveryKind() throws {
        try mount(width: 1_440, height: 1_800)
        client.snapshot.fleetActivity = FleetActivitySection(
            available: true, stations: [FleetStation(id: "files", label: "files")])
        client.snapshot.mission.available = true
        client.snapshot.mission.alive = true
        client.snapshot.mission.sessionId = "s-main"
        client.snapshot.mission.tabs = [
            MissionTab(id: "chief", sessionId: "s-chief", alive: true, chief: true),
            MissionTab(id: "charlie", sessionId: "s-charlie", alive: true),
            MissionTab(id: "support", sessionId: "s-support", alive: true, support: true),
            MissionTab(id: "scout", sessionId: "s-scout", alive: true, scout: true),
            MissionTab(id: "delivery", sessionId: "s-delivery", alive: true, delivery: true),
        ]
        let project = client.snapshot.board.projects[0].name
        client.snapshot.agents.running += try Self.named.map { one in
            try DemoShotsTests.decode([
                "session_id": one.session, "nickname": one.name, "project": project,
                "origin_by": one.tab == nil ? "card-start" : "mission", "provider": "claude",
                // Charlie has a helper, so he is on the fleet's lists too.
                "subagents": one.name == "Charlie" ? 1 : 0, "alive": true,
            ], as: Agent.self)
        }
        window.settle(0.3)
    }

    /// Where an element is, measured from the window's top-left corner.
    private func place(_ element: AnyObject) -> CGRect? {
        guard let frame: NSRect = element.accessibilityFrame?() else { return nil }
        let outer = window.window.frame
        return CGRect(x: frame.minX - outer.minX, y: outer.maxY - frame.maxY,
                      width: frame.width, height: frame.height)
    }

    /// `open ↗` on a processes row, as a person opens it: clicked, or by the
    /// row's own action, as VoiceOver does. The row reads as one element, so
    /// the small button is looked for along its first line. The Map's faces
    /// carry the same names, so the row is known by its figures.
    private func openRow(_ name: String, spoken: Bool) -> Bool {
        var row: AnyObject?
        PumpWait.until(timeout: 5, step: 0.05) {
            row = window.elements().first {
                let label = ($0.accessibilityLabel?() ?? nil) ?? ""
                return label.hasPrefix("\(name), ") && label.contains("of one core")
            }
            return row != nil
        }
        guard let row, let frame = place(row) else { return missed("no row") }
        if spoken {
            let actions = (row.accessibilityCustomActions?() ?? nil) ?? []
            guard let open = actions.first(where: { $0.name == "open ↗" }) else {
                return missed("no open action")
            }
            if let handler = open.handler { return handler() }
            guard let target = open.target, let selector = open.selector else {
                return missed("an open action that does nothing")
            }
            _ = target.perform(selector, with: open)
            return true
        }
        for x in stride(from: 140.0, through: 300, by: 14) {
            window.click(atTopLeft: CGPoint(x: frame.minX + x, y: frame.minY + 13))
            if nav.spot != WindowSpot(.dashboard) { return true }
        }
        return missed("the row at \(frame) opened nothing")
    }

    /// Why the last press found nothing, said in the failure.
    private var why = ""

    /// Notes what the processes box drew, and where.
    private func missed(_ reason: String) -> Bool {
        let rows = window.elements().compactMap { element -> String? in
            guard let label = element.accessibilityLabel?() ?? nil, label.contains("of one core")
            else { return nil }
            let actions = (element.accessibilityCustomActions?() ?? nil) ?? []
            return "\(label) \(place(element) ?? .zero) \(actions.map(\.name))"
        }
        why = "\(reason); drawn: \(rows)"
        return false
    }

    /// Press the first element that matches, as soon as it is drawn.
    private func pressSoon(_ matches: (String) -> Bool) -> Bool {
        PumpWait.until(timeout: 5, step: 0.05) { window.press(matches) }
    }

    /// Wait for the window to be at the session named, then say where it is.
    private func expect(_ one: Named, _ what: String) {
        PumpWait.until(timeout: 3) {
            one.tab.map { nav.spot == WindowSpot(one.place) && MissionTabChoice.shared.selected == $0 }
                ?? (nav.spot.agent == one.session)
        }
        if let tab = one.tab {
            XCTAssertEqual(nav.spot, WindowSpot(one.place), what)
            XCTAssertEqual(MissionTabChoice.shared.selected, tab, what)
        } else {
            XCTAssertEqual(nav.spot.agent, one.session, what)
        }
    }

    /// The middle of a box's title, whose words are its accessibility value.
    private func heading(_ words: String) -> CGPoint? {
        for element in window.elements() {
            let value: (() -> Any?)? = element.accessibilityValue
            let said = value?() ?? nil
            guard ((said as? NSAttributedString)?.string ?? said as? String)?.contains(words) == true,
                  let frame = place(element) else { continue }
            return CGPoint(x: frame.midX, y: frame.midY)
        }
        return nil
    }

    /// With the Delivery Agent's tab chosen last, every kind of row and link
    /// opens the session it names, whichever page it is pressed from.
    func testEveryPressOpensTheSessionItNames() throws {
        XCTAssertTrue(URLProtocol.registerClass(CensusProtocol.self))
        defer { URLProtocol.unregisterClass(CensusProtocol.self) }
        CensusProtocol.sessions = []
        try mountEveryKind()

        func post(_ name: Foundation.Notification.Name, _ object: Any?,
                  _ info: [String: Any]? = nil) {
            NotificationCenter.default.post(name: name, object: object, userInfo: info)
        }
        // A Lead in an extra tab, a standing agent and a card agent: the kinds
        // a press tells apart. `a link` alone walks every place.
        let some = Self.named.filter { ["Charlie", "Chiefly", "Cardy"].contains($0.name) }
        let ways: [(way: String, from: WindowPlace, who: [Named], press: (Named) throws -> Bool)] = [
            ("using this Mac", .dashboard, some, { one in
                self.client.snapshot.vitals = try DemoShotsTests.decode([
                    "available": true,
                    "top": [["session_id": one.session, "cpu_pct": 9, "cpu_core_pct": 90,
                             "ram_mb": 400, "processes": 3]],
                ], as: VitalsSection.self)
                defer { self.client.snapshot.vitals = VitalsSection() }
                return self.pressSoon { $0.hasPrefix("\(one.name), ") && $0.contains("of one core") }
            }),
            ("what is using this Mac", .dashboard, some, { one in
                var title: CGPoint?
                PumpWait.until(timeout: 5, step: 0.05) {
                    title = self.heading("what is using this Mac")
                    return title != nil
                }
                self.window.click(atTopLeft: try XCTUnwrap(title))
                return self.openRow(one.name, spoken: one.name == "Chiefly")
            }),
            // Its row alone is on the fleet, stopped at a prompt.
            ("the waiting list", .library, [Self.named[0]] + some, { one in
                let kept = self.client.snapshot
                var asking = kept
                asking.board.cards = []
                asking.board.mergeTrips = []
                asking.notifications = []
                asking.agents.waiting = []
                asking.agents.sleeping = []
                asking.agents.running = kept.agents.running.filter { $0.sessionId == one.session }
                asking.permissions = [try DemoShotsTests.decode([
                    "request_id": "ask-\(one.session)", "session_id": one.session,
                    "tool_name": "Bash",
                ], as: PermissionPrompt.self)]
                // A new stamp, so the panel says how many wait once it has
                // this picture; the old one stays away until the press landed.
                asking.generatedAt += 1
                self.client.snapshot = asking
                defer {
                    self.client.snapshot = kept
                    PumpWait.until(timeout: 3) { self.nav.commandState.needs != 1 }
                }
                guard PumpWait.until(timeout: 5, { self.nav.commandState.needs == 1 })
                else { return false }
                self.keys.send(.window(.nextWaiting))
                PumpWait.until(timeout: 3) { self.nav.spot != WindowSpot(.library) }
                return true
            }),
            ("the Map", .dashboard, some, { one in
                self.pressSoon { $0.contains("\(one.name), ") && !$0.contains("of one core") }
            }),
            ("a banner", .library, some, { one in self.focus.send(one.session); return true }),
            ("a link", .library, Self.named, { one in requestShowSession(one.session); return true }),
            ("a jump to its terminal", .history, some, { one in
                post(.panelShowSession, one.session, ["terminal": true]); return true
            }),
            ("the collaboration map", .board, some, { one in
                post(.panelShowSession, one.session, ["provider": "claude", "helper": ""]); return true
            }),
            ("Find anything", .library, some, { one in
                self.keys.send(.window(.find))
                guard PumpWait.until(timeout: 5, {
                    self.window.window.firstResponder is NSTextView
                }), let field = self.window.window.firstResponder as? NSTextView else { return false }
                field.insertText(one.name, replacementRange: NSRange(location: 0, length: 0))
                self.window.settle(0.1)
                CommandPaletteKeys.perform(.choose)
                self.window.settle(0)
                // Nothing found leaves the list open: shut it, or the next
                // Find would.
                if CommandPaletteKeys.isOpen { CommandPaletteKeys.perform(.close) }
                return true
            }),
        ]
        for (way, from, who, act) in ways {
            // The large box stands in for the small one once it is answered.
            CensusProtocol.sessions = way == "what is using this Mac" ? who.map(\.session) : []
            for one in who {
                // Off the page first, so each press meets it freshly opened.
                nav.go(from == .library ? .history : .library)
                PumpWait.turn(0.05)
                nav.go(from)
                PumpWait.turn(0.05)
                MissionTabChoice.shared.selected = "delivery"
                let what = "\(way): \(one.name)"
                why = ""
                let pressed = try act(one)
                XCTAssertTrue(pressed, "\(what) could not be pressed. \(why)")
                expect(one, what)
            }
        }
        CensusProtocol.sessions = []

        // The tiles beside the Chief Agent: everybody but himself.
        if !nav.column.isOpen(.chief) { nav.column.toggle(.chief, overlay: false) }
        AgentsColumnState.shared.open = Set(AgentGroup.allCases)
        defer { AgentsColumnState.shared.open = [] }
        // A tile tells a Lead, a Support Agent and any other session apart.
        for one in Self.named where ["Charlie", "Helpdesk", "Scoutly", "Cardy"].contains(one.name) {
            nav.go(.chief)
            MissionTabChoice.shared.selected = "chief"
            PumpWait.turn(0.05)
            XCTAssertTrue(pressSoon { $0.hasPrefix("\(one.name), ") }, "tile: \(one.name)")
            expect(one, "tile: \(one.name)")
        }

        // A message not sent opens the chat it was written in, and its chat
        // rather than its terminal. Charlie's was kept under his tab's name.
        let preference = client.context.settings.commChat
        for one in Self.named {
            nav.go(.library)
            MissionTabChoice.shared.selected = "delivery"
            MissionTabChoice.shared.flipped = ChiefPlacement.flippedForTerminal(preference: preference)
            ChatNames.open(one.tab == "charlie" ? ChatUnsent.lead("charlie") : one.session,
                           client: client)
            expect(one, "a message not sent: \(one.name)")
            if one.tab != nil {
                XCTAssertTrue(CommChat.showsChat(preference: preference, phone: false,
                                                 flipped: MissionTabChoice.shared.flipped), one.name)
            }
        }

        // The talk bubble: the words went to the main Lead, or to the Chief.
        for (whom, tab, place) in [(nil, "", WindowPlace.leads), ("chief", "chief", .chief)] {
            nav.go(.library)
            MissionTabChoice.shared.selected = "delivery"
            post(.panelOpenComm, whom)
            PumpWait.until(timeout: 3) { nav.spot == WindowSpot(place) }
            XCTAssertEqual(MissionTabChoice.shared.selected, tab)
            XCTAssertEqual(nav.spot, WindowSpot(place))
        }

        // A session nothing lists leaves the window where it was.
        nav.go(.library)
        requestShowSession("s-gone")
        post(.panelShowSession, "s-gone", ["terminal": true])
        window.settle(0.3)
        XCTAssertEqual(nav.spot, WindowSpot(.library))

        let closed = "This conversation has closed."
        // A conversation closed meanwhile:
        func close(_ tab: String) {
            client.snapshot.mission.tabs.removeAll { $0.id == tab }
            PumpWait.turn(0.1)
        }
        func show(_ session: String, at place: WindowPlace) {
            requestShowSession(session)
            PumpWait.until(timeout: 3) { nav.spot == WindowSpot(place) }
            PumpWait.turn(0.1)
        }
        func saysClosed() -> Bool {
            PumpWait.until(timeout: 5, step: 0.05) { window.words().contains(closed) }
        }
        show("s-delivery", at: .delivery)
        nav.go(.history)
        close("delivery")
        press(.window(.back))
        // …the Delivery Agent's says itself that he is not running…
        XCTAssertEqual(nav.spot, WindowSpot(.delivery))
        nav.go(.library)
        // …or, on Lead Agents, says so and offers no other Lead's composer…
        show("s-charlie", at: .leads)
        XCTAssertTrue(PumpWait.until(timeout: 3) { nav.commandState.closableTab })
        XCTAssertFalse(window.words().contains(closed))
        nav.go(.history)
        close("charlie")
        press(.window(.back))
        XCTAssertEqual(nav.spot, WindowSpot(.leads))
        XCTAssertTrue(saysClosed())
        XCTAssertFalse(nav.commandState.closableTab, "⌘W aims at no other Lead")
        // …and so does one that closes while it is on show.
        show("s-support", at: .support)
        close("support")
        XCTAssertTrue(saysClosed())
        XCTAssertEqual(nav.spot, WindowSpot(.support))
    }

    func testAMoveAskedForWhileAwayBeatsTheOpeningRule() throws {
        try mount()
        nav.noteAway()
        nav.go(.history)
        focus.noteShown()
        window.settle(0.3)
        XCTAssertEqual(nav.spot.place, .history)
        // Nobody asked: something waits, so the Dashboard.
        nav.noteSeen()
        nav.noteAway()
        focus.noteShown()
        window.settle(0.3)
        XCTAssertEqual(nav.spot.place, .dashboard)
    }

    func testAConversationThatEndedByItselfIsNoMove() {
        let nav = WindowNav()
        nav.go(.sessions)
        nav.openAgent("one")
        let moves = nav.moves
        nav.closeAgent(byPerson: false)
        XCTAssertEqual(nav.moves, moves)
        XCTAssertNil(nav.spot.agent)
        nav.openAgent("two")
        nav.closeAgent()
        XCTAssertEqual(nav.moves, moves + 2)
        // Neither closed conversation is a step.
        nav.back()
        XCTAssertNil(nav.spot.agent)
    }

    func testCommandFOpensFindWhereTheToolbarDrawsNoSearchField() throws {
        // Docked column and full sidebar: the toolbar is compact on its own.
        try mount(width: 1_100, height: 700)
        if !nav.column.shown(.board, overlay: false) { nav.toggleColumn(overlay: false) }
        window.settle(0.3)
        XCTAssertTrue(nav.toolbarCompact)
        XCTAssertFalse(nav.sidebarFolded)
        // The Board keeps its own search there too.
        press(.window(.searchView))
        XCTAssertFalse(CommandPaletteKeys.isOpen)
        nav.go(.history)
        window.settle(0.3)
        press(.window(.searchView))
        XCTAssertTrue(CommandPaletteKeys.isOpen)
    }

    func testARefusedSupportOpenSaysSo() throws {
        try mount()
        client.snapshot.mission.tabs = []
        PanelPlacement.saveAgentsVisited([])
        window.settle(0.2)
        press(.window(.go(.support)))
        window.settle(0.8)
        // A person's first start is asked before anything is opened.
        let ask = try XCTUnwrap(FirstVisitGate.shared.pending)
        XCTAssertEqual(ask.place, .support)
        XCTAssertTrue((nav.agentNotes[.support] ?? "").isEmpty)
        FirstVisitGate.shared.confirm(ask)
        window.settle(0.8)
        XCTAssertFalse((nav.agentNotes[.support] ?? "").isEmpty)
    }

    func testTheMorePickerClaimsTheKeys() throws {
        try mount()
        XCTAssertFalse(ProjectPickerKeys.isOpen)
        press(.window(.pickProject))
        XCTAssertTrue(ProjectPickerKeys.isOpen)
        window.close()
        window.settle(0.2)
        window = nil
        ProjectPickerKeys.isOpen = false
    }

    func testAFloatingColumnClosesWhenTheWindowWidens() throws {
        try mount(width: 1_000, height: 700)
        press(.window(.column))
        XCTAssertTrue(nav.column.overlayOpen)
        nav.bandsChanged(WindowLayout.bands(width: 1_280))
        XCTAssertFalse(nav.column.overlayOpen)
    }

    /// Something that holds the caret as a hosted terminal does.
    private final class Caret: NSView {
        override var acceptsFirstResponder: Bool { true }
    }

    private func takeCaret() -> Caret {
        window.window.identifier = NSUserInterfaceItemIdentifier("bob-panel")
        let caret = Caret(frame: NSRect(x: 0, y: 0, width: 4, height: 4))
        window.host.addSubview(caret)
        XCTAssertTrue(window.window.makeFirstResponder(caret))
        return caret
    }

    func testFindTakesTheCaretAndAPlainCloseGivesItBack() throws {
        try mount()
        let caret = takeCaret()
        press(.window(.find))
        XCTAssertFalse(window.window.firstResponder === caret)
        press(.window(.find))
        XCTAssertTrue(window.window.firstResponder === caret)
    }

    func testChoosingAnEntryThatMovesDoesNotGiveTheCaretBack() throws {
        try mount()
        let caret = takeCaret()
        press(.window(.find))
        CommandPaletteKeys.perform(.down)
        CommandPaletteKeys.perform(.down)
        window.settle(0.2)
        CommandPaletteKeys.perform(.choose)
        window.settle(0.4)
        XCTAssertNotEqual(nav.spot.place, .board)
        XCTAssertFalse(window.window.firstResponder === caret)
    }
}

/// The frame's rules behind the same fixes.
@MainActor
final class WindowFixRuleTests: XCTestCase {
    func testAPickedAgentOpensOnlyWhereItIsDrawn() {
        for place in WindowPlace.allCases {
            let page = RailLayout.page(for: place) != nil
            XCTAssertEqual(PanelView.placeForAgent(from: place, hosted: true),
                           place.isTerminalPlace ? .terminals : page ? .board : place)
            XCTAssertEqual(PanelView.placeForAgent(from: place, hosted: false),
                           place.isTerminalPlace || page ? .board : place)
            // A card's two jumps. Chat is the agent's page, which alone draws
            // one; Terminal is that page's tab or the Terminals view.
            let chat = WindowSpot(PanelView.placeForAgent(from: place, hosted: true, chat: true),
                                  agent: "a")
            XCTAssertEqual(RailLayout.pane(for: chat), .detail("a"), "\(place)")
            let terminal = WindowSpot(PanelView.placeForAgent(from: place, hosted: true), agent: "a")
            XCTAssertTrue(terminal.place == .terminals || RailLayout.pane(for: terminal) == .detail("a"),
                          "\(place)")
        }
    }

    /// The move a menu press asks for is counted as the menu's, not a key's.
    func testAMenuPressIsNotCountedAsAKey() {
        let keys = KeyRouter()
        keys.send(.window(.go(.board)))
        XCTAssertEqual(PanelUsage.shared.freshStamp(), .key)
        keys.send(.window(.go(.board)), fromMenu: true)
        XCTAssertEqual(PanelUsage.shared.freshStamp(), .menu)
    }

    func testClosingAnAgentLeavesItOnNeitherStack() {
        let board = WindowSpot(.board), a = WindowSpot(.board, agent: "a")
        var trail = WindowTrail()
        trail.visit(from: board, to: a)
        trail.visit(from: a, to: WindowSpot(.history))
        trail.visit(from: WindowSpot(.history), to: a)
        trail.close(a, showing: board)
        XCTAssertFalse(trail.backStack.contains(a))
        XCTAssertNotEqual(trail.backStack.last, board)
    }

    func testBeforeTheFirstPictureNothingSaysAllClearOrLive() {
        XCTAssertEqual(WindowToolbar.pill(link: .connecting, needs: 0), .connecting)
        XCTAssertEqual(LookPill(kind: .connecting, action: {}).words, "Connecting…")
        XCTAssertEqual(WindowToolbar.detail(shown: [], order: [], link: .connecting),
                       "All projects")
        // Another program holds the port: neither clear nor live.
        XCTAssertEqual(WindowToolbar.pill(link: .live, needs: 0, blocked: true),
                       .notAnswering("Not connected"))
        XCTAssertEqual(WindowToolbar.detail(shown: [], order: [], link: .live,
                                            blocked: true),
                       "All projects · not connected")
    }

    func testThePhoneLinkBannerSaysSinceWhen() throws {
        let client = DaemonClient()
        var snapshot = try madeUpSnapshot()
        snapshot.devices.awayOutage = try DemoShotsTests.decode(
            ["line": "The away link is down.", "since": snapshot.generatedAt - 7_200],
            as: AwayOutage.self)
        client.snapshot = snapshot
        let banner = WindowBannerRules.all(WindowBanners(client: client).facts)
            .first { $0.id == "phone_link" }
        let since = try XCTUnwrap(banner).detail
        XCTAssertTrue(since.hasPrefix("Since ") && since.contains("2h"), since)

        var facts = WindowBannerRules.Facts()
        facts.phoneLine = "The away link is down."
        facts.phoneSince = "Since 14:02 · 2h"
        XCTAssertEqual(WindowBannerRules.all(facts).first?.detail, "Since 14:02 · 2h")
        facts = WindowBannerRules.Facts()
        facts.openRefusal = "No."
        XCTAssertEqual(WindowBannerRules.all(facts).first?.title, "No.")
    }

    func testOnlyARefusalByMacOSSaysNotificationsAreOff() {
        let client = DaemonClient()
        for (status, says) in [("unknown", false), ("authorized", false), ("denied", true)] {
            client.context.settings.notificationStatus = status
            let banner = WindowBannerRules.all(WindowBanners(client: client).facts)
                .first { $0.id == "notifications_off" }
            XCTAssertEqual(banner != nil, says, status)
            if let banner {
                XCTAssertEqual(banner.buttons.map(\.action), [.notificationSettings])
            }
        }
    }

    func testAQuitWaitsForAHeldPressToGoAndNoLonger() async throws {
        var sent = false
        LookPresses(seconds: 60) { _ in }.press(id: "x", words: "x", counts: nil) {
            LastSends.run {
                try? await Task.sleep(nanoseconds: 100_000_000)
                sent = true
            }
        }
        // Flushed, as quitting does.
        let presses = LookPresses(seconds: 60) { _ in }
        presses.press(id: "y", words: "y", counts: nil) {
            LastSends.run {
                try? await Task.sleep(nanoseconds: 100_000_000)
                sent = true
            }
        }
        presses.flush()
        XCTAssertEqual(LastSends.count, 1)
        let done = expectation(description: "settled")
        LastSends.settle { done.fulfill() }
        await fulfillment(of: [done], timeout: 2)
        XCTAssertTrue(sent)
        XCTAssertEqual(LastSends.count, 0)

        // Held open until the test lets it go, so no clock decides this.
        var release = false
        LastSends.run {
            while !release { try? await Task.sleep(nanoseconds: 10_000_000) }
        }
        let gaveUp = expectation(description: "bounded")
        LastSends.settle(within: 0.05) { gaveUp.fulfill() }
        await fulfillment(of: [gaveUp], timeout: 10)
        XCTAssertEqual(LastSends.count, 1)
        release = true
        let letGo = expectation(description: "let go")
        LastSends.settle(within: 10) { letGo.fulfill() }
        await fulfillment(of: [letGo], timeout: 20)
        XCTAssertEqual(LastSends.count, 0)
        XCTAssertLessThan(LastSends.limit, PanelExit.backstopSeconds)
    }

    func testMenuKeysAreGreyedUnderASheetAndAPressMarksARequest() throws {
        _ = NSApplication.shared
        func offscreen() -> NSWindow {
            let window = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000, width: 200, height: 200),
                                  styleMask: [.titled], backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            return window
        }
        let main = offscreen(), sheet = offscreen()
        let nav = WindowNav()
        let menus = WindowMenus(nav: nav, keys: KeyRouter(), window: { main }, show: {})
        menus.keyWindow = { main }
        let view = menus.viewMenu()
        menus.refresh()
        let first = try XCTUnwrap(view.items.first)
        XCTAssertEqual(first.keyEquivalent, "1")
        nav.noteSeen()
        nav.noteAway()
        _ = NSApp.sendAction(try XCTUnwrap(first.action), to: first.target, from: first)
        XCTAssertTrue(nav.openOnShow(needs: 1))
        main.orderBack(nil)
        main.beginSheet(sheet)
        defer { main.endSheet(sheet); main.close() }
        RunLoop.main.run(until: Date().addingTimeInterval(0.2))
        XCTAssertNotNil(main.attachedSheet)
        menus.refresh()
        XCTAssertTrue(view.items.allSatisfy { $0.keyEquivalent.isEmpty })
    }

    /// A pop-up of the main window gets its own keys: Return and Escape
    /// answer the tab's question instead of jumping to an agent, and the
    /// caret comes back where it was once it closes.
    func testAPopUpKeepsItsKeysAndGivesTheCaretBack() throws {
        _ = NSApplication.shared
        let main = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000, width: 300, height: 200),
                            styleMask: [.titled], backing: .buffered, defer: false)
        main.isReleasedWhenClosed = false
        let field = NSTextField(frame: NSRect(x: 10, y: 10, width: 100, height: 22))
        main.contentView?.addSubview(field)
        main.orderBack(nil)
        main.makeFirstResponder(field)
        let caret = main.firstResponder
        let popover = NSPopover()
        popover.animates = false
        let content = NSViewController()
        content.view = NSView(frame: NSRect(x: 0, y: 0, width: 100, height: 60))
        popover.contentViewController = content
        popover.show(relativeTo: field.bounds, of: field, preferredEdge: .maxY)
        RunLoop.main.run(until: Date().addingTimeInterval(0.3))
        let popup = try XCTUnwrap(content.view.window)
        XCTAssertTrue(KeyRouter.popupKeepsKeys(popup, main: main))
        XCTAssertFalse(KeyRouter.popupKeepsKeys(main, main: main))
        XCTAssertFalse(KeyRouter.popupKeepsKeys(nil, main: main))
        popover.close()
        RunLoop.main.run(until: Date().addingTimeInterval(0.3))
        XCTAssertTrue(main.firstResponder === caret)
        main.close()
        let source = try String(contentsOfFile: #filePath.replacingOccurrences(
            of: "Tests/BobPanelTests/WindowFlowTests.swift",
            with: "Sources/BobPanel/KeyMonitor.swift"), encoding: .utf8)
        let rung = try XCTUnwrap(source.range(of: "popupKeepsKeys(event.window"))
        let terminal = try XCTUnwrap(source.range(of: "self.keys.terminalFocused ||"))
        XCTAssertLessThan(rung.lowerBound, terminal.lowerBound,
                          "above the terminal and triage rungs")
    }

    func testFullScreenPutsTheEmptyToolbarAway() {
        _ = NSApplication.shared
        let window = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000, width: 200, height: 200),
                              styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.toolbar = NSToolbar(identifier: "bob-full-screen-test")
        FullScreenToolbar.set(window, fullScreen: true)
        XCTAssertEqual(window.toolbar?.isVisible, false)
        FullScreenToolbar.set(window, fullScreen: false)
        XCTAssertEqual(window.toolbar?.isVisible, true)
    }
}

/// Answers `GET /api/processes` with one group per session asked for, and
/// everything else with 503, so nothing leaves the test.
private final class CensusProtocol: URLProtocol {
    nonisolated(unsafe) static var sessions: [String] = []

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let sessions = Self.sessions
        let served = request.url?.path == "/api/processes" && !sessions.isEmpty
        let groups = sessions.map { ["kind": "session", "key": $0, "cpu": 80, "ram_mb": 300,
                                     "count": 1] as [String: Any] }
        let body = served ? (try? JSONSerialization.data(
            withJSONObject: ["available": true, "cores": 8, "groups": groups])) ?? Data() : Data()
        let response = HTTPURLResponse(url: request.url ?? URL(fileURLWithPath: "/"),
                                       statusCode: served ? 200 : 503, httpVersion: "HTTP/1.1",
                                       headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: body)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
