# Menu-bar strip contract

This is the full statement of how the menu-bar status item is composed,
drawn, typeset, measured and collapsed, and of the limit that ends it.
`CLAUDE.md` restates the invariants and names the tests; the argument and the
detail live here.

## The strip is an animated multi-face line, not an icon

`dark_army_menubar/` is the macOS status bar app (rumps). The status item
is an **animated multi-face strip**, not a single icon: `_compose_strip()` lays
out one animated face per live category (work / attn) with a count, never more
than one face each (`MAX_FACES` is 1), rendered into the button's attributed
title by `_render_strip()` and ticked by `_animate_icon()` at `ICON_TICK`
while something animates, `ICON_TICK_REST` otherwise.
Sleeping sessions are omitted; an empty pond shows a resting idle face.

**The faces are drawn, not baked.** Every face is the Crisp Cipher figure —
a peaked hood with shoulders and a laptop — drawn as vector by
`strip_art.cipher_image` through an `NSImage` drawing handler, so AppKit
redraws it at the screen's own scale and it is sharp on 1x and Retina alike
(the pixel-art PNGs it replaced were resampled to ~1.1 device pixels per art
pixel). The figure is one silhouette **in the bar's own ink** (white on a
dark bar, black on a light one, from the *status button's*
`effectiveAppearance`), with the face opening and the laptop screen cut out so
the bar shows through; only the terminal lines (green), the waiting screen
and its dot (red) carry colour. A frame is a **name**
(`strip_art.frame_name`, e.g. `cipher-work-7-dark`), and every name carries
the appearance, because attachments are never tinted. A named agent's key
(`cast:<nick>:<category>`) draws its category's pose: the figure is the cast's
one character.

**Only the working category animates.** Motion on the strip means one thing —
somebody is running — so a resting face and a waiting face are states rather
than activity and each hold **one** pose, named per category by
`STILL_FRAMES` and applied by `_held` at every return of `_frames_for`. The
working cycle is 24 frames at `ICON_TICK`: three 2.0s loops in which the
three terminal lines type in turn, hold, dim and clear, with one blink in the
third loop's hold (every 6s). Stepped motion is the right cadence for typing.
Waiting lights the screen red with a dot over the shoulder; idle shuts the
eyes and adds a faint z; offline is the hood's faint outline, struck through.

This is what makes `_render_strip`'s signature skip bite: the frame names are
part of `sig`, so on a Mac with nothing working the composed signature stops
changing and the status item is never told to repaint. `_anim_i` keeps
advancing; the collapse ladder is untouched, since none of its inputs contain
a frame name.

**The clock rests when nothing moves.** The strip owns its `rumps.Timer`
(`_strip_timer`, started in `main()`), and every exit of `_animate_icon`
re-arms it after the render: `ICON_TICK` (0.25s, four frames a second since
7 Dec 2026, when the CPU ledger put the strip at ~12% of the main thread's busy
time and its repaints in WindowServer; 0.4s was tried and read as a stutter) while `_strip_animating()` says a live category is absent
from `STILL_FRAMES`, `ICON_TICK_REST` (1s) otherwise, offline included. A slow
tick, not a stopped one: the faces, the usage limits, the
bar's appearance and a dead daemon thread land without a wake. A count change
does wake it — `on_activity_change` hops `callAfter(self._strip_wake)` to the
main thread, which draws at once and speeds the clock back up.
`_strip_clock_set` always re-arms by `stop()` then `start()`: rumps drops an
`interval` set on a live timer inside its first interval, and `start()` fires
on the next run-loop pass.

## The numbers are typeset, not just printed

Counts are 12pt Medium **monospaced-digit** (`COUNT_PT`); there is **no
separator glyph** — every group opens with a face. Gaps are kerning
(`GAP_FROG` 5pt, `GAP_GROUP` 12pt, `GAP_USAGE` 14pt before the usage ring,
`GAP_RING_FIGURE` 4pt to its number, `GAP_ACCOUNT_RING` 10pt before the second) on
each run's *last character only*. **Subagents are added into the working
count** — "2 working, 1 subagent" reads `3`; the old dim superscript `+1`
footnote was hardly visible, and `_render_strip` still draws a suffix
(`SUFFIX_PT`/`SUFFIX_RISE`) only if a group ever carries one; the attention count is the strip's only
coloured number — systemRed, Semibold, drawn only when non-zero beside a
face whose screen is lit red. It is the one need-you number
(`on_needs_you_change`; `docs/session-state-contract.md`, *The need-you
number*): checks by hand, decisions and paused projects count too, and the
waiting bucket of `on_activity_change` is not read. Where it differs from
the waiting agents the face is the aggregate one.

**Counts stay real text** in `labelColor`. Only the faces and the usage ring
are images, and everything in an image resolves its own ink (`_strip_inks`).

**The board's to-do count is not on the strip.** It was a number nobody could
read without the tooltip; the panel's board shows it. The menu-bar app no
longer handles `on_board_change` (the daemon's observer call is optional).

**Kerning after an attachment is discarded by AppKit** — a gap after an icon
must be a real spacer character (`_render_strip`).

## The collapse ladder

`STRIP_LADDER`, `STRIP_BUDGET_PT` = 310pt. `_animate_icon` renders a rung,
measures what `_render_strip` returns, and steps down until it fits — the
`suffix` rung (now a no-op: there is no footnote), then the rings, then the
working number; the floor is the two live faces and the red number. The search
runs when the numbers change (`_strip_key` / `_strip_level`). A ring and its
figure go together. The full reading (two faces with counts, one ring) measures
under 140pt.

The rungs are named `StripRung` fields (`suffix`, `usage`, `account_ring`,
`work_count`), not positional booleans: everything → − the footnote → − **the
second Claude account's ring** → − the usage ring → − the working number (the
floor). The second account's ring goes before Main's because Main is the
account Dark Army launches on by default; with both rings the full reading
measures under 185pt. The strip
measures itself and steps down because macOS never says when neighbours crowd
it.

## There is no dropdown

The item owns no native menu. **A click shows or hides the window; a right- or
⌃-click opens the strip's menu**, which the panel draws under the item
(`_popup_menu` → `strip_menu` on its stdin; `docs/panel-window-contract.md`,
*The strip's menu*; decision 0009). VoiceOver's press is the click, so the
button carries the menu as a custom action, *Show what needs you*. `self.menu` is
empty. Preferences live in the panel's settings window (⌘,) over the
stdin/stdout channel (`PANEL_ACTIONS`, `_push_panel_context`);
**while the window cannot open, either button opens native rows**: why in two
disabled rows (`MENU_REASONS`), then Open the Log ⌘L, Restart ⌘R, Quit ⌘Q, a
line, and the kill switch, which arms first. `_menu_reason` says `gave_up`,
`not_built` or `no_daemon` (once the daemon has run); `would_not_start` comes
only from a try, and every click tries again. The rows go when the reason does
and never change under an open menu. There is no alert box. `_health_check` restarts the app through
`_on_restart` when the daemon thread dies, at most `MAX_AUTO_RESTARTS` (3) per
hour across processes (`self_restart.py`, `restart-watch.json`), and once that
cap is spent it stays down with the offline mark and says so once through the
inert `post_notice`.
Preferences are
plain state on the app (`self._settings`), persisted to
`~/.dark-army/preferences.json` with read-modify-write. Hooks auto-update
on startup when the installed version is outdated.

## The usage ring ends the strip

**Rate-limit windows** are on both surfaces, from one reading.
`_refresh_limits` (a 30s timer) computes `limits.snapshot()` **off the main
thread** over the statusline metrics in the agents snapshot; polled, not
pushed. The strip ends with the **usage ring** and its figure
(`_usage_ring_image`, `strip_art.ring_image`): the tightest limit of Main's
Claude, Codex and Grok windows. `menu_format.strip_reading` picks it by the
window's own rule (`UsageDialRules.busiest(_:room: 1)`: outer and inner windows
only, the highest live figure, ties keep their order), and
`host/tests/fixtures/strip_reading_cases.json` holds both to one table. The arc
starts at twelve o'clock and runs clockwise; any non-zero reading draws at
least `RING_MIN_DEGREES`. A dot stands where the clock does in that window, in
**twelfths**, so a quiet strip does not repaint for it; no reset time, no dot.
With no live figure the ring is dashed and says "–"; with no window reported
there is none.
**Colour**: `MacLook`'s accent to `menu_format.USAGE_WARN_PERCENT` (75%),
amber to `USAGE_CRIT_PERCENT` (90%), red above, the window's own tiers. The
figure is real text in `labelColor`, without a percent sign, so nothing is
colour-alone. `sig`, `_strip_key` and the ring cache carry the window, the
figure, the tier and the twelfth.

**Every other limit is spoken.** `menu_format.strip_words` spells the strip in
words — "1 needs you · Grok 7 days 70% · 3 working · Claude 7% · Codex 25%" —
who waits first, then the ring's window by name, and a reading is not said
twice. `_render_strip` sets them on the button's tooltip and accessibility
label, **only when the sentence changes** (`_strip_words`). The counts are in
the words because an accessibility label replaces the title VoiceOver would
read, and they are the counts themselves, not what a crowded strip still
draws; offline says only "Dark Army is offline".

**Two Claude accounts, two rings.** With launch accounts switched on
(`docs/launch-accounts.md`) and another account's reading in hand, a second
Claude ring with its own figure and dot follows Main's, and only while Main's
Claude has a reading too. Only the **first**
registered account with a five-hour reading gets a ring; a third is spoken
only. The limits worker computes it (`_account_ring_facts`) from
`limits.other_account_bars` over `launch_account_readings()`, the same bars
`/api/usage` appends, and `_strip_key` and `sig` both carry it, or a new
reading would never draw. The words then speak Claude once per account, Main
first — `Claude you@example.com 40% · Claude work@example.org 61%` — the
email where one was read, else the account's name. **The email comes from
each account's own `.claude.json`** (`oauthAccount.emailAddress`,
`limits.account_email_for`, mtime-cached, read on the worker only) and
**never leaves the Mac**: it reaches this tooltip and the panel's stdin
context push (`account_emails`), never `/api/usage`, a snapshot, a door or a
log line. One account, or the switch off: the strip and its words are
exactly as before.

`menu_format.py` formats the strip's usage ring and its words and nothing
else: `strip_reading`, `limit_percent`, `usage_text`, `usage_tier`,
`grok_usage_text`, `codex_usage_text`, `strip_words`. The panel formats its own rows in Swift.

## The art the strip draws

The strip's art is code: `host/dark_army_menubar/strip_art.py`, the figure's
outlines as path commands on a 14 x 18 grid and the ring, pinned by
`host/tests/test_strip_art.py` as numbers and as sampled pixels. The pixel-art
PNG frames under `host/dark_army_menubar/icons` (baked by
`tools/menubar_cast_icons.py` from `assets/cast`) are no longer drawn on the
strip; `_strip_faces` still reads the cast's file names to decide whether a
category holds one named agent.

The panel's and phone's 512x512 stills under `assets/portraits` are a separate
tree, written and mirrored only by `tools/portrait_ingest.py`; never in
`host/setup.py`'s resource list.
