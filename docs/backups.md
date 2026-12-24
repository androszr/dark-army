# Board backups — the daily copy and how to put one back

`~/.dark-army/board.db` holds every card, plan link, knowledge note, run
ledger and outcome record on this Mac. It is the only state Dark Army keeps
whose truth cannot be rebuilt from the machine if the file is lost, so Dark
Army copies it once a day. This page is the contract, and the restore
procedure a person follows. The code is `host/dark_army_daemon/backups.py`;
the tests are `host/tests/test_backups.py`.

## What is copied, and what is not

| File | Copied | Why |
|---|---|---|
| `board.db` | yes | the board itself; nothing else can rebuild it |
| `preferences.json` | yes, beside it | settings a person made; they cannot be rebuilt either |
| `sessions.json` | no | a snapshot of what is live, rewritten on every change; a day-old copy would only bring back dead sessions for the eviction rungs to retire |
| `enrollment.json` | no, deliberately | it is the authority the hook gate reads; putting an old one back could re-admit a project the person un-enrolled. Do not add it |
| `history.db`, `decisions.db` | no | follow-up material (its own card decides whether 80 MB of history earns seven copies) |

## Where, how many, and who can read them

- **Where:** `~/.dark-army/backups/<YYYY-MM-DD>/`, one folder per local
  calendar day, holding `board.db.gz`, `preferences.json` (when there was
  one) and `manifest.json`. Nothing is ever written inside a project folder.
- **When:** the daemon looks ten minutes after it starts and then every
  hour, and takes a copy when today has none. A Mac that sleeps or is off
  at night still gets one copy for any day Dark Army is open. The copy is
  made on its own background worker and never holds the board's lock, so
  nothing on screen waits for it.
- **How many:** the newest **seven** days. Older day folders are removed
  only after a new copy has been taken and checked; **a copy that fails its
  check prunes nothing**. A folder left as `<day>.partial` by a quit
  mid-copy is never listed, is swept after an hour, and the day is taken
  again because it has no manifest.
- **Checked:** the copy is SQLite's own `VACUUM INTO` from a read-only
  connection, then opened and required to pass `PRAGMA quick_check` and to
  carry a schema version, before it is compressed (`gzip -1`, about a sixth
  of the size). The manifest records when it was taken, the schema version,
  the uncompressed size and the SHA-256 of `board.db.gz`.
- **Private:** the `backups` folder and every folder in it are 0700, and
  every file is 0600, the same protection `board.db` has. The folder is a
  directory, so it is narrowed by `paths.ensure_state_dir()` rather than
  listed in `paths._PRIVATE_FILES` (that list sets 0600, which would make a
  folder unusable).
- **One taker at a time:** taking a copy and pruning both hold a lock file
  inside the folder (`.take.lock`, 0600). When the daemon and the `backup`
  command meet, the second one reports `skipped` and touches nothing.
- **Deletion is whitelisted:** only a direct child of `backups/` named
  `YYYY-MM-DD`, `YYYY-MM-DD.partial` or `before-restore-YYYYmmddTHHMMSS`,
  never a symlink, re-checked at the moment it is removed. Anything else a
  person puts in the folder is left alone.

## The command

From the project's `host` folder:

```bash
.venv/bin/python -m dark_army_daemon.backups list              # the copies, newest first
.venv/bin/python -m dark_army_daemon.backups backup            # take today's copy now (safe while Dark Army runs)
.venv/bin/python -m dark_army_daemon.backups restore 2026-12-06 [--preferences]
```

`list` prints one line per day: the date, the time it was taken, `checked`,
its compressed size, and whether settings were copied with it. The exit
status is 0 on success and 1 on any refusal.

## Putting a copy back

1. Quit Dark Army: the panel's Quit, or the kill switch. The restore
   refuses while it is running and says so ("Dark Army is running. Quit it
   first …"), changing nothing.
2. In Terminal, in the project's `host` folder, run the `list` command above
   and choose the day you want.
3. Run `restore <day>`. Add `--preferences` to put that day's settings back
   as well; without it your current settings are left alone. Even with it,
   the consent switches (phone access on this network, away access and its
   live link, phone notifications, the session channel, typed replies, and
   whether the board may start sessions) keep their current values, and the
   restore names any whose saved value differed.
4. Read what it prints: the day it put back and the `before-restore-…`
   folder the replaced files were moved into.
5. Decide now whether to keep this restore. **Opening Dark Army after a
   restore permanently deletes the files attached to cards newer than the
   copy** (those attached more than a day ago): the start-up sweep removes
   attachment folders no card on the board names.
   To go back, undo it (below) before opening Dark Army.
6. Open Dark Army. The board opens with exactly the cards it held when that
   copy was taken.

What the restore does, in order, while holding Dark Army's own daemon lock
for the whole swap: it checks the day name and the manifest, checks the
copy's SHA-256 against the manifest, decompresses it beside the board as
`board.db.restoring` and requires `quick_check` to pass, and makes
`backups/before-restore-<stamp>/`. Then the swap, in an order that is safe
wherever it stops: the live `board.db` is kept in that folder (a hard link,
so it never leaves its place), `board.db-wal` and `board.db-shm` are moved
there **before** the board changes, a copy of `preferences.json` goes there
with `--preferences`, and one atomic rename puts the checked copy in place.
Any failure or interrupt before that rename puts the moved files back,
deletes the `.restoring` file and leaves the live files as they were.

**Dark Army cannot start during a restore**: the daemon takes the same lock
at start, so it refuses to start and the board is never opened.

**Why the `-wal` moves too:** a write-ahead log left beside a restored file
belongs to the old database, and SQLite would replay it onto the new one.

### Undoing a restore

The newest two `before-restore-*` folders are kept. Undo before opening Dark
Army if you can: once it has opened on the restored board, the files attached
to cards newer than the copy (more than a day ago) are already deleted, and undoing brings the
cards back without them. To go back to the board as it was just before a
restore:

1. Quit Dark Army.
2. Open `~/.dark-army/backups/` and the `before-restore-…` folder the
   restore named.
3. Move `board.db` (and `board.db-wal` / `board.db-shm`, if they are there)
   from it back into `~/.dark-army/`, replacing the restored `board.db`;
   delete any `board.db-wal` / `board.db-shm` that are not from that folder.
4. With `--preferences` used, move its `preferences.json` back the same way.
   (The consent switches were never changed, so this only matters for the
   other settings.)
5. Open Dark Army.

## The off-machine copy

The daily copies above live on this Mac and are lost with it. When the
board's source is **Remote**, a Postgres database on a server (Neon) is the
source of truth and the board on this Mac is its fast working copy. The code
is `host/dark_army_daemon/offsite.py`; the tests are
`host/tests/test_offsite.py`.

- **Choosing it:** the first-run checklist and Settings ▸ Board both show
  *Where should your board and plans be kept?* — **Local** (this Mac only,
  the default) or **Remote**. Remote asks for the database's connection
  string the first time; the daemon connects to it before saving anything.
  The choice is `board_source` in `preferences.json` (`"local"` default);
  the connection string is only in `~/.dark-army/offsite.env` (0600,
  `paths._PRIVATE_FILES`), never in preferences, a snapshot or the log.
  From a terminal: `.venv/bin/python -m dark_army_daemon.offsite use remote
  [--database-url …]` or `use local`.
- **When:** once a day. A pass is due when none succeeded since the last
  03:00 local (`offsite.NIGHT_HOUR`, `offsite.due()`): taken at night when
  the Mac is awake, otherwise at the first look after it starts or wakes.
  The daemon looks a minute after start and then every five minutes
  (`offsite.CHECK_SECONDS`) — a local comparison, nothing sent — because a
  sleeping Mac's timers do not count the night. Losing the Mac loses at most
  the day's work since the last copy.
- **What travels:** on the backup worker: every card
  whose row or messages changed (`da_cards`, one JSON row per card, deleted
  cards marked not removed); every **text** file under each project's
  `plans/` folder and every file a card names as its plan, report, manual
  check or evidence (`da_files`, **every version kept**, `da_files_latest`
  the newest); and once a day a slim board snapshot — the whole board with
  the run-timing tables emptied (`offsite.SLIM_TABLES`, about 95% of the
  file and rebuildable), checked with `quick_check`, gzipped, in 2 MB chunks
  (`da_snapshots`, `da_snapshot_chunks`), the newest 14 kept. Pictures, key
  files, `.env` files and anything over 5 MB never travel.
  `offsite-state.json` (0600) records what the server acknowledged, so only
  changes are sent.
- **Reading from it:** before the board opens, a Remote Mac with no
  `board.db` (new or wiped) is rebuilt from the newest snapshot plus every
  newer card on the server. On every daily pass, a file a live card names that
  is gone from this Mac while its project folder is still here is put back
  from the server; a file that exists is never overwritten.
- **A restore that failed is owed.** When the board was missing and the server
  could not be reached, `offsite-state.json` keeps `restore_owed`: no card is
  marked deleted on the server and no snapshot is sent until the restore
  succeeds; the next start tries again and keeps any card made since.
- **One state per database.** The state file names the database it is about (a
  digest, no login); another database starts from nothing and is sent everything.
- **The wire:** Neon's HTTPS SQL endpoint, standard library only.
- **Commands** (from `host/`): `offsite sync [--snapshot] [--full]`,
  `offsite status`, `offsite fetch-board <new file> [--id N]`,
  `offsite fetch-plans <folder>`. To put a fetched board in place, quit Dark
  Army and follow *Putting a copy back* with the file in place of a day's.

## Older builds

The copy is the live file's own shape; there is no schema change, no new
table, column, preference key or `sessions.json` key. An older build ignores
the `backups/` folder, and a copy taken by a newer build restores into an
older one through `board.py`'s forward-only `_migrate`, which reads a newer
file and logs a warning (the restore prints the same warning).

## The settings file's own copies

`save_preferences` keeps two sidecars beside `preferences.json`, both 0600:

- `preferences.json.prev` is the file as it stood before the last save. When
  the file has shrunk by more than three keys against it, the save logs a
  warning and leaves `.prev` alone, so the good copy survives.
- `preferences.json.corrupt-<stamp>` is a byte copy of a file a save could not
  read (damaged, empty, not UTF-8, not an object). The original stays in
  place and the change is refused with a warning in the log.

To put either back by hand, quit Dark Army and copy it over
`preferences.json`. There is no automatic restore. An older build ignores both
files.

Each launch also compares the file with `.prev` by the same more-than-three
rule as a save (and treats an unreadable file as a trip). A trip writes one
warning line to the log and shows one Dark Army notice pointing at the
Settings row below, once per `.prev`: the digest of the copy it warned about
is remembered in `preferences-shrink-warned.json` (0600), and a healthy launch
forgets it, so a later wipe is reported afresh. Nothing is restored
automatically. An older build ignores the file.

### Putting the last-good copy back from Settings

Settings ▸ Advanced holds a row, **Restore settings from the last-good
copy**, drawn only while `preferences.json.prev` exists. Its first press
arms it: the title then reads "Press again: put back N settings (the file now
holds M) and restart", with N the copy's top-level key count and M the
current file's. The second press, at the Mac only (a panel verb on the
panel's pipe; no phone or relay route, and the Chief Agent's Settings hand-off
press refuses this row), does this in order:
re-check the copy against the stamp the row was drawn from (a changed copy
refuses, nothing replaced), keep the current file beside it as
`preferences.json.before-restore-<date>-<time>` (0600, never overwritten,
never pruned), swap the copy in atomically and restart Dark Army so every
setting is read fresh. A copy that cannot be read, or that already matches
the file, greys the row with the reason. `.prev` and every `.corrupt-*` copy
are left as they are.

The consent rule differs from `restore --preferences` on purpose: that
command keeps every live consent switch because the person's current answer
outranks a day-old one. After a wipe the live file states no answer, so a
consent switch the current file still states keeps its value, and one it has
lost comes back from the copy; the armed row names those in its tooltip.

To undo it, quit Dark Army, copy the `before-restore` file over
`preferences.json` and open Dark Army. An older build ignores these files.

## Risks kept in view

- The copy connection is read-only, so the board's `journal_size_limit`
  pragma does not apply to it; anybody who makes it read-write must add it.
- A copy holds a WAL snapshot for a few seconds, so `board.db-wal` may grow
  meanwhile; the store's own checkpoint trims it afterwards. No
  `wal_checkpoint(TRUNCATE)` is added.
- The copy needs free disk of twice the board's size while it is made, and
  is skipped (with a log line) when that is not there.
- A restore of the board from the settings window, and a "last backup" line
  on the panel or the phone, are not built; the log line and `list` are the
  record. Settings ▸ Advanced restores only `preferences.json` from `.prev`
  (above).
