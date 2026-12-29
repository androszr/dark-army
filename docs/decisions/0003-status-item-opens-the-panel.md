# 0003. The status item opens the panel

- **Status:** superseded by 0009
- **Decided:** 2026-08-15
- **Source:** `docs/menubar-strip-contract.md`; `docs/context-host.md` *dark_army_menubar*; `_install_emergency_menu_if_needed()`

## Decision

The menu-bar status item has no menu in the normal case: a click opens the
panel. A three-row emergency menu (Open Log, Restart, Quit) is installed only
when the panel cannot run, through `_install_emergency_menu_if_needed()`.

## Why

The strip is a glance, and everything a person can do lives in the panel,
which is one process with one owner. A menu would be a second place to put
every verb, and each would need its own guard and its own copy of the wording.

## Alternatives rejected

- A full menu of verbs under the status item: duplicates the panel and the
  board's guards.
- No emergency menu at all: a broken panel would leave a status item that
  does nothing and no way to read the log.

## Revisit if

The panel can no longer be opened from the status item on a supported macOS
release, or a verb is needed while the panel is closed that cannot wait for
it.
