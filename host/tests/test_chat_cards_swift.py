"""The Swift half of the chat cards: the daemon's shapes decode, the queue
match, the updates line and the answer hold behave, and both views answer
through the question queue alone."""

import asyncio
import json
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import chat_cards, chat_names, chief, paths
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from tests import swift_build

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "panel" / "Sources" / "BobPanel"
PHONE = REPO / "ios" / "BobPhone"

ASK = (f"## Work done\n\nDone a12a456f, not pushed.\n\n{chief.ASK_MARKER} What next?\n"
       "1. Finish off (recommended) \u2014 nothing more\n2. Push this \u2014 push\n")
SHAPED = {
    "briefing": chat_cards.shape_of("user", chief.render(
        [chief.ask_line("mission", ASK, "Alpha"), "\u2713 Done: A (p)"])),
    "handoff": chat_cards.shape_of("user", chief.delegation_text(
        "mission", "Do it. 1. one 2. two")),
    "milestone": chat_cards.shape_of("user", chief.coordination_text(
        "decision", "A card", "abc", ask="Which?")),
    "question": chat_cards.shape_of("agent", ASK, False, chat_cards.Context(
        who="Lead Agents (Alpha)")),
    "report": chat_cards.shape_of("agent", "## Work done\n\nmerged as a12a456f"),
}
#: A question on the line below its marker, opening with emphasis: the
#: briefing row and the queue's words must still be one question.
OWN_LINE = ["**Push it now?**", "**Now** or later?", "_forget_session: keep it?",
            "Keep _this_", "**Ship**"]


def _own_line(question):
    words = f"Done.\n\n{chief.ASK_MARKER}\n{question}\n1. Yes\n2. No\n"
    row = chat_cards.shape_of("user", chief.render(
        [chief.ask_line("mission", words, "Alpha")]))["rows"][0]
    return [row["ask"], chief.parse_ask(words)["question"]]


#: A question naming a card by its code: the chat's shape and the queue's item
#: go through the same rule, so the buttons stay (`chat_names`).
NAMED_ASK = (f"Done.\n\n{chief.ASK_MARKER} Ship 3751d995 now?\n"
             "1. Yes\n2. No\n")


def _names(code):
    return {"3751d995": "Queue names"}.get(code)


def _named():
    context = chat_cards.Context(names=_names, who="Lead Agents (Alpha)")
    question = chat_cards.shape_of("agent", NAMED_ASK, False, context)
    row = chat_cards.shape_of("user", chief.render(
        [chief.ask_line("mission", NAMED_ASK, "Alpha")]), False,
        context)["rows"][0]
    wire = chat_names.card_names(
        chief.parse_ask(NAMED_ASK)["question"], _names)
    return [question["question"], row["ask"], wire]


def _orders(folder, monkeypatch):
    """The daemon's own two surfaces for a card off the board that is renamed
    while its question is open: the chat read first, then the queue read first.
    `[chat question, briefing row ask, queue question]` for each."""
    monkeypatch.setattr(paths, "CHIEF_QUEUE_PATH", folder / "chief-queue.json")
    ident = "3751d995" + "a" * 24
    out = []
    for chat_first in (True, False):
        store = BoardStore(folder / f"board-{int(chat_first)}.db")
        store.connect()
        made, detail = store.create({"title": "Queue names", "root": "/tmp/p",
                                     "project": "p"})
        assert made, detail
        store._conn.execute("UPDATE cards SET id = ? WHERE id = ?",
                            (ident, made["id"]))
        store._conn.commit()
        d = BobDaemon(sessions_path=folder / "sessions.json")
        d._board, d._board_state = store, {"cards": []}
        d._chief_state()["open_asks"] = [{
            "id": "n", "question": chief.parse_ask(NAMED_ASK)["question"],
            "source": "delegate", "lane": "blocking", "at": 1.0}]

        def chat():
            context = d._chat_card_context()
            question = chat_cards.shape_of("agent", NAMED_ASK, False, context)
            row = chat_cards.shape_of("user", chief.render(
                [chief.ask_line("mission", NAMED_ASK, "Alpha")]), False,
                context)["rows"][0]
            return [question["question"], row["ask"]]

        def queue():
            asyncio.run(d._queue_names_read())
            return d.chief_asks_snapshot()[0]["question"]

        first = chat() if chat_first else queue()
        d._board_state = {"cards": [{"id": ident, "title": "Renamed"}]}
        second = queue() if chat_first else chat()
        chats, wire = (first, second) if chat_first else (second, first)
        out.append([*chats, wire])
        store.close()
    return out


BAD = [None, 3, "question", {}, {"kind": "poster"}, {"kind": "question", "options": 4},
       {"kind": "briefing", "rows": [{"needs": "yes"}]}]

HARNESS = r'''
let payload = #"""
__PAYLOAD__
"""#
let root = try! JSONSerialization.jsonObject(with: Data(payload.utf8)) as! [String: Any]
var out: [String: Any] = [:]
var kinds: [String: String] = [:]
for (name, object) in root["good"] as! [String: Any] {
    kinds[name] = CommChat.shape(fromJSON: object)?.kind.rawValue ?? "nil"
}
out["kinds"] = kinds
out["bad"] = (root["bad"] as! [Any]).map {
    CommChat.shape(fromJSON: $0 is NSNull ? nil : $0) == nil
}
let briefing = CommChat.shape(fromJSON: (root["good"] as! [String: Any])["briefing"])!
let question = CommChat.shape(fromJSON: (root["good"] as! [String: Any])["question"])!
out["lead"] = briefing.rows[0].lead
let header = CommChat.cardHeader(briefing.rows)
out["header"] = [header.needs, header.updates]

typealias E = CommChat.QueueEntry
let options = [CommChat.ShapeOption(label: "Finish off (recommended)")]
let mine = E(id: "a", who: "Lead Agents (Alpha)", question: "What next?", options: options)
let twin = E(id: "b", who: "Lead Agents (Bravo)", question: "What next?", options: options)
let parts = E(id: "c", who: "Lead Agents (Alpha)", question: "What next?", options: options, parts: 2)
func match(_ q: String, _ who: String, _ prefix: Bool, _ list: [E]) -> String {
    CommChat.queueMatch(question: q, who: who, prefix: prefix, among: list)?.id ?? ""
}
out["match"] = [
    match(question.question, question.who, false, [mine]),
    match(question.question, question.who, false, [twin]),
    match(question.question, question.who, false, [mine, twin]),
    match(question.question, "", false, [mine]),
    match(briefing.rows[0].ask, "Lead Agents (Alpha)", true, [mine, twin]),
    match("What next?", mine.who, false, [mine, mine]),
    match("What next? Please", mine.who, false, [mine]),
    match("What next?", mine.who, false, [parts]),
    match("What next?", mine.who, false, []),
    match("", mine.who, true, [mine]),
]
let copy = E(id: "e", who: "Lead Agents (Alpha)", question: "What next?", options: options)
let bare = E(id: "d", who: "Lead Agents (Alpha)", question: "What next?", options: [])
func said(_ q: String, _ list: [E]) -> String {
    CommChat.unmatchedLine(question: q, who: mine.who, prefix: false, among: list)
}
func asked(_ id: Int, _ shape: CommChat.Shape?) -> CommChat.Bubble {
    CommChat.Bubble(id: id, role: .agent, text: "t", shape: shape, ts: 0, lastSeq: id)
}
let chat = [asked(1, question), asked(2, nil), asked(3, briefing), asked(4, nil)]
out["open"] = [1, 3, 4].map { id in
    CommChat.openEntries([mine, twin], after: id, in: chat).map(\.id)
}
out["unmatched"] = [
    said("What next?", [bare]),
    said("What next?", [mine, copy]),
    said("What next?", [parts]),
    said("What next?", []),
    said("Something else?", [mine]),
]
out["written"] = briefing.rows[0].options.map(\.label)
out["ownLine"] = (root["ownLine"] as! [[String]]).map { pair in
    let item = E(id: "o", who: "Lead Agents (Alpha)", question: pair[1], options: options)
    return [match(pair[0], "Lead Agents (Alpha)", true, [item]),
            match(pair[1], "Lead Agents (Alpha)", false, [item])]
}
out["named"] = (root["named"] as! [String]).enumerated().dropLast().map { at, words in
    let wire = (root["named"] as! [String])[2]
    let item = E(id: "n", who: "Lead Agents (Alpha)", question: wire, options: options)
    return match(words, "Lead Agents (Alpha)", at == 1, [item])
}
out["orders"] = (root["orders"] as! [[String]]).map { words in
    let item = E(id: "n", who: "Lead Agents (Alpha)", question: words[2], options: options)
    return [match(words[0], "Lead Agents (Alpha)", false, [item]),
            match(words[1], "Lead Agents (Alpha)", true, [item])]
}
out["label"] = CommChat.optionLabel("Finish off (recommended)")
out["labels"] = ["Recommended: keep it", "(recommended)", "Keep (Recommended) as is"]
    .map { CommChat.optionLabel($0) }
func cut(_ json: [String: Any]) -> Bool {
    CommChat.shape(fromJSON: json)!.rows[0].optionsCut
}
out["cut"] = [cut(["kind": "briefing", "rows": [["options_cut": true]]]),
              cut(["kind": "briefing", "rows": [["mark": "x"]]])]

func row(_ mark: String, needs: Bool = false) -> CommChat.ShapeRow {
    var r = CommChat.ShapeRow()
    r.mark = mark
    r.needs = needs
    return r
}
out["updates"] = [
    CommChat.updateLine([row("\u{2753}", needs: true), row("\u{2713}"), row("\u{25B8}"),
                         row("\u{2713}")]),
    CommChat.updateLine([row("")], more: 3),
    CommChat.updateLine([]),
]

var hold = CommChat.AnswerHold()
var steps: [String] = []
func note(_ s: String) { steps.append(s) }
note("\(hold.press("k", itemId: "a", option: 2, label: "l", now: 10))")
note("\(hold.press("k", itemId: "a", option: 1, label: "l", now: 11))")
note("\(hold.release("k", now: 12, live: ["a"]) == nil)")
note("\(hold.release("k", now: 13, live: ["a"])?.option ?? 0)")
note("\(hold.release("k", now: 20, live: ["a"]) == nil)")
hold.settle("k", refusal: "")
note("\(hold.press("k", itemId: "a", option: 1, label: "l", now: 30))")
_ = hold.press("u", itemId: "a", option: 1, label: "l", now: 0)
hold.undo("u")
note("\(hold.release("u", now: 99, live: ["a"]) == nil)")
_ = hold.press("g", itemId: "gone", option: 1, label: "l", now: 0)
note("\(hold.release("g", now: 99, live: ["a"]) == nil && hold.states["g"] == nil)")
_ = hold.press("r", itemId: "a", option: 1, label: "l", now: 0)
_ = hold.release("r", now: 9, live: ["a"])
hold.settle("r", refusal: "no")
note("\(hold.states["r"] == .refused("no"))")
note("\(hold.press("r", itemId: "a", option: 1, label: "l", now: 40))")
hold.reopen("r")
note("\(hold.states["r"] != nil)")
hold.reopen("k")
note("\(hold.press("k", itemId: "a", option: 2, label: "l", now: 50))")
out["hold"] = steps
out["preview"] = [CommChat.preview("a\nb") == nil,
                  (CommChat.preview(Array(repeating: "x", count: 9).joined(separator: "\n")) ?? "")
                      .components(separatedBy: "\n").count == 6]
let data = try! JSONSerialization.data(withJSONObject: out)
print(String(data: data, encoding: .utf8)!)
'''


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    folder = tmp_path_factory.mktemp("chat-cards")
    with pytest.MonkeyPatch.context() as patch:
        orders = _orders(folder, patch)
    payload = json.dumps({"good": SHAPED, "bad": BAD,
                          "ownLine": [_own_line(q) for q in OWN_LINE],
                          "named": _named(), "orders": orders},
                         ensure_ascii=False)
    source = (PHONE / "CommChat.swift").read_text(encoding="utf-8")
    exe = swift_build.build(
        [], name="chat_cards",
        harness=source + HARNESS.replace("__PAYLOAD__", payload),
        harness_name="main.swift", timeout=180, missing="skip", into=folder)
    out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.parametrize("kind", sorted(SHAPED))
def test_the_python_shape_decodes(ran, kind):
    assert SHAPED[kind]["kind"] == kind
    assert ran["kinds"][kind] == kind


@pytest.mark.parametrize("index", range(len(BAD)))
def test_a_bad_shape_is_no_shape(ran, index):
    assert ran["bad"][index] is True


def test_the_briefing_reads(ran):
    assert ran["lead"] == "Alpha"
    assert ran["header"] == ["1 NEEDS YOU", "1 update"]


def test_the_queue_match(ran):
    assert ran["match"] == ["a", "", "a", "", "a", "", "", "", "", ""]
    assert ran["label"] == "Finish off"
    assert ran["labels"] == ["keep it", "(recommended)", "Keep as is"]
    assert ran["cut"] == [True, False]


def test_only_the_latest_card_of_an_asker_has_buttons(ran):
    """An asker's older card gives its buttons up; another's keep theirs."""
    assert ran["open"] == [["b"], ["a", "b"], ["a", "b"]]


def test_a_waiting_question_without_buttons_says_so(ran):
    here, gone = "Answer this in the question queue", "Not waiting in your question queue."
    assert ran["unmatched"] == [here, here, here, gone, gone]
    assert ran["written"] == ["Finish off (recommended)", "Push this"]


def test_an_emphasised_question_below_its_marker_still_matches(ran):
    assert ran["ownLine"] == [["o", "o"]] * len(OWN_LINE)


def test_a_renamed_question_still_finds_its_buttons(ran):
    assert _named()[0] == 'Ship "Queue names" now?'
    assert ran["named"] == ["n", "n"]


def test_either_surface_first_and_a_rename_keep_the_buttons(ran):
    assert ran["orders"] == [["n", "n"], ["n", "n"]]


def test_the_updates_line(ran):
    assert ran["updates"] == ["2 done \u00b7 1 started", "1 other \u00b7 3 more", ""]


def test_the_answer_hold(ran):
    assert ran["hold"] == ["true", "false", "true", "2", "true", "false", "true",
                           "true", "true", "true", "true", "true"]
    assert ran["preview"] == [True, True]


def test_the_pair_is_byte_equal():
    assert (PANEL / "CommChat.swift").read_bytes() == (PHONE / "CommChat.swift").read_bytes()


@pytest.mark.parametrize("path", [PANEL / "ChatCardView.swift",
                                  PHONE / "ChatCardPhoneView.swift"],
                         ids=["mac", "phone"])
def test_a_card_answers_through_the_question_queue_alone(path):
    text = path.read_text()
    assert "chiefQueueAnswer" in text
    for word in ("terminal_input", "terminalInput", "sendText", "merge_card",
                 "dispatch_card"):
        assert word not in text, word
