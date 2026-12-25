"""The phone before the app opens and while it is closed: the scanner's gate,
and the source rules of the widgets, the Lock Screen card and the notices
(`docs/phone-contract.md`)."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
IOS = ROOT / "ios"
PHONE = IOS / "BobPhone"
WIDGET = IOS / "BobPhoneWidget"
SCAN = PHONE / "ScanGate.swift"


def _code(path: Path) -> str:
    return re.sub(r"//[^\n]*", "", path.read_text(encoding="utf-8"))


HARNESS = r'''
import Foundation
let gate = ScanGate()
print(gate.take("bad"), gate.take("bad"), gate.take("good"))
gate.refuse("bad")
print(gate.take("bad"), gate.take("good"))
gate.release("good")
print(gate.take("good"))
gate.release("good")
gate.free("bad")
print(gate.take("bad"))
gate.clear()
print(gate.take("good"), gate.take(""))
for words in [ScanNote.expired, ScanNote.used, ScanNote.notOurs, ScanNote.unreached, "other words"] {
    let note = ScanNote.about(words)
    print("\(note.title)|\(note.retry)")
}
'''


@pytest.mark.slow
def test_the_scanner_goes_on_after_a_bad_code(tmp_path: Path):
    exe = tmp_path / "scan"
    swift_build.build([SCAN], name=exe.name, harness=HARNESS,
                      harness_name="main.swift", timeout=240, missing="skip",
                      into=tmp_path)
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
    assert out.stdout.splitlines() == [
        # One code in flight at a time, however often the camera repeats it.
        "true false false",
        # A refused code is not tried again by itself; the next one is.
        "false true",
        "true",
        "true",
        "true false",
        "That code is too old|false",
        "That code was already used|false",
        "That is not a Dark Army code|false",
        "Your Mac did not answer|true",
        "other words|false",
    ]


def test_the_matched_sentences_are_the_ones_actually_said():
    scan = SCAN.read_text()
    said = dict(re.findall(r'static let (expired|used|notOurs|unreached) = "([^"]+)"', scan))
    devices = (ROOT / "host" / "dark_army_daemon" / "devices.py").read_text()
    for key in ("expired", "used"):
        assert f'"{said[key]}"' in devices, key
    pairing = (PHONE / "Pairing.swift").read_text()
    for key in ("notOurs", "unreached"):
        assert said[key] in pairing, key


def test_a_payload_is_never_logged_or_written_down():
    for word in ("print(", "Logger", "os_log", "UserDefaults", "write(to:"):
        assert word not in _code(SCAN), word


def test_there_is_one_colour_type_and_one_portrait_loader_for_the_widget():
    declared = [p for p in IOS.glob("**/*.swift")
                if re.search(r"struct (LookColor|LookRGBA)\b", p.read_text())]
    assert declared == [IOS / "Shared" / "LookColor.swift"]
    loaders = [p.name for p in WIDGET.glob("*.swift") if "preparingThumbnail" in p.read_text()]
    assert loaders == ["WidgetViews.swift"]


def test_the_widget_holds_no_network_and_no_key():
    for path in WIDGET.glob("*.swift"):
        code = _code(path)
        for word in ("URLSession", "URLRequest", "SecItem", "Keychain"):
            assert word not in code, (path.name, word)


def test_placed_tiles_and_controls_keep_their_kinds():
    code = "".join(p.read_text() for p in WIDGET.glob("*.swift"))
    for kind in ('"BobFleetTile"', '"BobChiefTalkWidget"', '"BobNewCardControl"',
                 "FleetLinks.needsYouControlKind", "FleetLinks.chiefTalkControlKind"):
        assert kind in code, kind


def test_the_controls_only_open_the_app():
    controls = _code(WIDGET / "NeedsYouControls.swift")
    for word in ("Button(intent:", "LockScreenActions", "IntentWrite"):
        assert word not in controls, word
    for title in ('"Talk to the Chief"', '"Needs you"', '"New idea"'):
        assert title in controls, title


def test_the_failure_notice_holds_no_ask_words():
    notice = (PHONE / "AnswerNotice.swift").read_text()
    assert 'static let title = "Your answer did not arrive"' in notice
    assert 'static let body = "Tap to see what is waiting."' in notice
    # One notice, never a resend.
    code = _code(PHONE / "AnswerNotice.swift")
    assert "perform(" not in code and "quietPost" not in code
    push = _code(PHONE / "Push.swift")
    assert "AnswerNotice.after(" in push and "AnswerNotice.isOurs(" in push


def test_an_old_card_with_a_waiter_says_how_old():
    views = (WIDGET / "NeedsYouActivityViews.swift").read_text()
    waiter = views.split("private func summary(title: Bool)")[1].split("} else {")[0]
    assert "if stale { CardLastHeard(updated: state.updatedDate) }" in waiter


def test_the_chiefs_tile_dates_its_count():
    chief = (WIDGET / "NeedsYouControls.swift").read_text().split("struct ChiefTalkWidget")[1]
    assert "addingTimeInterval(note.dimAfter)" in chief
    assert "LastHeardLines.line(heard)" in chief
    client = _code(PHONE / "Client.swift")
    assert (client.count('reloadTimelines(ofKind: "BobChiefTalkWidget")')
            == client.count('reloadTimelines(ofKind: "BobFleetTile")'))


def test_a_running_pairing_is_said_over_the_scanner():
    pairing = (PHONE / "Pairing.swift").read_text()
    note = pairing.split("private var scanNote: some View {")[1].split("private func scan(")[0]
    assert note.index("if store.busy {") < note.index("PairingBusyNote()") \
        < note.index("PairingScanNote(")
    assert "Need a host" not in pairing


def test_forgetting_leaves_no_lost_pairing_behind():
    app = _code(PHONE / "BobPhoneApp.swift")
    forget = app.split("private func forget() {")[1].split("\n    }")[0]
    assert forget.index("client.stop()") < forget.index("client.settleAfterForget()")
    settle = _code(PHONE / "Client.swift").split("func settleAfterForget()")[1].split("\n    }")[0]
    assert "status = .idle" in settle


def test_a_link_waiting_behind_the_notification_page_still_lands():
    app = _code(PHONE / "BobPhoneApp.swift")
    # One receiver for every page, outside the branches, so a link that
    # arrives behind the notification page is parked like any other.
    assert app.count(".onOpenURL") == 1
    assert app.index("NotifyAskView(") < app.index("ContentView(client: client") \
        < app.index(".onOpenURL")
    # The page takes nothing from the router: the slot waits.
    page = _code(PHONE / "NotifyAskView.swift")
    assert "PhoneRouter" not in page and "onOpenURL" not in page
    ask = app.split("} else if registrar.asksFirst(")[1].split("} else {")[0]
    assert "PhoneRouter" not in ask
    # And the app's own screen takes it as it appears.
    content = app.split("struct ContentView: View {")[1]
    appear = content.split(".onAppear {")[1:]
    assert any("applyPendingTab()" in part[:600] for part in appear)
