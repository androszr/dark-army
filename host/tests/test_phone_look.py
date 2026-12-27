"""The new look's shared parts keep their rules (`docs/phone-contract.md`,
*The new look's shared parts*).

Source pins: every colour comes through `Look`, real glass lives in two
files, the sample page reaches no real client, and a held press is sent when
the app leaves the foreground.
"""
from __future__ import annotations

import importlib.util
import re
import subprocess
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


def _argv(tmp_path):
    return ["--device", "iPhone 17", "--derived-data", str(tmp_path / "derived"),
            "--drawings", str(tmp_path / "drawings"), "--out", str(tmp_path / "out")]


def test_the_picture_tool_asks_the_helper_for_a_phone_of_its_own(
        monkeypatch, tmp_path):
    tool = _picture_tool()
    monkeypatch.delenv("DARK_ARMY_SIMULATOR_OWN", raising=False)
    asked = []

    def fake(argv, **kwargs):
        asked.append(argv)
        return subprocess.CompletedProcess(argv, 7)

    monkeypatch.setattr(tool.subprocess, "run", fake)
    assert tool.main(_argv(tmp_path)) == 7
    [argv] = asked
    assert argv[:2] == ["bash", str(ROOT / ".claude/skills/buildidea/gate.sh")]
    assert argv[2:6] == ["simulator-own", "--like", "iPhone 17", "--"]
    assert argv[-len(_argv(tmp_path)):] == _argv(tmp_path)
    assert argv[-len(_argv(tmp_path)) - 1].endswith("phone_look_pictures.py")


def test_the_picture_tool_uses_the_phone_it_was_given(monkeypatch, tmp_path):
    tool = _picture_tool()
    monkeypatch.setenv("DARK_ARMY_SIMULATOR_OWN", "OWN-9")
    ran = []

    def fake(argv, **kwargs):
        ran.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="large\n")

    monkeypatch.setattr(tool.subprocess, "run", fake)
    assert tool.main(_argv(tmp_path)[2:]) == 0
    tests = [a for a in ran if "test-without-building" in a]
    assert len(tests) == len(tool.VARIANTS)
    assert all("platform=iOS Simulator,id=OWN-9" in a for a in tests)
    words = [w for a in ran for w in a]
    for verb in ("boot", "bootstatus", "shutdown", "create", "delete"):
        assert verb not in words, verb


def test_the_picture_index_keeps_its_own_copy_of_each_drawing(tmp_path):
    """The drawings come from a scratch folder that is cleared later."""
    tool = _picture_tool()
    drawings, out = tmp_path / "drawings", tmp_path / "out"
    drawings.mkdir()
    out.mkdir()
    (drawings / "a.webp").write_bytes(b"drawing")
    link = tool.keep_drawing(drawings / "a.webp", out)
    (drawings / "a.webp").unlink()
    assert link == "drawn/a.webp" and (out / link).read_bytes() == b"drawing"


@pytest.mark.parametrize("variant", ["glass", "solid", "contrast", "text"])
def test_a_set_that_sets_its_own_traits_never_asks_the_simulator(
        monkeypatch, tmp_path, variant):
    """`simctl ui increase_contrast` breaks CoreSimulator on some Macs."""
    tool = _picture_tool()
    built = []
    monkeypatch.setattr(tool, "read", lambda *a: pytest.fail(f"asked {a}"))
    monkeypatch.setattr(tool, "run", lambda *a, **k: pytest.fail(f"ran {a}"))
    monkeypatch.setattr(tool, "xcodebuild", lambda *a, **k: built.append(k["env"]))
    tool.take("udid", tmp_path, tmp_path, variant, "AgentSheetPicturesTests")
    assert [env["TEST_RUNNER_DARK_ARMY_LOOK_VARIANT"] for env in built] == [variant]
