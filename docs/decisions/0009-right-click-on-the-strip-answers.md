# 0009. A right-click on the strip answers

- **Status:** standing
- **Decided:** 2026-12-22
- **Source:** the signed Mac redesign (step 11, "Outside the window"); `docs/menubar-strip-contract.md`; `docs/panel-window-contract.md` *The strip's menu*

## Decision

A click on the menu-bar strip shows or hides the window, as before. A
right-click or a ⌃-click opens a small menu under the strip, drawn by the
panel: what needs you, answered in place, who works, the limits, and the few
rows that lead on. It replaces 0003. The native rows still win while the panel
cannot run.

## Why

A question should be answerable without leaving the app in front. What 0003
guarded still holds: the menu adds no verb, no guard and no wording of its
own. An answer goes through `AskPresses`, *Stop everything…* arms first, and
the rest are presses the window has.

## Alternatives rejected

- A native menu: it cannot show whole answers, a held press or number keys,
  and the shared question card exists only in the panel.
- The menu on the left click: opening the window is the everyday press.
- A text field in the menu: "Something else…" opens the question in the
  window, which has one.

## Revisit if

Nobody opens the menu (`strip_menu_opened` in `analytics/events.md`), or a
supported macOS release no longer sends the right click to the status item.
