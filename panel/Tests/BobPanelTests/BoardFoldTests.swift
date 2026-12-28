import XCTest
@testable import BobPanel

/// The swimlane folds went with the folders; the row folds took their
/// place under a **new** key. What is pinned: a fresh `BoardState` reads
/// the project ticks and the row flips out of the habit file, and a
/// `board_folded_lanes` key an older build left behind is neither read nor
/// destroyed by either writer — the merge discipline every writer of that
/// file lives under. The temp `root` swap happens in `setUp` *before* the first
/// `BoardState()`, so none of this touches the real
/// `~/.dark-army/panel-position.json`.
final class BoardFoldTests: XCTestCase {
    private var originalRoot: URL!
    private var tempRoot: URL!

    override func setUpWithError() throws {
        originalRoot = PanelPlacement.root
        tempRoot = FileManager.default.temporaryDirectory
            .appendingPathComponent("bob-boardfold-tests-\(UUID().uuidString)",
                                    isDirectory: true)
        try FileManager.default.createDirectory(at: tempRoot,
                                                withIntermediateDirectories: true)
        PanelPlacement.root = tempRoot
    }

    override func tearDownWithError() throws {
        PanelPlacement.root = originalRoot
        try? FileManager.default.removeItem(at: tempRoot)
    }

    private func writeRaw(_ body: [String: Any]) throws {
        let data = try JSONSerialization.data(withJSONObject: body)
        try data.write(to: PanelPlacement.path)
    }

    private func readRaw() throws -> [String: Any] {
        let data = try Data(contentsOf: PanelPlacement.path)
        return try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
    }

    @MainActor
    func testAStaleFoldedLanesKeyIsLeftAloneByEveryWriter() throws {
        try writeRaw(["board_folded_lanes": ["", "folder-a"],
                      "board_projects": ["p"]])
        let state = BoardState()
        XCTAssertEqual(state.projectFilter, ["p"])
        state.toggleProjectFilter("q")
        let body = try readRaw()
        XCTAssertEqual(body["board_folded_lanes"] as? [String], ["", "folder-a"])
        XCTAssertEqual(Set(body["board_projects"] as? [String] ?? []), ["p", "q"])
    }

    /// The folds ride a key of their own. Never saved, or nothing in it a
    /// column, is every column open, Done too; an empty list is Done folded.
    /// The older build's key and the others survive every write.
    @MainActor
    func testColumnFoldsAreReadAndWrittenBesideTheOtherKeys() throws {
        for body: [String: Any] in [[:], ["board_column_flips": "damaged"],
                                    ["board_column_flips": ["bogus"]]] {
            try writeRaw(body)
            let fresh = BoardState()
            XCTAssertTrue(BoardColumn.allCases.allSatisfy { !fresh.rowFolded($0) }, "\(body)")
        }
        try writeRaw(["board_row_flips": ["backlog"], "board_projects": ["p"],
                      "board_folded_lanes": ["x"]])
        let state = BoardState()
        state.toggleRowFold(.backlog)
        state.toggleRowFold(.done)
        XCTAssertEqual(try readRaw()["board_column_flips"] as? [String], ["backlog"])
        state.toggleRowFold(.backlog)
        XCTAssertEqual(try readRaw()["board_column_flips"] as? [String], [],
                       "Done alone is folded, and that is written down")
        let later = BoardState()
        XCTAssertTrue(later.rowFolded(.done))
        XCTAssertFalse(later.rowFolded(.backlog))
        // A search draws every column open without touching the record.
        later.query = "x"
        XCTAssertFalse(later.rowFolded(.done))
        later.query = ""
        // Asked for, it opens for good.
        later.show(stage: .done)
        XCTAssertFalse(later.rowFolded(.done))
        XCTAssertEqual(later.stage, .done)
        let body = try readRaw()
        XCTAssertEqual(body["board_row_flips"] as? [String], ["backlog"])
        XCTAssertEqual(body["board_projects"] as? [String], ["p"])
        XCTAssertEqual(body["board_folded_lanes"] as? [String], ["x"])
    }
}
