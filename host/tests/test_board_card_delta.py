# host/tests/test_board_card_delta.py
"""`BoardCardDelta`, the per-card board merge, on both clients.

The panel merges it on an SSE frame (`?cards=delta`), the phone on a sealed
`state` answer (`cards: "delta"`); the two copies are byte-identical from
`enum BoardCardDelta {` down (both clients name the model `BoardCard` with
`id: String`), and the phone's copy is run under `swiftc` over a small table.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PANEL_FILE = REPO / "panel" / "Sources" / "BobPanel" / "BoardCardDelta.swift"
PHONE_FILE = REPO / "ios" / "BobPhone" / "BoardCardDelta.swift"
MARKER = "enum BoardCardDelta {"


def _from_marker(path: Path) -> str:
    lines = path.read_text().splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.rstrip("\n") == MARKER]
    assert len(starts) == 1, f"expected one {MARKER!r} line in {path}"
    return "".join(lines[starts[0]:])


def test_the_two_copies_are_byte_identical_from_the_marker_down():
    assert _from_marker(PANEL_FILE) == _from_marker(PHONE_FILE)


def test_the_phone_copy_runs():
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.skip("Swift toolchain unavailable")
    return _run_phone_copy(swiftc)


def _run_phone_copy(swiftc, tmp=None):
    import tempfile
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        source = tmp / "main.swift"
        source.write_text(
            "import Foundation\n"
            "struct BoardCard { var id: String; var title: String }\n"
            + _from_marker(PHONE_FILE) + r'''
let held = [BoardCard(id: "a", title: "old a"), BoardCard(id: "b", title: "old b"),
            BoardCard(id: "gone", title: "removed")]
let changed = [BoardCard(id: "b", title: "new b"), BoardCard(id: "c", title: "new c")]
let r = BoardCardDelta.merge(order: ["c", "a", "b"], changed: changed, held: held)
let bad = BoardCardDelta.merge(order: ["a", "zz"], changed: [], held: held)
let out: [String: Any] = [
    "ids": r.cards.map { $0.id }, "titles": r.cards.map { $0.title },
    "missing": r.missing, "badMissing": bad.missing, "badIds": bad.cards.map { $0.id },
]
print(String(data: try! JSONSerialization.data(withJSONObject: out), encoding: .utf8)!)
''')
        exe = tmp / "probe"
        built = subprocess.run([swiftc, str(source), "-o", str(exe)],
                               capture_output=True, text=True, timeout=180)
        assert built.returncode == 0, built.stderr
        ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
        assert ran.returncode == 0, ran.stderr
    got = json.loads(ran.stdout)
    # The daemon's order wins; the changed copy wins over the held one; a
    # held card the order no longer names is dropped; an id neither list
    # holds is reported, never invented.
    assert got["ids"] == ["c", "a", "b"]
    assert got["titles"] == ["new c", "old a", "new b"]
    assert got["missing"] == []
    assert got["badMissing"] == ["zz"] and got["badIds"] == ["a"]
