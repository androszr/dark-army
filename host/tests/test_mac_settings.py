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


def test_no_system_alert_asks_for_text_and_the_key_is_never_given_back():
    actions = _read("SettingsActions.swift")
    assert "accessoryView = field" not in actions
    assert "NSSecureTextField" not in actions
    sheets = _read("SettingsSheets.swift")
    assert "case .account, .routerKey, .relay: break" in sheets
    for path in SOURCES.glob("*.swift"):
        text = path.read_text()
        assert not re.search(r"(print|Trace\.log)\([^\n]*set_model_router_key", text), path.name


def test_pairing_and_the_way_in_open_no_system_alert_and_hold_no_secret():
    """A refusal stands where the press was; the relay password is never
    given to its field, and the refused tries have one home, Security."""
    assert not (SOURCES / "AccessLogWindow.swift").exists()
    for name in ("PairingRule.swift", "PairingView.swift", "RelaySheet.swift",
                 "SettingsDevicesPage.swift", "SettingsSecurityPage.swift"):
        text = _read(name)
        assert "NSAlert(" not in text, name
        assert not re.search(r"\b(print|Trace\.log|NSLog)\(", text), name
    assert not re.search(r'"Could not (start pairing|change the bot)',
                         _read("SettingsActions.swift"))
    relay = _read("RelaySheet.swift")
    given = re.findall(r"\bpassword = (\S+)", relay)
    assert given and set(given) == {'""'}
    # What is sent about a pairing is how it ended, never a code or a name.
    window = _read("PairingView.swift")
    sent = window.split('track("pairing_window_closed", [', 1)[1].split("])", 1)[0]
    assert re.findall(r'"(\w+)":', sent) == ["outcome", "typed", "codes"]
    # A code ends on screen; no end closes the window by itself.
    assert not re.search(r"if session\.(expired|paired|notePairingOpen).*onClose", window)
