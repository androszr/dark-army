import XCTest
@testable import BobPanel

/// Split traffic, from the person's side (`docs/local-model.md`, *Split
/// traffic*): the section decodes tolerantly and Settings draws the three
/// modes, the model pick and the daemon's own headline.
final class LocalSplitRulesTests: XCTestCase {

    func testTheSectionDecodesEmptyFullAndAbsent() throws {
        let empty = try JSONDecoder().decode(LocalSplitSection.self, from: Data("{}".utf8))
        XCTAssertEqual(empty, LocalSplitSection())
        let full = try JSONDecoder().decode(LocalSplitSection.self, from: Data("""
        {"mode": "helpers", "model": "qwen3.8:27b", "proxy": "up", "headline": "Words"}
        """.utf8))
        XCTAssertEqual(full.mode, "helpers")
        XCTAssertEqual(full.proxy, "up")
        let snap = try JSONDecoder().decode(Snapshot.self, from: Data("{}".utf8))
        XCTAssertTrue(snap.carried.contains(.localSplit))
        var held = Snapshot()
        held.localSplit.mode = "background"
        var next = snap
        DaemonClient.copy(.localSplit, from: held, into: &next)
        XCTAssertEqual(next.localSplit.mode, "background")
    }

    func testSettingsDrawsTheModesTheModelsAndTheHeadline() {
        var settings = DaemonClient.Settings()
        XCTAssertEqual(settings.localSplitMode, "off")
        settings.localSplitMode = "background"
        var section = LocalSplitSection()
        section.headline = "Quick background turns run on qwen3.8:27b"
        let row = SettingsMenuModel.localSplitSubmenu(
            settings: settings, localModels: ["qwen3.8:27b", "gemma4:31b"],
            section: section)
        XCTAssertEqual(row.title, "Local model")
        guard case .submenu(_, let rows) = row.kind else { return XCTFail("a submenu") }
        XCTAssertEqual(rows[0].title, "Send some work to the local model")
        guard case .submenu(_, let modes) = rows[0].kind else { return XCTFail("modes") }
        XCTAssertEqual(modes.map { $0.title }, [
            "Off \u{2014} everything on Anthropic",
            "Quick background turns",
            "Background turns and helpers",
        ])
        XCTAssertEqual(rows[1].title, "Local model for that work")
        guard case .submenu(_, let picks) = rows[1].kind else { return XCTFail("models") }
        XCTAssertEqual(picks.count, 3)
        XCTAssertEqual(rows[2].title, section.headline)
    }
}
