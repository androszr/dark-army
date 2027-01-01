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

**Clear chat.** The Mac's `···` on the chat's top line (`ChatStatusLine`) holds *Clear chat…*, which
asks (`CommRules.clearQuestion`) and then types `/clear`. The phone's is
behind the plus of its message field (`docs/phone-contract.md`, *The Comm tab
talks to Lead Agents*). Stop is the send button. In the main Lead's chat the
same `···` holds *End Lead Agents…* while there is something to end, and asks
once (`LeadEnding`).

**`/` and `@` completion** (`CommCompletion.swift`). `/` at the start of the
field, or `@` after whitespace, raises a list over the field (up to 8 rows
under a heading per kind, its keys at the foot; a word nothing matches is said); ↑↓ move, ⏎ / Tab insert, Esc dismisses without stopping. In the Chief
Agent's chat his phrases head the `/` list and are sent, not inserted
(*The Chief Agent's quick commands*). Rows come
from loopback `GET /api/comm/complete` through `DaemonClient.commComplete`
(`docs/context-host.md`); the panel names the session, never a folder.
Event `comm_completion_used {kind}`.

**Picture tiles.** An `[image-N]` token the chat holds a file for draws as a
tile (an × that takes the picture and its token out
of the draft) in a strip above the words; the send is unchanged
(`CommImageRefs.expand`), which puts a space between the path and any
neighbour that is not white space; the space counts against the length limit.

**A sent picture is drawn as a picture** (22 Dec 2026). `SentPictures.split`,
one rule byte-pinned between `panel/Sources/BobPanel/SentPictures.swift` and
`ios/BobPhone/SentPictures.swift` from `enum SentPictures {` down
(`test_sent_pictures.py` runs both), finds each picture the person's own
message names inside `.dark-army/attachments/` (or the older
`.bob-companion/attachments/`), at most twelve, and takes its path out of the
words with whatever held only it (quotes, backticks, brackets, an emptied
`(attached: …)`, the daemon's *Look at the attached file* when nothing else is
left). The name ends at the first picture extension, so a path glued to the
next word is still found; a word stuck in front stays. It runs on the person's
messages only, never a fold or a card line, and everything that compares or
sends (echo matching, `chipLabel`, folds, recall, *Messages not sent*) keeps the original
text; copying a selection gives the words shown.

On the Mac the pictures sit above the words (`CommSentFiles`), with no bubble
when there are none. Each has a slot 240 pt tall from the first frame, the
same loading, drawn and gone, fitted inside 240 by 360 pt and never enlarged.
A path out of the words is opened only where its real file lies inside the
attachments folder and is no link; else, and when it is gone, the slot reads
*This picture is no longer on the Mac*. A press opens it large over the whole
panel (`ChatPictureViewer`): fitted, a press on it for full size, *Open in
Preview*, a close button; Escape or a press beside it closes it and that
Escape reaches nothing else, the arrows walk the same message's pictures, and
hiding the panel closes it. Pictures an agent sent open the same way. Events
`comm_picture_opened` and `phone_comm_picture_opened`.

## One message field (27 Dec 2026)

Every chat on the Mac, the Chief Agent's, a lead's and any agent's Chat tab,
draws the same `MessageField` (`MessageField.swift`), and nothing else in a
chat takes words. What it offers, says and leaves out is `MessageFieldDesk`
(`MessageFieldDesk.swift`, Foundation only, `MessageFieldDeskTests`).

- **Where a message goes** is `MessageRoute.of(...)`: `terminal` (typed into
  the terminal Dark Army holds), `reply` (the channel, `sendReply`), `later`
  (the channel takes words only once the agent has stopped, or only after its
  question: the words are kept and Send waits, saying why) or `none` (the
  field cannot be written, says why and keeps its words; *Jump to terminal*
  stands beside it where there is one). `opening` holds one message for a
  conversation that is not up (*Messages not sent*). Stop is only ever on
  `terminal`.
- **It grows by whole lines** (`FieldLines.swift`, the phone's file byte for
  byte): 12 in the column, 14 elsewhere, fewer in a short pane, never half a
  line. From the second line the words take the full width and the buttons go
  under them. ⤢ or ⌥⌘E makes it six tenths of the pane and small again;
  Escape makes it small first, and a question ends it. One text view lives
  through all of it, so the words, the caret and the undo history stay.
- **The briefcase** (`BriefcaseMenu`) attaches a file (⇧⌘A) or a picture,
  pastes a screenshot and lists up to five drafts left in other chats
  (`CommDrafts.others(than:)`); picking one opens the chat it was written in
  and moves nothing.
- **The two keys** are rows of `WindowCommands`, on only while a message
  field has the caret (`MessageFieldFocus`), no sheet is up and no terminal
  holds the keyboard.
- **The microphone's last second**: let go, the field and Send stay locked
  (`MessageMicModel.finishing`) until the last words are in, then it goes once.
  Escape, another agent or tab, or a field that goes meanwhile sends nothing:
  the words are that chat's draft (`CommDrafts.keepSpoken`). A hold ends, and
  takes nothing back, when another part writes the draft (**Edit**, a quote, a
  drop).
- **The count** shows once the field scrolls and turns to `1,840 / 2,000` near
  the limit; over it, Send waits and the field points at the briefcase.
- Events `comm_field_expanded {surface}` and `comm_attach_used {how}`.

**What stands round the field** is one block, `ChatFoot`: the agent's verbs, a
line that is always 28 pt high (`ChatFootLine`: *Status & next* at the left,
the way to the newest at the right), then one glass bar with the open question
above the field (*The question above the field*). The column is 640 pt wide,
and the bar ends where the words do (`ChatColumn`). The field tells the rest
through `FieldHandle`, which the pane never observes.

**What the chat shows** (`MessageFieldDesk.showing`): loading; "This chat did
not load" with *Try again*; an empty chat with the agent's face and up to three
phrases to start with (his and a lead's, never an agent's, none where the chat
cannot be written to); or the conversation. Its first line says that the
session starts there.

## Jump to the newest (27 Dec 2026)

A chat scrolled up shows *↓ Newest*, or *↓ 2 new*, on the line above the bar;
⌘↓ does the same (`WindowCommand.newestMessage`). The numbers are `ChatJump`'s,
byte for byte the phone's: from any distance the chat glides at most three
quarters of a screen in 0.25 s, or stands at the end at once with Reduce
Motion. `ChatJumper` sets the scroll view's own offset on every frame and reads
the end again each time, so a message arriving on the way is reached. A wheel
still running from before the press is swallowed; the reader's own turn of the
wheel ends the glide. While it runs `CommReader.jumping` is true and nothing
the geometry says is taken for the reader's.

⌘↓ is for the chat whose field has the caret, else the main pane's chat, else
the Chief Agent's column (`ChatNewest`). While words stand after the caret the
key goes to the end of the words, as in any text. The person's own message
sent from further up jumps the same way. Event `comm_newest_pressed
{surface, kind, distance, via}`.

## Reading and history (13 Dec 2026)

**Copy, Mac** (`CommReading.swift`). Hovering an agent run reveals a copy
button and `HH:mm` under its last paragraph (the row's height is always kept,
so it moves nothing), and hovering a person's message the same beside it. It
copies the plain text (`CommChat.plainText`) and says "Copied" for a moment
over the chat's lower edge (`ChatCopied`). A **right-click on a message**
offers *Copy* (⌘C), *Copy as Markdown* (⌥⌘C), *Quote in reply* where the chat
can be written to, and *Show what was received*, the words exactly as Dark Army
got them (`ChatMenuRow`), then the system's own rows; with words or messages
selected the first two copy the selection. VoiceOver, which never points or
right-clicks, has the same rows as the message's actions (`ChatMessageActions`). A **run** is the
agent's consecutive replies (`CommChat.endsRun`); the pane holds the hovered
run in `CommHover`, which it never observes. Every rendered code block
(`MarkdownCodeBlock` in the byte-pinned `Markdown.swift`, drawn by every
`MarkdownText`) has a 22 pt header — the fence's language, mono 9 subtle, left;
a copy glyph, right, that becomes mint "copied" — over a well fill, radius 8,
a hairline. `Markdown.Block.lang` carries the fence's info string.
`DecryptButton` on the Mac (`CommReading.swift`) is a plain `Button` so the
pinned file names one button on both sides.

**Selecting, Mac (21 Dec 2026)** (`ChatProse.swift`, `CommSelection.swift`).
`.textSelection` never crosses from one `Text` into the next, so a message is
**one read-only TextKit 1 `NSTextView`** built from `Markdown.blocks` /
`Markdown.inline` (the parser stays byte-pinned): headings, bullets, quotes,
tables and code all sit in one run a drag crosses; a person's bubble is the same
view, words verbatim. Code wraps by character, its copy glyph at the box's
corner; table columns are sized to what they hold for the width drawn
(`ChatTables.swift`). Charts, comparison cards, checklists and banners stay pictures and split
the run; only `Markdown.isWebLink` links open. A drag leaving its message by
more than 4 pt, a shift-click on a second message or Select All makes a **range
of whole messages** (`CommTranscriptSelection`, bubble ids), each row softly
highlighted (`CommRangeMark`); a plain click clears it. ⌘C copies
`CommTranscript.copyText`: plain text, oldest first, `You · HH:mm` or the
agent's name above each change of speaker, a folded message in full, steps and
notes left out. Echo rows stay unselectable; the talk key types only into an
editable view (`DictationFocus.promotionTarget`). Event `comm_selection_copied
{surface: mac, messages, via: drag|shift|all}`. Marked words, or a range, come
before the board's ⌘C (copy the card's title; `MarkedWords.held`), and a talk
key that turns out to start ⌘C gives the keyboard back to the marked message
(`DictationFocus.lend` / `giveBack`); the loan
ends when the talk key is let go, the app or window loses the keyboard, or the
mouse is pressed. The Mac's long-document readers
(a card's Plan tab, its scout Report section, manual-check file, opened
referenced file and Work report, the Reports pane reader and the Checks window)
draw through `DocumentProseView`, the same `ChatProseView` in document mode: no
message range, ⌘A selects the document and Copy writes rich and plain text.
Event `document_text_copied {reader, paragraphs}`.

**Copy, phone** (`CommChatView.swift`). A long press on a reply raises a
context menu *Copy*, *Copy markdown*, *Share* (the whole run); a code block's
copy button keeps a 44 pt target (`contentShape` inset −11). Tapping a bubble
shows its `HH:mm` (mono 10 subtle) beneath it for `CommChat.timeHold` (3 s).

**Event** `comm_copy_pressed {surface, what: reply|markdown|code}`
(`panel_analytics.PANEL_EVENTS`). The Mac sends it; **the phone sends nothing**
— its writes are counted at the sealed door and a copy never reaches the Mac,
so `surface` admits `phone` only for the day the phone has a client path.

**Load more** (31 Dec 2026). The chat opens on about the last hour: the
bubbles within `CommChat.windowSeconds` of the newest one that has a time,
never under `shownAtLeast` (10) nor over `shownAtFirst` (30)
(`CommChat.firstWindow`; the clock of the newest message, not the wall clock).
Above it, where older messages are held, stands **Load more**: each press
draws `shownPerPress` (30) more above the words being read, which do not move,
and nothing loads by scrolling to the top. Once the reader has been away from
the end, is back on it and has rested there a second (or a message arrives),
the loaded pages fold away and the chat stays at its end
(`CommChat.foldsBack`); not while a jump is under way, a finger or wheel moves
the chat, words or messages are marked in it, or VoiceOver runs. A session
change starts over. `comm_earlier_pressed {surface, page}` counts each press
(`page`: which press since the first window). Older messages past what the
client holds (the 400-turn tail on the Mac) are not reached by it.

**Day dividers.** `CommChat.startsDay` / `dayLabel` (pure, byte-equal on both
clients, `test_comm_chat.py`): a centred mono 10 subtle label between hairlines
above the first bubble of a new calendar day (on the Mac no hairlines) — "Today", "Yesterday", else "Fri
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

**A question with no reply text shows the agent's thinking** (21 Dec 2026).
Claude Code writes one journal record per content block, sharing a
`message.id`. When a message asks a question (`AskUserQuestion`) and wrote no
`text` block, `fold_claude` pushes one `agent` turn ahead of the question's
turn: `conversation.THINKING_LEAD`, then the message's non-empty `thinking`
blocks. The state lives on the cached `_Accum` (`msg_id`, `msg_spoke`,
`msg_thought`), so a message split across two delta reads still links. Never
for an ordinary tool, never when text came, never across messages. It is an
ordinary `agent` turn, so both clients draw it unchanged; `CommAskStub.lead`
reports `text` / `thinking` / `none` on `comm_ask_dock_shown`.

**Dark Army's own lines fold (21 Dec 2026).** A line Dark Army typed into a
conversation itself draws as one dim row (chevron, kind, for a briefing its
change count, the time), not a person bubble; pressing it shows the words
verbatim beneath. `CommChat.foldLeads`, in the byte-equal pair, is a closed,
case-sensitive list of exact leading words (`*` is one name): briefing,
hand-off, milestone, analytics review, goal wake, nudge, account hand-off,
opening. A person's words are never folded. A briefing's count is each
non-empty line after the first ("… and N more" adds N). Collapsed by default;
opening is view state. Events `comm_fold_expanded` and
`phone_comm_fold_expanded` `{kind}`; `host/tests/test_comm_fold.py`.

**A sent `/waiting` is the person's turn.** Claude Code records a command as
tagged lines, which the reader otherwise drops as the machine's own;
`conversation.SHOWN_COMMANDS` is the closed set it turns back into the line
that was sent, so the chat shows it above the answer and both apps' "sent"
mark settles. Every other command stays out: the record does not say who
typed it, and Dark Army types some itself (`/buildidea` opens a card).

**A card's chat opens with the card's request** (`CommChat.cardRequest`, both
clients): what kind of run it is, the card's title and its summary, read from
the board and never from the transcript, so it is there before the agent's
first word and stays above it, as the card's and never as a bubble of the
person's. The card is the one the row's `origin_card` names (a `card-`
origin), else the one bound to the session; a row with no origin names one only
where its provider stamps none (Codex, Grok). `SHOWN_COMMANDS` stays closed.
What Dark Army typed in plain words to start the run (`openingId`: turn 0 of a
card's chat) folds as *Opening instructions*, by place and by card, not by the
`foldLeads` list; a scout, plan or goal run folds it only when it starts with a
slash or with one of `plainOpeningHeads` (`plain_prompts`' heads, a plan's split,
an account hand-off), because its own line was dropped.
An empty chat says what is happening (`quietTitle`: waiting for you, working,
not written yet) and *Nothing said here yet* only when nothing has happened;
under a request it is one quiet line, and none while the working line speaks.
That line names the step in plain words (`stepWords`), a command by the
description the agent gave it (`conversation.tool_brief`).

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
opening. Plan: `plans/2026-12-17-hold-to-talk-mission-control.md`. The answer is
words only: nothing is ever read aloud.

**The target (21 Dec 2026).** Settings ▸ General ▸ *Voice* has a second
switch, **Talk goes to the Chief Agent** (`talk_to_chief`, on by default, read
as `is not False`, set by the panel action `set_talk_to_chief`). On, a hold
reads `fetchChief()` (his tab from `ProjectRailRules.chiefTab`, his row's
`questionList`), opens him once per hold with `chiefOpen()` when he is closed,
and types into his session. While one of his questions is open nothing is
typed (`TERMINAL_QUESTION_REFUSAL`): `CommChat.spokenPick` picks a matching
option through `answer_question` (outcome `picked`), a line matching none of a
single pick-one question's options answers it in the person's own words
(`answerQuestionInOwnWords`, outcome `other`), and an ask voice cannot answer
ends the hold refused in `TalkRules.askingLine(.chief)`. The bubble's button
posts `.panelOpenComm` with object `"chief"`, routed by `PanelView` to
`openChiefFromBanner(surface: "talk")`. Off, everything below is as before.

**The switch and the key.** Settings ▸ General ▸ *Voice*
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
is asking before it acts" (Dark Army never answers it); the timeout
says "Still working — Open the chat to follow it."

**The pill** says what the hold is doing, on the new look's glass (solid
where `LookRules.solid` says so). While listening, five green bars
(`TalkLevelBars`) move with the voice beside the live words: the tap measures
each buffer's root mean square (`TalkRules.level(rms:)`) and reports to
`TalkLevel.shared` at most 12 times a second; they rest at silence and stand
at middle height with Reduce Motion. Nothing heard reads "Didn't catch that.
Hold and speak again." A refusal shows an amber mark and the reason in full.

**Trying again.** When the opening was refused or ran out of time, and only
then, the pill carries **Start him** (the Chief Agent) or **Open Lead
Agents**. `TalkController.startAgain()` takes the same words from the decision
on: the target is read again, opened at most once and written to once, a
second press does nothing, a new hold, × or `closeWindows()` ends it, and it
counts as one more hold for `talk_used`. A pill with that button pauses its
clock under the pointer as the bubble does.

**The bubble.** About 360 pt under the status item
(`TalkRules.pillOrigin`, 6 pt below the bar, clamped to the screen): the face
and name of the one spoken to, ×, the first four lines or 320 characters cut
at a word, and one button. It reads **Open the chat** (`.panelOpenComm`, which
shows the window and opens his chat or the main Lead's, where the words
went, whichever tab was chosen last; it never toggles), or,
when he is asking, **Answer the Chief Agent** / **Answer Lead Agents**,
outlined. It fades after `readingSeconds` (6 s plus 1 s per 40 characters, at
most 30), paused under the pointer. **Escape** is registered as a global
hotkey **only while the bubble is up**, consumed once, and unregistered on
every dismissal path (×, the button, a new press, the timer,
`closeWindows()`): a leaked registration would swallow Escape machine-wide.
Pressing the talk key again dismisses it. A hover pauses the clock for 30 s at
most. The words follow the person's text size; the windows stay 360 pt wide.
The 60 s listening cap ends the hold refused ("Held too long — nothing was
sent"), never sent: a lost key-up must not type a minute of audio.

**The SSE-gate exception.** The pill and bubble are panel windows, closed by
`hide()` and the exit path (`TalkController.closeWindows()`), but they do
**not** join `publishSeen()` / `client.visible`: `visible` tells the daemon the
panel is on screen and suppresses banners for every agent. They poll instead,
bounded by the two waits above.

**The event.** `talk_used {outcome: sent | picked | empty | refused, opened: bool,
target: lead | chief}`,
once per hold, `PanelAnalytics.track` through the controller's `track`
closure; never the words, the reply, the locale or the key. Pinned by
`test_mac_talk.py`, `TalkRulesTests`, `TalkShortcutTests` and
`TalkControllerTests`.

## The question above the field (21 Dec 2026)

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
not for a question. The transcript's one-line stub (`CommAskStub.line`)
matches the question's own turn only (its first line ends with the question's
first line); a status that merely quotes the question draws in full. The Mac counts `comm_ask_dock_shown {surface, kind, chief, lead}`
once per question id. Pinned by `test_chief_voice.py` (`-k dock`) and
`ChiefTalkTests`. What no test sees: whether the motion feels steady.

On the Mac the question is a solid card inside the glass bar, above the field
(`ChatAskBar`, `ChatAskBarTests`), and is the one question view
(`AgentAskView`, `docs/panel-window-contract.md`). Its keys rest while the
field has the caret, and *Something else…* gives the field the caret. A new
question is spoken once.

**The Chief Agent raises no dialogs** (21 Dec 2026): `AskUserQuestion` is denied
to him at launch, so his dock shows only permissions. A decision he needs from
the person is filed in the question queue with `dark_army_queue_ask`; he asks
no "what next" (`docs/chief-agent.md`, *The question queue*). Lead tabs' docks
are unchanged. A Lead's question still held with him (`mission.chief_held`) has
no buttons yet: its card says **With the Chief Agent**
(`CommChat.unmatchedLine(held:)`), and a briefing row for it asks nothing of
the person: no `NEEDS YOU` count, yet it still draws the question box while it
is held or in the queue (`CommChat.quietAsk`), and buttons once released.

## One microphone in every chat (27 Dec 2026)

A hold-to-talk microphone (`MessageMic`, `ChiefTalk.swift`) stands in every
chat's message field; there is no Dictate button in a chat. It owns one
`TalkListening` (on device, no network). While it is held the words appear in
the field, `TalkLevelBars` stand in the buttons' place and the line under the
field says how to send and how to cancel. Letting go runs
`ChiefTalkDecision.after`: send through the field's own submit, pick the open
single-choice question's option, answer it in own words (`.other`, below), or
keep the words with the reason when the ask is one voice cannot answer. A
multi-question or multi-select ask is never answered by voice. A pick that is
refused puts the spoken words in the field with the reason.

- **Cancelled**: letting go more than 80 pt away, Escape (before anything else
  Escape does, `KeyMonitor`), leaving the chat, hiding the window, a sheet or
  the time limit. What was typed before comes back and nothing is sent
  (`TalkMic.cancelHold`).
- **Off**: the note under the field offers **Open Settings**, for the
  microphone's permission alone.
- **From the keyboard** and for VoiceOver one *Talk* action starts, and the
  same one sends.

`TalkMic.chatBusy` and the global hold refuse each other (one microphone);
every end path clears it. Event `comm_mic_used {outcome, target}`, never the
words. The phone's equivalent is in `docs/phone-contract.md`, *Talk to the Chief
Agent*.

## Messages not sent (27 Dec 2026)

No written message is lost on the Mac (`ChatUnsent.swift`,
`ChatUnsentTests`). A send writes the message to disk (`comm.unsent`, beside
the drafts), then the field lets go of it, then it goes out with its bubble in
the chat. Taken: the record goes. Refused, or no answer: the bubble leaves and
the message stands above the field in `NotSentStrip`, word for word with its
reason, through a relaunch.

- **Try again** sends it once more by the route of the moment; an answer in own
  words only while that same question is open. **Edit** puts it after what is
  typed, its pictures attached again. **Remove** has Undo. Nothing is ever sent
  again by itself.
- A record holds each picture's path, never `[image-N]`: those numbers start
  again after a send.
- No answer may mean it arrived: the reason says so, and the record goes when
  the journal shows the message at or after the time it was sent
  (`CommChat.heard`): one turn for one message, and none that is a bubble's.
  Arrived in another order, it gets the mark of *A message that arrived
  changed* first.
  A message sent again is timed by the press, not by the answer.
- Too long with its pictures' paths: it stays in the field with the reason
  under it, and nothing is recorded.
- **A conversation that is not up** (`MessageRoute.opening`, `ChatOpener`): the
  Chief Agent off duty, or a lead that is starting. One message waits above the
  field, a second joins it, and it goes in once when he is ready by the talk
  key's rules (`TalkRules.decision`). Writing to the Chief Agent opens him once;
  Lead Agents is opened only by its own button (`ClosedChatPage`). Until a
  session exists the words are kept under `chief` or `lead:<tab>` and move to
  the session when it appears.
- **A standing chat outlives its sessions** (`ChatUnsent.stands`, the place
  each was last seen in under `comm.places`): the Chief Agent back from off
  duty, a lead's fresh start or a cleared chat brings the messages not sent and
  the draft along, and his off-duty page shows them meanwhile. None of them is
  sent by it: **Try again** is a press.
- An agent that is gone has no chat to show them in, so every other chat's
  briefcase lists them under **Not sent** (`ofGone`, up to five, also those an
  older build kept); picking one puts it in that field and sends nothing.
- Under it stand the messages Dark Army itself holds (`MessageQueueBand`,
  `docs/steering-queue.md`).

Event `comm_message_rescued {action, reason}`.

## Answer in your own words (21 Dec 2026)

While one single pick-one question is open (`CommChat.answersInOwnWords`: one
question, not multi-select, with options), a line typed in the composer, in the
Chief Agent's chat or Lead Agents', on the Mac (`MissionChatPane.send`) and the
phone (`CommView.send`; the phone also offers **Say something else…** under a
question standing in the field's place, which brings the field back), posts `answer_question` with `other_text` instead of
`terminal_input`; the placeholder reads `CommChat.ownWordsPlaceholder`. The
echo, the settle and *Messages not sent* are the typed route's own. A line
with a pasted picture or staged photos keeps the typed route, which the daemon
refuses in words. `terminal_input` never changes meaning: its
`TERMINAL_QUESTION_REFUSAL` stands. The words stay in the chat as the person's
line because `conversation.fold_claude` turns a free-text
`toolUseResult.answers` into a `user` turn (a pick, a multi-select and a
several-question answer draw none). Daemon side and refusals:
`docs/transport-contract.md`, *An answer may be the person's own words*. Event
`question_answered_own_words`, never the words.

## The Chief Agent's quick commands open on "/" (22 Dec 2026)

On the Mac only **Status & next** stands above his message field, while the
field is empty and he asks nothing (`MessageFieldDesk.showsStatus`). Typing "/" in the box lists **Status &
next** first, then **/waiting**, **Go**, **Fix it**, **Leads?** and
**Lineup**; letters after the slash narrow the list to the labels with a word
starting with them, a label's own "/" aside ("l" leaves Leads? and Lineup,
"wa" leaves /waiting). The rule is `CommRules.phraseQuery(in:)`
(the whole box must be that one word, so a pick never throws other words
away) and `CommRules.chiefPhrases(matching:)`, over `CommRules.chiefChips`
(`(key, label, question)`), byte-pinned across the Mac and the phone and
restated by the host's `chief.STATUS_LINE` and `chief.CHIEF_CHIPS`
(`test_comm_rules.py`). Picking one sends its line at once and empties the
box, except **Fix it** on the Mac, which puts its line in the field to finish
(`MessageFieldDesk.Phrase.fills`). A lead's chat on the Mac lists Needs me and
Continue, any other agent's Continue (`MessageFieldDesk.phrases(chat:)`).

- **Mac.** The phrases join the `/` list above the commands, eight rows in
  all (`CommComplete.merged`); a command typed in full stands above them,
  and a command a phrase already names is left out, so `/waiting` is listed
  once and sent rather than inserted.
  Phrases and commands arrive together, and the foot reads "send" while
  a phrase that goes at once is selected.
- **Phone.** A list floats over the chat with its bottom edge on the dock's
  top edge (`CommView.phraseList`), so the chat does not move; a tap sends,
  and staged photos stay staged. The phone has no command or file completion.

Keys: `status`, `waiting`,
`go`, `fix`, `leads`, `lineup`. Lines: /waiting is the command itself, "Show
every question that waits for you" beside it (`CommRules.phraseAbout`); Go "Proceed with your recommendation."; Fix it
"Find the root cause of what I just showed you, fix it directly from here,
then commit on main, rebuild and restart."; Leads? "Are any Lead Agents
stuck or idle? Say which, why, and give idle ones queued work."; Lineup
"List the queue and what each Lead Agent is working on, in priority
order." Fix it is the person's own words, but the Chief Agent never writes
code: his brief reads it as a "just fix it" and hands it to Lead Agents
through a card. Status & next asks for at most twelve lines, the Bearings Tally
line first, what needs the person next, and up to three next steps as a numbered
list in his reply (the Go chip accepts it), never a queue entry or a pop-up
question. The Tally counts cards: an In progress card whose session
is waiting on the person counts as running and also appears under what needs
the person, so the two can differ by design.

**The chat draws the label, not the line.** `CommRules.chipLabel(for:)`
returns a phrase's label only for an exact match of its line (whitespace
collapsed), so words the person typed are never relabelled. The person
bubble and the echo, on the Mac (`MissionChatPane`) and the phone
(`ChatPersonBubble(label:)`), draw it small; the full line still goes to
him, and the Mac's bubble's accessibility label reads "You pressed <label>"
(no tooltip). This is its own rule,
not a fold kind: a chip press is the person's own words.

**Events.** `chief_status_pressed {surface}` (unchanged) and
`chief_chip_pressed {surface, chip}`; the phone's press is counted at the
sealed door by the fixed line (`chief.chip_for`), never by words.

**Left out.** Tidy main (a one-press commit of everything uncommitted would
sweep other cards' work into a commit) and Speed up (it needs the person's
quoted word, so it waits for its own card).

## Chat cards

A briefing, a question, a Lead's answer, a hand-off, a milestone, a report and
the board's work in hand (*Work in hand* below) are each drawn as a card on the Mac (`ChatCardView.swift`) and the phone
(`ChatCardPhoneView.swift`). **The daemon reads the shape once**
(`chat_cards.py`) and `/api/conversation` serves it as a turn's optional
`shape`; neither client parses the words. A turn is recognised only by the
fixed openings Dark Army's own composers write (`chief.BRIEFING_HEAD`, the
delegation head, the coordination head), a closing question block
(`chief.ask_block`) or a report's own heading, verdict line or commit hash.
**No shape, or one a client cannot read, is today's bubble or fold row.**
Helper journals get none, and a truncated turn is never a question or a report.
The words an agent receives do not change.

- **Briefing.** A header with the NEED YOU and update counts; every needs-you
  row (`chief._RANK_MARKS`, the "The person answered" line excepted) is drawn
  with its icon, face, card chip and tag; the rest fold into one line
  (`CommChat.updateLine`). With nothing that needs the person the whole
  briefing is one header line. A line said several times arrives once with
  ` (N times)`; its row is read without the count.
- **Question.** The question and one button per option of the matching queue
  item (`CommChat.queueMatch`: the same words and the same asker, for a Lead's own
  question the name its tab has in the queue, served as the shape's `who`;
  once the asker asks again, only the later card has buttons
  (`CommChat.openEntries`); two matches are none; a several-part item is answered on the queue).
  A press is `chief_queue_answer` and nothing else, held five seconds with
  Undo. On the Mac the card draws the one question view and its press is
  `AskPresses`', so an answer held anywhere shows as held here; once the item
  leaves the queue the card says what was answered: the answer Dark Army took
  (`AskPresses.given`), or none. While one press answers a group, each of its
  questions is held with it everywhere, and Undo frees them all. The card
  keeps its buttons while the queue or a row under Work in hand offers the same
  answers: one holder, so two presses send one answer. A question put off is
  answered from the card too, while the queue shows only *Wake*
  (`ChatCardEnv.ask`). The phone
  holds it in `ChatAnswerHold`, asks Face ID at the tap when away and sends at
  once when it leaves the foreground.
  A button and a plain option draw the name over its explanation, whole; only
  the first option, which wears the tag, drops "(recommended)" or a leading
  "Recommended:" from its words (`CommChat.optionLabel`). A briefing row the
  daemon marked `options_cut` says, under its plain options, that the whole
  text is in the asker's own chat.
  With no button the options are plain text: under "Answer this in the question
  queue" when it waits there but cannot be answered from the card (several
  parts, no options, two alike), else under "Not waiting in your question
  queue." (`CommChat.unmatchedLine`). A question or report card sits inside the
  reply's own wrapper, so the name, files, pictures, copy and time stay.
- **Answer.** The Lead's whole message where its journal still holds it
  (at most 6000 characters), folded after six lines. The journal's message
  must be the quote whole, or open or close with it where the quote was cut
  (`ConversationReader.reply_containing`); else the quote stands alone. A first
  page turn too large with its shape loses these, then the shape.
- **Hand-off and milestone.** The fold row with its title; open, the numbered
  tasks or the body, the standing rules behind one chip.
- **Report.** Commit chips (solid merged, dashed local only) over the report's
  own words. A state is claimed only for a plain affirmative: a negation,
  pending or undoing word in the clause leaves it blank, and where a clause names
  several commits each comma part speaks for its own. SHIP and STOP come
  from a `VERDICT:` line alone, conflict and failed check from `Merge stopped
  on …`. The ticked checks end at the Verified list. A chip copies the
  hash; no chip merges, pushes or starts. The Mac adds **Review & merge** when
  the report names exactly one card that offers it (`ChatMerge`, the card's own
  press with its Undo). The phone adds one verb under the
  report: **Merge** when it names exactly one card the Mac offers Review &
  merge for (held five seconds with Undo), else **Open card**.

**Raw** (on the Mac a quiet `{}` under the pointer, or the message's
right-click) shows the verbatim words. A card chip is drawn when
exactly one board card has that title and project, or the row names the card's
code (*Names instead of codes*). Presses are
`comm_card_action` / `phone_comm_card_action`. Pinned by `test_chat_cards.py`,
`test_chat_cards_swift.py` and `ChatCardTests.swift`. What no test sees:
whether the cards read at a glance.

### Work in hand

One card saying what is in progress and what is in the queue, filled by Dark
Army from its own board, so no agent writes the list.

**The mark.** `<!-- dark-army:work -->` alone on a line, outside a code fence
(`work_mark.py`), in a reply of the Chief Agent's chat or a Claude Lead tab;
never Support Agents, a helper or a card session. Both briefs ask for it, so
he must be reopened once after an update. The shape is `kind: work` with
`above` (the reply without the mark); a question in the same reply wins, then
this, then a report. In `last_text` the mark reads "Work in hand".

**The body** (`work_in_hand.compose`, pure; facts read on the loop by
`daemon_work.py`, composed in the page's executor hop):

- **Needs you:** Bearings' "Needs your call" list (`bearings.call_entries`),
  5 rows then "+N more".
- **Building:** In progress cards with a live run, place holders first. The
  step is `building` (`bc-implementer`), `fixing` (this session's newest
  report is a repair or a block), `checking` (verifier, auditor, reviewers),
  `needs`, or nothing.
- **Merge line:** per project, the running one first, then by place.
- **Queue:** drain order, each card once under the unmet card it waits for,
  5 rows in all; `unblocks N` counts only cards that one alone holds. With
  nothing unmet and the project full it is "Waits for a free slot", last.
- **Ready to queue:** planned Backlog cards, not queued, followed by a Lead or
  refused a Start by a full queue (`_queue_wanted`, memory only), 3 rows.
- **Being planned:** 4 rows, who and no time.
- **Unreadable:** before the first board read, or with the store unavailable,
  the body only says the board cannot be read: no counts, no event.
- **Empty:** "All N slots free" with one project, and the last merge the diary
  holds.

A followed card is one the board names a Lead for (`_compose_card_leads`), by
that name. Names are whole, no drawn string is an id, the project is named only when two
appear, places are counted only for one project, and the body is at most
24,000 bytes (rows go into "+N more", counts stay). `rev` hashes all but the reading time.

**The page.** `work=<rev|0>` asks for `work: {rev, at}` (`at` floored to the
minute), with `body` when the revision differs. The first read of the newest
mark within two minutes of its turn notes the counts in memory (200 marks) as
`shape.counts`, and sends `work_card_placed`. **Every client gets the turn's
`text` replaced:** the newest mark by dated plain words with the names, an
older one by "Work in hand, as of HH:MM. The newest is below.", for an app
that draws no card, copy and reading aloud.

**Drawing** (`WorkInHand.swift`, byte-equal on both apps;
`WorkInHandCard.swift` on each). Live, with its dot, only for the chat's last
mark while the reading is at most two minutes old and the link is not known to
be down; else "As of HH:MM". An older card folds to header, "As of HH:MM · see
the newest below" and its noted counts. Its presses are Open, Answer and Open
the board; Answer on a queue item unfolds the question card's box under the
row (`chief_queue_answer`, held with Undo, keyed by the item), otherwise it
opens the card or session. Presses are counted as card kind `work`. The phone
holds the body in memory only. Pinned by `test_work_in_hand.py`,
`test_work_in_hand_swift.py` and `WorkInHandCardTests.swift` on both apps.

## Names instead of codes

A card, its branch, its plan, a known commit and a Lead's or the Chief's tab
read as a name in a chat on both clients. The words are never changed or
stored differently: **Raw**, *Copy reply*, the queue match, the folded
originals and everything sent use them as written.

- **The daemon reads the codes once** (`chat_names.names_in`): each turn of
  `/api/conversation` may carry `names`, at most 40 `{code, kind, id, name}`,
  `kind` one of `card`, `branch`, `plan`, `commit`, `tab`. It is counted in the
  page's byte bound and dropped before a message is; a helper's journal gets
  none; an older phone or Mac ignores or lacks it.
  - **Card:** 8 or 32 characters of a known card's id (8 need a digit and a
    letter unless "card" stands before; two cards sharing 8 are never named).
    `card <code>` with no such card is "a card that is gone".
  - **Branch** `card/<id8>-…` and **plan** `plans/<file>.md` (the card with
    that plan, else the file's words without date and dashes).
  - **Commit:** the card whose merge names it, else its first line, from one
    read-only `git log` per page in the session's folder (2 s, cached); no git
    or an unknown hash is no name. After "commit" or "merged as" a code is never
    a card.
  - **Tab:** a Lead's or the Chief's tab id or the first 8 characters of its
    session; a session nothing named is "New session".
- **Card buttons.** A code that is a card is no commit chip. A briefing row and
  a report carry `cards: [{id, title}]` (`card_id` / `card_title` stay for
  older apps), drawn one under another, title on two lines with the card's
  column, a press opening the card. A named commit's button shows its name with
  the code small beside it and still copies the code.
- **One rule, both apps** (`CommChat.nameEdits`, byte-equal): after the
  markdown is parsed, so a title can never become formatting. The name replaces
  the code; where the title, or its first three words or more, already stands
  beside it, the code goes with its brackets and the word "card". Backticks
  around only the code count as text; longer inline code, code blocks and web
  addresses are left alone. Names are clipped at 60 characters and read aloud
  whole; the app's own board title wins over the sent one. A card's name is a
  pressable run under a private scheme the markdown parser strips from any
  written link, so only Dark Army's own names open a card. Presses are
  `open_name` of `comm_card_action` / `phone_comm_card_action` (kind `message`
  in a plain bubble).
- **Notifications** have card codes swapped in the daemon
  (`_named_alerts`, from memory only); the Lock Screen card carries no words
  to name.

Pinned by `test_chat_names.py`, `test_chat_cards.py` and
`test_chat_cards_swift.py`.

## A message that arrived changed (28 Dec 2026)

A sent message is matched to the turn that recorded it by `CommChat.heard`:
equal words, words held in a longer turn, or (from 40 non-blank characters)
the same ones in another order. **Only the last is a changed arrival**, and it
is the one test of "changed"; a press the Mac never took is never called
changed. The bubble leaves the foot like any other, and under the turn that
recorded it, on the Mac (`MissionChatPane`, `CommChangedRow`) and the phone
(`CommChatView`, `ChatChangedRow`; the Comm chat through `ChatOutgoing.changed`,
an agent's chat through `ConversationLive.changed`), stands **arrived
changed**. It opens onto *You typed* beside *It received*, the moved words
lit (`CommChat.wordMarks`), with **Send it again as typed** (a line saying
which version is right, then the words; the words alone where both would pass
`CommRules.maxChars`) and **It is fine**. The mark goes when a later turn
holds the typed words (`CommChat.madeGood`) or on *It is fine*; a refused
resend keeps it, and the
button is off while a send of the typed words still waits for its turn, up to
an hour (`CommChat.resending`, `resendHold`). On the Mac it is also off while the field cannot send
or a question is open, and while the strip above the field holds those words
(`ChatUnsent.canResend`), which have their own **Try again** there. Nothing is
typed without the press. On the Mac the echo is
memory only and outlives `echoLifetime`; the phone derives the mark from its
receipts and keeps the dismissed record ids (`chat_changed_kept`, never
words). Event `comm_message_changed` (Mac only). Pinned by
`test_comm_chat.py`.
