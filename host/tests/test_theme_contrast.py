"""Signal's semantic text and action pairs remain legible on their surfaces."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COLORS = json.loads((ROOT / "design-system/tokens.json").read_text())["colors"]
PAIRS = (
    ("text", "canvas"), ("text", "surface"), ("text", "raised"),
    ("muted", "canvas"), ("muted", "surface"), ("muted", "raised"),
    ("subtle", "canvas"), ("subtle", "surface"), ("subtle", "raised"),
    ("accent", "canvas"), ("accent", "raised"),
    ("attention", "surface"), ("attention", "raised"),
    ("danger", "surface"), ("danger", "raised"),
    ("needsYou", "surface"), ("needsYou", "raised"),
    ("accentInk", "accent"), ("onNeedsYou", "needsYou"),
)


def luminance(hex_color: str) -> float:
    channels = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
              for c in channels]
    return sum(weight * channel for weight, channel in
               zip((0.2126, 0.7152, 0.0722), linear))


def contrast(foreground: str, background: str) -> float:
    a, b = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (a + 0.05) / (b + 0.05)


@pytest.mark.parametrize("foreground,background", PAIRS)
def test_semantic_text_pair_clears_wcag_normal_text(foreground: str, background: str):
    ratio = contrast(COLORS[foreground], COLORS[background])
    assert ratio >= 4.5, f"{foreground} on {background} is {ratio:.2f}:1"


def test_contrast_check_detects_a_bad_edit():
    assert contrast("#6B8573", COLORS["surface"]) < 4.5


def test_native_aliases_keep_danger_and_attention_distinct():
    for side in ("panel/Sources/BobPanel", "ios/BobPhone"):
        theme = (ROOT / side / "Theme.swift").read_text()
        assert "static let alarm = danger" in theme
        assert "static let amber = attention" in theme
        assert "static let phosphorBright = text" in theme


def test_the_alarm_colour_is_loud_and_distinct_from_danger():
    """F1 (UI audit, 6 Dec 2026): one red means "needs you" — at least 5:1
    on the canvas, with its own dark ink — and it is not `danger`, which
    stays the colour of a destructive verb."""
    assert contrast(COLORS["needsYou"], COLORS["canvas"]) >= 5.0
    assert contrast(COLORS["onNeedsYou"], COLORS["needsYou"]) >= 4.5
    assert COLORS["needsYou"] != COLORS["danger"]
    for side in ("panel/Sources/BobPanel", "ios/BobPhone"):
        theme = (ROOT / side / "Theme.swift").read_text()
        assert "static let needsYou = SignalTokens.needsYou" in theme
        assert "static let onNeedsYou = SignalTokens.onNeedsYou" in theme


def test_the_third_text_tier_is_subtle_not_muted():
    """F2: `faint` is its own quieter tier (`subtle`, 4.5:1 on canvas),
    while `dim` stays `muted`."""
    assert contrast(COLORS["subtle"], COLORS["canvas"]) >= 4.5
    assert COLORS["subtle"] != COLORS["muted"]
    for side in ("panel/Sources/BobPanel", "ios/BobPhone"):
        theme = (ROOT / side / "Theme.swift").read_text()
        assert "static let faint = subtle" in theme
        assert "static let dim = muted" in theme


#: Mac old colour name -> the look's colour it is in light. `docs/design-system.md`,
#: *The Mac's new look*, is the same table.
MAC_LIGHT = {
    "canvas": "canvas", "surface": "card", "card": "card", "raised": "raised",
    "field": "raised", "text": "text", "muted": "muted", "subtle": "subtle",
    "accent": "accent", "accentInk": "accentInk", "line": "line",
    "control": "subtle", "attention": "warning", "danger": "danger",
    "needsYou": "needsYou", "onNeedsYou": "needsFillInk",
}
MAC_TEXT = ("text", "muted", "subtle", "accent", "control", "attention",
            "danger", "needsYou")
LOOK = json.loads((ROOT / "design-system/phone-look.json").read_text())["colors"]


def _mac_light_in_theme() -> dict[str, str]:
    import re
    theme = (ROOT / "panel/Sources/BobPanel/Theme.swift").read_text()
    return dict(re.findall(
        r"^    static let (\w+) = SignalTokens\.[^\n]*\.inLight\(Look\.(\w+)\)$",
        theme, re.M))


def test_the_macs_light_table_is_the_one_drawn():
    assert _mac_light_in_theme() == MAC_LIGHT


@pytest.mark.parametrize("name", MAC_TEXT)
@pytest.mark.parametrize("ground", ("canvas", "card", "raised"))
def test_every_mac_text_colour_reads_in_light(name: str, ground: str):
    ratio = contrast(LOOK[MAC_LIGHT[name]]["light"], LOOK[ground]["light"])
    assert ratio >= 4.5, f"{name} on {ground} is {ratio:.2f}:1"


def test_the_macs_filled_inks_read_in_light():
    assert contrast(LOOK["accentInk"]["light"], LOOK["accent"]["light"]) >= 4.5
    assert contrast(LOOK["needsFillInk"]["light"], LOOK["needsYou"]["light"]) >= 4.5


@pytest.mark.parametrize("background", ("canvas", "surface"))
def test_a_divider_reads_as_a_line(background: str):
    """A rule, and an unfilled chip's only edge, holds 2:1 on the grounds it
    is drawn on; the generator refuses a fainter `line` (review, 25 Sep
    2026)."""
    ratio = contrast(COLORS["line"], COLORS[background])
    assert ratio >= 2.0, f"line on {background} is {ratio:.2f}:1"


def _over(fg: str, bg: str, alpha: float) -> str:
    f = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join("%02X" % round(alpha * x + (1 - alpha) * y)
                         for x, y in zip(f, b))


@pytest.mark.parametrize("side", ("panel/Sources/BobPanel", "ios/BobPhone"))
def test_a_held_button_fades_but_keeps_readable_words(side: str):
    """A disabled `AlarmOutline` must look held — its words at `heldInk`, a
    filled one's fill at `heldEdge` — and still be read (3:1) on every
    ground (review, 25 Sep 2026)."""
    theme = (ROOT / side / "Theme.swift").read_text()
    style = theme.split("struct AlarmOutline: ButtonStyle {")[1]
    assert "static let heldInk: Double = 0.65" in style
    assert ".foregroundStyle(isEnabled ? ink : ink.opacity(AlarmOutline.heldInk))" in style
    assert "? (isEnabled ? color : color.opacity(AlarmOutline.heldEdge))" in style
    for word in ("accent", "danger"):
        for ground in ("canvas", "surface", "raised"):
            held = _over(COLORS[word], COLORS[ground], 0.65)
            ratio = contrast(held, COLORS[ground])
            assert ratio >= 3.0, f"held {word} on {ground} is {ratio:.2f}:1"


def test_the_macs_irreversible_buttons_are_red():
    """`AlarmOutline`'s default is the accent, so a button that deletes
    for good names `Theme.danger` itself (review, 25 Sep 2026)."""
    panel = ROOT / "panel/Sources/BobPanel"
    board = (panel / "BoardView.swift").read_text()
    # UI audit B6: the first press is the heading's `⋯` ▸ Clear done…, a
    # menu item, which carries no style; both confirms stay red.
    assert 'Button("Clear done in every project…")' in board
    assert 'Menu("Clear done in one project")' in board
    for words in ('Button(scope.confirmWord)',
                  'Button(scope.finalWord)'):
        after = board.split(words)[1]
        style = after[after.index(".buttonStyle("):].split("\n")[0]
        assert "AlarmOutline(color: Theme.danger)" in style, words
    drafts = (panel / "DraftsSheet.swift").read_text()
    # UI audit B2: the arming buttons stay red, and the inline pair's
    # confirming verb wears the danger variant.
    for words in ('Text("Clear all")', 'Text("Delete")'):
        after = drafts.split(words)[1]
        style = after[after.index(".buttonStyle("):].split("\n")[0]
        assert "AlarmOutline(color: Theme.danger)" in style, words
    pair = drafts.split("private func confirmPair(", 1)[1]
    after = pair.split("Button(verb, action: act)")[1]
    style = after[after.index(".buttonStyle("):].split("\n")[0]
    assert "AlarmOutline(variant: .danger" in style
    for gone in ('"Sure?"', 'drafts?"'):
        assert gone not in drafts, gone


@pytest.mark.parametrize("side", ("panel/Sources/BobPanel", "ios/BobPhone"))
def test_no_theme_colour_is_typed_by_hand(side: str):
    """Every Theme colour comes from the generated tokens, the AppKit/UIKit
    bridges included, so a changed `tokens.json` cannot leave the window
    edge or the scanner ground behind (review, 25 Sep 2026)."""
    import re
    theme = (ROOT / side / "Theme.swift").read_text()
    typed = re.findall(r"(?:NS|UI)?Color\((?:srgbRed|red):", theme)
    assert typed == [], typed


def test_increase_contrast_strengthens_lines_and_muted_text_on_the_phone():
    """B7 (phone part): under Increase Contrast `line → control` and
    `muted → text`, through one dynamic colour, so every `hair`, `rule` and
    `dim` follows; the token values themselves never move."""
    theme = (ROOT / "ios/BobPhone/Theme.swift").read_text()
    # Spelled as on the Mac, so `test_no_raw_system_colours` finds each
    # role's `static let <role> = SignalTokens.<role>` on both clients.
    assert ("static let muted = SignalTokens.muted.increasedContrast("
            "SignalTokens.text)") in theme
    assert ("static let line = SignalTokens.line.increasedContrast("
            "SignalTokens.control)") in theme
    assert "traits.accessibilityContrast == .high ? high : normal" in theme
    for alias in ("static let dim = muted", "static let hair = line",
                  "static let rule = line"):
        assert alias in theme, alias
    # The swap is a real strengthening on the canvas, not a sideways move.
    assert contrast(COLORS["control"], COLORS["canvas"]) > contrast(
        COLORS["line"], COLORS["canvas"])
    assert contrast(COLORS["text"], COLORS["canvas"]) > contrast(
        COLORS["muted"], COLORS["canvas"])


#: old name -> (its Signal token, its light partner). `docs/design-system.md`.
LIGHT_PARTNERS = {
    "canvas": ("canvas", "canvas"), "surface": ("surface", "card"),
    "raised": ("raised", "raised"), "field": ("well", "raised"),
    "text": ("text", "text"), "muted": ("muted", "muted"),
    "subtle": ("subtle", "subtle"), "accent": ("accent", "accent"),
    "accentInk": ("accentInk", "accentInk"), "line": ("line", "line"),
    "control": ("control", "subtle"), "attention": ("attention", "warning"),
    "danger": ("danger", "danger"), "needsYou": ("needsYou", "needsYou"),
    "onNeedsYou": ("onNeedsYou", "needsFillInk"), "card": ("raised", "card"),
}


@pytest.mark.parametrize("name", sorted(LIGHT_PARTNERS))
def test_every_old_phone_name_has_its_light_partner(name: str):
    theme = (ROOT / "ios/BobPhone/Theme.swift").read_text()
    token, look = LIGHT_PARTNERS[name]
    line = next(row for row in theme.splitlines()
                if row.startswith(f"    static let {name} = "))
    assert line.startswith(f"    static let {name} = SignalTokens.{token}"), line
    assert line.endswith(f".inLight(Look.{look})"), line


@pytest.mark.parametrize("ground", ("canvas", "card", "raised"))
@pytest.mark.parametrize("name", ("text", "muted", "subtle", "accent", "attention",
                                  "danger", "needsYou"))
@pytest.mark.parametrize("light", ("light", "lightContrast"))
def test_every_light_text_role_reads(name: str, ground: str, light: str):
    ratio = contrast(LOOK[LIGHT_PARTNERS[name][1]][light], LOOK[ground][light])
    assert ratio >= 4.5, f"{name} on {ground} is {ratio:.2f}:1"


@pytest.mark.parametrize("light", ("light", "lightContrast"))
def test_the_light_fills_carry_their_ink(light: str):
    assert contrast(LOOK["needsFillInk"][light], LOOK["needsYou"][light]) >= 4.5
    assert contrast(LOOK["accentInk"][light], LOOK["accent"][light]) >= 4.5
