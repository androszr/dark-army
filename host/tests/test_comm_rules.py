# host/tests/test_comm_rules.py
"""The Comm tab's shared rules and its phone view.

`CommRules` is one Foundation-only enum, byte-pinned Mac/phone from the
`enum CommRules {` marker down (`test_run_figures.py`'s idiom), and its two
functions are run under `swiftc` rather than read (`test_cast.py`'s idiom).
The phone view is checked by grep for the rules `docs/phone-contract.md`
already pins on every other screen: no clipped prose, no text-size ceiling,
no spinner, every glyph a labelled button.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.xcode_project import member_problems
from tests import swift_build

REPO = Path(__file__).resolve().parents[2]
PANEL_FILE = REPO / "panel" / "Sources" / "BobPanel" / "CommRules.swift"
PHONE_FILE = REPO / "ios" / "BobPhone" / "CommRules.swift"
COMM_VIEW = REPO / "ios" / "BobPhone" / "CommView.swift"
APP = REPO / "ios" / "BobPhone" / "BobPhoneApp.swift"
MARKER = "enum CommRules {"


def _shared(path: Path) -> str:
    lines = path.read_text().splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.rstrip("\n") == MARKER]
    assert len(starts) == 1, f"expected one {MARKER!r} line in {path}"
    return "".join(lines[starts[0]:])


# --- the byte-pinned pair ------------------------------------------------------


def test_the_panel_and_phone_share_one_rule():
    panel, phone = _shared(PANEL_FILE), _shared(PHONE_FILE)
    for name, region in (("panel", panel), ("phone", phone)):
        assert len(region) >= 800, f"parsed too little from the {name} copy"
        assert "static func line(from text: String) -> String" in region
        assert "static func status(" in region
        assert "static func canAsk(status: String) -> Bool" in region
        assert "static func showsEnd(status: String) -> Bool" in region
        assert '(label: "Clear", question: "/clear")' in region
        assert "static func isKey(_ question: String) -> Bool" in region
    assert panel == phone, (
        "ios/BobPhone/CommRules.swift has drifted from the panel's copy — "
        "mirror the edit onto the other side; never re-baseline one side.")
    for path in (PANEL_FILE, PHONE_FILE):
        text = path.read_text()
        assert "import Foundation" in text
        assert "SwiftUI" not in _shared(path)


def test_the_phone_project_compiles_both_new_files():
    # Membership read from the project's records (`tests/xcode_project.py`),
    # not its comment strings.
    assert member_problems({
        "BobPhone/CommRules.swift": frozenset({"BobPhone"}),
        "BobPhone/CommView.swift": frozenset({"BobPhone"}),
    }) == []


def test_the_phone_project_compiles_the_three_new_files():
    """The pbxproj has no synchronised group: a file not listed four times
    (build file, reference, group child, Sources phase) parses under the
    floor and never ships."""
    # Membership read from the project's records (`tests/xcode_project.py`),
    # not its comment strings.
    assert member_problems({
        "BobPhone/ProjectChoice.swift": frozenset({"BobPhone"}),
        "BobPhone/ProjectScreen.swift": frozenset({"BobPhone"}),
        "BobPhoneTests/ProjectChoiceTests.swift": frozenset({"BobPhoneTests"}),
    }) == []


# --- the rules, run ------------------------------------------------------------


HARNESS = r'''
struct In: Decodable {
    let mode: String
    let text: String?
    let available: Bool?
    let alive: Bool?
    let exited: Bool?
    let sessionId: String?
    let rowState: String?
    let originBy: String?
    let missionSessionId: String?
    let tabSessionIds: [String]?
    let helpers: Int?
    let waiting: Bool?
}
let input = try! JSONDecoder().decode(In.self, from: FileHandle.standardInput.readDataToEndOfFile())
var out: [String: Any] = [:]
if input.mode == "line" {
    out["line"] = CommRules.line(from: input.text!)
} else if input.mode == "message" {
    out["message"] = CommRules.message(from: input.text!)
    out["length"] = CommRules.length(of: input.text!)
    out["over"] = CommRules.isOverCap(input.text!)
    out["counter"] = CommRules.counter(length: CommRules.length(of: input.text!))
    out["bucket"] = CommRules.charsBucket(CommRules.length(of: input.text!))
} else if input.mode == "chip_label" {
    out["label"] = CommRules.chipLabel(for: input.text!) ?? NSNull()
    out["chiefChips"] = CommRules.chiefChips.map { [$0.key, $0.label, $0.question] }
} else if input.mode == "phrase_query" {
    out["query"] = CommRules.phraseQuery(in: input.text!) ?? NSNull()
} else if input.mode == "chief_phrases" {
    out["labels"] = CommRules.chiefPhrases(matching: input.text!).map { $0.label }
} else if input.mode == "mission_row" {
    out["isMissionRow"] = CommRules.isMissionRow(
        sessionId: input.sessionId!, originBy: input.originBy!,
        missionSessionId: input.missionSessionId!,
        tabSessionIds: input.tabSessionIds ?? [])
    out["staysOffFleet"] = CommRules.staysOffFleet(
        sessionId: input.sessionId!, originBy: input.originBy!,
        missionSessionId: input.missionSessionId!,
        tabSessionIds: input.tabSessionIds ?? [],
        helpers: input.helpers ?? 0, waiting: input.waiting ?? false)
} else {
    let status = CommRules.status(available: input.available!, alive: input.alive!,
                                  exited: input.exited!, sessionId: input.sessionId!,
                                  rowState: input.rowState!)
    out["status"] = status
    out["canAsk"] = CommRules.canAsk(status: status)
    out["showsEnd"] = CommRules.showsEnd(status: status)
    out["showsOpen"] = CommRules.showsOpen(status: status)
    out["chips"] = CommRules.chips.map { [$0.label, $0.question] }
}
let data = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
'''


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("comm-probe")
    path = tmp / "CommProbe.swift"
    path.write_text(PANEL_FILE.read_text() + "\n" + HARNESS)
    executable = tmp / "CommProbe"
    swift_build.build([], name=executable.name, harness=path.read_text(encoding="utf-8"),
                      harness_name=path.name, timeout=180, missing="skip",
                      into=executable.parent)

    def run(payload: dict) -> dict:
        ran = subprocess.run([str(executable)], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=30)
        assert ran.returncode == 0, ran.stderr
        return json.loads(ran.stdout)

    return run


def test_line_collapses_whitespace_clamps_and_empties(probe):
    assert probe({"mode": "line", "text": "a\n\nb  c"})["line"] == "a b c"
    assert probe({"mode": "line", "text": "   \n\t "})["line"] == ""
    assert len(probe({"mode": "line", "text": "x" * 2001})["line"]) == 2000
    assert probe({"mode": "line", "text": " What's the timeline? "})["line"] \
        == "What's the timeline?"


def test_message_keeps_line_breaks_and_tidies_the_edges(probe):
    """The chat's message: line breaks kept (sent as one bracketed paste),
    trailing spaces and edge blank lines dropped, inner blank runs folded,
    and a one-line message exactly `line`'s."""
    def message(text):
        return probe({"mode": "message", "text": text})["message"]
    assert message("first  \r\n\n\n  - two\n\n") == "first\n\n  - two"
    assert message("\n\n just one   line \n") == "just one line"
    assert message(" \n\t\n") == ""
    assert len(message("a\n" + "x" * 3000)) == 2000


def test_the_clamp_counts_code_points_as_the_daemon_does(probe):
    """`terminal_input` refuses a line over `TERMINAL_MAX_INPUT_CHARS` by
    Python's `len()` — code points. A Swift `Character` can be several
    scalars (`e` + combining acute is one Character, two code points), so
    a Character clamp could still hand the daemon a line it refuses."""
    from dark_army_daemon.daemon import TERMINAL_MAX_INPUT_CHARS
    assert TERMINAL_MAX_INPUT_CHARS == 2000
    grapheme = "e\u0301"
    assert len(grapheme) == 2
    out = probe({"mode": "line", "text": grapheme * 1500})["line"]
    assert len(out) == 2000, "clamped on code points, not Characters"
    assert out.startswith(grapheme) and out.endswith(grapheme)
    flag = "\U0001F1F5\U0001F1F1"  # one flag, two scalars
    out = probe({"mode": "line", "text": flag * 1001})["line"]
    assert len(out) == 2000


_STATUS_SHAPES = [
    ({"available": False, "alive": False, "exited": False, "sessionId": "", "rowState": ""},
     "older Mac", False, False, False),
    ({"available": True, "alive": False, "exited": False, "sessionId": "", "rowState": ""},
     "off", False, False, True),
    ({"available": True, "alive": False, "exited": True, "sessionId": "s", "rowState": ""},
     "ended", False, False, True),
    ({"available": True, "alive": True, "exited": False, "sessionId": "", "rowState": ""},
     "starting", False, True, False),
    ({"available": True, "alive": True, "exited": False, "sessionId": "s", "rowState": "running"},
     "thinking", True, True, False),
    ({"available": True, "alive": True, "exited": False, "sessionId": "s", "rowState": "sleeping"},
     "ready", True, True, False),
]


@pytest.mark.parametrize("shape,expected,ask,end,shows_open", _STATUS_SHAPES)
def test_status_over_the_six_shapes(probe, shape, expected, ask, end, shows_open):
    out = probe({"mode": "status", **shape})
    assert out["status"] == expected
    assert out["canAsk"] is ask
    assert out["showsEnd"] is end
    assert out["showsOpen"] is shows_open


@pytest.mark.parametrize("shape,expected,ask,end,shows_open", _STATUS_SHAPES)
def test_shows_open_over_the_six_shapes(probe, shape, expected, ask, end, shows_open):
    """`showsOpen` is executed, not only byte-pinned: off and ended, nothing else."""
    del expected, ask, end
    assert probe({"mode": "status", **shape})["showsOpen"] is shows_open


def test_the_four_chips(probe):
    out = probe({"mode": "status", "available": True, "alive": True,
                 "exited": False, "sessionId": "s", "rowState": ""})
    chips = out["chips"]
    assert [c[0] for c in chips] == ["Clear", "Stop", "Needs me", "Continue"]
    assert chips[0][1] == "/clear"
    assert chips[1][1] == "\x1b"   # Stop is the Escape key, not a line
    for label, question in chips:
        assert label.strip() and question


def test_only_stop_is_a_key():
    # `isKey` routes Stop through raw bytes; every other chip is a line.
    for path in (PANEL_FILE, PHONE_FILE):
        text = path.read_text(encoding="utf-8")
        assert 'static let stopKey = "\\u{1b}"' in text
        assert "question == stopKey" in text


@pytest.mark.parametrize("sid,by,mission,expected", [
    ("s1", "", "s1", True),        # the record's last-bound id
    ("s2", "mission", "", True),   # the stamp, before the record learns the id
    ("s2", "mission", "s1", True),
    ("s3", "", "s1", False),       # another session
    ("", "", "", False),           # nothing known — never everything
    ("s4", "card-start", "", False),
])
def test_a_mission_row_is_known_by_id_or_stamp(probe, sid, by, mission, expected):
    out = probe({"mode": "mission_row", "sessionId": sid, "originBy": by,
                 "missionSessionId": mission})
    assert out["isMissionRow"] is expected


@pytest.mark.parametrize("sid,tabs,expected", [
    ("t1", ["t1", "t2"], True),    # an extra Comm tab that lost its stamp
    ("t3", ["t1", "t2"], False),   # a session that is no tab
    ("", ["", "t1"], False),       # an unbound tab never matches everything
])
def test_an_extra_comm_tab_is_mission_control_too(probe, sid, tabs, expected):
    out = probe({"mode": "mission_row", "sessionId": sid, "originBy": "",
                 "missionSessionId": "s1", "tabSessionIds": tabs})
    assert out["isMissionRow"] is expected


@pytest.mark.parametrize("sid,by,helpers,waiting,expected", [
    ("s1", "", 0, False, True),          # Lead Agents, no helpers: off Fleet
    ("s1", "", 1, False, False),         # a live helper: on Fleet, beside it
    ("s2", "mission", 2, False, False),  # by the stamp too
    ("s1", "", 1, True, True),           # waiting: a standing chat never reads as waiting
    ("s3", "", 0, False, False),         # any other session is always on Fleet
    ("s3", "", 0, True, False),
])
def test_mission_control_shows_on_fleet_only_with_live_helpers(
        probe, sid, by, helpers, waiting, expected):
    """Its brief promises a helper it spawns shows up on Fleet: the row is
    kept while it has live helpers and is not waiting on a person."""
    out = probe({"mode": "mission_row", "sessionId": sid, "originBy": by,
                 "missionSessionId": "s1", "helpers": helpers, "waiting": waiting})
    assert out["staysOffFleet"] is expected


@pytest.mark.parametrize("path,start,end", [
    (REPO / "panel" / "Sources" / "BobPanel" / "PanelView.swift",
     "private var fleet: FleetFold {", "private var liveRows"),
    (REPO / "panel" / "Sources" / "BobPanel" / "FleetFold.swift",
     "static func build(", "fold.live ="),
    (REPO / "ios" / "BobPhone" / "FleetView.swift",
     "static func rows(snapshot: Snapshot) -> [Row] {", "static func stateWords("),
])
def test_both_fleet_lists_pass_the_extra_tabs(path, start, end):
    text = path.read_text()
    at = text.index(start)
    body = text[at:text.index(end, at)]
    if path.name == "PanelView.swift":
        # The fold is keyed on the mission's session and tabs and built in
        # `FleetFold.build`, which passes both to the rule.
        assert "mission: snapshot.mission" in body
        return
    if path.name == "FleetFold.swift":
        assert "missionSessionId: missionSessionId" in body
        assert "tabSessionIds: missionTabIds" in body
        return
    assert "snapshot.mission.tabs.map(\\.sessionId)" in body
    assert "tabSessionIds: tabs" in body


FLEET_VIEW = REPO / "ios" / "BobPhone" / "FleetView.swift"


def test_the_phone_fleet_keeps_mission_control_out_of_the_project_lists():
    """Lead Agents lives in Dark Army's checkout, so without the rule it
    is listed as work on that project; its home is the Comm tab."""
    text = FLEET_VIEW.read_text()
    start = text.index("static func rows(snapshot: Snapshot) -> [Row] {")
    body = text[start:text.index("static func stateWords(", start)]
    assert "CommRules.staysOffFleet(" in body
    assert "helpers: $0.agent.liveHelpers" in body
    assert "waiting: $0.category == .waiting" in body
    assert "missionSessionId: mission" in body
    assert "snapshot.mission.sessionId" in body
    # The chips' waiting counts and working dots drop Lead Agents'
    # rows the same way, on every tab (`ProjectChipFacts.live`).
    start = text.index("static func live(_ agents: Agents")
    body = text[start:text.index("\n    }\n", start)]
    assert "CommRules.isMissionRow(" in body
    assert "missionSessionId: mission" in body
    board = FLEET_VIEW.with_name("BoardView.swift").read_text()
    assert "live: client.snapshot.projectChipFacts" in board


PANEL_VIEW = REPO / "panel" / "Sources" / "BobPanel" / "PanelView.swift"


def test_the_mac_table_keeps_mission_control_out_of_the_project_lists():
    """The same rule on the Mac: every bucket the process table draws goes
    through one `rows(_:)` that drops Lead Agents' session, so the
    project tabs, the ACTIVE count and the badges never list it as work on
    Dark Army's checkout (Cipher under dark-army, 21 Sep 2026)."""
    text = PANEL_VIEW.read_text()
    start = text.index("private func rows(_ category: Category) -> [SectionRow] {")
    body = text[start:text.index("\n    }", start)]
    # The rule itself moved into `FleetFold.build` (panel-redraw-speed, item
    # 3); `rows(_:)` reads the cached fold, keyed on the mission's identity.
    assert "fleet.rows(category)" in body
    fold = (REPO / "panel" / "Sources" / "BobPanel" / "FleetFold.swift").read_text()
    build = fold[fold.index("static func build("):fold.index("fold.live =")]
    assert "CommRules.staysOffFleet(" in build
    assert "helpers: $0.subagents" in build
    assert "waiting: category == .waiting" in build
    assert "missionSessionId: missionSessionId" in build
    assert "fleetFolds.fold(agents: snapshot.agents, mission: snapshot.mission)" in text
    # No bucket is read raw: every `.rows(snapshot.agents)` outside the helper
    # would be a list that still shows Lead Agents.
    rest = text[:start] + text[start + len(body):]
    # One deliberate exception: the Map tab draws Lead Agents too, and
    # `missionLiveRows` reads the buckets keeping *only* its rows.
    m = rest.index("private var missionLiveRows: [SectionRow] {")
    mission = rest[m:rest.index("\n    }", m)]
    assert mission.count(".rows(snapshot.agents)") == 1
    assert "CommRules.isMissionRow(" in mission
    assert "!CommRules.isMissionRow(" not in mission
    assert ".rows(snapshot.agents)" not in rest.replace(mission, "")
    for name in ("liveRows", "finishedRows", "abandonedRows"):
        s = text.index(f"private var {name}: [SectionRow] {{")
        chunk = text[s:text.index("}", s) + 1]
        # `liveRows` reads the cached fold's live list (`FleetFold.live`, the
        # three live buckets less Lead Agents'); the others call `rows(`.
        assert ("fleet.live" if name == "liveRows" else "rows(") in chunk


# --- the phone view ------------------------------------------------------------


def _code(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def test_every_glyph_in_the_comm_view_is_a_labelled_button():
    for path in (COMM_VIEW, COMM_VIEW.parent / "CommChatView.swift"):
        lines = path.read_text().splitlines()
        for i, line in enumerate(lines):
            if "Image(systemName:" not in line:
                continue
            window = "\n".join(lines[i:i + 15])
            assert ".accessibilityLabel(" in window or ".accessibilityHidden(true)" in window, i + 1


def test_the_comm_view_writes_through_the_chosen_verbs_and_the_text_route():
    code = _code(COMM_VIEW.read_text())
    assert "PhoneActions.missionOpen" in code
    assert "PhoneActions.missionEnd" in code
    assert "PhoneActions.terminalInput" in code
    assert '"text": line' in code
    # Raw bytes only for Stop's Escape key, behind `isKey`: no typed line
    # ever takes the keystroke route.
    assert code.count('"bytes"') == 1
    press = code[code.index("private func press("):code.index("private func send(")]
    assert '"bytes"' in press and "CommRules.isKey(question) else { send(question)" in press
    # A pressed line never answers his open question, on either app.
    assert "let typed = pressed == nil" in code
    assert "let own = typed && photos.isEmpty ? ownWordsQuestion : nil" in code
    mac = _code((REPO / "panel/Sources/BobPanel/MissionChatPane.swift").read_text())
    assert "else { _ = send(question, ownWords: false)" in mac
    # Each page's chat talks to its own terminal; the field sends to the page
    # showing: main, or an extra terminal tab.
    assert "extra: extraTab?.sessionId, main: mission.sessionId" in code
    assert "CommChatView(client: client, session: pageSession(id)" in code
    assert "MessageField(" in code
    assert "arm.confirm(.missionEnd)" in code
    assert "openedThisVisit" in code, "one open per appearance"
    assert "Timer" not in code and ".task(" not in code, "never retry on a timer"


def test_the_comm_tab_is_the_chat_alone():
    """The phone always draws Lead Agents as a chat (5 Dec 2026): no
    terminal view, no view switch, no immersive mode and no terminal watch."""
    code = _code(COMM_VIEW.read_text())
    assert "fullScreenCover" not in code
    assert "CommTabRules" not in code and "syncWatch" not in code
    assert "ImmersiveTerminalKey" not in code
    assert "ImmersiveTerminalKey" not in APP.read_text()


def test_the_hide_keyboard_button_reaches_the_terminal():
    """SwiftTerm's `TerminalView.canPerformAction` answers false to
    `resignFirstResponder`, so a nil-targeted `sendAction` alone walks past
    the terminal and its keyboard never goes down (4 Dec 2026). The shared
    hide must end editing on the windows, which resigns the responder itself."""
    theme = (COMM_VIEW.parent / "Theme.swift").read_text()
    start = theme.index("static func hide()")
    body = theme[start:theme.index("\n    }\n", start)]
    assert "endEditing(true)" in body
    pane = (COMM_VIEW.parent / "TerminalPane.swift").read_text()
    assert "KeyboardHideButton.hide" in pane


# ── photos on a Comm message, and the send that no longer drops a line ──────

def test_inline_line_puts_the_photos_on_the_same_line():
    from dark_army_daemon import attachments
    assert attachments.inline_line("look", []) == "look"
    line = attachments.inline_line("what is this", ["/a/x.png", "/a/y.png"])
    assert line == "what is this (attached: /a/x.png, /a/y.png)"
    assert "\n" not in line
    assert attachments.inline_line("", ["/a/x.png"]).startswith("Look at the attached file")


def test_mission_control_may_read_the_attachments_folder_only():
    from dark_army_daemon import mission, paths
    rules = mission.allowed_tools("/x/dark-army")
    assert f"Read(//{str(paths.ATTACHMENTS_DIR).lstrip('/')}/**)" in rules
    assert f"Read(//{str(paths.STATE_DIR).lstrip('/')}/**)" not in rules


def test_the_phone_send_is_queued_and_keeps_a_refused_bubble():
    code = COMM_VIEW.read_text()
    send = code[code.index("private func send("):code.index("private func end(")]
    assert "client.enqueue(action: PhoneActions.terminalInput" in send
    assert 'fields["attachments"]' in send
    # The field empties only after the line was taken.
    assert send.index("guard refusal.isEmpty") < send.index("drafts.sent(key")
    # The record is the bubble, with both ways on when it did not go.
    assert "ChatOutgoing.bubbles(" in code
    assert "client.retryReceipt(id)" in code and "drafts.restore(" in code


def test_the_counter_shows_past_eighty_percent_and_over_the_cap_is_refused(probe):
    def ask(n):
        return probe({"mode": "message", "text": "x" * n})
    assert ask(1599)["counter"] == "" and ask(1600)["counter"] == "1,600 / 2,000"
    assert ask(2000)["counter"] == "2,000 / 2,000" and ask(2000)["over"] is False
    over = ask(2001)
    assert over["over"] is True and over["length"] == 2001
    assert [ask(n)["bucket"] for n in (10, 100, 500, 900)] == [
        "lt_50", "lt_200", "lt_800", "gte_800"]


def test_the_menu_folds_the_chips_once_the_chat_has_messages():
    """The "…" menu (13 Dec 2026) is the chips' home once a message exists:
    Needs me and Continue, a divider, Clear chat (confirmed on the phone
    only). Stop is the
    send button; an agent's own chat has no "Needs me"."""
    for path in (PANEL_FILE, PHONE_FILE):
        text = path.read_text(encoding="utf-8")
        assert "static func showsChips(messageCount: Int) -> Bool { messageCount == 0 }" in text
        assert "static func menuLines(mission: Bool)" in text
        assert 'static let clearLine = "/clear"' in text
        assert 'static let clearQuestion = "Clear this chat?"' in text
        assert 'static let clearVerb = "Clear"' in text


# --- the Chief Agent's status button -------------------------------------------


def test_the_chief_status_line_is_the_hosts_word_for_word():
    from dark_army_daemon import chief
    region = _shared(PANEL_FILE)
    assert '    static let chiefStatus: (label: String, question: String) = (\n' in region
    assert '        label: "Status & next",\n' in region
    assert f'        question: "{chief.STATUS_LINE}")\n' in region
    assert '"' not in chief.STATUS_LINE and "\\" not in chief.STATUS_LINE
    assert not chief.STATUS_LINE.startswith(("/", "!"))
    assert len(chief.STATUS_LINE) < 2000
    assert "Tally" in chief.STATUS_LINE
    assert "one AskUserQuestion headed Next" not in chief.STATUS_LINE
    plain = (" End with Next: a numbered list of up to three concrete steps you "
             "propose, your recommendation first and marked recommended, and "
             "Stand by for now last. Do not use AskUserQuestion for this; I will "
             "answer with a number or press Go.")
    assert chief.STATUS_LINE.endswith(plain)
    # Next steps answer in the reply; nothing is filed in the queue.
    assert "dark_army_queue_ask" not in chief.STATUS_LINE
    assert chief.STATUS_LINE.startswith("Status and next: answer in at most twelve short lines.")


def test_the_chief_chips_are_the_hosts_word_for_word():
    from dark_army_daemon import chief, panel_analytics
    region = _shared(PANEL_FILE)
    assert region.count("static let chiefChips") == 1
    for key, label, line in chief.CHIEF_CHIPS:
        assert f'(key: "{key}", label: "{label}", question: "{line}"),' in region
        assert '"' not in line and "\\" not in line
        assert not line.startswith(("/", "!"))
    assert tuple(k for k, _l, _q in chief.CHIEF_CHIPS) == panel_analytics.CHIEF_CHIP_KEYS
    assert "Tidy main" not in region and "Speed up" not in region


@pytest.mark.parametrize("draft,query", [
    ("/", ""), ("/le", "le"),
    ("", None), ("go", None), (" /", None), ("/le ", None), ("/a b", None),
    ("/\n", None),
])
def test_the_phrase_list_opens_only_on_a_lone_slash_word(probe, draft, query):
    assert probe({"mode": "phrase_query", "text": draft})["query"] == query


@pytest.mark.parametrize("query,labels", [
    ("", ["Status & next", "Go", "Fix it", "Leads?", "Lineup"]),
    ("l", ["Leads?", "Lineup"]),
    ("LI", ["Lineup"]),
    ("n", ["Status & next"]),
    ("it", ["Fix it"]),
    ("zz", []),
])
def test_typing_narrows_the_phrases_by_the_start_of_a_word(probe, query, labels):
    assert probe({"mode": "chief_phrases", "text": query})["labels"] == labels


def test_no_row_of_phrases_stands_above_either_box():
    """The row is gone from both apps; both offer the phrases on "/"."""
    mac = (REPO / "panel" / "Sources" / "BobPanel" / "MessageFieldDesk.swift").read_text()
    phone = (COMM_VIEW.parent / "MessageField.swift").read_text()
    assert "CommRules.phraseQuery(in: draft)" in mac
    assert "CommRules.phraseQuery(in: draft.text)" in phone
    assert "CommRules.chiefPhrases(matching:" in phone
    assert "showsChips(" not in COMM_VIEW.read_text()
    # An empty chat on the Mac has its starters; no row stands over the box.
    pane = (REPO / "panel" / "Sources" / "BobPanel" / "MissionChatPane.swift").read_text()
    assert not re.findall(r"chiefRow|CommRules\.\w*[cC]hips|menuLines|hrases\(",
                          re.sub(r"//.*", "", pane))


def test_chip_label_relabels_only_exact_lines(probe):
    from dark_army_daemon import chief

    def label(text):
        return probe({"mode": "chip_label", "text": text})["label"]

    chips = probe({"mode": "chip_label", "text": ""})["chiefChips"]
    assert [c[0] for c in chips][0] == "status" and len(chips) == 5
    for key, name, line in chief.CHIEF_CHIPS:
        assert label(line) == name
        assert label(line.replace(" ", "  ", 2)) == name
        assert label(line + " now") is None
    assert label(chief.STATUS_LINE) == "Status & next"
    assert label("Go") is None
    assert label("") is None
    assert label("Proceed with your recommendation") is None


def test_the_phrases_are_offered_only_in_the_chief_agents_chat():
    panel = REPO / "panel" / "Sources" / "BobPanel"
    pane = (panel / "MissionChatPane.swift").read_text()
    field = (panel / "MessageField.swift").read_text()
    assert "chief ? .chief : chips ? .lead : .agent" in pane
    pressed = field[field.index("private func pressPhrase("):]
    assert "guard route.sends" in pressed[:pressed.index("\n    }\n")]
    send = field[field.index("private func sendPhrase("):]
    send = send[:send.index("\n    }\n")]
    assert 'PanelAnalytics.track("chief_status_pressed", ["surface": "mac"])' in send
    assert 'PanelAnalytics.track("chief_chip_pressed"' in send
    assert "comm_completion_used" not in send
    assert "CommRules.chipLabel(for:" in pane
    phone = (COMM_VIEW.parent / "MessageField.swift").read_text()
    listed = phone[phone.index("private var slashList"):]
    listed = listed[:listed.index("\n    }\n")]
    assert "if chief, CommRules.canAsk(status: status)" in listed
    assert listed.index('drafts.setText("", for: key)') < listed.index("press(chip.question)")
    chat = (REPO / "ios" / "BobPhone" / "CommChatView.swift").read_text()
    assert "CommRules.chipLabel(for:" in chat


def test_the_fix_it_chip_is_delegated_never_done_by_the_chief():
    # The button says "fix it directly from here"; the Chief never writes
    # code, so his brief must say what the press means.
    brief = (Path(__file__).resolve().parents[2] / "docs" / "chief-agent-brief.md").read_text()
    rule = " ".join(brief[brief.index("**Fix it**"):].split()[:40])
    assert "dark_army_delegate" in rule and "never fix it yourself" in rule


def test_a_question_taken_to_his_chat_lands_where_the_chat_is():
    """Mac: Answer in chat shows the chat, not the terminal it was left on.
    Phone: a talk link leaves the queue, whose side has no stop button."""
    mac = _code((REPO / "panel/Sources/BobPanel/PanelView.swift").read_text())
    opener = mac.split("private func openChiefConversation(", 1)[1].split("private func ", 1)[0]
    assert opener.index("flippedForChat(") < opener.index("pressSupport(")
    phone = _code((REPO / "ios/BobPhone/CommView.swift").read_text())
    arm = phone.split("private func armTalkIfAsked()", 1)[1].split("private func ", 1)[0]
    assert arm.index("takeTalk()") < arm.index(".start(")
    # A start that outlasted a switch to the queue is stopped.
    assert "pane == .queue" in arm.split(".start(", 1)[1]
    # The queue is a side of the tab; a talk link shows the chat first.
    heard = phone.split(".onChange(of: router.talkSignal)", 1)[1].split(".onChange(", 1)[0]
    assert heard.index("pane = .chat") < heard.index("armTalkIfAsked()")
    bar = _code((REPO / "ios/BobPhone/PhoneTopBar.swift").read_text())
    talk = bar.split(".onChange(of: router.talkSignal)", 1)[1].split(".onChange(", 1)[0]
    assert "showingNeedsYou = false" in talk
