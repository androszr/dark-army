"""The three native blocks: one parser on both clients.

`MarkdownBlocks` is one Foundation-only enum, byte-pinned Mac/phone from the
`enum MarkdownBlocks {` marker down. Both copies are built **separately**
under `swiftc` (`test_comm_rules.py`'s idiom) and run over one case table, and
the two outputs must be equal to each other and to the expected table: that is
the card's success criterion, "both clients draw the same blocks from the same
text".
"""

import json
import subprocess
from pathlib import Path

import pytest

from tests import swift_build
from tests.xcode_project import member_problems

REPO = Path(__file__).resolve().parents[2]
PANEL_FILE = REPO / "panel" / "Sources" / "BobPanel" / "MarkdownBlocks.swift"
PHONE_FILE = REPO / "ios" / "BobPhone" / "MarkdownBlocks.swift"
MARKER = "enum MarkdownBlocks {"


def _shared(path: Path) -> str:
    lines = path.read_text().splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.rstrip("\n") == MARKER]
    assert len(starts) == 1, f"expected one {MARKER!r} line in {path}"
    return "".join(lines[starts[0]:])


def test_the_two_copies_are_one_parser():
    panel, phone = _shared(PANEL_FILE), _shared(PHONE_FILE)
    for name, region in (("panel", panel), ("phone", phone)):
        assert len(region) >= 1500, f"parsed too little from the {name} copy"
        assert "static func parse(lang: String, body: String)" in region
    assert panel == phone, (
        "ios/BobPhone/MarkdownBlocks.swift has drifted from the panel's copy "
        "- mirror the edit onto the other side; never re-baseline one side.")


def test_both_copies_are_foundation_only():
    for path in (PANEL_FILE, PHONE_FILE):
        text = path.read_text()
        assert "import Foundation" in text
        assert "SwiftUI" not in text
        assert "import AppKit" not in text and "import UIKit" not in text


def test_the_phone_project_compiles_the_blocks():
    assert member_problems({
        "BobPhone/MarkdownBlocks.swift": frozenset({"BobPhone"}),
    }) == []


HARNESS = r'''import Foundation
struct Case: Decodable { let lang: String; let body: String }
func box(_ b: MarkdownBlocks.Box) -> String {
    switch b { case .absent: return "none"; case .open: return "open"; case .done: return "done" }
}
let cases = try! JSONDecoder().decode([Case].self, from: FileHandle.standardInput.readDataToEndOfFile())
var out: [Any] = []
for c in cases {
    guard let native = MarkdownBlocks.parse(lang: c.lang, body: c.body) else {
        out.append(NSNull()); continue
    }
    switch native {
    case .chart(let chart):
        out.append(["kind": "chart", "caption": chart.caption, "series": chart.series,
                    "rows": chart.rows.map { [$0.label, $0.values, $0.shown] as [Any] }])
    case .compare(let compare):
        out.append(["kind": "compare", "caption": compare.caption, "columns": compare.columns,
                    "items": compare.items.map { [$0.name, $0.values] as [Any] }])
    case .checklist(let list):
        out.append(["kind": "checklist", "caption": list.caption,
                    "items": list.items.map { [$0.marker, box($0.box), $0.text] as [Any] }])
    }
}
let data = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
'''

TABLE = "| Team | Q1 |\n|---|---|\n"


def _chart(rows, caption=""):
    return (caption + "\n" if caption else "") + TABLE + "\n".join(rows)


def _chart_ok(rows, values, shown, caption="", series=("Q1",)):
    return {"kind": "chart", "caption": caption, "series": list(series),
            "rows": [[r.split("|")[1].strip(), v, s]
                     for r, v, s in zip(rows, values, shown)]}


CASES = []  # (name, lang, body, expected)


def case(name, lang, body, expected):
    CASES.append((name, lang, body, expected))


case("one series", "chart", _chart(["| a | 10 |", "| b | 5 |"]),
     _chart_ok(["| a | 10 |", "| b | 5 |"], [[10.0], [5.0]], [["10"], ["5"]]))
case("three series and a caption", "chart",
     "Sales by region\n| R | A | B | C |\n|:--|--:|:-:|---|\n| north | 1 | 2 | 3 |\n| south | 4 | 5 | 6 |",
     {"kind": "chart", "caption": "Sales by region", "series": ["A", "B", "C"],
      "rows": [["north", [1.0, 2.0, 3.0], ["1", "2", "3"]],
               ["south", [4.0, 5.0, 6.0], ["4", "5", "6"]]]})
case("currency thousands percent unit", "chart",
     "| k | v |\n|---|---|\n| a | $1,200.50 |\n| b | 45% |\n| c | 3 ms |\n| d | 7kg |\n| e | €2 |",
     {"kind": "chart", "caption": "", "series": ["v"],
      "rows": [["a", [1200.5], ["$1,200.50"]], ["b", [45.0], ["45%"]],
               ["c", [3.0], ["3 ms"]], ["d", [7.0], ["7kg"]], ["e", [2.0], ["€2"]]]})
case("negative value", "chart", _chart(["| a | -3 |", "| b | 5 |"]), None)
case("a word in a number cell", "chart", _chart(["| a | many |", "| b | 5 |"]), None)
case("a unit too long", "chart", _chart(["| a | 5 parsecs |"]), None)
case("all zeros", "chart", _chart(["| a | 0 |", "| b | 0.0 |"]), None)
case("25 rows", "chart", _chart([f"| r{i} | {i + 1} |" for i in range(25)]), None)
case("4 series", "chart",
     "| R | A | B | C | D |\n|---|---|---|---|---|\n| x | 1 | 2 | 3 | 4 |", None)
case("missing alignment row", "chart", "| a | b |\n| x | 1 |\n| y | 2 |", None)
case("a ragged row", "chart", _chart(["| a | 1 | 2 |"]), None)
case("a blank line inside", "chart", _chart(["| a | 1 |", "", "| b | 2 |"]), None)
case("two caption lines", "chart", "one\ntwo\n" + _chart(["| a | 1 |"]), None)
case("a bare dot and a double dot", "chart", _chart(["| a | 1. |", "| b | 1.2.3 |"]), None)
case("a valid compare", "compare",
     "Two options\n| Option | Cost | Risk |\n|---|---|---|\n| Alpha | low | **high** |\n| Beta | high | low |",
     {"kind": "compare", "caption": "Two options", "columns": ["Cost", "Risk"],
      "items": [["Alpha", ["low", "**high**"]], ["Beta", ["high", "low"]]]})
case("7 columns", "compare",
     "| a | b | c | d | e | f | g |\n|---|---|---|---|---|---|---|\n| 1 | 2 | 3 | 4 | 5 | 6 | 7 |", None)
case("one column", "compare", "| a |\n|---|\n| 1 |", None)
case("13 rows", "compare",
     "| a | b |\n|---|---|\n" + "\n".join(f"| r{i} | v |" for i in range(13)), None)
case("a valid checklist", "checklist",
     "Steps\n- [ ] open it\n- [x] tick it\n- [X] tick it too\n* no box\n3. numbered\n"
     "4. [ ] numbered open\n- wraps onto\n    the next line",
     {"kind": "checklist", "caption": "Steps",
      "items": [["", "open", "open it"], ["", "done", "tick it"],
                ["", "done", "tick it too"], ["", "none", "no box"],
                ["3.", "none", "numbered"], ["4.", "open", "numbered open"],
                ["", "none", "wraps onto the next line"]]})
case("41 items", "checklist", "\n".join(f"- [ ] step {i}" for i in range(41)), None)
case("40 items", "checklist", "\n".join(f"- step {i}" for i in range(40)),
     {"kind": "checklist", "caption": "",
      "items": [["", "none", f"step {i}"] for i in range(40)]})
case("a stray paragraph line", "checklist", "- [ ] one\nA paragraph\n- [ ] two", None)
case("an empty item", "checklist", "- [ ]", None)
case("a body over 8000 bytes", "checklist", "\n".join(["- " + "x" * 100] * 80), None)
case("a 161 character cell", "chart", _chart(["| " + "x" * 161 + " | 1 |"]), None)
case("wrong case", "Chart", _chart(["| a | 1 |"]), None)
case("an unknown kind", "choice", "- [ ] a\n- [ ] b", None)
case("a number over the cell cap", "chart", _chart(["| a | " + "9" * 161 + " |"]), None)
case("a lone pipe", "compare", "|", None)
case("an empty body", "checklist", "", None)


def _runner(path: Path, tmp_path_factory, label: str):
    tmp = tmp_path_factory.mktemp(f"blocks-{label}")
    executable = tmp / f"Blocks{label}"
    swift_build.build([path], name=executable.name, harness=HARNESS,
                      timeout=240, missing="skip", into=executable.parent)

    def run(cases):
        payload = [{"lang": lang, "body": body} for _, lang, body, _ in cases]
        ran = subprocess.run([str(executable)], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=60)
        assert ran.returncode == 0, ran.stderr
        return json.loads(ran.stdout)

    return run


@pytest.fixture(scope="module")
def outputs(tmp_path_factory):
    return {
        "panel": _runner(PANEL_FILE, tmp_path_factory, "Panel")(CASES),
        "phone": _runner(PHONE_FILE, tmp_path_factory, "Phone")(CASES),
    }


def test_there_are_enough_cases():
    assert len(CASES) >= 20


def test_the_panel_and_the_phone_read_every_case_the_same(outputs):
    assert outputs["panel"] == outputs["phone"]


def test_every_case_reads_as_expected(outputs):
    for (name, _, _, expected), got in zip(CASES, outputs["panel"]):
        assert got == expected, f"{name}: {got!r}"
