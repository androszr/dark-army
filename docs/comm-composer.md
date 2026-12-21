# The chat composer

Long form of the Comm chat composer's keys, menu, completion and picture tiles, and of reading and history in the chat — copy, day dividers, earlier messages (13 Dec 2026); `docs/context-panel.md` points here.

## The composer keeps up with the terminal (13 Dec 2026)

**Keys.** The caret is **asked for, never assumed** (`CommFocus.swift`).
The composer takes it on mount only when a person's gesture opened the chat
(the rail's Lead Agents tile, one of its tabs, the chat / terminal switch,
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
`CommRules.menuLines(mission:)` — Needs me (Lead Agents only), Continue —
a divider and *Clear chat* (danger), which types `/clear` at once on the
Mac — picking it from the menu is the confirmation (18 Dec 2026); the phone
still confirms with `CommRules.clearQuestion`. Agent Terminal-tab chats get it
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

**Files an agent sends are drawn** (19 Dec 2026). The chat folds every tool
call into a steps line it never draws, so a `SendUserFile` call (screenshots,
a report) showed as nothing. `conversation.sent_files` now pushes an `agent`
turn before the call's `tool` turn: its text is the caption (or `📎` and the
files' names), and the turn's `files` key carries the paths, at most
`SENT_FILES_MAX`. `CommChat.Turn` / `Bubble` carry `files` (byte-equal on both
clients). The Mac draws them under the reply (`CommSentFiles.swift`): a picture
as a 240 pt-high thumbnail in a horizontal strip, read off this Mac's disk away
from the main thread, any other file as its name; a press opens it in its own
app, and a file no longer on disk reads as its name, struck out. The phone
draws the caption only: the paths name the Mac's disk, which it cannot read.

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

## Hold to talk from any app (17 Dec 2026)

Hold a key in any app, speak, let go: the words are recognised on this Mac,
typed into the **Chief Agent's chat** (default, `talk_to_chief`) or **Lead
Agents' chat** as if the person had typed them, and its
answer appears in a small bubble under the menu-bar strip, with no window
opening. Plan: `plans/2026-12-17-hold-to-talk-mission-control.md`.

**The target (21 Dec 2026).** Settings ▸ General ▸ *Talk by voice* has a second
switch, **Talk goes to the Chief Agent** (`talk_to_chief`, on by default, read
as `is not False`, set by the panel action `set_talk_to_chief`). On, a hold
reads `fetchChief()` (his tab from `ProjectRailRules.chiefTab`, his row's
`questionList`), opens him once per hold with `chiefOpen()` when he is closed,
and types into his session. While one of his questions is open nothing is
typed (`TERMINAL_QUESTION_REFUSAL`): `CommChat.spokenPick` picks a matching
option through `answer_question` (outcome `picked`), a line matching none of a
single pick-one question's options answers it in the person's own words
(`answerQuestionInOwnWords`, outcome `other`), and an ask voice cannot answer
ends the hold refused in `TalkRules.askingLine(.chief)` with **Open Chief Agent**
(`.panelOpenComm` with object `"chief"`, routed by `PanelView` to
`openChiefFromBanner(surface: "talk")`). Off, everything below is as before.

**The switch and the key.** Settings ▸ General ▸ *Talk by voice*
(`submenu:talk`, after Dictation): the switch `talk_enabled` (off by default)
and the key `talk_shortcut` (`{key_code, modifiers, label}`, default
Control-Option-Space, 49 / 786432). Both are menu-bar preferences set by the
panel actions `set_talk_enabled` / `set_talk_shortcut` (`_set_talk_shortcut`
declines a modifier key, no modifier, a key code outside 0…127 and a label
over 12 characters) and pushed back in the context push's `settings`; a
malformed stored key reads as the default. New keys, never renamed, and not
`dictation_shortcut`, which is the outside dictation app's. The recorder
(`beginRecordingTalkShortcut`) waits for a real key and refuses a bare one
(`TalkShortcut.accepts`). Switching on asks the Mac once for the microphone
and speech recognition (`TalkEngine.requestConsent()`); a refusal shows an
info line and *Open Privacy Settings*. By default macOS binds ⌃Space and
⌃⌥Space to switching input sources (symbolic hotkeys 60 and 61), so the group
reads `com.apple.symbolichotkeys` (`TalkShortcut.clash`) and says so; a combo
another app holds (`eventHotKeyExistsErr`) is said in words too.

**Where it runs.** In the **panel process**: the nested `Dark Army.app`
has its own bundle identity, so the microphone and `SFSpeechRecognizer` live
there (`TalkEngine.swift`). The panel is a child of the menu-bar app, so macOS
attributes the privacy request to the *responsible* process: both usage strings
(`NSMicrophoneUsageDescription`, `NSSpeechRecognitionUsageDescription`) are in
the panel's `Info.plist` **and** in `host/setup.py`'s `OPTIONS["plist"]`. The
panel is spawned by a person's first gesture, so `_warm_panel_for_talk` — a
one-shot `rumps.Timer` in `main()` — spawns it hidden once at launch when the
switch is on; the 30 s pushes stay `respawn=False`. The warm puts the panel's Dock tile up before
the first click; a crashed or quit panel loses the key until the next click on
the strip. The status item's frame rides the
context push as `status_anchor` (`[x, y, w, h]`, read on the AppKit thread
only) into `PanelContext.statusAnchor`.

**On the device, always.** `requiresOnDeviceRecognition = true`, and the hold
is refused (`TalkRefusal.notOnDevice`) when `supportsOnDeviceRecognition` is
false: the Mac never falls back to a remote recogniser, and `TalkEngine.swift`
holds no network call. The phone's pure dictation pieces — `DictationMerge`,
`DictationSession` (pause banking) and `DictationLocale` — are byte-copied into
`DictationRules.swift` (from `// MARK: - Merge` up to `// MARK: - Refusal`;
`test_mac_talk.py` pins the pair, so an edit to the phone's region fails the
Mac's too: mirror it, never re-baseline one side). The phone's *engine* is not
copied, because it falls back to remote recognition.

**The flow** (`TalkController`, driven by `TalkRules`). Press → the engine
listens and the pill shows the live words (a repeated press while listening is
a no-op). Release → `CommRules.line(from:)`; empty is `empty` and nothing is
sent; over the cap is refused in `overCapLine`'s words. Otherwise one
`GET /api/state` (decoded by `prepareFrame`, **never applied**) and
`CommRules.status`: `ready` / `thinking` with the mission row on the snapshot
sends; `off` / `ended` presses `mission_open` **once for this hold** (the
person's own verb, through the same guards as the Open button; a refusal is
shown in the daemon's words and the hold ends), then polls every 2 s up to 60 s
until `TalkRules.readyToSend` (status says ask **and** the row is on the
snapshot, because a freshly spawned Lead Agents has its session id before
its input line exists), else "Lead Agents did not start in time". Before
sending, the journal's `next_seq` is the baseline; `terminal_input` types the
line into the **main** Lead Agents session (never an extra tab); a refusal
(`TERMINAL_PROMPT_REFUSAL`, …) is drawn verbatim and no raw key is ever sent.
Then it polls the journal every 1 s and the row's bucket every 2 s, at most
300 s: the `agent` turns after our `user` turn, once the bucket is no longer
`running`, are the reply; a `waiting` bucket with no reply is "Lead Agents
is asking before it acts" (Open Comm; Dark Army never answers it); the timeout
says "Still working — Open Comm to follow it."

**The bubble.** About 360 pt under the status item
(`TalkRules.pillOrigin`, 6 pt below the bar, clamped to the screen), the first
four lines or 320 characters cut at a word, **Open Comm** (`.panelOpenComm`,
which shows the window and opens Lead Agents' chat; it never toggles) and
×. It fades after `readingSeconds` (6 s plus 1 s per 40 characters, at most
30), paused under the pointer. **Escape** is registered as a global hotkey
**only while the bubble is up**, consumed once, and unregistered on every
dismissal path (×, Open Comm, a new press, the timer, `closeWindows()`): a
leaked registration would swallow Escape machine-wide. Pressing the talk key
again dismisses it. A hover pauses the clock for 30 s at most. The 60 s listening cap ends the hold refused ("Held too long — nothing was sent"), never sent: a lost key-up must not type a minute of audio.

**The SSE-gate exception.** The pill and bubble are panel windows, closed by
`hide()` and the exit path (`TalkController.closeWindows()`), but they do
**not** join `publishSeen()` / `client.visible`: `visible` tells the daemon the
panel is on screen and suppresses banners for every agent. They poll instead,
bounded by the two waits above.

**The event.** `talk_used {outcome: sent | empty | refused, opened: bool}`,
once per hold, `PanelAnalytics.track` through the controller's `track`
closure; never the words, the reply, the locale or the key. Pinned by
`test_mac_talk.py`, `TalkRulesTests`, `TalkShortcutTests` and
`TalkControllerTests`.

## The question dock (21 Dec 2026)

His questions and permissions no longer insert and remove a card between the
messages and the composer (the Mac) or sit inside the scroll's last rows (the
phone): that made the chat jump. One **dock** is always in the layout under the
messages. `CommChat` holds its rules, byte-equal on both clients:
`askDockShows(hasAsk:clearedAt:now:)` (true while an ask waits and for
`askSettle`, 1.5 s, after the last one cleared), `askDockHeight(measured:held:cap:)`
(the height never shrinks within a run of questions) and `askDockMaxFraction`
(0.45 of the chat; the content scrolls inside past it). A new question
cross-fades its words in place, keyed on the question id; the settle window
says `askAnsweredLine`. A reader at the foot stays at the foot when the dock's
height moves (no animation); a reader scrolled up is not moved. The phone
still scrolls to the foot for a new permission, which stays in the scroll, but
not for a question. The Mac counts `comm_ask_dock_shown {surface, kind, chief}`
once per question id. Pinned by `test_chief_voice.py` (`-k dock`) and
`ChiefTalkTests`. What no test sees: whether the motion feels steady.

## Talk in the Chief Agent's chat (21 Dec 2026)

A hold-to-talk microphone (`ChiefTalkButton`, `ChiefTalk.swift`) sits in his
Mac composer, an AppKit mouseDown / mouseUp probe, one `.clickable()`. It owns
one `TalkListening` (on device, no network); live words go to the draft; on
release the three-way `ChiefTalkDecision.after` runs: send through `submit()`,
pick his open single-choice question's option through `answerQuestion`, answer
it in own words (`.other`, below) or keep the words in the field when the ask is
one voice cannot answer. A multi-question or multi-select
ask is never answered by voice. `TalkMic.chatBusy` and the global hold refuse
each other (one microphone); every end path clears it. Event
`comm_mic_used {outcome: sent | picked | other | kept | empty | refused}`, never the
words. The phone's equivalent is in `docs/phone-contract.md`, *Talk to the Chief
Agent*.

## Answer in your own words (21 Dec 2026)

While one single pick-one question is open (`CommChat.answersInOwnWords`: one
question, not multi-select, with options), a line typed in the composer, in the
Chief Agent's chat or Lead Agents', on the Mac (`MissionChatPane.send`) and the
phone (`CommView.send`), posts `answer_question` with `other_text` instead of
`terminal_input`; the placeholder reads `CommChat.ownWordsPlaceholder`. The
echo, the settle and the restore-on-refusal are the typed route's own. A line
with a pasted picture or staged photos keeps the typed route, which the daemon
refuses in words. `terminal_input` never changes meaning: its
`TERMINAL_QUESTION_REFUSAL` stands. The words stay in the chat as the person's
line because `conversation.fold_claude` turns a free-text
`toolUseResult.answers` into a `user` turn (a pick, a multi-select and a
several-question answer draw none). Daemon side and refusals:
`docs/transport-contract.md`, *An answer may be the person's own words*. Event
`question_answered_own_words`, never the words.
