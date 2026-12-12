import XCTest
@testable import BobPanel

/// Settings ▸ Advanced ▸ Temporary folders: the tolerant decode, the words,
/// the rows' order and the rules the readout and the Free press follow.
final class ScratchSpaceTests: XCTestCase {
    private func report(total: Int64 = 17_200_000_000, kept: Int64 = 2_100_000_000,
                        freeable: Int64 = 15_100_000_000,
                        checked: Bool = true, complete: Bool = true) -> ScratchSpaceReport {
        let json = """
        {"available": true, "measured_at": 1780000000, "total_bytes": \(total),
         "kept_bytes": \(kept), "kept_count": 4, "freeable_bytes": \(freeable),
         "freeable_count": 23, "processes_checked": \(checked), "complete": \(complete)}
        """
        return try! JSONDecoder().decode(ScratchSpaceReport.self, from: Data(json.utf8))
    }

    private func rows(_ r: ScratchSpaceReport?, measuring: Bool = false,
                      freeing: Bool = false, armed: Bool = false,
                      note: String = "") -> [SettingsRow] {
        SettingsMenuModel.scratchRows(report: r, measuring: measuring,
                                      freeing: freeing, armed: armed, note: note)
    }

    func testAnEmptyBodyDecodesToDefaultsAndAFullOneEveryField() throws {
        let empty = try JSONDecoder().decode(ScratchSpaceReport.self, from: Data("{}".utf8))
        XCTAssertFalse(empty.available)
        XCTAssertEqual(empty.totalBytes, 0)
        XCTAssertTrue(empty.processesChecked)
        let full = report()
        XCTAssertTrue(full.available)
        XCTAssertEqual(full.measuredAt, 1_780_000_000)
        XCTAssertEqual(full.totalBytes, 17_200_000_000)
        XCTAssertEqual(full.keptBytes, 2_100_000_000)
        XCTAssertEqual(full.keptCount, 4)
        XCTAssertEqual(full.freeableBytes, 15_100_000_000)
        XCTAssertEqual(full.freeableCount, 23)
        let result = try JSONDecoder().decode(
            ScratchFreeResult.self,
            from: Data(#"{"ok":true,"freed_bytes":5,"freed_count":2,"report":{"available":true}}"#.utf8))
        XCTAssertTrue(result.ok)
        XCTAssertEqual(result.freedCount, 2)
        XCTAssertEqual(result.report?.available, true)
    }

    func testAmountsUseDecimalUnitsAsFinderDoes() {
        XCTAssertEqual(ScratchSpaceRules.amount(0), "<1 MB")
        XCTAssertEqual(ScratchSpaceRules.amount(840_000_000), "840 MB")
        XCTAssertEqual(ScratchSpaceRules.amount(13_100_000_000), "13.1 GB")
    }

    func testTheGroupHasTheSixRowsInOrder() {
        let tree = SettingsMenuModel.rows(
            settings: DaemonClient.Settings(), context: DaemonClient.PanelContext(),
            enrollment: Enrollment(), recordingShortcut: false, unenrolArmed: nil,
            scratchSpace: report(), scratchFreeNote: "Freed 14.9 GB from 22 folders at 14:07")
        guard let group = tree.first(where: { $0.id == "submenu:temporary-folders" }),
              case .submenu(_, let nested) = group.kind else {
            return XCTFail("no Temporary folders group")
        }
        XCTAssertEqual(nested.map(\.id),
                       ["info:scratch-total", "info:scratch-kept", "info:scratch-freeable",
                        "info:scratch-measured", "custom:measureScratch",
                        "custom:freeScratch", "info:scratch-freed"])
        XCTAssertEqual(nested[0].title, "Agents' temporary folders: 17.2 GB")
        XCTAssertEqual(nested[1].title, "In use by running agents: 2.1 GB (4 folders)")
        XCTAssertEqual(nested[2].title, "Can be freed now: 15.1 GB (23 folders)")
    }

    func testTheFreeRowIsDisabledAtZeroWhileBusyAndWhenProcessesWereNotChecked() {
        func free(_ r: ScratchSpaceReport?, measuring: Bool = false,
                  freeing: Bool = false) -> SettingsRow {
            rows(r, measuring: measuring, freeing: freeing)
                .first { $0.id == "custom:freeScratch" }!
        }
        XCTAssertFalse(free(report()).disabled)
        XCTAssertTrue(free(report(freeable: 0)).disabled)
        XCTAssertTrue(free(report(), measuring: true).disabled)
        XCTAssertTrue(free(report(), freeing: true).disabled)
        XCTAssertTrue(free(report(checked: false)).disabled)
        XCTAssertTrue(free(nil).disabled)
        XCTAssertEqual(free(report(), freeing: true).title, "Freeing…")
    }

    func testTheArmedTitleNamesTheAmount() {
        let armed = rows(report(), armed: true).first { $0.id == "custom:freeScratch" }!
        XCTAssertEqual(armed.title, "Press again to free 15.1 GB")
        let idle = rows(report()).first { $0.id == "custom:freeScratch" }!
        XCTAssertEqual(idle.title, "Free 15.1 GB…")
    }

    func testWithoutAReportTheRowsSayWhyInWords() {
        XCTAssertEqual(rows(nil)[0].title, "Not measured yet")
        XCTAssertEqual(rows(nil, measuring: true)[0].title, "Measuring…")
        XCTAssertEqual(rows(ScratchSpaceReport())[0].title, "Unavailable on this build")
        let unchecked = rows(report(checked: false)).first { $0.id == "info:scratch-measured" }!
        XCTAssertEqual(unchecked.title, "Could not check which programs are using these folders")
    }

    func testTheMeasureRuleIsAdvancedAndIdleOnly() {
        for section in SettingsSectionID.allCases {
            XCTAssertEqual(ScratchSpaceRules.shouldMeasure(section: section, measuring: false),
                           section == .advanced)
            XCTAssertFalse(ScratchSpaceRules.shouldMeasure(section: section, measuring: true))
        }
    }

    func testANewFigureDisarmsExactlyWhenTheFreeableAmountMoved() {
        XCTAssertFalse(ScratchSpaceRules.disarmsOnNewReport(old: report(), new: report()))
        XCTAssertTrue(ScratchSpaceRules.disarmsOnNewReport(
            old: report(), new: report(freeable: 1_000_000_000)))
    }

    func testTheFreedLineReportsTheRealFigureOrTheRefusal() {
        var ok = ScratchFreeResult(ok: true)
        ok.freedBytes = 14_900_000_000
        ok.freedCount = 22
        let line = ScratchSpaceRules.freedLine(ok)
        XCTAssertTrue(line.hasPrefix("Freed 14.9 GB from 22 folders at "), line)
        let refused = ScratchFreeResult(ok: false, detail: "Already freeing space")
        XCTAssertEqual(ScratchSpaceRules.freedLine(refused), "Already freeing space")
    }

    @MainActor
    func testEveryOtherPressDisarmsFree() {
        let client = DaemonClient()
        let state = SettingsWindowState()
        let actions = SettingsActions(client: client, state: state)
        state.scratchSpace = report()
        actions.handleCustom(.freeScratch)
        XCTAssertTrue(state.scratchFreeArmed)
        actions.handleCustom(.copyDeskToken)
        XCTAssertFalse(state.scratchFreeArmed)
    }

    func testAPartialMeasureSaysSo() {
        let whole = rows(report()).first { $0.id == "info:scratch-measured" }!
        XCTAssertFalse(whole.title.hasSuffix(ScratchSpaceRules.partialSuffix), whole.title)
        let partial = rows(report(complete: false)).first { $0.id == "info:scratch-measured" }!
        XCTAssertTrue(partial.title.hasPrefix("Measured at "), partial.title)
        XCTAssertTrue(partial.title.hasSuffix(ScratchSpaceRules.partialSuffix), partial.title)
    }

    func testASuccessfulMeasureClearsAnEarlierFailureButNotAPressLine() {
        let failed = ScratchSpaceRules.noteAfterMeasure("", succeeded: false)
        XCTAssertEqual(failed, ScratchSpaceRules.couldNotMeasure)
        XCTAssertEqual(ScratchSpaceRules.noteAfterMeasure(failed, succeeded: true), "")
        let pressed = "Freed 14.9 GB from 22 folders at 14:07"
        XCTAssertEqual(ScratchSpaceRules.noteAfterMeasure(pressed, succeeded: true), pressed)
    }
}
