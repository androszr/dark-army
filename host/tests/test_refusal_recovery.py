# host/tests/test_refusal_recovery.py
"""`RefusalRecovery` and `CardSaveMerge`, the one rule both clients repeat.

The panel's and the phone's copies are byte-equal from the enum's header
down; the code list, the verb lists and the analytics allow-lists agree with
the daemon; and a `swiftc` harness over the phone copy runs the move table
and the merge cases (`docs/phone-contract.md`, *A refused press says what to
do next*).
"""

from __future__ import annotations

import pathlib
import re
import subprocess

import pytest

from dark_army_daemon import api_server, panel_analytics, phone_analytics, refusals
from tests import swift_build

ROOT = pathlib.Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel" / "RefusalRecovery.swift"
PHONE = ROOT / "ios" / "BobPhone" / "RefusalRecovery.swift"


def _tail(path: pathlib.Path) -> str:
    text = path.read_text()
    return text[text.index("enum RefusalRecovery {"):]


def _set(text: str, name: str) -> list[str]:
    body = re.search(rf"static let {name}: (?:Set<String>|\[String\]) = \[(.*?)\]",
                     text, re.S).group(1)
    return re.findall(r'"([^"]+)"', body)


def test_the_two_copies_are_byte_equal_from_the_enum_down():
    assert _tail(PANEL) == _tail(PHONE)


def test_the_codes_equal_the_daemons_in_order():
    assert _set(_tail(PANEL), "codes") == list(refusals.CODES)


def test_the_analytics_sets_equal_the_codes_plus_none():
    expected = frozenset(refusals.CODES + ("none",))
    assert phone_analytics.PHONE_EVENTS["phone_request_failed"]["refusal"] == expected
    assert phone_analytics.PHONE_EVENTS["phone_retry_pressed"]["refusal"] == expected
    assert panel_analytics.PANEL_EVENTS["panel_request_failed"]["refusal"] == expected
    assert panel_analytics.PANEL_EVENTS["panel_retry_pressed"]["refusal"] == expected


def test_the_automatic_list_is_one_verb_and_disjoint_from_the_armed_verbs():
    text = _tail(PANEL)
    auto = set(_set(text, "autoRetryVerbs"))
    armed = set(_set(text, "armedVerbs"))
    assert auto <= {"board_update"}
    assert not auto & armed


def test_the_armed_verbs_cover_every_launcher_and_destructive_verb():
    armed = set(_set(_tail(PANEL), "armedVerbs"))
    named = {"board_dispatch", "board_refine", "board_delete", "board_merge",
             "board_review_merge", "stop_session", "delete_agent",
             "board_start_batch", "board_start_epic", "board_start_project",
             "board_clear_done"}
    assert named <= armed
    reachable = set(api_server.ApiServer.LAN_ACTIONS) | set(
        api_server.ApiServer._LAN_BOARD)
    for verb in named - {"stop_session", "delete_agent"}:
        assert verb in reachable, verb


HARNESS = r'''
import Foundation

func show(_ pairs: [(String, String)]) {
    print(pairs.map { "\($0.0)=\($0.1)" }.joined(separator: ";"))
}

let base = ["title": "a", "summary": "s", "tool": "claude"]
var out: [(String, String)] = []

func describe(_ r: [String: String]?) -> String {
    guard let r else { return "nil" }
    return r.sorted { $0.key < $1.key }.map { "\($0.key):\($0.value)" }.joined(separator: ",")
}

out.append(("nochange", describe(CardSaveMerge.resend(base: base, mine: base, theirs: base))))
out.append(("disjoint", describe(CardSaveMerge.resend(
    base: base, mine: ["title": "b", "summary": "s", "tool": "claude"],
    theirs: ["title": "a", "summary": "other", "tool": "claude"]))))
out.append(("same", describe(CardSaveMerge.resend(
    base: base, mine: ["title": "b"], theirs: ["title": "c"]))))
out.append(("absent", describe(CardSaveMerge.resend(
    base: base, mine: ["title": "b"], theirs: [:]))))
out.append(("both_same_value", describe(CardSaveMerge.resend(
    base: base, mine: ["title": "b"], theirs: ["title": "b"]))))
out.append(("first", "\(RefusalRecovery.move(verb: "board_update", refusal: "stale", attempt: 0))"))
out.append(("second", "\(RefusalRecovery.move(verb: "board_update", refusal: "stale", attempt: 1))"))
out.append(("start_busy", "\(RefusalRecovery.move(verb: "board_dispatch", refusal: "busy", attempt: 0))"))
out.append(("start_stale", "\(RefusalRecovery.move(verb: "board_dispatch", refusal: "stale", attempt: 0))"))
out.append(("already", "\(RefusalRecovery.move(verb: "board_dispatch", refusal: "already", attempt: 0))"))
out.append(("unknown", "\(RefusalRecovery.move(verb: "board_dispatch", refusal: "zzz", attempt: 0))"))
show(out)
'''


@pytest.mark.slow
def test_the_move_table_and_the_merge_through_swiftc(tmp_path):
    binary = swift_build.build([PHONE], name="refusal-recovery", harness=HARNESS,
                               timeout=180, missing="fail", into=tmp_path)
    raw = subprocess.run([str(binary)], capture_output=True, text=True,
                         timeout=60, check=True).stdout
    got = dict(pair.split("=", 1) for pair in raw.strip().split(";"))
    assert got["nochange"] == "nil"
    assert got["disjoint"] == "title:b"
    assert got["same"] == "nil"
    assert got["absent"] == "nil"
    assert got["both_same_value"] == "title:b"
    assert got["first"] == "autoRetryOnce"
    assert got["second"] == "showReason"
    assert got["start_busy"] == "offerRetry"
    assert got["start_stale"] == "offerRetry"
    assert got["already"] == "readAsDone"
    assert got["unknown"] == "showReason"
