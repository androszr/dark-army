"""The panel's tooltip allowlist: the keepers `ui_counts.HELP_SITES` names, spoken replacements.

Text pins in `test_inbox_surface.py`'s shape: the panel is another language,
so the only cross-language guard available is to read the Swift off disk.
"""
from pathlib import Path

from tests.ui_counts import HELP_SITES

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"

HELP = ".help("


def _read(name):
    return (PANEL / name).read_text()


def _help_counts():
    counts = {}
    for path in sorted(PANEL.glob("*.swift")):
        n = path.read_text().count(HELP)
        if n:
            counts[path.name] = n
    return counts


def test_tooltip_allowlist_is_exactly_the_named_survivors():
    """The per-file counts, and their history, are `ui_counts.HELP_SITES`:
    a tooltip added or removed on purpose is one line there."""
    counts = _help_counts()
    assert counts == HELP_SITES, (
        f"{HELP} sites drifted from tests/ui_counts.py's HELP_SITES.\n"
        f"expected {HELP_SITES}\n"
        f"got      {counts}"
    )


def test_every_file_outside_the_allowlist_has_zero_tooltips():
    for path in sorted(PANEL.glob("*.swift")):
        if path.name in HELP_SITES:
            continue
        n = path.read_text().count(HELP)
        assert n == 0, f"{path.name} has {n} {HELP} sites; it is not on the allowlist"


def test_icon_only_controls_keep_a_spoken_label():
    panel_view = _read("PanelView.swift")
    assert 'accessibilityLabel("Clear the filter")' in panel_view

    settings = _read("SettingsRows.swift")
    assert 'accessibilityLabel("Clear the search")' in settings

    card = _read("BoardCardView.swift")
    assert "accessibilityLabel(CrewBand.caption(" in card
    assert "accessibilityLabel(help)" in card

    # The History tiles moved with the rebuild (5 Dec 2026): their words are
    # `HistoryDesk`'s and their drawing `HistoryDeskViews`'s. "On the cards"
    # (a run-on time figure that read as a bare dash) is retired; the cards
    # lens is the "Cards worked" tile. Every tile still speaks one sentence.
    history = _read("HistoryView.swift")
    desk = _read("HistoryDesk.swift")
    views = _read("HistoryDeskViews.swift")
    for label in ('"Token cost"', '"Tokens out"', '"Cards worked"', '"Waiting on you"'):
        assert label in desk, label
    assert '"On the cards"' not in desk + views + history
    assert r'.accessibilityLabel("\(tile.label), \(tile.value), \(tile.sub)")' in views
    assert 'accessibilityLabel("Person")' in history
    assert r'accessibilityLabel("Copy `\(command)`")' in views
    assert HELP not in history
    assert HELP not in views
