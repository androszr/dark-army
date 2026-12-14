# The canvas page

One file, `taste/<slug>/index.html`, no network, no build step. Open it in a
browser and it draws every piece in a labelled frame. `taste_check.py` holds
the limits; this page is the shape.

## Frame

1. `<!doctype html>`.
2. The **header comment**, before any `<template>`:

```
<!--
Taste: <invented name>
Feels: <one line>
Rules:
1. <at most 130 characters>
2. …
3. …
Swaps: <open-licence faces standing in for the source's fonts>
Avoid: <what would break the look>
-->
```

   `Rules:` holds 3 to 6 numbered lines. Keep a rule only if a capable model
   told "make it look like this" would get it wrong.
3. One `<style>` with `:root` holding 4 to 12 properties, every one named
   `--taste-<role>`; then the board's own few rules for the frames.
4. `<main id="board"></main>`.
5. The pieces, each a `<template>` (below).
6. The viewer script, at most 60 lines, last in the body.

## A piece

```
<template id="<unique id>" data-name="<Kind> · <content>" data-w="<px>" data-h="<px>">
<style> …scoped to this piece… </style>
…markup…
</template>
```

- `data-name` is `Kind · content`. Kinds the checker knows: `Palette`,
  `Fonts`, `Type scale`, `Signature`, `Layout`, `Application`, `Motion`,
  `Source`. Any other kind is an element piece (`Button`, `Input`, `Card`,
  `Nav` …) and shows its states.
- Order: Palette, Fonts, Type scale first. Exactly one Signature (`data-w` at
  most 960), exactly one Application (at most 640), at most one Layout, one
  Motion loop whose style has an `@media (prefers-reduced-motion: reduce)`
  block, and at least one element piece. 6 to 14 pieces in all.
- A piece with a `<button>`, `<a>` or `<input>` styles `:focus-visible`.
- Fonts are `@font-face` with `src: local(…)` only. Nothing loads from the
  network: no `http:`, `https:` or `//` in `src`, `href`, `url(` or `@import`.
- No `<img>`, `<video>` or `<iframe>` anywhere except the `Source` piece.

## The source piece

The source is copied once as `taste/<slug>/source.<ext>` and **git-ignored** by
`taste/<slug>/.gitignore` (`source.*`). When a source file exists, the first
piece is `Source · the reference` and is the only place that names it. A page
with no source file has no Source piece.

## The viewer

A small inline script that, for each `<template>`, builds
`<div class="taste-frame" data-piece-id="<id>">` sized `data-w` by `data-h`,
puts a label with the `data-name` above it and attaches the template's content
to an open shadow root, so each piece's `<style>` stays scoped while the
`:root` properties still inherit. `taste_measure.py shot` finds the frames by
`data-piece-id`.

## Skeleton

Every blank is a `FILL` marker; the checker fails while one remains.

After the `<!doctype html>` and the header comment above:

```
<style>
:root {
  --taste-ground: <!-- FILL: hex -->;
  --taste-ink: <!-- FILL: hex -->;
  --taste-accent: <!-- FILL: hex -->;
  --taste-line: <!-- FILL: hex -->;
}
</style>
<main id="board"></main>
<template id="palette" data-name="Palette · the colours" data-w="560" data-h="160">
<!-- FILL: swatches that use var(--taste-…) -->
</template>
<!-- FILL: Fonts, Type scale, Signature, elements, Motion, Application -->
<script><!-- FILL: the viewer, at most 60 lines --></script>
```

## How a later agent reads it

`:root` and the header first; then Palette, Fonts, Type scale, Signature, the
elements the work needs and the Application piece. Copy the values as they
are, reuse the pieces' CSS, keep every Rule and every Avoid line.
