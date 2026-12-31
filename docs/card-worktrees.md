# Card worktrees — every started card works on its own branch in its own folder

The long-form contract behind *A started card works in its own worktree*
(`docs/context-board.md`, under `dispatch.py`). Plan:
`plans/2026-09-28-card-worktree-isolation.md`.

## What happens at Start

On a project that is a git checkout (`<root>/.git` exists — a folder, or a
file when the project is itself a linked worktree) with isolation on, Start
(and START HERE, the drop into In progress, batch start, START PROJECT and
the queue's drain) no longer opens the terminal in the project folder. It
opens it in the card's own worktree:

| What | Name | Decided by |
|---|---|---|
| branch | `card/<id8>-<slug>` — the first eight `[a-z0-9]` of the card id, then the title as lowercase `[a-z0-9]` runs joined by `-`, clamped to 40, `work` when empty | `worktrees.branch_name` |
| folder | `<root>/.worktrees/card-<id8>/` | `worktrees.worktree_dir` |
| setup log | `<root>/.worktrees/card-<id8>.setup.log` | `worktrees.setup_log_path` |

A batch works on its **head** card's branch in its head card's folder; each
member is given the same pair as the session is bound to it
(`_advance_batch_locked`).

Refine (planning), Lead Agents, consults and ad-hoc terminals stay in the
main checkout.

**Property 4 stays literal.** `dispatch.guard` still tests the card's `root`
against `_known_project_roots()`; the worktree is *derived* from the root at
the moment of spawn and never becomes a root. The session that appears in it
still binds: its `project` label comes from the enrolled root that contains
the cwd (`enrollment.enrolled_label`), and `_candidate_matches` accepts a cwd
under `root + os.sep`. The hook handler's key walk has no `.git` boundary, so
a session in a worktree finds `<root>/.dark-army/key`; `NOTIFY_SCRIPT` is
unchanged.

## Prepare, then dispatch

The folder is usually ready in well under a second (measured over 180
Starts: the `add` 0.23 s on average, the whole preparation 0.45 s, 2.4 s at
worst), the fetch is bounded at 20 s, and only the setup script runs long —
up to 15 minutes. The panel's board POST times out in five seconds all the
same. So `_dispatch_card_locked`, after every gate has passed and the
executable is resolved:

1. **Reuses** the worktree recorded on the head card when it is still under
   `.worktrees/`, a directory, and named by `git worktree list --porcelain` —
   a reset or a second Start keeps the folder and the branch. A reused
   folder with a live session in it or below it (the agents snapshot,
   `_session_ids_inside`, or Dark Army's own helper receipt in its bind
   window: `_folder_occupant`) is refused with
   `dispatch.FOLDER_OCCUPIED_REFUSAL`, read before anything touches the
   folder, so one agent works there at a time. The refusal is **hard**, never
   transient: a queued or goal start is dequeued and carries the words as
   `dispatch_error`, because a stray terminal can sit idle there for good and
   a held queue would park the card silently behind it. **One session does
   not count: a running goal's pilot at rest** (`_goal_pilot_at_rest`: idle,
   not parked, no permission prompt or question, no helper or background
   command of its own out), which plans and never builds; every session
   beside it is still asked. The merge gate counts a resting pilot too (it
   passes only a standing chat at rest, *Who holds a merge*), and the
   folder's release counts everybody. When the
   reused folder holds earlier work — commits the trunk lacks, or anything
   `git status` lists — the Start prompt ends with `dispatch.resume_block`,
   telling the session to read that work and continue it, never redo or
   discard it (`_resume_note`; a fresh folder adds nothing). A Start on a
   card whose run `ended` does the same: the dispatch write clears the stale
   `session_id` and `session_ended_at` with the `dispatching` link, and the
   resume note adds `dispatch.RESUME_ENDED_LINE`, asking the new run to
   check the unverified work against the plan first.
2. Otherwise, if the head is already being prepared, refuses in
   `dispatch.WORKTREE_PREPARING_REFUSAL`'s words. That constant is
   **transient**: a queued replay holds rather than being dequeued.
3. Otherwise starts `_prepare_worktree_then_dispatch` and answers the press
   at once with `worktrees.PREPARING_NOTE`. **Nothing is written to the
   card**: a preparing card is not `dispatching`, because `CardSections` is
   byte-pinned to the phone and knows four link states.

While a card is preparing, `_launch_inflight` lists it as a pseudo-entry
keyed on its own id, so another card of the same project waits in
`PROJECT_BUSY_REFUSAL`'s transient words (and queues). The card itself draws
`worktree_note = PREPARING_NOTE`. `_worktree_preparing` is replaced, never
mutated, on the loop; the task's `finally` always pops it — that is the only
sweep, and `SETUP_TIMEOUT_SECONDS` (900 s) is the only bound, because the
120 s bind window has not started yet.

**The steps.** A Start's own preparation has the steps
`worktrees.PREPARE_STEPS` — `create` (the fetch and the add), `copy` (the
exclude line, the pack copies, the trust copies) and `setup` (the person's
script; a project with none has only the first two, `prepare_steps`). The
`copy` step is the named slot for `plans/2026-12-05-clone-copy-heavy-folders.md`:
its heavy-folder copy runs inside `copy` and adds no step. The preparing entry
carries `phase`, `steps` and `resume`; `_note_prepare_phase` replaces it on
the loop when a step begins and publishes the board — the executor only hands
the step over with `call_soon_threadsafe` (`_finish_worktree`'s `report`
keyword), and a report carrying another preparation's token changes nothing.
A merge's preparation reports no steps. The card draws **`worktree_prepare`**
(`_worktree_prepare_view`, `worktrees.prepare_view`): `{state, step, steps,
label, line}` and, once failed, `retry` and `own_terminal` — derived, no ticking
value. A running `setup` step (`worktrees.PREPARE_CLOCK_STEPS`) adds the fixed
`step_started_at` (epoch seconds, stamped once by `_note_prepare_phase`); the
clients age it through `PrepareClock` (`test_prepare_clock.py`), clamp a slow
clock to zero and draw `line` alone without it. `line` is
drawn verbatim by the panel's card and card window and the phone's card screen
and tile, and Retry shown on the daemon's `retry` bit alone. It is a separate
key, never a link state: a preparing card is still not `dispatching`.

**A failed step is remembered** in `_worktree_prepare_failed` (card id →
step, steps, `retry`, `own_terminal`): memory only, replaced never mutated,
shown only while the card's `dispatch_error` stands in Backlog or Prep, so
clearing the reason takes the stopped-at line and the button with it. A
batch's failure keeps its step but `retry` is false — the group's own Start
resumes. It is dropped when a new attempt starts, on success, at a new run
(`_forget_worktree_state`) and when the card is deleted; a restart loses it,
after which a press resumes from the folder on disk as before.

**Resume.** A press, **Retry** included, after a failure passes the failed
step to the new attempt, and only while the card still carries the reason. A
failure at `setup` skips the `copy` step: the folder and the copied files stay
as they are and only the script runs again. A refusal by the setup gate,
which runs before any of the attempt's own steps, is drawn under `setup` but
resumes where that attempt began (`resume` beside `step` in the memory), so a
copy step that never finished is never skipped. It is honoured only when the
folder is still registered and a directory; otherwise the preparation starts
from `create`. Every gate runs regardless, the setup gate included. **Retry is
`board_dispatch`** — no new verb, no new action: `dispatch_card` takes
`_dispatch_lock`, checks the dispatch preference and runs every gate, the plan
gate's confirmation and the queue rules, so a refused or queued Retry is a
refused or queued Start.

The task, on the loop:

- `git remote get-url origin`; where there is a remote, `git fetch --quiet
  origin` bounded by `FETCH_TIMEOUT_SECONDS` (20 s). A failed fetch is one log
  line, never a refusal.
- Before anything is made: `<root>/.worktrees` must not be a symbolic link
  (`WORKTREES_SYMLINK_REFUSAL`), and the setup script, if there is one, must
  pass its gate (below).
- The base is **the trunk**, the one reading a merge and Deploy use too
  (`_merge_trunk_sync`): `origin/HEAD`'s branch when there is a local copy (a
  name `origin` no longer has names nothing); else `main`; else, where
  `origin` names none, the one local branch that is not Dark Army's
  (`card/`, `review-batch/`, `factory/`), whatever its name, and only while
  the checkout's `HEAD` holds nothing it lacks. `master` has no rule of its
  own: beside any second branch nothing is merged, so a card never brings
  another branch's work along. With `origin/HEAD` the base is
  `origin/<branch>` unless the local trunk already contains it, so unpushed
  work is on the base. **Start is never refused for the trunk**: where it is
  not clear the base is local `main`, else `HEAD`; a refusal says which case
  it is (`_trunk_why_sync`). Where `origin/HEAD` names a branch with no local
  copy and `main` exists, Deploy, the branch rows, fast track and the
  Delivery Agent keep using `main`; only Review & merge refuses
  (`_landing_trunk`), the card having been cut from `origin`'s branch.
- A folder git still has registered but that is gone from disk (removed by
  hand) counts as absent: `git worktree prune` runs first, then the add —
  a registered path is reused only when it is also a directory.
- `git worktree add --no-track -b <branch> <folder> <base>` (the card's
  branch never follows `origin/main`), or `git worktree add <folder>
  <branch>` when the branch already exists, bounded by
  `WORKTREE_ADD_TIMEOUT_SECONDS` (60 s). A refusal writes
  `ADD_FAILED_REFUSAL` on the card's `dispatch_error` and stops — or
  `NO_COMMIT_REFUSAL` when `git rev-parse HEAD`, asked only after the
  refusal, finds no commit at all (an unborn `HEAD` has nothing to branch
  from; `test_dispatch_worktree.py`).
- On the executor: `/.worktrees/` appended once to the repository's own
  `info/exclude` (`git rev-parse --git-path info/exclude`, correct when
  `.git` is a file); the trust copies (below); the copy-on-write copies
  (below); the setup script (below). The copy list's own gate
  (`_copy_list_refusal`) is taken beside the setup script's, before any
  folder is made.
- `record_worktree(head, folder, branch)`, pop the preparing entry, and
  **re-enter the verb the person pressed** — `dispatch_card` with the press's
  own `allow_unplanned`, `queued_replay` and `own_terminal`, or `start_cards`
  with the batch — so every gate runs again at that instant
  (`_auto_start_after_refine`'s precedent). A refusal there lands on the
  card's `dispatch_error` unless the card was queued.
- **A failed preparation dequeues a queued card** in the same write as its
  words (`_fail_prepare`, `_queue_hard_refusal`'s rule), so the drain never
  re-prepares it and re-runs the setup script on every pass.
- **A card deleted while its folder was prepared**: `record_worktree` finds
  no card, so the fresh folder is removed (never `--force`) and its trust
  copies taken back.

At the spawn, `dispatch.spawn_local` / `spawn_terminal_app` receive `cwd=<worktree>`
(`cwd` is passed only when it differs from the root, so a start in the main
checkout is byte-identical to before). Both
spawners start the agent in that cwd, and a cwd that does not exist is a
refusal — **never a quiet start in the main checkout**, which would switch
isolation off without anybody choosing it.

The work-record baseline is taken in the worktree, so `card_runs.root` and
the baseline are the worktree's and the record says what changed on the
card's own branch; `_consider_work_record` reads `worktree_path` before
`root`.

## A card started again

A run that stopped halfway leaves work in its folder. `gate.sh snapshot
--plan <plan>` (`.claude/skills/buildidea/inherited.py`) counts it as the
card's, so the checks, the reviews and the commit see it.

- **A card's own folder** (directly under `.worktrees/`, on a `card/` branch,
  not a batch): everything past the trunk is the card's, committed or not. The
  baseline is the merge-base with `origin/HEAD` or local `main`, whichever has
  fewer commits up to `HEAD`, with empty patches. A card sent back with words
  is reviewed again with its first pass, unless that was already merged.
- **A shared folder** (the main checkout, or a batch, which says so with
  `--shared`): the run notes the files it changed, with fingerprints, in
  `<plan>.run.json` beside the plan, at each dispatch and gate. A file is the
  card's only if that record names it, its bytes match and `HEAD` holds what it
  held then. Anything else named by the record or the plan and dirty is said as
  `UNSURE:`, stays outside the delta and is never staged. With no record the
  snapshot is the ordinary one. `baseline --remove` only prunes: it drops
  files no longer dirty and deletes the record with the last one, never adding
  a file or taking a new fingerprint. An already-empty record stays: it is
  the proof that a run happened.

A second snapshot in one run changes nothing. What was inherited is listed in
`pre-ship-inherited.txt`; tests-first answers `inherited` for it, since no test
can be shown to have failed before product files that were already there.
Two people's edits inside one file are not told apart.

## The copy-on-write copies

A card's folder is made from the base commit, so the project's installed
packages and build caches (`node_modules`, a `.venv`, a build folder) are not
in it, and every Start pays for a fresh install in the person's setup script.
**A short list the person writes** names the folders and files a new card
folder receives as instant copies from the main checkout, through APFS
copy-on-write (`clonefile(2)`, `daemon_board.clone_path`): the copy appears in
seconds and takes no disk until a block changes. **There is no default list**:
without the file nothing is copied, and Dark Army never creates it.

- **The file.** `<root>/.dark-army/worktree-copy.txt` (`worktrees.COPY_LIST`),
  beside the setup script. One entry per line, relative to the project folder
  (one leading `/` means the same); `#` comments and blank lines are ignored,
  a trailing `/` is allowed. `*`, `?` and `[…]` match inside one path component
  (`packages/*/node_modules`). `**`, a `.` or `..` component, an absolute path
  after the leading slash and any control character refuse **that line**; it
  is reported in the copy report and the rest still runs. At most
  `MAX_COPY_LIST_BYTES` (16,000) are read — a longer list is skipped whole —
  and at most `MAX_COPY_ENTRIES` (64) entries are copied for one card, the
  rest reported.
- **The gate, and why trust does not apply.** The list is judged exactly like
  the setup script's file — `_setup_script_file_check` and
  `_setup_script_git_refusal` with the list's own `rel` — at the Start before
  any folder is made (`_copy_list_refusal`, in `_prepare_worktree` right after
  the setup gate) and again inside `_clone_listed_copies`, immediately
  before the copies: a regular file the person owns, writable by nobody else,
  in a real `.dark-army` folder that is not a repository, and **untracked by
  git** (the by-inode index check included). An unsafe list **refuses the
  Start** in words of its own (`COPY_LIST_UNSAFE_REFUSAL`,
  `COPY_LIST_TOO_MANY_HIDDEN_REFUSAL`), never silently skipped. The trust rung
  does **not** apply: the list runs nothing; the setup script, which runs
  code, keeps its own trust rule.
- **A disk that cannot clone skips the step.** When the project, its
  `.dark-army` folder or the card's folder is not on APFS
  (`setup_volume_type`), nothing is read and nothing is copied, the card
  starts, and the report says so — no refusal, because on such a disk the list
  is never read. A failed clone is **never** answered by an ordinary copy:
  the item is reported `skipped: <errno name>` and a partial result is removed
  (a setup script that tests for the folder would otherwise skip its install).
- **The copies** (`_clone_listed_copies`, executor, from `_finish_worktree`
  inside the `copy` step: exclude line → pack copies → trust copies →
  **copies** → setup script). Per entry: no reserved name (`.git`,
  `.worktrees`, `.dark-army`, `.bob-companion`, `.claude`, folded so a
  lookalike spelling is caught) at any depth of the listed path and not the crew's output
  (`worktrees.CREW_OUTPUT`, which is carried home at release); a plain file
  or folder, never a link (`CLONE_NOFOLLOW` would clone a link as a link, so
  the `lstat` comes first), whose realpath is exactly where the list said
  inside the project; **untracked**; and **ignored by git in both** the main
  checkout and the new folder — a directory is asked about with its trailing
  slash, since git answers "not ignored" for an absent `node_modules` against a
  `node_modules/` pattern. Ignored in both because an untracked clone would
  block the no-`--force` release and ride `git add -A` into the card's branch,
  and the folder is made at the base commit, whose `.gitignore` may differ from
  the main checkout's working copy. Missing parent folders are made one
  component at a time and the parent's realpath checked. An item already in
  the folder is "already there", so a re-press after a failed setup script, or
  a merge that remakes the folder, copies nothing twice. Links *inside* a
  cloned folder are cloned as they are, and listing a whole folder clones
  everything inside it as it is, nested `.git` or `.dark-army` folders
  included: the entry checks see only the listed path. A re-run that finds
  every item already there leaves the first report untouched and logs no
  second diary line.
- **The report.** `<root>/.worktrees/card-<id8>.copy.log`
  (`worktrees.copy_log_path`), beside the setup log, `O_NOFOLLOW` at 0600: one
  line per item, `copied <path>` or `skipped <path>: <why>`. No list, no
  report. The step also writes the diary line `card_seeded`, measured as
  `card_folder_seeded` (`docs/analytics.md`).
- **Release.** The clones go with the folder at Done like any ignored file;
  the release rules are unchanged (*Release at Done*).
- **`.venv` is not relocatable.** A virtual environment's console scripts
  carry `#!<root>/.venv/bin/python` shebangs and an editable install's `.pth`
  names the main checkout's source, so a cloned `.venv` runs the main folder's
  code, and a `pip install` through its scripts writes into main's
  environment. List it only if the setup script calls it as
  `.venv/bin/python -m …` and re-runs an editable install with
  `.venv/bin/python -m pip install -e .`, which rewrites the card's own `.pth`.
- **What an agent-written list could do.** An agent runs as the person, so the
  ownership rule does not stop it; the deny row `Edit(**/.dark-army/worktree-copy.txt)`
  in the pack's `.claude/settings.json` stops Claude Code only. The worst such a
  list achieves is a clone of files the main checkout already holds and git
  ignores, inside the same project, never under a reserved name — files the
  agent could already read by absolute path. That is the accepted residual.

## What a card run borrows from the main checkout

A card folder is cut without `host/.venv` (`.venv` is not relocatable, and
there is no default copy list) and without `.gitnexus/` (git-ignored, written
by `gitnexus analyze`). `gate.sh` lends both from the main checkout, found as
the parent of `git rev-parse --path-format=absolute --git-common-dir`.
The code graph is lent read-only with nothing placed in the folder; the venv
is lent two ways, a git-ignored link made at the run's opening snapshot and,
where no link could be made, the argv rewrite below.

- **The link.** `gate.sh snapshot` links the main checkout's `host/.venv`
  into a card folder that has none, so a plain `cd host && .venv/bin/pytest`
  works there too; its guards are under *A card folder's test environment*
  below. With the link in place `gate.sh venv` still reports the venv as
  borrowed. Never `pip install` through it: that writes into the main checkout's environment (the *`.venv` is not relocatable* bullet above). For a card that needs its own packages, run `python3 -m venv .venv` inside the card folder.

- **The venv.** With no `host/.venv/bin/pytest` of its own, `gate.sh run`
  rewrites every argv word beginning `.venv/bin/` (never inside an `sh -c`
  string) to the main checkout's folder, logs the command as given (so
  `gate.sh reuse` still matches the canonical text) plus a `venv:` line, and
  the fingerprint reads the borrowed folder. `gate.sh venv` prints the folder
  alone on stdout and says on stderr when it is borrowed; exit 2 means neither exists. The venv has no
  editable install, so the tests import the card's own `host/` code.
- **Why not a copy.** A copied venv runs main's interpreter and `pip`
  writes into main's environment. A link is safe only because the tracked
  `.gitignore` line is `host/.venv`, without a trailing slash: `host/.venv/`
  matches only a directory, so a link would show as untracked, block the
  no-`--force` release at Done and ride `git add -A` onto the card branch. A
  card branch cut before that line has the old rule, and the snapshot refuses
  to link there.
- **Never `pip install` through it.** A change to `host/requirements*.txt`
  cannot be tested on the borrowed venv; `gate.sh venv` warns on stderr when the files
  differ, and the run reports the gap.
- **The code graph.** `gate.sh gitnexus <command> …` runs main's
  `.gitnexus/run.cjs` with `--repo <main checkout>` (the registry has no entry
  for the card's path, so `--repo .` fails there). `analyze`, `clean` and `wiki`
  are refused: they would rewrite main's index from the card's tree. The index
  is main's at its last analyze, so a symbol only on the card's branch is
  `UNKNOWN`; `detect-changes` reads the card's own diff.
  The route is one block shared byte for byte with the pack's `gate.sh`
  (`test_agent_pack_gate.py` pins it), dispatched before the `SCRATCH` guard, so
  a review helper needs no build setup. From a card folder it is an allowlist:
  `query`, `context`, `impact`, `trace`, `detect-changes`, `check` and `status`
  get `--repo <main>`; `list`, `doctor` and the help and version flags pass
  through with none, because `list` rejects `--repo`; everything else
  (`analyze`, `clean`, `wiki`, `cypher`, …) is refused, so a later GitNexus
  write command stays refused until named. `/review` in a card folder (Review
  & merge, Run review) calls it, falls back to a by-hand line where the helper
  is missing, never refreshes the map and never asks the person about it.

## The setup script

`<root>/.dark-army/worktree-setup.sh` (`.dark-army/` is 0700). **Every
enrolled project gets Dark Army's default** (`project_scripts.py`), written
only where no file is there — at enrolment and at every launch for every
enrolled project except Dark Army's own checkout: it installs a card
folder's packages from the lockfile (`npm ci`, `pnpm`/`yarn` frozen) when
they are missing. An edited default is the person's own and is never
overwritten; a deleted one comes back at the next launch; a default equal to
an older shipped text is brought up to date. A Start — a phone's included —
can reach it, so it runs only when **all** of these hold, checked
before any folder is made (`_setup_script_refusal`; the copy list's own gate
is `_copy_list_refusal`, see *The copy-on-write copies*):

- the project and its `.dark-army` folder are on an **APFS** disk —
  `statfs(2)`'s `f_fstypename`, read through `ctypes`
  (`daemon_board.setup_volume_type`, `worktrees.setup_volume_allows`); any
  other kind, or one that cannot be read, refuses. On Mac OS Extended
  (HFS+) a name carrying an invisible Unicode character (U+200C, U+202A,
  U+FEFF, …) is stored as the name without it, so a tracked
  `.dar\u200ck-army/worktree-setup.sh` lands in the person's own folder, and a
  leading one escapes the `'.*'` listing below: the index checks cannot
  see it, so the script does not run there at all;
- the project already carries the person's trust decision **for the
  assistant being started** — Claude Code's `hasTrustDialogAccepted`, or
  Codex's `trust_level = "trusted"` (`trust_marks.root_trusted`, the same
  reading the trust copies make); any other assistant has no record Dark
  Army can read, so it never qualifies. **One exception:** a script
  byte-identical to one of Dark Army's own default texts
  (`project_scripts.managed`) in a project that is itself enrolled
  (`_managed_script_in_enrolled`) passes this rung — enrolment is the
  person's decision, and the default runs nothing a card's agent does not
  (lockfile installs, the declared gates). Every other rule below still
  applies, and an edited script needs the trust answer again;
- the folder `<root>/.dark-army` is a real directory — `lstat`, so a link is
  refused (a repository can commit `.dark-army` as a link to a tracked
  folder) — owned by the person Dark Army runs as (`os.getuid()`), with
  no group or other write bit (`worktrees.setup_folder_safe`), and not
  itself a repository: no `.git` file or folder inside it;
- the script is a regular file by `lstat` (a symlink is refused, never
  followed), owned by that same person and with no group or other write bit
  (`worktrees.setup_script_safe`);
- `os.path.realpath(script)` is exactly `os.path.join(os.path.realpath(root),
  ".dark-army/worktree-setup.sh")` (`worktrees.setup_script_where`) — no link
  anywhere on the way;
- git says **positively** that the script is untracked or ignored:
  `git status --porcelain -z --ignored=matching --untracked-files=all --
  .dark-army/worktree-setup.sh`, through `_run_git`, must print exactly one
  of `?? .dark-army/worktree-setup.sh\0`, `!! .dark-army/worktree-setup.sh\0`
  or `!! .dark-army/\0` (`worktrees.setup_status_allows`). The last is git's
  answer when the whole folder is ignored — an enrolled project ignores
  `.dark-army/` — and it is safe only because two things hold together:
  nothing under the folder is tracked by this repository (git gives it only
  then), and `.dark-army` is not itself a repository — the file rules refuse
  any `.git` entry inside it (`os.path.lexists`), since git never looks
  inside a nested repository (a stale submodule's leftover gitlink, a clone)
  and would print the same line. Everything else is refused: empty output (a tracked script, a
  script committed under a case-variant spelling such as
  `.DARK-ARMY/Worktree-Setup.sh` on the Mac's case-insensitive disk, or a
  `.dark-army` that is a submodule — git prints nothing for all three), any
  other or additional entry, and **any call that does not succeed** — an
  error or a timeout never reads as "untracked". The gate fails closed. A
  tracked script is whatever the last pull made it;
- **and the index names no other spelling of the same file.** Spelling is
  not identity on this disk: git's `core.ignorecase` folds ASCII only, so
  `.darK-army/worktree-setup.sh` with U+212A KELVIN SIGN, committed
  upstream, lands in the person's `.dark-army/` (APFS folds it) while git's
  status still answers `!! .dark-army/` — and with `core.ignorecase` off a
  plain ASCII variant does the same. So the file is identified **by inode**:
  `git ls-files -z -- '.*'` (every index entry starting with an ASCII `.`,
  the only names that can fold to `.dark-army`), through the same bounded
  runner with its own cap (`worktrees.MAX_INDEX_DOTFILES_BYTES`, 16 MB —
  a Yarn cache alone passes the shared 256 KB one), failing closed on any
  error or timeout, and over that cap saying so in its own words
  (`SETUP_TOO_MANY_HIDDEN_REFUSAL`);
  every entry whose first path component NFKC-normalises and casefolds to
  `.dark-army`, or whose whole path folds to the script's own
  (`worktrees.index_script_candidates`), is `lstat`'d, and one whose
  `(st_dev, st_ino)` is the script's refuses (`worktrees.tracked_as_script`).

The file rules (`_setup_script_file_check`) and the whole git half — the
status answer and the inode comparison (`_setup_script_git_refusal`) — are
taken at the Start, before any folder is made, **and again immediately
before the script runs** (inside `_run_worktree_setup`, on the executor), so
a pull in the gap is judged afresh. The trust rule is taken at the Start.

Otherwise the Start is **refused in words on the card** —
`SETUP_VOLUME_REFUSAL`, `SETUP_UNTRUSTED_REFUSAL`, `SETUP_UNSAFE_REFUSAL`
or `SETUP_TOO_MANY_HIDDEN_REFUSAL` — and never silently
skipped: a worktree without the setup the person asked for is a run that
fails in confusing ways. A script that passes runs once per new worktree,
before the agent starts, as `/bin/bash <script>` with:

- cwd: the new worktree;
- environment: `work_record.git_env` (the frozen bundle's variables removed,
  git unable to prompt) plus `DARK_ARMY_ROOT`, `DARK_ARMY_WORKTREE`,
  `DARK_ARMY_CARD_ID`, `DARK_ARMY_BRANCH`;
- its own process session, so a timeout kills the whole group;
- stdout and stderr to the setup log, opened `O_NOFOLLOW` at 0600 at both
  write sites (a link planted at its name is refused), cut to its last
  `MAX_SETUP_LOG_BYTES`.

It runs **as the person**, with their permissions. A non-zero exit or the
900 s timeout writes `SETUP_FAILED_REFUSAL` (the exit code or "timed out",
and the log's path) on the card, which stays in Backlog; the worktree is
kept, not recorded, and the next press finds it in `git worktree list`,
skips the add and runs the script again.

## The trust copies

`trust_marks.py`, executor only, never inventing a decision:

- **Codex** (`~/.codex/config.toml`): only when the root's `[projects."…"]`
  table says `trust_level = "trusted"` and no table for the worktree exists,
  append `[projects."<worktree>"]` / `trust_level = "trusted" # managed by
  Dark Army`.
- **Claude Code** (`~/.claude.json`): only when the root's entry has
  `hasTrustDialogAccepted: true` and the worktree's entry lacks it, set it,
  keeping every other key.
- **Claude Code, enrolled projects**: enrolment is the person's decision that
  Dark Army may run agents in a project, so every card Start whose tool is
  `claude` also records `hasTrustDialogAccepted: true` for the folder the
  terminal opens in (its worktree, or the root without one) when that folder
  sits in an enrolled project (`trust_marks.trust_enrolled`, called from
  `_dispatch_card_locked`). Without it a project nobody ever opened Claude in
  directly stops every card on Claude's trust screen, where no hook fires,
  and the card gives up after the bind window. The project root's entry is
  written too: for a git worktree Claude Code asks about the main checkout's
  trust, so a trusted worktree under an untrusted root still stops on the
  screen. Every entry Dark Army writes this way is first listed in
  `~/.dark-army/claude-trust-grants.json` (0600), and `root_trusted` skips
  a listed key, so the setup-script gate below still reads only the
  person's own answer.
- **Claude Code, another launch account**: a session on another account
  reads `<account folder>/.claude.json`, so the same trust is written there
  too — Main's trust for enrolled projects copied before every launch on
  that account, and the card's folder and root at its Start — never listed
  as a grant and never creating the file (`docs/launch-accounts.md`,
  *Folder trust follows the account*). `unmark` does not reach that file:
  a stale entry for a removed folder is inert.

`unmark` at release removes the Codex table carrying the marker and a Claude
entry whose only key is ours. `_set_codex_title_writer`'s rules apply: a
symlink or an unparseable file is left alone, writes are atomic with the
mode kept, any `OSError` is one log line. Both paths derive from
`paths._home()`, so no test can write the person's own configs.
`~/.claude.json` is Claude Code's own file and it rewrites it whole; the
worst race is the trust screen appearing once.

## The pack copies

A card's folder is made from the base commit, so a pack update the launch
resync has written into the project's main checkout and nobody has committed
yet (new `permissions.allow` rows, a new reference, a `.gitignore` line) would
be missing there, and the agent would run under the old rules. `_sync_pack_copies`
(executor only, `daemon_board.py`) carries it in, from `_finish_worktree`
(after the exclude line, before the trust copies and the setup script) and on
every reuse of a recorded folder.

- **The gate.** Only a project with a row in the pack ledger
  (`pack_ledger.entry(root)`). Dark Army's own checkout can never have one
  (`_refuse_self`), and there a dirty `.claude/agents/*.md` or `CLAUDE.md` is
  the person's work in progress that cards edit on purpose.
- **What is compared.** `git status --porcelain -z --no-renames
  --untracked-files=all` in the main checkout over `pack_install.pack_pathspecs()`,
  decided by `worktrees.pack_copy_plan`: a regular file in main is copied, an
  absent one is deleted in the folder, a link or a non-pack path is dropped.
  The daemon spells `pack_install.is_carried_pack_path` (a pack path, minus
  `pack_render.PROJECT_FILLED_KEYS`: `docs/context.md` is a project doc the
  agents edit, and a skip-worktree copy would hide their edit from the commit
  and refuse the merge) and `pack_pathspecs`, never the destinations
  constant; the manifest still parses with `is_pack_path`. The main checkout is only ever read; every write
  (`add -N`, `update-index`) runs in the worktree on its own index.
- **How a copy is kept off the branch.** Written to a fresh temp name in the
  destination's folder (`O_EXCL | O_NOFOLLOW`) and `os.replace`d over the
  name after a `realpath` containment check, so a symbolic or hard link at
  the name is replaced, never written through (a branch that commits
  `.claude` as a link is never written through either). Then marked `git
  update-index --skip-worktree`; a new file is made `git add -N` first; a
  deletion is the unlink plus the mark. `git status` is clean and `git add
  -A` + commit leaves them out. Every pathspec goes literally
  (`--literal-pathspecs`). git aborts a whole `update-index --skip-worktree`
  over one path it cannot mark (verified), so a failed `add -N` drops only
  the new copies, and a failed mark puts every carried file back to its HEAD
  bytes and HEAD mode (new copies removed; a link at HEAD is left alone):
  nothing is left committable. The manifest is written the same way (temp
  file, mode 0600, `os.replace`); stale `.dark-army-pack-*.tmp` files a killed
  write left are swept from each destination folder on the next carry; every
  source and digest read opens `O_NOFOLLOW | O_NONBLOCK` and `fstat`s the
  handle for a regular file. The manifest and the carry are keyed by the
  **folder's** name (`card-<id8>`), so a batch's second card starting in its
  head's folder finds the head's manifest.
- **The manifest.** `<root>/.worktrees/card-<id8>.pack.json`
  (`worktrees.manifest_text`): path, kind (`tracked`, `new`, `deleted`) and
  the sha256 written, never content.
  A folder created new first unlinks any manifest of that name, so one left by
  a folder removed by hand never reads fresh HEAD bytes as edits.
- **Refresh.** A second Start rewrites each carried file whose bytes still
  match the manifest and leaves an edited one alone. A path the manifest does
  not name is first checked with one `git status` in the folder: one that
  already differs from the folder's HEAD is the previous run's own edit and is
  not carried; so is a skip-worktree path the manifest does not name (git
  status never lists those), which covers a lost manifest. The manifest is read through `is_pack_path` and never trusted
  to name a path outside the pack.
- **Only the pack's own writes?** Not enforced: `pack_digests` in the ledger
  now records every whole pack file (`docs/agent-pack.md`, *A file the project
  changed is the project's*; none for merged files such as
  `.claude/settings.json`), but the carry does not read them, so every
  uncommitted change under a pack path travels.
- **Release.** Before `git worktree remove`, `_unskip_edited_pack_copies`
  un-marks every file whose bytes no longer match the manifest, so git refuses
  and the folder is kept with `KEPT_NOTE`: nothing an agent wrote is thrown
  away. When it cannot tell (the folder holds skip-worktree entries but the
  manifest is missing or malformed, or git fails, or the un-mark fails) the
  folder is kept as well, like the crew-output keep; a folder with no marked
  entries releases as before. An untouched copy stays marked (un-marking an unchanged intent-to-add
  entry shows ` A` and blocks the remove). The manifest is deleted after a
  successful remove.
- **Failure.** One log line, never a refusal; the setup script and the spawn go
  ahead.
- **A footgun for the push leg.** `git merge main` or `rebase` inside the
  folder is refused while a carried path is marked and main's commit touches
  it. The follow-up push / pull-request leg must first run `git update-index
  --no-skip-worktree` over the manifest's paths. The reverse (main, its copy
  still dirty, merging the card branch) succeeds, because the branch never
  touched the path. An agent that edits a carried file sees `git add` stage
  nothing (git prints the sparse-checkout advice); the release keeps the folder
  so the person finds the diff.
- **Verified** on Apple Git-155 (git 2.50.1), 28 Sep 2026: skip-worktree keeps
  status clean and out of `add -A`; a per-worktree `info/exclude` is not read
  and `extensions.worktreeConfig` would override the person's global ignore
  file, so neither is used; `update-index` takes several paths after `--`.

## Release at Done

`_maybe_release_worktree` removes a card's folder only when (carried pack
copies are un-marked first when edited: *The pack copies*):

- the card is in Done (or being deleted), and
- its `link_state` is neither `live` nor `dispatching` — **never from under a
  live shell**, which is why the agent's own `dark_army_close_card`, made
  with its shell still inside, releases nothing, and
- no live session in the agents snapshot has its cwd in the folder or below
  it, and Dark Army holds no spawn receipt for the card — `link_state`
  alone misses a bind window that ran out, or a live card dragged back to
  Backlog, with its terminal still open in the folder (`_session_inside`);
  such a release waits and is tried again on a later pass, and
- no other card sharing the folder (same `worktree_path`, or the same
  `batch_id`) is still open or running, and
- its work record is not still being collected (the record reads the very
  folder).

**The remove re-checks at the moment it fires**
(`_release_still_safe`, immediately before `git worktree remove`): the card
is re-read — a deleted card must still be gone; any other must still be in
Done, still name this folder, with its link neither live nor dispatching —
and it must not be preparing, hold no spawn receipt and have no live
session inside the folder. A card dragged out of Done and started again
while the release was on its way keeps its folder.

**A git call that failed or ran out of time is no answer.** Nothing is removed
on it, and the release is tried again on a later pass, at most five times
(`_release_unsure`), then the folder is kept. That covers the crew-output
listing, the carried pack copies, the `.gitignore` look and a remove that ran
out of time; a remove git refuses is an answer and keeps the folder at once.

**It is never awaited on a hot path.** Every seam queues the card, and the
queue runs as **one detached task** with one in flight
(`_kick_worktree_releases`, `_work_record_task`'s pattern), which looks at
its queue again before it ends so a card queued meanwhile is not left for
the next push (a release it deferred waits for a later pass): the agents-push
path, a Done write, a delete and Clear Done each return without waiting on
a `git worktree remove` (up to 60 s). Five seams queue it: the reconcile's
`mark_ended` seam for a Done card (`_consider_worktree_release`, on the
executor; the task is started from `_flush_work_records`); the reconcile's once-per-process look
at any Done card still naming a folder with its link not live
(`_consider_standing_worktree` — after a restart, or with the folder removed
by hand, which simply clears the pair); a Done arrival through
`_after_board_write` whose link is already not live; `delete_card`, which
only reaches a card with no live run; and Clear Done, for every cleared card. A deleted or
cleared card with no folder recorded (its setup script failed and no second
press came) releases the folder its id names under `.worktrees/`, when that
is a directory — unless the card is still being prepared: then the prepare
task, finding the card gone, discards the folder itself (whether the
preparation succeeded or failed), never `--force`. A deleted card's
release, if deferred (a session still inside the folder), remembers the card
whole (`_worktree_orphans`) and is retried by the live-session test alone.

**A delete never reaches a live run.** A card with an assistant on it,
starting up or planning it — `link_state` or `refine_state` in
`board.LIVE_RUN_STATES` (`dispatching`, `live`), `board.has_live_run` — is
never deleted: `BoardStore.delete` answers `(False,
board.LIVE_RUN_DELETE_REFUSAL)` ("This card still has a live run — stop it
first, then delete the card.") and `clear_done` refuses the whole set with
`board.live_run_clear_refusal(n)`; both clients draw the sentence verbatim
through the refusal slot they already have (a 409, final on the phone's
receipts), so no client changed. **The check lives in the store, under
`BoardStore._lock` and before any row goes**, because `mark_live` and
`bind_session` run from the reconcile on the snapshot thread holding only
that lock: the daemon's `_dispatch_lock` covers a card going from idle to
live through the start verbs, and only the store lock covers the rest. The
refusal loses no message, run or lifecycle row, and `delete_card` forgets
nothing of the card's bookkeeping (`_dispatch_baseline`, `_spawn_shell_pids`,
`_dispatch_attempts`, …) unless the delete happened: a refused delete of a
`dispatching` card must leave the receipt its bind needs. Delete closes no
terminal any more; the person stops the run (Stop, Close terminal) or presses
Reset, then deletes. Three SQL deletions exist and each is decided: `delete`
refuses; `clear_done` refuses the whole confirmed set (skipping live cards
would break its exact count-and-membership confirmation; a Done card whose
terminal was left open, or a closed batch member whose session walks on,
holds it until the run ends); `prune_done` (no daemon caller) skips live
cards in its `SELECT` and its `DELETE`. **A card being prepared is not
live**: `_worktree_preparing` is the window before any assistant exists, and
Delete is the only way to cancel it, so it still goes through. Reset is the
escape hatch for a stale `live` link and is never refused. Pinned by
`host/tests/test_board_delete_live_run.py`.

**Clearing one project's Done.** A project is its enrolled root, never a
name: a stored card `root` belongs to `enrollment.enrolled_owner(
worktrees.checkout_root(root))`, so nested projects resolve to the inner one
and two projects with one name stay apart. `board.done_scopes` publishes per
project `{root, project, count, token, live, retired}` (`live` and `retired`:
how many of them Live draws or has retired); a card with no folder or an
unenrolled one is in no scope, only in the every-project set. The project
token is the store-wide digest with `project:<root>` first, so neither can
satisfy the other and an older daemon refuses a project request.
`BoardStore.clear_done_project(root, raw_roots, count, token)` re-reads the
rows in one `BEGIN IMMEDIATE`, refuses a moved count or token, refuses a live
run in **those rows only**, and deletes them by id. The daemon accepts only a
root that is itself enrolled, and releases bookkeeping, worktrees and
attachments for the ids the store says it deleted and no others. `root` on
`board_clear_done` is optional on the loopback and both phone doors: absent
means every project; present but blank, not a string or over 1024 characters
is a 400. Lead Agents' `delete_done` is the same verb (`docs/chief-agent.md`).
The
every-project confirmation's "shown under Live" number is `board.done_live`
(all Done ids Live draws, scoped or not; null when unread, and the sentence is
then left out). Both clients name a project by folder, or whole root, when
another shares its name. A Done column that cannot be read is refused to Lead
Agents in those words, never reported as empty.
Pinned by `host/tests/test_clear_done_project.py`.

`git worktree remove <folder>` runs **without `--force`**, ever. Git refuses a
tree with modified tracked files or untracked files (ignored ones — `.venv`,
`node_modules` — do not count), and that refusal is the design: the folder is
kept and the card draws `KEPT_NOTE.format(path)`. **The note is derived,
never remembered** (`_worktree_note`): a Done card, link not live, folder
still a directory, no live session inside it, no release queued or running,
and no other card sharing the folder still open or running
(`_worktree_shared`, the release's own sharing test, handed the whole
board — the Done archive included) — a folder kept for a working batch
sibling is not "unsaved changes".
The crew's own output is the exception to "ignored ones do not count":
`scout/`, `plans/`, `manual-check/` and `docs/research/` are git-ignored, so
git would delete a report, plan or check without refusing. Before the remove
the release asks git about those four folders (`worktrees.argv_crew_output`)
and **carries what is there into the main checkout**
(`_bring_crew_output_home`): a file missing there is copied, a
byte-identical twin is left alone, and then the side copies are deleted so
a non-forced remove no longer refuses an untracked check. A twin that
**differs** is never overwritten — the folder is kept, with the same note —
as it is when git still cannot say after the retries. A run therefore reads and edits its plan at the main checkout's
`plan_path` and never copies it into the folder's `plans/`
(`references/implement.md`, Phase 6). Setting its Status line to `implemented` at that path, once the card has closed to Done, is one of those edits: the plan is the one file outside its card folder a run writes (`references/implement.md`, Phase 7). `host/tests/test_docs_current.py`
resolves `plans/` citations against the main checkout from a linked worktree,
so the card folder and the `gate.sh classify` baseline replay agree. **DELETE (`board_worktree_remove`) resolves the
clash instead** (`resolve=True`): main's copy stays when it is newer, a newer
side copy is saved beside it as `<stem>.from-<folder><ext>`, and the folder
goes. A review, Review & merge or Fix helper that
leaves (answers or is dropped) forgets the card's folder consideration, so
the next reconcile releases the folder the helper recreated. A check file flagged from inside a card folder is copied to the
main checkout's `manual-check/` at the flag (`_manual_check_side_folder`),
and that copy is the one the card and the Checks list hold.
So it survives a restart, is absent during a new run after a reset, and
goes when the folder is removed by hand. The person removes a kept folder
by hand. On
success every card sharing the folder has its **folder** cleared
(`clear_worktree`, which keeps the branch name unless a landed merge asks for
both) and the trust copies are taken back. **The branch is not deleted here**
and the card keeps the memory of it: it is there to merge, and MERGE is the one
verb that deletes it (*Review and merge*). A folder a merge or a helper holds
(`_merge_hold`) is deferred, never removed; so is one whose card still has a
review or Review & merge helper on record (`_consult_holds`) — that record is
taken back from disk at a restart, before the helper's session is in the
agents snapshot again, so a restart never removes a folder under a running
review.

## Stale registrations

Git keeps a registration for every linked worktree under the common git
dir's `worktrees/`. A folder deleted without `git worktree remove` — a
`/buildidea` baseline tree whose scratch folder went with its session, a card
folder removed by hand — leaves the registration behind, and
`git worktree list --porcelain` marks it `prunable <reason>`.
`git worktree prune` (no `--expire`) drops exactly those and deletes no file
on disk. Measured on Apple Git 2.50.1, two edge cases:

- A **locked** entry prints `locked`, never `prunable`, and is kept even
  when its folder is gone.
- A **present** folder whose own `.git` file was deleted prints
  `prunable gitdir file points to non-existent location`, and git prunes it
  all the same. "Prune only forgets gone folders" is therefore not git's
  guarantee, so the guard is literal: `worktrees.prune_decision` over
  `parse_worktree_entries` returns `(missing, blocked)`, and a repository
  with any `blocked` entry (prunable, path still a directory) is skipped
  whole — git has no per-path prune — with one log line
  (`worktrees.PRUNE_BLOCKED_LINE`) naming the folder.

**Dark Army's sweep.** The executor half of `_reconcile_board` ends with
`_consider_worktree_prunes`: once per process per root of
`enrollment.enrolled_roots()`, a root with a `.git` (folder or a linked
worktree's file) is queued — no git call there. The release task
(`_kick_worktree_releases` → `_flush_worktree_releases`) drains the queue
after its releases, through `_prune_stale_worktrees`: `worktree list`, the
decision, then `worktree prune`, every call through `_run_git` (the 8 s
bound). A root with a card in `_worktree_preparing` waits for a later task,
so a prune never sits beside a `git worktree add`. It is silent unless
something goes wrong: a blocked root or a failed git call is one `info`
line. A registration that goes stale during a run waits for the next launch.

**The ship tooling.** `gate.sh` (the repo's and the pack's generic twin) has
`prune_stale_worktrees` with the same literal guard, called by `snapshot`,
by `baseline_prepare` before its `worktree add` and by `baseline --remove`
after the remove. `baseline --remove` names `$SCRATCH/baseline` to
`git worktree remove --force` (its own tree, patched dirty by design) only
when `git worktree list --porcelain` registers that path and the folder
exists; a registration whose folder is gone goes through the prune. It also
removes `$SCRATCH/clean-head` (the tree `classify` cuts unpatched, at `HEAD`
or the run's baseline commit),
under the same guard.
`close-out.sh` runs it whenever `SCRATCH` is set, not only while the folder
exists. Neither half ever removes a folder, and the daemon's "no `--force`,
anywhere" rule in `worktrees.py` is untouched.

**A card folder's test environment (Dark Army's own checkout).** A fresh card
folder has no `host/.venv` (git ignores it) while every gate calls
`host/.venv/bin/pytest`, so the repo's `gate.sh snapshot` links the main
checkout's environment there (`link_card_venv`). It acts only in a folder
directly under the main checkout's `.worktrees/` with a real `host/`, only
when nothing exists at `host/.venv` (a folder or a link, working or broken, is
left exactly as it was; a broken link says so), only when the main checkout
has `host/.venv/bin/pytest`, and never when the main environment holds an
editable install, a `.pth`, an `__editable__*` or `*.egg-link` file or a
`direct_url.json` naming the main checkout, which would make the card's tests
run main's code; an unreadable file counts as a refusal. It also refuses unless
`git check-ignore` already ignores the absent path, and removes the one link it
just made if `git status` shows it. The ignore line is `host/.venv` with no
trailing slash: a slash matches directories only, and git judges a link as a
file. The link is a link, not a clone, so the "`.venv` is not relocatable"
bullet does not apply; pytest imports the card folder's own `host/` because
the environment has no editable install. A `pip install` through it writes
into the main checkout's environment, shared by every card. `git worktree
remove` and the release at Done do not follow the link, but `rm -rf
host/.venv/` with a trailing slash does and empties the main environment. The
daemon and the pack's generic `gate.sh` do not do this.

## The switch

On by default for every git project. `board_isolation_by_root` in
`preferences.json` stores only the projects that switched it **off**
(`{canonical root: false}`); switching it on removes the row. The panel's
*Separate folders* switch in the line above the board (drawn while the
project picker names one git project) sends `set_board_isolation_root
{root, enabled}` on the stdin channel → `_set_board_isolation_root` (store,
save, `set_board_isolation_override`, republish); the app's startup feed
calls `set_board_isolation_overrides`. The daemon's map is replaced, never
mutated (`board_parallel_overrides`' rule). Each card publishes `isolation`
(`"on"` / `"off"`, `""` for a non-git project), the board publishes
`isolation_overrides`. A non-git project starts exactly as before.

## The store

Schema v30 adds `worktree_path` and `worktree_branch` (`TEXT NOT NULL DEFAULT
''`, CREATE path and `_ADDED_COLUMNS`), written by `record_worktree` and
emptied by `clear_worktree` alone (`SINGLE_WRITER`). Neither is in
`_WRITABLE`, `ApiServer._BOARD_FIELDS` or `REVISED_COLUMNS`: daemon
bookkeeping, `batch_id`'s ring, and a surface that could write the path could
aim the release at a folder Dark Army never made. The release also refuses a
path not under `<root>/.worktrees/` (`worktrees.inside`). `clear_worktree`
empties the folder only; the branch name stays on the card until a landed
merge calls it with `branch=True`, and `record_worktree` accepts an empty path
with a branch (a finished card whose folder is gone, or whose branch the
backfill found by name).

Schema v31 adds four more `TEXT NOT NULL DEFAULT ''` columns, the same ring:
`merge_state` and `merge_note` (written by `record_merge` alone, `merges.STATES`,
emptied by leaving Done through `update()`'s documented bypass) and
`review_verdict` and `review_tip` (written by `record_review_verdict` alone,
`merges.VERDICTS` and the full hash of the branch version judged; they survive
leaving Done and age by `review_tip`). None is in `_WRITABLE`,
`ApiServer._BOARD_FIELDS` or `REVISED_COLUMNS`.

Schema v37 adds `review_rubric` (`TEXT NOT NULL DEFAULT ''`), the same ring:
the review's pull-request rubric as a JSON object (`merges.rubric_json`)
naming the tip it was written for, written by `record_review_verdict` alone
in the verdict's own UPDATE (a non-object or one over
`merges.MAX_RUBRIC_JSON_CHARS` is refused; an empty verdict empties it). It
follows the review pair: it survives leaving Done and is read only through
`merges.load_rubric`, which wants its own tip to equal `review_tip`. A STOP on
the test limits alone adds `limits`, what it named
(`docs/test-budget.md`, *Raising a limit*), which `load_rubric` ignores.

The `add` and `record` steps of a Start's preparation are journalled
(`docs/action-journal.md`). A restart in the middle of either writes
`RESTART_DURING_PREPARE_NOTE` on the card, dequeues a queued press, records
the folder when it exists and leaves it for the next Start to reuse; recovery
runs no git command and does not start the card.

A card's `root` is never a card folder: `worktrees.checkout_root`,
`_repair_worktree_roots`.

## The git argv

`work_record.py` names the `git` executable, and `worktrees.py`, `merges.py`,
`project_git.py`, `deploys.py`, `branch_merges.py` and `feature_flags.py`
build their argv on its `_git` head (`--no-optional-locks`,
`core.quotePath=false`, `-C <root>`). Five runners spawn the result:
`BobDaemon._git_blocking` (behind `_run_git`, bounded, `git_env()`, or the
caller's `env`: `merges.merge_env` for the merge and the fast-forward),
`daemon_flags._flags_git`, `enrollment._run_git`,
`daemon_issues._short_commit` and `github_remote._run` (whose two reads
build inline on `_git_read`). `_run_git` takes a wider `timeout` for the add,
the fetch and the merge.

**Two heads.** A **read** builds on `work_record._git_read(root)`, which is
`_git(root)` plus `READ_HARDENING`: `-c core.fsmonitor=false` (git runs the
watcher program on `status`, `ls-files` and a worktree `diff`),
`-c log.showSignature=false` (`log` would run `gpg.program`),
`-c core.hooksPath=/dev/null` (belt and braces: no read fires a hook today)
and `--no-pager`. Every `diff` argv also carries `DIFF_HARDENING`
(`--no-ext-diff --no-textconv`) right after `diff`, because
`diff.external`, `diff.<driver>.command` and `diff.<driver>.textconv` run a
program on a patch diff (never on `--numstat`). A **write** the person pressed
(merge, checkout, fast-forward, `stash create`, `update-ref`, branch delete,
`worktree add`/`prune`/`remove`, `fetch`, the pack copies' index edits,
enrolment's `init`, `add`, `commit`) keeps `_git` and so the project's own
config and hooks. `tests/test_git_read_hardening.py` pins both lists and fails
on a read built on `_git`.

**Argv, not env.** The hardening travels with the builders through all five
runners; `_short_commit` passed no env at all. `git_env()` is also the base of
`merge_env` and `setup_env`, so a `GIT_CONFIG_*` there would reach the
person's merge and setup script. `cpu_watch.spawn_label` reads the first
`SPAWN_LABEL_ARGS` (24) argv items so the ledger still names the sub-command.

**Known limits.** Clean/process filter drivers (on `status`/`diff`) and custom
merge drivers (on `merge-tree`) can be switched off only per driver name, which
needs an extra `git config --get-regexp` per read and makes `status` read every
LFS file as modified. Not done. Both need a local config edit by someone who
can already edit `.git/hooks`. Dark Army's own checkout (`version.py`,
`build_check.py`) and `gh` are outside it.

## The excludes

`.gitignore` carries `.worktrees/` in this repository; every other project
gets `/.worktrees/` in its `info/exclude` at the first preparation and in the
agent pack's starter `.gitignore` (`agent_pack/gitignore.txt`, offered once).
`ruff.toml` excludes `.worktrees`; `.vscode/settings.json` excludes it from
the watcher and from search. The repository-walking tests read `git
ls-files` or named subtrees, so none reaches a root-level `.worktrees/`.
GitNexus needs no exclude of its own: `analyze --index-only` run with a
throwaway `.worktrees/x/` file (28 Sep 2026) indexed no symbol from it — the
analyzer honours `.gitignore`.

## What a downgrade sees

An older build reads past the six columns (`SELECT *` into a dict) and never
removes a worktree or lands a branch: the folders and branches stay until the
newer build returns. A card finished on the newer build keeps its branch name in
`worktree_branch`, which the older build ignores; an older build's verdict
UPDATE leaves `review_rubric` behind, and the rubric's own `tip` no longer
matching `review_tip` is what keeps a newer build from showing, gating on or
stamping it; a phone paired with an older
Mac sees none of the merge controls (no marker, no keys). `preferences.json` gains one dict key an older build ignores.

## Committing on the card branch, and what is not yet done

- **The crew commits on the card branch** (the person's decision of 28 Sep
  2026, made project-wide): a `/buildidea` session whose `HEAD` is a `card/` or
  `batch/` branch inside `.worktrees/` commits its work there at Phase 7,
  before `close-out.sh` — never a push, merge, tag, install or release (the
  ship references, Dark Army's and the pack's; `CLAUDE.md`'s invariant).
  Since 6 Dec 2026 the commit follows a successful close to Done, a manual
  check left or not, and a run on `main` commits too — staging by path only
  its own delta, never `-A`. Both `settings.json` files allow `git add` and
  `git commit` for it. A folder with anything left uncommitted is still
  kept at release (`KEPT_NOTE`).
- **What is not yet done**: pushing the branch and opening a pull request
  is a later card (*Review and merge*, last paragraph), a warning when two
  in-flight cards plan to change one file, and the phone's copy of the
  isolation switch. Landing the branch locally is *Review and merge* below.

## Review and merge

A small change may instead land as a fast track, with no Review & merge press:
`docs/fast-track.md`.

`plans/2026-10-03-review-and-merge-done-card.md` (it supersedes the 28 Sep
plan, which wanted a rebase, a new crew member and no phone). A Done card that
remembers its branch (`merges.py` is the pure half; `daemon_board.py` performs
it) offers three presses on the Mac's tile, the Mac's card window and the
phone's card screen: **Changes** (a read, below), **Run review** and **MERGE**,
plus **Fix** where a merge stopped. **MERGE is the person's own verb, not an
agent run**: the press is a deliberate, armed-then-confirmed gesture, so none
of the rules about agents committing apply to it. Nothing here ever pushes, and
the main line moves by no route but a confirmed MERGE.

**The gate** (`_merge_gate_sync`, executor), in this order, taken at the press
and again by each verb that acts, at the moment it fires: the board is open; the
card exists; its column is Done; it records a branch; `merge_state` is not
`merged`; the hand-check is **settled** — `manual_steps` empty, and where
`manual_check_path` names a file `_manual_check_place` admits, its `Status` is
not `failed` (recording an outcome clears the steps on Passed *and* Failed, so
the outcome is only in the file; a file the place rule no longer admits counts
as settled, and the person can Reopen); the root is enrolled and a git
checkout; and, for the busy rungs (left out of the Changes page's
`merge_offered`), the link is not live or dispatching, no spawn receipt, not
preparing, no review consult, no helper hold and nobody holding the folder
(*Who holds a merge*, below), no release under way or queued; then not merging (`MERGE_RUNNING`, and one merge per project
at a time, `PROJECT_MERGING`); then the phone's `expected_tip` echo, when
sent, must equal the branch's tip (`TIP_CHANGED`). Each refusal is one
sentence in `merges.py`.

**Remembering the branch.** A release empties the folder, not the branch name
(*Release at Done*), so a Done card keeps its branch. A card finished before
that, or after a restart, gets it back from `_consider_standing_branch` /
`_flush_branch_backfill`: once per process per card, one `argv_branch_exists`
for the branch its name implies; one that exists and is not yet part of the
trunk is recorded (no folder); one already contained reads *merged*
(`ALREADY_MERGED_NOTE`); none leaves the card as it was.

**The merge** (`merge_card`, `_merge_run`) answers at once with `MERGING_NOTE`
and works as a detached task in `_merge_tasks` (the panel's POST times out at
five seconds); `_merging` is replaced, never mutated, and the task's `finally`
pops it by token. The commit is built in the card's **own folder**, never the
main checkout: the recorded folder is reused or made again exactly as Start
makes it (`_reusable_worktree` / `_prepare_worktree`, the setup script
included), then it must be mid-nothing (`MERGE_HEAD`, `rebase-merge`,
`rebase-apply`) and clean; the trunk is the reading above, asked through
`_landing_trunk`; the folder is detached at the trunk's tip and
`git merge --no-ff -m "Merge card/<id8>: <title>"` merges the branch tip into
it under `merge_env` (so the history gets the same merge commit as
`f1b5465`; the card branch is never rewritten). A branch already part of the
trunk skips the commit and goes to the cleanup. A conflict lists the files,
aborts, puts the folder back on its branch and records `conflict`
(`CONFLICT_NOTE`).

**Carried pack files.** A folder that carried pack files holds them as skip-worktree
index entries (new files also intent-to-add; *The pack copies*), and git refuses
the detach and the merge over them: `Entry … not uptodate` (exit 128), `local
changes would be overwritten` for a tracked file the trunk has since changed
(even with identical bytes), `untracked … would be overwritten` for a new file the
trunk now tracks. So just before the detach `_merge_uncarry_sync` releases
**every** manifest row still marked `S`, one path at a time and only for paths
actually in the index (`ls-files -t`). A row git sees again — the release
un-marked an edited copy and the run then committed it — is the branch's own
file: left alone and never judged against the stale manifest bytes (anything
uncommitted in it shows in the `git status` the merge reads first). The marks are cleared, tracked and deleted rows go back to
the folder's `HEAD` bytes (`checkout HEAD --`), new copies whose bytes still
match the manifest are deleted, and the manifest goes; a path this `HEAD` tracks
is never `rm --cached` (no deletion is staged). A copy whose bytes no longer
match was edited in the folder: the press is refused
(`CARRIED_COPY_EDITED_REFUSAL`, its own words and no Fix: `git status` cannot
see the edit) before anything is touched. It then verifies no `S` entry remains. On every way
back to the branch the carry is applied again by the routine Start uses
(`_sync_pack_copies`), so the folder is as a Start would leave it; after a
landed merge the folder is already clean and the release removes it. The Fix
helper's folder is released the same way before it is spawned, since the helper
merges the main line into the branch there.

**The checks.** `<root>/.dark-army/merge-check.sh` — Dark Army's default
(`project_scripts.py`, written like the setup script's) or the person's own
— runs in the folder at the merge commit under **exactly the setup
script's rules** (*The setup script*: APFS, a trusted project, a real private
`.dark-army`, a regular untracked file the person owns that nobody else can
write) through the same `_exec_setup_script`, with
`MERGE_CHECK_TIMEOUT_SECONDS` (1800; Dark Army's own landing check has its own
limit, below) and its log at
`<root>/.worktrees/card-<id8>.merge.log`. A refused script is a refused merge in
words (`blocked`), never a silent skip; a non-zero exit or the time limit is
`checks_failed` with the exit code and the log's path; **no script merges, and
the card says no checks ran** (`MERGED_UNCHECKED_NOTE`). The default runs
every gate the project's `docs/context.md` Identity table declares (a key
ending `_gate` with a filled backticked command, first 200 lines, in order),
skips a gate naming an `.xcodeproj`, `.xcworkspace`, `.py` or `.sh` that is
not there yet, skips everything while the table's `src_dir` is not there
yet, and exits 0 saying "nothing was checked" when no gate is declared. The folder must still
be clean afterwards.

**Which check is running.** The default first prints `merge check: N
gate(s) to check`, then `merge check: <key>` as each gate starts (an
unedited first default is replaced by this one, `project_scripts._TEXTS`).
While the script runs, `_merge_check_watch` reads the log every
`CHECK_WATCH_SECONDS` (the script sends no event), from where it left off
and never the last run's file (older than the start), and
`merges.CheckProgress` turns those lines into the card's merge line,
`MERGE_CHECKING_NOTE` ("Merging: running check 3 of 8, iOS accessibility…";
a skipped gate keeps its place; a script that prints no total reads
"running check 3, …"). The board is published only when the line changes,
and the line falls back to `MERGING_NOTE` when the checks end.

**Dark Army's own checkout has its own check** (23 Dec 2026,
`plans/2026-12-22-merge-side-by-side.md`). `project_scripts.ensure_landing`
writes `LANDING_TEXT` there as `.dark-army/merge-check.sh`, only where no file
is; `ensure_all` still skips the checkout, and the text is Dark Army's own
(run without a trust answer) in that root alone. It runs
`tools/landing_check.py` **of the merge commit**: the limit on tests first, which
starts no suite when it is red (`docs/test-budget.md`); then the whole host suite,
always
(the test tools' own tests only when woken: `docs/ship-efficiency.md`, *Tests of
the test tools*),
and the Mac and phone suites when `panel/`/`ios/` differ between the old main
line (`HEAD^1`) and the merge commit (the phone's when `ios/` does): whenever
the card touched that app, so its reviewer runs no whole suite (26 Dec 2026),
each at
normal priority through `tools/suite_lock.py --front` (*The merge's place in the
queue*, under *Review and merge*), the phone's also under its simulator's lock
(`docs/machine-load.md`, *One simulator at a time*).
Every merge of the
checkout runs it, a plain MERGE and the batch included. A failing test is run
again only on an overloaded Mac (`docs/machine-load.md`). Another Mac may run the
host suite beside it for comparison and decides nothing
(`docs/testing-machines.md`, *A merge, tested on both*).

**What passed is not run whole again** (26 Dec 2026, `landing_check.carried`).
Each suite that ran whole on a merge commit is written down in
`~/.dark-army/landing-passes.json` (the commit, its branch, the suite, the host
tests that were red; the last 200, good for a day; a whole run whose failures
cannot all be named takes the branch's record away). A later check of the **same
branch** (by name, not landed since, and both parents of the recorded commit
behind this one's) then runs only what
the difference between the two commits can affect: the Mac and phone suites are
left out when nothing under their folders changed, and the host runs what
`tools/touched_tests.py` picks beside the tests that were red. It runs the whole
suite on any doubt: more than 25 changed files, a change to `tools/`, the gate
scripts or the tests' shared setup, a picker that is unsure of any path, a
record it cannot read. Only a whole run is ever built on, never a carried one.
The log says `skipped <suite>` or `carried <suite>`, and `merge_check_ran`
counts them (`carried_suites`).

**Waiting and testing are two budgets**, each for the whole check, all suites
together. A suite's turn begins at the queue's first `acquired` line; before it
is waiting, after it testing (the simulator's own lock wait, at most 120 s,
included: it holds the queue). Waiting may take `WAIT_SECONDS` (3000) and
testing `TEST_SECONDS` (2400); each suite is given what is left as
`--timeout` and, never above the queue's own limit for that command, as
`--run-limit`. The long wait applies only where `DARK_ARMY_CHECK_SECONDS`, set
by the app, is at least 5400; an app that does not set it kills the whole check
at 1800 s, and waits `OLD_DAEMON_WAIT_SECONDS` (900). The app's own limit on
this check, `LANDING_CHECK_TIMEOUT_SECONDS` (6000), is a backstop above both.

| Ending | Exit | What the card records |
|---|---|---|
| Every suite passed, however long the wait | 0 | the merge goes on |
| A suite failed | 1 | `checks_failed`, with the log |
| Tests ended by the queue with the testing budget spent | 1 | `checks_failed`; the log says the tests ran past 40 minutes |
| The waiting budget ran out, a stuck run was ended with testing time left, or another run held the simulator | 75 | nothing proved: back in the line up to three times (`LANDING_BUSY_NOTE`, the review kept), a plain MERGE `blocked` (`CHECK_UNTESTED_NOTE`) |
| The 6000 s backstop | (killed) | `blocked` (`LANDING_TIMED_OUT_NOTE`), never red, not retried, the review kept; the diary line says `timed_out` |

Red wins over a 75. Another project's script, or an edited one here, keeps the
1800 s limit and its timeout is `checks_failed`. Each check that ran writes a
`card_merge_check` diary line (status, mode, seconds).

While the Chief Agent's or the person's Rebuild & restart builds or
restarts, no merge starts: a press waits in the line, keeping its place, and
reads *Waiting for Dark Army's restart* (`daemon_rebuild.py`,
`docs/chief-agent.md`).

**Moving the trunk** (`_merge_checkout_gate`), after the card is judged once
more (`_merge_recheck_sync`: still Done, hand-check still settled, branch still
at the tip the commit was built from): (a) the trunk's tip is still the one the
commit was built on (`TRUNK_MOVED`); (b) the main checkout holds none of
`MERGE_HEAD`, `rebase-merge`, `rebase-apply`, `CHERRY_PICK_HEAD`, `REVERT_HEAD`,
`BISECT_LOG` (`ROOT_BUSY`); (c) the trunk is not checked out in some *other*
folder, read by branch name from `git worktree list`, never by count
(`TRUNK_ELSEWHERE`); (d) where the main checkout is on the trunk, its
uncommitted files (`argv_status`, both sides of a rename, every untracked file)
are compared with the files the merge changes (`argv_incoming`). No meeting:
`git merge --ff-only`. A meeting is **carried** when it is provably safe — no
met path is untracked (an autostash never holds those), and the tracked
changes, held by `git stash create` (which writes nothing visible), merge
cleanly onto the merge commit over the old tip in `git merge-tree
--write-tree` (object store only): then `git merge --ff-only --autostash`, and
the merged note adds `CARRIED_SUFFIX` naming them (git lays them back
with a plain `stash apply`, so a staged file comes back unstaged). Should git still fail to lay
them back, it keeps them in its stash list (the list is counted before and
after) and the note says so (`STASH_KEPT_SUFFIX`). Any other meeting refuses
with `OVERLAP` naming the paths, and nothing has moved. This is what landed the
1 Dec 2026 model-trains stops, where the main checkout's unsaved edits to
`docs/context.md` and sources met every card. (e) where the trunk is checked out
nowhere, only the pointer moves, `update-ref` with the old value, which cannot
lose a race. The main checkout's uncommitted files are never discarded. An ignored file at a
path the merge adds is overwritten silently — git's rule, not Dark Army's.
"What is the main checkout on" is asked twice, of `git worktree list` and of
`symbolic-ref`; both must be readable and agree (a detached `HEAD` is `""` in
the list and a failed `symbolic-ref`), else `ROOT_UNSURE_REFUSAL` and nothing
moves. Any refusal puts the folder back on its branch (the merge commit is
dropped; the next press rebuilds it) and records `blocked` with the words;
when the folder **cannot** be put back, the card says it is left detached at
the merge commit (`DETACHED_NOTE`) and is `blocked`, so Fix is not offered.

**While it runs.** The folder is detached, so Start on the card and moving it
out of Done (`update_card`, `reorder_card`, `reset_card`) are refused in words
while `cid in _merging` (`START_WHILE_MERGING_REFUSAL`,
`MOVE_WHILE_MERGING_REFUSAL`). A folder found detached and clean on the next
Start or merge (a restart cut a merge short) is put back on its recorded branch
(`_restore_detached_folder`); one with anything uncommitted is left. The
phone's `expected_tip`, when the press carries one, must be a whole commit hash
(`None` is no guard; an empty or short value is refused as `TIP_CHANGED`) and is
checked again by the task against the fresh branch tip before anything is
touched.

**The one fact the surfaces draw from.** A Done card with a branch publishes
`merge_offered` on the snapshot: the gate without its busy rungs (Done, a
branch, not merged, hand-check settled, enrolled, a checkout, not merging),
decided on the executor with the check file's `Status` memoised by
`(mtime, size)` — no git on the snapshot path. `CardMerge.offered`, `fixOffered`
and `reviewOffered` all take it (`daemonOffers`), so a Failed or open hand-check
offers none of MERGE, Fix and Run review on the tile, the card window or the
phone; an older daemon publishes no key and reads as not offered.

**The merge's place in the queue** (24 Dec 2026,
`plans/2026-12-23-merging-card-tests-go-next.md`). The test queue
(`tools/suite_lock.py`) is first come, first served, except that the landing
check's suites pass `--front` and a run of another kind passes a waiter that
may not start yet (`docs/machine-load.md`, *Two test runs at most*; two runs
may go side by side there, never two phone runs). **Nobody else may use the flag**: no builder,
reviewer, verifier, `gate.sh` run or release build. It never stops or signals
the run in progress. The rule:

1. If the last run to start was a front run, still running or ended, or a
   front run has gone ahead of the live ordinary ticket that joined first
   (started since it joined, and since the last such ticket got its turn),
   a front ticket stands **behind** that ticket. So a merge run and a waiting
   build take turns.
2. Otherwise, or with no ordinary ticket, it stands **first**. A run that
   passes into the other place resets neither: the tool keeps the last front
   and short start, and the last such turn, in `<lock>.last`.
3. Front tickets go in the order they joined.

While a front run goes, running cards in every project are slowed and a new
ordinary run waits (`docs/machine-load.md`, *A quiet Mac while a merge is
tested*).

**App builds, the short lane** (24 Dec 2026,
`plans/2026-12-24-test-queue-healthy-phone-runs.md`). A build with no test
action (`docs/machine-load.md`, *Two test runs at most*) stands first after the
front names, `00-short-<stamp>`. If the last run to start was a front or
a short one, or one has gone ahead of the live ordinary ticket that joined
first in the same way, it stands behind that ticket
(`<that ticket's name>-short-<stamp>`), so at most one build goes ahead of a
waiting test run each time. A short ticket waits for every live front ticket,
even one not yet moved to its new place. Short tickets keep the order they joined in, the front
rules are unchanged, and the holder line says `"short": true`.

The place is only a file name, so a copy of the tool that knows nothing of it
honours all of them: `00-front-<stamp>` sorts before every ordinary name, and
`<that ticket's name>-front-<stamp>` sorts right after it. A front waiter
re-reads the holder line before every look, and once more after taking the
lock, giving it back where rule 2 now applies. The holder line and the
record's rows carry `"front": true` for front runs alone. Each suite of a
merge is its own front run. A copy from before tickets is not in the line at
all and can still take a free moment.

`python3 tools/suite_line_report.py --merges 10 --since <ISO>` reads the record
and ends `merges: MET`, `NOT MET` or `TOO FEW`: a median wait per merge of at
most 5 minutes, no merge that gave up, and building cards' median wait grown by
at most one run. The way back is removing `--front` from
`tools/landing_check.py`.

**After it lands**, the folder is removed through the release's own gates
(`_maybe_release_worktree(merging=True)`: the crew-output keep, the pack
copies, no `--force`), then the branch ref is deleted with `git update-ref -d
refs/heads/<branch> <tip merged>` — old-value guarded, never `-D`, and not
`branch -d`, which judges the branch against whatever the main checkout has
checked out and refused whenever that was not the trunk — after checking the
tip is part of the trunk and that no folder (the main checkout included) has
the branch checked out; `clear_worktree(branch=True)` empties the card's
memory. A folder the release kept is put back on its branch and keeps the
branch (`FOLDER_KEPT_SUFFIX`, in neutral words because the release has several
reasons — uncommitted work, crew output git ignores, a batch sibling, a
session — and does not say which; `BRANCH_KEPT_SUFFIX`). The card reads *merged* with
`MERGED_NOTE`, the `card_merged` line goes to the diary (`event_log`, words
only, no path). Once the trunk has moved, a failure in any later step — the
folder's release, the branch's deletion, the diary line, the conflict-rate
count — is logged and never recorded as a stop (each step is guarded, and
`_merging`'s `landed` mark holds the catch-all); a tidy-up that failed reads
as kept.

**Fix** (`fix_merge_card`) is offered where `merge_state` is `conflict` or
`checks_failed`, behind `board_dispatch`, the gate and `_dispatch_lock`
(`dispatch.helper_guard`, `consult_guard` generalised over the pseudo-entry
prefix and the tool): it starts **the card's own assistant** in the card's
folder, stamped `card-merge-fix`, with orders (`dispatch.merge_fix_prompt`) to
bring the main line into the card branch, resolve or repair there, commit on
the card branch, never switch to the trunk, never `reset --hard`, never touch
the main checkout, never merge into the trunk, never push, and end with
`## Merge ready` or `## Merge needs you`. It is not bound to the card; the
folder is *held* (`_merge_helpers`, the bind window) and then `_session_inside`
is what the release and MERGE read, so MERGE and the release wait for it. The
Fix helper commits on the card branch inside the card's folder — the existing
exception to "never commit from an agent run".

**Fix also answers a clash with unsaved edits on main** (1 Dec 2026). A merge
stopped by `OVERLAP_REFUSAL` — the main checkout's uncommitted edits meet the
merge and do not carry across cleanly — is stored as `blocked` with that note,
as before, so an older build reads it unchanged; `merges.fix_state` composes
the snapshot-only state `unsaved` from the pair (`SNAPSHOT_UNSAVED`, never
stored, like `merging`), and `FIXABLE_STATES` (`FIX_STATES` plus `unsaved`) is
what the gate, the card's line, FIXING…, the worktree note and
`_consider_settled_fixes` read. The line adds `PRESS_FIX_UNSAVED_SUFFIX`, and
`CardMerge` offers both Fix and MERGE on `unsaved` (`fixStates`, `openStates`,
`stopStates`; the word `UNSAVED ON MAIN`). The helper starts in the card's
folder as any Fix, with its own orders (`MERGE_FIX_UNSAVED_PREAMBLE`,
`main_checkout` the project root): in the main checkout, refuse if it is off
the trunk, mid-merge or still being edited; otherwise commit the named files
(and only edits plainly of the same work — never `add -A`, never untracked or
unrelated files) as **one commit on the trunk**; then bring the trunk into the
card branch and resolve there. Never stash, `reset --hard` or restore a file
in the main checkout, never merge into the trunk, never push. That one commit
is the person's own edits, made at their Fix press — the second exception to
"never commit from an agent run". It settles like `checks_failed`: once the
branch tip moved after the stop and the trunk is inside it, the stop clears
and the card offers Review & merge / MERGE again; the merge itself stays Dark
Army's.
The 1 Dec 2026 model-trains report of this stop with no Fix (card
`71e6a619`) predates `edc61aa0`, which added the offer; it is pinned with its
exact words by `test_merge_fix_uncommitted.py`.

**Fix also answers uncommitted work in the card's folder** (5 Dec 2026,
`plans/2026-12-05-fix-button-on-unsaved-merge-stop.md`). A merge stopped by
`DIRTY_FOLDER_REFUSAL` — the folder's `git status` is not empty before the
merge or after the checks, the folder on the card's branch (a dirty detached
folder reads `DETACHED_NOTE`, a failed status read `GIT_FAILED_REFUSAL`) — is
stored as `blocked` with that note; `fix_state`
reads it, by exact equality, as the snapshot-only `folder_dirty`
(`SNAPSHOT_FOLDER_DIRTY`, in `FIXABLE_STATES`, never in `STATES`). The line
adds `PRESS_FIX_FOLDER_SUFFIX` (which also says the press commits clashing
unsaved edits on main first, when there are any); `CardMerge` offers Fix and MERGE (the word
`UNCOMMITTED IN FOLDER`). The helper's orders (`MERGE_FIX_FOLDER_PREAMBLE`):
in the folder, `git add` by name only the card's own work and commit it on the
card branch; leave build output and anything not plainly the card's under
`## Merge needs you`; never delete, stash, reset or restore, never touch the
main checkout. At the press the main checkout is looked at too
(`_unsaved_clash_sync`): when its unsaved edits clash with the branch, the
same helper gets the unsaved Fix's orders after the folder's, the carried
copies are released first, and one press covers both; with no clash the carry
stays (a skip-worktree copy never shows in `git status`). A press on a folder
not on the card's branch is refused (`FOLDER_OFF_BRANCH_REFUSAL`) and starts
nothing. It settles once the
folder reads clean or is gone (`_folder_settled_sync`). An edited carried
copy is `CARRIED_COPY_EDITED_REFUSAL` and offers no Fix, so a Fix never
loops.

**While a Fix helper works, the card says FIXING…** (`merge_fix_running`,
set by `_decorate_merge` while the state is in `merges.FIXABLE_STATES` and
`_merge_fixer` says Dark Army's own Fix helper is at work): no Fix and no
MERGE is offered, and FIX is the row's outlined verb otherwise
(`CardActionWeight.fix`). `_merge_fixer(cid, path)` is true for a `fix`
receipt in its bind window, for a live row in the folder stamped
`card-merge-fix` for this card, or for the bound helper's recorded
`session_id`; its session id is `merge_fix_session_id`, the jump target. A
review receipt, another card's helper and any other session in the folder
(most often the card's own earlier assistant) never read as FIXING…: the card
keeps its stop line plus `SESSION_OPEN_SUFFIX` ("A session is still open in
this card's folder — close it, then press Fix or MERGE."), MERGE and Fix stay
offered, and a press is refused by the unchanged busy rung
(`SESSION_INSIDE_REFUSAL`; MERGE first closes a finished own assistant).
`card_merge_held` counts that final refusal.

**Who holds a merge** (`_folder_holder_sync`). Any live session in the folder
or below it does, except a standing chat at rest: the tab of the Chief Agent,
the Delivery Agent or the Scout Agent, or a Lead Agents tab (not a Support
Agents one), whose turn is over (hook state `idle`, nothing parked or running
of its own, no prompt). The card's builder, the reviewer, a fixer, a goal's
pilot, any other session, a standing chat at work and anything unread all hold
it. A press never closes a standing chat as the card's finished assistant, and
a helper's receipt is never bound to one. A queued release does not hold the
merge while such a chat rests there, since it cannot run; one under way does,
and `_merge_start` and `_helper_gate` look once more for it before they act.
The settle look (`_consider_settled_fixes`, read-only) passes a resting chat as
the gate does. The folder itself is still never removed while **anybody** stands
in it: the release defer and `_removal_busy` treat every session as occupying
it. A stop's line ends with one of four
suffixes: `HELPER_AT_WORK_SUFFIX`, `SESSION_OPEN_SUFFIX`,
`PRESS_FIX_UNSAVED_SUFFIX` / `PRESS_FIX_FOLDER_SUFFIX`, or `PRESS_AGAIN_SUFFIX`.
Once the helper has
committed and the trunk is contained in the card branch,
`_consider_settled_fixes` queues one look and `record_merge(cid, "")` clears
the stop, so the card reads Review & merge again. A helper that ends on
`## Merge ready` and then sits idle would hold the folder (and FIXING…) for
ever, so the agents push closes it (`_close_ready_merge_fixers`, once per
session, `check_stopped=False` as the reviewer's close after SHIP): a running
helper, one holding a question and one ending `## Merge needs you` stay open.
**The spawn receipt lets go once the helper is seen** (`_bind_merge_helpers`,
each reconcile, marks the entry `bound` and records its `session_id` — a row
stamped for the receipt's kind first, else the first live session in the
folder that is no standing chat, as a helper only starts with nobody there, and so does the card's
own Start; `_helper_receipt_holds` is
the one reading). From then on the recorded session, still live in the folder,
is what holds, and a helper that finishes inside the 120 s window settles the
card on its end instead of reading FIXING… with no verb until the window runs
out (the 30 Nov stall, `test_merge_fix_journey.py`).

**Run review** (`run_card_review`) starts the project's review routine
(`.claude/skills/review/SKILL.md`, `/review <branch>`) in the card's folder
with orders to change no files and file no cards, as a **Claude** helper on
every card — only Claude's channel has `dark_army_answer_card`, so this
press, alone, does not use the card's own tool. It takes the consult ladder
(`_consults[cid]` with `purpose: "review"` and the branch tip judged), so the
answer lands on the card's thread as the consultant's message and
`answer_card_by_session` reads the first non-empty line
(`merges.parse_verdict`, `VERDICT: SHIP` or `VERDICT: STOP — …`) into
`record_review_verdict` with the version judged; no such first line records
nothing (the message stays on the thread). `review_running` is a `_consults`
lookup; the card reads *Review: SHIP* or *Review: STOP*, with "reviewed at an
earlier version" in the Changes view when the branch moved since. A running
review blocks `ask_card` on that card, as any consult does. The review reads
the main checkout's code map from the card's folder (`<main>`: a linked worktree's
`--git-common-dir` differs from its `--git-dir`, and `<main>` is that common
dir's parent, a submodule's checkout, or the folder holding `.worktrees/` in a
bare layout; `.claude/skills/review/SKILL.md`, *Where the map is*); it never refreshes the
map or asks about it there, and treats a symbol only the branch adds as `UNKNOWN`.

**Review & merge** (`review_merge_card`, `board_review_merge`, 15 Nov 2026) is
Run review plus a merge. The gate is Run review's with `open_ok=True`: open
hand-check steps are accepted and the press records **Not checked**
(`unchecked`, `_record_unchecked_for_merge`: never Passed, because nobody
checked it; else clears the steps); a Failed file still refuses. The Claude helper is
Run review's (`purpose: "review_merge"`, stamp `card-review-merge`,
`dispatch.review_merge_prompt`: first `git merge <trunk>` into the card branch,
so the review judges what will land, then fix every BLOCK and FIX on the card
branch, commit, test by `dispatch.REVIEW_TEST_ORDERS`, answer `VERDICT: SHIP`
or `STOP`; the carried pack files are released first, as for Fix). **The test
rule** (22 Dec 2026): covering files only while fixing; then each suite the
project's `CLAUDE.md` names for what changed runs whole, once, one after
another, on the last commit, exactly as written there; a later commit makes
that run stale; SHIP only for a commit whose own whole run passed; a wait that
ran out is not a run and never a STOP (`docs/machine-load.md`, *A slow line is
never a failure*). The orders name no project's
command, so they hold for every project. A SHIP records the verdict
at the tip read then, arms `_review_merge_pending[cid] = {tip, session_id,
since}` (replaced, and saved for a restart) and closes the helper's terminal with
`close_session_terminal` (not `by_person`). `_flush_review_merge_pending`, on the
agents push, calls `merge_card(expected_tip=tip)` once the busy gate passes; it
drops with a `blocked` note when the tip moved, a merge refused or 15 minutes
passed. **The wait is named**: each timed pass notes who is in the way
(`_merge_holder_sync`, memory only, `_merge_holders`), and the card's line and
the stop say that one reading (`merges.MERGE_HOLDER_WORDS`); "the reviewer's
terminal" is said only of the reviewer's. Joined cards wait and stop the same
way; `merge_wait_timed_out` counts each stop. The snapshot adds `review_merge_offered` and `review_merge_running`;
`review_running` stays true, so MERGE, Fix and Run review wait.
**The press is drawn as its own rail** (6 Dec 2026): `review_merge_phase`
(`_review_merge_phase`, absent where none) names the in-memory step —
`waiting` (a held press), `reviewing` (the consult), `approved` (a SHIP's
pending merge) — and `CardJourney.reviewMergeRail` (byte-pinned Mac/phone,
`test_card_journey_parity.py`, `test_run_rails.py`) folds it with
`merge_state` and `review_verdict` into START → REVIEW → VERDICT → MERGE →
MERGED, beside the build's journey and the Prep and Deploy rails
(`docs/deploy.md`, *What each client draws*).
**A SHIP the main line overtakes goes round again by itself** (30 Nov 2026:
cards pressed together each needed Fix, a new review and another press once
the first landed). The flush remembers the round in `_review_merge_auto`;
when that merge ends `conflict`, or `blocked` on `TRUNK_MOVED`
(`merges.trunk_moved`), `_review_merge_after_merge` presses Review & merge
again with `round_` (the stop cleared, `retry_note` narrowing the orders to
bringing the main line in and re-checking that), at most
`REVIEW_MERGE_MAX_ROUNDS` (3) rounds a press; past it the stop stands and Fix
is offered. A person's press starts the count afresh.

**An error is repaired where it was met** (26 Dec 2026). The person: "if there
is some error during review & merge, I want this session to fix that error and
then complete". So:
*A failed check goes round by itself in every project*, as an overtaken merge
does, sharing its three rounds (a person's plain MERGE still stops for Fix).
*The next round is the same reviewer*: at a SHIP the card's `meta` keeps
`reviewer` (its session and account), and a round above the first opens that
session again with `--resume` in the same folder
(`_reviewer_to_continue`, `dispatch.continue_argv`), told what failed. It is a
new reviewer, as before, when the session is still open, stopped on a usage
limit, its transcript is not under this folder's name, or its account has no
room or is not the person's choice. A continued review is known by its id
(`continued`, never bound by elimination); one that never appears within two
minutes is replaced once by a new one in the same round, after its terminal is
closed; where that cannot be made sure, or it appeared and left with no verdict,
the card stops in words as any review does.
*A reviewer repairs what it meets* (`dispatch.REVIEW_REPAIR_ORDERS`): a red test
is its own to fix, one already red on the main line included, and STOP is for a
person's choice or a fault three repairs did not cure. Where Dark Army's
landing check runs what the change can affect, a test a used-up allowance, or
a run the queue ended, kept from running is named in the answer and is no STOP;
one still waiting for its turn follows the WAIT rule below.
*An answer that cannot be used goes back to its reviewer*: no verdict line, or
a SHIP with fields missing, is refused in its own terminal with what is missing
(`merges.answer_unusable`), twice at most; the third stands as described below.
A joined group (*Several cards as one review*) keeps its own rounds and its own
one repeat, each with a new reviewer.

**A review that waited too long says "wait", not "stop"** (26 Dec 2026). The
test orders end with `dispatch.SLOW_LINE_ORDERS`: start a run that only waited
again, and after three hours without a turn commit and answer
`VERDICT: WAIT`. `merges.asked_to_wait` reads it off the first line;
`parse_verdict` stays closed to SHIP and STOP, so nothing can merge on it and
Run review, a fast track and a card ask read nothing new. No verdict is stored:
`_settle_waiting_review` puts the card back at its old place in the merge line
in the same round, keeps the branch tip as `waited_tip`, says so on the card and
closes the reviewer's terminal by the identity-checked close, and the next
review is told that only a test run was left
(`merges.REVIEW_WAITED_ORDERS`). Twice in a row; on the third the card records
`blocked` with `merges.REVIEW_SLOW_LINE_NOTE`, that nothing is wrong with the
change (a running or finishing goal's card is left to its goal), and a press
starts over. Any verdict resets the count. A joined group keeps its folder and
its place under the same bound. The merge check is unchanged: a front run waits
for the run in progress and at most one turn (63 of 63 got in on 26 Dec), and
its three tries end in `merges.LANDING_BUSY_NOTE`, never a STOP.

**A review never opens with no room, and one stopped by a limit keeps its
place** (25 Dec 2026, `daemon_review_limits.py`). Before a review opens,
under `_dispatch_lock` and again at the launch, the account is chosen among
the unspent ones (`docs/launch-accounts.md`, *The three choices*). With none,
the press waits in the line (`merges.REVIEW_NO_ROOM_NOTE`) and the merge line
says it waits for an account with room, its place and, when known, about when.
A room wait is never a stop and is not counted below; a held press runs no git
gate until there is room, and a stored one-way SHIP, which needs no review, is
not held. A Review & merge whose reviewer leaves the fleet, or never appears,
is marked ended and settled on the next agents push. With a usage limit on
record for that reviewer, the press goes back to its old place (`line_since`)
in the same round, with a note on the card; the next review is told to look at
uncommitted edits first. A reviewer still open on a limit is left to the
automatic resume when that is at most twenty minutes away; otherwise, a minute
after the stop, it is closed by the identity-checked close (never as a person,
never over an open permission prompt) and requeued once the close is
confirmed. The fourth limit stop after one press, or three refused closes,
records `blocked` with `merges.REVIEW_LIMIT_STOPPED_NOTE`. A press that
waited for room stops saying so as soon as an account has it, whatever the
gate says next. A blocked card whose review ended with no verdict publishes
`merge_unjudged` (`usage limit`, `no verdict` or `slow test line`, never the
note), which the
Chief Agent's briefing and the Lead's line name. An end with no
limit on record, an answer with no `VERDICT:` line included, records
`blocked` with `merges.REVIEW_UNJUDGED_NOTE` and is not repeated; the card of
a running (or finishing) goal instead keeps `merge_state` empty, so
autopilot's own retries go on. A verdict that arrives wins over the repeat.
After an answer with no verdict Dark Army's own waiting repeat (`repeat` on
the press) is dropped; a press a person made stays in line, with no stop
mark over it. Run review and card asks keep their old note.
`review-merge.json` carries three optional keys on a consult (`line_since`,
`limit_stop`, `ended`) and three on a waiting press (`room`, `room_until`,
`repeat`), which an older build ignores, and an optional top-level
`limit_stops`: the reviewers' limit stops not yet expired, so a restart while
a repeat waits does not open a review on the spent account.

**The review carries the pull-request rubric** (7 Dec 2026). Both review
prompts end with `dispatch.RUBRIC_ORDERS`: directly under the `VERDICT:`
line, `Intent:`, `Door: two-way|one-way`, `Cleanup: none|needed|done`,
`What to delete:` (when needed), `System recap:` and `Risk:`, restated from
the change with the main line merged in and no folder path; the plan's own
`**Door:**` / `**Cleanup:**` header lines (`board_workflow.read_plan_rubric`,
read on the executor through `resolve_plan_file`) ride the prompt, and the
plan's door is kept on the consult as `plan_door` (absent from an older
`review-merge.json`: the answer reads the plan again). `merges.parse_rubric`
reads up to 12 non-blank lines under the verdict (bullets and bold
tolerated, labels in any case); `settle_door` makes a one-way plan one-way
whatever the answer said, never the reverse. The rubric is stored with the
verdict and tip in one `record_review_verdict` only when complete. **Gates**:
a Review & merge SHIP that left a field out (or out of its closed set) arms
nothing and stops with `REVIEW_RUBRIC_MISSING_NOTE` naming it, the terminal
left as a STOP leaves it; the next press starts over. A plain Run review
stores a complete rubric and never gates. **One-way**: since 13 Dec 2026 the
press merges a one-way SHIP as it merges a two-way one (no second MERGE
press), and a stored one-way SHIP left unmerged (its card reads
`REVIEW_ONE_WAY_LINE`) is merged at its reviewed tip without a second review. **The merge commit**: every merge
`_merge_run` builds passes `merges.merge_body(card, branch_tip)` as a second
`-m` after the unchanged subject: for a verdict given at that tip, the
Intent and System recap paragraphs, then the trailers `Card`, `Review`,
`Reviewed-Tip` and, from a rubric stored for that tip, `Door`, `Cleanup`,
`What-To-Delete` and `Risk`; otherwise `Card: <id>` and `Review: none`.
Every value goes through `merges.public_text` (one line, control and
format characters gone; home and absolute paths `<path>`; a URL's user name
and password dropped; emails `<email>`; IPv4 addresses, with a port,
`<address>`; names ending `.local`, `.lan`, `.internal`, `.home` or
`.home.arpa` `<host>`; GitHub issue and pull-request URLs, `owner/repo#N`,
`GH-N` and `#N` rewritten `issue N`, so a push neither closes nor links an
issue; `Merge card/` and `Merge branch '` rewritten so `argv_landed` and
Deploy still find cards by subject alone; every rewrite idempotent, the
clamp last), clamped to `MAX_BODY_CHARS` with the trailers kept whole.
`dispatch.RUBRIC_ORDERS` tells the reviewer to write none of these. The
patterns do not catch everything (a private repository's ordinary URL, a
person's name, an IPv6 address, an `@handle`), so Deploy's security step
stays the second guard. A review answer with anything replaced logs
`merge_body_scrubbed` (event `merge_text_scrubbed`: a count and a kind). A later push carries it to the remote (`docs/deploy.md`). **The
Changes read** adds `review.rubric_lines` (`merges.rubric_lines`: Dark
Army's words, plus `PLAN_ONE_WAY_KEPT_LINE` where the plan kept a two-way
answer one-way), `[]` unless the verdict is current and the stored rubric
loads for its tip; both clients draw them verbatim above the ahead/behind
line. `review_rubric` is never on `/api/state`, SSE or the phone's poll;
the raw card read carries the stored JSON, as it carries `review_tip`.
The rubric adds no
key to `review-merge.json` but the consult's optional `plan_door`.

**A merge that leaves something to delete files one Prep card** (22 Dec
2026, `merge_cleanup.py`). When a merge lands (the built merge, or a branch
already on the trunk: both reach `_merge_land`, which Review & merge, the
person's MERGE, a batch and autopilot's merges all use), and the card's
stored verdict is SHIP or STOP, current for the branch tip, with a rubric
stored for that tip that says `Cleanup: needed` and a non-empty *What to
delete*, `_schedule_cleanup_card` files one Prep card on the same project.
The inputs are those `merges.merge_body` stamps on the merge commit, so the
card and the commit cannot disagree. A merge with `Cleanup: none` or `done`,
no review, a review at an older tip, or one that stopped on a conflict or a
failed check files nothing; so does a containment discovery, a backfill or a
sweep (they are not Dark Army's merges). The card: title `Cleanup: <what to
delete>`; instructions whose first line is `Ready when:` and a command in
backticks (`git merge-base --is-ancestor <reviewed tip> <trunk>` exits 0),
which passes `board_workflow.cleanup_ready_refusal`, then *What to delete*,
the origin card's id and title and the merge commit (or that the branch was
already on the trunk); column Prep, `bc-planner` as its stage, the origin's
project, root, area and tool; no objective, priority, goal, start-when-planned
or queue state, so nothing starts it. `author` is `dark-army`
(`card_source.AUTHOR_DARK_ARMY`, the one definition tool suggestions also
use), which reads `workflow`, names "Dark Army" and matches no session's
author rung. Every reviewer-written value goes through `merges.public_text`.
**One card per reviewed version**: the `create_token` is
`cleanup-<card id[:16]>-<reviewed tip[:12]>`, which `BoardStore.create`
refuses to file twice and keeps in `board.db`, so a second press, a retry or
a restart adds none; deleting the card deletes the token. **A card that
already waits is not doubled**: just before filing, under `_board_write_lock`,
`merge_cleanup.already_waiting` looks for a `Cleanup:` card on the project
authored by the origin's own run (`session_id` or `manual_session_id`, any
column) and for a card not in Done with the same title; either logs
`card_cleanup_skipped` (`reason` `run_filed` or `same_title`) and files
nothing. **It never touches the merge**: the filing is its own task
(`_cleanup_card_tasks`) scheduled after `record_merge`, the `done` re-read
and `card_merged`; the scheduler is wrapped whole, so nothing reaches
`_merge_card_task`'s blanket `except`, and a refused or failed create leaves
the merge `merged` with its usual note and only a `card_cleanup_failed` diary
line (`reason` `refused` or `error`) and a warning. A daemon that stops
between the merge and the create files nothing; there is no startup
reconcile (it would re-file cards a person deleted), and the merge commit's
`What-To-Delete` trailer still records the leftover. The diary kinds
`card_cleanup_filed` (`mode` `merged` or `already`, `door`),
`card_cleanup_skipped` and `card_cleanup_failed` are mapped to the events
`cleanup_card_filed`, `cleanup_card_skipped` and `cleanup_card_failed`
(`analytics/events.md`); none carries a title or the delete text.

**A finished assistant still open.** A MERGE or Review & merge refused only on
the card's own `sleeping`/`finished` sessions closes them (not `by_person`) and
waits in `_card_press_waiting`; `_flush_card_press_waiting` presses again. A
link still `live` only because its session left inside `BOARD_SESSION_GRACE`
(`_card_link_gone_sync`: no live own session, none in the folder, no launch)
waits the same way with nothing to close.

The card's own session is closed too when it is flagged as waiting, or its
Stop was lost while Dark Army was down (still `working`, nothing heard since
the start, `claude agents` says idle after `LOST_STOP_SECONDS`), and nothing
is open on it (`finished_hold.why_open`): no permission prompt, question or
dialog (a `waiting` hook state, with or without a prompt row), undecided
decision, helper, failed turn or words asking the person, a Claude hook state,
and quiet for `QUIET_SECONDS`. `_close_finished_agent` looks again on the loop
before the close: a terminal Dark Army hosts whose input box reads empty, and
no key press or queued line. A Terminal.app or own-window session is left open
and its step reported. A restart also gives a
waiting press (not one still `queued`) and a pending SHIP their whole waiting
time again. A goal's finished step held for `HELD_SECONDS` says why on its
Autopilot page and once to the Chief Agent; the words go when it moves (a
project hold that lifts takes them too, keeping the step's clock). A
goal's ready next step kept back by `_auto_start_hold` is said the same way.
There the hold's reason is worded for a merge (`finished_hold.hold_words`);
the hold and a queued card's words are untouched. All of it is memory only,
so a restart counts the five minutes again.

**Two unrelated cards side by side, in Dark Army's own checkout** (23 Dec
2026, `daemon_merge_lanes.py`). Where the project is that checkout **and** its
merge check is the landing text unedited (`_side_by_side_sync`), the line below
changes in four ways; every other project, and this one once somebody edits the
script, takes the paragraph after this one unchanged.
*Who may start*: up to `REVIEW_LANES` (2) helpers review at once. A press
waits while a card in flight has no `lanes` marker (it began on an older
build), while two are reviewing, or while it is **related** to a card that is
reviewing, waiting to land, landing or ahead of it in the line, so an
unrelated card may pass a waiting one and a related one never does. A doubt
(`merge_overlap.CERTAIN` names the answers that are none) holds a card back
only from one at work: a card that merely waits is passed for its first
`PASSED_SECONDS` (4 h), unless it was placed by hand or this one waits for it.
After that only the order of the line can put a card ahead of it, for a day at
most (`DAY_SECONDS`). Another
card's merge refuses neither Review & merge nor Fix (`landing_ok`); MERGE
still waits. These reviews run only what their change touches
(`dispatch.LANDING_TEST_ORDERS`).
*Related* (`merge_overlap.py`): the same file (`docs/`, `plans/`,
`analytics/events.md`, the phone's `project.pbxproj`, the root `*.md` files and the test registries do not
count); a changed function one card has that the code map says is used in a
file the other changed; or such a name of 8 letters or more in the other's
added lines, where a plain word (`finished`) counts only when it is called. Up to
`MAX_DIFF_BYTES` (4 MB) of a card's changes are read; unread is related. No map, no node, a timeout, an unreadable answer or an odd path
all mean related. It is read before `_dispatch_lock` and remembered.
*The order of the line* (`merge_order.py`), one order for the line, the numbers
on the cards and the landing: Dark Army's own next round first; then the order
set by hand; then a card that has waited a day (`DAY_SECONDS`); then the card
most unfinished cards name in `blocked_by` (direct waits only, never a chain),
the higher priority, the longer wait. No card stands ahead of one it depends
on; in a circle the order is left as it was. A press not yet in the line is
placed as one arriving now. `since` is never changed to move a card.
*Why a card waits*: a pair that could not be compared says so on the card (too
big to read, over `merge_overlap.MAX_DIFF_BYTES`; too many changed parts, over
`MAX_QUERIES` queries of `MAX_NAMES` names or `MAX_FILES` files; the comparison did not answer) and
in one log line; a card with no readable branch reads "could not be read", a
pair not compared yet says just that. A comparison that failed is asked again
after `UNSURE_SECONDS`. Where the code map ran out of time (a timeout or the
spent `MAP_BUDGET_SECONDS`, never a fast error), it is also asked about no
other pair of that project for that long, and the pair it ran out on waits
twice as long each time (up to `SLOW_WAIT_MAX_SECONDS`), so the other pairs
get asked (the landing's own check still asks); the other answers are kept while the two tips and the main
line stand. Every doubt still means related, held as *Who may start* says.
*By hand*: a Lead on a hand-off places one project's finished cards first to
last (`dark_army_handoff_action`, `order_merges`), pressed or not: a card
nobody pressed takes a place when it is in Done, has a branch and is neither
merged, stopped nor under way, with an optional reason of up to 80 characters
(`reasons`, through `merges.public_text`). Placed cards nobody pressed and not
named keep their places behind the named ones; unnamed pressed cards go back
to the rule; an empty list clears every project's order and reasons. A card
that starts, leaves Done or is taken out loses its place, and a placed one
that no longer qualifies is dropped by the next look
(`_merge_order_tidy`). The order is `hand_order`, the reasons `hand_reasons`,
both in `review-merge.json`; an order starts nothing.
*The shown line* (`_merge_shown_line`): the pressed cards in their order, then
the placed ones nobody pressed that can take a place (`_merge_eligible`: the
same rule for the order, the line and the card's status: no hand check open,
and Review & merge could be offered, another card's running merge aside). A held card holds nobody back:
`_review_merge_line` alone decides who starts.
*One status per finished card* (`merge_spot` on the board, `_merge_spot`;
absent on a ready, stopped or merged card and off Done): `state` is `merging`
(a merge runs, or an approved one waits to land; `step` names the running
check, `merges.check_step`), `reviewing`, `line` (pressed, waiting; `why`) or
`held` (not pressed, offered, placed by hand or followed by a Lead; `place` 0
when it has none; `why` is the Lead's reason while it follows the card).
`action` is `next` where Do next would really make the card the next one (for a
held card only while the Chief Agent is open, so its Lead can be told),
`review_merge` for a placed card no Lead follows any more, else `""`. Done
cards under way, pressed, placed or followed ride every frame, so each step
shows on a card already looked at.
*Do next*: `board_queue_move` with `before_id` `"first"` on a Done card
(`merge_card_next`) puts it first in the hand order, presses nothing and never
touches a card under way. For a held card the Lead is told once (the
`merge_first` milestone), so it is refused for the paired bot, with a hand
check open, for a running goal's card (until its goal will not press it
again), and where no Lead can be told. The
milestone is sent only while the card still waits for its press; a STOP, a
stopped merge, a press or leaving Done drops it. A card only being reviewed
keeps its place.
*Who lands next*: the first SHIP in that order, and with it every other one
that fits (*The merge train* below); one whose
terminal will not close holds
nobody, and only that wait is timed (`held_since`, forgotten once nothing of
its own holds it), never a landing ahead.
*Landing*: if something that landed since the review is related to the card,
the card gets a narrow second round before any test runs. Exit 75, or main
moving during the check, returns the SHIP to the line with its place, and stops
in words the third time. A red check records `checks_failed` and starts the
next round itself, told the check and the log (unless git would not put the
folder back on its branch: that `blocked` stop stands); all rounds share
`REVIEW_MERGE_MAX_ROUNDS`, past which the stop stands. No other card is
touched by any of these. A second look that is refused stands as `blocked`
with the reason, and a stored one-way SHIP skips its review only on a person's
press, never on that automatic round.
*A stop that was the machine's keeps the review* (27 Dec 2026). A landing that
stopped because the test queue was busy (`lock`) or main moved (`moved`) for
the third time, or because the check met its backstop (`timed_out`), says
nothing about the card. `_review_merge_kept` then holds that cause, the
reviewed tip and the exact note on the card, and the card adds
`KEPT_REVIEW_SUFFIX`. The next press puts that version back in the landing
line and opens no reviewer (`_lane_land_kept`); Dark Army never presses by
itself. Four promises: the branch is exactly at the reviewed tip, or the card
gets a full review; the whole landing check runs, and without it nothing
lands; a related card that landed in between still brings the second look; and
only those three causes are ever written. `merges.kept_review` judges the
record against the card each time, so any later stop, verdict or tip voids it.
Kept by nothing else: a red check, a conflict, a STOP, used-up rounds, a
folder left detached, a missing landing check, a plain MERGE, a joined group.
An open or failed hand check at the press takes the ordinary review. At the
stop the record is saved after the stop is written; at the press the landing
is saved before the stop is cleared.
*No landing check, no landing*: a card whose reviewer left the whole suite to
the landing (`suite_skipped` in `review-merge.json`, until it merges or a
review that ran every test ships it) moves the main line only while the check
is the landing text, asked before it runs and again after; otherwise any
merge, a plain MERGE included, stops as `blocked`.
*Restart*: `review-merge.json` keeps `landing` (written before the merge
starts, taken back as a pending SHIP at the next start), `kept_reviews` (rows
that do not read are skipped: a lost one costs a review) and `meta`; an entry
with no `lanes` holds the line alone until it has merged or stopped.
`card_merged` carries `beside`, `rounds`, `ready_seconds` and
`review_seconds`; the app log has a `landing timing:` line per merge of this
checkout, and `python3 tools/review_timing.py --landing --last 20` reads both.

**What counts as still trying.** A stopped merge is in Needs you only once
Dark Army has given up on it (`_merge_goes_on`): not while a review, press,
landing or queued merge of the card runs, its group is joined, its next round
is due (`_merge_continuing`, from the moment a merge ends until that round
starts or is refused), or its goal will press again (tries left, or a SHIP it
has not taken; never in a project the merge trip paused, while its other
holds end by themselves and count as waiting). A goal that spent its tries with nothing recorded stops as
`gave_up` and drops `goal_merging`. The kinds, words and mark are
`board_queue.merge_stop_kind` / `merge_stop_mark`
(`docs/session-state-contract.md`, *Silence is not a lost session*).

**A merge a quit cut off.** A plain merge, a queued batch and a landing
outside `lanes` have no record to run again, so `review-merge.json` keeps
their ids (`cut_short`, and `cut_landed` for those main already held; saved
when a merge or a batch starts). At the next start
`_settle_cut_short_merges` reads each Done card with no merge state: landed,
or its branch is on the main line, is recorded merged; one its goal still
merges is left; any other stops as `blocked` with
`merges.MERGE_CUT_SHORT_NOTE`. It starts no merge.

**One Review & merge per project at a time, in a line** (6 Dec 2026).
Several presses — one by one or *Review & merge all*, Mac or phone — form a
line per project in `_card_press_waiting` (`why: "queued"`, its `since` when
it joined, its `root` the line; the order is *The order of the line* above). Under `_dispatch_lock`,
`_review_merge_turn_taken` holds a press while another card of the project
has a Review & merge helper (bound or not), a SHIP waiting to merge, a merge
under way, or an earlier press waiting; a transient `helper_guard` refusal
and `PROJECT_MERGING_REFUSAL` queue it too. `_flush_card_press_waiting`
presses the line in its order on an agents push, so the next card
starts the push after the one before has merged, stopped or failed. A press
the line held is **not repeated while nothing moved**: `_press_line_mark_sync`
(the line, the reviews, pending and running merges, the card, the project's
git refs) is equal to the last held press's, for at most
`PRESS_RETRY_SECONDS` (60 s, for what the mark cannot see; asked before the gate, so a quiet line
starts no git process). A repeat that
changes nothing publishes no board: each one used to run some twenty git
processes and rebuild every card (26 Dec 2026). **No
time limit**: `REVIEW_MERGE_WAIT_SECONDS` bounds only a SHIP waiting for its
terminal; a queued press leaves by starting, by its card leaving Done, by a
lasting refusal, or by `board_unqueue` (*Take out of the line* on the Mac
card and window and the phone's card screen). Dark Army's own next round
after an overtaken merge joins at the front. The line rides the persisted
`review-merge.json` (a missing `root` is counted in every line until the
next pass fills it). Each waiting card publishes `review_merge_place`
(1 = next) and a `merge_line` naming it, "queued, 2nd in line". Both boards
say that place as the card's state ("Second in line for review"); a held press
with no place yet says "Waiting for review", and "In review" is only for a card
whose review runs. `review_merge_running` is true for a waiting card too.

**The card says so.** Decoration (`_decorate_merge`) publishes `merge_state`
(`merging` while the task runs), `merge_line` (composed on the daemon, with
`HELPER_AT_WORK_SUFFIX`, `SESSION_OPEN_SUFFIX`, `PRESS_FIX_UNSAVED_SUFFIX` / `PRESS_FIX_FOLDER_SUFFIX` or `PRESS_AGAIN_SUFFIX` on a stop), `review_verdict`
and `review_running` where non-empty; the stored `merge_note`, `review_tip`
and `review_rubric` never ride a snapshot (the raw card read, `card` /
`card_sync` and loopback `GET /api/board?card=`, carries them as stored). A STOP
on the test limits alone also publishes `limits_stop` (`refused`,
`waiting`, `approved`, `changed`; `review_verdict` stays `stop`), worked out
off the recorded answers and the branch's ref file. No git runs on the snapshot path. `_worktree_note`
returns `""` while `merge_state` is `conflict`, `checks_failed` or an `unsaved` or `folder_dirty` stop.

**The Changes read** (`card_changes`, loopback `GET /api/card-changes?card=`
and the sealed kind on both doors, `docs/sealed-reads-contract.md`) is on demand
only — a few read-only git calls under `_changes_lock`, from the project's root
so it works with the folder released: the commits since the merge base
(`argv_log`, at most 100), the files with added and removed counts
(`argv_numstat_range`, at most `work_record.MAX_FILES`; every file carries
`is_test` from `tests_first.is_test_path` and the list comes tests first, sorted
in `merges.parse_numstat_z` before the clamp so the diff route's index agrees;
the panel draws two headings, `CardChangeGroups`), ahead and behind, the
review with `current`, and `merge_offered` with the gate's words. A file's
changes are fetched by the listing's integer **index** and the `tip` the list
was read at (`CHANGES_MOVED`, 409, if the branch moved), path-contained in the
real root, cut at `MAX_DIFF_BYTES`. Nothing rides `/api/state`, SSE or the
phone's poll.

### How much a finished card's change can hurt

A Done card with a run carries one word, `change_risk`: `docs`, `ordinary` or
`sensitive`. It is a label only: it never changes which verb a card offers or
its weight (`CardActionWeight` does not name it), and nothing gates on it
(autopilot's presses, the merge gate and Quick decisions are unchanged).

- **The map.** `docs/agent-context.json`'s top-level `change_risk` object holds
  `sensitive` and `docs` pattern lists, the two rules of
  `tools/ship_efficiency._matches` (`fnmatch`, where `*` crosses `/`, or a
  trailing-`/` prefix), re-implemented in `change_risk.py` and pinned equal. A
  project with no such map gets **no label**: `ordinary` would assert that
  nothing sensitive was touched, which Dark Army cannot back without the
  project saying what is sensitive.
- **The rule**, decided once in `_collect_work_record` with the run's file list
  in hand: any sensitive path is `sensitive`; a list that was cut
  (`files_total > len(files)`) or partly read publishes no `docs` or
  `ordinary`; every path docs is `docs`; anything else is `ordinary`. No paths
  or no map is no word.
- **Where the map is read.** From the card's main checkout (`card["root"]`),
  never the card's own worktree, so a card cannot make itself look safer by
  editing the map (`docs/agent-context.json` is itself sensitive). Nothing is
  published unless the diff ran in a folder with `.git` at its top, so the
  diff's paths line up with the map's.
- **Where it lives.** `card_runs.change_risk` (a DEFAULT column through
  `_ADDED_COLUMNS`, no version bump), written by `close_run`, an unknown value
  stored as `''`. `run_headlines` carries it, and `_decorate_card_for_snapshot`
  pops it off `work_record` and publishes it top-level on a Done card only,
  absent where none. `done_tokens`' view token digests it (a held `?done=review`
  copy refetches); the membership token is untouched. No backfill: a card
  finished before this reads no word.
- **What it does not see.** A rename keeps only the target, so a sensitive file
  renamed into `docs/` reads by its new name. A card worked on `main` lists
  everything changed since the baseline; extra paths only raise the label. The
  label describes the run, not what a Review & merge lands.
- **Clients.** Both draw it verbatim through `ChangeRiskLabel`
  (`RunHealth.swift`, byte-equal on the phone): `DOCS` / `ORDINARY` /
  `SENSITIVE` after REVIEW on the line, `text` on the open card, the card
  window and the phone's card screen; amber on sensitive. Measured by `risk`
  on `card_work_recorded` and `card_review_finished` (`docs/analytics.md`).

### Did the run keep the procedure

Dark Army reads a finished Claude run's own tool trail back, with no model, and
writes down which of three rules CLAUDE.md says an agent MUST keep it kept
(`procedure_check.py`, stdlib-only, information only: it gates nothing and
raises no notification). Each rule answers `kept`, `missed` or
`not_applicable`; the line counts only the applicable ones.

- **The rules**, each tied to the CLAUDE.md sentence it enforces (a test pins the
  table to the file): `impact_before_edit` (*MUST run impact before editing*:
  an impact call before the run's first `Edit` / `MultiEdit` of a `.py` or
  `.swift` file; not applicable with no such edit or no `.gitnexus` folder in
  the card's main checkout), `detect_before_commit` (*MUST analyze graph
  changes before committing*: every `git commit` has a `detect-changes` /
  `detect_changes` call after the previous commit or the window's start; not
  applicable with no commit or no `.gitnexus`), `close_out` (the
  `close-out.sh` call at the end; not applicable on a shared session or
  without the buildidea pack). The other MUST lines are listed in
  `NOT_CHECKED` with a reason each: they are judgements, not calls.
- **What counts.** A Bash command is split into its simple commands (quotes
  respected, heredoc bodies dropped), and each is classified by the program it
  runs, in order: `detect-changes && git commit` is a check then a commit, and
  a commit message or an `echo` naming a check is text. A check call is
  GitNexus's CLI, its `run.cjs`, a package runner or a shell running `gate.sh`,
  with the `impact` (or `detect-changes` / `detect_changes`) subcommand, or an
  MCP tool of a `gitnexus` server ending `impact` / `detect_changes`; it counts
  when issued, errored or not (a failed call is card 2's figure). A commit is
  `git [global options] commit`; a close-out is the shell running
  `close-out.sh`, never a command that merely names it.
- **Where it is read.** `_collect_work_record` calls `_procedure_reading` on
  the executor: the session transcript plus its helpers' journals
  (`<stem>/subagents/agent-*.jsonl`), streamed by
  `tool_trail.read_calls_between` (at most 64 MiB a run, only lines carrying
  `tool_use` parsed, merged by each line's timestamp). The window is the
  run's start, or for a shared session `_card_window`'s (never widened). A
  checkout with neither `.gitnexus` nor the buildidea pack can have no
  applicable rule, so it is answered without finding or reading a transcript
  (`calls: 0`, *no rule applied*): a missing transcript's search walks every
  account's projects folder, and the card's worktree release waits on the
  record.
- **Not checked.** A Codex or Grok run, a missing transcript, an over-budget,
  non-regular or NUL-carrying journal, more than 200 helper journals
  (`tool_trail.MAX_HELPER_FILES`), or a shared card with no start yet
  stores `''` and shows nothing: a partial trail never says "missed". Records
  from before this shipped read the same.
- **The stored shape** (`card_runs.procedure`, a DEFAULT column, no version
  bump; the nightly Crew check reads it): JSON
  `{"v": 1, "rules": {id: state}, "kept": n, "applicable": m, "calls": n}`.
  `kept` and `applicable` are recomputed on every encode and decode; a rule id
  from a newer build is kept. `run_for` decodes it to `procedure` (a dict or
  `None`); it is deliberately not in `work_record.RECORD_KEYS`.
- **The words.** `procedure_check.words`: `Procedure: 3 of 3 kept`,
  `Procedure: 2 of 3 kept; missed: impact before edit` or
  `Procedure: no rule applied to this run`, published as `procedure_words` at
  both record reads (the card fetch's `work_record_full` and
  `/api/work-record`). Both clients draw it verbatim under the partner line.
- **The weekly figure.** `tools/retro.py` reads each card's stored reading off
  `GET /api/work-record` and reports the share of runs that kept every
  applicable rule, with a missed count per rule.
- **Measured** by `procedure` and `procedure_missed` on `card_work_recorded`.
- **Limits.** No per-symbol match, no shell edits (`sed -i`), `Write` is not an
  edit, and an edit to a test file counts as a code edit like any other. A
  run stopped before its end (a person's stop, a limit) reads close-out
  `missed`. Commands are read lexically: a check inside `bash -c '…'` or a
  script is not seen. Tests: `test_procedure_check.py`,
  `test_tool_trail.py`, `test_retro_tool.py`.

### Notes on changed lines

A person reading a finished card's changes in the card window can click a
changed line and leave a **note** on it. A note is `path`, `side` (`new` for an
added or context line, `old` for a removed one), `line` (the number on that
side, from the diff's own hunk headers, counted in `DiffNotes.lines`), `text`
and the branch `tip` the line was read at. The panel holds the notes across
opening and closing files, kept for each card until a send lands,
and one button sends them all: loopback `board_line_notes` (`card_id`, `tip`,
`notes`), on the desk token, in `ApiServer.BOARD_ACTIONS` and on neither
`LAN_ACTIONS`, `REMOTE_ACTIONS` nor `_LAN_BOARD`, so no phone or relay reaches
it. The panel adds no bound; `card_line_notes.clean` is the bound: at most 20
notes of 500 characters, a relative path of at most 300 characters with no `..`
and no control character, a line of 1 to 1,000,000, whitespace collapsed to one
line. The card needs a recorded `worktree_branch` (`NO_BRANCH_REFUSAL`).

Two paths, chosen by the card's own `session_id` and `link_state == "live"`,
the test `message_card` makes:

- **Live**: `send_line_notes` composes one line (`compose_line`: `Review notes
  on your changes (commit <sha8>), please address each: <path>:<line> —
  <note>; ...`, a removed line as `<path> (removed line N)`) and calls
  `message_card` as it stands, so the steering lane, the durable `card_message`
  entry, every refusal (a permission prompt, an open question, Codex) and the
  thread record are its own. One message is one line of at most
  `MAX_REPLY_CHARS`; a longer line is refused whole
  (`TOO_LONG_FOR_ONE_MESSAGE_REFUSAL`) and nothing is typed, never cut and never
  split into two typings. The verb has no other route to a terminal.
- **Not live** (or the session ended between the two reads): the notes are held
  in `card_line_notes` (`board_line_notes_store.py`, schema v42; at most 40
  waiting per card, `WAITING_FULL_REFUSAL`), the card thread gains one `bob`
  `note` saying how many wait, and the next **single-card** Start appends
  `card_line_notes.prompt_block` after the area block, after `guard` has judged
  the prompt. The rows are deleted only after the spawn has succeeded, and the
  thread says they went to the new run; a refused or raised spawn deletes
  nothing. A batch start and a refine do not carry them.

Privacy: the words are in `board.db` only while they wait, are on no snapshot,
no SSE frame, no log line (an id prefix and a count only) and no diary line
(`card_diff_notes` carries `count`, `files` and `status`, `typed` or `held`,
and maps to the analytics event `diff_notes_sent`). They go with the card at
all three deletion sites, with the orphan sweep in `connect()`, and after
`WAITING_DAYS` (30). The panel holds no rule of its own beyond the numbering
(`DiffNotes`, Foundation only) and reads `ProjectGitRules.kind(of:)` for colour.

**Not here**: pushing, pull requests, tagging, squash, rebase, cherry-picks,
resolving conflicts inside the daemon, a per-project switch for the check
script. A later card, *Card branches can become GitHub pull requests*, would
push the branch and open a pull request with `gh` (argv only, a fixed
allowlist) and notice the merge to release folder and branch; the person chose
the local button (28 Sep, 3 Oct 2026). The frozen bundle needs nothing:
`merges.py` sits inside the `dark_army_daemon` package py2app already freezes.

**A card waiting on a Done card waits for its merge.** A dependent's worktree
is cut from main, so a prerequisite in Done whose branch is not yet on main
holds it (`merge pending`), queued with the sentence that names Review &
merge. A landed merge releases it at once; a merge done by hand is noticed by
a once-a-minute containment look while some queued card is held by it
(`docs/card-dependencies.md`, *What "met" means*).

## Reopening with what to change

Reopening a finished card asks **What should change?** — one optional box
(3,900 characters, refused rather than cut; `card_change_request.py`; the
bound is the card's note, which keeps 4,000 with its opening words counted). The
words are `cards.change_request` (ring 1, `REVISED_COLUMNS`; no schema version
of its own), so `board_reset` saves them **in the same write** that moves the
card: a refused move, a merge in progress included, saves neither. Words are
refused on a card that stays in Done; a column move never clears them. Skipping
sends exactly the plain move. `board_update` edits or removes them.

**Start says them last.** `_dispatch_card_locked` appends
`card_change_request.block` after the resume note, so a queued card or one
whose folder was prepared first carries the words as they are then. The block
says they come before everything above: a planned card does not rebuild the
plan, a scout answers them in a new report, a goal writes them into
`progress.md` first. A batch carries each card's block under its own heading
(`dispatch.batch_blocks`); the head settles at the spawn, a later member when
`_advance_batch_locked` binds it, and one never reached keeps its words. Refine
carries them and clears nothing. The `/buildidea` implement reference hands them
to the implementer and the verifier.

**They wait until a Start has taken them.** After a successful spawn
`change_request_delivered` clears exactly the text carried (words edited during
the launch stay) and the card's messages get
`This run was asked to change: …`. A start that never appears puts them back
beside its `dispatch_error`, unless new ones were typed. The memory of what was
sent is in-process: after a restart a give-up cannot restore them (they are in
the messages). A run that took them and later died does not carry them again.

The words are never in the diary, a log or analytics: `card_reopened` carries
`with_words` and `card_started` carries `another_pass`, both booleans. The Mac
and the phone share every word and rule in `AnotherPass`; the phone asks only
where `change_request_supported` is true. A drag out of Done asks nothing.

**A Lead may reopen too**, on a card it holds and the person's quoted word
(`dark_army_handoff_action`, `reopen`; `docs/chief-agent.md`): the same
`reset_card`, only for a finished card with an unmerged branch, refused once
merged or while merging, a Fix helper's repair included. It starts nothing.

## Merges that keep stopping pause a project's automatic starts

Plan: `plans/2026-12-16-merge-conflict-trip.md`. When three of a project's
last five merge attempts stopped on a conflict or on failed checks, two runs
are writing the same things; Dark Army stops starting new work in that project
**by itself**, says why on every waiting card and under Needs you, and waits
for a person's **Resume**, or for the cards that stopped to land and stops to
be rare again (*It also ends by itself*). The rule is `merge_trip.py` (pure); the state, the
seam and the verb are `daemon_merge_trip.py`'s `MergeTripMixin`.

**The window.** Per project root (`dispatch.normalise_root`, so a symlink or a
trailing slash is the same project): the last five attempts that **reached a
verdict**, `merged`, `conflict` or `checks_failed`, recorded at the two
places every attempt ends, `_merge_stop` and `_merge_land`
(`_note_merge_outcome`). `blocked` is a refusal that says nothing about two
runs writing the same code (a refused check script, `TRUNK_MOVED`, unsaved
edits, a dirty folder, a moved tip), so it neither counts nor takes a place; a
review STOP alone does not count; the backfill and nothing-to-merge rows are
observations, not attempts. **One place per card**: a card's newer result
replaces its older one, so "3 of 5" means three different cards (Review &
merge's automatic rounds, up to `REVIEW_MERGE_MAX_ROUNDS`, are one place) and a
card merged after its conflict heals its own bad place. At three bad results the
project trips: `tripped_at` is stamped and the bad cards, the cause, are named
oldest first. Results go on being recorded while it is paused, by the same
rule. No setting, no timer, always on.

**It also ends by itself** (27 Dec 2026, the person's yes;
`plans/2026-12-27-merge-pause-ends-by-itself.md`), at the moment both hold:
every card that caused the pause has been merged by Dark Army, and fewer than
three of the last five results are stops. Only a landing can make that true.
There is no timer, the five results are kept (so one more stop may pause the
project again, where after Resume it takes three), one diary line
`merge_trip_healed` is written and the queue drains under the usual holds. A
cause card counts only when its `merge_state` is `merged` **and** its note
begins `Merged into ` (`merge_trip.landed_here`), while the card still belongs
to the paused project (one moved to another project and merged there does not
count), and stays counted (`landed`)
when it leaves the window or stops again. `merged` alone is also written for a
branch with nothing the main line lacks and for a fast track taken back, and a
merge made by hand is not Dark Army's: for those, and for a cause card deleted
or cancelled, only Resume ends the pause (a card built again and merged by
Dark Army does count). A landing taken back after it was counted leaves
`landed` at the take-back (`_merge_trip_took_back`, from `_fast_took_back`; the
pass below does the same for one a restart missed), while a counted card that
only stops again stays counted. A landing the counter never heard (a restart, a fault
right after the merge) is found on the board by the full reconcile pass
(`_consider_merge_trips`, on the executor, naming only) and counted by
`_flush_merge_trip_landings` on the loop, which reads each card again first.
A pause with fewer than three cause cards on record never ends this way.

**What is held, and what is not.** Held: the queue drain
(`_queue_decision`, and `_flush_queue_dispatches` again at the moment it
fires), goal starts, goal pilot relaunches and the idle nudge
(`_goal_decision`, after `_goal_allows`; wakes still go, so a pilot hears a
card stopped; `_flush_goal_starts` asks again), goal **auto Review & merge**
(`_goal_merge_picks`: each press opens a reviewer on a branch in a project that
is already conflicting) and `start_when_planned` (`_auto_start_after_refine`
enqueues the card instead of dispatching it, so it waits wearing the reason and
Resume's drain starts it). Not held: a person's Start, START HERE, a drop
into In progress, `start_project` (its first card starts; the rest queue and
are held), Refine, the person's own Review & merge, MERGE and Fix, the
maintenance chores and the daily analytics review. Nothing running is stopped.
**The trip is a hold decided before a start, never a refusal**: it is never
raised from `_slot_refusal`, `dispatch.guard` or `_dispatch_card_locked`, where a
refusal would dequeue the card or refuse a person's press.

**One seam.** Every automatic start asks `BobDaemon._auto_start_hold(root,
cards=None, unmerged=None) -> str` (empty when free). The trip is its first
rung and its words win. Then: more than `merge_trip.WAITING_MOST` (4) of the
project's cards waiting to merge (in the line, or reviewed and not yet landed)
hold that project; a landing of Dark Army's own checkout holds every project
only while its main or Mac app tests run, to keep the Mac clear for them.
Those two end by themselves and never hold a person's Start. A later rung goes after them, never inline at a
call site. It reads `self._merge_trips`, one dict
**replaced, never mutated**, with no git and no file read, so the executor's
decisions and the snapshot's decoration may call it freely.

**Which tests a merge runs.** While a landing is under way, each full board
pass reads the test line's two holder lines (`suite_line.merge_run`, only
`front` runs whose process lives) just before it decides the queue
(`_merge_tests_drifted`). Main and Mac app tests hold, and the card's words
name them; a merge that only waits for its turn, or runs its iPhone tests,
holds nothing, so waiting cards start on that pass. A minute with no run
after main or Mac app tests (`BETWEEN_SUITES_SECONDS`) still counts as
testing, ended at once by the iPhone run. Doubt means paused: an unreadable
line, or a merge check that names no kind. Not covered: the seconds between a
run beginning and the next look, and the host's second chance, which takes no
turn in the line. **The way back** needs no rebuild: in the Flags window
(Shift-Command-F) a person presses New flag, names it
`pause-starts-whole-merge`, switches it on and leaves projects and audiences
empty; every merge under way then holds again.

**The reason.** `_decorate_card_for_snapshot` sets a queued card's
`queue_reason` last (after the load ceiling and the dependency sentence) while
the drain is on: `Queued — paused since 3 of the last 5 merges in this project
stopped. Dark Army starts it by itself once those cards have merged and fewer
than 3 of the last 5 merges are stops, or press Resume on the board, or press
Start yourself.` The first count is the number of cause cards, so it does not
move with the window. It never begins with the plan gate's two refusals, which
both clients match by prefix.

**Needs you and the board.** `/api/state["board"]["merge_trips"]` lists each
paused project: `{root, project, tripped_at, bad, window, cards: [{id, title,
state}], line}`; the `line` is the daemon's sentence, drawn verbatim, and the
list changes only on a trip, a counted result or the pause's end (no clock in
it). The line names the cause cards and says what is still waited for: the
cards still to merge, the count of stops, or that only Resume ends it, for a
deleted card (which wins) or one Dark Army did not merge itself. A cause card
the published list no longer holds is read off the store before it is called
deleted, and reads `merged` once it is in `landed`. Each trip is one
Needs you entry, wire kind `merge_trip` (LOOK AT, raw value after
`review_picks`), subject `p:<root>`, dismissable and fingerprinted on the root
and the whole second of `tripped_at` (`inbox_ack.merge_trip_material`), so a
dismissed entry returns only with a new trip. It routes and does not answer:
on the Mac it opens that project on the board, under a line of the window's
banners (`WindowBanners`) with **Resume**; on the phone it pushes the project's screen, where
the same line and a **Resume** button (behind `merge_trip_resume_writable`,
absent-never-inert) sit. No buzz, no Live Activity.

**Resume.** `board_merge_trip_resume` with one field, `root`: on
`BOARD_ACTIONS` (loopback, `X-Bob-Token`), `LAN_ACTIONS`, `REMOTE_ACTIONS` and
`_LAN_BOARD`, handled above the `no card_id` line, and on `BOT_NEVER_ACTIONS`:
Resume is pressed by a person, never by an agent with a Write grant.
`MergeTripMixin.resume_merge_trip(root)` refuses in words an empty root
(`RESUME_NO_ROOT_REFUSAL`) or a project that is not paused
(`RESUME_NOT_TRIPPED_REFUSAL`, 409), else empties the window (so the same old
stops cannot pause it again straight away; an automatic end does not empty
it), saves, logs `merge_trip_resumed`, publishes and drains the queue at
once.

**The file.** `~/.dark-army/merge-trip.json` (`paths.MERGE_TRIP_PATH`, in
`_PRIVATE_FILES`; not in the nightly backup, since losing it only forgets a
pause), written with `atomic_write_json` on the executor under a lock and read
at start beside the review-merge state, so a paused project stays paused across
a restart and remembers which cause cards have landed (`landed`; an older build
ignores the key, stays paused until Resume and drops it on its next save, and
the first full pass of a newer build restores it from the board). Roots and
card ids, never a title; at most 64 roots,
the least recently active dropped (a paused one last); a missing key reads as
its default, an unknown key is ignored, a damaged file reads empty. An older
build ignores it, and prunes a `p:` row from `inbox-acks.json`.

**Measured.** Diary kinds `merge_trip`, `merge_trip_resumed` (a person's
press) and `merge_trip_healed` (by itself) map to `merge_trip_raised` (`count`,
`state`), `merge_trip_resumed` and `merge_trip_healed` (each
`duration_seconds`, `count`): numbers and enums only.

## The merge train

Finished cards that wait to land go in together (27 Dec 2026,
`daemon_merge_train.py`, `MergeTrainMixin`), where the project is side by side
and while the flag `merge-one-by-one` is off. **Only the landing is shared**:
each card keeps its own press, reviewer, verdict and rounds, because one
reviewer reading ten unrelated cards reads each of them worse. Nobody chooses
the cards, and no landing waits for more of them: they gather while the one
before runs.

**Coupling.** The first SHIP in the line lands as always, in its own folder.
Once its merge commit stands on main's tip, the other waiting SHIPs are merged
on top in the line's order (`_train_couple`), each with its own ordinary
`Merge card/<id8>` commit, at most `TRAIN_MOST` (8, because a red check runs its failed
tests once per card). One landing check runs, on the last commit; main moves
once, to it; each card is recorded merged on its own commit, folder and branch
cleared as after a landing alone. Every reader of history sees cards merged one
after another.

**Who rides.** Only a card already pressed and shipped, at its reviewed tip,
through the landing's own gate, with a clean folder. One with a hold, an open
decision, a one-way verdict, a running goal or an unmerged card it waits for
that is not aboard lands alone, as it did (`_train_refusal_sync`; the first
card is asked too), and so does a joined group. A
card related to one aboard waits; one with something related landed since its
review leaves for its second look at once. A clash with a card aboard is
undone. All of these keep their place and are sooner or later first, where
the single card's rules apply. The rules are asked again before main moves.

**Red.** The landing check (`DARK_ARMY_LANDS_ON` is main's tip) says which
commit is at fault. The host's failed tests (`BLAME_MOST`) run again alone, in
one turn of the queue, on the last commit and then on each before it, oldest
first: the first they fail on is the one (`tools/train_blame.py`). A red Mac or
iPhone suite is its one card's that touches the app; of several, each lands
alone next. The card at fault is stopped as any red card and starts its own
next round, with a copy of the log. The others go back to the line and land on
**one more whole run**: that they pass without it is proved by nothing less.
A failure that blames nobody is tried once more together, then each card lands
alone. So every red train loses a card or splits, and none goes round for ever.

**Otherwise.** A busy queue, a timeout or main moving counts for the first
card alone, its passed review kept as described above; the others go back
uncounted. Every SHIP aboard is in `landing` before the check starts, so a
restart takes each back, and one already on main is recorded merged.
`card_merged` and `merge_check_ran` carry `train`, the cards that landed or
were tested together.

## Several cards as one review

For cards that change the **same** code and would otherwise be reviewed one
after another. Unrelated cards need no joining (*The merge train*).


`dark_army_review_merge` with `card_ids` (two to four,
`merges.MAX_BATCH_MERGE`) and an optional `reason` joins finished cards of one
project: one branch, one reviewer, one run of the landing checks and one move
of main (`daemon_review_batch.py`, `ReviewBatchMixin`). One id is the ordinary
press. Only the Chief Agent and a Lead reach it (`_may_review_merge`); no
client has a button.

**Where.** Only where the project is side by side (Dark Army's own checkout
with its managed landing check), and while the feature flag
`merge-one-by-one` is off (unknown reads off). The flag stops new groups,
never one already combined or reviewed. Each card must be Done and pass
the single card's gate, with no stop, conflict or failed check, no STOP for
its present tip, no decision or hand check open, no running goal, no stored
one-way SHIP, nobody's hold (an open item of the person's queue naming the
card, or a coordination record whose brief starts `Hold the merge:`) and every
card it waits for merged or joined with it. A refusal names the first broken
rule and the card, and joins nothing; every rule is judged before a finished
assistant's terminal is closed, and again after. The rules are asked again
before the reviewer opens and before main moves.

**One entry in the line.** The group rides the line as its first card (cards
waited for come first): only that card is in the line, the consults, the
pending SHIPs and the landings, so places, rounds, the usage-limit repeat and
the restart are the single card's. It takes the oldest place its cards held
and counts as its most urgent card; two groups or cards are related when any
pair of their cards is. The other cards read the first card's line "Reviewed
together with …", and every other verb on them is refused
(`merges.REVIEW_BATCH_MEMBER_REFUSAL`). Taking one card out of the line takes
that card only; with one left it is an ordinary press again. While the group
is being combined, and once its reviewer is open, taking a card out is refused.

**Combining.** At the reviewer's start a branch `review-batch/<token8>` is cut
at main's tip with a folder `.worktrees/card-<token8>`, and each card's tip is
merged into it (`Card: <id>`, `Batch: <token8>`). A card that clashes goes
back to the line alone, in its own place, with a note naming the files, and
so does every card that waits for it. A group is marked combined only once
every merge is in: until then its folder and branch are saved as ones to
remove, so a restart or a failed setup script combines again from the start
in a fresh folder. A live group's branch, or one still to be removed, is not
a loose branch on the Worktrees read, and a live folder is refused to
`remove_worktree`. A deleted first card leaves the rest joined.

**One reviewer, one answer.** `dispatch.review_batch_prompt` asks for
`VERDICT: SHIP` then, per card, `CARD <id8>` and that card's form, or
`VERDICT: STOP` with `AT FAULT: <id8> — <why>` lines. Fix commits end
`Repairs: <id8>`. Each card records its own verdict at its own tip with its
own rubric and door. A form missing a card or a field merges nothing: one
repeat, then the group is taken apart. The answering terminal is closed
either way, and no second reviewer opens while a session is inside the
group's folder.

**One landing.** The group goes through the single card's
`_merge_commit_and_move`: subject `Merge batch/<token8>: <n> cards`, one
`merge_body` per card, and `_merge_checkout_gate` stays the only fast-forward.
The group branch must still be at the reviewed tip, at the start, before the
merge commit and at the last look, and must hold every card's joined commit
(a rebuilt branch takes the group apart). Then each card is recorded merged
only when main holds both its joined commit and its branch's present tip,
else it is blocked; a failure recording one is logged and never stops the
next. The deploy read lists every card a `Merge batch/` commit names on its
`Card:` lines, read in a second `-z` call for those commits alone.

**When it does not land.**

- A card blamed, or refused on its own, leaves with the reason; the rest are
  combined again for a short next round, inside `REVIEW_MERGE_MAX_ROUNDS`. An
  old group branch holding `Repairs:` commits for a card that stays is kept
  and named to the next reviewer.
- A STOP blaming nobody, two answers with no usable verdict, or checks still
  red after the rounds take the group apart: each card back in the line in its
  own place, `alone`, which bars joining it until a new press.
- A busy test queue three times, a folder or branch in the way, a changed
  landing script or a timeout stops every card with the same words.
- Main moving, or a related landing, is another round or another landing, as
  for one card.

A SHIP the group wrote and did not land is cleared from its cards: it judged
the joined work, never one branch. A group found in no stage for 60 seconds
is taken apart. A retired folder is removed in a task of its own, one at a
time, as a card's is (crew output brought home first, never `--force`); its
branch stays, and shows on the Worktrees read, when it holds the reviewer's
own commits that main does not. Groups are saved in `review-merge.json`
(`batches`, `batch_cleanup`, `batch_forget`); an
unreadable group falls back to single entries, and an older build ignores the
keys.

**Measured.** `review_batch_started` (`cards`, `by`, `from_line`),
`review_batch_ended` (`outcome`, `cards`, `left`, `rounds`) and `batch` on
`card_merged`.

## Several finished cards merge one after another

The daemon lists every card's side folder across the enrolled projects with a
plain status (the `worktrees` read) and has one verb that lands several
finished cards on main in a row (`board_merge_batch`, 3 Oct 2026). Neither
client has a Worktrees page: the phone's project screen draws its
project's rows from the read, and no client sends the batch or DELETE; both
verbs stay on the API. **There is no
second merge engine.** The batch calls `_merge_start`, the gate-and-record half
split out of `merge_card` (which stays byte-identical in behaviour), and awaits
`_merge_card_task` inline: every folder, merge commit, check, fast-forward and
release is the single card's.

**The verb** (`board_merge_batch` on `BOARD_ACTIONS`, both phone tuples and
`_LAN_BOARD`, keyed on `card_ids` and `expected_tips`, comma-joined and
positional: `_merge_pairs` refuses a duplicate or a length mismatch, which the
deduping `_card_ids` could not) is `merge_cards(pairs)`. Refusals in order:
board closed, no cards, more than `board.MAX_BATCH_CARDS` (8), a batch already
running (`BATCH_RUNNING_REFUSAL`). Each card is then gated at the press
(`is_tip`, `_merge_gate_sync` with its busy rungs, `_merging_refusal`); a
failing card is **skipped and named** and nothing is written to it
(`start_cards`' rule). The reply is `merges.batch_report`; with nothing left it
is a 409. The survivors are held in `_merge_batch` (`{token, queue, tips,
total}`, memory only, replaced and never mutated) and `_merge_batch_task`
merges them in list order. The batch is sent by `post`, never banked.

**The queued rung.** A card in the queue publishes the snapshot-only
`merge_state` `queued` (like `merging`, never stored, outside `STATES`) with
`merge_line` "Waiting its turn to merge — n of m in this batch."; `merge_offered`
is false (`_merging_refusal` answers `MERGE_QUEUED_REFUSAL`); `_merge_hold`
holds its folder so the release defers. The panel draws the line through its
existing `merge_line` path and `CardMerge` is untouched (`queued` is outside
`openStates`). **A card leaves the queue before its own gate runs**, or it
would refuse itself.

**Each turn re-gates.** The task waits (one second at a time, up to
`BATCH_WAIT_SECONDS`) while another card of the project merges, then runs
`_merge_start` with the card's tip: a moved branch records `blocked` with
`TIP_CHANGED_REFUSAL`, a card dragged out of Done writes nothing (`record_merge`
only writes a Done card), a conflict or red check is recorded by the engine
and the batch carries on. Fix is per row, the card screen's own verb. A
restart mid-batch drops the remaining queue: those cards lose `queued` and stay
Done and mergeable, and the running merge recovers by the engine's own restart
rules. Rebuild & restart refuses in words while any merge or batch runs
(`REBUILD_MERGING_REFUSAL`), so only a crash or a quit cuts a batch short.

**The read** (`worktrees`, loopback `GET /api/worktrees` behind the desk token,
and the sealed kind on both doors, a read in neither action tuple) is on demand
only — never `state()`, a flush, SSE, the poll or the widget. `_worktrees_sync`
runs on the executor under `_worktrees_lock`: per enrolled git root one trunk
read, per card row `argv_status` (uncommitted count, a failure reads as dirty),
`argv_tip` and `argv_ahead_behind`, bounded by `_git_blocking`; directories
under `.worktrees/` no card names are listed as read-only `no_card` (a symbolic
link is skipped, no git). The rule, in order, is `worktree_list.status_for`: no
card, merging, queued, merged, conflict / checks failed / merge stopped,
working (not Done, live, or a dirty folder), waiting (the gate's own words),
nothing to merge, work done. `mergeable` needs a clean folder, a tip and no
gate refusal. Rows are bounded by `MAX_ROWS` and `PAGE_MAX_BYTES`; `folder` is
relative, so no absolute path rides the page. A card that landed within the last 24 hours (`MERGED_LISTED_SECONDS`) stays listed as Merged, with no git call and no tick, though its folder and branch are cleared; a row whose trunk, tip or count could not be read is `unreadable` ("Could not read", the failure words as its line, `ahead` -1, never mergeable). A recorded branch that no longer exists is not a failed read: with its merge commit on the trunk (`Merge card/<id8>:` or git's `Merge branch '<branch>'`, `merges.argv_landed`) the row is Merged, merged by hand (`LANDED_LINE`); otherwise it is `gone`, "Nothing left to merge". A read asked for while one runs waits for ONE follow-up read shared by everyone who arrived meanwhile, so no page predates its caller's change and at most one thread waits on the lock. **Already merged is never offered** (15 Nov 2026). `ahead == 0` with a
readable tip is `nothing`, which is not in `worktree_list.MERGEABLE`: the row
is never `mergeable`. The read hands such a card to
`_record_nothing_to_merge`, which — on the loop, card re-read, still Done,
no merge state, no hold, branch tip equal to the one read — records it
`merged` with `ALREADY_MERGED_NOTE`, the branch backfill's own path, so the
card stops offering MERGE and Review & merge. The batch gate
(`merge_cards`) refuses such a card in words (`NOTHING_TO_MERGE_REFUSAL`) and
records it the same way, and so does a single Review & merge press
(`_nothing_to_merge_sync`, after the gate, before any reviewer): a branch
with nothing ahead of the trunk, or a branch and folder both gone whose
`review_tip` is on the trunk, is recorded merged and answered
`NOTHING_TO_MERGE_REFUSAL` — no reviewer is sent to an empty branch, where
it could only say STOP. A gone branch with no reviewed tip on the trunk is
never recorded merged on a guess. **Uncommitted work is not "nothing"** (21
Dec 2026): an empty branch beside a folder holding uncommitted files (or one
`git status` cannot read) is never recorded merged — Review & merge and the
batch answer `UNCOMMITTED_WORK_REFUSAL`, and the dependency look skips it.
**A stale merged mark yields to new commits**: at a press (never the
snapshot's cached read, which runs no git), `_merge_gate_sync` refuses
`merged` only when the branch has nothing ahead of the trunk
(`_branch_ahead_sync`, false on any failed read); Review & merge lifts a
stale mark before its reviewer starts. Rows carry `removable` and `behind` (commits the
trunk has that the branch lacks; -1 where not read).

**DELETE a leftover folder** (`board_worktree_remove` on `BOARD_ACTIONS`, both
phone tuples and `_LAN_BOARD`; marker `worktree_remove_writable`; keyed on
`card_id`, or on `folder` + `project` label for a `no_card` folder; handled
above the `card_id` check) is `remove_worktree`. Allowed for a Done card whose
branch tip is part of the trunk (or whose branch is gone) and for a folder no
card names; all decided again as it fires: path strictly under
`<enrolled root>/.worktrees/` (`worktrees.inside`) and not a link, a leaf name
only, git lists it as a work tree (a detached orphan's HEAD must be on the
trunk), no live session inside, no merge, batch, helper, start-up, consult,
spawn receipt or queued release (`_removal_busy`), no batch sibling still
open, the card in Done and not running, the release's crew-output and pack-copy
safeguards, then `_release_still_safe`. `git worktree remove` runs **without
`--force`**; when git refuses the answer is `REMOVE_KEPT_REFUSAL` and the
folder stays. Afterwards the branch goes only when contained in the trunk
(`_merge_delete_branch`: old-value-guarded `update-ref -d`, nothing has it
checked out), then `clear_worktree(branch=True)`; an orphan's branch is never
touched.
