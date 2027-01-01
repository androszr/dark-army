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
| `pack` | Agent pack | the ledger row's `last_result` starts `ok` (detail `Synced`, plus the kept-files note, never the rest of the text after `ok; `); `n/a` on Dark Army's own checkout | `pack_ledger.entry` |

A failed git read is `unknown`, never `pass`. `compose` writes every sentence
a client draws: the `line` (`READY 5 of 7 · missing: merge check, knowledge
notes`), each item's `detail` and its one-line `fix` (at most 140 characters).
Both clients draw them verbatim and re-derive nothing; a client draws an item
by its `label`, never by a switch on `key`.

## A remote is optional, and one click away

A project with no `origin` passes the remote item. When the person wants
one, **Settings ▸ Projects ▸ the project ▸ Make a private GitHub
repository**, the **Also make a private GitHub repository** box in the
Enrol chooser (remembered), or Lead Agents' `dark_army_create_project`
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
  a time, at most one in flight. It takes the chore turn (`_chore_turn`,
  which the timer's scratch sweep also takes) around the measuring hop only,
  and reads `began` inside it (`docs/machine-load.md`). The goal card's decoration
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
  (`CardWindowView.readinessBlock`, not a `CardSections` section); the
  phone draws the line on the board row and the rows above its START bar.
- `enrollment.readiness` (`{available, roots: [...]}`, filtered to enrolled
  roots, rides the phone's sealed picture too) feeds Settings, then
  Projects, then the project, then Readiness. A root with no entry reads
  "Not measured yet".
- An older daemon sends none of these; every client decodes with defaults.

## Hard rules: enforced or only asked for

A project's instruction files say "never" and "always"; this section is the
contract for telling the person which of those sentences anything enforces.
It **reports and adds no enforcement**, warns and never gates: nothing in
`dispatch.py` reads it (a test greps for `hard_rules`), Start, autopilot,
schedules and Start when planned all run whatever the count says.

- **Sources** (`hard_rules.py`, pure, stdlib only; the daemon hands it
  texts): the root's `CLAUDE.md`, `AGENTS.md` and `.claude/agents/*.md`
  (at most 40 files, 256 KB each), plus `LAUNCH_PROMPT_RULES`, the hard rules
  Dark Army's own start prompts state (source label *Dark Army's start
  prompts*; a test keeps each one's words in `dispatch.py`). "Never merge
  into trunk" is not listed: the merge-fix run itself runs `git merge`.
- **Extraction**: fenced code is skipped, wrapped lines of a paragraph or
  bullet are joined, sentences split on `. ` before a capital, and a
  sentence is a rule when it holds `never`, `always`, `must`, `must not`,
  `do not` or `don't` (400 rules at most; text clamped to 240 characters;
  exact duplicates dropped, first source wins). A line carrying
  `<!-- judgment -->` marks its sentences as left to judgement on purpose.
- **Subjects**, conservative: when unsure a phrase is an action the rule is
  left to judgement, never counted as a gap. A subject is a backticked
  command (first word `git`, `rm`, `curl`, `pytest`, ...); a backticked
  *file path* only with an access verb (delete, remove, write, edit, read,
  kill, overwrite, cat ...) in the sentence, or a test file; and plain-word
  git verbs (`commit`, `push`, `tag`, `stash`, `reset --hard`, `checkout`,
  `restore`, `force-push`, delete a branch) when the sentence says `git`, or
  with a "never" word names two or more of them ("Never commit, push, tag").
  Never subjects: markdown and skill pointers, slash commands, `$VAR` paths,
  bare directories (`tests/`), anything under 3 characters. A rule with no
  "never" or "must not" whose subjects nothing covers is a thing to do, not
  to stop, and reads as judgement.
- **Classification**, no model asked. Each subject is covered by the first
  of deny, ask, hook, ci; the rule is **enforced only when every subject is
  covered** (its kind is the strongest of them). One uncovered subject makes
  it `prose`, and `how` says "Partly: ...; nothing stops ...".

  | `kind` | When a subject is covered by |
  |---|---|
  | `judgment` | the marker, no subject, or a thing to do nothing covers |
  | `deny` | a `permissions.deny` row (`deny_covers`) |
  | `ask` | an `ask` row, when no settings file is `bypassPermissions` |
  | `hook` | a command subject, on word boundaries, in a `PreToolUse` or `Stop` hook's command or the in-root script it names; Dark Army's own notify hook never counts |
  | `ci` | for a rule with no negator only (a prohibition is never enforced by a workflow that runs the command): the subject on word boundaries in a `run:` command of `.github/workflows/*.yml` (never `paths:` filters, triggers or step names), or a present test file whose runner a `run:` runs |
  | `prose` | a prohibition with a subject, not fully covered: **only asked for** |

  Settings read: `<root>/.claude/settings.json`, `settings.local.json` and
  `~/.claude/settings.json` (the one file read outside a root). False comfort
  is the worst failure, so matching is literal and conservative.
  The files are walked only when a rule names a test file, and the walk
  stops once every named file is found.
- **Measured** in `_measure_readiness`'s executor pass, so the cadence, the
  cache and `readiness.same` are the score's own. The summary rides the
  readiness summary as its **`rules` key**, not an eighth item: `score`,
  `total`, `warn` and `line` are unchanged. The list is cached beside it
  (`_hard_rules_by_root`, replaced never mutated) and served by
  `GET /api/hard-rules?root=` (desk token only, loopback only, never on
  `SESSION_READS` or a sealed door, never a scan: a dict lookup). An
  unmeasured root marks itself stale and answers `available: false`.
- **Where it shows**: Settings, Projects, a project, *Hard rules · N rules
  are only asked for · ...* (a press opens the Library's *Hard rules* there); the goal card's
  tile and card window under the readiness line; the card window's and the
  composer's Start when planned tick; Settings, This Mac, Night maintenance for Dark
  Army's own checkout. Every sentence is the daemon's `line`; the panel
  counts nothing and chooses amber from `prose_only` only. The page is
  the Library's (`docs/panel-window-contract.md`, *The Library*).
- **Measured anonymously**: `hard_rules_opened` (panel; `via`, `prose_only`)
  and `hard_rules_counted` (daemon; counts and `own_checkout`), never a word.

## An ask row that also stops reading

A row under `permissions.ask` wins over every permission already given, so one
that names a script anywhere (`Bash(*check_loop.py *)`) stops the commands
that only look at it. `ask_rows.py` holds the matcher and the check (three
byte copies); `daemon_ask_rule.py` counts and tells.

**How a row matches** (measured 31 Dec 2026, Claude Code 2.1.352;
`host/tests/fixtures/ask_rows_measured.json`):

- A chain is matched step by step (`;`, `&&`, `||`, `|`, `&`, a new line,
  `( )`, `{ }`, `if`, `for`, `$( )`, backticks). A row never spans two steps.
- Comments, here-document bodies and redirects are not matched; quoted words
  are. `*` is the only wildcard; extra spaces and tabs count as one.
- `NAME *` needs something after it when the row has a second `*`; with that
  one `*` the bare command matches too.
- A row is also matched after `V=1`, `env`, `timeout 5`, `nohup`, `nice`,
  `stdbuf`, `time`, `command`, `exec`, `xargs` and `!`, and with a program's
  full path cut to its name. Nothing looks inside `bash -c "..."`.
- Not measured, so unknown: other wrappers, `:*` after an inner `*`, managed
  settings, rows passed with `--settings`. Unknown says nothing.

**What counts.** Only a Claude `Bash` ask. A row that starts with `*` guards a
name (its last piece of three characters or more, never a flag). The
person's own `~/.claude/settings.json` rows are not counted, and a command
that feeds an interpreter (`cat x.py | python3`, `| xargs python3`, `| bash`)
counts nothing. An ask counts for that name
when the row caught it and every step it caught only looks (`only_reads`, a
closed list), so a row that stops the real run is never reported. A rule about
a secret is left alone. Counts are per project (all its card folders
together) and local day, in memory.

**The notice.** At the third, one `⚠` line to the Chief Agent
(`chief.ask_rule_line`), work for a Lead and no question for the person; once
a day per rule, remembered in `chief-lines.json` (`ask_rules_told`). A row is
quoted only in plain characters, and no command's words are quoted, logged or
sent. Event: `ask_rule_named`.

**Kinds.** `secret`; `tool` (a device, publishing, deleting or spending word,
in the row or the found path, or no script of the project); `script` (a `.py` file of the project). Only a
`script` that is not executable gets narrower rows: the seven that start with
the program, offered only while each old row by itself stops a plain python
run, every tried way of running it still asks and no reading or test command
does.

**The check.** `ask_rows.py check [--before FILE]` tries the settings rows;
`plan <file>` tries the rows on a plan's `Ask row:` lines (preflight runs it).
A wide `script` row is a BLOCK where it is new in `settings.json` (a
`settings.local.json` row only ever warns); a wide `tool` row is a WARN.
`--before` takes the earlier settings file (`git show <commit>:.claude/settings.json`
piped to `--before -`): the script starts no program itself, and an empty or
unreadable text is a BLOCK, never "nothing new".
Settings ▸ Projects says how many script rows are wide after a pack sync.

**The repair route.** The rule itself is Step 1, changed with Read and Edit,
which such a row does not stop; it counts from the next command. In a card
folder first `git update-index --no-skip-worktree .claude/settings.json`.
Until then no command names the script. Dark Army answers no prompt and
writes no project's rules.

**Limits.** The narrower rows are proven against a list, not against every way
of running a file (`uv run`, `perl`, `find -exec`, `/usr/bin/env python3`
and `sudo` asked under the wide row and would not under the narrower), and a
command piped into an interpreter other than python, bash, sh, zsh or perl
still counts as a look; and a script can spend or publish without its name saying so: read
what it does first. A cut command is judged on the steps seen whole.
