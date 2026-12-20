import XCTest
@testable import BobPanel

/// Comm's + asking "Claude or Local?" (`docs/local-model.md`, *Mission Control
/// on the local model*): the rule over daemon-composed fields, the decode
/// tolerance and the Settings rows.
final class MissionLocalChoiceTests: XCTestCase {
    private let offer = MissionLocalOffer(
        offered: true, model: "qwen3.8:27b", label: "Local \u{00B7} qwen3.8:27b",
        suggested: "qwen3.8:27b", caveat: "weaker")

    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    func testAsksOnlyWhenTheDaemonOffersAModel() {
        XCTAssertFalse(MissionLocalChoice.asks(MissionLocalOffer()))
        XCTAssertFalse(MissionLocalChoice.asks(MissionLocalOffer(offered: true)))
        XCTAssertTrue(MissionLocalChoice.asks(offer))
        XCTAssertFalse(MissionLocalChoice.asks(
            MissionSection(available: true, alive: true).localOffer))
    }

    func testFields() {
        XCTAssertEqual(MissionLocalChoice.fields(local: false, offer: offer), [:])
        XCTAssertEqual(MissionLocalChoice.fields(local: true, offer: offer),
                       ["model": "qwen3.8:27b"])
        XCTAssertEqual(MissionLocalChoice.fields(local: true, offer: MissionLocalOffer()), [:])
    }

    func testIsLocal() throws {
        let section = try decode(MissionSection.self, """
            {"available": true, "tabs": [
              {"id": "a", "session_id": "s1", "local_model": "qwen3.8:27b"},
              {"id": "b", "session_id": "s2"}]}
            """)
        XCTAssertFalse(MissionLocalChoice.isLocal("", mission: section))
        XCTAssertTrue(MissionLocalChoice.isLocal("a", mission: section))
        XCTAssertFalse(MissionLocalChoice.isLocal("b", mission: section))
        XCTAssertFalse(MissionLocalChoice.isLocal("zz", mission: section))
    }

    func testAnOlderMacDecodesWithoutThrowing() throws {
        let section = try decode(MissionSection.self,
                                 #"{"available": true, "tabs": [{"id": "a"}]}"#)
        XCTAssertEqual(section.tabs.first?.localModel, "")
        XCTAssertEqual(section.localOffer, MissionLocalOffer())
        let ragged = try decode(MissionSection.self,
                                #"{"available": true, "local_offer": {"offered": "yes"}}"#)
        XCTAssertFalse(ragged.localOffer.offered)
    }

    func testTheOfferDecodes() throws {
        let section = try decode(MissionSection.self, """
            {"local_offer": {"offered": true, "model": "qwen3.8:27b",
             "label": "Local", "suggested": "qwen3.8:27b", "caveat": "weaker"}}
            """)
        XCTAssertTrue(section.localOffer.offered)
        XCTAssertEqual(section.localOffer.suggested, "qwen3.8:27b")
    }

    func testTheSettingsDecode() {
        XCTAssertFalse(DaemonClient.Settings().missionLocalEnabled)
        let s = DaemonClient.Settings(
            ["mission_local_enabled": true, "mission_local_model": "local:gemma4:31b"],
            base: DaemonClient.Settings())
        XCTAssertTrue(s.missionLocalEnabled)
        XCTAssertEqual(s.missionLocalModel, "local:gemma4:31b")
    }

    private func rows(_ settings: DaemonClient.Settings,
                      localModels: [String]) -> [SettingsRow] {
        SettingsMenuModel.rows(
            settings: settings, context: DaemonClient.PanelContext(),
            enrollment: Enrollment(), recordingShortcut: false, unenrolArmed: nil,
            localModels: localModels, missionLocal: offer)
    }

    func testTheRowsAreDrawnWhereOllamaListsAModel() {
        let flat = SettingsMenuModel.flattened(
            rows(DaemonClient.Settings(), localModels: ["local:qwen3.8:27b"]))
        // The switch is gone: Support Control is the door (2026-12-20).
        XCTAssertFalse(flat.contains { $0.id == "toggle:set_mission_local_enabled" })
        guard let submenu = flat.first(where: { $0.id == "submenu:mission-local-model" }),
              case .submenu(_, let picks) = submenu.kind else {
            return XCTFail("the model chooser is missing")
        }
        XCTAssertEqual(picks.first?.title, "Suggested \u{2014} qwen3.8:27b")
        XCTAssertEqual(submenu.title, "Support Control's local model")
    }

    func testNeitherRowIsDrawnWithNothingToChooseAndTheSwitchOff() {
        let flat = SettingsMenuModel.flattened(
            rows(DaemonClient.Settings(), localModels: []))
        XCTAssertFalse(flat.contains { $0.id == "toggle:set_mission_local_enabled" })
        XCTAssertFalse(flat.contains { $0.id == "submenu:mission-local-model" })
    }

    func testRouterModelsAreListedBesideOllamas() {
        let flat = SettingsMenuModel.flattened(SettingsMenuModel.rows(
            settings: DaemonClient.Settings(), context: DaemonClient.PanelContext(),
            enrollment: Enrollment(), recordingShortcut: false, unenrolArmed: nil,
            localModels: ["local:qwen3.8:27b"], routerModels: ["router:bocian"],
            missionLocal: offer))
        guard let submenu = flat.first(where: { $0.id == "submenu:mission-local-model" }),
              case .submenu(_, let picks) = submenu.kind else {
            return XCTFail("the model chooser is missing")
        }
        XCTAssertEqual(picks.count, 3)
        XCTAssertEqual(picks.last?.title, Board.modelLabel("router:bocian"))
    }
}
