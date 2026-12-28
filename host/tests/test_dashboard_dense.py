"""Source pins for the Mac dashboard's dense layout
(`plans/2026-12-21-denser-dashboard.md`): the dashboard writes nothing, every
verb goes through the card window, and the page keeps its one scroll."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
FILES = ("DashboardView.swift", "DashboardStack.swift")


def _code(name: str) -> str:
    """The file without `//` comments, so a comment naming a banned word
    does not trip the pin."""
    return re.sub(r"//.*", "", (PANEL / name).read_text())


def test_the_dashboard_files_call_no_write():
    for name in FILES:
        code = _code(name)
        for word in ("boardReviewMerge", "boardStart", "moveCard(", "startCard(",
                     "sendVerb(", "boardMove"):
            assert word not in code, f"{name}: {word}"


def test_no_progress_view_and_no_motion():
    for name in FILES:
        code = _code(name)
        assert "ProgressView" not in code, name
        assert "withAnimation(" not in code, name


def test_the_limits_are_the_dials_and_the_map_keeps_its_call():
    code = _code("DashboardView.swift")
    assert "UsageDialRow(client: client, place: .dashboard)" in code
    assert "mapPane(mapExpanded)" in code


def test_the_limits_are_in_the_stack_not_the_bottom_row():
    view = _code("DashboardView.swift")
    stack = view[view.index("func stack(_"):view.index("func bottomRow(_")]
    assert "UsageDialRow(client: client, place: .dashboard)" in stack
    assert "limits: AnyView(" in stack
    bottom = view[view.index("func bottomRow(_"):view.index("func widthReader(")]
    assert "limits" not in bottom.lower()
    assert "DashThirds" in bottom
    assert "limits" in _code("DashboardStack.swift")


def test_the_page_has_one_scroll():
    assert len(re.findall(r"ScrollView \{", _code("DashboardView.swift"))) == 1
    assert "ScrollView" not in re.sub(r"ScrollViewReader", "", _code("DashboardStack.swift"))


def test_the_oldest_ask_is_never_force_unwrapped():
    """`AskRules.lead` is nil where nothing can be answered here."""
    code = _code("AskBand.swift")
    assert "let lead = AskRules.lead(" in code
    assert "guard let lead," in code
    assert not re.search(r"\blead!", code)


def test_a_card_verb_opens_the_card_window_and_sends_nothing():
    view = _code("PanelView.swift")
    body = view[view.index("func dashboardCardVerb("):].split("\n    }\n", 1)[0]
    # Every call it makes, so that no sending one can join them unseen.
    assert set(re.findall(r"(\w+)\(", body)) == {
        "dashboardCardVerb", "first", "log", "prefix", "openEditor", "cardModel", "stamp"}
    assert "onCardVerb:" in view


def test_the_compact_map_is_wired():
    view = _code("FleetMapView.swift")
    assert "compact" in view
    assert ".clipped()" in view
    assert "maxRows: 1" in view
    assert "compact: !expanded" in _code("PanelView.swift")


def test_done_clears_has_one_copy():
    assert "CardVerbRoute.doneClears" in _code("BoardCardActions.swift")
