"""The Mac's Settings window: what the daemon's guards rely on in the panel.

The panel draws nine sections, but the section word it *sends* for a row is
still the old one, because `GUARDED_SETTING_SECTIONS` reads it.
"""

import re
from pathlib import Path

from dark_army_daemon import daemon_handoff_verbs as verbs

PANEL = Path(__file__).resolve().parents[2] / "panel"
SOURCES = PANEL / "Sources" / "BobPanel"


def _read(name: str) -> str:
    return (SOURCES / name).read_text()


def _wire() -> dict:
    table = re.search(r"wireMembers[^=]*= \[(.*?)\n    \]",
                      _read("SettingsSections.swift"), re.S).group(1)
    return {word: groups for word, groups in
            re.findall(r'\("(\w+)", \[(.*?)\]\)', table)}


def test_every_guarded_word_is_still_sent_for_its_rows():
    wire = _wire()
    assert verbs.GUARDED_SETTING_SECTIONS <= set(wire)
    assert wire["security"] == '"submenu:security"'
    assert wire["devices"] == '"submenu:devices"'
    assert wire["advanced"] == (
        '"submenu:advanced", "submenu:temporary-folders", "submenu:design-system"')


def test_a_press_that_asks_runs_only_from_three_places():
    """`perform` is the one place an asked action happens: its callers are
    the question's act, the handler for an action with no question and a
    hand-off's second press."""
    text = _read("SettingsActions.swift")
    calls = re.findall(r"(?<!func )\bperform\(", text)
    assert len(calls) == 3
    for name in ("func answerAsk", "func handleCustom", "func pressRow"):
        body = text.split(name, 1)[1].split("\n    }\n", 1)[0]
        assert "perform(" in body, name


def test_stop_everything_is_no_window_command():
    """A window command greys while another window is key; stopping must not."""
    assert "Stop Everything" not in _read("WindowCommands.swift")
    assert "Stop Everything" in _read("WindowMenus.swift")
    assert "kill_all" not in _read("WindowMenus.swift")


def test_no_settings_test_names_the_state_folder():
    files = list((PANEL / "Tests" / "BobPanelTests").glob("Settings*.swift"))
    assert files
    for path in files:
        text = path.read_text()
        assert ".dark-army" not in text, path.name
        assert ".bob-companion" not in text, path.name
