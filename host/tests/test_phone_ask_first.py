"""The Dashboard and Needs you put the answer first
(`docs/phone-contract.md`, *The answer comes first*).

The source rules of the two pages, `AskRules.swift` run under `swiftc` against
the phone's real `CommChat.swift` and `Inbox.swift`, and the contrast of every
ink the dimmed offline page uses.
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess

import pytest

from tests import swift_build

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"


def _text(name: str) -> str:
    return (PHONE / name).read_text(encoding="utf-8")


def _code(name: str) -> str:
    """The file without its comments, so a pin reads what runs."""
    return "\n".join(line for line in _text(name).splitlines()
                     if not line.lstrip().startswith("//"))


PAGES = ("DashboardView.swift", "NeedsYouView.swift")


@pytest.mark.parametrize("name", PAGES)
def test_both_pages_draw_the_one_ask_card(name):
    assert re.search(r"\bAskCard\(", _code(name))


def test_one_file_posts_an_answer():
    posting = sorted(
        path.name for path in PHONE.glob("*.swift")
        if re.search(r"action: PhoneActions\.answerQuestions?\b", path.read_text()))
    assert posting == ["AnswerBox.swift"]


def test_every_destructive_verb_in_needs_you_asks_first():
    needs = _code("NeedsYouView.swift")
    assert ".lookAsk(" in needs
    assert "if verb.destructive" in needs
    # No press on a destructive verb goes straight to the queue: the one
    # sender of an agent verb is `send`, reached from `choose` alone.
    assert needs.count("send(verb, on: item)") == 2
    assert "confirmationDialog" not in needs


def test_both_failure_titles_say_did_not_load():
    assert '"Your limits did not load"' in _text("UsageView.swift")
    assert '"This notification did not load"' in _text("CatchUpView.swift")


def test_needs_you_has_no_search_line_and_no_groups():
    needs = _text("NeedsYouView.swift")
    for word in ("ListSearchLine", "dismissAllArmed", "PhoneSectionHeader",
                 "PhoneInbox.groups"):
        assert word not in needs, word


def test_the_dashboard_drops_the_old_boxes():
    dashboard = _text("DashboardView.swift")
    for word in ("DashTile", "FleetMapScreen", "PromptLine", "AgentChatterView"):
        assert word not in dashboard, word


def test_nothing_is_counted_a_second_way():
    dashboard = _code("DashboardView.swift")
    assert "press.waitingCount(client)" in dashboard
    assert "PillRule" in dashboard
    needs = _code("NeedsYouView.swift")
    assert "press.waitingCount(client)" in needs
    press = _code("AskPress.swift").split("func waitingCount(", 1)[1].split("\n    }", 1)[0]
    assert "client.needsYouCount" in press
    # The waiting number is the client's one list, never a second filter.
    assert "snapshot.permissions.count" not in dashboard + needs
    # The project switch is the Board's own strip, pinned, and what waits
    # for the person never reads the choice.
    assert dashboard.count("PhoneProjectStrip(") == 1 and "pinned: true" in dashboard
    for name in ("asks", "decide"):
        block = dashboard.split(f"private func {name}(", 1)[1].split("\n    }\n", 1)[0]
        assert not re.search(r"\bactive\b|choice\.name\b", block), name


def test_no_new_copy_of_a_shared_part():
    for path in PHONE.glob("Ask*.swift"):
        text = path.read_text()
        assert not re.search(
            r"\bstruct Look(QuestionCard|OptionButton|Card|Row|Face|Tag|EmptyPage|UndoBar)\b",
            text), path.name
        assert "class VerdictHold" not in text


def _branch(app: str, case: str, until: str) -> str:
    return app.split(f"case {case}:")[1].split(until)[0]


@pytest.mark.parametrize("case,until", [(".inactive", "case .background:"),
                                        (".background", "@unknown default:")])
def test_every_hold_flushes_before_the_lock(case, until):
    branch = _branch(_code("BobPhoneApp.swift"), case, until)
    lock = branch.index("lock.lock()")
    for flush in ("VerdictHold.shared.flush()", "VerdictHold.answers.flush()",
                  "ChatAnswerHold.shared.flush()", "LookPresses.shared.flush()"):
        assert branch.index(flush) < lock, (case, flush)
    assert branch.index("RemoteAuth.whileLeaving") < branch.index(
        "VerdictHold.shared.flush()")


def test_a_lock_and_a_reset_are_still_there():
    app = _code("BobPhoneApp.swift")
    assert app.count("lock.lock()") >= 2
    assert "RemoteAuth.shared.reset()" in app


def test_no_hold_of_the_two_pages_starts_a_task():
    press = _code("AskPress.swift")
    for match in re.finditer(r"\.(hold|press)\((?:requestId|id):[^\n]*\{", press):
        start = match.end()
        depth, index = 1, start
        while depth and index < len(press):
            depth += {"{": 1, "}": -1}.get(press[index], 0)
            index += 1
        assert "Task" not in press[start:index], press[match.start():index]
    assert re.search(r"\.hold\(requestId:", press)


def test_enqueue_held_never_waits_and_never_asks():
    client = _code("Client.swift")
    body = client.split("func enqueueHeld(")[1].split("\n    }\n")[0]
    assert "await" not in body
    assert "authorize(" not in body
    assert "RemoteAuth.shared.hasPass" in body
    assert "ReceiptLedger.faceNeededLine" in body


def test_the_face_check_is_read_in_one_place():
    auth = _code("RemoteAuth.swift")
    authorize = auth.split("func authorize(")[1].split("\n    }")[0]
    assert authorize.index("if hasPass { return true }") < authorize.index("LAContext()")
    passing = auth.split("var hasPass: Bool {")[1].split("\n    }")[0]
    assert "sessionGranted" in passing and "graceSeconds" in passing
    assert "LAContext" not in passing


# -- the rules, run ----------------------------------------------------------

SOURCES = [
    "AskRules.swift", "CommChat.swift", "Models.swift", "DeployGroup.swift", "WorkRoad.swift",
    "AreaWire.swift", "Collaboration.swift", "RunFigures.swift",
    "WorkReport.swift", "Inbox.swift", "ReviewRules.swift", "FlagRules.swift",
    "AccountsModels.swift",
]

HARNESS = r'''
import Foundation

func item(_ id: String, _ wire: PhoneInboxWireKind, since: Double = 0,
          request: String = "", answerable: Bool = true,
          note: String = "") -> PhoneInboxItem {
    PhoneInboxItem(wire: wire, project: "p", title: id, detail: "d",
                   target: .session(id), cardId: "", sessionId: id,
                   since: since, requestId: request, answerable: answerable,
                   answerNote: note)
}

func parked(_ choices: Int) -> PhoneInboxItem {
    var entry = item("a", .decision)
    entry.choices = choices
    return entry
}

func question(_ json: String) -> AgentQuestion {
    try! JSONDecoder().decode(AgentQuestion.self, from: Data(json.utf8))
}

func name(_ shape: AskShape) -> String {
    switch shape {
    case .pickOne: return "pickOne"
    case .openAgent(let parts): return "openAgent \(parts)"
    case .readOnly(let note): return "readOnly \(note)"
    case .permission: return "permission"
    case .row: return "row"
    }
}

let one = question(#"{"id":"q","text":"T?","options":["A (Recommended)","B"],"details":["x",""]}"#)
let many = question(#"{"id":"q","text":"T?","options":["A","B"],"multi_select":true}"#)
var out: [String: Any] = [:]
out["shapes"] = [
    name(AskRules.shape(item("a", .question), question: one, parts: 1, canType: true)),
    name(AskRules.shape(item("a", .question), question: one, parts: 3, canType: true)),
    name(AskRules.shape(item("a", .question), question: many, parts: 1, canType: true)),
    name(AskRules.shape(item("a", .question), question: one, parts: 1, canType: false)),
    name(AskRules.shape(item("a", .permission, request: "r"), question: nil, parts: 0, canType: false)),
    name(AskRules.shape(item("a", .permission, request: "r", answerable: false, note: "no"),
                        question: nil, parts: 0, canType: false)),
    name(AskRules.shape(item("a", .waiting), question: nil, parts: 0, canType: true)),
    name(AskRules.shape(parked(3), question: nil, parts: 0, canType: false)),
    name(AskRules.shape(parked(0), question: nil, parts: 0, canType: false)),
]
let asks = [item("new", .permission, since: 200, request: "1"),
            item("undated", .permission, request: "2"),
            item("b", .permission, since: 100, request: "3"),
            item("a", .permission, since: 100, request: "4"),
            item("older-row", .waiting, since: 1)]
out["lead"] = AskRules.lead(asks) {
    $0.wire == .permission ? AskShape.permission : AskShape.row
}?.id ?? ""
out["undatedOnly"] = AskRules.lead([item("undated", .permission, request: "2")]) { _ in
    .permission }?.id ?? ""
let long = String(repeating: "x", count: 400)
let detailed = question("{\"options\":[\"Recommended: A\",\"B\"],\"details\":[\"\(long)\",\"Plain.\"]}")
out["options"] = AskRules.options(detailed).map { [$0.label, $0.detail, $0.recommended ? "y" : "n"] }
out["permissions"] = [
    ("Bash", "npm test", "npm test"),
    ("Edit", "a.py", "old -> new"),
    ("WebFetch", "a page", ""),
    ("Bash", "npm run very long…", "npm run very long"),
].map { tool, detail, preview in
    let words = AskRules.permission(tool: tool, detail: detail, preview: preview)
    return [words.question, words.block, words.preview, words.cut]
}
out["headlines"] = [(0, false), (1, false), (3, false), (3, true)].map {
    AskRules.headline(count: $0.0, offline: $0.1) }
    + [AskRules.headline(count: 3, offline: true, slow: true),
       AskRules.headline(count: 1, offline: false, slow: true),
       AskRules.emptyPage(offline: true, working: 0, slow: true).title]
out["held"] = [AskRules.heldPermission(behavior: "allow", tool: "Bash"),
               AskRules.heldPermission(behavior: "deny", tool: "Write"),
               AskRules.heldAnswer(label: "Open-Meteo")]
out["ids"] = [PressID.answer(session: "s", question: "q"), PressID.dismiss]
print(String(data: try! JSONSerialization.data(withJSONObject: out), encoding: .utf8)!)
'''


@pytest.fixture(scope="module")
def rules(tmp_path_factory):
    folder = tmp_path_factory.mktemp("askrules")
    binary = swift_build.build([PHONE / name for name in SOURCES],
                               name="askrules", harness=HARNESS, into=folder)
    done = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_each_shape(rules):
    assert rules["shapes"] == [
        "pickOne", "openAgent 3", "openAgent 1", "readOnly ", "permission",
        "readOnly no", "row", "pickOne", "row"]


def test_the_longest_waiting_ask_leads_and_undated_comes_last(rules):
    assert rules["lead"] == "s:a#4"
    assert rules["undatedOnly"] == "s:undated#2"


def test_options_say_every_word_and_only_the_named_one_is_recommended(rules):
    first, second = rules["options"]
    assert first[0] == "A" and first[2] == "y"
    assert first[1].startswith("x" * 400)
    assert first[1].endswith("Recommended.")
    assert first[1].count("Recommended.") == 1
    assert second == ["B", "Plain.", "n"]


def test_permission_words(rules):
    bash, edit, other, cut = rules["permissions"]
    assert bash == ["Run this command?", "npm test", "", ""]
    assert edit == ["Change this file?", "a.py", "old -> new", ""]
    assert other == ["Use WebFetch?", "a page", "", ""]
    assert cut[2] == ""
    assert cut[3] == ("Shortened by the Mac. Read all of it there before you "
                      "allow it.")


def test_headlines_held_words_and_ids(rules):
    assert rules["headlines"] == [
        "Nothing needs you", "One thing needs you", "3 things need you",
        "Your Mac is not answering", "Your Mac is slow to answer",
        "One thing needs you", "Your Mac is slow to answer"]
    assert rules["held"] == ["You allowed: run a command",
                             "You denied: change a file",
                             "You answered: Open-Meteo"]
    assert rules["ids"] == ["answer:s:q", "inbox:dismiss"]


# -- the dimmed page stays readable ------------------------------------------


def _channels(hex_value: str) -> tuple:
    value = hex_value.lstrip("#")
    rgb = tuple(int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))
    alpha = int(value[6:8], 16) / 255 if len(value) == 8 else 1.0
    return rgb, alpha


def _over(top: tuple, alpha: float, under: tuple) -> tuple:
    return tuple(t * alpha + u * (1 - alpha) for t, u in zip(top, under))


def _luminance(rgb: tuple) -> float:
    def linear(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(a: tuple, b: tuple) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _palette(scheme: str) -> dict:
    data = json.loads((ROOT / "design-system" / "phone-look.json").read_text())
    found: dict = {}

    def walk(node, name=""):
        if isinstance(node, dict):
            if scheme in node and isinstance(node[scheme], str):
                found[name] = node[scheme]
            for key, value in node.items():
                walk(value, key)

    walk(data)
    return found


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_each_ink_in_the_dimmed_part_stays_readable(scheme):
    colours = _palette(scheme)
    opacity = 0.8 if scheme == "dark" else 0.9
    dashboard = _text("DashboardView.swift")
    assert "0.8" in dashboard and "0.9" in dashboard
    canvas = _channels(colours["canvas"])[0]
    card = _channels(colours["card"])[0]
    for ground_name, ground in (("canvas", canvas), ("card", card)):
        # The whole part is drawn at `opacity` over the page's own ground.
        shown = _over(ground, opacity, canvas)
        for ink in ("text", "muted"):
            rgb, _ = _channels(colours[ink])
            assert _ratio(_over(rgb, opacity, canvas), shown) >= 4.5, (ink, ground_name)


def test_the_dimmed_part_uses_no_subtle_ink():
    assert "Look.subtle" not in _code("DashboardView.swift")
    assert "Look.subtle" not in _code("AskCards.swift")


def test_needs_you_says_a_silent_mac_as_the_dashboard_does():
    needs = _text("NeedsYouView.swift")
    assert needs.count("MacSilentCard(client: client)") == 2
    assert "AskRules.emptyPage(" in needs
    assert "All clear" not in needs
    assert "MacSilentCard(client: client)" in _text("DashboardView.swift")
    # The 5 s watch behind the list covers all that time alone changes: the
    # silence, a taken answer giving its buttons back, an old refusal leaving.
    watch = needs.split("struct StandingWatch", 1)[1].split("\n}\n", 1)[0]
    assert "TimelineView(.periodic(from: .now, by: every))" in watch
    assert "read(context.date)" in watch
    stands = needs.split("StandingWatch(client: client, ", 1)[1].split("standing: $standing)", 1)[0]
    assert "every: 5" in stands
    assert "MacSilent.now(client, at: $0)" in stands
    read = needs.split("private func standingNow(", 1)[1].split("\n    }\n", 1)[0]
    assert "press.state(" in read and "rowNote(" in read


def test_the_held_notification_card_only_where_it_answers_and_keeps_undo():
    view = _text("CatchUpView.swift")
    assert "AskRules.answersHere(AskPress.shape(" in view
    body = view.split("if let ask = holding {", 1)[1]
    assert body.index("opening(ask)") < body.index("} else if let page, page.available {")
    assert "case .held = press.state(ask, client: client)" in view


def test_the_chat_asks_for_the_face_before_it_holds():
    card = _text("CommChatView.swift").split("struct ChatPermissionCard", 1)[1]
    hold = card.split("private func hold(", 1)[1].split("\n    }\n", 1)[0]
    assert hold.index("await AskPress.shared.passes(client)") < hold.index("verdicts.hold(")


def test_only_enqueue_reads_the_leaving_pass_and_the_sender_never_inherits_it():
    reads = [(p.name, p.read_text().count("RemoteAuth.passedAtLeaving"))
             for p in sorted(PHONE.glob("*.swift"))]
    assert [r for r in reads if r[1]] == [("Client.swift", 1)]
    client = _text("Client.swift")
    enqueue = client.split("    func enqueue(", 1)[1].split("    private func write(", 1)[0]
    assert "RemoteAuth.passedAtLeaving" in enqueue
    kick = client.split("private func kickSender()", 1)[1].split("\n    }\n", 1)[0]
    assert kick.index("$passedAtLeaving.withValue(false)") < kick.index("flushReceipts()")
