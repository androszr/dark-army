import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Both windows from made-up data and a client that never starts: always at
/// their least size and at 175 percent, and to pictures only when
/// `DARK_ARMY_LOOK_OUT` names a folder.
@MainActor
final class ChecksFlagsRenderTests: XCTestCase {
    private var originalRoot: URL!
    private var tempRoot: URL!
    private let long = "Try the passkey sign-in on a small phone with the text as large as it goes"
    private let steps = """
        # Try the passkey sign-in on your phone

        The phone should offer Face ID straight away, without asking for a password first.

        ## Steps
        1. Sign out, then sign in with Face ID on an iPhone
        2. Sign in on a second device with the same passkey

        ## Why not automated
        A real phone and a real face.
        """

    override func setUp() async throws {
        _ = NSApplication.shared
        originalRoot = PanelPlacement.root
        tempRoot = FileManager.default.temporaryDirectory
            .appendingPathComponent("checks-flags-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: tempRoot, withIntermediateDirectories: true)
        PanelPlacement.root = tempRoot
    }

    override func tearDown() async throws {
        DemoWindow.stopAccessibility()
        PanelPlacement.root = originalRoot
        try? FileManager.default.removeItem(at: tempRoot)
    }

    // MARK: - Made-up data

    private func client() throws -> DaemonClient {
        let client = DaemonClient()
        client.snapshot.enrollment.available = true
        client.snapshot.enrollment.enrolled = [
            EnrolledProject(root: "/p/trailhead-api", label: "trailhead-api"),
            EnrolledProject(root: "/p/magpie", label: "magpie")]
        client.snapshot.flags = try JSONDecoder().decode(FlagsSection.self, from: Data("""
        {"available": true, "revision": 3, "own_root": "/p/magpie",
         "projects": [{"root": "/p/magpie", "project": "magpie", "version": "1.8.0"},
                      {"root": "/p/trailhead-api", "project": "trailhead-api"}],
         "flags": [
           {"key": "retry_failed_links_three_times_before_showing_retry", "enabled": true,
            "projects": ["/p/magpie"], "from_version": "1.8.0", "revision": 2,
            "description": "Magpie retries a failed link three times before it shows Retry.",
            "location": "magpie/Sources/Queue/Retry.swift", "audiences": ["mac", "person:Ana"]},
           {"key": "passkey_sign_in", "enabled": true, "projects": ["/p/trailhead-api"]},
           {"key": "sign_in_wording", "enabled": false}]}
        """.utf8))
        return client
    }

    private func checks(_ entries: [ManualCheckEntry]?, path: String = "",
                        filter: ChecksRules.Filter = .open) async -> ManualChecksWindowState {
        let text = steps
        let state = ManualChecksWindowState(calls: ChecksCalls(
            list: { _, _ in entries.map { ChecksRulesTests.report($0) } },
            text: { path in
                var document = ManualCheckDocument()
                document.available = true
                document.path = path
                document.text = text
                return document
            },
            record: { _, _, _ in ActionResult(ok: false, detail: "") }, settled: {}),
            presses: LookPresses(count: { _ in }))
        state.open(root: "/p/trailhead-api", path: path)
        if path.isEmpty { state.filter = filter }
        await state.load()
        await state.loadDocument()
        return state
    }

    private var entries: [ManualCheckEntry] {
        var open = ChecksRulesTests.entry("/p/a/check.md", card: "Sign in with a passkey")
        open.check = long
        var failed = ChecksRulesTests.entry("/p/f/check.md", status: "failed",
                                            card: "Sign in with a passkey")
        failed.outcome = "Face ID did not appear; it asked for the password."
        return [open, ChecksRulesTests.entry("/p/b/check.md", card: "Rate limits"),
                ChecksRulesTests.entry("/p/p/check.md", status: "passed"), failed,
                ChecksRulesTests.entry("/p/m/check.md", malformed: true)]
    }

    private func flags(_ client: DaemonClient, chosen: Bool = true) async -> FlagsWindowState {
        let state = FlagsWindowState(calls: FlagsCalls(
            save: { _, _ in DaemonClient.FlagWriteReply() },
            delete: { _, _ in DaemonClient.FlagWriteReply() },
            report: {
                try? JSONDecoder().decode(FlagReport.self, from: Data("""
                {"available": true, "projects": [
                  {"root": "/p/magpie", "project": "magpie", "version": "1.8.0", "head": "a1b2c3",
                   "flags": [{"key": "retry_failed_links_three_times_before_showing_retry",
                              "on": true}]},
                  {"root": "/p/trailhead-api", "project": "trailhead-api",
                   "flags": [{"key": "retry_failed_links_three_times_before_showing_retry",
                              "on": false, "why": "This project is not among its projects."}]}]}
                """.utf8))
            }), count: { _ in })
        if chosen, let flag = client.snapshot.flags.flags.first { state.load(flag) }
        state.visible = true
        await state.loadReport()
        return state
    }

    /// The view as its window hosts it, `factor` times as large.
    private func draw(_ view: some View, client: DaemonClient, size: NSSize,
                      factor: CGFloat = 1, solid: Bool = true, says: [String] = [],
                      appearance: NSAppearance.Name = .darkAqua) -> DemoWindow {
        DemoWindow.startAccessibility()
        let window = DemoWindow(size: NSSize(width: size.width * factor,
                                             height: size.height * factor),
                                appearance: appearance) {
            view.environment(\.lookOptions, LookOptions(solidBars: solid))
                .signalLook(client)
                .frame(width: size.width, height: size.height)
                .scaleEffect(factor, anchor: .topLeading)
                .frame(width: size.width * factor, height: size.height * factor,
                       alignment: .topLeading)
        }
        window.rest { says.allSatisfy(window.says) }
        return window
    }

    private func checkInside(_ window: DemoWindow, _ words: [String], _ note: String) {
        let page = window.window.frame
        var measured = 0
        for element in window.elements() {
            guard let frame: NSRect = element.accessibilityFrame?(), frame.width > 0
            else { continue }
            measured += 1
            XCTAssertGreaterThanOrEqual(frame.minX, page.minX - 1, note)
            XCTAssertLessThanOrEqual(frame.maxX, page.maxX + 1, note)
        }
        XCTAssertGreaterThan(measured, 5, note)
        let said = window.words()
        for word in words { XCTAssertTrue(said.contains(word), "\(note): \(word) in \(said)") }
    }

    // MARK: - Always

    func testBothWindowsHoldEverythingAtTheirLeastSizeAndAtTheLargest() async throws {
        let client = try client()
        let shown = await checks(entries)
        let edited = await flags(client)
        for factor in [CGFloat(1), 1.75] {
            var window = draw(ManualChecksWindowRoot(client: client, state: shown, reads: false),
                              client: client, size: ManualChecksWindowController.look.least,
                              factor: factor)
            checkInside(window, [long, "Passed", "Failed\u{2026}", "Open the card",
                                 "Open the check file", "Search checks", "What to look for"],
                        "checks \(factor)")
            window.close()
            window = draw(FlagsWindowRoot(client: client, state: edited), client: client,
                          size: FlagsWindowController.look.least, factor: factor)
            // Every field of `FlagDraft`, by the name it is read out with.
            checkInside(window, ["retry_failed_links_three_times_before_showing_retry", "Switch",
                                 "Description", "Code location", "On from version",
                                 "On from commit", "magpie", "This Mac", "People",
                                 "Delete\u{2026}", "Save"], "flags \(factor)")
            window.close()
        }
    }

    func testEveryStateOfTheChecksSaysWhatItIs() async throws {
        let client = try client()
        let size = ManualChecksWindowController.look.open
        let failed = await checks(nil)
        let none = await checks([])
        let gone = await checks(entries, path: "/p/gone/check.md")
        let done = await checks(entries, path: "/p/f/check.md")
        let loading = ManualChecksWindowState(calls: .live(client),
                                              presses: LookPresses(count: { _ in }))
        for (state, words) in [(failed, "Could not read the checks"),
                               (none, ChecksRules.nothingOpen), (gone, ChecksRules.gone),
                               (done, "Face ID did not appear"),
                               (loading, "Reading the checks")] {
            let window = draw(ManualChecksWindowRoot(client: client, state: state, reads: false),
                              client: client, size: size, says: [words])
            let said = window.words()
            XCTAssertTrue(said.contains(words), "\(words) in \(said)")
            window.close()
        }
    }

    func testTheFlagsWindowHasItsThreeEmptyPages() async throws {
        let client = try client()
        let state = await flags(client, chosen: false)
        func said(_ words: String) -> String {
            let window = draw(FlagsWindowRoot(client: client, state: state), client: client,
                              size: FlagsWindowController.look.open, says: [words])
            defer { window.close() }
            return window.words()
        }
        XCTAssertTrue(said("Choose a flag").contains("Choose a flag"))
        client.snapshot.flags.flags = []
        XCTAssertTrue(said("No flags yet").contains("No flags yet"))
        client.snapshot.flags.available = false
        client.snapshot.flags.reason = "The flags file cannot be read."
        let why = client.snapshot.flags.reason
        XCTAssertTrue(said(why).contains("The flags file cannot be read."))
    }

    // MARK: - Pictures, on request

    func testDrawBothWindows() async throws {
        let environment = ProcessInfo.processInfo.environment
        guard let folder = environment["DARK_ARMY_LOOK_OUT"], !folder.isEmpty else {
            throw XCTSkip("DARK_ARMY_LOOK_OUT names no folder")
        }
        let drawings = environment["DARK_ARMY_LOOK_DRAWINGS"] ?? ""
        let out = URL(fileURLWithPath: folder)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        var html = "<!doctype html><meta charset=utf-8><title>Checks and Flags</title>"
            + "<style>body{font:13px sans-serif}img{max-width:48%;vertical-align:top}</style>"
        func shoot(_ name: String, _ drawing: String, _ window: DemoWindow) throws {
            try window.write(to: out.appendingPathComponent(name + ".png"))
            window.close()
            let beside = drawings.isEmpty ? "" : "<img src=\"file://\(drawings)/\(drawing).webp\">"
            html += "<h3>\(name)</h3><img src=\"\(name).png\">\(beside)"
        }
        let client = try client()
        let empty = try self.client()
        empty.snapshot.flags.flags = []
        for appearance in [NSAppearance.Name.darkAqua, .aqua] {
            let tone = appearance == .aqua ? "light" : "dark"
            let tail = appearance == .aqua ? "--light" : ""
            let asked = await flags(client)
            asked.askDelete()
            for (name, state, host) in [("flags", await flags(client), client),
                                        ("flags-question", asked, client),
                                        ("flags-empty", await flags(empty), empty)] {
                try shoot("\(name)-\(tone)", "pages-flags-window\(tail)",
                          draw(FlagsWindowRoot(client: host, state: state), client: host,
                               size: FlagsWindowController.look.open, solid: false,
                               appearance: appearance))
            }
            let open = ManualChecksWindowController.look.open
            for (name, drawing, state, size) in [
                ("checks", "board-manual-checks", await checks(entries), open),
                ("checks-narrow", "board-manual-checks--narrow", await checks(entries),
                 ManualChecksWindowController.look.least),
                ("checks-nothing", "board-manual-checks--states", await checks([]), open),
                ("checks-failed", "board-manual-checks--states", await checks(nil), open),
                ("checks-done", "board-manual-checks",
                 await checks(entries, path: "/p/f/check.md"), open)] {
                try shoot("\(name)-\(tone)", drawing + tail,
                          draw(ManualChecksWindowRoot(client: client, state: state, reads: false),
                               client: client, size: size, solid: false, appearance: appearance))
            }
        }
        try html.write(to: out.appendingPathComponent("index.html"), atomically: true,
                       encoding: .utf8)
    }
}
