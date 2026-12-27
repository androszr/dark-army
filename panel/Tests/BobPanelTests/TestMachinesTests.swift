import SwiftUI
import XCTest
@testable import BobPanel

/// Testing Machines on the Mac: the wire, the words, and the tile, the page
/// and the sheet as they are drawn. `DARK_ARMY_LOOK_OUT` writes the pictures.
@MainActor
final class TestMachinesTests: XCTestCase {
    private typealias Wire = [String: Any]

    private func fixture(_ part: String) throws -> Wire {
        let url = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Fixtures/test-machines.json")
        let whole = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? Wire)
        let shift = Date().timeIntervalSince1970 - (try XCTUnwrap(whole["now"] as? Double))
        return try XCTUnwrap(Self.moved(try XCTUnwrap(whole[part]), by: shift) as? Wire)
    }

    /// The fixture's stamps, moved so that its "now" is now.
    private static func moved(_ value: Any, by shift: Double) -> Any {
        if let wire = value as? Wire { return wire.mapValues { moved($0, by: shift) } }
        if let list = value as? [Any] { return list.map { moved($0, by: shift) } }
        if let number = value as? NSNumber, number.doubleValue > 1_000_000_000 {
            return number.doubleValue + shift
        }
        return value
    }

    private func section(_ edit: (inout Wire) -> Void = { _ in }) throws -> TestMachinesSection {
        var wire = try fixture("section")
        edit(&wire)
        return try AskFixtures.decode(wire, as: TestMachinesSection.self)
    }

    private func answer(_ edit: (inout Wire) -> Void = { _ in }) throws -> TestMachinesAnswer {
        var wire = try fixture("page")
        edit(&wire)
        return try AskFixtures.decode(wire, as: TestMachinesAnswer.self)
    }

    private static func edit(_ wire: inout Wire, _ at: Int = 0, _ change: (inout Wire) -> Void) {
        var rows = wire["machines"] as? [Wire] ?? []
        change(&rows[at])
        wire["machines"] = rows
    }

    private func state(_ answer: TestMachinesAnswer?,
                       send: @escaping (TestMachineAction) -> ActionResult
                           = { _ in ActionResult(ok: true, detail: "") }) -> TestMachinesState {
        TestMachinesState(answer: answer,
                          read: { answer.map { .answer($0) } ?? .failed },
                          send: { (send($0), "") })
    }

    // MARK: - the wire

    /// Every field of the fixture arrives, and any one of them missing, null
    /// or of the wrong kind costs that field alone.
    func testEachFieldDecodesAlone() throws {
        let whole = try section()
        let air = try XCTUnwrap(whole.machines.first)
        XCTAssertEqual(air.state, .testing)
        XCTAssertEqual(air.reading.chipC, 92)
        XCTAssertEqual(air.runs.first?.percent, 60)
        XCTAssertEqual(air.trust.matching, 7)
        XCTAssertEqual(whole.here.waiting, 2)
        let page = try answer()
        let detail = try XCTUnwrap(page.detail(air.id))
        XCTAssertEqual(detail.runsMost, 2)
        XCTAssertEqual(detail.automaticSide, 8)
        XCTAssertEqual(detail.checks.count, 11)
        XCTAssertEqual(detail.hourCPU.count, 60)
        XCTAssertNil(detail.hourCPU[20].cpu)
        XCTAssertEqual(page.runs.count, 5)

        for broken in [nil, NSNull(), ["odd": [1]]] as [Any?] {
            for key in try fixture("section").keys where key != "machines" {
                XCTAssertEqual(try section { $0[key] = broken }.machines.count, 1, key)
            }
            for key in (try fixture("section")["machines"] as? [Wire])?.first?.keys.map({ $0 }) ?? []
            where key != "id" {
                XCTAssertEqual(try section { Self.edit(&$0) { $0[key] = broken } }
                    .machines.first?.id, air.id, key)
            }
            for key in (try fixture("page")["machines"] as? [Wire])?.first?.keys.map({ $0 }) ?? []
            where key != "id" {
                XCTAssertNotNil(try answer { Self.edit(&$0) { $0[key] = broken } }
                    .detail(air.id), key)
            }
        }
        // A section of unknown fields draws nothing. One that is no object
        // rejects its frame, like every section (`SnapshotStreamTests`).
        let frame: Wire = ["generated_at": 5, "test_machines": ["odd": [1]]]
        XCTAssertFalse(try AskFixtures.decode(frame, as: Snapshot.self).testMachines.available)
        // Not known is never nought.
        let bare = try section { Self.edit(&$0) { $0["reading"] = Wire() } }.machines[0]
        XCTAssertNil(bare.reading.cpu)
        XCTAssertNil(bare.reading.heatShort)
        XCTAssertEqual(TestMachineFacts.facts(bare.reading), [])
        // An unknown word has a plain answer; a row with no id is dropped.
        let odd = try section { wire in
            Self.edit(&wire) { $0["state"] = "dancing"; $0["why"] = "moon" }
            wire["machines"] = (wire["machines"] as? [Any] ?? []) + [["name": "Nobody"], 7]
        }
        XCTAssertEqual(odd.machines.count, 1)
        XCTAssertEqual(odd.machines[0].state, .unknown)
        XCTAssertEqual(TestMachineWords.whyNow("moon"), "It takes no tests right now.")
    }

    func testEveryReasonHasItsOwnPlainWords() {
        let reasons = ["off", "not_ready", "unreachable", "untrusted", "unplugged", "hot", "disk",
                       "asleep", "signed_out", "busy", "resting", "not_now", "kind_off",
                       "secret_file", "test_tools_changed", "spot_check", "lost", "unclear"]
        let here = reasons.map(TestMachineWords.whyHere)
        XCTAssertEqual(Set(here).count, reasons.count)
        for words in here + reasons.map(TestMachineWords.whyNow) {
            XCTAssertFalse(words.isEmpty || words.contains("_"), words)
        }
        XCTAssertEqual(TestMachineWords.whyHere("") + TestMachineWords.whyNow(""), "")
    }

    /// 93 degrees with a calm system is plain; the word stands beside colour.
    func testColourComesFromTheThermalStateAlone() throws {
        func reading(_ thermal: String, _ chip: Int, old: Bool = false) throws -> TestMachineReading {
            var wire: Wire = ["thermal": thermal, "chip_c": chip]
            if old { wire["old_since"] = 100 }
            return try AskFixtures.decode(wire, as: TestMachineReading.self)
        }
        XCTAssertEqual(try reading("normal", 104).heatInk.dark, Look.text.dark)
        XCTAssertEqual(try reading("normal", 104).heatShort, "104°")
        XCTAssertEqual(try reading("warm", 40).heatInk.dark, Look.warning.dark)
        XCTAssertEqual(try reading("warm", 40).heatShort, "40° warm")
        XCTAssertEqual(try reading("hot", 40).heatInk.dark, Look.danger.dark)
        XCTAssertEqual(try reading("critical", 40).heatShort, "40° far too hot")
        XCTAssertEqual(try reading("", 104).heatInk.dark, Look.text.dark)
        XCTAssertEqual(try reading("hot", 104, old: true).heatInk.dark, Look.muted.dark)
    }

    // MARK: - the presses

    /// A refusal stays under its own control, and the control goes back.
    func testARefusalIsSaidWhereItWasPressed() async throws {
        var sent: [Wire] = []
        let state = state(try answer()) { action in
            sent.append(action.body)
            return ActionResult(ok: false, detail: "Not tried on this Mac yet.")
        }
        let refused = await state.press("a1b2c3d4:panel",
                                        .set("a1b2c3d4", .kinds(["panel": true])), wanted: "on")
        XCTAssertFalse(refused.ok)
        XCTAssertEqual(state.refusals, ["a1b2c3d4:panel": "Not tried on this Mac yet."])
        XCTAssertEqual(state.wanted, [:])
        XCTAssertEqual(state.busy, [])
        XCTAssertEqual(sent.first?["action"] as? String, "test_machine_set")
        XCTAssertEqual((sent.first?["changes"] as? [String: [String: Bool]])?["kinds"],
                       ["panel": true])
        let both = TestMachineChange.name("Air").and(.address("t@air.local")).wire
        XCTAssertEqual(both as? [String: String], ["name": "Air", "address": "t@air.local"])
    }

    /// Closed and opened again, the sheet stands on the step the daemon waits
    /// on; the checks' advice is read before Prepare.
    func testTheSheetGoesOnWhereItWasLeft() throws {
        func open(_ step: String, asked: TestMachineAddStep? = nil, read: Bool = false,
                  _ more: (inout Wire) -> Void = { _ in }) throws -> TestMachineAddStep {
            let detail = try answer { wire in
                Self.edit(&wire) { $0["step"] = step; more(&$0) }
            }.machines[0]
            return .open(detail, asked: asked, adviceRead: read)
        }
        let good: (inout Wire) -> Void = { $0["checks"] = [["id": "login", "state": "ok"]] }
        let advice: (inout Wire) -> Void = { $0["checks"] = [["id": "sleep", "state": "warn"]] }
        XCTAssertEqual(.which, TestMachineAddStep.open(nil, asked: .trial, adviceRead: false))
        XCTAssertEqual(try open("trust") { $0["fingerprint_seen"] = "" }, .other)
        XCTAssertEqual(try open("trust"), .same)
        XCTAssertEqual(try open("checks"), .ready)
        XCTAssertEqual(try open("checks") { $0["checks"] = [Wire]() }, .ready)
        XCTAssertEqual(try open("checks", good), .ready, "the daemon counts the step")
        // How Prepare ended belongs to Prepare; it is no check that holds it back.
        let ended: (inout Wire) -> Void = {
            $0["checks"] = [["id": "login", "state": "ok"],
                            ["id": "prepare", "state": "warn", "words": "Stopped"]]
        }
        XCTAssertEqual(try open("prepare", ended), .prepare)
        XCTAssertEqual(try open("prepare", advice), .ready)
        XCTAssertEqual(try open("prepare", read: true, advice), .prepare)
        XCTAssertEqual(try open("trial", good), .trial)
        XCTAssertEqual(try open("done", asked: .which), .which)
        XCTAssertEqual(try open("trust", asked: .trial), .same, "not reached yet")
    }

    // MARK: - drawn

    private struct Shot {
        let name: String
        let size: NSSize
        /// Words that must be in reach of VoiceOver.
        var says: [String] = []
        let view: AnyView
    }

    private static let page = NSSize(width: 900, height: 900)
    /// The content's width in the smallest window, its sidebar folded.
    private static let narrow = NSSize(width: 640, height: 1180)

    private func three(_ wire: inout Wire) {
        let first = (wire["machines"] as? [Wire] ?? [Wire()])[0]
        var mini = first, studio = first
        mini.merge(["id": "b2", "name": "Mac mini", "state": "free", "runs": [Wire](),
                    "trust": ["matching": 10, "needed": 10, "alone": true]]) { $1 }
        mini["reading"] = ["cpu": 5, "chip_c": 40, "memory": 30, "thermal": "normal", "disk_gb": 210]
        studio.merge(["id": "c3", "name": "Studio in the back room", "state": "offline",
                      "why": "unreachable", "runs": [Wire](), "last": NSNull(),
                      "trust": ["matching": 0, "needed": 10]]) { $1 }
        studio["reading"] = ["old_since": Date().timeIntervalSince1970 - 5400]
        wire["machines"] = [first, mini, studio]
    }

    private func pages() throws -> [(String, TestMachinesSection, TestMachinesAnswer?)] {
        let whole = try answer()
        let all = try answer { wire in
            let first = (wire["machines"] as? [Wire] ?? [Wire()])[0]
            wire["machines"] = ["a1b2c3d4", "b2", "c3"].map { id in
                first.merging(["id": id]) { $1 }
            }
        }
        func one(_ change: @escaping (inout Wire) -> Void) throws -> TestMachinesSection {
            try section { wire in Self.edit(&wire, 0, change); wire["here"] = Wire() }
        }
        return [
            ("none", try section { $0["machines"] = [Wire]() }, whole),
            ("one-testing", try section(), whole),
            ("one-free", try one {
                $0["state"] = "free"; $0["runs"] = [Wire]()
                $0["reading"] = ["cpu": 5, "chip_c": 40, "memory": 30, "thermal": "normal",
                                 "charging": true, "battery": 100, "disk_gb": 76, "lid_closed": false]
            }, whole),
            ("one-hot", try one {
                $0["state"] = "not_ready"; $0["why"] = "hot"; $0["runs"] = [Wire]()
                $0["reading"] = ["cpu": 95, "chip_c": 104, "memory": 85, "thermal": "hot",
                                 "charging": false, "battery": 40, "disk_gb": 12, "lid_closed": true]
            }, whole),
            ("one-setting-up", try one {
                $0["state"] = "setting_up"; $0["on"] = false; $0["runs"] = [Wire]()
                $0["reading"] = Wire(); $0["last"] = NSNull()
            }, try answer { Self.edit(&$0) { $0["step"] = "trust" }; $0["runs"] = [Wire]() }),
            ("one-offline", try one {
                $0["state"] = "offline"; $0["why"] = "unreachable"; $0["runs"] = [Wire]()
                $0["reading"] = ["old_since": Date().timeIntervalSince1970 - 5400]
            }, nil),
            ("three", try section { three(&$0) }, all),
        ]
    }

    private func client(_ section: TestMachinesSection) throws -> DaemonClient {
        let client = DaemonClient()
        client.snapshot = try AskFixtures.snapshot()
        client.snapshot.testMachines = section
        return client
    }

    private func shots() throws -> [Shot] {
        var shots: [Shot] = []
        for (name, section, answer) in try pages() {
            let client = try client(section)
            let first = section.machines.first?.name
            let add = "Add a machine"
            for (suffix, size) in [("", Self.page), ("--narrow", Self.narrow)]
            where suffix.isEmpty || ["one-testing", "three"].contains(name) {
                shots.append(Shot(
                    name: "page-\(name)\(suffix)", size: size,
                    says: [first, add].compactMap { $0 },
                    view: AnyView(TestMachinesPage(client: client, state: state(answer)))))
            }
            for (suffix, width) in [("", 1160.0), ("--narrow", 600.0)] {
                shots.append(Shot(
                    name: "tile-\(name)\(suffix)", size: NSSize(width: width, height: 260),
                    says: [first == nil ? "Add a Mac to run tests elsewhere" : "Testing machines"],
                    view: AnyView(TestMachinesTile(snapshot: client.snapshot, open: {})
                        .padding(16).frame(maxHeight: .infinity, alignment: .top)
                        .background(Look.canvas))))
            }
        }
        let settings = try answer { wire in
            var runs = wire["runs"] as? [Wire] ?? []
            runs[2]["compared"] = "wrong_yes"
            wire["runs"] = runs
        }
        let refused = state(settings)
        shots.append(Shot(
            name: "card-settings-open", size: NSSize(width: 860, height: 640),
            says: ["Send tests", "iPhone tests"],
            view: AnyView(TestMachineCard(machine: try section().machines[0], state: refused,
                                          open: true)
                .padding(16).frame(maxHeight: .infinity, alignment: .top)
                .background(Look.canvas))))

        let job: Wire = ["kind": "prepare", "percent": 35, "words": "Copying the project",
                         "since": Date().timeIntervalSince1970 - 130]
        let good: [Wire] = [["id": "a", "state": "ok", "words": "It answers"]]
        let steps: [(String, TestMachineAddStep?, Bool, Wire, String)] = [
            ("1-which", nil, false, [:], "Continue"),
            ("2-other", nil, false, ["step": "trust", "fingerprint_seen": ""], "Copy the line"),
            ("3-same", nil, false, ["step": "trust"], "They match"),
            ("3-differ", nil, true, ["step": "trust"], "Look again"),
            ("4-ready", nil, false, ["step": "checks"], "Check again"),
            ("5-prepare", nil, false, ["step": "prepare", "checks": good], "Prepare"),
            ("5-stopped", nil, false,
             ["step": "prepare", "checks": good + [["id": "prepare", "state": "warn",
                                                    "words": "Not finished: something went wrong"]]],
             "Prepare"),
            ("5-preparing", nil, false, ["step": "prepare", "checks": good, "job": job], "Stop"),
            ("6-trial", nil, false, ["step": "trial", "checks": good], "Start the trial"),
            ("6-done", nil, false, ["step": "done", "checks": good], "Done"),
        ]
        for (name, asked, differs, change, says) in steps {
            let answer = try answer { wire in
                Self.edit(&wire) { $0.merge(change) { $1 } }
                if name == "6-trial" { wire["runs"] = [Wire]() }
            }
            shots.append(Shot(
                name: "sheet-\(name)", size: NSSize(width: 580, height: 560), says: [says, "Close"],
                view: AnyView(TestMachineAddSheet(
                    state: state(answer), machine: change.isEmpty ? "" : "a1b2c3d4", asked: asked,
                    differs: differs, name: { $0.isEmpty ? nil : "MacBook Air" }, close: {}))))
        }
        return shots
    }

    private func window(_ shot: Shot, dark: Bool, contrast: Bool = false) -> DemoWindow {
        var look = LookOptions()
        look.moreContrast = contrast
        let window = DemoWindow(size: shot.size, appearance: dark ? .darkAqua : .aqua) {
            shot.view.environment(\.lookOptions, look)
        }
        window.settle(0.15)
        return window
    }

    /// The tile, the page and every step of the sheet draw with none, one and
    /// three Macs, at the smallest width too: each verb is there, and no
    /// button leaves the picture or lies on another.
    func testTheTileThePageAndTheSheetAreDrawnWhole() throws {
        _ = NSApplication.shared
        defer { DemoWindow.stopAccessibility() }
        for shot in try shots() {
            let window = window(shot, dark: true)
            defer { window.close() }
            var all = buttons(in: window)
            if shot.name.hasPrefix("sheet"), let close = all.first(where: { $0.label == "Close" }) {
                // Rows scrolled below the sheet's last line are not on screen.
                all.removeAll { $0.label != "Close" && $0.frame.maxY > close.frame.minY - 14 }
            }
            let spoken = window.words()
            for words in shot.says {
                XCTAssertTrue(spoken.contains(words), "\(shot.name) has no \(words)")
            }
            XCTAssertEqual(overlaps(all), [], shot.name)
            for button in all {
                XCTAssertGreaterThanOrEqual(button.frame.minX, -1, "\(shot.name) \(button.label)")
                XCTAssertLessThanOrEqual(button.frame.maxX, shot.size.width + 1,
                                         "\(shot.name) \(button.label)")
            }
        }
        // An older daemon, or no code here and nothing listed: no tile.
        XCTAssertFalse(TestMachinesTile.shown(TestMachinesSection()))
        XCTAssertFalse(TestMachinesTile.shown(try section {
            $0["usable"] = false; $0["machines"] = [Wire]()
        }))
    }

    func testRenderPicturesOnRequest() throws {
        guard let path = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_OUT"], !path.isEmpty
        else { throw XCTSkip("Set DARK_ARMY_LOOK_OUT to write the Testing Machines pictures.") }
        _ = NSApplication.shared
        let out = URL(fileURLWithPath: path, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        for shot in try shots() {
            for look in ["dark", "light", "contrast"]
            where look != "contrast" || shot.name.hasPrefix("page-one-testing") {
                let window = window(shot, dark: look != "light", contrast: look == "contrast")
                window.settle(0.3)
                try window.write(to: out.appendingPathComponent("\(shot.name)--\(look).png"))
                window.close()
            }
        }
    }
}
