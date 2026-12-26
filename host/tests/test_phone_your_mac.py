"""The phone's short Menu and Your Mac (the redesign's step 10a).

Two Foundation-only rule files run under `swiftc` (`MenuRules.swift` with
`PhoneLanding.swift`, `YourMacRules.swift` with `PillRule.swift`); the rest is
source rules a compiler cannot hold. Contract: `docs/phone-contract.md`, *The
Menu* and *Your Mac*.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
PAGES = ("YourMacView.swift", "AccountsView.swift", "RebuildView.swift",
         "MaintenanceView.swift", "FlagsView.swift")


def _read(name: str) -> str:
    path = PHONE / name
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def _code(name: str) -> str:
    return "\n".join(line.split("//", 1)[0] for line in _read(name).splitlines())


def test_the_pages_are_in_the_new_look():
    for name in PAGES:
        code = _code(name)
        assert not re.search(r"\bTheme\.|PromptLine\(|decryptSurface\(|"
                             r"ScanlineOverlay\(", code), name


def test_no_two_press_arm_in_these_pages():
    for name in PAGES:
        assert not re.search(r"\bArm\b|arm\.(confirm|arm)\(", _code(name)), name


def test_rebuild_goes_only_through_post():
    every = "\n".join(p.read_text() for p in PHONE.glob("*.swift"))
    assert not re.search(r"enqueue\w*\(action: PhoneActions\.rebuildApp", every)
    view = _code("RebuildView.swift")
    assert view.count("client.post(action: PhoneActions.rebuildApp)") == 1
    assert "enqueue" not in view
    assert ".lookAsk($ask)" in view
    assert "title: RebuildRules.askTitle" in view
    assert ('askTitle = "Rebuild and restart Dark Army?"'
            in _read("RebuildRules.swift"))
    assert 'act: "Rebuild and restart", keep: "Not now"' in view


def test_the_maintenance_row_and_its_switch_are_two_controls():
    view = _code("YourMacView.swift")
    start = view.index("private var maintenanceRow")
    row = view[start:view.index("\n    }\n", start)]
    assert "DecryptButton" in row and "Toggle(" in row
    button = row[row.index("DecryptButton"):row.index("Toggle(")]
    assert "set_maintenance" not in button and "setMaintenance" not in button


def test_your_mac_is_one_page_with_its_own_bar():
    view = _code("YourMacView.swift")
    for needle in ('title: "Your Mac"', "SwipeBackKeeper()", "AccountsCard(",
                   "RebuildRow(", "MaintenanceView(client: client)",
                   "MacNowView(client: client)"):
        assert needle in view, needle
    menu = _code("MenuView.swift")
    assert "case .yourMac" in menu
    assert "MenuNotYet" not in menu
    assert "static let groups" not in menu


def test_an_old_menu_word_is_appended_never_reordered():
    menu = _read("MenuView.swift")
    assert re.search(r"case fleet\n(?:\s*//[^\n]*\n)*\s*case yourMac\n", menu)


@pytest.mark.slow
def test_every_old_word_lands_somewhere(tmp_path):
    words = ["accounts", "rebuild", "maintenance", "flags", "history",
             "magpie", "checks", "plans", "scouting", "autopilot", "files",
             "designSystem", "terminals", "map", "comm", "usage", "fleet",
             "yourMac"]
    harness = """
let all: Set<String> = [%s]
for word in all.sorted() {
    let spot = PhoneLanding.link(word, sections: all)
    print("\\(word) \\(spot?.section ?? "-") \\(spot?.part ?? "-") \\(spot?.tab ?? "-")")
}
for word in ["accounts", "rebuild", "maintenance", "flags"] {
    let saved = PhoneLanding.place(tab: "menu", section: word, push: "",
                                   menuHost: "board", sections: all)
    print("saved-\\(word) \\(saved.section) \\(saved.part)")
}
let older = all.subtracting(["yourMac"])
let back = PhoneLanding.place(tab: "menu", section: "yourMac", push: "",
                              menuHost: "board", sections: older)
print("older '\\(back.section)' \\(back.menu)")
""" % ", ".join(f'"{w}"' for w in words)
    out = _run(tmp_path, ["PhoneLanding.swift"], harness)
    for word, part in (("accounts", "-"), ("rebuild", "-"),
                       ("maintenance", "maintenance"), ("flags", "advanced")):
        shown = "" if part == "-" else part
        assert f"{word} yourMac {shown} -" in out, word
        assert f"saved-{word} yourMac {shown}" in out, word
    assert "older '' true" in out


def _run(tmp_path, sources, harness) -> str:
    exe = swift_build.build([PHONE / s for s in sources], name="probe",
                            harness="import Foundation\n" + harness,
                            harness_name="main.swift", missing="skip",
                            timeout=180, into=tmp_path)
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return ran.stdout


@pytest.mark.slow
def test_the_menu_rows_under_swiftc(tmp_path):
    harness = """
let sections: Set<String> = ["plans", "autopilot", "checks", "magpie", "history",
    "scouting", "terminals", "map", "comm", "yourMac", "maintenance", "flags"]
func show(_ name: String, _ facts: MenuRules.Facts) {
    let groups = MenuRules.groups(facts, sections: sections,
                                  now: 1_800_000_000,
                                  timeZone: TimeZone(identifier: "UTC")!)
    print(name + " " + groups.map { $0.map { "\\($0.id)=\\($0.line)" }
        .joined(separator: ";") }.joined(separator: "|"))
}
show("bare", MenuRules.Facts(macLine: "Connected"))
var full = MenuRules.Facts(macLine: "Connected")
full.library = true; full.waitingPlans = 1; full.goals = true; full.runningGoals = 1
full.checks = true; full.openChecks = 2; full.magpie = true
full.lastLinkAt = 1_800_000_000 - 60; full.history = true; full.weekCards = 23
full.ideas = true; full.ideasLine = "Ideas"; full.terminals = true; full.map = true
full.comm = true
show("full", full)
var zero = full
zero.waitingPlans = 0; zero.runningGoals = 0; zero.openChecks = 0
zero.lastLinkAt = nil; zero.weekCards = 0
show("zero", zero)
"""
    out = _run(tmp_path, ["PhoneLanding.swift", "MenuRules.swift"], harness)
    lines = dict(line.split(" ", 1) for line in out.strip().splitlines())
    assert lines["bare"] == ("yourMac=Connected;"
                             "settings=This phone, your Mac and pairing")
    first, second, third = lines["full"].split("|")
    assert first == ("plans=1 plan waits for approval;autopilot=1 running;"
                     "checks=2 open;magpie=Last link sent 07:59")
    assert second.startswith("history=23 cards this week;scouting=Ideas;")
    assert [r.split("=")[0] for r in second.split(";")][2:] == [
        "terminals", "map", "comm"]
    assert third.startswith("yourMac=")
    assert lines["zero"].split("|")[0] == (
        "plans=Plans, reports and notes;autopilot=Long work, step by step;"
        "checks=Things only you can check;magpie=Send a link or ask")
    assert "history=What the work took" in lines["zero"]


@pytest.mark.slow
def test_your_mac_words_under_swiftc(tmp_path):
    harness = """
let now = 1_000_000.0
print(YourMacRules.title(silent: false, away: false, unpaired: false))
print(YourMacRules.title(silent: false, away: true, unpaired: false))
print(YourMacRules.title(silent: true, away: false, unpaired: false))
print(YourMacRules.detail(silent: false, unpaired: false, lastHeard: now, now: now,
                          facts: "Plugged in", leaseAhead: true))
print(YourMacRules.detail(silent: true, unpaired: false, lastHeard: now - 720,
                          now: now, facts: "Plugged in", leaseAhead: true))
print(YourMacRules.detail(silent: true, unpaired: false, lastHeard: nil, now: now,
                          facts: "", leaseAhead: false))
print(YourMacRules.detail(silent: true, unpaired: true, lastHeard: nil, now: now,
                          facts: "", leaseAhead: false))
print(YourMacRules.row(silent: true, unpaired: false, away: false,
                       asOf: now - 720, now: now, rebuilding: true))
print(YourMacRules.row(silent: false, unpaired: false, away: false,
                       asOf: now, now: now, rebuilding: true))
print(YourMacRules.row(silent: false, unpaired: false, away: true,
                       asOf: now, now: now, rebuilding: false))
"""
    out = _run(tmp_path, ["PillRule.swift", "YourMacRules.swift"], harness)
    assert out.splitlines() == [
        "Connected", "Away, connected", "Not answering",
        "Plugged in · away access on", "Last heard 12 min ago",
        "Not heard from yet", "This phone is not paired",
        "As of 12 min ago", "Rebuilding", "Away, connected"]
