"""The Swift half of the work card: the pair is byte-equal, the daemon's body
decodes (missing keys included), and live, folded, not reaching and the times
read the same on both apps."""

import json
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import work_in_hand
from tests import swift_build
from tests.test_work_in_hand import NOW, facts, heavy

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "panel" / "Sources" / "BobPanel"
PHONE = REPO / "ios" / "BobPhone"

COMPOSED = work_in_hand.compose(facts(heavy(), needs=[{
    "source": "queue", "title": "Push it?", "who": "Lead Agents",
    "ask_id": "a1", "at": NOW - 360}]))

HARNESS = r'''
let payload = #"""
__PAYLOAD__
"""#
let root = try! JSONSerialization.jsonObject(with: Data(payload.utf8)) as! [String: Any]
var out: [String: Any] = [:]
let full = WorkInHand.merged(WorkInHand.payload(fromJSON: root["full"]), into: nil)!
out["titles"] = full.body.building.map(\.title)
out["groups"] = full.body.queue.map(\.title)
out["counts"] = full.body.counts
out["press"] = full.body.needs.map(\.press)
let bare = WorkInHand.merged(WorkInHand.payload(fromJSON: root["bare"]), into: nil)!
out["bare"] = [bare.body.building.count, bare.body.queue.count, bare.body.needsMore]
// The same revision keeps the body and takes the new minute.
let same = WorkInHand.merged(WorkInHand.payload(fromJSON: root["same"]), into: full)!
out["same"] = [same.at, Double(same.body.building.count)]
out["none"] = WorkInHand.merged(WorkInHand.payload(fromJSON: nil), into: nil) == nil
out["live"] = [
    WorkInHand.isLive(newest: true, at: 1000, now: 1100),
    WorkInHand.isLive(newest: true, at: 1000, now: 1121),
    WorkInHand.isLive(newest: false, at: 1000, now: 1001),
]
let at = 1_700_000_000.0
out["stamp"] = [WorkInHand.stamp(live: true, at: at), WorkInHand.stamp(live: false, at: at)]
out["folded"] = WorkInHand.foldedNote(at: at)
out["clock"] = WorkInHand.clock(at)
out["lost"] = WorkInHand.notReaching
let now = 1_000_000.0
let spans: [Double] = [1320, 3900, 6000, 7200, 259200, 0]
var ages: [String] = []
for s in spans {
    let since: Double = s == 0 ? 0 : now - s
    ages.append(WorkInHand.age(since: since, now: now))
}
out["ages"] = ages
out["chips"] = WorkInHand.chips(full.body.counts).map { "\($0.label) \($0.value)" }
out["lightHeading"] = WorkInHand.buildingHeading(
    ["building": 1, "held": 1, "slots": 4], free: 3)
out["twoProjects"] = WorkInHand.buildingHeading(["building": 5, "slots": 0], free: 0)
out["states"] = ["building", "checking", "fixing", "waiting", "needs", "reviewing", "merging"]
    .map { [WorkInHand.stateWord($0), WorkInHand.symbol($0)] }
out["more"] = [WorkInHand.moreQueue(3), WorkInHand.moreRows(2)]
let blind = WorkInHand.merged(WorkInHand.payload(fromJSON: root["blind"]), into: nil)!
out["blind"] = [blind.body.unreadable, "\(blind.body.buildingMore)", "\(blind.body.mergingMore)"]
let data = try! JSONSerialization.data(withJSONObject: out)
print(String(data: data, encoding: .utf8)!)
'''


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    folder = tmp_path_factory.mktemp("work-in-hand")
    payload = json.dumps({
        "full": {"rev": COMPOSED["rev"], "at": 60.0, "body": COMPOSED["body"]},
        "bare": {"rev": "0a", "at": 60.0, "body": {}},
        "blind": {"rev": "0b", "at": 60.0, "body": {
            "unreadable": "no board", "building_more": 2, "merging_more": 3}},
        "same": {"rev": COMPOSED["rev"], "at": 120.0},
    }, ensure_ascii=False)
    source = (PANEL / "WorkInHand.swift").read_text(encoding="utf-8")
    exe = swift_build.build(
        [], name="work_in_hand",
        harness=source + HARNESS.replace("__PAYLOAD__", payload),
        harness_name="main.swift", timeout=180, missing="skip", into=folder)
    out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_pair_is_byte_equal():
    assert (PANEL / "WorkInHand.swift").read_bytes() == \
        (PHONE / "WorkInHand.swift").read_bytes()


def test_the_rule_is_foundation_only():
    text = (PANEL / "WorkInHand.swift").read_text()
    assert "import SwiftUI" not in text and "import AppKit" not in text


def test_the_python_body_decodes(ran):
    body = COMPOSED["body"]
    assert ran["titles"] == [r["title"] for r in body["building"]]
    assert ran["groups"] == [g["title"] for g in body["queue"]]
    assert ran["counts"] == COMPOSED["counts"]
    assert ran["press"] == ["answer"]


def test_missing_keys_are_defaults(ran):
    assert ran["bare"] == [0, 0, 0]
    assert ran["none"] is True


def test_the_same_revision_keeps_the_body(ran):
    assert ran["same"] == [120.0, 4.0]


def test_live_is_the_newest_and_fresh(ran):
    assert ran["live"] == [True, False, False]


def test_folded_and_not_reaching_words(ran):
    clock = ran["clock"]
    assert ran["stamp"] == [f"live \u00b7 {clock}", f"as of {clock}"]
    assert ran["folded"] == f"As of {clock} \u00b7 see the newest below"
    assert ran["lost"] == "Not reaching Dark Army"


def test_the_times(ran):
    assert ran["ages"] == ["22 min", "1 h 05", "1 h 40", "2 h", "3 d", ""]


def test_the_chips_and_headings(ran):
    assert ran["chips"] == ["Needs you 1", "Building 4 of 4", "Merging 2",
                            "Queued 8"]
    assert ran["lightHeading"] == "Building \u00b7 1 of 4 slots \u00b7 3 free"
    assert ran["twoProjects"] == "Building \u00b7 5"
    assert ran["more"] == ["+3 more waiting \u00b7 Open the board",
                           "+2 more \u00b7 Open the board"]


def test_every_state_is_a_word_and_a_symbol(ran):
    words = [w for w, _ in ran["states"]]
    symbols = [s for _, s in ran["states"]]
    assert all(words) and all(symbols)
    assert len(set(symbols)) == len(symbols)
    assert words[2] == "Fixing findings" and words[4] == "Needs you"


def test_unreadable_and_trimmed_rows_decode(ran):
    assert ran["blind"] == ["no board", "2", "3"]


@pytest.mark.parametrize("folder", ["panel/Sources/BobPanel", "ios/BobPhone"])
def test_live_ends_with_the_minute_not_with_the_next_page(folder):
    view = (REPO / folder / "WorkInHandCard.swift").read_text()
    assert "TimelineView(.everyMinute)" in view
