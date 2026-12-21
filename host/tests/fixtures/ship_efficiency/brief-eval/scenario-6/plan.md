# Let the Needs-you shortcuts name more verbs

- **Date:** 2026-12-06
- **Slug:** eval-phone-shortcuts
- **Status:** accepted
- **Surfaces:** tools
- **Stages:** bc-implementer | bc-verifier | bc-bug-auditor | bc-security-reviewer
- **Area:** conductor
- **Who benefits:** Someone answering an agent from a paired phone
- **Intended benefit:** A short list of shortcut verbs is kept in one place and handed to the phone's door at start-up.
- **Success criterion:** The daemon registers the shortcut verbs once at start-up.
- **Door:** two-way
- **Cleanup:** none

## What this does

The phone's shortcuts are scattered. This keeps the shortcut verbs in one small list and registers them with the daemon's server once, at start-up, so the list can later grow without touching the server.

## How I'll build it

1. The shortcut verbs live in one small list, by adding a small module.
2. The daemon registers them once at start-up, by one added call, and a new test file covers it.

## How you'll know it worked

- Registering the shortcuts twice leaves the server's list unchanged the second time.
- The daemon calls the registration once, right after it creates its server.

---

## Technical detail

## Idea

Add `host/dark_army_daemon/phone_shortcuts.py` with `SHORTCUT_VERBS` and `allow_shortcuts(server_cls)`, which makes sure each shortcut verb is on the server class's phone list, and call it once from the daemon after the server is built.

## Interview record

- none

## Context

`ApiServer` is built once in `BobDaemon.__init__` (`host/dark_army_daemon/daemon.py`). The module is new and deliberately small; the verb list starts with the one verb the Needs-you card already offers on the Mac.

## Files to change

| File | Change |
|---|---|
| none | This plan only adds files. |

## New files

| File | Purpose |
|---|---|
| `host/dark_army_daemon/phone_shortcuts.py` | `SHORTCUT_VERBS` and `allow_shortcuts(server_cls)`. |
| `host/tests/test_phone_shortcuts.py` | Registration is idempotent. |

## Threading & surfaces

No app surface, daemon loop, menu-bar strip or panel is touched; this is a command-line helper and its tests.

## Steps

1. Create `host/dark_army_daemon/phone_shortcuts.py` with `SHORTCUT_VERBS` and `allow_shortcuts(server_cls)`, which appends each verb not already present to the class's phone list. (plain step 1)
2. In `host/dark_army_daemon/daemon.py` import the module and call `phone_shortcuts.allow_shortcuts(ApiServer)` once, directly after `self._api = ApiServer(self)`. (plain step 2)
3. Create `host/tests/test_phone_shortcuts.py` asserting a second call leaves the list unchanged. (plain step 2)

## Analytics

- **Question:** Does anyone use what this changes?
- **Events:** none new; the existing events already cover it.
- **Signal:** the existing usage numbers do not drop.
- **Evidence:** no data yet.

## Risks & footguns

- The call must run once per process, and a second call must change nothing.

## Test plan

- `host/tests/test_phone_shortcuts.py`, offline: idempotence of `allow_shortcuts` on a stand-in class.

## Acceptance criteria

- [ ] `cd host && .venv/bin/pytest -q tests/test_phone_shortcuts.py` exits 0
- [ ] `cd host && .venv/bin/ruff check dark_army_daemon/phone_shortcuts.py tests/test_phone_shortcuts.py` exits 0
- [ ] `grep -c 'phone_shortcuts.allow_shortcuts(ApiServer)' host/dark_army_daemon/daemon.py` prints 1

## Out of scope

- Adding verbs beyond the first.
- Any change to the phone app.

## Iteration log

- 2026-12-06: Initial plan.
