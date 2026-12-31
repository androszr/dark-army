# AGENTS.md

Read this file and [CLAUDE.md](CLAUDE.md) completely once per context.
`CLAUDE.md` owns the invariants and architecture map; the scope rules below
select the remaining documents.

## What this is

Dark Army is a **macOS-only menu-bar monitor** for Claude Code sessions:
hooks → stdlib handler → Python daemon → local HTTP + SSE → menu bar and
SwiftUI panel. Its per-project Kanban board can launch sessions; `dispatch.py`
holds the launch guards. An opt-in paired iPhone and relay read the same state.
No Bluetooth or embedded device.

`host/` is Python, `panel/` and `ios/` are Swift, `relay/` is JavaScript, and `tools/` holds asset pipelines.
`CLAUDE.md` has the architecture map and the subject-document index.

## Setup

```bash
cd panel && swift build --build-tests
cd ../host && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

Python **3.11+**. The system 3.9 cannot install `pyobjc-core`.

## Codex setup

An explicit request to work directly or avoid skills overrides the default
planning route. A spawned specialist follows its assigned brief and returns
to its coordinator; it does not start `/buildidea`, file cards or spawn the crew.

Codex skills live in `.agents/skills`; ship shares `.claude/skills/buildidea/references/`.
Roles live in `.codex`; `config.toml` is per-machine, from `config.example.toml`.

## What to read

- **The root, whole.** Read `CLAUDE.md` and this file completely once per context.
- **Subject documents, by scope.** `docs/agent-context.json` maps a role, a
  plan's `Surfaces:` header and the changed paths to the subject documents
  (`docs/context-board.md`, `docs/context-panel.md`, `docs/context-host.md`,
  `docs/context-development.md`) and, through them, to the long-form contracts.
  Read the **union** of what the surfaces and the paths select, plus the
  cross-cutting additions the map names. A selected document is read whole.
- **Uncertainty never selects less.** A path no pattern maps, a surface the
  map does not know, an empty scope, two instructions that conflict, or a
  boundary discovered mid-work each select the fallback: every subject
  document. Say so in the report when that happens; widening is never a
  failure, narrowing is.
- **Reviewers derive their own set.** A verifier, auditor or reviewer works
  out what to read from the plan and the delta by itself, in a fresh context,
  and is never handed the implementer's selection, report or claimed results.
  Read access inside a read-only role is never restricted.
- **Every read is bounded**: a truncated output is an incomplete read.

## Tests

Run them as `CLAUDE.md`, *Build and test*, writes them: the covering files
while you fix, then the whole suite once, queued, on eight workers (a card:
at its merge).

Before you write or judge one, read
`.claude/skills/buildidea/references/good-tests.md`.
The suite is expected green: report a red test you did not cause, never work
around it; in a `/buildidea` run `gate.sh classify` says whose it is
(`.claude/skills/buildidea/references/implement.md`).

## Conventions

- Standing no's (macOS only, and more): `docs/decisions/`.
- Cast art is generated, not hand-edited — `tools/pixelgrid_ingest.py` then
  `tools/menubar_cast_icons.py`. Read the first tool's docstring before touching
  the conversion; the source art is not on an integer pixel grid.
- Keep the cast in step across `identity.NAMES` (Python) and `Cast.names` (Swift).
- What you found goes where the next person will look: the plan's report,
  a knowledge note (`dark_army_knowledge_write`) or the subject document. A
  follow-up becomes a Prep card on the board. There is no to-do file.
- **A request for a change goes through the planning route first.** Write the plan
  to `plans/<date>-<slug>.md`, file it as a board card, and stop — implementation is
  a separate run started from that card. The exceptions are an explicit "build it
  now", a plan that fails preflight, and anything that changes no code.

## Where to search

Never walk (`find`, `grep -r`, `rg`, `fd`, `ls -R`, `du`, `tree`, bare
`mdfind`) from `/`, `~`, its Documents, Desktop, Downloads, Pictures,
Music, Movies or Library (macOS blames Dark Army). Search checkout,
scratch and `~/.dark-army/search-scope.json`'s folders; in `~/.dark-army`
(keys) only a subfolder or `--include='*.jsonl'`. Exact paths are fine;
plans: `plan_path`.

<!-- gitnexus:start -->
<!-- gitnexus:keep -->
**GitNexus.** Its rules — impact before an edit, change detection before a
commit, `UNKNOWN` unresolved — are the block at the end of `CLAUDE.md`; the
keep line stops `gitnexus analyze` writing a second copy here. In a card's
folder `bash .claude/skills/buildidea/gate.sh gitnexus` (with `SCRATCH` set)
stands in for `node .gitnexus/run.cjs` (main's graph).

<!-- gitnexus:end -->
