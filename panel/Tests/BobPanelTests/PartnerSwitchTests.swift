import XCTest
@testable import BobPanel

/// "Run with a partner", on the decode side. Absent is off and absent is
/// nothing drawn: a daemon older than the column or the record's fields must
/// never make a card look opted in or blank the record.
final class PartnerSwitchTests: XCTestCase {
    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    private func record(_ json: String) throws -> WorkRecord {
        try JSONDecoder().decode(WorkRecord.self, from: Data(json.utf8))
    }

    func testOneIsOn() throws {
        XCTAssertTrue(try card(#"{"id":"a","with_partner":"1"}"#).withPartner)
    }

    func testEmptyAbsentAndUnexpectedAreOff() throws {
        XCTAssertFalse(try card(#"{"id":"a","with_partner":""}"#).withPartner)
        XCTAssertFalse(try card(#"{"id":"a"}"#).withPartner)
        XCTAssertFalse(try card(#"{"id":"a","with_partner":"true"}"#).withPartner)
    }

    func testThePartnerMarkerAbsentIsFalseAndTrueIsTrue() throws {
        let absent = try JSONDecoder().decode(Board.self, from: Data(#"{"cards":[]}"#.utf8))
        XCTAssertFalse(absent.partnerSupported)
        let on = try JSONDecoder().decode(Board.self, from: Data(#"{"cards":[],"partner_supported":true}"#.utf8))
        XCTAssertTrue(on.partnerSupported)
    }

    func testARecordWithoutPartnerFieldsDecodesToNothing() throws {
        let r = try record(#"{"card_id":"a","shunt_words":"x"}"#)
        XCTAssertEqual(r.partnerHandoffs, 0)
        XCTAssertEqual(r.partnerWords, "")
    }

    func testARecordCarriesTheDaemonsSentenceVerbatim() throws {
        let r = try record(#"{"card_id":"a","partner_handoffs":3,"partner_words":"The partner took 3 check loops"}"#)
        XCTAssertEqual(r.partnerHandoffs, 3)
        XCTAssertEqual(r.partnerWords, "The partner took 3 check loops")
    }
}
