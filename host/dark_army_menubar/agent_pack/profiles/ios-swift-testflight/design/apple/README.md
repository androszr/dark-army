# Design kit — Dark Army's Signal look

Dark Army seeded this folder because the project had none of its own. **Use it
unless this project defines its own look**; if the project has a design system,
leave this alone (or delete the folder — a resync never rewrites a file that is
already there, and never re-adds one you edited).

## The rule

- **Content stays Signal.** Lists, cards, tiles, text and charts are opaque and
  dark, drawn from the tokens.
- **Chrome becomes glass.** Bars, rails, tab switches, composers, sheets and
  popovers use Liquid Glass (macOS 26 / iOS 26).
- **Tint means "press this".** One accent-tinted control per screen: the verb.
  `needsYou` tint is only for something that waits on a person.
- **No glass on glass.** Put neighbouring glass shapes in one `GlassGroup`.
- Text on glass uses `Theme.text` / `Theme.muted`, never `Theme.subtle`.
- **Never milky.** Plain or light-tinted glass over a bright wallpaper looks
  pale grey-green, not Signal. Every glass surface carries a dark smoke layer
  (`canvas` at 0.55) under its content and the default tint is deep Signal
  green (`rgb(10,46,28)` at 0.55), never untinted. An accent-tinted control
  uses accent text on dark glass, never dark ink on a pale tint.
- **Labels never wrap mid-word.** Capsules and buttons set `.lineLimit(1)` and
  `.fixedSize()` (CSS `white-space: nowrap`). A row of chips must fit at the
  narrowest width or fall back to icon-only or `ViewThatFits`. Content titles
  wrap to two lines with tail truncation (`.lineLimit(2)`).
- Older systems, Reduce Transparency and `signalGlassAllowed = false` (a
  Classic look switch) draw the opaque fallback; every glass call carries it.

## Files

- `SignalTokens.swift` — colours, spacing, radii, type sizes and glass numbers,
  generated from Dark Army's `design-system/tokens.json`.
- `Theme.swift` — semantic names (`Theme.canvas`, `Theme.accent`, `Theme.Text.body.prose()`,
  `Theme.Space.md`).
- `Glass.swift` — `signalGlass(in:)`, `glassPane()`, `glassBar()`, `glassCapsule()`,
  `GlassGroup`, `GlassCapsuleButtonStyle`. One file serves macOS 26 and iOS 26.

Add the three files to the app target (iOS or macOS). No raw hex or system
colours in views: take them from `Theme`.

```swift
GlassGroup {
    HStack { Button("Save") {}.buttonStyle(GlassCapsuleButtonStyle(prominent: true)) }
        .padding(Theme.Space.md)
        .glassBar()
}
.background(Theme.canvas)
```

A project's own look wins: the pack never edits these files after the first
write, so changing them is the project's decision.
