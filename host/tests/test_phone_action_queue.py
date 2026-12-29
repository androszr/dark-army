# host/tests/test_phone_action_queue.py
"""The phone's ordered action queue, pinned from here.

A press on the phone is **queued, not awaited** (`docs/phone-contract.md`,
*A press is queued, not awaited*): the receipt is the queue entry, one sender
takes them in creation order with a scope waiting for its own earlier press,
and the controls stay usable. The arithmetic is four pure functions on
`ReceiptLedger` — `nextSendable`, `duplicate`, `mark`, `queueRows` — and the
ledger's own verbs (`retry`, `read`, `releaseHolds`, `refuse`), run here under
`swiftc` against the production `Receipts.swift`, the shape of
`test_phone_inbox.py`'s `PHONE_HARNESS`: the payload's `script` drives a real
ledger and the test reads the rows back (`_ledger`). Only the wiring that has
no seam — which views send through `enqueue`, what no longer dims — is a text
pin on a view or on `Client.swift`, and those pin a rule's presence, never an
exact line or a count. The same cases exist as XCTest in
`ios/BobPhoneTests/OfflineCacheTests.swift`.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import time

import pytest

from tests import swift_build

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"

#: `Receipts.swift` plus what it reaches: the models (and the two run
#: figures/health files `BoardCard` now carries), the wire helpers, the
#: verbs and the reducer `Models.swift` names. `PhoneClient` and
#: `OutboxStore` are stubbed in the harness — the two constants
#: `Receipts.swift` reads off them are values, not behaviour.
SOURCES = [
    "Receipts.swift", "Models.swift", "DeployGroup.swift", "WorkRoad.swift", "AreaWire.swift", "Collaboration.swift",
    "Actions.swift", "Inbox.swift", "RunFigures.swift", "RunHealth.swift",
    "HostAddress.swift", "WorkReport.swift", "ReviewRules.swift", "Haptics.swift",
    "FlagRules.swift",  # `Snapshot.flags`'s section type
    "AccountsModels.swift",  # `Snapshot.accounts`'s section type
]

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

struct Row: Decodable {
    var id = ""
    var action = ""
    var scope = ""
    var state = "queued"
    var createdAt = 0.0
    var heldUntil = 0.0
    var attempts = 0
    var pairingToken = ""
    var lastError = ""
    var fields: [String: String] = [:]
    var acceptedAt = 0.0
    /// "replyHold" builds `.replyHold(sessionId: scope, questionId: "q1")`;
    /// anything else is `.none`.
    var effect = ""
    enum CodingKeys: String, CodingKey {
        case id, action, scope, state, createdAt, heldUntil, attempts
        case pairingToken, lastError, fields, acceptedAt, effect
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? ""
        action = try c.decodeIfPresent(String.self, forKey: .action) ?? ""
        scope = try c.decodeIfPresent(String.self, forKey: .scope) ?? ""
        state = try c.decodeIfPresent(String.self, forKey: .state) ?? "queued"
        createdAt = try c.decodeIfPresent(Double.self, forKey: .createdAt) ?? 0
        heldUntil = try c.decodeIfPresent(Double.self, forKey: .heldUntil) ?? 0
        attempts = try c.decodeIfPresent(Int.self, forKey: .attempts) ?? 0
        pairingToken = try c.decodeIfPresent(String.self, forKey: .pairingToken) ?? ""
        lastError = try c.decodeIfPresent(String.self, forKey: .lastError) ?? ""
        fields = try c.decodeIfPresent([String: String].self, forKey: .fields) ?? [:]
        acceptedAt = try c.decodeIfPresent(Double.self, forKey: .acceptedAt) ?? 0
        effect = try c.decodeIfPresent(String.self, forKey: .effect) ?? ""
    }
}
/// A `landed` / `evidenceBeforeSending` probe: an effect by name over a
/// snapshot the payload carries as raw JSON (tolerantly decoded, as the
/// phone decodes it).
struct Probe: Decodable {
    var effect = ""
    var id = ""
    var extra = ""
    enum CodingKeys: String, CodingKey { case effect, id, extra }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        effect = try c.decodeIfPresent(String.self, forKey: .effect) ?? ""
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? ""
        extra = try c.decodeIfPresent(String.self, forKey: .extra) ?? ""
    }
    var built: ReceiptEffect {
        switch effect {
        case "rowGone": return .rowGone(sessionId: id)
        case "rowGoneAnywhere": return .rowGoneAnywhere(sessionId: id)
        case "questionGone": return .questionGone(sessionId: id, questionId: extra)
        case "replyHold": return .replyHold(sessionId: id, questionId: extra)
        case "planApproved": return .planApproved(cardId: id, digest: extra)
        case "magpieSent": return .magpieSent(sendId: id)
        case "queueItem":
            // `extra` is the wanted end; an `id` with commas is a group's members.
            return id.contains(",")
                ? .queueItem(itemId: "", end: extra,
                             memberIds: id.split(separator: ",").map(String.init))
                : .queueItem(itemId: id, end: extra, memberIds: [])
        default: return .none
        }
    }
}
struct Payload: Decodable {
    var receipts: [Row] = []
    var pairingToken = "p"
    var now = 1000.0
    var scope = ""
    var action = ""
    var holding: [String] = []
    var fields: [String: String] = [:]
    var snapshot = ""
    var probe: Probe?
    var script: [[String: String]] = []
    enum CodingKeys: String, CodingKey {
        case receipts, pairingToken, now, scope, action, holding, fields, snapshot, probe
        case script
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        receipts = try c.decodeIfPresent([Row].self, forKey: .receipts) ?? []
        pairingToken = try c.decodeIfPresent(String.self, forKey: .pairingToken) ?? "p"
        now = try c.decodeIfPresent(Double.self, forKey: .now) ?? 1000
        scope = try c.decodeIfPresent(String.self, forKey: .scope) ?? ""
        action = try c.decodeIfPresent(String.self, forKey: .action) ?? ""
        holding = try c.decodeIfPresent([String].self, forKey: .holding) ?? []
        fields = try c.decodeIfPresent([String: String].self, forKey: .fields) ?? [:]
        snapshot = try c.decodeIfPresent(String.self, forKey: .snapshot) ?? ""
        probe = try c.decodeIfPresent(Probe.self, forKey: .probe)
        script = try c.decodeIfPresent([[String: String]].self, forKey: .script) ?? []
    }
}

/// A real `ReceiptLedger` driven by the payload's `script`: each step is a
/// verb on the ledger, `as` binds the receipt it made (or re-minted) to a
/// name later steps use as `ref`. The ledger is printed after every step
/// as `LEDGER <json>` — one array of {name, state, authorised, heldUntil,
/// attempts, lastError} rows, newest last — so a test reads state, not
/// source.
@MainActor
func runScript(_ steps: [[String: String]], snapshot: Snapshot?) {
    let ledger = ReceiptLedger()
    var names: [String: String] = [:]   // name -> receipt id
    var taken: [Receipt] = []
    func id(_ step: [String: String]) -> String { names[step["ref"] ?? ""] ?? "" }
    func bind(_ step: [String: String], _ receiptId: String) {
        if let name = step["as"] { names[name] = receiptId }
    }
    for step in steps {
        let known = Set(ledger.receipts.map(\.id))
        switch step["op"] ?? "" {
        case "load":
            ledger.load()
            for r in ledger.receipts { names[r.id] = r.id }
        case "enqueue":
            let r = ledger.enqueue(action: step["action"] ?? "x", scope: step["scope"] ?? "s",
                                   fields: [:], effect: .none, pairingToken: "p",
                                   authorised: step["authorised"] == "1")
            bind(step, r.id)
        case "queuePress":
            // A queue press the way the phone makes it: its fields, its own
            // scope and the effect the ledger's table gives it.
            var fields: [String: String] = [:]
            for key in ["id", "group", "option", "text", "choice"] {
                if let value = step[key] { fields[key] = value }
            }
            let action = step["action"] ?? PhoneActions.chiefQueueAnswer
            let scope = ReceiptLedger.queueScope(action: action, fields: fields) ?? "none"
            var effect = ReceiptLedger.effect(for: action, fields: fields, scope: scope)
            if let snap = snapshot {
                effect = ReceiptLedger.queueBaseline(effect, action: action,
                                                     fields: fields, in: snap)
            }
            let dup = ReceiptLedger.duplicate(action: action, scope: scope,
                                              fields: fields, in: ledger.receipts)
            print("DUPPRESS:\(step["as"] ?? "") \(dup)")
            if !dup {
                let r = ledger.enqueue(action: action, scope: scope, fields: fields,
                                       effect: effect, pairingToken: "p",
                                       authorised: false)
                bind(step, r.id)
            }
        case "magpiePress":
            // A link the way the phone queues it: its own scope, and the
            // effect only where the section takes a send id.
            let fields = ["url": step["url"] ?? "", "send_id": step["sendId"] ?? ""]
            let action = PhoneActions.magpieAdd
            let scope = ReceiptLedger.magpieScope(action: action, fields: fields) ?? "none"
            var effect = ReceiptLedger.effect(for: action, fields: fields, scope: scope)
            if let snap = snapshot {
                effect = ReceiptLedger.magpieBaseline(effect, action: action,
                                                      fields: fields, in: snap)
            }
            let dup = ReceiptLedger.duplicate(action: action, scope: scope,
                                              fields: fields, in: ledger.receipts)
            print("DUPPRESS:\(step["as"] ?? "") \(dup)")
            print("WAYPRESS:\(step["as"] ?? "") \(ReceiptLedger.magpieOnItsWay(fields["url"] ?? "", in: ledger.receipts))")
            if !dup {
                let r = ledger.enqueue(action: action, scope: scope, fields: fields,
                                       effect: effect, pairingToken: "p",
                                       authorised: false)
                bind(step, r.id)
            }
        case "replays":
            if let r = ledger.receipts.first(where: { $0.id == id(step) }) {
                print("NEVER:\(step["ref"] ?? "") \(ReceiptLedger.neverReplays(r))")
            }
        case "sendNext":
            // The one ordered sender's pick; marked as going out.
            let next = ReceiptLedger.nextSendable(in: ledger.receipts, pairingToken: "p",
                                                  now: Date().timeIntervalSince1970)
            print("SENT:\(step["as"] ?? "") \(next?.scope ?? "-")")
            if let next { ledger.markSending(next.id) }
        case "open":
            // "atLeast": a save judged by the card's change number
            // (`.cardRevision(cardId: scope, atLeast:)`); absent is `.none`.
            let effect: ReceiptEffect = step["atLeast"].flatMap(Int.init).map {
                .cardRevision(cardId: step["scope"] ?? "s", atLeast: $0)
            } ?? (step["starts"].map { .cardLinked(cardId: $0) })
              ?? (step["reviews"].map { .cardReviewRunning(cardId: $0, verdict: "") })
              ?? .none
            let r = ledger.open(action: step["action"] ?? "x", scope: step["scope"] ?? "s",
                                fields: [:], effect: effect, pairingToken: "p")
            bind(step, r.id)
        case "markSending": ledger.markSending(id(step))
        case "accept":
            ledger.accept(id(step), revision: step["revision"].flatMap(Int.init),
                          now: step["now"].flatMap(Double.init) ?? Date().timeIntervalSince1970)
            ledger.answeredInPart(id(step), detail: step["detail"] ?? "")
        case "grewWords":
            print("WORDS4:\(step["attempts"] ?? "") \(ReceiptLedger.groupGrewWords(attempts: Int(step["attempts"] ?? "") ?? 0))")
        case "inPlay":
            print("INPLAY:\(step["id"] ?? "") \(ReceiptLedger.queueAnswerInPlay(step["id"] ?? "", in: ledger.receipts))")
        case "grew":
            // Whether the named group press would now answer a stranger.
            if let r = ledger.receipts.first(where: { $0.id == id(step) }),
               let data = step["later"]?.data(using: .utf8),
               let later = try? JSONDecoder().decode(Snapshot.self, from: data) {
                print("GREW:\(step["as"] ?? "") \(ReceiptLedger.queueGroupGrew(r, in: later))")
            }
        case "refuse":
            ledger.refuse(id(step), detail: step["detail"] ?? "",
                          surfaced: step["surfaced"] == "1",
                          refusal: step["refusal"] ?? "",
                          now: step["now"].flatMap(Double.init) ?? Date().timeIntervalSince1970)
        case "holdOff": ledger.holdOff(id(step))
        case "putInLine": ledger.putInLine(id(step))
        case "discard":
            taken = ledger.receipts.filter { Receipt.stoppedStates.contains($0.state) }
            ledger.remove(Set(taken.map(\.id)))
        case "undo": ledger.restore(taken, pairingToken: step["pairing"] ?? "p")
        case "gaveUp": ledger.gaveUp(id(step), why: step["why"] ?? ReceiptLedger.gaveUpLine)
        case "faceNeeded": ledger.gaveUp(id(step), why: ReceiptLedger.faceNeededLine)
        case "retry":
            ledger.retry(id(step),
                         now: step["now"].flatMap(Double.init) ?? Date().timeIntervalSince1970)
            if let fresh = ledger.receipts.first(where: { !known.contains($0.id) }) {
                bind(step, fresh.id)
            }
        case "staleStop":
            // `STALE:<ref> <sentence or ->` — the sweep's clock stop on the
            // named receipt at `now`.
            if let r = ledger.receipts.first(where: { $0.id == id(step) }) {
                let why = ReceiptLedger.staleStop(for: r, now: step["now"].flatMap(Double.init) ?? 0)
                print("STALE:\(step["ref"] ?? "") \(why ?? "-")")
            }
        case "read": ledger.read(id(step))
        case "releaseHolds": ledger.releaseHolds()
        case "settled":
            if let snap = snapshot {
                ledger.settled(
                    against: snap,
                    askedAt: step["askedAt"].flatMap(Double.init) ?? .greatestFiniteMagnitude,
                    now: step["now"].flatMap(Double.init) ?? Date().timeIntervalSince1970)
            }
        case "settledOn":
            if let data = step["later"]?.data(using: .utf8),
               let later = try? JSONDecoder().decode(Snapshot.self, from: data) {
                ledger.settled(against: later)
            }
        default: break
        }
        let rows: [[String: Any]] = ledger.receipts.map { r in
            let name = names.first(where: { $0.value == r.id })?.key ?? r.id
            return ["name": name, "state": r.state.rawValue, "authorised": r.authorised,
                    "heldUntil": r.heldUntil, "attempts": r.attempts,
                    "createdAt": r.createdAt, "lastError": r.lastError, "statusWord": r.statusWord,
                    "scope": r.scope, "subject": r.subject, "effect": "\(r.effect)",
                    "landedStamp": r.landedStamp]
        }
        let data = try! JSONSerialization.data(withJSONObject: rows)
        print("LEDGER " + String(decoding: data, as: UTF8.self))
    }
    ledger.forget()
}

@main
enum Runner {
    @MainActor
    static func main() throws {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        let payload = try JSONDecoder().decode(Payload.self, from: data)
        let receipts: [Receipt] = payload.receipts.map { row in
            var r = Receipt(id: row.id, action: row.action, scope: row.scope,
                            fields: row.fields,
                            effect: row.effect == "replyHold"
                                ? .replyHold(sessionId: row.scope, questionId: "q1")
                                : .none,
                            pairingToken: row.pairingToken)
            r.state = Receipt.State(rawValue: row.state) ?? .sent
            r.createdAt = row.createdAt
            r.heldUntil = row.heldUntil
            r.attempts = row.attempts
            r.lastError = row.lastError
            r.acceptedAt = row.acceptedAt
            return r
        }
        let next = ReceiptLedger.nextSendable(in: receipts,
                                              pairingToken: payload.pairingToken,
                                              now: payload.now,
                                              holding: Set(payload.holding))
        print("NEXT \(next?.id ?? "-")")
        print("SPOKEN " + (ReceiptLedger.mark(for: payload.scope, in: receipts)
                           .map(Receipt.spoken(mark:)) ?? "-"))
        print("EFFECT \(ReceiptLedger.effect(for: payload.action, fields: ["session_id": payload.scope, "question_id": "q1", "card_id": payload.scope, "plan_digest": "d1"], scope: payload.scope))")
        print("DUP \(ReceiptLedger.duplicate(action: payload.action, scope: payload.scope, fields: payload.fields, in: receipts))")
        print("HOLD " + receipts.map { ReceiptLedger.holdExpired($0, now: payload.now) ? "1" : "0" }.joined(separator: ","))
        if let probe = payload.probe,
           let snap = try? JSONDecoder().decode(Snapshot.self, from: Data(payload.snapshot.utf8)) {
            print("LANDED \(ReceiptLedger.landed(probe.built, in: snap))")
            print("EVIDENCE \(ReceiptLedger.evidenceBeforeSending(probe.built, in: snap))")
        }
        if !payload.script.isEmpty {
            let snap = try? JSONDecoder().decode(Snapshot.self, from: Data(payload.snapshot.utf8))
            runScript(payload.script, snapshot: snap)
        }
        print("MARK \(ReceiptLedger.mark(for: payload.scope, in: receipts) ?? "-")")
        print("NOTE \(ReceiptLedger.note(for: payload.scope, in: receipts, now: payload.now)?.text ?? "-")")
        print("ROWS " + ReceiptLedger.queueRows(in: receipts, now: payload.now).map(\.id).joined(separator: ","))
        print("WORDS " + receipts.map(\.statusWord).joined(separator: ","))
    }
}
'''


def _text(name: str) -> str:
    path = PHONE / name
    assert path.is_file(), f"{name} moved"
    return path.read_text()


def _block(text: str, header: str, span: int = 2400) -> str:
    start = text.index(header)
    return text[start:start + span]


def _enqueue(client: str) -> str:
    """`enqueue` with the record it writes (`write`), which the held
    press shares."""
    return (_block(client, "    func enqueue(action: String", 2400)
            .split("\n    /// Same subject, same verb")[0]
            + _block(client, "    private func write(action: String", 3200))


@pytest.fixture(scope="module")
def queue_bin(tmp_path_factory):
    folder = tmp_path_factory.mktemp("phone-queue")
    return swift_build.build([PHONE / name for name in SOURCES],
                             name="phone-queue", harness=HARNESS,
                             harness_name="queue_main.swift", timeout=180,
                             missing="fail", into=folder)


def _run(binary: pathlib.Path, payload: dict) -> dict:
    """The harness's key/value lines; `LEDGER` is the scripted ledger after
    its last step (`_ledger` for every step). `HOME` sits beside the
    binary so `ReceiptLedger.persist()` writes a scratch Application
    Support, never the account's."""
    home = binary.parent / "home"
    home.mkdir(exist_ok=True)
    proc = subprocess.run([str(binary)], input=json.dumps(payload),
                          capture_output=True, text=True, timeout=30,
                          check=False, env={**os.environ, "HOME": str(home),
                               "CFFIXED_USER_HOME": str(home)})
    assert proc.returncode == 0, proc.stderr or proc.stdout
    out = {}
    for line in proc.stdout.splitlines():
        key, _, value = line.partition(" ")
        out[key] = value
    return out


def _ledger(binary: pathlib.Path, script: list[dict], snapshot: str = "") -> dict:
    """`{name: row}` of the scripted ledger after its last step."""
    out = _run(binary, {"script": script, "snapshot": snapshot})
    return {row["name"]: row for row in json.loads(out["LEDGER"])}


def _r(id: str, scope: str, state: str = "queued", created: float = 0,
       action: str = "x", **more) -> dict:
    row = {"id": id, "scope": scope, "state": state, "createdAt": created,
           "action": action}
    row.update(more)
    return row


# --- the arithmetic -------------------------------------------------------------


def test_a_refused_typed_message_outlives_the_retention(queue_bin):
    """The record is the only copy of the words: a day old and read, it
    stays through a load and the next write; a refused verb still ages out."""
    support = queue_bin.parent / "home" / "Library" / "Application Support"
    support.mkdir(parents=True, exist_ok=True)

    def row(ident, action, fields):
        return {"id": ident, "action": action, "scope": ident, "state": "refused",
                "createdAt": 1000.0, "fields": fields, "lastError": "no",
                "pairingToken": "p"}

    (support / "receipts.json").write_text(json.dumps([
        row("typed", "terminal_input", {"session_id": "s", "text": "keep me"}),
        row("own", "answer_question", {"other_text": "mine"}),
        row("key", "terminal_input", {"session_id": "s", "bytes": "Gw=="}),
        row("verb", "board_start", {"card_id": "c"}),
    ]))
    left = _ledger(queue_bin, [{"op": "load"}, {"op": "enqueue", "as": "next"}])
    assert sorted(left) == ["next", "own", "typed"]


def test_creation_order_across_scopes(queue_bin):
    """The oldest queued press goes first whatever its scope."""
    out = _run(queue_bin, {"receipts": [
        _r("later", "card-b", created=20),
        _r("first", "card-a", created=10),
        _r("third", "card-c", created=30),
    ]})
    assert out["NEXT"] == "first"


def test_a_scope_waits_for_its_own_earlier_press(queue_bin):
    """Approve then Start on one card: the start is not returned while the
    approval is still in `sent` behind its backoff — and a **different**
    card's press is taken instead, so scopes interleave."""
    out = _run(queue_bin, {"now": 1000, "receipts": [
        _r("approve", "card-a", state="sent", created=10, heldUntil=1500,
           attempts=1),
        _r("start", "card-a", created=20),
        _r("other", "card-b", created=30),
    ]})
    assert out["NEXT"] == "other"
    # And with nothing else in the queue, nothing goes: the scope waits.
    out = _run(queue_bin, {"now": 1000, "receipts": [
        _r("approve", "card-a", state="sent", created=10, heldUntil=1500,
           attempts=1),
        _r("start", "card-a", created=20),
    ]})
    assert out["NEXT"] == "-"


def test_a_sent_press_past_its_backoff_goes_before_the_queued_one_behind_it(queue_bin):
    out = _run(queue_bin, {"now": 2000, "receipts": [
        _r("approve", "card-a", state="sent", created=10, heldUntil=1500,
           attempts=1),
        _r("start", "card-a", created=20),
    ]})
    assert out["NEXT"] == "approve"


def test_an_earlier_refusal_releases_the_later_press(queue_bin):
    """A `.stuck` record (the Mac refused it in words) is finished business
    for the ordering: the press behind it goes."""
    out = _run(queue_bin, {"receipts": [
        _r("approve", "card-a", state="stuck", created=10,
           lastError="this card has no plan yet"),
        _r("start", "card-a", created=20),
    ]})
    assert out["NEXT"] == "start"


def test_a_sending_press_is_skipped_and_holds_its_scope(queue_bin):
    out = _run(queue_bin, {"receipts": [
        _r("out", "card-a", state="sending", created=10),
        _r("next", "card-a", created=20),
        _r("elsewhere", "card-b", created=30),
    ]})
    assert out["NEXT"] == "elsewhere"


def test_another_pairings_press_and_a_spent_one_are_never_taken(queue_bin):
    out = _run(queue_bin, {"pairingToken": "mine", "now": 5000, "receipts": [
        _r("foreign", "card-a", created=10, pairingToken="theirs"),
        _r("spent", "card-b", state="sent", created=20, attempts=5),
        _r("ok", "card-c", created=30, pairingToken="mine"),
    ]})
    assert out["NEXT"] == "ok"


def test_duplicate_is_the_same_scope_and_action_while_unresolved(queue_bin):
    """True in `.sending` — and in `.sent` and `.queued` — false once the
    Mac has answered (`.refused`, `.done`, `.stuck`), so a second copy sent
    after the first returned is a deliberate second press."""
    base = {"scope": "card-a", "action": "board_dispatch"}
    for state in ("sending", "queued", "sent"):
        out = _run(queue_bin, dict(base, receipts=[
            _r("one", "card-a", state=state, action="board_dispatch")]))
        assert out["DUP"] == "true", state
    for state in ("refused", "done", "stuck", "accepted"):
        out = _run(queue_bin, dict(base, receipts=[
            _r("one", "card-a", state=state, action="board_dispatch")]))
        assert out["DUP"] == "false", state
    # A different action on the same scope is not a duplicate: it queues.
    out = _run(queue_bin, dict(base, receipts=[
        _r("one", "card-a", state="queued", action="board_approve_plan")]))
    assert out["DUP"] == "false"


def test_an_answer_stays_a_duplicate_while_it_lands(queue_bin):
    """The answer verbs' `.accepted` copy counts too (`heldWhileLanding`):
    the Mac said yes, the question is still listed for a poll cadence, and
    a second copy under a fresh token would be a second keystroke burst.
    Every other verb is released on the 200 as before."""
    for action in ("answer_question", "answer_questions", "reply"):
        out = _run(queue_bin, {"scope": "s", "action": action, "receipts": [
            _r("one", "s", state="accepted", action=action)]})
        assert out["DUP"] == "true", action
        out = _run(queue_bin, {"scope": "s", "action": action, "receipts": [
            _r("one", "s", state="done", action=action)]})
        assert out["DUP"] == "false", action
    out = _run(queue_bin, {"scope": "s", "action": "board_dispatch", "receipts": [
        _r("one", "s", state="accepted", action="board_dispatch")]})
    assert out["DUP"] == "false"


def test_the_answer_verbs_are_judged_by_the_question_leaving_the_row(queue_bin):
    """`effect(for:)` maps an answer to `.questionGone`, so the 200 closes
    the record `.accepted` rather than `.done` and the mark stays SENT until
    the snapshot agrees — the hold `settlingAnswers` used to be, on the
    receipt. `reply` stays `.none` in the table (the client upgrades it on
    a waiting row against the snapshot)."""
    for action in ("answer_question", "answer_questions"):
        out = _run(queue_bin, {"scope": "s1", "action": action})
        assert out["EFFECT"] == 'questionGone(sessionId: "s1", questionId: "q1")', action
    out = _run(queue_bin, {"scope": "s1", "action": "reply"})
    assert out["EFFECT"] == "none"


def test_a_held_scope_is_skipped_this_sweep_and_its_later_presses_wait(queue_bin):
    """`holding` — a scope whose synchronous press holds `post`'s lock — is
    walked past like a scope with a press in flight: no attempt is spent on
    a transmit that cannot start, and the press behind it on the same scope
    waits too, while another scope's press goes."""
    out = _run(queue_bin, {"holding": ["card-a"], "receipts": [
        _r("first", "card-a", created=10),
        _r("second", "card-a", created=20),
        _r("other", "card-b", created=30),
    ]})
    assert out["NEXT"] == "other"
    out = _run(queue_bin, {"holding": ["card-a"], "receipts": [
        _r("first", "card-a", created=10)]})
    assert out["NEXT"] == "-"


def test_mark_reads_queued_sending_sent_and_nothing_else(queue_bin):
    for state, word in (("queued", "QUEUED"), ("sending", "SENDING…"),
                        ("accepted", "SENT")):
        out = _run(queue_bin, {"scope": "s", "receipts": [
            _r("one", "s", state=state)]})
        assert out["MARK"] == word, state
    for state in ("done", "refused", "stuck"):
        out = _run(queue_bin, {"scope": "s", "receipts": [
            _r("one", "s", state=state)]})
        assert out["MARK"] == "-", state
    # The newest press on the scope wins the mark.
    out = _run(queue_bin, {"scope": "s", "receipts": [
        _r("old", "s", state="sent", created=10),
        _r("new", "s", state="queued", created=20)]})
    assert out["MARK"] == "QUEUED"


def _board(*cards, **board):
    return json.dumps({"generated_at": 1, "board": {
        "available": True, "cards": list(cards), **board}})


def _last(out):
    return {r["name"]: r for r in json.loads(out["LEDGER"])}


def test_a_press_the_mac_never_answered_never_reads_as_sent(queue_bin):
    out = _run(queue_bin, {"script": [
        {"op": "open", "as": "a"}, {"op": "holdOff", "ref": "a"}]})
    assert _last(out)["a"]["statusWord"] == "NO ANSWER"
    out = _run(queue_bin, {"script": [
        {"op": "open", "as": "a"}, {"op": "holdOff", "ref": "a"},
        {"op": "releaseHolds"}]})
    assert _last(out)["a"]["statusWord"] == "NO ANSWER"
    # Going out for the first time, it is being sent.
    out = _run(queue_bin, {"script": [{"op": "open", "as": "a"}]})
    assert _last(out)["a"]["statusWord"] == "SENDING…"


def _settle(queue_bin, board, *steps, now=None):
    now = str(now or time.time() + 60)
    return _last(_run(queue_bin, {"snapshot": board, "script": [
        *steps, {"op": "settled", "now": now}]}))


@pytest.mark.parametrize("card,state", [
    ({"queue_state": "queued"}, "done"),
    ({"session_id": "s"}, "done"),
    ({}, "stuck"),
])
def test_a_start_the_mac_put_in_line_has_worked(queue_bin, card, state):
    board = _board({"id": "c", "title": "c", "column_name": "backlog", **card})
    rows = _settle(queue_bin, board, {"op": "open", "as": "a", "starts": "c"},
                   {"op": "accept", "ref": "a"})
    assert rows["a"]["state"] == state


def test_a_review_waiting_in_the_merge_line_has_worked(queue_bin):
    board = _board({"id": "c", "title": "c", "column_name": "done",
                    "review_merge_place": 2}, counts={"done": 1})
    rows = _settle(queue_bin, board, {"op": "open", "as": "a", "reviews": "c"},
                   {"op": "accept", "ref": "a"})
    assert rows["a"]["state"] == "done"


def test_a_stopped_press_closes_once_its_goal_shows_or_its_card_is_gone(queue_bin):
    stop = [{"op": "open", "as": "a", "starts": "c"}, {"op": "gaveUp", "ref": "a"}]
    started = _board({"id": "c", "title": "c", "column_name": "in_progress",
                      "session_id": "s", "link_state": "live"})
    ended = _board({"id": "c", "title": "c", "column_name": "in_progress",
                    "session_id": "s", "link_state": "ended"})
    # A session that ended may be older than the press: the row stays.
    assert _settle(queue_bin, ended, *stop)["a"]["state"] == "stuck"
    waiting = _board({"id": "c", "title": "c", "column_name": "backlog"})
    assert _settle(queue_bin, started, *stop)["a"]["state"] == "done"
    assert _settle(queue_bin, _board(), *stop)["a"]["state"] == "done"
    assert _settle(queue_bin, waiting, *stop)["a"]["state"] == "stuck"
    # A board with cards still on their way does not show that one is gone.
    part = _board(counts={"prep": 3}, cards_withheld=3)
    assert _settle(queue_bin, part, *stop)["a"]["state"] == "stuck"


@pytest.mark.parametrize("card,state", [
    ({"review_running": True}, "stuck"),
    ({"review_merge_place": 1}, "done"),
    ({"review_merge_running": True, "review_running": True}, "done"),
    ({"merge_state": "merged"}, "done"),
])
def test_a_plain_review_does_not_close_an_unsent_review_and_merge(
        queue_bin, card, state):
    board = _board({"id": "c", "title": "c", "column_name": "done", **card},
                   counts={"done": 1})
    rows = _settle(queue_bin, board,
                   {"op": "open", "as": "a", "reviews": "c",
                    "action": "board_review_merge"},
                   {"op": "gaveUp", "ref": "a"})
    assert rows["a"]["state"] == state


def test_a_true_refusal_stays_to_be_read_before_it_closes(queue_bin):
    started = _board({"id": "c", "title": "c", "column_name": "in_progress",
                      "session_id": "s", "link_state": "live"})
    steps = [{"op": "open", "as": "a", "starts": "c"},
             {"op": "refuse", "ref": "a", "detail": "the terminal is not open"}]
    assert _settle(queue_bin, started, *steps)["a"]["state"] == "stuck"
    later = time.time() + 700
    assert _settle(queue_bin, started, *steps, now=later)["a"]["state"] == "done"


def test_discard_takes_stopped_presses_only_and_undo_brings_them_back(queue_bin):
    steps = [{"op": "open", "as": "a"}, {"op": "gaveUp", "ref": "a"},
             {"op": "enqueue", "as": "b"}, {"op": "discard"}]
    assert set(_last(_run(queue_bin, {"script": steps}))) == {"b"}
    back = _last(_run(queue_bin, {"script": [*steps, {"op": "undo"}]}))
    assert back["a"]["state"] == "stuck" and back["b"]["state"] == "queued"
    other = [*steps, {"op": "undo", "pairing": "another Mac"}]
    assert set(_last(_run(queue_bin, {"script": other}))) == {"b"}


def test_the_note_is_the_macs_words_until_a_newer_press_is_queued(queue_bin):
    out = _run(queue_bin, {"scope": "s", "now": 100, "receipts": [
        _r("one", "s", state="stuck", created=10,
           lastError="this card has no plan yet")]})
    assert out["NOTE"] == "this card has no plan yet"
    out = _run(queue_bin, {"scope": "s", "now": 100, "receipts": [
        _r("one", "s", state="stuck", created=10,
           lastError="this card has no plan yet"),
        _r("two", "s", state="queued", created=20)]})
    assert out["NOTE"] == "-"


def test_the_note_ages_off_and_is_never_the_phones_own_stop(queue_bin):
    """Every screen re-reads the note on appearance, so a refusal is the
    note only for `refusedShown` (600 s) — a Start refused hours ago must
    not re-arm "Start unplanned?" on a card that has a plan by now — and a
    `.stuck` record wearing one of the phone's own sentences is never the
    note: nobody refused it, and the QUEUE list is where its RETRY lives."""
    fresh = _r("one", "s", state="refused", created=100,
               lastError="this card has no plan yet")
    assert _run(queue_bin, {"scope": "s", "now": 699,
                            "receipts": [fresh]})["NOTE"] == "this card has no plan yet"
    assert _run(queue_bin, {"scope": "s", "now": 800,
                            "receipts": [fresh]})["NOTE"] == "-"
    receipts = _text("Receipts.swift")
    for line in ("The Mac accepted it, but nothing on the board has changed.",
                 "Tried several times and never got an answer. RETRY to try again.",
                 "Too long ago to send safely — RETRY to send it as a new press.",
                 "this was sent to a different pairing",
                 "Face ID or your passcode is needed to act from away."):
        assert line in receipts, line
        out = _run(queue_bin, {"scope": "s", "now": 110, "receipts": [
            _r("one", "s", state="stuck", created=100, action="answer_question",
               lastError=line)]})
        assert out["NOTE"] == "-", line
    out = _run(queue_bin, {"scope": "s", "now": 110, "receipts": [
        _r("one", "s", state="stuck", created=100,
           lastError="away access has lapsed")]})
    assert out["NOTE"] == "away access has lapsed"
    body = _block(receipts, "    static func note(for scope: String", 1400)
    assert "now - refused.createdAt <= refusedShown" in body
    assert "phoneAuthored.contains(refused.lastError)" in body
    client = _text("Client.swift")
    assert "ReceiptLedger.note(for: scope, in: receipts.receipts,\n" \
           "                                  now: Date().timeIntervalSince1970)" in client


def test_a_superseded_refusal_never_comes_back(queue_bin):
    """A later press on the scope the Mac accepted, or that landed, is the
    person having moved on: the older refusal is not the scope's last word
    once that press closes. Only a **newer** refusal is drawn."""
    for state in ("accepted", "done", "refused", "sent"):
        out = _run(queue_bin, {"scope": "s", "now": 100, "receipts": [
            _r("one", "s", state="stuck", created=10,
               lastError="this card has no plan yet"),
            _r("two", "s", state=state, created=20)]})
        assert out["NOTE"] == "-", state
    out = _run(queue_bin, {"scope": "s", "now": 100, "receipts": [
        _r("one", "s", state="done", created=10),
        _r("two", "s", state="stuck", created=20,
           lastError="away access has lapsed")]})
    assert out["NOTE"] == "away access has lapsed"


def test_the_mark_is_spoken_as_drawn(queue_bin):
    """A control drawn QUEUED is spoken "Queued", never "Sending"."""
    for state, word in (("queued", "Queued"), ("sending", "Sending"),
                        ("sent", "Queued"), ("accepted", "Sent")):
        out = _run(queue_bin, {"scope": "s", "receipts": [
            _r("one", "s", state=state)]})
        assert out["SPOKEN"] == word, state


def test_queue_rows_are_oldest_first_and_list_a_fresh_refusal(queue_bin):
    out = _run(queue_bin, {"now": 1000, "receipts": [
        _r("c", "s", state="sent", created=30),
        _r("a", "s", state="queued", created=10),
        _r("done", "s", state="done", created=15),
        _r("fresh-refusal", "s", state="refused", created=900),
        _r("old-refusal", "s", state="refused", created=100),
        _r("b", "s", state="stuck", created=20),
    ]})
    assert out["ROWS"] == "a,b,c,fresh-refusal"


def test_status_words_tell_a_refusal_from_a_phone_side_stop(queue_bin):
    out = _run(queue_bin, {"receipts": [
        _r("q", "s", state="queued"),
        _r("g", "s", state="sending"),
        _r("s", "s", state="sent"),
        _r("l", "s", state="accepted"),
        _r("d", "s", state="done"),
        _r("r", "s", state="refused"),
        _r("m", "s", state="stuck", lastError="away access has lapsed"),
        _r("p", "s", state="stuck",
           lastError="Tried several times and never got an answer. RETRY to try again."),
    ]})
    assert out["WORDS"] == \
        "QUEUED,SENDING…,QUEUED,LANDING,DONE,REFUSED,REFUSED,STUCK"
    # A declined Face ID sheet on a queued press is the phone's own stop.
    out = _run(queue_bin, {"receipts": [
        _r("f", "s", state="stuck",
           lastError="Face ID or your passcode is needed to act from away.")]})
    assert out["WORDS"] == "STUCK"


# --- the wiring, pinned -----------------------------------------------------------


def test_enqueue_takes_no_lock_and_awaits_no_transport():
    client = _text("Client.swift")
    body = _enqueue(client)
    assert "writesInFlight" not in body
    assert "refreshAfterWrite" not in body
    assert "channel.request" not in body and "home.request" not in body
    assert "refusedAsTwice(action: action" in body
    twice = _block(client, "    private func refusedAsTwice(", 500)
    assert "ReceiptLedger.duplicate(" in twice
    assert "Self.queuedTwiceRefusal" in twice
    # Face ID before the record exists, and remembered on it.
    assert body.index("RemoteAuth.shared.authorize()") < body.index("write(action: action")
    assert "authorised: knowsItIsAway" in body
    assert "receipts.enqueue(" in body
    # The held press: no wait, no prompt, and never sent without a pass.
    held = _block(client, "    func enqueueHeld(action: String", 2000).split(
        "\n    }\n")[0]
    assert "await" not in held and "authorize(" not in held
    assert "RemoteAuth.shared.hasPass" in held
    assert held.index("guard pass else") < held.index("kickSender()")
    assert "kickSender()" in body


def test_the_sender_is_one_ordered_task_that_passes_the_face_check_through():
    client = _text("Client.swift")
    body = _block(client, "    func flushReceipts() async", 4400)
    assert "ReceiptLedger.nextSendable(" in body
    # A scope whose synchronous press holds `post`'s lock is walked past
    # before the attempt is counted, never sent into `stillSendingRefusal`.
    assert "holding: holding" in body
    assert body.index("writesInFlight[receipt.scope] != nil") \
        < body.index("receipts.markSending(receipt.id)")
    assert "holding.insert(receipt.scope)" in body
    assert "senderKicked = true" not in body[body.index("var holding"):], (
        "a held scope is taken on the next onLive, never a spin on the lock")
    # The answer verbs keep the replay-window give-up with their hold —
    # inside the one clock rule the sender asks.
    assert "ReceiptLedger.staleStop(for: receipt" in body
    rule = _text("Receipts.swift")
    assert "heldWhileLanding.contains(receipt.action)" in \
        rule[rule.index("func staleStop("):][:1200]
    # A dial press the Mac refused ends its held value at once (after the
    # post, so past the pinned span above).
    assert "endSettlingPreference(receipt.scope)" in \
        _block(client, "    func flushReceipts() async", 5200)
    assert "receipts.markSending(receipt.id)" in body
    assert "authorised: receipt.authorised" in body
    assert "refreshAfter: false" in body
    assert "senderRunning" in body and "senderKicked" in body
    assert "token: receipt.id" in body


def test_post_asks_for_the_face_only_where_the_press_was_not_authorised():
    client = _text("Client.swift")
    body = client[client.index("func post(action: String"):client.index("func quietPost(")]
    assert "authorised: Bool = false" in body
    assert "authorised ? true : await RemoteAuth.shared.authorize()" in body



def test_a_declined_face_on_a_queued_press_stays_a_row_with_retry(queue_bin):
    """A first press that declines the sheet leaves nothing (the person is
    at the sheet). A queued or replayed press that declines — queued at
    home, delivered by the relay fallback, or a `.sent` press re-taken
    outside the grace — is closed `.stuck` carrying the phone's own
    sentence, so it stays a STUCK row with RETRY rather than vanishing with
    no mark, no note and no row; and a read of that row leaves it alone,
    because nobody refused it."""
    client = _text("Client.swift")
    body = client[client.index("func post(action: String"):client.index("func quietPost(")]
    decline = body[body.index("guard admitted else {"):body.index("let answer = await channel.request")]
    assert "if firstPress {" in decline
    assert "receipts.remove(mark)" in decline
    assert "receipts.refuse(mark, detail: ReceiptLedger.faceNeededLine," in decline
    assert "surfaced: false" in decline
    rows = _ledger(queue_bin, [
        {"op": "enqueue", "as": "a", "scope": "s1"},
        {"op": "faceNeeded", "ref": "a"},
        {"op": "read", "ref": "a"},
    ])
    assert rows["a"]["state"] == "stuck"
    assert rows["a"]["statusWord"] == "STUCK"
    assert "passcode" in rows["a"]["lastError"]


def test_the_face_pass_covers_one_press_for_the_replay_window_and_retry_asks_again(queue_bin):
    """A RETRY re-sends a press under a fresh token as a **new press**, and
    a new press from away is asked for the face: the pass remembered at the
    original tap goes with the old token. And the sender honours a pass
    only while the Mac would still dedupe that press (`replayWindow`): a
    record older than that — held off that long, or read back after a
    relaunch — is closed `.stuck` on `faceNeededLine` rather than sent on
    a stale check. Fails closed: the sender never raises the sheet itself,
    and the STUCK row's RETRY asks."""
    rows = _ledger(queue_bin, [
        {"op": "enqueue", "as": "a", "scope": "s1", "authorised": "1"},
        {"op": "markSending", "ref": "a"},
        {"op": "holdOff", "ref": "a"},
        {"op": "retry", "ref": "a", "as": "again"},
    ])
    assert "a" not in rows, "RETRY mints a fresh token"
    assert rows["again"]["state"] == "sent"
    assert rows["again"]["authorised"] is False
    assert rows["again"]["attempts"] == 0
    assert rows["again"]["heldUntil"] == 0
    client = _text("Client.swift")
    body = _block(client, "    func flushReceipts() async", 4800)
    assert body.index("ReceiptLedger.staleStop(for: receipt") \
        < body.index("receipts.markSending(receipt.id)")
    # The clock stop is one rule on the ledger: window, then the
    # un-checkable stop, then the face pass.
    rule = _text("Receipts.swift")
    rule = rule[rule.index("func staleStop("):][:1200]
    assert "> replayWindow" in rule
    assert rule.index("return tooOldLine") < rule.index("return faceNeededLine")
    assert "receipt.authorised" in rule
    assert "RemoteAuth" not in body, "the sender never raises the sheet itself"


def test_a_retry_after_the_replay_window_is_sent_as_a_new_press(queue_bin):
    """A RETRY is a new press made now: a rebuild press whose first tap is
    past `replayWindow` would close on `tooOldLine`, but once retried the
    sender's own rule says send."""
    now = time.time()
    late = str(now + 1000)
    out = _run(queue_bin, {"script": [
        {"op": "open", "as": "a", "scope": "s1", "action": "rebuild_app"},
        {"op": "staleStop", "ref": "a", "now": late},
        {"op": "gaveUp", "ref": "a", "why": "Not sent again, so the Mac is not rebuilt twice. Look at the Mac, then RETRY if it did not start."},
        {"op": "retry", "ref": "a", "as": "again", "now": late},
        {"op": "staleStop", "ref": "again", "now": late},
    ], "snapshot": ""})
    assert out["STALE:a"].startswith("Too long ago to send safely")
    assert out["STALE:again"] == "-"
    rows = {r["name"]: r for r in json.loads(out["LEDGER"])}
    assert "a" not in rows
    assert rows["again"]["state"] == "sent"
    assert rows["again"]["attempts"] == 0
    assert rows["again"]["createdAt"] == pytest.approx(now + 1000)


def test_the_agent_screens_two_note_readers_split_by_verb():
    """One note per session, two readers on the agent screen: the answer
    box takes an answer's or a reply's refusal, the screen every other
    verb's — never the same refusal drawn twice — and only the reader that
    draws it reads it."""
    receipts = _text("Receipts.swift")
    assert "var isAnswer: Bool { ReceiptLedger.heldWhileLanding.contains(action) }" \
        in receipts
    box = _text("AnswerBox.swift")
    take = _block(box, "    private func takeNote()", 400)
    assert "queued.isAnswer else { return }" in take
    assert "client.readQueueNote(for: agent.sessionId)" in take
    detail = _text("AgentDetailView.swift")
    take = _block(detail, "    private func takeNote(_ queued: QueueNote?)", 400)
    assert "!queued.isAnswer" in take
    # The menu's verbs are said by `AgentPresses`, on the line under the head.
    assert "!AgentPresses.verbActions.contains(queued.action)" in take


def test_the_card_message_line_is_read_off_the_receipt():
    """The message box's confirmation follows the press — queued, sending,
    sent, then "Sent." — rather than a stored "queued" that never moved."""
    card = _text("CardDetailView.swift")
    assert "sendNote = ReceiptLedger.queuedLine" not in card
    line = _block(card, "    var sendLine: String", 700)
    assert "client.queuedState(action: PhoneActions.boardMessage," in line
    assert "case .queued: return ReceiptLedger.queuedLine" in line
    assert "case .sending: return ReceiptLedger.sendingLine" in line
    assert 'case .done, nil: return "Sent."' in line
    assert "prose(sendLine" in card and "prose(sendNote" not in card



def test_a_read_that_changes_nothing_writes_nothing(queue_bin):
    """`read` moves a `.stuck` record wearing the Mac's words to `.refused`
    and touches nothing else: a queued press, an accepted one, and a stuck
    one wearing the phone's own sentence read back unchanged."""
    rows = _ledger(queue_bin, [
        {"op": "enqueue", "as": "queued", "scope": "s1"},
        {"op": "enqueue", "as": "refused", "scope": "s2"},
        {"op": "refuse", "ref": "refused", "detail": "The Mac said no."},
        {"op": "enqueue", "as": "ours", "scope": "s3"},
        {"op": "gaveUp", "ref": "ours"},
        {"op": "read", "ref": "queued"},
        {"op": "read", "ref": "refused"},
        {"op": "read", "ref": "ours"},
    ])
    assert rows["queued"]["state"] == "queued"
    assert rows["refused"]["state"] == "refused"
    assert rows["refused"]["lastError"] == "The Mac said no."
    assert rows["ours"]["state"] == "stuck" and rows["ours"]["statusWord"] == "STUCK"


def test_a_reply_on_a_waiting_row_takes_the_answer_hold(queue_bin):
    """`effect(for:)` cannot see the row, so `enqueue` upgrades a reply on
    a waiting row against the snapshot — to `.replyHold`, judged like
    `.questionGone` but **carrying a payload**: the audit's blocker (20 Sep
    2026) was a queued reply dropped unsent, with no row and no note, when
    the row left `waiting` before the sender took it, because the old
    `.questionGone` read as goal-achieved in `evidenceBeforeSending`."""
    client = _text("Client.swift")
    body = _enqueue(client)
    assert "action == PhoneActions.reply, effect == .none" in body
    assert "snapshot.agents.waiting.first(" in body
    assert "effect = .replyHold(sessionId: scopeKey," in body
    assert "effect = .questionGone(" not in body
    assert "effect: effect," in body
    # `.replyHold` is never goal-achieved before sending, even once the row
    # has left `waiting`; `.questionGone` on the same snapshot is.
    gone = json.dumps({"agents": {"running": [], "waiting": [], "sleeping": []}})
    for effect, expected in (("replyHold", "false"), ("questionGone", "true")):
        out = _run(queue_bin, {"snapshot": gone, "probe": {"effect": effect, "id": "s1", "extra": "q1"}})
        assert out["EVIDENCE"] == expected, effect


def test_a_queued_reply_is_never_dropped_unsent_and_lands_like_an_answer(queue_bin):
    """`.replyHold` lands on the same evidence as `.questionGone` (the row
    out of `waiting`, or on a different question) and is **never** evidence
    before sending, whatever the snapshot says."""
    gone = json.dumps({"agents": {"waiting": [], "running": [], "sleeping": []}})
    same = json.dumps({"agents": {"waiting": [
        {"session_id": "s1", "question": {"id": "q1"}}]}})
    for effect in ("replyHold", "questionGone"):
        out = _run(queue_bin, {"snapshot": gone,
                               "probe": {"effect": effect, "id": "s1", "extra": "q1"}})
        assert out["LANDED"] == "true", effect
        out = _run(queue_bin, {"snapshot": same,
                               "probe": {"effect": effect, "id": "s1", "extra": "q1"}})
        assert out["LANDED"] == "false", effect
    out = _run(queue_bin, {"snapshot": gone,
                           "probe": {"effect": "replyHold", "id": "s1", "extra": "q1"}})
    assert out["EVIDENCE"] == "false"
    out = _run(queue_bin, {"snapshot": gone,
                           "probe": {"effect": "questionGone", "id": "s1", "extra": "q1"}})
    assert out["EVIDENCE"] == "true"


def test_a_reply_on_a_row_that_keeps_waiting_closes_done_after_the_hold(queue_bin):
    """A row blocked on something else (a permission, an unconsumed
    channel message) stays on the same question: the accepted reply is
    `.done` once `replyHold` has passed — never `.stuck` saying nothing
    changed — and only a `.replyHold` effect expires this way."""
    rows = [_r("reply", "s1", state="accepted", action="reply",
               effect="replyHold", acceptedAt=995),
            _r("late", "s1", state="accepted", action="reply",
               effect="replyHold", acceptedAt=900),
            _r("answer", "s1", state="accepted", action="answer_question",
               acceptedAt=900)]
    out = _run(queue_bin, {"receipts": rows, "now": 1000})
    assert out["HOLD"] == "0,1,0"
    out = _run(queue_bin, {"receipts": rows, "now": 1000.5 + 10})
    assert out["HOLD"] == "1,1,0"
    receipts = _text("Receipts.swift")
    settled = _block(receipts, "    func settled(against snapshot: Snapshot,", 1100)
    assert "|| Self.holdExpired(receipts[index], now: now)" in settled
    assert "static let replyHold: TimeInterval = 10" in receipts


def test_approve_is_judged_by_the_digest_it_carried(queue_bin):
    """A card whose plan changed since an older approval already carries a
    non-empty `plan_approved`: "any approval" read as landed on the very
    snapshot that offers Approve and the press was removed unsent (the
    audit's blocker). The effect carries the digest from `plan_digest`."""
    out = _run(queue_bin, {"scope": "c1", "action": "board_approve_plan"})
    assert out["EFFECT"] == 'planApproved(cardId: "c1", digest: "d1")'
    old = json.dumps({"board": {"available": True, "cards": [
        {"id": "c1", "column_name": "backlog", "plan_approved": "old"}]}})
    new = json.dumps({"board": {"available": True, "cards": [
        {"id": "c1", "column_name": "backlog", "plan_approved": "new"}]}})
    probe = {"effect": "planApproved", "id": "c1", "extra": "new"}
    out = _run(queue_bin, {"snapshot": old, "probe": probe})
    assert out["LANDED"] == "false" and out["EVIDENCE"] == "false"
    out = _run(queue_bin, {"snapshot": new, "probe": probe})
    assert out["LANDED"] == "true" and out["EVIDENCE"] == "true"
    # An older caller with no digest: any approval, as before.
    out = _run(queue_bin, {"snapshot": old,
                           "probe": {"effect": "planApproved", "id": "c1"}})
    assert out["LANDED"] == "true"
    card = _text("CardDetailView.swift")
    approve = _block(card, "        case .approve:\n            guard let plan", 400)
    assert 'fields["plan_digest"] = plan.digest' in approve


def test_delete_on_an_abandoned_row_is_judged_against_every_list(queue_bin):
    """An abandoned row is out of the live buckets by definition, so
    `.rowGone` read "already happened" on the snapshot that offered Delete
    and `delete_abandoned_agent` was removed unsent (the audit's blocker).
    `delete_agent` maps to `.rowGoneAnywhere`, which lands only when the
    row is listed nowhere; `enqueue` upgrades any other row verb the same
    way when its row is already out of the live buckets."""
    out = _run(queue_bin, {"scope": "s1", "action": "delete_agent"})
    assert out["EFFECT"] == 'rowGoneAnywhere(sessionId: "s1")'
    out = _run(queue_bin, {"scope": "s1", "action": "stop_session"})
    assert out["EFFECT"] == 'rowGone(sessionId: "s1")'
    abandoned = json.dumps({"agents": {"waiting": [], "running": [], "sleeping": [],
                                       "finished": [],
                                       "abandoned": [{"session_id": "s1"}]}})
    gone = json.dumps({"agents": {"abandoned": []}})
    out = _run(queue_bin, {"snapshot": abandoned,
                           "probe": {"effect": "rowGone", "id": "s1"}})
    assert out["LANDED"] == "true", "the old judge: already gone from live"
    out = _run(queue_bin, {"snapshot": abandoned,
                           "probe": {"effect": "rowGoneAnywhere", "id": "s1"}})
    assert out["LANDED"] == "false" and out["EVIDENCE"] == "false"
    out = _run(queue_bin, {"snapshot": gone,
                           "probe": {"effect": "rowGoneAnywhere", "id": "s1"}})
    assert out["LANDED"] == "true"
    client = _text("Client.swift")
    body = _enqueue(client)
    assert "if case .rowGone(let sid) = effect {" in body
    assert "effect = .rowGoneAnywhere(sessionId: sid)" in body


def test_duplicate_reads_the_payload_so_a_different_press_queues(queue_bin):
    """A true double-tap carries identical fields and is refused; a second
    reply with other words, a verdict on a second prompt, a `board_update`
    of the tool then the model, ▲ then ▼, autostart on then off each queue
    behind the first. The two answer verbs are keyed on `question_id`
    alone."""
    cases = [
        ("reply", {"session_id": "s", "text": "one"}, {"session_id": "s", "text": "two"}),
        ("permission_verdict", {"request_id": "r1", "behavior": "allow"},
         {"request_id": "r2", "behavior": "allow"}),
        ("board_update", {"card_id": "c", "tool": "codex"}, {"card_id": "c", "model": "x"}),
        ("board_update", {"card_id": "c", "effort": "low"}, {"card_id": "c", "effort": "high"}),
        ("board_update", {"card_id": "c", "model": "x"}, {"card_id": "c", "effort": "high"}),
        ("board_queue_move", {"card_id": "c", "before_id": "a"}, {"card_id": "c", "before_id": "b"}),
        ("set_board_autostart", {"enabled": "on"}, {"enabled": "off"}),
    ]
    for action, first, second in cases:
        rows = [_r("one", "s", state="queued", action=action, fields=first)]
        out = _run(queue_bin, {"scope": "s", "action": action, "fields": first,
                               "receipts": rows})
        assert out["DUP"] == "true", (action, "the same press twice")
        out = _run(queue_bin, {"scope": "s", "action": action, "fields": second,
                               "receipts": rows})
        assert out["DUP"] == "false", (action, "a different press")
    for action in ("answer_question", "answer_questions"):
        rows = [_r("one", "s", state="accepted", action=action,
                   fields={"question_id": "q1", "option_index": "0"})]
        out = _run(queue_bin, {"scope": "s", "action": action,
                               "fields": {"question_id": "q1", "option_index": "1"},
                               "receipts": rows})
        assert out["DUP"] == "true", (action, "the same dialog, another option")
        out = _run(queue_bin, {"scope": "s", "action": action,
                               "fields": {"question_id": "q2", "option_index": "0"},
                               "receipts": rows})
        assert out["DUP"] == "false", (action, "another dialog")
    client = _text("Client.swift")
    body = _block(client, "    func enqueue(action: String", 4200)
    assert "fields: fields, in: receipts.receipts" in body
    # The queue controls surface the queue's answer rather than dropping it.
    view = _text("BoardView.swift")
    assert "_ = await client.enqueue(" not in view
    queue = _text("BoardQueueGroup.swift")
    assert "_ = await client.enqueue(" not in queue
    controls = _block(queue, "    private func press(_ card: BoardCard, action: String", 600)
    assert "client.notePipeline(card.id, result.detail)" in controls


def test_a_drawn_refusal_is_read_and_ages_off_the_queue_list(queue_bin):
    """A queued press's refusal closes `.stuck` — the sender has no screen
    behind it — and `.stuck` never ages. Every screen that draws the note
    marks it read (`readQueueNote`: `.stuck` with the Mac's words →
    `.refused`, governed by `refusedShown`), **keeping** the record so it
    stays the subject's newest receipt: the card screen's plan-gate
    sentence cannot be swapped for an older refusal's stale words while
    Start sits armed (the audit's minor). A phone-authored STUCK row is
    left alone: nobody refused it, and RETRY is what it offers."""
    rows = _ledger(queue_bin, [
        {"op": "enqueue", "as": "a", "scope": "s1"},
        {"op": "refuse", "ref": "a", "detail": "Start needs an approved plan."},
        {"op": "read", "ref": "a"},
    ])
    assert rows["a"]["state"] == "refused", "read, and kept as the newest receipt"
    assert rows["a"]["lastError"] == "Start needs an approved plan."
    client = _text("Client.swift")
    assert "func clearQueueNote(" not in client
    reader = _block(client, "    func readQueueNote(for scope: String)", 300)
    assert "receipts.read(note.id)" in reader
    assert "receipts.remove(" not in reader
    card = _text("CardDetailView.swift")
    arrived = _block(card, "    private func noteArrived(_ queued: QueueNote?)", 1200)
    assert "client.readQueueNote(for: card.id)" in arrived
    assert "clearQueueNote" not in card
    # Read before the gate branches, so a plain refusal is read too.
    assert arrived.index("client.readQueueNote(for: card.id)") \
        < arrived.index("isPlanGateRefusal")
    for name, scope in (("AgentDetailView.swift", "agent.sessionId"),
                        ("AnswerBox.swift", "agent.sessionId"),
                        ("BoardQueueGroup.swift", "key")):
        assert f"client.readQueueNote(for: {scope})" in _text(name), name
    # Needs you reads through `AskPress`, which knows a parked answer's
    # refusal is the card's and every other press's the session's.
    assert _text("NeedsYouView.swift").count(
        "press.readNote(item, client: client)") == 2, "drawn, and changed"
    read = _block(_text("AskPress.swift"), "    func readNote(_ item:", 300)
    assert "client.readQueueNote(for: onCard ? item.cardId : Self.scope(item))" in read


def test_a_successful_poll_releases_the_transport_backoff(queue_bin):
    """A `.sent` press's hold is a transport backoff (`holdOff`); a poll
    that went through proves the transport back, so the hold ends and the
    next sweep re-takes it at poll cadence under the same attempt ceiling
    — a fresh `.queued` press on that scope no longer waits up to
    `backoffCap` behind it (the audit's minor)."""
    rows = _ledger(queue_bin, [
        {"op": "enqueue", "as": "sent", "scope": "s1"},
        {"op": "markSending", "ref": "sent"},
        {"op": "holdOff", "ref": "sent"},
        {"op": "enqueue", "as": "stuck", "scope": "s2"},
        {"op": "refuse", "ref": "stuck", "detail": "no"},
        {"op": "releaseHolds"},
    ])
    assert rows["sent"]["state"] == "sent" and rows["sent"]["heldUntil"] == 0
    assert rows["stuck"]["state"] == "stuck" and rows["stuck"]["heldUntil"] > 0
    client = _text("Client.swift")
    for site in [i for i in range(len(client)) if client.startswith("receipts.settled(against: snapshot,", i)]:
        assert "receipts.releaseHolds()" in client[site - 400:site], "released before settled"


def test_the_card_delete_label_wears_the_mark_while_queued():
    """The bar wears the queue's own word while a press is out, and
    "Removing" once the Mac took a Remove and the card is leaving."""
    card = _text("CardDetailView.swift")
    assert 'i.mark = client.queueMark(for: card.id).map { Receipt.spoken(mark: $0) } ?? ""' in card
    assert "i.removing = settlingHere" in card
    rule = _text("CardBarRule.swift")
    assert rule.index("if !i.mark.isEmpty") < rule.index('words: "Removing"')


def test_the_scope_is_resolved_in_one_place_for_both_routes():
    client = _text("Client.swift")
    assert len(re.findall(r"\bfunc scopeKey\(", client)) == 1
    assert "Self.scopeKey(" in _block(client, "    func enqueue(action: String", 4200)
    assert "Self.scopeKey(" in client[client.index("func post(action: String"):client.index("func quietPost(")]


def test_no_view_waits_on_a_refresh_after_a_press():
    for name in ("NeedsYouView.swift", "AnswerBox.swift",
                 "AgentDetailView.swift", "BoardView.swift",
                 "BoardQueueGroup.swift", "ShipView.swift"):
        assert "refreshAfterWrite" not in _text(name), name


def test_the_answer_box_no_longer_disables_on_a_press():
    box = _text("AnswerBox.swift")
    assert ".disabled(busy)" not in box
    assert "client.enqueue(" in box
    assert "client.post(" not in box
    assert "client.queueMark(for: agent.sessionId)" in box


def test_the_macs_words_are_read_on_arrival_not_only_on_change():
    """A refusal landing while the screen is not up never fires `.onChange`;
    every screen that draws a queue note also reads it in `.onAppear`."""
    box = _text("AnswerBox.swift")
    appear = box[box.index(".onAppear {"):]
    assert "takeNote()" in appear[:appear.index("}\n        }")]
    assert "client.queueNote(for: agent.sessionId)" in _block(
        box, "    private func takeNote()", 400)
    detail = _text("AgentDetailView.swift")
    assert ".onAppear { arrive() }" in detail
    arrive = _block(detail, "    private func arrive()", 900)
    assert "takeNote(client.queueNote(for: agent.sessionId))" in arrive
    card = _text("CardDetailView.swift")
    assert ".onAppear { noteArrived(client.queueNote(for: card.id)) }" in card


def test_a_delete_pops_its_screen_when_the_row_goes_not_when_the_press_is_written():
    """`ok` from `enqueue` means written down. The agent and card screens
    keep themselves up while the press is in play — a refusal from the
    Mac's re-check needs a screen to land on — and pop when the row or
    card is gone from the snapshot, or the mark leaves with no note."""
    detail = _text("AgentDetailView.swift")
    ask = _block(detail, "    private func askDelete()", 900)
    assert ('if await send(PhoneActions.deleteAgent, ["session_id": session]) {\n'
            '                    deleteQueued = true') in ask
    assert "dismiss()" not in ask
    helper = _block(detail, "    private func leaveDeletedDetail()", 600)
    assert "if !rowPresent { dismiss(); return }" in helper
    assert "client.queueNote(for: agent.sessionId) == nil" in helper
    assert "deleteQueued = false" in helper
    assert "leaveDeletedDetail()" in detail.split(
        ".onChange(of: outAction) { _, action in", 1)[1].split("}\n            .", 1)[0]
    card = _text("CardDetailView.swift")
    assert "if pop { dismiss() }" not in card
    assert "if pop { deleteQueued = true }" in card
    helper = _block(card, "    private func leaveDeletedCard()", 600)
    assert "if !cardIsLive { dismiss(); return }" in helper
    assert "client.queueNote(for: card.id) == nil" in helper
    assert ".onChange(of: cardIsLive) { _, _ in leaveDeletedCard() }" in card


def test_the_spoken_label_says_the_mark_that_is_drawn():
    """QUEUED is spoken "Queued", not "Sending"."""
    for name in ("AnswerBox.swift", "AgentDetailView.swift",
                 "CardDetailView.swift", "BoardQueueGroup.swift"):
        text = _text(name)
        code = "\n".join(line for line in text.splitlines()
                         if not line.lstrip().startswith("//"))
        assert '"Sending"' not in code, name
    assert _text("Receipts.swift").count("static func spoken(mark: String)") == 1


def test_a_refused_hide_keeps_the_macs_words():
    detail = _text("AgentDetailView.swift")
    helper = detail.split("private func leaveHiddenDetail()", 1)[1].split("var body:", 1)[0]
    assert helper.index("client.queueNote(for: agent.sessionId) == nil") \
        < helper.index('note = "The Mac still lists this thread;')


def test_the_agent_and_card_screens_send_through_the_queue():
    detail = _text("AgentDetailView.swift")
    assert "client.enqueue(" in detail
    # Rebuild & restart alone is synchronous: a banked rebuild would restart
    # the Mac on the phone's clock.
    assert "client.post(" not in detail.replace(
        "client.post(action: PhoneActions.rebuildApp)", "")
    assert detail.count("client.post(action: PhoneActions.rebuildApp)") == 1
    assert "private var busy: Bool { settlingHere || hideAccepted }" in detail
    card = _text("CardDetailView.swift")
    seam = _block(card, "    func send(_ action: String", 1400)
    # Save (the guarded revision) stays synchronous, and so does Move up /
    # Move down (`synchronous`, 13 Dec 2026: a banked reorder would land
    # against an order that has changed); the rest queue.
    assert 'if synchronous || fields["expected_revision"] != nil {' in seam
    assert "as: .reorder, synchronous: true" in card
    assert card.count("synchronous: true") == 1
    assert "client.post(" in seam and "client.enqueue(" in seam
    # The one other: Not quite on the outcome, whose reply the screen reads.
    assert card.count("client.post(") == 2
    assert "var sending: Bool { settlingHere }" in card
    # The plan gate is read off the receipt, once per press.
    assert "private func noteArrived(_ queued: QueueNote?)" in card
    assert "queued.id != readNote" in card


def test_needs_you_queues_each_dismiss_under_its_own_subject():
    press = _text("AskPress.swift")
    send = _block(press, "    private func send(_ batch: [Dismissal]", 700)
    assert "client.enqueueHeld(action: PhoneActions.inboxAck" in send
    assert "scope: row.scope" in send
    assert "refreshAfterWrite" not in press
    for name in ("AskPress.swift", "NeedsYouView.swift"):
        assert "client.post(" not in _text(name)


def test_the_queue_stage_queues_its_presses_and_reads_the_queue_note():
    """The limit and the queue's own presses queue from `PhoneQueueGroup`, the
    switch from the Board's menu. Start a whole project stays on the
    synchronous `post`: its 200's `detail` is the Mac's report of what started
    and what was left alone, which a queue cannot carry back."""
    view = _text("BoardView.swift")
    group = _text("BoardQueueGroup.swift")
    assert group.count("client.enqueue(") == 2
    assert "PhoneActions.boardQueueMove" in group
    assert "PhoneActions.setBoardParallelRoot" in group
    assert "PhoneActions.boardUnqueue" in view
    assert "PhoneActions.setBoardAutostart" in view
    assert "client.queueNote(for: key)?.text ?? client.pipelineNotices[key]" in group
    start = _block(view, "    private func startProject(_ root: String)", 500)
    assert "client.post(" in start
    assert "action: PhoneActions.boardStartProject" in start
    assert "result.detail" in start
    assert "client.writeInFlight(" not in view
    assert "client.beginSettlingPreference(key, want: want)" in view
    assert "client.beginSettlingPreference(key, want: want)" in group
    client = _text("Client.swift")
    backstop = _block(client, "    func beginSettlingPreference(", 1400)
    assert "if self.queueNote(for: key) != nil {" in backstop
    assert backstop.index("self.endSettlingPreference(key)") \
        < backstop.index("Self.preferenceUnsettledNotice")


def test_the_outbox_treats_the_queue_dedupe_as_transport_shaped():
    outbox = _text("Outbox.swift")
    start = outbox.index("static let transportSentences")
    block = outbox[start:outbox.index("]", start)]
    assert "PhoneClient.queuedTwiceRefusal" in block


def test_the_profile_screen_draws_the_queue_oldest_first():
    profile = _text("ProfileView.swift")
    # Since step 10b the queue stands in the not-sent sheet alone.
    assert "PressQueueRows(" in _text("PhoneTopBar.swift")
    assert "receipts.queueRows" in profile
    assert "receipt.statusWord" in profile
    # RETRY on a press that has not gone yet, or is going out right now, is
    # a no-op, never a second copy; DISCARD waits for a transmit to end.
    assert "guard receipt.state != .queued,\n" \
           "                                  receipt.state != .sending else { return }" in profile
    assert "|| receipt.state == .sending)" in profile
    receipts = _text("Receipts.swift")
    ledger_retry = _block(receipts, "    func retry(_ id: String", 700)
    assert "receipts[index].state != .sending" in ledger_retry


def test_the_contract_names_the_rule():
    doc = (ROOT / "docs" / "phone-contract.md").read_text()
    assert doc.count("A press is queued, not awaited") == 1
    assert "queuedTwiceRefusal" in doc


def test_a_save_the_store_had_nothing_to_change_lands_at_the_number_the_mac_names(queue_bin):
    """Seen 21 Sep 2026, three times on one card: a save whose field the
    store already held was accepted (200) with the card's revision
    unmoved, so `.cardRevision(atLeast: expected + 1)` never showed and
    the press went STUCK — and RETRY sent the same words to the same
    result. `accept(_:revision:)` lowers the expected number to the one
    the reply carried, so the next frame closes the record; a reply that
    names the stepped number (a real change) leaves the effect alone."""
    held = json.dumps({"board": {"available": True, "cards": [
        {"id": "c1", "column_name": "done", "revision": 9}]}})
    rows = _ledger(queue_bin, [
        {"op": "open", "as": "noop", "scope": "c1", "action": "board_update",
         "atLeast": "10"},
        {"op": "markSending", "ref": "noop"},
        {"op": "accept", "ref": "noop", "revision": "9"},
        {"op": "settled"},
    ], snapshot=held)
    assert rows["noop"]["state"] == "done", rows["noop"]
    # A real change: the reply names 10, the frame still says 9 — not yet.
    rows = _ledger(queue_bin, [
        {"op": "open", "as": "real", "scope": "c1", "action": "board_update",
         "atLeast": "10"},
        {"op": "markSending", "ref": "real"},
        {"op": "accept", "ref": "real", "revision": "10"},
        {"op": "settled"},
    ], snapshot=held)
    assert rows["real"]["state"] == "accepted", rows["real"]
    # No revision on the reply (an older Mac): the rule is untouched.
    rows = _ledger(queue_bin, [
        {"op": "open", "as": "old", "scope": "c1", "action": "board_update",
         "atLeast": "10"},
        {"op": "markSending", "ref": "old"},
        {"op": "accept", "ref": "old"},
        {"op": "settled"},
    ], snapshot=held)
    assert rows["old"]["state"] == "accepted", rows["old"]


def test_an_acknowledgement_of_an_item_already_gone_closes_done_not_refused(queue_bin):
    """`inbox_ack`'s "not waiting on you" / "changed or already gone" say
    the press's goal is already met — the item was cleared by Dismiss
    all, by the Mac, by the row moving on. Drawn REFUSED with RETRY they
    filled the queue with red rows nobody could act on (21 Sep 2026).
    Every other refusal keeps its state and its words."""
    rows = _ledger(queue_bin, [
        {"op": "enqueue", "as": "gone", "scope": "s1", "action": "inbox_ack"},
        {"op": "markSending", "ref": "gone"},
        {"op": "refuse", "ref": "gone", "detail": "that item is not waiting on you"},
        {"op": "enqueue", "as": "moved", "scope": "s2", "action": "inbox_ack"},
        {"op": "markSending", "ref": "moved"},
        {"op": "refuse", "ref": "moved",
         "detail": "that item has changed or is already gone"},
        {"op": "enqueue", "as": "other", "scope": "s3", "action": "inbox_ack"},
        {"op": "markSending", "ref": "other"},
        {"op": "refuse", "ref": "other", "detail": "that item cannot be acknowledged"},
    ])
    assert rows["gone"]["state"] == "done" and rows["gone"]["lastError"] == ""
    assert rows["moved"]["state"] == "done" and rows["moved"]["lastError"] == ""
    assert rows["other"]["state"] == "stuck"
    assert rows["other"]["lastError"] == "that item cannot be acknowledged"


def test_a_refusal_the_mac_names_already_closes_done_and_a_busy_one_keeps_its_kind(queue_bin):
    """`refusal_code: already` generalises the two-sentence literal list from
    the daemon's side; any other kind rides the record so the card screen can
    offer Retry for it."""
    rows = _ledger(queue_bin, [
        {"op": "enqueue", "as": "done", "scope": "s1", "action": "board_dispatch"},
        {"op": "markSending", "ref": "done"},
        {"op": "refuse", "ref": "done", "detail": "this card is already being worked on",
         "refusal": "already"},
        {"op": "enqueue", "as": "busy", "scope": "s2", "action": "board_dispatch"},
        {"op": "markSending", "ref": "busy"},
        {"op": "refuse", "ref": "busy", "detail": "2 sessions are already starting",
         "refusal": "busy"},
    ])
    assert rows["done"]["state"] == "done" and rows["done"]["lastError"] == ""
    assert rows["busy"]["state"] == "stuck"
    assert rows["busy"]["lastError"] == "2 sessions are already starting"


def test_the_goal_met_sentences_are_the_macs_own():
    """Byte for byte `inbox_ack.py`'s two refusals, and both accept sites
    hand the ledger the reply's revision."""
    import sys
    sys.path.insert(0, str(ROOT / "host"))
    from dark_army_daemon import inbox_ack
    receipts = _text("Receipts.swift")
    block = _block(receipts, "static let goalMetRefusals", 400)
    assert f'"{inbox_ack.INBOX_ACK_MISSING_REFUSAL}"' in block
    assert f'"{inbox_ack.INBOX_ACK_STALE_REFUSAL}"' in block
    client = _text("Client.swift")
    assert client.count("receipts.accept(mark, revision: parsed.revision)") == 2
    assert "receipts.accept(mark)" not in client


# --- the question queue: one question, one subject ------------------------------


def _queue_snapshot(*items: dict, mission: bool = True) -> str:
    if not mission:
        return "{}"
    return json.dumps({"mission": {
        "available": True,
        "chief_asks": [{"question": "q", "options": [{"label": "a"}], **i}
                       for i in items]}})


def _press(name: str, ask: str, **more) -> dict:
    return {"op": "queuePress", "as": name, "id": ask, **more}


def _queue_run(binary, script, snapshot=None):
    out = _run(binary, {"script": script,
                        "snapshot": snapshot if snapshot is not None else
                        _queue_snapshot(*[{"id": str(i)} for i in range(1, 6)])})
    return out, {row["name"]: row for row in json.loads(out["LEDGER"])}


def test_five_answers_are_accepted_at_once_and_go_in_order(queue_bin):
    script = [_press(f"a{i}", str(i), option="1") for i in range(1, 6)]
    script += [{"op": "sendNext", "as": str(i)} for i in range(1, 6)]
    out, rows = _queue_run(queue_bin, script)
    assert [out[f"DUPPRESS:a{i}"] for i in range(1, 6)] == ["false"] * 5
    assert [out[f"SENT:{i}"] for i in range(1, 6)] == [
        f"queue:{i}" for i in range(1, 6)]
    assert len(rows) == 5


def test_a_second_option_on_one_question_is_refused_not_a_second_question(queue_bin):
    out, rows = _queue_run(queue_bin, [
        _press("a", "1", option="1"), _press("b", "1", option="2"),
        _press("c", "2", option="2")])
    assert (out["DUPPRESS:a"], out["DUPPRESS:b"], out["DUPPRESS:c"]) == (
        "false", "true", "false")
    assert set(rows) == {"a", "c"}


def test_an_accepted_answer_still_holds_its_question(queue_bin):
    out, rows = _queue_run(queue_bin, [
        _press("a", "1", option="1"), {"op": "markSending", "ref": "a"},
        {"op": "accept", "ref": "a"}, _press("b", "1", option="2")])
    assert out["DUPPRESS:b"] == "true"
    assert rows["a"]["state"] == "accepted"


@pytest.mark.parametrize("end,listed,landed", [
    ("answered", [], True),
    ("answered", [{"id": "a"}], False),
    ("answered", [{"id": "a", "snoozed_until": 9}], False),
    ("snoozed", [], True),
    ("snoozed", [{"id": "a", "snoozed_until": 9}], True),
    ("snoozed", [{"id": "a"}], False),
    ("awake", [], True),
    ("awake", [{"id": "a"}], True),
    ("awake", [{"id": "a", "snoozed_until": 9}], False),
])
def test_a_queue_press_lands_against_the_macs_list(queue_bin, end, listed, landed):
    out = _run(queue_bin, {"probe": {"effect": "queueItem", "id": "a", "extra": end},
                           "snapshot": _queue_snapshot(*listed)})
    assert out["LANDED"] == str(landed).lower()
    # Never dropped unsent, whatever the list says.
    assert out["EVIDENCE"] == "false"


def test_a_group_lands_when_no_member_is_listed(queue_bin):
    probe = {"effect": "queueItem", "id": "a,b", "extra": "answered"}
    for listed, landed in (([{"id": "c"}], "true"), ([{"id": "b"}], "false")):
        out = _run(queue_bin, {"probe": probe,
                               "snapshot": _queue_snapshot(*listed)})
        assert out["LANDED"] == landed, listed


def test_a_picture_without_the_mission_section_proves_nothing(queue_bin):
    out = _run(queue_bin, {"probe": {"effect": "queueItem", "id": "a",
                                     "extra": "answered"},
                           "snapshot": _queue_snapshot(mission=False)})
    assert (out["LANDED"], out["EVIDENCE"]) == ("false", "false")


def test_a_group_press_names_its_bulk_members(queue_bin):
    snap = _queue_snapshot({"id": "1", "group": "G", "group_bulk": True},
                           {"id": "2", "group": "G", "group_bulk": True},
                           {"id": "3", "group": "H", "group_bulk": True})
    _, rows = _queue_run(queue_bin, [
        {"op": "queuePress", "as": "g", "group": "G"}], snap)
    assert rows["g"]["scope"] == "queue-group:G"
    assert 'memberIds: ["1", "2"]' in rows["g"]["effect"]


def test_past_the_window_both_queue_verbs_stop(queue_bin):
    late = str(int(time.time()) + 2000)
    out, _ = _queue_run(queue_bin, [
        _press("a", "1", option="1"),
        _press("s", "2", choice="hour", action="chief_queue_snooze"),
        {"op": "staleStop", "ref": "a", "now": late},
        {"op": "staleStop", "ref": "s", "now": late}])
    assert out["STALE:a"].startswith("Too long ago to send safely")
    assert out["STALE:s"].startswith("Too long ago to send safely")


def test_a_refusal_on_the_third_leaves_the_other_four_alone(queue_bin):
    script = [_press(f"a{i}", str(i), option="1") for i in range(1, 6)]
    script += [{"op": "markSending", "ref": "a3"},
               {"op": "refuse", "ref": "a3", "detail": "no terminal"}]
    _, rows = _queue_run(queue_bin, script)
    assert rows["a3"]["state"] == "stuck"
    assert rows["a3"]["lastError"] == "no terminal"
    for name in ("a1", "a2", "a4", "a5"):
        assert (rows[name]["state"], rows[name]["lastError"]) == ("queued", "")


def test_a_new_press_replaces_the_failed_one(queue_bin):
    _, rows = _queue_run(queue_bin, [
        _press("a", "1", option="1"), {"op": "markSending", "ref": "a"},
        {"op": "refuse", "ref": "a", "detail": "no terminal"},
        _press("o", "2", option="1"), {"op": "markSending", "ref": "o"},
        {"op": "refuse", "ref": "o", "detail": "no terminal"},
        _press("b", "1", option="2")])
    assert set(rows) == {"o", "b"}


@pytest.mark.parametrize("listed,state", [([], "done"), ([{"id": "1"}], "accepted")])
def test_no_longer_waiting_is_done_only_when_the_item_is_gone(
        queue_bin, listed, state):
    _, rows = _queue_run(queue_bin, [
        _press("a", "1", option="1"), {"op": "markSending", "ref": "a"},
        {"op": "refuse", "ref": "a",
         "detail": "that question is no longer waiting"},
        {"op": "settled"}], _queue_snapshot(*listed))
    assert rows["a"]["state"] == state


def test_a_lost_reply_fails_only_on_a_picture_asked_for_afterwards(queue_bin):
    refused = [_press("a", "1", option="1"), {"op": "markSending", "ref": "a"},
               {"op": "refuse", "ref": "a", "now": "1000",
                "detail": "that question is no longer waiting"}]
    listed = _queue_snapshot({"id": "1"})
    for asked in ("0", "999"):
        _, rows = _queue_run(queue_bin, refused + [
            {"op": "settled", "askedAt": asked, "now": "1100"}], listed)
        assert rows["a"]["state"] == "accepted", asked
    _, rows = _queue_run(queue_bin, refused + [
        {"op": "settled", "askedAt": "1050", "now": "1100"}], listed)
    assert rows["a"]["state"] == "stuck"
    assert rows["a"]["lastError"].startswith("The Mac still lists this question")
    assert rows["a"]["statusWord"] == "STUCK"


def test_a_second_option_on_a_lost_reply_is_a_duplicate(queue_bin):
    out, rows = _queue_run(queue_bin, [
        _press("a", "1", option="1"), {"op": "markSending", "ref": "a"},
        {"op": "refuse", "ref": "a",
         "detail": "that question is no longer waiting"},
        _press("b", "1", option="2")])
    assert out["DUPPRESS:b"] == "true" and set(rows) == {"a"}


@pytest.mark.parametrize("sends,state", [(1, "stuck"), (2, "accepted")])
def test_a_group_refusal_waits_only_on_a_resend(queue_bin, sends, state):
    """On a first send nothing went out, so the press fails at once."""
    script = [{"op": "queuePress", "as": "g", "group": "G"},
              {"op": "markSending", "ref": "g"}]
    if sends == 2:
        script += [{"op": "holdOff", "ref": "g"},
                   {"op": "markSending", "ref": "g"}]
    script.append({"op": "refuse", "ref": "g",
                   "detail": "nothing in that group can be answered together"})
    _, rows = _queue_run(queue_bin, script, _group("1", "2"))
    assert (rows["g"]["attempts"], rows["g"]["state"]) == (sends, state)


def test_the_queue_list_names_no_scope_as_a_subject(queue_bin):
    _, rows = _queue_run(queue_bin, [
        _press("a", "1", option="1"),
        {"op": "queuePress", "as": "g", "group": "G"}])
    assert {r["subject"] for r in rows.values()} == {""}


def test_an_effect_from_a_newer_file_reads_as_none():
    text = _text("Receipts.swift")
    assert "(try? c.decode(ReceiptEffect.self, forKey: .effect)) ?? .none" in text


def test_the_queue_view_holds_no_shared_flag_and_never_awaits_a_post():
    view = _text("ChiefAgent.swift")
    assert "var sending = false" not in view
    assert "disabled(sending" not in view
    assert "client.post(" not in view
    assert "client.enqueue(" in view


def test_both_surfaces_answer_under_the_questions_own_scope():
    client = _text("Client.swift")
    key = _block(client, "private static func scopeKey(", 700)
    assert "ReceiptLedger.queueScope(" in key
    assert "ReceiptLedger.queueScope(" in _text("ChatCardPhoneView.swift")
    assert "ReceiptLedger.queueBaseline(" in _block(
        client, "private func write(action: String", 4200)


# --- a group press: partly refused, grown, or overtaken ------------------------


def _group(*ids):
    return _queue_snapshot(*[{"id": i, "group": "G", "group_bulk": True}
                             for i in ids])


_GROUP = {"op": "queuePress", "as": "g", "group": "G"}


def test_a_partly_refused_group_fails_at_once_with_the_macs_reason(queue_bin):
    _, rows = _queue_run(queue_bin, [
        _GROUP, {"op": "markSending", "ref": "g"},
        {"op": "accept", "ref": "g", "detail": "answered 1; no terminal"}],
        _group("1", "2"))
    assert (rows["g"]["state"], rows["g"]["lastError"]) == ("stuck", "no terminal")


def test_a_wholly_answered_group_is_accepted(queue_bin):
    _, rows = _queue_run(queue_bin, [
        _GROUP, {"op": "markSending", "ref": "g"},
        {"op": "accept", "ref": "g", "detail": "answered 2"}], _group("1", "2"))
    assert rows["g"]["state"] == "accepted"


def test_a_question_pressed_on_its_own_leaves_the_failed_group(queue_bin):
    _, rows = _queue_run(queue_bin, [
        _GROUP, {"op": "markSending", "ref": "g"},
        {"op": "refuse", "ref": "g", "detail": "no terminal"},
        _press("a", "1", option="2")], _group("1", "2"))
    assert 'memberIds: ["2"]' in rows["g"]["effect"]


def test_a_refusal_read_by_the_card_still_closes_done_once_gone(queue_bin):
    _, rows = _queue_run(queue_bin, [
        _press("a", "1", option="1"), {"op": "markSending", "ref": "a"},
        {"op": "refuse", "ref": "a",
         "detail": "that question is no longer waiting"},
        {"op": "read", "ref": "a"}, {"op": "settled"}], _queue_snapshot())
    assert rows["a"]["state"] == "done"


def test_an_answer_in_play_blocks_a_direct_press(queue_bin):
    out, _ = _queue_run(queue_bin, [
        _press("a", "3", option="1"), _GROUP,
        {"op": "inPlay", "id": "3"}, {"op": "inPlay", "id": "1"},
        {"op": "inPlay", "id": "9"}],
        _queue_snapshot({"id": "1", "group": "G", "group_bulk": True},
                        {"id": "3"}))
    assert (out["INPLAY:3"], out["INPLAY:1"], out["INPLAY:9"]) == (
        "true", "true", "false")


def test_a_question_joining_after_the_tap_stops_the_group(queue_bin):
    out, _ = _queue_run(queue_bin, [
        _GROUP,
        {"op": "grew", "ref": "g", "as": "same", "later": _group("1", "2")},
        {"op": "grew", "ref": "g", "as": "fewer", "later": _group("2")},
        {"op": "grew", "ref": "g", "as": "joined", "later": _group("2", "3")}],
        _group("1", "2"))
    assert (out["GREW:same"], out["GREW:fewer"], out["GREW:joined"]) == (
        "false", "false", "true")


def test_the_sender_and_the_direct_press_hold_those_rules():
    client = _text("Client.swift")
    sender = client[client.index("func flushReceipts() async"):
                    client.index("func retryReceipt(")]
    assert sender.index("await readyQueueGroup(") \
        < sender.index("receipts.markSending(")
    assert "if ready != true { continue }" in sender
    check = _block(client, "private func readyQueueGroup(", 900)
    assert check.index("await refreshAfterWrite()") \
        < check.index("ReceiptLedger.queueGroupGrew(")
    body = client[client.index("func post(action: String"):client.index("func quietPost(")]
    assert body.index("ReceiptLedger.queueAnswerInPlay(") \
        < body.index("receipts.open(")
    assert body.count("await refreshBeforePartial(") == 2


def test_a_group_names_its_questions_before_face_id_is_asked():
    body = _enqueue(_text("Client.swift"))
    assert body.index("let atTap = snapshot") \
        < body.index("RemoteAuth.shared.authorize()") \
        < body.index("write(action: action")
    assert "atTap: atTap" in body
    written = _block(_text("Client.swift"), "private func write(action: String", 4200)
    assert "ReceiptLedger.queueBaseline(" in written
    assert "fields: fields, in: atTap)" in written


def test_a_discarded_group_press_is_not_sent_after_the_read():
    check = _block(_text("Client.swift"), "private func readyQueueGroup(", 900)
    read = check.index("await refreshAfterWrite()")
    again = check.index("receipts.receipts.first(where: { $0.id == receipt.id })")
    assert read < again < check.index("ReceiptLedger.queueGroupGrew(")
    assert "still.state == .queued || still.state == .sent else { return false }" \
        in check


def test_a_resent_group_says_it_was_not_sent_again(queue_bin):
    out, _ = _queue_run(queue_bin, [{"op": "grewWords", "attempts": "0"},
                                    {"op": "grewWords", "attempts": "1"}])
    assert "so nothing was sent" in out["WORDS4:0"]
    assert "so it was not sent again" in out["WORDS4:1"]


def test_a_direct_press_does_not_promise_its_option_will_go():
    client = _text("Client.swift")
    body = client[client.index("func post(action: String"):client.index("func quietPost(")]
    guarded = body[body.index("ReceiptLedger.queueAnswerInPlay("):][:400]
    assert "Self.answerInPlayRefusal" in guarded
    assert '"An answer to this question is already being sent."' in client


@pytest.mark.parametrize("listed,state", [(("2",), "stuck"), ((), "done"),
                                          (("9",), "done")])
def test_a_failed_group_closes_once_none_of_its_questions_is_listed(
        queue_bin, listed, state):
    later = _group(*listed)
    _, rows = _queue_run(queue_bin, [
        _GROUP, {"op": "markSending", "ref": "g"},
        {"op": "accept", "ref": "g", "detail": "answered 1; no terminal"},
        {"op": "settledOn", "later": later}], _group("1", "2"))
    assert rows["g"]["state"] == state


# --- a link sent to Magpie ---------------------------------------------------------


def _magpie_snapshot(*ids: str, takes: bool = True, enabled: bool = True,
                     section: bool = True) -> str:
    if not section:
        return json.dumps({"generated_at": 5})
    return json.dumps({"generated_at": 5, "magpie": {
        "supported": True, "enabled": enabled, "installed": True,
        "takes_send_id": takes,
        "sends": [{"id": "s-" + i, "send_id": i, "url": "https://x.example/" + i,
                   "state": "waiting"} for i in ids]}})


def _link(name: str, send_id: str) -> dict:
    return {"op": "magpiePress", "as": name, "sendId": send_id,
            "url": "https://x.example/" + send_id}


def test_two_links_have_two_scopes_and_go_in_order(queue_bin):
    out = _run(queue_bin, {"script": [
        _link("a", "one"), _link("b", "two"),
        {"op": "sendNext", "as": "first"}, {"op": "sendNext", "as": "second"},
    ], "snapshot": _magpie_snapshot()})
    rows = {r["name"]: r for r in json.loads(out["LEDGER"])}
    assert (rows["a"]["scope"], rows["b"]["scope"]) == ("magpie:one", "magpie:two")
    assert out["DUPPRESS:a"] == "false" and out["DUPPRESS:b"] == "false"
    assert out["SENT:first"] == "magpie:one"
    assert out["SENT:second"] == "magpie:two"
    assert rows["a"]["subject"] == ""


def test_the_same_link_already_on_its_way_is_named(queue_bin):
    out = _run(queue_bin, {"script": [
        _link("a", "one"),
        {"op": "magpiePress", "as": "b", "sendId": "two",
         "url": "https://x.example/one"},
    ], "snapshot": _magpie_snapshot()})
    assert out["WAYPRESS:a"] == "false" and out["WAYPRESS:b"] == "true"


@pytest.mark.parametrize("takes,replays_never", [(True, "false"), (False, "true")])
def test_a_lost_reply_is_resent_only_where_the_mac_knows_the_id(
        queue_bin, takes, replays_never):
    out = _run(queue_bin, {"script": [
        _link("a", "one"), {"op": "markSending", "ref": "a"},
        {"op": "holdOff", "ref": "a"}, {"op": "replays", "ref": "a"},
    ], "snapshot": _magpie_snapshot(takes=takes)})
    assert out["NEVER:a"] == replays_never


@pytest.mark.parametrize("kwargs,landed", [
    ({"ids": ["one"]}, True),
    ({"ids": ["two"]}, False),
    ({"ids": [], "section": False}, False),
    ({"ids": ["one"], "enabled": False}, False),
])
def test_a_link_lands_by_its_id(queue_bin, kwargs, landed):
    ids = kwargs.pop("ids")
    out = _run(queue_bin, {"probe": {"effect": "magpieSent", "id": "one"},
                           "snapshot": _magpie_snapshot(*ids, **kwargs)})
    assert out["LANDED"] == ("true" if landed else "false")
    assert out["EVIDENCE"] == out["LANDED"]


def test_past_the_window_a_link_stops(queue_bin):
    out = _run(queue_bin, {"script": [
        _link("a", "one"),
        {"op": "staleStop", "ref": "a", "now": str(time.time() + 1000)},
    ], "snapshot": _magpie_snapshot()})
    assert "Too long ago" in out["STALE:a"]


def test_an_accepted_link_never_goes_stuck(queue_bin):
    """It reached the Mac: drawn as Sent, never as a failure to try again."""
    out = _ledger(queue_bin, [
        _link("a", "one"), {"op": "markSending", "ref": "a"},
        {"op": "accept", "ref": "a"},
        {"op": "settledOn", "later": _magpie_snapshot("one")},
    ], snapshot=_magpie_snapshot())
    assert out["a"]["state"] == "done"


def test_a_given_up_link_the_mac_lists_closes_done(queue_bin):
    out = _ledger(queue_bin, [
        _link("a", "one"), {"op": "gaveUp", "ref": "a"},
        {"op": "settledOn", "later": _magpie_snapshot("one")},
    ], snapshot=_magpie_snapshot())
    assert out["a"]["state"] == "done"
