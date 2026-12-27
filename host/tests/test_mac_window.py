"""The Mac window's frame (`docs/panel-window-contract.md`, *The window's
frame*): one coral count, one owner of the place, one key per view."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"


def _code(path: Path) -> str:
    """The file without its comment lines."""
    return "\n".join(line for line in path.read_text().splitlines()
                     if not line.lstrip().startswith("//"))


def _all() -> dict:
    return {path.name: _code(path) for path in sorted(PANEL.glob("*.swift"))}


def test_the_coral_count_has_one_source():
    callers = [name for name, text in _all().items() if "Inbox.items(" in text]
    assert callers == ["NeedsYou.swift"]
    assert not [n for n, t in _all().items() if "counts.attention" in t]


def test_the_old_bar_and_rail_are_gone():
    for name, text in _all().items():
        assert not re.search(r"struct BrandBar\b|struct ProjectRail:|enum BrandBarRules", text), name


def test_no_view_keeps_its_own_place_flag():
    text = _code(PANEL / "PanelView.swift")
    for flag in ("tab", "page", "dashboardOpen", "terminalsOpen", "terminalsMission",
                 "selected", "backToDashboard"):
        assert not re.search(rf"@State private var {flag}\b", text), flag


def test_the_views_carry_the_signed_keys():
    text = (PANEL / "WindowPlace.swift").read_text()
    views = re.search(r"static let views: \[WindowPlace\] = \[(.*?)\]", text, re.S).group(1)
    assert [v.strip().lstrip(".") for v in views.split(",")] == [
        "dashboard", "board", "terminals", "library", "autopilot", "history",
        "sessions", "testMachines"]


def test_find_anything_is_no_sheet():
    text = _code(PANEL / "PanelView.swift")
    assert not re.search(r"\.sheet\(isPresented: \$paletteShown", text)


def test_both_hide_paths_and_quit_send_the_held_press():
    text = (PANEL / "main.swift").read_text()
    for start in ("func hide(yieldToRemembered", "func windowWillClose(", "func quitFromMenu("):
        body = text[text.index(start):]
        assert "LookPresses.shared.flush()" in body[:body.index("\n    }\n")], start


def _body(text: str, start: str) -> str:
    body = text[text.index(start):]
    return body[:body.index("\n    }\n")]


def test_every_way_off_screen_marks_the_window_away():
    """A move made after this mark beats the opening rule."""
    text = _code(PANEL / "main.swift")
    for start in ("func hide(yieldToRemembered", "func windowWillClose(",
                  "private func yieldToEditor(", "private func publishSeen("):
        assert "windowNav.noteAway()" in _body(text, start), start


def test_full_screen_and_quit_are_wired():
    text = _code(PANEL / "main.swift")
    assert "fullScreen: true" in _body(text, "func windowWillEnterFullScreen(")
    assert "fullScreen: false" in _body(text, "func windowDidExitFullScreen(")
    assert "LastSends.settle" in _body(text, "func applicationShouldTerminate(")
    quit_body = _body(_code(PANEL / "Lifecycle.swift"), "static func requested(")
    assert quit_body.index("LookPresses.shared.flush()") \
        < quit_body.index("LastSends.settle { NSApp.terminate(sender) }")
    assert "LastSends.run" in _body(_code(PANEL / "WindowSidebar.swift"),
                                    "private func hide(_ tile")
