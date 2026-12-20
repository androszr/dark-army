import XCTest
@testable import BobPanel

/// The local model, from the person's side (`docs/local-model.md`): a local
/// choice reads as "Local · <tag>", an older or empty daemon never blanks the
/// dashboard, the daemon's words are drawn verbatim and the LOCAL mark follows
/// the daemon's say-so alone.
final class LocalModelRulesTests: XCTestCase {

    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    func testALocalChoiceReadsAsLocalAndTheTag() {
        XCTAssertEqual(Board.modelLabel("local:qwen3.6:27b"), "Local \u{00B7} qwen3.6:27b")
        XCTAssertEqual(Board.modelLabel("opus"), "opus")
        XCTAssertEqual(Board.modelLabel("local:"), "local:")
        XCTAssertEqual(Board.modelLabel("gpt-6-astra"), "Astra 6")
    }

    func testTheBoardNamesItsLocalChoicesAndNotesTheCaveat() throws {
        let board = try decode(Board.self, """
        {"models": {"claude": ["opus", "local:qwen3.6:27b"]},
         "local_models": ["local:qwen3.6:27b"], "local_note": "Much weaker."}
        """)
        XCTAssertTrue(board.isLocal("local:qwen3.6:27b"))
        XCTAssertFalse(board.isLocal("opus"))
        XCTAssertEqual(board.localNote, "Much weaker.")
        XCTAssertEqual(Board.modelOptions(models: board.models, tool: "claude").last,
                       "local:qwen3.6:27b")
    }

    func testAnOlderDaemonsBoardHasNoLocalChoices() throws {
        let board = try decode(Board.self, "{}")
        XCTAssertEqual(board.localModels, [])
        XCTAssertEqual(board.localNote, "")
    }

    func testTheSectionDecodesFromAnEmptyObjectAsNothingToDraw() throws {
        let section = try decode(LocalModelSection.self, "{}")
        XCTAssertEqual(section, LocalModelSection())
        XCTAssertEqual(section.state, "")
    }

    func testTheSectionDecodesFromAFullBody() throws {
        let section = try decode(LocalModelSection.self, """
        {"state": "up", "headline": "Ollama 0.40.24 is running",
         "models": ["qwen3.6:27b"], "memory_words": "17.8 GB",
         "context_warning": "", "caveat": "slow", "terminal_supported": true,
         "today": {"sessions": 2, "tokens_in": 12000, "tokens_out": 3000,
                   "tok_s": 50.0, "run_minutes": 1.5, "finished": 1,
                   "errored": 1, "saved_usd": 0.12, "words": "Today: ..."},
         "month": {"sessions": 5},
         "speed_test": {"ran": true, "ok": true, "tok_s": 41.0,
                        "ttft_ms": 900, "words": "41 tok/s"}}
        """)
        XCTAssertEqual(section.state, "up")
        XCTAssertEqual(section.today.sessions, 2)
        XCTAssertEqual(section.today.tokS, 50.0)
        XCTAssertEqual(section.today.savedUsd, 0.12, accuracy: 0.0001)
        XCTAssertEqual(section.month.sessions, 5)
        XCTAssertNil(section.month.tokS)
        XCTAssertEqual(section.speedTest.ttftMs, 900)
        XCTAssertTrue(section.terminalSupported)
    }

    func testAMissingSectionIsCarriedNotBlanked() throws {
        let snap = try decode(Snapshot.self, "{}")
        XCTAssertTrue(snap.carried.contains(.localModel))
        var held = Snapshot()
        held.localModel = LocalModelSection()
        held.localModel.state = "up"
        var next = snap
        DaemonClient.copy(.localModel, from: held, into: &next)
        XCTAssertEqual(next.localModel.state, "up")
    }

    func testTheLocalMarkFollowsTheDaemonsRowKeyAlone() throws {
        let local = try decode(Agent.self, #"{"session_id": "s1", "local_model": "qwen3.6:27b"}"#)
        let plain = try decode(Agent.self, #"{"session_id": "s2"}"#)
        XCTAssertTrue(LocalMark.shown(local))
        XCTAssertFalse(LocalMark.shown(plain))
        XCTAssertEqual(LocalMark.word(local), "LOCAL")
    }

    func testACardThatRanLocallyCarriesTheDaemonsLine() throws {
        let card = try decode(BoardCard.self, """
        {"id": "c1", "local_line": "Ran on this Mac \u{00B7} qwen3.6:27b \u{00B7} 41k in / 6.2k out",
         "step_model": "local:qwen3.6:27b"}
        """)
        XCTAssertTrue(card.localLine.hasPrefix("Ran on this Mac"))
        XCTAssertEqual(card.stepModel, "local:qwen3.6:27b")
        XCTAssertEqual(try decode(BoardCard.self, #"{"id": "c2"}"#).localLine, "")
    }

    func testTheTerminalSheetOffersTheRowOnlyForClaudeWithADaemonThatTakesIt() {
        let models = ["local:qwen3.6:27b"]
        XCTAssertEqual(AdhocSpawn.localChoices(tool: "claude", models: models,
                                               terminalSupported: true), models)
        XCTAssertEqual(AdhocSpawn.localChoices(tool: "codex", models: models,
                                               terminalSupported: true), [])
        XCTAssertEqual(AdhocSpawn.localChoices(tool: "claude", models: models,
                                               terminalSupported: false), [])
    }

    func testThePressSendsTheOllamaTagNotTheChoice() {
        let models = ["local:qwen3.6:27b"]
        XCTAssertEqual(AdhocSpawn.model(tool: "claude", picked: "local:qwen3.6:27b",
                                        models: models), "qwen3.6:27b")
        XCTAssertEqual(AdhocSpawn.model(tool: "claude", picked: "", models: models), "")
        XCTAssertEqual(AdhocSpawn.model(tool: "codex", picked: "local:qwen3.6:27b",
                                        models: models), "")
        XCTAssertEqual(AdhocSpawn.model(tool: "claude", picked: "local:gone:1",
                                        models: models), "")
    }

    func testTheHelpersSubmenuIsAbsentWithNothingToChooseAndListsClaudeFirst() {
        let settings = DaemonClient.Settings()
        XCTAssertNil(SettingsMenuModel.helpersLocalSubmenu(settings: settings, localModels: []))
        let row = SettingsMenuModel.helpersLocalSubmenu(
            settings: settings, localModels: ["local:qwen3.6:27b"])
        guard case .submenu(_, let rows)? = row?.kind else {
            return XCTFail("expected a submenu")
        }
        XCTAssertEqual(rows.map(\.title), ["Claude", "Local \u{00B7} qwen3.6:27b"])
    }
}
