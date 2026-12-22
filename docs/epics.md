# Epics

An epic is a named group of cards in one project that build one piece of
functionality together. It sits **between** an area (`docs/delivery-leads.md`:
eight fixed slugs, who leads) and a dependency (`docs/card-dependencies.md`:
this card waits on that one): finer than the first, softer than the second.
Prep and Backlog draw epics as folding headings on the Mac and the phone; one
press on a Backlog epic's Start builds its planned cards in one session, in
the epic's order. A single card is still started by itself.

**Not folders.** An earlier build auto-filed *initiatives*; schema v22 retired
them and their table and columns stay in the file, emptied, for an older
build. Epics reuse none of those names (`test_board_epic_store.py` and the
`initiative` greps hold that).

## Data (schema v36)

- `cards` gains `epic_id`, `epic_rank` and `epic_pinned`, each
  `TEXT NOT NULL DEFAULT ''`, in `_SCHEMA` and `_ADDED_COLUMNS` spelled
  identically. They are in `SINGLE_WRITER` (`set_card_epic`) and in no other
  ring: not `_WRITABLE`, not `REVISED_COLUMNS`, not an API field, so no
  generic `board_update` sets them and they never bump `revision`.
- `epics(id, root, project, title, made_by, created_at, updated_at)` in
  `board_epic_store.py` (`EpicStoreMixin`). `made_by` is `daemon` or `person`.
  A title is at most 60 characters; a project holds at most 24 epics.
- A v35 build opening a v36 file ignores the new columns and table and
  INSERTs without them.
- `epic-regroup.json` (`paths.EPIC_REGROUP_PATH`, in `_PRIVATE_FILES`) is the
  regroup ledger, written atomically.

## Who may place a card

A **person's** placement is `create_epic` (with cards), `rename_epic`,
`delete_epic` and `set_card_epic`; each pins what it touches
(`epic_pinned='1'`), and a deleted epic's members become loose **and pinned**.
Moving a card never touches its column.

The **helper's** placement is `apply_epic_regroup` alone: one transaction,
and every card UPDATE carries `epic_pinned=''`, `batch_id=''` and a Prep or
Backlog column in its own `WHERE`, so a card a person placed while the model
was thinking is never moved by the answer. It renames only `made_by='daemon'`
epics, deletes daemon epics left empty, and writes no `revision`, `column_name`,
`position` or `dispatch_error`.

## The regroup

`card_epics.py` is pure: `prompt_for` labels cards `C1..Cn` and epics
`E1..Em` (the model never sees an id), `argv` carries the helpers' five
flags on `haiku`, `parse` fails closed (anything malformed, empty, or
dropping to fewer than two members is `None`), `order_members` is a stable
topological order so a card follows every member it waits on, and
`RegroupLedger` is the JSON file. The bias toward few, coarse groups is in
code: two to eight members, at most eight epics per call, "prefer fewer" in
the prompt. A call sees at most sixty cards, so a regroup walks the project
in **windows** (`windows`): every eligible card, those in no epic and not
placed by a person first, cut into runs of sixty, at most four calls; each
window re-reads the cards and the epics the earlier windows made. (The first
sixty in board order alone once left a long Prep never shown to the model.)

The daemon half is in `daemon_board.py`. `_consider_epic_arrival` runs on the
executor inside `_reconcile_board` and only appends a root (the first
reconcile after start only remembers cards). `_flush_epic_regroups` runs on
the loop after `_flush_card_priorities`: arrivals become per-project
deadlines (120 s after the last, capped at 600 s after the first), the
12-hour pass marks every project with two or more eligible cards, and at most
one detached task runs. A scheduled run whose card fingerprint equals the
ledger's last (taken over every eligible card) is skipped with no model
call; a run in which no window got a usable answer records no fingerprint. `request_epic_regroup` (Settings'
Regroup now) marks every project due now, ignoring the fingerprint and the
switch. Every failure writes nothing and records a sentence ("could not reach
the helper model - nothing changed"); a regroup calls no `dispatch_*` and no
`start_*`.

The snapshot carries `epics` and `epic_regroup` (`running`, `last_at`, `note`,
`enabled`); clients draw them verbatim. The preference is `board_epics`
(default true), pushed with the panel context; `set_board_epics` and
`regroup_epics` are `PANEL_ACTIONS`, run on the AppKit thread, and reach the
loop only through `run_coroutine_threadsafe`, never `.result()`.

## Start

`start_epic(epic_id)` refuses when `board_dispatch` is off or the epic is
unknown. Planned members are Backlog cards with a plan, not a scout or goal,
not already in a batch. They are ordered by rank, then made to respect
`blocked_by`; the first eight go. Zero planned is
`EPIC_NOTHING_PLANNED_REFUSAL`; one goes through `dispatch_card`; two or more
through `start_cards(ids, keep_order=True, too_few=...)`. `keep_order` is read
by one line, the ordering of `named`; every rung (plan gate, enrolment,
`dispatch.guard`, dependency gate, slot gate, one spawn) is unchanged. The
reply names the Prep cards left behind and the cards past the eight.

## Clients

`BoardEpics` (Foundation only; `panel/Sources/BobPanel/BoardEpics.swift`) cuts
a row into sections and decides what a fold draws; the phone carries a
byte-equal copy (`test_board_epics_pin.py`). The panel draws `EpicHeading`
and a right-click menu (move to epic, new epic from this card, take out,
earlier / later); folds persist in `panel-position.json` as
`board_epic_folds`, and a fold set joins the row stack's identity. Epics come first in a row, ordered by their best-placed member, and inside
an epic the cards keep the board's order — priority first — so a row reads by
priority everywhere (the epic's rank orders its starts, not its drawing); every card with
no epic is gathered after them under one foldable "Not in an epic" divider
(`BoardEpics.looseTitle`, fold key `none:<row>`, no START, no menu, never a
tray), and a row with no epic card draws flat. In progress and Done stay flat.
Each epic is drawn as a **tray** one step lighter than its row: the name with
a fact line under it (`BoardEpics.tallyLine`, `3 of 7 done · 2 here`), a
**stage bar** of the epic's cards across the whole board
(`BoardEpics.stageCounts` over `stageRows`; four segments stepping in
lightness — line, control, accent, text — full width open, short folded),
and START worded by `BoardEpics.startWord` (`START 2 PLANNED`, then
`CONFIRM START 2`). The Mac keeps its stacked rows and adaptive tile grid
inside the tray. The phone draws the same trays, folds in
`@AppStorage("board.epicFolds")`, and START behind `start_epic_supported`; it
does not rename, move or regroup. The phone's Board tab pins its project
strip above the scroll and has no column strip: each row's own heading carries
its count and its fold (`docs/phone-contract.md`, *The Board tab is searched
from a line at its top*).

`board_start_epic` is on both phone tuples and in `_LAN_BOARD`; the other
four verbs (`board_epic_create`, `_rename`, `_delete`, `_move`) are loopback
only. Settings ▸ Board has the switch, **Regroup now** and a status line.
