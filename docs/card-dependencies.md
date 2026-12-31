# Card dependencies — a card that waits on other cards

The long-form contract for `blocked_by` since 24 Sep 2026
(`plans/2026-09-24-card-dependencies.md`). No role loads this document;
`docs/context-board.md` points here from the queue gate's paragraph and
`CLAUDE.md` lists it beside the board's other long-form contracts.

A card may name the cards in its own project that must finish before it.
Pressing Start on a card whose dependencies are not finished **queues** it
with a sentence naming them, and Dark Army starts it by itself once each of
them is done or finished and waiting only on a person's manual check. Nothing
is ever started that nobody pressed Start on.

## The column and who writes it

- **Storage is the old column, revived.** `cards.blocked_by` (v5): card ids
  joined by newlines, read by `board.parse_ids` (de-duped, capped at
  `MAX_BLOCKERS` = 8; a ninth is dropped without a word, not refused) and written by `board.join_ids`. It is in `_WRITABLE`,
  in `REVISED_COLUMNS` (so a link edit steps the card's `revision`) and, again,
  in `ApiServer._BOARD_FIELDS`: a thing a person states about their own card.
  `create` and `_update_locked` both judge it through `_blocked_by_refusal`.
- **Four refusals, at the store, for every writer** (`_update_locked`'s
  `blocked_by` branch): an id longer than `MAX_CARD_ID_CHARS` (64); a card
  cannot wait on itself; a list that closes a
  loop is refused ("those cards already wait on each other", `_creates_cycle`);
  and a card can only wait on a card in its own project — both roots through
  `dispatch.normalise_root`. An id that names no card is **not** refused: it can
  hold nothing, and a restore should still mean something.
- **Writers.** A person in the edit mode of the Mac card window and on the phone card screen
  (`board_update` with `expected_revision`, the stale-copy guard); a plan's
  `Depends on:` header at attach; `dark_army_add_card`'s `depends_on` for a card
  filed without a plan; the linker below; and the Chief Agent's
  `dark_army_change_waits` on the person's word (`daemon_chief_waits.py`,
  `docs/chief-agent.md`, *Changing what a card waits on*), which refuses a
  ninth, a card In progress or in Done and an add that is in Done, and writes
  through `update_card`. There is no new action on either
  phone tuple: `board_update` already rides `LAN_ACTIONS` and `REMOTE_ACTIONS`.
- **The v29 wipe.** Values left by a build from before 20 Sep 2026, when the
  column gated nothing, are emptied once on the upgrade to schema 29
  (`BoardStore._clear_retired_blocked_by`, `_retire_initiatives`' shape, run
  before the version marker is written so a failed wipe is retried): no
  column moves, a v28 build opening the file after a downgrade reads and
  ignores the column exactly as before, and the forward-only marker means a
  later open never touches a list a person wrote after the upgrade.

## What "met" means — one resolver

`board_queue.dependency_met(dep, working)`: a dependency is met when it names
**no card** (deleted, or cleared from Done — met and not drawn), when it is in
**Done** (whatever its review state) **and records no unmerged branch**, or when **the run that flagged a manual
check is still its run and has stopped**: `manual_steps` set, the card still In
progress, not `dispatching`, bound to the session that flagged it
(`manual_session_id`, v29, written by `flag_manual` alone and emptied by
`clear_manual`; `''` on an older flag keeps the other tests alone), and
`daemon_board._card_session_working` false — the MANUAL CHECK badge's own
predicate. The narrowings exist because `manual_steps` outlives its run: a card
reset to Backlog after a failed check, or re-started for rework on a new
session, is not finished. Before the first agents snapshot after a restart
(`_dependency_running_ids` answers None) a bound session counts as working, so
a press in that window waits.

**Done is not merged.** A started card works on its own branch and the
dependent's worktree is cut from main, so a Done card whose work is still only
on its branch is not what the dependent needs (the model-trains card that
started on a tree without the north stretch it waited for). Both rungs (Done,
and the manual-check one) therefore also require `not
board_queue.merge_pending(dep)`: `worktree_branch` non-empty and `merge_state`
not `merged` means **merge pending**. Two store columns, no git on the snapshot
path. A card that ran in the main checkout records no branch and keeps the old
reading; a landed merge writes `merged` (and may empty the branch); a card
reopened from Done clears `merge_state` but keeps the branch name, so the
column is tested first and it reads `not yet`.

**A prerequisite that left the board.** A dependency naming no card is met
for the queue, but a person's Start first asks
`_stray_dependency_refusal_sync` (executor, bounded git, never on a queued
replay): for a `blocked_by` id with no card, or a plan `Depends on:` title
matching none, it looks for that card's own branch (`card/<id8>-…` or the
title's slug); a branch that exists and is not contained in the trunk refuses
the Start with `STRAY_DEPENDENCY_REFUSAL`. A deleted card whose branch never
landed is not a finished prerequisite. Nor is one whose branch was cut and
never worked on: contained in the trunk only because it never moved, it
would read as landed, so a contained branch whose reflog holds only its
creation and fast-forwards onto main (`_branch_never_moved_sync`,
`_reflog_entry_is_not_work`) refuses with `UNDONE_DEPENDENCY_REFUSAL` (the
model-trains fence card of 1 Dec 2026; a sync's fast-forward is not work,
the farm-track card of 5 Dec 2026). An unreadable reflog keeps the old
reading. A plan title that matches no card (title or plan heading, over the
whole board) **and** has no branch of its own refuses with
`MISSING_DEPENDENCY_REFUSAL`: nothing shows its work was done (the
model-trains back-gate card of 4 Dec 2026, whose gate-gap prerequisite was
deleted unbuilt, its branch named after the card title, not the heading). A
linked id whose card has gone accounts for one such title, so a prerequisite
linked, finished and cleared from Done does not refuse; a git failure refuses
nothing. The header is read whether or not the card has links, so a list
holding only the matched part never hides the missing part.

**The word.** `board_queue.dependency_word` is the one place a row's word is
chosen — `done`, `check pending`, `merge pending`, `not yet` — published as
`word` on every `dependencies[]` entry beside `met`; `"merge pending"` is spelt
in `board_queue.py` alone.

**The look.** A merge done by hand raises no event Dark Army hears, so while a
*queued* card is held by a merge-pending dependency in Done, `_reconcile_board`
(executor, no git) calls `_consider_pending_merges`, which queues that
dependency for a containment look at most once per
`MERGE_PENDING_RECHECK_SECONDS` (60). The loop's `_flush_pending_merge_checks`
runs one detached task, one in flight; each look is the bounded
`_branch_contained_sync` (the MERGE gate's own check) on the executor, and a
contained branch is recorded `merged` with `merges.ALREADY_MERGED_NOTE`, one
`_publish_board()` after. A dependency nobody queued is waiting on is never
looked at; a branch whose ref is gone reads "not contained" and stays pending
(fail-safe). A landed MERGE needs no look: its own `record_merge` write is the
news, and it (like a look that records `merged`) drains the queue at once
(`_drain_queue_now`) rather than waiting for the next agents push. Only a
dependency **in Done** is a merge-wait in the sentence (Review & merge is
offered there alone); a manual-check prerequisite with a branch still holds but
the sentence says `done`. A batch member waiting on an earlier member of the
same batch is never held by the shared branch, and a batch refusal for a
Done-but-unmerged prerequisite names the merge.

`daemon_board._dependency_entries` is the one resolver, called by the gate, the
drain and the snapshot decoration with the same `running_ids` / `active` pair;
`_unmet_dependencies` filters it. An id outside the snapshot's frame (a card
finished a week ago is not in the Done preview) is looked up with **one**
`BoardStore.cards_by_id` read per frame, never a read per card.

## The gate queues; it never refuses

In `_dispatch_card_locked`, after `dispatch.guard` and before the slot rule
(`_slot_refusal`): an unmet list sends a **person's press** to `_enqueue_card`
with the unmet cards, which writes `queue_state='queued'` and answers with the
dependency sentence; the drain's **replay** (`queued_replay=True`) returns
`(False, "")` before any store call and never re-stamps `queued_at`. The
human-gesture invariant holds: a card is only `queued` because a person pressed
Start (or dropped it into In progress, or `start_project` /
`_auto_start_after_refine` replayed one press' worth). Every path that queues a
person's press — the in-flight bound's transient branch included — first runs
`_press_dependency_prelude` (the plan-header link and the stray judgement),
because the replay skips both (the lamp-post card of 5 Dec 2026), and the drain re-runs the
plan gate, the enrolment refusal, `dispatch.guard` and the slot rule under
`_dispatch_lock` at the instant it fires. A dependency becoming met changes
nothing about a card nobody pressed.

**Refine refuses; it does not queue.** A Prep card whose dependencies are not
met is not planned: `_refine_card_locked` (and the batch Refine, per card)
asks the same resolver after `refine_guard` and answers
`_refine_dependency_refusal` — `Not planned — this card waits on "X". Refine
it once that is done.` (the merge wording for a Done, unmerged prerequisite).
A plan written before its prerequisite lands is written against a tree
without that work, and Refine has no queue to hold the press. `/buildidea`
files a plan's `Follow-up card:` bullets with `depends_on` naming the plan's
own card, so a follow-up waits by construction (the follow-up of 16 Dec 2026,
planned while the plan it followed was still a Backlog draft).

**A dependency-held card is not a barrier.** `_slot_refusal`'s "queued ahead"
rung and `_decide_queue_dispatches`' head selection both pass the queued cards
through `board_queue.eligible`, dropping the held ones
(`_dependency_held_ids`), so A — waiting on B and queued first — never holds B:
the 23 Aug deadlock argument one rung on. Among eligible cards the order is
`queue_key`, unchanged. **A card being split, and a too-big one behind it, are
held the same way** (`_split_held`, part of `_dependency_held_ids`;
`docs/card-size.md`, *Splitting at the start*): never replayed and never in
anybody's way. The split itself is asked only after the dependency and place
gates, so a waiting card is not split early.

`board_queue.line_order` is that order as one list (ready scouts, ready code,
then the held) and the drain reads it. The snapshot publishes it per card as
`queue_place`, `queue_ready` and `queue_wait` (`Waits for "A"`), with
`queue_lines` per project (`docs/panel-window-contract.md`, *The Queue
column*); a second START on a held card answers with what it waits for.

**Limits stand, and there are two**, both refused at the store and counted per
project: `MAX_QUEUED_PER_PROJECT` (20) queued cards that are ready to start,
and `MAX_WAITING_PER_PROJECT` (20) queued cards waiting on another card. A
waiting card uses no queue place. **Who judges:** the daemon
(`_dependency_waiting_ids`, the queue's own reading of `dependencies`, a wait
for a merge included; a card being split does not count) hands the waiting ids
to `BoardStore.update`, which counts under its own lock
(`queued_counts`). The refusal is one `board_queue.QueueFull` string
(`board.queue_full_refusal`): it names the project, the count, the limit and
what makes room, its `.waiting` says which limit, and it is passed on as it is.
The card keeps no `queue_state`. The limit is checked only when a card joins,
so the ready cards may pass 20 when a wait ends, when a wait is added to or
taken off a queued card, or by the stages of a split; no card is pushed out,
and a move or a re-stamp of a queued card is never refused. `start_project`
queues a held card and counts it as queued; once a limit is met it tries no
further card of that kind, and goes on to the other kind's. `queue_lines` publishes `queued` (cards using a place) and `waiting`.

## Three sentences, composed once

Module-level in `host/dark_army_daemon/daemon.py`, drawn verbatim by both
clients:

- `_dependency_reason(titles, autostart, merge_titles=())` — `Queued — Dark
  Army will start it once "X" is done` / `… once "X" and "Y" are done`; `Queued
  — press Start once "X" is done` with the drain off; a merge-wait says `… once
  "X" is merged into main (press Review & merge on that card)` (`those cards`
  for several), mixed `… once "A" is done and "B" is merged into main (…)`. It rides `queue_reason` on a held queued card
  (decoration) and is the press's reply; it shares no prefix with the plan gate
  or the stale-copy refusal and equals none of `_queue_reason`'s strings.
- `_dependency_line(entries)` — `Waits on: "X" (done) · "Y" (check pending) ·
  "Z" (not yet) · "W" (merge pending)`, each word the entry's `word` (the old
  column / met rule where an entry has none).
- `_dependents_line(titles)` — `Unblocks: "A" · "B"`. The published
  `dependents_line` may open with the plan's size words (`docs/card-size.md`);
  `unblocks_line` then keeps the bare words.

The snapshot publishes, per card, `dependencies` (`[{id, title, column_name,
met, word}]`), `dependents` (`[{id, title}]`, Done cards left out), `dependency_line`
and `dependents_line` — **all four absent where empty**, `work_record`'s rule.
A met flip is a column write or a `manual_check_due` flip, both already news
(`_manual_due_drifted`), so nothing joins `_CLOCK_FIELDS`.
`dependencies_supported` on `_pipeline_writable()` is the phone's marker.

## The two clients

- **Mac.** `BoardCard` decodes `blocked_by`, `dependencies`, `dependents` and
  the two lines tolerantly (`panel/Sources/BobPanel/BoardModels.swift`;
  `CardDependency.word` decodes `""` from an older daemon and
  `DependencyEditor.word` then falls back to the column / met reading); the
  tile draws both lines under the queued line (`BoardCardView.swift`); the card
  window's `WAITS ON` section (`CardSections.Section.dependencies`, pinned
  beside QUEUED in every stage's order) lists each dependency with its word and
  a ✕, the Unblocks line and an **Add…** menu of the same project's other cards
  not in Done — writing the whole list through `board_update` at the draft's
  revision (`CardSummaryTab.swift`, `setDependencies`). What Add… offers is
  `BoardCard.dependencyChoices(for:in:)`, and every write sends `linkedIds` —
  the resolved dependencies — so a deleted card's leftover id neither counts
  against the eight nor survives the next edit.
- **Phone.** The same five fields and `Board.dependenciesSupported`
  (`ios/BobPhone/Models.swift`); both lines on the tile and in its spoken
  sentence (`BoardView.swift`); `WAITS ON` rows with ✕ and the Add picker under
  EDIT CARD (`CardDetailView.swift`), drawn only where `dependencies_supported`,
  written through `PhoneActions.boardUpdate` with `expected_revision`.
  The phone's Queue stage (`PhoneQueueGroup`) draws `queue_reason` verbatim. `CardDependency
  .word` decodes the same way and `CardDetailView.dependencyWord` prefers it,
  falling back for an older Mac.

## Filing: the plan header and the tool argument

- **`- **Depends on:**`** in the plan template (all three copies, byte-equal
  lines), read at attach by `board_workflow.read_plan_depends_on` inside
  `_seed_from_plan` — both attach routes — and resolved against the card's own
  project by `_resolve_dependency_refs`. Separated by ` | ` and nothing else
  (titles hold commas); a placeholder or `none` is no list. The attach
  **adds** the named cards to whatever the card already waits on
  (`BoardStore.add_plan_dependencies`, through `_update_locked`, so the three
  refusals apply) and **never removes** one. It refuses whole past eight in
  all, and a reference that is missing or ambiguous adds nothing. A started
  card (running, or outside Prep and Backlog) is left alone, and logged. Two
  notes from Dark Army on the card's thread: `Added to Waits on from the plan:
  …` where waits joined an existing list, and `The plan's waits were not
  added: …` with the reason. A wait somebody took off comes back when a later
  plan names it. **Start fills an empty list only**
  (`fill_dependencies_if_empty`), so it never puts back one wait taken off a
  longer list. The plan's header still counts there: while it names an
  unfinished card the list lacks, Start refuses
  (`UNLINKED_DEPENDENCY_REFUSAL`), and a list emptied by hand is filled again.
  To drop a wait for good, take it off the card **and** the header, which is
  what the first note says. The header itself is read up to eight names; a
  ninth is not seen.
  A title matches a card's title **or the `# heading` of that card's plan**
  (`board_workflow.read_plan_heading`): a planner names a prerequisite the way
  its plan does, often unlike the card. And a person's Start on a card whose
  list is still empty asks the header again (`_plan_dependency_ids_sync`, not
  on a queued replay) and seeds through `fill_dependencies_if_empty` before
  the gate reads `blocked_by`, so a plan that says it waits never starts unlinked
  (model-trains gates card, 1 Dec 2026). That re-ask links the **matched
  part** (`_match_dependency_refs`, one reference at a time) even when
  another reference names no card; the attach and `depends_on` keep
  `_resolve_dependency_refs`' all-or-nothing reading.
- **`depends_on`** on `dark_army_add_card` (`channel_server.CARD_TOOL`: array,
  `maxItems` 8, items `maxLength` 200) is for a card filed **without** a plan.
  Each entry is a card id or an exact title (trimmed, case-insensitive, unique
  among the same project's cards, Done included). One bad entry refuses the
  whole list; the card is filed regardless and the reply carries
  `dependencies_detail`.

## Prepare suggests dependencies

Idea-mode Prepare may name the cards a new card should wait on; the answer
fills the composer's waits-on box and nothing reaches `board.db` until Create.

- **Candidates** are built per press by `BobDaemon._dependency_candidates`
  off `_board_state["cards"]`: same project (`dispatch.normalise_root`), not
  Done, board order, titles collapsed and clipped to
  `MAX_DEPENDENCY_TITLE_CHARS` (120) before they are offered and matched, at
  most `MAX_DEPENDENCY_CHOICES` (40). A title shared by two cards
  (case-insensitive, after the clip) and a title that reads as a section label
  (`card_prepare.candidate_ok`) are left out. The phone's offline Prepare
  builds the same list with `CardPrepareRules.candidates(from:root:)`.
- **The block** (`_dependencies_block`) rides only in idea mode, only with at
  least one candidate, after the folder block and before `IDEA:`; the brief and
  `_areas_block()` are untouched and `AREA:` stays last. The legacy press and
  an idea press without candidates are byte-identical to before.
- **The reader** (`parse_dependencies(raw, candidates)`) takes the last
  `DEPENDS ON:` label (heading and inline forms, like `AREA`), reads lines to
  the first blank line or label, and matches each cleaned line to an offered
  title (case-insensitive) or an offered id. `NONE`, no section, unknown lines
  give nothing; de-duplicated, at most `MAX_BLOCKERS`. Only ids Dark Army
  supplied come back; never a refusal of the press.
- **The reply key** is `suggested_dependencies`, a list of ids, idea mode
  only, `[]` on a refusal and from an older daemon (both mean no opinion).
- **The apply rule** is `DependencySuggestion.decide(offer:current:listed:)`
  in `Areas.swift` (byte-equal on both clients): nil unless the box is empty,
  the offer filtered to the project's cards still listed and not Done, joined
  by newlines. A project-picker move clears the box. The Mac's box is
  `DependencyEditor`, also the saved card's WAITS ON control; the phone draws
  its box only where `dependencies_supported`.
- **Create carries the link**: `boardCreate(blockedBy:)` and the phone's
  `fields["blocked_by"]` send it when non-empty; `BoardStore.create` runs
  `_blocked_by_refusal`, the reading `_update_locked` shares, and writes the
  column.
- **Parity**: `test_phone_prepare_parity.py` compiles the phone's twin and
  compares the prompt, the reader and the candidate list with the Mac's.

## The linker

`tools/board_link_dependencies.py` links a project's existing cards from a list
of titles (`tools/dependency-maps/ai-viber.txt` ships). Stdlib only, run by a
person from a shell — never by Lead Agents, whose grant has no token, and
never by an agent run against the live board. A dry run by default: it resolves
every title on the live board at that moment (plus the Done archive), prints
each link with the card's column and revision, and writes nothing; any missing
or ambiguous title refuses the run before a single write. `--base-url` must be loopback, no proxy is
consulted, and the reads carry no token. `--apply` sends one
`board_update` per card with `X-Bob-Token` and the revision the dry run read,
so a card changed in between is refused by the store. `--state-file` is the
offline seam `host/tests/test_board_link_dependencies.py` drives. It stays a
person's shell tool: an agent changes one card's list only through
`dark_army_change_waits`, the Chief Agent's.
