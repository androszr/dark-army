"""The phone never goes back to an older picture of the Mac.

The rule itself (`PictureOrder.swift`) runs under `swiftc`; where the phone
applies it is read off the source, since `Client.swift` needs the app.
"""

from __future__ import annotations

import pathlib
import subprocess

import pytest

from tests import swift_build

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"

HARNESS = r'''
import Foundation

@main
enum Runner {
    static func main() {
        let a = CommandLine.arguments
        let held = PictureOrder.Held(token: a[3], stamp: Double(a[4])!)
        var ask: PictureOrder.Ask? = nil
        if a.count > 5 {
            ask = .init(at: 1, held: .init(token: a[3], stamp: Double(a[5])!))
        }
        print(PictureOrder.isLate(stamp: Double(a[1])!, token: a[2],
                                  held: held, ask: ask))
    }
}
'''


def _read(name: str) -> str:
    return (PHONE / name).read_text()


@pytest.fixture(scope="module")
def order_bin(tmp_path_factory):
    return swift_build.build([PHONE / "PictureOrder.swift"],
                             name="picture-order", harness=HARNESS,
                             harness_name="order_main.swift", timeout=180,
                             missing="fail",
                             into=tmp_path_factory.mktemp("picture-order"))


@pytest.mark.parametrize("args,late", [
    # stamp, token, held token, held stamp, [held stamp when asked]
    (("105", "p", "p", "110"), "true"),          # an older push
    (("110", "p", "p", "110"), "false"),         # the same time
    (("120", "p", "p", "110"), "false"),         # newer
    (("0", "p", "p", "110"), "false"),           # an older Mac
    (("105", "p", "p", "0"), "false"),           # nothing held
    (("105", "q", "p", "110"), "false"),         # another pairing
    (("105", "p", "p", "110", "100"), "true"),   # overtaken by a newer one
    (("105", "p", "p", "110", "110"), "false"),  # the Mac's clock stepped back
])
def test_the_rule(order_bin, args, late):
    out = subprocess.run([str(order_bin), *args], capture_output=True,
                         text=True, check=True, timeout=30)
    assert out.stdout.strip() == late


def _function(text: str, header: str, until: str) -> str:
    return text.split(header, 1)[1].split(until, 1)[0]


def test_both_check_in_legs_say_what_they_asked():
    client = _read("Client.swift")
    for header in ("private func pollDirect(", "private func pollViaRelay("):
        body = client.split(header, 1)[1]
        before = body.split(".request(", 1)[0]
        assert "PictureOrder.Ask(" in before, header
        applied = body.split("applyState(", 1)[1][:300]
        assert "asked: asked" in applied, header


def test_the_late_check_stands_before_the_merges_and_drops_no_digest():
    body = _function(_read("Client.swift"), "private func applyState(",
                     "\n    /// The home walk")
    check = body.index("PictureOrder.isLate(stamp: decoded.generatedAt")
    assert check < body.index("for name in answer.sectionsUnchanged")
    late = body[check:body.index("for name in answer.sectionsUnchanged")]
    assert "return .unchanged" in late
    for held in ("heldStateDigest =", "heldSectionDigests =", "heldWire =",
                 "lastFullState ="):
        assert held not in late, held


def test_the_held_time_outlives_a_restart_and_not_a_pairing():
    client = _read("Client.swift")
    stop = _function(client, "\n    func stop() {", "\n    }\n")
    assert "heldOrder" not in stop
    forget = _function(client, "private func forgetPairing() {", "\n    }\n")
    assert "heldOrder = PictureOrder.Held()" in forget


def test_the_chat_card_reads_the_record_of_the_answer():
    chat = _read("ChatCardPhoneView.swift")
    assert "ChiefQueueSend.state(" in chat
    # The answer is written down at once, and the ledger reads "No longer
    # waiting" as a lost reply, not a failure.
    assert "enqueueHeld(action: PhoneActions.chiefQueueAnswer" in chat
    refuse = _read("Receipts.swift").split("func refuse(", 1)[1][:700]
    assert "Self.queueGoneRefusals.contains(detail)" in refuse
    assert "$0.state = .accepted" in refuse
    # A sent answer whose record failed offers its options again.
    assert "if unlanded(key, entry) != nil { holds.reopen(key) }" in chat
    assert "if let reason = unlanded(key, entry) {" in chat
    # Every question box is handed the live records, the work card's too.
    assert chat.count("records: ChatQueueRecords(client)") == 2
    assert "records: records," in _read("WorkInHandCard.swift")
    assert "PictureOrder" in _read("Client.swift")
