"""The new look's shared parts keep their rules (`docs/phone-contract.md`,
*The new look's shared parts*).

Source pins: every colour comes through `Look`, real glass lives in two
files, the sample page reaches no real client, and a held press is sent when
the app leaves the foreground.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
LOOK_FILES = ("Look.swift", "LookRules.swift", "LookControls.swift",
              "LookBars.swift", "LookCards.swift", "LookPress.swift",
              "NewLookView.swift")

_HEX = re.compile(r"#[0-9A-Fa-f]{6}\b|0x[0-9A-Fa-f]{6}\b|Color\((?:\.sRGB,\s*)?(?:red|white|hue):\s*[\d.]")
_THEME_COLOUR = re.compile(r"\bTheme\.(?!prose\b|mono\b)\w+")


def _code(name: str) -> str:
    path = PHONE / name
    assert path.is_file(), f"missing file: {path}"
    text = re.sub(r"/\*.*?\*/", "", path.read_text(), flags=re.S)
    return "\n".join(line.split("//")[0] for line in text.splitlines())


@pytest.mark.parametrize("name", LOOK_FILES)
def test_colours_come_only_through_look(name):
    code = _code(name)
    assert not _HEX.findall(code), name
    assert not _THEME_COLOUR.findall(code), name


def test_the_colour_needles_are_real():
    assert _HEX.search('Color(red: 1, green: 0, blue: 0)')
    assert _THEME_COLOUR.search(".foregroundStyle(Theme.accent)")
    assert not _THEME_COLOUR.search("Theme.prose(17) Theme.mono(12)")


def test_real_glass_lives_in_two_files():
    found = sorted(p.name for p in PHONE.glob("*.swift")
                   if ".glassEffect(" in _code(p.name))
    assert found == ["Glass.swift", "Look.swift"]


def test_the_sample_page_reaches_nothing_real():
    code = _code("NewLookView.swift")
    for word in ("PhoneClient", "Outbox", "outbox", "PairingStore",
                 "LookPresses.shared", "VerdictHold"):
        assert word not in code, word
    assert "LookPresses()" in code


def test_the_presses_keep_their_own_wait():
    code = _code("LookPress.swift")
    assert "VerdictHold.shared" not in code
    assert "PhoneUndo.seconds" in code


def test_a_held_press_is_sent_on_background():
    code = _code("BobPhoneApp.swift")
    background = code.split("case .background:", 1)[1].split("@unknown default", 1)[0]
    assert "LookPresses.shared.flush()" in background


def _picture_tool():
    spec = importlib.util.spec_from_file_location(
        "phone_look_pictures", ROOT / "tools" / "phone_look_pictures.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("state, refused", [("Booted", True), ("Shutdown", False)])
def test_the_picture_tool_refuses_a_booted_simulator(monkeypatch, state, refused):
    tool = _picture_tool()
    listing = {"devices": {"iOS": [{"name": "iPhone 17", "udid": "u1", "state": state}]}}
    monkeypatch.setattr(tool, "read", lambda *args: json.dumps(listing))
    if refused:
        with pytest.raises(SystemExit, match="already booted"):
            tool.find_device("iPhone 17")
    else:
        assert tool.find_device("iPhone 17")["udid"] == "u1"
