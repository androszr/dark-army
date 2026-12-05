import XCTest
@testable import BobPanel

/// The cyber composer's rules (`CyberField`, byte-equal on the phone).
final class CyberFieldTests: XCTestCase {
    func testTheNumbersAreTheTerminalsOwn() {
        XCTAssertEqual(CyberField.decodeTime, CyberLook.decodeTime)
        XCTAssertEqual(CyberField.wordWave, CyberLook.wordWave)
        XCTAssertEqual(CyberField.enterTime, CyberLook.enterTime)
        XCTAssertEqual(CyberField.enterSpread, CyberLook.enterSpread)
        XCTAssertEqual(CyberField.rainSpeed, CyberLook.rainSpeed)
        XCTAssertEqual(CyberField.trail, CyberLook.trail)
        XCTAssertEqual(CyberField.density, CyberLook.density)
        XCTAssertEqual(CyberField.breathPeriod, CyberLook.breathPeriod)
        XCTAssertEqual(CyberField.scanPeriod, CyberLook.scanPeriod)
        XCTAssertEqual(CyberField.mask(seed: 42), CyberGlyph.mask(seed: 42))
        XCTAssertEqual(CyberField.hash(3, 4, 5), CyberGlyph.hash(3, 4, 5))
    }

    func testEachNewLetterDecryptsAsAWave() {
        let d = CyberField.decodes(old: "", new: "abc", held: [], now: 10)
        XCTAssertEqual(d.map(\.index), [0, 1, 2])
        XCTAssertEqual(d[0].end, 10 + CyberField.decodeTime, accuracy: 1e-9)
        XCTAssertEqual(d[2].end, 10 + CyberField.decodeTime + 2 * CyberField.wordWave, accuracy: 1e-9)
    }

    func testTheKeptPrefixKeepsItsDecodesAndSpacesNeverScramble() {
        let first = CyberField.decodes(old: "", new: "ab", held: [], now: 10)
        let next = CyberField.decodes(old: "ab", new: "ab d", held: first, now: 10.1)
        XCTAssertEqual(next.map(\.index), [0, 1, 3])
        // A deletion drops the decodes past the cut.
        let cut = CyberField.decodes(old: "ab d", new: "a", held: next, now: 10.12)
        XCTAssertEqual(cut.map(\.index), [0])
    }

    func testADictatedChunkIsCappedAndReduceMotionDecodesNothing() {
        let long = String(repeating: "x", count: 100)
        XCTAssertEqual(CyberField.decodes(old: "", new: long, held: [], now: 0).count,
                       CyberField.maxDecodes)
        XCTAssertTrue(CyberField.decodes(old: "", new: "abc", held: [], now: 0, reduced: true).isEmpty)
    }

    func testADecodeFadesOutAtTheEndOfItsWindow() {
        let d = CyberField.Decode(index: 0, start: 0, end: 0.22)
        XCTAssertEqual(CyberField.decodeAlpha(d, now: 0.01), 1)
        XCTAssertGreaterThan(CyberField.decodeAlpha(d, now: 0.2), 0)
        XCTAssertEqual(CyberField.decodeAlpha(d, now: 0.22), 0)
    }

    func testTheRainFallsInsideTheDockAndEnds() {
        let cells = CyberField.rain(elapsed: 0.6, cols: 40, rows: 4)
        XCTAssertFalse(cells.isEmpty)
        XCTAssertTrue(cells.allSatisfy { (0..<40).contains($0.col) && (0..<4).contains($0.row) })
        XCTAssertTrue(cells.contains { $0.isHead })
        XCTAssertTrue(CyberField.rain(elapsed: CyberField.enterTime, cols: 40, rows: 4).isEmpty)
        XCTAssertTrue(CyberField.rain(elapsed: -0.1, cols: 40, rows: 4).isEmpty)
    }

    func testTheSweepRunsLeftToRightAndLeaves() {
        let early = CyberField.sweep(elapsed: 0.2, width: 300, cell: 8)
        let later = CyberField.sweep(elapsed: 0.8, width: 300, cell: 8)
        XCTAssertNotNil(early)
        XCTAssertNotNil(later)
        XCTAssertGreaterThan(later!.x1, early!.x1)
        XCTAssertNil(CyberField.sweep(elapsed: CyberField.enterTime, width: 300, cell: 8))
    }

    func testTheSentWordsAreGoneByTheScatterTime() {
        XCTAssertEqual(CyberField.scatterAlpha(index: 0, elapsed: 0), 1)
        XCTAssertEqual(CyberField.scatterAlpha(index: 5, elapsed: CyberField.scatterTime), 0)
        XCTAssertGreaterThan(CyberField.scatterAlpha(index: 30, elapsed: 0.2),
                             CyberField.scatterAlpha(index: 0, elapsed: 0.2))
    }

    func testTheCaretBreathesFasterWhileTheAgentWorksAndHoldsStillUnderReduceMotion() {
        XCTAssertEqual(CyberField.glow(at: 0.7, busy: false, reduced: true),
                       CyberField.glow(at: 1.9, busy: true, reduced: true))
        XCTAssertNotEqual(CyberField.glow(at: 0.3, busy: false, reduced: false),
                          CyberField.glow(at: 0.3, busy: true, reduced: false))
    }
}
