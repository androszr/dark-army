# Signal design system

Signal is the visual system for the Mac panel and iPhone app. Its tracked
source is `design-system/tokens.json`. The ignored proposal in
`assets/proposals/2026-09-25-design-system/` records the visual direction;
the apps never read that proposal at runtime.

`tokens.json` has fixed `name: Signal`, `version: 1`, and exact `colors`,
`spacing`, `radii`, `type`, and `size` maps. Colors are six-digit hex. Dimensions
are whole points from 1 to 80, with phone controls and targets at least 44.
Text roles on their semantic surfaces must keep at least 4.5:1 contrast. The
generator and workshop import enforce these boundaries.

## Roles every surface uses

**Colour.** Each meaning has one token, and a raw system colour is refused
(`host/tests/test_no_raw_system_colours.py` scans `panel/Sources/BobPanel`
and `ios/`, comments stripped, with a reasoned allow-list):

| Meaning | Token (`Theme.…`) | Never |
|---|---|---|
| a person is waiting — dots, rules, counts, the state rule's alert, the widget and Live Activity | `needsYou` `#FF6B5E` (6.9:1 on canvas, floor 5:1), with `onNeedsYou` `#1A0503` ink on its fill (7.0:1) | `Color.red`, `.red` |
| a destructive verb, a failure, a limit nearly spent | `danger` `#FF9898` | `Color.red` |
| a warning, a refusal, a stale reading | `attention` | `.orange` |
| second text tier | `muted` (`dim`) | `.secondary` |
| third text tier | `subtle` `#7F9186` (5.7:1 on canvas; `faint` maps here) | `.tertiary` |

**Edges.** A control at rest — a tab strip, a chip, an input, an outlined
button — is edged in `control`; `line` (`hair`, `rule`) is for dividers and
containers only. A selected chip is edged in `accent`.

**Type.** Six roles, `Theme.Text.<role>.prose(weight)` for sentences and
`.mono(weight)` for identifiers, counts, the prompt and the terminal:

| Role | Mac | Phone |
|---|---|---|
| `micro` | 10 | 11 |
| `meta` | 11 | 13 |
| `body` | 13 | 15 |
| `title` | 15 | 17 |
| `heading` | 20 | 22 |
| `display` | 28 | 28 |

The phone's roles scale with Dynamic Type through `Theme.prose` /
`Theme.mono` (`UIFontMetrics`, no ceiling); those two functions stay the
seam a role calls, so a literal size still compiles. Nothing is drawn at 8
or 9pt except inside a badge or a keycap.

**Buttons.** `AlarmOutline(variant:)` has four variants: `.primary`
(filled accent, `accentInk` words), `.secondary` (accent outline, the
default), `.quiet` (words only, a `raised` fill on hover and while held) and
`.danger` (outline in `danger`). The older `AlarmOutline(color:filled:)`
spelling still works. On the phone every variant is at least
`Size.phoneControl` (48) tall inside the chrome, so the drawn box is the
touch target. On the Mac `.quietHover()` is the one hover fill, used by the
quiet variant, the board tile's small verbs, the detail's nav links
(`‹ Board`, `card ⌗`, `jump ↗`) and tab segments.

```bash
python3 tools/design_system_tokens.py
python3 tools/design_system_tokens.py --check
cd panel && swift build -c release
cd ../ios && xcodebuild -project BobPhone.xcodeproj -scheme BobPhone -sdk iphonesimulator build
```

The generator writes `SignalTokens.generated.swift` in both clients and
`tokens.json`, `tokens.css`, `tokens.js` in `design-system/workshop/`. It also
mirrors the six workshop files into each client's `Resources/workshop` folder.
Edit token values in the canonical JSON only; the generated files are outputs.
The iPhone widget extension compiles the phone's generated Swift file directly
from its app group in the Xcode project. `WidgetTheme` maps those shared colors
to compact WidgetKit roles; it owns no second palette or generated copy.
The Mac app's SwiftPM resources and the iPhone Xcode target bundle those
folders, so Settings → Advanced → *Open Signal workshop* and Menu → Design system work offline
without this checkout. The WebView can navigate only inside its workshop
folder and exposes no native bridge, network reader, or daemon action.

For component anatomy and layout, edit `design-system/workshop/index.html`,
`workshop.css`, or `workshop.js` for the web specimens; edit the corresponding
SwiftUI view and `Theme.swift` component for native behavior. The web
specimens are inspectable examples of Signal's tokens and component rules,
not a renderer reused by native screens. Run the generator to mirror web
files, then build both apps and compare the board, card, inbox, fleet, and
workshop at ordinary and large text sizes. Machine output and terminal grids
keep their monospace face.

The workshop's visible controls edit a preview draft. Import accepts only a
valid Signal version 1 JSON file. Copy export places validated JSON on the
clipboard when WebKit allows it and selects the same text for manual copy
otherwise. To promote an export, replace `design-system/tokens.json` with
that JSON, run the generator, run `--check`, then rebuild and distribute the
native clients. No workshop edit changes a running native client.

## The phone's new look

The iPhone redesign has a second source, `design-system/phone-look.json`
(`name: Look`, `version: 1`). The generator writes it into
`ios/BobPhone/PhoneLook.generated.swift` (`enum Look`) for the phone, and its
colours and fills into the Mac's look (below); nothing for the workshop or the
agent pack, and `--check` covers it. Signal and
`tokens.json` stay as they are while screens move over one step at a time.

It holds `colors` and `fills` in four sets — `dark`, `light`, `darkContrast`,
`lightContrast`, a fill being a colour and a percent — and `sizes`, `radii`
and `type`. The generator refuses, in every set:

- `text`, `muted`, `subtle`, `accent`, `needsYou`, `warning` or `danger` under
  4.5:1 on `canvas`, `card` or `raised`;
- `accent`, `needsYou` or `warning` under 4.5:1 on its own soft fill over
  `card` and `raised`; `accentInk` on `accent` or `needsFillInk` on
  `needsFill` under 4.5:1;
- `text` under 4.5:1 on `glassSmoke`, or on `glassFill` over it, when
  `accent`, `needsFill` or `text` lies behind the glass;
- a `line` under 3:1 on `canvas` or `card` in the two contrast sets;
- a missing or unknown key, a bad hex, a percent outside 1 to 100, `main`,
  `target` or `round` under 44, or type under 13;
- a dark `accent`, `warning` or `danger` that differs from Signal's `accent`,
  `attention` or `danger`.

Four light values are darker than the drawings so they reach 4.5:1: `subtle`,
`accent`, `needsYou` and `warning`.

**The old names in light.** Every colour in the phone's `Theme` (the Signal
palette) answers in light with a colour of the look (`Color.inLight`,
`ios/BobPhone/Theme.swift`):

| Old name (and its aliases) | Light |
|---|---|
| `canvas` (`bg`) | `Look.canvas` |
| `surface` (`bar`), `card` | `Look.card` |
| `raised`, `field` (`well`) | `Look.raised` |
| `text` (`phosphorBright`) | `Look.text` |
| `muted` (`dim`) | `Look.muted` |
| `subtle` (`faint`) | `Look.subtle` |
| `accent` (`phosphor`), `accentInk` | the same names |
| `line` (`hair`, `rule`) | `Look.line` |
| `control` | `Look.subtle` |
| `attention` (`amber`) | `Look.warning` |
| `danger` (`alarm`) | `Look.danger` |
| `needsYou` | `Look.needsYou` |
| `onNeedsYou` | `Look.needsFillInk` |

The dark values are untouched, and the app still draws dark. A new colour
takes a `Look` name, never a typed value
(`host/tests/test_phone_light.py`). The terminal and a full-size picture stay
dark in both looks, and so do the widgets, the Lock Screen card and the small
square faces (`PixelMark`): the state rule lies on a portrait lit for the dark.

**No faint word.** `subtle` is never drawn under full strength; `muted` and an
accent word never under 0.9; an accent word lies on an accent wash of at most
14%. A word that should step back takes the next ink (`text`, `muted`,
`subtle`); a row that steps back takes `lookQuiet`, which fades it in dark and
turns it grey, unfaded, in light; a pressable row or card that is off for a
moment takes `lookPress` for the same reason. Only a picture may fade. A
switched-off control may be fainter. `tools/phone_text_contrast.swift` measures
the light pictures against 4.5:1, with
`tools/phone_text_contrast_exceptions.tsv` as its only exceptions.

## The Mac's new look

The Mac redesign reads two files. `phone-look.json` gives the 15 colours and 6
fills, so the clients cannot drift: they are generated line for line into both.
`design-system/mac-look.json` (`name: MacLook`, `version: 1`) adds only what is
the Mac's: `fills` (`hover`, `selected`, `well`, `track`, `dangerSoft`,
`focus`, each in the four sets), `sizes`, `radii` and `type` (the phone's six
role names at Mac sizes: 22, 17, 15, 13, 12, 11). Both go into
`panel/Sources/BobPanel/MacLook.generated.swift` (`enum Look`); the phone never
gets that file. The parts built on it: `docs/panel-window-contract.md`, *The
new look's shared parts*.

The generator refuses, in every set:

- a missing or unknown key, a bad hex, a percent outside 1 to 100, or a fill
  or colour the phone's file already names;
- type under 11, or `row`, `control` or `small` under 24;
- `text`, `muted`, `accent` or `danger` under 4.5:1 on `hover`, `selected` or
  `well` over `card` and `raised`; `danger` under 4.5:1 on `dangerSoft` over
  both; `focus` under 3:1 against `canvas`, `card` and `raised`.

`subtle` and `needsYou` do not reach 4.5:1 on `hover` and `selected`, so a
hovered or selected row uses `text` and `muted`, and coral words sit on
`needsSoft`.

### The old names in light, on the Mac

Screens that have not moved to `Look` still use `Theme`'s names. Each of them
is its `SignalTokens` value in dark, more contrast included, and the look's own
colour in light (`Color.inLight`, `Theme.swift`). **Dark is untouched.** Every
window is still forced dark, so the light column is not seen yet.

| Old name (and its aliases) | Light |
|---|---|
| `canvas` (`bg`, `nsBg`) | `Look.canvas` |
| `surface` (`bar`) | `Look.card` |
| `card` | `Look.card` (`raised` in dark) |
| `raised`, `field` (`well`) | `Look.raised` |
| `text` (`phosphorBright`), `muted` (`dim`), `subtle` (`faint`) | `Look.text`, `Look.muted`, `Look.subtle` |
| `accent` (`phosphor`), `accentInk` | `Look.accent`, `Look.accentInk` |
| `line` (`hair`, `rule`) | `Look.line` |
| `control` | `Look.subtle` |
| `attention` (`amber`) | `Look.warning` |
| `danger` (`alarm`) | `Look.danger` |
| `needsYou`, `onNeedsYou` | `Look.needsYou`, `Look.needsFillInk` |

The older glass takes `glassSmoke`, `glassFill`, `accentSoft` and
`needsSoft` in light; the chat's green is `Look.accent` and its "your turn"
blue `Look.text`. `Theme.screen`, the helper monitor's ground, stays a dark
screen, and `Theme.page(tint)` is the name under it: the tint in dark,
`Look.text` in light. In light a finished monitor is not faded and its work
line is drawn stronger, so both read (`Markdown.swift`, the same on the
phone). Terminals, the full-size picture and every face on its square stay
dark (`.environment(\.colorScheme, .dark)`).

**A new colour uses `Look`, never a typed value.** `test_mac_light.py` holds
it: no typed colour outside its list, no colour frozen outside a drawing (no
`.cgColor` off `Theme` or `Look`; every `ImageRenderer` names a colour
scheme), and only the listed files fix a part to dark.

**The window's frame** (`panel-window-contract.md`, *The window's frame*) is
built from the Mac's parts: the sidebar is one glass surface, its count badges
and the toolbar's label the only coral, and a `LookBanner` is a solid raised
card under the toolbar, never glass, with its verbs as words.
