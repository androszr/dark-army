import XCTest
@testable import BobPanel

/// Projects as one list and a page each, split from the `submenu:projects` row the
/// tree already builds.
final class SettingsProjectsPageTests: XCTestCase {

    private func projectsRow(_ enrollment: Enrollment) -> SettingsRow {
        SettingsMenuModel.rows(
            settings: DaemonClient.Settings(), context: DaemonClient.PanelContext(),
            enrollment: enrollment, recordingShortcut: false)
            .first { $0.id == "submenu:projects" }!
    }

    private func enrolled(_ projects: [(String, String)]) -> Enrollment {
        var enrollment = Enrollment()
        enrollment.available = true
        enrollment.enrolled = projects.map { EnrolledProject(root: $0.0, label: $0.1) }
        return enrollment
    }

    func testTwoProjectsSharingALabelAreTwoItemsKeyedByRoot() {
        let layout = SettingsProjectsPage.build(
            projectsRow: projectsRow(enrolled([("/a/app", "app"), ("/b/app", "app")])))
        XCTAssertEqual(layout.projects.map(\.root), ["/a/app", "/b/app"])
        XCTAssertEqual(layout.projects.map(\.label), ["app", "app"])
        XCTAssertEqual(Set(layout.projects.map(\.id)).count, 2)
    }

    /// A page is named by its folder, so two projects with one name stay two.
    func testAPageOpensItsOwnProjectAndNothingElse() {
        let layout = SettingsProjectsPage.build(
            projectsRow: projectsRow(enrolled([("/a/app", "app"), ("/b/a:pp", "app")])))
        for root in ["/a/app", "/b/a:pp"] {
            let page = SettingsProjectsPage.page(root: root)
            XCTAssertEqual(SettingsProjectsPage.root(page: page), root)
            XCTAssertEqual(SettingsProjectsPage.open(page: page, in: layout)?.root, root)
        }
        for page in [nil, SettingsHomes.designSystemRowId,
                     SettingsProjectsPage.page(root: "/gone")] {
            XCTAssertNil(SettingsProjectsPage.open(page: page, in: layout), page ?? "no page")
        }
    }

    func testNoProjectsKeepsTheEnrolmentLineAndTheEnrolButton() {
        for enrollment in [Enrollment(), enrolled([])] {
            let layout = SettingsProjectsPage.build(projectsRow: projectsRow(enrollment))
            XCTAssertTrue(layout.projects.isEmpty)
            XCTAssertEqual(layout.listFooter.map(\.id), ["info:enrollment", "custom:enrolFolder"])
        }
        // With projects, the enrol button is still under the list.
        let some = SettingsProjectsPage.build(
            projectsRow: projectsRow(enrolled([("/a/one", "one")])))
        XCTAssertEqual(some.listFooter.map(\.id), ["custom:enrolFolder"])
    }

    func testEachItemStartsWithItsRootAndEndsWithUnenrol() {
        let layout = SettingsProjectsPage.build(
            projectsRow: projectsRow(enrolled([("/a/one", "one"), ("/b/two", "two")])))
        for item in layout.projects {
            XCTAssertEqual(item.rows.first?.id, "info:project-root:\(item.root)")
            XCTAssertEqual(item.rows.last?.id, "custom:unenrol:\(item.root)")
        }
    }

    /// Each project carries its quiet switch: two picks on
    /// `set_alerts_quiet_root`, the stored choice selected, keyed by root.
    func testEachProjectCarriesItsQuietSwitch() {
        var settings = DaemonClient.Settings(
            ["alerts_quiet_by_root": ["/a/proj": true, "/c/off": false]],
            base: DaemonClient.Settings())
        XCTAssertEqual(settings.quietRoots, ["/a/proj"])
        let row = SettingsMenuModel.rows(
            settings: settings, context: DaemonClient.PanelContext(),
            enrollment: enrolled([("/a/proj", "proj"), ("/b/other", "other")]),
            recordingShortcut: false)
            .first { $0.id == "submenu:projects" }!
        let layout = SettingsProjectsPage.build(projectsRow: row)

        func quietPicks(_ root: String) -> [(title: String, value: SettingsRow.SendValue,
                                             selected: Bool)] {
            let item = layout.projects.first { $0.root == root }!
            return item.rows.compactMap { row in
                guard case .pick(let action, let value, let selected) = row.kind,
                      action == "set_alerts_quiet_root" else { return nil }
                return (row.title, value, selected)
            }
        }

        let proj = quietPicks("/a/proj")
        XCTAssertEqual(proj.map(\.title),
                       ["Sound and banners", "Quiet — no sound, banner or phone buzz"])
        XCTAssertEqual(proj.map(\.selected), [false, true])
        XCTAssertEqual(SettingsMenuModel.pickId(proj[1].value), "quiet=true;root=/a/proj")
        XCTAssertEqual(SettingsMenuModel.pickId(proj[0].value), "quiet=false;root=/a/proj")

        let other = quietPicks("/b/other")
        XCTAssertEqual(other.map(\.selected), [true, false])

        // An absent key keeps what is held; Un-enrol stays last.
        settings = DaemonClient.Settings(["notification_sound": true], base: settings)
        XCTAssertEqual(settings.quietRoots, ["/a/proj"])
        for item in layout.projects {
            XCTAssertEqual(item.rows.last?.id, "custom:unenrol:\(item.root)")
        }
    }

    func testAnythingButASubmenuYieldsAnEmptyLayout() {
        let layout = SettingsProjectsPage.build(
            projectsRow: SettingsRow(id: "info:x", title: "x", kind: .info))
        XCTAssertEqual(layout, SettingsProjectsPage.Layout(projects: [], listFooter: []))
    }

    /// A project's page splits its rows with nothing dropped and nothing
    /// drawn twice.
    func testThePartsPlaceEveryRowOnce() {
        var enrollment = enrolled([("/a/one", "one")])
        enrollment.available = true
        let item = SettingsProjectsPage.build(projectsRow: projectsRow(enrollment)).projects[0]
        let parts = SettingsProjectParts(item: item)
        XCTAssertEqual(parts.rootRow?.id, "info:project-root:/a/one")
        XCTAssertEqual(parts.unenrol.map(\.id), ["custom:unenrol:/a/one"])
        let drawn = [parts.rootRow].compactMap { $0 } + parts.pack + parts.rest
            + [parts.models].compactMap { $0 } + parts.unenrol
        let expected = item.rows.filter { row in
            if case .divider = row.kind { return false }
            return true
        }
        XCTAssertEqual(drawn.map(\.id).sorted(), expected.map(\.id).sorted())
        XCTAssertEqual(Set(drawn.map(\.id)).count, drawn.count)
        XCTAssertEqual(parts.cards.flatMap(\.rows).map(\.id).sorted(),
                       (parts.pack + parts.rest).map(\.id).sorted())
        XCTAssertEqual(parts.cards.map(\.title),
                       ["Readiness", "Repository and deploy", "Alerts and bug reports",
                        "Knowledge, rules and checks"])
        XCTAssertEqual(item.ready, "not measured yet")
    }
}
