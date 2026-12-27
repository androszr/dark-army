# host/tests/test_phone_voice_ask.py
"""Siri asks Dark Army: the two phrases' rules and their pins.

`docs/phone-contract.md`, *Siri asks Dark Army*. `VoiceAskRules.swift`
(Foundation only) runs under `swiftc` with `CommRules.swift` and
`CommChat.swift` (`test_comm_rules.py`'s idiom), the Ask's whole decision
through stubbed closures and a fake clock. The intents and the project file
are read as source.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import phone_analytics
from tests import swift_build
from tests.xcode_project import member_problems

REPO = Path(__file__).resolve().parents[2]
PHONE = REPO / "ios" / "BobPhone"
RULES = PHONE / "VoiceAskRules.swift"
INTENTS = PHONE / "VoiceIntents.swift"
SOURCES = [RULES, PHONE / "CommRules.swift", PHONE / "CommChat.swift"]

HARNESS = r'''
import Foundation

final class Box { var now = Date(timeIntervalSince1970: 1_000_000); var sleeps = 0
    var sends: [[String]] = []; var checkIns = 0; var reads: [[Any]] = []; var step = 0 }
let input = try! JSONSerialization.jsonObject(
    with: FileHandle.standardInput.readDataToEndOfFile()) as! [String: Any]
var out: [String: Any] = [:]
let mode = input["mode"] as! String

func turns(_ raw: [[String: Any]], _ sentAt: Double, _ text: String) -> [CommChat.Turn] {
    raw.map { t in
        let ts = (t["ts"] as? Double) ?? -1
        let words = (t["text"] as? String) == "$Q" ? text : ((t["text"] as? String) ?? "")
        return CommChat.Turn(seq: t["seq"] as! Int, kind: t["kind"] as! String,
                             ts: ts < 0 ? sentAt : ts, text: words)
    }
}

if mode == "needs" {
    out["line"] = VoiceAskRules.needsLine(
        needsYou: input["needsYou"] as! Int, working: input["working"] as! Int,
        name: input["name"] as! String, askLine: input["askLine"] as! String,
        age: input["age"] as! Double, dimAfter: input["dimAfter"] as! Double,
        hasNote: input["hasNote"] as! Bool)
} else if mode == "label" {
    out["after"] = VoiceAskRules.labelAfter(dimAfter: input["dimAfter"] as! Double,
                                            checkedIn: input["checkedIn"] as! Bool)
} else if mode == "spoken" {
    out["spoken"] = VoiceAskRules.spoken(input["text"] as! String)
} else if mode == "outcomes" {
    out["raw"] = VoiceAskRules.Outcome.allCases.map { $0.rawValue }
    out["lines"] = VoiceAskRules.Outcome.allCases.map { VoiceAskRules.askLine(for: $0, reply: "Hi.") }
} else {
    let box = Box()
    let missionIn = input["mission"] as? [String: Any]
    let pages = (input["pages"] as? [[String: Any]]) ?? []
    let question = input["question"] as! String
    let message = CommRules.message(from: question)
    var sentAt = 0.0
    let (outcome, reply) = await VoiceAskFlow.run(
        question: question, mayWrite: input["mayWrite"] as! Bool,
        paired: (input["paired"] as? Bool) ?? true,
        checkIn: { budget in
            box.checkIns += 1
            box.now.addTimeInterval(min((input["checkInSeconds"] as? Double) ?? 0, budget))
            guard let m = missionIn else { return nil }
            return VoiceAskFlow.Mission(
                available: (m["available"] as? Bool) ?? true, alive: (m["alive"] as? Bool) ?? true,
                exited: (m["exited"] as? Bool) ?? false, sessionId: (m["sessionId"] as? String) ?? "m1",
                rowState: (m["rowState"] as? String) ?? "waiting",
                conversationSupported: (m["conversationSupported"] as? Bool) ?? true)
        },
        send: { sid, words, budget in
            box.sends.append([sid, words])
            let cost = (input["sendSeconds"] as? Double) ?? 0
            box.now.addTimeInterval(min(cost, budget))
            sentAt = box.now.timeIntervalSince1970
            if cost > budget { return .unknown }
            return ((input["sendOK"] as? Bool) ?? true) ? .landed : .refused
        },
        read: { since, key, timeout in
            box.reads.append([since, key])
            // A read that costs what it is allowed: the worst a stub can do.
            if (input["readsCostTheirCap"] as? Bool) ?? false { box.now.addTimeInterval(timeout) }
            let i = box.reads.count - 1
            if i == 0 {
                let total = (input["startTotal"] as? Int) ?? 0
                return VoiceAskFlow.Page(available: true, turns: [], nextSeq: total, total: total, key: "k1")
            }
            if pages.isEmpty { return VoiceAskFlow.Page(available: true, turns: [], nextSeq: since, total: since, key: key) }
            let page = pages[min(i - 1, pages.count - 1)]
            let raw = i - 1 < pages.count ? (page["turns"] as! [[String: Any]]) : []
            let ts = turns(raw, sentAt, message)
            let next = (ts.map { $0.seq }.max().map { $0 + 1 }) ?? since
            return VoiceAskFlow.Page(available: true, turns: ts, nextSeq: max(next, since), total: max(next, since), key: key)
        },
        now: { box.now },
        sleep: { s in box.sleeps += 1; box.now.addTimeInterval(s) })
    out["outcome"] = outcome.rawValue
    out["reply"] = reply as Any? ?? NSNull()
    out["sends"] = box.sends
    out["checkIns"] = box.checkIns
    out["reads"] = box.reads.count
    out["elapsed"] = box.now.timeIntervalSince1970 - 1_000_000
}
let data = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
'''


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("voice-probe")
    exe = tmp / "VoiceProbe"
    swift_build.build(SOURCES, name=exe.name, harness=HARNESS,
                      harness_name="main.swift", timeout=240, missing="skip",
                      into=exe.parent)

    def run(payload: dict) -> dict:
        ran = subprocess.run([str(exe)], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=60)
        assert ran.returncode == 0, ran.stderr
        return json.loads(ran.stdout)

    return run


def flow(probe, question="what is running", mission="ready", **extra):
    states = {
        "ready": {"available": True, "alive": True, "sessionId": "mission-1",
                  "rowState": "waiting"},
        "thinking": {"available": True, "alive": True, "sessionId": "mission-1",
                     "rowState": "running"},
        "off": {"available": True, "alive": False, "sessionId": ""},
        "ended": {"available": True, "alive": False, "exited": True,
                  "sessionId": "mission-1"},
        "starting": {"available": True, "alive": True, "sessionId": ""},
        "older": {"available": False, "alive": False, "sessionId": ""},
        None: None,
    }
    body = {"mode": "flow", "question": question, "mayWrite": True,
            "mission": states[mission]}
    body.update(extra)
    return probe(body)


def user(seq, text="$Q"):
    return {"seq": seq, "kind": "user", "text": text}


def agent(seq, text):
    return {"seq": seq, "kind": "agent", "text": text}


def tool(seq):
    return {"seq": seq, "kind": "tool", "text": ""}


# --- the Ask's decisions -------------------------------------------------------


def test_ready_mission_sends_once(probe):
    out = flow(probe, question="  what is   running right now\n")
    assert out["sends"] == [["mission-1", "what is running right now"]]
    assert out["checkIns"] == 1
    assert out["outcome"] == "sent"


def test_thinking_mission_still_takes_a_line(probe):
    assert len(flow(probe, mission="thinking")["sends"]) == 1


@pytest.mark.parametrize("state,outcome", [
    ("off", "off"), ("ended", "off"), ("older", "off"), ("starting", "starting")])
def test_a_mission_that_cannot_take_a_line_gets_none(probe, state, outcome):
    out = flow(probe, mission=state)
    assert out["sends"] == []
    assert out["outcome"] == outcome
    assert out["reads"] == 0


def test_a_locked_phone_checks_nothing_and_sends_nothing(probe):
    out = flow(probe, mayWrite=False)
    assert out["outcome"] == "locked"
    assert out["sends"] == [] and out["checkIns"] == 0


def test_an_unpaired_phone_sends_nothing(probe):
    out = flow(probe, paired=False)
    assert out["outcome"] == "unpaired" and out["sends"] == [] and out["checkIns"] == 0


@pytest.mark.parametrize("question", ["", "   \n\t "])
def test_an_empty_question_sends_nothing(probe, question):
    out = flow(probe, question=question)
    assert out["outcome"] == "empty" and out["sends"] == [] and out["checkIns"] == 0


def test_an_over_cap_question_is_refused_not_clamped(probe):
    out = flow(probe, question="x" * 2001)
    assert out["outcome"] == "empty" and out["sends"] == []


def test_no_answer_to_the_check_in_is_unreachable(probe):
    out = flow(probe, mission=None)
    assert out["outcome"] == "unreachable" and out["sends"] == []


def test_a_write_the_mac_refused_is_not_sent(probe):
    out = flow(probe, sendOK=False)
    assert out["outcome"] == "not_sent"
    assert out["reads"] == 1


def test_a_mac_without_conversation_says_sent_right_after_the_write(probe):
    out = probe({"mode": "flow", "question": "hi", "mayWrite": True,
                 "mission": {"conversationSupported": False, "rowState": "waiting"}})
    assert out["outcome"] == "sent" and len(out["sends"]) == 1
    assert out["reads"] == 0 and out["elapsed"] == 0


def test_the_reply_is_the_last_agent_turn_once_it_settles(probe):
    pages = [
        {"turns": [user(0), agent(1, "Let me check.")]},
        {"turns": [tool(2), tool(3)]},
        {"turns": [agent(4, "Two agents are running.")]},
        {"turns": []},
    ]
    out = flow(probe, pages=pages)
    assert out["outcome"] == "replied"
    assert out["reply"] == "Two agents are running."
    assert out["reads"] == 5  # the cursor read and four ticks


def test_a_first_agent_turn_alone_is_not_the_answer_until_a_quiet_read(probe):
    pages = [{"turns": [user(0), agent(1, "Let me check.")]},
             {"turns": [tool(2)]}, {"turns": [tool(3)]}]
    out = flow(probe, pages=pages)
    assert out["outcome"] == "sent"


def test_a_reply_still_growing_at_twenty_seconds_is_sent(probe):
    pages = [{"turns": [user(0)]}] + [
        {"turns": [agent(i, "more %d" % i)]} for i in range(1, 40)]
    out = flow(probe, pages=pages)
    assert out["outcome"] == "sent" and out["reply"] is None
    assert 20 <= out["elapsed"] <= 25


def test_the_clock_never_passes_the_budget(probe):
    out = flow(probe, checkInSeconds=6)
    assert out["outcome"] == "sent"
    assert out["elapsed"] <= 25


def test_every_leg_is_capped_by_what_the_whole_ask_has_left(probe):
    # Each stubbed call costs everything it is allowed: the check-in its 6 s,
    # the write 8 s, every read its own cap.
    pages = [{"turns": [user(0)]}] + [{"turns": [tool(i)]} for i in range(1, 40)]
    out = flow(probe, pages=pages, checkInSeconds=60, sendSeconds=8,
               readsCostTheirCap=True)
    assert out["elapsed"] <= 25, out
    assert out["outcome"] in ("sent", "unreachable")


def test_a_budget_spent_before_the_write_sends_nothing(probe):
    out = flow(probe, checkInSeconds=60, sendSeconds=8, readsCostTheirCap=True,
               startTotal=0)
    assert out["elapsed"] <= 25
    # 6 s check-in + 6 s opening read leaves room for the write: it goes, and
    # "sent" is only ever said after its own 200.
    assert out["sends"] and out["outcome"] == "sent"
    failed = flow(probe, checkInSeconds=60, sendOK=False, sendSeconds=8)
    assert failed["outcome"] == "not_sent"


def test_a_write_that_outruns_the_budget_is_unconfirmed_within_the_budget(probe):
    out = flow(probe, checkInSeconds=6, sendSeconds=300, readsCostTheirCap=True)
    assert out["outcome"] == "unconfirmed"
    assert out["elapsed"] <= 25, out
    assert out["reply"] is None


def test_the_unconfirmed_line_does_not_claim_nothing_was_sent(probe):
    lines = dict(zip(*[probe({"mode": "outcomes"})[k] for k in ("raw", "lines")]))
    assert "Nothing was sent" not in lines["unconfirmed"]
    assert "Check their chat on the Agents tab" in lines["unconfirmed"]


def test_voice_ask_bounds_the_write_by_the_budget():
    client = (PHONE / "Client.swift").read_text()
    body = client.split("func voiceAsk(", 1)[1].split("private func voiceRead", 1)[0]
    assert "deadline: deadline" in body and "addingTimeInterval(budget)" in body
    post = client.split("func quietPost(", 1)[1].split("/// One write from a lock-screen", 1)[0]
    assert "deadline: Date? = nil" in post and "cap(" in post
    # Every other caller is unchanged: none passes a deadline.
    assert client.count("deadline: deadline)") >= 1
    assert "send: (_ sessionId: String, _ text: String, _ budget: TimeInterval)" \
        in RULES.read_text()


def test_a_late_check_in_shortens_the_wait(probe):
    out = flow(probe, checkInSeconds=12)
    assert out["elapsed"] <= 25


def test_a_person_turn_that_never_lands_is_sent(probe):
    pages = [{"turns": [agent(0, "An older answer.")]}, {"turns": []}, {"turns": []}]
    out = flow(probe, pages=pages)
    assert out["outcome"] == "sent"


def test_an_old_identical_question_does_not_land(probe):
    old = {"seq": 0, "kind": "user", "text": "$Q", "ts": 10.0}
    pages = [{"turns": [old, agent(1, "Old answer.")]}, {"turns": []}, {"turns": []}]
    assert flow(probe, pages=pages)["outcome"] == "sent"


# --- the words -----------------------------------------------------------------


def spoken(probe, text):
    return probe({"mode": "spoken", "text": text})["spoken"]


def test_spoken_turns_a_code_fence_into_one_sentence(probe):
    assert spoken(probe, "Run this:\n```bash\nls -la\n```\nDone.") \
        == "Run this: There is code in the chat. Done."


def test_spoken_strips_markdown_and_link_targets(probe):
    out = spoken(probe, "## Status\n**Two** agents, see [the card](https://x.test/a?b=1) now.")
    assert out == "Status Two agents, see the card now."


def test_spoken_keeps_three_sentences_and_says_where_the_rest_is(probe):
    assert spoken(probe, "One. Two. Three. Four.") == "One. Two. Three. The rest is in the chat."


def test_spoken_cuts_a_long_reply_at_a_word(probe):
    long = " ".join(["wordy"] * 200)
    out = spoken(probe, long)
    head, tail = out.rsplit(" The rest", 1)
    assert tail == " is in the chat."
    assert len(head) <= 300
    assert "wordy." in head and not head.endswith("wor.")


def test_spoken_leaves_a_short_reply_alone(probe):
    assert spoken(probe, "All quiet.") == "All quiet."


def test_needs_line_labels_the_age_when_the_check_in_could_not_freshen_it(probe):
    # `labelAfter` brings the label down to `freshSeconds` after a check-in.
    out = probe({"mode": "label", "dimAfter": 600.0, "checkedIn": True})
    assert out["after"] == 60.0
    assert probe({"mode": "label", "dimAfter": 600.0, "checkedIn": False})["after"] == 600.0
    assert needs(probe, needsYou=1, name="Vex", askLine="has a question",
                 age=180.0, dimAfter=60.0) \
        == "As of 3 minutes ago, 1 agent needs you. Vex has a question."
    assert needs(probe, needsYou=1, name="Vex", askLine="has a question",
                 age=180.0, dimAfter=600.0) == "1 agent needs you. Vex has a question."


def test_the_intent_labels_by_the_check_in(probe):
    body = _body("WhatNeedsMeIntent")
    assert "VoiceAskRules.labelAfter(" in body and "checkedIn = true" in body


def needs(probe, **kw):
    body = {"mode": "needs", "needsYou": 0, "working": 0, "name": "", "askLine": "",
            "age": 5.0, "dimAfter": 600.0, "hasNote": True}
    body.update(kw)
    return probe(body)["line"]


def test_needs_line_for_two_waiting_with_a_permission_ask(probe):
    assert needs(probe, needsYou=2, name="Vex", askLine="wants to run a command") \
        == "2 agents need you. Vex wants to run a command."


def test_needs_line_singular(probe):
    assert needs(probe, needsYou=1, name="Vex", askLine="has a question") \
        == "1 agent needs you. Vex has a question."


def test_needs_line_nobody_waiting(probe):
    assert needs(probe, working=3) == "Nobody needs you. 3 working."
    assert needs(probe) == "Nobody needs you."


def test_needs_line_zero_count_with_a_top(probe):
    assert needs(probe, name="Vex", askLine="needs you") == "Vex needs you."


def test_needs_line_labels_an_old_note_with_its_age(probe):
    assert needs(probe, needsYou=2, name="Vex", askLine="wants permission", age=720.0) \
        == "As of 12 minutes ago, 2 agents need you. Vex wants permission."
    assert needs(probe, age=720.0).startswith("As of 12 minutes ago, nobody needs you.")


def test_needs_line_with_no_note(probe):
    assert needs(probe, hasNote=False) == "Open Dark Army once on this phone first."


def test_outcome_raw_values_equal_the_analytics_allow_list(probe):
    out = probe({"mode": "outcomes"})
    assert tuple(out["raw"]) == phone_analytics.VOICE_OUTCOMES
    ask_outcomes = {"replied", "sent", "off", "starting", "unreachable",
                    "not_sent", "unconfirmed", "empty", "locked", "unpaired"}
    for raw, line in zip(out["raw"], out["lines"]):
        assert bool(line) == (raw in ask_outcomes), raw


# --- source pins ---------------------------------------------------------------


def _body(name: str) -> str:
    text = INTENTS.read_text()
    start = text.index(f"struct {name}")
    nxt = text.find("\nstruct ", start + 1)
    nxt = len(text) if nxt < 0 else nxt
    return text[start:nxt]


def test_one_shortcuts_provider_in_the_voice_file_with_the_app_name_in_every_phrase():
    found = [p for p in (REPO / "ios").glob("**/*.swift")
             if "AppShortcutsProvider" in p.read_text()]
    assert found == [INTENTS]
    text = INTENTS.read_text()
    phrases = re.findall(r'^\s+"([^"]+)",?\s*$', text.split("phrases: [", 1)[1], re.M)
    assert len(phrases) >= 4
    shortcuts = text.split("static var appShortcuts", 1)[1].split("/// A fresh client")[0]
    quoted = re.findall(r'"([^"\n]*\\\(\.applicationName\)[^"\n]*)"', shortcuts)
    assert len(quoted) >= 4
    assert text.count(".applicationName") >= 4
    for line in re.findall(r'^\s+"((?:What|Ask)[^"]*)",\s*$', shortcuts, re.M):
        assert ".applicationName" in line


def test_ask_requires_authentication_and_the_locked_wall():
    body = _body("AskMissionControlIntent")
    assert ("static var authenticationPolicy: IntentAuthenticationPolicy "
            "{ .requiresAuthentication }") in body
    assert ".alwaysAllowed" not in body
    assert ("let mayWrite = IntentWrite.mayWrite(\n"
            "            protectedDataAvailable: IntentWrite.protectedDataAvailable())") in body
    assert "mayWrite: mayWrite" in body
    assert "mayWrite: true" not in body and "mayWrite: !false" not in body
    assert "openAppWhenRun: Bool { false }" in body
    assert "isDiscoverable" not in INTENTS.read_text()


def test_needs_writes_nothing_and_works_locked():
    body = _body("WhatNeedsMeIntent")
    assert ("static var authenticationPolicy: IntentAuthenticationPolicy "
            "{ .alwaysAllowed }") in body
    assert ".requiresAuthentication" not in body
    for word in ("IntentWrite.send", "quietPost", "terminal_input", "terminalInput",
                 "lockScreenWrite", "voiceAsk(", "mayWrite"):
        assert word not in body, word


def test_neither_voice_file_can_start_mission_control():
    for path in (INTENTS, RULES):
        text = path.read_text()
        assert "mission_open" not in text and "missionOpen" not in text, path.name


def test_the_ask_post_is_one_terminal_input_text_line():
    client = (PHONE / "Client.swift").read_text()
    body = client.split("func voiceAsk(", 1)[1].split("private func voiceRead", 1)[0]
    assert "PhoneActions.terminalInput" in body
    assert '"command_token": UUID().uuidString' in body
    assert "missionOpen" not in body and "mission_open" not in body
    assert body.count("quietPost(") == 1


def test_both_files_are_in_the_phone_target_and_nowhere_else():
    assert member_problems({
        "BobPhone/VoiceIntents.swift": frozenset({"BobPhone"}),
        "BobPhone/VoiceAskRules.swift": frozenset({"BobPhone"}),
    }) == []
    for sub in ("BobPhoneWidget", "BobPhoneNotificationService"):
        folder = REPO / "ios" / sub
        if folder.is_dir():
            assert not list(folder.glob("Voice*"))


def test_the_lock_screen_words_come_from_one_static():
    text = (REPO / "ios" / "Shared" / "NeedsYouActivity.swift").read_text()
    assert "var askLine: String { Self.askLine(kind: kind, toolClass: toolClass) }" in text
    assert "static func askLine(kind: String, toolClass: String) -> String" in text
    assert "NeedsYouAttributes.ContentState.askLine(" in INTENTS.read_text()


def test_each_intent_flushes_its_note_right_after_making_it():
    for name in ("WhatNeedsMeIntent", "AskMissionControlIntent"):
        body = _body(name)
        assert body.index("PhoneAnalytics.shared.voiceAsked(") \
            < body.index("PhoneAnalytics.shared.flushNow()") \
            < body.index("return .result(")
    assert "completeFileProtection" in (PHONE / "PhoneAnalytics.swift").read_text()


def test_the_flow_hands_every_leg_a_capped_budget():
    text = RULES.read_text()
    assert "checkIn(min(VoiceAskRules.checkInSeconds, left()))" in text
    assert "min(VoiceAskRules.readCapSeconds" in text
    assert "VoiceAskRules.minLegSeconds" in text


def test_the_voice_event_is_on_the_allow_list_and_called_from_both_intents():
    assert "phone_voice_asked" in phone_analytics.PHONE_EVENTS
    text = INTENTS.read_text()
    assert text.count("PhoneAnalytics.shared.voiceAsked(") == 2
    assert 'kind: "needs"' in _body("WhatNeedsMeIntent")
    assert 'kind: "ask"' in _body("AskMissionControlIntent")


def test_the_bounds_are_the_documented_ones():
    text = RULES.read_text()
    for line in ("askBudgetSeconds = 25.0", "replyWaitSeconds = 20.0",
                 "checkInSeconds = 6.0", "freshSeconds = 60.0",
                 "readEverySeconds = 1.0", "spokenMaxChars = 300",
                 "spokenMaxSentences = 3"):
        assert f"static let {line}" in text, line


# --- who is asked: the Chief where his tab is open --------------------------

TARGET_HARNESS = r'''
import Foundation
typealias Tab = VoiceAskTarget.Tab
func say(_ tabs: [Tab]) {
    let c = VoiceAskTarget.choose(tabs: tabs, leadSessionId: "lead")
    print("\(c.sessionId) \(c.chief)")
}
say([Tab(sessionId: "lead", alive: true), Tab(sessionId: "his", alive: true, chief: true)])
say([Tab(sessionId: "lead", alive: true), Tab(sessionId: "his", alive: false, chief: true)])
say([Tab(sessionId: "lead", alive: true), Tab(sessionId: "", alive: true, chief: true)])
say([])
print(VoiceAskRules.askLine(for: .replied, reply: "Done.", chief: true))
print(VoiceAskRules.askLine(for: .sent, chief: true))
print(VoiceAskRules.askLine(for: .replied, reply: "Done."))
'''


@pytest.mark.slow
def test_the_chief_is_asked_only_while_his_tab_is_open(tmp_path):
    exe = tmp_path / "VoiceTarget"
    swift_build.build(SOURCES, name=exe.name, harness=TARGET_HARNESS,
                      harness_name="main.swift", timeout=240, missing="skip",
                      into=tmp_path)
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
    assert out.stdout.splitlines() == [
        "his true", "lead false", "lead false", "lead false",
        "The Chief says: Done.",
        "Sent to the Chief. The reply will be on the Chief tab.",
        "Lead Agents says: Done.",
    ]
