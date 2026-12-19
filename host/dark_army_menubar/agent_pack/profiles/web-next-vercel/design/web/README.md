# Design kit — Dark Army's Signal look

Dark Army seeded this folder because the project had none of its own. **Use it
unless this project defines its own look**; if the project has a design system,
leave this alone (or delete the folder — a resync never rewrites a file that is
already there).

## The rule

- **Content stays Signal.** Cards, lists, tables and text are opaque and dark,
  drawn from the `--signal-*` custom properties.
- **Chrome becomes glass.** Headers, rails, tab switches, composers, sheets and
  popovers use `.glass`, `.glass-bar` and `.glass-capsule`.
- **Tint means "press this".** One `.glass--accent` control per screen: the
  verb. `.glass--needs-you` is only for something that waits on a person.
- **No glass on glass.** Never nest one glass element in another.
- Text on glass uses `--signal-text` / `--signal-muted`, never `--signal-subtle`.
- **Never milky.** Glass over a bright backdrop must stay dark: `.glass` uses a
  dark rgba of the canvas plus `backdrop-filter`, never a white wash; accent
  controls use accent text on dark glass.
- **Labels never wrap mid-word.** Chips and buttons are `white-space: nowrap`;
  a row of chips fits at the narrowest width or falls back to icons. Content
  titles wrap to two lines with tail truncation (`line-clamp: 2`).
- `prefers-reduced-transparency` (and browsers without `backdrop-filter`) get
  the opaque fallback automatically.

## Files

- `signal.css` — the tokens as CSS custom properties plus the glass classes,
  generated from Dark Army's `design-system/tokens.json`. Import it once in the
  global stylesheet; take every colour from `var(--signal-…)`, never raw hex.

```html
<header class="glass-bar"><button class="glass-capsule glass--accent">Save</button></header>
```
