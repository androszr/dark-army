# The chat composer

Long form of the Comm chat composer's keys, menu, completion and picture tiles, and of reading and history in the chat — copy, day dividers, earlier messages (13 Dec 2026); `docs/context-panel.md` points here.

## The composer keeps up with the terminal (13 Dec 2026)

**Keys.** The caret is **asked for, never assumed** (`CommFocus.swift`).
The composer takes it on mount only when a person's gesture opened the chat
(the rail's Mission Control tile, one of its tabs, the chat / terminal switch,
an agent's Terminal tab — each calls `CommFocusGesture.arm()`), the panel is
the key window and no other text field holds a caret; an agent opened by the
arrow keys, a background remount or a hidden panel leave the caret where it
is, and a session that cannot be asked yet takes it when it can, within
`CommFocusRules.retryWindow`. `KeyMonitor`
offers Escape to the focused `CyberNSTextView.onEscape` **before**
`RailLayout.escapeRung`: a completion popover is put away, else a running
turn with an empty field is Stopped (`CommRules.stopKey`) **only if the person
has typed or clicked in the field during this mount** (`CommEngagement`); an
untouched, auto-focused field gives the caret up (blur) and the ladder goes on,
so one Escape still leaves and never cancels a turn. (The send button has no
`.keyboardShortcut(.escape)`: the monitor consumes the key first.) ↑ in an empty field recalls the last message sent in that
chat (`CommRecall`, kept for the panel's run, images expanded to their
paths), ↓ on that same text empties it; both only when nothing else wants
the key (`CyberKey`, `CyberTextFieldMac.onKey`).

**The "…" menu.** Once the chat holds any bubble or echo
(`CommRules.showsChips(messageCount:)`, byte-pinned with the phone) the chip
row is not drawn; a 28 px "…" (hairline, radius 8) left of the pill opens
`CommRules.menuLines(mission:)` — Needs me (Mission Control only), Continue —
a divider and *Clear chat…* (danger), which arms an inline `ArmedVerbStrip`
`[Cancel] [Clear]` before `/clear` is typed. Agent Terminal-tab chats get it
too, without Needs me, which asks about the fleet. An empty chat keeps the
chips. Stop is the send button.

**`/` and `@` completion** (`CommCompletion.swift`). `/` at the start of the
field, or `@` after whitespace, raises a popover over the pill (raised fill,
radius 10, hairline, up to 8 rows, mono 12 name and muted sans 11
description, the selected row mint at 14%, footer "↑↓ choose · ⏎ insert ·
esc"); ↑↓ move, ⏎ / Tab insert, Esc dismisses without stopping. Rows come
from loopback `GET /api/comm/complete` through `DaemonClient.commComplete`
(`docs/context-host.md`); the panel names the session, never a folder.
Event `comm_completion_used {kind}`.

**Picture tiles.** An `[image-N]` token the chat holds a file for draws as a
44 px tile (radius 8, hairline, an × that takes the picture and its token out
of the draft) in a strip above the pill; the send is unchanged
(`CommImageRefs.expand`).

## Reading and history (13 Dec 2026)

**Copy, Mac** (`CommReading.swift`). Hovering an agent run reveals under its
last paragraph `copy · copy markdown · HH:mm` (mono 10 muted; the row's height
is always kept, so it moves nothing). *copy* is the run's plain text
(`CommChat.plainText`), *copy markdown* its raw markdown
(`CommChat.runMarkdown`, the run's replies joined by a blank line); the word
becomes mint "copied" for `CommChat.copiedHold` (1 s). A **run** is the
agent's consecutive replies (`CommChat.endsRun`); the pane holds the hovered
run in `CommHover`, which it never observes. Every rendered code block
(`MarkdownCodeBlock` in the byte-pinned `Markdown.swift`, drawn by every
`MarkdownText`) has a 22 pt header — the fence's language, mono 9 subtle, left;
a copy glyph, right, that becomes mint "copied" — over a well fill, radius 8,
a hairline. `Markdown.Block.lang` carries the fence's info string.
`DecryptButton` on the Mac (`CommReading.swift`) is a plain `Button` so the
pinned file names one button on both sides.

**Copy, phone** (`CommChatView.swift`). A long press on a reply raises a
context menu *Copy*, *Copy markdown*, *Share* (the whole run); a code block's
copy button keeps a 44 pt target (`contentShape` inset −11). Tapping a bubble
shows its `HH:mm` (mono 10 subtle) beneath it for `CommChat.timeHold` (3 s).

**Event** `comm_copy_pressed {surface, what: reply|markdown|code}`
(`panel_analytics.PANEL_EVENTS`). The Mac sends it; **the phone sends nothing**
— its writes are counted at the sealed door and a copy never reaches the Mac,
so `surface` admits `phone` only for the day the phone has a client path.

**Earlier messages load themselves.** Scrolling up to the top draws
`CommChat.shownPerPress` more bubbles through the same place-keeping scroll as
*Show earlier* (`CommLoadsAtTop` on macOS 15 and later, which reports the
scroll offset and fires on the move to the top, never for a chat that starts
there; the phone's lazy stack builds the button only when the reader reaches
it, and only away from the foot). *Show earlier* stays the manual way (macOS
14, anywhere the offset is not reported). The 400-turn tail is unchanged.

**Day dividers.** `CommChat.startsDay` / `dayLabel` (pure, byte-equal on both
clients, `test_comm_chat.py`): a centred mono 10 subtle label between hairlines
above the first bubble of a new calendar day — "Today", "Yesterday", else "Fri
11 Dec" — judged against the nearest earlier bubble that has a time.

## The route (`comm_complete.py`)

Loopback `GET /api/comm/complete?session=&kind=slash|file&q=`: **desk token**
(`_authorised`, not the session token), on neither `LAN_ACTIONS` nor
`REMOTE_ACTIONS`, no sealed twin, nothing on a snapshot. The folder is the
published session row's `cwd` (`BobDaemon.comm_complete`); the request
names no path. Unlike `image_preview.locate`, the cwd need not sit inside an
onboarded project: any folder is listed except the home folder, a folder
holding it or one that is gone, which are refused in words
(`image_preview.project_root`). Only the desk-token holder (the panel) sees
the names. `slash` lists the project's and the person's
`.claude/skills/*/SKILL.md` and `.claude/commands/*.md` (frontmatter name and
description), then Claude Code's built-ins; `file` walks the cwd breadth
first (depth 6, 6,000 entries read in all — a folder's listing is cut at
the cap before it is sorted — never `.git`, `node_modules`, `.venv`, build
or hidden folders or a symlinked folder), fuzzy on path segments. At most 8
rows; an unknown session is 404. Pinned by `test_comm_complete.py`.
