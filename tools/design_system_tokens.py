#!/usr/bin/env python3
"""Validate and generate Signal tokens for Swift and the bundled workshop."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "design-system/tokens.json"
OUTPUTS = (
    ROOT / "panel/Sources/BobPanel/SignalTokens.generated.swift",
    ROOT / "ios/BobPhone/SignalTokens.generated.swift",
)
WEB = ROOT / "design-system/workshop"
#: The design kit the agent pack seeds into a new project that has no look of
#: its own (`docs/agent-pack.md`, *The design kit*). The generated halves live
#: in the pack's profile folders so `--check` pins them to `tokens.json`; the
#: hand-written `Theme.swift`, `Glass.swift` and READMEs sit beside them.
PACK = ROOT / "host/dark_army_menubar/agent_pack/profiles"
KIT_SWIFT = PACK / "ios-swift-testflight/design/apple/SignalTokens.swift"
KIT_CSS = PACK / "web-next-vercel/design/web/signal.css"
#: The phone's new look (`docs/design-system.md`, *The phone's new look*): a
#: second source with four colour sets. It reaches the phone app alone; no
#: Mac, workshop or agent-pack output reads it.
PHONE_LOOK = ROOT / "design-system/phone-look.json"
PHONE_LOOK_OUTPUT = ROOT / "ios/BobPhone/PhoneLook.generated.swift"
LOOK_SETS = ("dark", "light", "darkContrast", "lightContrast")
LOOK_CONTRAST_SETS = ("darkContrast", "lightContrast")
LOOK_COLORS = (
    "canvas", "glow", "card", "raised", "bar", "text", "muted", "subtle",
    "accent", "accentInk", "needsYou", "needsFill", "needsFillInk", "warning",
    "danger",
)
LOOK_FILLS = ("line", "glassFill", "glassSmoke", "accentSoft", "needsSoft",
              "warningSoft")
LOOK_NUMBERS = {
    "sizes": ("edge", "gap", "main", "target", "round", "row", "tag"),
    "radii": ("card", "option", "bar", "sheet", "icon"),
    "type": ("headline", "lead", "strong", "body", "detail", "fine"),
}
LOOK_SWIFT_SECTIONS = {"sizes": "Size", "radii": "Radius", "type": "TypeSize"}
#: The dark values that must stay Signal's, so the two looks cannot drift
#: apart while both exist.
LOOK_SHARED = (("accent", "accent"), ("warning", "attention"), ("danger", "danger"))
#: The Mac's own additions to that look (`docs/design-system.md`, *The Mac's
#: new look*): sizes, type and six fills. It names no colour the phone's file
#: already names, so the two clients cannot drift.
MAC_LOOK = ROOT / "design-system/mac-look.json"
MAC_LOOK_OUTPUT = ROOT / "panel/Sources/BobPanel/MacLook.generated.swift"
MAC_LOOK_FILLS = ("hover", "selected", "well", "track", "dangerSoft", "focus")
MAC_LOOK_NUMBERS = {
    "sizes": ("edge", "gap", "row", "control", "small", "large", "toolbar",
              "group", "pill", "toast", "tag", "key"),
    "radii": ("card", "option", "field", "alert", "icon"),
    "type": ("headline", "lead", "strong", "body", "detail", "fine"),
}
COLORS = (
    "canvas", "surface", "raised", "well", "text", "muted", "subtle", "accent",
    "accentInk", "line", "control", "attention", "danger", "needsYou",
    "onNeedsYou",
)
NUMBERS = {
    "spacing": ("xs", "sm", "md", "lg", "xl", "xxl"),
    "radii": ("control", "card"),
    # The six type roles, per platform: micro, meta, body, title, heading,
    # display. `Theme.Text` exposes them; the phone scales them with
    # Dynamic Type through `Theme.prose` / `Theme.mono`.
    "type": (
        "desktopMicro", "desktopMeta", "desktopBody",
        "desktopTitle", "desktopHeading", "desktopDisplay",
        "phoneMicro", "phoneMeta", "phoneBody",
        "phoneTitle", "phoneHeading", "phoneDisplay",
    ),
    "size": ("desktopControl", "phoneControl", "phoneTarget"),
    # Liquid Glass (macOS 26 / iOS 26): tint strengths are percent opacity
    # of the colour laid into the glass (accent for the one verb to press,
    # needsYou for Needs you, black for a well under content); the radii are
    # the glass shapes' corners. `Glass.swift` on each client reads them and
    # falls back to the opaque Signal look on older systems, under Reduce
    # Transparency and when the Classic look switch is on.
    "glass": ("tintAccent", "tintNeedsYou", "tintWell", "cardRadius", "panelRadius", "barRadius"),
}
TEXT_PAIRS = (
    ("text", "canvas"), ("text", "surface"), ("text", "raised"),
    ("muted", "canvas"), ("muted", "surface"), ("muted", "raised"),
    ("subtle", "canvas"), ("subtle", "surface"), ("subtle", "raised"),
    ("accent", "canvas"), ("accent", "raised"),
    ("attention", "surface"), ("attention", "raised"),
    ("danger", "surface"), ("danger", "raised"),
    ("needsYou", "surface"), ("needsYou", "raised"),
    ("accentInk", "accent"), ("onNeedsYou", "needsYou"),
)
#: The one alarm colour is louder than body text: 5:1 on the canvas it most
#: often sits on, so a red dot or word never reads as a smudge.
ALARM_PAIRS = (("needsYou", "canvas"),)
ALARM_FLOOR = 5.0
#: A divider is not text, but it must still read as a line: 2:1 on the two
#: grounds a rule is drawn on, and the only edge an unfilled chip has.
LINE_PAIRS = (("line", "canvas"), ("line", "surface"))
LINE_FLOOR = 2.0


def contrast(a: str, b: str) -> float:
    def luminance(color: str) -> float:
        channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
                  for c in channels]
        return sum(weight * channel for weight, channel in
                   zip((0.2126, 0.7152, 0.0722), linear))
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def validate(value: object) -> dict:
    if not isinstance(value, dict) or set(value) != {"name", "version", "colors", *NUMBERS}:
        raise ValueError("unexpected token sections")
    if value["name"] != "Signal" or value["version"] != 1:
        raise ValueError("unsupported token version")
    colors = value["colors"]
    if not isinstance(colors, dict) or set(colors) != set(COLORS):
        raise ValueError("unexpected colors")
    if any(not isinstance(colors[k], str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", colors[k]) for k in COLORS):
        raise ValueError("colors must be six-digit hex")
    for foreground, background in TEXT_PAIRS:
        if contrast(colors[foreground], colors[background]) < 4.5:
            raise ValueError(f"insufficient contrast: {foreground} on {background}")
    for foreground, background in ALARM_PAIRS:
        if contrast(colors[foreground], colors[background]) < ALARM_FLOOR:
            raise ValueError(f"alarm too quiet: {foreground} on {background}")
    for foreground, background in LINE_PAIRS:
        if contrast(colors[foreground], colors[background]) < LINE_FLOOR:
            raise ValueError(f"divider too faint: {foreground} on {background}")
    for section, names in NUMBERS.items():
        items = value[section]
        if not isinstance(items, dict) or set(items) != set(names):
            raise ValueError(f"unexpected {section} tokens")
        if any(type(items[k]) is not int or not 0 < items[k] <= 80 for k in names):
            raise ValueError(f"invalid {section} size")
    if value["size"]["phoneTarget"] < 44 or value["size"]["phoneControl"] < 44:
        raise ValueError("phone controls need at least 44 points")
    return value


KIT_SWIFT_HEADER = (
    "// Dark Army's Signal tokens, generated from design-system/tokens.json and seeded once\n"
    "// into this project by the agent pack (design/README.md). The project owns this copy:\n"
    "// edit it freely; a resync never rewrites it."
)

GLASS_CSS = """
/* Liquid-glass chrome: content stays Signal, chrome becomes glass. Tint means
   "press this"; never put glass on glass. */
.glass, .glass-bar, .glass-capsule {
  background: var(--signal-surface);
  border: 1px solid var(--signal-line);
  color: var(--signal-text);
  white-space: nowrap;
}
.glass { border-radius: var(--signal-glass-panelRadius); }
.glass-bar { border-radius: var(--signal-glass-barRadius); }
.glass-capsule { border-radius: 999px; background: var(--signal-raised); }
@supports ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
  @media (prefers-reduced-transparency: no-preference) {
    .glass, .glass-bar, .glass-capsule {
      background: rgba(11, 16, 15, 0.55);
      -webkit-backdrop-filter: blur(24px) saturate(1.6);
      backdrop-filter: blur(24px) saturate(1.6);
      border-color: color-mix(in srgb, var(--signal-text) 14%, transparent);
    }
    .glass--accent {
      background:
        linear-gradient(color-mix(in srgb, var(--signal-accent) var(--signal-glass-tintAccent), transparent),
                        color-mix(in srgb, var(--signal-accent) var(--signal-glass-tintAccent), transparent)),
        rgba(11, 16, 15, 0.55);
    }
    .glass--needs-you {
      background:
        linear-gradient(color-mix(in srgb, var(--signal-needsYou) var(--signal-glass-tintNeedsYou), transparent),
                        color-mix(in srgb, var(--signal-needsYou) var(--signal-glass-tintNeedsYou), transparent)),
        rgba(11, 16, 15, 0.55);
    }
  }
}
.glass-capsule, .glass-bar button { white-space: nowrap; }
.glass--accent { color: var(--signal-accent); border-color: var(--signal-accent); }
.glass--needs-you { color: var(--signal-text); border-color: var(--signal-needsYou); }
"""


def kit_css(value: dict) -> str:
    css = ["/* Dark Army's Signal tokens and glass classes, generated from design-system/tokens.json and",
           "   seeded once into this project by the agent pack (design/README.md). The project owns",
           "   this copy: edit it freely; a resync never rewrites it. */", ":root {"]
    css += [f"  --signal-{k}: {value['colors'][k]};" for k in COLORS]
    for section, names in NUMBERS.items():
        for name in names:
            # Tint strengths are percentages, not lengths.
            unit = "%" if name.startswith("tint") else "px"
            css.append(f"  --signal-{section}-{name}: {value[section][name]}{unit};")
    css += ["}"]
    return "\n".join(css) + "\n" + GLASS_CSS


def swift(value: dict, header: str | None = None) -> str:
    lines = [
        header or "// Generated by tools/design_system_tokens.py from design-system/tokens.json. Do not edit.",
        "import SwiftUI", "", "enum SignalTokens {",
    ]
    for name in COLORS:
        code = value["colors"][name].lstrip("#")
        rgb = [int(code[i:i + 2], 16) for i in (0, 2, 4)]
        lines.append(f"    static let {name} = Color(red: {rgb[0]} / 255, green: {rgb[1]} / 255, blue: {rgb[2]} / 255)")
    for section, names in NUMBERS.items():
        lines.append("")
        swift_section = "Typography" if section == "type" else section.capitalize()
        lines.append(f"    enum {swift_section} {{")
        for name in names:
            lines.append(f"        static let {name}: CGFloat = {value[section][name]}")
        lines.append("    }")
    lines += ["}", ""]
    return "\n".join(lines)


def _is_hex(value: object) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"#[0-9A-Fa-f]{6}", value))


def _over(top: str, percent: int, under: str) -> str:
    """The colour `top` at `percent` opacity laid over `under`, as drawn."""
    alpha = percent / 100
    mixed = [round(int(top[i:i + 2], 16) * alpha + int(under[i:i + 2], 16) * (1 - alpha))
             for i in (1, 3, 5)]
    return "#%02X%02X%02X" % tuple(mixed)


def _look_floor(ratio: float, floor: float, what: str) -> None:
    if ratio < floor:
        raise ValueError(f"insufficient contrast: {what} is {ratio:.2f}:1")


def validate_phone_look(value: object) -> dict:
    """Refuse a phone look with a missing or unknown key, a bad value or any
    colour pair too faint to read, in all four sets."""
    if not isinstance(value, dict) or set(value) != {
            "name", "version", "colors", "fills", *LOOK_NUMBERS}:
        raise ValueError("unexpected phone look sections")
    if value["name"] != "Look" or value["version"] != 1:
        raise ValueError("unsupported phone look version")
    colors, fills = value["colors"], value["fills"]
    if not isinstance(colors, dict) or set(colors) != set(LOOK_COLORS):
        raise ValueError("unexpected phone look colors")
    if not isinstance(fills, dict) or set(fills) != set(LOOK_FILLS):
        raise ValueError("unexpected phone look fills")
    for name in LOOK_COLORS:
        sets = colors[name]
        if not isinstance(sets, dict) or set(sets) != set(LOOK_SETS) \
                or not all(_is_hex(sets[k]) for k in LOOK_SETS):
            raise ValueError(f"{name} needs a six-digit hex in each set")
    for name in LOOK_FILLS:
        sets = fills[name]
        if not isinstance(sets, dict) or set(sets) != set(LOOK_SETS):
            raise ValueError(f"{name} needs each set")
        for pair in sets.values():
            if not (isinstance(pair, list) and len(pair) == 2 and _is_hex(pair[0])
                    and type(pair[1]) is int and 1 <= pair[1] <= 100):
                raise ValueError(f"{name} needs a colour and a percent from 1 to 100")
    for mode in LOOK_SETS:
        c = {name: colors[name][mode] for name in LOOK_COLORS}
        f = {name: fills[name][mode] for name in LOOK_FILLS}
        for ink in ("text", "muted", "subtle", "accent", "needsYou", "warning", "danger"):
            for ground in ("canvas", "card", "raised"):
                _look_floor(contrast(c[ink], c[ground]), 4.5, f"{mode} {ink} on {ground}")
        for ink, soft in (("accent", "accentSoft"), ("needsYou", "needsSoft"),
                          ("warning", "warningSoft")):
            for ground in ("card", "raised"):
                _look_floor(contrast(c[ink], _over(*f[soft], c[ground])), 4.5,
                            f"{mode} {ink} on {soft} over {ground}")
        for ink, ground in (("accentInk", "accent"), ("needsFillInk", "needsFill")):
            _look_floor(contrast(c[ink], c[ground]), 4.5, f"{mode} {ink} on {ground}")
        for behind in ("accent", "needsFill", "text"):
            smoked = _over(*f["glassSmoke"], c[behind])
            _look_floor(contrast(c["text"], smoked), 4.5,
                        f"{mode} text on glassSmoke over {behind}")
            _look_floor(contrast(c["text"], _over(*f["glassFill"], smoked)), 4.5,
                        f"{mode} text on glassFill over {behind}")
        if mode in LOOK_CONTRAST_SETS:
            for ground in ("canvas", "card"):
                _look_floor(contrast(_over(*f["line"], c[ground]), c[ground]), 3.0,
                            f"{mode} line on {ground}")
    for section, names in LOOK_NUMBERS.items():
        items = value[section]
        if not isinstance(items, dict) or set(items) != set(names):
            raise ValueError(f"unexpected phone look {section}")
        if any(type(items[k]) is not int or not 0 < items[k] <= 80 for k in names):
            raise ValueError(f"invalid phone look {section}")
    if any(value["sizes"][k] < 44 for k in ("main", "target", "round")):
        raise ValueError("phone controls need at least 44 points")
    if any(size < 13 for size in value["type"].values()):
        raise ValueError("phone type needs at least 13 points")
    signal = json.loads(SOURCE.read_text())["colors"]
    for look, shared in LOOK_SHARED:
        if colors[look]["dark"].upper() != signal[shared].upper():
            raise ValueError(f"dark {look} must equal Signal's {shared}")
    return value


def _look_tokens(value: dict, names: tuple, section: str) -> list[str]:
    """One `static let name = LookColor(…)` per name of `value[section]`."""
    def rgba(code: str, percent: int = 100) -> str:
        tail = "" if percent == 100 else f", {percent}"
        return f"LookRGBA(0x{code.lstrip('#').upper()}{tail})"

    def token(name: str, sets: list[str]) -> list[str]:
        head = f"    static let {name} = LookColor("
        pad = " " * len(head)
        return [f"{head}dark: {sets[0]}, light: {sets[1]},",
                f"{pad}darkContrast: {sets[2]}, lightContrast: {sets[3]})"]

    lines: list[str] = []
    for name in names:
        sets = [value[section][name][k] for k in LOOK_SETS]
        lines += token(name, [rgba(v) if section == "colors" else rgba(*v)
                              for v in sets])
    return lines


def _look_swift(header: str, blocks: list, swatches: tuple, value: dict,
                numbers: dict) -> str:
    lines = [header, "import SwiftUI", "", "enum Look {"]
    for index, block in enumerate(blocks):
        lines += ([""] if index else []) + block
    lines += ["", "    /// Every colour and fill by name, for the New look page.",
              "    static let swatches: [(name: String, color: LookColor)] = ["]
    lines += [f'        ("{name}", {name}),' for name in swatches]
    lines.append("    ]")
    for section, names in numbers.items():
        lines += ["", f"    enum {LOOK_SWIFT_SECTIONS[section]} {{"]
        lines += [f"        static let {name}: CGFloat = {value[section][name]}" for name in names]
        lines.append("    }")
    lines += ["}", ""]
    return "\n".join(lines)


def phone_look_swift(value: dict) -> str:
    return _look_swift(
        "// Generated by tools/design_system_tokens.py from design-system/phone-look.json. Do not edit.",
        [_look_tokens(value, LOOK_COLORS, "colors"),
         _look_tokens(value, LOOK_FILLS, "fills")],
        (*LOOK_COLORS, *LOOK_FILLS), value, LOOK_NUMBERS)


def validate_mac_look(value: object) -> dict:
    """Refuse a Mac look with a missing or unknown key, a bad value, a fill the
    phone's file already names, small type or controls, or a fill that leaves
    words too faint to read over the phone's grounds, in all four sets."""
    if not isinstance(value, dict) or set(value) != {
            "name", "version", "fills", *MAC_LOOK_NUMBERS}:
        raise ValueError("unexpected mac look sections")
    if value["name"] != "MacLook" or value["version"] != 1:
        raise ValueError("unsupported mac look version")
    phone = validate_phone_look(json.loads(PHONE_LOOK.read_text()))
    fills = value["fills"]
    if not isinstance(fills, dict):
        raise ValueError("unexpected mac look fills")
    repeated = set(fills) & (set(phone["fills"]) | set(phone["colors"]))
    if repeated:
        raise ValueError(f"the phone's look already names {sorted(repeated)}")
    if set(fills) != set(MAC_LOOK_FILLS):
        raise ValueError("unexpected mac look fills")
    for name in MAC_LOOK_FILLS:
        sets = fills[name]
        if not isinstance(sets, dict) or set(sets) != set(LOOK_SETS):
            raise ValueError(f"{name} needs each set")
        for pair in sets.values():
            if not (isinstance(pair, list) and len(pair) == 2 and _is_hex(pair[0])
                    and type(pair[1]) is int and 1 <= pair[1] <= 100):
                raise ValueError(f"{name} needs a colour and a percent from 1 to 100")
    for mode in LOOK_SETS:
        c = {name: phone["colors"][name][mode] for name in LOOK_COLORS}
        f = {name: fills[name][mode] for name in MAC_LOOK_FILLS}
        for ground in ("card", "raised"):
            for fill in ("hover", "selected", "well"):
                under = _over(*f[fill], c[ground])
                for ink in ("text", "muted", "accent", "danger"):
                    _look_floor(contrast(c[ink], under), 4.5,
                                f"{mode} {ink} on {fill} over {ground}")
            _look_floor(contrast(c["danger"], _over(*f["dangerSoft"], c[ground])),
                        4.5, f"{mode} danger on dangerSoft over {ground}")
        for ground in ("canvas", "card", "raised"):
            _look_floor(contrast(_over(*f["focus"], c[ground]), c[ground]), 3.0,
                        f"{mode} focus on {ground}")
    for section, names in MAC_LOOK_NUMBERS.items():
        items = value[section]
        if not isinstance(items, dict) or set(items) != set(names):
            raise ValueError(f"unexpected mac look {section}")
        if any(type(items[k]) is not int or not 0 < items[k] <= 80 for k in names):
            raise ValueError(f"invalid mac look {section}")
    if any(value["sizes"][k] < 24 for k in ("row", "control", "small")):
        raise ValueError("Mac controls need at least 24 points")
    if any(size < 11 for size in value["type"].values()):
        raise ValueError("Mac type needs at least 11 points")
    return value


def mac_look_swift(value: dict, phone: dict) -> str:
    """The phone's colours and fills line for line, then the Mac's own."""
    return _look_swift(
        "// Generated by tools/design_system_tokens.py from design-system/phone-look.json\n"
        "// and design-system/mac-look.json. Do not edit.",
        [_look_tokens(phone, LOOK_COLORS, "colors"),
         _look_tokens(phone, LOOK_FILLS, "fills"),
         _look_tokens(value, MAC_LOOK_FILLS, "fills")],
        (*LOOK_COLORS, *LOOK_FILLS, *MAC_LOOK_FILLS), value, MAC_LOOK_NUMBERS)


def mac_look_generated(value: dict | None = None) -> dict[Path, str]:
    value = value or validate_mac_look(json.loads(MAC_LOOK.read_text()))
    phone = validate_phone_look(json.loads(PHONE_LOOK.read_text()))
    return {MAC_LOOK_OUTPUT: mac_look_swift(value, phone)}


def phone_look_generated(value: dict | None = None) -> dict[Path, str]:
    value = value or validate_phone_look(json.loads(PHONE_LOOK.read_text()))
    return {PHONE_LOOK_OUTPUT: phone_look_swift(value)}


def generated(value: dict) -> dict[Path, str]:
    canonical = json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    css = ["/* Generated by tools/design_system_tokens.py. Do not edit. */", ":root {"]
    css += [f"  --signal-{k}: {value['colors'][k]};" for k in COLORS]
    for section, names in NUMBERS.items():
        css += [f"  --signal-{section}-{name}: {value[section][name]}px;" for name in names]
    css += ["}", ""]
    js = "// Generated by tools/design_system_tokens.py. Do not edit.\nwindow.SignalDefaults = " + json.dumps(value, sort_keys=True, separators=(",", ":")) + ";\n"
    files = {
        OUTPUTS[0]: swift(value), OUTPUTS[1]: swift(value),
        KIT_SWIFT: swift(value, KIT_SWIFT_HEADER),
        KIT_CSS: kit_css(value),
        WEB / "tokens.json": canonical,
        WEB / "tokens.css": "\n".join(css),
        WEB / "tokens.js": js,
    }
    for name in ("index.html", "workshop.css", "workshop.js", "tokens.json", "tokens.css", "tokens.js"):
        content = files.get(WEB / name)
        if content is None:
            content = (WEB / name).read_text()
        files[ROOT / "panel/Sources/BobPanel/Resources/workshop" / name] = content
        files[ROOT / "ios/BobPhone/Resources/workshop" / name] = content
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if generated outputs differ")
    args = parser.parse_args()
    source = validate(json.loads(SOURCE.read_text()))
    stale = []
    outputs = generated(source)
    outputs.update(phone_look_generated())
    outputs.update(mac_look_generated())
    for path, content in outputs.items():
        if args.check:
            if not path.exists() or path.read_text() != content:
                stale.append(str(path.relative_to(ROOT)))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
    if stale:
        parser.exit(1, "stale generated tokens: " + ", ".join(stale) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
