# The Chief Agent

Bob, the **Chief Agent**, is the top of Dark Army's org chart
(`plans/2026-12-20-chief-agent.md`). The person talks to him, from the
Mac's **Chief column** (the right side of every view, `ChiefColumn.swift`),
the rail's briefcase tile (his full terminal) or the phone's **Chief Agent** tab. He hands the work
down: cards on the board, card starts, **Lead Agents** (Dark Army's standing
conversation on Claude, the `mission` record) and **Support Agents** (the
same on the local model). He also keeps the person told about everything
that happens below him. He never writes code.

## What he is

- **A Lead Agents tab of a third kind.** It is
  `open_mission_tab(chief=True)`, behind the loopback action `chief_open`,
  which is also on `LAN_ACTIONS` and `REMOTE_ACTIONS` because the phone's
  Chief Agent tab opens him. The action reads no payload field, and the
  bot is refused it (`BOT_NEVER_ACTIONS`). There is **at most one** Chief
  Agent: a press while he lives returns his tab's id. A new start of his
  opens the Scout Agent and the Delivery Agent too (`docs/delivery-lead.md`,
  *Opened with the Chief Agent*). He runs on Claude and
  is not counted against Lead Agents' `MAX_MISSION_TABS` or Support Agents'
  `MAX_SUPPORT_TABS`.
- **The same terminal identity.** He runs under Lead Agents' `PTY_NAME`, so
  the pty broker's adoption, the record and the close guard are unchanged.
  What differs:
  - `chief.read_brief` reads `docs/chief-agent-brief.md`.
  - `chief.AGENT_NAME` is `chief-agent` and `chief.DISPLAY_NAME` is his
    display name.
  - `chief.OPENING_PROMPT` asks for an introduction, a first briefing and
    the rule for asking (`chief.ASK_RULE`): say what changed and stop.
  - `chief.allowed_tools` is Lead Agents' grant plus the whole Dark Army
    channel server (`mcp__dark-army`).
- **The record and the snapshot.** The extras entry carries `chief: true`.
  `mission.tabs[].chief` publishes it, and an older client draws it as a
  plain extra tab.
- **Identity.** `ChiefMixin._is_chief_session` reads only the record and the
  pty table, so the agents snapshot may call it off the loop. An account
  hand-off continues him as himself (`_handoff_spawn_mission`, `chief=True`).
  He is also moved before his account's limit, at a quiet moment and never
  while a question of his is open (`docs/launch-accounts.md`, *Before the
  limit*);
  his briefings are held during the move and the lines gathered for him go to
  the successor.
- **His face.** It is `identity.CHIEF_FACE` (`Chief`), which
  `cast.character_for` and both `Cast.character(for:)` copies map to the
  slug `chief`. The `chief` slug's portrait is the brand folder's
  `chief-agent.png`, baked by `tools/chief_portrait_bake.py` from Cipher's
  and Quiet's photographs blended half and half, mirrored, lit in the cast's
  low key: a staff portrait like the others, no headset. Androll's own
  photograph is the person's, drawn on the Map's You node. It is outside the
  cast roster and the art-only list, so no other session can wear it.
- **Lead Agents' faces.** Each Lead Agents tab wears its own staff face,
  `identity.LEAD_FACES` (`Alpha`, `Bravo`, `Charlie`, `Delta`; four tabs at
  most), baked by the same tool into the brand folder's
  `lead-<slug>.png` and mapped by `cast.character_for`, both
  `Cast.character(for:)` copies and `Cast.leadFace(nickname:)` (the Comm
  chat's badge). A tab keeps its face across a `/clear`: the successor takes
  over the face of the session it replaced in the same process
  (`IdentityStore.hand_over`, from `_forget_cleared_predecessors`) and the
  cleared session's tombstone is dropped, so one row carries the tab's name
  (21 Dec 2026: two rows once read Delta). Live tabs choose faces before any
  tombstone; no other session wears one. Captcha is ordinary cast again.
  No two tabs share a name. An open tab with no row
  (`_open_lead_tabs`) claims a free face after the visible ones; a fifth
  visible Lead, the four faces taken, wears an ordinary cast name no row
  wears, and a fifth hidden one gets no face. In `_delegate_pool` a label
  another tab already has becomes the person's name for the tab, else
  `tab <id>` (`main tab` for the main one); a face a row is wearing now
  claims first, so a tab Dark Army cannot see never renames a visible one.
- **A Lead Agents row is named `LA <face>`** (`mission.row_name`): `LA Alpha:
  <five words>`, or `LA Alpha` while nothing is asked (`mission.is_ready_name`,
  read by `_delegate_has_history`). The tab strip (`MissionTabRules.topic`),
  the Mac and phone rows, the terminal title (`terminal_title.title_for`) and
  the Map node (`FleetMap.nodeName`) show it; a person's own tab name wins.
  Support Agents and the Chief keep theirs.
- **His row name** is `Bob - Ready`, then `[Chief]: ` followed by five
  words. A `BRIEFING` line is never his title.

## New rules at a clear

His brief, agent name, grant and denials are fixed on the command line at
launch, and `/clear` keeps the process. So every spawn (the account hand-off
included) records `rules_digest` beside the terminal (`mission.rules_digest`:
the brief's digest, the agent's name and description, the grant built for
**no** projects, the denials). Lead and Support Agents are covered the same
way.

When a `SessionStart` with source `clear` comes from the terminal's own pid
and the value differs from the files' (an absent one differs; an unreadable
brief never does), `daemon_rules.RulesMixin` replaces the chat: it opens the
new one first (`chief.REOPEN_PROMPT` for him, so he says one sentence), waits
for it to report in, moves the record entry (tab id, name, face, waiting
lines, card permissions) and only then closes the old terminal. A typed
prompt, an open question or permission request, the start switch off, a model
no longer offered, a refused spawn or a silent new chat keeps the old one and
the next clear tries again. While it runs, nothing is typed at that chat: a
hand-off, waiting line or briefing waits for the new one's opening turn. A second clear
while it opens joins the same replacement. A terminal whose close was not
confirmed is never adopted as Lead Agents' main tab; that memory, and a
replacement still waiting to report in, are lost if Dark Army restarts. A clear on current rules is
untouched. `mission_tab_reopened` counts the outcomes.

Until a clear, a Chief Agent on old rules gets `chief.RULES_LINE` in his
briefing once per daemon run: reread the brief, and tell the person Clear
completes the change.

This is the replacement `open_mission` already makes for a stale brief, fired
only by a clear that has happened; it is not an eighth place the daemon acts.

A compact or resume of a Chief or Lead chat gets one line naming the brief on
disk (`NOTIFY_SCRIPT`, `_mission_brief`).

## His verbs

Only the Chief Agent may call any of them; the daemon resolves the caller from
the channel port, never from the message. A fourth,
**`dark_army_queue_ask`** (`chief_queue_request`), files one question in the
person's queue (*The question queue*, below); it types nothing and starts
nothing, and `AskUserQuestion` is denied to him at launch
(`chief.DISALLOWED_TOOLS`, `--disallowed-tools` in `_spawn_mission_terminal`,
the account hand-off included). A Chief Agent opened before an update picks up
new channel tools by itself, but not the pop-up denial or his brief until a
clear replaces him (*New rules at a clear*). A request to raise a test limit
is refused (`chief.RAISE_REFUSAL`) unless the person asked for one in their
own words: then `card_id` `test-limits` files the `ask-raise` line with their
sentence in `persons_word`, and Dark Army writes that question itself
(`docs/test-budget.md`, *Raising a limit*).

- **`dark_army_start_card`** (`chief_start_request`) is `dispatch_card(card_id)`
  with every guard: the kill switch, the parallel limit, the one-per-project
  rule and a plan for a Prep card. A refusal comes back in its own words;
  for an unplanned Prep card it carries `chief.NO_PLAN_HINT` (plan it
  through Lead Agents' `/buildidea`, start on the `📄` line).
  The person opened him and delegates through him, so his call is their
  standing gesture (CLAUDE.md, *Only a deliberate human gesture*). Diary
  `chief_card_started`.
- **`dark_army_handoff_action`, `message` only**, with `persons_word`
  (refused without it) and never `question` (`CHIEF_NOTE_ONLY_REFUSAL`: he
  answers nothing): a note to a card's agent, or work for one that stopped
  with nothing open, or a note to its review with
  `target: "review"`, judged like a Lead's (*What a Lead may press*) and typed
  behind *A note from the Chief Agent*. Every other action of the tool refuses
  him, the board's dispatch switch stops it as it stops a Lead's, and it makes
  nobody the card's coordinator. The diary's `detail.by`
  says who pressed.
- **`dark_army_delegate`** (`chief_delegate_request`) takes `target`
  (`mission` or `support`), `message` (at most `chief.message_room` —
  1640 on the tool, `channel_server.DELEGATE_MESSAGE_CHARS` — characters)
  and an optional `tab`. **The limit is what the delegate's terminal takes
  with Dark Army's own lines around it** (`chief.DELIVERY_CHARS`, equal to
  `MAX_REPLY_CHARS`): a longer message is refused at the call, whole, with
  the real numbers (`chief.too_long_line`), and the channel never cuts it.
  The cap used to count only his words, so a message near 2000 was accepted,
  queued and then refused at the terminal ("Too long — 2000 characters
  max") where nobody read it (21 Dec 2026). It sends the message, through `reply_to_session` (the
  person's own reply lane), to the first **free** tab of the pool
  (`_delegate_pool`): for `mission` Lead Agents' main tab and its extra
  tabs on Claude, for `support` the Support Agents tabs. Free means not
  working, no dialog or question on its input line, not stopped on its usage
  limit and no hand-off of his already pending — and **a tab whose turn has ended counts as free even
  while it watches something in the background** (`background_ok`,
  `_delegate_parked`: a merge watch kept its bucket `running`, so Bob was
  refused "all 4 busy" beside an idle Lead, 21 Dec 2026). `_delegate_pick`
  takes, in order, an idle Lead with no conversation, an idle one, and one
  whose cards are quiet (through its line, *A new job starts afresh*). Only
  when no other tab can be opened does it take one with its own open question,
  one watching in the background or the person's tab; those three are typed to
  as they are, never cleared. An idle tab with an earlier conversation is
  otherwise `/clear`ed first (`wrap_up_session`) and the message is delivered
  to its successor once it is up — seen within `chief.CLEAR_CONFIRM_SECONDS`, else
  the unsent line is wiped and the hand-off re-routed once, else handed back. When no tab is free and fewer than
  `chief.MAX_LEAD_AGENTS` (4) Lead Agents — or `MAX_SUPPORT_TABS` Support
  Agents — are open, one more is opened (`open_mission` /
  `open_mission_tab`) and the message is delivered after its opening turn.
  Otherwise **it joins the shortest line, untied**
  (`_delegate_join_shortest`), refused only when even that line is full.
  **The lines balance themselves** (`_delegate_rebalance`): while a tab
  cannot take its line, a free Lead (by the untargeted rule above, with
  nothing of its own waiting and no card that needs it now) takes the first
  *untied* hand-off from it, and Bob gets one `⇄` line naming both Leads
  (`chief.balance_line`, `chief_line_balanced`). A *tied* line — anything
  sent to a named tab: a relay of the person's answer, a follow-up to its
  own work — stays put, and only a tied line goes stale on a `/clear`.
  `chief-lines.json` keeps `tied`; an older file's lines read tied. Every
  result ends with each Lead's state (`chief.lead_states_line`: `Leads now:
  Alpha working, 1 waiting · Bravo free (watching in the background) · …`),
  so he picks the next hand-off on it. Each tab's line rides the snapshot:
  `mission.tabs[].message_queue` and `mission.main_message_queue`
  (`chief.line_detail`: the Chief's waiting hand-offs, then the terminal's
  own typing lane, in the agent row's `{headline, items, more_line}`
  shape), and the Lead's own agent row carries the same list as its
  `message_queue` (`_chief_waiting_by_session`), so the agent detail on the
  Mac and the phone already draws it. A delivery that never
  finds its tab ready within `chief.DELIVERY_WAIT_SECONDS` becomes a `⚠`
  line in his next briefing. A `tab` (its name — `Bravo` —, its id, or
  `main`; `_delegate_entry`) continues that conversation, uncleared, unless
  `new_job` is true (*A new job starts afresh*): how he passes the person's
  answer back, or adds to work that tab is already doing. A named tab that is busy takes
  the message into **its line** (`_delegate_queue`, at most
  `chief.MAX_QUEUED_PER_TAB`): Dark Army delivers each in turn once the
  tab is ready and its previous answer has gone into a briefing, and a
  line still undelivered after `chief.QUEUED_WAIT_SECONDS` (or a tab gone
  for `DELIVERY_WAIT_SECONDS`) becomes a `⚠` line carrying its words. The line, never his
  memory, carries the work: the busy tab once refused "try again", and he
  told the person "queued" with nothing queued (20 Dec 2026). **A message
  addressed to a tab finds it free once its turn has ended** (`_turn_over`,
  `addressed=True`): parked on a background task or idle after a typed turn
  takes it, and coordinating a card does not hold it (that only keeps
  untargeted `/clear`s off); an open prompt or dialog still does. **A waiting
  line is addressed to a conversation** (`conv`): if the person clears the
  chat first it is not typed into the new one but handed back as one `⚠`
  line quoting each message (`chief.held_back_line`, `chief_held_line_returned`);
  one queued behind his own clear follows the successor. The lines are
  **durable** in `chief-lines.json` (`paths.CHIEF_LINES_PATH`, 0600, words
  only while they wait), read in `run()` and resumed from `_chief_pass` only
  while he is alive; a shutdown leaves the file as it was. The message is prefixed as coming from the Chief Agent
  (`chief.delegation_text`) and tells the delegate to ask nothing of the
  person. The delegation is remembered, and the delegate's answer travels
  back in a briefing naming the tab. Diary `chief_delegated`, `kind`.
  **`replaces: true`** (needs a `tab`, else refused: "name the Lead whose
  hand-offs this replaces") is a changed decision. His hand-offs still
  waiting for that tab (`kind: handoff`, tied) are taken back and quoted in
  the answer (`_chief_withdraw`); the person's queued answers, card
  milestones and untied work stay. `chief.REPLACES_LINE` follows the
  standing head, and a message too long with it is refused whole before
  anything is withdrawn (`message_room(target, replaces=True)`). A free
  Lead gets it at once. Otherwise it goes to the **front** of the line with
  `now`, and is typed **mid-turn** (`_delegate_mid_turn`): Claude Code
  reads a typed line at the next tool boundary. Never over a permission
  prompt, a question or unsent words in the input box (it waits, first in
  line), never into a tab stopped
  on its usage limit; a typed-but-not-sent line is never typed twice; a
  `/clear` hands it back. Its report counts only once the turn has stayed
  over for `ANSWER_SETTLE_SECONDS`, so the old turn's last words are not
  taken for the new answer. Cards that tab coordinates quote the change
  first (`chief.replaced_brief`), and so do their milestones still waiting
  in the line (`chief.rebrief_milestone`). A hand-off of his still waiting on
  that tab's `/clear` or opening is taken back too and the new one takes its
  delivery, so a failed clear re-routes only the new words; one being typed
  at that moment is named in the answer instead. Like any hand-off it settles
  no queued question unless it carries `answers_question`. Measured as `chief_handoff_replaced`
  (`withdrawn`, `how`, `seconds`).
  Each waiting line is `{text, at, conv, target, label, tied, kind, card,
  now, withdrawn}`; an older file's lines read as hand-offs or milestones by
  their first words.
- **`dark_army_review_merge`** (`chief_review_request`) is
  `review_merge_card(card_id)`: the person's Review & merge press, with its
  gate, its line and its helper. One Claude helper reviews the card's
  branch, repairs BLOCK and FIX findings and merges on `VERDICT: SHIP`; a
  STOP, a conflict or a failed check stays the person's. The verb stays
  his, but his brief does not press it: by design he hands Review & merge
  to Lead Agents with `dark_army_delegate` (*He decides on Review & merge*).
  **Lead Agents presses it**: the
  daemon's gate (`_may_review_merge`) lets Bob and every Lead Agents tab on
  Claude through and refuses Support Agents and every other session (20 Dec
  2026: the gate once let only Bob through, so the hand-off had no hands).
  Presses on one project wait in its line exactly as the person's: one card
  at a time, or two unrelated ones reviewed side by side in Dark Army's own
  checkout (`docs/card-worktrees.md`, *Review and merge*). Diary `chief_card_reviewed`, whoever pressed.
  Its second form, `card_ids` (two to four) with a `reason`, joins finished
  cards into one review and one landing (`review_merge_batch`; each card is
  followed and logged as a single press is). It is for cards that change the
  same code: unrelated cards pressed one by one are reviewed side by side and
  land together by themselves (*The merge train* there). Exactly one of `card_id` and
  `card_ids` (`docs/card-worktrees.md`, *Several cards as one review*).
- **`dark_army_done_card`** (`chief_done_request`) is the person's own Done
  press on a named card, lent to Lead Agents for the Chief Agent's
  hand-offs (20 Dec 2026: a delegate asked to close a card had only
  `dark_army_close_card`, which reaches the caller's own card alone, so the
  hand-off had no hands). The gate is the card's own permission
  (`_lead_may`, *What a hand-off may do*): a Lead Agents tab on Claude that
  holds the card, or is in a turn that may press it. Bob himself, Support
  Agents, a Lead Agents tab with no right to that card and every other
  session are refused, and keep the old limit. The move is
  `update_card(card_id, {"column_name": "done"})` — the merge-move refusal,
  the diary's `card_done`, the wrap-up that closes a live session and the
  worktree release, exactly as a person's press — and, like that press,
  stamps no `closed_by`. The `note` (required, ≤ 400 characters) and an
  optional `manual_check` (≤ 1,000) land on the card's thread as Dark
  Army's notes (author `bob`). A card already in Done is refused. What a tab
  holds survives a Dark Army restart; the waiting-for-a-report record does
  not. Diary `chief_card_done`
  (`manual_check`, a bool).

- **`dark_army_speed_up`** (`speed_up_request`) speeds one project up for a
  while on the person's quoted word (`persons_word`) and ends it on `stop`:
  the project's limit rises to at most six, its Prep cards without a plan are
  planned while others build, and every extra place obeys the load ceiling,
  the budget share and the usage limits. Nothing running is ever stopped, and
  a restart ends it. The record, the holds and the wind-down are
  `docs/speed-up.md`; a start queues a `⏩` line and an end a `⏹` line for his
  next briefing (`_chief_note`).

## Cancelling a card

**`dark_army_cancel_card`** (`chief_cancel_request`, `daemon_chief_cancel.py`,
`card_id` and `persons_word`, both required, Claude only, listed last) is his
alone: `CHIEF_ONLY_REFUSAL` for any other session, `WORD_REFUSAL` without the
person's words (cut to `MAX_WORD_CHARS`). The kill switch does not stop it: it
only ever ends work. The session is proved by the channel's secret, and the
channel waits `CANCEL_CALL_TIMEOUT` for the answer. Dark Army looks at the card
again at that moment and does one thing per look, at most four looks; a second
cancel of the same card while one runs is refused.

| The card now | What happens |
|---|---|
| merged | refused: cancelling cannot undo it |
| merging, in a merge line's batch, or in review / approved | refused, nothing stopped |
| a goal or loop card In progress | refused: pause it by moving it to Backlog |
| part of a batch with a member still waiting in Backlog, or with its own agent live | refused, naming how many cards share the agent |
| its planner shared by a planning batch, a sibling still being planned with no session yet | refused, naming how many cards share it |
| its agent (or planner) named by another card | refused, naming how many cards share it |
| queued, or waiting for Review & merge | `unqueue_card`, look again |
| starting, with no session yet | waited for, at most `CANCEL_SETTLE_SECONDS` (20), then refused |
| running, or being planned | the agent is stopped, look again |
| anything else | put down |

**Stopping** reads the session again right before the act, closes its terminal
(`_close_session_terminal`, never as the person's own press, which would file
the card Done), falls back to `stop_session_recorded` where it owns no window,
and waits at most 10 s for the process to go; if it does not, the card is left
as it is. A process that cannot be read (macOS raises `SystemError` from
`cmdline()` on an exiting one) is not yet known: it is looked at again, never
read as gone, and a signal that could not read it first is tried again. An open permission prompt is not answered: it ends with the session.

**Put down** is one `reset_card` write: Prep, no session, no queue place, no
`start_when_planned`. The plan, branch and folder stay, and no commit is made
for the stopped agent. The thread gets "Cancelled by the Chief Agent on your
word: …". The diary keeps the words under `persons_word`, which no reader gets.
A finished batch card with no live agent keeps its batch mark and is cancelled
like any other. For a card with a branch of its own, the answer to him says what
it was, that nothing was merged and what is left of the branch, and the note
ends "Nothing was merged." A card with no branch ran in the project folder, so
neither says nothing was merged: for a Done card, anything it committed is
already on that folder's branch and nothing was undone; for a card whose agent
ran, its edits stay in that folder.

**Not taken up again.** The id goes into `cancelled` (`{card id: epoch}`, the
newest 64, in `chief-lines.json`, `{}` when absent, ignored by an older build).
The idle-Lead line, the question-queue card sweep and a speed-up's planning
leave those cards alone until a card leaves Prep, is refined or is deleted: a
press by anybody takes it up again. A goal's card keeps its `goal_id`; its
pilot may move it back, and the thread note says why it should not.
A `ready` item naming the card (a plan to start, a merge, a design) leaves the
person's question queue with the cancel.

**The Lead following it is told at once**: the coordination record and the
card's waiting milestones are dropped, and one `cancelled` milestone goes first
in the Lead's line, typed mid-turn. A full line does not refuse it: it sits
over `chief.MAX_QUEUED_PER_TAB`.

## Changing what a card waits on

**`dark_army_change_waits`** (`chief_waits_request`, `daemon_chief_waits.py`,
`card_id` and `persons_word` required, `add` and `remove` lists of card ids or
exact titles, Claude only, between `dark_army_speed_up` and
`dark_army_cancel_card`) is his alone, on the person's quoted word, proved by
the channel's secret as a cancel is. **All or nothing**: refused with nothing
written for no name, a list or name that cannot be read, more than `board.MAX_BLOCKERS` names in either list or in
the result, a name in both, an unknown or ambiguous name, the card itself, a
`remove` not on the list, an `add` in Done (one whose work is not merged yet is
refused in those words), a loop, another project, and a card
In progress, in Done or having its folder made. A stored id may be removed though
its card is gone, and a link nobody named is kept. The card is
read again just before the write, so one that has since started or finished is
refused, and the write is `update_card`'s with the revision read at the start,
so a person's change in between is refused. **It starts and queues nothing**: a
queued card with nothing left to wait for starts when its turn comes, where
starting queued cards is switched on. A goal's autopilot, a batch or a plan set
to start once planned may start a card that is not queued, and his answer says
so. The thread gets "Waits on changed by the
Chief Agent on your word: …" with what was added and removed; the diary keeps
the words under `persons_word`. His answer names what the card waits on now,
and says when the plan's `Depends on:` line still names a removed card that is
not finished, since a new press of Start reads that line
(`docs/card-dependencies.md`).

## What a hand-off may do

On the person's word (20 Dec 2026), a Lead Agents tab working for Bob may
make every press the person makes, through one tool,
**`dark_army_handoff_action`** (`handoff_action_request`,
`daemon_handoff_verbs.HandoffVerbsMixin`). Each action calls the very
method behind the person's own press, so its guards are re-checked at the
moment it fires and it gets nothing the press would not.

### The permission belongs to the cards

A card action is allowed **per card** (`lead_permission.py`, the pure rules;
`daemon_lead_permission.LeadPermissionMixin`). The record that says Bob waits
for a report (`delegations`) is a different thing: it ends at the first
report, and the permission does not. `dark_army_delegate` takes `cards`
(required: full ids or unique prefixes of at least 8 characters, at most 12,
`[]` for none; an unknown, ambiguous or finished card refuses the whole call;
none for `support`). The permission is given in `_delegate_send`, only after
the line was typed, to the tab that got it, on that tab's own terminal; a
card handed to another Lead moves, with its coordination. The result says who
holds what, and names any open card the message mentions but does not list.
A card the Lead files (`dark_army_add_card`, the channel proved) while it
works on a hand-off, answer or milestone is held too, for six hours and until
the person types into the tab. At most 24 held cards a tab and 96 in all
(*A full Lead*, below). The records
are `grants` and `work` in `chief-lines.json`, so a restart, a `/clear`, a
returned helper or a long queue wait ends nothing; Dark Army replacing its
own Lead terminal (an account hand-off, a main tab on an older brief) moves
them, and a tab closed and opened again inherits nothing. A `/clear` in the
same tab keeps them, so a card held or coordinated no longer stops a fresh
start (*A new job starts afresh*).

**A full Lead** (22 Dec 2026: twelve cards onto a Lead holding 22 let ten go,
one unnamed `⚠` line each). A `mission` hand-off whose cards would not fit is
**refused whole**, before anything is given, queued, cleared, opened or typed
(`lead_permission.would_drop`, the same order the drop uses). The answer names
the cards that would go and which Leads have room, or says a new Lead has.
Hand-offs already on their way to the tab count (in its line, waiting on its
`/clear` or opening, being typed); with `replaces`, the ones it withdraws do
not. Cards the tab already holds and finished cards never cause a refusal, and
a `takes_back` in the same call has already made room. With no `tab`, only a
Lead with room for the whole list is picked (the list is never split), else
one more is opened, else the call is refused.

The limit can still be passed later (a waiting line landing in a tab that
filled, a card the tab files or presses, the limit over all Leads). The check
is then made **once per hand-off**, and cards go in this order, oldest first
in each: finished (silently), a take-back the person has typed after (it holds
nothing), waiting, queued, then being built or waiting for its merge. A
take-back the person has not typed after still refuses that tab's direct
Start, so it counts towards the 96 and goes only when nothing else is left;
it is never named as a wanted card. `chief-lines.json` is
written and read back in that order too, held cards by age alone because the
file knows no stages. Only still-wanted cards are
named, in **one** `⇠` line: the first five by title, the rest by short id, and
who has room, at most 640 characters (the rooms go first, never a name).
Measured as `lead_handoff_overflowed` (`outcome` `refused` / `let_go`,
`count`, `leads_free`).

`lead_permission.decide`, the first row that fits:

| Case | Answer |
|---|---|
| not a Lead tab on Claude | no |
| the start switch is off | no, `switched_off` |
| the card was taken back from this tab | no, `taken_back` |
| the tab holds the card on this terminal, not finished | yes, `handed` |
| the turn is a milestone for this card | yes, `milestone` |
| the turn is a hand-off with no `cards` field (a tool list older than the field), or a queue answer nothing took back | yes, `turn` |
| the card is finished (Done with nothing left to merge) | no, `finished` |
| anything else, a hand-off listing other cards included | no, `not_handed` |

`_lead_may` is synchronous and asked after the last read before the press. A
followed press in a `turn` on a hand-off with no `cards` makes the card held.
A milestone typed into a turn still unanswered keeps that turn's rights and
adds none. `start` still answers a card that was not handed, as the person's
own word in the tab (below), except a card taken back from it until they type.

It ends at once when: the card is finished and merged, or removed (the sweep,
`_permission_sweep`, in the briefing pass; the store decides removal); Bob
takes it back (`takes_back`: ids, or `["all"]` with `tab`, which also covers
what is still on its way there and ends that tab's live hand-off; it acts at the
call, whatever becomes of the message, stops no run and tells another holder
with a `taken_back` milestone) or cancels it; he hands it to another Lead; the
person switches off Dark Army's right to start work (`board_dispatch_changed`,
which also revokes every live hand-off; switching on brings nothing back); or
the tab has been gone for `DELIVERY_WAIT_SECONDS` after the terminals are
connected (one `⚠` line naming the cards still open).

**Verbs that name no card** (`deploy`, `rebuild`, `enroll`, `unenroll`,
`setting`, `delete_done`, `hide_live`, `order_merges`, `deploy_stop`, `deploy_note`,
`deploy_answer`) never read the records: they need a
hand-off being worked on now (`_carries_chief_handoff`), and deploys, clears,
the guarded settings and the `send:restart` / `send:quit_app` rows the
person's quoted word as well. `rebuild` alone also takes
`standing_decision: true` in the word's place (*He decides on Rebuild &
restart*).

A refusal says what is missing and what to do. For a card never handed, Dark
Army asks **Bob**, not the person: one `⚠ … tried … without holding it` line,
once per tab and card until a hand-off reaches the tab, only for a tab that
has been handed work. The ask grants nothing.

A permission rule that keeps asking is another `⚠` line that is his to
settle: `docs/goal-readiness.md`, *An ask row that also stops reading*.

| Action | The person's press it is |
|---|---|
| `start` / `start_new_tab` | Start / Start in a new tab: `dispatch_card` (`dispatch.guard` under `_dispatch_lock`, the kill switch, the parallel limit, the plan gate) |
| `refine` | Refine: `refine_card` |
| `edit` / `priority` | the card sheet's Save: `update_card` with `title` / `summary` / `prompt`, or `priority` 0–100 (a string), in any column |
| `remove` | Delete on a Prep or Backlog card: `delete_card` (its live-run refusal) |
| `attach_plan` / `attach_report` | the attach verbs' path checks and store writes, on a named card (a plan on Prep only, a report on a running scout only) |
| `review_only` | Review: `run_card_review` |
| `order_merges` (`card_ids`, `reasons`) | no press of the person's: one project's finished cards, first to merge first, pressed or not, with a few words each on why they wait (`reasons`, beside `card_ids`, shorter is fine, 80 characters); placed cards nobody pressed and not named keep their places behind the named ones; an empty list clearing the hand order in every project (`set_merge_order`); a card that leaves the line while the list is checked refuses it; a card being reviewed or landing, one that is not finished, merged or stopped, a repeated id or two projects refuse the call. It starts nothing (`docs/card-worktrees.md`, *Review and merge*) |
| `message` / `answer` | Message and Answer: `message_card`, `answer_card_decision` with the card's own parked question as the echo. `message` takes `target`: `building` (the default, the card's live session) or `review` |
| `pick` | a pick in the pop-up the session building or planning the card is stopped on: `answer_questions` with its own id (`picks`, 1-based, one list per question) |
| `close` | Close: `close_session_terminal(by_person=True)` on the card's session (refused while a permission prompt is open) |
| `request_start` | `ask_start` as Lead Agents' main conversation |
| `unqueue` | the board's *take out of the queue*: `unqueue_card`, start queue only (a card not queued, including one waiting in the Review & merge line, is refused); hand-off only |
| `reopen` | the person's Reopen with their words: `reset_card` to Backlog with `change` (their words whole, at most 3,900, refused rather than cut); needs `persons_word`; a finished card with an unmerged branch only, refused once merged or while its merge or a Fix helper is under way, judged again as the write fires; a card note records it, and it starts nothing |
| `goal_limit` | no press: how many cards one goal may file (`card_limit`, 40–100, 40 puts it back), on a handed goal card that is unfinished and no standing loop: `set_goal_card_limit`; needs `persons_word`, never `standing_decision`; touches no pilot |
| `deploy` | Deploy: `start_deploy` (push, tag, GitHub release and the TestFlight upload are its steps) |
| `deploy_stop` (`root`, `run_id`) | the person's Stop on a running Deploy's session: `stop_session_recorded`; no quoted word; a wrong or missing `run_id` is refused with the live one |
| `deploy_note` (`root`, `run_id`, `text`) | no press: one line typed into the running Deploy, marked as no answer; no quoted word; refused over a permission prompt, a pop-up or a draft |
| `deploy_answer` (`root`, `run_id`, `text`) | *Repair and push* or *Leave it red* on a red test's question: only the tab and terminal that pressed that Deploy, only while it waits (`docs/deploy.md`, *A red test after the push asks first*) |
| `rebuild` | Rebuild & restart: with `persons_word`, `request_rebuild` (refused mid-merge; installs and restarts); with `standing_decision: true`, `request_standing_rebuild` (*He decides on Rebuild & restart*) |
| `enroll` / `unenroll` | Settings' Enrol / Un-enrol: `enrollment.enroll` / `unenroll`, then the rail |
| `delete_done` | Clear done in one project: `clear_done_cards(count, token, root)`. Deletes for good; needs `root`, `persons_word`, `expected_count` and `expected_token`, and a call without the true ones is refused with the project, the count, the number under Live and the current token. No every-project form |
| `hide_live` | Clear <project> in Live: `clear_live(root)`. Hides only, deletes nothing; needs `root` and `persons_word`. No every-project form |
| `setting` | any Settings row, by its id in `GET /api/settings-list`, pressed by the panel through the row's own code (`setting_asks.press`, `SettingsPressWatcher`, `SettingsActions.pressRow`): a switch or an agent pack kind's tick goes to `on` when given, else flips; a row that asks (the kill switch, a removal) opens its question on the first press and a second press answers it; a submenu heading and the desk key are refused, as is the person's own switch for the Chief Agent's Rebuild & restart, and the Deploy's repair switch (`deploy_repairs`), word or no word |

`goal_limit`, `reopen`, `deploy`, `rebuild`, `delete_done`, `hide_live` and every row on the Security,
Devices and Advanced pages, Restart, Quit and the kill switch also need
`persons_word`, the person's words quoted, written to the diary
(`handoff_action`) and never sent anywhere: `event_log.PRIVATE_DETAIL_KEYS`
keeps it in the file and out of every entry a reader gets. His diary kinds
(`chief_briefing_sent`, `chief_card_started`, `chief_card_reviewed`,
`chief_card_done`, `chief_delegated`, `handoff_action`,
`mission_tab_opened`) are in `event_log.KINDS`; until 21 Dec 2026 they were
not, and every one was refused. Still the person's, on no
action: answering a permission prompt, merging by hand and killing the pty
broker. Measured as `handoff_action_used` (`action`, `outcome`
`done` / `refused` / `not_held`, `via` `handed` / `turn` / `milestone` /
`direct` / `live` / `none`).

*A setting the person asked for* (24 Dec 2026, the person's word): asked to
change one, the Chief Agent does not send them to Settings. He delegates with
`dark_army_delegate` (`target: "mission"`, `cards: []`), naming the row id
from `GET /api/settings-list`, on or off for a switch, and the person's words
quoted. The Lead presses it with `dark_army_handoff_action`, action
`setting`, reads the list again and reports the value it then shows; if that
is still the old one, the answer is that it did not change. Only on the
person's word, never on his own idea. The press does not check where the
person's words were typed, so a change asked for from a paired phone is handed
on the same way. The Security, Devices and Advanced pages, Restart, Quit and
the kill switch need `persons_word`, and the desk key and the switch for his Rebuild & restart are still refused. A row
the list does not hold (a long list is cut short) cannot be pressed, and he
says where it sits.

**A build Bob hands down goes through a card** (21 Dec 2026, the person's
word, corrected the same day). When Bob hands a change down to be built —
"implement it directly from here" included — the Lead Agents tab only
plans and coordinates: it writes the plan (`/buildidea`), files it or
attaches it (`attach_plan`), presses `start` itself on the person's behalf
so the build runs as its own card session in its own worktree
(`dispatch.guard` under `_dispatch_lock`, as the person's Start), answers
the card's questions and presses Review & merge when it is done. It
never edits product code in its own tab on Bob's hand-off; its own edits
there stay board chores, reviews and rule or brief changes. It says "I'll
start it and follow it through", never that Start is the person's press; a
refusal (the parallel limit, the kill switch) is one line, and the card
waits in the queue. **What the person types straight into a Lead Agents
tab is theirs**: that tab may build it right there, as before, and may
press Start too — `start` and `start_new_tab`
(`daemon_handoff_verbs.DIRECT_ACTIONS`) also answer a Lead Agents tab on
Claude with no hand-off (`_may_start_directly`: never Bob, never a Support
Agents tab), the same `dispatch_card` and guards, with no coordination
recorded. `dark_army_request_start` is left for a person who wants to press
Start themselves.

**The exception is a fast track**, which Dark Army itself lands: a small change
a Lead Agents tab starts with `dark_army_fast_track`, on the person's typed
request or a handed card with their words quoted, made in the card's folder and
never committed on main by the Lead (`docs/fast-track.md`).

**The Lead Agents tab coordinates the card it was handed** (21 Dec 2026,
the person's word). A card a Lead Agents tab presses something on while it
carries Bob's hand-off — any `dark_army_handoff_action` card action but
`remove`, `close`, `request_start`, `unqueue` and `goal_limit`, or `dark_army_review_merge` — is
recorded as coordinated by that tab (`_chief_coordinate`,
`_chief_state()["coordinating"]`, kept in `chief-lines.json` so a restart
keeps it, `chief.COORDINATE_TTL_SECONDS` since the last milestone, dropped
when the card is gone or its merge has been told). A queued `start` is
followed too, and so is a start pressed in a turn Dark Army itself woke
(nothing the person typed since its last line into the tab), which gives no
right to any press beyond the person's own Start (a milestone for that card
later gives rights on that card only). Each such press answers `chief.WAKE_NOTE`, only
while Bob is alive, and a Review & merge with nothing to merge neither
coordinates nor promises a wake. `_forget_session` drops that session's
`handed` and `nudges` marks. Each
briefing pass (`_coordination_pass`) then hands the card's milestones to
that tab through its delegate line (`_delegate_queue`, the text
`chief.coordination_text`), not to Bob:

| Kind | When |
|---|---|
| `decision` | a routine question parked on the card (`decision_question`, unanswered); the tab answers with `answer` |
| `planned` | a coordinated Prep or Backlog card's plan arrived; the tab presses `start` if its hand-off asked for the build |
| `finished` | the card moved to Done, not yet merged; the tab presses Review & merge at once, unless it was told to hold it |
| `stopped` | In progress with the run `ended`, or a new `dispatch_error`, unchanged for `STOP_SETTLE_SECONDS` (15) |
| `merged` | the card's branch merged; told once, then the record is dropped (no `⇢` line: Bob gets `⤴`) |
| `merge_stopped` | the card's `merge_stop_mark`: a conflict, failed checks, unsaved edits, any other block, a goal's spent tries or a STOP, once Dark Army has stopped trying (no `⇢` line: Bob gets `⛔`). A review that ended with no verdict is named (a usage limit, no verdict, or a slow test line) in place of "blocked" |
| `limits_stopped` | the limit on tests alone stopped it (`merges.limits_only`: a STOP reading `refused` or `changed`, or a red merge check on the limit), in place of `merge_stopped`. The first time the tab presses Review & merge once more, and that review starts by taking tests out; from the second it presses nothing and reports what could be its own card (`limits_sent` on the record, kept in `chief-lines.json`). No raise, no question (no `⇢` line) |
| `cancelled` | the Chief Agent cancelled the card; told once, first in the line (no `⇢` line) |
| `taken_back` | the Chief Agent took the card back from a tab other than the one he addressed; told once, first in the line (no `⇢` line). It gives that tab no right to the card, whoever holds it by then; a new hand-off of the card to that tab drops it, and a hand-off to another tab drops the milestones still waiting for the old one |
| `merge_first` | the person pressed Do next on a card this tab holds and nobody has pressed: told once to press Review & merge as soon as what held it is over, with the reason given, and only while the card still waits for that press; it starts nothing by itself |

A record's marks are written only once the tab's line took the milestone,
so a full line loses nothing; it is handed over on a later pass. A stop that
leaves the card is forgotten after that publish, Chief Agent alive or not
(`_chief_forget_stops`), so the next one, even alike, is told again. A record
that says `approved` is left alone while the card is approved or under
review; recording a new STOP still clears it (`_chief_review_stopped`).

**The board names that Lead** (`lead_label` on a board card: text, at most 40
characters; `_compose_card_leads`). It is the name the Lead pool gives the tab
now, never the `label` stored on the record, and it is sent whether or not the
Chief Agent is alive.

| Case | Card |
|---|---|
| An open Lead tab follows it (a queued card included) | `"lead_label": "Bravo"` |
| Nobody follows it | no key |
| The tab is closed, or was closed and opened again | no key |
| The record is older than `chief.COORDINATE_TTL_SECONDS` (48 hours) | no key |
| The card is merged | no key |

The daemon composes the names on the loop, at each board publish and once per
full agents push; a name that moved with no card write publishes the board,
an unchanged one publishes nothing. **So the name can end while the work goes
on**: the record lapses 48 hours after its last milestone, and a card a person
started alone has none.

**How a client finds the Lead.** It compares without case, among open Lead
tabs only (never the Chief Agent's or a Support tab), in this order: the face
name on the Lead's row (`nickname`); the name the person gave the tab
(`mission.main_name` or `mission.tabs[].name`); `main tab` or `tab <id>`. The
first of the three with a match decides. No match, or two there, means no
Lead, never a guess. The client draws the Lead it found, **never the word
itself**. An absent key reads as empty.

## A Lead never waits inside its turn

A turn that loops on `sleep` for a card holds back every message to that
tab (22 Dec 2026: a changed decision read thirty minutes late). The briefs
say to end the turn, every press that leaves a tab coordinating a card
answers `chief.WAKE_NOTE`, and Dark Army wakes the tab at the card's next
step. The same rule covers timers (22 Dec 2026: 134 Lead wake-ups from their
own timers and schedules): no background watcher, sleep command or scheduled
tick for a card or a merge, and a schedule whose cards are all merged or gone
is deleted by the Lead that made it. Only something Dark Army cannot see (a
GitHub run) gets one background command. Where one waits anyway: a Lead Agents tab holding a line of Bob's,
while Bob is alive, whose open `Bash` call (`background_watch.open_command`)
has run over `LEAD_WAIT_SECONDS` (60) and is a wait (`chief.is_wait_loop`:
`sleep` inside a loop, 60 s of sleeps, or `gh run watch`; a build or a test
run is not, and a command past `MAX_WAIT_COMMAND_CHARS` is not read) is typed one fixed line (`chief.lead_wait_nudge`) telling it to
end the turn: once per tool call, at most `MAX_LEAD_NUDGES` (3) per
hand-off, never over a prompt or a question. The transcript tail is read on
the executor at most every ten seconds per tab. Measured as
`lead_wait_nudged` (`held`, `minutes`, `nth`).

The text quotes the hand-off the tab took the card on. A card's question is
in it only when marked routine (*A card's question goes to its Lead first*);
every other one is the person's and stays a `⏳` for Bob to tell them. A
marked one that turns out critical goes up as a closing **Question for the
Chief Agent:** block, which reaches Bob as a `❓` line. A question so handed
is left out of Bob's `⏳ NEEDS YOU` lines; he gets one ordinary `⇢` line
(`chief.coordination_line`) instead. A tab that is gone hands nothing. A
coordinating tab is not free for Bob's untargeted hand-offs
(`_delegate_free`) only while a card needs it now (`_coordination_holds`: a
question routed to it, a card unknown to the board, an unanswered question, or
its session waiting on the person); a quiet card crosses a fresh start with
the Lead's note. The routing runs only while Bob is alive, inside the briefing
pass: it is part of the daemon's seventh place of acting, not an eighth.
Measured as
`lead_coordination_routed` (`kind`).

Every other channel verb is pre-approved for him and re-checks its caller as
Lead Agents' verbs do: `_is_mission_session` counts his tab.

## A card's question goes to its Lead first

**Only a question its agent marked routine**: cheap to change later, no money,
nothing deleted or published, no security, secret or permission; when in doubt
the agent leaves the mark off. Two shapes carry the mark. A parked question:
`dark_army_needs_decision` with `mark: "routine"`, stored as
`cards.decision_mark`, naming the question's own words and counted only while
the session that parked it holds the card (`board_queue.decision_marked`). A
pop-up: `AskUserQuestion` with the header `Routine` (any case) on **every**
question (`lead_route.dialog_routine`): its id known, nothing cut at a cap,
fewer than `MAX_QUESTIONS` questions, and the word screen passing every
question, option and description. Every other question is the person's: an
unmarked or half-marked pop-up, a plain stop, a report that ends on a
question, a permission prompt, an unknown mark, Codex and Grok. The one
exception is an unmarked pop-up that only asks for a higher test limit
(`lead_route.only_raises`: every asking sentence asks for that raise, the rest
and each option and description are about the change): it goes to a Lead too, its answer fixed at no.

**A second guard.** `lead_route.screen_text` reads a marked question's words:
money, deleting, publishing or security (or a text at the board's cap) keeps it
the person's. It only ever sends more to them.

**Which session is on a card.** `lead_route.card_session` is the one lookup of
the card/session join for a Lead's acts and the route, and answers `(session,
run)`: `plan` for `refine_session_id` on a Prep card, not a goal, whose
`refine_state` is `live`; else `build` for `session_id` (any column, so a
repair on a Done card still works); else nobody. `refine_session_id` alone
proves nothing: attaching the plan keeps it. A planning card's agent is
reached by `pick` only (the judge refuses every other act, the quoted one
too), so `message`, `answer` and `close` answer
`PLANNING_PICK_ONLY_REFUSAL`, and a card with nobody on it
`NO_SESSION_REFUSAL`. A parked question is only a building session's.

**The review as a target.** `message` with `target: "review"` reaches the
session reviewing or merging the card (`_consults`, purpose `review` or
`review_merge`, neither ended nor answering), never a guess: with none it is
refused. The card's link does not name it, so a `building` message to a card
whose link is not live is refused too, and says so when a review is at work.
The Fix helper, an Ask helper and a planning agent are no target.

`_lead_route_open` (a parked question, from `flag_decision_by_session` before
the push) and `_lead_route_open_dialog` (a pop-up, at its `PreToolUse`, before
the state turns `waiting`) answer False on any doubt: exactly one card, either
an In progress one linked to the session or a Prep one it is planning, not
a goal; a turn the person did not start
(`state["turn_by"]`, `docs/session-state-contract.md`); no permission prompt;
no limit card; no other unmarked question on any card of the session; the
Chief Agent alive and the briefer running. **A session planning several cards**
(more than one of them, or one with a `batch_id`) is the person's: one pop-up
there covers them all, so it is not routed and no Lead picks in it (their own
quoted answer still passes). While open, the row carries
`with_who` (the Lead's name, then `Chief`), buckets as `sleeping` unless
working, nothing turns red or buzzes and `decision_due` is false. A pop-up's
idle reminder, companion permission event and a helper's tool call move
nothing; it closes when the session is working again, a new pop-up replaces
it, and one that times out is the person's at once. A parked question's own
stop stays quiet (`_lead_route_stop`) only when its closing words pass the
screen and ask nothing else.

A planning card's line adds that there is no plan yet and its notes are to be
read (`coordination_text(..., planning=True)`).

**Which Lead.** The card's coordinator if its tab is alive, else the Lead that
last answered this card in the same conversation, else a free Lead
(`_delegate_pick`), else the shortest line. The words are
`chief.coordination_text(..., routed=True)` (`own=False` tells a Lead that does
not coordinate the card to read the card and its plan first), queued with
`_delegate_queue(route=card_id)`: **no tab is ever cleared for a question**, the
line is tied, and it is never written to `chief-lines.json`. `_coordinates`
counts a routed tab, so no unnamed hand-off takes it meanwhile.

### What a Lead may press

One function, `_lead_may_deliver`, judges every `pick`, `answer` and `message`,
for a routed turn, a coordinator and the Chief Agent alike. A permission prompt
refuses all of them. Each refusal answers with the one sentence of its reason
(`lead_route.REFUSAL_WORDS`) and, where words were matched, quotes them; it
writes one log line (act, card, target, row, reason and rule, never the words)
and, for a message refused at the press, counts `lead_message_refused`.

| Act | Allowed only when |
|---|---|
| `pick`, the Lead's choice | the open pop-up is routine and is the one read at the press; the only act a planning card takes |
| `answer`, the Lead's words | the parked question is marked routine, its words are the ones read at the press, and the agent has asked nothing since (`asked_since`) |
| any of the three with `persons_word` and `question` | the person's own answer: `question` (12 characters or more, spaces collapsed) is found in what the agent asks **now**: the pop-up, the parked question or the standing stop's closing words. It may answer an unmarked question |
| `message`, a note | the agent is working or thinking. When its turn ended parked on its own background work (`_turn_parked_over`), `lead_route.question_open(..., parked=True)` also finds nothing open |
| `message`, work for a stopped agent | `lead_route.question_open` finds nothing open. A review is never sent work |

A review takes a note or the person's quoted answer, behind
`lead_route.REVIEW_NOTE`. `persons_word` on a `message` with no `question`
answers nothing: it goes with the note or work as *The person said: "…"*. The
Chief Agent's message is always of this shape. A review is judged on its own
state and cards, not on the builder's parked question, and a turn holding only
one card's question (a `route`) cannot reach the review: that takes a Lead
that holds the card.

A quote answers a pop-up of several questions only when `question` holds every
one of them, and a quote with a control character is refused. `pick` and
`answer` in the Lead's own words are refused while the turn is the person's
(`turn_by == "person"`), and no coordinator is handed the question then.

The first, second and fourth are also refused when the row is red or a route of
the session reached the person; every row but the quote is refused when **any**
card of the session holds a pending question that is not marked routine, and
when a new turn started since the press.

**Work for a stopped agent** is refused on: a prompt, pop-up or parked
question; a closing message that cannot be read, was cut or is not the
standing stop's (`session_stats.standing_closing`, below); a closing that leaves something open
(`lead_route.closing_match`); a usage limit or service error; and an earlier
question still open (`state["open_ask"]`).

**How the last message is found** (`session_stats.read_standing`). The record is
read from its newest line back to the last assistant record, which must hold
text and nothing but text and thinking. On the way only this is passed: another
agent's lines (`isSidechain`); a task notice that woke nobody; a compaction's
summary and a local command's records; a queue entry that is settled; and a
kind of record on the closed list `_QUIET_KINDS`. A notice woke nobody only
with all four marks at once: `origin.kind` is `task-notification`,
`promptSource` is `system`, `queueTranscriptOnly` is true and the words open
with `<task-notification>`. Settled means a task notice removed from the
queue, an `enqueue` of exactly those words, or a `dequeue` that has a notice or
a local record of its own. Everything else refuses: a record with `turnOrigin`
or `turnPromptId` (a compaction's summary carrying one refuses until the agent
writes again), any other `user` record, a tool call or a bare thought, a
message still waiting in the queue, a kind not on the list, a line that does not
parse, and anything more than 1 MiB back (`CLOSING_REACH_BYTES`).

**What leaves something open** is a sentence that asks the person or says it
is held for them, never a topic word: a report that says work was *merged into
main* asks nothing. In order: a `bob-tldr` or `bob-actions` marker or a
closing question block (`mark`); a question mark, or words that ask, an offer
("if you want") and a "please" included (`asks`); and, in the last 900
characters, words that say something is held for the person (`held`: theirs,
up to or for the person, needs them or an approval, "unless told otherwise",
"if so" or "if approved" beside an offer to act, a recommendation between
choices, a choice named and left standing ("the decision between A and B is
open", "approve or reject"), a "nothing is waiting" taken back by *except* or *apart from*, or by
a *but* whose remainder is about money, deleting, publishing or security), or
that a step about one of those four is left (`risky`, the word screen
`screen_text` over the sentences there: something *is needed*, or an "I'll
push" or "I'll remove", or a step named as next, remaining or not done yet). A finished report is read for all of that; one that
is not finished is also risky where the agent stopped before such a step, or
says something is still blocked, pending, missing or waited for (a wait on a
test run or a review does not count). The report's `**Asked:**` line, "nothing
is waiting on you" and a condition such as "if a step fails" are not read, nor,
for the held and risky words, what that condition leads to up to the sentence's
end, a semicolon, a dash or a "but" (an "if anything", or a bracketed "if", takes no later fact with it); a condition that names the person or an approval is. A parked turn is judged by
the marker and the question alone (`person_match`). `asks_anything` and
`screen_text`, which decide whether a Lead may *answer*, are unchanged.

**A running goal's pilot is read as a report** (`_lead_plain_pilot`: the bound
pilot of a goal that is on, with no decision parked on the goal or a step),
since its skill forbids it to ask in words. On an ended turn a `bob-tldr`
comment is words like any other, not a `mark`, unless it opens as an order
(approve, pick, choose, decide, sign off, give me, authorise, "permission
to", answer, select, allow, grant, provide, send me, go ahead, okay the …); a
"none has failed or is waiting for your decision" sentence that ends there,
with no exception after it, is not read; and nothing is `risky`. A question,
`asks` and `held` words, a `bob-actions` line and a closing question block
still leave it open, and a parked pilot is judged like anybody else.

`open_ask` is set by a stop that leaves something open, with the sentence in
`open_ask_words` and its kind in `open_ask_rule`; also by a pop-up the turn
ended over (its question), and by a stop whose words could not be read (no
sentence; read again after 2, 10 and 30 seconds, for the same turn, and only
while the mark is still as the stop left it). It is cleared only by the person's own turn, Dark
Army's launch, their answer handed on, or, for a goal pilot's stop that only
repeated one card's parked question, that card being answered
(`asked_on`, `docs/session-state-contract.md`); unknown counts as open. A card's
review keeps it like a card's own session. **A mark without its sentence is
rechecked once at start-up** (`_lead_recheck_open_asks`, after the board is
read, and not at all without one): the whole transcript is read, and the mark is cleared only when no ended turn ever asked anything.
It stays, now naming the last one that did; a file that is missing, cut, over
32 MiB, holds a pop-up call, a call that parked a card's question or an unreadable record, or whose last turn's words
cannot be read is left alone.

**A refusal quotes its match** as *It matched: “…”*, one line of at most 120
characters with angle brackets made `‹ ›`, in two places only: the reply to a refused press and the line
pushed to the Lead or Chief Agent whose words were dropped. It is never written
to the card's thread, a log, the diary, analytics, the steering journal or a
lane's returned text.

**The words Dark Army types** are its own first: *A note from <Lead>, not an
answer…* before a fact, *Work from <Lead>, not an answer…* before work, *The
person's answer, handed on by <Lead>:* and only the quote for theirs, *Answer
from <Lead>, not from the person:* before a Lead's answer on the card. A
Lead's answer is pushed as Dark Army's (`kind="fleet"`), never as the user's,
and the next run's brief does not call it the person's. A handed-on quote, the picks and the Lead's name go on the card's thread.

**A Lead's answer that did not arrive** is on the card all the same, so the
Lead's reply stays a success but says so: it did not reach the agent, why, and
that the person can send it again from the card (where the agent has ended,
that the next start carries it). The tab is credited and the card's thread
written only once the line was accepted. Sent again by the person it is still
the Lead's words; no Lead has Send again
(`docs/steering-queue.md`, *An answer on a card*). A failed or late answer
stands under the person's Needs you, and the Chief Agent gets one `⚠` line
about it (`answer_unsent_line`: title, project, short id and reason, never the
question or the answer), taken back if the answer arrives first. A note to an
agent whose card's answer has not arrived is refused `answer_unsent`, not
`question_open`.

**Judged again as it is typed.** The act carries a `lead` record (the Lead,
the row, the pop-up's id, the question's stamp, the turn stamp) in the
steering payload. `_message_card_now`, `_answer_questions_now` and
`_lead_answer_now` (which writes the card's answer inside the lane) judge it
again in the lane and once more just before the keys. Changed means dropped:
never held, never typed later, the Lead told, `lead_words_dropped` counted.
Words already on the input line are cleared when no dialog owns it; otherwise
the Lead is told *typed but not sent*. A
saved message replays with its record; one that cannot be read is dropped. A
Lead's act takes down only a red row raised for that same question. The
person's own presses and typing carry no record and are untouched.

**Narrow.** The delegation carries `route`; `_handoff_scope` is that card's id
unless the tab already coordinates the card. Such a turn may `pick`, `answer`
or `message` on that card and nothing else (`ROUTE_ONLY_REFUSAL`, ahead of
`DIRECT_ACTIONS`), holds no card right of its own (`_live_record` reads it as
none), and does not become the coordinator. A marked question that turns out
to spend, delete, publish, change what was asked or not be settled by the plan
or the code goes up.

| Event | Next |
|---|---|
| The Lead's `pick` or `answer` succeeds | closed |
| The Lead's `message` succeeds and the question stays open | `chief` after `UNMOVED_SECONDS` (60) |
| The Lead's turn ends on a **Question for the Chief Agent:** block | `person`, linked to the queue item |
| It ends on neither, or a later turn replaced its answer | `chief` |
| No Lead open, line full, tab gone or cleared, delivery refused | `chief` |
| `chief.LEAD_ANSWER_SECONDS` (600) pass | `chief`; an untyped line is withdrawn |
| The fifth route in an hour on one card session | opens at `chief` |
| The Chief Agent files it (`dark_army_queue_ask` with `card_id`) | `person`, linked to his item |
| `chief.CHIEF_ANSWER_SECONDS` (600) pass | `person` |
| He has been gone 30 s, at any stage | `person` |
| Not handed over after 20 s, or 60 s past its clock (the tick) | `person` |

At `chief` he gets one `⏳ NEEDS AN ANSWER` line (`chief.route_climb_line`),
sent again if his session changes; he hands it to a Lead with
`dark_army_delegate` or files it with `card_id`. An answer that arrives late
lands only while the Lead rule above still allows it; once the question is the
person's, only his own answer lands.

**The person, and an error.** His own turn, or a reply from Dark Army's reply
box (`note_person_reply`), moves every quiet question of the session to him.
The reply is noted in the steering lane once it arrived (`_steer_persons_words`):
one sent again or typed after a restart counts, one cancelled while it waited
does not. A
line Dark Army types itself (limit resume, goal wake, hand-off ask, a Lead's
message) is stamped where it is typed, so the turn it starts is `own` and
clears nothing; the stamp lapses `OWN_AFTER_STOP_SECONDS` after the running
turn ends, since a line taken mid-turn fires no hook. The person's own
words (a card message, a decision's answer, the reply box, Enter in a hosted
terminal) drop that stamp and a Lead's credit first (`_lead_person_words`), so
their turn is never read as a Lead's. The person's queued
answer waiting for a Lead is never withdrawn by a climb or a close, and a
restart turns it into a *not delivered* note to the Chief Agent. A `StopFailure` or a limit card moves the routes to
him too: an errored agent never reads *with* anybody.

**One item, one red row, one buzz.** Reaching the person raises the card
through `_raise_card` with `climbed: True` in the same step that queued the
item (`alerts._kind` reads it as a question, so the phone is not withheld as
finished); the queue item sends nothing. A session still working gets the buzz
with its card at the next stop. Answering or dismissing either the item or the
row closes the route and removes the other; a Lead's item answered goes back to
that Lead on a fresh clock, unless the row is also red for something else
(`person_only`, or the agent asked since); the Lead's hand-over stays bound to
that one card either way. A dismissed item is not filed again from the card. A route that reached the person is left out of his
`⏳ NEEDS YOU` lines. The card's link ending closes the route: a building
card still in work raises it first, and so does a planning one whose pop-up
still stands (plan attached, card dragged, planning ended or restarted).

**The tick and a restart.** `_lead_route_tick`, on `_snapshot_refresher`'s own
tick and apart from the briefing, raises what was never handed over or ran past
its clock, and any session whose saved `with_who` has no record. It raises a
card and types nothing: every line leaves in the briefing pass, the seventh
acting place. Measured as `lead_route_opened`, `lead_route_climbed` and
`lead_route_closed`; the first and last carry `run` (`build` / `plan`).

## A new job starts afresh

A Lead's conversation is meant to be about one job (the person, 22 Dec 2026).
The daemon half is `daemon_lead_fresh.py`, the pure rules `lead_fresh.py`.

**What a new job is.** A hand-off without a `tab` always is one. A named one
is one when the Chief Agent sends `new_job: true` (required in the tool's
schema; a call without it, from a session older than the field, continues).
`new_job` with `replaces` or `answers_question` is refused and nothing is
sent. A named tab that continued while holding none of the hand-off's cards
is said in the tool's answer.

**The order.** The job takes its place in the
tab's line (a waiting milestone or relayed answer overtakes it for
`FRESH_WAIT_SECONDS`). Once the tab can take words: with cards, one line asks
the Lead to write down where things stand (`lead_fresh.NOTE_ASK`, at most
`NOTE_WAIT_SECONDS`, else its last report stands in); then `/clear`
(`wrap_up_session` with a `still` check asked again in the steering lane); then
one hand-over line (`lead_fresh.handover_text`, `chief.HANDOVER_HEAD`: the
cards it still looks after and the note); then the job. A Lead with no
conversation is typed to at once. The cards, permissions and coordination are
kept under the tab, so they cross the `/clear`.

**When it does not happen.** For the person's tab, the Lead's own open
question, or a card waiting on an answer, the job is typed into the old
conversation at once; a note that ends on a question does the same. A
background watch, a rebuild or deploy the tab pressed, and an account move are
waited for up to `FRESH_WAIT_SECONDS`, then the same. Each gives one line to
him saying why. A clear that fails re-routes the job once, without the
hand-over.

**The person's tab** is one they typed in since its last hand-off, or one Dark
Army never handed work to. Their words are read from the Mac panel's and the
phone's reply and terminal doors and from the terminal stream
(`note_person_typed`; terminal replies and focus reports are not typing). A
message between agents, a timer's prompt and Dark Army's own lines do not
count. The next hand-off to the tab gives it back.

**A Lead with nothing left closes.** After `IDLE_LEAD_SECONDS` (ten minutes)
with no card held or coordinated, nothing waiting in its line, no report owed,
no question, no timer set in the last two hours, no watch, rebuild or move,
and nobody looking at its conversation, an extra tab is closed and the main
tab is `/clear`ed (`_lead_rest_pass`, only while he is alive; the ten minutes
start again after a restart; each act asks all of it again as it fires). The
person's tab stays. A closed Lead's last report is kept (`rested`), and a
hand-off naming it opens a tab with the same name and that report.

The record per tab (`leads`, `rested`) and a job on its way (`new_job` on its
waiting line, with its `handover` once the tab is cleared) are in
`chief-lines.json`, so a restart before, during or after the clear types the
job once, after its hand-over. An account hand-off carries the record along
(`_permission_move`, `carries`).

## The briefing

`ChiefMixin._chief_briefer` looks at the board snapshot and the agents
snapshot **only on a real event** (21 Dec 2026): each agents snapshot and each
board publish (`_publish_board`) wakes it (`_chief_nudge`, settling
`WAKE_SETTLE_SECONDS`), so a delegate's answer reaches him seconds after its
turn ends and a quiet machine sends him nothing, however long it waits. The
briefer keeps no idle clock of its own. One runs only while lines are gathered
(a refused typing is retried every `chief.TICK_SECONDS`; the holds of
`chief.due_at` run out) or a hand-off is settling
(`ANSWER_SETTLE_SECONDS`). The agents snapshot is still re-pushed on the
daemon's slow refresh (`SNAPSHOT_REFRESH_SECONDS`, `_snapshot_refresher`), and
each push is a look: that is what brings the time-based lines due (an idle
Lead, a run place held, a queue reminder); a look that finds
nothing new sends nothing. The event is cleared before a pass, and a pass
never wakes itself.
`chief.diff` turns what changed into lines:

| Mark | Meaning |
|---|---|
| ⏳ | a session newly waiting on the person |
| ＋ | a new card; a Prep card Start would refuse for want of a plan (`chief.needs_plan`: no `plan_path`, not a scout) says `no plan yet` |
| 📄 | a card that needed a plan now has one: ready to start |
| ▸ | a card started |
| ✓ | a card done |
| ⇄ | a card moved |
| ⚠ | a run turned worrying, or a finished autopilot step held for five minutes |
| ⇠ | cards a full Lead let go: his to hand over again, drawn quietly |
| − | a card removed |
| ↩ | a delegate's answer, a later report on the same hand-off, or the person's own answer already delivered |
| ❓ | a delegate's question for the person |
| ⇢ | a coordinated card's milestone handed to its Lead Agents tab |
| ⏳ NEEDS AN ANSWER | a routed question no Lead settled, his to settle |
| ⏏ | a card run holds a run place with no work (`Held run places`) |
| ⧗ | a message for a Lead has waited more than five minutes, and why (`Held lines say why`) |
| ⏸ | a Lead Agents tab idles while Prep ideas wait unplanned (`Idle Leads`) |
| ⏩ | a speed-up started (Dark Army's own line) |
| ⏹ | a speed-up ended, and why (Dark Army's own line) |

Lead Agents' own sessions and his own are left out of the waiting marks.

The lines are gathered and pushed as one `kind="fleet"` channel event into
his session — or, since his tab is not started with the channel flag, typed
into the terminal Dark Army hosts for him, the line Comm types into
(`_chief_deliver`); a refused line (a permission prompt or a question open)
stays gathered for the next tick.

**Four classes say how long a line may wait** (`chief.wake_class`, `chief.due_at`,
22 Dec 2026; `news` 28 Dec 2026). Everything gathered goes together when the
earliest class is due.

| Class | Marks | When it goes |
|---|---|---|
| `now` | `❓ ⏳ ⛔ ⧗ ⚠ ⏏ ⏩ ⏹ 💤`, the restart offer (`⟳`), and any mark it does not know | the pass that sees it |
| `soon` | `↩` (a Lead's answer) | at once when quiet, else `SOON_SECONDS` (120) after the last briefing, so answers that come close together are one |
| `digest` | `📄 ⇠`, a finished card he has to hand on (`✓ Ready for Review & merge`, `✓` with `no Lead follows it`), and a failed repair (`⤴ … fix did not land`) | `DIGEST_SECONDS` (600) after the last briefing |
| `news` | news that asks nothing: `⤴` (merged), any other `✓`, the rules line, the hour's reminder, a question taken back (`− … took back its question`), `⟳ Dark Army restarted at`, and a waiting report | `NEWS_SECONDS` (600) after it happened, whatever the last briefing |
| `ride` | `＋ ▸ ⇄ − ⋯ 🔍 ✔ ⇢ ⏸` (of `−`, a removed card), and `↩ The person answered` | with the next briefing; alone only after `RIDE_SECONDS` (an hour) |

One report takes a class its mark does not say: a Lead's answer to a merged
card's `merged` milestone (`chief.Riding`, noted `landed` on the hand-off
record) is `ride`, since the merge was told already. One that holds a closing
question is untouched, so is the report of a Lead that still owed an answer to
something else when the notice came.

**Which reports wait** (`chief.Waiting`, `_report_waits`, 28 Dec 2026). A
report is `soon` unless recorded facts say it asks nothing; the words are read
only for a closing block, which, like a routed question, means at once. So
does a card it names that has a stopped merge, a stopped run, an open decision
or a worrying run. Then it waits as `news`: where the Lead's helper is still
out behind a parked turn (a parked command alone is doubt); where it answers a
`finished`, `planned`, `cancelled` or `taken_back` milestone
(`quiet` on the hand-off record, set only when nothing else was owed there, a
real answer after a parked note included) and
the card is moving (for `finished`: under review, in the merge line, merged or
held; for `planned`: in progress or queued; a card off the board never); or
where it is a later report after a real answer (`answered` on the follow-up
record, never set by a parked turn). In a briefing a waiting report goes among
the answers, after those of every Lead that has a real one, never ahead of its
own Lead's earlier words. A turn that holds `confused` with `tool_snag` (a
command just failed, `_turn_snagged`) is still running: nothing it has written
is taken as a report or a withdrawal.

A line with no stamp is due at once. Old progress is folded as the briefing is
composed (`fold_progress`): of one card's `⋯ 🔍 ✔ ⤴` only the last stays, and
of the `⏸` lines only the newest. **Equal lines are one** (`fold_equal`):
lines with exactly the same words become one with ` (N times)`, whatever sent
them; the count adds up across briefings and held notes, survives clipping,
and is read off before a chat card parses the line.

**The room** is `BRIEFING_CHARS` (1,900) characters, under the typed line's
2,000, and at most `MAX_LINES` (24) lines (21 Dec 2026: 111 `−` lines made
every briefing too long to type). The `now` lines take their room first; then
come the `soon` answers (waiting reports among them), the `digest` lines, the
`news` lines and last the `ride` ones. Room is all the class decides there:
`digest` and `news` lines are read together, in the order gathered. The `now`
lines share the room equally, a shorter one giving its rest back, each clipped
to its share and never below `MIN_CLIPPED_LINE`. An answer goes whole, oldest
first; one with no room stays gathered, unchanged, and goes with the next
briefing, `SOON_SECONDS` (120) after this one. A shorter later answer rides
along where it fits, but never ahead of an older answer of the same Lead. Only
the oldest answer is ever clipped, in two cases: no `now` line is shown and it
does not fit even so, or it has already waited once at the front and takes the
room left. A `now`, `soon`, `digest` or `news` line with no room is not lost: it
stays gathered for the next briefing, and a `news` one is due `SOON_SECONDS`
later, not another ten minutes. A Lead's answer is quoted up to `ANSWER_CHARS`
(1,500). Only `ride` lines with no room are counted as "… and N more".

**The head** carries the full rules (`ASK_RULE`, and `ABOUT_RULE` with a `❓`)
on the first briefing to a session since Dark Army started and once every
`RULE_REPEAT_SECONDS` (three hours), recorded only after a delivery; in between
it is one short sentence, his brief saying the rest. Where the short
sentence shows more of the oldest answer than the full rules would, the short
one is said; the rules stay due and go with a later briefing.

Nothing is gathered or pushed while he is not alive, and the first look
after he appears is only a baseline, except for standing stopped merges:
each he was not told of gets its `⛔` line. What he was told is `stops_told`
in `chief-lines.json`, written once the briefing is delivered; with him
closed, a stop that stands in the person's Needs you leaves it, so it is told
to him on his return. A Lead's answer still held when his
tab is cleared or closed is kept for his next conversation, and so are a
waiting report, a `⇠` line and the three lines never made again (the hour's
reminder, a restart that worked, a question taken back; `chief.is_said_once`,
`_undelivered_answers`); the other gathered lines are dropped. An answer a briefing left, and every waiting report while it
is gathered, is also saved in `chief-lines.json` (`notes`), so it outlives a
restart of Dark Army and then goes with an answer's timing; the file keeps the
newest eight notes, dropping waiting reports before any answer. Diary
`chief_briefing_sent`, with `state` (`urgent` or `digest`), `count` (lines),
`kept` (answers left for the next briefing) and `kind`, the class that made
it due: `decision`, `answer`, `landed`, `news` or `progress`. This is the daemon's
seventh place of acting on a session (`docs/context-host.md`).

**Held lines say why** (`⧗`, 22 Dec 2026). The delivery task notes why it
cannot type a tab's line (`state["holds"][tab] = {why, since}`, memory only;
`since` moves when the reason changes, except between `loop` and `turn`, which
are one unended turn, and a delivery clears it).
`chief.held_why` picks the first that fits: `clearing`, `gone`, `prompt`,
`question`, `own` (a message Dark Army typed there is not sent yet; the line
names the sender: the Chief Agent, the person's chat or Dark Army), `draft`
(unsent words sit in the input box, a person's or, where Dark Army cannot
tell, it says so; both named only
where they are what blocks, the turn over or the first message replacing;
`docs/pty-broker-contract.md`, *A draft keeps apart*), `limit`, `answer` (the last answer not yet taken), `loop` (the
turn runs a wait loop, `chief.is_wait_loop`) or `turn`. The task notes `window`
itself: one of Claude Code's windows covers the box (same document). When the oldest message
has waited `chief.HELD_LINE_SECONDS` (300) he gets one line of class `now`, and one
more `HELD_LINE_AGAIN_SECONDS` (1800) later; a delivery starts a new spell. It
says how long, how many messages, why, the oldest's first words and, for `loop`
and `turn`, that a hand-off with `replaces` reaches the tab now. The same
reason, shorter, rides `Leads now` and each waiting item's `why` on the Mac and
the phone. It types nothing into any session.
A tab with a draft is not free and not ready, so untargeted work goes to
another Lead; a named one, a new job, a milestone and a relayed answer wait
in its line and are typed once the box is empty. Work handed back after three
hours of this says the box held unsent words, and whose where that is known,
not that the tab stayed busy. **"handed to" means seen to be taken.** A line
typed and not confirmed answers "typed for …, not confirmed yet; Dark Army
watches it and tells you if it was not taken" (or that it cannot read the chat
box), and one later never taken is cleared and told as one `⚠ … did not get
your hand-off` line, to be handed over again (an answer or a card notice is
named as that, and a routed question climbs instead) (`chief.handed_words`,
`lost_line`; `docs/pty-broker-contract.md`, *A typed line is the words, then
Enter*). A
hand-off waiting on a `/clear` or a new tab's opening is never dropped for a
draft: past `DELIVERY_WAIT_SECONDS` it goes first in that tab's line with its
hand-over, under the same three hours.

**Idle Leads** (`⏸`, 21 Dec 2026). A Lead Agents tab on Claude is idle when
its turn is over (`_delegate_ready(addressed=True)`, a parked turn included),
nothing of his is pending, taking, queued or delegated to it, and no card it
coordinates has a session waiting on the person. After
`chief.IDLE_LEAD_MINUTES` (10) of that, and only while Prep cards with no plan
exist (`chief.unplanned_prep`: the top three by priority), the next briefing
names the tab, those cards and the run queue's length once per idle stretch;
the stretch re-arms only after the tab has worked again. The line is an offer
for his reply's numbered steps: planning (`/buildidea` through `dark_army_delegate`),
never a Start. `chief.due_spells` holds the bookkeeping, in memory only.

**Only open projects, never while a queue is full** (22 Dec 2026, the person:
"those projects are not opened and iwe are not running them"; "if que is full
- it should not look t oother projects or cards"). Only cards of the board's
open projects (the published `_board_state["projects"]`, matched by root) are
named or counted in the run queue (`chief.in_open_projects`); no list means no
line. There is none at all, from any project, while any open project's queue
holds `MAX_QUEUED_PER_PROJECT` cards using a place, waiting ones not counted
(`chief.queue_full`). That silence uses up
nothing: the stretch is not marked told, so the line comes once a place opens
and the Lead is still idle. A line gathered but not yet delivered is taken
back, and its tabs re-armed, when the queue fills or a card it names is no
longer one to suggest; no other line is touched.

**Held run places** (`⏏`, 21 Dec 2026). A card in In progress whose
`work_active` is true holds one of its project's run places. When its session
is idle (bucket `sleeping`, not parked) for `chief.HELD_SLOT_MINUTES` (10), or
mid-turn with no helper, no park and no event for `chief.HELD_STALL_MINUTES`
(90), or has a question open while it is not under Needs you, the next briefing
names the card,
its agent, the time and the cards waiting behind it, once per card and session
stretch; it re-arms when the agent works again, the card moves or the run
changes. Why it happens: a session in a terminal Dark Army hosts is never
evicted while that terminal runs (`_hosted_and_running`), so a finished card
run that leaves its terminal open keeps its claim. The line offers the
person Done, Close its terminal or Send back, never an action of Dark Army's
own. For an open question (`question`, timed from the ask) it says
"<agent>'s question has waited N min and needs an answer", offers "Answer it,
or bring it to the person" instead of those three, and never carries the
question's words. A session waiting on the person, an answer not yet arrived (kept, or
under Needs you) and a card with no session row are left out. A run stopped by
something outside its card parks a question instead and holds no place
(`.claude/skills/buildidea/references/implement-questions.md`).

Both lines are inside the seventh place, not an eighth: they type nothing into
any Lead or card session and start, move, close and free nothing.

His brief turns each briefing into a formatted update, needs-you first.

## He decides on Review & merge

The person's standing permission of 22 Dec 2026, for **Review & merge only**:
whether a finished card is reviewed and merged is the Chief Agent's decision.
It needs nobody's word. The review is the same review, with the same guards
and tests, and merges only on `VERDICT: SHIP`. It covers every enrolled
project and one-way changes too. Push, tag, release, install, delete,
spending and permission prompts stay the person's.

**Who presses.** The Lead following a card gets the `finished` milestone and
presses at once. A finished card no Lead follows reaches him in a briefing:
the `✓ Done` line ends "not merged and no Lead follows it: hand it to a Lead
for Review & merge, or hold it", and a card that becomes pressable later is
named once more (`✓ Ready for Review & merge:`). Another card's merge
withdraws every offer for its length; a card already seen pressable is not
named again until it leaves Done or its merge state or verdict changes
(`chief.latch_pressable`, memory only). A running goal's card is Dark Army's
to merge: its Lead gets no `finished` milestone for it. "Pressable" is one rule,
`merges.awaits_press`: in Done, Review & merge offered, no merge recorded, no
STOP (one on the test limits alone, every raise approved, is none:
`merges.stopped`), no hand check open (the press would record it as not checked; the Lead
is told once the person settles it), not a running goal's card. The first look is a baseline, so older
unmerged cards are not swept up. He does not press it himself.

**Holding.** He may hold a card for a stated reason: order of work, a restart
about to happen, or the person asked to see it first. A hand-off that holds
starts `Hold the merge:`, and he tells the person why in one line, never as a
question.

**What stays the person's.** A STOP, a conflict or a failed check the review
helper could not repair in its three rounds, and a card they asked to see first. A Lead does not
press such a card again by itself. A STOP on the test limits alone stops being
one once the person approved every raise it named (`limits_stop` is
`approved`, `docs/test-budget.md`): the Lead following it then gets its
`finished` milestone and presses. One with no raise standing is that Lead's
too, not the person's (`limits_stopped`).

**A review that ended without a verdict** and will not repeat reaches him
once, as the same `⛔ Merge stopped on …` line, saying a usage limit, a
review with no verdict or a slow test line, nothing wrong with the change (`merges.unjudged_cause`, position 10 of
`chief.card_marks`; the Lead's `merge_stopped` line says the same). A review
that is requeued or waiting for room sends no stop line.

**Whose question it is.** A Lead's closing block that only asks whether to
merge is his (`chief.merge_owned`, asked first by `chief.question_owner`;
counted as `why: merge`): an urgent settle line, no queue item. Two readings:

- **The question, its options and the block's own lines** are a closed list.
  Each clause must be, whole, a way of asking to merge (the card named as
  "the <up to four words>") or a known statement that nothing is wrong. An
  unknown word, a second act joined on, a card called unreviewed, unfinished
  or untested, or bad news keeps it with the person.
- **The report above** is free prose about finished work, so only strong
  signs count (`chief._report_stops`): a STOP, HOLD, BLOCK, ITERATE or FIX
  verdict, a merge or review turned down, declined or negative, a conflict or
  clashing branches, checks or tests red or not passing, a build that does not
  compile, a reviewer's doubts, being asked or told to see it first, and "do
  not merge" or "until you have seen it". A sentence saying a failure was
  fixed is not one. Ordinary words ("error", "removed", "not pushed") do not
  count.

A STOP, conflict or failed check recorded on the card the words name (else
the cards that Lead follows) keeps it with the person too, and a block that
asks to merge with such news is theirs whatever its marker. A denial that goes
on to "except" or "but" is not a denial. A Lead's `finished` milestone never
goes out for a card whose review said STOP.

**His own filing.** A question, a part or an option that asks for a higher
test limit is refused first (`chief.raise_question`,
`chief.RAISE_REFUSAL`), and a Lead's closing question that asks for one gets
that answer from him. A question or a part that asks whether to merge is
refused (`chief.MERGE_ASK_REFUSAL`), unless the card it names (by `card_id` or
title) has a STOP, a conflict or a failed check. A ready `merge` needs the person's words
in `persons_word` (`chief.READY_MERGE_WORD_REFUSAL` without them), checked for
being there, never stored, logged or sent. A refusal stores nothing.

**The digest.** While he runs, a pressable card leaves *Needs your call* and
is listed under *Underway* as waiting for him to have it merged. A STOP,
conflict, failed check, open hand check or filed ready merge stays where it
was; the chat's work card reads the same way. With him closed the digest reads as before. The Tally is unchanged.

**An open chat.** His brief is fixed at launch, so the rule also travels in
the briefing head (`chief.MERGE_RULE`, which outranks an older brief), the
tool texts, the refusals and the Lead's milestones. Closing and opening his
chat once gives him the whole new brief.

## He decides on Rebuild & restart

The person's standing decision of 22 Dec 2026: once meaningful work is merged
into main, Dark Army is rebuilt and restarted without being asked for, and he
says in one line when and what is new. Settings' **The Chief Agent may rebuild
and restart Dark Army** (preference `chief_rebuilds`, on by default) turns it
off; only the person can change it: not a hand-off's Settings press, not a
proposal, not the phone. The rules are `chief_rebuild.py`, the daemon's half
`daemon_rebuild.StandingRebuildMixin`, the build and install the menu-bar
app's.

**Meaningful** means a first-parent commit on main, newer than the running
build, touching a path the app is made of (`chief_rebuild.APP_PATHS`: host
packages and packaging, `panel/`, the portraits, `close-out.sh`). `docs/`,
tests, plans and `ios/` do not count.

**The offer.** A merge, a card's or a branch with no card, marks the facts stale. Once none has landed for ten
minutes (thirty at the latest) the daemon reads git and, when nothing refuses,
tells him one `⟳` line, once per tip of main, counted as told only when a
briefing carrying it is delivered; until then it is kept and said again. He decides, and hands a Lead
`dark_army_handoff_action`, `action: "rebuild"`, `standing_decision: true`.
No quote is ever made up; a quoted `persons_word` beside it makes it the
person's own press. Nothing starts a restart nobody decided on.

**Refusals**, the first that holds (`chief_rebuild.verdict`): not a source
checkout; switched off; a rebuild under way; the running version unknown; the
folder not on main's tip, or the running build not behind it; nothing new in
the app's paths; the same work already failed to build; under an hour since
the last attempt; unsaved edits in the app's paths; a permission prompt open.
A passing one is offered again. One open prompt does not count, here or at
step 4: a helper's that can only be answered in its terminal and is saved, so
it is listed again after the restart (`docs/hook-door-contract.md`, *A
helper's ask*).

**The press**, accepted and not yet done:

1. The Review & merge line is held: no new one starts, the merges under way
   (card, branch, Merge all, a reviewer's) finish (up to thirty minutes, else no restart this time).
2. The app builds beside the running copy (`build.sh --install
   --hold-install`). From here no merge starts, a branch merge and Merge all
   included; presses made meanwhile wait and keep their places; a
   waiting SHIP is given the held time back, so the hold times nothing out.
3. Main must still be the built commit and clean, else nothing is installed.
4. It waits up to five minutes for a quiet moment: no permission prompt, no
   answer being typed, no launch under way, no merge; then the app's own last
   look (no dictation held, and not in front with input in the last minute).
5. `build.sh --install-built <commit>` copies the build, only when its seal
   verifies and it names that commit, and the app restarts. The terminals live
   in the pty broker, which is never touched.

The person's own **Rebuild & restart** ends a waiting or a ready one and runs
as before.

**Afterwards** `chief-rebuild.json` says what happened. The new process tells
him `⟳ Dark Army restarted at HH:MM. New: …`, the titles of the merged cards,
and he passes it on in one line. The old version still running, a failed build
or install, or a restart that cut the press short is one `⚠` line, told once;
a failed commit is not tried again until something new is merged or the person
rebuilds. A line never delivered is owed again after a restart. The diary
keeps `app_rebuilt`, saying whose decision it was.

Pushing, tagging, releases, the iPhone upload, other projects and the program
that keeps your terminals alive stay the person's.

## Only Bob asks the person

A card agent's question reaches him only through *A card's question goes to
its Lead first*, above. The Delivery Agent's questions are his to settle, never
filed for the person by themselves (`docs/delivery-lead.md`, *Who talks to
whom*).

Lead Agents, Support Agents and their helpers never interview the person
(`docs/mission-control-brief.md`, *You never ask the person*): a decision
they need ends their report on `chief.ASK_MARKER` (**Question for the Chief Agent:**).
Only a *closing* block counts (`chief.ask_block`, the one reader, both
spellings); a report that merely quotes the words is a `↩`, never a `❓`.
A delegation's answer that carries it is split into a `↩` line and a `❓`
line (`_delegate_lines`); a turn the person sent a tab directly is watched
by `_chief_asks`, which takes a baseline when Bob first appears.
After a delegation's report is in, a later turn in that conversation that a
background hand-back started (no typed prompt since, `_prompt_submits`) is
carried once as a `↩`, and a `❓` where it closes on a question. Another
session's message does not count as typing: the window is held during its
turn, and the peers' messages are subtracted afterwards
(`_chief_follow_up`, `state["follow_ups"]`, memory only; ended by a typed
prompt, a gone row or a `/clear`, a new delegation,
`DELEGATION_TTL_SECONDS`, `chief.MAX_LATER_REPORTS` or `_forget_session`,
whose count restarts). A half-written report is never taken: after a failed
command the row reads `sleeping` while the turn goes on (`tool_snag`). A turn the person typed carries only a closing
question, as before.
**A question reaches him once per tab** (`state["told"]`, `{session id:
[chief.ask_digest]}`, at most `chief.MAX_TOLD_PER_TAB` a tab, persisted in
`chief-lines.json` as one optional key an older build skips): a Lead's
background check-in rewrites the report above its closing question and repeats
the question, and the digest hashes the question alone, so the repeat is held
back (`chief_repeat_dropped`, `kind: question`) whether or not he answered; his
`chief_delegate` to a tab marks its current question told. A reworded question
goes through. **A reply reaches him once** (`state["reported"]`, memory only,
`chief.report_digest`, at most `MAX_REPORTED_PER_TAB`), and a hand-off is
**answered only by the turn his message started**: the delegation records the
tab's prompt count (`submits`, `_prompt_submits`), a report from a later turn
(the Lead's own check-in, or the person typing to it) closes it silently
(`kind: tick`), and a turn that ended on the words it held before the
hand-off needs a new report or closes silently after `ANSWER_SETTLE_SECONDS`
(`kind: answer`) — being seen working is no report. Every `❓` line carries `(about: …)`, one sentence
of what the work was (`chief.gist`: the report's `**Asked:**` line, else its
first prose line), and the queue's entry carries it as `about`; a
briefing holding a `❓` line tells him to add that sentence of context, never
only a tab id, a commit or a branch. The question is already in the person's
queue (below); he never asks it again, and the person's answer goes straight
to the asking Lead (`_queue_route`).

**A question that is his to settle never reaches the person.**
`chief.question_owner` reads the closing block. One headed
`chief.SETTLE_MARKER` (**For the Chief Agent to settle:**) is judged by the act
it asks for (`chief._settle_owner`): it is Bob's unless it asks to spend,
delete or publish, or to merge a card with a STOP, a conflict or a failed
check. A merge is read in the question and the options' names (in an
explanation, only a merge it proposes: the asker's own act, "merge it" as an
order, or one said to happen now); beside a request to merge, a merge clash
counts as the conflict. Spending, deleting and publishing are read in the
explanations too, because "Yes: I delete it" asks for it there. A
card's title in quotes is not read. A release name ("Release 2"), a time
("before the 8 am deploy") and "release both" over cards said to be held are
not publishing, unless the block mentions anything that goes out (an app, a
build, a version, a push, TestFlight, production, a store, PyPI and the like,
or cutting, making, starting or sending a release). In doubt it is the
person's. A block without that heading is the person's when it names spending,
deleting or publishing; else one about a hand-off, a permission, a renewal or a
lapse from a tab Dark Army itself refused since its last hand-off is Bob's, and
everything else is the person's, as before. Bob's enters no queue: it is one
`⚠ … asks you to settle, not the
person` line, marked told and carried again after a restart like any
question. The limit is deliberate: the order of approved cards reaches him
only when the Lead says so, because words cannot prove an approval. He can
still file it for the person.

**A tab is named by its name, never its id** (21 Dec 2026, the person's
word: "give me his name, not tab id"). Every line that names a delegate tab
— the delegate's reply ("handed to Lead Agents (Bravo)"), the `↩` and `❓`
lines, the `⚠` "did not get N waiting hand-offs" line, the `⇢` line and the
`who` of `mission.chief_asks` the Chief column and the phone's Chief tab draw —
carries the pool entry's `label`, which `_delegate_name` makes the face the
tab's session wears (`identity.LEAD_FACES`: Alpha, Bravo, Charlie, Delta;
a cast name on a Support Agents tab), else the name
the person gave the tab, else `main tab` or, only while no face is assigned
yet, `tab <id>`. The id stays the entry's `tab`, which the tools address;
`tab` also takes the name, any case, when one tab wears it.

## He asks only on a real decision

An update says what changed and stops. `chief.ASK_RULE` carries the rule in
the opening prompt and in every `BRIEFING` head (`chief.render`); the brief
states it. He files a question with `dark_army_queue_ask` (lane `blocking`,
or `risky` for spending, deleting or publishing, his recommendation first)
only when the person must decide: a STOP, a conflict or failed check, or a
question a card or delegate cannot settle. Whether to merge is not one (*He
decides on Review & merge*), and neither is a higher test limit, whose answer
is no. He also files, with `ready`,
something the person asked for that is finished and waits on their pick
(*The question queue*, *Ready items*). He never files next steps or a
stand-by offer, never asks again about what was answered or handed off, and
never uses the pop-up (denied to him). A `next` filing is refused with
`chief.NEXT_REFUSAL`, which backstops a tab opened before the rule changed.
The update is written as reply text: words only in his thinking never reach
the chat (the chat shows them labelled as a fallback, `docs/comm-composer.md`).
**Status & next** (`chief.STATUS_LINE`, the plain ending) answers in his reply
with a numbered list of up to three steps the **Go** phrase accepts (listed
on "/" in his chat), never a queue entry. `chief.OPENING_INTRO`, the opening prompt's fixed first
sentence, is what his row's name skips, so a tab opened on any older opening
prompt keeps its name.

## Surfaces

- **Mac sidebar.** The first row under *Agents* (`WindowSidebar`) wears
  `ChiefAgent.railSymbol`, a briefcase. His portrait is for his rows.
  - A press, or ⇧⌘C, opens or finds him and shows his conversation in the
    terminals view. A second press does nothing; Back leaves.
  - His waiting and working show on his row, not on Lead Agents'.
  - Comm's strip shows only his tab while it is chosen, with no **+**
    (`ProjectRailRules.isChief`, `stripIds`).
- **The list of agents (Mac).** On his own page, chat or terminal, the Chief
  column is the queue and under it every other agent (`AgentOrder.swift` the
  rules, `AgentsColumn.swift` the list), the ones that wait for the person
  first; everywhere else it is his chat, so the chat is never in both columns.
  The toolbar says what he does, since his head is not drawn there. The
  groups, what holds the order still and the filter:
  `docs/panel-window-contract.md`, *The list beside the Chief Agent*.
  - **One per live or recently finished agent**, never his own and never a
    cleared Lead tab's predecessor: face, name, the state mark and word, age,
    context, the job, the project, and a small line (a waiting hand-off in
    amber; else `for <Lead>` or `for` him from the chain, the kind of a review
    or Support tab, the working helper, a run health worth a look). A Lead
    has its name and the projects it follows (`LeadFacts`). With no row it
    says `starting` for four minutes after its tab opened
    (`LeadTabs.restingWords`, the daemon's `chief.DELIVERY_WAIT_SECONDS`, aged
    against the panel's own clock), then `waiting for a message`.
  - **One press opens the agent**: a Lead, Support, Scout Agent or Delivery Agent tab
    as its mission tab, any other in the middle, a gone one its card. **Jump
    to terminal** (where the row is `isJumpable`) is the process table's own
    jump, and on a Lead or Support tab it lands on that tab's terminal view.
    A refused jump says why on the agent until it is put away.
  - **An In progress card whose agent has gone** wears the failed mark and
    offers **Restart**: five seconds with Undo (`LookPresses`,
    `card:<id>:start`), then the card is read again and started only if nobody
    has it (`BoardState.startCard`, guards and all).
  - The words are selectable and web addresses in them open (`AgentWords`); the
    one button lies behind them, a plain press on them opens the agent, and a
    newer press drops one still waiting out the double click. Counted as
    `chief_team_shown` and `chief_team_pressed`. The phone has no right column.
  - The chain is `mission.chief_chain` (`chief_chain.py`, read off the diary
    on every snapshot): `{cards: [{card_id, by: "chief"|"lead", tab, at}],
    landed: [{card_id, title, nickname, at}]}` (the Mac reads `cards` only). A
    card is in it when he
    started it (`chief_card_started`) or a Lead did on his hand-off
    (`handoff_action` start / start_new_tab, ok, its diary detail
    `handoff` not false: a start the person typed to the Lead directly is
    not his). Never a session id or the person's word.
- **Phone.** The bottom bar is Dashboard, **Chief** (a briefcase,
  `ChiefAgent.tabSymbol`), Board, Agents, Search (`PhoneTab.chief`). His tab is
  `CommView(chief: true)`: his one conversation with his header, opened
  once per visit with `chief_open`; a **Queue | Chat** switch always stands in
  it, and his waiting questions are counted on it and on the bar's label,
  which shows the Queue side.
  - The leads are a **Lead Agents** row on Agents.
  - `PhoneTab.comm` stays as a case, so a draft, a link or a jump naming
    `comm` lands there (`PhoneLanding`).
- **Voice (21 Dec 2026).** The Mac's talk key goes to him by default
  (`talk_to_chief`); his chat has a hold-to-talk microphone on the Mac and the
  phone; the phone has a *Talk to Chief Agent* control and widget that open
  his chat listening. A spoken line while his question is open picks a matching
  option, or answers it in the person's own words when it matches none (a
  typed line does the same; `docs/transport-contract.md`, *An answer may be the
  person's own words*); his questions sit in one fixed dock
  (`docs/comm-composer.md`, *The question dock*, *One microphone in every
  chat*; `docs/phone-contract.md`, *Talk to the Chief Agent*). His answers
  are words only: nothing is read aloud on either device. Off duty, his column
  keeps the message field: writing starts him and the words go in when he is
  ready (*Messages not sent*).
- **Persona name.** The capitalised name stands only in
  `CHIEF_PERSONA_FILES` (`test_product_name.py`); the lowercase word stays
  banned everywhere.

## Measured

- `mission_tab_opened` with `kind: chief`.
- `chief_card_started`.
- `chief_card_reviewed`.
- `chief_card_done` (`manual_check`).
- `chief_delegated` (`kind`).
- `chief_report_carried` (`turn`: `first` / `later`; `waits`) and `chief_ask_carried`
  (`via`: `delegation` / `direct` / `after_restart` / `follow_up`).
- `chief_waits_changed` (`outcome`, `added`, `removed`).
- `lead_job_started` (`how`, `why`, `named`, `cards`, `waited_minutes`) and
  `lead_rested` (`act`, `hours`).
- `chief_card_cancelled` (`was`, `outcome`) and `chief_held_line_noted`
  (`why`, `minutes`, `count`).
- `chief_held_line_returned` (`why`, `count`) and `chief_line_balanced`
  (`count`).
- `app_rebuild_ended` (`decided_by`, `outcome`, `reason`, `cards`,
  `wait_minutes`, `oldest_hours`).
- `chief_briefing_sent` (`state`, `kind`, `count`, `kept`); `kind` `news` is a
  briefing made due by waiting news alone.
- `agent_wakes_counted` (`role`, `cause`, `count`, `calls`, `read_m`,
  `shortened`): once a day, what woke the Chief Agent and the Leads and what
  they read. `python3 tools/agent_wakes.py --day YYYY-MM-DD [--against …]`
  prints the same with the estimated cost.
- `chief_repeat_dropped` (`kind`: `question` / `answer` / `tick`): a repeat
  held out of a briefing.
- `handoff_action_used` (`action`, `outcome`, `via`),
  `lead_permission_ended` (`reason`, `how`, `hours`) and
  `lead_question_settled` (`why`: `marked` / `permission`).
- `lead_handoff_overflowed` (`outcome`, `count`, `leads_free`): a full Lead
  refused a hand-off or let wanted cards go. `lead_permission_ended`'s reason
  `full` means a wanted card only.
- `lead_idle_noted` (`leads`, `cards`, `queue_full`).
- `run_slot_held_noted` (`reason`, `minutes`, `queued`, `coordinated`).
- The panel's `chief_opened` (`surface: rail` / `banner` / `column` / `palette` / `talk`).
- `talk_used` (`target`, `outcome`), `comm_mic_used`, `comm_ask_dock_shown` and
  the phone's `phone_chief_talk_used`; the outcome `other` is a spoken line that
  answered his question in own words, and the daemon's
  `question_answered_own_words` (`door`, `outcome`, `chars_bucket`) counts every
  own-words answer, never the words.
- `queue_hold_ended` (`how`, `seconds`): how a wait with him ended.
- `queue_item_filed` (`source`, `lane`, `parts`, `ready`; a held one at its
  release),
  `queue_item_notified` (`source`, `outcome`: `raised`, `muted`, `quiet` or
  `repeat`), `queue_item_withdrawn` (`reason`), `queue_item_reminded` (`count`),
  `queue_item_answered`
  (`surface`, `lane`, `source`, `recommended`, `other`, `bulk`, `age_minutes`,
  `parts`, `was_snoozed`), `queue_item_expired` (`reason`),
  `queue_item_snoozed` (`lane`, `source`, `choice`) and `queue_item_woke`
  (`reason`: `time` or `pressed`); the panel's `chief_ask_answered` keeps
  `chat` and `dismiss`.

All are in `analytics/events.md`.

## The question queue

One list of everything waiting on the person
(`plans/2026-12-21-chief-question-queue.md`), answered on the Mac or the phone
when it suits them. `_chief_state()["open_asks"]` holds it; the daemon's
`chief_asks_snapshot()` is the one wire form, and neither client sorts or
re-derives a lane. A Lead's ordinary question is kept in the same list but
left out of that form while it waits with him (*Held with him first*). The phone's Lock Screen card carries a closed summary of it
(count, the first blocking item's asker kind and age, never its words):
`docs/phone-contract.md`, *The queue's line on the Lock Screen card*, and
`docs/transport-contract.md`, *The Lock Screen card says how many questions
wait*.

**Sources.** `chief`: a decision he files with `dark_army_queue_ask`
(`chief_queue_file`), or something **ready** for the person's pick
(below). `delegate`: a
Lead's or Support's closing `Question for the Chief Agent:` block
(`chief.ask_block`, `chief.parse_ask`: the question and at most four numbered
options), queued wherever `chief.ask_line` is emitted, the baseline pass
included (a first run with no `chief-lines.json` records the current ones as
told and queues none); one entry per asking session and question (only the same question from
the same session replaces its entry, keeping its id and age), at most
`chief.MAX_OPEN_ASKS` (40): past it the oldest leaves with one line to him and
a `queue_item_withdrawn` (`overflow`), never silently.
`card`: a card waiting on a decision (`decision_question`, no answer, not
Done), except while its route is with a Lead or the Chief Agent, or a linked
item is open; a coordinated card with no route is left to its tab only for
`LEAD_ANSWER_SECONDS`; derived from the board by `_queue_cards_sweep` every
pass, whether or not he is open, and never written to the file. Where
`decision_choices.read` finds choices and the text is not
`decision_choices.risky` (nor the item marked risky), the
item carries them as its options and the list shows the words before them;
the stored question, its id and its risky marks are the whole text's. A risky
one keeps no options and a typed answer. A card's question is never part of a
bulk press.

**An option keeps its words** (`chief.OPTION_CHARS` = 400, name and
explanation together). `chief.clean_option` is the one cleaner, used by the
closing block, the file on disk, his own filing and a briefing's row. Where no
explanation was given it splits at the earliest dash or colon-and-space
(`split_option`), never leaving a name over 80 characters, inside an open quote
or bracket, only "recommended", or starting "stand by" (a label that is exactly
`STAND_BY` means "do nothing"). His own filing over the bound is refused by
option number (`option_refusal`; the channel passes one character past it);
a Lead's written report cannot be sent back, so it is cut at a word and says
so (`OPTION_CUT`). The answer typed back, the several-part reply and the note
to him carry `name — explanation` whole. Four parts at the bound come to 1,898
of the 2,000-character reply line.

**Card names, never codes** (22 Dec 2026,
`plans/2026-12-22-queue-names-cards.md`). `chief_asks_snapshot` and
`chief_queue_awake` (a chat's other codes are named beside its words,
`docs/comm-composer.md`, *Names instead of codes*) hand out copies in which a
card's code (`chat_names`:
exactly 8 or 32 characters of a known card's id) is its title in quotes, in
the question, every option and every part; where the title already stands
beside the code, only the code goes. Left alone: an unknown code, one two
cards share, one after "commit" or "merged as", and one inside a web address, a
path or a longer word; eight characters need a digit and a letter unless the
word "card" stands before. `about` becomes `<title>: <first sentence of its
summary>` (the title alone without a summary) for the item's `card_id`, else
the first card named in the question, the options, then the old line. A chat's
question shape and briefing row `ask` get the same swap (`chat_cards`), so
both apps' `queueMatch` still finds the buttons. Names come from memory on the
loop (the published board, then `_card_names_read`); a code not yet read is
read once with `board.cards_by_codes` on the executor, when the item is filed
and on his pass, and the board is published again. The stored item, digests,
withdrawals, the answer sent and the lines to him keep the agent's own words;
`match_question` tries those first, then the words shown.
**Both surfaces say one name**: an app reads a chat turn once and keeps its
words, so the chat's read resolves its own unread codes from the store on the
executor before it answers (then publishes the board), and the first title
shown for a card is its name for the daemon's run (`_card_titles_shown`); a
rename reaches these two surfaces at the next start. A code since found to be
shared goes back to the plain code. Both briefs tell the
Lead and him to name a card by its title, and never to put a full start queue
or a card order to the person as a question: the Lead sends him one plain
line, and he says it in one line of his update.

**Held with him first** (28 Dec 2026,
`plans/2026-12-28-questions-chief-first.md`). A Lead's question that is the
person's (`question_owner`) waits with him before it reaches them when
`chief.holds_question` allows it: `lane_for` says `blocking`, nothing
anywhere in its block spends, deletes or publishes (the whole block is read,
never only the options the queue keeps), it is not about a stopped merge
(read in the question alone), it is not from a hand-off made for a card's own question, he
is alive, and it is not the Scout Agent's. It is added to `open_asks` and saved, with
`held_until` (filing plus `chief.HOLD_SECONDS`, 180) and `held_by` (his
session, never on the wire), and calls nobody: `chief.held(item, now)`, a test
of time, keeps it out of the queue's wire form, Bearings, the Lock Screen
card, `/waiting`, reminders, the overflow bound and the `gone` mark, and the
person's verbs refuse its id. An item whose answer he is typing counts the
same after its deadline passes (`_queue_with_him`). A release, an answer or a
withdrawal takes back his line while it still waits to be sent. Words the queue
once marked risky (`risky_marks`) are never held. The load's bound keeps every held item.
A repeat keeps its deadline. His line opens
`❓ Yours until 21:04 · <who> asks …` (`HELD_RULE` in the briefing's head).
**One way out** (`_queue_release`): `passed_on` (`dark_army_queue_ask` with
`pass_on`, its first words, or filing its words; a route that makes it the
person's too), `shown` (the person's **Show it to me now**,
`chief_queue_snooze` with `wake`), `timeout`, `undelivered` (his briefing has
not reached him after `HOLD_HANDED_SECONDS`, 60; gathered is not handed) and
`chief_gone` (away 30 s, or his session id changed). It keeps its id and age,
counts `queue_item_filed`, is announced once, and unless he passed it on he
hears `❓ Now with the person: …`. A clock of its own
(`loop.call_later`, armed at filing and by the briefer, checked at the top of
`_chief_pass`) releases it even if a pass is stuck. His
`answers_question` ends it as `settled` and lists it for today (ten, newest
first, kept in the queue file's `settled`); while he types that answer
(`settling`, memory) no release or press takes it. The asker's withdrawal
ends it as `withdrawn`. All of it is on the wire as `mission.chief_held`
(`{waiting: [{id, who, question, about, at, until}], settled: [{who,
question, answer, at}]}`), which both apps draw as one quiet line. An older
build ignores the added keys and shows a held item in the queue.

**Lanes** (`chief.lane_for`, the daemon decides). A card is `blocking`; a
delegate's question is `risky` when it asks to spend, delete or publish
(`chief.RISKY_WORDS`, whole words, or "be deleted / published / spent / …"),
else `blocking`. Two things are names, not asks: a quoted board card title (or
12 characters or more of its beginning), and a risky word between
"the / a / my / our / …" (with at most one plain adjective) and a noun from a
closed list ("the spend fix", "the delete button"). The options' words are not
read. Widen either list only with a row in the table test
(`test_queue_option_text.py`). His own filing takes the
lane he gives, `blocking` or `risky` (default `blocking`; `next` is read and
drawn only for items filed before 22 Dec 2026). `chief.queue_order`: `blocking`, `risky`,
`next`; inside a lane the groups by their oldest item (a group is the same
asker or the same card), oldest first inside a group. A chat's question card
answers through the same `chief_queue_answer` (`docs/comm-composer.md`,
*Chat cards*). `group_bulk` is true on
every item of a group of two or more where each has an option and the lane is
not `risky`.

**A question stays** (22 Dec 2026,
`plans/2026-12-22-questions-stay-until-answered.md`). It leaves only by the
person's answer or Dismiss, the asker's own withdrawal, his
`answers_question`, or (for a ready item) the board. Handing that Lead more
work, its running again, its tab closing and age settle nothing
(an asker's conversation also ends when Dark Army `/clear`s its tab);
Dark Army never `/clear`s a tab with an open question of its own. An asker
whose row is missing on two passes, once the first agents snapshot is out,
marks its item `gone` and he hears one line. The answer is then typed to him
(`chief.relay_answer_text`), never into a new conversation in that tab; with
him closed the answer is refused and the item stays.

**Taking it back.** The asker writes, on its own line in its report,
`Question withdrawn: <why>`, or `Question withdrawn ("<first words>"): <why>`
when several are open (`chief.withdrawal`: fenced, quoted, indented and inline
code lines are mentions). `_queue_withdrawals` reads each finished turn once,
whatever happens to its report, before that turn's new question is added; a
turn never withdraws a question it raised. Success removes the item, forgets
its digest (it may be asked again) and tells him; no reason or no single match
withdraws nothing and tells him in one line. `dark_army_delegate`'s
`answers_question` (the question's first words) settles that one item once the
message is accepted; no match among the call's `target` questions sends
nothing. It goes to the tab that asked; when that conversation has ended the
call is refused unless he names a `tab`. Without it the result names that
Lead's questions still open.

**Ready items.** `dark_army_queue_ask` takes `ready` (`design`, `plan`,
`merge`), `link` and `card_id`; a `merge` is only for a card the person asked
to see first, with their words in `persons_word` (*He decides on Review &
merge*). A design needs a link; a plan a card in Prep
or Backlog with a plan, not queued or running; a merge a Done card with its
own branch, not merged and with no Review & merge under way. `chief.clean_link`
allows https with a host (no `%`), no user part, no control character or space,
at most 500 characters. A filing that carries `ready`, `link` or `card_id`
needs the channel's secret (`_channel_proved`); a plain question does not. A
Done card an open item names rides the board frame, so Open has a card. Each is accepted once: the key (kind, then card or link, and a
merge's reviewed tip) is kept in `chief-queue.json` as `ready_asked` (newest
200), so an open, answered or dismissed one reads "already asked".
`_queue_ready_sweep` removes a plan item once its card is queued, started or
gone, and a merge item once a merge is under way or done or the card leaves
Done. Dark Army never derives a ready item from the board on its own.

**Lapse and reminders.** A legacy Next is retired on the first pass
(`queue_item_expired`, `retired`); nothing is done. A Blocking or Risky item
never answers itself: after `chief.QUEUE_REMIND_SECONDS` (an hour), counted
from when it was filed or its snooze ended, he gets **one** line naming every
overdue item (`chief.queue_remind_line`, `⏳`), once each, and passes it on in
one line. A card item is rebuilt from the board, so the ids already named are
kept in `chief-queue.json` as `reminded_cards`. The briefer's clock wakes for it with no event. The Bearings digest's
*Needs your call* lists every awake item as "<who> asks: <question>" (card
items and a listed merge's *not merged* entry are not repeated), so every
Status and opening briefing carries them.

**Persistence.** `~/.dark-army/chief-queue.json` (`paths.CHIEF_QUEUE_PATH`, in
`_PRIVATE_FILES`; `{"version": 1, "items": [...]}`, every key defaulted on
read, a damaged file reads empty). Read once when `_chief_state()` is first
built; written by `_queue_save()` after every change, on the executor. The
numbers `/waiting` gave are in `waiting-numbers.json` beside it (*Typing
/waiting*).

**Answering** (`chief_queue_answer`, `surface` `mac`, `phone` or `chat`): exactly one
of `option` (1-based) or `text` (1 to 1000 characters, one line), or a `group`
(each `group_bulk` item with option 1). The item is taken out and the file
saved **before** it is routed, then `_queue_route`, **the one routing point**,
delivers it, and a refusal puts the item back. **Two quick answers to one
Lead arrive one after the other** (22 Dec 2026): while an answer, or a line's
next hand-off, is being typed the tab is held in `taking`, so the second reads
it as busy and waits in its line rather than typing over the first; a full
line refuses in words and the item goes back. Answers to different Leads do
not wait for each other. A card goes through
`answer_card_decision` with the stored question; his own question is typed into
his chat (`chief.next_answer_text`; Stand by types nothing); a Lead's answer
goes straight to that Lead (`chief.DELEGATE_ANSWER_ROUTE == "direct"`: its own
conversation through `_delegate_send`, or its line when it is busy, with its
reply coming back to him as `↩`) and he gets one `↩` line saying it is
delivered. Setting the constant to `"chief"` types
`chief.relay_answer_text` to him instead, as before. A Lead whose tab has
closed is answered through him (*A question stays*). Every route reuses a verb that runs on a
person's press, so the queue adds no eighth place where the daemon acts on a
session (`steering.TYPING_SITES` is unchanged). The answer's words never reach
analytics, the diary or a log line.

**A group's reply says what was typed** (`chief.group_answered`). Each member
is typed, still waiting (behind other input, or in a busy Lead's line:
`chief.HANDS_OVER`) or refused, and only a typed one is counted as answered:
`answered 2`; `answered 1, 1 still waiting, not typed yet` (no `; `, which an
iPhone reads as a failed press); `answered 1; no terminal; 1 still waiting,
not typed yet`. All refused is the last refusal itself. A refused question
stays in the list. A group needs two questions, except for a repeat of an
iPhone's press, which answers what is left of those it first found. A line's
answer is dropped when the iPhone that sent it is
removed (`docs/steering-queue.md`). Each group press is counted as
`queue_group_answered` (numbers only).

**Snooze** (21 Dec 2026, `plans/2026-12-21-question-queue-snooze-multi.md`).
A Blocking or Risky item can be put off: `chief_queue_snooze(id, choice)`,
`choice` one of `hour` (an hour), `morning` (the next 09:00 local, today's
when it is before 05:00; `chief.snooze_until`) or `wake` (Bring back now, on the Mac Wake). A
legacy Next is refused: the sweep retires it. The daemon owns the choices and their
words (`chief.SNOOZE_CHOICES`, on the wire as
`mission.chief_queue_snooze_choices`) and the return time; the clients only
format "back at HH:mm". The snooze is `state["snoozed"]`, `{item id: epoch}`,
kept in `chief-queue.json` as a top-level `snoozed` map (additive, default
`{}`), keyed by the item's stable id so a card item's snooze holds though the
card item itself is re-derived. `_queue_snooze_sweep` runs in `_chief_pass`
beside `_queue_cards_sweep`, above the Chief-absent return, on the 30 s tick
and on the first pass after a restart, so a time that passed while Dark Army
was off returns the item as soon as it starts. Entries whose item has left
are pruned only once the agents snapshot is published and the cards
baselined. A snoozed item is last on the wire (`snoozed_until > 0`, soonest
first), stays answerable, is left out of `group_bulk`, of the awake count
(briefcase badge, `queued` tally, the phone's Queue segment) and of the Lock
Screen's first Blocking item, and its reminder is held: the hour starts again
when the snooze ends. The Chief Agent
hears one `💤` line (`chief.snooze_line`, through `_chief_note`; class `now`,
so it goes on the pass that sees it) and does not ask again. `_queue_item_awake(item, reason)`
(`time` or `pressed`) is a no-op: a woken item is not announced again, and a
snoozed item sends nothing while snoozed.

**A Blocking item is announced once** (`_queue_notify`): one Mac banner and
phone buzz for a question a Lead or the Chief Agent filed in the `blocking`
lane. The rules are `docs/session-state-contract.md`, *Alerts*, *A blocking
question in the queue is its own alert*.

**Several questions in one item.** The Chief Agent only: `dark_army_queue_ask`
takes `questions` (1 to `chief.MAX_PARTS` = 4 parts of `{question, header ≤ 12,
options 2 to 4}`) instead of `question`, in lane `blocking` or `risky`
(refused on a `next`; `chief.parse_parts` rejects a bad list whole). The item
mirrors part 1 into `question` / `options`, so an older client still shows
something, and carries `questions` on the wire. The answer is one
`chief_queue_answer` with `parts`, one `(option, text)` per part and nothing
less ("answer every part"); on the doors it travels as numbered fields
`option_1`…`option_4` and `text_1`…`text_4`. A plain `option` or `text` on such
an item is refused ("This question has several parts. Answer it on the Mac or
update the phone."). The reply is one line, `chief.multi_answer_text`: a
`header: answer` per part joined with `; `. A group press answers it with
option 1 on every part. Delegates' closing block stays one question.

**The doors.** `mission.chief_asks`, `[{id, who, question, about, options,
at, lane, source, group, group_label, group_bulk, expires_at, card_id,
snoozed_until, questions, link, ready}]`, never a session id. `link` and
`ready` are `""` by default; both clients draw one button under the question:
**Open · host** for a link (checked again in the client, `ChiefLink`), else
**Open the card** for a card on the board. `chief_queue_answer` is on `MISSION_ACTIONS` (the Mac's
desk token), on `LAN_ACTIONS` and `REMOTE_ACTIONS` (answer-only) and on
`BOT_NEVER_ACTIONS`, and so is `chief_queue_snooze`; `chief_ask_dismiss` stays
loopback only.

**The Mac.** The Chief column (`ChiefColumn`): his face, name and what he is
doing in words, an arrow to his terminal and `⋯`; his own question, asked once
(`ChiefOwnQuestion`; on his own page the chat's dock or the Queue side); then a
**Queue | Chat** switch with the count, the iPhone's words, and one side
(`docs/panel-window-contract.md`, *Queue and Chat*). The queue
(`ChiefQueueList`, `ChiefQueueRules`) draws the lanes in the daemon's order
as question cards, *Blocking*, *Risky*, *Next · his suggestions* and *Snoozed*,
all of them. Words select and links open. Options are
whole, *Recommended* once; **Something else…** a field; **Snooze** the daemon's
choices, **Wake** for a put-off one; the link or card as a button; `⋯` holds
**Answer in his chat**, **Copy the question** and **Dismiss**. A group that may
be answered together has one press, **Do both** or **Do all 3**, which sends
only while it holds exactly those items. An answer waits five seconds with
Undo, a risky one asks once and goes (`docs/answering-in-place.md`, *The
queue*). The column draws no Needs you list, so a
queued card decision shows once, in the queue. Only chat and dismiss are
`chief_ask_answered`; every other answer is `queue_item_answered`.

**The phone.** The Chief Agent tab's **Queue** side draws the
same list, with Snooze, the Snoozed group and the several-part Send (`ChiefQueueView`; `docs/phone-contract.md`).

**A Lead's question and the briefing.** A held line is the same line with its
mark first (class `now`). A question goes in `state["carrying"]`
when gathered and into `state["delivered"]` (`{session id: digest}`,
`chief.ask_digest`, in `chief-lines.json`) only once `_chief_deliver` returned
True (and then in `state["told"]`); the baseline after a restart carries one not delivered
(`chief_ask_carried`, `via: after_restart`), never one he has, and a first run
with no file carries nothing. A tab whose turn ended **parked** on background
work is finished for the answers, asks and sweep (`_turn_parked_over`).

## Typing /waiting

The person often talks to him from the Claude app, where the queue is not
drawn (`plans/2026-12-22-waiting-command.md`). `/waiting`
(`.claude/skills/waiting/SKILL.md`, `disable-model-invocation: true`, this
checkout only, never in the agent pack), or any line asking what waits, makes
him call `dark_army_waiting` with `action` `show`, `more` or `answer`. In his
chat on the Mac and the iPhone it is also the second row of the "/" list, sent
at one press (`docs/comm-composer.md`).
**There is no field for an answer.** `ChiefWaitingMixin`
(`daemon_chief_waiting.py`, the pure half in `chief_waiting.py`) serves his
session alone, proved by the channel's secret.

**The list.** A question held with him is not listed (*Held with him first*).
`show` lists the awake items of `chief_asks_snapshot()` in its
order and returns five (`chief_waiting.PAGE`) as text to print word for word:
the number and the question, who asks, `about`, what it holds up (its card's
`dependents_line`, else who waits), the link, every option whole beside its
code (`- **47A** ...`, A marked recommended), and a last line inviting plain
words or the codes. A question filed without options asks for the answer in
words; letters are never read out of its prose. `more` returns the next five of
the same list; the end says how many are left, how many are snoozed, how to
answer several at once (naming ordinary ones only) and, while a confirming
entry is open, that a press waits. Both are refused until the person has typed
something after the last list. The last ten lists (every printed page is one),
each with its entries, a digest of each stored question, options and parts,
every text returned for it, the record's anchor and when it was shown, are
memory only.

**The number lasts.** A question gets its number the first time it is listed
and keeps it until it is answered, dismissed or withdrawn, whatever else
leaves the queue (`waiting_numbers.py`). A number is not used twice in its
calendar month; a new month (the Mac's local one) counts from 1 and skips
every number still open, so one code never means two open questions. A card
that asks the same words again after its answer gets a new number; one its
Lead holds for a while keeps its own, and an unread board drops nothing. Only
numbers printed by the last list answer: an older one is refused by name. Kept
in `~/.dark-army/waiting-numbers.json` (`paths.WAITING_NUMBERS_PATH`, in
`_PRIVATE_FILES`; ids and numbers only), a file of its own so an older build
that rewrites the queue cannot start the count over; a damaged file does.

**Whose words.** `answer` reads his whole transcript on the executor (up to
256 MB), found by session id (`session_stats.resolve_transcript`), never by
a path a hook claimed. A person's line is a prompt with
`origin.kind == "human"`, mid-turn `queued_command` included: not `isMeta`,
not a sidechain, not one of Dark Army's own openings
(`chief_waiting.DARK_ARMY_OPENINGS`; a briefing between list and reply
changes nothing) and not a command (`/waiting`, `more`). An unknown line counts
as the person's, so the reading fails closed. **Every line since the last one
read is read**, each against the newest list shown before it. The newest may
use any form; an older one counts only for what it states itself (the number
with a letter, a word of the option or, for a question without options, words),
and its risky picks always take the press. A later answer to a question wins,
and a whole line of `wait`, `stop` or `never mind` takes back what came before.

**A late or crossed reply still counts.** With no list left (a restart), a
number still open in `waiting-numbers.json` names its question and the pick
takes the press; a line without a number gets the list printed again. A
question whose digest changed is shown as it reads now and asked about once;
one that is gone was answered elsewhere.

**Whether the chat can be believed.** A record changed since the list, a reply
dated ahead of the clock, a list he did not print as drawn: the pick takes the
press. Only a transcript that cannot be read at all (or is over the size limit)
refuses, naming the queue and reopening the Chief Agent's tab.

**Risky ones.** `chief.chat_risky` marks an item that wears the queue's
`risky` lane, or whose words or any part's would by `chief.lane_for`'s reading
(so a later part, and a card's decision, which the queue files as `blocking`,
count too). It reads the question's words and the filed lane, not option
labels or a part's header, and takes no card titles, so a quoted name does not
switch the reading off. The list heads such a question `**RISKY · 48.**` with
`Say your choice in your own words, or 48A or 48B. It may wait for one press on
the Mac or iPhone.` under it, both part of the proof that it was shown. A
risky answer is carried out at once only with full proof of the person's own
line (below); any other clear one waits for one press. `chief_queue_answer`
refuses such an item for `surface="chat"`, on the live item as the answer is
applied (`chief.CHAT_RISKY_REFUSAL`), unless `_chief_waiting_spend` takes the
exact pick that was proved. A Delivery Agent's fix question is a risky one
like any other. It and a test limit are **closed**: only one of their options
reaches them, never free words.

**The proof of a risky answer** (`chief_waiting.missing_proof`, one word for
what is missing). Only a line Dark Army carried into his chat itself, through a
person's door (`steering.from_door`): the Mac's or the phone's chat box, a
reply box or a banner. A reply box or banner reply counts only when it is typed
into his terminal: on a tab with a channel that needs the typed-reply setting
(`typed_reply`); by default it goes over the channel, which is never counted.
A line is timed when it reaches the Mac: one the phone held while it could not
reach the Mac is dated at arrival. The lane notes it as it is typed
(`_chief_waiting_heard`): a digest of the words, never the words, in memory
only, the last twenty. A line sent again, replayed after a restart, or saying a
choice an agent offered is noted and never counts, and a refused one stops
counting. Keys typed in a terminal view, the Claude app, the paired bot and
every line Dark Army or another agent writes leave no note. The pick must be
**stated** by the line itself (`unstated`: bulk words, `6 ok` and anything taken
from a question asked back are not), the record unchanged and not dated ahead
(`rewritten`), the newest note of his session the same words, sent after that
list was shown and not dated after the line, which is never a note another line
already used (`no_door`), and at most ten minutes from send to reading (`old`,
`chief_waiting.HEARD_SECONDS`). One line may answer several risky questions,
each once, and each exact pick is spent in the step the question leaves the
queue.

**The record is fixed at the send.** While a list with a risky question is out,
the same note starts an executor read of the transcript and keeps the size and
digest of what stood there. The question, its RISKY lines, its reason and its
options must stand in what he wrote inside those bytes, unchanged, and before
the send (`not_shown`), so nothing written afterwards proves what was shown.
**No line of his own around it**: the message that shows it must be, character
for character, a text Dark Army returned for this list
(`chief_waiting.shown_alone`), as one extra mark can hide a line or strike it
out; only comments closed on their own line, such as a `bob-tldr` marker, may
follow it. **A code or an answer he suggested does not count** (`named`): a
line he wrote in this chat since the question was filed holding that number with
a letter, or the reply's words after its number (two words or more). Only a
whole text Dark Army returned is exempt: an option line he quotes, or a list he
printed changed, is his own. So does the code in the words of any question on
the list, or shown since the filing, which an agent filed. The last 200
returned texts are kept in memory for this. A chat before this one is not read,
so a question filed before this chat's first dated line takes the press too
(`older`). A letter attached, in brackets or after a dash, colon, dot, slash,
comma or `=` counts in either case; after a space only capitals do (one per
part), and a number inside a word, a hash or a version never does
(`chief_waiting.named_code`). And the line must not equal any `bob-actions`
choice he has written since the question was filed. Events:
`risky_chat_reply_read`, and `limit_chat_reply_read` for a test limit
(`docs/test-budget.md`, *Raising a limit*; `_limits_chat` takes the exact pick,
option 1 or 2 only).

### The confirming entry

A clear risky answer without that proof, a card's question answered with `all`
or `both`, and any pick on a changed, restarted or misprinted list wait in one
entry (`chief_confirm.py`, `daemon_chief_confirm.py`): `state["confirm"]`, at
most 8 members of ids, digests and choices, in `chief-queue.json`'s additive
`confirm` key and never in `open_asks`, so no sweep, withdrawal,
`answers_question` or agent verb reaches it. It is first in
`chief_asks_snapshot()`, from `Dark Army`, its words composed from the live
questions ("Do what you typed in the chat?" then each choice and question), with
**Yes, do this** and **No, leave them open**. It has no number, `/waiting` never
lists it and only says a press waits. Its id is a digest of the members and when
it opened, so any change makes an old press miss. Yes does each member through
`_queue_answer_item` after checking it is open, not held with him and unchanged;
a refused one stays listed. No and the Mac's Dismiss drop the entry and leave
the questions; a snooze, typed words and the chat are refused. A repeat of one
of the last 20 presses returns the same words. A member leaves when its
question is answered, gone or changed, or when the person takes it back or
says something unclear about it. A full entry takes no more: the reply names
what it does not cover. One banner and buzz when the entry
opens. Event: `waiting_confirm_settled`.

**A mark is not lost while the question is open.** `chief.hold_risky` is the
one place: run on every queue save, on every card sweep and before the chat is
served, it records each risky item's keys in `risky_marks` (kept in
`chief-queue.json`, empty by default, ignored by an older build) and raises any
item that matches one. The keys are the card (`card:<id>`) and, for a filed
item, its asker with the folded question (options left out), so a card item
rebuilt after a restart or a Lead letting go, a re-ask and a reworded copy
stay risky; a card's copy of an open risky question does too. A card's mark
goes once a board that was read says it no longer asks and no open risky item
names it; a card that asks something new before then stays risky. Question
keys are dropped only by the cap (1000, far above what can be open, and every
open item's key is refreshed on each pass).

**The paired bot** is refused, on his session and on any session whose
process runs under his terminal (one being opened to replace him included),
every sealed action that types into it or answers its dialog (`ApiServer.BOT_NEVER_INTO_CHIEF`, and the home
terminal stream's keys, `BOT_CHIEF_REFUSAL`): what reaches that terminal
reads as the person's.

**The risk that is left, accepted.** For an ordinary question nothing proves
the line in the transcript was typed by the person. The Chief Agent's own
shell, or any process of this macOS user, can write a fake one into his
transcript or send keys down the pty broker's socket, and under a permission
mode that runs commands without asking (`auto`) nobody is asked about it. A
faked reply can affect ordinary decisions only. The person accepted this on
23 Dec 2026: "Typed answers for ordinary decisions only (recommended): risky
ones still show in the list but are answered on the Mac or phone. The strict
check goes, the other checks stay, and a follow-up card is filed for stronger
proof. A faked reply could then only affect ordinary decisions." On 28 Dec
2026 the person added risky ones to the chat: "Include those also in waiting
but Mark them as risky". A risky code does not rest on the transcript: a faked
line, a line down the broker's socket, the session token and every agent tool
leave no note, so none answers one. A program running as this user already has
ways to answer one without him (the paired phone's key in `devices.json`, the
desk key while on the clipboard or in the environment, an edited queue or
board before a restart, pressing the app's buttons), so the chat adds no way
that works without the person. It adds one that needs their hand: he could
print something misleading, so that they type a risky code meaning something
else, and hide it by rewriting his own record. The mark in the proof, the
record fixed at the send and the refusal of a code he suggested narrow it, and
for a risky question without that proof the confirming press, whose words he
never writes, closes it.

**Reading it** (`chief_reply.py`, fixed rules; no model decides what was
meant). Every word of a line with numbers has to belong to one question: words both
before the first number and between numbers, a part ending in `to`, `for`,
`on`, `not`, `but`, `unless`, `or` and the like before the next number, or a
bare number with words inside an `N:` answer leave the whole line unread, and
words one question could not take leave the later ones unread. Another listed
number inside one question's words, followed by one of its choices or after a
yes or a no, a letter or a denial (`3 blue 1 no`, `1 blue 2 b`), sends
nothing and asks about both. A later line
with no number that denies or cannot be read and answers nothing of its own
turns the picks not yet done back into a question; held answers stay, and
courtesy changes nothing. Only the exact whole-line takeback clears both. An
`N:` answer ends at a later number whose option the following words name. No
risky pick counts at once from a reply with anything left over or a character
the reader does not account for (another script, a symbol, a strike-through,
something unseen): it takes the press. So does a reply holding a `?`, or one
that names two or more questions and says `one`, `pick`, `choose` or `just`.
A denial that leaves a waiting press alone says it still waits. Own words are kept as they are drawn: nothing unseen, a
double quote as `'`; over the answer limit they are refused, not held. A number
names a question when its letters are attached (`6A`) or it
opens a clause (line start, after `, ; . :`, or `and`, `both`, `to`, `for`,
`question`), so `release 2` is no question. Words name an option when every word
is in its label or detail or is filler; a lone yes or no fits only an option
that begins that way; `recommend`, `reco` and `suggest` mean option 1, or the
one whose label says recommended. Letters and words must agree: `6A no`, `6A
but only tomorrow`, `5A 5B`, any `?` and a line that opens with `is` or `would` ask
back. When no option fits, an
ordinary question named by number takes the words; a risky one asks back unless
`N:` was typed; a closed one always asks back. A question without options takes
the words after its number verbatim. `all`, `both` and `every` cover each
question shown (`both` needs exactly two, listed or fitting); a question without
options takes "as you recommend" then only if it says "recommend". A card's
question in such a reply takes the press. With no number, the one question
listed or the one whose option fits; else *which*. A listed number typed loosely
(`do not merge 5`) is the one asked about, never another question, and a line
that turns something down is asked as *which*, so a bare yes applies those
words rather than picking Yes. Dark Army's own instructions
typed back are never an answer. One unclear part never voids the clear ones.

**Asking back.** One short question for the whole reply, choices in words. The
next line alone may fill it: `both`, `all` or numbers for *which*, `yes` or a
letter for *choice*. A reply to *which* that opens with yes or no, or is made only of yes or no
words, numbers, `both`, `all` and courtesy, answers that question and is never a
new reply, unless it names its own choice (a letter, a number with no after it,
a choice's word). A yes applies the earlier words to the question
named (by its number or `both` where several were), a yes that says more or
names none of several leaves them open, and a no answers nothing. Lines that
answer the question are taken for it and the others read as usual. No reply to
*which* holding a yes raises anything at once. If
it is still unclear, the question stays open and one press on the Mac or iPhone
answers it.

**After every reply** one plain line per question says what was taken and what
was done (`47. ...: “Yes, raise it”. Done.`), or what one press will do.

**Delivering.** Each pick in turn: the item must still be open ("already
answered elsewhere, nothing was done") and match its digest of question,
options, parts and lane, then goes through `chief_queue_answer(...,
surface="chat")`, the one writer and routing point, so no typing site is added.
A refusal is reported as still in the queue. A card's words go to
`answer_card_decision` unchanged. The channel waits `CANCEL_CALL_TIMEOUT`; with
no reply it says to show the list again.

**The number.** `chief.waiting_line(chief_queue_awake())` ("3 decisions wait
for you: 2 merges, 1 design. Type /waiting to answer."; `ready` names the
kind, the rest are questions) is put in **the head** of every briefing, full
and short, as a line to open the update with, so neither app's fold counts it
as a change; a changed number alone sends no briefing. The Bearings text
carries it under the Tally. Permission prompts and questions open on screen
are not in the queue, so the sentence names them beside it ("Also 1 question on
screen: answer it on the Mac or phone.", `open_asks_for_person`). He never
states a number himself. One wait is told once: a session still waiting is a
new `⏳ NEEDS YOU` line only when what it is stopped on changed
(`chief.ask_ids`). A *may be waiting* line is a guess, not a listed question.
A permission wait's words are `asks permission for <tool>:
<command>` (the command on one line, clipped to 110 characters; on a
channel-relayed ask it is read from `input_preview`, clipped or not, since that
`description` is the model's own words, used only where no command can be
read), the newest
question's followed by `(and N more)` where several are open, under the card's
title; its ids are all the open request ids, so a second question, and what is
left after one is answered, are each told. The command is an agent's text:
data, and it gives him no way to answer.
`chief_queue_file` refuses a question whose folded words are already open
(`chief.ALREADY_OPEN_REFUSAL`; two named cards or links are two decisions; a
risky second filing raises the open item's lane to `risky` first),
so the number matches the queue.

Events: `waiting_list_shown`, `waiting_reply_read`, `risky_chat_reply_read`,
`limit_chat_reply_read`, and `queue_item_answered` with `surface: chat`.
