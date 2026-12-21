# 0001. macOS only

- **Status:** standing
- **Decided:** 2026-07-26
- **Source:** `71a011f7`; `AGENTS.md` *Conventions*; `CLAUDE.md` *Universal invariants*

## Decision

Dark Army runs on macOS only. There is no `sys.platform` branch in `host/`
without an explicit decision recorded here, and the menu bar, the hook path,
the launchers and the build all assume a Mac.

## Why

A Windows fallback was explored and fully reverted on 2026-07-26 (commit
`71a011f7`, "drop Windows fallback, keep the mac-only path simple"). Every
surface that matters (the status item, `afplay`, PyObjC, py2app, the SwiftUI
panel, the pty broker) is a Mac API, so a second platform meant a second
product with half the test coverage.

## Alternatives rejected

- A Windows fallback behind `sys.platform` checks: built, then reverted; it
  doubled every code path and nothing could prove the second one.
- A cross-platform shell with a web front end: it would give up the native
  menu bar and panel that are the product.

## Revisit if

Someone commits to a second platform's menu bar, hook path and CI runner
together, as one piece of work with its own owner, not as a fallback branch.
