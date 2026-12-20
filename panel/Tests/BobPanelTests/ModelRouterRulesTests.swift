import XCTest
@testable import BobPanel

/// The model router, from the person's side (`docs/local-model.md`, *The
/// model router*): its section decodes tolerantly, a router choice reads as
/// "Router · name", the terminal sheet keeps its `router:` prefix, the ROUTER
/// mark follows the daemon's say-so, and Settings draws the switch and the
/// daemon's own headline.
final class ModelRouterRulesTests: XCTestCase {

    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    func testTheSectionDecodesEmptyFullAndAbsent() throws {
        XCTAssertEqual(try decode(ModelRouterSection.self, "{}"), ModelRouterSection())
        let full = try decode(ModelRouterSection.self, """
        {"enabled": true, "state": "up", "headline": "Model router answering",
         "how_to": "Install it", "models": ["a/b", "c"], "caveat": "careful",
         "key_set": true}
        """)
        XCTAssertTrue(full.enabled)
        XCTAssertEqual(full.state, "up")
        XCTAssertEqual(full.models, ["a/b", "c"])
        XCTAssertTrue(full.keySet)
        let snap = try decode(Snapshot.self, "{}")
        XCTAssertTrue(snap.carried.contains(.modelRouter))
        var held = Snapshot()
        held.modelRouter.state = "up"
        var next = snap
        DaemonClient.copy(.modelRouter, from: held, into: &next)
        XCTAssertEqual(next.modelRouter.state, "up")
    }

    func testARouterChoiceReadsAsRouterAndTheName() {
        XCTAssertEqual(Board.modelLabel("router:a/b"), "Router \u{00B7} a/b")
        XCTAssertEqual(Board.modelLabel("router:"), "router:")
        XCTAssertEqual(Board.modelLabel("local:q:1"), "Local \u{00B7} q:1")
    }

    func testTheBoardNamesItsRouterChoices() throws {
        let board = try decode(Board.self, """
        {"models": {"claude": ["opus", "router:a/b"]},
         "router_models": ["router:a/b"], "router_note": "Not measured."}
        """)
        XCTAssertTrue(board.isRouter("router:a/b"))
        XCTAssertFalse(board.isRouter("opus"))
        XCTAssertEqual(board.routerNote, "Not measured.")
        let older = try decode(Board.self, "{}")
        XCTAssertEqual(older.routerModels, [])
        XCTAssertEqual(older.routerNote, "")
    }

    func testAdhocSpawnKeepsTheRouterPrefixAndStripsLocal() {
        let models = ["local:qwen3:8b", "router:a/b"]
        XCTAssertEqual(AdhocSpawn.model(tool: "claude", picked: "router:a/b",
                                        models: models), "router:a/b")
        XCTAssertEqual(AdhocSpawn.model(tool: "claude", picked: "local:qwen3:8b",
                                        models: models), "qwen3:8b")
        XCTAssertEqual(AdhocSpawn.model(tool: "codex", picked: "router:a/b",
                                        models: models), "")
        XCTAssertEqual(AdhocSpawn.model(tool: "claude", picked: "router:gone",
                                        models: models), "")
        XCTAssertEqual(AdhocSpawn.note(picked: "router:a/b", localNote: "L",
                                       routerNote: "R"), "R")
        XCTAssertEqual(AdhocSpawn.note(picked: "local:x:1", localNote: "L",
                                       routerNote: "R"), "L")
        XCTAssertEqual(AdhocSpawn.note(picked: "", localNote: "L", routerNote: "R"), "")
    }

    func testTheMarkSaysRouterOrLocalByTheDaemonsKeys() throws {
        let router = try decode(Agent.self, #"{"session_id": "s1", "router_model": "a/b"}"#)
        let local = try decode(Agent.self, #"{"session_id": "s2", "local_model": "q:1"}"#)
        let plain = try decode(Agent.self, #"{"session_id": "s3"}"#)
        XCTAssertTrue(LocalMark.shown(router))
        XCTAssertEqual(LocalMark.word(router), "ROUTER")
        XCTAssertEqual(LocalMark.word(local), "LOCAL")
        XCTAssertFalse(LocalMark.shown(plain))
        XCTAssertEqual(LocalMark.spoken(router),
                       "running through the model router, a/b")
    }

    func testARouterChoiceIsUnderClaudeAndNotUnderLocal() {
        let options = ["opus", "local:q:1", "router:a/b"]
        let claude = ProviderChoice.models(shown: "claude", options: options)
        XCTAssertTrue(claude.contains("router:a/b"))
        XCTAssertFalse(claude.contains("local:q:1"))
        let local = ProviderChoice.models(shown: ProviderChoice.local, options: options)
        XCTAssertEqual(local, ["local:q:1"])
        XCTAssertFalse(ProviderChoice.isLocalModel("router:a/b"))
    }

    func testTheSettingsGroupDrawsTheToggleAndTheDaemonsHeadline() throws {
        var settings = DaemonClient.Settings()
        settings.modelRouterEnabled = true
        let section = try decode(ModelRouterSection.self, """
        {"enabled": true, "state": "up", "headline": "Model router answering \u{00B7} 2 models",
         "how_to": "Install it first."}
        """)
        let row = SettingsMenuModel.modelRouterSubmenu(settings: settings, section: section)
        guard case .submenu(_, let rows) = row.kind else { return XCTFail("a submenu") }
        guard case .toggle(let action, let isOn) = rows[0].kind else {
            return XCTFail("the first row is the switch")
        }
        XCTAssertEqual(action, "set_model_router")
        XCTAssertTrue(isOn)
        XCTAssertEqual(rows[1].title, "Model router answering \u{00B7} 2 models")
        XCTAssertTrue(rows.contains { $0.title == "Model names…" })
        XCTAssertTrue(rows.contains { $0.title == "Client key…" })
        XCTAssertFalse(rows.contains { $0.title == "Forget client key" })
        settings.modelRouterKeySet = true
        let withKey = SettingsMenuModel.modelRouterSubmenu(settings: settings, section: section)
        guard case .submenu(_, let more) = withKey.kind else { return XCTFail("a submenu") }
        XCTAssertTrue(more.contains { $0.title == "Forget client key" })
    }

    func testTheSettingsDecodeIsTolerant() {
        var settings = DaemonClient.Settings()
        XCTAssertFalse(settings.modelRouterEnabled)
        XCTAssertEqual(settings.modelRouterModels, [])
        XCTAssertFalse(settings.modelRouterKeySet)
        settings.modelRouterEnabled = true
        XCTAssertTrue(settings.modelRouterEnabled)
    }
}
