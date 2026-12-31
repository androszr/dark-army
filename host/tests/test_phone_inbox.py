"""Desktop/phone inbox classification parity, plus phone integration pins.

Executes the production Swift reducers under swiftc, built through the
shared ``tests/swift_build`` cache. A build ends one of three ways:

- Missing Swift is a failure on this macOS repository, not a skip.
- A compile that finishes with an error is a failure showing swiftc's stderr.
- A compile (or the wait on another worker's build of the same program)
  that runs out of ``COMPILE_TIMEOUT_S`` is a skip naming the seconds waited
  and the machine's load: a Mac that busy cannot judge this file, which is
  not a failure in it. A built binary that overruns ``RUN_TIMEOUT_S`` still
  fails — that is far likelier a hung reducer than load.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
PANEL_INBOX = ROOT / "panel" / "Sources" / "BobPanel" / "Inbox.swift"
PHONE_INBOX = PHONE / "Inbox.swift"
PANEL_REVIEW_RULES = ROOT / "panel" / "Sources" / "BobPanel" / "ReviewRules.swift"
PHONE_REVIEW_RULES = PHONE / "ReviewRules.swift"
PHONE_MODELS = PHONE / "Models.swift"
PHONE_COLLAB = PHONE / "Collaboration.swift"
PHONE_AREA_WIRE = PHONE / "AreaWire.swift"
#: `BoardCard.runFigures` is typed on the byte-pinned `RunFigures.Figures`,
#: so the models compile with that file beside them (Foundation only).
PHONE_RUN_FIGURES = PHONE / "RunFigures.swift"
PHONE_WORK_REPORT = PHONE / "WorkReport.swift"
NEEDS = PHONE / "NeedsYouView.swift"
APP = PHONE / "BobPhoneApp.swift"
ACTIONS = PHONE / "Actions.swift"
API = ROOT / "host" / "dark_army_daemon" / "api_server.py"

# Waits, measured 6 Dec 2026 on an 8-core Mac: both compiles together take
# ~5 s idle; at load ~200-340 the phone compile alone passed the old 90 s
# (17-19 ids red, a rerun on the same tree green). Each `swift_build.build`
# call may spend `COMPILE_TIMEOUT_S` waiting on the per-key lock and again on
# the compile, and the first test's setup holds both builds, so the file's
# ceiling covers four of those, the one `swiftc --version` probe
# (`swift_build.toolchain_identity`, `TOOLCHAIN_PROBE_S`), the most binary
# runs any one test makes, and a minute's margin — the suite's own 300 s
# (`host/pytest.ini`, thread method) would kill the xdist worker before the
# build could skip. `test_the_file_ceiling_covers_its_longest_test` holds it.
COMPILE_TIMEOUT_S = 300
RUN_TIMEOUT_S = 60
TOOLCHAIN_PROBE_S = 60
MODULE_TIMEOUT_S = 1620
pytestmark = pytest.mark.timeout(MODULE_TIMEOUT_S)

# Every subject the two reducers used to list, plus the three they no
# longer do — a ready plan, a closed card awaiting review and a burst alert —
# so the fixture proves both what is listed and what is not.
FIVE_KIND = {
    "rows": [
        {"sessionId": "p1", "nickname": "Perm", "project": "P", "kindHint": "permission"},
        {"sessionId": "q1", "nickname": "Ask", "project": "P", "question": "ok?"},
        {"sessionId": "w1", "nickname": "Wait", "project": "P"},
    ],
    "prompts": [
        {"sessionId": "p1", "requestId": "pr", "summary": "Bash: ls"},
    ],
    "cards": [
        {"id": "e1", "title": "Ended", "project": "P", "needsYou": True},
        {"id": "m1", "title": "Manual", "project": "P", "manualCheckDue": True,
         "manualSteps": "look"},
        {"id": "r1", "title": "Review", "project": "P", "closedBy": "cipher",
         "closeNote": "shipped"},
        {"id": "pl1", "title": "Plan", "project": "P", "column": "backlog",
         "planPath": "plans/x.md"},
    ],
    "alerts": [
        {"id": "b1", "ts": 5, "door": "lan", "doorWord": "Wi-Fi",
         "peer": "10.0.0.9", "count": 5, "windowSeconds": 600,
         "text": "5 refused attempts"},
    ],
}

CARD_PRECEDENCE = {
    "rows": [],
    "prompts": [],
    "cards": [
        {"id": "c1", "title": "Stack", "project": "P", "needsYou": True,
         "manualCheckDue": True, "closedBy": "cipher"},
    ],
}

READY_PLAN = {
    "rows": [],
    "prompts": [],
    "cards": [
        {"id": "pl", "title": "Plan", "project": "P", "column": "backlog",
         "planPath": "p.md", "refineSessionId": "old"},
    ],
}

#: The screenshot case (20 Sep 2026): one agent finished a card, flagged its
#: manual check and stopped — listed twice as STOPPED and LOOK AT, so the
#: header said "2 need you". A card and its bound session are one subject.
BOUND_AND_WAITING = {
    "rows": [
        {"sessionId": "d1", "nickname": "Vex", "project": "P"},
    ],
    "prompts": [],
    "cards": [
        {"id": "usd", "title": "USD/PLN tile", "project": "P", "sessionId": "d1",
         "manualCheckDue": True, "manualSteps": "1. Run it."},
    ],
}

LINKED = {
    "rows": [
        {"sessionId": "same", "nickname": "Agent", "project": "P",
         "kindHint": "permission"},
    ],
    "prompts": [
        {"sessionId": "same", "requestId": "pr", "summary": "Bash"},
    ],
    "cards": [
        {"id": "same", "title": "Linked", "project": "P", "manualCheckDue": True,
         "manualSteps": "check"},
        {"id": "other", "title": "Bound", "project": "P", "sessionId": "same",
         "manualCheckDue": True, "manualSteps": "too"},
    ],
}


#: Lead Agents asked to start two cards; one also has a hand-check, which
#: outranks the ask. The asked card is ANSWER, beside a real question.
START_ASKED = {
    "rows": [
        {"sessionId": "q1", "nickname": "Ask", "project": "P", "question": "ok?"},
    ],
    "prompts": [],
    "cards": [
        {"id": "a1", "title": "Asked", "project": "P", "startAskId": "k1"},
        {"id": "a2", "title": "Both", "project": "P", "startAskId": "k2",
         "manualCheckDue": True, "manualSteps": "look"},
        {"id": "a3", "title": "Quiet", "project": "P"},
    ],
}


#: A card parked on a one-way question (`dark_army_needs_decision`). `d1` is
#: a waiting row bound to a decision card that also needs a look (the
#: decision outranks it, and the row's own STOPPED entry folds into the
#: card); `c:dd2` is a second decision with no session; `m1` is a hand-check.
DECISION_PARKED = {
    "rows": [
        {"sessionId": "d1", "nickname": "Vex", "project": "P"},
    ],
    "prompts": [],
    "cards": [
        {"id": "dd1", "title": "Rework the store", "project": "P",
         "sessionId": "d1", "needsYou": True, "decisionDue": True,
         "decisionQuestion": "Keep the old column or drop it?"},
        {"id": "dd2", "title": "Second", "project": "P", "decisionDue": True,
         "decisionQuestion": "Which index?"},
        {"id": "m1", "title": "Manual", "project": "P", "manualCheckDue": True,
         "manualSteps": "look"},
        {"id": "ans", "title": "Answered", "project": "P",
         "decisionDue": False, "decisionQuestion": "old?"},
    ],
}


#: Dismissals of every shape the buzz gate subtracts (`live_activity.
#: shown_sessions`): a dismissed waiting row, a question dismissed on its
#: material and another on stale material, a prompt that no ack can hide, a
#: dismissed session kept by its card's surviving entry, and the same with
#: the card dismissed too.
def _dismissed_mix() -> dict:
    from dark_army_daemon.inbox_ack import fingerprint
    return {
        "rows": [
            {"sessionId": "w1", "nickname": "Wait", "project": "P"},
            {"sessionId": "q1", "nickname": "Ask", "project": "P", "question": "ok?"},
            {"sessionId": "q2", "nickname": "Again", "project": "P", "question": "new?"},
            {"sessionId": "p1", "nickname": "Perm", "project": "P",
             "kindHint": "permission"},
            {"sessionId": "b1", "nickname": "Kept", "project": "P"},
            {"sessionId": "b2", "nickname": "Gone", "project": "P"},
        ],
        "prompts": [{"sessionId": "p1", "requestId": "pr", "summary": "Bash: ls"}],
        "cards": [
            {"id": "c1", "title": "Kept card", "project": "P", "sessionId": "b1",
             "needsYou": True},
            {"id": "c2", "title": "Gone card", "project": "P", "sessionId": "b2",
             "needsYou": True},
        ],
        "acks": [
            {"key": "s:w1", "kind": "waiting", "fp": "waiting"},
            {"key": "s:q1", "kind": "question", "fp": fingerprint("question", "ok?")},
            {"key": "s:q2", "kind": "question", "fp": fingerprint("question", "old?")},
            {"key": "s:p1", "kind": "waiting", "fp": "waiting"},
            {"key": "s:b1", "kind": "waiting", "fp": "waiting"},
            {"key": "s:b2", "kind": "waiting", "fp": "waiting"},
            {"key": "c:c2", "kind": "ended_work", "fp": fingerprint("ended_work", "")},
        ],
    }


def _run(binary: Path, payload: dict) -> list[tuple[str, int, int]]:
    proc = subprocess.run(
        [str(binary)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT_S,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    lines = [ln for ln in proc.stdout.splitlines() if ln and not ln.startswith("COUNT")]
    out = []
    for ln in lines:
        key, wire, kind = ln.split("\t")
        out.append((key, int(wire), int(kind)))
    return out


def _count(binary: Path, payload: dict) -> int:
    proc = subprocess.run(
        [str(binary)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT_S,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    for ln in proc.stdout.splitlines():
        if ln.startswith("COUNT "):
            return int(ln.split()[1])
    raise AssertionError(proc.stdout)


DESKTOP_HARNESS = r'''
import Foundation

struct AgentQuestion {
    var header = ""
    var text = ""
    var id = ""
}
struct InboxAckRecord {
    var key = ""
    var kind = ""
    var fp = ""
}
struct AccessAlert {
    var id = ""
    var ts: Double = 0
    var door = ""
    var doorWord = ""
    var peer = ""
    var count = 0
    var windowSeconds = 0
    var text = ""
    var doorText: String { doorWord.isEmpty ? door : doorWord }
}
struct Agent {
    var nickname = ""
    var name = ""
    var sessionId = ""
    var project = ""
    var idleSeconds: Double = 0
    var quietSince: Double = 0
    var questionList: [AgentQuestion] = []
    var currentTool = ""
    var lastSummary = ""
    var waitingReason = ""
    var workReport: WorkReport.Parsed? = nil
    var id: String { sessionId }
}
// The two shapes `Inbox.items` reads for a work report's headline: the
// daemon's parsed report on a row, and the fleet an ended card's row is
// looked up in. The fixtures carry neither, so both stay empty here.
enum WorkReport { struct Parsed { var headline = "" } }
struct Agents {
    /// Sessions with a row in some bucket, for the row-less permission.
    var present: Set<String> = []
    var abandoned: [Agent] = []
    func row(session: String) -> (Agent, String)? {
        present.contains(session) ? (Agent(), "") : nil
    }
}
struct SectionRow {
    let agent: Agent
}
// The Review section's two shapes `Inbox.items` reads: the runs and, per
// run, the facts the Needs you entry is made of. The fixtures carry none.
struct ReviewRun: Decodable {
    var id = ""
    var project = ""
    var root = ""
    var state = ""
    var sessionId = ""
    var scopeLine = ""
    var startedAt: Double = 0
    var findingsAt: Double = 0
    var findings: [Int] = []
}
struct ReviewSection {
    var runs: [ReviewRun] = []
}
// A paused project's shape `Inbox.items(trips:)` reads. The fixtures carry
// none, so the list stays empty here.
struct MergeTrip: Decodable {
    var root = ""
    var project = ""
    var trippedAt: Double = 0
    var line = ""
    var material: String { "\(root):\(Int(trippedAt))" }
}
// A proposed Settings switch's shape `Inbox.items(proposals:)` reads. The
// fixtures carry none, so the list stays empty here.
struct SettingProposal: Decodable {
    var id = ""
    var setting = ""
    var sentence = ""
    var askedAt: Double = 0
}
struct PermissionPrompt {
    var sessionId = ""
    var requestId = ""
    var summary = ""
    var askedAt: Double = 0
}
struct BoardCard {
    var id = ""
    var title = ""
    var summary = ""
    var project = ""
    var needsYou = false
    var needsYouMark = ""
    var needsYouLine = ""
    var manualCheckDue = false
    var awaitsReview = false
    var planPath = ""
    var sessionId = ""
    var refineState = ""
    var column = "backlog"
    var manualSteps = ""
    var closeNote = ""
    var closedBy = ""
    var knownFinishedAt: Double? = nil
    var createdAt: Double = 0
    var doneAt: Double? = nil
    var startAskId = ""
    var startAskedAt: Double = 0
    var noWorkNote = ""
    var noWorkDue = false
    var decisionDue = false
    var decisionQuestion = ""
}
enum BoardColumn: String { case backlog }

func projectNameOrder(_ a: String, _ b: String) -> Bool {
    if a.isEmpty != b.isEmpty { return b.isEmpty }
    return a.localizedStandardCompare(b) == .orderedAscending
}

struct Fixture: Decodable {
    var rows: [Row] = []
    var prompts: [Prompt] = []
    var cards: [Card] = []
    var acks: [Ack] = []
    var alerts: [Alert] = []
    var runs: [ReviewRun] = []
    var trips: [MergeTrip] = []
    var proposals: [SettingProposal] = []
    var present: [String] = []
    struct Ack: Decodable {
        var key = ""
        var kind = ""
        var fp = ""
    }
    struct Alert: Decodable {
        var id = ""
        var ts: Double = 0
        var door = ""
        var doorWord = ""
        var peer = ""
        var count = 0
        var windowSeconds = 0
        var text = ""
    }
    enum CodingKeys: String, CodingKey { case rows, prompts, cards, acks, alerts
        case runs, trips, proposals, present }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        rows = (try? c.decode([Row].self, forKey: .rows)) ?? []
        prompts = (try? c.decode([Prompt].self, forKey: .prompts)) ?? []
        cards = (try? c.decode([Card].self, forKey: .cards)) ?? []
        acks = (try? c.decode([Ack].self, forKey: .acks)) ?? []
        alerts = (try? c.decode([Alert].self, forKey: .alerts)) ?? []
        runs = try c.decodeIfPresent([ReviewRun].self, forKey: .runs) ?? []
        trips = try c.decodeIfPresent([MergeTrip].self, forKey: .trips) ?? []
        proposals = try c.decodeIfPresent([SettingProposal].self, forKey: .proposals) ?? []
        present = try c.decodeIfPresent([String].self, forKey: .present) ?? []
    }
    struct Row: Decodable {
        var sessionId = ""
        var nickname = ""
        var project = ""
        var question: String? = nil
        var questionId: String? = nil
        var kindHint: String? = nil
        var waitingReason: String? = nil
        /// `waiting` | `notified` | `prompted` | `staff`; absent, the row is
        /// admitted, as the older fixtures say.
        var marks: [String]? = nil
    }
    struct Prompt: Decodable {
        var sessionId = ""
        var requestId = ""
        var summary = ""
        var askedAt: Double? = nil
    }
    struct Card: Decodable {
        var id = ""
        var title = ""
        var project = ""
        var needsYou = false
        var manualCheckDue = false
        var closedBy: String? = nil
        var closeNote = ""
        var column = "backlog"
        var planPath = ""
        var sessionId = ""
        var refineState = ""
        var refineSessionId = ""
        var manualSteps = ""
        var summary = ""
        var startAskId = ""
        var decisionDue = false
        var decisionQuestion = ""
        var needsYouMark = ""

        enum CodingKeys: String, CodingKey {
            case id, title, project, needsYou, manualCheckDue, closedBy
            case closeNote, column, planPath, sessionId, refineState
            case refineSessionId, manualSteps, summary, startAskId
            case decisionDue, decisionQuestion, needsYouMark
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = (try? c.decode(String.self, forKey: .id)) ?? ""
            title = (try? c.decode(String.self, forKey: .title)) ?? ""
            project = (try? c.decode(String.self, forKey: .project)) ?? ""
            needsYou = (try? c.decode(Bool.self, forKey: .needsYou)) ?? false
            manualCheckDue = (try? c.decode(Bool.self, forKey: .manualCheckDue)) ?? false
            closedBy = try? c.decode(String.self, forKey: .closedBy)
            closeNote = (try? c.decode(String.self, forKey: .closeNote)) ?? ""
            column = (try? c.decode(String.self, forKey: .column)) ?? "backlog"
            planPath = (try? c.decode(String.self, forKey: .planPath)) ?? ""
            sessionId = (try? c.decode(String.self, forKey: .sessionId)) ?? ""
            refineState = (try? c.decode(String.self, forKey: .refineState)) ?? ""
            refineSessionId = (try? c.decode(String.self, forKey: .refineSessionId)) ?? ""
            manualSteps = (try? c.decode(String.self, forKey: .manualSteps)) ?? ""
            summary = (try? c.decode(String.self, forKey: .summary)) ?? ""
            startAskId = (try? c.decode(String.self, forKey: .startAskId)) ?? ""
            decisionDue = (try? c.decode(Bool.self, forKey: .decisionDue)) ?? false
            decisionQuestion = (try? c.decode(String.self, forKey: .decisionQuestion)) ?? ""
            needsYouMark = (try? c.decode(String.self, forKey: .needsYouMark)) ?? ""
        }
    }
}

@main
enum Runner {
    static func main() throws {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        let fixture = try JSONDecoder().decode(Fixture.self, from: data)
        let rows: [SectionRow] = fixture.rows.compactMap { row in
            var agent = Agent()
            agent.sessionId = row.sessionId
            agent.nickname = row.nickname
            agent.project = row.project
            if let q = row.question, !q.isEmpty {
                agent.questionList = [AgentQuestion(header: "", text: q,
                                                    id: row.questionId ?? "")]
            }
            agent.waitingReason = row.waitingReason ?? ""
            if let marks = row.marks {
                let staff = marks.contains("staff")
                guard Inbox.admits(waiting: marks.contains("waiting"),
                                   notified: marks.contains("notified"),
                                   prompted: marks.contains("prompted"),
                                   asked: agent.asked, staff: staff)
                else { return nil }
                if staff { agent.project = "" }
            }
            return SectionRow(agent: agent)
        }
        let prompts: [PermissionPrompt] = fixture.prompts.map { p in
            var prompt = PermissionPrompt()
            prompt.sessionId = p.sessionId
            prompt.requestId = p.requestId
            prompt.summary = p.summary
            prompt.askedAt = p.askedAt ?? 0
            return prompt
        }
        let cards: [BoardCard] = fixture.cards.map { c in
            var card = BoardCard()
            card.id = c.id
            card.title = c.title
            card.project = c.project
            card.needsYou = c.needsYou
            card.needsYouMark = c.needsYouMark
            card.manualCheckDue = c.manualCheckDue
            card.awaitsReview = !(c.closedBy ?? "").isEmpty
            card.planPath = c.planPath
            card.sessionId = c.sessionId
            card.refineState = c.refineState
            card.column = c.column
            card.manualSteps = c.manualSteps
            card.closeNote = c.closeNote
            card.closedBy = c.closedBy ?? ""
            card.summary = c.summary
            card.startAskId = c.startAskId
            card.decisionDue = c.decisionDue
            card.decisionQuestion = c.decisionQuestion
            return card
        }
        let acks: [InboxAckRecord] = fixture.acks.map { a in
            InboxAckRecord(key: a.key, kind: a.kind, fp: a.fp)
        }
        // The alerts are decoded and then deliberately not handed over:
        // the inbox takes none, and the fixture proves it by listing one.
        _ = fixture.alerts
        let items = Inbox.items(rows: rows, prompts: prompts, cards: cards,
                                acks: acks,
                                fleet: Agents(present: Set(fixture.present)),
                                review: ReviewSection(runs: fixture.runs),
                                trips: fixture.trips,
                                proposals: fixture.proposals)
        for item in items {
            print("\(item.target.key)\t\(item.wire.rawValue)\t\(item.kind.rawValue)")
        }
        print("COUNT \(items.count)")
    }
}
'''

PHONE_HARNESS = r'''
import Foundation

@main
enum Runner {
    static func main() throws {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        let snap = try JSONDecoder().decode(Snapshot.self, from: data)
        let items = PhoneInbox.items(from: snap)
        for item in items {
            print("\(item.target.key)\t\(item.wire.rawValue)\t\(item.kind.rawValue)")
        }
        print("COUNT \(snap.needsYouCount)")
    }
}
'''


def _phone_snapshot(payload: dict) -> dict:
    waiting = []
    for row in payload.get("rows", []):
        agent = {
            "session_id": row["sessionId"],
            "nickname": row.get("nickname", ""),
            "project": row.get("project", ""),
        }
        if row.get("question"):
            agent["questions"] = [{"text": row["question"]}]
        waiting.append(agent)
    permissions = []
    for prompt in payload.get("prompts", []):
        permissions.append({
            "session_id": prompt["sessionId"],
            "request_id": prompt["requestId"],
            "tool_name": prompt.get("summary", ""),
            "description": "",
        })
    cards = []
    for card in payload.get("cards", []):
        row = {
            "id": card["id"],
            "title": card.get("title", ""),
            "project": card.get("project", ""),
            "needs_you": card.get("needsYou", False),
            "manual_check_due": card.get("manualCheckDue", False),
            "closed_by": card.get("closedBy", ""),
            "close_note": card.get("closeNote", ""),
            "column_name": card.get("column", "backlog"),
            "plan_path": card.get("planPath", ""),
            "session_id": card.get("sessionId", ""),
            "refine_state": card.get("refineState", ""),
            "manual_steps": card.get("manualSteps", ""),
            "summary": card.get("summary", ""),
            "start_ask_id": card.get("startAskId", ""),
            "decision_due": card.get("decisionDue", False),
            "decision_question": card.get("decisionQuestion", ""),
            "needs_you_mark": card.get("needsYouMark", ""),
        }
        cards.append(row)
    out = {
        "agents": {"waiting": waiting},
        "permissions": permissions,
        "board": {"cards": cards},
    }
    acks = payload.get("acks") or []
    if acks:
        out["inbox"] = {"available": True, "acks": acks}
    alerts = payload.get("alerts") or []
    if alerts:
        out["security"] = {"available": True, "alerts": [{
            "id": a["id"], "ts": a.get("ts", 0), "door": a.get("door", ""),
            "door_word": a.get("doorWord", ""),
            "peer": a.get("peer", ""), "count": a.get("count", 0),
            "window_seconds": a.get("windowSeconds", 0),
            "text": a.get("text", ""),
        } for a in alerts]}
    return out


def _build_binaries(folder: Path) -> tuple[Path, Path]:
    """Both reducers, through the shared cache: a missing swiftc or a red
    compile fails, a build out of `COMPILE_TIMEOUT_S` skips naming the load."""
    desktop_bin = swift_build.build(
        [PANEL_INBOX, PANEL_REVIEW_RULES], name="desktop-inbox",
        harness=DESKTOP_HARNESS, harness_name="desktop_main.swift",
        timeout=COMPILE_TIMEOUT_S, missing="fail", on_timeout="skip",
        into=folder)
    phone_bin = swift_build.build(
        [PHONE_MODELS, PHONE / "DeployGroup.swift", PHONE / "WorkRoad.swift", PHONE_AREA_WIRE, PHONE_COLLAB,
         PHONE_RUN_FIGURES, PHONE_WORK_REPORT, PHONE_INBOX, PHONE_REVIEW_RULES,
         PHONE / "FlagRules.swift", PHONE / "AccountsModels.swift"],
        name="phone-inbox", harness=PHONE_HARNESS,
        harness_name="phone_main.swift", timeout=COMPILE_TIMEOUT_S,
        missing="fail", on_timeout="skip", into=folder)
    return desktop_bin, phone_bin


@pytest.fixture(scope="module")
def binaries(tmp_path_factory):
    # Module scope: a skip raised here is cached, so every dependant reports
    # the same skip after one wait, not one wait each.
    return _build_binaries(tmp_path_factory.mktemp("phone-inbox"))


@pytest.mark.parametrize("name,payload", [
    ("five-kind", FIVE_KIND),
    ("card-precedence", CARD_PRECEDENCE),
    ("ready-plan", READY_PLAN),
    ("linked-subject", LINKED),
    ("start-asked", START_ASKED),
    ("bound-and-waiting", BOUND_AND_WAITING),
    ("decision-parked", DECISION_PARKED),
])
def test_desktop_and_phone_reducers_agree(binaries, name, payload):
    desktop_bin, phone_bin = binaries
    desktop = _run(desktop_bin, payload)
    phone = _run(phone_bin, _phone_snapshot(payload))
    assert desktop == phone, (name, desktop, phone)
    assert _count(desktop_bin, payload) == _count(phone_bin, _phone_snapshot(payload))


def _desktop_payload(picture: dict) -> dict:
    """One picture of the shared table, in the desktop harness's words."""
    agents = picture["agents"]
    prompted = {p["session_id"] for p in picture["permissions"]}
    notified = {n["session_id"] for n in picture["notifications"]}
    mission = picture["mission"]
    staff = {mission["session_id"], *(t["session_id"] for t in mission["tabs"])}
    rows = []
    for bucket in ("running", "waiting", "sleeping"):
        for row in agents[bucket]:
            sid = row["session_id"]
            asked = (row.get("questions") or [{}])[0]
            rows.append({
                "sessionId": sid, "nickname": row["nickname"],
                "project": row["project"], "question": asked.get("text"),
                "questionId": asked.get("id"),
                "waitingReason": row.get("waiting_reason"),
                "marks": [mark for mark, on in (
                    ("waiting", bucket == "waiting"),
                    ("notified", sid in notified),
                    ("prompted", sid in prompted),
                    ("staff", sid in staff
                     or row.get("origin_by") == "mission")) if on]})

    def camel(record: dict) -> dict:
        return {re.sub(r"_(\w)", lambda m: m.group(1).upper(), key): value
                for key, value in record.items()}

    return {
        "rows": rows,
        "present": [r["session_id"] for b in agents.values() for r in b],
        "prompts": [{"sessionId": p["session_id"], "requestId": p["request_id"],
                     "summary": p["tool_name"],
                     "askedAt": p.get("asked_at", 0)} for p in picture["permissions"]],
        "cards": [{**camel(c), "column": c["column_name"]}
                  for c in picture["board"]["cards"]],
        "acks": picture["inbox"]["acks"],
        "runs": [camel(r) for r in picture["review"]["runs"]],
        "trips": [camel(t) for t in picture["board"]["merge_trips"]],
        "proposals": [camel(p) for p in picture["setting_asks"]["proposals"]],
    }


def test_the_daemon_the_mac_and_the_phone_agree_on_the_shared_table(binaries):
    """`needs_you_cases.json`: the daemon's side is `test_needs_you.py`. The
    phone lists all but what only the Mac can show, and counts that too."""
    desktop_bin, phone_bin = binaries
    cases = json.loads((ROOT / "host/tests/fixtures/needs_you_cases.json")
                       .read_text(encoding="utf-8"))
    for case in cases:
        want, picture = case["expected"], case["picture"]
        desktop = [row[0] for row in _run(desktop_bin, _desktop_payload(picture))]
        assert desktop == want["keys"], case["name"]
        section = {"available": True, "count": want["count"],
                   "mac_only": want["mac_only"], "projects": want["projects"]}
        shown = {k: v for k, v in picture.items() if k != "setting_asks"}
        phone = [row[0] for row in _run(phone_bin, shown)]
        assert phone == [k for k in want["keys"] if not k.startswith("g:")], case["name"]
        assert len(phone) == want["count"] - want["mac_only"], case["name"]
        assert _count(phone_bin, {**shown, "needs_you": section}) == want["count"]


def test_admission_is_one_rule_in_both_apps():
    def rule(path):
        text = path.read_text()
        return [text[text.index(head):text.index(end, text.index(head))]
                for head, end in (("    static func admits(", "\n    }\n"),
                                  ("extension Agent {", "\n}\n"))]
    assert rule(PANEL_INBOX) == rule(PHONE_INBOX)


def test_five_wire_kinds_fold_into_three(binaries):
    """Five wire names, three kinds — `(key, wire, kind)` per row, ranked by
    kind then wire. The closed card, the ready plan and the burst alert are
    not listed by either reducer, and every listed row counts."""
    desktop_bin, phone_bin = binaries
    rows = _run(phone_bin, _phone_snapshot(FIVE_KIND))
    assert rows == [
        ("s:p1", 0, 0), ("s:q1", 1, 0),
        ("c:e1", 2, 1), ("c:m1", 3, 1),
        ("s:w1", 4, 2),
    ]
    assert _run(desktop_bin, FIVE_KIND) == rows
    assert _count(phone_bin, _phone_snapshot(FIVE_KIND)) == 5
    assert _count(desktop_bin, FIVE_KIND) == 5


def test_a_stated_security_section_still_lists_no_alert(binaries):
    """A burst alert is the access log's, whichever way the section reads."""
    _, phone_bin = binaries
    snap = _phone_snapshot({"rows": [], "prompts": [], "cards": []})
    snap["security"] = {"available": True, "alerts": [{"id": "b1", "text": "x"}]}
    assert _run(phone_bin, snap) == []


def test_a_card_and_its_bound_session_are_one_subject(binaries):
    """`c:other` is bound to session `same`, whose permission ask outranks
    the card's check, so the card's entry is dropped: two subjects, not
    three. A card with no session (`c:same` shares only the *id*) stays."""
    desktop_bin, phone_bin = binaries
    rows = _run(phone_bin, _phone_snapshot(LINKED))
    assert {row[0] for row in rows} == {"s:same", "c:same"}
    assert _count(phone_bin, _phone_snapshot(LINKED)) == 2
    assert _run(desktop_bin, LINKED) == rows


def test_a_waiting_session_and_its_flagged_card_count_once(binaries):
    """The card's check wins over the plain wait, on both reducers."""
    desktop_bin, phone_bin = binaries
    for rows in (_run(phone_bin, _phone_snapshot(BOUND_AND_WAITING)),
                 _run(desktop_bin, BOUND_AND_WAITING)):
        assert [row[0] for row in rows] == ["c:usd"]
    assert _count(phone_bin, _phone_snapshot(BOUND_AND_WAITING)) == 1


def test_phone_duplicate_normalization_is_separate(binaries):
    _, phone_bin = binaries
    payload = {
        "rows": [
            {"sessionId": "dup", "nickname": "Run", "project": "P",
             "kindHint": "permission"},
            {"sessionId": "dup", "nickname": "Wait", "project": "P"},
        ],
        "prompts": [
            {"sessionId": "dup", "requestId": "a", "summary": "Read"},
            {"sessionId": "dup", "requestId": "b", "summary": "Write"},
        ],
        "cards": [],
    }
    rows = _run(phone_bin, _phone_snapshot(payload))
    assert rows == [("s:dup", 0, 0), ("s:dup", 0, 0)]


def test_one_projected_list_and_shared_count_consumers():
    needs = NEEDS.read_text()
    assert "ForEach(items)" in needs
    assert "CARDS WITHOUT A SESSION" not in needs
    assert "let items = client.decisionItems.filter" in needs
    app = APP.read_text()
    assert ".badge(client.needsYouCount)" in app
    top_bar = APP.with_name("PhoneTopBar.swift").read_text()
    assert "needsYou: client.needsYouCount" in top_bar
    models = PHONE_MODELS.read_text()
    assert "needsYou.available ? needsYou.count : decisionItems.count" in models
    assert "agents.waiting.count + board.needsYouCards.count" not in models


def test_matching_ack_is_omitted_from_both_reducers(binaries):
    from dark_army_daemon.inbox_ack import fingerprint, question_material
    desktop_bin, phone_bin = binaries
    material = question_material([{"id": "", "text": "ok?"}])
    fp = fingerprint("question", material)
    payload = {
        "rows": [{"sessionId": "q1", "nickname": "Ask", "project": "P",
                  "question": "ok?"}],
        "prompts": [],
        "cards": [],
        "acks": [{"key": "s:q1", "kind": "question", "fp": fp}],
    }
    assert _run(desktop_bin, payload) == []
    assert _run(phone_bin, _phone_snapshot(payload)) == []
    assert _count(desktop_bin, payload) == 0
    assert _count(phone_bin, _phone_snapshot(payload)) == 0


def test_mismatched_fingerprint_stays_on_both_reducers(binaries):
    desktop_bin, phone_bin = binaries
    payload = {
        "rows": [{"sessionId": "q1", "nickname": "Ask", "project": "P",
                  "question": "ok?"}],
        "prompts": [],
        "cards": [],
        "acks": [{"key": "s:q1", "kind": "question", "fp": "question:deadbeef"}],
    }
    desktop = _run(desktop_bin, payload)
    phone = _run(phone_bin, _phone_snapshot(payload))
    assert desktop == phone
    assert desktop[0][0] == "s:q1"


def test_permission_stays_when_an_ack_for_that_key_exists(binaries):
    desktop_bin, phone_bin = binaries
    payload = {
        "rows": [{"sessionId": "p1", "nickname": "Perm", "project": "P",
                  "kindHint": "permission"}],
        "prompts": [{"sessionId": "p1", "requestId": "pr", "summary": "Bash: ls"}],
        "cards": [],
        "acks": [{"key": "s:p1", "kind": "waiting", "fp": "waiting"}],
    }
    desktop = _run(desktop_bin, payload)
    phone = _run(phone_bin, _phone_snapshot(payload))
    assert desktop == phone
    assert desktop[0][1] == 0  # permission rank


def test_an_ended_card_can_be_dismissed_on_both_reducers(binaries):
    """Dismiss is one verb: a card whose assistant has gone hides like any
    other entry, and an ack for a retired kind changes nothing."""
    from dark_army_daemon.inbox_ack import fingerprint
    desktop_bin, phone_bin = binaries
    ended = {
        "rows": [],
        "prompts": [],
        "cards": [{"id": "e1", "title": "Ended", "project": "P", "needsYou": True}],
        "acks": [{"key": "c:e1", "kind": "ended_work",
                  "fp": fingerprint("ended_work", "")}],
    }
    bare = {k: v for k, v in ended.items() if k != "acks"}
    assert _count(desktop_bin, bare) == 1
    assert _count(desktop_bin, ended) == 0
    assert _count(phone_bin, _phone_snapshot(ended)) == 0
    plan = {
        "rows": [],
        "prompts": [],
        "cards": [{"id": "pl1", "title": "Plan", "project": "P",
                   "column": "backlog", "planPath": "plans/x.md"}],
        "acks": [{"key": "c:pl1", "kind": "plan_ready",
                  "fp": fingerprint("plan_ready", "plans/x.md")}],
    }
    assert _run(desktop_bin, plan) == []
    assert _run(phone_bin, _phone_snapshot(plan)) == []


@pytest.mark.parametrize("mark", ["", "s1:1000", "no_work:0123456789abcdef"])
def test_the_daemons_mark_hides_the_same_entry_on_both(binaries, mark):
    """The daemon, the Mac and the phone hash one published mark; an empty one
    (an older Mac) is the one mark every stop used to wear."""
    from dark_army_daemon.inbox_ack import (LEGACY_ENDED_FP,
                                            card_kind_and_fp)
    desktop_bin, phone_bin = binaries
    kind, fp = card_kind_and_fp({"needs_you": True, "needs_you_mark": mark})
    assert (fp == LEGACY_ENDED_FP) == (mark == "")
    card = {"id": "e1", "title": "Ended", "project": "P", "needsYou": True,
            "needsYouMark": mark}
    base = {"rows": [], "prompts": [], "cards": [card]}
    hidden = dict(base, acks=[{"key": "c:e1", "kind": kind, "fp": fp}])
    other = dict(base, acks=[{"key": "c:e1", "kind": kind,
                              "fp": fp + "0"}])
    for payload, expected in ((hidden, 0), (other, 1)):
        assert len(_run(desktop_bin, payload)) == expected
        assert len(_run(phone_bin, _phone_snapshot(payload))) == expected


def test_inbox_ack_is_a_chosen_phone_verb_and_swipe_exists():
    actions = ACTIONS.read_text()
    needs = NEEDS.read_text()
    assert 'static let inboxAck = "inbox_ack"' in actions
    lan = API.read_text().split("LAN_ACTIONS = (", 1)[1].split("REMOTE_ACTIONS = (", 1)[0]
    assert '"inbox_ack"' in lan
    remote = API.read_text().split("REMOTE_ACTIONS = (", 1)[1].split("_LAN_BOARD", 1)[0]
    assert '"inbox_ack"' in remote
    assert "swipeActions(edge: .trailing" in needs
    assert "allowsFullSwipe: false" in needs
    mod = needs.split("private struct InboxSwipeModifier", 1)[1]
    # The one swipe is gated on the reducer's own `dismissable`, which is
    # false for a permission ask alone.
    assert "PhoneInboxAck.showsDismiss(wire: item.wire," in needs
    assert "if dismissable {" in mod
    actions_src = ACTIONS.read_text()
    assert "available && wire.dismissable" in actions_src
    assert mod.count("swipeActions") == 1
    # The word is the shared list's (`Verbs.swift`) since 25 Sep 2026.
    assert 'Label(Verbs.dismiss.label' in mod
    assert "Delete" not in mod
    assert "UserDefaults" not in (PHONE / "Inbox.swift").read_text()
    assert "UserDefaults" not in needs


def test_sheets_and_action_boundary():
    """The list routes, and answers its asks through `AskPress`: no answer
    box, no board verb and no delete on the list. Those live on the screen a
    row opens."""
    needs = NEEDS.read_text()
    press = (PHONE / "AskPress.swift").read_text()
    cards = (PHONE / "AskCards.swift").read_text()
    assert "PhoneInboxRoute.open" in needs
    assert "sheets.show(.catchUp())" not in needs
    assert "catchUpOpen.wrappedValue = true" in (PHONE / "FleetView.swift").read_text()
    for text in (needs, press, cards):
        assert "AnswerBox(" not in text
        assert "PhoneProcessRow" not in text
        assert "PhoneBoardCard" not in text
        for verb in ("boardUpdate", "boardReset", "boardDelete",
                     "boardManualClear", "boardReview"):
            assert verb not in text, verb
        # `dismissFinished` is the finished row's own verb and is filtered
        # out of Needs you's list.
        assert not re.search(r"PhoneActions\.dismiss\b", text)
    assert press.count("PhoneActions.inboxAck") == 2
    inbox = PHONE_INBOX.read_text()
    assert 'linkState == "ended"' not in inbox
    assert "manualSteps.isEmpty" not in inbox
    assert "func spokenLabel(" in inbox
    assert "PhoneInbox.spokenLabel(for: item" in cards
    actions = ACTIONS.read_text()
    lan = API.read_text().split("LAN_ACTIONS = (", 1)[1].split(")", 1)[0]
    for verb in ("board_manual_clear", "board_review"):
        assert f'"{verb}"' in actions
        assert f'"{verb}"' in lan
        assert verb not in needs
        assert verb not in inbox
    # Reading a result on the phone never accepts it: the outcome verbs
    # (3 Dec 2026) live on the card screen's outcome block alone, never on a
    # Needs you row or in the inbox rules.
    for verb in ("board_accept_outcome", "board_request_revision"):
        assert verb not in needs
        assert verb not in inbox


def test_a_start_ask_is_an_answer_entry_and_a_hand_check_outranks_it(binaries):
    """Both reducers agree above; this says what they agree on. The asked
    card is listed once, as ANSWER (kind 0) with wire `startAsked` (5); the
    card that also has a hand-check is listed as its hand-check; a card with
    no ask is not listed."""
    desktop_bin, phone_bin = binaries
    rows = _run(phone_bin, _phone_snapshot(START_ASKED))
    assert rows == _run(desktop_bin, START_ASKED)
    assert ("c:a1", 5, 0) in rows
    assert ("c:a2", 3, 1) in rows
    assert not any(key == "c:a3" for key, _, _ in rows)


def test_a_parked_decision_is_the_last_wire_and_an_answer(binaries):
    """Both reducers list the parked card as ANSWER (kind 0) with the last
    wire raw value, 9 — appended after the Mac's `settingProposed` (8, which
    the phone skips), so every earlier raw value and stored id is unchanged. It outranks the card's own ended-run entry,
    and the bound row's STOPPED entry folds into it. A card whose decision
    is answered is not listed."""
    desktop_bin, phone_bin = binaries
    rows = _run(phone_bin, _phone_snapshot(DECISION_PARKED))
    assert rows == _run(desktop_bin, DECISION_PARKED)
    assert ("c:dd1", 9, 0) in rows
    assert ("c:dd2", 9, 0) in rows
    assert ("c:m1", 3, 1) in rows
    assert not any(key in ("s:d1", "c:ans") for key, _, _ in rows)


def test_a_decision_ack_hides_it_on_both_and_a_stale_one_does_not(binaries):
    from dark_army_daemon.inbox_ack import fingerprint
    desktop_bin, phone_bin = binaries
    right = fingerprint("decision", "Keep the old column or drop it?")
    hidden = dict(DECISION_PARKED, acks=[
        {"key": "c:dd1", "kind": "decision", "fp": right}])
    stale = dict(DECISION_PARKED, acks=[
        {"key": "c:dd1", "kind": "decision",
         "fp": fingerprint("decision", "an older question")}])
    for binary, wrap in ((desktop_bin, lambda p: p),
                         (phone_bin, _phone_snapshot)):
        assert not any(k == "c:dd1" for k, _, _ in _run(binary, wrap(hidden)))
        assert ("c:dd1", 9, 0) in _run(binary, wrap(stale))


@pytest.mark.parametrize("name", ["five-kind", "bound-and-waiting", "dismissed-mix", "decision-parked"])
def test_the_buzz_gates_dismissed_reading_is_the_phones_list(binaries, name):
    """The byte-level seam for the buzz gate: the phone's own
    `PhoneInbox.items(from:)` under swiftc, and `live_activity.
    shown_sessions` on the same dicts, name the same sessions — every
    surviving session entry, plus the session of every surviving card entry
    that `listed_sessions` admits (a card never admits a session alone)."""
    from dark_army_daemon import live_activity
    payload = {"five-kind": FIVE_KIND, "bound-and-waiting": BOUND_AND_WAITING,
               "dismissed-mix": _dismissed_mix(),
               "decision-parked": DECISION_PARKED}[name]
    _, phone_bin = binaries
    snapshot = _phone_snapshot(payload)
    items = _run(phone_bin, snapshot)
    prompts = {p["session_id"]: p for p in snapshot["permissions"]}
    cards = snapshot["board"]["cards"]
    listed = live_activity.listed_sessions(snapshot["agents"], prompts, notified=[])
    card_session = {card["id"]: card["session_id"] for card in cards}
    by_session = {key[2:] for key, _, _ in items if key.startswith("s:")}
    by_card = {card_session.get(key[2:], "") for key, _, _ in items
               if key.startswith("c:")}
    expected = by_session | (by_card & listed)
    shown = live_activity.shown_sessions(
        snapshot["agents"], prompts, notified=[], cards=cards,
        acks=snapshot.get("inbox", {}).get("acks"))
    assert shown == expected
    if name == "dismissed-mix":
        assert shown == {"q2", "p1", "b1"}


# -- The build's three outcomes, proved without a compiler ------------------
#
# None of these takes `binaries`, so they run when it skips. `subprocess.run`
# is stubbed, so nothing is spawned; `slow_tier.note` (the shared builder's
# "this test compiled Swift" charge) is silenced because no Swift is
# compiled here, and the real compiles stay charged to `binaries`.


def _recorded_builds(monkeypatch, folder: Path) -> list[tuple[tuple, dict]]:
    """The arguments `_build_binaries` hands `swift_build.build`, recorded
    with the builder stubbed out; the real builder is restored after."""
    real = swift_build.build
    calls: list[tuple[tuple, dict]] = []

    def record(*args, **kwargs):
        calls.append((args, kwargs))
        return folder / kwargs["name"]

    monkeypatch.setattr(swift_build, "build", record)
    _build_binaries(folder)
    monkeypatch.setattr(swift_build, "build", real)
    return calls


def _hermetic_builder(monkeypatch, run) -> None:
    monkeypatch.setattr(swift_build.slow_tier, "note", lambda reason: None)
    monkeypatch.setattr(swift_build, "toolchain_identity", lambda: "stub-swiftc 0")
    monkeypatch.setattr(swift_build.subprocess, "run", run)


def _phone_build(monkeypatch, tmp_path) -> tuple[tuple, dict]:
    calls = _recorded_builds(monkeypatch, tmp_path / "into")
    (args, kwargs), = [c for c in calls if c[1]["name"] == "phone-inbox"]
    return args, {**kwargs, "cache": tmp_path / "cache", "into": tmp_path / "into"}


def test_both_builds_wait_long_and_skip_only_on_time(monkeypatch, tmp_path):
    calls = _recorded_builds(monkeypatch, tmp_path)
    assert [kw["name"] for _, kw in calls] == ["desktop-inbox", "phone-inbox"]
    for _, kwargs in calls:
        assert kwargs["timeout"] == COMPILE_TIMEOUT_S
        assert kwargs["on_timeout"] == "skip"
        assert kwargs["missing"] == "fail"


def test_a_compile_out_of_time_is_a_skip_naming_the_load(monkeypatch, tmp_path):
    waited: list[float] = []

    def out_of_time(argv, **kwargs):
        waited.append(kwargs["timeout"])
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    _hermetic_builder(monkeypatch, out_of_time)
    monkeypatch.setattr(os, "getloadavg", lambda: (340.0, 300.0, 200.0))
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    args, kwargs = _phone_build(monkeypatch, tmp_path)
    with pytest.raises(pytest.skip.Exception) as caught:
        swift_build.build(*args, **kwargs)
    assert waited == [COMPILE_TIMEOUT_S]
    message = str(caught.value)
    assert f"{COMPILE_TIMEOUT_S} s" in message
    assert "load 340.0 on 8 cores" in message
    assert "phone-inbox" in message


def test_a_compile_that_errors_still_fails_with_its_stderr(monkeypatch, tmp_path):
    stderr = "error: cannot find 'Nope' in scope"
    _hermetic_builder(
        monkeypatch,
        lambda argv, **kwargs: subprocess.CompletedProcess(argv, 1, "", stderr))
    args, kwargs = _phone_build(monkeypatch, tmp_path)
    with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as caught:
        swift_build.build(*args, **kwargs)
    assert isinstance(caught.value, pytest.fail.Exception), caught.value
    assert stderr in str(caught.value)


def test_missing_swiftc_still_fails(monkeypatch, tmp_path):
    def never(argv, **kwargs):
        raise AssertionError("nothing may run without a compiler")

    _hermetic_builder(monkeypatch, never)
    monkeypatch.setattr(swift_build, "toolchain_identity", lambda: None)
    args, kwargs = _phone_build(monkeypatch, tmp_path)
    with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as caught:
        swift_build.build(*args, **kwargs)
    assert isinstance(caught.value, pytest.fail.Exception), caught.value
    assert "swiftc is required" in str(caught.value)


def test_the_file_ceiling_covers_its_longest_test():
    """The first test's setup holds both builds, each a lock wait plus a
    compile, plus the toolchain probe; the longest test adds its binary runs.
    All of it must fit under this file's ceiling, and the ceiling may only
    widen the suite's, never narrow it. Call sites are counted statically:
    a `_run`/`_count` added inside an iterating loop must be added by hand."""
    tree = ast.parse(Path(__file__).read_text())
    runs = max(
        sum(1 for node in ast.walk(fn)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in {"_run", "_count"})
        for fn in tree.body
        if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test_"))
    assert runs >= 1
    worst = 4 * COMPILE_TIMEOUT_S + TOOLCHAIN_PROBE_S + runs * RUN_TIMEOUT_S
    assert worst < MODULE_TIMEOUT_S, (worst, MODULE_TIMEOUT_S)

    probe = ast.parse(Path(swift_build.__file__).read_text())
    identity, = [fn for fn in probe.body if isinstance(fn, ast.FunctionDef)
                 and fn.name == "toolchain_identity"]
    probe_waits = [kw.value.value for node in ast.walk(identity)
                   if isinstance(node, ast.Call)
                   for kw in node.keywords if kw.arg == "timeout"]
    assert probe_waits == [TOOLCHAIN_PROBE_S]

    assert pytestmark.name == "timeout"
    assert pytestmark.args == (MODULE_TIMEOUT_S,)
    ini = (ROOT / "host" / "pytest.ini").read_text()
    suite = re.search(r"^timeout = (\d+)$", ini, re.MULTILINE)
    assert suite is not None
    assert MODULE_TIMEOUT_S > int(suite.group(1))
