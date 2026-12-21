# host/tests/test_spoken_replies.py
"""The Chief Agent's replies read aloud after a spoken line.

`plans/2026-12-21-chief-replies-read-aloud.md`. The pure rules in
`CommChat.swift` (what is made speakable, what is said, when it is due) run
under `swiftc` in `test_chief_voice.py`'s idiom; the rest is structure, read as
source, and the analytics rows.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import panel_analytics, phone_analytics
from tests import swift_build

REPO = Path(__file__).resolve().parents[2]
PHONE = REPO / "ios" / "BobPhone"
PANEL = REPO / "panel" / "Sources" / "BobPanel"
SOURCES = [PHONE / "CommChat.swift"]

HARNESS = r'''
import Foundation
let input = try! JSONSerialization.jsonObject(
    with: FileHandle.standardInput.readDataToEndOfFile()) as! [String: Any]
var out: [String: Any] = [:]

func turns(_ raw: [[String: Any]]) -> [CommChat.Turn] {
    raw.map { CommChat.Turn(seq: $0["seq"] as! Int, kind: $0["kind"] as! String,
                            ts: 0, text: $0["text"] as! String) }
}
func question(_ raw: [String: Any]?) -> CommChat.SpeakQuestion? {
    guard let raw else { return nil }
    return CommChat.SpeakQuestion(id: raw["id"] as! String, text: raw["text"] as! String,
                                  options: raw["options"] as! [String])
}
func script(_ s: CommChat.SpeechScript?) -> Any {
    guard let s else { return NSNull() }
    return ["text": s.text, "cut": s.cut, "code": s.code, "question": s.question]
}
switch input["mode"] as! String {
case "speakable":
    let r = CommChat.speakable(input["text"] as! String)
    out["v"] = ["text": r.text, "code": r.code]
case "reply":
    out["v"] = CommChat.spokenReply(turns: turns(input["turns"] as! [[String: Any]]),
                                    baseline: input["baseline"] as! Int,
                                    picked: input["picked"] as! Bool)
case "script":
    out["v"] = script(CommChat.speechScript(reply: input["reply"] as! String,
                                            question: question(input["question"] as? [String: Any])))
default:
    let arm = CommChat.SpeakArm(baseline: input["baseline"] as! Int,
                                armedAt: input["armedAt"] as! Double,
                                picked: input["picked"] as! Bool,
                                answeredQuestion: input["answered"] as! String)
    let due = CommChat.speakDue(arm: arm, turns: turns(input["turns"] as! [[String: Any]]),
                                working: input["working"] as! Bool,
                                question: question(input["question"] as? [String: Any]),
                                now: input["now"] as! Double,
                                micOpen: input["micOpen"] as? Bool ?? false)
    switch due {
    case .wait: out["v"] = "wait"
    case .expire: out["v"] = "expire"
    case .speak(let s): out["v"] = ["speak": script(s)]
    }
}
FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]))
'''


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("spoken-replies-probe")
    exe = tmp / "SpokenRepliesProbe"
    swift_build.build(SOURCES, name=exe.name, harness=HARNESS,
                      harness_name="main.swift", timeout=240, missing="skip",
                      into=exe.parent)

    def run(**payload):
        ran = subprocess.run([str(exe)], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=60)
        assert ran.returncode == 0, ran.stderr
        return json.loads(ran.stdout)["v"]

    return run


def speakable(probe, text):
    return probe(mode="speakable", text=text)


def turn(seq, kind, text):
    return {"seq": seq, "kind": kind, "text": text}


# speakable ------------------------------------------------------------------

def test_speakable_drops_html_comments(probe):
    got = speakable(probe, "All quiet.\n<!-- bob-tldr\nsecret -->\nNothing needs you.")
    assert got["text"] == "All quiet. Nothing needs you."


def test_speakable_a_fence_is_one_sentence_and_flags_code(probe):
    got = speakable(probe, "Run this:\n```bash\nrm -rf /\n```\nThen wait.")
    assert got["code"] is True
    assert got["text"].count("There is code in the chat.") == 1
    assert "rm" not in got["text"]


def test_speakable_two_fences_say_it_once(probe):
    got = speakable(probe, "```a```\n```b```")
    assert got["text"] == "There is code in the chat."


def test_speakable_an_unclosed_fence_drops_to_the_end(probe):
    got = speakable(probe, "Here.\n```py\nprint(1)\nmore")
    assert got["text"] == "Here. There is code in the chat."
    assert got["code"] is True


def test_speakable_a_url_becomes_a_link(probe):
    got = speakable(probe, "See https://example.com/a/b for more.")
    assert got["text"] == "See a link for more."


def test_speakable_paths_and_files_go_and_and_or_stays(probe):
    got = speakable(probe, "Edited host/dark_army_daemon/x.py and plan.md, and/or more.")
    assert "x.py" not in got["text"] and "plan.md" not in got["text"]
    assert "and/or" in got["text"]


def test_speakable_a_table_line_is_dropped(probe):
    got = speakable(probe, "Status:\n| a | b |\n|---|---|\nDone.")
    assert "|" not in got["text"]
    assert got["text"].endswith("Done.")


def test_speakable_marks_are_stripped(probe):
    got = speakable(probe, "# Heading\n- **bold** item\n> quote with `code`\n1. first")
    assert got["text"] == "Heading. bold item. quote with code. first."


# spokenReply ----------------------------------------------------------------

def test_reply_is_the_last_agent_turn_after_the_user_turn(probe):
    turns = [turn(5, "user", "hi"), turn(6, "agent", "Let me check"), turn(7, "agent", "All clear.")]
    assert probe(mode="reply", turns=turns, baseline=5, picked=False) == "All clear."


def test_reply_ignores_an_agent_turn_before_the_user_turn_when_not_picked(probe):
    turns = [turn(5, "agent", "old"), turn(6, "user", "hi")]
    assert probe(mode="reply", turns=turns, baseline=5, picked=False) == ""


def test_reply_picked_uses_agent_turns_at_or_above_the_baseline(probe):
    turns = [turn(4, "agent", "old"), turn(5, "agent", "Done, picked.")]
    assert probe(mode="reply", turns=turns, baseline=5, picked=True) == "Done, picked."


def test_reply_tool_and_note_turns_never_count(probe):
    turns = [turn(5, "user", "hi"), turn(6, "tool", "ls"), turn(7, "note", "n")]
    assert probe(mode="reply", turns=turns, baseline=5, picked=False) == ""


# speechScript ---------------------------------------------------------------

def script(probe, reply, question=None):
    return probe(mode="script", reply=reply, question=question)


def test_script_under_the_cap_is_uncut(probe):
    got = script(probe, "Two things need you. Nothing else.")
    assert got == {"text": "Two things need you. Nothing else.", "cut": False,
                   "code": False, "question": False}


def test_script_over_the_cap_cuts_at_a_sentence_and_says_where_the_rest_is(probe):
    reply = " ".join(f"This is sentence number {i} of the answer." for i in range(1, 9))
    got = script(probe, reply)
    assert got["cut"] is True
    assert got["text"].endswith("The rest is in the chat.")
    assert "sentence number 5" not in got["text"]
    assert len(got["text"]) <= 400 + len(" The rest is in the chat.")


def test_script_a_question_reads_its_options_and_counts_the_rest(probe):
    q = {"id": "q1", "text": "Which one?", "options": ["Go", "Stop", "Wait", "Cancel", "Later"]}
    got = script(probe, "I found a clash.", q)
    assert got["question"] is True
    assert "He asks: Which one?" in got["text"]
    for word, label in (("one", "Go"), ("two", "Stop"), ("three", "Wait"), ("four", "Cancel")):
        assert f"Option {word}: {label}." in got["text"]
    assert "Option five" not in got["text"] and got["text"].endswith("And 1 more.")


def test_script_nothing_to_say_is_nil(probe):
    assert script(probe, "   ") is None
    assert script(probe, "<!-- bob-tldr x -->") is None


# speakDue -------------------------------------------------------------------

def due(probe, turns=(), working=False, question=None, now=10.0, picked=False, answered="",
        mic=False):
    return probe(mode="due", baseline=5, armedAt=0.0, picked=picked, answered=answered,
                 turns=list(turns), working=working, question=question, now=now, micOpen=mic)


REPLY = [turn(5, "user", "hi"), turn(6, "agent", "All clear.")]


def test_due_expires_at_three_hundred_seconds(probe):
    assert due(probe, REPLY, now=299.0) != "expire"
    assert due(probe, REPLY, now=300.0) == "expire"


def test_due_waits_while_he_is_working(probe):
    assert due(probe, REPLY, working=True) == "wait"


def test_due_waits_with_no_reply_and_no_question(probe):
    assert due(probe, [turn(5, "user", "hi")]) == "wait"


def test_due_speaks_once_the_reply_is_there_and_he_is_not_working(probe):
    got = due(probe, REPLY)
    assert got["speak"]["text"] == "All clear."


def test_due_never_speaks_while_a_microphone_is_open(probe):
    assert due(probe, REPLY, mic=True) == "wait"
    assert due(probe, REPLY, mic=False)["speak"]["text"] == "All clear."
    assert due(probe, REPLY, mic=True, now=300.0) == "expire"


def test_due_the_answered_question_is_ignored(probe):
    q = {"id": "q1", "text": "Which?", "options": ["A", "B"]}
    assert due(probe, [], question=q, picked=True, answered="q1") == "wait"


def test_due_a_fresh_question_alone_speaks(probe):
    q = {"id": "q2", "text": "Which?", "options": ["A", "B"]}
    got = due(probe, [turn(5, "user", "hi")], question=q)
    assert got["speak"]["question"] is True


# barge-in and structure -------------------------------------------------------

def test_barge_the_phone_stops_the_voice_before_the_microphone_session():
    src = (PHONE / "Dictation.swift").read_text(encoding="utf-8")
    start = src.split("func start(field:", 1)[1]
    assert "ReplySpeaker.shared.stop(" in start
    assert start.index("ReplySpeaker.shared.stop(") < start.index("setCategory(.record")


def test_barge_the_mac_stops_the_voice_before_listening():
    controller = (PANEL / "TalkController.swift").read_text(encoding="utf-8")
    pressed = controller.split("func pressed()", 1)[1].split("func capped()", 1)[0]
    assert pressed.index("speaker?.stop(.barged)") < pressed.index("listener.start(")
    chief = (PANEL / "ChiefTalk.swift").read_text(encoding="utf-8")
    begin = chief.split("func begin(", 1)[1]
    assert begin.index("speaker?.stop(.barged)") < begin.index("listener.start(")


def test_the_phone_speaker_ducks_and_plays_spoken_audio_and_uses_no_network():
    src = (PHONE / "Dictation.swift").read_text(encoding="utf-8")
    region = src.split("// MARK: - Reading replies aloud", 1)[1]
    for word in (".playback", ".spokenAudio", ".duckOthers", "notifyOthersOnDeactivation"):
        assert word in region
    assert "URLSession" not in region


def test_the_mac_speaker_is_on_device_only():
    src = (PANEL / "ReplySpeaker.swift").read_text(encoding="utf-8")
    assert "AVSpeechSynthesizer" in src and "URLSession" not in src


def test_the_phone_switch_defaults_off_and_there_is_no_background_audio():
    menu = (PHONE / "MenuView.swift").read_text(encoding="utf-8")
    assert re.search(r'@AppStorage\("voice\.speakReplies"\) private var \w+ = false', menu)
    comm = (PHONE / "CommView.swift").read_text(encoding="utf-8")
    assert '@AppStorage("voice.speakReplies")' in comm
    plist = (PHONE / "Info.plist").read_text(encoding="utf-8")
    modes = plist.split("UIBackgroundModes", 1)[1].split("</array>", 1)[0]
    assert "audio" not in modes


def test_the_shared_rule_is_one_file_on_both_sides():
    assert (PANEL / "CommChat.swift").read_bytes() == (PHONE / "CommChat.swift").read_bytes()


# analytics ------------------------------------------------------------------

def test_the_analytics_rows_admit_closed_words_and_drop_a_word():
    props = {"surface": "bubble", "ended": "finished", "cut": True, "code": False,
             "question": False, "duration_seconds": 12}
    assert panel_analytics.admit("reply_spoken", props) == props
    spoken = panel_analytics.admit("reply_spoken", {**props, "ended": "what is going on"})
    assert "ended" not in spoken
    row = phone_analytics.PHONE_EVENTS["phone_reply_spoken"]
    assert set(row) == {"ended", "cut", "code", "question", "duration_seconds"}
    assert "speak_replies" in phone_analytics.PHONE_EVENTS["phone_app_opened"]


# the audit's repairs ----------------------------------------------------------

def test_the_loops_wait_on_the_open_microphone_and_honour_the_switch():
    view = (PHONE / "CommView.swift").read_text(encoding="utf-8")
    assert "micOpen: DictationEngine.shared.activeField != nil" in view
    loop = view.split("private func speakLoop()", 1)[1].split("/// Leaving the tab", 1)[0]
    assert loop.index("guard speakReplies") < loop.index("ReplySpeaker.shared.speak(")
    pane = (PANEL / "MissionChatPane.swift").read_text(encoding="utf-8")
    assert "micOpen: TalkMic.chatBusy" in pane


def test_the_phone_baseline_is_the_journals_next_turn_and_a_refused_send_never_arms():
    view = (PHONE / "CommView.swift").read_text(encoding="utf-8")
    assert "max(client.conversationCache.nextSeq(activeSessionId)" in view
    assert "if send(draft) {" in view
    pane = (PANEL / "MissionChatPane.swift").read_text(encoding="utf-8")
    assert "if !picked, !lastSendWent { return }" in pane
    assert "disarmSpeech(.cancelled)" in pane.split("private func spoken(", 1)[1]
