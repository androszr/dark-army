# Card sources — who added a card, its badge, and the board's Filter

The long-form contract behind *the source badge and the Filter beside the board's
search* (`docs/context-board.md`, under `board.py`; `docs/context-panel.md`, the
board paragraph). Plan: `plans/2026-12-13-analytics-review-and-card-sources.md`.

## The four sources

A card's `source` is composed **once, by the daemon**, in
`card_source.source_of` and published on every card
(`_decorate_card_for_snapshot`). Neither client re-derives it from `author`.

| Source | When | Badge | Card screen |
|---|---|---|---|
| `owner` | `author` is `''` or `'user'`: every API write, a Promote included | none (most cards are yours, so no badge means yours) | "Added by you" |
| `workflow` | `author` is a session id, or `dark-army` for a card Dark Army filed itself (a tool suggestion, a landed merge's cleanup card; `author_name` "Dark Army"): every channel `dark_army_add_card` (a review follow-up, an autopilot pilot's card, a planning run's, a card Lead Agents filed on the person's word) | FOLLOW-UP | "Added by a Dark Army workflow" |
| `analytics` | `filed_by = 'analytics'`: a card the daily analytics review filed | ANALYTICS | "Added by the daily analytics review" |
| `papercut` | `filed_by = 'papercut'`: a card an agent filed through the papercut verb (its report of friction in Dark Army's own skills, briefs, hooks or tools) | PAPERCUT | "Added by an agent's papercut report" |

A papercut card has its own `finding_key` shape and its own source, so it
wears PAPERCUT, never FOLLOW-UP. Skew: a phone built before `papercut` draws
no badge and no "Added by" line for it (both fall to `""`; nothing crashes),
and its "Dark Army workflow" choice no longer keeps papercut cards, because
they are no longer `workflow`. That is accepted, not patched: `keeps` never
treats `papercut` as a subset of `workflow`. A newer phone on an older Mac
offers Papercut, which matches no card there. A papercut mirrored to Dark
Army's own board (`docs/agent-issues.md`, *Mirrored to Dark Army's own board*)
has the same `filed_by` and reads as `workflow`, at Dark Army's root.

`filed_by` wins over a session `author`. A card an agent filed because the
person asked it to in chat reads as `workflow`: the daemon cannot tell
otherwise, and says so rather than guessing. Nothing is backfilled: `author`
already says whether a card was written at the keyboard.

Both card screens also say when the card was added, under the summary:
"Added 16 Dec 2026, 14:20" in the device's own zone and locale
(`BoardFacets.addedWhen`, off the published `created_at`); nothing is drawn
where that is absent.

## Stored state

Schema v40 adds two `cards` columns, `filed_by` (`''`, `'analytics'`, `'papercut'` or, on a plan the Scout Agent ordered, `'scout'`, which reads `workflow`; `docs/scout-agent.md`) and
`finding_key` (`<improve|rebuild|add|track>:<snake_case_event>`,
`papercut:<kind>:<subject>` or `''`), both
`TEXT NOT NULL DEFAULT ''` through the ADD COLUMN list. They are written by
`BoardStore.create` alone, from the fields the daemon's propose handler builds
(`goal_id`'s ring): never in `_WRITABLE`, `SINGLE_WRITER` or `REVISED_COLUMNS`,
never an API field, and the channel's `add_card` builds its own dict and cannot
set them. A v39 build INSERTs without them and never reads them. The version
marker `card_source_supported` rides the board snapshot (`_pipeline_writable`):
an older Mac sends neither it nor `source`, which draws no badge, no "Added by"
line and no Added-by section in the Filter.

## The badge

Not on the Mac board's tile or line, which say one state
(`docs/panel-window-contract.md`, *A card says one state*): the card window
says "Added by …" and the Filter narrows by it. The words come from
`BoardFacets.badge` / `addedLine`.

## The face

A card whose `author` is `dark-army` (Dark Army's own card, such as a
repository-economy suggestion, `daemon_repo_economy.CARD_AUTHOR`) wears the art-only `overwatch` portrait, chosen by
`BoardFacets.authorFace`: on the Mac tile's "added by" row, the Mac card
window's "written by" row (through `Cast.character(forAuthor:name:)`) and
beside the phone card screen's "Added by" line. Every other author keeps the
Mac's `Cast.character(forNickname:)` and has no face on the phone. `bob` is a
message author, never a card's. Closed-by faces are untouched.

## The Filter

On the Mac the filters are labels inside the toolbar's search field, each with
a ×, and a list behind the button at its end (`BoardSearchField`), which also
holds the projects and one goal. The phone's Board has no search or Filter of
its own.

Facets, each a menu section: **Added by** (only where `card_source_supported`; Added by you, Dark Army
workflow, Analytics review, Agent papercut),
**Kind** (build, scout, goal; `""` and `ship` are build), **Area** (the eight),
**Assistant** (`board.tools`) and **Needs you** (a decision, a manual check, a
review, a refused start or a start Lead Agents asked for). The rule is
`BoardFacets.keeps`: OR within a facet, AND across facets, an empty facet keeps
all, and an unknown `""` source never matches a chosen source.

The Mac applies it in `BoardVisible.compute` after the project filter and before
the search, and `Slot.Inputs` carries `facets` and the goal so the memo cannot serve a stale
pass. A `#card` token names exactly the cards it
names and **bypasses the Filter**, so a reveal never lands on an emptied board.
The choice is memory only; a launch starts unfiltered.

## Pinned

`BoardFacets` is one Foundation-only enum, byte-identical in
`panel/Sources/BobPanel/BoardFacets.swift` and `ios/BobPhone/BoardFacets.swift`
from the `enum BoardFacets {` line down. `host/tests/test_board_facets.py`
compares them, runs `keeps` under `swiftc` against a stated table, checks the
phone project's membership and pins the wiring; `test_card_source.py` pins the
derivation and the create-only ring; the XCTests are `BoardFacetsTests` on both.
`test_the_author_face_is_asked_on_both_clients` pins the face's call sites and
the phone's `author` decode; `CastAuthorFaceTests` the Mac helper.
Analytics: `board_filter_changed` / `phone_board_filter_changed` (facet, value,
on, active; closed lists only; `papercut` is on `panel_analytics.FILTER_VALUES` and
`CARD_SOURCES` and on the phone's byte-equal `FILTER_VALUES`) and
`card_verb_pressed`'s `card_source`.
