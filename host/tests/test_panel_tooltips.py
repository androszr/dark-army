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
    for label in ("Jump to terminal", "More card actions", "Put the reason away"):
        assert f'accessibilityLabel("{label}")' in card, label

    # What a sighted person reads off the place beside it, VoiceOver is told.
    flat = {name: " ".join(_read(name).split()) for name in (
        "WindowBanners.swift", "RowSelection.swift", "BoardView.swift", "BoardBars.swift",
        "BoardCardView.swift", "LookToolbar.swift", "CardWindowView.swift")}
    banner = flat["WindowBanners.swift"]
    assert ('spoken: "Resume automatic starts" '
            '+ (trip.project.isEmpty ? "" : " in \\(trip.project)")') in banner
    assert "spoken: button.spoken.isEmpty ? nil : button.spoken" in banner
    assert ".accessibilityHint(RowSelection.step(column)?.selectHint" in flat["BoardView.swift"]
    steps = flat["RowSelection.swift"]
    assert steps.count('return "Tick several ') == 3
    assert '"Ticks this card to \\(rawValue) with the others"' in steps
    assert "refine" not in steps[steps.index("var selectHint"):steps.index("func held(")]
    bars = flat["BoardBars.swift"]
    assert ".accessibilityHint(step.hint)" in bars
    assert '.accessibilityHint("Leaves select mode; nothing is sent")' in bars
    assert 'filterHint: "Narrow the board by project or goal, who added a card' in bars
    assert "hint: filterHint" in flat["LookToolbar.swift"]
    assert ".accessibilityLabel(words) .accessibilityHint(hint)" in flat["LookToolbar.swift"]
    assert card.count("hint: tickHint)") == 2 and ".accessibilityHint(hint)" in card
    assert ('.accessibilityLabel("More card actions") .accessibilityHint("The card\'s other steps'
            in flat["CardWindowView.swift"])

    # History is the insights page (20 Dec 2026): each figure speaks one
    # sentence the daemon composed (`figure.spoken`). The project is the
    # sidebar's. The per-tile words and the person switch are gone.
    history = _read("HistoryView.swift")
    insights = _read("HistoryInsightsViews.swift")
    views = _read("HistoryDeskViews.swift")
    assert ".accessibilityLabel(figure.spoken)" in insights
    assert 'accessibilityLabel("Person")' not in history
    assert '"On the cards"' not in views + history
    assert HELP not in history
    assert HELP not in views
    assert HELP not in insights
