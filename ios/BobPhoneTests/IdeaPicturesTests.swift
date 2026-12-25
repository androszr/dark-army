import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of the new idea's pages over invented data, written only where
/// `DARK_ARMY_LOOK_OUT` is set (`tools/phone_look_pictures.py`). The client is
/// never started and the stores live in a temporary folder.
@MainActor
final class IdeaPicturesTests: XCTestCase {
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

    /// Drawn in every variant; the rest on glass alone.
    private static let everywhere: Set<String> = [
        "idea", "idea-away", "written", "details", "leave",
    ]

    private static let draftID = "a1b2c3d4-picture"

    private func board(older: Bool = false, projects: Bool = true) -> Board {
        var board = Board()
        board.available = true
        board.queueColumnSupported = true
        board.tools = ["claude", "codex"]
        board.models = ["claude": ["claude-opus-4", "claude-sonnet-4"]]
        board.prepareEnabled = true
        board.dispatchEnabled = true
        board.objectiveOnCreateSupported = !older
        board.areasSupported = !older
        board.prioritySupported = !older
        board.dependenciesSupported = !older
        board.scoutSupported = !older
        board.startWhenPlannedSupported = !older
        if projects {
            board.projects = ["inkwell", "trailhead"].map { name in
                var one = BoardProject()
                one.name = name
                one.root = "/sample/\(name)"
                return one
            }
        }
        board.cards = [("prep", "Tags for the toy notes"),
                       ("in_progress", "A faster sample search"),
                       ("done", "A shorter welcome text")].enumerated().map { n, one in
            var card = BoardCard()
            card.id = String(format: "a1%030x", n + 1)
            card.column = one.0
            card.title = one.1
            card.project = "inkwell"
            card.root = "/sample/inkwell"
            card.tool = "claude"
            card.beingWorked = one.0 == "in_progress"
            return card
        }
        return board
    }

    private struct Stage {
        let client: PhoneClient
        let outbox: OutboxStore
    }

    private func stage(_ folder: URL, board: Board, away: Bool = false,
                       change: ((inout ComposerDraft) -> Void)? = nil) -> Stage {
        let client = PhoneClient()
        client.receipts.forget()
        if let data = #"{"token":"t","host":"127.0.0.1","port":1,"deviceId":"d"}"#
            .data(using: .utf8),
           let record = try? JSONDecoder().decode(PairingRecord.self, from: data) {
            client.standForTests(record: record)
        }
        let outbox = OutboxStore(root: folder.appendingPathComponent(UUID().uuidString))
        outbox.remember(board: board)
        // The client starts from the last picture kept on this simulator;
        // away, it must hold none of an earlier shot's projects.
        client.snapshot.board = away ? Board() : board
        if !away {
            client.status = .live
        }
        if let change {
            var draft = ComposerDraft(
                id: Self.draftID, tab: PhoneTab.board.rawValue, title: "",
                summary: "", prompt: "", tool: "claude", model: "",
                projectRoot: board.projects.first?.root ?? "", workflow: "",
                idea: "Show the sync age on every card. It helps me trust the list.",
                staged: [], localPhotos: [], open: true)
            change(&draft)
            outbox.stashDraft(draft)
        }
        return Stage(client: client, outbox: outbox)
    }

    private static func writtenUp(_ draft: inout ComposerDraft) {
        draft.expanded = true
        draft.writtenFrom = draft.idea
        draft.title = "Show the sync age on every card"
        draft.summary = "Each card says how old its picture of the Mac is."
        draft.prompt = "Add the age to the card tile and the card screen."
        draft.effort = "high"
        draft.beneficiary = "Whoever reads the board away from the desk"
        draft.intendedBenefit = "Knows whether to trust the list"
        draft.successCriterion = "Every card shows an age"
        draft.priority = "55"
        draft.workflow = "bc-implementer\nbc-verifier"
    }

    private func composer(_ stage: Stage) -> AnyView {
        AnyView(NavigationStack {
            ComposerView(client: stage.client, outbox: stage.outbox, tab: .board)
        })
    }

    private func shots(_ folder: URL) -> [(String, String, () -> AnyView)] {
        var out: [(String, String, () -> AnyView)] = []
        func add(_ name: String, _ press: String = "", _ make: @escaping () -> AnyView) {
            out.append((name, press, make))
        }
        add("idea") { self.composer(self.stage(folder, board: self.board()) { _ in }) }
        add("idea-away") {
            self.composer(self.stage(folder, board: self.board(), away: true) { _ in })
        }
        add("idea-no-projects") {
            self.composer(self.stage(folder, board: self.board(projects: false),
                                     away: true) { _ in })
        }
        add("write-up-failed", "Plan it") {
            self.composer(self.stage(folder, board: self.board()) { _ in })
        }
        add("written") {
            self.composer(self.stage(folder, board: self.board(),
                                     change: Self.writtenUp))
        }
        add("written-undo", "Plan it now") {
            self.composer(self.stage(folder, board: self.board(),
                                     change: Self.writtenUp))
        }
        for (name, state) in [("written-queued", "queued"),
                              ("written-refused", "refused")] {
            add(name) {
                let made = self.stage(folder, board: self.board(),
                                      change: Self.writtenUp)
                _ = made.client.enqueueHeld(action: PhoneActions.boardCreate,
                                            fields: ["title": "x"],
                                            scope: Self.draftID)
                if state == "refused",
                   let id = made.client.receipts.receipts.last?.id {
                    made.client.receipts.refuse(
                        id, detail: "instructions are longer than 8000 characters",
                        surfaced: false)
                }
                return self.composer(made)
            }
        }
        for (name, press, older) in [("details", "Edit details", false),
                                     ("details-older-mac", "Edit details", true),
                                     ("assistant", "Claude", false),
                                     ("pictures", "2 pictures", false)] {
            add(name, press) {
                self.composer(self.stage(folder, board: self.board(older: older)) {
                    Self.writtenUp(&$0)
                    if name == "pictures" {
                        $0.localPhotos = ["photo-1.jpg"]
                        $0.staged = ["picture/photo-2.jpg"]
                    }
                })
            }
        }
        add("leave", "Close") {
            let made = self.stage(folder, board: self.board()) { $0.open = false }
            return AnyView(NavigationStack {
                BoardView(client: made.client, outbox: made.outbox, opening: .prep)
                    .modifier(PhoneTopBar(tab: .board, client: made.client,
                                          outbox: made.outbox, pairing: PairingStore(),
                                          onForget: {}, onMask: {}))
            }
            .environmentObject(PhoneSheetRouter())
            .environmentObject(BoardStageScreenTests.freshChoice()))
        }
        return out
    }

    /// The first element whose label begins so, pressed as VoiceOver would.
    private func activate(_ prefix: String, in root: Any) {
        var found: NSObject?
        BoardStageScreenTests.elements(root) { object in
            if found == nil, object.accessibilityLabel?.hasPrefix(prefix) == true,
               object.accessibilityTraits.contains(.button) { found = object }
        }
        XCTAssertNotNil(found, "no button \(prefix)")
        _ = found?.accessibilityActivate()
    }

    func testPictures() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let path = environment["DARK_ARMY_LOOK_OUT"], !path.isEmpty else { return }
        let out = URL(fileURLWithPath: path)
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("idea-pictures-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let spoken = SpokenScreen.set(true)
        defer {
            SpokenScreen.set(spoken ?? false)
            CardPress.presses = .shared
            try? FileManager.default.removeItem(at: folder)
        }
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        // One variant a run: the tool sets the simulator for it.
        let wanted = environment["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        for variant in Self.variants where variant.name == wanted {
            for light in [false, true] {
                for (name, press, make) in shots(folder)
                where variant.name == "glass" || Self.everywhere.contains(name) {
                    CardPress.presses = LookPresses(hold: VerdictHold(seconds: 60))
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
                    RunLoop.current.run(until: Date().addingTimeInterval(0.8))
                    // "leave" opens the sheet first, then closes it.
                    if name == "leave" {
                        activate("New card", in: window)
                        RunLoop.current.run(until: Date().addingTimeInterval(1.0))
                    }
                    if !press.isEmpty {
                        let top = window.rootViewController?.presentedViewController?.view
                        activate(press, in: top ?? window)
                        RunLoop.current.run(until: Date().addingTimeInterval(1.0))
                    }
                    let image = UIGraphicsImageRenderer(bounds: window.bounds).image { _ in
                        window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
                    }
                    window.rootViewController?.dismiss(animated: false)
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
