"""The Mac Library (plans/2026-12-22-mac-redesign-9-library-history.md).

Source pins for the page's files, the byte pairs with the iPhone's rules and
plan models, and the closed list of who may ask for each read.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
PANEL = ROOT / "panel" / "Sources" / "BobPanel"

PAGE_FILES = ("LibraryView.swift", "LibraryReaders.swift", "LibraryState.swift",
              "LibraryRules.swift", "ScoutReportsPane.swift",
              "FetchedPage.swift", "PageSplit.swift", "LibraryNotes.swift",
              "LibraryWindow.swift", "MagpieLinks.swift")


def _read(path: pathlib.Path) -> str:
    assert path.is_file(), path
    return path.read_text()


def _from(path: pathlib.Path, marker: str) -> str:
    text = _read(path)
    assert marker in text, (path.name, marker)
    return text[text.index(marker):]


def _code(path: pathlib.Path) -> str:
    return "\n".join(line for line in _read(path).splitlines()
                     if not line.lstrip().startswith("//"))


def test_the_library_rules_are_the_iphones_from_their_marker():
    assert (_from(PANEL / "LibraryRules.swift", "enum LibraryRules {")
            == _from(PHONE / "LibraryRules.swift", "enum LibraryRules {"))


def test_the_plan_models_are_the_iphones_from_their_marker():
    assert (_from(PANEL / "Plans.swift", "struct PlanRow")
            == _from(PHONE / "Plans.swift", "struct PlanRow"))


def test_the_page_draws_with_the_new_look_only():
    for name in PAGE_FILES:
        code = _code(PANEL / name)
        assert "Theme." not in code, name
        assert "LoadingLine(" not in code and "Blankslate(" not in code, name
        assert "armed" not in code.lower(), name
        assert "ProgressView" not in code, name


def test_each_read_has_only_the_callers_named_here():
    callers: dict[tuple[str, str], int] = {}
    for path in sorted(PANEL.glob("*.swift")):
        code = _code(path)
        for name in ("plansIndex", "scoutReportsIndex", "scoutReportBody",
                     "knowledgeReport", "hardRulesReport"):
            count = len(re.findall(r"\.%s\(" % name, code))
            if count:
                callers[(path.name, name)] = count
    assert callers == {
        ("LibraryView.swift", "plansIndex"): 1,
        ("LibraryView.swift", "scoutReportsIndex"): 2,
        ("LibraryReaders.swift", "scoutReportBody"): 1,
        ("LibraryView.swift", "knowledgeReport"): 1,
        ("LibraryView.swift", "hardRulesReport"): 1,
        ("LibraryWindow.swift", "knowledgeReport"): 1,
        ("LibraryWindow.swift", "hardRulesReport"): 1,
    }, callers


def test_the_plan_is_hashed_from_the_text_that_is_drawn():
    state = _code(PANEL / "LibraryState.swift")
    assert state.count("CardWindowView.digest(") == 1
    assert "/api/plan?" not in "".join(_code(p) for p in PANEL.glob("*.swift"))


def test_the_library_is_the_reports_case_of_the_wide_pane():
    panel = _code(PANEL / "PanelView.swift")
    assert "LibraryView(" in panel
    for gone in ("ScoutReportsRail", "leaveReports", "walkReports",
                 "openHighlightedReport", "openReportPath"):
        assert gone not in panel, gone
    assert not (PANEL / "ScoutReportsRail.swift").exists()


def test_the_two_new_keys_are_rows_of_the_one_table():
    table = _code(PANEL / "WindowCommands.swift")
    assert 'analytics: "refresh"' in table and 'analytics: "main_press"' in table
    assert "closeReport" not in _code(PANEL / "RailLayout.swift")


def test_the_page_button_waits_under_everything_drawn_over_the_page():
    panel = _code(PANEL / "PanelView.swift")
    covered = panel.split("private var pageCovered: Bool {", 1)[1].split("}", 1)[0]
    for over in ("needsShown", "paletteShown", "bands.overlayColumn"):
        assert over in covered, over
    assert ".onChange(of: [pageCovered," in panel


def test_the_new_widths_and_source_keys_are_the_named_ones():
    placement = _code(PANEL / "Placement.swift")
    assert '"page_column_widths"' in placement
    assert '"library_source"' in placement


def test_the_new_analytics_words_are_on_both_sides():
    python = _read(ROOT / "host" / "dark_army_daemon" / "panel_analytics.py")
    swift = (_read(PANEL / "PanelUsageRules.swift")
             + _read(PANEL / "WindowCommands.swift"))
    events = _read(ROOT / "analytics" / "events.md")
    for word in ("library_plans", "library_knowledge", "library_rules",
                 "library_magpie", "knowledge", "hard_rules", "approve", "library", "follow_up", "plans",
                 "refresh", "main_press"):
        assert f'"{word}"' in python, word
        assert f'"{word}"' in swift, word
    assert "library_plans" in events


def test_one_library_window_replaces_the_two_old_ones():
    main = _code(PANEL / "main.swift")
    for gone in ("KnowledgeView.swift", "KnowledgeWindow.swift", "HardRulesWindow.swift"):
        assert not (PANEL / gone).exists(), gone
    assert main.count("libraryWindow?.forceClose()") == 2
    assert "libraryWindow?.applyScale(percent)" in main
    assert "libraryWindow?.isVisiblyOnScreen" in main
    keys = _code(PANEL / "KeyMonitor.swift")
    assert "libraryWindow?.owns(event.window) == true" in keys
    assert "libraryWindow?.isKey == true" in keys


def test_settings_still_opens_a_projects_notes_and_rules():
    main = _code(PANEL / "main.swift")
    assert "actions.onKnowledge = {" in main and "actions.onHardRules = {" in main
    assert "openLibrary(.knowledge, root: root" in main
    assert main.count("openLibrary(.rules, root: root, via: via)") == 2


def test_a_sent_address_is_opened_in_one_place():
    assert "NSWorkspace.shared.open(" not in _code(PANEL / "MagpieLinks.swift")
    assert "ScoutingPane.sourceLink(" in _code(PANEL / "MagpieLinks.swift")
