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
    for path, content in generated(source).items():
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
