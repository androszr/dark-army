# CLAUDE.md

Project guidance for coding agents. **This file is read completely by every
agent, on every run, and it stays under 30,000 UTF-8 bytes**
(`host/tests/test_claude_md_size.py`). It states the universal rules, the
architecture map and where each subject's full contract lives; the detail
itself is in the subject documents under `docs/`, which `## What to read`
below selects. Plans hold history; this file states the current contract:
replace obsolete facts, and put no detail here.

## Project Overview

**The product is called `Dark Army`.** A bare proper noun, no article
("Dark Army is not allowed to start sessions", never "the Dark Army"),
possessive `Dark Army's`, **no short form** — never `DA`, `Army` or
`Dark Army Companion`. It is the name in every word a person or a model
reads — labels, docs, comments, briefs, tool descriptions, log lines — and in every folder and file (`host/dark_army_daemon`,
`host/dark_army_menubar`, `/Applications/Dark Army.app`, `~/.dark-army`,
the log, the LaunchAgent, the `dark-army-*` helpers). `bob` survives only on
a **closed list** of identifiers that cannot move without breaking an
installed machine: the channel's `bob` / `server:bob` / `bob_*` /
`<channel source="bob">`, kept beside `server:dark-army` for the
dual-name window until *End the channel dual-name window*;
`X-Bob-Token` / `-Frame` / `-Channel`;
`bob-tldr` / `bob-actions`; the bundle ids
`com.bob-companion.menubar`, `com.bob-companion.panel`,
`com.robertandrosz.bobphone`; `BobPanel`, `BobPhone`, `BobPhoneWidget`,
`BobFleetWidget`, `BobFleetTile`; the legacy key folder `.bob-companion/key`
(read behind `.dark-army/key`); the `BOB_*` variables; `bob-companion-board`
(migration); `# managed by Bob Companion`; the `card_messages` author `bob`; the GitHub
repository's name; the `~/.bob-companion` link, permanent on a migrated Mac
and why every key walk-up skips the home folder
(`docs/first-run-checklist.md`, *The `~/.bob-companion` link*); and internal
symbols (`BobDaemon`, `BobCompanionApp`, …), which reach no person. The
Chief Agent's persona name stands capitalised only in the closed list of
files `CHIEF_PERSONA_FILES` names (`docs/chief-agent.md`).
`host/tests/test_product_name.py` holds the list. The shell-style prompt
line on the phone and the widget names the host `darkarmy` (one word), and the surface-string test catches a
bare lowercase `bob` too.

Dark Army monitors Claude Code sessions.

Two active components: **host** (Python daemon, Claude Code hook handler,
macOS menu bar app) and **panel** (SwiftUI/AppKit, reading the daemon's local
HTTP + SSE API). A paired iPhone app (`ios/BobPhone`) polls the same state
over a second LAN door and may act through a chosen list of writes; pairing
is the write permission.

**No rendering surface:** the platform draws what it can.

The Kanban **board** is ordinary SwiftUI inside the `BobPanel` process
(`panel/Sources/BobPanel/BoardView.swift`) — the window's left pane, keeping
`Lifecycle.swift`'s promise: one panel, one owner, no second pid file,
orphan watchdog or SSE reader. **The panel owns
every auxiliary window and its hide and close paths take them all down**: the
card screen (`CardWindow.swift`), the settings window (`SettingsWindow.swift`),
the pairing QR and the relay address — same process, same `DaemonClient`, no
second SSE reader; `publishSeen()` ORs the first three into the SSE gate.

**macOS only.** No `sys.platform` branches in `host/` without an explicit
decision. Dependencies: `afplay`, `rumps`/PyObjC, `py2app`.

## Build and test

Requires Xcode for the panel and Python **3.11+** for the host (`host/.venv`;
system Python 3.9 cannot install `pyobjc-core`). Why:
`docs/context-development.md`.

```bash
cd host && python3 ../tools/suite_lock.py -- .venv/bin/pytest -q -n 8 -p no:cacheprovider   # the host suite, whole: on finished code; a card: at its merge
cd panel && python3 ../tools/suite_lock.py -- sh -c 'swift build --build-tests && python3 ../tools/panel_tests.py'   # a panel/ change (debug)
cd host && .venv/bin/pytest -q tests/test_<name>.py     # while fixing: the covering files only
cd host && ./build.sh --allow-untagged --install        # build + bundle + install; releases omit --allow-untagged
```

Run a whole suite exactly as written, never in one process,
in turn: they share a queue. Exit 75: the
wait ran out; run it again. Exit 76: a stuck run was ended,
neither pass nor failure; run it once more. A card folder without
`host/.venv` uses the main checkout's `host/.venv/bin/pytest`; a new one is
`python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`.
Phone tests and look pictures, for an `ios/` change only, run through the same
queue and need no approval. Commands:
`docs/machine-load.md`; direct `xcodebuild test` is refused.

`--allow-untagged` bypasses the version gate only; panel
freshness stays strict, and `--dev` / `--install` are never a gate. Cast art
and the app icon are **generated** (`tools/pixelgrid_ingest.py`,
`tools/menubar_cast_icons.py`, `tools/portrait_ingest.py`,
`tools/app_icon_bake.py`); never hand-edit a PNG under `assets/`.

CI runs `ruff check .` (error-class rules) and both suites on every push.

## Architecture

### Data Flow

```
Claude Code hooks (SessionStart/PreToolUse/PreCompact/Stop/StopFailure/
                   Notification/UserPromptSubmit/SessionEnd/Subagent{Start,Stop})
    → ~/.dark-army/dark-army-notify → loopback TCP → dark_army_daemon

    Sessions:  dict[session_id → state] → _activity_counts() / categorize()
                 → on_activity_change  → the menu-bar strip
                 → on_agents_change    → /api/state + /api/events (SSE) → the panel
               each row's `project` resolved to its enrolled project (workspace.py)
               persisted to sessions.json on structural changes

    Cards:     add/dismiss → _active_notifications → on_notification_change
                 → panel rows + UNUserNotificationCenter banners

    Board:     board.db → _board_snapshot() → on_board_change → /api/state["board"]
                 → the board pane
               every card read is ordered by `CARD_ORDER_SQL` — column, then
               CAST(priority AS INTEGER) DESC, then position, then created_at
```

**A card with a run carries `run_health`** (the daemon's quantised reading
of the run, `run_health.py`) **and `run_figures`** (cost, working minutes,
context and attempts from the two retained ledgers, `run_figures.py`); both
clients draw them verbatim and never age them. In full:
`docs/context-board.md`, under `board.py` and *Cost and time on the card*.

**Where each subject's contract lives**, kept current there.

| Subject | Document | Long-form contracts it points at |
|---|---|---|
| The board: two write paths, `start_when_planned`, the parallel limit and the queue, claims, Done, `board.py`'s writer rings, `dispatch.py`'s six properties, `workspace.py` | `docs/context-board.md` | `docs/card-crew.md`, `docs/area-leads.md`, `docs/lifecycle-timing.md`, `docs/card-dependencies.md`, `docs/card-worktrees.md`, `docs/terminal-launchers.md`, `docs/epics.md`, `docs/launch-accounts.md`, `docs/card-sources.md`, `docs/standing-loops.md`, `docs/local-model.md` |
| The Mac panel: workspace pane and rail, the process table, detail tabs and the hosted terminal, the inbox, the window, the board's drawing, the card window, drafts, markdown, areas, chatter, the API layer's three rules | `docs/context-panel.md` | `docs/panel-window-contract.md`, `docs/phone-contract.md`, `docs/agent-chatter.md`, `docs/fleet-map-contract.md` |
| The Python half: Codex observation, the hook handler, the daemon and its modules, the loopback API and the two sealed doors, enrolment, `paths.py`, titles, the menu-bar app, the session state model | `docs/context-host.md` | `docs/session-state-contract.md`, `docs/transport-contract.md`, `docs/codex-contract.md`, `docs/channel-tools.md`, `docs/knowledge-notes.md`, `docs/pty-broker-contract.md`, `docs/menubar-strip-contract.md`, `docs/kill-switch.md`, `docs/analytics.md`, `docs/agent-pack.md`, `docs/first-run-checklist.md`, `docs/review-runs.md`, `docs/maintenance-runs.md`, `docs/chief-agent.md`, `docs/delivery-lead.md`, `docs/action-journal.md`, `docs/steering-queue.md`, `docs/backups.md`, `docs/scouting.md` |
| Building, testing, the asset pipelines, `/review` | `docs/context-development.md` | `docs/agents.md`, `docs/ship-efficiency.md`, `docs/codex-ship.md`, `docs/machine-load.md` |

## Universal invariants

Each is stated in full where named. Standing no's: `docs/decisions/`.

- **macOS only.** No `sys.platform` branches in `host/` without an explicit
  decision.
- **One source of truth for the buckets.** `BobDaemon._activity_counts()` /
  `session_stats.categorize()` sort every session; the strip and the panel
  read it and neither re-derives (`docs/context-host.md`, *Session State
  Model*).
- **AppKit on the AppKit thread.** Daemon-thread code reaching the menu bar
  goes through `rumps.Timer` or `callAfter`; menu-bar code reaching the daemon
  through `run_coroutine_threadsafe`; nothing blocks the AppKit thread on the
  daemon (`docs/context-host.md`, *dark_army_menubar*).
- **`NOTIFY_SCRIPT` stays stdlib-only.** It is a string in
  `dark_army_menubar/hooks.py`, written to `~/.dark-army/`, run under
  any `python3` including the 3.9 system one: no `dark_army_*` import, no
  third-party import, no 3.10+ syntax. Every walk-up for a project key
  **skips `Path.home()`** (`docs/context-host.md`, *bob-companion-notify*,
  *enrollment.py*).
- **Panel writes send `X-Bob-Token`**, never `Authorization: Bearer` — the
  desk token off the context push, never a file; the file is the session
  token. Reads are ungated, so the wrong header looks like it works. Every panel model
  decodes through tolerant helpers: one absent key must never blank the panel
  (`docs/context-panel.md`, *the API layer*).
- **A request has to be addressed to loopback**: `_loopback_host` above the
  routing table, `_authorised` with `hmac.compare_digest`, `_home_open` the
  one verifier on the sealed doors, `REMOTE_ACTIONS` never exceeding
  `LAN_ACTIONS`, and no key, digest, claim or channel id on any snapshot
  (`docs/context-host.md`, *api_server.py*; `docs/transport-contract.md`).
- **The phone's Lock Screen card is the top of Needs you, and its token is
  a secret like the push token's**: `register_activity_token` sits on both
  `LAN_ACTIONS` and `REMOTE_ACTIONS` beside `register_push_token`, the
  token rides no snapshot (`devices_snapshot` says `live_activity` as a
  bool) and the wire is a closed set of short fields, never the ask's words
  (`docs/phone-contract.md`, *The waiting agent is a Live Activity*;
  `docs/transport-contract.md`, *The buzz has a live-card leg*).
- **Destructive verbs re-check at the moment they fire**: `stop_session` by
  identity (the recorded pid is still the harness), `delete_abandoned_agent`
  by category; a verb that trusts a snapshot aims wrong
  (`docs/context-host.md`, *dark_army_daemon*).
- **Only a deliberate human gesture puts work in front of the launcher**, and
  every start verb re-runs `dispatch.guard` under `_dispatch_lock`; a card is
  never moved to Done by the daemon on its own (`docs/context-board.md`,
  *dispatch.py*) — only by a person's Done press, a session's own close, or
  that press lent to Lead Agents on a Chief Agent hand-off (below),
  or a fast track.
  An account hand-off continues a session a person started, under its switch,
  and re-runs its guard under `_dispatch_lock`. The one exception:
  the daily analytics review types one line into an already-open, idle Lead
  Agents once a local day, behind its own Settings switch and analytics consent, and
  only Prep cards can come of it (`docs/analytics.md`, *The daily review*).
  A goal card's START is a standing gesture for the cards its pilot files,
  bounded by its charter's deadline (a loop's: the week its last
  **Keep going for a week** press opened) and five-hour budget and by its
  card cap (a loop's: its open-card cap, `docs/standing-loops.md`);
  Dark Army presses Review & merge on a running (or pilot-closed, finishing)
  goal's finished cards itself (a STOP or unrepaired conflict or check is the
  person's) and closes the waiting cards a merged goal card's plan
  `Supersedes:` or a route revision replaces; autopilot never
  pushes or answers a permission prompt (`docs/context-board.md`, *Goals
  and autopilot*). A maintenance schedule the person switched on is a
  standing gesture for its chores, bounded by the Light share, once a day per
  chore, one Prep card a day per chore and Dark Army's own checkout
  (`docs/maintenance-runs.md`). The Delivery Lead builds repairs with no card,
  on main only behind a switch (`docs/delivery-lead.md`). Only a
  person starts Scout's cards (`docs/scout-agent.md`). The Chief Agent is the person's standing
  delegate while he runs: his start, Review & merge, delegate, cancel, change of waits and
  speed-up are the person's own presses, guards and all (Review & merge
  needs no word of theirs: he decides, a Lead presses, and a STOP, a
  conflict or failed check, or a card they asked to see first stays theirs);
  only Lead
  Agents shares one (Review & merge), plus, on cards he handed,
  `dark_army_done_card` and `dark_army_handoff_action` (its Start also on
  the person's word typed into a Lead tab), and its Rebuild & restart on the
  Chief Agent's own decision. None pushes, merges
  by hand, answers a permission prompt or kills the pty broker
  (`docs/chief-agent.md`).
- **Who may write what is the design of `board.py`**: three rings, the
  single-writer verbs guarded in their own `WHERE`, `revision` stepping on a
  person's change only, forward-compatible reads and writes
  (`docs/context-board.md`, *board.py*).
- **Every feature is measured, anonymously.** A plan carries `## Analytics`
  (preflight BLOCK without it); its events go through the daemon's one
  sender (`analytics.py`, the panel's `track_event`, the phone counted at
  the sealed door) and are listed in `analytics/events.md`, which
  `analytics_check.py` enforces; a property is an enum, a number or a bool,
  never a word anybody typed (`docs/analytics.md`).
- **Persisted shapes are forward-compatible.** `sessions.json`,
  `preferences.json`, `board.db`, `~/.claude/jobs/` are read by an older build
  after a downgrade: a new key gets a default on read, a removed key is
  tolerated, a preference key is never renamed, private files are in
  `paths._PRIVATE_FILES` (`docs/context-host.md`, *paths.py*).
- **Speed is held by tests**: `docs/machine-load.md`, *Rules that keep Dark Army quick*.
- **The menu-bar strip measures itself** against `STRIP_BUDGET_PT` (310pt);
  kerning after an attachment is discarded by AppKit, so a gap after an icon
  is a real spacer character; only `work` animates
  (`docs/menubar-strip-contract.md`).
- **Cast art is generated and the roster is one list**: twenty names in
  `identity.NAMES`, mirrored in order by `Cast.names` on the Mac and the
  phone, plus `overwatch` art-only; `cast.character_for` is the panel's
  `Cast.character(for:)` rung for rung (`docs/context-development.md`, *Cast
  Pipeline*).
- **Shared rules are byte-pinned across clients, and both copies move
  together**: `BoardRowFold` (folds persisted as `board_row_flips`),
  `BoardEpics`, `TerminalWhereabouts`, `CardSections`, `CardTimeline`, `PrepareClock`,
  `ProviderChoice`, `Markdown`, `MarkdownBlocks`, `Areas`, `Specialists`, `AgentChatter`,
  `LedgerWeek`, `LimitPressure`, `Insights`, `RefusalRecovery`, `CastQuotes`, `WorkReport`, `AgentStateMark`, `WorkInHand`, `WorkRoad`, `BoardCardDelta`, `BoardQueueLine`, `Inbox.oneEntryPerSubject`, `FlagRules`, `GoalThreadRule`, `SentPictures`, `LookRules`, `AnotherPass`, `AskRules`, `CardStateRule`, `CardCheckRule`, `CardVerbWords`; pinning tests: `docs/context-panel.md`.
- The phone draws no `DetailTab`: `docs/phone-contract.md`, *One sheet*.
- **A card outlines one verb, chosen by its column** (`CardActionWeight`,
  byte-equal on the phone's card screen):
  Answer while a decision waits outside Done, else Refine in Prep, Start in Backlog, Done in In progress once nobody is working it (`being_worked`;
  until then no verb), Review & merge in Done where offered; every other verb is quiet or in its list, and an absent primary promotes
  nothing — with one exception: a scout in Prep outlines Start,
  having no plan to refine (`docs/context-panel.md`,
  `test_card_action_weight.py`, `test_phone_parity_verbs.py`).
- **The daemon acts on a session in exactly eight places** — `autocompact`
  (and `limit_resume` and its close), `alerts`, the question burst, the
  account hand-off (`account_handoff`), the stuck-turn nudge, the
  goal-thread wake (`daemon_goal_thread.py`, one fixed line into a running
  goal's own card session), Scout's lines and the Chief Agent's briefing
  (`daemon_chief.py`, Dark Army's lines into his, Lead and Delivery Lead
  tabs, a Lead's fresh start and its close)
  — each decided on the executor and performed on the loop, and every
  eviction routes through `_forget_session`
  (`docs/session-state-contract.md`).
- **Never commit, push, tag, install or release from an agent run** unless
  the person asked for exactly that; releases go through
  `.claude/skills/releasing/SKILL.md`. The one exception: a card run whose
  card closes to Done (a manual check left or not) commits its work once —
  `-A` on its own card branch, by path on `main` — and still never pushes,
  merges, tags, installs or releases (`docs/card-worktrees.md`); a Fix on
  unsaved edits on main also commits those edits on main, once, at the
  person's press; a hand-off's Deploy is the person's quoted word, its
  Rebuild & restart that or the Chief Agent's decision. Dark Army
  commits fast tracks and Delivery Lead fixes. Never kill the pty broker (`docs/pty-broker-contract.md`).

## What to read

**This file and `AGENTS.md` are always read completely.** The rest is
selected by `docs/agent-context.json`, a versioned map from a role, the plan's
`Surfaces:` header and the changed paths to the subject documents above, and
the rule it encodes is conservative:

- The reference set is the **union** of what the plan's surfaces select, what
  every changed or planned path selects and the cross-cutting additions the
  map names (a change to `api_server.py` reads the panel's decode rules too).
- **Uncertainty never selects less.** A path no pattern maps, a surface the
  map does not know, an empty scope, conflicting instructions or a boundary
  discovered mid-work all select the **fallback**: every subject document.
  A planner starts from the idea and its surfaces and widens on discovery;
  a reviewer derives the union from the plan and the delta by itself, never
  from the implementer's selection. An unavailable graph result does not
  widen a reviewer that already holds the delta paths.
- Selected subject documents are read **whole**; follow a
  long-form link when the task reaches it.
  Complete instructions already in the current context count as read.
- Role briefs (`.claude/agents/*.md`) are read whole by the role. They link to
  the subject documents rather than repeating them.
- Every full-file read is **bounded**: record the path, digest and ranges
  read and reread only what is missing; a truncated tool read is an
  incomplete read, not permission to assume the rest.

`python3 tools/ship_efficiency.py inventory --root . --check` measures what
each role loads and proves every relocated paragraph still has a home;
`docs/ship-efficiency.md` is the measured contract.

## Key Constraints

- **Notification limit**: 8 at once (oldest dropped).
- **Cast art**: two trees, stated under *Cast Pipeline* and
  `docs/menubar-strip-contract.md`; never in `host/setup.py`'s resource list.

## How a request becomes work

**The crew is `docs/agents.md`** — the `.claude/agents/*.md` files are the brief
each helper reads; that page is the one a person reads.

An explicit request to work directly or avoid skills overrides this default.
Spawned specialists perform their assigned role and return to the coordinator;
they do not start another workflow or file a card.

**Any request for a change to this codebase goes through `/buildidea`, whether or
not the word `/buildidea` is typed.** "Add X", "fix Y", "can we make Z faster" — all
of it. Ask what you genuinely need to ask, write the plan, file it on Dark Army's
Kanban board as a Backlog card, and leave the terminal for the person. Then stop. Three things
follow:

- **Do not implement in the same breath as planning.** The card is the handoff.
  A human pressing Start dispatches a fresh session into
  `/buildidea implement <plan path>` with a context holding the plan and nothing
  else.
- **Do not end the turn on "shall I build it?"** A turn that ends in a question puts the session under Dark Army's *Needs you*, and nothing is blocked. Leave no `<!-- bob-tldr -->` and no
  `<!-- bob-actions -->` on that last message; both mean "somebody is waiting
  on you", and nobody is.
- **Close out afterwards** — `bash .claude/skills/buildidea/close-out.sh` frees
  the run's baseline worktree and empties `$SCRATCH/build`, where build
  output goes, never `/tmp` (pass `SCRATCH`). A plan run ends on `--plan`,
  closing its own tab once the board names it a card's planning run; an
  implement run ends on `--done`, closing its tab once every card the board
  links to it is in Done. Other runs leave the tab: bare, it prints `close-out: terminal left open; …`,
  filing the row under Idle, not *Needs you*. The person closes it in Dark
  Army (Close also finishes the card) or asks in words — only then
  `--close`: the same identity checks (Grok by `GROK_SESSION_ID`, Codex by
  exact `CODEX_THREAD_ID` / `CODEX_SESSION_ID` and Dark Army's receipt,
  Claude by ancestry), one close request, never `/clear`; repeat a refusal,
  never retry it. The installed helper wins once it carries both markers;
  until the app is rebuilt, the project's copy runs.

**Both buildidea entries require a callable canonical roster, independent verification
and conditional integration/security reviews.** Review this run's baseline delta,
staged and new content included. Triggers are independent floors; a `BLOCK`
requires repair, affected verification and the blocking review again, outside
the bug-audit allowance. Missing roles leave work incomplete. All seven local
Codex shims reference authoritative briefs. Diagnosis and native discovery:
[docs/codex-ship.md](docs/codex-ship.md).

Three exceptions only. A **preflight BLOCK** means the plan is
not fit to file, so that one does end on a question. An **explicit instruction to
build it now** outranks the default — say in one sentence that the usual route is
the card, then do it. And **questions, explanations, one-line reads and anything
that changes no code** are not requests for a change.

A Lead may fast-track: `docs/fast-track.md`.

## Reviewing a change

`/review` reviews a commit, a branch or a pull request; a bare `/review` asks
what to review first. Its contract — the grades, the verdict line, the three
byte-pinned copies — is in `docs/context-development.md`. Not `/code-review`,
the deep sweep that applies fixes.

<!-- gitnexus:start -->
# GitNexus — Code Intelligence

This project is indexed by GitNexus as **dark-army** (38309 symbols, 191326 relationships, 584 execution flows).

> Index stale? Run `node .gitnexus/run.cjs analyze --index-only` from the project root — it auto-selects an available runner. No `.gitnexus/run.cjs` yet? Bootstrap with `npx`, `bunx`, or `pnpm dlx` — e.g. `bunx gitnexus@latest analyze` (npm 11 npx crash; #1939).

## Always Do

- **MUST run impact before editing.** Use `impact({target: "symbolName", direction: "upstream"})` or `node .gitnexus/run.cjs impact "symbolName" --direction upstream --repo .`; report callers, processes, and risk. Never substitute grep for graph analysis.
- **MUST analyze graph changes before committing.** Use `detect_changes({scope: "all"})` (MCP) or `node .gitnexus/run.cjs detect-changes --scope all --repo .` (CLI fallback). `partial: true` or `truncated: true` is not a clean check — a zero means unseen, not unaffected; re-run it. For regression review: `detect_changes({scope: "compare", base_ref: "main"})` or `node .gitnexus/run.cjs detect-changes --scope compare --base-ref "main" --repo .`.
- MUST warn on HIGH/CRITICAL `risk` pre-edit; never use `riskSharedAxes` to waive a HIGH/CRITICAL `risk` warning. Compare File/symbol: MCP File omits axes; Graph-RAG expands File.
- **MUST treat `risk: UNKNOWN` as unresolved, not as low.** An empty caller set is not evidence the symbol is unused — it can also mean the callers are not resolvable by the index (plain-object property access, dynamic dispatch, cross-language calls). `impact` pairs `UNKNOWN` with a `riskNote` saying so. Confirm with a text search before treating the symbol as safe to change or delete; do not proceed on the strength of a zero.
- **MUST use `query({search_query: "concept"})` for concepts/flows, `context({name: "symbolName"})` for a named symbol, or `impact` for blast radius, on read-only callers, dependencies, imports, or execution flow.** Graph first; text search only for empty/`UNKNOWN`/literals.
- For security review, `explain({target: "fileOrSymbol"})` lists taint findings (source→sink flows; needs `analyze --pdg`).

## Never Do

- NEVER edit a function, class, or method before MCP/CLI impact analysis.
- NEVER ignore HIGH or CRITICAL risk warnings from impact analysis, and never read `UNKNOWN` as an all-clear — it means the walk could not answer, which is the one verdict that requires confirming by other means.
- NEVER rename symbols with find-and-replace — use `rename` which understands the call graph.
- NEVER commit before MCP/CLI graph change analysis.

## Resources

| Resource | Use for |
| --- | --- |
| `gitnexus://repo/dark-army/context` | Codebase overview, check index freshness |
| `gitnexus://repo/dark-army/clusters` | All functional areas |
| `gitnexus://repo/dark-army/processes` | All execution flows |
| `gitnexus://repo/dark-army/process/{name}` | Step-by-step execution trace |

## CLI

| Task | Read this skill file |
| --- | --- |
| Understand architecture / "How does X work?" | `.claude/skills/gitnexus-exploring/SKILL.md` |
| Blast radius / "What breaks if I change X?" | `.claude/skills/gitnexus-impact-analysis/SKILL.md` |
| Trace bugs / "Why is X failing?" | `.claude/skills/gitnexus-debugging/SKILL.md` |
| Rename / extract / split / refactor | `.claude/skills/gitnexus-refactoring/SKILL.md` |
| Tools, resources, schema reference | `.claude/skills/gitnexus-guide/SKILL.md` |
| Index, status, clean, wiki CLI commands | `.claude/skills/gitnexus-cli/SKILL.md` |

<!-- gitnexus:end -->
