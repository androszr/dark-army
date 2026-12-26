"""Quick decisions and one check keep their button under the thumb.

The two Foundation rule files (`DecisionWalk.swift`,
`ManualCheckPages.swift`) run under `swiftc`; the rest are source rules on
the two screens. The screens in a window are `DecideFlowTests.swift`.
Contract: `docs/phone-contract.md`, *Quick decisions walks Done and planned
cards one at a time* and *Manual checks open from*.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon.api_server import ApiServer

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
VIEWS = ("QuickDecisionsView.swift", "ManualChecksView.swift")
RULES = ("DecisionWalk.swift", "ManualCheckPages.swift", "ManualCheckModels.swift",
         "ManualCheckRules.swift", "CardCheckRule.swift")

STUBS = '''import Foundation

extension KeyedDecodingContainer {
    func value<T: Decodable>(_ key: Key, _ fallback: T) -> T {
        ((try? decodeIfPresent(T.self, forKey: key)) ?? nil) ?? fallback
    }
}
'''

MAIN = '''import Foundation

var failed: [String] = []
func check(_ ok: Bool, _ what: String) { if !ok { failed.append(what) } }

var walk = DecisionWalk()
walk.sync(["a", "b", "c"])
check(walk.counter == "1 of 3", "counter")
walk.decide("a", .merged)
walk.show(walk.next(after: "a"))
walk.decide("b", .skipped)
walk.show("c")
walk.decide("c", .started)
walk.show(walk.next(after: "c"))
check(walk.finished, "skip and start end the walk")
check(walk.tally == "You sent 1 to merge, started 1 and skipped 1.", walk.tally)
walk.takeBack("a")
check(walk.finished, "a refusal never turns the page back")
check(walk.tally == "You started 1 and skipped 1.", walk.tally)
check(walk.left == 1, "left")
walk.sync(["a"])
check(walk.ids == ["a", "b", "c"], "a pressed card stays")

var open = ManualCheckEntry()
open.path = "o"
open.status = "open"
open.project = "inkwell"
open.stepsPreview = "1. Look.\\n2. Press."
var passed = ManualCheckEntry()
passed.path = "p"
passed.status = "passed"
var bad = ManualCheckEntry()
bad.path = "m"
bad.malformed = true
let pages = ManualCheckPages.pages([passed, open, bad])
check(pages.open.map(\\.path) == ["o"], "open")
check(pages.never.map(\\.path) == ["m"], "never")
check(ManualCheckPages.counts(pages)["passed"] == "1", "counts")
check(ManualCheckPages.counts(nil).isEmpty, "no counts before the read")
check(ManualCheckPages.stepCount(open.stepsPreview) == 2, "steps")
check(ManualCheckPages.stepCount(String(repeating: "x", count: 400)) == nil, "cut")
check(ManualCheckPages.verdict(state: "queued", status: "passed", words: "",
                               unconfirmed: "u") == .waiting, "queued is not recorded")
check(ManualCheckPages.verdict(state: "done", status: "failed", words: "",
                               unconfirmed: "u") == .recorded("failed"), "done")

print(failed.isEmpty ? "OK" : failed.joined(separator: "; "))
'''


def source(name: str) -> str:
    return (PHONE / name).read_text(encoding="utf-8")


def code(name: str) -> str:
    return "\n".join(line for line in source(name).splitlines()
                     if not line.strip().startswith("//"))


def held_closures(text: str) -> list[str]:
    """The bodies of the closures `CardPress.hold` keeps."""
    out = []
    for found in re.finditer(r"await CardPress\.hold\(", text):
        start = text.index("{", found.end())
        depth = 0
        for index in range(start, len(text)):
            depth += {"{": 1, "}": -1}.get(text[index], 0)
            if depth == 0:
                out.append(text[start + 1:index])
                break
    return out


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("swiftc") is None, reason="swiftc unavailable")
def test_the_rules_run(tmp_path):
    (tmp_path / "Stubs.swift").write_text(STUBS, encoding="utf-8")
    (tmp_path / "main.swift").write_text(MAIN, encoding="utf-8")
    binary = tmp_path / "rules"
    subprocess.run(
        ["swiftc", "-o", str(binary), str(tmp_path / "Stubs.swift"),
         str(tmp_path / "main.swift"), *[str(PHONE / name) for name in RULES]],
        check=True, capture_output=True, text=True, timeout=300)
    out = subprocess.run([str(binary)], capture_output=True, text=True,
                         timeout=60).stdout.strip()
    assert out == "OK", out


def test_the_rule_files_are_foundation_only():
    for name in ("DecisionWalk.swift", "ManualCheckPages.swift"):
        assert re.findall(r"^import (\w+)", source(name), re.M) == ["Foundation"], name


def test_neither_screen_arms_or_draws_its_own_glass():
    for name in VIEWS:
        text = code(name)
        assert ".glassEffect(" not in text, name
        assert "Arm()" not in text and "Really" not in text, name
        assert "client.post(" not in text, name
        assert "LookActionBar(" in text, name


def test_a_held_press_names_no_view_state_and_goes_through_the_queue():
    state = re.compile(
        r"\b(self|walk|pressed|shown|snapshot|items|fulls|records|document|entry|note|"
        r"writing|ticked|report|fetch)\b")
    for name in VIEWS:
        closures = held_closures(code(name))
        assert closures, name
        for body in closures:
            assert "client.enqueueHeld(" in body, (name, body)
            assert "client.post(" not in body, name
            bare = re.sub(r'"[^"]*"|\w+:', "", body)
            assert not state.search(bare), (name, body)


def test_every_action_sent_is_one_both_doors_carry():
    table = dict(re.findall(r'static let (\w+) = "(\w+)"', source("Actions.swift")))
    text = "".join(code(n) for n in (*VIEWS, "QuickDecisions.swift"))
    sent = {table[name] for name in re.findall(r"PhoneActions\.(\w+)", text)}
    assert sent == {"board_review_merge", "board_merge_fix", "board_dispatch",
                    "board_approve_plan", "board_manual_outcome"}
    for verb in sent:
        assert verb in ApiServer.LAN_ACTIONS, verb
        assert verb in ApiServer.REMOTE_ACTIONS, verb


def test_a_check_in_the_unsent_list_is_named_in_words():
    assert ('case PhoneActions.boardManualOutcome: return "Record a check"'
            in source("Receipts.swift"))


def test_the_walk_counts_without_words():
    analytics = source("PhoneAnalytics.swift")
    body = analytics.split('track("phone_decisions_closed"', 1)[1].split("])", 1)[0]
    assert re.findall(r'"(\w+)":', body) == [
        "merged", "fixed", "started", "skipped", "left", "duration_seconds"]
    assert ".word(" not in body
