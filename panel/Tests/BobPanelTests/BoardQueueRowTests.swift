import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The Queue row in a real window: the next card lowest, how
/// full each project is, the drop table, and the pictures (`DARK_ARMY_QUEUE_OUT`).
final class BoardQueueRowTests: XCTestCase {
    private static let reason = "Queued — Dark Army will start it when a place frees up"
    private static let titles = [
        "Tidy the sample garden list", "Sort the pretend library shelf",
        "Rename the toy station signs", "Paint the model lighthouse",
        "Count the demo marbles", "Fold the example paper boats",
    ]

    @MainActor
    private func card(_ n: Int, project: String = "alpha", place: Int?,
                      wait: String = "") -> BoardCard {
        var card = BoardCard()
        card.id = String(format: "%@%030x", project == "alpha" ? "a1" : "b2", n)
        card.title = "\(Self.titles[n % Self.titles.count]) \(n)"
        card.project = project
        card.priority = "\(max(0, 97 - n))"
        card.column = "backlog"
        if let place {
            card.queueState = "queued"
            card.queuePlace = place
            card.queueReady = wait.isEmpty
            card.queueWait = wait
            card.queueReason = Self.reason
        }
        return card
    }

    @MainActor
    private func queue(_ count: Int, project: String = "alpha") -> [BoardCard] {
        (1...count).map { card($0, project: project, place: $0) }
    }

    @MainActor
    private func board(_ cards: [BoardCard], supported: Bool = true) -> Board {
        var board = Board()
        board.available = true
        board.queueColumnSupported = supported
        var working = card(99, place: nil)
        working.title = "A card being worked on"
        working.column = "in_progress"
        board.cards = cards + [working]
        board.counts = ["backlog": cards.count, "in_progress": 1]
        board.queueLines = Array(Set(cards.map(\.project))).sorted().map { name in
            QueueLine(project: name, queued: cards.filter { $0.project == name }.count,
                      queueLimit: 20, taken: 1, places: 1)
        }
        return board
    }

    private final class Frames { var values: [String: CGRect] = [:] }

    @MainActor
    private func mount(_ board: Board, compact: Bool = true, project: String? = nil,
                       width: CGFloat = 1000)
    -> (NSWindow, NSView, Frames, DaemonClient, BoardState) {
        _ = NSApplication.shared
        let client = DaemonClient()
        client.snapshot.board = board
        let state = BoardState()
        state.columnFlips = []
        state.compactCards = compact
        state.projectFilter = project.map { [$0] } ?? []
        let frames = Frames()
        let view = BoardView(client: client, state: state)
            .environment(\.boardFrameReport) { key, frame in frames.values[key] = frame }
        let host = NSHostingView(rootView: view)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: 650),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        settle(host)
        return (window, host, frames, client, state)
    }

    @MainActor
    private func settle(_ host: NSView, turns: Int = 30) {
        var left = turns
        PumpWait.until(timeout: 10, step: 0.01) {
            host.layoutSubtreeIfNeeded()
            left -= 1
            return left <= 0
        }
    }

    private let after = "row:in_progress"

    /// The next card stands lowest, at the foot of the column. Three cards
    /// start under their group; forty open at the foot, where the next one
    /// stands, and a card that joins above moves nothing.
    @MainActor
    func testAShortQueueStartsAtTheTopAndALongOneOpensAtItsFoot() throws {
        let three = queue(3)
        let (lines, _, frames, _, _) = mount(board(three))
        defer { lines.close() }
        let lowest = try XCTUnwrap(frames.values[three[0].id])
        let second = try XCTUnwrap(frames.values[three[1].id])
        let third = try XCTUnwrap(frames.values[three[2].id])
        let heading = try XCTUnwrap(frames.values[after])
        XCTAssertGreaterThan(lowest.minY, second.minY)
        XCTAssertGreaterThan(second.minY, third.minY)
        XCTAssertLessThanOrEqual(lowest.maxY, heading.minY + 0.5)
        XCTAssertLessThan(heading.minY - lowest.maxY, 16, "nothing stands between them")
        let score = try XCTUnwrap(frames.values["score:\(three[1].id)"])
        XCTAssertGreaterThan(score.width, 0)
        XCTAssertTrue(second.contains(score), "the score stands on its own card's line")

        let few = queue(3)
        let (short, _, near, _, _) = mount(board(few), compact: false, width: 1300)
        defer { short.close() }
        let group = try XCTUnwrap(near.values["group:alpha"])
        XCTAssertLessThan(try XCTUnwrap(near.values[few[2].id]).minY - group.maxY, 12)

        let many = queue(40)
        let (long, host, far, client, _) = mount(board(many), compact: false, width: 1300)
        defer { long.close() }
        let next = try XCTUnwrap(far.values[many[0].id])
        XCTAssertLessThanOrEqual(next.maxY, 650)
        XCTAssertGreaterThan(next.minY, 100)
        client.snapshot.board = board(queue(41))
        settle(host)
        XCTAssertEqual(try XCTUnwrap(far.values[many[0].id]).minY, next.minY, accuracy: 1)

        try assertAFarQueueIsEmptySpaceUntilItIsNeeded()
    }

    /// Under sixty Backlog lines the Queue's lines are not built, and
    /// take the same room. Coming near builds five of them at a time; one that
    /// asks or is chosen is built and gone to; once seen they stay; another
    /// project's board starts afresh. Trays above stay only while one project
    /// is chosen.
    @MainActor
    private func assertAFarQueueIsEmptySpaceUntilItIsNeeded() throws {
        let queued = queue(12)
        let backlog = (100..<160).map { card($0, place: nil) }
        let prep = (200..<203).map { n in
            var one = card(n, place: nil)
            one.column = "prep"
            return one
        }
        BoardQueueCell.drawnPlaces = [:]
        let (window, host, frames, _, state) = mount(
            board(prep + queued + backlog + [card(1, project: "beta", place: nil)]),
            project: "alpha")
        defer { window.close() }
        func scrollers(_ view: NSView) -> [NSScrollView] {
            ((view as? NSScrollView).map { [$0] } ?? []) + view.subviews.flatMap(scrollers)
        }
        func scroller() throws -> NSScrollView {
            try XCTUnwrap(scrollers(host).max {
                ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0)
            })
        }
        func length() throws -> CGFloat { try XCTUnwrap(scroller().documentView).frame.height }
        let room = try length()
        XCTAssertGreaterThan(room, 60 * BoardCardView.lineHeight)
        XCTAssertEqual(BoardQueueCell.drawnPlaces, [:], "the far Queue drew its lines")

        // Its first five lines come within a screen of the view; the next
        // five do not yet.
        let heading = try XCTUnwrap(frames.values["row:queue"])
        let near = try scroller().contentView
        near.scroll(to: NSPoint(x: 0, y: heading.maxY + 2 * BoardCardView.lineHeight
                                        - 2 * near.bounds.height))
        try scroller().reflectScrolledClipView(near)
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return !BoardQueueCell.drawnPlaces.isEmpty
        }, "a near Queue drew nothing")
        settle(host, turns: 10)
        XCTAssertEqual(Set(BoardQueueCell.drawnPlaces.values), Set(8...12),
                       "the Queue did not come five lines at a time")

        state.askCard(BoardCardAsk(cardId: queued[0].id, verb: .remove))
        XCTAssertTrue(PumpWait.until {
            BoardQueueCell.drawnPlaces[queued[0].id] != nil
                && window.childWindows?.isEmpty == false
        }, "the far queued card's question was not asked at its line")
        state.cardAsk = nil
        settle(host, turns: 10)

        state.projectFilter = ["beta"]
        settle(host, turns: 10)
        BoardQueueCell.drawnPlaces = [:]
        state.projectFilter = ["alpha"]
        settle(host)
        XCTAssertEqual(try scroller().contentView.bounds.minY, 0, accuracy: 1)
        XCTAssertEqual(BoardQueueCell.drawnPlaces, [:], "switching project drew the far Queue")

        // The keys go straight to the Queue, whose line has no place yet.
        state.pick.choose(backlog[0].id)
        state.keyPresses.send(.move(.right))
        if state.pick.chosen != queued.last?.id { state.keyPresses.send(.move(.left)) }
        XCTAssertEqual(state.pick.chosen, queued.last?.id)
        let clip = try scroller().contentView
        XCTAssertTrue(PumpWait.until { clip.bounds.minY > 0 },
                      "the chosen queued line was left out of sight")
        settle(host)
        XCTAssertEqual(try length(), room, "the board's length moved under the reader")

        state.pick.choose(backlog[0].id)
        settle(host)
        BoardQueueCell.bodyEvaluations = 0
        BoardTrays.left = 0
        for y in [0, room - clip.bounds.height] {
            clip.scroll(to: NSPoint(x: 0, y: y))
            try scroller().reflectScrolledClipView(clip)
            settle(host)
        }
        XCTAssertEqual(BoardQueueCell.bodyEvaluations, 0, "the Queue's lines were drawn anew")
        XCTAssertEqual(BoardTrays.left, 0, "a tray left with one project chosen")
        XCTAssertEqual(try length(), room, "the board's length moved under the reader")
        state.refuse(queued[0].id, "the folder is busy")
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return ((try? length()) ?? 0) > room
        }, "a queued card's refusal took no room")

        // With all projects shown a far tray leaves again.
        state.projectFilter = []
        settle(host)
        BoardTrays.left = 0
        let all = try scroller().contentView
        all.scroll(to: NSPoint(x: 0, y: try length() - all.bounds.height))
        try scroller().reflectScrolledClipView(all)
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return BoardTrays.left > 0
        }, "no far tray left with all projects shown")
    }

    /// With a full Queue, an update redraws the queued cards it changed and
    /// no other, in columns and in lines, with epics shown and hidden; and
    /// so on a board of 800 cards sorted by name or by epic, where an update
    /// that changes nothing the sort reads sorts nothing.
    @MainActor
    func testAnUpdateRedrawsOnlyTheQueuedCardsThatChanged() async throws {
        let cases: [(compact: Bool, sort: BoardSort, epics: Bool, more: Int)] = [
            (false, .score, true, 0), (true, .score, true, 0),
            (false, .name, false, 780), (true, .name, false, 780),
            (false, .epic, true, 780), (true, .epic, true, 780)]
        for (compact, sort, epics, more) in cases {
            var cards = queue(24) + [card(50, place: nil), card(51, place: nil)]
            for at in cards.indices { cards[at].tool = "claude" }
            cards[5].project = "beta"
            // Finished cards make up the size; they are sorted with the rest
            // and leave the Queue near enough to be drawn.
            for n in 0..<more {
                var done = card(200 + n, place: nil)
                done.column = "done"
                cards.append(done)
            }
            let alphaEpics = ["e2", "e3"].map { id in
                var epic = BoardEpic()
                epic.id = id
                epic.title = "Epic \(id)"
                epic.project = "alpha"
                epic.root = "/sample/alpha"
                return epic
            }
            if sort == .epic {
                for at in cards.indices where at % 3 > 0 && cards[at].project == "alpha" {
                    cards[at].epicId = "e\(1 + at % 3)"
                }
            }
            var shown = board(cards)
            if sort == .epic { shown.epics = alphaEpics }
            if more > 0 { XCTAssertGreaterThanOrEqual(shown.cards.count, 800) }
            shown.dispatchEnabled = true
            let (window, host, _, client, state) = mount(shown, compact: compact, width: 1300)
            defer { window.close() }
            var serial = 0
            func publish() {
                serial += 1
                var snapshot = Snapshot()
                snapshot.board = shown
                client.apply(snapshot, normalized: "board \(serial)", via: "test")
            }
            /// The ids of the queued cards `change` redrew. The redraw it must
            /// bring, `want`, is waited for: one that lands late would else be
            /// counted against the next change.
            func redrawn(_ want: Set<String> = [], _ change: () -> Void) -> Set<String> {
                BoardQueueCell.bodyEvaluations = 0
                BoardQueueCell.drawnPlaces = [:]
                change()
                if !want.isEmpty {
                    PumpWait.until {
                        host.layoutSubtreeIfNeeded()
                        return want.isSubset(of: BoardQueueCell.drawnPlaces.keys)
                    }
                }
                settle(host, turns: want.isEmpty ? 20 : 10)
                return Set(BoardQueueCell.drawnPlaces.keys)
            }
            state.setShowsEpics(epics)
            state.setSort(sort)
            publish()
            settle(host)
            let ids = cards.prefix(24).map(\.id)
            let how = "\(compact ? "lines" : "columns"), \(sort), \(shown.cards.count) cards"

            var publishes = 0
            let sink = client.boardFeed.objectWillChange.sink { publishes += 1 }
            defer { sink.cancel() }
            XCTAssertEqual(redrawn {
                shown.cards[24].title = "A Backlog card, renamed"
                publish()
            }, [], how)
            XCTAssertGreaterThan(publishes, 0, "the board never heard of it")
            // A title is read by these sorts; who needs the person is not.
            BoardVisible.sortsRun = 0
            shown.cards[24].title = "A Backlog card, renamed again"
            publish()
            settle(host, turns: 20)
            if sort != .score { XCTAssertGreaterThan(BoardVisible.sortsRun, 0, how) }
            BoardVisible.sortsRun = 0
            shown.cards[25].needsYou = true
            publish()
            settle(host, turns: 20)
            XCTAssertEqual(BoardVisible.sortsRun, 0, "sorted for nothing it reads, \(how)")

            let frame = """
            {"generated_at": 11,
             "agents": {"running": [{"session_id": "s1", "nickname": "n1",
                                     "current_tool": "Edit", "idle_seconds": 1}],
                        "waiting": [], "sleeping": [], "finished": [], "abandoned": []}}
            """
            let prepared = await DaemonClient.prepareFrame(frame, lastApplied: "",
                                                           via: "test")
            let p = try XCTUnwrap(prepared)
            XCTAssertEqual(redrawn {
                client.apply(p.snapshot, normalized: p.normalized, via: "test")
            }, [], "agents only, \(how)")
            XCTAssertEqual(BoardVisible.sortsRun, 0, "agents only, \(how)")

            // The renames here add to the title, so no card changes places under
            // a sort by name: a card that moves to another run of lines is
            // built again.
            XCTAssertEqual(redrawn([ids[0]]) {
                shown.cards[0].title += ", renamed"
                publish()
            }, [ids[0]], how)
            XCTAssertEqual(BoardQueueCell.bodyEvaluations, 1, how)

            XCTAssertEqual(redrawn([ids[1]]) { state.refusals[ids[1]] = "The launcher is off." },
                           [ids[1]], "a refusal, \(how)")
            XCTAssertEqual(redrawn([ids[2]]) { shown.cards[2].needsYou = true; publish() },
                           [ids[2]], "needs you, \(how)")
            XCTAssertEqual(redrawn([ids[3]]) { state.pick.choose(ids[3]) }, [ids[3]], "chosen, \(how)")
            XCTAssertEqual(redrawn([ids[4]]) { state.pick.ticked = [ids[4]] }, [ids[4]],
                           "ticked, \(how)")
            // A change nothing on the card's face shows: its list gains an epic.
            // With epics hidden no card has a list of them to gain one in.
            if epics { XCTAssertEqual(redrawn([ids[5]]) {
                var epic = BoardEpic()
                epic.id = "e1"
                epic.title = "A sample epic"
                epic.project = "beta"
                epic.root = "/sample/beta"
                shown.epics.append(epic)
                publish()
            }, [ids[5]], "an epic in its list, \(how)") }
            XCTAssertEqual(redrawn([ids[0]]) {
                state.askCard(BoardCardAsk(cardId: ids[0], verb: .remove))
            }, [ids[0]], "a question, \(how)")
            XCTAssertEqual(redrawn([ids[0]]) { state.cardAsk = nil }, [ids[0]],
                           "the question put away, \(how)")

            let left = Set(ids.dropFirst())
            _ = redrawn(left) {
                shown.cards.removeFirst()
                for at in 0..<23 { shown.cards[at].queuePlace = at + 1 }
                publish()
            }
            XCTAssertEqual(BoardQueueCell.drawnPlaces,
                           Dictionary(uniqueKeysWithValues: ids.dropFirst().enumerated()
                               .map { ($0.element, $0.offset + 1) }),
                           "every card shows its new place, \(how)")

            // Hiding epics changes every card's list. Then, with them hidden:
            // one changed card, one redraw.
            XCTAssertEqual(redrawn(epics ? left : []) { state.setShowsEpics(false) },
                           epics ? left : [], "hiding epics, \(how)")
            XCTAssertEqual(redrawn([ids[1]]) {
                shown.cards[0].title += ", while epics are hidden"
                publish()
            }, [ids[1]], "epics hidden, \(how)")
        }
    }

    @MainActor
    func testAGroupSaysHowFullItIsAndAHeldDropKeepsItsPlaces() {
        let figures = QueueLine(project: "alpha", queued: 3, queueLimit: 7, taken: 2, places: 4)
        XCTAssertEqual(BoardQueueRow.queuedWords(figures), "3 of 7 queued")
        XCTAssertEqual(BoardQueueRow.placeWords(figures), "2 working \u{00B7} 4 places")
        var held = figures
        held.waiting = 5
        XCTAssertEqual(BoardQueueRow.queuedWords(held), "3 of 7 queued")
        XCTAssertEqual(BoardQueueRow.placeWords(held),
                       "2 working \u{00B7} 4 places \u{00B7} 5 waiting")
        XCTAssertEqual(BoardQueueRow.groups([]), [])
        XCTAssertEqual(BoardQueueRow.groups(queue(2)).count, 1)
        let cards = Array(queue(3).reversed())
        let order = [cards[2].id, cards[0].id, cards[1].id]
        let drawn = BoardQueueRow.drawn(cards, held: .init(order: order, since: Date()))
        XCTAssertEqual(drawn.map(\.card.id), order)
        XCTAssertEqual(drawn.map(\.place), [3, 2, 1])

        // The lines come in runs of five, top to bottom, none lost or doubled.
        let twelve = queue(12)
        let runs = BoardQueueRow.trays(BoardQueueRow.drawn(twelve, held: nil))
        XCTAssertEqual(runs.map(\.count), [5, 5, 2])
        XCTAssertEqual(runs.flatMap { $0 }.map(\.card.id), twelve.map(\.id))
        let back = Array(twelve.map(\.id).reversed())
        let kept = BoardQueueRow.drawn(twelve, held: .init(order: back, since: Date()))
        XCTAssertEqual(BoardQueueRow.trays(kept).flatMap { $0 }.map(\.card.id), back)
        XCTAssertEqual(BoardQueueRow.trays([]).count, 0)
    }

    @MainActor
    func testTilesOnOrOffIsOneCardPerLineAndItsTitleTakesTheFreeRoom() throws {
        for compact in [true, false] {
            // `Next`, a long title, a mark and a card that waits.
            var cards = queue(4)
            cards[1].title = String(repeating: "Count the demo marbles again ", count: 6)
            cards[1].priority = "97"
            cards[2].decisionDue = true
            cards[3].queueReady = false
            cards[3].queueWait = String(repeating: "Waits for another card ", count: 6)
            let (window, _, frames, _, _) = mount(board(cards), compact: compact)
            defer { window.close() }
            let drawn = try cards.map { try XCTUnwrap(frames.values[$0.id]) }
            XCTAssertEqual(Set(drawn.map { Int($0.minX) }).count, 1)
            XCTAssertEqual(Set(drawn.map { Int($0.minY) }).count, 4)
            // A far Queue keeps `count * lineHeight` of room, so each drawn
            // line, and the four together, must be exactly that tall.
            if compact {
                XCTAssertEqual(drawn.map(\.height),
                               Array(repeating: BoardCardView.lineHeight, count: 4))
                XCTAssertEqual(drawn.reduce(drawn[0]) { $0.union($1) }.height,
                               4 * BoardCardView.lineHeight)
            }
            let title = try XCTUnwrap(frames.values["title:\(cards[1].id)"])
            XCTAssertGreaterThan(title.width, drawn[1].width * 0.6)
        }
    }

    @MainActor
    func testAQueuedCardLeavesBacklogAndPrep() {
        var scout = card(2, place: 1)
        scout.column = "prep"
        scout.kind = "scout"
        let plain = card(3, place: nil)
        var out = BoardVisible()
        let state = BoardState()
        out = BoardVisible.compute(board: board([card(1, place: 2), scout, plain]),
                                   state: state)
        XCTAssertEqual(out.cards(.prep), [])
        XCTAssertEqual(out.cards(.backlog).map(\.id), [plain.id])
        XCTAssertEqual(out.cards(.queue).map(\.queuePlace), [2, 1])
        let old = BoardVisible.compute(
            board: board([card(1, place: 2), scout], supported: false), state: state)
        XCTAssertEqual(old.cards(.prep).map(\.id), [scout.id])
        XCTAssertEqual(old.cards(.queue), [])

        // No Queue row from a Mac without the places: the queued cards stand
        // in their own column instead.
        let cards = queue(3)
        let (window, _, frames, _, _) = mount(board(cards, supported: false))
        defer { window.close() }
        XCTAssertNil(frames.values["row:queue"])
        XCTAssertNotNil(frames.values[cards[0].id])
        XCTAssertNotNil(frames.values["row:backlog"])
    }

    @MainActor
    func testEachRowOfTheDropTable() {
        let next = card(1, place: 1)
        let second = card(2, place: 2)
        let waiting = card(3, place: 3, wait: "Waits for \"A\"")
        let elsewhere = card(4, project: "beta", place: 1)
        let backlog = card(5, place: nil)
        var prep = card(6, place: nil)
        prep.column = "prep"
        var running = card(7, place: nil)
        running.column = "in_progress"
        var done = card(8, place: nil)
        done.column = "done"
        func act(_ card: BoardCard, _ target: BoardCard?, _ column: BoardColumn)
        -> BoardQueueDrop.Action {
            BoardQueueDrop.action(card: card, onto: target, column: column,
                                  supported: true)
        }
        XCTAssertEqual(act(second, next, .queue), .move(onto: next.id))
        XCTAssertEqual(act(second, nil, .queue), .nothing)
        XCTAssertEqual(act(second, second, .queue), .nothing)
        XCTAssertEqual(act(second, elsewhere, .queue), .nothing)
        XCTAssertEqual(act(second, waiting, .queue), .nothing)
        XCTAssertEqual(act(waiting, next, .queue), .nothing)
        XCTAssertEqual(act(second, nil, .backlog), .unqueue)
        for column in [BoardColumn.prep, .inProgress, .done] {
            XCTAssertEqual(act(second, nil, column), .asToday)
        }
        XCTAssertEqual(act(backlog, nil, .queue), .join)
        XCTAssertEqual(act(prep, next, .queue), .join)
        XCTAssertEqual(act(running, nil, .queue), .refuse(BoardQueueDrop.refusal))
        XCTAssertEqual(act(done, nil, .queue), .refuse(BoardQueueDrop.refusal))
        XCTAssertEqual(act(backlog, nil, .done), .asToday)
        // Under another order a trade is refused in words; the rest stands.
        func sorted(_ card: BoardCard, _ target: BoardCard?, _ column: BoardColumn)
        -> BoardQueueDrop.Action {
            BoardQueueDrop.action(card: card, onto: target, column: column,
                                  supported: true, refusingRank: "Choose Score.")
        }
        XCTAssertEqual(sorted(second, next, .queue), .refuse("Choose Score."))
        XCTAssertEqual(sorted(second, second, .queue), .nothing)
        XCTAssertEqual(sorted(second, nil, .backlog), .unqueue)
        XCTAssertEqual(sorted(backlog, nil, .queue), .join)
        XCTAssertEqual(
            BoardQueueDrop.action(card: second, onto: nil, column: .backlog,
                                  supported: false), .asToday)
    }

    @MainActor
    func testTheQueueDecodesTolerantly() throws {
        let decoder = JSONDecoder()
        let old = try decoder.decode(Board.self, from: Data("{}".utf8))
        XCTAssertFalse(old.queueColumnSupported)
        XCTAssertEqual(old.queueLines, [])
        let new = try decoder.decode(Board.self, from: Data("""
        {"queue_column_supported": true,
         "queue_lines": [{"project": "p", "queued": 2, "queue_limit": 20,
                          "taken": 1, "places": 4}],
         "cards": [{"id": "x", "queue_state": "queued", "queue_place": 2,
                    "queue_ready": false, "queue_wait": "Waits for \\"A\\""}]}
        """.utf8))
        XCTAssertEqual(new.queueLines.first?.queueLimit, 20)
        XCTAssertEqual(new.queueLines.first?.waiting, 0)
        let split = try decoder.decode(Board.self, from: Data("""
        {"queue_lines": [{"project": "p", "queued": 3, "waiting": 5}]}
        """.utf8))
        XCTAssertEqual(split.queueLines.first?.waiting, 5)
        XCTAssertEqual(new.cards.first?.queuePlace, 2)
        XCTAssertEqual(new.cards.first?.queueReady, false)
    }

    @MainActor
    func testPictures() throws {
        guard let folder = ProcessInfo.processInfo.environment["DARK_ARMY_QUEUE_OUT"]
        else { return }
        try FileManager.default.createDirectory(atPath: folder,
                                                withIntermediateDirectories: true)
        let waiting = (1...3).map {
            card($0, place: $0, wait: "Waits for \"Build the pretend bridge\"")
        }
        let two = queue(4) + queue(3, project: "beta")
        var long = queue(4)
        long.append(card(5, place: 5, wait: "Waits for \"Build the pretend bridge\""))
        for at in long.indices {
            long[at].title += " and then check every made-up corner of it twice over"
        }
        let shots: [(String, [BoardCard], String?)] = [
            ("long", long, nil), ("long-narrow", long, nil), ("few", queue(3), nil), ("twenty", queue(20), nil),
            ("all-waiting", waiting, nil), ("two-projects", two, nil),
            ("one-project", two, "beta"),
        ]
        for (name, cards, project) in shots {
            let (window, host, _, _, _) = mount(
                board(cards), project: project, width: name.hasSuffix("narrow") ? 420 : 1000)
            defer { window.close() }
            let bitmap = try XCTUnwrap(
                host.bitmapImageRepForCachingDisplay(in: host.bounds))
            host.cacheDisplay(in: host.bounds, to: bitmap)
            let png = try XCTUnwrap(bitmap.representation(using: .png, properties: [:]))
            try png.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
        }
    }
}
