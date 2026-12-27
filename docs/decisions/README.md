# Decision records

A decision record is one short numbered page for a standing choice, written
once, with why it was made and when to look at it again. Plans are dated and
history; the subject documents state the current contract; a record keeps the
"no" and its reopening condition in one place.

## A record

File `NNNN-slug.md`, numbered from `0001` with no gaps. It opens with
`# NNNN. Title` and a list of three fields:

- **Status:** `standing`, `superseded by NNNN` or `revisited YYYY-MM-DD`
- **Decided:** `YYYY-MM-DD`
- **Source:** where the decision came from (commits, plans, documents)

then four sections, each present once and in this order, each with text:
`## Decision`, `## Why`, `## Alternatives rejected`, `## Revisit if`.

`host/tests/test_decision_records.py` fails when a record misses a part or is
not listed below. A new record gets the next number and a row in the table.

## Index

| Number | Decision | Status | Revisit if |
|---|---|---|---|
| [0001](0001-macos-only.md) | macOS only | standing | a second platform is committed to as a whole |
| [0002](0002-no-rendering-surface.md) | No rendering surface of our own | standing | a fact cannot be drawn by native controls |
| [0003](0003-status-item-opens-the-panel.md) | The status item opens the panel | superseded by 0009 | the panel cannot be opened from it |
| [0004](0004-autopilot-never-merges.md) | Autopilot never merges | standing | the scoped merge tool is built |
| [0005](0005-github-is-the-only-host.md) | GitHub is the only host | standing | the repository must leave GitHub |
| [0006](0006-a-person-starts-the-work.md) | A person starts the work | standing | a safe unattended class has a switch |
| [0007](0007-agent-runs-do-not-publish.md) | Agent runs do not publish | standing | a gated publish exists |
| [0008](0008-hook-handler-stays-stdlib.md) | The hook handler stays stdlib | standing | the minimum Python rises above 3.9 |
| [0009](0009-right-click-on-the-strip-answers.md) | A right-click on the strip answers | standing | nobody opens the menu, or macOS stops sending the click |
