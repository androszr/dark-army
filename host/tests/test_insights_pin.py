"""`Insights` is one Foundation-only enum, byte-pinned Mac/phone from the
`enum Insights {` marker down (`test_limit_pressure.py`'s idiom)."""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PANEL_FILE = REPO / "panel" / "Sources" / "BobPanel" / "Insights.swift"
PHONE_FILE = REPO / "ios" / "BobPhone" / "Insights.swift"
MARKER = "enum Insights {"


def _shared(path: Path) -> str:
    lines = path.read_text().splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.rstrip("\n") == MARKER]
    assert len(starts) == 1, f"expected one {MARKER!r} line in {path}"
    return "".join(lines[starts[0]:])


def test_the_panel_and_phone_share_one_set_of_models():
    panel, phone = _shared(PANEL_FILE), _shared(PHONE_FILE)
    for name, region in (("panel", panel), ("phone", phone)):
        assert len(region) >= 2000, f"parsed too little from the {name} copy"
        for needle in ("struct Report: Decodable", "struct Finding: Decodable",
                       "enum Layout", "static func points("):
            assert needle in region, (name, needle)
    assert panel == phone, (
        "ios/BobPhone/Insights.swift has drifted from the panel's copy — "
        "mirror the edit onto the other side; never re-baseline one side.")


def test_the_models_are_foundation_only_and_decode_tolerantly():
    for path in (PANEL_FILE, PHONE_FILE):
        text = path.read_text()
        assert "import Foundation" in text
        for banned in ("import SwiftUI", "import AppKit", "import UIKit"):
            assert banned not in text
        assert "try c.decode(" not in text, "decode through c.value / c.maybe only"
