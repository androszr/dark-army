"""Pins for the phone's Menu, the page behind the mask.

Usage and Comm moved off the tab bar into the Menu (a grid then, three lists
now), beside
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


def test_the_sections_keep_their_order_and_titles():
    menu = _enum(_read(MENU), "MenuSection")
    assert "case usage, history, scouting, checks, plans, rebuild, designSystem" in menu
    # Accounts is appended last (13 Dec 2026), so every pin on the order above
    # still reads as before.
    assert re.search(r"case usage, [^\n]*autopilot, accounts\n", menu)
    assert 'case .accounts: return "Accounts"' in menu
    for title in ('"Usage"', '"History"', '"Ideas to borrow"', '"Checks for you"',
                  '"Library"', '"Goals"', '"Rebuild & restart"', '"Design system"',
                  '"Your Mac"'):
        assert f"return {title}" in menu, title
    # Review and Worktrees have no section: their words land on a tab
    # (`PhoneTab.retired`), never on a Menu page.
    assert "designSystem, terminals, files, flags" in menu
    assert 'return "Flags"' in menu
    # Maintenance is appended after `accounts`, so the pinned order above holds.
    assert re.search(r"\baccounts\n(?:\s*//[^\n]*\n)*\s*case maintenance\n", menu)
    assert 'case .maintenance: return "Maintenance"' in menu
    assert '"Review"' not in menu and '"Worktrees"' not in menu


def test_the_places_are_rows_in_three_groups():
    rules = _read(PHONE / "MenuRules.swift")
    assert "return [work, back, mac].filter { !$0.isEmpty }" in rules
    order = re.findall(r'Item\(id: "(\w+)"', rules)
    assert order == ["plans", "autopilot", "checks", "magpie", "history",
                     "scouting", "yourMac", "settings"]
    view = _read(MENU)
    assert "LazyVGrid" not in view
    assert "MenuRules.groups(" in view


def test_the_dashboard_keeps_no_jump_list():
    """The Menu and the tabs are the way everywhere (the redesign's step 3)."""
    dash = _read(PHONE / "DashboardView.swift")
    assert "DashJump" not in dash
    assert "MenuSection" not in dash
    # Comm left the grid: the leads are a row on Agents.
    menu = _enum(_read(MENU), "MenuSection")
    assert "comm" in set(re.findall(r"\$0 != \.(\w+)", menu))
    agents = _read(PHONE / "FleetView.swift")
    assert 'title: "Lead Agents"' not in agents
    assert "AgentsRules.Lead(" in agents and "openLeads" in agents


def test_every_row_has_an_icon_a_name_and_a_line():
    view = _read(MENU)
    assert ('LookRow(symbol: section?.symbol ?? "gearshape", title: item.title,'
            in view)
    assert "detail: item.line" in view
    assert "classicLookRow" not in view


def test_a_row_pushes_onto_the_tab_stack_with_a_back_button():
    view = _read(MENU)
    code = re.sub(r"//[^\n]*", "", view)
    # Registered on the scroll view, never inside a group's card.
    surface_at = code.index('.decryptSurface("MenuView")')
    dest_at = code.index(".navigationDestination(item: $open)")
    assert code.index("rows(at: context.date)") < surface_at < dest_at
    assert ".toolbar(.visible, for: .navigationBar)" in code


def test_the_unbuilt_sections_say_so():
    # UI audit Q11: an unavailable row is hidden, never dimmed — the Menu
    # draws only the sections this Mac lights. A link naming a hidden one
    # still lands on the page that says what the Mac lacks.
    view = _read(MENU)
    assert "case .scouting, .checks, .plans, .history, .rebuild: return false" in view
    assert "FetchedNotYet(" in view
    assert "case .flags: return flags" in view
    assert "MenuNotYet" not in view
    assert "f.history = lit(.history)" in view
    assert '"Not built yet"' not in view
    assert "lit ? Theme.phosphor : Theme.faint" not in view


def test_design_system_lives_behind_profile():
    # UI audit Q11: a reference page, not a daily tile.
    menu = _read(MENU)
    assert ("$0 != .usage && $0 != .designSystem && $0 != .fleet && $0 != .comm"
            in menu)
    profile = _read(PHONE / "SettingsPages.swift")
    assert "MenuSectionScreen(section: .designSystem, client: client" in profile


def test_the_menu_is_behind_the_mask_and_on_no_tab():
    app = _read(APP)
    assert 'Label("Menu"' not in app
    assert 'Tab("Menu"' not in app
    assert 'Label("Board", systemImage: "rectangle.split.3x1")' in app
    assert "square.grid.3x3" not in app
    assert ".navigationDestination(isPresented: menuShown) { menu() }" in app
    assert "MenuView(client: client, pairing: pairing, outbox: outbox" in app
    assert "onMask: { toggleMenu(on: tab) }" in app
    # A link lands through the one table.
    assert "PhoneLanding.link(" in app


def test_old_names_are_read_through_the_stored_initialiser():
    outbox = _read(OUTBOX)
    assert "PhoneLanding.composerTab(d.tab)" in outbox
    router = _read(ROUTER)
    assert 'PhoneTab(stored: url.host ?? "")' in router
    assert "PhoneLanding.link(url.host" in router
    assert "PhoneTab(rawValue:" not in router
    # The widget's limit line still links by the old word.
    shared = _read(ROOT / "ios" / "Shared" / "FleetSummary.swift")
    assert 'URL(string: "bobphone://usage")' in shared
    assert "Link(destination: FleetLinks.usageURL)" in _read(WIDGET)
    # ...and it opens the usage sheet, never a pushed section.
    assert "pendingUsage = true" in router


def test_a_fresh_launch_reads_the_named_launch_tab():
    app = _read(APP)
    assert "static let launch: PhoneTab = .dashboard" in _enum(app, "PhoneTab")
    assert "@State private var selectedTab: PhoneTab = .launch\n" in app
    assert "apply(PhoneLanding.place(tab: saved.tab, section: saved.menuSection," in app
    assert 'static let launch = "dashboard"' in _read(PHONE / "PhoneLanding.swift")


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
check(PhoneTab(stored: "fleet") == .fleet, "fleet is the Agents tab")
check(PhoneTab(stored: "search") == .search, "search")
check(PhoneTab.allCases.count == 7, "five tabs on the bar, plus menu and comm")
""",
    ])
    swift_build.build([], name="menu", harness=source, timeout=120,
                      missing="skip", into=tmp_path)
    ran = subprocess.run([str(tmp_path / "menu")], capture_output=True, text=True,
                         timeout=60)
    assert ran.returncode == 0, ran.stdout + ran.stderr
