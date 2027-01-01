"""The phone agent sheet's Chat page and Details order (20 Dec 2026).

Source pins: the agent's middle tab is the Comm tab's chat (`CommChatView`)
under the agent's name, with one follow loop, and Details reads in a fixed
order. The Mac's byte-pinned chat file stays equal to the phone's. (The
plan's `git diff HEAD` check on the Mac files is left to the commit: other
sessions' uncommitted panel edits share this checkout.)
"""
from pathlib import Path

from tests.test_detail_tabs import _block, _code

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"


def _read(name):
    return (PHONE / name).read_text()


def _screen():
    conv = _read("ConversationView.swift")
    return conv.split("struct ConversationScreen: View", 1)[1].split(
        "struct ConversationRunRow", 1)[0]


def test_the_chip_reads_chat():
    assert 'self == .conversation ? "Chat" : rawValue' in _read("AgentScreen.swift")
    assert 'case conversation = "Conversation"' in _read("AgentScreen.swift")


def test_the_agent_chat_is_one_comm_chat_view():
    screen = _screen()
    assert screen.count("CommChatView(") == 1
    for needle in ("selected: true", "name: speaker",
                   "takenMark: ConversationLive.takenMark", ".map(\\.chatEcho)"):
        assert needle in screen, needle
    for banned in ("watchConversation", "followConversation", "catchUpConversation",
                   "ScrollView {", "ConversationFold."):
        assert banned not in screen, banned


def test_the_echoes_map_onto_the_chat():
    live = _read("ConversationLive.swift")
    assert "var chatEcho: CommChat.Echo" in live
    assert "unseen ? ConversationLive.notReceivedMark : \"\"" in live


def test_the_chat_bar_leads_and_the_composer_follows():
    screen = _screen()
    body = screen[screen.index("var body: some View"):screen.index("private var header")]
    chat = body.index("CommChatView(")
    assert body.index("header") < chat < body.index("dock")
    assert "asksInField: true" in body
    assert "showsStep: true" in body
    header = _block(screen, "private var header: some View")
    assert "ChatHeader(lead: .back(back), name: nickname" in header
    assert "MessageField(" in _block(screen, "private var dock: some View")


def test_the_agent_only_rows_are_gone():
    for path in PHONE.glob("*.swift"):
        text = path.read_text()
        assert "ConversationEchoRow" not in text, path.name
        assert "ConversationNowLine" not in text, path.name


def test_the_comm_chat_takes_a_name():
    chat = _read("CommChatView.swift")
    for needle in ("var name: String = CommChat.title",
                   "private var isMission: Bool { name == CommChat.title }",
                   "ChatAgentHeader(name: name)", '"\\(name): \\(CommChat.named(bubble.text',
                   "ChatWorkingLine(step: reading.step(session, conversation),\n" + " " * 40 + "ticking: selected, name: name)"):
        assert needle in chat, needle
    assert '"Nothing said here yet"' in _read("CommChat.swift")
    assert "ChatAgentHeader(name: CommChat.title)" not in chat
    assert '"Lead Agents is working"' not in chat


def test_details_reads_in_order():
    src = _read("AgentFactsView.swift")
    rest = _code(_block(src, "private var rest: some View"))
    needles = ["PhoneAgentFacts.head(", "body(for: agent)", "runFacts", "placeFacts",
               "originLead", "messageQueueBlock", "journey", "runRails",
               "CollaborationView("]
    positions = [rest.index(n) for n in needles]
    assert positions == sorted(positions)
    assert "AgentSheetLead.DetailsSection." in rest
    assert '"# stdout"' not in src
    section = src.split("struct PhoneDetailsSection", 1)[1].split("struct PhoneFactRow", 1)[0]
    for needle in ("LookCard {", ".accessibilityAddTraits(.isHeader)"):
        assert needle in section, needle


def test_the_mac_is_untouched():
    assert (ROOT / "panel/Sources/BobPanel/CommChat.swift").read_bytes() == (
        PHONE / "CommChat.swift").read_bytes()
