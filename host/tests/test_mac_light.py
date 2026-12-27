"""The Mac's light groundwork (`docs/design-system.md`, *The Mac's new look*):
no dark-only colour slips in unseen.

Five rules over `panel/Sources/BobPanel`, each with a made-up bad line it must
catch:

- no colour typed in by hand outside `TYPED`;
- no `SignalTokens` colour read past `Theme` and `Glass`: it has no light partner;
- no colour frozen outside a drawing: no `Theme.` / `Look.` value read as
  `.cgColor`, and every `ImageRenderer(` names a `colorScheme`;
- `.environment(\\.colorScheme, .dark)` only where `FIXED_DARK` says;
- every dark value behind `Theme`'s colour names is still its `SignalTokens` one.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"

#: file -> (what is typed, why it stays). An entry whose colour has gone is no
#: fault, so a step that removes one does not turn this red.
TYPED: dict[str, tuple[str, str]] = {
    "SignalTokens.generated.swift": (
        "the generated dark tokens", "generated from design-system/tokens.json"),
    "Theme.swift": (
        "black behind the helper monitor", "its dark value; light has its own"),
    "Glass.swift": (
        "the glass's smoke green and black well", "dark values with light partners"),
    "MissionChatPane.swift": (
        "the chat's green and blue", "dark values with light partners"),
    "Markdown.swift": (
        "the agent banner's role tints",
        "drawn on the monitor's dark screen in both looks"),
    "ChatPictureViewer.swift": (
        "black and white round the full-size picture", "dark on purpose"),
    "TerminalPane.swift": ("the terminal's ground", "terminals stay dark"),
    "CyberCursor.swift": ("the terminal's cursor", "terminals stay dark"),
    "CyberComposer.swift": (
        "the rain in the message field", "replaced by the redesign's step 7b"),
    "FleetMapView.swift": ("eight lane colours", "replaced by the redesign's step 3d"),
    "BoardCardView.swift": ("a green wash at 18%", "the text on it reads in both looks"),
    "Cast.swift": ("a hairline and a shadow", "right on both grounds"),
    "WindowScaffold.swift": ("a shadow", "right on both grounds"),
    "CardConversation.swift": ("a shadow", "right on both grounds"),
    "PanelView.swift": ("a veil and a shadow", "right on both grounds"),
    "PairingView.swift": ("white behind the square code", "right on both grounds"),
}

#: Files that fix a part to dark, with the reason.
FIXED_DARK: dict[str, str] = {
    "Theme.swift": "a face stands on a dark square",
    "TerminalPane.swift": "a terminal stays dark",
    "ChatPictureViewer.swift": "the full-size picture stays dark",
}

_TYPED = re.compile(
    r"\bColor\(red:|\bNSColor\(srgbRed:|\bColor\.black\b|\bColor\.white\b"
    r"|(?<![\w])\.white\b|\.black\.opacity\b|\bColor\.green\b")
_STRING = re.compile(r'"(?:\\.|[^"\\])*"')
_FROZEN = re.compile(r"\b(?:Theme|Look)\.[\w.()]*\.cgColor\b")
_FIXED = re.compile(r"\.environment\(\\\.colorScheme,\s*\.dark\)")


def _code(text: str) -> str:
    """String literals blanked and `//` comments cut, line numbers kept."""
    return "\n".join(_STRING.sub('""', line).split("//")[0]
                     for line in text.splitlines())


def _sources() -> dict[str, str]:
    return {p.name: _code(p.read_text(encoding="utf-8"))
            for p in sorted(PANEL.glob("*.swift"))}


def _typed(text: str) -> list[str]:
    return [m.group(0) for m in _TYPED.finditer(text)]


def _renderers(text: str) -> list[str]:
    """Each `ImageRenderer(…)` call, to its matching bracket."""
    calls = []
    for match in re.finditer(r"\bImageRenderer\(", text):
        depth, i = 0, match.end() - 1
        while i < len(text):
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            if depth == 0:
                break
            i += 1
        calls.append(text[match.start():i + 1])
    return calls


def test_the_scan_reads_the_panel():
    assert len(_sources()) > 200


def test_no_colour_is_typed_by_hand_outside_the_list():
    found = [f"{name}: {hits}" for name, text in _sources().items()
             if name not in TYPED and (hits := _typed(text))]
    assert found == [], (
        "use a `Theme` name or `Look`, never a typed colour:\n" + "\n".join(found))


def test_every_listed_typed_colour_says_what_and_why():
    for name, (what, why) in TYPED.items():
        assert what and len(why.split()) >= 3, name


def test_the_typed_scan_catches_each_spelling():
    for bad in ("Color(red: 1, green: 0, blue: 0)", "NSColor(srgbRed: 1,",
                "x.fill(Color.black)", "Color.white", ".foregroundStyle(.white)",
                ".shadow(color: .black.opacity(0.2))", "Color.green.opacity(0.1)"):
        assert _typed(bad), bad
    for fine in (".trimmingCharacters(in: .whitespaces)", "Theme.text",
                 "Color.clear", "x.blackness", _code('Text("Color.black")'),
                 _code("// Color.white")):
        assert not _typed(fine), fine


def _bare_tokens(text: str) -> list[str]:
    """Generated colours read by name; sizes, radii and glass figures sit in
    nested enums (`SignalTokens.Size`), so a lower-case member is a colour."""
    return re.findall(r"\bSignalTokens\.[a-z]\w*", text)


def test_no_dark_only_token_is_read_past_the_theme():
    home = {"Theme.swift", "Glass.swift", "SignalTokens.generated.swift"}
    found = [f"{name}: {hits}" for name, text in _sources().items()
             if name not in home and (hits := _bare_tokens(text))]
    assert found == [], "a raw token stays dark in light; use `Theme`:\n" + "\n".join(found)
    assert _bare_tokens(".background(SignalTokens.raised)")
    assert not _bare_tokens("SignalTokens.Size.control")


def test_no_theme_or_look_colour_is_frozen():
    found = [f"{name}: {m.group(0)}" for name, text in _sources().items()
             for m in _FROZEN.finditer(text)]
    assert found == [], found
    assert _FROZEN.search("layer.backgroundColor = NSColor(Theme.canvas).cgColor")
    assert _FROZEN.search("Look.canvas.dark.color.cgColor")
    assert not _FROZEN.search("CyberLook.cursor.cgColor")


def test_every_image_renderer_names_its_colour_scheme():
    found = [name for name, text in _sources().items()
             for call in _renderers(text) if "colorScheme" not in call]
    assert found == [], f"ImageRenderer draws in light unless told: {found}"
    assert _renderers("let r = ImageRenderer(content: Text(a).font(f(1)))") == [
        "ImageRenderer(content: Text(a).font(f(1)))"]


def test_only_the_listed_files_fix_a_part_to_dark():
    found = {name for name, text in _sources().items() if _FIXED.search(text)}
    assert found <= set(FIXED_DARK), found - set(FIXED_DARK)
    assert _FIXED.search("x.environment(\\.colorScheme, .dark)")
    assert not _FIXED.search("x.environment(\\.colorScheme, scheme)")


def test_the_terminal_the_picture_and_the_face_are_fixed_to_dark():
    for name in FIXED_DARK:
        assert _FIXED.search(_code((PANEL / name).read_text(encoding="utf-8"))), name


#: Theme colour name -> the Signal token its dark value is.
DARK = {
    "canvas": "canvas", "surface": "surface", "raised": "raised", "field": "well",
    "text": "text", "muted": "muted", "subtle": "subtle", "accent": "accent",
    "accentInk": "accentInk", "line": "line", "control": "control",
    "attention": "attention", "danger": "danger", "needsYou": "needsYou",
    "onNeedsYou": "onNeedsYou", "card": "raised",
}


def _declared(theme: str) -> dict[str, str]:
    body = theme[theme.index("enum Theme {"):theme.index("static var nsBg")]
    return dict(re.findall(r"^    static let (\w+) = (SignalTokens\.[^\n]+)$", body, re.M))


def _dark_is(expression: str, token: str) -> bool:
    return bool(re.match(rf"SignalTokens\.{token}\b", expression))


def test_every_dark_value_is_still_its_token():
    declared = _declared((PANEL / "Theme.swift").read_text(encoding="utf-8"))
    for name, token in DARK.items():
        assert name in declared, f"{name} is no longer declared from a token"
        assert _dark_is(declared[name], token), f"{name}: {declared[name]}"
    assert not _dark_is("SignalTokens.mutedSoft.inLight(Look.muted)", "muted")
    assert not _dark_is("Look.text.dark.color", "text")
