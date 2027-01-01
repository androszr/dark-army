# The channel's inbound verbs

The thirty-eight tools `channel_server.tools_for_host` advertises, in full. Lifted out
of `CLAUDE.md` for the reason the other contract documents were (6 Sep 2026):
that file is the current contract and is held under 30,000 UTF-8 bytes
(`host/tests/test_claude_md_size.py` pins the ceiling), and this is the
per-verb argument behind three lines of it. Nothing here is new; every
paragraph was `CLAUDE.md`'s and is reproduced unchanged.

**Every request is answered.** A handler that raises still answers its id —
an `isError` result for `tools/call`, a JSON-RPC error otherwise
(`_answer_failed`) — because Claude Code waits thirty minutes on an
unanswered tool call. `session_cwd` never raises: a session whose card folder
was released under it falls back to the shell's `PWD`.

**Every tool call re-announces the channel first.** `call_tool` runs
`reattach()`: the heartbeat's own `channel_attach` line, sent and read to the
daemon's close (it answers nothing, so the close means it was handled), at
most 2 s, never raising. A restarted daemon has forgotten every channel until
its next 30 s heartbeat, and a board call in that gap was refused with "Dark
Army could not tell which session asked" (21 Dec 2026). The test suite turns
it off (`conftest._no_live_reattach`): with no address it dials the live hook
socket under the developer's session id.

`tools_for_host` is the single capability boundary and `call_tool` re-checks
it, because omitting a tool from `tools/list` is not a guard. Claude gets all
thirty-eight; `HOST_CODEX` gets `dark_army_add_card` + `dark_army_close_card` +
`dark_army_attach_plan` + `dark_army_nothing_to_plan` + `dark_army_split_card` + `dark_army_attach_report` + `dark_army_needs_manual_check`
+ `dark_army_needs_decision` + `dark_army_next_card` + `dark_army_report_issue` + `dark_army_report_papercut` + `dark_army_file_route` + `dark_army_pilot_lessons_read` + `dark_army_pilot_lessons_write` + `dark_army_report_step` — the fifteen that write a board row or Dark Army's own lessons file and type nothing, all
attributed by `_board_request_session_fresh`; `channel_install`
registers Grok for none of them, so a Grok session reaches none.

Each verb is scoped so that winning the attach race gains an attacker nothing
they did not have:

- `dark_army_add_card` — writes a card attributed to the calling session and can
  start nothing. The schema has **no column field at all**: every
  agent-written card lands in `prep`. Its `root` comes from
  `_session_place()`, which reads the **agents snapshot** (`_session_states`
  has no `cwd` key); a request that does not resolve to a session is
  refused. **Never repeat the tool's own words about where the card went** —
  an already-running session holds the `initialize_result` its channel copy
  was written with; the column is `prep`, always — **unless the call
  carries `plan`**: that path is validated exactly as `dark_army_attach_plan`'s
  is, before anything is written (a bad path files no card), and then
  attached to the card this call created, by id, so the card lands in
  Backlog. No ladder, so a session filing several plans — or a note first —
  never meets the ambiguity refusal. Nothing more than add + attach already
  allowed; a fresh card has no `start_when_planned`, so nothing starts. A
  plan named only in `notes` leaves a Prep card whose Start is a planning
  run nothing can finish (the fit-app stall of 23 Sep 2026). `depends_on`:
  `docs/card-dependencies.md`. **A cleanup card says when it is safe**: a
  title beginning `Cleanup:` whose first non-empty notes line is not
  `Ready when:` followed by an ISO date or a command in backticks is refused
  before anything is written (`board_workflow.cleanup_ready_refusal`, at this
  door only — a person's own card is never refused).
- `dark_army_close_card` — moves a card to Done, bought back with **scope**: **no
  `card_id` property**, `_handle_board_close_request` resolving the card
  solely from `_channel_session(port)`, refusing on no attribution, no card,
  more than one open card, or a card already in Done. Reachable from an
  ordinary dispatched session: `_channel_session` does not consult
  `is_channel` — the gate `_channel_for_session` applies to *pushes*.
  **In a batch the rule is positional** (25 Sep 2026): a batch-implement
  session is bound to every card it has worked, so the batch's current card
  is the one bound `live`; a member the session moved past wears `ended`
  and is not counted (`_narrow_batch_open`); the next member is the lowest
  `batch_rank` still waiting. The schema is `{note, evidence?}`, and a flag after
  the close but before the next call picks the newest Done card of the batch.
  **`evidence`** is the optional absolute path of the agent's own
  `manual-check/<folder>/evidence.md` (`manual_check.check_evidence`), sent
  only when given. `_evidence_path_refusal` refuses the close, in words and
  writing nothing, four ways: `EVIDENCE_PLACE_REFUSAL` (not the enrolled
  project's, a symlink), `EVIDENCE_MALFORMED_REFUSAL`, `EVIDENCE_FAILED_REFUSAL`
  (`Result: failed`) and `EVIDENCE_FILE_REFUSAL` (a listed file missing,
  linked or over 10 MiB); a side-folder copy is hoisted with its files.
  `declare_done` stores it as `evidence_path`; `docs/agent-checks.md`.
- `dark_army_nothing_to_plan` — a refinement reporting its card needs no work.
  One property, `reason` (≤ 1000 characters), no `card_id` or `session_id`:
  `nothing_to_plan_by_session` resolves `attach_plan`'s refinement rung only
  (never the authored rung; several, none or not-in-Prep fail closed) and
  `BoardStore.flag_no_work` writes `no_work_note`, moving nothing. Liveness is
  not consulted. Rides `board_no_work_request`; sends `card_nothing_to_plan`.
  What the note does: `docs/context-board.md`.
- `dark_army_split_card` — a planning run splitting a card Dark Army called
  too big (`docs/card-size.md`). One property, `stages` (at most 6 of
  `{title, summary, plan}`), no `card_id` or `session_id`: the stage plans
  name the whole plan in `Split from:`, and the card acted on is the one
  Backlog card holding it that the caller refined or may press as a Lead
  (`split_card_by_session`). All or nothing (`BoardStore.split_card`). Rides
  `board_split_request`; the diary kind `card_split` sends `card_split`.
- `dark_army_report_step` — a build run saying a check finished, so the card's
  journey shows which way the run went (`card_run_steps.py`). Properties are
  enums and small integers only (`step`, `verdict`, `round`, `cause`, `reason`,
  `repairs`, `gate_attempts`), no `card_id` or `session_id` and no free text.
  `run_step_by_session` resolves the card from the session: rung 1 the one
  open card it is bound to (`_narrow_batch_open`, exactly one), rung 2 for
  `preflight` alone the one Prep card it is refining; none, several or a
  maintenance session fail closed in words. `card_run_steps.clean` runs at the
  channel and again at the daemon; `BoardStore.record_run_step` keeps the
  newest 64 per card. Rides `board_run_step_request`; sends
  `card_run_step_recorded`. A refusal ends "carry on": a report never fails or
  delays a run, and `references/implement.md` says never to retry one.
- `dark_army_attach_plan` — a refinement session attaching the plan it wrote,
  moving its card Prep → Backlog, and copying the plan's `## Interview
  record` onto the card (`card_decisions`, replacing any earlier set).
  Same no-`card_id` shape;
  `attach_plan_by_session` resolves in a three-rung ladder (the Prep card
  whose `refine_session_id` is the caller; failing that, exactly one Prep
  card the caller authored with no plan yet **within
  `ATTACH_AUTHOR_WINDOW_SECONDS`**; failing that, only for a Lead Agents tab
  that may press that card (`_lead_may`), the Prep
  card the plan file's own `- **Card:**` header names, when it has no plan,
  no refinement run and the plan lies inside its root — one tab filed the
  card, another was handed its planning), ambiguity and absence failing
  closed.
  The path is validated on the executor: realpath-contained inside the
  card's own `root`, `.md`, a real file, ≤ `board_workflow.MAX_PLAN_BYTES`.
  **The batch rung** (25 Sep 2026): when rung 1 finds several cards sharing
  one non-empty `batch_id` — one `refine_cards` press bound them all to this
  session — the plan file's own `- **Card:** <id>` header
  (`board_workflow.read_plan_card`, read inside the shared root after the
  path check) picks the card through `_pick_batch_member`, an exact id
  match within that set; no header, or one naming any other card, fails
  closed listing the members (`BATCH_ATTACH_AMBIGUOUS_REFUSAL`). One
  candidate never reads the header. **A session bound to several cards
  names the member through a file, never the tool call** — the schema is
  still `{path}` — and the batch-implement sibling names no card either: it
  binds one card at a time, a positional rule (the close bullet below).
- `dark_army_attach_report` — a scout session attaching the report it wrote.
  Same no-`card_id` shape; `attach_report_by_session` resolves the one
  open card `by_session`. The card stays In progress; closing it is
  `dark_army_close_card` with the report's path in the note. The path is
  validated on the executor the same way as a plan. A report whose
  resolved path is under the card root's `scout/` folder must also pass
  `scout_report.check` (`host/dark_army_daemon/scout_report.py`, the
  answer block and the five headings of
  `.claude/skills/scout/references/scout.md`), or it is refused with
  `board.REPORT_MALFORMED_REFUSAL` followed by what is wrong and the
  checker's command; a report anywhere else in the root (an older prose
  report under `docs/research/`) attaches unchecked. The store keeps the
  resolved absolute path: the folder is git-ignored, so only the main
  checkout holds the file. The attach also reads the answer block once, on
  the executor (`scout_report.read_header`), and stores its verdict and
  recommendation beside the path (`report_verdict` /
  `report_recommendation`); a report with no block stores empty values.
- `dark_army_needs_manual_check` — **while manual checks are off the daemon
  declines with `MANUAL_CHECKS_OFF_DETAIL` and writes nothing**
  (`docs/agent-checks.md`); no instruction asks for the flag. The same session as `dark_army_close_card`, saying
  the opposite thing about the same card: same no-`card_id` shape, same
  resolution, same four refusals. There is no verb for *clearing* it; the
  only route out is `board_manual_clear` on the API and **Mark checked** in
  the sheet (`manual_steps` is absent from `_BOARD_FIELDS`). The panel
  draws an amber `MANUAL CHECK NEEDED` line **above** the title, which is
  **never rewritten**. **The line waits its turn**: the note is stored at
  once, but the badge is drawn from `manual_check_due`, published per card
  beside `work_active` / `run_active` from `_card_session_working`
  (`dispatching`, or `live` with the session in the agents snapshot's
  `running` bucket **and** in `_claiming_session_ids()`) — a Swift-side join
  would hide the badge on the finished-and-quiet card that most needs it. A
  category flip writes no board row, so `_reconcile_board` ends with a drift
  check over the flagged cards alone (`_manual_due_seen`). The **sheet**
  draws the steps and **Mark checked** unconditionally.

  **The reason is one of five words** (`manual_check.REASONS`): the first
  line under `## Why not automated` begins `feel:`, `device:`, `judgement:`,
  `outside:` or `no-driver:` (saying what was tried); the flag refuses
  otherwise (`check_reason`, `MANUAL_CHECK_REASON_REFUSAL`), the reads never do.

  **The check is a file, and the flag names it** (25 Sep 2026, the *manual
  check folder* plan). The tool takes an optional `path` beside `steps`: the
  check the session wrote at `manual-check/<YYYY-MM-DD>-<slug>/check.md` —
  an answer block (`Card`, `Project`, `Check`, `Created`, `Status`,
  `Outcome`, `Checked at`), then `## Steps` and `## Why not automated` —
  checked by `python3 .claude/skills/buildidea/manual_check.py`
  (`host/dark_army_daemon/manual_check.py`, byte-copied). The daemon
  resolves the path inside the card's root and requires
  `<enrolled root>/manual-check/<folder>/check.md` — the enrolled project
  the card's root belongs to, exactly three segments, `manual-check` and
  `check.md` in that exact case, `_manual_check_home`, the one rule the
  list and the press share (else `board.MANUAL_CHECK_PLACE_REFUSAL`); a
  component typed in a different case is taken from the directory only when
  `os.lstat` of both spellings names one `(st_dev, st_ino)`
  (`_canonical_path`), and a typed name that does not exist stays as typed
  and is refused by the checks that follow, so a case-sensitive volume never
  has a different folder or a link swapped in — and a
  clean check (else
  `board.MANUAL_CHECK_MALFORMED_REFUSAL` and the problems), and
  `flag_manual` stores the realpath in `manual_check_path` in the same
  UPDATE; no path flags exactly as before and clears a stale link. **The
  order is flag, then close**: a card with an open check goes to Done, and
  the description says so. The flag may also follow the close —
  `flag_manual` accepts a Done card (the WHERE still pins session and
  column), and `flag_manual_by_session` falls back to the session's one
  Done card it closed itself (`closed_by`), refusing two in words. The
  person records **Passed** / **Failed** from either app
  (`board_manual_outcome`, `docs/transport-contract.md`), which writes the
  file's three status lines and clears the steps; a press on a file that
  already carries an outcome is refused in words and still clears the
  cards flagged with it. **Mark checked** stays for a card flagged with
  steps alone, and comes back on a card whose file the daemon will no
  longer serve (moved, edited out of shape), so no badge is stranded.
- `dark_army_next_card` — a batch-implement session saying it has closed (or
  is leaving) the card it is on. **No properties at all**:
  `_handle_board_next_request` resolves the session from the port
  (`_board_request_session_fresh`, open to Codex like the close), marks the
  open card it was on `ended` — finished-but-not-closed work for a person —
  and binds the session to the next waiting member (`bind_session`, In
  progress), re-running each member's own rungs (vanished plan, enrolment,
  `dispatch.guard` without the launch bounds, dependencies); a member that
  fails leaves the batch with its refusal on it. It starts nothing: the
  person chose every member at the press. What a forger who reaches the
  port achieves is this session skipping ahead in its own batch. The reply
  names the next card's title and plan, or says the batch is finished.
  Only the batch's owning session (`_batch_owner`, its lowest-ranked bound
  card) may walk or release it; a marked card outside Backlog is refused a
  single Start until Leave batch. Each member's stage trail and fix rounds
  are read inside its own window — from its `dispatched_at` (the press for
  the head, the advance's bind for a later member) to its `done_at` or the
  advance that left it — off the session's timed spawn log
  (`subagent_spawns`) and the transcript's per-spawn `spawns` list; a
  member the session leaves unclosed is recorded once more at the advance;
  Codex keeps no timed record, so a Codex session on a second card records
  no trail and shows no fix rounds — withheld, never wrong. A spawn between
  a close and the next call falls in no window: a track short by one, never
  a wrong one.
- `dark_army_needs_decision` — a session parking a **one-way question** on its
  own card (`plans/2026-12-06-door-cleanup-one-way-park.md`): a choice
  expensive to undo (a stored data shape, a public contract, deleting user
  data) that the plan and the card do not settle. Same no-`card_id` shape and
  resolution as `dark_army_needs_manual_check` (message
  `board_decision_request`, `_board_request_session_fresh`, the batch
  positional rule); the arguments are `question` (clamped to 1000
  characters), the optional `detail` and `choices` (*A decision's choices*,
  below) and an optional `mark` whose one value `routine` lets a Lead or
  the Chief Agent settle it (`docs/chief-agent.md`, *A card's question goes to
  its Lead first*); omitted or anything else, it is the person's. A question
  asking for a higher test limit is refused and nothing is stored
  (`docs/test-budget.md`). `BoardStore.flag_decision` writes `decision_question`,
  `decision_session_id` and an **empty** `decision_answer` (a new question
  replaces a stale answer) and moves nothing; a card in Done is refused.
  **A card with a question and no answer cannot be started, queued or picked
  by a goal** (`dispatch.guard` refuses with `DECISION_PENDING_REFUSAL`,
  not transient, so a queued card dequeues with those words), **holds no
  parallel place** while its agent is not working (`board_queue.holds`;
  answered, it waits for one), and **cannot be closed by its
  session** (`close_card_by_session`). **No agent can answer**: there is no
  verb for it. The answer is the person's, `board_decision_answer` — a desk
  verb on `BOARD_ACTIONS`, both phone tuples and `_LAN_BOARD`, in
  `BOT_NEVER_ACTIONS` and not on `SESSION_ACTIONS` — and answering starts
  nothing. It sends the answer to the card's live session by the reply box's
  own route through the steering lane, so a started card with no channel has
  it typed into its terminal, whatever the parallel limit; the card says when
  it has not arrived and offers Send now or Send again (`docs/steering-queue.md`, *An answer on a card*). The next
  start's prompt carries the question
  and the answer (`dispatch.decision_block`). A plan declaring a Door
  and a Cleanup also adds `dispatch.door_block`, which orders the close
  report's last two `**Changed:**` bullets (`Door: …`, `Cleanup: …`) and the
  Prep cleanup card. **Goals**: `goals.CHILD_PREAMBLE` decides two-way choices
  and lists them under `## Decisions made without you` but parks one-way
  ones through this tool; the goal holds while a child waits and the pilot is
  woken once (`_goal_decision`); on a goal with a route, only the steps
  that depend on it wait.

  **A decision's choices** (`plans/2026-12-28-phone-one-press-answers.md`).
  `choices` is 2 to 4 `{label (40), detail (90)}`, recommended first; with
  them `question` is at most 140 characters. The tool writes one form into the
  same stored string, so the echo, the routine stamp, the word screens and the
  next start read every choice:

      <question>

      <detail>

      (1) <label> (recommended) — <why>
      (2) <label> — <why>

  It joins white space, drops hidden characters, turns `(2)` inside a part
  into `2`, and moves the one label marked "(recommended)" to the front. A
  label with no detail that the reader would part (a colon, a dash, a stop)
  ends in ` —`, and a ` — ` inside a label is written ` – `. Two
  marked, equal labels, a wrong count, a part over its length or a whole of
  1000 characters or more is refused and nothing is stored: the text is never
  cut. **Sent back once**: without `choices`, a text that lists options
  (`(1)` and `(2)`; lines opening `1.` and `2.`; `A)` and `B)`; "Options:")
  is answered once per process with "send them as choices"; the next call is
  taken as it is. The daemon message is unchanged.
  `decision_choices.read` alone decides whether a stored text has choices: 2
  to 4 marks from `(1)` in order with white space round each and no other
  `(<number>)`, exactly one `(recommended)`, `(recommended; …)` or
  `(recommended, …)` inside a choice, words before the list, each choice at
  most 200 characters, no hidden character. Anything else stays text. A
  choice is parted at its first ` — ` before any other dash or colon.
  `risky` is `decision_choices.risky` (the chat's words, forms of delete,
  erase, remove, drop, wipe, destroy, overwrite, push, deploy, release,
  publish, spend, buy, pay, purchase, force and cost, a sum of money,
  "cannot" or "can never be undone", "irreversible") or the card's kept risky mark. The
  board publishes `decision_choices` (`question`, `more`, `risky`,
  `options[{label, detail, answer}]`, recommended first) on a card whose
  decision is due; `answer` is the words a press sends. Nothing is stored.
- `dark_army_answer_card` — one message onto the thread of the card Dark Army just
  asked about. Same no-`card_id` shape; changes nothing else.
  **In a batch it answers the card the session is on** (29 Sep 2026): the open
  cards are narrowed by the same positional rule the `dark_army_close_card`
  bullet states, so a member the session moved past is not counted; the consult
  rung before it and the one-Done-card rung after it are unchanged.
- `dark_army_goal_post` / `dark_army_goal_read` — **a goal's thread**, in full in
  `docs/session-state-contract.md`, *A goal's thread wakes a card by name*.
  Claude only, and not Codex's: posting can type into another session, and
  Codex's list is narrow about typing. **The scoping is an omission**: neither
  schema has a `card_id`, `session_id` or `goal_id`; the daemon resolves the
  caller from the port (`_board_request_session_fresh`), then to the one goal
  whose card the session works (`_goal_for_session`), and refuses a caller
  that works no card of exactly one goal. A post is clamped to 2000
  characters and written on the goal card's thread, which keeps its newest
  rows; a card posts at most `POSTS_PER_HOUR` (20) times per rolling hour,
  and an over-rate post is refused in words, stored nowhere and wakes nobody; `@<id8>`, `@<nickname>`
  and `@pilot` name a card of that goal only, and a name written after `fyi`
  only informs. Naming a card types **Dark Army's own fixed line, never the
  post's text**, through the target's steering lane, behind the guards a
  person's message to a card meets. What a forger who wins the attach race
  gains is at most `WAKES_PER_HOUR` (3) fixed lines per card of a goal the
  displaced session already works in, and prose on that goal's thread; no
  card moves, nothing starts and no other goal is reachable. The read takes
  no arguments and writes nothing. Both types are on `CHANNEL_MESSAGE_TYPES`,
  on `_route_channel` **and** in `_handle_message`'s reply-on-refusal tuple.
- `dark_army_pilot_lessons_read` / `dark_army_pilot_lessons_write` — **the pilots'
  shared lessons about running a goal**, one capped, versioned page for every
  goal; reads open to a placed session, writes the bound pilot's alone; in
  full, with the three lists a new answered type must join, in
  `docs/pilot-lessons.md`.
- `dark_army_knowledge_read` / `dark_army_knowledge_write` — **the project's own
  question-and-answer notes**, in full in `docs/knowledge-notes.md`; what
  must hold: `knowledge_store.py` is schema 20's one table, keyed on the
  enrolled **root** and not a card, in neither `_WRITABLE` nor
  `_BOARD_FIELDS`, with no all-roots read; **the scoping is an omission** —
  neither schema names a project and `_knowledge_place` resolves the root
  from the caller alone; the write's `key` rides the wire as **`note_key`**,
  because `key` is the enrolment key `_enrolled_root` reads; both types are
  on `CHANNEL_MESSAGE_TYPES`, on `_route_channel` **and** in
  `_handle_message`'s reply-on-refusal tuple; and **nothing rides SSE** —
  the reader is the session that asked. `render_knowledge` prefixes `STALE`
  when `stale=='1'` and `UNCONFIRMED` when `last_confirmed` is missing/0;
  the `[key]` token stays; cap semantics are unchanged (`break` not
  `continue`, omitted keys named, at least one entry). No new tool args.

- `dark_army_request_start` — **Lead Agents asks the person to start
  a card, and it starts nothing.** Claude only; the one verb whose schema
  takes a `card_id`, and safe for that reason: `BoardVerbsMixin.ask_start`
  refuses every caller but the Lead Agents session
  (`_board_request_session_fresh` against `mission_snapshot()`), refuses
  a card `dispatch.guard` would refuse on column, session or refinement,
  and otherwise records an in-memory ask (at most `MAX_START_ASKS`, one
  hour, dropped on a daemon restart). The card is then published with
  `start_ask_id` / `start_asked_at` / `start_asked_by` while it could
  still take a Start, and both apps list it on Needs you as ANSWER, wire
  kind `start_asked`. The entry opens the card; the person's own press on
  START (`dispatch_card`, every guard) is the start and ends the ask, and
  Dismiss (`inbox_ack`, kind `start_asked`) drops it. A forger who reaches
  the port gains an entry somebody dismisses. Pinned by
  `host/tests/test_start_ask.py` and `test_phone_inbox.py`.

- `dark_army_tidy_cards` — **Lead Agents removes and re-scores cards at
  the person's word.** Claude only; takes `remove` (card ids, at most 50)
  and `priority` (card id → whole number 0..100, at most 200), each id
  whole or an unambiguous prefix of at least eight characters.
  `BoardVerbsMixin.tidy_cards` refuses every caller but the Lead Agents
  session (`_board_request_session_fresh` against `mission_snapshot()`)
  and every card outside Prep and Backlog or with a session, a start, a
  live planner on it; a removal is also refused a card with a queue place
  ("queued to start"), a re-score is not. A removal is the person's own
  `delete_card` (its locks, its live-run refusal, its worktree and
  attachment clean-up); a score is the ordinary `update_card` of
  `priority`, and a new score on a queued card re-places it in its
  project's queue (`board_queue.rescore_before_id`, then `move_queued`; the
  diary kind `queue_rescored`). Nothing starts, changes column or reaches Done. The tool is
  absent from `mission.allowed_tools`, so every call raises the permission
  prompt: the person's press is the gesture. The diary kind `board_tidy`
  carries counts only. Pinned by `host/tests/test_tidy_cards.py`.

- `dark_army_create_project` — **Lead Agents makes a new project**
  (5 Dec 2026, `plans/2026-12-05-autopilot-goals.md`, card 1). Claude
  only; `BoardVerbsMixin.create_project` refuses every caller but the
  Lead Agents session, exactly as `ask_start` does. The wire carries a
  **name, never a path**: `new_project.make_folder` creates it directly
  inside `projects_folder()` — the `projects_folder` preference, else the
  parent folder holding the most enrolled roots — refusing a non-slug
  name, an existing path, and a projects folder that is `/` or the home
  folder. Then `enrollment.enroll` (git + first commit), the purpose as
  the `purpose` knowledge note, and the pack through the optional
  observer `on_pack_request` → the menu-bar app's `_install_agent_pack`
  with `respawn=False` (opens no window, raises no alert), which re-checks
  profile and enrolment. A profile may join kinds with `+` (`web+mac`); an
  over-long mix is refused, never cut. The new root is put on the board's project list
  through `set_board_project_shown` (the strip's + on the person's behalf),
  so it shows on the rail before any session runs there. Starts no
  session, files no card. On
  `CHANNEL_MESSAGE_TYPES`, `_route_channel` and the reply-on-refusal
  tuple as `project_create_request`. Pinned by
  `host/tests/test_create_project.py`.

- `dark_army_propose_card` — **Lead Agents files one suggestion card
  during the daily analytics review** (13 Dec 2026,
  `plans/2026-12-13-analytics-review-and-card-sources.md`). Claude only.
  The wire carries an app id, a kind (`improve`, `rebuild`, `add` or
  `track`), one snake-case event, a title, a summary and notes: never a path,
  a project root or a card id. `AnalyticsReviewMixin.propose_analytics_card`
  refuses, in words and in this order: any caller but the Lead Agents
  session, the Settings switch off, no open review, an app the review did
  not name, a bad kind, a bad event, an empty title, then under
  `_board_write_lock` a fourth card for that project today, a finding
  already open on the board and one filed in the last thirty days. A
  card lands in Prep through `create_card` (every card guard runs), with
  `filed_by = 'analytics'` and its `finding_key`, and starts nothing. It is
  the one board write `mission.allowed_tools` pre-approves
  (`mission.PROPOSE_RULE`, composed from this module's constants). On
  `CHANNEL_MESSAGE_TYPES`, `_route_channel` and the reply-on-refusal tuple
  as `board_propose_request`. Pinned by `host/tests/test_analytics_review.py`.

- `dark_army_queue_ask` and `dark_army_delegate` — the Chief Agent's alone
  (`docs/chief-agent.md`, *The question queue*). `queue_ask` refuses a request
  to raise a test limit; with `card_id` `test-limits` it takes the
  `ask-raise` line and the person's own sentence in `persons_word`. An option holds 400
  characters, name and explanation together (`QUEUE_OPTION_CHARS`, pinned to
  `chief.OPTION_CHARS`); a longer one is refused by number, never cut by the
  channel. Naming a routed card's `card_id` on `queue_ask` hands its
  question to the person (`docs/chief-agent.md`, *A card's question goes to
  its Lead first*). `queue_ask` also takes
  `ready` (`design`, `plan`, `merge`), `link` (https) and `card_id` for
  something finished that waits on the person's pick, accepted once. A ready
  `merge` also needs `persons_word` (at most 300): the person's words for
  asking to see that card first; whether to merge is otherwise the Chief
  Agent's, and a question asking it is refused.
  `queue_ask` also takes `pass_on` alone (a held question's first words,
  refused beside `question` or `questions`, needing the channel's secret),
  which passes it to the person (`docs/chief-agent.md`, *Held with him first*).
  `delegate` also takes `answers_question` (a queued or held question's first words):
  the message carries the person's answer and that one item leaves; no match
  sends nothing. `cards` (required: ids, `[]` for none) names what the Lead
  may press until each is finished or taken back, and `takes_back` (ids, or
  `["all"]` with `tab`) takes them back. `new_job` (required in the schema)
  starts a named Lead in a fresh conversation; a call without it, from an older
  session, continues (`docs/chief-agent.md`, *A new job starts afresh*). A
  hand-off a Lead has no room for is refused whole, naming the cards it would
  let go and who has room. No delegation settles a question otherwise; an asker takes one
  back by writing `Question withdrawn: <why>` in its report.
- `dark_army_handoff_action` — Lead Agents' presses on a Chief Agent
  hand-off (`docs/chief-agent.md`, *What a hand-off may do*). Two of its
  actions clear finished cards for **one** enrolled project: `delete_done`
  (deletes for good) and `hide_live` (only hides in Live), each taking `root`
  and `persons_word`; `delete_done` also takes `expected_count` (integer, at
  least 1) and `expected_token` (64 characters), both forwarded by the
  channel. Without the true pair the refusal states them. `rebuild` takes
  `persons_word`, or `standing_decision` (boolean) for the Chief Agent's own
  decision (*He decides on Rebuild & restart*). `setting` presses a Settings
  row the person asked to have changed (`docs/chief-agent.md`, *A setting the
  person asked for*). `goal_limit` takes a goal's `card_id`, `card_limit`
  (integer, 40 to 100) and `persons_word`: how many cards that goal may file.
  `reopen` takes a finished, unmerged card's `card_id`, `persons_word` and
  `change` (string, `maxLength` 3900, the person's words whole, never cut and
  never in the diary): the card goes back to Backlog with them, and `start` is
  the next press.
  `deploy_stop`, `deploy_note` and `deploy_answer` take `root` and `run_id`
  (string, at most 16; forwarded), `deploy_note` its words and
  `deploy_answer` its choice in `text`.
  `message` takes `target` (`building`, the default, or `review`, the card's
  review or Review & merge session), and the Chief Agent may call `message`
  alone, with `persons_word` and never `question`. Each refusal says which reason it was
  (`lead_route.REFUSAL_WORDS`).
- `dark_army_propose_setting` — **the Chief Agent or Lead Agents proposes
  one Settings switch** (`plans/2026-12-17-settings-by-asking-mission-control.md`).
  A change the person asked for is not proposed: it is pressed on a hand-off
  (`docs/chief-agent.md`, *A setting the person asked for*). Claude
  only. The schema is `{setting: string ≤ 64, on: boolean}`, both required,
  with **no enum** on `setting`, so the refusal in words is the daemon's and
  reachable. `SettingAsksMixin.propose_setting` refuses, in this order: any
  caller but the Chief Agent's and Lead Agents' tabs (`not_mission`), a setting not among the six on
  `setting_asks.PROPOSABLE` (`outside_list`, naming the kill switch and the
  other safety switches as never proposed, and pointing a change the person
  asked for, quoted on a Chief Agent hand-off, at the hand-off press), a non-bool `on` (`bad_value`),
  a row the published list already shows at that value (`already_set`). It
  writes **no preference**: one proposal per switch is held in memory for an
  hour (a newer one replaces it), published as `setting_asks` on the loopback
  door only, and shown on Needs you as `g:<setting>` kind `setting_proposed`.
  The person's press on Apply, in the panel's Settings strip, sends the row's
  own toggle by the menu-bar app (`SettingsActions.sendToggle`), and the
  panel then posts `setting_proposal_apply` (desk token) so the daemon drops
  the proposal. It is pre-approved (`mission.PROPOSE_SETTING_RULE`). On
  `CHANNEL_MESSAGE_TYPES`, `_route_channel` and the reply-on-refusal tuple as
  `setting_propose_request`. Pinned by `host/tests/test_setting_asks.py`.

- `dark_army_open_setting` — **the Chief Agent or Lead Agents opens
  Settings at one row** when the person asks where a setting lives. Claude only; `{row: string ≤
  160}`, the row id from `GET /api/settings-list`. `open_setting_row` refuses
  a stranger, no list yet and an unknown row; when the calling session
  is not in `_panel_focused_sessions()` it answers ok with `opened: false` and
  says where the row is, in words, and opens nothing; otherwise, at most once
  per two seconds, it steps `setting_asks.open.serial`, which the panel's
  `SettingsOpenWatcher` turns into the window (its first frame after launch
  records and never acts; a stamp older than 30 s never acts). It only
  navigates. Pre-approved (`mission.OPEN_SETTING_RULE`). On the same three
  places as `setting_open_request`.

- `dark_army_report_issue` — **an agent reports a defect the app already
  had** (`docs/agent-issues.md`). Claude and Codex (it writes one Prep card
  and types nothing). The schema is nine strings and booleans — `title`,
  `what_happened`, `what_you_wanted`, `how_to_reproduce`, `evidence`, `cost`,
  `severity`, `found_by`, `reproducible` — and **no `project`, `card_id`,
  `labels`, `url` or `repo`**: the daemon resolves the project from the
  calling session, composes "Found by" and "Cost" itself and picks labels
  from a fixed table. Two reports a run (`issue_report.MAX_ISSUES_PER_RUN`);
  a near-duplicate adds a "Seen again" note instead of a card; every field
  is redacted. On `CHANNEL_MESSAGE_TYPES`, `_route_channel` and the
  reply-on-refusal tuple as `board_issue_request`. A forger who reaches the
  port gains a Prep card, as with `dark_army_add_card`; the GitHub leg also
  needs the project's switch, a private repository and this process's own
  `secret`. Pinned by `host/tests/test_issue_verbs.py`.

- `dark_army_file_route` — **a goal's pilot files the goal's whole route in
  one call** (17 Dec 2026 build of `plans/2026-12-17-daemon-walks-goal-route.md`).
  Claude and Codex (it writes Backlog cards and types nothing). The schema is
  `steps` (1 to `goals.MAX_ROUTE_STEPS` = 20, each `key` ≤ 32, `title` ≤ 120,
  `summary` ≤ 400, `plan` ≤ 1024 and required, `depends_on` ≤ 8 strings ≤ 64)
  and `keep` (≤ 20 card ids), and **no `session_id`, `root`, `column` or
  `goal`**. A `depends_on` entry is another step's `key` in the call or the
  id of a card of this goal that stays. Who may call it: the pilot of a
  goal In progress, resolved fresh by pid (`_board_request_session_fresh`),
  **with this process's inbound `secret`**, in the goal's own project
  (`_pilot_goal_card`); without the secret it is refused outright, since a
  route has no unplanned form. **All or nothing**: the handler checks the
  shape, every plan file (`_plan_path_refusal`), every reference, a loop
  among the steps (`_route_cycle`), the goal's card limit (`goals.card_limit`:
  40 unless the person raised it; replaced steps count) and `keep`, all before the write; then `BoardStore.file_route` is
  one `BEGIN IMMEDIATE` transaction made under `_dispatch_lock` — each step
  created in Prep, its plan attached through `_attach_plan_locked`
  (Backlog), `blocked_by` through `_blocked_by_refusal`, `route_step`
  numbered after the goal's highest place — and any refusal rolls every
  insert and every retire back. **A revision** (a second call) closes every
  *waiting route step* not in `keep` (Backlog, numbered, no session, no
  link, not queued, never dispatched, not being refined or prepared) to Done
  with `route_step = 'replaced'` and a note by `bob`, `revision` untouched;
  the guard rides in the UPDATE's own `WHERE`, so a step that started since
  the pilot read the board refuses the whole route
  (`BoardStore.ROUTE_MOVED_REFUSAL`). A started, running or Done step and a
  card filed by `dark_army_add_card` are never touched. It starts nothing:
  the goal's START stays the standing gesture and Dark Army walks the route
  (`docs/context-board.md`, *Goals and autopilot*). `route_step` is
  `file_route`'s alone (`board.SINGLE_WRITER`). On `CHANNEL_MESSAGE_TYPES`,
  `_route_channel` and the reply-on-refusal tuple as `board_route_request`;
  **never** on `LAN_ACTIONS`, `REMOTE_ACTIONS`, the loopback route table or
  a phone tuple. Pinned by `host/tests/test_goal_route.py`.

- `dark_army_report_papercut` — **an agent reports friction in a skill,
  brief, hook or tool it was given** (`docs/agent-issues.md`, *Papercuts*).
  Claude and Codex (it writes one Prep card or note and types nothing). The
  schema is seven strings — `subject_kind`, `subject`, `tried`, `expected`,
  `happened`, `fix`, `excerpt` — and **no `project`, `card_id`, `root`,
  `title` or `column`**. Three a session, five new cards a project a day;
  a second report on the same subject adds a note to the open card. It
  interrupts nobody. Claude is told when to call it by the channel's
  `instructions`; Codex by this description. On `CHANNEL_MESSAGE_TYPES`,
  `_route_channel` and the reply-on-refusal tuple as
  `board_papercut_request`. Denied to maintenance runs through
  `maintenance.mcp_deny_rules`. Pinned by `host/tests/test_papercut.py`.

- `dark_army_speed_up` — **the Chief Agent speeds a project up**
  (`speed_up_request`, `docs/speed-up.md`). `action: start` with `project` (or
  `root`), `persons_word` (the person's quoted words, required), and
  optionally `minutes` (30..480), `runs` (2..6) and `budget` (`light` /
  `half` / `most`); `action: stop`. Only the Chief Agent's session is
  answered (`CHIEF_ONLY_REFUSAL`), and it lists on Claude only, after
  `dark_army_handoff_action`. It starts the project's planned cards, plans
  waiting ideas and adds agents while the Mac and the budget allow; nothing
  running is ever stopped.

- `dark_army_change_waits` — **the Chief Agent changes what a card waits on**
  (`chief_waits_request`, `docs/chief-agent.md`, *Changing what a card waits
  on*). `card_id` and `persons_word` required; `add` and `remove` are lists of
  card ids or exact titles (at most 8 each). Only the Chief Agent's session is
  answered, proved by the channel's secret; it lists on Claude only, after
  `dark_army_speed_up`, and the channel waits `CANCEL_CALL_TIMEOUT` (45 s).
  All or nothing, and it starts nothing.

- `dark_army_cancel_card` — **the Chief Agent cancels a card**
  (`chief_cancel_request`, `docs/chief-agent.md`, *Cancelling a card*).
  `card_id` and `persons_word` (the person's quoted words), both required.
  Only the Chief Agent's session is answered, proved by the channel's secret;
  it lists on Claude only, after `dark_army_change_waits`, and the channel waits
  `CANCEL_CALL_TIMEOUT` (45 s) for the answer. Out of the queue or its agent
  stopped, back in Prep, nothing merged.

- `dark_army_scout` — **the Scout Agent's one verb** (`scout_request`,
  `docs/scout-agent.md`). `action`: `brief`, `read`, `plan`, `sources`,
  `add_source` or `drop_source`, with `summary`, `read`, `url`, `title`,
  `source` and `ideas` as each needs. Only the Scout Agent's session is answered, proved
  by the channel's secret; it lists on Claude only, last, and the channel waits
  `CANCEL_CALL_TIMEOUT` (45 s).

- `dark_army_waiting` — **the Chief Agent's `/waiting`**
  (`chief_waiting_request`, `docs/chief-agent.md`, *Typing /waiting*). One
  field, `action`: `show`, `more` or `answer`; **none for an answer**, which
  Dark Army reads from the person's own typed line, in plain words or as a
  code (`47A`), against a lasting number. A risky decision (a test limit
  included) is answered at once only from a line Dark Army carried in itself;
  any other clear risky answer waits for one press on the Mac or iPhone
  (`docs/chief-agent.md`, *Risky ones*, *The confirming entry*). The list
  and the answer's text are printed as returned. Only the Chief Agent's
  session is answered, proved by the channel's secret; it lists on Claude
  only, last, after `dark_army_cancel_card`, and the channel waits
  `CANCEL_CALL_TIMEOUT`. With no reply the tool says to show the list again,
  never that nothing was sent.

## The fast track

`dark_army_fast_track` (`start` / `land` / `stop` / `take_back`) lists on
Claude only and answers only a Lead Agents tab: one small change planned, made
and committed on main in one run (`docs/fast-track.md`).

## The Delivery Agent's repairs

`dark_army_factory_fix` lists on Claude only. `start` / `land` / `stop` /
`take_back` answer the Delivery Agent's tab alone; `allow` / `refuse` /
`resume` the Chief Agent alone (`docs/delivery-lead.md`).

## Two names, one script

The dual-name window (23 Sep 2026). The server was registered as `bob` on
every enrolled machine and baked into every running session's
`initialize_result`, so it cannot simply be renamed: a session born under the
old name holds the old tool list until it exits. So one installed script,
`~/.dark-army/dark-army-channel`, answers to either name, and
`channel_install` registers it twice at user scope — both names removed
before either is added (`bob` removed first), so the previous build's flagless `bob` never sits
beside the new `dark-army` (the cost is a brief window with no board tools;
a remove that fails for any reason other than the name not being registered
stops the install before any add, and because `bob` goes first a failed
remove never leaves only the passive `bob` registration); the adds then put `dark-army` first:

- `dark-army` — `--name=dark-army`, tools `dark_army_*`,
  `<channel source="dark-army">`, launch line
  `claude --dangerously-load-development-channels server:dark-army`.
- `bob` (legacy) — `--name=bob`, tools `bob_*`, `<channel source="bob">`,
  launch line `… server:bob`. The build before the window registered the
  script with no flag, and that registration *is* the `bob` one, so
  `name_from_argv` reads an absent or unknown `--name=` as `bob`.

The same thirty-eight verbs, spelled for a session born before the rename:

- legacy `bob_add_card`, `bob_close_card`, `bob_attach_plan`, `bob_nothing_to_plan`, `bob_split_card`, `bob_attach_report`;
- legacy `bob_needs_manual_check`, `bob_needs_decision`, `bob_answer_card`, `bob_knowledge_read`, `bob_knowledge_write`, `bob_goal_post`, `bob_goal_read`;
- legacy `bob_request_start`, `bob_next_card`, `bob_create_project`, `bob_propose_card`, `bob_report_issue`, `bob_report_papercut`, `bob_file_route`, `bob_tidy_cards`;
- legacy `bob_pilot_lessons_read`, `bob_pilot_lessons_write`,
  `bob_propose_setting`, `bob_open_setting`, `bob_report_step`.

User scope means the harness spawns **both** copies in every session, and
exactly one may speak (`channel_server.is_active`): the copy whose name the
channel flag's own arguments name (`server:<name>`, or a plugin's
`<plugin>:<name>@<market>`), or `dark-army` when the flag names neither of
ours. `launch_names` reads only those arguments — `--flag X [Y …]` while each
token is a whole entry, and `--flag=X`, comma-separated — never the rest of
the command line, so a prompt that says `server:bob` wakes nothing
(`is_channel` follows the same parse). The line comes from `ps`, which has
already joined argv with spaces, so it is split on whitespace only — a quote
in it is prompt text, and an apostrophe must not hide the flag. A **flagless** process is different: it
is the build before's lone `bob` registration, with no `dark-army` sibling —
a session opened before the install whose helper restarts, or one opened
between the script write and the `dark-army` add — so it is active unless the
launch line names `dark-army` (`name_flag_present`); an explicit `--name=bob`
keeps the sibling rule. The other copy is **passive**: its handshake declares tools only (no `experimental`,
no `instructions`), `tools/list` is empty, `tools/call` answers
`tool unavailable (passive copy of <name>)`, and it opens no socket, sends no
heartbeat and relays no permission prompt. Two reasons it stays silent
rather than merely redundant: two tool lists would double every verb in the
model's context, and `_attach_is_displaced` refuses a second port claiming a
session the first already holds — so a second attach would leave one copy's
tools unattributable. A launch line naming **both** names makes both active;
that is the one shape the window does not serve, and the fix is never to let
the daemon accept two ports.

A process offers only its own prefix: a `dark-army` copy answers
the legacy `bob_add_card` as unknown and the other way round. The attach carries the
registered name in its `"channel"` key; the daemon keeps it on the registry
entry (`"name"`, legacy when absent or unknown, on no snapshot) so
`ask_card`'s direct push names the answer tool that session has
(`daemon_board.ask_direct_tail`). A consult helper is a new session and is
told `dark_army_answer_card`. Codex is registered once, as
`dark-army-board` (`--host=codex --name=dark-army`); the old
`bob-companion-board` entry is removed only when it is exactly the one the
previous build wrote, and a foreign one is left with a warning. 
The window ends with the follow-up *End the channel dual-name window*: drop
the `bob` registration, `LEGACY_NAME`, the passive copy and the alias, once
no running session was born under `bob`. Nothing expires on its own.
