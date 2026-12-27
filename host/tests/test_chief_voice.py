# host/tests/test_chief_voice.py
"""Talk to the Chief Agent by voice, with a calm chat and push-to-talk.

`plans/2026-12-21-chief-voice-chat-push-to-talk.md`. The pure rules run under
`swiftc` (`test_phone_voice_ask.py`'s idiom): `CommChat.swift` alone for the
question dock and the spoken pick, `VoiceAskRules.swift` with `CommRules.swift`
and `CommChat.swift` for `ChiefTalkRules`. The rest is structure, read as source.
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
SOURCES = [PHONE / "VoiceAskRules.swift", PHONE / "CommRules.swift", PHONE / "CommChat.swift"]

HARNESS = r'''
import Foundation
let input = try! JSONSerialization.jsonObject(
    with: FileHandle.standardInput.readDataToEndOfFile()) as! [String: Any]
var out: [String: Any] = [:]
switch input["mode"] as! String {
case "shows":
    out["v"] = CommChat.askDockShows(hasAsk: input["hasAsk"] as! Bool,
                                     clearedAt: input["clearedAt"] as? Double,
                                     now: input["now"] as! Double)
case "height":
    out["v"] = CommChat.askDockHeight(measured: input["measured"] as! Double,
                                      held: input["held"] as! Double, cap: input["cap"] as! Double)
case "own":
    out["v"] = CommChat.answersInOwnWords(questionCount: input["count"] as! Int,
                                          multiSelect: input["multi"] as! Bool,
                                          optionCount: input["optionCount"] as! Int)
case "pick":
    out["v"] = CommChat.spokenPick(words: input["words"] as! String,
                                   options: input["options"] as! [String]) as Any? ?? NSNull()
default:
    let o = ChiefTalkRules.afterRelease(
        words: input["words"] as! String, status: input["status"] as! String,
        questionOpen: input["questionOpen"] as! Bool,
        singleChoiceOptions: input["options"] as! [String])
    switch o {
    case .send: out["v"] = "send"
    case .keep: out["v"] = "keep"
    case .empty: out["v"] = "empty"
    case .pick(let i): out["v"] = "pick:\(i)"
    case .other: out["v"] = "other"
    }
}
FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]))
'''

OPTIONS = ["Go ahead", "Stand by for now", "Cancel it"]


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("chief-voice-probe")
    exe = tmp / "ChiefVoiceProbe"
    swift_build.build(SOURCES, name=exe.name, harness=HARNESS,
                      harness_name="main.swift", timeout=240, missing="skip",
                      into=exe.parent)

    def run(**payload):
        ran = subprocess.run([str(exe)], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=60)
        assert ran.returncode == 0, ran.stderr
        return json.loads(ran.stdout)["v"]

    return run


def pick(probe, words, options=OPTIONS):
    return probe(mode="pick", words=words, options=options)


def after(probe, words, status="ready", question_open=False, options=()):
    return probe(mode="release", words=words, status=status,
                 questionOpen=question_open, options=list(options))


# the question dock ----------------------------------------------------------

def test_dock_shows_while_asked_and_through_the_settle_window(probe):
    assert probe(mode="shows", hasAsk=True, now=100) is True
    assert probe(mode="shows", hasAsk=False, clearedAt=100.0, now=101.0) is True
    assert probe(mode="shows", hasAsk=False, clearedAt=100.0, now=101.6) is False
    assert probe(mode="shows", hasAsk=False, now=100) is False


def test_dock_height_never_shrinks_within_a_run_and_is_capped(probe):
    assert probe(mode="height", measured=80.0, held=120.0, cap=300.0) == 120
    assert probe(mode="height", measured=200.0, held=120.0, cap=300.0) == 200
    assert probe(mode="height", measured=900.0, held=120.0, cap=300.0) == 300


def test_dock_the_phone_ask_is_drawn_outside_the_message_scroll():
    chat = (PHONE / "CommChatView.swift").read_text(encoding="utf-8")
    scroll = chat.split("ScrollView {", 1)[1].split(".scrollDismissesKeyboard", 1)[0]
    assert "askBlock" not in scroll
    assert "askDock" in chat
    assert "AnswerBox(agent: agent, stopped: stopped, client: client, part: .sheet)" in chat


def test_dock_the_mac_has_one_dock_always_in_the_layout():
    pane = (PANEL / "MissionChatPane.swift").read_text(encoding="utf-8")
    assert "ChatAskBar(" in pane
    assert "answerCard(" not in pane and "private var askCard" not in pane


# the spoken pick -------------------------------------------------------------

def test_pick_exact_label_and_folding(probe):
    assert pick(probe, "Go ahead!") == 0
    assert pick(probe, "  CANCEL   it. ") == 2


def test_pick_one_containing_label_but_two_is_nil(probe):
    assert pick(probe, "please cancel it now") == 2
    assert pick(probe, "go ahead and cancel it") is None


def test_pick_ordinals_and_numbers(probe):
    assert pick(probe, "second") == 1
    assert pick(probe, "option 2") == 1
    assert pick(probe, "2") == 1
    assert pick(probe, "the third") == 2


def test_pick_out_of_range_numbers_are_nil(probe):
    assert pick(probe, "9") is None
    assert pick(probe, "0") is None


def test_pick_refuses_negations_and_long_hedges(probe):
    assert pick(probe, "don't cancel it") is None
    assert pick(probe, "I do not want to cancel it") is None
    assert pick(probe, "I don't want to stand by") is None
    assert pick(probe, "well I was thinking that maybe we should perhaps cancel it") is None
    assert pick(probe, "I didn't say cancel it") is None
    assert pick(probe, "it doesn't matter, stand by") is None
    assert pick(probe, "cancel it") == 2


def test_pick_stand_by_picks_but_now_alone_does_not(probe):
    assert pick(probe, "stand by") == 1
    assert pick(probe, "now") is None


# after a release -------------------------------------------------------------

def test_release_empty_words(probe):
    assert after(probe, "   ") == "empty"


def test_release_sends_when_ready(probe):
    assert after(probe, "what is going on") == "send"
    assert after(probe, "what is going on", status="thinking") == "send"


def test_release_keeps_when_not_ready(probe):
    assert after(probe, "hello", status="off") == "keep"


def test_release_picks_on_a_single_choice_question(probe):
    assert after(probe, "stand by", question_open=True, options=OPTIONS) == "pick:1"


def test_release_answers_in_own_words_on_an_unmatched_pickable_question(probe):
    assert after(probe, "banana", question_open=True, options=OPTIONS) == "other"


def test_release_keeps_on_an_unpickable_question(probe):
    assert after(probe, "go ahead", question_open=True, options=[]) == "keep"


def test_answers_in_own_words_truth_table(probe):
    own = lambda c, m, o: probe(mode="own", count=c, multi=m, optionCount=o)
    assert own(1, False, 3) is True
    assert own(2, False, 3) is False
    assert own(1, True, 3) is False
    assert own(1, False, 0) is False
    assert own(0, False, 3) is False


# structure ------------------------------------------------------------------

def test_the_control_opens_the_talk_link_with_a_url_intent():
    controls = (REPO / "ios" / "BobPhoneWidget" / "NeedsYouControls.swift").read_text(encoding="utf-8")
    assert controls.count("OpenURLIntent(FleetLinks.chiefTalkURL)") == 1
    assert "bobphone://chief?talk=1" in (REPO / "ios" / "Shared" / "FleetSummary.swift").read_text(encoding="utf-8")


def test_the_bundle_registers_the_control_and_the_widget():
    bundle = (REPO / "ios" / "BobPhoneWidget" / "BobPhoneWidget.swift").read_text(encoding="utf-8")
    assert bundle.count("ChiefTalkControl()") == 1
    assert bundle.count("ChiefTalkWidget()") == 1


def test_the_router_reads_the_talk_link_and_consumes_it_once():
    router = (PHONE / "Router.swift").read_text(encoding="utf-8")
    assert "func takeTalk() -> Bool" in router and "talk" in router
    assert "defer { pendingTalk = nil }" in router


def test_the_chief_composer_names_him_not_lead_agents():
    view = (PHONE / "CommView.swift").read_text(encoding="utf-8")
    dock = view.split("private var dock: some View", 1)[1].split("private func upload", 1)[0]
    assert "Lead Agents" not in dock
    assert "CommChat.title" not in dock
    assert "else if !chief { leadBar }" in view


def test_no_persona_literal_in_the_new_files():
    persona = "Bo" + "b"
    for path in (PANEL / "ChiefTalk.swift", PHONE / "VoiceAskRules.swift"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(rf"\b{persona}\b", text), path


def test_the_mac_target_follows_the_setting():
    controller = (PANEL / "TalkController.swift").read_text(encoding="utf-8")
    assert "settings.talkToChief ? .chief : .lead" in controller
    assert "chiefOpen()" in controller and "answerQuestion(" in controller


# analytics ------------------------------------------------------------------

def test_the_panel_rows_admit_the_new_properties_and_reject_a_word():
    events = panel_analytics.PANEL_EVENTS
    assert "target" in events["talk_used"]
    assert "picked" in events["talk_used"]["outcome"]
    assert "other" in panel_analytics.TALK_OUTCOMES
    assert "other" in events["comm_mic_used"]["outcome"]
    assert "talk" in events["chief_opened"]["surface"]
    assert "comm_ask_dock_shown" in events and "comm_mic_used" in events
    assert "kept" in events["comm_mic_used"]["outcome"]
    assert "what is going on" not in events["comm_mic_used"]["outcome"]


def test_the_phone_row_admits_the_closed_words():
    row = phone_analytics.PHONE_EVENTS["phone_chief_talk_used"]
    assert row["entry"] == frozenset({"chat", "control", "widget"})
    assert row["mode"] == frozenset({"hold", "tap", "armed"})
    assert "picked" in row["outcome"]
    assert "other" in row["outcome"]


# the audit's repairs ---------------------------------------------------------

def test_armed_talk_acts_only_on_the_persons_own_stop():
    engine = (PHONE / "Dictation.swift").read_text(encoding="utf-8")
    assert "enum StopReason" in engine
    for reason in (".system", ".recogniser", ".cap"):
        assert f"stop({reason})" in engine
    view = (PHONE / "CommView.swift").read_text(encoding="utf-8")
    assert "byPerson: DictationEngine.shared.lastStop == .person" in view
    assert "armedTalk = DictationEngine.shared.isListening(\"comm.ask\")" in view
    assert "armedTalk = true" not in view
    assert "ChiefTalkRules.endedLine" in view


def test_a_spoken_pick_keeps_what_was_typed_before_the_hold():
    view = (PHONE / "CommView.swift").read_text(encoding="utf-8")
    assert "drafts.setText(preHold, for: draftKey)" in view
    mac = (PANEL / "ChiefTalk.swift").read_text(encoding="utf-8")
    assert "saved = field.draft()" in mac and "field.write(before)" in mac
    assert "guard talk.listening else { return }" in mac


def test_the_docks_first_frame_sizes_to_content():
    assert "fixedSize(horizontal: false, vertical: true)" in (
        PANEL / "MissionChatPane.swift").read_text(encoding="utf-8")
    assert "dockContent.fixedSize(horizontal: false, vertical: true)" in (
        PHONE / "CommChatView.swift").read_text(encoding="utf-8")
