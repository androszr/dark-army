r"""Light mode's three rules for the phone and its widgets (card 89c1f259).

1. No colour is typed in by hand in `ios/BobPhone` outside the list below.
2. `.environment(\.colorScheme, .dark)`, a place that stays dark on a light
   phone, stands only in the named files.
3. A tile is dark in both looks: `ios/BobPhoneWidget` names `Look.` only
   inside `enum WidgetTheme`, and there only as `Look.<name>.dark.color`.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "ios" / "BobPhone"
WIDGET = ROOT / "ios" / "BobPhoneWidget"

#: file -> (what, why). An entry whose colour has gone is no fault.
TYPED = {
    "Theme.swift": ("the helper monitor's black", "dark's value, light is the look's"),
    "Glass.swift": ("the glass's deep green and black well",
                    "dark's value, light is the look's fill"),
    "CyberComposer.swift": ("the typing effect's greens and white letter",
                            "dark's value, light is the look's"),
    "Markdown.swift": ("the six monitor tints", "drawn on the dark monitor"),
    "CommChatView.swift": ("the chat's green and blue", "step 7 gives both a light partner"),
    "FleetMapScreen.swift": ("eight lane colours", "the new Map replaces the file"),
    "NeedsYouView.swift": ("the swipe inks", "white on them reads in both looks"),
    "PhoneTopBar.swift": ("the black veil behind the Menu", "reads in both looks"),
    "TerminalPane.swift": ("the terminal's ground and sixteen colours",
                           "a terminal stays dark"),
    "ConversationView.swift": ("the picture viewer's black and white",
                               "a full-size picture stays dark"),
    "BrandBar.swift": ("white as the no-op multiply in dark",
                       "light takes the look's ink instead"),
}

#: Where a part may be held dark: the terminal, a full-size picture and
#: `PixelMark`, whose state rule is drawn over a portrait lit for the dark.
STAY_DARK = {"TerminalPane.swift", "ConversationView.swift", "Theme.swift"}

_TYPED = re.compile(r"(?<![\w.])(?:SwiftUI\.)?(?:Color\(red:|UIColor\(red:|Color\.black|"
                    r"Color\.white|UIColor\.white|UIColor\.black)|(?<![\w.])\.white\b")
_FORCED = re.compile(r"\.environment\(\s*\\\.colorScheme\s*,\s*\.dark\s*\)")
_STRING = re.compile(r'"(?:\\.|[^"\\])*"')


def _code(text: str) -> str:
    """Strings blanked and `//` comments cut, line by line."""
    lines = []
    for line in text.splitlines():
        blanked = _STRING.sub('""', line)
        cut = blanked.find("//")
        lines.append(blanked if cut < 0 else blanked[:cut])
    return "\n".join(lines)


def typed_colours(files: dict[str, str]) -> list[str]:
    return [f"{name}: {match.group(0)}"
            for name, text in sorted(files.items())
            if name not in TYPED and not name.endswith(".generated.swift")
            for match in _TYPED.finditer(_code(text))]


def forced_dark(files: dict[str, str]) -> list[str]:
    return [name for name, text in sorted(files.items())
            if name not in STAY_DARK and _FORCED.search(_code(text))]


def _theme_block(code: str) -> tuple[str, str]:
    """`enum WidgetTheme`'s body and everything else."""
    start = code.find("enum WidgetTheme")
    if start < 0:
        return "", code
    open_at = code.index("{", start)
    depth = 0
    for at in range(open_at, len(code)):
        depth += {"{": 1, "}": -1}.get(code[at], 0)
        if depth == 0:
            return code[open_at:at], code[:start] + code[at + 1:]
    return code[open_at:], code[:start]


def widget_faults(files: dict[str, str]) -> list[str]:
    faults = []
    for name, text in sorted(files.items()):
        theme, rest = _theme_block(_code(text))
        faults += [f"{name}: Look. outside WidgetTheme"] * len(
            re.findall(r"\bLook\.", rest))
        for match in re.finditer(r"\bLook\.[A-Za-z.]+", theme):
            if not re.fullmatch(r"Look\.[A-Za-z]+\.dark\.color", match.group(0)):
                faults.append(f"{name}: {match.group(0)}")
        faults += [f"{name}: {hit}" for hit in re.findall(
            r"Color\.primary|colorScheme|(?<![\w.])Color\(\.(?:system)?[bB]ackground\)", rest)]
        faults += [f"{name}: {hit}" for hit in re.findall(
            r"(?:foregroundStyle|foregroundColor|fill|background|tint)\(\s*\.(?:primary|background)\b",
            rest)]
    return faults


def _read(folder: Path) -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in folder.glob("*.swift")}


def test_no_colour_is_typed_by_hand_outside_the_list():
    files = _read(APP)
    assert len(files) > 100, "parsed too few Swift sources to mean anything"
    assert typed_colours(files) == [], "use Look, never a typed value"
    for name, (what, why) in TYPED.items():
        assert what and len(why.split()) >= 3, name
    for bad in ("let a = Color(red: 1, green: 0, blue: 0)", "x.foregroundStyle(.white)",
                "Rectangle().fill(Color.black)", "let b = UIColor(red: 0, green: 0, blue: 0, alpha: 1)",
                "Color.white.opacity(0.2)"):
        assert typed_colours({"New.swift": bad}), bad
    assert not typed_colours({"New.swift": "// Color.black\nTheme.text; Look.canvas"})
    assert not typed_colours({"Theme.swift": "Color.black"})


def test_only_the_named_files_hold_a_part_dark():
    assert forced_dark(_read(APP)) == []
    assert forced_dark(_read(WIDGET)) == []
    assert forced_dark({"New.swift": "x.environment(\\.colorScheme, .dark)"}) == ["New.swift"]


def test_the_terminal_the_picture_and_a_small_face_are_held_dark():
    for name in ("TerminalPane.swift", "ConversationView.swift"):
        assert _FORCED.search(_code((APP / name).read_text())), name
    # Their clock too, and their bars wear the look of the page behind them.
    for name in ("AgentDetailView.swift", "ConversationView.swift"):
        code = _code((APP / name).read_text())
        assert ".lookDarkPage()" in code and ".lookBarsOverDark(app: app)" in code, name
    code = _code((APP / "Theme.swift").read_text())
    mark = code.split("struct PixelMark: View", 1)[1].split("struct BrandMark", 1)[0]
    assert "StateRule(" in mark and _FORCED.search(mark)
    assert len(_FORCED.findall(code)) == 1


def test_no_word_is_faded_in_an_ink():
    """A fade takes `subtle` under 4.5:1 at once and `muted` and the accent
    words below 0.9. A picture may fade; a word takes the next ink instead."""
    faded = re.compile(r"foregroundStyle\([^\n]*\.opacity\((?!AlarmOutline)")
    found = [name for name, text in sorted(_read(APP).items())
             if name != "Markdown.swift" and faded.search(_code(text))]
    assert found == []  # Markdown's stands on the helper's dark monitor.
    assert faded.search("Text(a).foregroundStyle(Look.warning.opacity(0.8))")


def test_a_tile_takes_only_the_dark_values():
    files = _read(WIDGET)
    assert any("enum WidgetTheme" in text for text in files.values())
    assert widget_faults(files) == []
    for bad in ("Text(a).foregroundStyle(Look.text)",
                "enum WidgetTheme { static let t = Look.text.adaptive }",
                "enum WidgetTheme { static let t = Look.text.light.color }",
                "x.fill(Color.primary)", "y.foregroundStyle(.primary)",
                "@Environment(\\.colorScheme) var scheme"):
        assert widget_faults({"New.swift": bad}), bad
    assert not widget_faults({"New.swift":
        "enum WidgetTheme { static let t = Look.text.dark.color }\nText(a).foregroundStyle(WidgetTheme.t)"})


# MARK: the picture tool's coverage and the contrast tool

CONTRAST = ROOT / "tools" / "phone_text_contrast.swift"


def _pictures():
    spec = importlib.util.spec_from_file_location(
        "phone_look_pictures_light", ROOT / "tools" / "phone_look_pictures.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _coverage(tmp_path, *shots: str) -> int:
    (tmp_path / "map.tsv").write_text(
        "#home|Dashboard|The first thing\n"
        "agents-dashboard|agents-dashboard|Answer, 1 tap|Calm, and plain.\n"
        "agents-map|board-files,board-plans=Plans, and more|Read|Two drawings.\n"
        "chat-siri|out-siri|Say it|Drawn by iOS.\n")
    drawings = tmp_path / "field"
    drawings.mkdir(exist_ok=True)
    (drawings / "fz-a-rest.webp").write_bytes(b"drawing")
    for shot in shots:
        entry, name = shot.split("/")
        (tmp_path / "out" / entry).mkdir(parents=True, exist_ok=True)
        (tmp_path / "out" / entry / f"{name}--light--glass.png").write_bytes(b"png")
    return _pictures().main([
        "--coverage", str(tmp_path / "map.tsv"), "--also", str(drawings / "fz-a-"),
        "--drawings", str(drawings), "--out", str(tmp_path / "out")])


def test_a_drawing_with_no_light_picture_is_named(tmp_path, capsys):
    all_but_one = ("DashboardPicturesTests/dashboard", "LibraryPicturesTests/changes",
                   "ChiefPicturesTests/draft-keyboard-down")
    assert _coverage(tmp_path, *all_but_one) == 1
    said = capsys.readouterr().out
    assert "no light picture: board-plans\n" in said and "5 drawings, 1 without" in said
    assert _coverage(tmp_path, "LibraryPicturesTests/library-plans") == 0
    page = (tmp_path / "out" / "index.html").read_text()
    assert "drawn/fz-a-rest.webp" in page and "drawn by iOS" in page
    # A drawing left out has a reason, and is not drawn after all.
    tool = _pictures()
    drawn = {name for shots, _ in tool.TESTS.values() for names in shots.values()
             for name in names}
    by_ios = {name for names in tool.DRAWN_BY_IOS.values() for name in names}
    assert all(why for why in tool.OPENED_BY_IOS.values())
    assert not drawn & (by_ios | set(tool.OPENED_BY_IOS)), "drawn after all"
    assert "LookPicturesTests" not in tool.entries()


def test_the_contrast_tool_and_its_exceptions():
    rows = [line.split("\t") for line in
            (ROOT / "tools" / "phone_text_contrast_exceptions.tsv").read_text().splitlines()
            if line and not line.startswith("#")]
    assert rows
    for row in rows:
        assert len(row) == 4 and row[2] in {"off", "terminal", "photo", "behind", "effect"}, row
        assert row[1].startswith("!") == (row[2] in {"behind", "effect"}), row
        assert len(row[3].split()) >= 3, row
    probe = None
    try:
        probe = subprocess.run(["xcrun", "--find", "swift"], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if probe is None or probe.returncode != 0:
        pytest.skip("no Xcode toolchain")
    ran = subprocess.run(["xcrun", "swift", "-Onone", str(CONTRAST), "--self-test"],
                         capture_output=True, text=True, timeout=300)
    assert ran.returncode == 0 and "self-test: ok" in ran.stdout, ran.stdout + ran.stderr
