"""Settings on the phone: what each page may send and say.

Source rules over `ios/BobPhone`, and the Foundation-only rule file under
`swiftc` (`SettingsRules.swift`).
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

PHONE = Path(__file__).resolve().parents[2] / "ios" / "BobPhone"
PAGES = ("ProfileView.swift", "SettingsPages.swift", "AccessLogView.swift")


def _read(name: str) -> str:
    return (PHONE / name).read_text(encoding="utf-8")


def _code(name: str) -> str:
    """The file without its comment lines."""
    return "\n".join(line for line in _read(name).splitlines()
                     if not line.lstrip().startswith("//"))


def _naming(word: str) -> list:
    return sorted(path.name for path in PHONE.glob("*.swift")
                  if word in path.read_text(encoding="utf-8"))


def test_the_bot_switch_is_only_ever_posted_live():
    pages = _code("SettingsPages.swift")
    assert "PhoneActions.setBotAccess" in pages
    for path in PHONE.glob("*.swift"):
        assert not re.search(r"enqueue\w*\(action: PhoneActions\.setBotAccess",
                             path.read_text(encoding="utf-8")), path.name
    off = pages[pages.index("private func turnOff()"):]
    assert "await client.post(" in off
    assert "SettingsRules.sidesToTurnOff(" in pages
    assert "BotAccessRules.refusalWords(result.detail)" in off


def test_an_alert_is_answered_only_from_the_access_log():
    views = [name for name in _naming("accessAlertAck")
             if name.endswith(("View.swift", "Pages.swift"))]
    assert views == ["AccessLogView.swift"]
    log = _code("AccessLogView.swift")
    answer = log[log.index("private func thatWasMe()"):log.index("private func undo()")]
    # Face ID first when away, then the hold, then the queued send.
    assert answer.index("CardPress.authorise()") < answer.index("holds.hold(") \
        < answer.index("client.enqueueHeld(action: PhoneActions.accessAlertAck")
    assert 'fields: ["id": id], scope: scope' in answer
    assert "VerdictHold.answers" in log
    assert 'undoPressed("access_alert")' in log
    assert "client.queueNote(for: scope)" in log
    assert "client.readQueueNote(for: scope)" in log
    assert "Acknowledge it from Needs you" not in log


def test_forgetting_the_mac_only_happens_behind_the_question():
    view = _code("ProfileView.swift")
    assert view.count("perform: onForget") == 1
    assert "onForget()" not in view
    assert "lookAsk($ask)" in view
    assert "onForget" not in _code("SettingsPages.swift")


@pytest.mark.parametrize("name", PAGES)
def test_the_pages_wear_the_new_look(name):
    code = _code(name)
    assert not re.search(
        r"PromptLine\(|decryptSurface\(|ScanlineOverlay\(|\bArm\b|"
        r"Theme\.(phosphor|dim|faint|card|bg)", code)


def test_connection_details_states_no_secret():
    pages = _code("SettingsPages.swift")
    facts = pages[pages.index("struct ConnectionFacts"):pages.index("struct LookPage")]
    for word in ("relayKey)", ".key,", "channelId", "channel_id", "passValue", "token"):
        assert word not in facts.replace("!record.relayKey.isEmpty", ""), word


def test_the_pairing_record_stays_inside_the_client():
    assert _naming("pairedRecord") == []
    assert "var connectionFacts: ConnectionFacts?" in _read("Client.swift")


def test_an_absent_alert_never_drops_an_unsent_answer():
    receipts = _code("Receipts.swift")
    evidence = receipts[receipts.index("static func evidenceBeforeSending("):
                        receipts.index("static func landed(")]
    case = evidence[evidence.index("case .alertGone:"):]
    assert case[:case.index("case ", 5)].strip().endswith("return false")


def test_the_log_builds_lazily_with_one_day_formatter():
    assert "SettingsScroll(lazy: true)" in _code("AccessLogView.swift")
    assert _code("AccessLogView.swift").count("LazyVStack(") == 2
    assert _code("SettingsRules.swift").count("DateFormatter()") == 1


def test_the_key_is_never_shown_back():
    pages = _code("SettingsPages.swift")
    assert "AnthropicKeyStore.load" not in pages
    assert "AnthropicKeyStore.suffix" in pages
    store = _read("AnthropicPrepare.swift")
    save = store[store.index("static func save("):]
    save = save[:save.index("static func load(")]
    assert "remove()" not in save
    assert save.index("SecItemUpdate(") < save.index("SecItemAdd(")


def test_the_log_no_longer_carries_the_link_timing():
    assert "linkTiming" not in _code("AccessLogView.swift")
    assert "LinkTimingSummary.lines" in _code("SettingsPages.swift")


CHECKS = r"""
import Foundation
func check(_ ok: Bool, _ what: String) { if !ok { print(what); exit(1) } }
func card(_ unsent: Int, _ oldKey: Bool, _ lease: Double) -> SettingsRules.Card {
    SettingsRules.connectionCard(silent: false, unpaired: false, oldKey: oldKey,
                                 unsent: unsent, leaseExpiresAt: lease, now: 100,
                                 until: "14:30")
}
check(card(0, false, 0).title == "Connected to your Mac", "connected")
check(card(2, true, 50).detail == SettingsRules.oldKeyLine, "old key first")
check(card(2, false, 200).detail == "2 presses not sent", "unsent before away")
check(card(0, false, 50).detail == "Away access has ended", "lapsed")
for part in SettingsRules.OldPart.allCases {
    check(SettingsRules.place(of: part).steps <= 2, "too deep: \(part)")
}
check(SettingsRules.accessLine(known: false, open: 0) != "No open alerts", "unknown")
check(SettingsRules.forgetDetail(unsent: 2).hasSuffix("are lost."), "forget")
check(SettingsRules.alertStand(held: true, mark: nil, words: nil) == .held, "held")
check(SettingsRules.alertStand(held: false, mark: nil, words: "no") == .refused("no"),
      "refused")
let on = SettingsRules.Side(mode: "forever")
check(SettingsRules.sidesToTurnOff(read: on, write: on) == ["write", "read"],
      "writing first")
let late = SettingsRules.Side(mode: "1h", until: 1)
check(SettingsRules.sidesToTurnOff(read: on, write: late) == ["write", "read"],
      "a timer run out here is still on")
check(SettingsRules.botLine(read: late, write: late, now: 2, until: { _ in "" })
      == "Reading ending, writing ending", "ending")
check(SettingsRules.unbroken("Wi-Fi") == "Wi\u{2011}Fi", "hyphen")
"""


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("swiftc") is None, reason="needs swiftc")
def test_the_rules_compile_and_answer_without_a_screen(tmp_path):
    source = tmp_path / "main.swift"
    source.write_text(CHECKS, encoding="utf-8")
    binary = tmp_path / "settings-rules"
    built = subprocess.run(
        ["swiftc", str(PHONE / "SettingsRules.swift"), str(source), "-o", str(binary)],
        capture_output=True, text=True, timeout=600)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stdout + ran.stderr
