# host/tests/test_comm_chat.py
"""Mission Control drawn as a chat (5 Dec 2026).

`CommChat.swift` is one Foundation-only file, byte-equal on the Mac and the
phone, run here under `swiftc` (`test_comm_rules.py`'s idiom). The Mac's
switch is the `cyber_cursor` shape: a panel-only preference, on by default,
on the panel channel and on no phone door. The phone always draws the chat
and never mounts the emulator on Comm.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon.api_server import ApiServer
from dark_army_menubar.app import BobCompanionApp
from dark_army_daemon.daemon import PHONE_PREFERENCES
from dark_army_menubar.preferences import DEFAULTS

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "panel" / "Sources" / "BobPanel"
PHONE = REPO / "ios" / "BobPhone"
PROJECT = REPO / "ios" / "BobPhone.xcodeproj" / "project.pbxproj"


def test_the_mac_and_the_phone_share_one_file():
    panel = (PANEL / "CommChat.swift").read_text()
    phone = (PHONE / "CommChat.swift").read_text()
    assert panel == phone, (
        "ios/BobPhone/CommChat.swift has drifted from the panel's copy — "
        "mirror the edit onto the other side; never re-baseline one side.")
    assert "import Foundation" in panel
    assert "SwiftUI" not in panel and "AppKit" not in panel and "UIKit" not in panel


def test_the_phone_project_compiles_the_new_files():
    project = PROJECT.read_text()
    for name in ("CommChat.swift", "CommChatView.swift"):
        assert project.count(name) >= 4, name
        assert f"{name} in Sources" in project, name


# --- the switch ------------------------------------------------------------------


def test_the_switch_is_on_by_default_and_panel_only():
    assert DEFAULTS["comm_chat"] is True
    source = (REPO / "host" / "dark_army_menubar" / "app.py").read_text()
    assert 'prefs.get("comm_chat", True)' in source
    assert "set_comm_chat" in BobCompanionApp.PANEL_ACTIONS
    assert "set_comm_chat" not in ApiServer.LAN_ACTIONS
    assert "set_comm_chat" not in ApiServer.REMOTE_ACTIONS
    assert "set_comm_chat" not in ApiServer.BOARD_ACTIONS
    assert "comm_chat" not in PHONE_PREFERENCES


def test_the_panel_reads_the_key_and_draws_the_row():
    settings = (PANEL / "Settings.swift").read_text()
    assert 'raw["comm_chat"] as? Bool' in settings
    assert "var commChat = true" in settings
    menu = (PANEL / "SettingsMenuModel.swift").read_text()
    assert '"set_comm_chat"' in menu, "listed among the toggle actions"
    assert "CommChat.preferenceAction" in menu
    shared = (PANEL / "CommChat.swift").read_text()
    assert 'static let preferenceAction = "set_comm_chat"' in shared
    assert 'static let preferenceKey = "comm_chat"' in shared


def test_the_mac_column_draws_the_chat_or_the_terminal():
    rail = (PANEL / "CommRail.swift").read_text()
    assert "MissionChatPane(session: activeSession" in rail
    assert "TerminalPane(agent: missionAgent" in rail
    assert "CommChat.showsChat(preference: client.context.settings.commChat, phone: false" in rail
    pane = (PANEL / "MissionChatPane.swift").read_text()
    # Read the journal, write through the text route — nothing new on a door.
    assert "/api/conversation?session=" in pane
    assert "client.terminalInput(session: sid, text: line)" in pane
    assert "ProgressView" not in pane


def test_the_phone_draws_only_the_chat():
    comm = (PHONE / "CommView.swift").read_text()
    assert "CommChatView(client: client, session: pageSession(id)" in comm
    assert "PhoneTerminalPane" not in comm
    assert "watchTerminal" not in comm
    chat = (PHONE / "CommChatView.swift").read_text()
    assert "client.watchConversation(session)" in chat
    assert "client.followConversationOnce()" in chat
    assert "AnswerBox(agent: agent, stopped: stopped, client: client, part: .choices)" in chat
    assert "ProgressView" not in chat
    assert ".lineLimit(" not in chat
    assert "MarkdownText(source: bubble.text, base: 13, mono: true)" in chat


# --- the rules, run ----------------------------------------------------------------


HARNESS = r'''
var out: [String: Any] = [:]
let turns = [
    CommChat.Turn(seq: 0, kind: "user", ts: 100, text: "  what is up  "),
    CommChat.Turn(seq: 1, kind: "tool", ts: 101, text: "", tool: "Bash", brief: "curl"),
    CommChat.Turn(seq: 2, kind: "result", ts: 101, text: "{}"),
    CommChat.Turn(seq: 3, kind: "tool", ts: 102, text: "", tool: "Grep"),
    CommChat.Turn(seq: 4, kind: "tool", ts: 103, text: "", tool: "Bash"),
    CommChat.Turn(seq: 5, kind: "agent", ts: 104, text: "Three agents are working."),
    CommChat.Turn(seq: 6, kind: "agent", ts: 105, text: "   "),
    CommChat.Turn(seq: 7, kind: "note", ts: 106, text: "context compacted"),
    CommChat.Turn(seq: 8, kind: "tool", ts: 107, text: "", tool: "Read"),
]
let bubbles = CommChat.bubbles(turns)
out["roles"] = bubbles.map { "\($0.role)" }
out["ids"] = bubbles.map { $0.id }
out["texts"] = bubbles.map { $0.text }
out["tools"] = bubbles.map { $0.tools }
out["chatRoles"] = CommChat.chatBubbles(turns).map { "\($0.role)" }
out["lines"] = [CommChat.stepsLine(["Read"]),
                CommChat.stepsLine(["Bash", "Grep", "Bash"]),
                CommChat.stepsLine(["A", "B", "C", "D", "E"])]
let long = String(repeating: "x", count: 1000)
out["durations"] = [CommChat.revealDuration(chars: 1), CommChat.revealDuration(chars: 240),
                    CommChat.revealDuration(chars: 100_000)]
out["revealed"] = [CommChat.revealed(chars: 1000, elapsed: 0),
                   CommChat.revealed(chars: 1000, elapsed: -1),
                   CommChat.revealed(chars: 1000, elapsed: 10),
                   CommChat.revealed(chars: 0, elapsed: 1)]
var steps: [Int] = []
var last = 0
var monotone = true
for i in 0...60 {
    let n = CommChat.revealed(chars: 1000, elapsed: Double(i) * 0.05)
    if n < last { monotone = false }
    last = n
    steps.append(n)
}
out["monotone"] = monotone
let mid = CommChat.frame("hello world, this is it", elapsed: 0.1, seed: 7)
out["mid"] = [mid.shown, mid.tail, mid.done ? "done" : "typing"]
out["midPrefix"] = "hello world, this is it".hasPrefix(mid.shown)
out["midTail"] = mid.tail.count <= CommChat.tailLength
let again = CommChat.frame("hello world, this is it", elapsed: 0.1, seed: 7)
out["pure"] = again == mid
let end = CommChat.frame(long, elapsed: CommChat.maxReveal, seed: 7)
out["end"] = [end.shown == long, end.tail.isEmpty, end.done]
let reduced = CommChat.frame(long, elapsed: 0, seed: 7, reduced: true)
out["reduced"] = reduced.done && reduced.shown == long
let agentLate = CommChat.Bubble(id: 9, role: .agent, text: "x", ts: 0, lastSeq: 9)
let agentOld = CommChat.Bubble(id: 3, role: .agent, text: "x", ts: 0, lastSeq: 3)
let personLate = CommChat.Bubble(id: 9, role: .person, text: "x", ts: 0, lastSeq: 9)
out["animates"] = [CommChat.animates(agentLate, baseline: 5),
                   CommChat.animates(agentOld, baseline: 5),
                   CommChat.animates(personLate, baseline: 5),
                   CommChat.animates(agentLate, baseline: -1)]
let echo = CommChat.Echo(id: "a", text: "what   is up", sentAt: 90)
let stale = CommChat.Echo(id: "b", text: "never", sentAt: 0.5)
let refused = CommChat.Echo(id: "c", text: "nope", sentAt: 0.5, refusal: "Mission Control is off")
let early = CommChat.Echo(id: "d", text: "what is up", sentAt: 1000)
out["landed"] = [CommChat.landed(echo, turns: turns), CommChat.landed(early, turns: turns)]
out["pending"] = CommChat.pending([echo, stale, refused, early], turns: turns, now: 1000).map { $0.id }
out["pause"] = [CommChat.followPause(running: true, waiting: 0),
                CommChat.followPause(running: false, waiting: 1),
                CommChat.followPause(running: false, waiting: 0)]
out["chat"] = [CommChat.showsChat(preference: true, phone: false),
               CommChat.showsChat(preference: false, phone: false),
               CommChat.showsChat(preference: true, phone: false, flipped: true),
               CommChat.showsChat(preference: false, phone: false, flipped: true),
               CommChat.showsChat(preference: false, phone: true, flipped: true)]
out["headline"] = ["ready", "thinking", "off", "ended", "starting", "older Mac"].map {
    CommChat.headline(status: $0) }
out["age"] = [CommChat.age(0, now: 100), CommChat.age(70, now: 100), CommChat.age(100, now: 400),
              CommChat.age(100, now: 100 + 7200), CommChat.age(100, now: 100 + 3 * 86_400)]
let explore = CommChat.Helper(id: "a1b2c3d4e5f6a7b8", kind: "Explore",
                              work: "  Find the   chat view  ", model: "haiku")
let bare = CommChat.Helper(id: "ff", kind: "", work: "", depth: 2, card: "Comm helpers")
let wordy = CommChat.Helper(id: "x", kind: "bc-verifier",
                            work: String(repeating: "check ", count: 30))
out["helperLines"] = [CommChat.helperLine(explore), CommChat.helperLine(bare)]
out["helperLong"] = CommChat.helperLine(wordy)
out["helperFacts"] = [CommChat.helperFacts(explore), CommChat.helperFacts(bare)]
out["firstShown"] = [CommChat.firstShown(count: 100, shown: 30),
                     CommChat.firstShown(count: 10, shown: 30),
                     CommChat.firstShown(count: 100, shown: 0),
                     CommChat.firstShown(count: 0, shown: 30)]
out["earlier"] = [CommChat.earlierLabel(hidden: 0), CommChat.earlierLabel(hidden: 1),
                  CommChat.earlierLabel(hidden: 12), CommChat.earlierLabel(hidden: 500)]
// person, steps, agent, note, steps: a window opening on the agent bubble
// (index 2, after hidden steps) still names the speaker.
out["opensWindow"] = [CommChat.opensRun(bubbles, at: 2, firstShown: 2),
                      CommChat.opensRun(bubbles, at: 2, firstShown: 0),
                      CommChat.opensRun(bubbles, at: 0, firstShown: 0),
                      CommChat.opensRun(bubbles, at: 4, firstShown: 4)]
print(String(data: try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]),
             encoding: .utf8)!)
'''


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.skip("Swift toolchain unavailable")
    tmp = tmp_path_factory.mktemp("comm-chat")
    source = tmp / "main.swift"
    source.write_text((PANEL / "CommChat.swift").read_text() + "\n" + HARNESS)
    exe = tmp / "probe"
    built = subprocess.run([swiftc, str(source), "-o", str(exe)],
                           capture_output=True, text=True, timeout=180)
    assert built.returncode == 0, built.stderr
    out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_turns_become_bubbles(ran):
    # Results dropped, empty words dropped, tool runs folded and a person's
    # or the agent's words end a run.
    assert ran["roles"] == ["person", "steps", "agent", "note", "steps"]
    assert ran["ids"] == [0, 1, 5, 7, 8]
    assert ran["texts"][0] == "what is up"
    assert ran["tools"][1] == ["Bash", "Grep", "Bash"]
    assert ran["tools"][4] == ["Read"]


def test_the_chat_draws_words_alone(ran):
    # The pills of tool steps are left out of the chat; the terminal has them.
    assert ran["chatRoles"] == ["person", "agent", "note"]
    for name, view in (("panel", PANEL / "MissionChatPane.swift"),
                       ("phone", PHONE / "CommChatView.swift")):
        text = view.read_text()
        assert "CommChat.chatBubbles(" in text, name
        assert "CommChat.bubbles(" not in text, name
        assert "stepsView" not in text, name


def test_a_run_reads_as_one_line(ran):
    assert ran["lines"] == ["⚙ 1 step · Read",
                            "⚙ 3 steps · Bash, Grep",
                            "⚙ 5 steps · A, B, C +2"]


def test_the_reveal_is_short_bounded_and_settles(ran):
    lo, mid, hi = ran["durations"]
    assert lo == pytest.approx(0.35)
    assert mid == pytest.approx(1.0)
    assert hi == pytest.approx(2.4)
    assert ran["revealed"] == [0, 0, 1000, 0]
    assert ran["monotone"] is True


def test_a_frame_is_a_pure_function_of_time(ran):
    shown, tail, state = ran["mid"]
    assert state == "typing"
    assert ran["midPrefix"] is True and ran["midTail"] is True
    assert ran["pure"] is True
    assert ran["end"] == [True, True, True]
    assert ran["reduced"] is True


def test_only_answers_that_arrive_while_open_type_themselves_in(ran):
    assert ran["animates"] == [True, False, False, False]


def test_a_sent_message_waits_until_the_journal_has_it(ran):
    # Whitespace-normalised match after the press; a turn older than the
    # press less the slack does not count.
    assert ran["landed"] == [True, False]
    # The landed one goes, the aged one goes, the refused one stays, the one
    # sent after the journal's turn still waits.
    assert ran["pending"] == ["c", "d"]


def test_the_pace_and_the_words(ran):
    assert ran["pause"] == [1.0, 1.0, 4.0]
    assert ran["chat"] == [True, False, False, True, True]
    assert ran["headline"] == ["online", "thinking", "offline", "ended", "starting", "older Mac"]
    assert ran["age"] == ["", "now", "5m", "2h", "3d"]


def test_a_helper_reads_as_its_own_line(ran):
    assert ran["helperLines"] == ["Explore · Find the chat view", "helper"]
    long = ran["helperLong"]
    assert long.startswith("bc-verifier · check check")
    assert long.endswith("…")
    assert len(long) <= len("bc-verifier · ") + 64


def test_a_helper_opens_onto_its_facts(ran):
    explore, bare = ran["helperFacts"]
    assert explore == [["Role", "Explore"], ["Task", "Find the chat view"],
                       ["Model", "haiku"], ["State", "working"],
                       ["Started by", "this session"], ["Id", "a1b2c3d4e5f6"]]
    assert bare == [["Role", "helper"], ["State", "working"],
                    ["Started by", "another helper"], ["Card", "Comm helpers"],
                    ["Id", "ff"]]


def test_both_chats_draw_a_line_per_live_helper():
    mac = (PANEL / "MissionChatPane.swift").read_text()
    assert "row?.0.subagentRows" in mac and "CommHelperRow(helper: helper" in mac
    support = (PANEL / "CommComposerSupport.swift").read_text()
    assert "CommChat.helperFacts(helper)" in support
    assert "CommWorkingRow.rain(t, reduced: reduceMotion, scale: 0.7)" in support
    phone = (PHONE / "CommChatView.swift").read_text()
    assert "row?.0.subagentRows" in phone and "ChatHelperLine(helper: helper" in phone
    assert "CommChat.helperFacts(helper)" in phone


def test_a_long_chat_draws_only_its_newest_bubbles(ran):
    assert ran["firstShown"] == [70, 0, 99, 0]
    assert ran["earlier"] == ["", "Show 1 earlier message",
                              "Show 12 earlier messages", "Show 30 earlier messages"]
    # At the window's top an agent or steps bubble carries the name; a
    # person's bubble never does.
    assert ran["opensWindow"] == [True, False, False, True]


def test_both_chats_window_and_open_on_the_newest():
    mac = (PANEL / "MissionChatPane.swift").read_text()
    phone = (PHONE / "CommChatView.swift").read_text()
    for source in (mac, phone):
        assert "CommChat.firstShown(count:" in source
        assert "CommChat.earlierLabel(hidden:" in source
        assert "shown = CommChat.shownAtFirst" in source
        assert "firstShown: start" in source
        # Drawing every bubble is what made a long chat slow.
        assert "ForEach(Array(bubbles.enumerated())" not in source
    # The Mac draws nothing until the first read lands, then jumps.
    assert "if log.loaded {" in mac
    assert ".onChange(of: log.loaded)" in mac
    # The phone jumps, unanimated, while it is still catching up.
    assert "if baseline < 0 || old == nil {" in phone
    assert ".onChange(of: baseline)" in phone


def test_the_chat_stack_is_eager_so_a_typed_reply_never_blanks_it():
    """6 Dec 2026: a lazy stack kept the first height of a reply that types
    itself out; held at the bottom, the scroll landed past the content and
    the chat went dark. The messages stack is `CommChatStack`: a plain
    `VStack` on macOS 15 and later, lazy only before 15, where the foot
    row's appearing is the only at-bottom signal."""
    src = (Path(__file__).resolve().parents[2] / "panel" / "Sources"
           / "BobPanel" / "MissionChatPane.swift").read_text()
    body = src.split("private func messages(", 1)[1].split("// MARK:", 1)[0]
    assert "LazyVStack" not in body
    assert "CommChatStack {" in body
    stack = src.split("private struct CommChatStack", 1)[1].split("// MARK:", 1)[0]
    eager, _, older = stack.partition("} else {")
    assert "if #available(macOS 15, *) {" in eager
    assert "VStack(alignment: .leading, spacing: 10) { content }" in eager
    assert "LazyVStack" not in eager
    assert "LazyVStack" in older
