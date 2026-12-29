"""A card on the iPhone shows its state first, and its bar never leaves.

The Foundation rule files run under `swiftc` with stand-ins for the board
models, so the state table, the bar's faces and the homes of the sections are
executed rather than read. The rest are source rules on the screen.
`docs/phone-contract.md`, *A card shows its state first*.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios/BobPhone"

RULES = ["CardCheckRule.swift", "HowSoonRule.swift", "CardStateRule.swift",
         "CardBarRule.swift", "PhoneCardLayout.swift", "CardActionWeight.swift"]

NEW_FILES = ["CardStateRule.swift", "CardStateViews.swift", "CardBarRule.swift",
             "CardPress.swift", "PhoneCardLayout.swift", "CardCheckRule.swift",
             "CardCheckViews.swift", "CardPlanBody.swift", "CardDetailsPage.swift",
             "CardEditPage.swift", "LookForm.swift", "HowSoonRule.swift",
             "LookWriteBar.swift"]

STUBS = """
import Foundation
struct LiveCard { var id = "" }
struct LiveGroup { var cards: [LiveCard] = []; var offDone: [String] = [] }
struct CardDependency { var met = false }
struct WorktreePrepare { var line = "" }
enum RunEstimate {
    struct Estimate { var progress = 0.0; var over = false; var remainingSeconds = 0 }
}
enum RunFigures {
    struct Figures {}
    static func line(_ figures: Figures?) -> String? { nil }
}
struct BoardCard {
    var id = "c1", column = "backlog", kind = "", linkState = "", refineState = ""
    var leadLabel = ""
    var mergeSpot: MergeSpot? = nil
    var sessionId = "", queueState = "", queueReason = "", dispatchError = ""
    var planPath = "", manualSteps = "", noWorkNote = "", mergeState = ""
    var reviewVerdict = "", reviewMergePhase = "", reportPath = "", dependencyLine = ""
    var limitsStop = ""
    var queuePlace: Int? = nil
    var decisionDue = false, noWorkDue = false, manualCheckDue = false
    var answerUnsent = false
    var mergeFixRunning = false, reviewRunning = false, reviewMergeRunning = false
    var mergeOffered = false, reviewMergeOffered = false, runActive = true
    var reviewMergePlace = 0
    var beingWorked: Bool? = nil
    var worktreePrepare: WorktreePrepare? = nil
    var runEstimate: RunEstimate.Estimate? = nil
    var reviewMergeEstimate: RunEstimate.Estimate? = nil
    var runFigures: RunFigures.Figures? = nil
    var dependencies: [CardDependency] = []
    var isRefining: Bool { refineState == "dispatching" || refineState == "live" }
    var isScout: Bool { kind == "scout" }
}
"""

MAIN = r"""
var failures: [String] = []
func check(_ ok: Bool, _ what: String) { if !ok { failures.append(what) } }
func card(_ change: (inout BoardCard) -> Void) -> BoardCard {
    var c = BoardCard(); change(&c); return c
}
func read(_ c: BoardCard, _ facts: CardStateFacts = CardStateFacts()) -> CardStateReading {
    CardStateRule.read(c, facts: facts, now: 1000)
}
var named = CardStateFacts(); named.agent = "Cipher"; named.bucket = "waiting"

// The table, row by row.
let table: [(BoardCard, CardStateFacts, CardStateKind, String)] = [
    (card { $0.column = "in_progress" }, named, .needsAnswer, "Cipher needs your answer"),
    (card { $0.decisionDue = true }, CardStateFacts(), .needsAnswer, "The agent needs your answer"),
    (card { $0.noWorkDue = true; $0.column = "prep" }, CardStateFacts(), .nothingToDo, "There is nothing to do here"),
    (card { $0.manualCheckDue = true; $0.manualSteps = "Open it" }, CardStateFacts(), .check, "One thing for you to check"),
    (card { $0.manualCheckDue = true; $0.column = "done"; $0.manualSteps = "1. a\n2. b\n3. c" }, CardStateFacts(), .check, "3 things for you to check"),
    (card { $0.dispatchError = "no" }, CardStateFacts(), .notStarted, "Not started"),
    (card { $0.queueState = "queued"; $0.queuePlace = 3 }, { var f = CardStateFacts(); f.place = 3; return f }(), .inLine, "Third in line"),
    (card { $0.queueState = "queued" }, CardStateFacts(), .inLine, "In line"),
    (card { $0.linkState = "dispatching" }, CardStateFacts(), .starting, "Starting"),
    (card { $0.refineState = "live"; $0.column = "prep" }, CardStateFacts(), .planning, "Being planned"),
    (card { $0.column = "in_progress"; $0.beingWorked = true }, CardStateFacts(), .building, "Building"),
    (card { $0.column = "in_progress" }, { var f = CardStateFacts(); f.checking = true; return f }(), .checking, "Checking the work"),
    (card { $0.column = "in_progress"; $0.beingWorked = false }, CardStateFacts(), .unattended, "Nobody is working on it"),
    (card { $0.column = "in_progress"; $0.beingWorked = false; $0.sessionId = "s" }, CardStateFacts(), .stopped, "The agent stopped before closing the card"),
    (card { $0.column = "in_progress"; $0.runActive = false; $0.linkState = "ended" }, CardStateFacts(), .stopped, "The agent stopped before closing the card"),
    (card { $0.column = "done"; $0.mergeFixRunning = true; $0.mergeState = "conflict" }, CardStateFacts(), .fixing, "The merge is being fixed"),
    (card { $0.column = "done"; $0.reviewRunning = true }, CardStateFacts(), .reviewing, "Being reviewed"),
    (card { $0.column = "done"; $0.reviewMergePlace = 2 }, CardStateFacts(), .reviewing, "Second in line for review"),
    (card { $0.column = "done"; $0.mergeState = "merging" }, CardStateFacts(), .merging, "Merging"),
    (card { $0.column = "done"; $0.reviewMergePhase = "approved"; $0.reviewMergeRunning = true }, CardStateFacts(), .merging, "Waiting to be merged"),
    (card { $0.column = "done"; $0.reviewVerdict = "stop" }, CardStateFacts(), .mergeStopped, "The review said stop"),
    (card { $0.column = "done"; $0.mergeState = "merged" }, { var f = CardStateFacts(); f.isLive = true; return f }(), .live, "Merged and live"),
    (card { $0.column = "done"; $0.mergeState = "merged" }, CardStateFacts(), .merged, "Merged, not out yet"),
    (card { $0.column = "done"; $0.kind = "scout"; $0.reportPath = "r.md" }, CardStateFacts(), .reportReady, "The report is ready"),
    (card { $0.column = "done"; $0.reviewMergeOffered = true }, CardStateFacts(), .ready, "Finished. Ready to merge"),
    (card { $0.column = "done"; $0.mergeState = "something new" }, CardStateFacts(), .done, "Done"),
    (card { $0.dependencies = [CardDependency(met: false)] }, CardStateFacts(), .waitsForCard, "Waits for another card"),
    (card { $0.planPath = "p.md" }, CardStateFacts(), .planned, "Planned and ready to start"),
    (card { $0.column = "prep"; $0.kind = "scout" }, CardStateFacts(), .planned, "Ready to look into"),
    (card { $0.column = "elsewhere" }, CardStateFacts(), .idea, "An idea, not planned yet"),
]
for (c, f, kind, headline) in table {
    let r = read(c, f)
    check(r.kind == kind && r.headline == headline, "\(kind): got \(r.kind) \(r.headline)")
    check(!r.short.isEmpty, "\(kind): no short word")
}
for state in ["blocked", "unsaved", "folder_dirty", "conflict", "checks_failed"] {
    let r = read(card { $0.column = "done"; $0.mergeState = state })
    check(r.kind == .mergeStopped && !r.detail.isEmpty && r.tone == .needsYou && r.waitsOnPerson, state)
}
// A stop on the test limits says what it waits for; a merge stop wins.
for (word, kind, tone, headline) in [
    ("approved", CardStateKind.ready, CardStateTone.good, "Test limits approved. Waiting to merge"),
    ("waiting", .mergeStopped, .needsYou, "A test limit waits for your yes"),
    ("unasked", .mergeStopped, .needsYou, "A test limit needs your yes"),
    ("refused", .mergeStopped, .needsYou, "You kept the test limit"),
    ("changed", .mergeStopped, .needsYou, "The branch changed after its review"),
    ("something new", .mergeStopped, .needsYou, "The review said stop"),
] {
    let r = read(card { $0.column = "done"; $0.reviewVerdict = "stop"; $0.limitsStop = word })
    check(r.kind == kind && r.tone == tone && r.headline == headline, "\(word): \(r.kind) \(r.headline)")
    check(read(card { $0.column = "done"; $0.reviewVerdict = "stop"; $0.limitsStop = word
                      $0.mergeState = "conflict" }).headline == "The merge stopped", "\(word) under a conflict")
}
// Order where two are true.
check(read(card { $0.queueState = "queued"; $0.decisionDue = true }).kind == .needsAnswer, "question beats queue")
check(read(card { $0.column = "done"; $0.mergeState = "merged"; $0.manualCheckDue = true }).kind == .check, "check beats merged")
check(read(card { $0.dispatchError = "x"; $0.linkState = "live"; $0.column = "in_progress" }).kind == .building, "a refusal while it runs")
// No estimate, no bar and no time.
let bare = read(card { $0.column = "in_progress" })
check(bare.progress == nil && bare.timeLeft.isEmpty, "guessed an estimate")
let timed = read(card { $0.column = "in_progress"; $0.runEstimate = RunEstimate.Estimate(progress: 0.5, remainingSeconds: 1200) })
check(timed.progress == 0.5 && timed.timeLeft == "About 20 minutes left", "estimate words \(timed.timeLeft)")
// Pressed for review: the place while it waits, "In review" only while one
// runs. The Mac sends reviewMergeRunning for a waiting card too.
let took = RunEstimate.Estimate(progress: 0.1, remainingSeconds: 1380)
for (phase, place, runs, short, headline, left) in [
    ("waiting", 1, false, "First in line for review", "First in line for review", ""),
    ("waiting", 2, false, "Second in line for review", "Second in line for review", ""),
    ("waiting", 11, false, "11th in line for review", "11th in line for review", ""),
    ("waiting", 0, false, "Waiting for review", "Waiting to be reviewed", ""),
    ("waiting", 0, true, "In review", "Being reviewed", "About 23 minutes left"),
    ("reviewing", 0, true, "In review", "Being reviewed", "About 23 minutes left"),
    ("", 0, false, "In review", "Being reviewed", "About 23 minutes left"),
] {
    let r = read(card { $0.column = "done"; $0.reviewMergeRunning = true
        $0.reviewMergePhase = phase; $0.reviewMergePlace = place
        $0.reviewRunning = runs; $0.reviewMergeEstimate = took })
    check(r.kind == .reviewing && r.short == short && r.headline == headline && r.timeLeft == left,
          "place \(place) \(phase): \(r.short) / \(r.headline) / \(r.timeLeft)")
}
// The place is the card's own, never a count.
check(CardStateRule.place(of: "c1", in: [card { $0.id = "x" }, card { $0.queuePlace = 7 }]) == 7, "place")
check(CardStateRule.place(of: "c1", in: [card { $0.id = "c1" }]) == nil, "place from an older Mac")

// A finished card's place on the way into main (`merge_spot`).
func spotted(_ state: String, _ place: Int = 0, step: String = "", why: String = "",
             action: String = "", id: String = "c1") -> BoardCard {
    card { $0.id = id; $0.column = "done"; $0.reviewMergeOffered = true; $0.leadLabel = "Delta"
           $0.mergeSpot = MergeSpot(state: state, place: place, step: step, why: why, action: action) }
}
func says(_ c: BoardCard, _ headline: String, _ detail: String, _ kind: CardStateKind,
          _ band: DoneBand, merge: Bool = false, next: Bool = false, _ what: String) {
    let r = read(c)
    check(r.headline == headline && r.short == headline && r.detail == detail && r.kind == kind,
          "\(what): \(r.kind) \(r.headline) / \(r.detail)")
    check(!r.waitsOnPerson && CardStateRule.band(c, r) == band, "\(what): band")
    check(CardStateRule.offersReviewMerge(c) == merge && CardStateRule.offersMergeNext(c) == next,
          "\(what): press")
}
says(spotted("merging", step: "check 2 of 3, Mac tests"), "Merging", "check 2 of 3, Mac tests",
     .merging, .now, "merging")
says(spotted("reviewing"), "In review", "", .reviewing, .now, "reviewing")
says(spotted("line", 2, action: "next"), "2nd in line", "Delta", .reviewing, .line, next: true, "line")
says(spotted("held", 1, why: "waits for the restart"), "Next", "waits for the restart \u{00B7} Delta",
     .inLine, .line, "held first")
says(spotted("held", 3, action: "review_merge"), "3rd in line", "Delta", .inLine, .line,
     merge: true, "let go")
says(spotted("held"), "Delta has it", "", .inLine, .ready, "no place")
var timedSpot = spotted("merging"); timedSpot.mergeSpot?.since = 45_600
check(read(timedSpot).timeLeft.hasPrefix("since "), "since a clock time")
let strange = spotted("something new", 2)
check(read(strange).kind == .ready && CardStateRule.offersReviewMerge(strange), "unknown state")
let free = card { $0.id = "free"; $0.column = "done"; $0.reviewMergeOffered = true }
check(CardStateRule.band(free, read(free)) == .ready && CardStateRule.offersReviewMerge(free), "free")
let clash = card { $0.id = "stop"; $0.column = "done"; $0.mergeState = "conflict"; $0.leadLabel = "Delta" }
check(read(clash).detail == "It clashes with newer work. \u{00B7} Delta", "who has a stopped one")
let landed = card { $0.id = "in"; $0.column = "done"; $0.mergeState = "merged" }
let drawn = CardStateRule.doneOrder(
    [free, spotted("held", id: "has"), spotted("line", 2, id: "two"), clash, landed,
     spotted("merging", id: "now"), spotted("held", 1, id: "one")]) { read($0) }
check(drawn.map(\.card.id) == ["now", "one", "two", "stop", "free", "has", "in"],
      "order \(drawn.map(\.card.id))")
check(drawn.map(\.band) == [.now, .line, .line, .needsYou, .ready, .ready, .rest], "bands")
check(DoneBand.allCases.map(\.title) == ["Now", "In line", "Needs you", "Ready", "Finished"], "headings")

// The bar over the product of stage, link, merge state, bucket, tab, markers
// and a due check. A marker is nothing, everything reachable, and everything
// reachable beside a due decision, no work due, or a place in line.
var faces = 0
var stages: Set<String> = []
let merges = ["", "queued", "merging", "merged", "unsaved", "folder_dirty", "conflict",
              "checks_failed", "blocked", "new"]
for column in ["prep", "backlog", "in_progress", "done", "odd"] {
 for link in ["", "dispatching", "live", "ended"] {
  for merge in merges {
   for bucket in ["", "waiting", "running"] {
    for tab in 0..<3 {
     for marker in 0..<5 {
      for worked: Bool? in [true, false, nil] {
       for due in [true, false] {
        let markers = marker > 0
        let c = card {
            $0.column = column; $0.linkState = link; $0.mergeState = merge
            $0.beingWorked = worked; $0.sessionId = link.isEmpty ? "" : "s"
            $0.reviewMergeOffered = markers && column == "done"
            $0.manualCheckDue = due
            $0.manualSteps = due ? "1. Look." : ""
            $0.decisionDue = marker == 2
            $0.noWorkDue = marker == 3
            $0.queueState = marker == 4 ? "queued" : ""
        }
        var f = CardStateFacts(); f.bucket = bucket
        let r = read(c, f)
        let stage = CardSections.stage(column: column, linkState: link,
                                       manualCheckDue: due, runActive: worked == true)
        stages.insert("\(stage)")
        var reach = CardSections.Reach()
        if markers {
            reach = CardSections.Reach(canRefine: column == "prep" && marker != 3,
                canStart: column == "backlog" && marker != 3,
                canReply: link == "live", canMarkChecked: due, canMarkDone: true,
                canReview: true, canReviewMerge: column == "done", canMerge: true,
                canFix: merge == "conflict", canAnswer: marker == 2)
        }
        var i = CardBarInputs()
        i.onPlanTab = tab == 2; i.onWorkTab = tab == 1
        i.canMessage = markers && link == "live"
        i.parkedAnswer = marker == 2
        i.markChecked = markers && due
        i.deleteOffered = marker == 3
        i.canTakeOut = marker == 4
        i.kind = r.kind; i.headline = r.headline; i.short = r.short
        i.nextAction = CardSections.nextAction(stage: stage, reach: reach)
        i.column = column; i.working = worked ?? false
        i.reviewMergeOffered = c.reviewMergeOffered
        let face = CardBarRule.face(i)
        faces += 1
        check(!face.words.isEmpty, "a bar without words: \(column) \(link) \(merge) \(bucket) \(tab) \(marker) \(due)")
        check(face.filled <= 1, "two filled buttons")
       }
      }
     }
    }
   }
  }
 }
}
check(faces == 5 * 4 * 10 * 3 * 3 * 5 * 3 * 2, "walked \(faces)")
check(stages == Set(CardSections.Stage.allCases.map { "\($0)" }), "stages \(stages)")

// Questions.
func face(_ change: (inout CardBarInputs) -> Void) -> CardBarFace {
    var i = CardBarInputs(); change(&i); return CardBarRule.face(i)
}
check(face { $0.question = .pickOne(1) } == .answers, "one answer")
check(face { $0.question = .pickOne(4) } == .answers, "four answers")
check(face { $0.question = .openAgent } == .openAgent, "five, parts or a permission")
check(face { $0.parkedAnswer = true } == .parked, "parked question")
check(face { $0.parkedAnswer = true; $0.parkedChoices = true } == .answers, "parked choices")
check(face { $0.opened = .failed; $0.held = true } == .write(.failed), "the box first")
check(face { $0.held = true; $0.refused = true } == .holding, "held before refused")
check(face { $0.refused = true; $0.mark = "QUEUED" } == .refused, "refused before queued")
check(face { $0.mark = "QUEUED"; $0.removing = true } == .waiting(words: "QUEUED", takeOut: false), "queued")
check(face { $0.removing = true } == .waiting(words: "Removing", takeOut: false), "removing")
check(face { $0.kind = .inLine; $0.headline = "Third in line"; $0.canTakeOut = true }
      == .waiting(words: "Third in line", takeOut: true), "in line")
check(face { $0.kind = .live; $0.short = "Live"; $0.headline = "Merged and live" }
      == .waiting(words: "Live", takeOut: false), "live")
check(face { $0.deleteOffered = true; $0.column = "prep" } == .verb(.remove, filled: true), "nothing to do")
check(face { $0.nextAction = .refine; $0.column = "prep" } == .verb(.refine, filled: true), "plan it")
check(face { $0.nextAction = .start; $0.column = "prep" } == .verb(.start, filled: false), "not the column's verb")
check(face { $0.nextAction = .done; $0.column = "in_progress" } == .verb(.done, filled: true), "done")

// Every verb is taken back, asks, or goes at once.
let asks: Set<CardVerb> = [.startUnplanned, .startChanged, .remove]
let now: Set<CardVerb> = [.reviewRun, .takeOut, .moveUp, .moveDown]
check(CardVerbWords.title(.mergeNext) == "Do next" && CardVerbWords.held(.mergeNext) == "The move"
      && CardVerbWords.confirm(.mergeNext) == .undo, "Do next is held")
for verb in CardVerb.allCases {
    let how = CardVerbWords.confirm(verb, working: false, sessionLive: true)
    check(how == (asks.contains(verb) ? .ask : now.contains(verb) ? .now : .undo), "confirm \(verb)")
    check(!CardVerbWords.title(verb).isEmpty, "title \(verb)")
    check((how == .undo) == !CardVerbWords.held(verb).isEmpty, "held words \(verb)")
}
check(CardVerbWords.confirm(.done, working: true, sessionLive: true) == .ask, "done while at work")
check(CardVerbWords.confirm(.done, working: nil, sessionLive: true) == .ask, "unknown is not stopped")
check(CardVerbWords.confirm(.done, working: nil, sessionLive: false) == .undo, "no session")

// Every section has a home; nothing the old five tabs showed is missing.
for stage in CardSections.Stage.allCases {
    for tab in CardSections.Tab.allCases {
        var list = CardSections.sections(in: tab, stage: stage)
        if tab == .summary { list += CardSections.summaryHead }
        for s in list { check(PhoneCardLayout.home(of: s, stage: stage) != nil, "no home: \(s) \(stage)") }
    }
    for s in CardSections.Section.allCases where s != .more {
        check(PhoneCardLayout.home(of: s, stage: stage) != nil, "no home: \(s)")
    }
}
check(PhoneCardLayout.Tab.allCases.map(\.rawValue) == ["Summary", "Work", "Plan"], "three tabs")
check(!PhoneCardLayout.showsTabs(.check, tab: .summary) && PhoneCardLayout.showsTabs(.check, tab: .plan), "tabs")

// The slider's words.
for (text, words) in [("0", "Later"), ("39", "Later"), ("40", "Soon"), ("69", "Soon"),
                      ("70", "Next"), ("89", "Next"), ("90", "Now"), ("100", "Now"), ("", "No opinion")] {
    check(HowSoonRule.words(text) == words, "how soon \(text)")
}
check(HowSoonRule.text(at: 43, current: "43") == "43", "a number nobody moved is kept")
check(HowSoonRule.text(at: 45, current: "43") == "43", "its own step is no move")
check(HowSoonRule.text(at: 52, current: "43") == "50", "fives")

// A check's steps.
let file = "# Check\n## Steps\n1. Open it\n2. Press Start\n\nWhy not automated: feel.\n"
check(CardCheckRule.steps(file).map(\.text) == ["Open it", "Press Start"], "steps \(CardCheckRule.steps(file))")
check(CardCheckRule.reason(file) == "Why not automated: feel.", "reason")
check(CardCheckRule.steps("Open it → press Start → see it").count == 3, "arrows")
check(CardCheckRule.steps("Look at the page.").map(\.text) == ["Look at the page."], "one row")

if failures.isEmpty { print("OK") } else { print(failures.joined(separator: "\n")) }
"""


def card_sections() -> str:
    text = (PHONE / "CardDetailView.swift").read_text(encoding="utf-8")
    start = text.index("enum CardSections {")
    end = text.index("/// The card timeline's shared rule.")
    return "import Foundation\n" + text[start:end]


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("swiftc") is None, reason="swiftc unavailable")
def test_the_rules_run(tmp_path):
    models = (PHONE / "Models.swift").read_text(encoding="utf-8")
    spot = models[models.index("struct MergeSpot:"):]
    (tmp_path / "Stubs.swift").write_text(
        STUBS + spot[:spot.index("\n}\n") + 3], encoding="utf-8")
    (tmp_path / "Sections.swift").write_text(card_sections(), encoding="utf-8")
    (tmp_path / "main.swift").write_text(MAIN, encoding="utf-8")
    binary = tmp_path / "rules"
    subprocess.run(
        ["swiftc", "-o", str(binary), str(tmp_path / "Stubs.swift"),
         str(tmp_path / "Sections.swift"), str(tmp_path / "main.swift"),
         *[str(PHONE / name) for name in RULES]],
        check=True, capture_output=True, text=True, timeout=300)
    out = subprocess.run([str(binary)], capture_output=True, text=True,
                         timeout=60).stdout.strip()
    assert out == "OK", out


def source(name: str) -> str:
    return (PHONE / name).read_text(encoding="utf-8")


def code(name: str) -> str:
    return "\n".join(line for line in source(name).splitlines()
                     if not line.strip().startswith("//"))


SCREEN = ["CardDetailView.swift", "CardDetailsPage.swift", "CardEditPage.swift"]


def test_the_bar_has_no_condition():
    screen = code("CardDetailView.swift")
    at = screen.index("bottom: {")
    block = screen[at:screen.index("})", at)]
    assert "LookActionBar(state: barState)" in block
    assert "if " not in block
    assert "barShown" not in screen


def test_one_way_to_confirm_and_no_five_tabs():
    for name in SCREEN:
        text = code(name)
        for word in ("armPair", "PhoneCardTab", "confirmationDialog",
                     "CardSections.tabs(", ".sheet("):
            assert word not in text, f"{name}: {word}"


def test_only_the_answer_box_posts_an_answer():
    for path in [*PHONE.glob("Card*.swift"), PHONE / "PhoneCardLayout.swift"]:
        assert not re.search(r"PhoneActions\.answerQuestion\b",
                             path.read_text(encoding="utf-8")), path.name


def test_new_files_use_the_new_look():
    for name in NEW_FILES:
        assert "Theme." not in code(name).replace("Theme.mono", ""), name


def test_a_held_press_is_synchronous_and_flushed_before_the_lock():
    client = source("Client.swift")
    start = client.index("func enqueueHeld(")
    body = client[start:client.index("\n    }\n", start)]
    assert "await" not in body and "authorize(" not in body
    assert "hasPass" in body
    app = source("BobPhoneApp.swift")
    at = app.index("if !lock.busy && !scannerUp && !consenting {")
    block = app[at:app.index("lock.lock()", at)]
    assert "LookPresses.shared.flush()" in block
    press = code("CardPress.swift")
    assert "authorize()" in press and "LookPresses" in press
    assert "VerdictHold" not in press


def test_the_new_files_are_in_the_project():
    project = (ROOT / "ios/BobPhone.xcodeproj/project.pbxproj").read_text("utf-8")
    for name in NEW_FILES + ["CardStateRuleTests.swift", "CardBarRuleTests.swift",
                             "PhoneCardLayoutTests.swift", "CardPicturesTests.swift"]:
        assert f"{name} in Sources" in project, name


def test_the_contract_is_written_down():
    text = (ROOT / "docs/phone-contract.md").read_text(encoding="utf-8")
    assert "A card shows its state first" in text
    assert "PhoneCardLayout" in (ROOT / "docs/context-panel.md").read_text("utf-8")


def _between(text: str, start: str, end: str) -> str:
    at = text.index(start)
    return text[at:text.index(end, at)]


def _phone(name: str) -> str:
    return (ROOT / "ios" / "BobPhone" / name).read_text()


def test_the_reader_approves_only_the_text_it_draws():
    bar = _between(_phone("PlanReaderView.swift"), "private func barState(", "private func press(")
    assert bar.index("PlanShown.matches(body: plan.body, planText: document.text)") \
        < bar.index("press(.approve")


def test_the_reader_says_a_refused_approval():
    reader = _phone("PlanReaderView.swift")
    assert "client.queueNote(for: card?.id" in reader
    assert "client.readQueueNote(for: id)" in reader
    assert "why.wrappedValue = approved.detail" in reader
    assert "why.wrappedValue = started.detail" in reader


def test_typed_words_are_cleared_when_the_question_changes():
    view = _phone("CardDetailView.swift")
    change = _between(view, ".onChange(of: answerSubject)", "\n        }")
    for line in ('ownWords = ""', "if opened == .answer { opened = nil }"):
        assert line in change
    # A parked answer's words go only when its own question changes.
    parked = _between(view, ".onChange(of: card.decisionQuestion)", "\n        }")
    assert 'decisionDraft = ""' in parked


def test_every_held_write_reads_its_answer():
    view = _phone("CardDetailView.swift")
    hold = _between(view, "private func hold(_ verb: CardVerb", "\n    }")
    assert "if !result.ok { held.note = result.detail }" in hold
    assert "-> PhoneActionResult" in hold


def test_an_answer_shows_its_session_mark_and_refusal():
    view = _phone("CardDetailView.swift")
    assert "if i.mark.isEmpty, let answer = answerMark" in view
    assert "answerRefused(queued)" in view
    assert "client.readQueueNote(for: sessionId)" in view


def test_the_first_sentence_follows_an_open_question():
    view = _phone("CardDetailView.swift")
    assert 'if sessionQuestion != nil { facts.bucket = "waiting" }' in view


def test_the_menu_and_the_bar_keep_their_verbs():
    view = _phone("CardDetailView.swift")
    assert "inputs.mark.isEmpty, !inputs.removing {" in view
    assert "if offersManualOutcome && !card.manualCheckDue {" in view
    assert "CardReadinessList(readiness: readiness)" in view
    for start, verb in (("private func performRemove()", "CardPress.undo"),
                        ("private func performDone()", "CardPress.undo"),
                        ("func move(to column: String)", "CardPress.undo"),
                        ("private func performStart(", "CardPress.flush")):
        assert verb in _between(view, start, "\n    }"), start


def test_a_move_that_asks_first_keeps_the_held_press():
    move = _between(_phone("CardDetailView.swift"), "func move(to column: String)", "\n    }")
    done = move.split('if column == "done" {')[1].split("let hasSession")[0]
    assert "ask = question(for: .done)" in done
    assert "CardPress.undo" not in done
    assert "CardPress.undo" not in move.split('if column == "prep"')[0]


def test_the_later_answer_wins_between_a_card_and_the_lists():
    view = _phone("CardDetailView.swift")
    assert "hold(.answer, answering: session)" in view
    assert "VerdictHold.answers.drop(prefix: PressID.answerPrefix(session: answering))" in view
    pick = _phone("AnswerBox.swift").split("static func pick(", 1)[1].split("\n    }\n", 1)[0]
    assert pick.index("VerdictHold.answers.holds(") < pick.index("sendHeld(")
    assert "Receipt.unresolved.contains($0.state)" in pick


def test_the_check_mark_saves_the_chosen_versions_of_a_conflict():
    assert "if let conflict { saveChosen(conflict) } else {" in _phone("CardDetailView.swift")
    chosen = _phone("CardEditPage.swift").split("func saveChosen(", 1)[1].split("\n    }\n", 1)[0]
    assert "saveCard(expecting: current.revision)" in chosen


def test_a_conflict_starts_unchanged_parts_on_the_macs_words():
    assert "retained.macPicked = CardSaveDefaults.macPicked(base: base, mine: mine)" \
        in _phone("CardEditPage.swift")


def test_the_edit_page_offers_no_verb():
    state = _between(_phone("CardDetailView.swift"), "var barState: LookBarState {", "\n    }\n")
    assert 'let menu = page == .edit ? [] : menuVerbs(' in state


def test_a_finished_scout_keeps_turn_into_a_card_beside_mark_as_read():
    menu = _between(_phone("CardDetailView.swift"), "func menuVerbs(", "\n    }\n")
    assert "if canPromote { add(.promote) }" in menu


def test_try_again_keeps_the_new_tab():
    retry = _between(_phone("CardDetailView.swift"), "private func retry(_ offer", "\n    }\n")
    assert "clearRefusal()" not in retry.split("} else {")[0]
    assert "clearRefusal()" in retry.split("} else {")[1]


def test_a_save_with_nothing_changed_leaves_no_draft():
    save = _between(_phone("CardEditPage.swift"), "if fields.isEmpty {", "return")
    assert "draftTouched = false" in save


def test_the_sender_asks_the_approval_before_its_start():
    flush = _between(_phone("Client.swift"), "func flushReceipts() async", "\n    }\n")
    assert flush.index("ReceiptLedger.approvalStop(for: receipt") < flush.index("receipts.markSending(")
