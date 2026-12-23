"""The Mac's new look (`docs/panel-window-contract.md`, *The new look's shared
parts*): what it shares with the iPhone stays shared, and the New look window
is a sample that nothing else depends on."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PHONE = ROOT / "ios" / "BobPhone"

#: The Mac look's own Swift files (the generated values aside).
LOOK_FILES = ("LookRules.swift", "LookDesk.swift", "Look.swift",
              "LookControls.swift", "LookToolbar.swift", "LookCards.swift",
              "LookPress.swift", "NewLookView.swift", "NewLookWindow.swift")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _code(text: str) -> str:
    """`//` comments cut, so a sentence about a thing is not the thing."""
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def _tokens(path: Path) -> dict[str, str]:
    """Each `static let name = LookColor(...)` statement, whole, by name."""
    found = re.findall(r"^    static let (\w+) = LookColor\((.*?\))\)$",
                       _read(path), re.M | re.S)
    return {name: body for name, body in found}


def test_the_phones_colours_and_fills_are_line_for_line_the_macs():
    phone = _read(PHONE / "PhoneLook.generated.swift")
    mac = _read(PANEL / "MacLook.generated.swift")
    names = _tokens(PHONE / "PhoneLook.generated.swift")
    assert len(names) == 21, sorted(names)
    block = re.search(r"enum Look \{\n(.*?)\n\n    /// Every colour", phone, re.S).group(1)
    colours, fills = block.split("\n\n")
    assert colours in mac
    assert fills in mac


def test_the_look_rules_are_byte_equal_from_their_marker():
    marker = "enum LookRules {"
    mac = _read(PANEL / "LookRules.swift")
    phone = _read(PHONE / "LookRules.swift")
    assert mac[mac.index(marker):] == phone[phone.index(marker):]


def test_the_undo_time_is_five_seconds_on_both():
    mac = _read(PANEL / "BoardState.swift")
    offer = mac[mac.index("struct BoardUndoOffer"):]
    assert re.search(r"static let seconds: Double = 5\b", offer)
    phone = "".join(_read(p) for p in sorted(PHONE.glob("*.swift")))
    undo = phone[phone.index("enum PhoneUndo"):]
    assert re.search(r"static let seconds: (?:Double|TimeInterval) = 5\b", undo)
    assert "seconds: Double = BoardUndoOffer.seconds" in _read(PANEL / "LookPress.swift")


def test_the_shared_words_are_the_phones_words():
    desk = _read(PANEL / "LookDesk.swift")
    phone = "".join(_read(PHONE / name) for name in
                    ("LookBars.swift", "LookCards.swift", "LookPress.swift",
                     "NewLookView.swift"))
    for word in ("All clear", "Something else…", "Undo", "Try again",
                 "Keep them"):
        assert f'"{word}"' in desk, word
        assert f'"{word}"' in phone, word
    # The counted phrases are built from a count on both sides.
    for template in (') need you"', r'"1 needs you"', 'seconds to undo"',
                     '"1 second to undo"'):
        assert template in desk, template
        assert template in phone, template


def test_the_look_files_name_no_hex_colour_and_no_signal_colour():
    for name in LOOK_FILES:
        code = _code(_read(PANEL / name))
        assert not re.search(r"0x[0-9A-Fa-f]{6}|#[0-9A-Fa-f]{6}", code), name
        assert not re.search(
            r"\bTheme\.(?!prose\b|mono\b)\w+|\bSignalTokens\.", code), name


def test_glass_effect_lives_in_glass_and_look_alone():
    users = {p.name for p in PANEL.glob("*.swift")
             if ".glassEffect(" in _code(_read(p))}
    assert users == {"Glass.swift", "Look.swift"}


def test_the_sample_page_reaches_nothing_real():
    page = _code(_read(PANEL / "NewLookView.swift"))
    for banned in ("DaemonClient", "BoardClient", "Panel.send", "URLSession",
                   "PanelAnalytics", "PanelUsage"):
        assert banned not in page, banned


def test_the_window_is_scaled_closed_guarded_and_not_counted_as_seen():
    main = _read(PANEL / "main.swift")
    assert "newLookWindow?.applyScale(percent)" in main
    assert main.count("newLookWindow?.forceClose()") == 2
    seen = main[main.index("private func seenNow()"):]
    seen = seen[:seen.index("\n    }\n")]
    # It shows made-up data only, so it must not open the live stream.
    assert "newLookWindow" not in seen
    keys = _read(PANEL / "KeyMonitor.swift")
    assert "self.newLookWindow?.owns(event.window) == true" in keys
    assert "self.newLookWindow?.isKey == true" in keys


def test_the_window_is_opened_from_settings_general():
    menu = _read(PANEL / "SettingsMenuModel.swift")
    assert menu.index('"Classic look"') < menu.index(".custom(.newLook)")
    assert 'case "custom:new-look"' in _read(PANEL / "SettingsSearch.swift") \
        or '"custom:new-look"' in _read(PANEL / "SettingsSearch.swift")
    actions = _read(PANEL / "SettingsActions.swift")
    assert 'settingChanged("open_new_look", control: .action)' in actions
    assert "onNewLook?()" in actions
