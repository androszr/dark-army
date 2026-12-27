# Feature flags

The contract for Dark Army's feature flags: switches a person creates in
Dark Army's **Flags** window and that Dark Army evaluates for itself and for
every project it manages. `host/dark_army_daemon/feature_flags.py` is the
pure half, `daemon_flags.py` the daemon's, `pack_install.write_flags_file`
the only project-root writer, and `panel/Sources/BobPanel/Flags*.swift` the
window. Plan: `plans/2026-12-06-feature-flags.md`.

## The store

`~/.dark-army/feature-flags.json` (`paths.FEATURE_FLAGS_PATH`, in
`paths._PRIVATE_FILES`, 0600): `{"schema": 1, "revision": n, "flags": [...]}`.
The daemon owns it; one writer, on the loop, under one `asyncio.Lock`. A flag
is `key`, `description`, `location`, `enabled`, `projects` (enrolled roots;
empty is every project), `from_version` (`X.Y.Z` or empty), `from_commit`
(lowercase hex or empty), `audiences` (`mac`, `phone:<device id>`,
`person:<label>`; empty is everyone), `revision` (steps on every save) and
`updated_at` (set at a save, never a clock that ages).

Bounds: 64 flags, key `[a-z0-9][a-z0-9._-]{0,63}`, description and location
200 characters, 16 projects, 8 audiences, a person's label 64 characters, a
commit 7 to 40 hex characters, and the published section 96,000 bytes. Over-long
text is refused, never truncated. Control characters are stripped.

**Forward compatible**: a missing file is an empty store; unknown keys on the
file and on each flag survive a save; `schema` stays 1 unless a key changes
meaning. **A damaged or unreadable file reads `available: false` with a reason
and refuses every write** — it is never overwritten, so a bad edit cannot cost
the person their flags.

## Evaluation

`feature_flags.evaluate(flag, fact) -> (on, why)`; `why` is one of: `switched
off`, `not one of this flag's projects`, `no release tag yet`, `before <from>
(this project is <version>)`, `commit <sha7> not in this checkout`, `not
checked yet`, `not a git checkout`, `on`. A flag off is off everywhere; a flag
naming projects is off elsewhere; `from_version` is on only with a known
version at or above it; `from_commit` only with a known ancestor; both set
means both. **Audiences do not enter `on`** (below).

Version targeting compares semver against the project's highest `vX.Y.Z` tag
reachable from its checked-out `HEAD` (`git tag --merged HEAD --list 'v*'`;
`v1.2`, `v1.2.3-rc1` and the like are ignored). Commit targeting is
`git merge-base --is-ancestor <sha> HEAD` (0 yes, 1 no, else unknown). Dark
Army's own checkout is one enrolled project like any other, so its answer is
**the checkout's, not necessarily the running build's**: between a commit and a
rebuild the checkout is ahead of the app.

## One composition

`feature_flags.section(store, facts, own_root, names)` is composed once and
read by everyone: `state()["flags"]` (the frame, an `_OMITTABLE_SECTIONS`
member, not loopback-only, so the phone's sealed read carries it),
`GET /api/flags`, each project's file and `feature_flags.enabled`. It holds
`available`, `reason`, `revision`, `max_flags`, `own_root`, `projects`
(`root`, `project`, `version`, 12-character `head`) and `flags`, each with
every stored field plus `summary` (the line both clients draw verbatim), `on`
(indices into `projects`) and `why` (one sentence per project, parallel). **No
moving clock**: `head` moves with a commit and nothing else moves without a
save; a clock added here must go into `_CLOCK_FIELDS` or the slim-frame
limiter and the phone's digest break.

**The audience rule** is the one client-side rule: a flag is on for
`(root, audience)` when `on` holds the root's index and `audiences` is empty or
holds `audience`. It is `feature_flags.enabled(key, *, audience="mac",
root=None)` in Python (root defaults to `own_root`), `FlagRules.enabled` in
Swift, byte-pinned between `panel/…/FlagsModels.swift` and
`ios/BobPhone/FlagRules.swift` from `enum FlagRules {` down and run against the
Python helper on one table (`test_feature_flag_rules.py`). A `person:` audience
is never matched by Dark Army itself; it is published for the project's own
code.

## Writers

Panel only, through `/api/action` with the desk token in `X-Bob-Token` and the
Origin check (`_flag_write_request`, `_flag_write`, intercepted in
`_handle_client` like `inbox_ack`, so a refusal is heard). The session token
gets the desk-token refusal. **Neither `flag_save` nor `flag_delete` is on
`LAN_ACTIONS`, `REMOTE_ACTIONS`, `SESSION_ACTIONS` or `BOARD_ACTIONS`**; the
phone reads the section and writes nothing. 200 on success, 400 malformed, 409
refused with `detail` in words and `current` (the flag as stored).

- `flag_save` without `expected_revision` creates and is refused when the key
  exists; with it, updates only when the stored revision matches.
- Validation re-reads `enrollment.enrolled_roots()` and the paired devices at
  the write (an unenrolled project or an unknown phone is refused in words).
- `flag_delete` is destructive: `expected_revision` is required and compared
  under the lock at the moment of deletion, so a delete aimed at what the panel
  last drew cannot remove a flag somebody has since changed. The panel arms,
  then confirms.
- A save writes the store, rebuilds the section from the facts already held,
  publishes it and announces it (`_notify_board`), so it rides the next frame
  without waiting for git. Neither verb writes into a project directly.

## Readers

- **Dark Army's own code**: `feature_flags.enabled(key)`. Any thread, the AppKit
  main thread included: one reference read, no lock, no spawn, no file.
  Before the first publish, an unknown key or an unknown root it answers
  `False`. Gating existing behaviour behind a flag is later work.
- **A managed project**: `<root>/.dark-army/flags.json`
  (`feature_flags.project_file`: sorted keys, no clock, rewritten only when an
  answer changes) and the ungated loopback `GET /api/flags` (every project's
  answers) or `GET /api/flags?root=<root>` (that project's file body; 400 for a
  root that is not enrolled). Both serve the held composition: no git and no
  file read on the request path.
- **The phone's flag rows** (Menu -> Your Mac -> Advanced): reads the section the check-in
  already carries and draws each flag's `summary` and each project's `why`
  verbatim; it writes nothing and computes nothing.
- A card runs in `<root>/.worktrees/card-<id8>/`, which has no flags file: the
  project's code walks up as the key walk does, or asks `GET /api/flags?root=`.

## The project file and its one writer

`pack_install.write_flags_file(root, data)` (outside `PACK_DESTINATIONS`, so
it is never copied into a card worktree and never deleted as a stray) writes
only when: the root is in `enrollment.enrolled_roots()` **at the instant of
the write** (never `root_enrolled`, which the suite patches to identity), it
is not Dark Army's own checkout, `<root>/.dark-army` exists, is a directory and
is not a symlink (it never creates it — enrolment does, with a self-ignoring
`.gitignore`; a project with only the legacy folder waits for
`migrate_key_folders()`), the destination is contained and not itself a link,
and the per-root lock is free (a pack install holding the root wins and the
write is retried on the next tick). It answers `written`, `unchanged` or a
refusal word, 0600.

## Threading

The **loop** owns the store and the section. The **executor** owns git and the
project files: `_flags_tick` (a loop task, every `FLAGS_TICK_SECONDS` = 15 s)
runs `_flags_refresh` on the executor **single-flight**, never in the
agents-snapshot hop (a slow `git` must not delay the fleet's push). Per pass it
visits at most `MAX_GIT_ROOTS_PER_PASS` (4) roots round-robin whose facts are
older than `FLAGS_GIT_INTERVAL` (60 s) or were marked dirty by a save; each git
call is argv-only, `cwd=root`, `subprocess_env.clean_env()`, 5 seconds. Tags
are read on every due probe (a release tag lands on the commit already
checked out), ancestry once per `(root, head, commit)`. Project files are
compared every pass, so a refused or deleted file is put right within a tick. A timeout
keeps the last facts (or reads `not checked yet`). The result is handed back to
the loop (`_flags_publish`), which rebuilds the section and announces it only
when its clock-free JSON changed. No menu-bar UI changes.

## The window

**Flags** (⇧⌘F) in the toolbar's *More* and in the app menu (`WindowCommands`' `.flags`) posts `.panelOpenFlags`; `AppDelegate` presents
`FlagsWindowController` (`LookScaledWindowController`, ORed into
`seenNow()`, force-closed on both hide paths, scaled, guarded in
`KeyMonitor`). `FlagsView` lists the flags by project with one line made from
each flag's own fields (`FlagsRules.line`), and edits
one (key editable only when new, description, code location, on/off,
projects, on-from version and commit, audiences, people) and draws "Where it is
on" from `GET /api/flags`, fetched when the window opens and when the section's
revision or a project's `head` moves while it is visible. Whether a flag is on
and why are the daemon's words.

**Typed words are never dropped unasked** (`FlagsWindowState`). Choosing another
flag, or the plus button, with unsaved words asks "Leave without saving?" once.
Closing or hiding asks nothing: the draft stays in memory, marked *Not saved
yet*. A refused save draws the stored flag and offers **Show what I typed**
until the next save; a flag deleted elsewhere leaves its words as a new flag.
**Delete…** asks one question and sends the revision that was read; its answer
is `settings_question_answered` with `delete_flag`. No project left is every
project, as the daemon reads it, and the window says so.

## Not built

Percentage rollout; scheduled switches; writes from the phone, the relay bot or
an agent; marking which projects are on for *this* phone; language SDKs for managed projects; evaluating
`person:` audiences in Dark Army; logging changes to the event log; evaluating
Dark Army against its running build's stamped commit.
