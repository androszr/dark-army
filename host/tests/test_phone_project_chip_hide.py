"""The phone's project chips hide on a long-press (6 Dec 2026).

The Mac rail's right-click **Hide from this list** had a phone twin only at
the foot of a project's own screen. A long-press on a strip chip now offers
the same `board_project_hide`, so a project leaves the phone's strip and the
Mac's rail together and comes back only from the + menu. Pinned here:

* the strip carries an `onHide` and puts it behind a long-press menu on
  named chips only — never on ALL, never inert where the Mac does not
  honour the hide;
* Fleet and Board pass `PhoneProjectShow.onHide`, which sends through the
  one shared `PhoneProjectChoice.send(…, show: false, …)`;
* the name→root rule (`Rules.hideRoot`) runs under `swiftc`.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"


def _code(path: Path) -> str:
    return re.sub(r"//[^\n]*", "", path.read_text())


def _block(text: str, signature: str) -> str:
    start = text.index(signature)
    brace = text.index("{", start)
    depth = 0
    for i, ch in enumerate(text[brace:], brace):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise AssertionError(f"unclosed block: {signature}")


def test_the_strip_offers_hide_on_named_chips_only():
    fleet = _code(PHONE / "FleetView.swift")
    strip = _block(fleet, "struct PhoneProjectStrip")
    assert "var onHide: ((String) -> Void)?" in strip
    assert ".modifier(ProjectChipHideMenu(name: name, onHide: onHide))" in strip
    # The menu lives beside the rule, not in FleetView.swift: the Fleet file
    # draws no acting control (`test_phone_action_feedback.QUIET_VIEWS`), and
    # every phone button goes through `DecryptButton`.
    assert "struct ProjectChipHideMenu" not in fleet
    menu = _block(_code(PHONE / "ProjectChoice.swift"), "struct ProjectChipHideMenu")
    assert "if let onHide, !name.isEmpty" in menu
    assert ".contextMenu" in menu
    assert "DecryptButton(role: .destructive" in menu


def test_fleet_and_board_pass_the_shared_hide():
    for name, sig in (("FleetView.swift", "private func projectStrip"),
                      ("BoardView.swift", "private var projectStrip")):
        block = _block(_code(PHONE / name), sig)
        assert "onHide: PhoneProjectShow.onHide(" in block, name
    choice = _code(PHONE / "ProjectChoice.swift")
    hide = _block(choice, "static func onHide(")
    assert "guard board.projectShowWritable else { return nil }" in hide
    assert "choice.send(root: root, show: false" in hide


def test_hide_root_resolves_a_chip_name(tmp_path):
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.skip("Swift toolchain unavailable")
    rule = _block((PHONE / "ProjectChoice.swift").read_text(),
                  "static func hideRoot(")
    source = tmp_path / "main.swift"
    source.write_text("import Foundation\nenum R {\n" + rule + r'''
}
let listed: [(name: String, root: String)] = [
    ("a", "/x/a"), ("b", ""), ("b", "/y/b"), ("a", "/z/a")]
var out: [String: String] = [:]
out["first"] = R.hideRoot(name: "a", listed: listed) ?? "nil"
out["skipEmpty"] = R.hideRoot(name: "b", listed: listed) ?? "nil"
out["all"] = R.hideRoot(name: "", listed: listed) ?? "nil"
out["gone"] = R.hideRoot(name: "c", listed: listed) ?? "nil"
let data = try! JSONSerialization.data(withJSONObject: out)
print(String(data: data, encoding: .utf8)!)
''')
    binary = tmp_path / "probe"
    subprocess.run([swiftc, "-O", str(source), "-o", str(binary)],
                   check=True, capture_output=True, timeout=240)
    out = json.loads(subprocess.run([str(binary)], check=True,
                                    capture_output=True, text=True).stdout)
    assert out == {"first": "/x/a", "skipEmpty": "/y/b", "all": "nil",
                   "gone": "nil"}
