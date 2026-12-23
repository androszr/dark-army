"""Pins for the phone's Menu tab.

Usage and Comm moved off the tab bar into a Menu grid, four across, beside
History, Scouting, Manual checks, Plans, Flags and the bundled Design system (built
by `plans/2026-09-25-phone-history-screen.md`,
`plans/2026-09-25-scout-reports-section.md`,
`plans/2026-09-25-manual-check-folder.md` and
`plans/2026-09-25-phone-plans-library.md`). The old tab names stay
reachable: a draft stamped `comm` or the widget's `bobphone://usage` lands on
the Menu, and the link opens its section.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
APP = PHONE / "BobPhoneApp.swift"
MENU = PHONE / "MenuView.swift"
ROUTER = PHONE / "Router.swift"
OUTBOX = PHONE / "Outbox.swift"
WIDGET = ROOT / "ios" / "BobPhoneWidget" / "WidgetViews.swift"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def _enum(text: str, name: str) -> str:
    match = re.search(rf"enum {name}\b.*?\n\}}\n", text, re.S)
    assert match, f"no enum {name}"
    return match.group(0)


def test_the_grid_holds_sections_in_order():
    menu = _enum(_read(MENU), "MenuSection")
    assert "case usage, history, scouting, checks, plans, rebuild, designSystem" in menu
    # Accounts is appended last (13 Dec 2026), so every pin on the order above
    # still reads as before.
    assert re.search(r"case usage, [^\n]*autopilot, accounts\n", menu)
    assert 'case .accounts: return "Accounts"' in menu
    for title in ('"Usage"', '"History"', '"Scouting"', '"Manual checks"',
                  '"Plans"', '"Rebuild & restart"', '"Design system"'):
        assert f"return {title}" in menu, title
    # Review and Worktrees have no section: their words land on a tab
    # (`PhoneTab.retired`), never on a Menu page.
    assert "designSystem, terminals, files, flags" in menu
    assert 'return "Flags"' in menu
    # Maintenance is appended after `accounts`, so the pinned order above holds.
    assert re.search(r"\baccounts\n(?:\s*//[^\n]*\n)*\s*case maintenance\n", menu)
    assert 'case .maintenance: return "Maintenance"' in menu
    assert '"Review"' not in menu and '"Worktrees"' not in menu


def test_the_grid_is_two_columns_at_every_size():
    # UI audit Q11: two across, so every tile name fits at the default size
    # and wraps cleanly at an accessibility size.
    view = _read(MENU)
    assert "dynamicTypeSize.isAccessibilitySize ? 2 : 4" not in view
    cols = view.split("private var columns: [GridItem] {", 1)[1].split("\n    }\n", 1)[0]
    assert "count: 2)" in cols
    assert "LazyVGrid(columns: columns" in view


def test_every_tile_has_an_icon_and_a_name():
    view = _read(MENU)
    assert "Image(systemName: section.symbol)" in view
    assert "Text(section.title)" in view
    assert ".accessibilityLabel(section.title)" in view


def test_a_tile_pushes_onto_the_tab_stack_with_a_back_button():
    view = _read(MENU)
    code = re.sub(r"//[^\n]*", "", view)
    # Registered on the scroll view, never inside the lazy grid.
    grid_at = code.index("LazyVGrid(")
    dest_at = code.index(".navigationDestination(item: $open)")
    grid_end = code.index(".decryptSurface(\"MenuView\")")
    assert grid_at < grid_end < dest_at
    assert ".toolbar(.visible, for: .navigationBar)" in code


def test_the_unbuilt_sections_say_so():
    # UI audit Q11: an unavailable tile is hidden, never dimmed — the grid
    # draws only the sections this Mac lights. A link naming a hidden one
    # still lands on the page that says what the Mac lacks.
    view = _read(MENU)
    assert "case .scouting, .checks, .plans, .history, .rebuild: return false" in view
    assert "MenuNotYet(" in view
    assert "case .flags: return flags" in view
    assert 'MenuNotYet(path: "~/flags"' in view
    assert "MenuSection.onGrid.filter(lit)" in view
    assert "ForEach(visible) { section in" in view
    assert '"Not built yet"' not in view
    assert "lit ? Theme.phosphor : Theme.faint" not in view


def test_design_system_lives_behind_profile():
    # UI audit Q11: a reference page, not a daily tile.
    menu = _read(MENU)
    assert "allCases.filter { $0 != .usage && $0 != .designSystem }" in menu
    profile = _read(PHONE / "ProfileView.swift")
    assert "MenuSectionScreen(section: .designSystem, client: client" in profile


def test_the_menu_tab_replaces_usage_and_comm():
    app = _read(APP)
    # The tab bar's own icons say what each tab is: three lanes for the
    # board, the plain hamburger for the menu (no two grids side by side).
    assert 'Label("Menu", systemImage: "line.3.horizontal")' in app
    assert 'Label("Board", systemImage: "rectangle.split.3x1")' in app
    assert "square.grid.3x3" not in app
    assert 'PhoneTabRoot(path: "~/menu", tab: .menu' in app
    assert "MenuView(client: client, open: $menuOpen," in app
    assert "if let section = router.takeSection() { menuOpen = section }" in app


def test_old_names_are_read_through_the_stored_initialiser():
    assert "PhoneTab(stored: d.tab) ?? .dashboard" in _read(OUTBOX)
    router = _read(ROUTER)
    assert 'PhoneTab(stored: url.host ?? "")' in router
    assert 'pendingSection = MenuSection(rawValue: url.host ?? "")' in router
    assert "PhoneTab(rawValue:" not in router
    # The widget's meter still links by the old word.
    assert 'URL(string: "bobphone://usage")' in _read(WIDGET)
    # ...and it opens the top bar's usage sheet, never a pushed section.
    assert "pendingUsage = true" in router


def test_a_fresh_launch_reads_the_named_launch_tab():
    app = _read(APP)
    assert "static let launch: PhoneTab = .dashboard" in _enum(app, "PhoneTab")
    assert "@State private var selectedTab: PhoneTab = .launch\n" in app
    assert "selectedTab = PhoneTab(stored: saved.tab) ?? .launch\n" in app


def test_every_word_a_notification_may_carry_is_checked_below():
    """`PushRoute.words` is the closed set; each is asked of the compiled
    enum in `test_old_tab_names_land_on_the_menu`."""
    push = _read(PHONE / "Push.swift")
    words = re.search(r"static let words: Set<String> = \[([^\]]*)\]", push)
    assert words
    assert set(re.findall(r'"([a-z]+)"', words.group(1))) == {
        "needs", "worktrees", "scouting"}


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("swiftc") is None, reason="needs swiftc")
def test_old_tab_names_land_on_the_menu(tmp_path):
    """Compile the two enums as written and ask them."""
    source = "\n".join([
        "import Foundation",
        _enum(_read(MENU), "MenuSection"),
        _enum(_read(APP), "PhoneTab"),
        """
func check(_ ok: Bool, _ what: String) { if !ok { print(what); exit(1) } }
check(PhoneTab.launch == .dashboard, "a fresh launch opens the dashboard")
check(PhoneTab(stored: "usage") == .menu, "usage")
check(PhoneTab(stored: "comm") == .comm, "comm")
check(MenuSection(rawValue: "comm") == .comm, "comm section")
check(PhoneTab(stored: "chief") == .chief, "chief")
check(PhoneTab(stored: "scouting") == .menu, "scouting")
check(PhoneTab(stored: "menu") == .menu, "menu")
check(PhoneTab(stored: "board") == .board, "board")
check(PhoneTab(stored: "needs") == .dashboard, "needs lands on the dashboard")
check(PhoneTab(stored: "dashboard") == .dashboard, "dashboard")
check(PhoneTab(stored: "nonsense") == nil, "nonsense")
check(PhoneTab(stored: "") == nil, "empty")
check(MenuSection(rawValue: "usage") == .usage, "section usage")
check(MenuSection(rawValue: "plans") == .plans, "section plans")
check(MenuSection(rawValue: "history") == .history, "section history")
check(MenuSection(rawValue: "rebuild") == .rebuild, "section rebuild")
check(MenuSection(rawValue: "flags") == .flags, "section flags")
check(PhoneTab(stored: "flags") == .menu, "flags")
check(PhoneTab(stored: "history") == .menu, "history")
check(PhoneTab(stored: "plans") == .menu, "plans")
check(MenuSection(rawValue: "worktrees") == nil, "no worktrees section")
check(PhoneTab(stored: "worktrees") == .board, "worktrees lands on the board")
check(MenuSection(rawValue: "review") == nil, "no review section")
check(PhoneTab(stored: "review") == .dashboard, "review lands on the dashboard")
check(MenuSection(rawValue: "board") == nil, "section board")
check(PhoneTab.allCases.count == 6, "five tabs on the bar, plus comm")
""",
    ])
    swift_build.build([], name="menu", harness=source, timeout=120,
                      missing="skip", into=tmp_path)
    ran = subprocess.run([str(tmp_path / "menu")], capture_output=True, text=True,
                         timeout=60)
    assert ran.returncode == 0, ran.stdout + ran.stderr
