# host/tests/test_prepare_clock.py
"""`PrepareClock`: the setup step's running time, one rule on both clients.

The enum sits beside `WorktreePrepare` in the panel's `BoardModels.swift` and
the phone's `Models.swift` (the phone project lists each file, so no new file
is added), byte-pinned from `enum PrepareClock {` down and Foundation only. Its
functions are run under `swiftc`, not read (`test_comm_rules.py`'s idiom). The
four drawing sites must all go through it, and the daemon never formats the
time (`docs/card-worktrees.md`, *Prepare, then dispatch*).
"""

import json
import subprocess
from pathlib import Path

import pytest

from tests import swift_build
from tests.swift_source import block, read

REPO = Path(__file__).resolve().parents[2]
PANEL_MODELS = REPO / "panel" / "Sources" / "BobPanel" / "BoardModels.swift"
PHONE_MODELS = REPO / "ios" / "BobPhone" / "Models.swift"
PANEL_TILE = REPO / "panel" / "Sources" / "BobPanel" / "BoardCardView.swift"
PANEL_SHEET = REPO / "panel" / "Sources" / "BobPanel" / "BoardCardSheet.swift"
PHONE_CARD = REPO / "ios" / "BobPhone" / "CardDetailsPage.swift"
PHONE_BOARD = REPO / "ios" / "BobPhone" / "BoardTiles.swift"
MARKER = "enum PrepareClock {"
TICK = "TimelineView(.periodic(from: .now, by: 1))"

HARNESS = '''
import Foundation
let input = FileHandle.standardInput.readDataToEndOfFile()
let req = try! JSONSerialization.jsonObject(with: input) as! [String: Any]
func number(_ key: String) -> Double {
    let v = req[key]
    if let s = v as? String { return s == "inf" ? Double.infinity : Double(s)! }
    return (v as! NSNumber).doubleValue
}
var out: [String: Any] = [:]
if req["mode"] as? String == "words" {
    out["words"] = PrepareClock.words(Int(number("seconds")))
} else {
    out["line"] = PrepareClock.line(
        "L", running: req["running"] as! Bool,
        startedAt: number("startedAt"), now: number("now"))
}
let data = try! JSONSerialization.data(withJSONObject: out)
FileHandle.standardOutput.write(data)
'''


def test_the_panel_and_phone_share_one_rule():
    panel = block(read(PANEL_MODELS), MARKER)
    phone = block(read(PHONE_MODELS), MARKER)
    assert len(panel) >= 600, "parsed too little of the panel's copy"
    assert panel == phone, (
        "ios/BobPhone/Models.swift's PrepareClock has drifted from the "
        "panel's — mirror the edit; never re-baseline one side.")
    for text in (panel, phone):
        assert "SwiftUI" not in text and "Color" not in text
        assert "formatted(" not in text and "Duration" not in text
    for path in (PANEL_MODELS, PHONE_MODELS):
        assert read(path).count(MARKER) == 1


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("prepare-clock-probe")
    source = ("import Foundation\n" + block(read(PANEL_MODELS), MARKER)
              + "\n" + HARNESS)
    executable = tmp / "PrepareClockProbe"
    swift_build.build([], name=executable.name, harness=source,
                      harness_name="PrepareClockProbe.swift", timeout=180,
                      missing="skip", into=tmp)

    def run(payload: dict) -> dict:
        ran = subprocess.run([str(executable)], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=30)
        assert ran.returncode == 0, ran.stderr
        return json.loads(ran.stdout)

    return run


@pytest.mark.parametrize("started,now,expect", [
    (1000, 1000, "L · 0s"),
    (1000, 1059, "L · 59s"),
    (1000, 1060, "L · 1m 00s"),
    (1000, 1187, "L · 3m 07s"),
    (1000, 4720, "L · 1h 02m"),
    (1000, 990, "L · 0s"),
    (0, 1187, "L"),
    (-1, 1187, "L"),
    ("inf", 1187, "L"),
    (1e300, 1187, "L · 0s"),
    (1, 1e300, "L · 277777h 46m"),
])
def test_the_line_ages_the_instant(probe, started, now, expect):
    got = probe({"mode": "line", "running": True, "startedAt": started,
                 "now": now})
    assert got["line"] == expect


def test_a_line_that_is_not_running_is_unchanged(probe):
    assert probe({"mode": "line", "running": False, "startedAt": 1000,
                  "now": 1187})["line"] == "L"


@pytest.mark.parametrize("seconds,expect", [
    (0, "0s"), (59, "59s"), (187, "3m 07s"), (3720, "1h 02m"), (-4, "0s")])
def test_the_words(probe, seconds, expect):
    assert probe({"mode": "words", "seconds": seconds})["words"] == expect


@pytest.mark.parametrize("path", [PANEL_TILE, PANEL_SHEET, PHONE_CARD,
                                  PHONE_BOARD])
def test_every_drawing_site_goes_through_the_rule(path):
    text = read(path)
    if path in (PANEL_TILE, PANEL_SHEET):
        assert "PrepareStepLine(" in text
    if path == PANEL_TILE:
        assert "PrepareClock.line(" in block(text, "struct PrepareStepLine")
    if path in (PHONE_CARD, PHONE_BOARD):
        tick = block(text[text.index(TICK):], TICK)
        assert "PrepareClock.line(" in tick
        assert ".lineLimit(" not in tick


def test_the_daemon_never_formats_the_time():
    for path in (REPO / "host" / "dark_army_daemon").rglob("*.py"):
        assert "PrepareClock" not in path.read_text(encoding="utf-8")
