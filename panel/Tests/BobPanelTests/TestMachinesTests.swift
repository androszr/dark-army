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
        XCTAssertEqual(whole.here.stays.map(\.why), ["not_tried"])
        XCTAssertEqual(air.rests.map(TestMachineWords.rest).count, 1)
        XCTAssertEqual(TestMachineWords.waiting(whole.here.line + ["panel"]),
                       "Waiting: Mac app tests (2), iPhone tests")
        XCTAssertEqual(TestMachineWords.title("", kind: "phone", trial: false), "iPhone tests")
        let page = try answer()
        let detail = try XCTUnwrap(page.detail(air.id))
        XCTAssertEqual(detail.runsMost, 2)
        XCTAssertEqual(detail.automaticSide, 8)
        XCTAssertEqual(detail.checks.count, 11)
        XCTAssertEqual(detail.hourCPU.count, 60)
        XCTAssertNil(detail.hourCPU[20].cpu)
        XCTAssertEqual(page.runs.map(\.title), ["Retry button on failed links", "Wider machine box",
                                                "Names for codes in the chat", "", ""],
                       "sent oldest first, read newest first")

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
        let room = TestMachineWords.room(air.reading)
        XCTAssertEqual(room.free, "76 GB free of 228 GB")
        XCTAssertTrue(room.tests.hasPrefix("Dark Army's tests use 14 GB. Leftovers last cleared "))
        XCTAssertTrue(room.tests.hasSuffix(", freed 3.4 GB"))
        // On its battery it is as good as on its charger; the plug is a sign.
        let power = TestMachineFacts.facts(air.reading).first { $0.id == "power" }
        XCTAssertEqual([power?.value, power?.symbol], ["95%", "powerplug.fill"])
        func lines(_ disk: Int) throws -> TestMachinesTile.Line {
            let low = try section { Self.edit(&$0) { $0["reading"] = ["disk_gb": disk] } }
            return TestMachinesTile.lines(low, vitals: VitalsSection(), power: PowerSection())[0]
        }
        XCTAssertEqual([try lines(20).room, try lines(9).room], ["", "9 GB free"])
        XCTAssertTrue(TestMachineWords.room(try lines(9).reading).free.contains("No tests go there"))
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
        let reasons = ["off", "not_ready", "unreachable", "untrusted", "battery",
                       "would_sleep", "unplugged", "hot", "disk",
                       "asleep", "signed_out", "busy", "resting", "not_now", "kind_off",
                       "secret_file", "test_tools_changed", "spot_check", "lost", "unclear"]
        let here = reasons.map(TestMachineWords.whyHere)
        XCTAssertEqual(Set(here).count, reasons.count)
        for words in here + reasons.map(TestMachineWords.whyNow) {
            XCTAssertFalse(words.isEmpty || words.contains("_"), words)
        }
        XCTAssertEqual(TestMachineWords.whyHere("") + TestMachineWords.whyNow(""), "")
        let stays = ["not_tried", "kind_off", "not_now", "decides", "no_suite", "no_folder",
                     "resting", "review", "moon"].map { TestMachineWords.stays($0, "Air") }
        XCTAssertEqual(Set(stays).count, 9)
        XCTAssertTrue(TestMachineWords.stays("resting", "Air", until: 1).contains(", until "))
        XCTAssertFalse(stays.joined().contains("_"))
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
        // Offline is old at once, before any stamp says so.
        let away = try section { wire in
            Self.edit(&wire) { $0["state"] = "offline"; $0["why"] = "unreachable"; $0["runs"] = [Wire]() }
        }.machines[0].reading
        XCTAssertNil(away.oldSince)
        XCTAssertEqual(away.heatInk.dark, Look.muted.dark)
        XCTAssertEqual(away.heatShort, "92°")
        XCTAssertEqual(TestMachineFacts.facts(away).first { $0.id == "chip" }?.value, "92°")
        // The hour ends now: a sample ten minutes old stands ten minutes in.
        let bars = TestMachineHour.bars([(at: 1000, cpu: 5), (at: 6400, cpu: 7), (at: 6500, cpu: nil)],
                                        now: 7000)
        XCTAssertEqual(bars.map(\.minutesAgo), [10])
    }

    // MARK: - the presses

    /// A refusal stays under its own control, and the control goes back.
    func testARefusalIsSaidWhereItWasPressed() async throws {
        var sent: [Wire] = []
        let state = state(try answer()) { action in
            sent.append(action.body)
            return ActionResult(ok: false, detail: "Not tried on that Mac yet.")
        }
        let refused = await state.press("a1b2c3d4:panel",
                                        .set("a1b2c3d4", .kinds(["panel": true])), wanted: "on")
        try await pressOutlastsAnOlderRead()
        XCTAssertFalse(refused.ok)
        XCTAssertEqual(state.refusals, ["a1b2c3d4:panel": "Not tried on that Mac yet."])
        XCTAssertEqual(state.wanted, [:])
        XCTAssertEqual(state.busy, [])
        XCTAssertEqual(sent.first?["action"] as? String, "test_machine_set")
        XCTAssertEqual((sent.first?["changes"] as? [String: [String: Bool]])?["kinds"],
                       ["panel": true])
        let both = TestMachineChange.name("Air").and(.address("t@air.local")).wire
        XCTAssertEqual(both as? [String: String], ["name": "Air", "address": "t@air.local"])

        let trial = TestMachineAction.trial("a", kind: "phone").body
        XCTAssertEqual(trial["kind"] as? String, "phone")

        // Another step of the sheet is a fresh start; the card keeps its own.
        await state.press("a1b2c3d4:step3", .look("a1b2c3d4"))
        state.leaveSteps(but: ["a1b2c3d4:step3"])
        XCTAssertEqual(state.refusals.count, 2)
        state.leaveSteps()
        XCTAssertEqual(Array(state.refusals.keys), ["a1b2c3d4:panel"])

        // Only an answer can say that Dark Army is too old for the page.
        func standing(_ available: Bool = false, pictured: Bool = false, silent: Bool = false,
                      failed: Bool = false, tooOld: Bool = false) -> TestMachinesPage.Standing {
            TestMachinesPage.standing(available: available, pictured: pictured, silent: silent,
                                      failed: failed, tooOld: tooOld)
        }
        XCTAssertEqual(standing(), .loading)
        XCTAssertEqual(standing(failed: true), .failed)
        XCTAssertEqual(standing(pictured: true, silent: true), .failed)
        XCTAssertEqual(standing(pictured: true), .tooOld)
        XCTAssertEqual(standing(tooOld: true), .tooOld)
        XCTAssertEqual(standing(true, pictured: true, silent: true, failed: true), .page)
    }

    /// A press stays busy until an answer asked for after it is on screen,
    /// even where a read begun before it overtakes its own.
    private func pressOutlastsAnOlderRead() async throws {
        let answer = try answer()
        var reads = 0
        var state: TestMachinesState!
        state = TestMachinesState(read: {
            reads += 1
            // The first read after the press is overtaken by the page's own.
            if reads == 1 { Task { await state.load() }; try? await Task.sleep(nanoseconds: 50_000_000) }
            return .answer(answer)
        }, send: { _ in (ActionResult(ok: true, detail: ""), "") })
        await state.press("a:on", .set("a", .on(true)))
        XCTAssertEqual(state.busy, [])
        XCTAssertNotNil(state.answer)
        XCTAssertGreaterThan(reads, 1)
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
        // A check going on is told apart from their jobs: a window opened
        // meanwhile says so, and the step stays.
        let going: Wire = ["kind": "check", "percent": NSNull(), "words": "", "since": 1]
        XCTAssertEqual(try open("prepare") { advice(&$0); $0["job"] = going }, .ready)
        let first = try answer { wire in
            Self.edit(&wire) { $0["job"] = going; $0["checks"] = [Wire]() }
        }
        XCTAssertNil(first.machines[0].job)
        XCTAssertTrue(state(first).isChecking(first.machines[0].id))
        // Nor is a trial of the iPhone's tests a step of the sheet.
        let trying = try answer { wire in
            Self.edit(&wire) { $0["job"] = ["kind": "trial", "test": "phone", "since": 1] as Wire }
        }.machines[0]
        XCTAssertNil(trying.job)
        XCTAssertEqual(trying.trying?.test, "phone")
        // Never tried, tried and failed, and proved but still off, each in words.
        func trials(_ wire: Wire) throws -> String {
            TestMachineWords.trials(try AskFixtures.decode(wire, as: TestMachineDetail.Kind.self), "Air")
        }
        XCTAssertEqual(try trials([:]), "Never tried on Air")
        XCTAssertTrue(try trials(["last": ["at": 5, "result": "failed"] as Wire])
            .hasPrefix("Last trial failed"))
        XCTAssertTrue(try trials(["tried": true, "last": ["at": 5, "result": "passed"] as Wire])
            .hasSuffix("Switch it on to send them there"))
        XCTAssertEqual(try open("prepare", read: true, advice), .prepare)
        XCTAssertEqual(try open("trial", good), .trial)
        XCTAssertEqual(try open("done", asked: .which), .which)
        XCTAssertEqual(try open("trust", asked: .trial), .same, "not reached yet")
        // Looked for again after it was trusted: the code is shown.
        XCTAssertEqual(try open("done", asked: .same), .same)
        let ready = [(true, true, "free"), (true, true, "night"), (true, false, "free"),
                     (false, true, "free")].map {
            TestMachineWords.ready("Air", good: $0.0, on: $0.1, when: $0.2)
        }
        XCTAssertEqual(Set(ready).count, 4)
        XCTAssertTrue(ready[2].contains("switched off") && ready[3].contains("did not pass"))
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
        // One kind never tried or on trial, one proved and off.
        func kinds(trying: Bool) throws -> TestMachinesAnswer { try answer { wire in
            let now = Date().timeIntervalSince1970
            Self.edit(&wire) {
                var kinds = $0["kinds"] as? Wire ?? Wire()
                kinds["phone"] = ["tried": true, "last": ["at": now - 4000, "result": "passed",
                                                          "seconds": 1500] as Wire] as Wire
                kinds["panel"] = Wire()
                $0["kinds"] = kinds
                guard trying else { return }
                $0["job"] = ["kind": "trial", "test": "panel", "percent": 35, "words": "Testing",
                             "since": now - 400] as Wire
            }
        } }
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
            ("one-testing", try section { wire in
                var here = wire["here"] as? Wire ?? Wire()
                here["stays"] = [Wire]()
                wire["here"] = here
                Self.edit(&wire) {
                    $0["runs"] = [["kind": "panel", "trial": true, "percent": 35,
                                   "since": Date().timeIntervalSince1970 - 400] as Wire]
                }
            }, try kinds(trying: true)),
            // Free, while Mac app tests go and wait here: the reason is said.
            ("one-free", try section { wire in
                Self.edit(&wire) {
                    $0["state"] = "free"; $0["runs"] = [Wire]()
                    $0["reading"] = ["cpu": 5, "chip_c": 40, "memory": 30, "thermal": "normal",
                                     "charging": true, "battery": 100, "disk_gb": 76,
                                     "lid_closed": false]
                }
                var here = wire["here"] as? Wire ?? Wire()
                here["stays"] = [["kind": "panel", "why": "not_tried", "machine": "a1b2c3d4"],
                                 ["kind": "phone", "why": "kind_off", "machine": "a1b2c3d4"],
                                 ["kind": "merges", "why": "decides", "machine": "a1b2c3d4"]]
                wire["here"] = here
            }, try kinds(trying: false)),
            ("one-hot", try one {
                $0["state"] = "not_ready"; $0["why"] = "hot"; $0["runs"] = [Wire]()
                $0["reading"] = ["cpu": 95, "chip_c": 104, "memory": 85, "thermal": "hot",
                                 "charging": false, "battery": 40, "disk_gb": 12,
                                 "disk_total_gb": 228, "lid_closed": true]
            }, whole),
            ("one-setting-up", try one {
                $0["state"] = "setting_up"; $0["on"] = false; $0["runs"] = [Wire]()
                $0["reading"] = Wire(); $0["last"] = NSNull()
            }, try answer { Self.edit(&$0) { $0["step"] = "trust" }; $0["runs"] = [Wire]() }),
            // Silent a moment ago: the last figures are there, and are old.
            ("one-just-offline", try one {
                $0["state"] = "offline"; $0["why"] = "unreachable"; $0["runs"] = [Wire]()
            }, try answer { wire in
                Self.edit(&wire) { $0["hour"] = Array(($0["hour"] as? [Any] ?? []).dropLast(9)) }
            }),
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
            where suffix.isEmpty || ["none", "one-testing", "three"].contains(name) {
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
        for (suffix, width) in [("", 860.0), ("--narrow", Self.narrow.width)] {
            shots.append(Shot(
                name: "card-settings-open\(suffix)", size: NSSize(width: width, height: 760),
                says: ["Send tests", "Mac app tests", "need one more part of Xcode there", "again for the iPhone tests"],
                view: AnyView(TestMachineCard(machine: try section().machines[0], state: refused,
                                              open: true)
                    .padding(16).frame(maxHeight: .infinity, alignment: .top)
                    .background(Look.canvas))))
        }

        let job: Wire = ["kind": "prepare", "percent": 35, "words": "Copying the project",
                         "since": Date().timeIntervalSince1970 - 130]
        let good: [Wire] = [["id": "a", "state": "ok", "words": "It answers"]]
        let steps: [(String, TestMachineAddStep?, Bool, Wire, String)] = [
            ("1-which", nil, false, [:], "Continue"),
            ("2-other", nil, false, ["step": "trust", "fingerprint_seen": ""], "Copy the line"),
            ("3-same", nil, false, ["step": "trust"], "They match"),
            ("3-look", .same, false, ["step": "done", "fingerprint_seen": ""], "Look"),
            ("3-differ", nil, true, ["step": "trust"], "Look again"),
            ("4-ready", nil, false, ["step": "checks"], "Check again"),
            ("5-prepare", nil, false, ["step": "prepare", "checks": good], "Prepare"),
            ("5-stopped", nil, false,
             ["step": "prepare", "checks": good + [["id": "prepare", "state": "warn",
                                                    "words": "Not finished: something went wrong"]]],
             "Prepare"),
            ("5-preparing", nil, false, ["step": "prepare", "checks": good, "job": job], "Stop"),
            ("6-trial", nil, false, ["step": "trial", "checks": good], "Start the trial"),
            ("6-failed", nil, false,
             ["step": "done", "checks": good + [["id": "trial", "state": "warn",
                                                 "words": "Some tests failed there"]]], "Run it again"),
            ("6-done", nil, false, ["step": "done", "checks": good], "Done"),
        ]
        let air = try section().machines[0]
        shots.append(Shot(
            name: "sheet-0-loading", size: NSSize(width: 580, height: 560), says: ["Close"],
            view: AnyView(TestMachineAddSheet(state: state(nil), id: air.id, machine: { _ in air },
                                              close: {}))))
        for (name, asked, differs, change, says) in steps {
            let answer = try answer { wire in
                Self.edit(&wire) { $0.merge(change) { $1 } }
                if name == "6-trial" { wire["runs"] = [Wire]() }
            }
            shots.append(Shot(
                name: "sheet-\(name)", size: NSSize(width: 580, height: 560), says: [says, "Close"],
                view: AnyView(TestMachineAddSheet(
                    state: state(answer), id: change.isEmpty ? "" : air.id, asked: asked,
                    differs: differs, machine: { $0.isEmpty ? nil : air }, close: {}))))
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

    /// What one window shows, one shot after another.
    private final class Stage: ObservableObject {
        @Published var shot: Shot?
    }

    private struct StageView: View {
        @ObservedObject var stage: Stage

        var body: some View {
            ZStack(alignment: .topLeading) {
                Color.clear
                if let shot = stage.shot {
                    shot.view.frame(width: shot.size.width, height: shot.size.height)
                        .id(shot.name)
                }
            }
        }
    }

    /// The shots where something can be cut off: the fullest page, tile and
    /// card at the smallest width, the empty page, and the sheet's fullest
    /// steps. The others are drawn by the pictures on request.
    private static let tight = ["page-three--narrow", "page-none--narrow", "tile-three--narrow",
                                "card-settings-open--narrow", "sheet-1-which", "sheet-2-other",
                                "sheet-4-ready"]

    /// The tile, the page, the card and the sheet are drawn whole where they
    /// are tightest: each verb is there, and no button leaves the picture or
    /// lies on another. One window holds them in turn.
    func testTheTileThePageAndTheSheetAreDrawnWhole() throws {
        _ = NSApplication.shared
        defer { DemoWindow.stopAccessibility() }
        let shots = try shots().filter { Self.tight.contains($0.name) }
        XCTAssertEqual(Set(shots.map(\.name)), Set(Self.tight))
        let stage = Stage()
        let window = DemoWindow(size: Self.narrow) { StageView(stage: stage) }
        defer { window.close() }
        for shot in shots {
            stage.shot = shot
            // As long as it takes for its words to be there, and no longer.
            let limit = Date().addingTimeInterval(3)
            var spoken = ""
            repeat {
                RunLoop.main.run(until: Date().addingTimeInterval(0.03))
                window.host.layoutSubtreeIfNeeded()
                spoken = window.words()
            } while !shot.says.allSatisfy(spoken.contains) && Date() < limit
            for words in shot.says {
                XCTAssertTrue(spoken.contains(words), "\(shot.name) has no \(words)")
            }
            var all = buttons(in: window)
            XCTAssertFalse(all.isEmpty, shot.name)
            if shot.name.hasPrefix("sheet"), let close = all.first(where: { $0.label == "Close" }) {
                // Rows scrolled below the sheet's last line are not on screen.
                all.removeAll { $0.label != "Close" && $0.frame.maxY > close.frame.minY - 14 }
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
