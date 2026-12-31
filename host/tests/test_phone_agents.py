"""The phone's Agents list: the waiting agent is first, one menu, refusals on
their own row (`docs/phone-contract.md`, *Agents*).

The rules are Foundation-only and run here under `swiftc`; the wiring is
pinned by source greps. The XCTest twins are `AgentsRulesTests` and
`AgentPressesTests`.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
RULES = PHONE / "AgentsRules.swift"
VIEWS = PHONE / "AgentsListViews.swift"
PRESSES = PHONE / "AgentPresses.swift"
FLEET = PHONE / "FleetView.swift"
TOOLS = PHONE / "ListTools.swift"

HARNESS = r'''
import Foundation

typealias Member = AgentsRules.Member
func row(_ id: String, _ bucket: String, wait: Double = 0, start: Double? = nil) -> Member {
    Member(key: id, sessionId: id, bucket: bucket, waitingSince: wait, startedAt: start)
}
let groups = AgentsRules.arrange(
    rows: [row("new", "running", start: 900), row("young", "waiting", wait: 800),
           row("old", "waiting", wait: 10), row("undated", "waiting"),
           row("lead", "waiting", wait: 1), row("chief", "running"),
           row("rest", "sleeping")],
    leads: [AgentsRules.Lead(tab: "", sessionId: "lead"),
            AgentsRules.Lead(tab: "t", sessionId: "quiet"),
            AgentsRules.Lead(tab: "c", sessionId: "chief", chief: true)],
    asking: ["lead"])
var out: [String: Any] = [:]
out["titles"] = AgentsRules.Group.allCases.map(\.title)
out["groups"] = AgentsRules.Group.allCases.map { (groups[$0] ?? []).map(\.key) }
out["left"] = [AgentsRules.timeLeft(remainingSeconds: 480, over: false),
               AgentsRules.timeLeft(remainingSeconds: 480, over: true),
               AgentsRules.timeLeft(remainingSeconds: nil, over: false)]
out["finished"] = ["done", "", "cut", "lost", "end"].map { AgentsRules.finished($0).words }
out["outside"] = [AgentsRules.outsideLine(1, project: "p", terminals: false),
                  AgentsRules.outsideLine(3, project: "p", terminals: false),
                  AgentsRules.outsideLine(0, project: "p", terminals: false)]
let data = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
print(String(data: data, encoding: .utf8)!)
'''


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text(encoding="utf-8")


def _code(path: Path) -> str:
    return "\n".join(line.split("//", 1)[0] for line in _read(path).splitlines())


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    binary = swift_build.build(
        [RULES], name="phone-agents", harness=HARNESS, timeout=240,
        into=tmp_path_factory.mktemp("phone-agents"))
    proc = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_the_waiting_agent_is_first(ran):
    assert ran["titles"] == ["Waiting for you", "Working", "Resting", "Leads"]
    waiting, working, resting, leads = ran["groups"]
    assert waiting == ["lead:", "old", "young", "undated"]
    assert working == ["new"]
    assert resting == ["rest"]
    assert leads == ["lead:t"]


def test_the_words_never_say_a_code_or_a_zero(ran):
    assert ran["left"] == ["8 min left", "", ""]
    assert ran["finished"] == ["Done", "Done", "Cut off", "Lost", "Ended"]
    assert ran["outside"] == ["1 more waits in other projects",
                              "3 more wait in other projects", ""]
    for code in ('"wait"', '"slp"', '"dead"', '"CTX"'):
        assert code not in _code(FLEET) + _code(VIEWS)


def test_a_press_is_never_thrown_away():
    assert "_ = await client.enqueue" not in _read(TOOLS)
    assert "AgentPresses.shared.press(" in _code(TOOLS)
    presses = _code(PRESSES)
    assert "client.enqueueHeld(" in presses and "client.enqueue(" in presses
    # The refusal is read off the ledger itself: `queueNote` ages off.
    assert "client.receipts.receipts" in presses and "queueNote(for:" not in presses


def test_no_question_stands_on_a_timed_arm():
    for path in (RULES, VIEWS, PRESSES):
        code = _code(path)
        assert "Arm()" not in code and "Arm(" not in code.replace("Alarm", ""), path.name
    assert ".lookAsk($ask)" in _code(FLEET)


def test_one_catch_up_row_and_no_recently_row():
    views = _code(VIEWS)
    assert views.count('title: "Catch up"') == 1
    assert 'title: "Recently"' not in views
    assert _code(FLEET).count("AgentsFoot(") == 1
    assert "RecentlySection" not in views


def test_the_old_pages_are_gone():
    every = "".join(_read(p) for p in PHONE.glob("*.swift"))
    for gone in ("struct TerminalsView", "Search the fleet", "Search the terminals",
                 'title: "Lead Agents"', "struct PhoneProcessRow"):
        assert gone not in every, gone


def test_the_row_takes_an_end_word_and_a_note():
    cards = _code(PHONE / "LookCards.swift")
    assert 'trailing: String = ""' in cards
    assert 'note: (words: String, putAway: () -> Void)? = nil' in cards


def test_the_swipe_and_the_menu_hang_off_the_list_rows_root():
    """`swipeActions` on a view inside the row's stack is not the row's; the
    modifier goes on the slice itself."""
    fleet = _code(FLEET)
    assert "slice(view, first: first, last: last).agentRowActions(" in fleet
    assert fleet.count(".agentRowActions(") == 1
    assert ".onChange(of: moreOpen)" in _code(TOOLS)


def test_a_row_is_resolved_in_every_bucket():
    fleet = _code(FLEET)
    assert "snapshot.agents.abandoned.first" in fleet
    assert fleet.count("snapshot.agents.row(session:") == 1


def test_the_chat_opens_its_lead_once_a_push():
    comm = _code(PHONE / "CommView.swift")
    assert "AgentsRules.leadToOpen(openTab, taken: openTabTaken" in comm
    assert "openTabTaken = true" in comm


def test_the_group_card_and_filter_wear_the_contrast_edge():
    views = _code(VIEWS)
    assert ".lookContrastEdge(AgentsCardOutline(first: first, last: last))" in views
    assert ".lookContrastEdge(Circle())" in views


def test_the_refusal_is_retired_on_receipts_change_and_unpairing_forgets_it():
    app = _code(PHONE / "BobPhoneApp.swift")
    assert ".onReceive(client.receipts.$receipts) { AgentPresses.shared.retire($0) }" in app
    client = _code(PHONE / "Client.swift")
    forget = client[client.index("private func forgetPairing()"):]
    assert forget.index("LookPresses.shared.undo()") < forget.index("AgentPresses.shared.forget()")


def test_the_menus_chat_opens_the_row_it_hangs_off():
    tools = _code(TOOLS)
    assert "TerminalSwitcher.open(agent, category: category, sheets: sheets)" in tools



def test_an_undo_takes_the_row_over_before_the_menu_lets_go():
    """Pinned after the menu's hold is dropped, the row would be held where it
    jumped to, not where it stood."""
    fleet = _code(FLEET)
    shut = fleet[fleet.index("menuShown: {"):]
    assert shut.index("holdUndo(presses.current?.id)") < shut.index('pins["menu"] = nil')
    # A hold that was never reported closed runs out by time alone: the watch
    # behind the list reads the held order and the words at the rows' ends.
    assert "StandingWatch(client: client, every: 10, read: standingNow" in fleet
    read = fleet.split("private func standingNow(", 1)[1].split("\n    }\n", 1)[0]
    assert "steadied(makeRoster(), now: now)" in read and "end.words" in read
    assert "anchors: anchors(at: now))" in fleet
