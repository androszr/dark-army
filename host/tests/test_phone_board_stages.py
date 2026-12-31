"""The phone's Board shows one stage at a time.

`plans/2026-12-22-phone-redesign-6-board-one-stage.md`. The Foundation-only
rules run here under `swiftc` (the stage order, the sections, the two sides of
a swipe, the menu and the empty words; what a drag in Queue lands on; a merge
run's words; Ship's words), and the wiring is pinned by source rules. The
XCTest twins are `ios/BobPhoneTests/BoardStageTests.swift`,
`BoardQueueRulesTests.swift`, `MergeRunRuleTests.swift` and
`ShipWordsTests.swift`; the screen itself is `BoardStageScreenTests.swift`.
Contract: `docs/phone-contract.md`, *The Board shows one stage at a time*.
"""

from __future__ import annotations

import pathlib
import re
import subprocess

import pytest

from tests.test_phone_action_queue import SOURCES
from tests.xcode_project import member_problems
from tests.test_phone_card_state_first import card_sections
from tests import swift_build

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
TESTS = ROOT / "ios" / "BobPhoneTests"
CONTRACT = ROOT / "docs" / "phone-contract.md"

RULES = ("BoardStage.swift", "BoardQueueRules.swift", "MergeRunRule.swift",
         "ShipWords.swift", "ClearDoneScope.swift")
VIEWS = ("BoardTiles.swift", "BoardSwipeRow.swift", "BoardSelectView.swift",
         "BoardEpicView.swift", "ShipView.swift")
NEW_TESTS = ("BoardStageTests.swift", "BoardQueueRulesTests.swift",
             "MergeRunRuleTests.swift", "ShipWordsTests.swift",
             "BoardStageScreenTests.swift", "BoardPicturesTests.swift")
BOARD_FILES = ("BoardView.swift", "BoardQueueGroup.swift") + VIEWS + RULES


def _code(path: pathlib.Path) -> str:
    text = re.sub(r"/\*.*?\*/", "", path.read_text(), flags=re.S)
    return "\n".join(re.sub(r"//.*$", "", line) for line in text.splitlines())


HARNESS = r'''
import Foundation

enum PhoneClient {
    static let autostartSettlingKey = "board_autostart"
    static func parallelSettlingKey(_ root: String) -> String { "parallel:\(root)" }
}
enum PrepareRoute: Equatable { case mac, phone }
enum OutboxStore {
    static let backoffStart: TimeInterval = 10
    static let backoffCap: TimeInterval = 300
}

func check(_ name: String, _ ok: Bool) { print((ok ? "ok " : "FAIL ") + name) }

func member(_ id: String, _ epic: String = "") -> BoardEpics.Member {
    BoardEpics.Member(id: id, epic: epic, rank: 0)
}

@main
enum Runner {
    static func main() throws {
        typealias R = BoardStageRule
        check("launch", BoardStage.launch == .active && BoardStage.active.column == "in_progress")
        check("stages", BoardStage.shown(queue: true).map(\.title)
              == ["Prep", "Backlog", "Queue", "Active", "Done"])
        check("older mac", BoardStage.shown(queue: false) == [.prep, .backlog, .active, .done])

        check("waiting first", R.order(["a", "b", "c", "d"], waiting: ["c", "b"])
              == ["b", "c", "a", "d"])
        check("nobody waits", R.order(["c", "a", "b"], waiting: []) == ["c", "a", "b"])

        let cards = [member("a"), member("e1", "E"), member("b"), member("e2", "E"),
                     member("u", "nobody")]
        let s = R.sections(.backlog, cards: cards, waiting: ["e2"], epics: ["E"])
        check("epic waiting listed", s.waiting == ["e2"])
        check("epic counted", s.groups == [R.Group(epic: "E", ids: ["e1", "e2"])])
        check("unknown epic is none", s.rest == ["a", "b", "u"])
        let hidden = R.sections(.prep, cards: cards, waiting: ["e2"], epics: [])
        check("epics hidden flat", hidden.groups.isEmpty && hidden.waiting == ["e2"]
              && hidden.rest == ["a", "e1", "b", "u"])
        let flat = R.sections(.active, cards: cards, waiting: ["b"], epics: ["E"])
        check("active flat", flat.groups.isEmpty && flat.waiting == ["b"]
              && flat.rest == ["a", "e1", "e2", "u"])
        let done = R.sections(.done, cards: cards, waiting: [], epics: ["E"])
        check("done flat", done.groups.isEmpty && done.rest.count == 5)
        let queue = R.sections(.queue, cards: cards, waiting: ["b"], epics: ["E"])
        check("queue never sorted", queue.waiting.isEmpty
              && queue.rest == ["a", "e1", "b", "e2", "u"])

        // The swipe table.
        var f = R.Facts()
        f.primary = .refine; f.canSooner = true; f.canRemove = true
        check("prep plan", R.next(.prep, f) == .refine && R.rest(.prep, f) == [.sooner, .remove])
        f.primary = .start
        check("prep scout start", R.next(.prep, f) == .start && R.next(.backlog, f) == .start)
        f.primary = nil; f.canSooner = false
        check("no next", R.next(.backlog, f) == nil && R.rest(.backlog, f) == [.remove])
        var q = R.Facts(); q.primary = .start; q.canSooner = true; q.canTakeOut = true
        check("queue", R.next(.queue, q) == nil && R.rest(.queue, q) == [.sooner, .takeOut])
        q.canSooner = false
        check("queue waiting card", R.rest(.queue, q) == [.takeOut])
        for working: Bool? in [true, false, nil] {
            var a = R.Facts(); a.working = working
            let want: CardVerb? = working == false ? .done : nil
            check("active \(String(describing: working))",
                  R.next(.active, a) == want && R.rest(.active, a).isEmpty)
            a.answer = true
            check("active answer \(String(describing: working))", R.next(.active, a) == .answer)
        }
        var d = R.Facts(); d.primary = .fix
        check("done fix", R.next(.done, d) == .fix && R.rest(.done, d).isEmpty)
        d.primary = .reviewMerge
        check("done merge", R.next(.done, d) == .reviewMerge)
        d.primary = .mergeNext
        check("done do next", R.next(.done, d) == .mergeNext)
        check("do next after merge", PhoneCardSwipe.primary(
            column: "done", canRefine: false, canStart: false, mergeNext: true) == .mergeNext
              && PhoneCardSwipe.primary(column: "done", canRefine: false, canStart: false,
                                        fix: true, mergeNext: true) == .fix)
        let bands = [R.Group(epic: "band:line", ids: ["b", "a"]),
                     R.Group(epic: "band:ready", ids: ["u"])]
        let banded = R.sections(.done, cards: cards, waiting: ["u"], epics: ["E"], bands: bands)
        check("done by bands", banded == R.Sections(waiting: [], groups: bands, rest: []))
        check("bands held still", R.steady(R.Sections(
            waiting: [], groups: [R.Group(epic: "band:line", ids: ["a", "b"])], rest: []),
            held: banded).groups == [R.Group(epic: "band:line", ids: ["b", "a"])])
        check("done counts", R.fact(.done, count: 9, mergeable: 4, needsYou: 1, inLine: 3)
              == "1 needs you, 3 in line"
              && R.fact(.done, count: 9, mergeable: 4, needsYou: 2) == "2 need you")
        d.primary = .finish; d.merged = true
        check("done clear left", R.next(.done, d) == nil && R.rest(.done, d) == [.clear])
        for stage in BoardStage.allCases {
            var gone = R.Facts(); gone.leaving = true; gone.primary = .start
            gone.canSooner = true; gone.canRemove = true; gone.merged = true
            check("leaving \(stage.rawValue)", R.next(stage, gone) == nil && R.rest(stage, gone).isEmpty)
        }

        // The menu: only where it has an entry.
        var m = R.MenuFacts()
        check("empty menu", BoardStage.allCases.allSatisfy { R.menu($0, m).isEmpty })
        m.selectable = true
        m.startProjects = [R.Count(id: "/r", name: "inkwell", count: 6)]
        m.mergeable = 4; m.cards = 9; m.clear = [R.Count(id: "", name: "", count: 9)]
        check("backlog menu", R.menu(.backlog, m).map(R.title)
              == ["Select cards", "Start all 6 planned in inkwell\u{2026}"])
        check("done menu", R.menu(.done, m).map(R.title)
              == ["Merge all 4 finished", "Select cards", "Sort by newest",
                  "Clear 9 finished cards\u{2026}"])
        check("active none", R.menu(.active, m).isEmpty)
        m.autostart = true
        check("queue switch", R.menu(.queue, m).map(R.title) == ["Start queued cards automatically"])
        check("older switch", R.menu(.active, m) == [.autostart(true)])

        check("facts", R.fact(.backlog, count: 6, mergeable: 0) == "6 planned"
              && R.fact(.done, count: 9, mergeable: 4) == "4 ready to merge")
        check("newest", R.newestFirst(["a", "b", "c"], doneAt: ["b": 2, "c": 9])
              == ["c", "b", "a"])

        check("empty words", BoardStage.allCases.map { R.empty($0, elsewhere: false).title }
              == ["No ideas waiting", "Nothing planned yet", "Nothing is waiting",
                  "Nobody is working", "Nothing finished yet"])
        check("empty action", R.empty(.backlog, elsewhere: false).action == .open(.prep)
              && R.empty(.done, elsewhere: false).action == .open(.active))
        check("empty project", R.empty(.active, elsewhere: true).action == .allProjects)
        check("loading never empty", R.empty(.done, elsewhere: true, done: .loading).action == .none)
        check("done failed", R.empty(.done, elsewhere: false, done: .failed).action == .retryDone)

        // An older Mac's counter, in Active's menu.
        var older = R.MenuFacts()
        older.parallel = [R.Parallel(root: "/r/a", name: "inkwell", fewer: 1, more: 3)]
        let steps = R.menu(.active, older)
        check("parallel entries", steps == [
            .parallel(root: "/r/a", name: "inkwell", to: 1),
            .parallel(root: "/r/a", name: "inkwell", to: 3)])
        check("parallel words", steps.map(R.title) == [
            "inkwell: run 1 agent at once", "inkwell: run 3 agents at once"])

        // An epic's page: done first, ideas last, each in start order.
        check("epic order", R.epicOrder([
            (id: "i", column: "prep", rank: 0), (id: "b2", column: "backlog", rank: 2),
            (id: "r", column: "in_progress", rank: 0), (id: "b1", column: "backlog", rank: 1),
            (id: "d", column: "done", rank: 0), (id: "bx", column: "backlog", rank: 0),
        ]) == ["d", "r", "b1", "b2", "bx", "i"])

        check("held line", R.heldLine("Merging", seconds: 4) == "Merging starts in 4 seconds"
              && R.heldLine("Starting", seconds: 1) == "Starting in 1 second"
              && R.heldLine("Approving, then starting", seconds: 2)
                  == "Approving, then starting in 2 seconds")

        // Nothing moves under a finger: the drawn layout is held whole.
        let was = R.Sections(waiting: ["w"], groups: [R.Group(epic: "e", ids: ["g"])],
                             rest: ["a", "b"])
        let now = R.Sections(waiting: ["b"], groups: [R.Group(epic: "e", ids: ["g"])],
                             rest: ["n", "w", "a"])
        check("not held", R.steady(now, held: nil) == now)
        check("held whole", R.steady(now, held: was) == R.Sections(
            waiting: ["w"], groups: [R.Group(epic: "e", ids: ["g"])],
            rest: ["a", "b", "n"]))
        check("held drops the gone", R.steady(
            R.Sections(waiting: [], groups: [], rest: ["a"]), held: was)
            == R.Sections(waiting: [], groups: [], rest: ["a"]))

        // Clear: a project that has left Done never widens to every project.
        var emptied = Board()
        emptied.available = true
        check("gone scope asks nothing", ClearDoneScope.asked(root: "/r/a", board: emptied) == nil)
        check("every asks", ClearDoneScope.asked(root: "", board: emptied)?.root == nil
              && ClearDoneScope.asked(root: "", board: emptied) != nil)

        // The board's sort, the Mac's own rule.
        let named = [("b", "beta"), ("a", "Alpha")].map { id, title in
            BoardSort.Card(id: id, title: title, epic: "", epicTitle: "",
                           project: "", score: 0, addedAt: 0) }
        check("sorted by name", BoardSort.order(named, by: .name, turned: false) == ["a", "b"]
              && BoardSort.order(named, by: .score, turned: false) == ["b", "a"])

        // Queue: the drop's target.
        typealias Q = BoardQueueRules
        let ids = ["p4", "p3", "p2", "p1"]
        let all: Set<String> = Set(ids)
        check("drag down", Q.target(from: 0, to: 3, ids: ids, movable: all) == "p2")
        check("drag up", Q.target(from: 3, to: 1, ids: ids, movable: all) == "p3")
        check("drag last", Q.target(from: 0, to: 4, ids: ids, movable: all) == "p1")
        check("drag first", Q.target(from: 2, to: 0, ids: ids, movable: all) == "p4")
        check("same place", Q.target(from: 1, to: 1, ids: ids, movable: all) == nil
              && Q.target(from: 1, to: 2, ids: ids, movable: all) == nil)
        check("one card", Q.target(from: 0, to: 1, ids: ["x"], movable: ["x"]) == nil)
        let twenty = (0..<20).map { "c\($0)" }
        check("twenty", Q.target(from: 0, to: 20, ids: twenty, movable: Set(twenty)) == "c19")
        check("never a waiting one", Q.target(from: 0, to: 4, ids: ids,
                                              movable: ["p4", "p3"]) == "p3")
        check("waiting cannot move", Q.target(from: 3, to: 0, ids: ids,
                                              movable: ["p4"]) == nil)
        check("moved", Q.moved(ids, from: 0, to: 3) == ["p3", "p2", "p4", "p1"])

        let then = Date(timeIntervalSince1970: 100)
        let held = Q.Held(order: ["p3", "p4", "p2"], since: then)
        check("held drawn", Q.drawn(["new", "p4", "p3", "p2"], held: held)
              == ["new", "p3", "p4", "p2"])
        check("held kept", !Q.released(held, reported: ["p4", "p3", "p2"], refused: false, now: then))
        check("let go by board", Q.released(held, reported: ["p3", "p4", "p2"], refused: false, now: then))
        check("let go by refusal", Q.released(held, reported: ["p4", "p3", "p2"], refused: true, now: then))
        check("let go by time", Q.released(held, reported: ["p4", "p3", "p2"], refused: false,
                                           now: then.addingTimeInterval(15)))

        check("counter ends", Q.step(1, by: -1, choices: [1, 2, 3, 4]) == nil
              && Q.step(4, by: 1, choices: [1, 2, 3, 4]) == nil)
        check("counter steps", Q.step(4, by: 1, choices: [1, 2, 3, 4, 6, 8]) == 6
              && Q.step(2, by: -1, choices: [1, 2, 3, 4]) == 1)
        var burst = Q.Burst(value: 2, at: then)
        for (n, at) in [(3, 0.2), (4, 0.4), (3, 0.6), (2, 0.8)] {
            burst = Q.Burst(value: n, at: then.addingTimeInterval(at))
        }
        check("five presses one", !Q.due(burst, now: then.addingTimeInterval(1.5))
              && Q.due(burst, now: then.addingTimeInterval(1.8)) && burst.value == 2)
        check("shared number", Q.shown(nil, settling: "0", limit: 2, shared: 4) == 4)

        // A merge run.
        typealias M = MergeRunRule
        check("stored", M.decode(M.encode(["a1", "b2"])) == ["a1", "b2"])
        check("damaged", M.decode("{\"x\":1}, ,\n") == [] && M.decode("") == [])
        check("all merged", M.headline([.merged, .merged]) == "2 merged")
        check("one needs you", M.headline([.merged, .merged, .merged, .needsYou])
              == "3 merged, 1 needs you")
        check("stopped", M.outcome(M.Card(needsYou: true)) == .needsYou)
        check("refused", M.outcome(M.Card(note: "no")) == .needsYou)
        check("gone", M.outcome(M.Card(present: false)) == .merged)
        check("not held yet", M.outcome(M.Card(present: false, archiveReady: false))
              == .working)
        check("notes kept", M.decodeNotes(M.encodeNotes(["a1": "No."])) == ["a1": "No."]
              && M.decodeNotes("nonsense") == [:] && M.decodeNotes("") == [:])
        check("a retry drops its note", M.without(["a1": "No.", "b2": "Busy."], ["a1"])
              == ["b2": "Busy."])
        check("under way again", M.underWay(.reviewing) && M.underWay(.merging)
              && M.underWay(.fixing) && !M.underWay(.mergeStopped) && !M.underWay(.ready))
        check("at work", M.outcome(M.Card()) == .working
              && M.headline([.merged, .working]) == "1 merged, 1 still going")

        check("idle needs you", M.outcome(M.Card(idle: true)) == .needsYou)
        check("stop kept", M.decodeNotes(M.keeping("", run: "a1,b2", card: "a1",
                                                   why: "No.") ?? "") == ["a1": "No."]
              && M.keeping("", run: "a1", card: "b2", why: "No.") == nil
              && M.keeping("", run: "a1", card: "a1", why: "") == nil)
        check("earlier run carried",
              M.carried(["a1", "b2", "c3"], unmerged: ["a1", "c3"], new: ["c3", "d4"])
              == ["c3", "d4", "a1"])

        // Ship's words.
        typealias S = ShipWords
        var p = DeployProject()
        p.project = "inkwell"; p.remote = "origin"; p.branch = "main"; p.visibility = "public"
        p.changed = 1
        check("one change", S.changes(p, since: "") == "1 change")
        check("button bare", S.button(p) == "Ship\u{2026}")
        check("question one", S.question(p).title == "Ship inkwell?"
              && S.question(p).detail.hasSuffix("1 change goes out.")
              && S.question(p).detail.contains("public"))
        p.nextVersion = "1.5"; p.changed = 0; p.more = 3
        check("versions", S.changes(p, since: "1.4") == "3 changes since version 1.4"
              && S.button(p) == "Ship version 1.5\u{2026}")
        check("question many", S.question(p).title == "Ship version 1.5 of inkwell?"
              && S.question(p).detail.hasSuffix("3 changes go out."))
        check("one filled button", S.filled("a", offered: ["a", "b"])
              && !S.filled("b", offered: ["a", "b"]) && !S.filled("a", offered: []))
        check("row", S.rowDetail(merged: 4, other: true, live: true) == "4 merged, not yet out"
              && S.rowDetail(merged: 0, other: true, live: true) == "Other changes, not yet out"
              && S.rowDetail(merged: 0, other: false, live: true) == "Live this week"
              && S.rowDetail(merged: 0, other: false, live: false)
                  == "Nothing waiting to go out")
    }
}
'''


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    folder = tmp_path_factory.mktemp("phone-board-stages")
    board = (PHONE / "BoardView.swift").read_text()
    start = board.index("enum BoardEpics {")
    end = board.index("\n}\n", start) + 3
    epics = folder / "BoardEpicsSlice.swift"
    epics.write_text("import Foundation\n" + board[start:end])
    sections = folder / "CardSectionsSlice.swift"
    sections.write_text(card_sections())
    names = list(SOURCES) + ["CardSwipe.swift", "CardActionWeight.swift",
                             "CardBarRule.swift", "CardStateRule.swift", "CardMerge.swift",
                             "CardCheckRule.swift", "BoardQueueLine.swift",
                             "BoardStage.swift", "BoardQueueRules.swift",
                             "MergeRunRule.swift", "ShipWords.swift", "ClearDoneScope.swift",
                             "BoardSort.swift"]
    sources = [str(PHONE / name) for name in names] + [str(epics), str(sections)]
    binary = swift_build.build(sources, name="phone-board-stages", harness=HARNESS,
                               harness_name="stages_main.swift", timeout=300,
                               missing="fail", into=folder)
    proc = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.splitlines()


@pytest.mark.slow
def test_the_rules_hold(results):
    assert results, "the harness printed nothing"
    assert [line for line in results if not line.startswith("ok ")] == []


@pytest.mark.slow
def test_the_board_opens_on_active_and_waiting_cards_come_first(results):
    for name in ("launch", "waiting first", "epic waiting listed"):
        assert f"ok {name}" in results


def test_the_rules_are_foundation_only():
    for name in RULES:
        imports = re.findall(r"^import (\w+)", _code(PHONE / name), flags=re.M)
        assert imports == ["Foundation"], name


def test_the_replaced_screens_are_gone():
    assert not (PHONE / "PipelineView.swift").exists()
    assert not (PHONE / "PhoneDeployGroupView.swift").exists()
    for path in PHONE.glob("*.swift"):
        code = _code(path)
        assert not re.search(r"struct (PipelineView|PhoneDeployGroupView|PhoneBoardCard)\b",
                             code), path.name


def test_the_new_files_draw_in_the_new_look():
    for name in VIEWS + RULES:
        assert "Theme." not in _code(PHONE / name), name


def test_a_press_that_opens_a_terminal_is_never_queued():
    text = "\n".join(_code(PHONE / name) for name in BOARD_FILES)
    for verb in ("deployStart", "deployAll", "boardStartBatch", "boardStartEpic"):
        assert f"PhoneActions.{verb}" in text, verb
        assert not re.search(
            r"enqueue(Held)?\(\s*action:\s*PhoneActions\." + verb + r"\b", text), verb


def test_a_held_press_is_written_down_when_its_wait_ends():
    """Leaving the app flushes the held press; only `enqueueHeld` writes it
    on the unlock then in force, a terminal close included."""
    board = _code(PHONE / "BoardView.swift")
    assert "write(verb, card: card, held: true)" in board
    send = board[board.index("private func send(_ card: BoardCard"):]
    held = send[send.index("if held {"):send.index("Task {")]
    assert "client.enqueueHeld(action: action, fields: fields, scope: card.id)" in held
    assert "client.post(" not in held and "return" in held
    write = board[board.index("private func write(_ verb: CardVerb"):
                  board.index("private func send(_ card: BoardCard")]
    assert "now: done.action == PhoneActions.closeTerminal, held: held)" in write
    assert "send(card, action: action, fields: fields, held: held)" in write
    assert "PhoneCardSwipe.doneWrite(card: card, closes: true)" in write


def test_a_stopped_merge_is_saved_whatever_screen_is_up():
    client = _code(PHONE / "Client.swift")
    assert "receipts.onStopped = { PhoneClient.keepMergeStop($0) }" in client
    ledger = _code(PHONE / "Receipts.swift")
    note = ledger[ledger.index("private func note(_ id: String"):]
    assert "tellIfStopped(before, receipts[index])" in note[:400]
    assert "onStopped?(receipts[index])" in ledger
    board = _code(PHONE / "BoardView.swift")
    assert "client.mergeRefusal(for: id)" in board
    assert "nonEmpty(client.queueNote(for: id)?.text)" not in board
    assert "idle: !active.contains(id)" in board
    assert "keepRun(accepted, client: client)" in _code(PHONE / "BoardSelectView.swift")


def test_a_note_put_away_stays_away():
    board = _code(PHONE / "BoardView.swift")
    notes = board[board.index("private func notes(_ stage: BoardStage)"):]
    notes = notes[:notes.index('"Puts this note away"')]
    assert "dismissedNotes.contains($0.id) ? nil : $0" in notes
    assert "dismissedNotes.insert(kept.id)" in notes


def test_an_epic_row_keeps_the_mark_of_a_card_that_needs_you():
    board = _code(PHONE / "BoardView.swift")
    assert "waiting.first { $0.tone == .needsYou } ?? waiting.first" in board


def test_a_held_drag_is_let_go_only_by_its_own_refused_move():
    queue = _code(PHONE / "BoardQueueGroup.swift")
    release = queue[queue.index("private func release()"):
                    queue.index("private func moveTo(")]
    assert "action: PhoneActions.boardQueueMove" in release
    assert "scope: holding.moved, since: holding.since" in release
    assert "queueNote" not in release and "holding.order" not in release


def test_the_board_writes_no_state_words_and_no_verb_words_of_its_own():
    for name in ("BoardView.swift", "BoardTiles.swift", "BoardSwipeRow.swift",
                 "BoardSelectView.swift", "BoardEpicView.swift"):
        code = _code(PHONE / name)
        for word in ('"Refine', '"Mark as done"', '"Review & merge"', '"Plan it"',
                     '"In progress"', '"Ready to start"', '"Building"'):
            assert word not in code, (name, word)


def test_one_way_to_confirm_and_no_new_sheet():
    board = _code(PHONE / "BoardView.swift")
    assert not re.search(r'\barm\.|lineConfirm|searchField|filterMenu|AlarmOutline|"Refine"',
                         board)
    for name in VIEWS + RULES + ("BoardView.swift",):
        assert ".sheet(" not in _code(PHONE / name), name


def test_the_board_keeps_its_two_inputs():
    code = _code(PHONE / "BoardView.swift")
    body = code[code.index("struct BoardView: View {"):]
    assert "@ObservedObject var client: PhoneClient" in body
    assert "@ObservedObject var outbox: OutboxStore" in body
    assert "BoardStage.launch" in body
    assert "LookSegments(" in body
    # Another order: no ranking by hand, the merge run keeps the board's own
    # order, the choose-several page lists it, and Sort by newest is not
    # called the Mac's order.
    card, select = (_code(PHONE / name) for name in
                    ("CardDetailView.swift", "BoardSelectView.swift"))
    assert "guard board.ranksByHand else { return nil }" in card
    assert re.search(r"parityVerbsWritable && board\.ranksByHand\s+&& sooner", code)
    assert re.search(r'mergeable\(board\.shownCards\(in: "done"\)\s+\.filter', code)
    assert "cards: board.sorted(cards, memo:" in select
    assert re.search(r'shownStage == \.done && newestFirst\s+\? "" : BoardSort\.words', code)
    # A sorted Queue opens at its top, and an order a drag left is not drawn.
    assert "let foot = queue && board.ranksByHand" in code
    assert "held: board.ranksByHand ? held : nil" in _code(PHONE / "BoardQueueGroup.swift")


def test_only_the_project_row_is_pinned():
    code = _code(PHONE / "BoardView.swift")
    strip = code.index("projectStrip")
    scroll = code.index("List {", strip)
    assert code.index("stageRows", scroll) > scroll


def test_the_project_lists_the_new_files():
    rows = {f"BobPhone/{name}": frozenset({"BobPhone"}) for name in VIEWS + RULES}
    rows.update({f"BobPhoneTests/{name}": frozenset({"BobPhoneTests"})
                 for name in NEW_TESTS})
    assert member_problems(rows) == []
    project = (ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()
    assert "PipelineView" not in project
    assert "PhoneDeployGroupView" not in project
