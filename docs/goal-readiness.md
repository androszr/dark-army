# Goal readiness

How ready a project is for work nobody is watching, shown before a goal's
START. `host/dark_army_daemon/readiness.py` (pure, stdlib only) composes it;
`daemon_board.py` measures it; `host/tests/test_goal_readiness.py` pins it.
A **warning, never a gate**.

## The seven items

In this order (the first is keyed `start`, not `git`: `test_merge_card` greps the daemon for the quoted word `git` to keep every git call in the three pure modules). Each is `pass`, `missing`, `fail`, `unknown` or `n/a`; an
`n/a` item is left out of the list and of the count (`READY 6 of 6`).

| Key | Label | Passes when | Source |
|---|---|---|---|
| `start` | Clean starting point | a git checkout with a commit, no merge, rebase, cherry-pick, revert or bisect in progress, at most `DIRTY_ENOUGH_PATHS` (10) tracked files with unsaved changes (untracked files do not count) | `git rev-list`, `rev-parse --git-path`, `status` |
| `remote` | A remote | always, because a remote is **optional**: `origin is set`, or `NO_REMOTE_DETAIL` when there is none (work stays on this Mac; merges land on local main) | `git remote get-url origin` |
| `setup` | Worktree setup script | `.dark-army/worktree-setup.sh` passes the file and git gate; `n/a` where no card worktree is ever made. Every enrolled project is given Dark Army's default (`project_scripts.py`, `docs/card-worktrees.md`) | `_setup_script_file_check`, `_setup_script_git_refusal` |
| `tests` | Test command | declared by a `docs/context.md` Identity row whose key holds `test` with a filled backticked value, or a merge check is present; and the newest merge outcome in the root is not `checks_failed` | `readiness.parse_test_gate`, `last_check_outcome` over the root's cards |
| `merge_check` | Merge check | `.dark-army/merge-check.sh` passes the same gate (trust is asked at MERGE, not here: it needs an assistant) | the same two checks |
| `knowledge` | Knowledge notes | at least one note for the root | `BoardStore.knowledge_count` |
| `pack` | Agent pack | the ledger row's `last_result` starts `ok`; `n/a` on Dark Army's own checkout | `pack_ledger.entry` |

A failed git read is `unknown`, never `pass`. `compose` writes every sentence
a client draws: the `line` (`READY 5 of 7 · missing: merge check, knowledge
notes`), each item's `detail` and its one-line `fix` (at most 140 characters).
Both clients draw them verbatim and re-derive nothing; a client draws an item
by its `label`, never by a switch on `key`.

## A remote is optional, and one click away

A project with no `origin` passes the remote item. When the person wants
one, **Settings ▸ Projects ▸ the project ▸ Make a private GitHub
repository**, the **Also make a private GitHub repository** box in the
Enrol chooser (remembered), or Mission Control's `dark_army_create_project`
with `github: true` runs `github_remote.create_private` on the executor:
the Mac's signed-in `gh` makes a **private** repository named after the
folder under the person's own account and adds it as `origin`
(`gh repo create <name> --private --source <root> --remote origin`).
**Nothing is pushed.** It refuses a folder that is not enrolled, one that
already has an `origin`, and a Mac without a signed-in `gh`; its words carry
no address. The API action is `github_remote_project` (loopback, behind
`_authorised`), and `enroll_project` takes `github: true`; a success marks
the root's readiness stale.

## The warn rule, and why it never gates

`warn` is true when any of `start`, `tests` or `merge_check` is not passing; the
card's line is then amber (and says "missing" in words). The other four
lower the score only.

**Pressing START is never refused for a low score.** START on a goal is
already the person's one deliberate gesture (`dispatch.py`). Every check is a
heuristic from file presence and can be wrong both ways: a project that
builds from a fresh clone needs no setup script, and a test command may live
somewhere other than `docs/context.md`. What would damage a project is
already a hard gate elsewhere: autopilot never merges, a MERGE runs the check
when one exists, a charter that cannot be read fails closed. A heuristic
promoted to a refusal would be a second, weaker gate the person must argue
with. `dispatch.py` does not mention readiness; a test pins that.

## Measuring, caching and refreshing

- **Only `_flush_readiness` measures**, on the default executor, one root at
  a time, at most one in flight. The goal card's decoration
  (`_decorate_goal`, per frame) and `enrollment_snapshot()` read the cache and
  compute nothing.
- The cache is memory only (`_readiness_by_root`: root to `{summary, stale}`),
  **replaced, never mutated**, because `_mark_readiness_stale` is called from
  `api_server`'s executor hop while the flush writes on the loop. Nothing is
  persisted, so there is no forward-compatibility question.
- `_consider_readiness` (reconcile, after `_decide_goal_starts`) names at most
  one root: goal-card roots first, then every enrolled root, whose entry is
  missing, stale or older than `TTL_SECONDS` (600). A change in the mtime of
  `enrollment.json` or `agent-pack.json` marks every entry stale (enrolment
  and pack sync); opening a goal card (`ApiServer._card_collect` with the
  timeline, the two on-open readers only) marks its root stale.
- The board is republished only when the summary changed, `checked_at` aside.

## No execution, no address

Measuring runs **nothing from the project**: no setup script, no merge check,
no test command. It looks at which files exist and at results already
recorded; every argv is git's, built by the pure modules. The remote's
address can carry a credential, so only the bool "origin exists" leaves
`_measure_readiness`; it is on no snapshot.

## Where it shows

- A goal card in Prep or Backlog carries `readiness` (absent in In progress
  and Done, and on every other card): the Mac tile draws the line under the
  goal line; the Mac card window draws the seven rows under its header
  (`BoardCardSheet.readinessBlock`, not a `CardSections` section); the
  phone draws the line on the board row and the rows above its START bar.
- `enrollment.readiness` (`{available, roots: [...]}`, filtered to enrolled
  roots, rides the phone's sealed picture too) feeds Settings, then
  Projects, then the project, then Readiness. A root with no entry reads
  "Not measured yet".
- An older daemon sends none of these; every client decodes with defaults.
