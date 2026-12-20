# 0008. The hook handler stays stdlib

- **Status:** standing
- **Decided:** 2026-08-01
- **Source:** `CLAUDE.md` *Universal invariants*; `docs/context-host.md` *bob-companion-notify*

## Decision

`NOTIFY_SCRIPT`, the string in `dark_army_menubar/hooks.py` that is written
to `~/.dark-army/`, stays stdlib-only: no `dark_army_*` import, no
third-party import and no syntax newer than Python 3.9.

## Why

The installed copy runs under whatever `python3` Claude Code finds, often the
macOS system 3.9, from a folder with no package beside it. An import that
works from source fails there silently, and every hook then does nothing.

## Alternatives rejected

- Importing the daemon's helpers: they need a newer Python and a package path
  the installed script does not have.
- Bundling an interpreter for the hook: a large artifact for a few dozen
  lines.

## Revisit if

The minimum Python on a supported macOS release rises above 3.9, or the hook
is replaced by a compiled helper that ships inside the app.
