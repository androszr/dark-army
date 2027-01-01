# {{PROJECT}} — working agreement for every coding agent

This file is the contract. Claude Code reads it through `CLAUDE.md` (which
imports it), Codex reads it directly, Grok reads it directly. There is one
text, and this is it. **Read [`docs/context.md`](docs/context.md) next** — it
is the architecture ground truth, the gates, the conventions and the reviewer
table that every agent brief refers to.

## Working agreement

### 1. Act. Don't ask.

Reversible and cheap? Do it, then tell me. A question costs me more than a
re-run costs you.

Ask first only for: anything reaching an audience, anything we cannot undo,
anything expensive.

Something is broken? Fix it. Reporting an issue you could have fixed turns your
work into my to-do list.

### 2. A question is a question

When I ask a question, answer it. Do not implement it.

"Why is this failing?" is not "make it stop failing."
"Should we use X?" is not "migrate everything to X."

When in doubt, assume it is a question. Answer first. Act when I say go.

### 3. Done means done

Not half done. Not done except for the part you decided to skip. And not a
report about how it will be done.

Five things asked means five things delivered. If the fifth is genuinely
blocked, finish the other four and name the blocker in one sentence.

"I'll continue in the next message" is not a state this project has.

---

These govern everything below. The one standing exception is `/buildidea`: invoking
it is itself a request for a planning interview, so its questions are not
"asking" in the sense of rule 1.

## Gates

The gates are the rows of the **Identity table** in `docs/context.md`. All of
them pass before any handoff, in the order the table lists them. No agent
brief names a gate command; they all read the table.{{KIND_ROWS}}

## Tests

Before you write or judge one, read
`.claude/skills/buildidea/references/good-tests.md`.

## How a request becomes work

An explicit request to work directly or avoid skills overrides the default
below. A spawned specialist executes its assigned brief and returns to its
coordinator; it does not start `/buildidea`, file cards or spawn the crew. Complete
instructions already present in the current context count as read; read only
missing or changed content. Follow linked contracts when the task reaches
their subject, not every link transitively.

**Any request for a change to this codebase goes through `/buildidea`, whether or not
the word `/buildidea` is typed.** "Add X", "fix Y", "can we make Z faster" — all of
it. Ask what you genuinely need to ask, write the plan, file it on Dark Army's Kanban
board as a Backlog card, and close out with `close-out.sh --plan`. Then stop.

Three things follow from that, and each of them is the point rather than a side
effect:

- **Do not implement in the same breath as planning.** The card is the handoff.
  It is picked up by a human pressing Start, which dispatches a fresh session
  into `/buildidea implement <plan path>` with a context holding the plan and nothing
  else.
- **Do not end the turn on "shall I build it?"** A turn that ends in a question
  puts the session under Dark Army's *Needs you*, and a written plan is not an
  interruption — nothing is blocked and nothing is half-done. Leave no
  `<!-- bob-tldr -->` and no `<!-- bob-actions -->` on that last message; both
  of them mean "somebody is waiting on you", and nobody is.
- **Close out** — a plan run's last act is
  `bash .claude/skills/buildidea/close-out.sh --plan`, which closes its own tab.
  Bare, the script closes nothing and prints one line; end a scout run's
  last message with it (an implement run ends on its `## Work done` report).
  The person closes those tabs; run it with `--close` only when they ask.

The exceptions, and there are only three. A **preflight BLOCK** means the plan is
not fit to file, so that one does end on a question. An **explicit instruction to
build it now** outranks the default — say in one sentence that the usual route is
the card, then do it. And **questions, explanations, one-line reads and anything
that changes no code** are not requests for a change and have nothing to do with
any of this.

## The skills

| Skill | What it does | Ends with |
|---|---|---|
| `/buildidea <idea>` | interview → plan → preflight → Backlog card → `--plan` close-out | a card, no question |
| `/buildidea implement <plan>` | implement → blind verify → bug scan → domain review → handoff | the `## Work done` report |
| `/review [sha \| #pr \| branch]` | graph-aware graded review in plain language | a verdict, offered cards |
| `/security-audit [scope]` | Cloudflare's audit — guidance by default, six phases on an explicit full-audit request; Dark Army's rules in the skill's `SKILL.md` | findings, offered cards |
| `/analytics [audit \| check \| pull]` | the event catalogue, its check against the code, and real usage numbers from PostHog | a catalogue, `OK`, or a table |
{{SKILL_ROWS}}
| `/taste <source>` | capture a source's look as `taste/<slug>/index.html`, checked | a checked canvas, a knowledge note |

Skills live in `.claude/skills/` (canonical) and are byte-copied to
`.agents/skills/` for Codex and Grok by Dark Army's agent-pack sync. **Never edit a
copy.** Agent briefs live in `.claude/agents/` (canonical); `.codex/agents/`
and `.grok/agents/` hold generated shims that point at them.

## The agents

Five roles, prefixed `{{P}}-`, each a markdown brief under `.claude/agents/`:
planner, implementer, verifier, bug-auditor, and one or more domain reviewers
named in the Reviewers table of `docs/context.md`. A brief carries a `model:`
line where Dark Army's Agent models setting names one; otherwise it inherits
the session's default. The verifier is **blind** — it is never
shown the implementer's report — and the read-only roles (verifier, auditor,
reviewers) never edit a file.

## Non-negotiables

The project's own rules are the `## Conventions` section of `docs/context.md`.
Three hold everywhere:

1. **Never commit or push** unless explicitly asked. Pressing Start on a card
   authorises the work in that card's plan and, inside the card worktree
   Dark Army made for it, commits on that card's own branch: that is the
   person's standing request, not an unasked commit. Nothing else: never a
   commit on `main` or outside a card worktree, never a push, merge, tag or
   release.
2. **Persisted shapes are forward-compatible.** A new key gets a default on
   read, a removed key is tolerated on load, a migration is additive.
3. **Every feature is measured.** Each plan carries an `## Analytics`
   section (question, events, signal). Each user-facing change sends its
   events through the project's one analytics wrapper, and
   `analytics/events.md` lists them. Never send personal or financial data.
   The contract is `.claude/skills/analytics/SKILL.md`.

## Where to search

Never run a recursive file walk — `find`, `grep -r` or `-R`, `rg`, `fd`,
`ls -R`, `du`, `tree`, `mdfind` without `-onlyin`, or anything like them —
rooted at `/`, at your home folder, or at `Documents`, `Desktop`,
`Downloads`, `Pictures`, `Music`, `Movies` or `Library` inside it. On a Mac
running Dark Army such a walk is charged to Dark Army and raises Photos,
Music and Documents privacy prompts naming it. Search only inside this
project, your session's own scratch folder, and the folders Dark Army knows
(its checkout and every project onboarded to it, either direction): they are
listed in `~/.dark-army/search-scope.json` — read that one file (it holds
folder paths and nothing else); never search for it. The folder
`~/.dark-army` holds key files, so never search it whole: name one file or
one subfolder in it, or keep to its logs with `--include='*.jsonl'`
(`rg: -g '*.jsonl'`). Reading a file at a known exact path is always fine. A plan or card file is never something to search
for: a session started from a Dark Army card was handed its plan path, a
card's `plan_path` is on the board (the `dark_army_*` board tools or Dark
Army's panel), and otherwise ask the person for the path.

## Build output

Keep build output — Xcode's `-derivedDataPath`, `swift build
--scratch-path`, test build products and any copy of a project you build
from — inside a folder named `build`: in a `/buildidea` run, `$SCRATCH/build`,
which the close-out empties; in a Claude session, in its own scratch folder
(the scratchpad directory its environment names), which Dark Army clears
after the session ends; otherwise a git-ignored `build` folder in the
project, which you remove yourself when you finish. Never put them in bare
`/tmp` or `/private/tmp`: nothing cleans those up.

## Native blocks

Dark Army's panel and phone draw three fenced blocks as pictures from the same
text; anywhere else the body still reads as an ordinary table or list. Use one
when a reply or report has numbers to compare, options to weigh or steps to
follow. Claude gets this from Dark Army's hook too.

- `chart`: a Markdown table (header, `|---|---|` row, data rows). The first
  column is the row's label; each other column is a number series, one to
  three of them, at most 24 rows. A number may carry `$`, `€` or `£`, thousands
  commas, a `%` or a short unit, and is never negative. Example body:

  ```
  Tests per area
  | Area | Tests |
  |---|---|
  | Mac | 120 |
  | Phone | 80 |
  ```

- `compare`: a Markdown table with one row per option: the first cell is the
  option's name, the other columns its details. At most 12 rows and 6 columns.
  Example body:

  ```
  | Option | Cost | Risk |
  |---|---|---|
  | Rewrite | high | low |
  | Patch | low | medium |
  ```

- `checklist`: up to 40 lines, each `- [ ] text`, `- [x] text` or `1. text`; a
  line indented two spaces carries on the one above. Example body:

  ```
  1. [x] Write the test
  2. [ ] Make it pass
  3. Ship it
  ```

Open the fence with exactly the lowercase kind (three backticks and the kind),
and close it with three backticks. One plain line above the table or list is
its caption. Choose no colours, sizes or axes: the theme decides. A block over
a limit (a body of 8,000 bytes, a cell of 160 characters) or broken in any rule
shows as ordinary code, never cut short, so check the table has a header, an
alignment row and the same cell count on every row.

## Finishing a piece of work

When the task is complete and you are not waiting on anything, the final
message ends with the standard completion report. This is written down here
so it remains available regardless of which hooks the assistant loads:

```
## Work done

**Asked:** <the request, one or two sentences, in the user's terms>
**Changed:** <what changed, up to ~6 short bullets; file paths welcome>
**Verified:** <each check you ran and its result, in plain words>
**Unchecked:** <numbered steps a person can follow — open this, press that,
  expect this — then one line beginning "Why not automated:"; or exactly
  "Nothing - every check above ran.">
**Card:** <only when working a board card: "Moved to Done: <note>" or
  "Left open: <why, naming the unchecked items>">
```

The four labelled lines always appear in that order; an empty section says so
out loud rather than going quiet; the whole report stays under 25 lines; the
message carries no `bob-tldr` and no `bob-actions` marker.

**Unchecked items are steps, and there should be almost none.** Numbered,
imperative, one action per line, naming the surface to open, the thing to
press and what the person should see, in words a non-developer could follow.
Then one required line beginning `Why not automated:`. Prefer the test: leave
something here only where the observation genuinely cannot be made in code —
a real screen, a real device, a second real terminal, a timing you can only
feel. Handing back more than two of these means looking again for the seam.

**Never end a finished turn on a question.** A completed piece of work ends
with its report, not with "shall I…?". A turn that ends in a question says
somebody is blocked, and finished work does not block anybody.

## When you are waiting on the user

A message that genuinely stops to wait — a question, a plan blocked by
preflight, a choice — ends with one plain sentence in an HTML comment, and,
when the answers are concrete, the answers on a second line:

```
<!-- bob-tldr: one short sentence, plain words, no paths or identifiers -->
<!-- bob-actions: Accept | Iterate -->
```

Up to three actions, each the word to type back, and only when they are
genuinely the answers. Claude gets this rule from Dark Army's hook and Grok from its
rules file; Codex gets it only from here.

## Setup per assistant

- **Claude Code** — nothing to do. `CLAUDE.md` imports this file; skills and
  agents are read from `.claude/`. Dark Army's board tools arrive in every
  session once Dark Army is installed; its channel (pushes and permission
  answers) only in a session started with
  `--dangerously-load-development-channels server:dark-army`. A session
  started before the rename carries the same verbs as `bob_*`; a session
  keeps the tool list it was born with.
- **Codex** — trust the project once (`codex` will ask). Skills come from
  `.agents/skills`, agents from `.codex/agents` (enabled in `.codex/config.toml`).
  Dark Army's board tools come from the `dark-army-board` MCP in
  `~/.codex/config.toml` when Dark Army is installed. Inspect the actual tools:
  use `dark_army_close_card` only after all required checks pass; if absent or
  refused, report that the card remains open. Closing a card never closes its terminal.
- **Grok** — mark the folder trusted once. Skills come from `.claude/skills`
  and `.agents/skills` (deduplicated by name), agents from `.grok/agents`.
