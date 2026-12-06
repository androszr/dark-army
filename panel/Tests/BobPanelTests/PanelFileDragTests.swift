import UniformTypeIdentifiers
import XCTest
@testable import BobPanel

/// A file row in the card window drags as the file itself, the type the
/// hosted terminal and the Comm chat read; a stale row drags nothing.
final class PanelFileDragTests: XCTestCase {

    func testAnExistingFileOffersAFileURL() throws {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("file-drag-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let file = dir.appendingPathComponent("plan one.md")
        try Data("# plan".utf8).write(to: file)

        let provider = PanelFileDrag.provider(for: file.path)
        XCTAssertTrue(provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier),
                      "\(provider.registeredTypeIdentifiers)")
        XCTAssertEqual(provider.suggestedName, "plan one.md")

        let loaded = expectation(description: "the provider yields the file's URL")
        _ = provider.loadObject(ofClass: URL.self) { url, _ in
            XCTAssertEqual(url?.standardizedFileURL.path, file.standardizedFileURL.path)
            loaded.fulfill()
        }
        wait(for: [loaded], timeout: 5)
    }

    func testAnEmptyOrMissingPathOffersNothing() {
        XCTAssertTrue(PanelFileDrag.provider(for: "").registeredTypeIdentifiers.isEmpty)
        let gone = FileManager.default.temporaryDirectory
            .appendingPathComponent("file-drag-gone-\(UUID().uuidString).md").path
        XCTAssertTrue(PanelFileDrag.provider(for: gone).registeredTypeIdentifiers.isEmpty)
    }
}
