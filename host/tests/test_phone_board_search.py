"""The Board tab is searched from a line at its top.

A `>` field on the phone's Board tab narrows the snapshot the phone already
holds — title, summary, project — without a request to the Mac. The rule is
Foundation-only and is run here, and only here, under `swiftc`; the wiring is
pinned by source greps. Contract: `docs/phone-contract.md`, *The Board tab is searched
from a line at its top*.
"""

from __future__ import annotations

import json
import pathlib
import subprocess

import pytest

from tests import swift_build

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
SEARCH = PHONE / "BoardSearch.swift"
BOARD = PHONE / "BoardView.swift"
CONTRACT = ROOT / "docs" / "phone-contract.md"

HARNESS = r'''
import Foundation

struct Case: Decodable {
    var query: String
    var title: String
    var summary: String
    var project: String
}

let data = FileHandle.standardInput.readDataToEndOfFile()
let cases = try! JSONDecoder().decode([Case].self, from: data)
for c in cases {
    let hit = BoardSearch.matches(query: c.query, title: c.title,
                                  summary: c.summary, project: c.project)
    print("MATCH \(hit ? "true" : "false")")
}
print("LINE \(BoardSearch.noMatchLine(query: "  zzqx  "))")
print("PLACEHOLDER \(BoardSearch.placeholder)")
print("SEARCHING_EMPTY \(BoardSearch.isSearching("") ? "true" : "false")")
print("SEARCHING_BLANK \(BoardSearch.isSearching("   ") ? "true" : "false")")
print("SEARCHING_WORD \(BoardSearch.isSearching("vex") ? "true" : "false")")
'''


def _read(path: pathlib.Path) -> str:
    return path.read_text()


def _code(text: str) -> str:
    return "\n".join(line for line in text.splitlines()
                     if not line.strip().startswith("//"))


@pytest.fixture(scope="module")
def search_bin(tmp_path_factory):
    folder = tmp_path_factory.mktemp("phone-board-search")
    return swift_build.build([SEARCH], name="phone-board-search",
                             harness=HARNESS, timeout=180,
                             missing="fail", into=folder)


def _run(binary: pathlib.Path, cases: list[dict]) -> tuple[list[bool], dict[str, str]]:
    proc = subprocess.run([str(binary)], input=json.dumps(cases),
                          capture_output=True, text=True, timeout=30,
                          check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    hits: list[bool] = []
    extras: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        if line.startswith("MATCH "):
            hits.append(line.split()[1] == "true")
        else:
            key, _, rest = line.partition(" ")
            extras[key] = rest
    return hits, extras


# (query, title, summary, project, expected)
CASES = [
    ("refine", "Refine the board", "", "", True),
    ("one-line", "", "a one-line summary", "", True),
    ("dark-army", "", "", "dark-army", True),
    ("zOsIa", "Zosia's card", "", "", True),
    ("cafe", "café", "", "", True),
    ("  vex ", "Vex", "", "", True),
    ("", "anything", "x", "y", True),
    ("   ", "anything", "x", "y", True),
    ("zzqx", "title", "summary", "project", False),
    ("refine", "other", "elsewhere", "desk", False),
]


def test_a_title_fragment_matches_and_an_unrelated_one_does_not(search_bin):
    """Typing part of a card's title narrows the board to that card."""
    payload = [
        {"query": q, "title": t, "summary": s, "project": p}
        for q, t, s, p, _ in CASES
    ]
    hits, extras = _run(search_bin, payload)
    assert hits == [want for *_, want in CASES]
    assert extras["SEARCHING_EMPTY"] == "false"
    assert extras["SEARCHING_BLANK"] == "false"
    assert extras["SEARCHING_WORD"] == "true"


def test_the_no_match_line_quotes_the_trimmed_query(search_bin):
    _, extras = _run(search_bin, [])
    assert extras["LINE"] == "“zzqx” is not in a title, a summary or a project."


def test_the_placeholder_names_the_three_fields(search_bin):
    _, extras = _run(search_bin, [])
    assert extras["PLACEHOLDER"] == "grep title, summary, project…"


def test_board_search_is_foundation_only():
    text = _read(SEARCH)
    imports = [line for line in text.splitlines() if line.startswith("import ")]
    assert imports == ["import Foundation"]
    for forbidden in ("BoardCard", "SwiftUI", "PhoneClient", "URLSession"):
        assert forbidden not in text, forbidden
    assert 'is not in a title, a summary or a project' in text


def test_the_board_has_no_search_line_and_the_one_search_reads_the_rule():
    board = _read(BOARD)
    assert ".searchable" not in board and "BoardSearch." not in board
    assert "@State private var query" not in board
    assert "BoardSearch.matches(query: query, title: card.title" in _read(
        PHONE / "SearchRules.swift")
    assert ".searchable(text: $query" in _read(PHONE / "SearchView.swift")


def test_the_board_asks_the_mac_only_through_its_client():
    assert "URLSession" not in _read(BOARD)


