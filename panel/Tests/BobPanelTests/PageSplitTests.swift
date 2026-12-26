import XCTest
@testable import BobPanel

final class PageSplitTests: XCTestCase {
    private var originalRoot: URL!
    private var tempRoot: URL!

    @MainActor
    override func setUp() async throws {
        originalRoot = PanelPlacement.root
        tempRoot = try LibraryFixtures.folder()
        PanelPlacement.root = tempRoot
    }

    override func tearDownWithError() throws {
        PanelPlacement.root = originalRoot
        try? FileManager.default.removeItem(at: tempRoot)
    }

    private func widths(_ content: CGFloat, saved: (CGFloat?, CGFloat?) = (nil, nil))
        -> PageSplitRule.Widths {
        PageSplitRule.widths(content: content, sources: 200, list: 330,
                             savedSources: saved.0, savedList: saved.1)
    }

    func testTheThreeFolds() {
        XCTAssertEqual(PageSplitRule.fold(width: 900), .wide)
        XCTAssertEqual(PageSplitRule.fold(width: 899), .middle)
        XCTAssertEqual(PageSplitRule.fold(width: 620), .middle)
        XCTAssertEqual(PageSplitRule.fold(width: 619), .stacked)
    }

    func testWideDrawsThreeColumnsAndTheMiddleDropsTheSources() {
        XCTAssertEqual(widths(1_200), .init(fold: .wide, sources: 200, list: 330))
        XCTAssertEqual(widths(720), .init(fold: .middle, sources: 0, list: 300))
        XCTAssertEqual(widths(600), .init(fold: .stacked, sources: 0, list: 600))
    }

    func testTheSixContentWidths() {
        let folds = [1_180, 900, 899, 620, 619, 510].map { widths(CGFloat($0)).fold }
        XCTAssertEqual(folds, [.wide, .wide, .middle, .middle, .stacked, .stacked])
        // A page without sources keeps its list and takes 34 off in the middle.
        XCTAssertEqual(PageSplitRule.widths(content: 700, sources: nil, list: 270,
                                            savedSources: nil, savedList: nil).list, 236)
    }

    func testASavedWidthOutOfRangeReadsAsTheDefault() {
        XCTAssertEqual(widths(1_200, saved: (240, 400)), .init(fold: .wide, sources: 240, list: 400))
        XCTAssertEqual(widths(1_200, saved: (50, 2_000)), .init(fold: .wide, sources: 200, list: 330))
    }

    func testTheReaderNeverGoesUnderItsFloor() {
        for content in stride(from: CGFloat(900), through: 1_100, by: 20) {
            let out = widths(content, saved: (260, 420))
            XCTAssertGreaterThanOrEqual(content - out.sources - out.list,
                                        PageSplitRule.readerFloor)
        }
        XCTAssertEqual(PageSplitRule.dragged(420, range: PageSplitRule.listRange,
                                             content: 900, other: 200), 400)
        XCTAssertEqual(PageSplitRule.dragged(10, range: PageSplitRule.sourcesRange,
                                             content: 1_200, other: 330), 180)
    }

    func testWidthsAreKeptPerPageBesideTheOtherKeys() throws {
        XCTAssertTrue(PanelPlacement.pageColumnWidths().isEmpty)
        PanelPlacement.savePageColumnWidth("library.list", 360)
        PanelPlacement.savePageColumnWidth("autopilot.list", 270)
        PanelPlacement.saveLibrarySource("reports")
        XCTAssertEqual(PanelPlacement.pageColumnWidths(),
                       ["library.list": 360, "autopilot.list": 270])
        XCTAssertEqual(PanelPlacement.librarySource(), "reports")
    }
}
