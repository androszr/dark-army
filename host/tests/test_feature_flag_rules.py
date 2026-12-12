# host/tests/test_feature_flag_rules.py
"""Feature flags on the two Swift clients.

`FlagRules` is one Foundation-only enum, byte-pinned panel/phone from the
`enum FlagRules {` marker down (`test_comm_rules.py`'s idiom) and run under
`swiftc` against `feature_flags.enabled` on one table. The wiring is pinned by
source: the phone's section and `carry`, the window's `seenNow`, hide paths,
scale, key-monitor guard and observer, and the top bar's button. The phone
draws the section read-only on Menu -> Flags (`test_phone_flags_screen.py`).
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
PANEL = REPO / "panel" / "Sources" / "BobPanel"
PANEL_FILE = PANEL / "FlagsModels.swift"
PHONE_FILE = REPO / "ios" / "BobPhone" / "FlagRules.swift"
MARKER = "enum FlagRules {"


def _shared(path: Path) -> str:
    lines = path.read_text().splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.rstrip("\n") == MARKER]
    assert len(starts) == 1, f"expected one {MARKER!r} line in {path}"
    return "".join(lines[starts[0]:])


def _read(*parts) -> str:
    return (REPO.joinpath(*parts)).read_text()


# --- the byte-pinned pair ---------------------------------------------------------


def test_the_panel_and_phone_share_one_rule():
    panel, phone = _shared(PANEL_FILE), _shared(PHONE_FILE)
    for name, region in (("panel", panel), ("phone", phone)):
        assert len(region) >= 500, f"parsed too little from the {name} copy"
        assert "static func enabled(" in region
        assert "section.projects.firstIndex" in region
    assert panel == phone, (
        "ios/BobPhone/FlagRules.swift has drifted from the panel's "
        "FlagsModels.swift — mirror the edit onto the other side.")
    assert "SwiftUI" not in panel


def test_the_phone_file_is_registered_in_the_project():
    assert member_problems({
        "BobPhone/FlagRules.swift": frozenset({"BobPhone"}),
    }) == []


def test_the_phone_decodes_flags_and_carries_them():
    models = _read("ios", "BobPhone", "Models.swift")
    assert "var flags = FlagsSection()" in models
    assert "flags = c.value(.flags, FlagsSection())" in models
    section = re.search(r"enum Section: String, CaseIterable \{(.*?)\n    \}",
                        models, re.S).group(1)
    assert re.search(r"\bflags\b", section)
    assert "case .flags: flags = held.flags" in models
    assert "FlagsSection" in PHONE_FILE.read_text()


def test_the_phone_never_writes_a_flag():
    for path in (REPO / "ios" / "BobPhone").glob("*.swift"):
        text = path.read_text()
        assert "flag_save" not in text and "flag_delete" not in text, path


def test_the_panel_decodes_carries_and_copies_the_section():
    models = (PANEL / "Models.swift").read_text()
    assert "var flags = FlagsSection()" in models
    assert re.search(r"enum Section: String.*?\n        case flags\n",
                     models, re.S)
    assert "flags = try c.decode(FlagsSection.self, forKey: .flags)" in models
    assert "carried.insert(.flags)" in models
    assert "case .flags: target.flags = source.flags" in (
        PANEL / "DaemonClient.swift").read_text()


# --- the window's wiring -------------------------------------------------------------


def test_main_wires_the_flags_window_like_the_knowledge_window():
    main = (PANEL / "main.swift").read_text()
    assert "var flagsWindow: FlagsWindowController!" in main
    assert "flagsWindow.onOcclusionChange = { [weak self] in self?.publishSeen() }" in main
    seen = re.search(r"private func seenNow\(\) -> Bool \{(.*?)\n    \}", main, re.S)
    assert "flagsWindow?.isVisiblyOnScreen" in seen.group(1)
    assert main.count("flagsWindow?.forceClose()") == 2
    assert "flagsWindow?.applyScale(percent)" in main
    assert "forName: .panelOpenFlags" in main
    assert "self.flagsWindow?.present()" in main


def test_the_key_monitor_stands_aside_for_the_flags_window():
    keys = (PANEL / "KeyMonitor.swift").read_text()
    assert "self.flagsWindow?.owns(event.window) == true" in keys
    assert "|| self.flagsWindow?.isKey == true" in keys


def test_the_top_bar_has_a_flags_button_that_posts_the_notification():
    bar = (PANEL / "SettingsSection.swift").read_text()
    assert "var onFlags: (() -> Void)? = nil" in bar
    block = bar[bar.index("if let onFlags {"):]
    block = block[:block.index("if let onKeys {")]
    assert 'Image(systemName: "flag")' in block
    assert '.help("Feature flags")' in block
    assert '.accessibilityLabel("Feature flags")' in block
    assert ".clickable()" in block and ".reportsKeyboardFocus()" in block
    assert bar.index("if let onRail {") < bar.index("if let onFlags {") \
        < bar.index("if let onKeys {")
    view = (PANEL / "PanelView.swift").read_text()
    assert "onFlags: { NotificationCenter.default.post(name: .panelOpenFlags, object: nil) }" in view
    assert 'Foundation.Notification.Name("bob.panelOpenFlags")' in (
        PANEL / "BoardState.swift").read_text()


def test_the_window_never_runs_a_progress_spinner_or_a_timer():
    for name in ("FlagsView.swift", "FlagsWindow.swift", "FlagsClient.swift"):
        text = (PANEL / name).read_text()
        assert "ProgressView" not in text, name
        assert "Timer" not in text, name


def test_panel_writes_go_through_post_with_the_desk_token():
    client = (PANEL / "FlagsClient.swift").read_text()
    assert "await post(" in client
    assert "Authorization" not in client


# --- the rule, run -------------------------------------------------------------------

HARNESS = r'''
struct Call: Decodable { let key: String; let root: String; let audience: String }
struct In: Decodable { let section: FlagsSection; let calls: [Call] }
let input = try! JSONDecoder().decode(In.self, from: FileHandle.standardInput.readDataToEndOfFile())
let answers = input.calls.map {
    FlagRules.enabled($0.key, root: $0.root, audience: $0.audience, in: input.section)
}
FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: answers))
'''

PRELUDE = '''import Foundation
extension KeyedDecodingContainer {
    func value<T: Decodable>(_ key: Key, _ fallback: T) -> T {
        ((try? decodeIfPresent(T.self, forKey: key)) ?? nil) ?? fallback
    }
}
'''

A, B = "/work/a", "/work/b"


def _table_section():
    def fact(root, version):
        return {"root": root, "checked": True, "repo": True,
                "version": version, "head": "f" * 40, "ancestry": {}}
    store = ff.empty_store()
    base = {"enabled": True}
    store["flags"] = [ff._flag_from_raw(dict(base, **extra)) for extra in (
        {"key": "everyone"},
        {"key": "mac-only", "audiences": ["mac"]},
        {"key": "phone-only", "audiences": ["phone:d1"]},
        {"key": "person", "audiences": ["person:Ana"]},
        {"key": "in-a", "projects": [A]},
        {"key": "from-two", "from_version": "2.0.0"},
        {"key": "off", "enabled": False},
    )]
    return ff.section(store, {A: fact(A, "2.1.0"), B: fact(B, "1.0.0")}, A)


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("flag-probe")
    source = tmp / "FlagProbe.swift"
    source.write_text(PRELUDE + PANEL_FILE.read_text() + "\n" + HARNESS)
    executable = tmp / "FlagProbe"
    swift_build.build([], name=executable.name,
                      harness=source.read_text(encoding="utf-8"),
                      harness_name="main.swift", timeout=180, missing="skip",
                      into=executable.parent)

    def run(section, calls):
        ran = subprocess.run(
            [str(executable)], input=json.dumps({"section": section,
                                                 "calls": calls}),
            capture_output=True, text=True, timeout=30)
        assert ran.returncode == 0, ran.stderr
        return json.loads(ran.stdout)
    return run


def test_swift_and_python_agree_on_one_table(probe):
    ff.reset()
    section = _table_section()
    ff.publish(section)
    calls = [{"key": key, "root": root, "audience": audience}
             for key in ("everyone", "mac-only", "phone-only", "person",
                         "in-a", "from-two", "off", "unknown")
             for root in (A, B, "/nowhere")
             for audience in ("mac", "phone:d1", "phone:d2", "person:Ana")]
    swift = probe(section, calls)
    python = [ff.enabled(c["key"], audience=c["audience"], root=c["root"])
              for c in calls]
    assert swift == python
    assert any(python) and not all(python)
    ff.reset()
