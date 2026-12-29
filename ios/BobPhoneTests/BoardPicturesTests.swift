import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of the Board's stages over invented data, written only where
/// `DARK_ARMY_LOOK_OUT` is set (`tools/phone_look_pictures.py`). The client is
/// never paired, so nothing leaves the simulator.
@MainActor
final class BoardPicturesTests: XCTestCase {
    private struct Variant {
        let name: String
        var solid = false
        var contrast = false
        var large = false
    }

    private static let variants = [
        Variant(name: "glass"), Variant(name: "solid", solid: true),
        Variant(name: "contrast", contrast: true), Variant(name: "text", large: true),
    ]

    private func card(_ n: Int, _ column: String, _ title: String,
                      project: String = "inkwell",
                      change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        var card = BoardCard()
        card.id = String(format: "a1%030x", n)
        card.title = title
        card.project = project
        card.root = "/sample/\(project)"
        card.column = column
        card.tool = "claude"
        card.priority = String(100 - 3 * n)
        if column != "prep" { card.planPath = "plans/sample.md" }
        change(&card)
        return card
    }

    private func board() -> Board {
        var board = Board()
        board.available = true
        board.queueColumnSupported = true
        board.queueWritable = true
        board.dispatchEnabled = true
        board.mergeWritable = true
        board.preferencesWritable = true
        board.parityVerbsWritable = true
        board.refineBatchSupported = true
        board.startBatchSupported = true
        board.startEpicSupported = true
        board.projects = ["inkwell", "trailhead"].map { name in
            var one = BoardProject()
            one.name = name
            one.root = "/sample/\(name)"
            return one
        }
        board.cards = [
            card(1, "prep", "Tags for the toy notes"),
            card(2, "prep", "A calmer pretend welcome page", project: "trailhead"),
            card(3, "backlog", "Sign in with a sample key") { $0.epicId = "e1" },
            card(4, "backlog", "Export a note as a page"),
            card(5, "backlog", "A dark icon for the widget", project: "trailhead"),
            card(6, "backlog", "Share a note by link") {
                $0.queueState = "queued"
                $0.queuePlace = 2
                $0.queueReady = false
                $0.queueWait = "Waits for Sign in with a sample key"
            },
            card(7, "backlog", "Count the demo marbles") {
                $0.queueState = "queued"
                $0.queuePlace = 1
                $0.queueReason = "Waits for a free place"
            },
            card(8, "in_progress", "The widget on the home page") { $0.decisionDue = true },
            card(9, "in_progress", "A faster sample search") {
                $0.linkState = "live"
                $0.beingWorked = true
            },
            card(10, "done", "A shorter welcome text") {
                $0.mergeState = "conflict"
                $0.worktreeBranch = "card/sample"
                $0.mergeOffered = true
            },
            card(11, "done", "A faster pretend trail") {
                $0.worktreeBranch = "card/other"
                $0.reviewMergeOffered = true
            },
            card(12, "done", "Trail photos load once") { $0.mergeState = "merged" },
            card(13, "done", "A longer pretend hike") {
                $0.worktreeBranch = "card/third"
                $0.reviewMergePlace = 1
                $0.leadLabel = "Delta"
                $0.mergeSpot = MergeSpot(state: "line", place: 1,
                                         why: "waits for an account with room")
            },
            card(14, "done", "A tidier sample list") {
                $0.worktreeBranch = "card/fourth"
                $0.reviewMergeOffered = true
                $0.mergeSpot = MergeSpot(state: "held", place: 2, action: "next")
            },
            card(15, "done", "A quieter toy reminder") {
                $0.worktreeBranch = "card/fifth"
                $0.mergeSpot = MergeSpot(state: "merging", step: "the tests",
                                         since: 1_000_000)
            },
        ]
        board.queueLines = [QueueLine(project: "inkwell", queued: 2, queueLimit: 20,
                                      taken: 1, places: 1)]
        var epic = try! JSONDecoder().decode(
            BoardEpic.self, from: Data(#"{"id":"e1","title":"Keys everywhere"}"#.utf8))
        epic.project = "inkwell"
        board.epics = [epic]
        var project = DeployProject()
        project.project = "inkwell"
        project.root = "/sample/inkwell"
        project.remote = "origin"
        project.branch = "main"
        project.visibility = "private"
        project.nextVersion = "1.5"
        project.offered = true
        project.more = 3
        board.deploy.available = true
        board.deploy.projects = [project]
        board.deployWritable = true
        return board
    }

    private func page<V: View>(_ view: V, client: PhoneClient) -> AnyView {
        AnyView(NavigationStack { view }
            .environmentObject(PhoneSheetRouter())
            .environmentObject(BoardStageScreenTests.freshChoice()))
    }

    private func shots() -> [(String, () -> AnyView)] {
        func client(_ board: Board) -> PhoneClient {
            let client = PhoneClient()
            client.snapshot.board = board
            return client
        }
        func root(_ name: String, _ board: Board, stage: BoardStage) -> (String, () -> AnyView) {
            (name, {
                let made = client(board)
                return self.page(BoardView(client: made, outbox: OutboxStore(),
                                           opening: stage), client: made)
            })
        }
        var empty = board()
        empty.cards = []
        empty.queueLines = []
        var older = board()
        older.queueColumnSupported = false
        var none = Board()
        none.available = false
        let full = board()
        var out = BoardStage.allCases.map { root($0.rawValue, full, stage: $0) }
        out += BoardStage.allCases.map { root("empty-\($0.rawValue)", empty, stage: $0) }
        out.append(root("older-mac", older, stage: .active))
        out.append(root("unavailable", none, stage: .active))
        for stage in [BoardStage.prep, .backlog, .done] {
            out.append(("select-\(stage.rawValue)", {
                let made = client(full)
                let first = full.shownCards(in: stage.column).first?.id ?? ""
                return self.page(BoardSelectView(client: made, stage: stage, project: "",
                                                 selection: .constant([first])),
                                 client: made)
            }))
        }
        out.append(("epic", {
            let made = client(full)
            return self.page(BoardEpicView(client: made, epic: "e1") { _ in }, client: made)
        }))
        out.append(("ship", {
            let made = client(full)
            return self.page(ShipView(client: made, activeProject: "") { _ in }, client: made)
        }))
        // The chosen project, either side of a swipe, only waiting cards in
        // the line, the Undo bar and Ship's question. The system's menu
        // cannot be opened from code, so it has no picture.
        out.append(("project-chosen", {
            let made = client(full)
            let choice = BoardStageScreenTests.freshChoice()
            choice.name = "trailhead"
            return AnyView(NavigationStack {
                BoardView(client: made, outbox: OutboxStore(), opening: .backlog)
            }
            .environmentObject(PhoneSheetRouter())
            .environmentObject(choice))
        }))
        for (name, side) in [("swipe-next", PhoneCardSwipe.Side.next),
                             ("swipe-rest", .rest)] {
            out.append((name, {
                let made = client(full)
                return self.page(BoardView(client: made, outbox: OutboxStore(),
                                           opening: .backlog,
                                           swiped: (full.cards[3].id, side)), client: made)
            }))
        }
        var waiting = full
        waiting.cards = full.cards.map { card in
            var card = card
            if card.queueState == "queued" {
                card.queueReady = false
                card.queueWait = "Waits for Sign in with a sample key"
                card.queueReason = ""
            }
            return card
        }
        out.append(root("queue-waiting", waiting, stage: .queue))
        out.append(("undo-bar", {
            CardPress.presses.press(id: "board:mergeall", words: "Merge 1 card") {}
            let made = client(full)
            return self.page(BoardView(client: made, outbox: OutboxStore(), opening: .done),
                             client: made)
        }))
        out.append(("ship-question", {
            let made = client(full)
            return self.page(ShipView(client: made, activeProject: "",
                                      asking: "/sample/inkwell") { _ in }, client: made)
        }))
        out.append(("merge-result", {
            let ids = full.shownCards(in: "done").map(\.id)
            UserDefaults.standard.set(MergeRunRule.encode(ids), forKey: MergeRunRule.key)
            let made = client(full)
            return self.page(BoardView(client: made, outbox: OutboxStore(), opening: .done),
                             client: made)
        }))
        return out
    }

    func testPictures() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let path = environment["DARK_ARMY_LOOK_OUT"], !path.isEmpty else { return }
        let out = URL(fileURLWithPath: path)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        // A Merge's saved run and its notes: each shot starts without them,
        // and the simulator app keeps its own.
        let keys = [MergeRunRule.key, MergeRunRule.notesKey]
        let before = keys.map { ($0, UserDefaults.standard.string(forKey: $0)) }
        defer {
            for (key, value) in before { UserDefaults.standard.set(value, forKey: key) }
        }
        // One variant a run: the tool sets the simulator for it, and drawing
        // the others here would overwrite their pictures.
        let wanted = environment["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        for variant in Self.variants where variant.name == wanted {
            for light in [false, true] {
                for (name, make) in shots() {
                    keys.forEach(UserDefaults.standard.removeObject)
                    let view = make()
                        .environment(\.lookOptions, LookOptions(solidBars: variant.solid))
                        .environment(\.signalGlassAllowed, !variant.solid)
                        .preferredColorScheme(light ? .light : .dark)
                    let window = UIWindow(windowScene: scene)
                    window.frame = CGRect(x: 0, y: 0, width: 402, height: 874)
                    window.windowLevel = .alert + 1
                    window.overrideUserInterfaceStyle = light ? .light : .dark
                    if variant.contrast { window.traitOverrides.accessibilityContrast = .high }
                    if variant.large {
                        window.traitOverrides.preferredContentSizeCategory
                            = .accessibilityExtraExtraExtraLarge
                    }
                    window.rootViewController = UIHostingController(rootView: view)
                    window.makeKeyAndVisible()
                    RunLoop.current.run(until: Date().addingTimeInterval(0.5))
                    let image = UIGraphicsImageRenderer(bounds: window.bounds).image { _ in
                        window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
                    }
                    window.isHidden = true
                    CardPress.presses.undo()
                    let file = out.appendingPathComponent(
                        "\(name)--\(light ? "light" : "dark")--\(variant.name).png")
                    try XCTUnwrap(image.pngData()).write(to: file)
                }
            }
        }
    }
}
