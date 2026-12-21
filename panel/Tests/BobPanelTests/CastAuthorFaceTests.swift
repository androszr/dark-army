import XCTest
@testable import BobPanel

/// `Cast.character(forAuthor:name:)`: Dark Army's own cards wear Overwatch,
/// every other author keeps the nickname hash (`docs/card-sources.md`).
final class CastAuthorFaceTests: XCTestCase {
    private let session = "8f1c2a4e-5b6d-4e7f-9a0b-1c2d3e4f5a6b"

    func testDarkArmysOwnCardWearsOverwatch() {
        XCTAssertEqual(Cast.character(forAuthor: "dark-army", name: "Dark Army"),
                       "overwatch")
    }

    func testASessionAuthorKeepsTheNicknameFace() {
        XCTAssertEqual(Cast.character(forAuthor: session, name: "Vex"), "vex")
        XCTAssertEqual(Cast.character(forAuthor: session, name: "Vex"),
                       Cast.character(forNickname: "Vex"))
        XCTAssertEqual(Cast.character(forAuthor: session, name: "Cipher-ab12"),
                       "cipher")
        XCTAssertEqual(Cast.character(forAuthor: session, name: "Dark Army"),
                       Cast.character(forNickname: "Dark Army"))
    }

    func testTheLegacyBobAuthorIsUnchanged() {
        XCTAssertEqual(Cast.character(forAuthor: "bob", name: "bob"),
                       Cast.character(forNickname: "bob"))
    }

    func testOverwatchIsNeverHandedToAnotherAuthor() {
        for name in Cast.names {
            XCTAssertNotEqual(Cast.character(forAuthor: session, name: name),
                              "overwatch", name)
        }
    }
}
