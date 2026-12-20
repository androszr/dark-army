# host/tests/test_comm_receipt_helpers.py
"""A chat exchange is not finished while a helper still runs (20 Dec 2026).

Mission Control ended a turn on "the verifier is still running" and the
chat drew "✓ Finished 14:45" above that verifier's live working line: the
receipt waited on the agent's own turn and ignored the helpers it started.
`CommChat.exchangeOpen` is the one rule, in the byte-equal shared file, and
both chats gate the newest receipt on it.
"""

import json
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "panel" / "Sources" / "BobPanel"
PHONE = REPO / "ios" / "BobPhone"

HARNESS = r'''
let utc = { () -> Calendar in var c = Calendar(identifier: .gregorian); c.timeZone = TimeZone(identifier: "UTC")!; return c }()
let turns = [
    CommChat.Turn(seq: 1, kind: "user", ts: 1797116400, text: "build it"),
    CommChat.Turn(seq: 2, kind: "agent", ts: 1797116430, text: "the verifier is still running"),
]
var out: [String: Any] = [:]
out["open"] = [CommChat.exchangeOpen(running: false, helpers: 0),
               CommChat.exchangeOpen(running: true, helpers: 0),
               CommChat.exchangeOpen(running: false, helpers: 1),
               CommChat.exchangeOpen(running: true, helpers: 2)]
let helperBusy = CommChat.receipts(turns, running: CommChat.exchangeOpen(running: false, helpers: 1),
                                   calendar: utc)
out["helperBusy"] = helperBusy.count
let settled = CommChat.receipts(turns, running: CommChat.exchangeOpen(running: false, helpers: 0),
                                calendar: utc)
out["settled"] = settled.keys.sorted()
print(String(data: try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]),
             encoding: .utf8)!)
'''


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("comm-receipt-helpers")
    source = tmp / "main.swift"
    source.write_text((PANEL / "CommChat.swift").read_text() + "\n" + HARNESS)
    exe = tmp / "probe"
    swift_build.build([], name=exe.name, harness=source.read_text(encoding="utf-8"),
                      harness_name=source.name, timeout=180, missing="skip",
                      into=exe.parent)
    out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_running_helper_keeps_the_exchange_open(ran):
    assert ran["open"] == [False, True, True, True]


def test_the_receipt_waits_for_the_helper(ran):
    # The newest exchange has no "Finished" while a helper runs, and gets it
    # once the helper is gone.
    assert ran["helperBusy"] == 0
    assert ran["settled"] == [2]


def test_both_chats_gate_the_receipt_on_helpers():
    mac = (PANEL / "MissionChatPane.swift").read_text()
    phone = (PHONE / "CommChatView.swift").read_text()
    assert "CommChat.exchangeOpen(running: running, helpers: helpers.count)" in mac
    assert "!(open && bubble.id > lastAskId)" in mac
    assert "!(running && bubble.id > lastAskId)" not in mac
    assert "CommChat.exchangeOpen(running: running," in phone
    assert "CommChat.receipts(chatTurns, running: running)" not in phone
