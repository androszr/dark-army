r"""Light mode's three rules for the phone and its widgets (card 89c1f259).

1. No colour is typed in by hand in `ios/BobPhone` outside the list below.
2. `.environment(\.colorScheme, .dark)`, a place that stays dark on a light
   phone, stands only in the named files.
3. A tile is dark in both looks: `ios/BobPhoneWidget` names `Look.` only
   inside `enum WidgetTheme`, and there only as `Look.<name>.dark.color`.
"""

from __future__ import annotations

import re
from pathlib import Path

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

#: Where a part may be held dark. `CommView` and `MessageAsk` leave in 12b.
STAY_DARK = {"TerminalPane.swift", "ConversationView.swift", "CommView.swift",
             "MessageAsk.swift"}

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


def test_the_typed_rule_catches_a_bad_line():
    for bad in ("let a = Color(red: 1, green: 0, blue: 0)", "x.foregroundStyle(.white)",
                "Rectangle().fill(Color.black)", "let b = UIColor(red: 0, green: 0, blue: 0, alpha: 1)",
                "Color.white.opacity(0.2)"):
        assert typed_colours({"New.swift": bad}), bad
    assert not typed_colours({"New.swift": "// Color.black\nTheme.text; Look.canvas"})
    assert not typed_colours({"Theme.swift": "Color.black"})


def test_every_listed_colour_says_what_and_why():
    for name, (what, why) in TYPED.items():
        assert what and len(why.split()) >= 3, name


def test_only_the_named_files_hold_a_part_dark():
    assert forced_dark(_read(APP)) == []
    assert forced_dark(_read(WIDGET)) == []


def test_the_terminal_and_the_picture_are_held_dark():
    for name in ("TerminalPane.swift", "ConversationView.swift"):
        assert _FORCED.search(_code((APP / name).read_text())), name


def test_the_stay_dark_rule_catches_a_bad_line():
    bad = {"New.swift": "x.environment(\\.colorScheme, .dark)"}
    assert forced_dark(bad) == ["New.swift"]


def test_a_tile_takes_only_the_dark_values():
    files = _read(WIDGET)
    assert any("enum WidgetTheme" in text for text in files.values())
    assert widget_faults(files) == []


def test_the_widget_rule_catches_each_bad_line():
    for bad in ("Text(a).foregroundStyle(Look.text)",
                "enum WidgetTheme { static let t = Look.text.adaptive }",
                "enum WidgetTheme { static let t = Look.text.light.color }",
                "x.fill(Color.primary)", "y.foregroundStyle(.primary)",
                "@Environment(\\.colorScheme) var scheme"):
        assert widget_faults({"New.swift": bad}), bad
    assert not widget_faults({"New.swift":
        "enum WidgetTheme { static let t = Look.text.dark.color }\nText(a).foregroundStyle(WidgetTheme.t)"})
