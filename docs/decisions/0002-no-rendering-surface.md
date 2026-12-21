# 0002. No rendering surface of our own

- **Status:** standing
- **Decided:** 2026-08-15
- **Source:** `98bfbe33`; `CLAUDE.md` *Project Overview*; `plans/2026-09-05-delete-simulator-era-interfaces.md`

## Decision

Dark Army has no rendering surface of its own: the platform draws what it
can. The menu-bar strip is attributed text and vector icons, and the panel is
ordinary SwiftUI and AppKit with still-photo portraits. There is no pixel-art
window, no simulator and no sprite pipeline for the interface.

## Why

On 2026-08-15 (commit `98bfbe33`) the pixel-art window was replaced by a
native panel. A drawing layer of our own had to be kept alive across
macOS releases and gave nothing a native control did not, while each of the
later simulator-era interfaces was deleted for the same reason
(`plans/2026-09-05-delete-simulator-era-interfaces.md`).

## Alternatives rejected

- Keeping the pixel-art window beside the panel: two surfaces to keep in
  step for one set of facts.
- A web view or canvas for the board: a second renderer with its own input,
  focus and accessibility behaviour.

## Revisit if

A fact Dark Army must show cannot be drawn by the platform's own controls, and
a named surface (not the whole panel) has been measured to need custom
drawing.
