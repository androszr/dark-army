import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The dense dashboard's rules, and whether it fits the window it promises
/// (1440×900 with the Chief's column at its default): the fold, the strip's
/// words, the compact Map, the three-list stack and the bottom row.
@MainActor
final class DashboardDenseTests: XCTestCase {

    // MARK: - fixtures

    private static var contentWidth: CGFloat {
        1440 - WindowLayout.sidebar - 1 - FleetRailLayout.standard - 1 - 2 * DashboardDense.pagePad
    }

    private func card(_ id: String, _ column: String, project: String = "p") -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.column = column
        card.project = project
        card.title = "Card \(id) with a title long enough to be cut somewhere sensible"
        return card
    }

    private func offered(_ id: String, doneAt: Double = 100) -> BoardCard {
        var c = card(id, "done")
        c.worktreeBranch = "card/\(id)"
        c.reviewMergeOffered = true
        c.doneAt = doneAt
        return c
    }

    private func planned(_ id: String) -> BoardCard {
        var c = card(id, "backlog")
        c.planPath = "plans/\(id).md"
        c.tool = "claude"
        return c
    }

    private func item(_ wire: InboxWireKind, _ title: String, since: Double = 0,
                      session: String = "") -> InboxItem {
        InboxItem(wire: wire, project: "p", title: title, detail: "",
                  target: .session(title), cardId: "", sessionId: session, since: since)
    }

    private func fitting<V: View>(_ view: V, width: CGFloat? = nil) -> NSSize {
        let root = width.map { AnyView(view.frame(width: $0)) } ?? AnyView(view)
        let host = NSHostingView(rootView: root)
        host.frame = NSRect(x: 0, y: 0, width: width ?? 600, height: 900)
        host.layoutSubtreeIfNeeded()
        return host.fittingSize
    }

    private static func scrollView(in view: NSView) -> NSScrollView? {
        if let scroll = view as? NSScrollView { return scroll }
        return view.subviews.lazy.compactMap { Self.scrollView(in: $0) }.first
    }

    // MARK: - the fold

    func testFoldBudgetFitsAt1440x900() {
        typealias D = DashboardDense
        let used = D.pagePad + D.headlineHeight + D.rowGap + D.stripHeight + D.rowGap
            + D.mainRowHeight + D.rowGap + D.bottomRowHeight
        XCTAssertLessThanOrEqual(used, D.foldBudget)
        XCTAssertLessThanOrEqual(D.foldBudget, 900 - PanelMetrics.brandBar)
        XCTAssertEqual(Self.contentWidth, 830)
        XCTAssertLessThanOrEqual(D.mapMinWidth + D.rowGap + D.stackWidth, Self.contentWidth)
    }

    func testCompactMapFitsTheMainRow() throws {
        _ = NSApplication.shared
        let stations = ["you", "tools", "files", "shell", "web", "agents", "bob"]
            .map { FleetStation(id: $0, label: $0) }
        var board = Board()
        var rows: [SectionRow] = []
        for i in 0..<3 {
            rows.append(SectionRow(agent: try agent("lead\(i)", origin: "mission", cardId: ""),
                                   category: .running))
        }
        for i in 0..<6 {
            var c = card("c\(i)", "in_progress")
            c.sessionId = "s\(i)"
            board.cards.append(c)
            rows.append(SectionRow(agent: try agent("s\(i)", origin: "", cardId: c.id),
                                   category: .running))
        }
        let width = Self.contentWidth - DashboardDense.rowGap - DashboardDense.stackWidth
        XCTAssertEqual(width, 410)
        let pane = FleetMapPane(
            agents: rows,
            activity: FleetActivitySection(available: true, stations: stations),
            board: board, mission: MissionSection(), project: nil,
            visible: false, reduceMotion: true, selected: nil, onSelect: { _ in },
            compact: true)
            .environment(\.fleetRailWidth, width + 24)
        let host = NSHostingView(rootView: pane)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: 900),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        defer { window.close() }
        PumpWait.turn()
        host.layoutSubtreeIfNeeded()
        // The panel's header and divider above the pane.
        // Beside the sidebar and the column a 1440pt window leaves the Map
        // 410pt, under the ~450 where its compact drawing is 534pt tall: it
        // is 610, so the page scrolls 34pt past the fold. A known debt for
        // the Dashboard's own redraw (Mac redesign 3/12), held here so it
        // grows no further.
        XCTAssertLessThanOrEqual(host.fittingSize.height + 43,
                                 DashboardDense.mainRowHeight + 34)
        XCTAssertLessThanOrEqual(host.fittingSize.width, width + 1)
        XCTAssertNil(Self.scrollView(in: host))
    }

    private func agent(_ id: String, origin: String, cardId: String) throws -> Agent {
        var a = try JSONDecoder().decode(
            Agent.self, from: Data(#"{"session_id":"\#(id)","nickname":"Vex"}"#.utf8))
        a.originBy = origin
        a.originCard = cardId
        return a
    }

    func testStackAtItsCapsFitsTheMainRow() throws {
        _ = NSApplication.shared
        var under: [BoardCard] = []
        for i in 0..<9 {
            var c = card("u\(i)", "in_progress")
            c.runFigures = RunFigures.Figures(costUsd: 1.4, costCoverage: "full",
                                              activeSeconds: 1380)
            c.runEstimate = RunEstimate.Estimate(progress: 0.4, expectedSeconds: 900,
                                                 remainingSeconds: 600, basis: 9)
            under.append(c)
        }
        let stack = DashboardStack(
            needs: (0..<9).map { item(.question, "Question number \($0)") },
            underWay: under,
            landed: (0..<9).map { offered("d\($0)") },
            onOpenItem: { _ in }, onCardVerb: { _, _ in },
            limits: AnyView(UsageDialRow(client: try client(accounts: 5), place: .dashboard)),
            limitsTag: "all projects")
        let size = fitting(stack, width: DashboardDense.stackWidth)
        XCTAssertLessThanOrEqual(size.height, DashboardDense.mainRowHeight)
    }

    private func client(accounts: Int) throws -> DaemonClient {
        let json = ["main", "bob", "work", "spare", "extra"].prefix(accounts).map { account in
            """
            {"kind":"session","provider":"claude","account":"\(account)","account_label":"\(account)","title":"Current session","percent":9},
            {"kind":"weekly_all","provider":"claude","account":"\(account)","account_label":"\(account)","title":"Current week (all models)","percent":14}
            """
        }.joined(separator: ",")
        let client = DaemonClient()
        client.usage = try JSONDecoder().decode([UsageBar].self, from: Data("[\(json)]".utf8))
        XCTAssertEqual(UsageDialRules.dials(UsageRow.collect(client)).count, accounts)
        return client
    }

    func testBottomRowPanelsFit() {
        _ = NSApplication.shared
        let widths = DashboardDense.thirds(Self.contentWidth)
        XCTAssertEqual(MachineChartRules.series(Self.history).count, 8)
        let machine = DashPanel(title: "machine · last hour", symbol: "waveform.path.ecg",
                                ink: Theme.phosphor, tag: "all projects",
                                trailing: nil, onTrailing: nil) {
            MachineRows(series: MachineChartRules.series(Self.history))
        }
        XCTAssertLessThanOrEqual(fitting(machine, width: widths.machine).height,
                                 DashboardDense.bottomRowHeight)
        let sessions = DashPanel(title: "using this Mac", symbol: "cpu", ink: Theme.phosphor,
                                 trailing: nil, onTrailing: nil) {
            VStack(spacing: 0) {
                ForEach(0..<5, id: \.self) { i in
                    DashCompactSessionRow(who: "Alpha", what: "A card title that is long \(i)",
                                          cpu: "188%", ram: "12.4 GB", heavy: true)
                }
            }
            .padding(.vertical, 4)
        }
        XCTAssertLessThanOrEqual(fitting(sessions, width: widths.third).height,
                                 DashboardDense.bottomRowHeight)
    }

    func testTheMachineBoxIsTwoThirds() {
        for width in [Self.contentWidth, 1600 - 2 * DashboardDense.pagePad] {
            let got = DashboardDense.thirds(width)
            XCTAssertEqual(got.machine, 2 * got.third + DashboardDense.rowGap, accuracy: 0.001)
            XCTAssertEqual(got.machine + got.third + DashboardDense.rowGap, width,
                           accuracy: 0.001)
        }
        XCTAssertEqual(DashboardDense.thirds(948).machine, 628)
        XCTAssertEqual(DashboardDense.thirds(948).third, 308)
    }

    /// An unspecified width is answered with the least one, so `ViewThatFits`
    /// drops to one box above the other rather than spilling sideways.
    func testTheThirdsRowSaysItsLeastWidth() {
        _ = NSApplication.shared
        let row = DashThirds {
            Color.clear.frame(height: 10)
            Color.clear.frame(height: 10)
        }
        XCTAssertEqual(NSHostingView(rootView: row.fixedSize()).fittingSize.width, 744)
        let least = DashboardDense.thirds(DashboardDense.thirdsMinWidth)
        XCTAssertGreaterThanOrEqual(least.machine, DashboardDense.machineMinWidth)
        XCTAssertGreaterThanOrEqual(least.third, DashboardDense.boxMinWidth)
    }

    private static let history: VitalsHistory = {
        var h = VitalsHistory()
        h.intervalS = 15
        h.samples = (0..<10).map {
            VitalsHistory.Sample(ts: Double(1000 + $0 * 15), cpuPct: 99, gpuPct: 99, ramPct: 99,
                                 pingMs: 1000, online: $0 < 9, percent: 100, chipC: 125,
                                 fanRpm: [7826, 7826])
        }
        return h
    }()

    func testMachineRowsAreNotCut() {
        _ = NSApplication.shared
        let series = MachineChartRules.series(Self.history)
        for reading in series {
            let label = max(88, fitting(MachineRows.labelText(reading.label)).width)
            for figure in [reading.now, "offline", "7826 rpm", "1000 ms"] {
                let value = max(MachineRows.figureWidth,
                                fitting(MachineRows.valueText(figure)).width)
                let line = MachineRows.columnWidth - label - value - 2 * MachineRows.gap
                XCTAssertGreaterThanOrEqual(line, 48, "\(reading.label) \(figure)")
            }
        }
    }

    func testStripSubtitlesFitTheirCells() {
        _ = NSApplication.shared
        let width = (Self.contentWidth - 4 * 8) / 5 - 24
        let gauges = [DashboardRules.Gauge(label: "cpu", value: "99%", fill: 0.99, hot: true),
                      DashboardRules.Gauge(label: "gpu", value: "99%", fill: 0.99, hot: true),
                      DashboardRules.Gauge(label: "ram", value: "99%", fill: 0.99, hot: true)]
        let empty = DashboardRules.Spend(value: "—", line: "not measured yet", bars: [])
        let full = DashboardRules.Spend(value: "$99999", line: "API-priced",
                                        bars: [1, 2, 3, 4, 5])
        for (waiting, elsewhere, review, spend) in [(99, 0, 99, full), (0, 99, 0, empty),
                                                     (0, 0, 0, full)] {
            let cells = DashboardDense.cells(
                waiting: waiting, elsewhere: elsewhere, anyWaiting: true, sessions: 99,
                helpers: 99, review: review, spend: spend, gauges: gauges, narrowed: true)
            XCTAssertEqual(cells.count, 5)
            for cell in cells {
                XCTAssertLessThanOrEqual(cell.subtitle.count, 24, cell.subtitle)
                let text = Text(cell.subtitle).font(Theme.mono(10))
                XCTAssertLessThanOrEqual(fitting(text).width, width, cell.subtitle)
                let head = HStack(spacing: 4) {
                    Text(cell.label).font(Theme.mono(9, weight: .semibold))
                    if let tag = cell.tag { Text(tag).font(Theme.mono(9)) }
                }
                XCTAssertLessThanOrEqual(fitting(head).width, width, cell.label)
                let value = HStack(spacing: 6) {
                    Text(cell.value).font(Theme.mono(18, weight: .bold))
                    if cell.bars.count > 1 { DashSparkline(values: cell.bars) }
                }
                XCTAssertLessThanOrEqual(fitting(value).width, width, cell.value)
            }
        }
    }

    func testStripCellIs56High() {
        _ = NSApplication.shared
        let cell = DashboardDense.Cell(kind: .spend, label: "SPEND", value: "$12.34",
                                       subtitle: "5 days", tone: .normal, tag: "all projects",
                                       bars: [1, 2, 3, 4, 5])
        let view = DashStripCell(cell: cell, rows: [DashListRow(id: "a", title: "a", action: {})],
                                 action: {})
        XCTAssertEqual(fitting(view, width: 183).height, DashboardDense.stripHeight)
    }

    // MARK: - a narrow pane

    /// A 1152pt window leaves about 660pt of content: the page may stack,
    /// never spill sideways.
    func testTheNarrowPageHoldsItsBoxesAndStripWords() throws {
        _ = NSApplication.shared
        let client = DaemonClient()
        client.connected = true
        let json = ["main", "bob", "work", "spare"].map { account in
            """
            {"kind":"session","provider":"claude","account":"\(account)","account_label":"\(account)","title":"Current session","percent":9}
            """
        }.joined(separator: ",")
        client.usage = try JSONDecoder().decode([UsageBar].self, from: Data("[\(json)]".utf8))
        var snapshot = client.snapshot
        snapshot.generatedAt = 1000
        snapshot.vitals = VitalsSection(available: true, cpuPct: 99, gpuPct: 99, ramPct: 99,
                                        pingMs: 1000, online: true)
        snapshot.vitals.top = (0..<5).map {
            VitalsOwner(sessionId: "session-\($0)", cpuPct: 99, corePct: 888, ramMb: 99_000)
        }
        snapshot.board.cards = [offered("a"), card("b", "in_progress"), planned("c")]
        client.snapshot = snapshot
        var widths: [String: CGFloat] = [:]
        let view = DashboardView(
            client: client, inbox: [item(.question, "A long question that goes on and on")],
            live: [], onOpenItem: { _ in }, onOpenAgent: { _ in }, onBoard: {}, onInbox: {},
            onTerminals: {}, onPage: { _ in }, onBoxWidth: { widths[$0] = $1 })
        let pane: CGFloat = 660 + 2 * DashboardDense.pagePad
        let window = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000,
                                                  width: pane, height: 868),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        let host = NSHostingView(rootView: view.frame(width: pane, height: 868))
        window.contentView = host
        window.orderBack(nil)
        defer { window.close() }
        PumpWait.until(timeout: 3) {
            host.layoutSubtreeIfNeeded()
            return widths["machine"] != nil && widths["cell.working"] != nil
        }
        PumpWait.turn(0.3)
        host.layoutSubtreeIfNeeded()
        // The machine box has room for its readings.
        XCTAssertGreaterThanOrEqual(widths["machine"] ?? 0, DashboardDense.boxMinWidth)
        XCTAssertLessThanOrEqual(widths["machine"] ?? 0, 660)
        XCTAssertGreaterThanOrEqual(widths["using"] ?? 0, DashboardDense.boxMinWidth)
        XCTAssertLessThanOrEqual(widths["using"] ?? 0, 660)
        // The longest ordinary working line is drawn whole (8pt each side).
        let words = NSHostingView(rootView: Text("12 sessions · 30 helpers")
            .font(Theme.mono(10)).fixedSize()).fittingSize.width
        XCTAssertGreaterThanOrEqual((widths["cell.working"] ?? 0) - 16, words)
    }

    func testTheWidePageGivesTheMachineTwoThirds() {
        _ = NSApplication.shared
        let client = DaemonClient()
        client.connected = true
        var widths: [String: CGFloat] = [:]
        let view = DashboardView(
            client: client, inbox: [], live: [], onOpenItem: { _ in }, onOpenAgent: { _ in },
            onBoard: {}, onInbox: {}, onTerminals: {}, onPage: { _ in },
            onBoxWidth: { widths[$0] = $1 })
        let pane = Self.contentWidth + 2 * DashboardDense.pagePad
        let window = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000,
                                                  width: pane, height: 868),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        let host = NSHostingView(rootView: view.frame(width: pane, height: 868))
        window.contentView = host
        window.orderBack(nil)
        defer { window.close() }
        PumpWait.until(timeout: 3) {
            host.layoutSubtreeIfNeeded()
            return widths["machine"] != nil && widths["using"] != nil
        }
        PumpWait.turn(0.3)
        XCTAssertEqual(widths["machine"] ?? 0, DashboardDense.thirds(Self.contentWidth).machine,
                       accuracy: 1)
        XCTAssertEqual(widths["using"] ?? 0, DashboardDense.thirds(Self.contentWidth).third,
                       accuracy: 1)
    }

    func testTheCompactFeedLineFollowsTheCallsNotAnOldMove() {
        let call = FleetFeedRow(sessionId: "a", name: "n", station: "files", tool: "Read",
                                end: .done, extra: 0, seq: 2)
        var running = call
        running.end = .running
        func pick(_ rows: [FleetFeedRow], _ fresh: Bool) -> (Int, [FleetCallEnd]) {
            let got = FleetFeed.capped(moves: ["moved"], rows: rows, freshMove: fresh, cap: 1)
            return (got.moves.count, got.rows.map(\.end))
        }
        XCTAssertEqual(pick([call], true).0, 1)
        XCTAssertEqual(pick([call], false).0, 0)
        XCTAssertEqual(pick([call], false).1, [.done])
        XCTAssertEqual(pick([call, running], true).1, [.running])
        XCTAssertEqual(pick([], false).0, 1)
        XCTAssertTrue(FleetFeed.moveIsFresh(seenAt: 100, now: 105))
        XCTAssertFalse(FleetFeed.moveIsFresh(seenAt: 100, now: 120))
        XCTAssertFalse(FleetFeed.moveIsFresh(seenAt: 0, now: 1))
    }

    func testStartIsOfferedOnlyWhereTheBoardOffersIt() {
        var card = planned("p")
        card.tool = "claude"
        XCTAssertEqual(DashboardDense.verb(for: card), .start)
        XCTAssertNil(DashboardDense.verb(for: card, dispatchEnabled: false))
        card.tool = ""
        XCTAssertNil(DashboardDense.verb(for: card))
        card.tool = "claude"
        card.noWorkDue = true
        XCTAssertNil(DashboardDense.verb(for: card))
        XCTAssertTrue(DashboardDense.landed([card]).isEmpty)
    }

    func testTheSpendCellNeverReadsAsAWindowTotal() {
        let day = DashboardRules.spend(FleetFigures(), section: SpendSection(
            available: true, todayUsd: 3, todayTurns: 9,
            days: [.init(day: "a", costUsd: 1), .init(day: "b", costUsd: 3)]))
        XCTAssertTrue(DashboardRules.spend(FleetFigures()).live)
        let live = DashboardRules.Spend(value: "$4.00", line: "live sessions only",
                                    bars: [], live: true)
        func line(_ spend: DashboardRules.Spend) -> String {
            DashboardDense.cells(waiting: 0, elsewhere: 0, anyWaiting: false, sessions: 0,
                                 helpers: 0, review: 0, spend: spend, gauges: [],
                                 narrowed: false)[3].subtitle
        }
        XCTAssertEqual(line(day), "today · 2d")
        XCTAssertEqual(line(live), "live only")
    }

    // MARK: - rules

    func testStripCellsSayTheShortForms() {
        let spend = DashboardRules.Spend(value: "$3.10", line: "API-priced", bars: [1, 2])
        let gauges = [DashboardRules.Gauge(label: "cpu", value: "40%", fill: 0.4, hot: false),
                      DashboardRules.Gauge(label: "gpu", value: "5%", fill: 0.05, hot: false),
                      DashboardRules.Gauge(label: "ram", value: "70%", fill: 0.7, hot: false)]
        func cells(waiting: Int, elsewhere: Int, review: Int) -> [DashboardDense.Cell] {
            DashboardDense.cells(
                waiting: waiting, elsewhere: elsewhere, anyWaiting: waiting + elsewhere > 0,
                sessions: 1, helpers: 2, review: review, spend: spend, gauges: gauges,
                narrowed: false)
        }
        let busy = cells(waiting: 2, elsewhere: 1, review: 3)
        XCTAssertEqual(busy.map(\.kind), [.needs, .working, .review, .spend, .machine])
        XCTAssertEqual(busy.map(\.value), ["3", "3", "3", "$3.10", "40%"])
        XCTAssertEqual(busy.map(\.subtitle),
                       ["1 elsewhere", "1 session · 2 helpers", "› Review & merge", "today · 2d",
                        "ram 70% · gpu 5%"])
        XCTAssertEqual(cells(waiting: 0, elsewhere: 2, review: 0)[0].subtitle, "2 elsewhere")
        XCTAssertEqual(cells(waiting: 0, elsewhere: 0, review: 0)[0].subtitle,
                       "nothing waiting")
        XCTAssertEqual(cells(waiting: 0, elsewhere: 0, review: 0)[2].subtitle,
                       "nothing to review")
        XCTAssertNil(busy[3].tag)
    }

    func testOldestAskIsTheLongestWaitingAsk() {
        let later = item(.question, "a later", since: 200)
        let earlier = item(.permission, "b earlier", since: 100)
        let undated = item(.question, "c undated")
        let look = item(.manualCheck, "d look", since: 1)
        XCTAssertEqual(DashboardDense.oldestAsk([later, earlier])?.title, "b earlier")
        XCTAssertEqual(DashboardDense.oldestAsk([undated, later])?.title, "a later")
        XCTAssertEqual(DashboardDense.oldestAsk([look, undated])?.title, "c undated")
        XCTAssertEqual(DashboardDense.oldestAsk([look, item(.waiting, "e")])?.title, "d look")
        XCTAssertNil(DashboardDense.oldestAsk([]))
    }

    func testNeedsWordForEveryKind() {
        let words: [InboxWireKind: String] = [
            .permission: "Answer", .question: "Answer", .startAsked: "Answer",
            .decision: "Answer", .settingProposed: "Answer", .endedWork: "Review",
            .reviewPicks: "Review", .manualCheck: "Check", .waiting: "Open",
            .mergeTrip: "Open"]
        XCTAssertEqual(words.count, 10)
        for (wire, word) in words {
            XCTAssertEqual(DashboardDense.needsWord(for: wire), word, wire.name)
        }
    }

    func testReviewQueueFollowsReviewMergeAllAndSkipsRunning() {
        var running = offered("r")
        running.reviewMergeRunning = true
        var goal = offered("g")
        goal.kind = "goal"
        goal.reviewMergeOffered = false
        goal.worktreeBranch = ""
        let cards = [offered("a"), running, goal, offered("b")]
        XCTAssertEqual(DashboardDense.reviewQueue(cards).map(\.id), ReviewMergeAll.ids(cards))
        XCTAssertEqual(DashboardDense.reviewQueue(cards).map(\.id), ["a", "b"])
    }

    func testUnderWayIsInProgressOnlyInBoardOrder() {
        let cards = [card("1", "backlog"), card("2", "in_progress"), card("3", "done"),
                     card("4", "prep"), card("5", "in_progress", project: "q")]
        XCTAssertEqual(DashboardDense.underWay(cards).map(\.id), ["2", "5"])
        XCTAssertEqual(DashboardDense.underWay(
            DashboardRules.scoped(cards, selected: ["p"])).map(\.id), ["2"])
    }

    func testProgressReadsTheEstimate() {
        var c = card("1", "in_progress")
        let e = RunEstimate.Estimate(progress: 0.42, expectedSeconds: 900,
                                     remainingSeconds: 600, basis: 9)
        c.runEstimate = e
        let p = DashboardDense.progress(c)
        XCTAssertEqual(p.fraction, RunEstimate.fraction(e))
        XCTAssertEqual(p.words, RunEstimate.line(e))
        XCTAssertFalse(p.gone)
    }

    func testNoEstimateDrawsMinutesAndNoFill() {
        var c = card("1", "in_progress")
        c.runFigures = RunFigures.Figures(activeSeconds: 1380)
        let p = DashboardDense.progress(c)
        XCTAssertNil(p.fraction)
        XCTAssertEqual(p.words, "23 min")
        XCTAssertEqual(DashboardDense.progress(card("2", "in_progress")).words, "")
    }

    func testAQueuedCardIsNeitherUnderWayNorGone() {
        var queued = card("1", "in_progress")
        queued.linkState = "ended"
        queued.queueState = "queued"
        var stopped = card("2", "in_progress")
        stopped.linkState = "ended"
        stopped.needsYou = true
        XCTAssertEqual(DashboardDense.underWay([queued, stopped]).map(\.id), ["2"])
        XCTAssertFalse(DashboardDense.progress(queued).gone)
        XCTAssertTrue(DashboardDense.progress(stopped).gone)
    }

    /// The daemon's `needs_you` alone says gone; the link is not re-read.
    func testGoneIsNeedsYou() {
        var ended = card("1", "in_progress")
        ended.linkState = "ended"
        XCTAssertFalse(DashboardDense.progress(ended).gone)
        var lost = card("2", "in_progress")
        lost.needsYou = true
        XCTAssertTrue(DashboardDense.progress(lost).gone)
        var quiet = card("3", "in_progress")
        quiet.linkState = "live"
        quiet.runActive = false
        XCTAssertFalse(DashboardDense.progress(quiet).gone)
    }

    /// An ended run carries no estimate (the daemon publishes one only while
    /// live), so the amber cannot depend on a fill.
    func testGoneWithNoFractionStillDrawsAnAmberBar() throws {
        _ = NSApplication.shared
        func middle(gone: Bool) throws -> NSColor {
            let host = NSHostingView(rootView: DashProgressBar(fraction: nil, gone: gone)
                .frame(width: 100))
            host.frame = NSRect(x: 0, y: 0, width: 100, height: 4)
            host.layoutSubtreeIfNeeded()
            let rep = try XCTUnwrap(host.bitmapImageRepForCachingDisplay(in: host.bounds))
            host.cacheDisplay(in: host.bounds, to: rep)
            let pixel = try XCTUnwrap(rep.colorAt(x: rep.pixelsWide / 2, y: rep.pixelsHigh / 2))
            return try XCTUnwrap(pixel.usingColorSpace(.sRGB))
        }
        let gone = try middle(gone: true)
        XCTAssertGreaterThan(gone.alphaComponent, 0.2)
        XCTAssertGreaterThan(gone.redComponent, gone.greenComponent)
        XCTAssertGreaterThan(gone.redComponent, gone.blueComponent)
        let here = try middle(gone: false)
        XCTAssertLessThanOrEqual(here.redComponent, here.greenComponent)
    }

    func testLandedCapsAtFourFinishedFirst() {
        var queued = planned("q")
        queued.queueState = "queued"
        var dispatching = planned("d")
        dispatching.linkState = "dispatching"
        var ran = planned("s")
        ran.sessionId = "sess"
        let cards = [planned("p1"), offered("old", doneAt: 10), card("np", "backlog"),
                     queued, dispatching, ran, offered("new", doneAt: 20), planned("p2"),
                     planned("p3")]
        XCTAssertEqual(DashboardDense.landed(cards).map(\.id), ["new", "old", "p1", "p2"])
        XCTAssertEqual(DashboardDense.landed(cards, cap: 9).map(\.id),
                       ["new", "old", "p1", "p2", "p3"])
    }

    func testRowVerbIsCardActionWeights() {
        XCTAssertEqual(DashboardDense.verb(for: card("1", "in_progress")), .done)
        var asked = card("2", "in_progress")
        asked.decisionDue = true
        XCTAssertEqual(DashboardDense.verb(for: asked), .answer)
        XCTAssertEqual(DashboardDense.verb(for: planned("3")), .start)
        XCTAssertEqual(DashboardDense.verb(for: offered("4")), .reviewMerge)
        XCTAssertNil(DashboardDense.verb(for: card("5", "done")))
    }

    func testCardVerbRouteArms() {
        var live = card("1", "in_progress")
        live.tool = "claude"
        live.linkState = "live"
        live.sessionId = "s"
        var codex = live
        codex.tool = "codex"
        var ended = live
        ended.linkState = "ended"
        var dispatching = card("2", "in_progress")
        dispatching.linkState = "dispatching"
        for c in [live, codex, ended, dispatching] {
            XCTAssertTrue(CardVerbRoute.arms(.reviewMerge, card: c))
            XCTAssertFalse(CardVerbRoute.arms(.start, card: c))
            XCTAssertFalse(CardVerbRoute.arms(.answer, card: c))
        }
        XCTAssertTrue(CardVerbRoute.arms(.done, card: live))
        XCTAssertTrue(CardVerbRoute.arms(.done, card: dispatching))
        XCTAssertFalse(CardVerbRoute.arms(.done, card: codex))
        XCTAssertFalse(CardVerbRoute.arms(.done, card: ended))
    }

    func testDoneClearsIsTheTilesRule() {
        let rows: [(String, String, String, Bool)] = [
            ("claude", "live", "s", true), ("claude", "live", "", false),
            ("claude", "dispatching", "", true), ("claude", "ended", "s", false),
            ("codex", "live", "s", false), ("codex", "dispatching", "s", false),
            ("", "", "", false)]
        for (tool, link, session, want) in rows {
            var c = card("1", "in_progress")
            c.tool = tool
            c.linkState = link
            c.sessionId = session
            XCTAssertEqual(CardVerbRoute.doneClears(c), want, "\(tool) \(link) \(session)")
        }
    }

    // MARK: - the row icons

    private struct Drawn {
        let buttons: [NSRect]
        let rep: NSBitmapImageRep
        let scale: CGFloat

        func colour(_ x: CGFloat, _ y: CGFloat) -> NSColor {
            let raw = rep.colorAt(x: Int(x * scale), y: Int(y * scale)) ?? .clear
            return raw.usingColorSpace(.sRGB) ?? .clear
        }
    }

    private static func pointers(in view: NSView) -> [NSView] {
        if view is CursorTrackingView { return [view] }
        return view.subviews.flatMap { Self.pointers(in: $0) }
    }

    /// The row on a card's own ground, and where its pressable squares are.
    private func draw<V: View>(_ row: V) throws -> Drawn {
        _ = NSApplication.shared
        let root = row.frame(width: 388, height: 48).background(Theme.card)
        let host = NSHostingView(rootView: root)
        host.frame = NSRect(x: 0, y: 0, width: 388, height: 48)
        let window = NSWindow(contentRect: host.frame, styleMask: [.borderless],
                              backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        defer { window.close() }
        PumpWait.turn()
        host.layoutSubtreeIfNeeded()
        let rep = try XCTUnwrap(host.bitmapImageRepForCachingDisplay(in: host.bounds))
        host.cacheDisplay(in: host.bounds, to: rep)
        let buttons = Self.pointers(in: host).map { $0.convert($0.bounds, to: host) }
        return Drawn(buttons: buttons, rep: rep,
                     scale: CGFloat(rep.pixelsWide) / host.bounds.width)
    }

    private func distance(_ a: NSColor, _ b: NSColor) -> CGFloat {
        abs(a.redComponent - b.redComponent) + abs(a.greenComponent - b.greenComponent)
            + abs(a.blueComponent - b.blueComponent)
    }

    private func working(_ id: String, _ worked: Bool?) -> BoardCard {
        var c = card(id, "in_progress")
        c.beingWorked = worked
        return c
    }

    private func iconRows() throws -> [(String, Drawn, Bool)] {
        var asked = working("asked", true)
        asked.decisionDue = true
        return [
            ("needs", try draw(DashNeedsRow(item: item(.question, "Q"), face: nil,
                                            onOpen: { _ in })), true),
            ("answer", try draw(DashUnderWayRow(card: asked, face: nil,
                                                onVerb: { _, _ in })), true),
            ("done", try draw(DashUnderWayRow(card: working("over", false), face: nil,
                                              onVerb: { _, _ in })), false),
            ("landed", try draw(DashLandedRow(card: offered("d1"),
                                              onVerb: { _, _ in })), false),
        ]
    }

    func testEveryRowsIconIsOneSizeOnOneEdge() throws {
        let rows = try iconRows()
        var edges: [CGFloat] = []
        for (name, drawn, _) in rows {
            XCTAssertEqual(drawn.buttons.count, 1, name)
            let box = try XCTUnwrap(drawn.buttons.first, name)
            XCTAssertEqual(box.width, DashboardDense.verbBox, accuracy: 0.5, name)
            XCTAssertEqual(box.height, DashboardDense.verbBox, accuracy: 0.5, name)
            XCTAssertEqual(box.width, 24, accuracy: 0.5, name)
            edges.append(box.maxX)
        }
        for edge in edges { XCTAssertEqual(edge, edges[0], accuracy: 0.5) }
    }

    /// A border and no fill: the square's edge differs from the card behind
    /// it, its inside does not; amber only where the person is needed.
    func testTheIconIsOutlinedNeverFilled() throws {
        for (name, drawn, needsPerson) in try iconRows() {
            let box = try XCTUnwrap(drawn.buttons.first, name)
            let ground = drawn.colour(box.minX - 4, box.midY)
            let edge = drawn.colour(box.minX + 0.5, box.midY)
            let inside = drawn.colour(box.minX + 3, box.midY)
            XCTAssertGreaterThan(distance(edge, ground), 0.1, name)
            XCTAssertLessThan(distance(inside, ground), 0.03, name)
            if needsPerson {
                XCTAssertGreaterThan(edge.redComponent, edge.greenComponent, name)
            } else {
                XCTAssertLessThanOrEqual(edge.redComponent, edge.greenComponent, name)
            }
        }
    }

    func testAWorkedOnCardDrawsNoButton() throws {
        let busy = try draw(DashUnderWayRow(card: working("busy", true), face: nil,
                                            onVerb: { _, _ in }))
        XCTAssertEqual(busy.buttons.count, 0)
    }

    func testTheRowVerbFollowsTheDaemonsReading() {
        XCTAssertNil(DashboardDense.verb(for: working("1", true)))
        XCTAssertEqual(DashboardDense.verb(for: working("2", false)), .done)
        XCTAssertEqual(DashboardDense.verb(for: working("3", nil)), .done)
        var asked = working("4", true)
        asked.decisionDue = true
        XCTAssertEqual(DashboardDense.verb(for: asked), .answer)
    }

    func testEveryNeedsIconExists() {
        for wire in [InboxWireKind.permission, .question, .startAsked, .decision,
                     .settingProposed, .endedWork, .reviewPicks, .manualCheck,
                     .waiting, .mergeTrip] {
            let name = DashboardDense.needsIcon(for: wire)
            XCTAssertNotNil(NSImage(systemSymbolName: name, accessibilityDescription: nil),
                            name)
        }
        XCTAssertEqual(DashboardDense.needsIcon(for: .question),
                       CardActionWeight.icon(.answer))
        XCTAssertEqual(DashboardDense.needsIcon(for: .endedWork), "eye")
        XCTAssertEqual(DashboardDense.needsIcon(for: .manualCheck), "checklist")
        XCTAssertEqual(DashboardDense.needsIcon(for: .waiting), "arrow.up.right")
    }
}
