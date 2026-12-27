import XCTest
@testable import BobPanel

/// Feature flags on the panel: the section decodes raggedly (absent keys
/// default, one bad element drops itself), a present non-object section
/// rejects the frame, and `FlagRules.enabled` is the audience filter over the
/// daemon's own `on`. The Python twin is `feature_flags.enabled`; the table is
/// the same (`host/tests/test_feature_flag_rules.py`).
final class FeatureFlagsTests: XCTestCase {

    private func section(_ json: String) throws -> FlagsSection {
        try JSONDecoder().decode(FlagsSection.self, from: Data(json.utf8))
    }

    private func snapshot(_ json: String) throws -> Snapshot {
        try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
    }

    func testAnAbsentSectionIsUnavailableAndDoesNotThrow() throws {
        let snap = try snapshot(#"{"counts": {}}"#)
        XCTAssertFalse(snap.flags.available)
        XCTAssertTrue(snap.flags.flags.isEmpty)
    }

    func testAnAbsentSectionIsCarriedNotBlanked() throws {
        let snap = try snapshot(#"{"counts": {}}"#)
        XCTAssertTrue(snap.carried.contains(.flags))
    }

    func testAnEmptyObjectDecodesWithDefaults() throws {
        let sec = try section("{}")
        XCTAssertFalse(sec.available)
        XCTAssertEqual(sec.maxFlags, 64)
        XCTAssertEqual(sec.ownRoot, "")
    }

    func testOneMalformedFlagElementIsDroppedAndTheRestKept() throws {
        let sec = try section("""
        {"available": true, "projects": [{"root": "/a", "project": "a"}],
         "flags": [{"key": "good", "enabled": true, "on": [0]}, 7,
                   "text", {"key": "also", "on": "oops"}]}
        """)
        XCTAssertTrue(sec.available)
        XCTAssertEqual(sec.flags.map(\.key), ["good", "also"])
        XCTAssertEqual(sec.flags[1].on, [])
        XCTAssertEqual(sec.flags[0].on, [0])
    }

    func testAMalformedProjectElementIsDropped() throws {
        let sec = try section(#"{"projects": [null, {"root": "/a"}, 3]}"#)
        XCTAssertEqual(sec.projects.map(\.root), ["/a"])
    }

    func testAPresentButNonObjectSectionRejectsTheFrame() {
        XCTAssertThrowsError(try snapshot(#"{"flags": [1, 2]}"#))
        XCTAssertThrowsError(try snapshot(#"{"flags": "no"}"#))
    }

    func testAPresentSectionDecodesIntoTheSnapshot() throws {
        let snap = try snapshot(#"""
        {"flags": {"available": true, "revision": 3, "own_root": "/a",
                   "flags": [{"key": "k", "summary": "on · every project",
                              "from_version": "1.2.0", "revision": 2}]}}
        """#)
        XCTAssertTrue(snap.flags.available)
        XCTAssertEqual(snap.flags.revision, 3)
        XCTAssertEqual(snap.flags.flag(key: "k")?.fromVersion, "1.2.0")
        XCTAssertEqual(snap.flags.flag(key: "k")?.summary, "on · every project")
        XCTAssertFalse(snap.carried.contains(.flags))
    }

    func testFlagReportDecodesWithAbsentKeys() throws {
        let report = try JSONDecoder().decode(FlagReport.self, from: Data("""
        {"projects": [{"root": "/a", "flags": [{"key": "k", "on": true}, 5]},
                      {"project": "no-root"}]}
        """.utf8))
        XCTAssertFalse(report.available)
        XCTAssertEqual(report.projects.count, 2)
        XCTAssertEqual(report.projects[0].flags.count, 1)
        XCTAssertEqual(report.projects[0].flags[0].why, "")
        XCTAssertTrue(report.projects[0].flags[0].on)
    }

    // MARK: - FlagRules

    private func table() throws -> FlagsSection {
        try section("""
        {"available": true, "own_root": "/a",
         "projects": [{"root": "/a"}, {"root": "/b"}],
         "flags": [
           {"key": "everyone", "on": [0]},
           {"key": "mac-only", "on": [0, 1], "audiences": ["mac"]},
           {"key": "phone-only", "on": [0], "audiences": ["phone:d1"]},
           {"key": "person", "on": [0], "audiences": ["person:Ana"]},
           {"key": "nowhere", "on": []}]}
        """)
    }

    func testAnUnknownKeyOrRootIsOff() throws {
        let sec = try table()
        XCTAssertFalse(FlagRules.enabled("nope", root: "/a", audience: "mac", in: sec))
        XCTAssertFalse(FlagRules.enabled("everyone", root: "/zzz", audience: "mac", in: sec))
        XCTAssertFalse(FlagRules.enabled("nowhere", root: "/a", audience: "mac", in: sec))
    }

    func testAnEmptyAudienceListMeansEveryone() throws {
        let sec = try table()
        XCTAssertTrue(FlagRules.enabled("everyone", root: "/a", audience: "mac", in: sec))
        XCTAssertTrue(FlagRules.enabled("everyone", root: "/a", audience: "phone:d9", in: sec))
        XCTAssertFalse(FlagRules.enabled("everyone", root: "/b", audience: "mac", in: sec))
    }

    func testAnAudienceMustMatch() throws {
        let sec = try table()
        XCTAssertTrue(FlagRules.enabled("mac-only", root: "/b", audience: "mac", in: sec))
        XCTAssertFalse(FlagRules.enabled("mac-only", root: "/a", audience: "phone:d1", in: sec))
        XCTAssertTrue(FlagRules.enabled("phone-only", root: "/a", audience: "phone:d1", in: sec))
        XCTAssertFalse(FlagRules.enabled("phone-only", root: "/a", audience: "mac", in: sec))
    }

    func testAPersonLabelIsNeverTheMac() throws {
        let sec = try table()
        XCTAssertFalse(FlagRules.enabled("person", root: "/a", audience: "mac", in: sec))
        XCTAssertTrue(FlagRules.enabled("person", root: "/a", audience: "person:Ana", in: sec))
    }

    // MARK: - The draft

    func testADraftRoundTripsAFlagsAudiences() throws {
        let sec = try section("""
        {"flags": [{"key": "k", "projects": ["/a"], "revision": 4,
                    "audiences": ["mac", "phone:d1", "person:Ana", "person:Bo"]}]}
        """)
        let draft = FlagDraft(flag: sec.flags[0])
        XCTAssertFalse(draft.everyProject)
        XCTAssertEqual(draft.revision, 4)
        XCTAssertEqual(draft.audienceList,
                       ["mac", "phone:d1", "person:Ana", "person:Bo"])
    }

    // MARK: - The window

    /// Writes down what was sent; the reply is the test's.
    @MainActor
    private final class Calls {
        var saves: [(key: String, revision: Int?)] = []
        var deletes: [String] = []
        var answers: [String] = []
        var reply = DaemonClient.FlagWriteReply(ok: true)
        /// Runs while a save is on the wire.
        var meanwhile: () -> Void = {}

        func state() -> FlagsWindowState {
            FlagsWindowState(calls: FlagsCalls(
                save: { [unowned self] draft, revision in
                    saves.append((draft.key, revision))
                    meanwhile()
                    return reply
                },
                delete: { [unowned self] key, revision in
                    deletes.append("\(key) \(revision)")
                    return reply
                },
                report: { nil }), count: { [unowned self] in answers.append($0) })
        }
    }

    private func flag(_ key: String, revision: Int = 3, description: String = "") -> FeatureFlag {
        var flag = FeatureFlag()
        flag.key = key
        flag.enabled = true
        flag.revision = revision
        flag.description = description
        return flag
    }

    private func list(_ flags: [FeatureFlag]) -> FlagsSection {
        var section = FlagsSection()
        section.available = true
        section.flags = flags
        return section
    }

    private func turn() async {
        for _ in 0..<5 { try? await Task.sleep(nanoseconds: 2_000_000) }
    }

    @MainActor
    func testDeleteAsksOnceAndSendsTheReadRevisionOnce() async throws {
        let calls = Calls(), state = calls.state()
        state.load(flag("retry", revision: 7))
        state.askDelete()
        let ask = try XCTUnwrap(state.asking(FlagsWindowState.deleteId).wrappedValue)
        XCTAssertEqual(ask.title, "Delete retry?")
        XCTAssertEqual([ask.act, ask.keep], ["Delete", "Keep it"])
        XCTAssertNil(state.asking(FlagsWindowState.leaveId("retry")).wrappedValue)
        // The pop-up goes before its act runs.
        state.asking(FlagsWindowState.deleteId).wrappedValue = nil
        ask.perform()
        await turn()
        XCTAssertEqual(calls.deletes, ["retry 7"])
        XCTAssertEqual(calls.answers, ["act"])
        XCTAssertFalse(state.isEditing)
    }

    @MainActor
    func testEveryOtherWayOutOfTheQuestionKeepsTheFlag() async {
        let calls = Calls(), state = calls.state()
        for close in [{ state.asking(FlagsWindowState.deleteId).wrappedValue = nil },
                      { state.dismissAsk() }, { state.load(self.flag("other")) }] {
            state.load(flag("retry"))
            state.askDelete()
            XCTAssertNotNil(state.ask)
            XCTAssertFalse(state.canSave, "⌘S rests under a question")
            close()
            XCTAssertNil(state.ask)
            await turn()
        }
        XCTAssertEqual(calls.deletes, [])
        XCTAssertEqual(calls.answers, ["keep", "keep"])
    }

    @MainActor
    func testMovingAwayFromUnsavedWordsAsksOnce() throws {
        let state = Calls().state()
        state.load(flag("retry"))
        state.choose(flag("other"))
        XCTAssertEqual(state.selected, "other", "nothing typed, nothing asked")
        state.draft.description = "mine"
        for (go, id) in [({ state.choose(self.flag("retry")) }, "retry"),
                         ({ state.chooseNew() }, "")] {
            go()
            let binding = state.asking(FlagsWindowState.leaveId(id))
            XCTAssertEqual(binding.wrappedValue?.title, "Leave without saving?")
            XCTAssertEqual(binding.wrappedValue?.keep, "Keep editing")
            binding.wrappedValue = nil
            XCTAssertEqual(state.selected, "other")
            XCTAssertEqual(state.draft.description, "mine")
        }
        state.choose(flag("retry"))
        try XCTUnwrap(state.ask).perform()
        XCTAssertEqual(state.selected, "retry")
        XCTAssertFalse(state.unsaved)
    }

    @MainActor
    func testAConflictDrawsTheStoredFlagAndKeepsWhatWasTyped() async {
        let calls = Calls(), state = calls.state()
        state.load(flag("retry", revision: 3))
        state.draft.description = "mine"
        calls.reply = .init(ok: false, detail: "Somebody changed it.",
                            current: flag("retry", revision: 5, description: "theirs"))
        await state.save()
        XCTAssertEqual(state.draft.description, "theirs")
        XCTAssertEqual(state.detail, "Somebody changed it.")
        XCTAssertTrue(state.unsaved)
        // The live list repeats the stored flag; the words outlive it.
        state.resync(list([flag("retry", revision: 6, description: "theirs")]))
        XCTAssertEqual(state.detail, "Somebody changed it.")
        state.showTyped()
        XCTAssertEqual(state.draft.description, "mine")
        calls.reply = .init(ok: true)
        await state.save()
        XCTAssertEqual(calls.saves.map(\.revision), [3, 6])
        XCTAssertFalse(state.unsaved)
    }

    @MainActor
    func testWordsTypedWhileASaveIsOnTheWireStayUnsaved() async {
        let calls = Calls(), state = calls.state()
        state.chooseNew()
        state.draft.key = "retry"
        calls.meanwhile = { state.draft.description = "later" }
        await state.save()
        XCTAssertNil(calls.saves[0].revision)
        XCTAssertEqual(state.selected, "retry")
        XCTAssertTrue(state.dirty)
        XCTAssertEqual(state.draft.revision, 1)
        // The list has not caught up yet: that is no deletion.
        state.resync(list([]))
        XCTAssertEqual(state.selected, "retry")
    }

    @MainActor
    func testAFlagDeletedElsewhereKeepsItsWordsAsANewOne() {
        let state = Calls().state()
        state.load(flag("retry"))
        state.resync(list([]))
        XCTAssertFalse(state.isEditing, "nothing typed, nothing kept")
        state.load(flag("retry"))
        state.draft.description = "mine"
        state.resync(FlagsSection())
        XCTAssertEqual(state.selected, "retry", "a list that is not there deletes nothing")
        state.resync(list([]))
        XCTAssertTrue(state.creating)
        XCTAssertEqual(state.draft.description, "mine")
        XCTAssertEqual(state.draft.key, "retry")
        XCTAssertTrue(state.detail.contains("deleted elsewhere"))
    }

    /// Closing asks nothing; the next opening has the words.
    @MainActor
    func testTheDraftOutlivesAClose() async {
        let calls = Calls()
        let window = FlagsWindowController(client: DaemonClient(), calls: FlagsCalls(
            save: { _, _ in calls.reply }, delete: { _, _ in calls.reply }, report: { nil }))
        window.present(front: false)
        window.state.load(flag("retry"))
        window.state.draft.description = "mine"
        window.state.askDelete()
        window.forceClose()
        XCTAssertNil(window.state.ask)
        XCTAssertFalse(window.state.visible)
        window.present(front: false)
        XCTAssertEqual(window.state.draft.description, "mine")
        XCTAssertTrue(window.state.dirty)
        window.forceClose()
    }

    func testTheListsLinesComeFromTheFlagsOwnFields() throws {
        let sec = try section("""
        {"available": true, "projects": [{"root": "/a", "project": "magpie"}], "flags": [
          {"key": "one", "enabled": true, "projects": ["/a"]},
          {"key": "two", "enabled": true, "from_version": "2.3", "audiences": ["mac", "phone:x", "person:Ana"]},
          {"key": "three", "enabled": false, "projects": ["/a", "/b"]},
          {"key": "four", "enabled": true, "from_commit": "0123456789"}]}
        """)
        XCTAssertEqual(sec.flags.map(FlagsRules.line),
                       ["On · everyone", "On from 2.3 · this Mac, 1 phone, Ana", "Off",
                        "On from commit 0123456 · everyone"])
        let groups = FlagsRules.groups(sec, query: "")
        XCTAssertEqual(groups.map(\.title), ["Every project", "magpie", "Several projects"])
        XCTAssertEqual(groups.map { $0.flags.map(\.key) }, [["two", "four"], ["one"], ["three"]])
        XCTAssertEqual(FlagsRules.groups(sec, query: "THR").flatMap(\.flags).map(\.key), ["three"])
    }
}
