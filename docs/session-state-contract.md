# Session state contract

This is the full statement of the per-session state the daemon tracks: the
categories every surface reads, what parks a turn, when a session is evicted,
what a finished session leaves behind, and the five things the daemon does to
a session on its own — auto-compact, alerts, typing an answer into a
dialog, handing a running session to another Claude account, and the
stuck-turn nudge. `CLAUDE.md` restates the invariants and names the tests; the detail
lives here.

The display-state machinery that fed the pixel-art window has been
**deleted**. What remains is the *categories*.

The daemon tracks per-session state.

## Per-session states

`registered` → `thinking` → `working` → `idle` → `confused` / `error`

## A question with a Lead or the Chief Agent

Only a question its agent marked routine gets there, parked or a pop-up (or an
unmarked pop-up that asks for a higher test limit and nothing else).
`categorize(..., with_who=True)` is `sleeping` unless the session is working
(`docs/chief-agent.md`, *A card's question goes to its Lead first*); a
permission prompt always wins, the 2-minute promotion to *finished* and the
compactor skip the row, and `_waiting_on_human` answers True so it is never
evicted. **Who started the turn** is `state["turn_by"]`, set at
`UserPromptSubmit` and after words Dark Army sends (`machine`, `launch`,
`lead`, `own`, `person`); absent reads as `person`. `own` is also a line of
Dark Army's typing, stamped where it is typed or marked `own_prompt` by the
hook handler (*A machine prompt is not a prompt for the live set*), so a Lead
may answer that turn's questions first; a `person` turn, or a reply
from the reply box, moves quiet question routes to the person. `with_who` is saved with
the session while the route record is memory only, so after a restart the tick
raises the card. **What the agent has asked** is saved the same way:
`open_ask` (absent reads as open), `asked_since` (absent reads as asked) and
`turn_no`, the turn stamp a Lead's words are bound to.
`open_ask` is set at a stop by a sentence that asks the person or says
something is held for them, never by a topic word: a turn parked on its own
background work (`turn_parked_at`) only by a marker or a question
(`lead_route.asks_person`), every other stop also by held or risky words
(`closing_asks`). A running goal's pilot with no parked decision is read with
a summary comment taken as words and no risky reading (`docs/chief-agent.md`,
*What leaves something open*). `open_ask_words`, the sentence that matched, and
`open_ask_rule`, its kind (`mark` / `asks` / `held` / `risky`, absent counted
as `none`), are saved beside it, published on no snapshot and removed whenever
`open_ask` goes. A mark
without it is rechecked once at start-up against the whole transcript and
cleared only when nothing was ever asked (`_lead_recheck_open_asks`). A stop only the grace re-check finds parked is read again as
a parked one (`_lead_stop_was_parked`). **A goal pilot's stop that only
repeats one card's parked question** (`lead_route.step_asked`, a step's or the
goal card's own) also notes `asked_on` (card, question stamp, matched words,
turn), only where nothing older was open; answering that card ends the ask
(`_lead_settle_answered`, at each board publish), the row publishes no
`reply_options` or `last_summary` and a Lead's words are accepted. Absent
reads as no note; a person's or launch turn drops it. A card's review session (`origin` `card-review` or
`card-review-merge`) keeps it like a session a card links.

## Category breakdown

`BobDaemon._activity_counts()` buckets every session into working / idle / attention via `session_stats.categorize()` — the single source of truth for the menu-bar strip (`on_activity_change`) and the panel; what *needs the person* is a wider count, below. A session parked on a "Waiting for input" card animates as idle but belongs in attention. A `confused` session banks under attention only beside a notification card; a snag or a dismissed idle reminder with no card sleeps (22 Sep 2026) — so it is counted in no buzz's badge, raises no 30-minute `waiting` signal, admits no Live Activity and is exempt from neither staleness eviction nor the pidless grace (`test_session_stats.py`, `test_session_state.py`).

**The waiting row says why.** A row in `waiting`, and no other, publishes `waiting_reason`, one of `failure`, `question` or `turn` (`session_stats.waiting_reason`, composed in `_enrich_agent_stubs` once the bucket is final, from the stub's state, the pass's own question and open prompts, and the card's hook copied onto the stub on the loop). Four rungs, in order: hook state `error` is `failure`; a dialog the agent is stopped on (hook state `waiting`, an open permission prompt, a question on the row) is `question`; else a `StopFailure` card, which outlives `error` while a retry runs, or the daemon's memory of the failed turn, is `failure`; else `turn`, which covers a finished turn, a Codex end of turn (its record's `waiting` is no dialog) and a blocked background agent. That memory (`_turn_failed`, memory only) exists because Claude Code's `idle_prompt`, 60 seconds after a failure, replaces the `StopFailure` card and moves `error` to `confused`: it is set on `StopFailure` and cleared by the next prompt (typed or machine), a later `Stop`, a dismissal of the card and the session's eviction. A Lead Agents tab's `idle_prompt` is quiet by origin, drops the card and leaves `waiting`, so it wears no reason. The key changes no bucket, count, alert or inbox entry, is never persisted, and clients draw it without re-deriving (`test_waiting_reason.py`). `session_wait_started` counts a wait once: a row the 3-second hysteresis alone holds in `running` is still in it.

## The need-you number

**What needs the person is counted once, by the daemon** (`needs_you.py`, `BobDaemon.needs_you_snapshot`), and every surface shows that number: the menu-bar strip and the Dock (`on_needs_you_change`), the window (`NeedsYou.count`), the phone's page and icon (`Snapshot.needsYouCount`, the badge of a buzz), the Lock Screen card and the home tile (`glanceNeedsYou`). It is not `counts.attention`: the buckets still sort sessions and sum to them, and a check by hand is no session. No surface counts its own list; an older daemon sends no `needs_you` section and each falls back to what it read before.

**The rule is the inbox's**, in three copies (`needs_you.entries`, `Inbox.items`, `PhoneInbox.items`) held equal by one table, `host/tests/fixtures/needs_you_cases.json`. A new kind of entry starts there. In order:

1. A **session row** in `running`, `waiting` or `sleeping` is an entry when it is in `waiting`, holds an open permission prompt or has a *published* notification card (`admits`). A question decides the kind and admits nothing by itself, so a row whose question is with a Lead (`with_who`) is not counted; a finished or abandoned row never is. A row with a guessed question (*A question Dark Army never heard of*, below) is in `waiting`, so it counts like any other. A row with open permission prompts is **one `permission` entry per prompt**, not one per row: two questions are two entries, ordered by kind, title, the time each was asked (`asked_at`) and id.
2. A **staff row** (the Chief Agent, a Lead, the Delivery Agent, the Scout Agent, Support: `origin_by == "mission"` or a Lead tab's session) needs an open prompt, a question on screen or in its last words, or a failed turn (`live_activity.asked`). A question in words raises no card and no sound (*Lead Agents' every reply is quiet*, below), but `_staff_asks` files its row under `waiting` with the reason `question`, so every surface counts it, and it is not evicted, until somebody types. Only an outright question does it (`session_stats.asks_outright`: a marker, a question mark or a sentence that opens by asking for an answer, such as "Tell me which one"), never an asking phrase ("needs you", "please") or an order alone, never another language alone. A block headed for the Chief Agent in either form (`Question for the Chief Agent:`, `For the Chief Agent to settle:`) raises none: it and what follows are not read, and a question standing before it is still the person's. A chat that has only finished talking blocks nobody. Its entry has no project: it is not work on Dark Army's own checkout.
3. A **permission whose agent has no row** is an entry, one per prompt: each still blocks that agent.
4. A review run in `picks` or `done` stands for its own stopped terminal.
5. One entry per **card**, by `inbox_ack.card_kind_and_fp`; a card whose start was asked stands for no session. Then each run in `picks`, each paused project and each proposed setting.
6. **Dismissed** entries go first (`inbox_ack.ack_set`; a permission never does), then the first entry in rank order wins a session, so a dismissed card lets its session back in; every permission entry of a session is kept, and they alone, so its other entries give way to them.

A proposed setting is on the Mac alone: it is in `count` and in `mac_only`, and the phone's page says "1 more waits on your Mac". Questions in the Chief Agent's queue are not counted; they have their own number.

**The section holds numbers and project names only**: `available`, `count`, `mac_only`, `projects` (`name`, `count`). `available` is false until the first agents push. While counting fails it is false again (logged once): each app then counts its own list and the menu bar shows the waiting agents, never an old number. `_notify_observers` books one count after a burst of agents, notification, board or activity pushes (`_needs_you_moved`), and an observer hears it only when it moved. The window's list drops an entry the moment it is answered or dismissed and the number follows with the next frame. When the number is back at zero, `needs_you_cleared` says for how long and what held it (`test_needs_you.py`, `test_phone_inbox.py`, `NeedsYouTests`).

## A question Dark Army never heard of

A permission question whose hook never reached Dark Army leaves the session looking busy for hours. `unheard_ask.py` (pure) and `BobDaemon` (`_tag_unheard_asks` on the executor, `_apply_unheard_asks` on the loop) guess it and word it as a guess: *may be waiting for you*. It is a net under the other cards, never a second way to list a question.

**A row is looked at only where** it is Claude's and not in the background or finished; Claude Code's record (`~/.claude/sessions/<pid>.json`) says `status: waiting` and `waitingFor: "permission prompt"` for the row's own pid; its state is not `waiting` or `error`; and it has no card, permission row or question. No other word of `waitingFor` counts. Then the harness must be older than the record's `statusUpdatedAt`, the open calls of its transcript and of each helper's (at most 64) are read, and its direct children.

**A thread is judged whole.** The commands of one message run in turn, so a thread with any program is working: a child holding one of its commands, or one tied to no open command and at least 10 s old. A child that started before the thread's oldest open call, `caffeinate`, a `dark-army-` helper and a child running another thread's command say nothing. `Agent`, `AskUserQuestion` and background calls are no step.

**Shown** once the command and the record have stood 180 s, at two looks at least 10 s apart. The row is then in `waiting` with `maybe_waiting`, `waiting_reason: question`, no `reply_options` and the sentence in `last_summary` (both apps draw that first; no change to either). `_question_open` is true, so Dark Army types nothing into the terminal and offers no close or line; `_held_ask` stays empty, so nothing is ever answered through it. No restart waits for it. The half-hour `waiting` signal says "may be".

**It leaves** at the first look that finds a program, a result, a listed question or a record that moved on, and when the session ends; a look that cannot read keeps it 30 s. Any doubt shows nothing. Memory only: state, wait log and `sessions.json` are untouched, and a restart works it out again. Each departure is one `unheard_ask_ended`.

## Special events

`Notification` (idle_prompt) → confused, `StopFailure` (API error) → error. A `StopFailure`'s `error` is a **machine token** (`rate_limit`,
`billing_error`, ...), never shown raw: `stop_failure_message` (in
`protocol.py` and byte-alike in `NOTIFY_SCRIPT`) takes the terminal's own
sentence from `last_assistant_message`, else `error_details`, else the token
translated through `STOP_FAILURE_WORDS`; the token itself rides the message
and the card snapshot as `error_kind`

**Grok's permission hook is not a prompt.** Grok fires its `permission_prompt` Notification (converted to the `permission` event, nameless) for **every** tool call — its permission phase runs on each one, and an allowed tool resolves in milliseconds (`permission_resolved`, `wait_ms: 0`, in the session's own `events.jsonl`). Landed as-is it put the row in `waiting` until the next `tool_use`, so a forty-second shell command read "waiting for you" for its whole run (two Grok agents, 21 Sep 2026). `_handle_message` asks `grok_events.permission_pending` first — one tail read of `events.jsonl` on the loop, by the hook's **own** session id and cwd, before the child→parent redirect, since a child's tools are in the child's file — and a request that already has its resolution is rewritten to `permission_resolved`, an event no branch of `_update_session_state` acts on. An open request (the genuine dialog), an unreadable log or a tail with no request keeps the hook's reading. Pinned by `test_grok_events.py` and `test_session_state.py`'s `test_a_grok_permission_already_allowed_is_not_a_wait`.

An open request now mints an `answerable` row (`via="grok"`) only while Grok's log confirms it; see `docs/cli-permission-modes.md`.

## Parked turns

A `Stop`/`Notification` that is not a request for the human, suppressing **both** the card and the state. **Four rungs in one verdict.** `_card_verdict(session_id, msg)` answers `(parked, quiet)`: the parking rungs below, then the quiet rungs (Lead Agents' reply, the hand-off's reply, an idle goal pilot, a work report). Three places ask it: `_route_lifecycle`'s `add` branch, the grace re-check and the daemon's own re-ask. `StopFailure` is never parked.

`_parked_reason` is the pure pair, and stays pure: the parent is stopped on its own **live subagents**, or **nobody has prompted the session** (Claude Code fires `idle_prompt` 60s after a session goes quiet; only `UserPromptSubmit` dismisses it). `prompted` is stamped `False` by a `session_start` alone, never one from a compaction, and the test is `is False`, **not falsy**: a session restored from `sessions.json` carries no key and must read as prompted. `tool_use` sets it too.

`_async_subagent_reason` is the third, split off because it reads files. **`SubagentStop` is not a promise the child has finished**: for an async spawn the harness fires it when the spawning *turn* ends, seconds in, while the child works on for minutes. Measured 7 Sep 2026 on 2.1.263 — a probe told to sleep 90s left the live set after 7.6s, and `/api/state` read `subagents=1, 0, 0` while it ran. The parent's own Stop then found nothing to park on, and a session waiting on its own child sat under **Needs you** until the child returned and the next `tool_use` dismissed the card.

**One reader answers for the row and the rung** (22 Dec 2026). `subagent_watch.helpers_out` is what the enrich pass draws and what this rung asks first, so **if the row draws a helper, no rung lets a card through**: the live set while its clock is within `SUBAGENT_PARK_MAX_SECONDS` (or has no stamp), past that only live ids whose own transcript reads as mid-turn, then every async child the parent's transcript has not had back (`BackgroundSpawns`: launched minus notified, where an interim "background work of its own still running" notification is not a return, and a `SendMessage` resume, `toolUseResult.resumedAgentId`, is a new launch). **Only a delivery is a return**: a `queue-operation` `enqueue`, a `user` record that opens with `<task-notification>`, or a `queued_command` attachment (all a forked history holds). A `remove`, a reminder, a request blob, a tool result or an assistant record only quotes one. A delivery ends a child only when it is not older than the launch or resume it would end (no time on either: it ends), and a parked note newer than a child's last return puts the child back (28 Dec 2026: a helper woken 14 seconds after it finished was dropped by the queue's `remove` of its old note). The parent's transcript is the authority on *has it come back*. Before this the two used different readers, and a helper whose `pytest` had moved to the background stayed on the row while its parent read Needs you for 369s. Claude rows only; Grok and Codex keep their own lists.

For a child the parent has not had back, first match wins: (1) last record an interruption: not out; (2) last record not an end marker, so mid-turn: out while its file moved within `STALE_SECONDS` (15 min), silence inside one command included; (3) turn ended, its own background task still running (`background_watch.own_work`'s reading of the child's transcript): out while its file is younger than `PARKED_STALE_SECONDS` (2 h), the task itself bounded by `PARK_MAX_SECONDS`; (4) turn ended, its tasks visible but none running: out until `PARKED_SETTLE_SECONDS` (60) after the newest of its file and their outputs, the gap in which the harness resumes it (an output counts towards "newest" only while its launch is inside `PARK_MAX_SECONDS` or once it carries the exit marker, so an expired command that goes on writing holds nothing); (5) turn ended, parked by the harness's note, no task visible: out while younger than `STALE_SECONDS`; (6) otherwise not out. A child the parent has had back never holds it, whatever server it left running. The one reader is shared by the executor (enrich) and the loop (card decision) behind a lock; a card decision reads the parent to its end (`catch_up`).

**The cost, stated:** a session that asks in plain prose while its helper's own command still runs is held until that command ends, at most 90 minutes, or four hours while the command is seen working. Question dialogs, parked decisions, permission prompts, limit and API-error cards are never held.

**A turn that asked is in front of the person while it is held** (`session_stats.closing_kind` reads `ask`: a `bob-actions` line, or a last `bob-tldr` holding neither "nothing" nor "no action"; a block for the Chief Agent is cut first). The turn stays held (`turn_parked_at`, state at work) and its card goes up all the same; a staff row gets no card and files under `waiting` by `_staff_asks`. Helpers starting, stopping or calling tools neither take that card down nor move the row; the session's own tool call or a prompt does. It is never held past `PARK_MAX_SECONDS` and never taken back.

**A command is held past 90 minutes only on proof of life** (`command_life`). Its shell is the one direct child of the session's process started between the tool call and the launch record; more than one or none is no proof. It is at work while that shell's process tree used a CPU second in the last five minutes (a shell first seen counts for one window), or its run stands in the test line. `_recheck_parked_turns` samples held turns whose command is 80 minutes to 4 hours old, at most once a minute, one process table on the executor; `judge_launches`, `still_running` and the row read the memo only. A helper's command stretches `PARKED_STALE_SECONDS` the same way. When a held turn is given up on without a report the card carries a cause and the row an `ask_note`: `stuck_command`, `lost_command` (the shell was seen and is gone), `lost_helper`, `time_limit` (over four hours). An unreadable table or an unmatched shell calls the person under `turn`, with no note.

Behind that reader is the older one, for ids on `subagents_async` that the parent's transcript does not name.

So `subagent_stop` keeps the **id and the moment its hook fired** on `subagents_async` (bounded by `MAX_SEEN_SUBAGENTS`, cleared by `UserPromptSubmit` with the live set, type-guarded on restore beside `subagents`) and `subagent_watch` reads the child's own transcript. **The path is composed from the session's own `transcript_path`, which the hook carries and the daemon now stores, never rebuilt from its cwd**: Claude Code mangles `.` to `-` as well as `/`, so `/Users/me/.dark-army` lives under `-Users-me--dark-army`, and a re-derived directory is silently wrong for every dotted path — a rung finding nothing reads exactly like one that is working. `session_stats._subagents_dir` is the existing seam and is reused, not copied. **It is stored before the card decision, not after**: of the ten messages the installed handler can send, only Stop, StopFailure and the idle-prompt Notification carry a `transcript_path` at all — and those three *are* the card branch. Written afterwards, the rung would read an empty string on the one turn it exists for and raise the false card anyway, so the claim is stored beside the `project` claim, early, with the same late twin for a session whose entry `_update_session_state` has only just created. Neither marks `changed`: a stored path is bookkeeping, not news.

**That reading is whether the file moved after the stop hook, and nothing about the shape of its last line.** A child that stopped *because it finished* leaves a file frozen at that instant; a child whose hook fired early because its parent's turn ended keeps writing. Measured over 8 days of this machine's own daemon logs: of 447 subagent stops matched to a transcript, **399 were frozen within ±1s of the hook** and **48 went on writing for a further 7s to 82 minutes**. Nothing landed between 1s and 7s, so `WROTE_AFTER_STOP_SECONDS` (2s) sits inside an empty band rather than on a tuned threshold.

**Why not the last record.** The harness writes **one record per content block** — a `text`, a `thinking` and a `tool_use` each on their own line, most with `stop_reason` null — so "the last record is prose" is not a terminal marker: a child narrating before its next tool call is byte-shaped like one that has answered. `"stop_reason":"end_turn"` is sound where it fires, and this rung was built on it first; it is nowhere near sufficient. Of the **1,194 finished child transcripts** on this machine, **506 (42%) carry no terminal marker on the last line at all** — Opus, Fable and Sonnet children, not one model's quirk, plus 34 `<synthetic>` `stop_sequence` endings. Freshness was then the only thing left to release them, so **every ordinary synchronous spawn would have suppressed its parent's real card for the next fifteen minutes** — this rung's own failure inverted, and at the scale of hundreds of cards a week. The markers survive as an **early release** only: `end_turn` and `[Request interrupted` never appear mid-run, so a child writing one is finished whatever its mtime says, and they can only ever let a card through sooner.

Its three bounds. `STALE_SECONDS` (15 min) is the ceiling on being wrong — over the longest single tool call here (a full `pytest` run, ~7 minutes, silent while it runs), under the 30-minute `SUBAGENT_PARK_MAX_SECONDS`. Failure means **not running**: missing, unreadable, underivable, sliced by the tail read, or simply unprovable-as-having-written-since all read as finished, because a True *suppresses* a card — so it fails **open**, towards telling the person, and that is now true of the dominant case and not only the exotic ones. And the path is composed and then required to exist, so Grok and Codex never park on this rung.

**The path is composed from two strings a hook payload chose**, and the hook socket authenticates nothing beyond the project's enrolment key. So the open is `O_RDONLY | O_NONBLOCK` with the regular-file test on the **opened descriptor**: a FIFO left at that name blocks `open()` for ever on the asyncio loop — no SSE, no API, no hooks — and `sessions.json` would restore the state and re-hang it on the next start. A character device is refused by the same test rather than by size (`/dev/zero` reports `st_size` 0, so the tail seek would never fire). A NUL in either string is refused in `transcript_for`, because `stat()` raises `ValueError` on one and that is not an `OSError`.

**`_background_task_reason` is the fourth rung, and it is the third one's shape applied to the shell.** A `Bash` call with `run_in_background` returns at once — *"Command running in background with ID: … Output is being written to: …"* — and the harness **ends the turn**: the Stop hook fires, the transcript goes quiet, and the session is re-invoked by the harness itself when the command exits, the `<task-notification>` arriving as the next user record. Measured 20 Sep 2026 over this machine's 759 Claude Code transcripts: **399 of 2,038 Stops (20%) ended with a background task pending**, and the 133 resumptions that could be matched took a median of 116s and a p90 of 513s — every one a false *Waiting for input*. The run that prompted it sat under Needs you for two and a half minutes watching four CI runs.

`background_watch` reads two files. **The session's own transcript tail** (once per Stop, only when the first three rungs found nothing) says what is pending. The window starts at 512 KiB and doubles, to at most 8 MiB (`TAIL_MAX_BYTES`), until its first complete record is older than `PARK_MAX_SECONDS` or it reaches the file's start: a model call writes an `api-request-shape` record of about 66 KB and a compaction an `attachment` of about 98 KB, so a launch a few calls back sits past a fixed tail (22 Dec 2026). It reads: every `tool_result` block whose text *begins* with the launch sentence — a session that quotes another's launch in a grep or a pasted log announces nothing — minus every later record carrying that task's `<task-id>`, because the notification *is* the resumption. **The task's output file** says whether it has come back: the harness appends `[exited with code N]` on exit, and every finished Bash output on this machine carried it. The file is opened only at the one name the harness writes — absolute, `…/tasks/<task id>.output` with the id the launch announced, no traversal — with the same `O_NONBLOCK` regular-descriptor test as the child transcripts, because the transcript is not Dark Army's file. **Nothing is stored between looks**: the transcript is the record of what was launched, the file the record of what finished, so a task that exits releases its session at the next card decision with no latch to expire. `PARK_MAX_SECONDS` (90 min) is the ceiling on being wrong — over a TestFlight archive and over a run that waited its full hour in the test line (31 of 1,506 runs passed 60 min, none 75), under the overnight outlier — and failure means *not running* in every form: no timestamp on the launch, an odd name, a missing or non-regular file. **No ended turn outlasts it without proof of life** (above), and none that asked. A tool call still open also does (`_in_tool_call`, before the evictor), while its run waits for its turn in `tools/suite_lock.py`: `suite_line.in_line(pid)` is true while a live ticket (touched within 60s) or a live holder of one of the two places descends from the session's own process and is no younger than its own mark (a pid used again proves nothing). While it is, the open call keeps the session up to `LINE_PARK_MAX_SECONDS` (4 h). The reader never takes the lock, and anything unreadable is no proof. Grok and Codex end no turn on pending work (their journals carry neither sentence) and never park on this rung; a state with no `transcript_path` is untouched. The rung stamps `async_park_at` for the same reason its sibling does. Pinned by `test_background_task_parking.py`.

**A helper never waits in a shell call** (27 Dec 2026). Claude Code wakes a session, and a helper, when its own background command exits: of helpers that ended a turn on one, 149 were woken in 10 days, and one was not because its whole session had ended. It also moves any shell call to the background after 180 s, whatever its timeout, so the briefs' old "in the foreground", "waited on" and "the longest timeout" could not be kept: helpers slept beside the moved command instead, 348 hours in 4 days, in calls of `sleep 179` and grep loops, though the harness's own reply says not to. The briefs now say to start such a run with `run_in_background: true` and end the turn. The hook handler holds the rule (`_wait_refusal`): a helper's foreground `Bash` call that sleeps 30 s or more, or polls in a loop of 5 s or more, is answered with that sentence. Only in an interactive Claude session's helper (`CLAUDE_CODE_ENTRYPOINT` is `cli`) of an enrolled project; the same command in the background always goes, a heredoc's body is data and any doubt lets it run. Replayed over 20,650 real helper calls it caught 4,060, all but 45 of which had waited 20 s or more. Pinned by `test_waiting_places.py`.

**A waiting helper is held awake** (31 Dec 2026). A helper on the five-minute prompt cache that ends its turn on its own background command writes its whole context again when the command's exit wakes it. So the hook handler holds the end of its turn (`_hold_waiting_helper`, on `SubagentStop`), and after `HOLD_SECONDS` (255, inside the cache) answers `block` with `HOLD_LINE`: the helper replies one word, which reads the cache and keeps it, and stops again. Held: a helper of an interactive Claude session in an enrolled project that itself runs in the background, was told its report goes through `SubagentHandback`, has launched a command not yet notified back and listed as a running shell, and since its last hand-in (a finished helper may leave a server running), and does not store its replies for an hour. It is let go at once, with nothing printed, when the command's output ends or disappears, when the parent's transcript gains a `SendMessage` call (a message otherwise waits for the hold to end; one already written to this helper and not yet in its transcript lets it go before the first sleep), or when the file `~/.dark-army/waiting-helpers-off` appears; while that file exists nothing is held, and deleting it turns holding on again. Nor does a hold start in a session Dark Army started while quiet time is on (`docs/quiet-time.md`). No hold starts once `HOLD_MOST` (2040 s, eight holds) has passed since the newest launch, notice or message: Claude Code itself ends a turn after eight continuations in a row, and it is under the price break-even. Lead, Chief, Delivery and Scout Agents are sessions, not helpers, and are untouched; their rule stays. A hold that fails or is cut ends the turn as before. Each hold's ending is counted (`helper_hold`, `helper_hold_ended`), and `tools/waiting_helpers.py` reads what it saved from the transcripts. The hold runs in the hook's own process and does not need Dark Army to be running, so quitting the app does not stop it: only the off file does. Pinned by `test_waiting_places.py`.

**A parked turn is over for the Chief Agent's briefing and for a message addressed to the tab** (21 Dec 2026). `_step_add` stamps `turn_parked_at` on a parked Stop/Notification, leaving the state and bucket alone; a prompt, the session's own tool call, a non-parked stop or a new `session_start` (not a compaction) removes it. Only `BobDaemon._turn_over` reads it (never `categorize`, the strip, cards, alerts or eviction); an older build ignores the key. A cleared Lead Agents tab's tombstone is dropped when its successor starts in the same process.

**A parked parent is exempt from staleness eviction while it is parked.** Parking leaves the state at `working` and raises no card, so `_waiting_on_human` says False and the 300-second evictor would take it — a session sitting out one silent seven-minute child would go to *Recently finished* with its ask still to come. The file-reading rungs stamp `async_park_at` where they actually parked (and the re-ask re-stamps it), and `_parked_on_async_child` lets the exemption expire `subagent_watch.STALE_SECONDS` after the last stamp.

**A session its card owes an answer is exempt too** (`_kept_for_answer`): an
answer not yet arrived (kept, in line, failed or left for the person's
press), or the session's own parked question not yet answered, while its process lives (`docs/steering-queue.md`, *An answer on a
card*).
Kept only for a failed or unsent-by-choice one, it holds no run place.

**A session running in a terminal Dark Army hosts is exempt from staleness eviction** (`_hosted_and_running`, 14 Dec 2026). The evictor relied on a forgotten live session coming back through Claude Code's roster, and a `--remote-control` session is never in it: an idle card run was forgotten five minutes after it closed its card, its card read `ended`, and Done, Review & merge and Clear found no terminal to close. While the hosted terminal runs the row stays; once it exits, `_hostless_hosted_ids` and the liveness pass forget it. Read only while the broker link is `connected`. The exemption also keeps a finished hosted card run's claim, which the Chief Agent's `⏏` line reports (`docs/chief-agent.md`, *Held run places*).

**The fallback reading is a liveness test, not a latch, and the stamp is what makes it one.** "Has it written past its stop hook" is true for ever once it is true, so a child that worked for two minutes and then finished — with no terminal marker, which 42% of them have — would have gone on holding its parent until `STALE_SECONDS`: the very bug this rung exists to fix, moved to the other end of the run, and failing **closed** where everything else here fails open. So each hook's park stores back the mtime it just observed as the child's next `since` (`running_ids` returns `{id: mtime}` for exactly this), and the next hook asks for movement past *that*. Ids proven finished are dropped as they are read, at every hook, whether or not another helper is already holding the turn. The daemon's own re-ask passes `restamp=False` — freshness only, bounded by `STALE_SECONDS`, nothing stored — because at its ten-second cadence the movement test would release a child that is merely silent. Pinned by `test_async_subagent_parking.py`.

**Dark Army asks again itself.** The `idle_prompt` Notification does not reliably re-ask a parked session: over 8 days, sessions parked on a background task stayed silent past 75s with no Notification 160 times against 109 with one, and none came in 369s of the incident above. So every withheld Stop or idle Notification is kept (`_parked_turns`, memory only) and stamps `turn_parked_at`, and `_recheck_parked_turns` runs on the snapshot refresh tick for held sessions with no card, no grace pending, no permission prompt and no wait already showing. Still parked: held. Not parked for `PARK_RELEASE_SECONDS` (30) at two looks: settled — a quiet turn goes `idle`, anything else takes the state its hook would have set and `_raise_card`. A restart loses the kept message, so a plain Stop is composed from the state. Any prompt, own tool call, start or end drops it. A card the person dismisses on a held turn stays dismissed through later idle reminders; a new Stop is a new turn. So a helper that finishes, or whose command dies, releases its parent within about a minute and a half (settle gap, confirmation, tick) with no hook at all. It raises or withholds a card and nothing else, so it is not an acting place. Each settled turn is counted as `parked_turn_settled`.

**A card raised by a settle is taken back if the work is seen again** (`_withdraw_released_cards`, 27 Dec 2026): Dark Army had only lost sight of it. `_released_cards` (memory only) keeps the message object the settle raised, and the card is withdrawn only while it is still **that object**, the state is still the one the settle wrote, no permission prompt is open and a parking rung holds again. A question, a prompt, a `StopFailure`, a new Stop or a dismissal replaces or removes the object, so none of them is ever taken back. The turn is held again as before, so its end raises the card again, and that one stays: one withdrawal a held turn. The files are read on the executor and only when the size or time of one has moved (`_released_look`), so the rule is asked again after the reading. Counted as `parked_turn_settled` with `withdrawn`.

**A compaction is not a new session** (27 Dec 2026). A `session_start` with `source=compact` used to replace the entry like any start, so the chat read as never written to and every later wait of it was muted, and a held turn was forgotten. `_keep_compacted` now keeps the entry whole, held turn included; only `waiting` becomes `registered`, because the client compacts with no dialog up. A session not held here gets a fresh entry without `prompted`, so it reads as asked. So that the reminder a minute later raises nothing on a turn that needed nobody, `_settled_turns` (memory only) remembers a turn that ended quietly or whose card the person dismissed; a compaction marks it, and only a marked record makes an idle `Notification` quiet, never a Stop. Any prompt, own tool call, plain Stop, failure, raised card, other start or eviction ends it. After a restart the transcript answers for a report, and anything else calls the person. `parked_turn_settled` says `compacted`. Pinned by the `test_after_compact_…` tests in `test_session_state.py`, `test_helper_still_out.py` and `test_lead_route_daemon.py`.

**Compacting shows in the chat.** The row carries `compacting_since` (epoch seconds) only while the session compacts, from its own `PreCompact` until the session's next `session_start`, own tool call or tool failure, permission ask, prompt, end, `Stop` or `StopFailure`, its eviction, or `compaction.LIMIT_SECONDS` (300; the longest `/compact` measured took 83 s). A helper's events carry `agent_id` and do not end it (nor start it); neither does an idle `Notification`. Esc and a failed `/compact` send nothing, so the line stands until the limit. It is memory only (`compaction.py`), so a restart shows nothing, and no bucket, count, card or alert reads it. The harness's background-prepared automatic compaction fires `PreCompact` while the agent still works, so both chats draw the line under the working line while the row runs, alone when it is idle, and stop at the limit by their own clock (`CompactingRule`, byte-equal). Pinned by `test_after_compact_the_false_alarm_marks_still_hold` and `ChatHoldsStillTests`.

**A standing wait keeps its clock.** An `idle_prompt` about a card already up, a compaction of a session with a card or a failure up, a helper's call beside a question on screen, or a helper starting, stopping or calling beside a card or a failure, used to restart the three-second hysteresis, so the row left Needs you and came back as new and the Chief Agent was told twice. `_wait_stood` carries the earlier stamp in `wait_stood_monotonic` (memory only), which `_quiet_for`, the hysteresis' own clock, reads and nothing else does; every other event, a new question included, drops it.

Pinned by `test_helper_still_out.py`.

**A helper's question stays** (30 and 31 Dec 2026). Two helpers asked for permission, a third reported back, and the row read as working for 21 and for 52 minutes. While a session has a helper's ask open (`_helper_asks`, `docs/hook-door-contract.md`, *A helper's ask*) its `state` is held at `waiting` and the state it is really in is kept in `under_ask`: every step runs on that and the cover goes back after it (`_cover_with_ask`). `under_ask` is saved in `sessions.json` (*Session persistence*). A permission event moves nothing underneath, except that one arriving while the main thread's own dialog is up makes `under_ask` `waiting`. A wait of cause `permission` ends only with the session; a wait of another cause ends as ever and the permission wait opens at once. The last ask to leave puts `under_ask` back and ends the wait as `person`, unless `under_ask` is itself `waiting`. Such a helper counts as out however long it is silent, and `_held_cause` names no cause; with no row left, a pending helper whose record ends in a call without a result is `unsure_helper`, never `lost_helper`. The main thread's own prompt gets the smaller half: a helper's event, start or stop puts `state`, `tool_name` and `tool_snag` back.

**A question and a helper's permission together.** Each holds `waiting`. `_question_news` decides the question's words and nothing else; `_helper_asks` decides permission rows and nothing else. Ending one never ends the other's wait, and `state` leaves `waiting` when neither is open. Pinned by `test_permission_broker.py`.

**An open question stays listed** (card ebc16473). One failed command of a helper used to set the row `confused`, and the label was then the only proof at the press, so an open question left Needs you for two hours and its answer was refused. `_question_news` is asked once per hook event, before anything acts on it, while a question is held (`_held_ask`: the hook's copy or the snapshot's, less `ask_closed`). `holds` and `ask_transcript` skip the card grace, the card, the held words, the wait and the state (`_update_session_state(question_held=True)` puts `state`, `tool_name` and `tool_snag` back; the rest of the step still runs). An event it does not name holds.

| Event, with a question held | Verdict |
|---|---|
| anything with `agent_id`; `subagent_start` / `_stop` | holds |
| compact, idle Notification, a nameless or `AskUserQuestion` permission | holds |
| the session's other tool call, its failure, finish or permission; a machine prompt; another session's message | `ask_transcript`: held until the transcript decides; without a transcript, and for Codex and Grok, ends |
| the ask tool's `tool_done` / `tool_failed`; a typed or Dark Army prompt; an own Stop or StopFailure; `session_start`; SessionEnd | ends (`ask_closed` set) |
| the session's own new ask | replaces |

The transcript's own endings (`session_stats._ask_ending`: the result, an error result or `[Request interrupted by user]`, a later prompt or assistant message; queue records and machine prompts end nothing) are read by the regular pass. `_apply_question_facts` settles a held ask the file has ended (`idle` when dropped, else `working`; under an open permission the row stays `waiting` on a `permission` wait), drops a doubted ask a later pass does not know at all (without `ask_closed`: not known is never answered, so the file can list it again), and puts back an ask the file shows open on a row not listed, after `ASK_RELIST_SECONDS` (10) and only in the same process (`_same_process`: the process is older than the ask, which is later than `started_floor`). `ask_at`, `ask_at_id` (the ask that age belongs to), `ask_closed` and `started_floor` are additive keys on the entry; a missing one reads as unknown.

**A machine prompt is not a prompt for the live set** (19 Dec 2026). Claude Code submits a helper's hand-back (`<agent-message …>`) and a background task's result (`<task-notification>`) as a `UserPromptSubmit` while the helper's siblings still run. The hook handler tags those `machine_prompt` (`hooks._on_prompt`, `protocol._MACHINE_PROMPTS`), and `_step_prompt(machine=True)` moves the row to `thinking` and, through the `dismiss` branch, takes a showing card down, and **keeps** `subagents`, `subagent_event_at`, `subagents_async`, `async_park_at`, `prompted` and the inbox acks: only a typed prompt clears them. Before this, each hand-back emptied the set, so the parent's next "still waiting on the verifier" Stop found nothing to park on and raised Needs you until the next hand-back (about 200 false stretches a week on card runs). The park still ends by the rules above. The other readers of a prompt are decided one by one: `_prompt_submits` (the hand-off's count) skips machine prompts, and the stuck-turn counter, the limit-resume episode and `_typed_line_fate` keep reading them as prompts, which fails toward raising. Dark Army's own typed lines, marked `own_prompt`, are still counted in `_prompt_submits`; the count the hand-off uses leaves them out (`_handoff_submits`), and lead question routing reads such a turn as `own`, not the person's, so a Lead may answer its questions first (fast track's typed-by-the-person check does not count it either). The tell is a prefix test on Claude Code's wording; if the wording changes the prompt reads as typed again, which is the old behaviour. **Another session's message** (`<cross-session-message` followed by whitespace or `>`, bare or after the harness's "Another Claude session sent a message:" line, at the prompt's own opening; `_PEER_RE` in both copies, sent as `peer_prompt`, logged `peer=1`, outcome `peer_prompt`) is not the person. It still counts in `_prompt_submits` and `_turn_prompt` and clears the row as a typed prompt does, and is also counted in `_peer_submits`, with `_peer_turn` holding the session until its next prompt of any kind. It gains nothing: no `asked_chief` stamp in its turn, no fast-track request, no end to a take-back's hold (it still closes the filing window; for the hold the line Dark Army typed is counted without peers' messages, by the `peers` every `handed` record keeps), and no end to a report's follow-up window, which is held, not spent, during its turn and then counts `_prompt_submits` without the peers' messages.

## Waits that are not waits, and the count

**"Nothing is needed from you."** A turn whose last sentence, or whose `bob-tldr`'s last sentence, is one of a closed list (`closing_kind` reads `clear`; no `bob-actions` line, nothing that asks outright) raises no card and the row goes idle; `turn_closing` on the state keeps the idle reminder quiet, and a prompt, an own tool call or a new Stop clears it. Never for a staff row, Codex or Grok, an open prompt or question, a card run whose card is not in Done or a session bound to an unfinished card (`_run_unfinished`), or a held turn that is released: what it waited for did not report.

**A finished card's agent that asks nothing is quiet** (`_done_and_unasked`):
a Claude `card-start` session whose card is in Done, with no unfinished bound
card, error, open prompt or question, no `turn_asked` or `ask` closing, and a
standing closing message that reads (a notice that woke nobody is walked past,
`docs/chief-agent.md`, *How the last message is found*), and `asks_person` false with
`closing_match` empty or `risky`. Unreadable words, or a released held turn
whose helper or command never reported (`_held_cause`), call the person.

**Quotes inside quotes** are dropped by their outermost pair when every `"` on the line pairs up (`_drop_nested`, both copies), so a quoted card title that quotes a question does not ask.

**A staff answer to the Chief Agent asks him.** At a staff row's Stop, `asked_chief` is stamped only when the turn provably answers him: the hand-off's own line was typed into the terminal (a channel push reports no prompt: it never proves, it drops the proof an earlier typed line left, and one carrying the person's words clears a stamp already set), the session was not mid-turn (`midturn`, or a state still working), and the one prompt since arrived within `HAND_OFF_PROMPT_SECONDS` of it; a follow-up window carries the proof of the turn that opened it while nobody has typed since (another session's message is not typing, and the turn it starts gets no stamp). Any doubt leaves no stamp, so the row calls. A staff Stop's `asks_outright` is `session_stats.staff_asks_outright`: a question used as a `#` heading or a whole or run-in bold line, and answered plainly by prose below or beside it that opens on an answering word ("yes", "no", "very" and the like), asks nothing. A question that addresses, offers or proposes (it must open on a fact word: "is", "does", "what"), a list not introduced by that prose with a colon, another heading, an unsure, pending or conditional answer ("if", "until", "recommend", "without", "waiting", "approval", "go-ahead" and the like, anywhere in it) or a code fence keeps it; `asks_outright` and `closing_kind` are unchanged. `_staff_asks` is false while that stands and the Chief Agent is alive. A new prompt clears it. Only the row is withheld: his report and queue go as before, and dialogs, permission prompts and failures call. A staff chat's written question is worded "asked in a chat", never "on screen".

**A usage-limit stop Dark Army will resume** (`_limit_will_resume`: the limit card, the switch, a session it can type at, and an episode due or sent, or a card under a minute old) files under `sleeping`, publishes no card, arms no chime and is never promoted to finished. A hidden stop is marked `limit_hidden`, and once nothing will continue it (the policy gave up, the switch is off, a restart lost the card) the re-check opens its wait and chimes once (`_surface_limit_waits`). More than `MAX_ATTEMPTS` limit stops with no finished turn and no prompt of the person's (a helper's hand-back and Dark Army's own lines are not one) calls too, however many episodes the policy opened. It waits again then; a permission prompt or question calls at once.

**Every published wait is logged with its cause** (`_begin_wait` / `_end_needs_you`): `Needs-you raised for <sid>: cause=… row=… roster=…`, the same three words on `Needs-you ended`, and `Needs-you told for <sid>` when the Chief Agent's briefing carries it. Causes: `question`, `permission`, `asked`, `turn`, `failure`, `limit` and the four held ones; `row` is `card`, `chat` or `staff` (a parked staff turn counts as asking only when its `closing` reads `ask`; an idle one on `turn_asked`); `roster` is `claude agents --json`'s last word (`busy`, `idle`, `unknown` when missing or over a minute old). A wait that one of Dark Army's own lines ends (`own_prompt`) is never counted as `person`. `tools/needs_you_audit.py` counts them by cause.

**A reminder is announced once** (29 Dec 2026). Where a turn closes on `ask` and nothing outside its markers asks by `asks_outright`, the Claude hook sends `ask_mark` (`session_stats.ask_mark`: 16 hex of SHA-256 over the last `bob-tldr` and `bob-actions`), which the daemon takes off the message before anything stores or logs it. An `asked` wait with the mark already recorded (`_reminders`, memory only, written only when a wait is published) is a repeat: the row is listed and counted as ever and logs `Needs-you stands for <sid>`, with no chime, no new `card` alert (`clear_resolved(standing=…)`), no second line to the Chief Agent session that was told (a newly started one hears it once), no `session_wait_started` and no `needs_you_ended`; `needs_you_reminder_repeated` counts it. New words or no mark replace or drop the record, and a later Stop bringing them while a repeat is still open is announced, chime included. A permission, a question, a failure or any other cause is always announced (`renewed`), as is a buzz dropped as `dropped:card_gone`. The record ends on the person's prompt, their channel message or reply (which releases no `card` alert by itself: the next wait that writes a record does), or when the session is forgotten; a dismissal, a helper's hand-back, a peer's or Dark Army's line and a turn that asks nothing leave it. A restart forgets it, so it is told once more.

## A turn that ends on a work report is waiting on nobody

The two standing hints (`hooks.NOTIFY_SCRIPT`) give a Claude turn two ways to say who it is waiting on: `<!-- bob-tldr -->` / `<!-- bob-actions -->` mark a turn waiting on somebody (for the phone buzz, only a current `bob-actions` offer makes the turn a question — a `bob-tldr` alone reads as a finished turn, `alerts.offered_reply`), and a `## Work done` report marks a turn waiting on nobody. `session_stats.finished_quietly(transcript_path)` reads the closing assistant message — the last `assistant` record carrying a text block, a trailing tool-only record being the same turn still running — off a bounded tail (`CLOSING_TAIL_BYTES`, the `O_NONBLOCK` regular-file open `background_watch` uses) and answers True for a report with neither marker — or for the `/buildidea` close-out helper's line, `close-out: terminal left open` (`CLOSE_OUT_LEFT_OPEN`), which a plan or scout run ends its last message on whenever its terminal stays open (only `--plan` from a card's planning run, `--done` from a run whose cards are all in Done, or a person's `--close`, closes one): a second quiet rung, the markers still vetoing it. `_handle_message`'s `add` path asks `_finished_quietly` once per Stop / Notification **after** the four parking rungs and **not as one of them**: a parked turn is still working, this one is done. A quiet finish raises no card, chimes nothing, drops an earlier card for the same session (the report supersedes it) and `_update_session_state(quiet=True)` writes `idle` whichever hook it was — a Notification's `confused` would otherwise bank the finished row under Needs you an idle-prompt later. The row sleeps instead of asking. Left exactly as they were: a report *with* a summary, no report at all (a plain answer), and every `StopFailure` (never a parked hook, never a quiet one). Claude only — the report hint is never printed to Grok and Codex runs no hook handler — and any doubt (no transcript path, unreadable, half-written) is False. A reviewer whose verdict is recorded on its card is quiet the same way (`_verdict_given`, stamped where the answer is recorded, cleared by a typed prompt): the card says STOP or SHIP. Pinned by `test_quiet_finish.py` and `test_review_merge.py`. Grok's finished demote already keys on the `close-out:` prefix. Codex gets the left-open line alone, narrowly: `parse_rollout` sets the private `CodexRecord.left_open` from the last assistant message (`session_stats.quiet_close_out`, reset by a real prompt), and `_reconciled_categories` files such a root — no question, not working, no helpers — under `sleeping`, its row's `state` `idle`; a Codex `## Work done` alone still asks, since Needs you is the only flag an unchecked Codex build gets. Pinned by `test_codex_rollouts.py`.

**The Stop hook's verdict comes first, and the card waits three seconds** (19 Dec 2026). The hook fires before the harness has flushed the closing record, so the transcript read at Stop time missed the report that the idle Notification read fine 60s later: 94 card runs a week sat under Needs you for a minute after finishing. `NOTIFY_SCRIPT`'s `_on_stop` (and `protocol._on_stop`, its twin) works the same rule out over the payload's `last_assistant_message` / `lastAssistantMessage` (`session_stats.quiet_report`, a copy in the script, pinned by `test_stop_quiet_verdict.py`) and sends **only the bool** `quiet_report`, never the words; the key is absent when the payload has no message. `_finished_quietly(sid, msg)` trusts a bool `quiet_report` (not for Grok or Codex) and reads the transcript only when it is missing, which is every Notification and every older handler. A Stop or Notification that is neither parked nor quiet is then held `CARD_GRACE_SECONDS` (= `WAITING_HYSTERESIS_SECONDS`, 3s) by `_defer_card`: the state is set at once (bucket and hysteresis unchanged) and only `_raise_card` (the card, chime, alert, buzz, Live Activity) waits. Any hook for the session in between cancels it, `_forget_session` too, and `_grace_recheck` re-runs the parking rungs and the transcript read before raising through the same `_raise_card`. `StopFailure` and the limit card are never held, and a card already showing is refreshed at once. A grace re-check that finds the turn parked keeps it for the re-ask. Holding and re-checking **withhold or delay a card and perform nothing on a session**: not a seventh place the daemon acts. Every raised Stop / Notification card's end is recorded once (`_end_needs_you`): the log line `Needs-you ended for <sid12>: <outcome> after <n>s` (outcome `self_resumed`, `finished`, `person`, `machine_prompt`, `ended`, `dismissed`) and the anonymous `needs_you_ended` event; `tools/needs_you_audit.py` reads the lines (and rebuilds older logs from the hook messages) and prints the stretch table and the buzz join. Pinned by `test_card_grace.py`, `test_machine_prompt_keeps_helpers.py` and `test_needs_you_audit.py`.

**Every other ended turn calls the person** (27 Dec 2026). A plain answer ("The file is open in a new tab.") raises its card like a question does. A rule that read the closing words and kept some answers quiet was built, measured and taken out the same day: made strict enough to hide no request, it quieted 2 of 172 raised cards. An older handler's `asks_nothing` and a saved `your_turn_at` are ignored, and an older app reads the missing `your_turn` as false. `NOTIFY_SCRIPT` and `protocol._on_stop` send one more bool beside `quiet_report`, `asks_person` (`session_stats.asks_person`, a copy in the script, pinned by the second table in `test_stop_quiet_verdict.py`): the message clearly asks (a marker, a question mark, an asking phrase or an order, with closed code fences, link addresses and words in double quotation marks set aside). Doubt is False, so it never makes a turn quiet. It sets `turn_asked`, read by the staff rule (*The need-you number*, 2), by a reviewer whose verdict is recorded (its turn calls when it also asks) and by the held turn's card, which is then never taken back. A third bool, `asks_outright` (`session_stats.asks_outright`, the script's copy pinned the same way), sets `turn_asked` for staff rows alone, because their reports are full of asking words (of 2,187 finished staff turns measured on 27 Dec 2026, `asks_person` raised the hand on 1,248 and this rule, as first planned, on 145); a message without it is read by `asks_person`. Pinned by `test_card_grace.py` and `test_helper_still_out.py`.

**A report can ask for a rebuild with one more line.** A fourth standing
instruction (`NEXT_STEP_HINT`) asks an agent whose finished work changed Dark
Army's own code to add `<!-- dark-army-next: rebuild -->` beside the `## Work
done` report. `session_stats` parses it in the same assistant message (`_NEXT_RE`,
closed vocabulary `NEXT_STEPS`) and only where the message carries a report: it
stamps `rebuild_marker_at`, **never `marker_at`**, so the row is not waiting on
anybody and `finished_quietly` is unchanged. The stamp belongs to the report: it
survives chatter and is cleared by the person's next genuine prompt, or
withdrawn by a newer report without the marker. `_enrich_agent_stubs` publishes
`rebuild_offered` (`rebuild_state.offered`) only for a row whose enrolled root
equals `enrollment.self_root()` exactly (a card worktree is not the own
checkout), while the Mac can rebuild, and until a successful rebuild that
*started at or after* the marker's clock (`rebuild-stamp.json`). Claude only.
Pinned by `test_rebuild_marker.py`.

**The report is structured for drawing, never for state.** `work_report.parse` (pure, no file) splits `last_report` into Asked / Changed / Verified / Unchecked / Card, `nothing_unchecked`, `why_not_automated`, `labelled` (False, headline empty, for an unlabelled report), `cut` and a one-line `headline` (`Changed: … · 2 verified · nothing unchecked`); `_enrich_agent_stubs` publishes it as `work_report` beside `last_report`, absent where there is none, and both clients draw it through `WorkReport`. `alerts.py` uses the headline as a Stop card's body when no summary was left, and in the `report` rule: one silent Mac banner "<who> finished" (`kind` `finished`) for a `sleeping` row whose report is fresh (quiet within `FINISHED_IDLE_GRACE_SECONDS`) with no card or prompt, once per report (one seen while muted, drawn in the panel's terminal pane or carried by a card counts as delivered), re-armed when the report clears, outside the per-session cooldown both ways; `notifier.post` sounds no `finished` kind. No card, no chime, no inbox entry, no bucket, no buzz (`withheld:finished`). Pinned by `test_work_report_parse.py` and `test_alerts.py`.

**Lead Agents' every reply is quiet, by origin rather than by transcript.** The standing lead session (`mission.py`, `docs/context-host.md`) answers the question a person typed at it and waits for the next; that wait is not a request for the human. `_handle_message`'s `add` path asks `_mission_reply` **before** `_finished_quietly`, on the same site and with the same outcome: when the session's origin stamp — off `_session_states[sid]["origin"]`, else the stamp the message itself carries, since the state may not hold it on the very first Stop — parses to the kind `mission`, the Stop or Notification raises no card, chimes nothing, drops an earlier card, and `_update_session_state(quiet=True)` writes `idle`. Unless its last words clearly ask (*The need-you number*, rule 2), the row sleeps under *Idle*, counts nowhere on the strip's attention figure, buys no push and no Live Activity, and is evicted on the ordinary 300-second clock like any quiet row (a card would have exempted it). Reads no file. **This is not a fourth place the daemon acts on a session**: like the parking rungs and the work-report rung it *withholds* a card and performs nothing — no keystroke, no banner, no eviction. `StopFailure` is never quiet here either. Pinned by `test_mission_control.py`.

## Staleness eviction

Sessions with no events within the timeout are evicted; the timeout is `preferences.DEFAULTS["session_timeout"]` = 300s, handed over once at startup. No sessions = sleeping.

## Liveness eviction

Sessions whose PID is gone are evicted immediately; sessions that never got a PID are evicted after a 90s grace (`PIDLESS_GRACE_SECONDS`). Sessions in the waiting bucket (`_waiting_on_human`, which asks `categorize()`) are exempt and fall through to wall-clock staleness.

**A hosted terminal that still runs keeps its row.** The pidless rung asks `_hosted_and_running` right after the `terminal closed` rung and skips the session, whatever the provider and however quiet, as the staleness pass does. The broker's list is the witness, so the exit of the terminal still retires the row at once.

**Where a Claude pid comes from** (`_ensure_session_pid`), in order: the hook's own, the roster's, Claude's registry (`~/.claude/sessions` and every registered account's `<config_dir>/sessions`, `*.json` only, the first folder winning), and last the hosted terminal's own child (`_hosted_child_pid`, broker link up; the terminal by name, else by the Lead Agents record). The last two are refused when another session holds the pid or the process is not Claude. A stored pid that no longer names a session process over a running terminal is replaced by that child rather than evicted.

**A lead tab that lost its row gets it back** (`_restore_lost_tab_rows`, at the end of each liveness pass, broker link up, registry memo only). For each open tab of the Lead Agents record (`_open_lead_tabs`), the row is written again only when exactly one registry entry names the terminal's child (a leftover file in another account's folder restores nothing) and it says `idle`, no session holds that pid, the id is neither a row nor in the buckets, any tombstone ended `evicted` or `no process` (a cleared or closed chat never returns), the folder is still enrolled and the process verifies. The row comes back `idle` and stamped `mission`; the next enrich binds the terminal. Counted as `lead_tab_row_restored`. Pinned by `host/tests/test_hosted_tab_never_evicted.py`.

**A Grok turn outlives its tab.** Grok's hooks run under the shared `grok agent leader`, a separate process, and a turn already running carries on when the terminal dies — VS Code's main process ran out of memory on 21 Sep 2026 and every tab went, while the session on the board-search card kept implementing, spawned its verifier and flagged its hand-check with no terminal at all. Grok drops the id from `active_sessions.json` with the tab, so the roster says gone and the hook grace (`GROK_ROSTER_GRACE_SECONDS`, 20 s) ran out on every wait for a subagent; Dark Army showed the card as ended and the row as finished, again on every hook. Both liveness paths — the roster pass (`_grok_hook_state_stays`) and the pidless eviction — now accept one more witness, `_grok_headless_turn_alive`: the row's last hook state is mid-turn (`working` / `thinking`) **and** the session's own directory, or a live child's (`grok_roster.last_activity` over `events.jsonl`, `updates.jsonl`, `chat_history.jsonl`), was written within `GROK_HEADLESS_GRACE_SECONDS` (5 min). A tab closed after Stop was last seen `idle`, so the witness does not apply and it ends at the roster grace as before. A row that stays while its id is absent from the roster publishes `tab_gone` — waiting, a pid that still looks like grok, a hook that just refreshed `last_event`, or that witness — except a never-listed id still inside the 20s roster lag. That lag is `busy_since` (set once at the start of the stretch); hooks rewrite `last_event`, so a fresh hook is not the lag. An id in the previous `_grok_records` has been listed. A return to the live roster clears the bool. A row the stay returns false for — its pid now belongs to another live session — is not stamped. Jump and the hosted terminal are withheld (`can_jump`, `own_terminal` and `can_terminal_input` false). `last_report`, lifted from `chat_history.jsonl` on the enrich pass, is the report both clients already draw. An idle row still ends at the roster grace, and the tombstone keeps the bool and the report. Pinned by `host/tests/test_grok_headless_turn.py`.

## Subagent tracking

`SubagentStart`/`SubagentStop` hooks track active `agent_id`s per session; a session with active subagents is never evicted and counts as "working". Grok's hook often has only `subagentType` and fires `SubagentStop` *inside the child*, so the converter prefers `subagent_id`, attributes start/stop to `parentSessionId`, and `_sync_grok_subagents` replaces a stale type-set from `chat_history.jsonl`. `subagent_spawns` is the timed companion to `subagents_seen` — `[role, at]` per start, never deduped, newest `MAX_SUBAGENT_SPAWNS` kept, persisted with the state and dropped on restore when it is not a list — read by `_record_card_stages` to fill a batch member's trail from its own window alone.

## Finished sessions

`_finished`, `FINISHED_RETENTION_SECONDS` = 30 min. Every removal path routes through `_forget_session(sid, reason)`, which leaves a tombstone so *Recently finished* can still show what a run cost. Codex has no hook stream to forget, so `_settle_codex_stop` and `_refresh_codex_records` write the tombstone themselves; `_collect_agent_stubs` emits **one row per session id**, first source winning. `finished_at` is the session's `last_event`, **not** the removal time. The `finished` bucket is assembled in `_enrich_agent_stubs`, **not** in `_reconciled_categories()`, and also holds live sessions quiet past `FINISHED_IDLE_GRACE_SECONDS` (2 min), flagged `alive`, so the panel's `idle` KPI = Sleeping + the live rows here. Background agents are tombstoned on vanishing from `claude agents --json`. Finished entries are excluded from signal evaluation. In memory only — a restart forgets.

**A person may open an ended Grok session again** (`reopen_finished_session`, wire `reopen_session`, desk only, advertised by `can_reopen`). It runs `grok --trust --resume <id>` in Dark Army's own terminal whatever the launcher, in the session's recorded folder, through `open_adhoc_terminal` and every guard it has. A session live anywhere is refused: two processes on one id would write one history; so is an `evicted` one. `--trust` is passed only inside the project's own checkout or its worktrees (`dispatch.same_checkout`); in a clone nested in the project Grok asks. Grok keeps the grant in `~/.grok/trusted_folders.toml`, and un-enrolling does not withdraw it. The tombstone goes when the session reports itself, by the ordinary rule. `host/tests/test_reopen_session.py`.

**A person may drop a tombstone early** (`dismiss_finished_session`, wire `dismiss_finished`, advertised by `can_dismiss`). Only a real tombstone: `_category == "finished"`, `alive` False, `end_reason != "evicted"`. **`evicted` is never dismissible**: it is staleness, not a known end, and `recent_owners` and `_mid_turn_quiet_ids` read those. The press re-checks and refuses in words (`DISMISS_LIVE_REFUSAL`, `DISMISS_EVICTED_REFUSAL`, `DISMISS_PROMPT_REFUSAL`); no tombstone answers `already dismissed`. A success pops it and stamps `_dismissed_finished[sid]`; `_record_finished` skips a `last_event` no newer than the stamp (the same run reported twice), so the row stays gone unless the session runs again.

## A finished session's scratch folder

Agents fill each Claude session's scratch folder under `/private/tmp/claude-<uid>/` with build copies nothing cleared: about 17 GB on 5 Dec 2026. **The folder can move**: Claude Code's `CLAUDE_CODE_TMPDIR` puts `claude-<uid>/` (and `cc-socks/`) under another folder in the same layout, and `scratch_sweep.claude_temp_dir` follows it — the daemon's own environment first, then the `env` block of `~/.claude/settings.json`, else `/private/tmp`; read once at the daemon's start, and anything unusable falls back to the default. Every account's `settings.json` must carry the same value, or a session under a launch account writes where the sweep does not look. Loose `da-dd-*` DerivedData is matched in `/private/tmp` whatever the setting. `scratch_sweep.py` is the one module that deletes any of it, after `jobs_store.py`'s shape — a whitelist rather than sanitising, resolve before comparing, a symlink refused at the top and never followed inside (fd-based `rmtree`; a child link is unlinked), one auditable place.

**Three shapes, nothing else.** `claude-<uid>/<one component>/<session uuid>` (the per-session folder: `scratchpad/` in the older layout, `tasks/`, `started/`, `images/` in both), `claude-<uid>/s/<digits>` (the newer layout's scratchpad) and loose `/private/tmp/da-dd-*` DerivedData. The `s/<digits>` folder is tied to its session by the session's own transcripts: the `attachment` record of type `environment` carries `snapshot.scratchpadDirectory` (CLI 2.1.310 onwards; the last one wins, read incrementally to `MAX_TRANSCRIPT_SCAN_BYTES`, opened `O_NONBLOCK` with the regular-file test on the descriptor, since the path is a hook's claim). A claim resolving to any other shape, depth or session id names nothing. A folder that holds a `.worktrees` entry, or anything named `.git` that is not a folder (a git worktree's marker), at any depth, is skipped and logged, never deleted, by the timer and the press alike. `/private/tmp/claude-XXXX-cwd`, `darkarmy-state.json`, `panel/.build`, card worktrees and `~/.dark-army` are never candidates.

**The transcript is found under every account.** For a session that ended, the sweeper uses the daemon's own resolver, `BobDaemon._claude_transcript` (the hook's claimed path, then `~/.claude/projects` and every launch account's `projects`), when the end carried no path; a sweeper built without one finds nothing and keeps folders.

**Every record of a live session counts.** One id can have two transcripts (two accounts), and `resolve_transcript` answers a remembered one while it exists, so for live sessions the sweep searches afresh: `session_stats.find_transcripts` searches `~/.claude/projects` and every account's afresh at the start of each pass, never through `resolve_transcript`'s caches, and the daemon adds the hook's claimed path (`BobDaemon._claude_transcripts`). A folder any record names is the session's own, the folders of an ended session whose process is still alive are protected by every record too, and the search is repeated before each delete. A `TranscriptIndex` lists each project folder once per pass instead of asking it for each session, and a listed name is still looked at by name. A folder is asked by name for every session when it cannot be listed, cannot be searched, changed within the last two seconds or moved while it was listed, so a listing only ever rules out a file that is not there. The ended sessions' search and each repeat share the pass's index, so a repeat costs one `stat` per project folder: a folder is listed again only when it is new, its identity, mtime or ctime moved (a file added, a permission changed) or the last look could not be believed. The index lives for one pass or one report and is never kept on the sweeper. The records already known are read again. A projects folder that exists and cannot be listed or searched makes the search incomplete, which is treated as an incomplete running-session list (guard (2)).

**A live session that is not placed holds the numbered folders.** A session is *placed* when it has a record and each one passes by itself: read to the end and either naming its scratchpad (a `s/<digits>` folder, the per-session folder, or anywhere outside `<root>/s`; a path inside `<root>/s` of another shape is a layout this build does not know), or naming none while the older layout's `<component>/<sid>/scratchpad` exists. While any live session that can have a record is unplaced (`_scratch_needs_record`: not Codex or Grok, not a background row with no process), no `s/<digits>` folder is taken, whether or not an ended session named it, no orphaned one is walked, and one INFO line names the sessions by their first eight characters (on the timer only when that set changes). Everything else is cleared as before. An ended session's entry stays pending meanwhile. The hold ends when the record is found, the session ends, or, for a CLI that writes no such record, its older-layout scratchpad exists.

**`.git` folders are not protected, and that is a choice.** They are nearly all package checkouts that can be downloaded again (about 29 GB on 25 Dec 2026). The remaining risk: a whole repository an agent cloned or created in its scratch folder, with commits or changes that exist nowhere else, is cleared like any other leftover.

**Two ways in.** `_forget_session` calls `_note_scratch_end` right after it pops the state: one locked append of `(sid, pid, provider, transcript_path, reason, monotonic)` to a bounded queue (`MAX_PENDING`), no `stat`, no read — only for `SCRATCH_END_REASONS` (`ended`, `stopped`, `closed`, `no process`, `terminal closed`) and only for Claude. **`evicted` is not in it**: wall-clock staleness is a statement about Dark Army's bookkeeping, and a session five quiet minutes into a build reaches it with its DerivedData still being written (*Silence is not a lost session*). `cleared` is not in it either: after `/clear` the same process carries on, so its folder waits for the idle sweep or a later real end; the SessionEnd `/clear` also fires arrives as `ended` with the pid still alive, and the owner gate holds it. `unenrolled` and `""` are bookkeeping. The second way in is the orphan sweep: every folder of the three shapes that no live session owns, removed once nothing in it has changed for `IDLE_SECONDS` (12 hours) — folders for sessions Dark Army never saw, number-named folders nobody claims, loose `da-dd-*`. An entry still waiting after `PENDING_MAX_SECONDS` (24 h) is dropped; the idle sweep is its backstop.

**The guard is ownership plus disuse, re-checked at the moment of deletion.** (1) The target resolves strictly inside one of the shapes, is no symlink and is this user's (`/private/tmp` is world-writable); it is emptied through an `O_NOFOLLOW` handle, children by `dir_fd`, never by name again. (2) No live session owns it — its uuid is not a live id, it is not a scratchpad any of a live session's transcripts names, and, for a `s/<digits>` folder, every live session that can have a record is placed — asked of the loop before each deletion (`live_ids()`, `run_coroutine_threadsafe(...).result(timeout=5)`), never taken from an earlier snapshot; a timeout or an exception keeps the folder. Live is `_session_states` ∪ `_agent_records`, the records the buckets come from, joined to every running session below. **The running-session lists:** `_evict_stale_sessions` forgets a quiet session without looking at its pid, and the roster does not bring a second-account session back, so each pass also reads `~/.claude/sessions` and every launch account's `sessions` afresh (`session_registry.read_registry_strict`, never `_registry_cached`; asked again before each deletion). An entry whose pid is still a Claude process (`_still_our_process`) owns its folders and must be placed like any live session, even where a roster row without a pid says it has no process. A list that is not complete (a folder that exists but cannot be listed, a file that cannot be read or parsed, an entry with no usable id or pid, more than `MAX_FILES` files) or a transcript search that is not complete, means no folder is taken in that pass and the report offers none, the folders of sessions Dark Army saw end included (their entries stay pending), and one INFO line says why, naming no path (on the timer only when the reason changes); a missing folder is empty, and a file gone between listing and reading is a session that ended. (3) No process of this user has a cwd or an open file inside it, from one `psutil` scan per pass taken only when there is a candidate (a press scans again just before each delete, *On a person's press*); a failed scan deletes nothing. (4) It has been quiet long enough: `SETTLE_SECONDS` (5 min) after a real end, `IDLE_SECONDS` for an orphan, by an `lstat` walk that stops at the first newer entry (`_next_look` keeps a young tree from being re-walked every pass). (5) On the end path, the session's recorded pid is no longer its harness (`_still_our_process`, which errs toward alive; no pid reads as gone).

**This is not a seventh place the daemon acts on a session.** It types nothing, delivers nothing and evicts nothing, never adds, removes or re-buckets a row, and runs only after `_forget_session` has already let the session go, on files Claude Code made for that session; the orphan sweep reads nothing of session state beyond the set of live ids and the running-session lists.

**Where it runs.** `_scratch_sweeper` wakes every `SCRATCH_SWEEP_SECONDS` (300 s) and awaits one `run_pass` on its own one-worker executor (`thread_name_prefix="scratch"`, made on first use) — never the loop and never the default executor, where a multi-gigabyte delete would stall snapshot and transcript reads. The timer's pass holds `_chore_turn` around that one hop, so it and a readiness measurement never work together (`docs/machine-load.md`); a press (*On a person's press*) never takes it. The turn is taken before `run_pass` starts, so everything a deletion rests on is read inside it. `_shutdown` sets the sweeper's stop flag first (checked between folders and between a folder's children; nothing joins the worker, so a delete under way, which can be a whole scratchpad tree, ends with the process), cancels `_scratch_task` with the other `_BACKGROUND_TASKS` and shuts the executor down without waiting. **Nothing is persisted**: a restart loses the queue, and the 12-hour sweep is the backstop. **Under pytest it is inert**: `default_roots()` answers None when `pytest` is loaded, as `paths._home()` moves, so a test-built daemon never touches the real folders; the tests pass explicit `Roots` under `tmp_path`.

### On a person's press

Settings ▸ Advanced ▸ Temporary folders reads and frees the same folders (`BobDaemon.scratch_space_report`, `free_scratch_space`). **One verdict, two callers**: `ScratchSweeper._verdict` holds every condition (live owner, owner process still alive, a running-session list or transcript search that is incomplete, an unplaced live session for a numbered folder, `.worktrees` or a git worktree, whitelisted target, quiet, held), and the pass and `report()` both ask it; the report is the pass's own enumeration (orphans, plus the folders of the pending queue read without draining it) with `survey(..., measure=True)` walking every tree whole so a kept folder's size is complete. There is no second classifier, so the figure the button names is the figure the press frees when nothing changes in between (`test_the_figure_offered_is_the_figure_freed`).

**The threshold is a parameter.** The timer calls `run_pass()` and an orphan must be quiet for `IDLE_SECONDS`; a press calls `run_pass(idle_seconds=SETTLE_SECONDS, recent_owners=...)` and it must be quiet for five minutes. Below `IDLE_SECONDS` the pass neither reads nor writes `_next_look` or `_deferred`, which memoise the 12-hour answer. The folders of an ended session whose own pid is still its harness are protected at any quiet, so the orphan step never takes one at five minutes.

**`recent_owners` extends guard 5 to recent tombstones.** A session forgotten as `evicted` is wall-clock staleness, not an end, and its process can still be running; at 12 hours that hardly matters, at five minutes it does. The daemon hands the worker `(sid, pid, provider)` from `_finished` (30 minutes of tombstones, copied on the loop, no `psutil` there) and the worker keeps every folder of a sid whose `owner_alive` is true, in the report and the press alike. Past the tombstone, the running-session lists of guard (2) hold the folder for the timer, the press and the report alike.

**A press and the report also read the process table** (`claude_processes`, `unlisted_sessions`): a running Claude session in no list is found through its own `CLAUDE_CONFIG_DIR`, whose `sessions` folder names it, and one that cannot be placed keeps every folder. While such a session runs, every numbered folder stays, because its records are not searched. A process counts as a session when its first or second argument has the file name `claude` and the next word is neither a `claude` command (`dispatch._SUBCOMMANDS`) nor one of Claude Code's own service processes (`scratch_sweep._SERVICE_WORDS`: its daemon, pty host and Chrome bridges). A process with no argument list is treated as one whose arguments cannot be read. A listed pid is excused only when its own account folder names no session for it. On a press the walk of the folder and both process looks are taken again just before each delete; a failed look stops the press there, and one that had already removed a folder says so (`SCRATCH_STOPPED_REFUSAL`). The timer keeps one walk and one scan per pass and does not look for unlisted sessions.

**The residual risk is stated, not hidden.** On a press: a session in another pid domain, a Claude started under another program name, and a program left over from an ended session can each lose a folder that is quiet for five minutes and holds nothing open. On the timer: the same, and also a running session in no list, after 12 quiet hours, by choice. Loose `da-dd-*` build folders are tied to no session, so one a running session made goes too once it is quiet for five minutes (12 hours on the timer) with nothing open in it.

**The door.** `GET /api/scratch-space[?fresh=1]` and the verb `scratch_free` are desk-token only (`_authorised`: token and Origin), absent from `SESSION_READS`, `SESSION_ACTIONS`, `LAN_ACTIONS` and `REMOTE_ACTIONS`: neither the phone nor an agent can measure or free. The reply is figures only (`SpaceReport.as_dict()`; no path, session id or folder name). A report is cached `SCRATCH_REPORT_MAX_AGE_SECONDS` (300 s), concurrent asks share one walk and a measure happens only when the panel asks (the Advanced page shown, or Measure again). The press is one job on the sweeper's one worker (a press, a measure and the timer's pass are serialised), refused with `SCRATCH_BUSY_REFUSAL` while one runs; a process look that fails before the first delete removes nothing and says so in words (`SCRATCH_UNCHECKED_REFUSAL`). Each press the worker answered sends `scratch_freed` (`analytics/events.md`). The press re-asks the live ids per candidate while the report asks once, so a press can free less than the button named, and can free more when an unplaced session is placed or ends, or a folder turns quiet, after the measure; the reply carries the real figure. Like the timer's pass it is **not a fourth act**: it types, delivers and evicts nothing. Pinned by `host/tests/test_scratch_space.py`, `ScratchSpaceTests.swift` and the desk-only entry in `test_api_server.py`.

Agents are told to keep build output in their own scratch `build/` folder (`BUILD_SCRATCH_HINT`, `docs/agent-pack.md`, *Build output*), and the `/buildidea` close-out empties `$SCRATCH/build` once the folder resolves inside `claude-<uid>` (under `/private/tmp` or `CLAUDE_CODE_TMPDIR`). It leaves the whole build folder when anything inside is named `.git` and is not a real folder, or when a folder in it cannot be read. Pinned by `host/tests/test_scratch_sweep.py`.

## Silence is not a lost session

`board_queue.needs_you` is the daemon's own "this card lost its assistant" bit — the Inbox's `endedWork`, and on the phone the *CARDS WITHOUT A SESSION* band with **Mark done** and **Send back** beside it. Its quiet-live rung asks `_claiming_session_ids()`, whose only evidence is hook-stream freshness, and a session emits no hook for the whole of one long tool call: five quiet minutes inside a build or a test run evicts it while its terminal, its process and its work stand exactly where they were. The queue can afford that reading (a wrong "gone" frees a slot early); this cannot, because what it publishes invites a person to bury work still being done. Measured 7 Sep 2026: a dispatched implementation session went quiet at 08:56, was evicted at 09:01:50, its card appeared under Needs you, and it left again on the next hook.

So the rung asks one more thing: that the last state Dark Army saw was the **end** of a turn. `_mid_turn_quiet_ids()` reads the tombstones `_forget_session` leaves and keeps those whose `end_reason` is **`evicted`** alone — wall-clock staleness, the removal this file already calls a statement about Dark Army's bookkeeping rather than about the tab, and never `no process`, which is a real end — and whose frozen state is in `board_queue.MID_TURN_STATES` (`working`, `thinking`). One reading per frame beside `active`, passed into both `_decorate_card_for_snapshot` and `_needs_you_drifted` so the published bit and the frame it buys cannot disagree. The intended case is untouched: a session that finished its turn and went quiet with its terminal open was last seen `idle`, so its card still asks for a person, and the tombstone's own 30-minute retention is the bound past which silence alone is answer enough. Pinned by `host/tests/test_needs_you_cards.py`.

**A card that waits to start is not in Needs you.** Ahead of the link rungs, `needs_you` answers no for an In progress card that is queued or whose folder is being prepared (`board_queue.waits_to_start`: the card's `queue_state` and `_worktree_preparing`, nothing wider); a lost place or a refused start brings it back, and Bearings counts it as queued, never stuck. **Each stop has its own mark** (`needs_you_mark`: the session and the whole second it ended, 0 while quiet, or a digest of `no_work_note`), so a Dismiss hides that stop alone; `InboxAckStore.settle_ended` drops it with the stop, once the first agents snapshot exists, and carries a quiet card's hide over to its ended mark. Pinned by `host/tests/test_needs_you_queued.py`.

**A stopped merge asks only when nobody carries it** (`_stop_unwatched`): a Done card whose merge ended on a conflict, a failed check, unsaved edits (the main folder's or its own), any other block, a goal's spent tries or a review's STOP, and that Dark Army is no longer trying (`docs/card-worktrees.md`, *Review and merge*). It is carried while a Fix assistant is at work, while the Chief Agent is alive, or while the card's open Lead tab holds this very mark in its record (`_compose_leads_told`); a Lead's name alone carries nothing, and a reviewed stamp hides nothing. The stop is decided once, from the stored row, and published as `merge_stop_mark` (`merge_stop:<kind>:<digest>`, or `review_stop:<tip>`); no client derives it. A new press takes the mark off the card, and with it a Dismiss, so the same stop asks again. Such a card stays on the frame however old (`BoardStore.done_merge_stopped`). Pinned by `host/tests/test_needs_you_cards.py`.

`being_worked` (`board_queue.being_worked`) asks whether a turn is still open, and `confused` alone cannot say: a failed tool marks the entry `tool_snag` (the turn goes on), and an idle reminder or a settled held turn pops it. It is saved with the session, read only beside `confused`, and absent means the turn is over. A `SessionStart` from a resume marks its `registered` entry `turn_closed` so it does not read as open; one from a compaction keeps the state it found. A usage limit whose `continue` is in flight still counts. The Chief Agent's briefing reads it too (`_turn_snagged`): such a turn is still running, so nothing it has written is taken as a report (a turn that ended parked is over).

## Auto-compact

`autocompact.py` decides, the daemon types. `ctx-full` fires at `signals.CTX_CRIT_PCT` — 85%, from 90% on 25 Sep 2026, the Strands Harness default (`docs/harness-token-policy.md`), which the clients' red context figure and the card's health line (`run_health.CTX_WORRY_PCT`) match, pinned by `test_signals.py`. A session whose `ctx-full` signal is up — or `ctx-runway` at `crit` — in a terminal Dark Army hosts gets `/compact` typed onto its **input line** (`session_io`'s pty write), and the signal is marked `handled`. **The channel cannot carry this**: Claude Code and Grok expand `/compact` on the input line. **Codex is excluded before reachability probing and policy consideration**, and delivery re-resolves the provider and refuses known Codex records/ids. **One attempt per episode**: after `SETTLE_SECONDS` (180s) the warning has gone or the session is handed back to the alert path; a send that matches no terminal re-arms at once (`note_failed`); a person's unsent words in the box hold the command and it is tried again after `DRAFT_RETRY_SECONDS` (60s), the banner up meanwhile (`note_draft`); an episode is popped after `CLEAR_SECONDS` (30s) of absence. Decided on the executor (`_decide_auto_compacts`), typed on the loop (`_flush_auto_compacts`) in a steering lane (`docs/steering-queue.md`). Preference `auto_compact`, default on; a session outside a terminal Dark Army hosts is never reachable (`session_io.can_send_text`, which asks `ptyhost.owns`), so it is left to the alert path.

## Account handoff

The fourth place the daemon acts on a session, beside auto-compact (and
`limit_resume`, by its rules), alerts and the question burst. With
`account_handoff_enabled` and the master accounts switch on, a Claude session
in a terminal Dark Army hosts — a card run (a goal's pilot included), Lead Agents' main terminal or
a tab, an ad-hoc terminal — whose account passes the five-hour or seven-day
limit while it works, or that stops on the usage limit, is replaced by a fresh
session on another account. The policy is pure (`account_handoff.py`, imports
nothing from the menu bar, spawns nothing, reads no file); the daemon half is
`daemon_handoff.HandoffMixin`. Long form: `docs/launch-accounts.md`,
*Handing a running session over*.

- **Decided on the executor, performed on the loop.** `_decide_account_handoffs`
  runs immediately before `_decide_limit_resumes` and reads the rows the
  buckets already sorted (never re-deriving them); it opens an episode only
  when `trigger` fires (or a manual request is pending), `target` finds an
  account and `launch_guard` passes. `_flush_account_handoffs` runs right
  before `_flush_limit_resumes`.
- **The steps.** `armed → asked → launching → bound → done | gave_up`, with
  `paused` between a person's typing and the next `armed` (below). A
  threshold trigger waits for a turn boundary, then types one ask (kill-line
  first, through the steering lane, kind `account_handoff`, journalled
  `ask`). A reply carrying `MARKER` and at least five of the nine headings is
  the old session's own brief; none within `BRIEF_TIMEOUT_SECONDS`, or a
  usage-limit stop, and Dark Army composes one. The launch, bind and close
  are one detached task per episode: `spawn` under `_dispatch_lock`, wait
  for the new session's first hook (`NEW_SESSION_TIMEOUT_SECONDS`), bind by
  `board.hand_over_run` (or Lead Agents' record), then `close` by
  identity — the recorded handle, not exited, same pid; never as a person, so
  no card is finished. Rebind first, close second. A card run's card is
  re-read at the ask, before the brief and under the lock before the spawn;
  Done ends the episode as `card_done`.
- **Moving early.** The same place also moves the Chief Agent and Lead Agents
  before their limit (mode `approaching`, its own switch; the marks and the
  chooser are in `docs/launch-accounts.md`, *Before the limit*). An episode is
  `armed` and resting: nothing typed, no slot held, `owns` False. Each tick
  re-checks that the account still nears its limit and another still has the
  room, and that no Chief Agent hand-off was opened on the session meanwhile,
  and drops it silently when not. With the hand-off switch on, a working
  session past the person's own limits leaves this rest for the ordinary move,
  which needs no quiet minutes. After `QUIET_SECONDS` at a turn
  boundary with nothing typed, and with the slot free, it is `asked`, and from
  there is aged from the ask; `launching` waits for the reply's turn to end.
  A limit card while it rests or is asked turns it into a `rate_limit` move
  (composed, to `target`'s account). A person typing, or the session running
  again before the bind, pauses it, and quiet re-arms it. An ask that could
  not be typed (the person's unsent words) returns it to resting, and unsent
  words stop the spawn, bind and close. Any other move whose ask is refused for
  unsent words is paused the same way a typing person pauses it (quiet, at most
  `MAX_TRIES`), so no brief is composed past them. A tab resting two minutes is filed
  `finished` with `alive`, and counts as resting (read for this move alone:
  any other hand-off skips it and is forgotten there, and a "hand off now"
  press waits for the session to wake); a brief that asks something
  files it `waiting`, and its turn still counts as ended. A given-up one is
  forgotten after `LINEAGE_COOLDOWN_SECONDS`, or at once when the row carries
  a limit card. This is the account hand-off's
  place, not another; holding what waits for a moving Lead is not a place
  either.
- **Held while it moves.** In `asked`, `briefed`, `launching` and `bound`
  (`_handoff_holds`, any mode) no Chief Agent briefing goes to the moving
  session and nothing waiting is typed into it (a replacing hand-off into its
  running turn and the wait nudge included): a typed line would read as the
  person typing and pause the move. A tied message stays in its line; an
  untied hand-off may still go to a free Lead (`_delegate_rebalance`). A
  report or question already finished is taken just before the ask
  (`_chief_collect_before_move`), the ask is not counted against a report
  still owed, and the brief itself is never read as a report
  (`_handoff_is_brief`) unless the move gave up with a hand-off still open. At
  the bind the briefing state, the hand-off, the waiting lines and a Lead's
  open questions follow the successor (`_chief_follow_successor`), and a Lead's face with it; nothing is
  typed into the successor until its opening turn is over. Holding types and
  delivers nothing, so it is not a place where the daemon acts on a session. A
  pause, a give-up or a forgotten episode ends the hold by itself.
- **Precedence with `limit_resume`.** While the hand-off owns a sid
  (`HandoffPolicy.owns`) `_decide_limit_resumes` opens no episode and the row
  carries no `limit_resume_at`. When the hand-off gives up, `owns` turns False
  and the limit card, still up, gets its `continue` on the next tick. With no
  account with room it never opens.
- **The person outranks it.** Nothing advances while a permission prompt, a
  question or a reply the person has not read is up; a second
  `UserPromptSubmit` after the ask, or a prompt before the bind
  (`_prompt_submits`, in memory), is "not now": the episode **pauses** (the
  new pane, if any, is closed), still `owns` the session and holds the one
  slot, waits until the session has had no prompt, permission, question or
  unread reply for `QUIET_SECONDS` (a limit card counts as quiet), then
  re-arms and tries again, `MAX_TRIES` in all and always within
  `GIVE_UP_SECONDS`. The third interruption ends it as `person_typed`; one
  after the bind is not retried. Every give-up the policy decides (waiting,
  ask not queued) is logged as `session_handoff_failed` with `tries` and
  `step`, and `session_handed_off` carries `tries`. A prompt Claude Code submits by itself (a
  helper's hand-back, a task notification) is not a person: the hook handler
  marks it `machine_prompt` and it is not counted. Nor are Dark Army's own lines (a briefing, an autopilot or goal-thread wake, the analytics review, a card milestone, a fleet channel event), which the handler marks `own_prompt`; a delegation, a reply and the ask still count. When a usage limit ends
  the wait before any ask, the count starts at that moment. One episode per
  session; a lineage is not moved
  again for 30 minutes; one hand-off at a time.
- **A person's switch to the local model.** The same machinery, opened on a
  press (`switch_local`, `BobDaemon.switch_to_local`) with mode `local`,
  straight in `LAUNCHING` with a composed brief: no ask is typed, so no
  steering-lane kind. Not a seventh place the daemon acts: it fires only on a
  person's press, like `stop_session`. It ignores the account switches (the
  press is the consent), the lineage cooldown does not apply, a person typing
  before the bind ends it as `person_typed` with **no retry**, and `owns(sid)`
  is True from the instant the verb returns so `limit_resume` types nothing.
  Contract: `docs/local-model.md`, *Switching a limited session to the local
  model*.
- **The quiet reply rung.** The ask's own `Stop` would raise a Needs-you card
  and a push; `_handoff_reply(sid)` — beside `_mission_reply` — withholds it
  while an episode is `asked`. Like `_mission_reply` it raises nothing, types
  nothing and delivers nothing, so it is not a seventh place.
- **Why a fourth place** (since then the stuck-turn nudge made five). It types (the ask) and opens and closes terminals,
  which only the first three did, so it is named. It starts no card, moves no
  column and never finishes one.
- **A busy launch waits and tries again.** A spawn refused by a sentence
  `dispatch.is_transient` names (the cooldown after another start, the machine
  or the project busy, a card's worktree still being prepared) moves the episode `launching` to `paused` on a timer,
  `retry_at`, `BUSY_RETRY_SECONDS` (30 s, never under
  `dispatch.DISPATCH_COOLDOWN`), through `HandoffPolicy.retry_later`. It keeps
  its brief and the consent baseline, so nothing is asked twice, holds the one
  slot and `owns`, relaunches (`LAUNCH`, or `COMPOSE` with no brief) and counts
  against `MAX_TRIES`; after the last it ends `launch_refused`. A person typing
  during the wait turns it into the quiet pause. Every other refusal, and a
  switch to the local model, gives up at once. The row reads *waiting for
  another start to finish*. The log says why: one INFO line per refused spawn
  (the refusal's words and whether it retries) and one per (session, reason)
  when a session stopped on its usage limit is not moved (no account has room,
  with each candidate's usage, or the launch guard's word). The diary's two
  events carry `busy_retries` when above 0.
- **Crash scenario.** Journal action `account_handoff` with steps `ask`,
  `spawn`, `close`, all `NEVER`: a restart in the middle logs
  `action_interrupted` and recovery never repeats a step; the person may see
  two rows and closes one (`test_crash_points.py`).

## The Scout Agent's lines

The eighth place: at most one line a day naming what Dark Army collected, and
one for each reading he asked for that has finished, typed into his own tab
while it is idle with an empty input line (`_scout_flush`,
`docs/scout-agent.md`). Behind the same kill switch as a start.

## The Lead lines of the Chief Agent's place

The seventh place (the Chief Agent's briefing) covers, beside the briefing
and a coordinated card's milestones, one fixed line into a Lead Agents tab
that is waiting inside its own turn while it holds a line of the Chief
Agent's (`_lead_wait_nudge`): only while he is alive, once per tool call,
three per hand-off, never over a prompt or a question, typed as the briefing
is and never replayed. A replacing hand-off typed mid-turn is his own
delegate call, not a place of its own. `steering.TYPING_SITES` is unchanged
(`docs/chief-agent.md`, *A Lead never waits inside its turn*).

The place also covers a Lead's fresh start and its close
(`daemon_lead_fresh.py`): one fixed line asking the Lead to write down where
things stand, the ordinary `/clear` (`wrap_up_session` with a `still` check
asked again in the steering lane), one hand-over line, and, after ten quiet
minutes with nothing left, `close_mission_tab` for an extra tab or the
`/clear` for the main one. All of it stops while the Chief Agent is not
running except a hand-off already given, and never touches a tab the person
typed into (`docs/chief-agent.md`, *A new job starts afresh*).

And it covers Dark Army's lines into the Delivery Agent's own tab
(`daemon_factory.py`): a step that stays stuck, a fix's outcome, a measured
result and the day's report, each once, only while that tab is free, by the
hand-off path. Dark Army never opens the tab for one
(`docs/delivery-lead.md`).

## Alerts

`alerts.py` decides, `dark_army_menubar/notifier.py` delivers. An alert types nothing by itself and rides no lane; the lane orders acts and decides none, so it is not a fourth. A signal is evaluated every few seconds to be *shown*; an alert fires once, on a transition, to be *delivered*. The policy is pure — transitions only, `waiting` and `crit` only, one per agent per `PER_SESSION_COOLDOWN`, per-session mute, and per-project quiet (`alerts_quiet_by_root`, `AlertPolicy.set_project_quiet`, resolved by enrolled root and failing open to sound), which also gates the chime and changes no bucket. **A relayed permission prompt rides the same evaluation** (`_prompts_by_session()` feeds `AlertPolicy.evaluate`) under harder rules: no cooldown, no waiting-category gate, dedupe on the request id once ever (`clear_resolved` skips `permission:` keys); the alert still says "\<nickname\> wants to run \<tool\>" and names `reveal`/`mute`, which the menu bar does not read: what the Mac draws and offers is below, *What a notification offers*. **What keeps an alert quiet is the person or the panel's own terminal pane, never another window's focus.** Muting is the banner's **Mute this agent** button (`notifier.ACTION_MUTE` → `mute_session_alerts` → `AlertPolicy.mute`), held in memory for that run and forgotten when the session leaves the snapshot. A quiet project is the Settings switch above. The one automatic suppression is the session whose Dark Army-owned terminal the panel's pane is drawing: `TerminalPane.swift` sends `panel_terminal` with its session id only while `client.visible` (and `""` on disappear), `note_panel_terminal` keeps it, and `_panel_focused_sessions()` trusts it for `FRONTMOST_TRUST_SECONDS` (15 s), empty on every failure path. That set is handed to `AlertPolicy.evaluate` as `panel_focused` and unioned with `suppressed`, so it withholds the Mac banner and the phone leg alike. `_alert_suppressed()`, the `suppressed` set, is inert in production: both its halves wait on `_panel_on_screen()`, which needs a `panel_visibility: True` that nothing has sent since the panel's own visibility heartbeat went. Nothing reads which app or Terminal window is in front: the editor extension's focus poll went with the extension (`c4499fe`), and a plain Terminal.app window in front of you suppresses nothing (`test_the_panel_pane_suppression_is_not_driven_by_a_reading_of_any_editor`). `_alerts` is a bounded record of what was decided; `_undelivered` is a **debt** drained by `_deliver_alerts()` *after* the agents snapshot is pushed — drained once; the banner leg posts at once, and the phone leg of a `card`-rule alert may wait `PUSH_GRACE_SECONDS` on the loop and re-check `_active_notifications[sid]` before its POST, dropping when the card is gone — the one place a drained alert is looked at again, stated in `docs/transport-contract.md`, *The phone leg is filtered, gated and held*.


**A blocking question in the queue is its own alert.** A question that has stopped an agent and joins the person's queue (`docs/chief-agent.md`, *The question queue*) raises one `question`-kind alert under `alerts.QUEUE_BLOCKING_RULE`, composed by `alerts.queue_alert` and raised by `daemon_chief._queue_notify` outside `AlertPolicy.evaluate`, as a door burst is: appended to the alerts tail and handed to `_deliver_batch` alone, so it takes the Mac banner (under `notification_banners`) and the phone leg (its own switches and the presence gate). Only a `blocking` item a Lead or the Chief Agent filed is announced (`chief.queue_notifies`): a `risky` question, a legacy Next, a card's decision item, and an item naming a card (or filed from a hand-off routed for one, its later reports included) that has a live Lead route at any stage, one climbed to the person too, or is already `decision_due`, make none, the card's own path buzzing it. **Once per question**, keyed on source, asking session and words (`chief.queue_notify_key`; the Chief Agent's own on the words alone, his session id changing across a restart). The keys live in `chief-queue.json`'s `notified` map (every open item's, plus at most `QUEUE_NOTIFIED_MAX` closed ones for `QUEUE_NOTIFIED_FORGET_SECONDS`), the key recorded and its write handed to the executor before anything is sent (not awaited, so a crash in that moment can lose it), and an item already waiting when Dark Army starts counts as told. A muted agent or a quiet project's gets none, and counts as told: it is not retried, and an item woken from a snooze is not announced again. The question rides the Mac banner's body only; the push `need` is the fixed `chief.QUEUE_NOTIFY_NEED`. Counted as `queue_item_notified`. A question held with the Chief Agent first (`docs/chief-agent.md`, *Held with him first*) raises nothing until it is released, and then raises once; one still held at a restart is not seeded as told.

### What a notification offers

`banner_answers.compose` decides the words and the category, `notifier.py` registers the buttons (`bob.question`: Answer… with a reply field, Open, Mute this agent; `bob.permission`: Allow, Deny, Open, Mute this agent; `bob.alert`: Open, Mute this agent; `bob.undo`: Undo; `bob.failed`: Open). A queue question's notification (`alerts.QUEUE_BLOCKING_RULE`) keeps the alert's own words and gets Open and Mute, never Answer: a typed reply would pass the queue by. **No button and no close ends a card**: there is no Dismiss, and a late `dismiss` from a notification posted by an older build does nothing. Answer… is offered for one pick-one question with an id that did not arrive as a relayed permission prompt, on a row Dark Army can type into (`can_type`), and for a current offer of at most three choices on a row that takes a typed reply; Allow and Deny only for a shell tool (`SHELL_TOOLS`, by the open prompt's tool name, never by the preview's shape) whose whole command is in the notification exactly as it will run (printable ASCII, so one line and nothing blank or reordering; no run of four or more spaces; at most `ALLOW_MAX_CHARS`; no repeated JSON key; a description is never the command). Every other tool, and every other ask, gets Open. Answer and Allow need an unlocked Mac.

**The hold.** A press is kept `HOLD_SECONDS` (5, the panel's `BoardUndoOffer.seconds`), one per ask, and a second press replaces the first; a silent `bob.undo` notification says "You answered" — never "Sent". When the hold ends the question id or offer stamp is compared with the newest row, and the daemon's own call (`answer_permission`, `answer_question`, or `reply_option_text` then `reply_to_session`) checks again. A reply goes through as the person's own words (`steering.from_door`, `note_person_typed`), as from the panel's reply box. A permission whose prompt is gone, or already holds a verdict from elsewhere, is stale: that is read on the daemon's loop immediately before `answer_permission`. Quit and Restart send what is held and wait at most two seconds; Stop everything sends nothing.

**The lost answer.** Every ending but sent and undone posts one `bob.failed` per session, "Your answer did not arrive", with the daemon's sentence ("This was already answered." where it was): a refusal, an exception, thirty seconds of silence, or a daemon that is not running. Nothing is sent again by itself, and nothing on the AppKit thread waits for the send. **A queued answer is not an ending**: the daemon's "waiting" note is the outcome `queued`, which posts and removes nothing and is never counted `sent`; if it is refused later the daemon calls `on_answer_lost` and the same notice is posted then, only while the notification switch is on (`docs/steering-queue.md`, *The real ending*).

## Where a session came from

`origin` is a session-state key and nothing else: the `BOB_COMPANION_ORIGIN` the hook handler carried, written **once** and never overwritten. Dark Army stamps it into a terminal's environment at the spawn (`origin.py`, `dispatch.spawn` / `spawn_local`), the handler carries it on **every** message the way `key` is — a `SessionStart` dropped while the daemon was restarting must not leave that session unattributed for ever — and `_update_session_state` records it first-writer-wins, a `session_start` carrying its predecessor's value across the one branch that replaces the dict whole. `_record_finished` copies it onto the tombstone, so a row keeps saying where it came from after `_forget_session` has popped its state. It is published as the row's `origin_by` / `origin_card` / `origin_line`, **all three absent** where there is no stamp — and the raw stamp itself never rides the published entry — and `origin.sentence()` composes that line on the daemon so both clients draw it verbatim. Persistence needs no migration: `save_sessions` writes every key and `load_sessions` keeps unknown ones, so an older build reads past it and a downgrade loses only the line. **It is an attribution boundary, not authentication** — a forged stamp grants nothing and every capability gate is untouched; a *missing* stamp is the honest default and draws nothing. **A Grok row is stamped off its own process, never off its hook**: Grok runs its hooks under the shared `grok agent leader`, whose environment is the terminal that first started it, so the stamp on a Grok message names whichever card *that* terminal was for (21 Sep 2026: one dark-army card on every Grok row for ten hours). `_handle_message` passes a Grok message's stamp as empty and `_probe_grok_origin` reads `BOB_COMPANION_ORIGIN` off the session's own pid (`pid_resolver.process_origin`, one `ps -E` in the executor, once per session and pid) — the one place `origin` is rewritten: replaced by the process's stamp, or cleared where the process carries none. Pinned by `test_session_origin.py`. **`launch_plan`** rides beside it (`_note_launch_plan`, claimed in `_after_state_step`, kept by `_step_session_start` and the tombstone); `_enrich_agent_stubs` publishes `model_role`, `model_line` and `model_off_plan` from it (`agent_models.model_note`), all absent without a plan, drawn verbatim by both clients.

## Session persistence

State is saved atomically to `~/.dark-army/sessions.json` on structural changes and loaded at startup with immediate stale eviction. A damaged saved entry is left out, the list as read is kept beside it in `sessions-damaged.json` and the log names the entry. An entry that is healthy but cannot be judged at startup is kept and logged, never fatal, and the Chief Agent counts as not there until his record is loaded. **The question a session is stopped on rides in the same envelope**, under its own `pending_questions` key, outside the state machine: the transcript may hold an `AskUserQuestion` late, so the `PreToolUse` hook is the first source while the dialog is up, and a transcript that does not know an ask never means it was answered. `_restore_pending_questions` takes one back only if its session survived the startup prune **and** came back `waiting`; any other row, a quiet hosted one readmitted later included, is found by the relist in the first passes. What ends one is *An open question stays listed*, above, and `_track_pending_question` writes through on any change. **Open permission questions are saved too** (31 Dec 2026), under the envelope's `open_asks` key, by request id: every `via="hook"` row's session id, helper id (may be empty), call id, tool name, `asked_at` and `claim_sha`, the sha256 of the script's claim. Never the claim, a verdict or the command. Written when a row is minted, matched to its call or ends. `load_open_asks` drops anything damaged and whatever is past `asked_at + HOOK_PROMPT_HOLD_SECONDS`, except a helper's row matched to its call. `_restore_open_asks` takes back only a session that survived: a helper's matched ask is listed at once, terminal-only, and the first pass reads its command from the helper's own record or ends it; any other is a private ticket, not listed and forgotten after `ASK_TICKET_SECONDS` (120). What makes one answerable again is the script's offer (`docs/hook-door-contract.md`, *After a restart*). `under_ask` is an additive key on the session entry, and a session left with it and no row gets that state back. An older build ignores both.

**Dark Army answers a dialog by keystroke, and the burst follows the client's widgets, read out of the installed CLI** (`answer_question` / `answer_questions` → `_type_answer_burst`): a pick-one question is its digit alone (`PICK_ONE_SUBMIT_KEYS`, empty — the digit selects and advances), a `has_preview` pick-one is digit then Enter (`PREVIEW_PICK_ONE_SUBMIT_KEYS`), a `multi_select` question is its digits then `MULTI_SELECT_SUBMIT_KEYS`, and the burst ends with one Enter wherever the client shows its "Review your answers" screen — `_dialog_has_summary`: every shape but a single pick-one question. Both flags are strict bools carried per question by the hook script and `session_stats`, defaulting to False. A CLI bump re-reads the dialog before trusting any of the tuples. Typed in its steering lane, never replayed (`docs/steering-queue.md`).

## Stuck turns and the nudge

The fifth place the daemon acts on a session, opt-in twice over, after three
read-only layers.

- **Counter (loop).** `daemon_repo_economy.py` reads a Claude session's
  transcript (`tool_trail.py`) after its hook events and applies it on the
  loop: `stuck_turn.TurnCounter` keeps the turn's highest repeat count of one
  failing call. At three it sets `stuck_repeats` (a `run_health.COUNTER_KEYS`
  member; absent reads 0); a UserPromptSubmit clears it. Subagents are not read.
- **Row.** `signals.py`'s `stuck-turn` WARN and `run_health`'s `attention` and
  `stuck` (omitted below three), never `class`; the bucket is unchanged.
- **Nudge (executor decides, loop performs).** `_decide_stuck_nudges` (beside
  `_decide_auto_compacts`) asks `NudgePolicy.consider` for running Claude rows
  at three repeats with nothing up, a live channel and no judge yet this turn.
  `_flush_stuck_nudges` **marks the turn first**, runs one cheap-model judge
  (its only output a number) and at 70 or more queues kind `stuck_nudge`
  (memory-only, never replayed) in the steering lane. At its turn the work
  re-checks turn, state, prompts and channel, then pushes the fixed
  `NUDGE_TEXT` with `push_channel_event(sid, …, {"kind": "fleet"})`.
- **Channel only.** Typing refuses a working session and a started card has no
  channel, so a session without one reads `no_channel` and is never typed at.
  The nudge never stops a turn, answers a prompt or starts, moves, merges or
  pushes anything.
- **Evictions** go through `_forget_session` (`_economy_forget` clears the
  counter, policy, trail offset and used-tool set).

## Failed tool calls

A card's run-health line says how many of the session's tool calls failed
and what kind was most common (`failed 30, mostly failing commands`).

- **Source.** `session_stats._fold_line` counts every `tool_result` the
  transcript marks `is_error`, over the whole transcript from byte 0, the
  same scope as `turns`: it survives a daemon restart and needs no Settings
  switch. Published on the row's `stats` as `failed_calls` and
  `failure_kinds`. It is not the stuck-turn watch (`tool_trail.read_since`,
  one turn, a repeated call) and adds no loop-side counter.
- **Kinds.** `tool_trail.run_failure_kind(name, text)` returns one of
  `RUN_FAILURE_KINDS`, in tie-break order: `blocked` (a refusal),
  `bad_input` (`<tool_use_error>`), `module_missing`, `not_found`,
  `shell_exit`, `tool_server` (an `mcp__` call), `other`. A closed key; tool
  output never leaves `tool_trail`. `failure_class` is unchanged (it feeds
  `signature` and `repo_facts`).
- **Reading.** `run_health.compose` publishes `failed_calls`, quantised like
  turns (exact to 20, then floored to 5), and `failed_kind`, the most common
  kind (`top_failure_kind`). Both are absent where nothing was counted: a
  Codex or Grok row (`NO_CALL_TRAIL_PROVIDERS`) and a row whose stats carry no
  count; `failed_kind` is also absent at 0. The clients draw nothing for nil
  or 0. `attention` turns amber at `FAILED_CALLS_WORRY` (20) failures that are
  at least a third of the run's turns (raw counts); `class` never moves.
- **Frozen.** The final reading keeps both under the names `failed_calls` and
  `failed_kind` in `run-health.json`, which the weekly retrospective
  (`tools/retro.py`, median and largest per run) and the planned nightly Crew
  check read. A kind outside the set is dropped on load; a resume's reading
  with fewer failed calls does not replace the frozen one. The event
  `run_health_frozen` counts each freeze.
- **Limits.** The session's own calls only: helpers' transcripts
  (`<session>/subagents/`) are not read, so an implement run's figure is a
  floor. A batch card shows the session's figure, as `turns` does.

## A goal's thread wakes a card by name

The sixth place the daemon acts on a session (`daemon_goal_thread.py`; the pure
rules are `goal_thread.py`). A goal card's own `card_messages` is one
rolling thread its cards post on; naming a card in a post makes Dark Army
type **one fixed line** into that card's session.

- **Who may post.** `dark_army_goal_post` / `dark_army_goal_read` (Claude
  only, `docs/channel-tools.md`) carry no card, session or goal id. The caller
  is resolved fresh from the port (`_board_request_session_fresh`), then to
  the **one** goal whose card (or whose child card, `goal_id`) the session
  works: none is refused (`GOAL_POST_NO_GOAL_REFUSAL`), several are refused.
  The pilot posts as the goal card; a card posts as its own card.
- **How a name resolves.** `@<id8>` (the eight characters a card's branch and
  folder carry), `@<nickname>` (case-blind, spaces removed) and `@pilot` (the
  goal card). A name written after the standalone word `fyi` is told-only, as
  is a name in both halves. A name two members answer to resolves to nobody
  (ambiguous), the caller naming itself is ignored and `@all` matches nobody.
  The reply names who was woken, who is waiting to be, who was only told and
  which names matched nobody.
- **The line.** `goal_thread.wake_line(poster_name, poster_id8, goal_title)`:
  who posted, and a request to read the goal thread. **It takes no post
  text** (a test pins the signature and the typed bytes); one line, control
  characters stripped, never a leading `/`.
- **The guards**, decided in `_goal_thread_decide` and re-run at the lane's
  turn in `_goal_thread_wake_now` (the one typing site, kind
  `goal_thread_wake`: memory-only, never replayed, no journal): the target is
  a card of the caller's goal, `link_state == "live"` on the session Dark Army
  started, its goal running (`goals.goal_running`), not Codex, stopped
  (`_reconciled_categories()` `waiting` / `sleeping`, the reading
  `_type_goal_wake` uses), no permission prompt and no question up (both
  readings, as `_message_card_now`), the pid re-resolved, the Enter held back
  by `still_clear`. The pilot is woken through the same body, never through
  `_reach_goal_pilot`: a card's post must never close the pilot's tab.
- **The cap.** At most `WAKES_PER_HOUR` (3) wakes per target card per rolling
  hour. Past it the post is stored as told-only for that card and the pilot is
  told "<name> hit its wake limit".
- **A busy card.** A card mid-turn (or behind a dialog, or with a person's
  unsent words in its box, which spends no wake) has its wake **held**,
  one entry per target (a second post joins it). Each reconcile pass
  (`_flush_goal_thread_wakes`, after `_flush_goal_starts`) types it once the
  card has stopped and writes a note, "Woke X for Y's post". After
  `HELD_WAKE_SECONDS` (30 minutes) it gives up with a note; if the goal is no
  longer running or the card is no longer live on that session, it is dropped
  with a note.
- **A goal that is not running** (paused, finished, waiting on a decision)
  stores the post as told-only and wakes nobody. A hard refusal is only a
  caller that works no card of exactly one goal.
- **The person's copy.** A person's `message_card` to any card of a goal also
  writes a `user` post on the goal's thread (`_goal_thread_copy_person`),
  marked as theirs and fyi for the pilot. It wakes nobody and never raises.
- **Rows and measures.** A post is `kind "post"`, `via "goal_thread"` with the
  daemon's own `delivery` words (`card_messages.delivery`, added without a
  version of its own); a held wake's outcome is `kind "note"`, author `bob`.
  The diary lines `goal_thread_post`, `goal_thread_refused` and
  `goal_thread_wake` carry counts and enums only, never a word anybody wrote
  (`analytics/events.md`); `goal_thread_post` also carries `pruned`, the
  number of older rows the write cleared.
- **The thread's own room.** Goal-thread rows (`via "goal_thread"`) are
  counted apart from the card's ordinary messages: `MAX_THREAD_MESSAGES` still
  bounds those, and `GOAL_THREAD_MAX_ROWS` (200) bounds the thread. A full
  thread never refuses a write: at 200 the oldest goal-thread rows are deleted
  in one batch until `GOAL_THREAD_KEEP_ROWS` (150) remain. The delete's own
  `WHERE ... via = 'goal_thread'` is the guard that no other row is touched.
  It is a batch so `thread_count` moves on every write: the card sheet
  refetches on that count (`threadFetchKey`) and a one-out-one-in window would
  freeze it. Trimmed rows are gone (the originals of a person's messages stay
  on the card they were typed to); reverting the code restores the old cap.
- **A poster's rate.** Each posting card, the pilot included, may post
  `POSTS_PER_HOUR` (20) times in a rolling hour (`post_rate_allows`), keyed on
  the card so a fresh session shares the budget. Over it, the post is refused
  in words (`post_rate_refusal`) before any wake is decided, stores nothing and
  wakes nobody. The person's copies and the held-wake notes are exempt: a
  person's typing and held wakes bound them, and neither may be dropped
  because the thread is busy. Memory-only, like the wake cap.
- **Memory-only.** The wake times and the held wakes are lost on a restart;
  the posts stay on the thread, and the cap resets.
- **A limit.** A goal runs one card at a time (`_decide_goal_starts`), so
  today the cards woken are the pilot and a card a person started beside it.
