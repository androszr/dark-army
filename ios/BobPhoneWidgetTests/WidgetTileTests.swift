import SwiftUI
import XCTest

/// The home-screen tile and the Lock Screen circle, tested for the first
/// time.
///
/// `host/tests/test_phone_widget.py` asserts that `TickRing.spoken(` is
/// *called*, that `rotationHours = 12`, and the hero's literals. None of
/// that reaches the arithmetic: the 30° comfort step, the
/// `min`/`max` clamps, the three-way centre, the double-modulus that keeps a
/// pre-1970 bucket in range, or the deliberate exclusion of `faces` from
/// `figures`.
///
/// No `import BobPhone` and no `@testable`: the widget's five sources are
/// compiled into this bundle, so its types are internal to this module.
/// The trade-off is stated in the plan — these exercise a second compilation
/// of those sources rather than the shipped appex binary; the appex is still
/// linked in the same run, because the app target depends on it.
///
/// Seam: plain values and `JSONDecoder` over string literals. Nothing here
/// reads or writes the note on disk — that touches a real App Group
/// container; only the `Codable` half is exercised.
///
/// One consequence to keep in mind before adding a case here: `Bundle.main`
/// in the shipped appex *is* the appex, but this bundle is hosted by
/// `BobPhone.app`, so here it is the **app**. A portrait- or brand-loading
/// test added to this target would therefore read the app's resources and
/// pass even if that resource had fallen out of the appex's own copy phase.
/// Keep such a test in `host/tests/test_portrait_tree.py`, where it can see
/// both trees.
@MainActor
final class WidgetTileTests: XCTestCase {

    // MARK: - the ring's step

    func testTheStepIsThirtyDegreesUpToTheComfortFloor() {
        XCTAssertEqual(TickRing.step(live: 0), 30.0, accuracy: 0.0001)
        XCTAssertEqual(TickRing.step(live: 1), 30.0, accuracy: 0.0001)
        XCTAssertEqual(TickRing.step(live: 12), 30.0, accuracy: 0.0001)
    }

    func testAboveTheFloorTheCircleIsDividedByTheRealCount() {
        XCTAssertEqual(TickRing.step(live: 13), 360.0 / 13.0, accuracy: 0.0001)
    }

    // MARK: - the ticks

    func testTicksAscendByTheStepWithTheNeedyOnesHeavyAndFirst() {
        let ticks = TickRing.ticks(needsYou: 2, working: 3)
        XCTAssertEqual(ticks.count, 5)
        let step = TickRing.step(live: 5)
        for (index, tick) in ticks.enumerated() {
            XCTAssertEqual(tick.degrees, Double(index) * step, accuracy: 0.0001)
            XCTAssertEqual(tick.heavy, index < 2, "tick \(index)")
        }
    }

    func testNegativeCountsClampToZeroRatherThanCrashing() {
        // `0..<live` traps on a negative bound; the clamps are what stops a
        // ragged snapshot taking the tile down.
        XCTAssertTrue(TickRing.ticks(needsYou: -3, working: -2).isEmpty)
        XCTAssertEqual(TickRing.ticks(needsYou: -3, working: 2).count, 2)
    }

    // MARK: - thinning and the pen widths

    func testThinningIsWholeUpToTwelveAndLowerAbove() {
        XCTAssertEqual(TickRing.thinning(live: 0), 1.0, accuracy: 0.0001)
        XCTAssertEqual(TickRing.thinning(live: 12), 1.0, accuracy: 0.0001)
        XCTAssertLessThan(TickRing.thinning(live: 24), 1.0)
        XCTAssertGreaterThan(TickRing.thinning(live: 24), 0.0)
    }

    func testThePenWidthsHoldTheirFloorsOnACrowdedRing() {
        XCTAssertEqual(TickRing.heavyWidth(live: 100), 1.6, accuracy: 0.0001)
        XCTAssertEqual(TickRing.hairWidth(live: 100), 0.6, accuracy: 0.0001)
        XCTAssertGreaterThan(TickRing.heavyWidth(live: 1),
                             TickRing.hairWidth(live: 1))
    }

    // MARK: - the centre

    func testAnIdleCentreDrawsADashAndSaysIdle() {
        let centre = TickRing.centre(needsYou: 0, working: 0, stale: false)
        XCTAssertEqual(centre.text, "–")
        XCTAssertEqual(centre.caption, "IDLE")
        XCTAssertFalse(centre.waiting)
    }

    func testSomebodyWaitingOutranksWork() {
        let centre = TickRing.centre(needsYou: 2, working: 3, stale: false)
        XCTAssertEqual(centre.text, "2")
        XCTAssertEqual(centre.caption, "NEEDS")
        XCTAssertTrue(centre.waiting)
    }

    func testWorkAloneCountsTheWorkers() {
        let centre = TickRing.centre(needsYou: 0, working: 3, stale: false)
        XCTAssertEqual(centre.text, "3")
        XCTAssertEqual(centre.caption, "WORK")
        XCTAssertFalse(centre.waiting)
    }

    func testStaleAppendsOneQuestionMarkToTheCaptionAndNothingElse() {
        for (needs, work) in [(0, 0), (2, 3), (0, 3)] {
            let fresh = TickRing.centre(needsYou: needs, working: work,
                                        stale: false)
            let stale = TickRing.centre(needsYou: needs, working: work,
                                        stale: true)
            XCTAssertEqual(stale.caption, fresh.caption + "?")
            XCTAssertEqual(stale.text, fresh.text)
            XCTAssertEqual(stale.waiting, fresh.waiting)
        }
    }

    // MARK: - what VoiceOver reads

    func testTheSpokenSentenceCoversTheThreeStatesAndTheStaleTail() {
        XCTAssertEqual(TickRing.spoken(needsYou: 0, working: 0, stale: false),
                       "no agents running")
        XCTAssertEqual(TickRing.spoken(needsYou: 2, working: 3, stale: false),
                       "2 need you, 3 working")
        XCTAssertEqual(TickRing.spoken(needsYou: 0, working: 3, stale: false),
                       "nobody needs you, 3 working")

        let stale = TickRing.spoken(needsYou: 2, working: 3, stale: true)
        XCTAssertTrue(stale.hasPrefix("2 need you, 3 working"), stale)
        XCTAssertTrue(stale.hasSuffix("a while ago"), stale)
    }

    // MARK: - whose face this hour wears

    func testTheHourIsEpochBucketsAndNotACalendarValue() {
        // No calendar, no time zone, no locale: a local hour repeats once a
        // year at the DST fallback, which is a tile that visibly goes
        // backwards.
        XCTAssertEqual(FaceRotation.hour(Date(timeIntervalSince1970: 7_200)), 2)
        let now = Date(timeIntervalSince1970: 1_700_000_000)
        XCTAssertEqual(FaceRotation.hour(now.addingTimeInterval(3_600))
                       - FaceRotation.hour(now), 1)
    }

    private func faces(_ count: Int) -> [FleetSummary.Face] {
        (0..<count).map { FleetSummary.Face(slug: "slug\($0)", name: "n\($0)") }
    }

    func testAnEmptyRosterDrawsNoFace() {
        XCTAssertNil(FaceRotation.face([], at: Date()))
    }

    func testTheFaceIsTheHourModuloTheRoster() throws {
        let roster = faces(3)
        let date = Date(timeIntervalSince1970: 7_200)   // hour 2
        XCTAssertEqual(FaceRotation.face(roster, at: date)?.slug, "slug2")
        let next = Date(timeIntervalSince1970: 7_200 + 3_600)   // hour 3
        XCTAssertEqual(FaceRotation.face(roster, at: next)?.slug, "slug0")
    }

    func testAPre1970DateStillGetsAFace() {
        // The whole reason for `((h % n) + n) % n`: a negative bucket would
        // index out of range and trap.
        let roster = faces(3)
        let ancient = Date(timeIntervalSince1970: -7_200)
        XCTAssertNotNil(FaceRotation.face(roster, at: ancient))
    }

    // MARK: - the hero's words (UI audit B3: the slogan went)

    func testTheHeroSaysWhatTheTopAskWants() {
        func line(_ kind: String, _ tool: String = "") -> String {
            NeedsYouAttributes.ContentState(kind: kind, toolClass: tool).askLine
        }
        XCTAssertEqual(line("permission", "bash"), "wants to run a command")
        XCTAssertEqual(line("permission", "edit"), "wants to edit a file")
        XCTAssertEqual(line("permission", "write"), "wants to write a file")
        XCTAssertEqual(line("permission", "web"), "wants to use the web")
        XCTAssertEqual(line("permission", "mcp"), "wants to use a connected tool")
        XCTAssertEqual(line("permission", "other"), "wants to use a tool")
        // An older Mac (no class) or a word this build does not know.
        XCTAssertEqual(line("permission"), "wants permission")
        XCTAssertEqual(line("permission", "rm -rf /"), "wants permission")
        XCTAssertEqual(line("question"), "has a question")
        XCTAssertEqual(line("attention"), "needs you")
    }

    func testWithNobodyWaitingTheHeroCountsTheWorkers() throws {
        let idle = try summary(#"{"needsYou":0,"working":3,"todo":418}"#)
        XCTAssertFalse(idle.heroIsNeedsYou)
        XCTAssertEqual(idle.heroLine, "3 working")
        XCTAssertEqual(idle.countsLine, "418 to-do")
        let busy = try summary(#"{"needsYou":2,"working":3,"todo":418}"#)
        XCTAssertTrue(busy.heroIsNeedsYou)
        XCTAssertEqual(busy.heroLine, "2 need you")
        XCTAssertEqual(busy.countsLine, "3 working \u{00B7} 418 to-do")
    }

    func testTheLargeTileNamesAnEmptyFleetInWords() throws {
        let empty = try summary(#"{"needsYou":0,"working":0,"todo":4}"#)
        XCTAssertEqual(empty.largeHead, "Nobody is working")
        XCTAssertEqual(try summary(#"{"needsYou":0,"working":3}"#).largeHead, "3 working")
        XCTAssertEqual(try summary(#"{"needsYou":2,"working":0}"#).largeHead, "2 need you")
    }

    func testTheTopItemCarriesTheWaiterAndAnOlderNoteHasNone() throws {
        let note = try summary("""
        {"needsYou":1,"top":{"kind":"permission","session_id":"s1","request_id":"r1",\
        "name":"Cipher","slug":"cipher","tool_class":"bash"}}
        """)
        XCTAssertEqual(note.top?.name, "Cipher")
        XCTAssertEqual(note.top?.slug, "cipher")
        XCTAssertEqual(note.top?.toolClass, "bash")
        let old = try summary(#"{"needsYou":1,"top":{"kind":"permission","session_id":"s1"}}"#)
        XCTAssertEqual(old.top?.name, "")
        XCTAssertEqual(old.top?.toolClass, "")
    }

    // MARK: - the note the app leaves for the tile

    private func summary(_ json: String) throws -> FleetSummary {
        try JSONDecoder().decode(FleetSummary.self, from: Data(json.utf8))
    }

    func testANoteFromAnOlderAppKeepsTheDefaultDimAfter() throws {
        // Six hundred, not "open Dark Army": a summary written before `dimAfter`
        // existed must still draw.
        let note = try summary("{}")
        XCTAssertEqual(note.dimAfter, 600)
        XCTAssertEqual(note.needsYou, 0)
        XCTAssertEqual(note.working, 0)
        XCTAssertEqual(note.todo, 0)
        XCTAssertTrue(note.bars.isEmpty)
        XCTAssertTrue(note.faces.isEmpty)
    }

    func testAStatedDimAfterWins() throws {
        XCTAssertEqual(try summary(#"{"dimAfter": 900}"#).dimAfter, 900)
    }

    func testAnUnknownExtraKeyStillDecodes() throws {
        let note = try summary(#"{"needsYou": 2, "somethingNew": "later"}"#)
        XCTAssertEqual(note.needsYou, 2)
    }

    func testAFaceFromNothingStandsBy() throws {
        let face = try JSONDecoder().decode(FleetSummary.Face.self,
                                            from: Data("{}".utf8))
        XCTAssertEqual(face.rule, "sleep")
        XCTAssertEqual(face.slug, "")
    }

    func testASummaryRoundTripsThroughItsOwnEncoder() throws {
        let note = FleetSummary(
            needsYou: 2, working: 3, todo: 4, generatedAt: 1_700_000_000,
            dimAfter: 900,
            bars: [FleetSummary.Bar(provider: "claude", label: "week",
                                    percent: 41, stale: false)],
            faces: [FleetSummary.Face(slug: "cipher", name: "Cipher",
                                      doing: "working", rule: "work")])
        let data = try JSONEncoder().encode(note)
        XCTAssertEqual(try JSONDecoder().decode(FleetSummary.self, from: data),
                       note)
    }

    // MARK: - what "the numbers changed" means

    func testFiguresExcludesTheRoster() {
        // Deliberate, and must stay so: a roster flaps at turn cadence, and a
        // `faces` term here would spend a reload every poll while the numbers
        // a person acts on never moved.
        let one = FleetSummary(
            needsYou: 1, working: 2, todo: 3,
            faces: [FleetSummary.Face(slug: "cipher")])
        let two = FleetSummary(
            needsYou: 1, working: 2, todo: 3,
            faces: [FleetSummary.Face(slug: "vex")])
        XCTAssertNotEqual(one, two)
        XCTAssertEqual(one.figures.0, two.figures.0)
        XCTAssertEqual(one.figures.1, two.figures.1)
        XCTAssertEqual(one.figures.2, two.figures.2)
        XCTAssertEqual(one.figures.3, two.figures.3)
    }

    func testAChangedCountIsAChangedFigure() {
        let one = FleetSummary(needsYou: 1, working: 2, todo: 3)
        let two = FleetSummary(needsYou: 9, working: 2, todo: 3)
        XCTAssertNotEqual(one.figures.0, two.figures.0)
    }

    // MARK: - the dashboard blocks: live fleet and pipeline

    func testAnOlderNoteDecodesWithNoFleetAndNoStages() throws {
        let note = try JSONDecoder().decode(
            FleetSummary.self, from: Data(#"{"needsYou":1,"working":2,"todo":3}"#.utf8))
        XCTAssertTrue(note.fleet.isEmpty)
        XCTAssertTrue(note.stages.isEmpty)
        XCTAssertNil(note.reviewLine)
    }

    func testAStageMissingKeysStillDecodes() throws {
        let note = try JSONDecoder().decode(
            FleetSummary.self,
            from: Data(#"{"stages":[{"column":"done","count":3}]}"#.utf8))
        XCTAssertEqual(note.stages, [FleetSummary.Stage(column: "done", count: 3)])
        XCTAssertEqual(note.reviewLine, "3 to review")
    }

    func testTheFleetListLeavesOutTheTopWaiterAndKeepsTheCap() {
        let rows = ["a", "b", "c", "d"].map {
            FleetSummary.Face(slug: $0, name: $0, doing: "x", rule: "work", sessionId: $0)
        }
        let note = FleetSummary(top: FleetSummary.Top(kind: "question", sessionId: "a"),
                                fleet: rows)
        XCTAssertEqual(note.fleetRows(cap: 2).map(\.sessionId), ["b", "c"])
        XCTAssertEqual(FleetSummary(fleet: rows).fleetRows(cap: 3).map(\.sessionId),
                       ["a", "b", "c"])
        XCTAssertTrue(note.fleetRows(cap: 0).isEmpty)
    }

    func testTheMediumTileDrawsFourStagesAndNoReviewLineForAnEmptyDone() {
        let note = FleetSummary(stages: ["prep", "backlog", "in_progress", "done", "deploy"]
            .map { FleetSummary.Stage(column: $0, name: $0, count: 0) })
        XCTAssertEqual(note.tileStages.map(\.column), ["prep", "backlog", "in_progress", "done"])
        XCTAssertNil(note.reviewLine)
    }

    // MARK: - the new note keys and the tiles

    func testAnOlderNoteHasNoWaitStartAndNoChiefCount() throws {
        let old = try summary(#"{"needsYou":1,"top":{"kind":"permission","session_id":"s1"}}"#)
        XCTAssertEqual(old.top?.since, 0)
        XCTAssertEqual(old.chiefWaiting, 0)
        let junk = try summary(#"{"chiefWaiting":"x","top":{"since":"y"}}"#)
        XCTAssertEqual(junk.chiefWaiting, 0)
        XCTAssertEqual(junk.top?.since, 0)
        let new = try summary(#"{"chiefWaiting":3,"top":{"since":1700000000}}"#)
        XCTAssertEqual(new.chiefWaiting, 3)
        XCTAssertEqual(new.top?.since, 1_700_000_000)
    }

    func testTheTilesWords() {
        XCTAssertEqual(FleetSummary(needsYou: 3).oldLine, "3 needed you")
        XCTAssertEqual(FleetSummary(working: 4).oldLine, "4 were working")
        XCTAssertEqual(FleetSummary(needsYou: 3).moreWaiting, "2 more wait")
        XCTAssertEqual(FleetSummary(needsYou: 2).moreWaiting, "1 more waits")
        XCTAssertEqual(FleetSummary(needsYou: 1).moreWaiting, "")
        XCTAssertNil(ChiefTalkWidget.waitingLine(0))
        XCTAssertEqual(ChiefTalkWidget.waitingLine(1), "1 question waits")
        XCTAssertEqual(ChiefTalkWidget.waitingLine(3), "3 questions wait")
    }

    /// A review run no session is bound to has no cast face: the small tile
    /// never puts another agent's face beside "<project> asks".
    func testAWaiterWithNoFaceNeverWearsAnotherAgents() {
        let worker = FleetSummary.Face(slug: "vex", name: "Vex", rule: "work")
        var note = FleetSummary(needsYou: 1, working: 1, faces: [worker])
        note.top = FleetSummary.Top(kind: "review", name: "dark-army")
        XCTAssertEqual(note.leadingFace?.slug, "")
        XCTAssertEqual(note.leadingFace?.rule, "alert")
        note.top = FleetSummary.Top(kind: "permission", name: "Ledger", slug: "ledger")
        XCTAssertEqual(note.leadingFace?.slug, "ledger")
        // An older note names no waiter, and a quiet one has none.
        note.top = nil
        XCTAssertEqual(note.leadingFace, worker)
        XCTAssertEqual(FleetSummary(working: 1, faces: [worker]).leadingFace, worker)
    }

    func testTheChiefsTileTurnsOldAtTheNotesOwnTime() {
        var note = FleetSummary(generatedAt: 1_000, dimAfter: 900)
        note.chiefWaiting = 3
        let fresh = ChiefTalkWidget.entries(note: note, now: Date(timeIntervalSince1970: 1_100))
        XCTAssertEqual(fresh.map(\.old), [false, true])
        XCTAssertEqual(fresh.last?.date, Date(timeIntervalSince1970: 1_900))
        let late = ChiefTalkWidget.entries(note: note, now: Date(timeIntervalSince1970: 5_000))
        XCTAssertEqual(late.map(\.old), [true])
        XCTAssertEqual(ChiefTalkWidget.entries(note: nil, now: Date()).map(\.waiting), [0])
    }

    /// A tile is dark in both looks: every pixel on a light iPhone is the
    /// pixel on a dark one. The Lock Screen circle and wide tile are left
    /// out, because iOS tints those itself.
    func testEveryTileDrawsTheSameOnALightAndADarkIPhone() throws {
        let now = Date().timeIntervalSince1970
        var asking = FleetSummary(needsYou: 3, working: 4, generatedAt: now, faces: faces(4))
        asking.top = FleetSummary.Top(kind: "permission", sessionId: "s1", requestId: "r1",
                                      name: "Ledger", slug: "ledger", toolClass: "bash",
                                      since: now - 120)
        let quiet = FleetSummary(working: 4, generatedAt: now,
                                 bars: [FleetSummary.Bar(provider: "claude", label: "5h",
                                                         percent: 34, stale: false)],
                                 faces: faces(4))
        var old = asking
        old.generatedAt = now - 7200
        let small = CGSize(width: 170, height: 170)
        let medium = CGSize(width: 364, height: 170)
        let large = CGSize(width: 364, height: 382)
        let tiles: [(String, AnyView, CGSize)] = [
            ("small asking", AnyView(SmallFleetView(summary: asking, stale: false)), small),
            ("medium asking", AnyView(MediumFleetView(summary: asking, stale: false,
                                                      face: asking.faces.first)), medium),
            ("large asking", AnyView(LargeFleetView(summary: asking, stale: false)), large),
            ("small quiet", AnyView(SmallFleetView(summary: quiet, stale: false)), small),
            ("medium quiet", AnyView(MediumFleetView(summary: quiet, stale: false,
                                                     face: quiet.faces.first)), medium),
            ("large quiet", AnyView(LargeFleetView(summary: quiet, stale: false)), large),
            ("old numbers", AnyView(MediumFleetView(summary: old, stale: true, face: nil)), medium),
            ("not connected", AnyView(NotConnectedView()), medium),
            ("chief", AnyView(ChiefTalkWidget.Face(waiting: 3)), small),
        ]
        for more in [false, true] {
            for (name, tile, size) in tiles {
                let framed = tile.padding(14)
                    .frame(width: size.width, height: size.height)
                    .background(WidgetTheme.bg)
                try TileLooks.assertSame(framed, size: size, more: more, name)
            }
        }
    }

    /// The words of a tile read on the tile's ground, which never turns light.
    func testEveryTextRoleReadsOnTheTile() throws {
        let light = UITraitCollection(userInterfaceStyle: .light)
        for (ink, name) in [(WidgetTheme.text, "text"), (WidgetTheme.muted, "muted"),
                            (WidgetTheme.accent, "accent"), (WidgetTheme.attention, "attention"),
                            (WidgetTheme.danger, "danger"), (WidgetTheme.needsYou, "needsYou")] {
            for (ground, groundName) in [(WidgetTheme.bg, "bg"), (WidgetTheme.raised, "raised")] {
                XCTAssertGreaterThanOrEqual(TileLooks.contrast(ink, ground, light), 4.5,
                                            "\(name) on \(groundName)")
            }
        }
        XCTAssertGreaterThanOrEqual(
            TileLooks.contrast(WidgetTheme.accentInk, WidgetTheme.accent, light), 4.5)
    }

    /// Every tile in every state lays out inside its width: asking, quiet, old
    /// numbers and never heard from.
    func testEveryTileLaysOut() {
        var asking = FleetSummary(needsYou: 3, working: 4)
        asking.top = FleetSummary.Top(kind: "permission", sessionId: "s1", requestId: "r1",
                                      name: "Ledger", slug: "ledger", toolClass: "bash",
                                      since: Date().timeIntervalSince1970 - 120)
        let quiet = FleetSummary(working: 4, faces: faces(4))
        for note in [asking, quiet] {
            for stale in [false, true] {
                let tiles: [(AnyView, CGSize)] = [
                    (AnyView(SmallFleetView(summary: note, stale: stale)),
                     CGSize(width: 142, height: 142)),
                    (AnyView(MediumFleetView(summary: note, stale: stale, face: note.faces.first)),
                     CGSize(width: 307, height: 142)),
                    (AnyView(LargeFleetView(summary: note, stale: stale)),
                     CGSize(width: 307, height: 324)),
                    (AnyView(WideFleetView(summary: note, stale: stale)),
                     CGSize(width: 157, height: 72)),
                ]
                for (tile, size) in tiles {
                    let fit = UIHostingController(rootView: tile).sizeThatFits(in: size)
                    XCTAssertLessThanOrEqual(fit.width, size.width + 0.5)
                }
            }
        }
        let never = UIHostingController(rootView: NotConnectedView())
            .sizeThatFits(in: CGSize(width: 142, height: 142))
        XCTAssertLessThanOrEqual(never.width, 142.5)
    }
}

/// One view drawn in a window on a dark and on a light iPhone, and compared.
@MainActor
enum TileLooks {
    static func image(_ view: some View, size: CGSize, style: UIUserInterfaceStyle,
                      more: Bool) throws -> [UInt8] {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: size)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = style
        window.traitOverrides.accessibilityContrast = more ? .high : .normal
        window.rootViewController = UIHostingController(rootView: view.ignoresSafeArea())
        window.makeKeyAndVisible()
        defer {
            window.isHidden = true
            window.rootViewController = nil
        }
        RunLoop.main.run(until: Date().addingTimeInterval(0.6))
        let format = UIGraphicsImageRendererFormat()
        format.scale = 2
        format.preferredRange = .standard
        let drawn = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        let cg = try XCTUnwrap(drawn.cgImage)
        var bytes = [UInt8](repeating: 0, count: cg.width * cg.height * 4)
        bytes.withUnsafeMutableBytes { buffer in
            let context = CGContext(data: buffer.baseAddress, width: cg.width, height: cg.height,
                                    bitsPerComponent: 8, bytesPerRow: cg.width * 4,
                                    space: CGColorSpaceCreateDeviceRGB(),
                                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
            context?.draw(cg, in: CGRect(x: 0, y: 0, width: cg.width, height: cg.height))
        }
        return bytes
    }

    /// Dark, light and dark again: a clock that moved between the two darks
    /// is tried once more rather than blamed on the look.
    static func assertSame(_ view: some View, size: CGSize, more: Bool = false,
                           _ name: String, file: StaticString = #filePath,
                           line: UInt = #line) throws {
        var dark = [UInt8](), light = [UInt8]()
        for _ in 0..<3 {
            dark = try image(view, size: size, style: .dark, more: more)
            light = try image(view, size: size, style: .light, more: more)
            if try image(view, size: size, style: .dark, more: more) == dark { break }
        }
        XCTAssertTrue(dark.contains { $0 != 0 }, "nothing drawn: \(name)", file: file, line: line)
        let differing = zip(dark, light).filter { abs(Int($0) - Int($1)) > 2 }.count
        XCTAssertEqual(dark.count, light.count, name, file: file, line: line)
        XCTAssertEqual(differing, 0, "\(name), more contrast \(more): a light iPhone draws it "
                       + "differently", file: file, line: line)
    }

    static func contrast(_ ink: Color, _ ground: Color, _ traits: UITraitCollection) -> Double {
        func parts(_ color: Color) -> [Double] {
            var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
            UIColor(color).resolvedColor(with: traits).getRed(&r, green: &g, blue: &b, alpha: &a)
            return [Double(r), Double(g), Double(b)]
        }
        func luminance(_ c: [Double]) -> Double {
            let l = c.map { $0 <= 0.04045 ? $0 / 12.92 : pow(($0 + 0.055) / 1.055, 2.4) }
            return 0.2126 * l[0] + 0.7152 * l[1] + 0.0722 * l[2]
        }
        let a = luminance(parts(ink)), b = luminance(parts(ground))
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }
}
