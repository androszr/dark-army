# host/tests/test_phone_live_group.py
"""The phone draws the board's **Live** group (docs/deploy.md *Live*).

It was Mac-only when built (6 Dec 2026): the phone decoded neither
`board.live` key, so its Board tab showed no Live section and Done kept
every deployed card. The model and words now sit in the byte-equal
`DeployGroup.swift` (`test_deploy_rules.py` pins the two copies); this file
pins their decode and words through `swiftc`, and the phone's wiring by
source."""

import json
import pathlib
import subprocess

import pytest

from tests import swift_build
from tests.test_deploy_rules import HELPER, PANEL

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"

HARNESS = '''
import Foundation
let raw = CommandLine.arguments[1].data(using: .utf8)!
let live = try! JSONDecoder().decode(LiveGroup.self, from: raw)
print("AVAILABLE \\(live.available)")
print("DAYS \\(live.days)")
print("IDS " + live.cards.map(\\.id).joined(separator: ","))
print("OFF " + live.offDone.joined(separator: ","))
print("RECORDED \\(live.doneRecorded)")
print("CAPTION " + LiveRules.caption(days: live.days))
print("PHONE " + LiveRules.phoneCaption(days: live.days))
print("AGE0 " + LiveRules.age(1000, now: 1000))
print("AGE1 " + LiveRules.age(0, now: 86_400 * 1.5))
print("AGE3 " + LiveRules.age(0, now: 86_400 * 3))
'''


@pytest.fixture(scope="module")
def live_bin(tmp_path_factory):
    folder = tmp_path_factory.mktemp("live-rules")
    (folder / "helper.swift").write_text(HELPER)
    return swift_build.build([PANEL, folder / "helper.swift"], name="live-rules",
                             harness=HARNESS, timeout=240, missing="fail",
                             into=folder)


def _run(binary, group) -> dict:
    out = subprocess.run([str(binary), json.dumps(group)],
                         capture_output=True, text=True, timeout=30, check=True)
    return dict(line.partition(" ")[::2] for line in out.stdout.splitlines())


def test_the_wire_decodes_and_words(live_bin):
    got = _run(live_bin, {
        "available": True, "days": 7,
        "cards": [{"id": "c1", "title": "Ship it", "project": "dark-army",
                   "deployed_at": 1.0}],
        "off_done": ["c1", "c2"], "done_recorded": 2})
    assert got["AVAILABLE"] == "true"
    assert got["IDS"] == "c1"
    assert got["OFF"] == "c1,c2"
    assert got["RECORDED"] == "2"
    assert got["CAPTION"].endswith("after 7 days, or press Clear")
    # The phone offers no Clear (`live_clear` is loopback-only).
    assert got["PHONE"] == "on the remote — each card leaves after 7 days"
    assert (got["AGE0"], got["AGE1"], got["AGE3"]) == (
        "today", "1 day ago", "3 days ago")


def test_an_older_mac_sends_no_group(live_bin):
    got = _run(live_bin, {})
    assert got["AVAILABLE"] == "false"
    assert got["DAYS"] == "7"
    assert got["IDS"] == "" and got["OFF"] == "" and got["RECORDED"] == "0"


def test_the_phone_decodes_board_live():
    src = (PHONE / "Models.swift").read_text()
    assert "var live = LiveGroup()" in src
    assert "live = c.value(.live, LiveGroup())" in src
    assert "var doneShownCount: Int { max(0, doneCount - live.doneRecorded) }" in src
    assert "func shownCards(in column: String) -> [BoardCard]" in src


def test_the_phone_offers_done_per_project_and_no_live_clear():
    src = (PHONE / "BoardView.swift").read_text()
    assert "Clear done in every project" in src
    assert "Clear done in one project" in src
    assert "board.clearDoneProjectWritable" in src
    assert "clear-done:" in src
    assert "live_clear" not in (PHONE / "Actions.swift").read_text()
    models = (PHONE / "Models.swift").read_text()
    assert "clearDoneProjectWritable = c.value(.clearDoneProjectWritable, false)" \
        in models


def test_the_board_tab_draws_live_and_leaves_it_off_done():
    src = (PHONE / "BoardView.swift").read_text()
    assert "PhoneLiveGroupView(client: client, activeProject: activeProject," in src
    # Done's rows, its count and the partition read the shown list.
    assert "cards: { board.shownCards(in: $0) }," in src
    assert "let cards = board.shownCards(in: id)" in src
    assert 'id == "done" ? board.doneShownCount' in src
    view = (PHONE / "PhoneDeployGroupView.swift").read_text()
    assert "struct PhoneLiveGroupView: View" in view
    assert "LiveRules.phoneCaption(days: live.days)" in view
    assert "clearLive" not in view
