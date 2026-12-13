# host/tests/test_phone_flags_screen.py
"""The phone's Flags screen (Menu -> Flags): the tile, the screen and its
read-only promise.

Source pins hold the wiring; `FlagsScreen` (Foundation-only, above the
byte-pinned marker in `FlagRules.swift`) is run under `swiftc` against
sections composed by the real `feature_flags.section`, so the screen is held
to the Mac's own answer.
"""
import json
import re
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import feature_flags as ff
from tests import swift_build
from tests.xcode_project import member_problems

REPO = Path(__file__).resolve().parents[2]
PHONE = REPO / "ios" / "BobPhone"
RULES = PHONE / "FlagRules.swift"
MARKER = "enum FlagRules {"

PRELUDE = '''import Foundation
extension KeyedDecodingContainer {
    func value<T: Decodable>(_ key: Key, _ fallback: T) -> T {
        ((try? decodeIfPresent(T.self, forKey: key)) ?? nil) ?? fallback
    }
}
'''

A, B = "/work/a", "/work/b"


def _read(name: str) -> str:
    return (PHONE / name).read_text()


# --- source pins ---------------------------------------------------------------------


def test_the_menu_lights_and_opens_the_flags_tile():
    menu = _read("MenuView.swift")
    for needle in ("case .flags: return flags", 'return "Flags"',
                   'return "flag"',
                   "flags: FlagsScreen.published(client.snapshot.flags)",
                   "FlagsView(client: client)", '.navigationTitle("flags")'):
        assert needle in menu, needle
    assert menu.count("FlagsScreen.published") >= 2
    assert ("case usage, history, scouting, checks, plans, rebuild, "
            "designSystem, terminals, files, flags") in menu


def test_the_dashboard_jump_grid_follows_the_same_rule():
    assert "flags: FlagsScreen.published(snapshot.flags)" in _read(
        "DashboardView.swift")


def test_the_screen_reads_the_poll_and_draws_the_macs_words():
    view = _read("FlagsView.swift")
    for needle in ("client.snapshot.flags", "FlagsScreen.places(",
                   "flag.summary", "FlagsScreen.readOnlyLine",
                   ".refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }"):
        assert needle in view, needle


def test_the_screen_cannot_change_a_flag():
    view = _read("FlagsView.swift")
    for banned in ("post(", "enqueue(", "flag_save", "flag_delete",
                   "NavigationLink", "Timer", ".lineLimit(",
                   "FlagRules.enabled", "client.clock"):
        assert banned not in view, banned


def test_the_screen_is_registered_in_the_project():
    assert member_problems({
        "BobPhone/FlagsView.swift": frozenset({"BobPhone"}),
    }) == []


def test_the_screen_rules_sit_above_the_byte_pinned_marker():
    text = RULES.read_text()
    assert "import SwiftUI" not in text
    lines = text.splitlines(keepends=True)
    at = [i for i, line in enumerate(lines) if line.rstrip("\n") == MARKER]
    assert len(at) == 1
    above, below = "".join(lines[:at[0]]), "".join(lines[at[0]:])
    assert "enum FlagsScreen" in above
    assert "FlagsScreen" not in below


# --- the rules, run ------------------------------------------------------------------

HARNESS = r'''
struct In: Decodable { let section: FlagsSection }
let input = try! JSONDecoder().decode(In.self, from: FileHandle.standardInput.readDataToEndOfFile())
let section = input.section
var out: [String: Any] = ["published": FlagsScreen.published(section)]
var flags: [[String: Any]] = []
for flag in section.flags {
    let places = FlagsScreen.places(flag, in: section).map {
        ["project": $0.project, "version": $0.version, "why": $0.why, "on": $0.on] as [String: Any]
    }
    flags.append(["key": flag.key, "places": places,
                  "count": FlagsScreen.countLine(flag, in: section)])
}
out["flags"] = flags
out["names"] = section.projects.map { FlagsScreen.name($0) }
FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: out))
'''


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("flags-screen-probe")
    executable = tmp / "FlagsScreenProbe"
    swift_build.build([], name=executable.name,
                      harness=PRELUDE + RULES.read_text() + "\n" + HARNESS,
                      harness_name="main.swift", timeout=180, missing="skip",
                      into=executable.parent)

    def run(section):
        ran = subprocess.run([str(executable)],
                             input=json.dumps({"section": section}),
                             capture_output=True, text=True, timeout=30)
        assert ran.returncode == 0, ran.stderr
        return json.loads(ran.stdout)
    return run


def _section():
    def fact(root, version):
        return {"root": root, "checked": True, "repo": True,
                "version": version, "head": "f" * 40, "ancestry": {}}
    store = ff.empty_store()
    store["flags"] = [ff._flag_from_raw(dict({"enabled": True}, **extra))
                      for extra in (
        {"key": "from-two", "from_version": "2.0.0"},
        {"key": "in-a", "projects": [A]},
        {"key": "off", "enabled": False},
        {"key": "everyone"},
    )]
    return ff.section(store, {A: fact(A, "2.1.0"), B: fact(B, "1.0.0")}, A)


def test_the_screen_draws_the_same_answer_as_the_mac(probe):
    section = _section()
    drawn = probe(section)
    assert [f["key"] for f in drawn["flags"]] == [f["key"] for f in section["flags"]]
    for mac, phone in zip(section["flags"], drawn["flags"]):
        assert len(phone["places"]) == len(section["projects"])
        for index, place in enumerate(phone["places"]):
            assert place["on"] == (index in mac["on"]), (mac["key"], index)
            assert place["why"] == mac["why"][index], (mac["key"], index)
    by_key = {f["key"]: f["places"] for f in drawn["flags"]}
    assert by_key["from-two"][0]["on"] is True
    assert by_key["from-two"][1]["why"] == "before 2.0.0 (this project is 1.0.0)"
    assert all(p["why"] == "switched off" for p in by_key["off"])


def test_published_tells_absent_from_unavailable(probe):
    assert probe({})["published"] is False
    assert probe({"available": False,
                  "reason": "Dark Army is starting"})["published"] is True
    assert probe({"available": True})["published"] is True


def test_a_short_why_falls_back_without_trapping(probe):
    section = {"available": True, "projects": [
        {"root": A, "project": "a", "version": "1"},
        {"root": B, "project": "b", "version": "1"}],
        "flags": [{"key": "k", "on": [0], "why": ["only one sentence"]}]}
    places = probe(section)["flags"][0]["places"]
    assert [p["why"] for p in places] == ["only one sentence", "off"]
    section["flags"][0]["why"] = []
    places = probe(section)["flags"][0]["places"]
    assert [p["why"] for p in places] == ["on", "off"]


def test_count_line_ignores_indices_past_the_projects(probe):
    section = {"available": True, "projects": [
        {"root": A, "project": "a"}, {"root": B, "project": "b"}],
        "flags": [{"key": "k", "on": [0, 7]}, {"key": "n", "on": []}]}
    counts = [f["count"] for f in probe(section)["flags"]]
    assert counts == ["on in 1 of 2 projects", "on in no project"]
    empty = {"available": True, "projects": [],
             "flags": [{"key": "k", "on": [3]}]}
    assert probe(empty)["flags"][0]["count"] == "no projects enrolled"


def test_a_project_without_a_name_is_called_by_its_folder(probe):
    section = {"available": True, "projects": [{"root": "/x/y/thing"}]}
    assert probe(section)["names"] == ["thing"]
