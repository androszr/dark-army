# host/tests/test_board_facets.py
"""The board's source badge and Filter, on the two Swift clients
(`docs/card-sources.md`).

`BoardFacets` is one Foundation-only enum, byte-pinned panel/phone from the
`enum BoardFacets {` marker down (`test_feature_flag_rules.py`'s idiom) and run
under `swiftc` over a table. The wiring is pinned by source: the memo's input,
the search bar's chips, the phone's verbatim `BoardSearch.matches(` call, and
the project membership of the two phone files.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import (areas, card_source, daemon_repo_economy, identity,
                              panel_analytics, phone_analytics)
from tests import swift_build
from tests.xcode_project import member_problems

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "panel" / "Sources" / "BobPanel"
PANEL_FILE = PANEL / "BoardFacets.swift"
PHONE_FILE = REPO / "ios" / "BobPhone" / "BoardFacets.swift"
MARKER = "enum BoardFacets {"


def _shared(path: Path) -> str:
    lines = path.read_text().splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.rstrip("\n") == MARKER]
    assert len(starts) == 1, f"expected one {MARKER!r} line in {path}"
    return "".join(lines[starts[0]:])


def _read(*parts) -> str:
    return REPO.joinpath(*parts).read_text()


# --- the byte-pinned pair -----------------------------------------------------


def test_the_panel_and_phone_share_one_rule():
    panel, phone = _shared(PANEL_FILE), _shared(PHONE_FILE)
    for name, region in (("panel", panel), ("phone", phone)):
        assert len(region) >= 3000, f"parsed too little from the {name} copy"
        assert "static func keeps(" in region
    assert panel == phone, (
        "ios/BobPhone/BoardFacets.swift has drifted from the panel's "
        "BoardFacets.swift — mirror the edit onto the other side.")
    assert "SwiftUI" not in PANEL_FILE.read_text()
    assert PANEL_FILE.read_text() == PHONE_FILE.read_text()


def test_the_phone_files_are_registered_in_the_project():
    assert member_problems({
        "BobPhone/BoardFacets.swift": frozenset({"BobPhone"}),
        "BobPhoneTests/BoardFacetsTests.swift": frozenset({"BobPhoneTests"}),
    }) == []


def test_the_swift_lists_equal_the_python_ones():
    text = PANEL_FILE.read_text()
    areas_list = re.search(r"static let areaSlugs = \[(.*?)\]", text, re.S).group(1)
    assert re.findall(r'"([a-z]+)"', areas_list) == list(areas.slugs())
    sources = re.search(r"static let sources = \[(.*?)\]", text).group(1)
    assert re.findall(r'"([a-z]+)"', sources) == list(card_source.SOURCES)
    assert set(panel_analytics.FILTER_VALUES) >= set(areas.slugs())
    assert panel_analytics.FILTER_FACETS == phone_analytics.FILTER_FACETS
    assert panel_analytics.FILTER_VALUES == phone_analytics.FILTER_VALUES
    assert set(panel_analytics.CARD_SOURCES) == set(card_source.SOURCES) | {"unknown"}
    # The author Dark Army files its own cards under today
    # (`daemon_repo_economy.CARD_AUTHOR`), and `card_source`'s marker when
    # that module gains one: one value, or the face goes to nobody.
    marker = daemon_repo_economy.CARD_AUTHOR
    assert getattr(card_source, "AUTHOR_DARK_ARMY", marker) == marker
    assert re.search(r'static let darkArmyAuthor = "([^"]+)"', text).group(1) == marker
    assert re.search(r'static let darkArmyFace = "([^"]+)"', text).group(1) in identity.ART_ONLY


# --- the wiring ---------------------------------------------------------------


def test_the_memo_carries_the_facets_and_a_card_token_bypasses_them():
    visible = (PANEL / "BoardVisible.swift").read_text()
    inputs = visible.split("struct Inputs: Equatable {", 1)[1].split("}", 1)[0]
    assert "let facets: BoardFacets.Selection" in inputs
    assert "facets: state.facets" in visible
    assert visible.index("state.showsProject($0.project)") \
        < visible.index("state.keepsFacets($0)") \
        < visible.index("state.matches($0)")
    assert "|| !state.facets.isEmpty" in visible
    state = (PANEL / "BoardState.swift").read_text()
    keeps = state.split("func keepsFacets(", 1)[1].split("func toggleFacet", 1)[0]
    assert "CardToken.parseAll(query) != nil" in keeps


def test_the_search_bar_draws_the_filter_and_a_chip_per_choice():
    view = (PANEL / "BoardView.swift").read_text()
    assert "BoardFacets.chips(state.facets" in view
    assert "filterMenu" in view and '"FILTER' in view
    assert "state.toggleFacet(" in view and "state.clearFacets()" in view
    assert BoardSearchBarClear in (PANEL / "BoardLanes.swift").read_text()


BoardSearchBarClear = 'static let clearLabel = "× CLEAR"'


def test_the_card_line_and_window_state_who_added_it():
    line = (PANEL / "BoardCardView.swift").read_text()
    assert "BoardFacets.badge(card.source)" in line
    lines = line.split("private var lineMarks", 1)[1].split("static func decorated", 1)[0]
    assert "BoardFacets" not in lines   # a provenance word, never a status mark
    assert "BoardFacets.addedLine(live.source)" in (PANEL / "BoardCardSheet.swift").read_text()
    usage = (PANEL / "PanelUsage.swift").read_text()
    assert '"card_source": BoardFacets.eventSource(source)' in usage


def test_the_phone_keeps_the_pinned_search_call_and_adds_the_facets():
    board = _read("ios", "BobPhone", "BoardView.swift")
    assert ("BoardSearch.matches(query: query, title: $0.title, "
            "summary: $0.summary, project: $0.project, id: $0.id)") in board
    block = board.split("private var visibleCards: BoardVisibleCards<BoardCard>", 1)[1] \
        .split("private func keepsFacets", 1)[0]
    assert "keepsFacets($0)" in block
    keeps = board.split("private func keepsFacets", 1)[1].split("private func toggleFacet", 1)[0]
    assert "BoardSearch.idPrefix(query) != nil" in keeps
    assert "BoardFacets.chips(facets" in board
    assert ".lineLimit(" not in board
    assert "BoardFacets.addedLine(card.source)" in _read("ios", "BobPhone", "CardDetailView.swift")
    assert 'track("phone_board_filter_changed"' in _read("ios", "BobPhone", "PhoneAnalytics.swift")
    models = _read("ios", "BobPhone", "Models.swift")
    assert 'source = c.value(.source, "")' in models
    assert "cardSourceSupported = c.value(.cardSourceSupported, false)" in models


# --- the rule, run ------------------------------------------------------------

HARNESS = r'''
struct Sel: Decodable {
    let sources: [String]; let kinds: [String]; let areas: [String]
    let tools: [String]; let needsYou: Bool
}
struct Case: Decodable {
    let sel: Sel; let source: String; let kind: String; let area: String
    let tool: String; let needs: Bool
}
struct Flags: Decodable {
    let d: Bool; let m: Bool; let r: Bool; let f: Bool; let s: Bool
}
struct In: Decodable { let cases: [Case]; let kinds: [String]; let flags: [Flags] }
let input = try! JSONDecoder().decode(In.self, from: FileHandle.standardInput.readDataToEndOfFile())
var kept: [Bool] = []
for c in input.cases {
    var sel = BoardFacets.Selection()
    sel.sources = Set(c.sel.sources); sel.kinds = Set(c.sel.kinds)
    sel.areas = Set(c.sel.areas); sel.tools = Set(c.sel.tools)
    sel.needsYou = c.sel.needsYou
    kept.append(BoardFacets.keeps(sel, source: c.source, kind: c.kind,
                                  area: c.area, tool: c.tool, needsYou: c.needs))
}
let words = ["owner", "workflow", "analytics", "papercut", "", "bogus"]
let out: [String: Any] = [
    "kept": kept,
    "kinds": input.kinds.map { BoardFacets.kindValue($0) },
    "needs": input.flags.map {
        BoardFacets.needsYou(decisionDue: $0.d, manualCheckDue: $0.m,
                             awaitsReview: $0.r, refused: $0.f, startAsked: $0.s)
    },
    "badges": words.map { BoardFacets.badge($0) },
    "added": words.map { BoardFacets.addedLine($0) },
    "faces": ["dark-army", "user", "", "bob", "Dark Army",
              "8f1c2a4e-5b6d-4e7f-9a0b-1c2d3e4f5a6b"].map { BoardFacets.authorFace($0) },
]
FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: out))
'''


def _keeps(sel, source, kind, area, tool, needs):
    """The rule, stated again in Python."""
    kind_word = "build" if kind in ("", "ship") else kind
    return not (
        (sel["sources"] and source not in sel["sources"])
        or (sel["kinds"] and kind_word not in sel["kinds"])
        or (sel["areas"] and area not in sel["areas"])
        or (sel["tools"] and tool not in sel["tools"])
        or (sel["needsYou"] and not needs))


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("facets-probe")
    source = tmp / "FacetsProbe.swift"
    source.write_text(PANEL_FILE.read_text() + "\n" + HARNESS)
    executable = tmp / "FacetsProbe"
    swift_build.build([], name=executable.name,
                      harness=source.read_text(encoding="utf-8"),
                      harness_name="main.swift", timeout=180, missing="skip",
                      into=executable.parent)

    def run(payload):
        ran = subprocess.run([str(executable)], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=30)
        assert ran.returncode == 0, ran.stderr
        return json.loads(ran.stdout)
    return run


def test_swift_keeps_agrees_with_the_stated_rule(probe):
    empty = {"sources": [], "kinds": [], "areas": [], "tools": [], "needsYou": False}
    selections = [
        empty,
        dict(empty, sources=["analytics"]),
        dict(empty, sources=["workflow", "analytics"]),
        dict(empty, sources=["papercut"]),
        dict(empty, sources=["workflow", "papercut"]),
        dict(empty, kinds=["build"]),
        dict(empty, kinds=["scout", "goal"]),
        dict(empty, areas=["desk"], tools=["claude"]),
        dict(empty, needsYou=True),
        dict(empty, sources=["owner"], kinds=["build"], needsYou=True),
    ]
    cases = []
    for sel in selections:
        for source in ("owner", "workflow", "analytics", "papercut", ""):
            for kind in ("", "ship", "scout", "goal"):
                for area, tool in (("desk", "claude"), ("", "codex")):
                    for needs in (False, True):
                        cases.append({"sel": sel, "source": source, "kind": kind,
                                      "area": area, "tool": tool, "needs": needs})
    flags = [{"d": i == 0, "m": i == 1, "r": i == 2, "f": i == 3, "s": i == 4}
             for i in range(5)] + [{"d": False, "m": False, "r": False,
                                    "f": False, "s": False}]
    out = probe({"cases": cases, "kinds": ["", "ship", "scout", "goal"],
                 "flags": flags})
    expected = [_keeps(c["sel"], c["source"], c["kind"], c["area"], c["tool"],
                       c["needs"]) for c in cases]
    assert out["kept"] == expected
    assert any(expected) and not all(expected)
    assert out["kinds"] == ["build", "build", "scout", "goal"]
    assert out["needs"] == [True] * 5 + [False]
    assert out["badges"] == ["", "FOLLOW-UP", "ANALYTICS", "PAPERCUT", "", ""]
    assert out["added"] == [
        "Added by you", "Added by a Dark Army workflow",
        "Added by the daily analytics review",
        "Added by an agent's papercut report", "", ""]
    assert out["faces"] == ["overwatch", "", "", "", "", ""]
    # An unknown source never matches a chosen one.
    unknown = [k for c, k in zip(cases, out["kept"])
               if c["source"] == "" and c["sel"]["sources"]]
    assert unknown and not any(unknown)


def test_both_card_screens_say_when_the_card_was_added():
    sheet = (PANEL / "BoardCardSheet.swift").read_text()
    lead = sheet.split("private var identityLine: some View {", 1)[1]
    assert "Text(BoardFacets.addedWhen(live.createdAt))" in lead.split(
        'field("Assistant"', 1)[0]
    phone = _read("ios", "BobPhone", "CardDetailView.swift")
    lead = phone.split("var identityLead: some View {", 1)[1]
    assert "Text(BoardFacets.addedWhen(card.createdAt))" in lead.split(
        "var body: some View {", 1)[0]
    models = _read("ios", "BobPhone", "Models.swift")
    assert 'case createdAt = "created_at"' in models
    assert "createdAt = c.value(.createdAt, 0)" in models


def test_the_author_face_is_asked_on_both_clients():
    view = (PANEL / "BoardCardView.swift").read_text()
    sheet = (PANEL / "BoardCardSheet.swift").read_text()
    assert "Cast.character(forAuthor: card.author" in view
    assert "Cast.character(forAuthor: live.author" in sheet
    assert view.count("Cast.character(forNickname:") == 1   # the closed-by face
    # The card window's closed-by face keeps the nickname hash.
    close = sheet.split("private var closeSignature: some View {", 1)[1][:600]
    assert "Cast.character(forNickname: name)" in close
    assert "BoardFacets.authorFace(author)" in (PANEL / "Cast.swift").read_text()
    detail = _read("ios", "BobPhone", "CardDetailView.swift")
    assert "BoardFacets.authorFace(card.author)" in detail
    assert "PixelMark(character: BoardFacets.authorFace(card.author)" in detail
    models = _read("ios", "BobPhone", "Models.swift")
    region = models.split("struct BoardCard: Decodable", 1)[1].split("\nstruct ", 1)[0]
    assert 'author = c.value(.author, "")' in region
