# The steering queue

Everything Dark Army types into a session waits in that session's **lane**,
one sender at a time, in the order it arrived. Each durable entry is written
down before it is typed; after a restart what never started is typed again
only while fresh. The idea is Pi Durable's many-clients-steer-one-session
(a design reference only). Code: `host/dark_army_daemon/steering.py` (rules and
`Lanes`, no I/O), `board_steering_store.py` (the table),
`daemon_steering.py` (`SteeringMixin`, the daemon half).

## The lane

A lane key is `pty:<handle>` when the session runs in a terminal Dark Army
hosts (the input line is the real resource, so a `/clear`'d session's new id
shares it) and `sid:<session id>` otherwise. A lane is a FIFO with one worker
task, started on demand and gone when empty, on the daemon loop. Nothing waits
for idle: with nothing ahead an entry is typed at once. Every safety check the
verb made is still made **at its turn**, because each verb's body moved
verbatim to a `_<verb>_now` function the lane runs.

A caller takes its place in the lane **before** the store write (`reserve`), so
arrival order is the order of the calls however long the write takes. A caller
awaits its own entry for at most `STEER_REPLY_WAIT_SECONDS` (20 s) and is then
told `STEER_QUEUED_NOTE` as a success; the typing carries on. A cancelled
caller never cancels the typing. A lane holds `STEER_MAX_PENDING` (8) entries;
the ninth is refused with `STEER_FULL_REFUSAL`. At shutdown a waiting caller is told the truth: a recorded entry "will be typed after the restart if still fresh" (`STEER_RESTARTING_NOTE`), a memory-only one that nothing was typed, and the entry cut off mid-typing `STEER_INTERRUPTED_REFUSAL`. A body that awaits another verb
on its own lane runs it inline (`running_key`), so there is no self-deadlock.
The note reaches the Mac panel as a plain success (it drops a 200's detail);
the agent detail lists them (see the section on the agent detail, below).

**The real ending.** `STEER_QUEUED_NOTE` says the words wait and are not typed
yet. A caller told so leaves a watcher on the entry
(`daemon_answer_ending.py`; joined presses share the entry, so one ending is
told once). Cancelled, a row the next launch will judge and a line still held
for a draft say nothing. Otherwise a refusal is told to whoever sent it, and
nothing is sent again by itself:

- **The person** (`answer`, `permission_key`, or a `reply` through a person's
  door): told only while the question is still the open one (the prompt still
  unanswered, the session still held). The phone that sent it is buzzed
  (`route_push.session_answer_not_arrived`); any other press, or a phone that
  cannot be buzzed, gets the Mac's "Your answer did not arrive"
  (`on_answer_lost`, behind the notification switch).
- **The question list** (`Entry.late` `to: queue`): the question goes back with
  its number and the person is told as above. One taken back meanwhile is
  neither put back nor told, also when its asker withdraws it while the answer
  is in flight. A routed question has one owner: the route is linked to the
  restored item (the person) and does not climb, and a Chief Agent who was told
  "the person answered" is told it did not arrive. A line leaving a Lead's
  queue undoes its hand-off record and the Chief Agent gets the note of an
  immediate refusal.
- **A Lead or the Chief Agent** (`to: lead`, `message`, `answer`, `pick`): the
  card note and a line in its chat (the Chief Agent: his next briefing), also
  for a reply that said the answer did not reach the agent (that sentence
  alone). Words that may be in the terminal (interrupted, a partial burst, a
  part-taken line) "may only partly have landed", never "not typed". The
  judge's `_lead_words_dropped` marks the act `told`, so it is said once.

**A pop-up answer at its turn** asks whether the question is really open, not
what the row is labelled (`_question_proof`): the transcript read fresh for
that very ask (`session_stats.ask_standing`), the same live process
(`_same_process`), no hook against it, no permission prompt, no key of the
person's within `KEYS_FRESH_SECONDS` and no unsent words in the box; all of it
compared again on the loop, and (same ask, no prompt) before every key, the
first included, once the journal is written. An ask the transcript does not know is answered
only on a `waiting` row that holds no doubt about it (`_ask_doubt`), as are a Grok row and an ask without an id by their
own rule. **Not sure types nothing** and says so. A refusal and the list agree
(`_question_refused`): still open goes back under Needs you, answered takes the
leftover with it, unsure changes nothing.

A note to the Chief Agent is held (`held_notes`), so the first look after a
launch keeps it. A Grok Allow or Deny ends when Grok records it
(`Entry.confirm`), not when the key is pressed. In `chief_queue_answer` a
group with one waiting and one refused answers `answered N; <reason>; ...`,
the waiting one not counted: an older iPhone reads that shape.

## Kinds

| Kind | Durable | Replayed after a restart | Journal |
|---|---|---|---|
| `reply`, `card_message`, `card_ask`, `terminal_line`, `wrap_up`, `low_priority` | yes | if fresh | the queue's `steer`/`type` |
| `answer` | yes | never (the question on screen may have changed) | the burst's own `answer_burst` |
| `autocompact` | no | never (the policy re-decides) | its own `autocompact` |
| `limit_resume` | no | never (the policy re-decides) | its own `limit_resume` |
| `goal_wake` (autopilot's one-line `AUTOPILOT:` wake to a stopped pilot, `_type_goal_wake`) | no | never (the next pass re-decides) | none |
| `goal_thread_wake` (a goal-thread post's one fixed line to a named card, `_goal_thread_wake_now`, `docs/session-state-contract.md`) | no | never (a held wake is memory-only) | none |
| `analytics_review` (the daily analytics review's one line to an idle Lead Agents, `_type_analytics_review`) | no | never (the next pass re-decides) | none |
| `stuck_nudge` (the stuck-turn nudge's one fixed channel sentence, `_stuck_nudge_now`) | no | never (the policy re-decides next turn) | none |
| `chief_briefing` (the Chief Agent's briefing where his tab has no channel), `lead_nudge` (the end-your-turn line to a waiting Lead) | no | never (the next pass re-decides) | none |
| `permission_key` (Grok's digit), `raw` keys | no | never | none |
| `line_finish` (one more Enter for a typed line whose own was swallowed, or clearing it; `docs/pty-broker-contract.md`) | no | never (the typed-line file re-decides) | none |

A Chief Agent hand-off that replaces earlier ones is an ordinary `reply`
typed mid-turn. The briefing and the nudge are awaited to the end
(`_chief_line`, `_steer_nowait`'s own future), never answered "queued", so
a briefing is not marked delivered before it is typed; a full lane is a
refusal. Both are left out of the agent detail. A line of Dark Army's own
refused for a person's draft is not listed as undelivered: it is still
waiting. A person's words, a card message and a Wrap up or Low priority press
are listed, since nothing tries them again (`steering.draft_refusal_waits`;
`docs/pty-broker-contract.md`, *A draft keeps apart*).

The daemon's eight acting places keep their contract: auto-compact is still
decided on the executor and performed on the loop, now as a memory-only entry
that is submitted and not awaited (a done-callback calls `note_draft` for a
draft refusal and `note_failed` for any other refusal, a full lane or a
failure); the question burst is a durable `answer`
entry; alerts type nothing and do not ride the lane. The lane orders acts and
decides none. Raw keys (`terminal_stream_input`, `terminal_input` with
`raw`/`data`) are synchronous: written inline on an idle lane (today's latency
and answer) and queued in order, answered `(True, "")`, behind a busy one.
`daemon_review`'s Continue line is memory-only on the terminal's lane. Grok's permission digit holds the lane only until the key is written and drained; the wait for Grok to record the answer runs outside it. Raw keys do not count toward the 8-entry cap (they have their own, 256).

## The table

`steer_queue` in `board.db` (schema v34, additive, no `cards` column, no new
private file): `id, action_id, session_id, kind, source, dedupe, payload,
created_at, state, ok, detail, resolved_at`. `steer_enqueue` refuses a
`FORBIDDEN_KEYS` name at any depth. `steer_resolve` is guarded
`WHERE state = 'queued'` and **blanks `payload` in the same statement**, so the
words are on disk only while the message waits. The states are `typed`,
`refused`, `failed`, `not_delivered`, `interrupted` and `cancelled` (taken back
by a person); every reader treats anything but `queued` as resolved. A `queued`
row is never pruned;
resolved rows go after `STEER_RETENTION_SECONDS` (900) or beyond
`MAX_STEER_ROWS`. The words are never in a journal payload, a diary line, a log
line or a snapshot; a card's not-delivered note carries an 80-character
excerpt on that card's own thread. A store that cannot be written is logged
once and the entry runs memory-only: typing is never refused for it.

A press from a sealed door carries the paired device's id (`Caller.device`,
`Entry.device`), stored as `device` inside the payload JSON (no schema change;
an older build ignores it, and a missing key reads as `""`; the desk's entries
carry none). **At its turn** an entry whose device is no longer paired types
nothing: the row is resolved `refused` with `STEER_REMOVED_REFUSAL`, it is
listed as not delivered, and a replayed one also gets the diary line and a
card note. Raw keys waiting behind a busy lane are checked the same way. A
press already being carried out when the device is removed finishes.

That refusal runs neither the body nor a memory-only entry's `work`, and the
caller may already have been told "queued". Whoever marked something as on its
way passes `_steer(on_removed=)`: a card's answer goes to `not_sent` with
**Send again**, and a review run's Continue goes back to `picks`.

**A press counts only in its own task** (`steering.pressing`). A task copies
the context it was made in, so work a press leaves running (a Lead's line, a
merge round) reads as nobody: no mark, no device, no `from_door`. A child task
that must speak for the press opens its own `calling()`. `Lanes._run_one` runs
each body under its own entry's caller, and an answer waiting in a Lead's line
keeps the device that sent it (`device` in `chief-lines.json`, on no
snapshot), so removing that iPhone drops that answer alone; a hand-off or a
milestone carries none.

## Restart

`recover_steering()` runs in `run()` after `recover_actions()`, in its own
`try`. Per `queued` row, `steering.replay_verdict`: a `type` intent with a
result is `finished` (copied, never retyped); an open or interrupted intent is
`interrupted` (`recover_actions` wrote the diary line; a card kind gets a note
to check the terminal); an `answer` is `own` if its burst began and otherwise
`not_delivered`; a replayable kind with no intent and age within
`STEER_REPLAY_FRESH_SECONDS` (120) is replayed, after a settle pause
(`STEER_REPLAY_SETTLE_SECONDS`, 10) in its original order; anything else is
`not_delivered` (the row's detail is `STEER_NOT_DELIVERED_WHY`, so a phone's resend gets words): one `steer_not_delivered` diary line (kind, source, age and
why, all strings, never the words) and for a card kind a `bob` note. Freshness
is judged again at the moment of typing, so a 115-second entry plus the pause is
dropped. A negative age is stale. A replay re-runs its verb's guards, and a
replayed `card_ask` re-checks a live Claude channel and refuses otherwise: it
**never** consults, so recovery is never a launcher. It is idempotent. A
replayed entry from a device removed since is not typed (*The table*).

`late` rides the payload beside `from_door` (an older build ignores it,
`steer_resolve` blanks it), so a restart still tells the sender: `not_delivered`,
`interrupted` and `own` rows are told before they are resolved (an `own` answer
is also listed as "may only partly have landed"), and a replayed entry is
watched from the start. A listed question whose answer is replayed keeps its
number. The person's notice is held, at most 60 s, until the roster has been
read and, for a phone, the relay connector exists (both start after recovery);
what was never read is not taken as gone. A card kind already carries the
queue's own note, so no second one is written. A Lead's channel is not back
yet then: the card note is written at once
and its line is tried every 5 s for 60 s. Shutdown waits up to 1 s for tellings
under way, so a Lead's memory-only act is told before the process ends.

## The phone's mark and the Mac twin

`ApiServer._sealed_run` tags the call `Caller("phone", dedupe_digest(device,
token))` with the device's id beside it; the loopback door tags nothing
(`mac`). The home terminal stream's keys are tagged the same way. The digest (32 hex of SHA-256,
never the token) is the **press's** mark. One press may type several things (a
group answer), so what a row keeps is the **entry's** mark
(`steering.entry_mark`): 32 hex over the press's mark, the kind, the recipient
(the card where there is one, else the session) and the words, `lead` left
out. A repeat that says the same to the same recipient returns the recorded
answer (or the interrupted refusal, or joins the entry still queued) and types
nothing more; other words, or another recipient, are typed. So a repeat of a
group press cut short by a restart types only what was never written down,
and a member that was refused returns its recorded refusal (a new press sends
it). The words must depend on the request alone. Each group member's mark is
also narrowed by the question's id, so two answered in the same words are both
typed.

A group needs two members, but a repeat of an iPhone group press answers what
is left of the questions it first found, a lone one too
(`group_presses` in `chief-queue.json`, kept for the retention above, on no
snapshot). A question that joined since is not among them: the iPhone's own
check before a resend (`queueGroupGrew`) counts only `group_bulk` questions,
so it does not see a lone newcomer. A Mac press and a new press keep the rule
of two. The lanes are asked first (`find_dedupe`), and again
with nothing awaited before the place is taken, so a twin press arriving
while the first is still being written down joins it rather than typing
twice. A Mac press that repeats what Dark Army is already
replaying joins the replayed entry (`find_replay_twin`: replayed, same kind and
words, from the Mac, within 120 s); two deliberate identical live presses are
both typed.

## Downgrade

A v33 build opening a v34 file logs the newer-build line, reads every card, never
stamps the version down and ignores the table. Its queued rows are judged by
freshness on the next v34 launch, so they are dropped and said, never typed late.
A build from before the entry mark does not know the new marks, so a press
repeated across a downgrade can be typed twice, as one repeated across the
first update can.

## What the agent detail shows

Each agent row may carry **`message_queue`**, composed once per push on the loop
by `SteeringMixin._message_queue_details` inside `_collect_agent_stubs` (so
`Lanes` is never read from the executor) from `steering.compose_detail`:
exactly `{"headline", "items", "more_line"}`, items exactly `{"group"
("waiting" | "undelivered"), "label", "status", "excerpt", "why",
"message_id", "can_cancel", "can_resend"}`. The daemon
writes every word; the Mac's `MessageQueueBand` and the phone's
`messageQueueBlock` draw it verbatim and derive nothing, so there is no byte-pinned
twin (`test_message_queue_surfaces.py` pins placement and the absence of any
client literal). In a chat the Mac's stands right above the message field,
under the messages not sent (`docs/comm-composer.md`). The key is **absent** when there is nothing to show, an older
client decodes it as `nil`, and a raising composition costs the field, never
the fleet. The last three keys say what a person may do (*Taking a message
back, and sending it again*, below); no client of today reads them, and an
absent key means no button.

- **Waiting** entries come off the lane (`Lanes.views`) in lane order: the head
  being typed reads "being typed now", the rest "waiting its turn". A lane is
  listed only when two or more listable entries are in it, or one waits out a
  restart's settle pause (`steering.listable`), so an ordinary reply typed at
  once never appears and the page never flickers on it. `raw`,
  `permission_key` and `line_finish` are never listed.
- **Not delivered** entries are remembered **in memory only** for
  `UNDELIVERED_SECONDS` (the store's retention, 900): one the body refused or
  that failed, a replay dropped at its turn or by recovery (the tree's
  `STEER_NOT_DELIVERED_WHY` is its reason), and one cut off mid-typing by a
  restart ("may only partly have landed — check the terminal"). At most eight
  per session and sixty-four sessions. The note is made **before**
  `steer_resolve` blanks the stored words. `_forget_session` does not clear it,
  so a tombstone row keeps it; a restart loses it (the diary line is the durable
  record). Each is kept as its time, the composed item, its mark, its kind and,
  only where it may be sent again, the full payload (in memory, never on the
  snapshot, in a log or on disk).
- **Words.** A clamped excerpt (80 characters, one line) rides only for
  `reply`, `card_message` and `card_ask`. A `terminal_line` can land in a
  password prompt, so it and every other kind show the label alone ("A line from
  the phone, 14:03"). No row id, digest, phone mark, source token, `created_at`
  or full text is on the field; the one name an item carries, `message_id`, is
  a random mark made in memory (`""` where neither act is offered) (`test_message_queue_detail.py`'s privacy walk), and
  `message_queue` and `excerpt` sit in `buzz_ledger.FORBIDDEN_KEYS`.
- **Amendment.** *The words are never in a snapshot* above is amended for
  exactly this excerpt: it is the person's own message, in memory, the same
  exposure as the sealed `conversation` read and every row's `last_text`.
- **Push.** `Lanes(on_change=)` fires on a join, a start and a finish;
  `_message_queue_changed` buys one `_schedule_agents_push` only when the shown
  signature moved. The field holds no clock (`HH:MM` text), so it is neither a
  `_CLOCK_FIELDS` nor a `_POLL_ECHO_FIELDS` member. Expiry of an undelivered
  entry shows on the next push of anything, not by itself.

## Taking a message back, and sending it again

Two presses at the desk, `waiting_message_cancel` and `waiting_message_resend`,
each with `session_id` and `message_id` (16 hex digits). They are on the
loopback door behind the desk token and Origin alone: on no `LAN_ACTIONS`,
`REMOTE_ACTIONS` or `SESSION_ACTIONS` list, so no iPhone, paired bot, agent or
on-disk token can call them, and there is no channel tool.

**Whose message.** Only a person's own words sent through the app: the reply,
terminal-line, card-message, card-question and line-note doors of `ApiServer`
set `Caller.from_door`, which the first lane entry spends and the stored
payload keeps as `"from_door": true` for a replay. The paired bot goes through
the same doors and is never marked (`Caller.bot`, set from the verified
sender in `_sealed_run`), so its messages offer neither. Dark Army's own replies
(the Chief Agent's hand-offs and queue answers, a Lead's `message_card`, a
decision's push) offer neither: it keeps its own books on whether they arrived.

The same mark is read for a test limit: a `reply` or `terminal_line` entry
carrying it into the Chief Agent's session is noted as the person's own line
(`docs/chief-agent.md`, *A test limit in the chat*). A line sent again
(`Caller.resent`, `Entry.resent`) or replayed never counts there. A `reply`
(reply box, banner) counts only when it is typed into the terminal; by
default a tab with a channel gets it over the channel, which is never counted.

**Cancel** (`can_cancel`: waiting, not being typed, a `MESSAGE_KINDS` member,
`from_door`). The entry must be the session's own or in the lane the session
types into (a `/clear`'d session shares its terminal's lane).
`Lanes.cancel` finds and removes it with nothing awaited, so the worker can
never meet it halfway; one being typed is refused. Its row is resolved
`cancelled` (words blanked) **before** the answer is yes, so a restart types
nothing; where that write fails the answer is no, in words saying it may still
be sent after a restart in the next two minutes. Whoever sent it and is still
waiting is told "Cancelled before it was sent.", a phone's resend of the same
press gets the same answer, and nothing is added to the not-delivered list or
a card's thread. While the lanes are stopping it is refused.

**Send again** (`can_resend`: not delivered, an `EXCERPT_KINDS` member,
`from_door`, never `interrupted`, and never `touched`). The kept payload
drops the phone's `device` mark, so what is sent again is the desk's press. `mark_touched()` is
called before the first byte of a write towards a session (pty, typed line,
channel after the connection opens, Grok leader, Codex server): from then on
the words may have arrived, so a later refusal does not offer them again. A
`terminal_line` can hold a password and is never kept. The full words stay in
memory only, with the same limits as the list (8 a session, 64 sessions,
`UNDELIVERED_SECONDS`, gone at a restart). The record is taken out with nothing
awaited, so two presses send once. It goes to the end of the lane as a new
entry with a new row, every check of its verb made at its turn; it never joins
a finished replay of the same words, never carries the old phone mark and never
starts a helper. A `reply` sent again that lands, or is left on the input line,
marks the tab as written to by the person, as the reply door does. A card whose
session moved, a full lane or a stopping daemon
puts the record back with its own time. Refused again, it is listed with a new
mark.

The diary says `steer_cancelled` / `steer_resent` with kind, source and age,
never the words or the mark.

## An answer on a card

The answer to a parked question (`board_decision_answer`, or a Lead's
`answer`) goes to the card's live session through its lane, as a memory-only
`reply` entry, and the card records whether it arrived
(`decision_delivery.py`, `daemon_board.py`).

- **Route.** A person's answer takes the reply box's own route
  (`_reply_to_session_now`: Codex, Grok, typed, channel, then the hosted
  terminal), and nothing else is tried after it. A started card has no
  channel, so it is typed into its terminal. A Lead's answer is pushed as
  `fleet` where there is a channel and typed otherwise (`_lead_line_now`,
  judged by `_lead_may_deliver` before the first key and before the Enter).
- **The line** is one line: the answer whole, the question shortened to stay
  within `LINE_CHARS` (780) and left out when the answer alone is longer.
- **Alive** means Dark Army holds the session and the card's link is live. A
  link that is not live sends and marks nothing: the next start carries the
  answer (`dispatch.decision_block`).
- **Sent at once** (29 Dec 2026). No run place is asked for, and the start
  lock, the load ceiling and the usage holds are not asked: the run was
  already admitted and its process exists. The answered card is a claim again
  as soon as the answer is written, so no new card starts until the project is
  back under its limit; two answers never block each other, so a project may
  run over its limit by the agents answered.
- **An agent not seen.** A live link whose session Dark Army does not hold
  keeps the answer as `held`, the press says so, and `_flush_held_answers`
  sends it in the first queue drain that sees the session, earliest-started
  run first; only the claim `held` to `sending` sends. A run that ended keeps
  the answer for the next Start, and a kept answer whose card moves to Done
  stays unsent. An answer not seen at its turn in the lane, with the link
  live and nothing typed, is kept the same way. A session the card owes an
  answer (any not yet arrived, or its own parked question, `_card_owes`; a
  send in its lane by its memory record) is not evicted for silence while its
  process lives, and every send restarts its staleness clock
  (`_kept_for_answer`, and `_readmit_owed_sessions` after the startup prune). A
  session kept past that time only for an answer going nowhere by itself
  (`own_words`, `not_sent`, `unconfirmed`) stays reachable but holds no run
  place (`_claiming_session_ids`); one `held` or `sending`, and a fresh
  session, still count.
  A Lead's kept answer is judged again before it is typed and keeps the
  immediate send's books; after a restart nothing can vouch for it, so the
  card says it was not sent.
- **The person's own words win.** If the person wrote to the agent since the
  press (`_prompt_submits` risen and `turn_by` `person`), nothing is typed:
  the state is `own_words`, the card says so with **Send now**, and nobody is
  called. What was already in the lane at the press was said before it: the
  prompts those entries sent (`steering.prompts_sent`, a message typed or an
  Enter among raw keys; none for one refused or cancelled) are left out of the
  count. A press of the button sends all the same. A Lead's prompt does not
  stop an answer.
- **Late after two minutes.** An answer in `held`, or in `sending` and not yet
  typed (waiting its turn in the lane), for `LATE_SECONDS` (100, with a pass
  every 10 s) is late. The stamp is memory, on the monotonic clock: after a
  restart the two minutes start again. A press on an answer still in its lane
  changes nothing and says it goes by itself.
- **Under Needs you.** A card outside Done whose answer failed (`not_sent`,
  `unconfirmed`) or is late publishes `answer_unsent`; its Needs you line is
  the card's own sentence, its Dismiss mark names the question, and it leaves
  by itself when the answer arrives. Until late, an answer on its way counts
  as the card being worked and is not a lost assistant; a hide on the card's
  ended run is kept meanwhile (`_settle_ended_acks`), so an agent that ends
  without the answer is not raised again.
- **The mark** (`cards.decision_delivery`): `held`, `own_words` (both
  above), `sending`, then `''`, `not_sent` (refused before a byte left) or
  `unconfirmed` (words may have arrived). The sentences and the button's word
  are `decision_delivery.line` and `send_word` (**Send now** where the words
  never left, **Send again** for `unconfirmed`); the reason for a `not_sent`
  refused by a window is memory only. An `unconfirmed` mark this process did
  not see made (a restart cut the send off) claims no send: "Your answer may
  not have arrived, and the agent has not reacted."
- **The phone is told at once** when an answer ends `not_sent` or
  `unconfirmed` on a first send, or goes late: one buzz per question
  (`route_push.answer_not_arrived`, fixed words and the card's title, never
  the question or the answer). A press of the button is read at the press, so
  its failure buzzes nobody. A failed or late answer also gets one line to
  the Chief Agent, after a press too; a failed one found after a restart gets
  it, with no buzz, after the same two minutes. The line
  is `chief.answer_unsent_line`, one per question per daemon run, taken back
  if the answer arrives before he reads it, and one `card_answer_unsent`
  event.
  `mark_decision_delivery` writes what a send did, guarded on card, session,
  question and the state being left; `hand_over_run` is the second writer
  (`sending` becomes `unconfirmed` as the run moves to a successor), and
  `flag_decision` / `answer_decision` blank it in their own UPDATE. A restart
  turns `sending` into `unconfirmed`.
- **The watch.** A stopped Claude session has `TURN_SECONDS` (30) to start a
  turn: a person's prompt hook, or, with a channel, a working state (a push
  may fire no hook). A mid-turn session and Codex and Grok are not watched. A
  late prompt clears `unconfirmed`, never `not_sent`. A row that stopped
  under three seconds ago still reads as running and is not watched.
- **Never sent twice by itself.** The card publishes `decision_undelivered`,
  a sentence, absent otherwise. The button is the same verb with
  `resend: "1"`: the stored question and answer echoed, the state claimed, so
  two presses send once and a late replay of the first press (no mark) is
  refused. A Lead's words sent again stay the Lead's. No Lead has the press.
- **Warnings** name the card, the session and the refusal, never the words.

## Deliberately not queued

A person typing in a terminal Dark Army does not host; permission verdicts for
the hook broker or channel; launches. `_answering` and the per-handle
`session_io._pty_lock` stay as defence in depth.
