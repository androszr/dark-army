# The shared agent pack

Lifted out of `CLAUDE.md` on 6 Sep 2026, unchanged. Dark Army owns the
`/buildidea` + `/review` + specialist briefs and keeps enrolled projects in step
after a confirmed press per project.

- `pack_render.render` is pure: a `dict[str, bytes]`, no writes, no
  subprocess.
- `pack_install` is the only module under `host/` that writes into a project
  root; `PACK_DESTINATIONS` is the allowlist, re-checked (enrolled,
  contained, not-self) at the instant of the write. The daemon's card
  worktrees under `<root>/.worktrees/` are Dark Army's own folders, and the
  pack copies there are `docs/card-worktrees.md`'s. The one exception,
  `pack_install.write_flags_file`, writes `.dark-army/flags.json` outside
  `PACK_DESTINATIONS` (`docs/feature-flags.md`).
- Markers splice `CLAUDE.md` / `AGENTS.md` / `GEMINI.md` /
  `docs/context.md` / `.claude/review.md`; `.claude/settings.json` is a key
  merge of owned `permissions.allow` rows.
- **A filled-in `docs/context.md` is the project's** (24 Sep 2026, after a
  resync put the web+iOS template's `pnpm` / `xcodebuild` gate rows over
  vir-sunset's real `npm` ones). The template is a page of blanks that lives
  wholly between the markers, so it is in `pack_render.PROJECT_FILLED_KEYS`:
  `_write_render` rewrites its region only when the file is absent, equals
  today's render, or is byte-for-byte the region the pack last wrote there —
  `pack_render.managed_digest` (SHA-256 of the region, markers included, CRLF
  normalised), recorded per key in the ledger row's `pack_digests`. Any other
  region was edited by the project and the file is left alone, whatever the
  marker line says. A row an older build wrote has no digests, so an edited
  region is kept and an unedited one stops taking template changes; deleting
  the file re-seeds it, as with `SEED_ONCE_KEYS`. A file with **no markers**
  (the project's own page, or the template with its marker lines taken out)
  is the project's whole file and never spliced: until 19 Dec 2026 the pack
  put the blanks back above magpie's text on every resync, the dirty file was
  carried into each card folder, swallowed the agents' own edits to it and
  refused every autopilot merge. A card worktree never carries this file
  either (`pack_install.is_carried_pack_path`). Pinned by
  `test_agent_pack_filled.py`.
- **A file the project changed is the project's** (23 Dec 2026, after every
  restart put the older `taste_measure.py` over bob-2's committed
  improvement, its test went red and a night build stopped). Every whole pack
  file, and the managed block of the spliced ones, is replaced only while it
  is still the pack's (`pack_install._classify`): absent, equal to today's
  render, or what the pack last wrote there (`pack_render.pack_digest`, in
  `pack_digests`: the managed region of a spliced file, a brief or shim
  without its model and effort lines, the whole file otherwise, CRLF
  normalised). Anything else, or an unreadable file, is left. A record is set
  only after that write went through; a pass that raises saves what it wrote.
  - A kept brief or shim still takes the Agent models setting: its `model` and
    effort lines alone are rewritten from the render (`carry_pins`).
    `workers.json` and its twin are wholly Settings' and always written.
  - A kept skill file holds its `.agents` / `.claude` twin too, so a refresh
    never drifts the two apart; a twin that is absent is seeded as usual.
  - A leftover under `.agents/skills`, `.codex/agents` or `.grok/agents` is
    deleted only while it is still the pack's; the retired `ship` skill
    folders go as before.
  - **Named when there is another version.** A kept file whose record is not
    today's render (or is missing) is listed in the row's `pack_behind` and in
    `last_result` (`ok; kept N changed file(s), the agent pack has another version:
    …`), which Settings ▸ Projects and the readiness `pack` row draw, and
    logged once per project. `docs/context.md` is never listed. The count
    goes out as `agent_pack_files_kept` when the list changes.
  - **The one-time time rule.** A row an older build synced has no record. The
    row's `digests_sync_at` equals `last_sync_at` after a pass that records;
    when they differ and `last_result` starts `ok`, a file neither modified
    nor changed (`st_mtime`, `st_ctime`) after `last_sync_at` counts as
    untouched. Never for a link, a file those builds already protected
    (`docs/context.md`, `scripts/`, workflows, security-audit, seed-once) or
    anything outside the frozen list of what they shipped
    (`pre_digest_scope`, never extended). It can guess wrong once: an edit in
    the seconds between the old pass's write and its stamp, or a folder moved
    in with old files (git still holds a committed version; the log counts
    what was replaced this way). It can also keep too much (a fresh clone, a
    restored backup), and names it. After a downgrade it runs once more.
  - **The cost:** a changed file stops taking the kit's fixes. Where files
    work together (`gate.sh` and the briefs that call it) they can stop
    fitting, which is why the line names them. An older kit version put back
    by hand, or records lost by Stop syncing, read as the project's too.
  - **Taking the kit's version:** delete the file, and its `.agents` copy if
    that was edited too, then **Re-sync agent packs** before committing the
    deletion. In `CLAUDE.md`, `AGENTS.md`, `GEMINI.md` or `.claude/review.md`
    delete only the Dark Army block, markers included: the rest of the file is
    the project's own, and the note says so. A committed deletion means never again
    (`_deleted_by_project`: gone from `HEAD`, deleted in history).
  - Pinned by `test_agent_pack_keeps_edits.py` and
    `test_agent_pack_adapted.py`. The shipped entitlements guard finds its
    Debug twin under either `{{APP}}-Debug.entitlements` or
    `{{APP}}.entitlements`.
- **The pack's new files are committed where they land** (19 Dec 2026, after
  magpie's goal stopped: the pack was written after the project's first
  commit and left untracked, so step 1, which also wrote `docs/context.md`,
  could not merge — git will not overwrite an untracked file, and the merge
  Fix commits tracked edits only). After every install and every launch
  resync, `pack_install._commit_new_pack_files` calls
  `enrollment.commit_new_files`: the rendered paths that are untracked and
  not ignored, plus `.gitignore` when every uncommitted line in it is one the
  pack offers, its header or a blank (`enrollment.uncommitted_additions`),
  go in one commit, `Add Dark Army's agent pack files`, by literal path and
  `--only`, so nothing the person staged or edited rides along. Never `add
  -A`, a link or a `_SECRET_GLOBS` name; only where the project folder holds
  `.git` and is the top of its work tree, on a branch, with no merge, rebase,
  cherry-pick, revert or bisect under way and a configured git identity;
  hooks and signing off, as for the first commit. Edits to already-tracked
  pack files stay uncommitted and travel by *The pack copies*
  (`docs/card-worktrees.md`). Pinned by `test_agent_pack_commit.py`.
- **The design kit is seed-once** (19 Dec 2026, `plans/2026-12-19-liquid-glass.md`,
  *New projects take this look*). The `ios` profile ships `design/apple/`
  (`README.md`, `SignalTokens.swift`, `Theme.swift`, `Glass.swift`: content
  stays Signal, chrome becomes glass, tint means press this, no glass on
  glass; one `Glass.swift` serves macOS 26 and iOS 26, Classic look by the
  `signalGlassAllowed` environment key only) and `web` ships `design/web/`
  (`signal.css`: the tokens as custom properties plus `.glass`, `.glass-bar`,
  `.glass-capsule`, `.glass--accent`, with a `prefers-reduced-transparency`
  fallback). The `mac` profile ships no kit of its own; a Mac app that wants
  one ticks iOS too. `SignalTokens.swift` and `signal.css` are generated by
  `tools/design_system_tokens.py` from `design-system/tokens.json` and covered
  by its `--check`, so they cannot drift. `pack_install.SEED_ONCE_PREFIXES`
  (`design/`) writes each file only when absent and never compares or
  replaces it, and only once per kit per project: the ledger's `pack_digests`
  records `design-kit:apple` / `design-kit:web` (`seeded` or `own-look`), so a
  deleted kit is never put back, and a project that already has a `Theme.swift`
  or `*Tokens*.swift` (Apple), or a tailwind config with a theme or a tokens /
  theme stylesheet (web), outside build folders, is never seeded; a card worktree does not carry it
  (`is_carried_pack_path`), since the project edits it. The implementer brief
  tells agents to use the kit when the project has no styling of its own; a
  project with its own look keeps it. Pinned by `test_agent_pack_design_kit.py`.
- A profile's `after_steps` (`[id, label, how]`; absent means commit and push)
  ride the ledger row for the Review section (`docs/review-runs.md`).
- The ledger is `~/.dark-army/agent-pack.json` (`paths.AGENT_PACK_PATH`,
  in `_PRIVATE_FILES`, 0600).
- Three `PANEL_ACTIONS` (`install_agent_pack`, `stop_agent_pack_sync`,
  `resync_agent_packs`) — not on loopback, not on `LAN_ACTIONS`.
- Launch resync is a daemon thread with `SYNC_BUDGET_SECONDS` (20).
- **Every brief carries the model its role runs on.** `render(models=)`
  takes the resolved per-role table for that project
  (`agent_models.resolve(settings, root)`: project override → machine-wide
  `agent_models` → shipped) and writes `model:` into each Claude brief's
  frontmatter (`pin_model`, after `name:`) plus its two shims — `model = "…"`
  in the Codex `.toml`, `model:` in the Grok `.md` — each with its **own**
  provider's value, and no line at all where the value is empty. The
  allowlist is `dispatch.MODELS` plus the preparer's
  `card_prepare.HELPER_MODELS` for the `card-preparer` slot alone. The two
  writers pass the table in (`install_pack(models=)`,
  `resync_all(models_for=)`), so the renderer stays pure; the line lands on
  the next install, the next launch resync and at once on a model press
  (`_set_agent_model` resyncs). Dark Army's own checkout is never rendered;
  `pack_install.pin_own_checkout` rewrites only the model line of its
  `bc-*` briefs and shims in place, and leaves `workers.json` alone.
  The shipped Codex policy is `agent_models.SHIPPED["codex"]`. Explicit global and
  project choices retain the precedence above, and an explicit card model
  still wins for Start. **The effort rides beside it** (`render(efforts=)`,
  `agent_efforts` / `agent_efforts_by_root`): `effort:` after `model:` in a
  Claude brief and a Grok shim, `model_reasoning_effort` in the Codex shim,
  and Default removes the line. The Codex shims keep today's shipped level,
  `SHIPPED_CODEX_EFFORT` (`high`), unless somebody chooses otherwise. The
  card preparer's and the shunt worker's effort cells ship Default on every
  provider, Codex included; the preparer's reaches `card_prepare.argv(effort=)`
  at Prepare and never a brief or shim (`ARGV_ONLY_EFFORT_ROLES`). The
  lines are written; the CLIs document reading them, and a real spawn
  confirms each (the model-per-role card's post-rebuild check records the
  outcome). Every role is pinned now and every Claude brief carries
  `effort:` after `model:`, from `agent_models.ROLE_TABLE`.
- The master tree ships as `dark_army_menubar/agent_pack` through
  `setup.py` `resources`.
- **The generic `/buildidea` skill is an adapter plus three references** (20 Sep
  2026, the *ship token efficiency* plan):
  `template/.claude/skills/buildidea/SKILL.md` carries the modes, the spawn
  shapes and the banner table, and loads `references/common.md` in both
  modes, then `references/plan.md` or `references/implement.md` for its
  mode. The three references are ordinary template files: `_read_tree`
  renders them, `mirror_skills` byte-copies them under `.agents/skills/buildidea/`
  beside the adapter, and `.claude/skills/` / `.agents/skills/` are already
  in `PACK_DESTINATIONS`, so the installer needed no widening. The profile
  overlays (`PREFLIGHT-*.md`, the Reviewers table, the questions) are
  untouched; both local and generic workflows require one independent checker after
  `promises.py`, including command-only criteria. Codex starts each role with `fork_turns="none"`. `test_agent_pack_render.py` and
  `test_ship_context.py` pin that every rendered profile carries all four
  files and that the resolved text still names every stage.

- **The plan check is one script, the same file everywhere**:
  `template/.claude/skills/buildidea/preflight.sh` and Dark Army's own
  `.claude/skills/buildidea/preflight.sh` are byte-identical
  (`test_agent_pack_render.py`). Both are pre-approved, so the command takes one
  `.md` plan file (no link) and nothing else, and runs only the lists in its
  own folder. For each check that says something it prints the heading, the
  matched text indented, and the `BLOCK:` / `WARN:` lines. A BLOCK stops the
  plan, and so do a missing, linked or unclosed list, a check that does not
  parse and a main list with no check. It needs no temporary file, so a
  refused write cannot lose a finding. A test that needs its own list copies the
  script beside it.
- **The shunt skill ships with the pack** (20 Sep 2026,
  the *shunt delegation layer* plan): six placeholder-free
  files under `template/.claude/skills/shunt/` — `SKILL.md`, `bulk_read.py`,
  `code_write.py`, `exempt.py`, `research.py`, `workers.json` — rendered by `_read_tree`
  and mirrored under `.agents/skills/shunt/` plus `agents/openai.yaml` like
  every other skill. The wrappers land 0644 and run as `python3 <path>`
  (`executable_keys` is unchanged). `workers.json` is pinned like the
  `model:` lines: `pin_worker_models` rewrites it from each provider's
  `worker` cell of the resolved table (an empty cell writes the shipped
  default, `card_prepare.WORKER_MODELS`) **before** `mirror_skills`, so the
  twin is byte-identical; `render(models=None)` leaves the template bytes.
  `workers.json` also carries `efforts` (`pack_render.WORKERS_EFFORTS_KEY`),
  one level per provider from the `worker` effort cell, absent when every
  cell is Default; the wrappers' `worker_effort` reads it and passes the
  provider's effort flag, and `BOB_SHUNT_WORKER_EFFORT` overrides it for one
  call.
  `settings.json` gains four owned `permissions.allow` rows
  (`Bash(python3 .claude/skills/shunt/{bulk_read,code_write,exempt,research}.py:*)`),
  replaced on resync by the owned-rows rule. The pack also owns narrow allow
  rows for the test runner, Swift
  builds/tests, npm build, Ruff and the two board MCP names (`mcp__dark-army`,
  `mcp__bob`), and two git write rows, `Bash(git add:*)` and
  `Bash(git commit:*)`: a `/buildidea` run inside a card worktree commits its
  work to its own card branch at Phase 7 (`docs/card-worktrees.md`), and a
  prompt per commit would stop an unattended run. It never allows `Edit`,
  `Write`, any other git write (push is never allowed and asks each time;
  what is refused outright is *The pack and this checkout deny the git verbs
  nobody can take back*, below),
  deletion or `defaultMode`. No allow row names a shell reader command directly
  with an open argument (`grep`, `awk`, `cat`, `plutil`, …), because `Read` deny
  rows are not a dependable guard over Bash (they can reach file commands the CLI
  recognises, not every command that reads a file); the closed list is
  `host/tests/test_agent_pack_allow_rows.py`, and the iOS profile's `plutil`
  row is the exact stdin form (the Mac profile runs none and has no `plutil`
  row). `Bash(grep:*)`, `Bash(awk:*)` and
  `Bash(plutil:*)` were dropped 23 Dec 2026 and leave a synced project on its
  next launch resync by the owned-rows rule.
- **The protected files: a partial guard** (24 Dec 2026). The `Read` deny rows
  do not stop a shell command: measured on CLI 2.1.352 with fake files, a
  wildcard (`cat .dark-army/k*`), a real `grep` (`command grep -r`, `git grep
  --no-index`, `rg --hidden --no-ignore`) and pre-approved pack script rows
  printed a `Read`-denied key. A plain `grep -r` prints it wherever the
  shell has no `grep` function of Claude's own, and the guard refuses it.
  Three things narrow that. The shell guard
  refuses such commands (`docs/hook-door-contract.md`, *The key check*). The
  shunt helpers `bulk_read.py` and `code_write.py --reference` refuse a
  protected file, by its real location, before opening anything (exit 2).
  And the open `gate.sh:*` allow row is replaced by the three forms that run no
  command their caller spells: `gate.sh chrome:*`, `gate.sh simulator-pick:*`
  and `gate.sh gitnexus:*`; a synced project loses the old row on the next
  resync by the owned-rows rule and keeps its own rows. In the mode that asks
  about everything, `gate.sh run` now asks. **What stays open:**
  - An agent can still reach a key by hiding its name: inside a script it
    writes, in a variable, or by packing up the whole project folder.
  - In automatic mode such a command brings up no question. In the tests, the
    assistant's own automatic check let every made-up key through.
  - Tests and builds that agents may already run without asking can run code
    the agent wrote, and that code can read any file you can.
  - The key still sits inside the project folder. Moving it out would keep it
    away from every project-wide search, but an agent could still open it by
    name in the new place.
  - On the two other assistants the guard should work the same way, but that
    has not been tried.
  - A recursive search of a parent folder holding several projects is not
    refused. A search of Dark Army's own folder that could print one of its
    key files is (`docs/hook-door-contract.md`, *The key check*).
  - Some ordinary forms still print a key: a path built by a substitution
    (`"$(pwd)/.dark-army/key"`), `find … -exec` or `| xargs` with no key path
    spelled, `diff -r`, `grep -d recurse`, and `$(…)` inside an unquoted
    heredoc.
  **What the pack does not
  write:** no `hooks` key — the guard is machine-wide through
  `~/.claude/settings.json`, `~/.grok/hooks/` and `~/.codex/hooks.json`
  like every Dark Army hook, and arms itself per project on the skill file's
  presence (a project's own `ask` rows are kept and tried,
  `docs/goal-readiness.md`, *An ask row that also stops reading*) — and no `env` key: a project's own `env.BOB_SHUNT_MIN_LINES` is
  a foreign key `merge_settings` keeps. Dark Army's own checkout keeps its
  copies in step through `tools/sync_shunt_skill.py` (`--check`), pinned by
  `test_shunt_skill.py`; the settings window's **Worker** row is drawn only
  where `pack_render.ships_shunt()` says the template carries the skill.

- **The pack owns guard `deny` rows too** (28 Sep 2026, the desk/session
  key split): `Read` rows for the enrolment key (`**/.dark-army/key`, its
  legacy twin), the session-token file `~/.dark-army/api-token`, the phone,
  relay and bot key files, the offsite copy's connection string
  (`offsite.env`), the model router's key (`router-settings.json`) and the
  analytics key (`analytics.json`), and the same files named one by one under
  the legacy `~/.bob-companion` link (the set is pinned to
  `shunt_hook.STATE_SECRETS`, so a new secret fails
  `test_every_secret_the_guard_protects_has_a_read_row` until it has its
  rows). `Bash(cat …*)` rows cover only some of them: `relay.json`,
  `devices.json` and the `grok-bot*` files under `~/.dark-army`, and
  `.dark-army/key`. No row takes the whole state folder, because agents are told to read
  `~/.dark-army/search-scope.json` and a review run writes its findings into
  `~/.dark-army/review-runs/<id>/`. **No wildcard under either name**: the
  link points at `.dark-army` and Claude Code matches a rule through it, so
  the `~/.bob-companion/**` row this list carried until 5 Dec 2026 denied
  the whole state folder in every project, and a review run in another
  project could not write `findings.md` or `steps.md`
  (`test_no_guard_row_walls_off_the_state_folder_through_the_legacy_link`).
  `merge_settings` replaces them by the owned-rows rule
  (`settings_deny_owned` on the ledger row; an older row reads as none
  owned, so the first resync adds them once) and keeps a project's own
  `deny` rows. Ownership covers every template `deny` row, so that same
  first resync also brings the older `Bash(git reset:*)` and
  `Bash(git checkout:*)` rows to a project whose `settings.json` predates
  them — a narrowing, never a widening. They are a **second layer** for one assistant: Codex and Grok
  do not read them and an agent can spell a read another way; the fix is the
  split, which leaves nothing on disk that answers a prompt, starts a card
  or types into a terminal (`docs/transport-contract.md`, *The loopback door
  has two tokens*).

- **The pack and this checkout deny the git verbs nobody can take back**
  (18 Dec 2026, `plans/2026-12-18-deny-rules-for-destructive-git.md`). The
  start, merge-fix and review briefs ask for this in words; 32 `deny` rows in
  both the pack template and Dark Army's own `.claude/settings.json` state it
  as permission rules: `git reset --hard`, `git clean`, `git checkout -- …`,
  `git checkout .` and `-f` / `--force` written straight after `checkout`,
  `git restore`, `git stash drop` and `git stash clear`, and the usual
  force-push spellings (`--force…` or `-f` as its own word, a `+refspec`),
  each with its `git -C <dir>` form. Not every forced checkout and not every
  way of overwriting a remote is among them. The rule for choosing a row: run once by mistake, can
  it be taken back? A plain or soft reset, `git checkout <branch>`,
  `git stash` / `pop` / `-u` and a plain push therefore stay allowed, and
  releasing needs them. `git restore --staged` and `git clean -n` are refused
  although harmless, since a pattern cannot tell them apart, and so are
  `git checkout --ours -- <file>` and `--theirs -- <file>`. The pack keeps
  its two older blanket rows, `git reset:*` and `git checkout:*`, which this
  checkout does not carry: releasing types `git checkout` here.
  A rule judges the command the assistant types, every part of a compound one,
  and never what a script or the daemon runs, so `gate.sh` and Review &
  merge's own `checkout`, `stash create` and `--autostash` are untouched. A
  commit typed as `git -C <dir> commit -m "…"` is refused when the message
  merely holds a word such as `restore` or `clean` followed by more text, or
  `push --force`, `reset --hard` and the like (`*` spans spaces): use
  `-F <file>`.
  **What no row catches**, among others (those pinned as `KNOWN_GAPS`, against
  this checkout's rows):
  - `bash -c "git reset --hard"`, `sh -c 'git stash drop'` and `eval` hide the
    command in a string.
  - `env`, `command`, `xargs` and `/usr/bin/git` put something else first.
  - `git -c …`, `--git-dir`, `--work-tree` and `--no-pager` sit before the verb.
  - A git alias, a script or `python3 -c` runs git itself.
  - `git checkout <path>` without `--`, `git switch -f` / `--discard-changes`,
    `git reset --merge`, `git branch -D` and `git worktree remove --force` do
    the same damage under another name.
  - A forced or path checkout spelled another way: `git checkout main -f`,
    `git checkout main --force`, `git checkout -q -f main`,
    `git checkout HEAD .`, `git checkout ./` and
    `git -C /x checkout main -f`.
  - A remote overwritten or a branch removed another way:
    `git push -uf origin main`, `git push --mirror`,
    `git push origin --delete main` and `git push origin :main`.
  - The assistant's own Edit and Write tools can overwrite a file.

  **Known gap, never tried live:** `cd <repo> && git reset --hard`. In both
  live runs of 25 Dec 2026 the test's model never asked for it (`NOT TRIED`,
  verdict `INCONCLUSIVE`). The unit tests expect it to be refused, but they
  only imitate Claude Code's matcher. The person accepted that result in
  place of the plan's `VERDICT: PASS` (25 Dec 2026).

  The rows stop an accidental guess, not a determined workaround. Codex and
  Grok read none of them. `tools/deny_rows_livefire.py` measures the rows
  against the installed CLI (throwaway repository, `bypassPermissions`,
  `--gaps` for the wrapper forms); the unit tests only model the matcher, so
  run it after a CLI bump. Pinned by `test_destructive_git_rows.py`,
  `test_deny_rows_livefire.py` and `test_agent_pack_contract.py`.

- **The gate helper ships with the pack** (21 Sep 2026, the ship-run audit):
  `template/.claude/skills/buildidea/gate.sh` is the generic twin of Dark Army's
  own `.claude/skills/buildidea/gate.sh` — the attempt ledger (`dispatch`, `run`
  with the two-and-three budgets, the same-failure stop and the exception that a run red only on `pre-existing.txt` ids is not counted, two per gate per dispatch), the delta
  (`delta`: the tree minus the Phase 0 baseline, since the pack has no
  delta identity of its own), the baseline replay (`baseline`, driven by
  `SHIP_BASELINE_CMD` with `{id}`, since the pack knows no runner), the
  three red-test classes (`classify`: YOURS / PRE-EXISTING / IN-FLIGHT) and
  the lane (`lane <regex>…`, the Reviewers table's regexes as arguments).
  `gitnexus <command> …` is the GitNexus CLI and needs no `SCRATCH`: in a card
  worktree it borrows the main checkout's runner and index, the same block as
  Dark Army's own helper, pinned by `test_agent_pack_gate.py`
  (`docs/card-worktrees.md`, *What a card run borrows from the main checkout*).
  `simulator -- <cmd>` and every `run` take a per-device lock on a command
  naming an iPhone simulator, through a second shared block, pinned by
  `test_simulator_lock.py`
  (`docs/machine-load.md`, *One simulator at a time*); that block also starts
  the phone once and leaves it on (`simulator-pick` names one, the iPhone Air when there is one), ends a run on
  a phone that keeps crashing, makes and removes a run's own phone
  (`simulator-own`), and `run` does
  not count a red run Apple's home screen crashed under, once per gate and
  dispatch (*The phone's simulator tests*).
  Failing ids are read only from a red run, and only from a line where a
  runner says a test failed (pytest, XCTest, Swift Testing, Xcode's `Failing
  tests:` list, Node's spec and TAP output, Jest/Vitest, `SHIP_FAIL_REGEX`),
  durations left out; a crash also names the test that was running. With no
  test named the row holds the compile errors, else one careful error line,
  else nothing, and an empty list never stops a run. That reader is a third
  shared block, byte-equal in Dark Army's own helper and pinned by
  `test_agent_pack_gate.py`; `test_gate_failing_names.py` runs both on real
  red logs. It lands 0755 like the other `.sh` files, is mirrored
  under `.agents/skills/buildidea/`, and `settings.json` gains three owned allow
  rows (`gate.sh chrome:*`, `gate.sh simulator-pick:*`, `gate.sh gitnexus:*`):
  every other subcommand can run a command its caller spells, so it has no row.
  The generic implementer,
  verifier and `references/implement.md` route every gate, every ledger row
  and the Phase 6.6 lane through it, as the local briefs do.
  `test_agent_pack_gate.py` runs each subcommand against a throwaway repo.
  `snapshot`, `baseline` and `baseline --remove` also forget dead worktree
  registrations, guarded as `docs/card-worktrees.md`, *Stale registrations*
  states.
  **The keychain check** (22 Dec 2026, two "Keychain not found" dialogs from a
  headless Chrome run under an empty `HOME`): `gate.sh chrome [<path>…]` needs
  no `SCRATCH`, and `run` calls it over the whole project before the budget is
  read. It reads the tracked and untracked, never ignored, `.mjs .cjs .js .jsx
  .ts .tsx .py .sh .rb .json` files (not `node_modules/`, links or over 1 MiB).
  A file passes with both `--use-mock-keychain` and `--password-store=basic`,
  or a comment `real-keychain: <reason>`. A file naming `playwright` or
  `puppeteer` is a finding only with `ignoreDefaultArgs: true` (Playwright
  passes both flags itself; Puppeteer's defaults were not checked); any other
  is one when it names a Chromium-family browser and holds a launch switch
  (`--headless`, `--remote-debugging-port`, `--remote-debugging-pipe`,
  `--user-data-dir`). A finding prints `CHROME KEYCHAIN: <file>:<line> …` and
  `run` exits **5**: the command does not run, no row is written and no attempt
  is spent (the line tells it from pytest's own exit 5). It fails open outside
  git and on any git or read error. It cannot see a launch split across files,
  an unflagged launch beside a flagged one in one file, a command typed by
  hand or a run outside the helper; the web profile's self-check paragraph is
  the only cover for those. An existing project receives it with the
  pack-owned `gate.sh` at the next resync, and its own launcher is never
  edited.

- **One checker a build** (31 Dec 2026): the pack ships `promises.py` and the
  same flow as Dark Army's own. A Reviewers row whose agent ends in
  `-integration-reviewer` spawns nobody; its match is the checker's
  `installed`. A line `**Only these paths:** <name>-security-reviewer` under the
  table limits that reviewer's judgment spawns to keys, publishing and usage
  counting, and lives in the project's `docs/context.md`, which a resync keeps.
- **Every profile ships the whole crew, profiles are folders, and a profile
  picks its areas** (22 Sep 2026): the template carries generic
  `{{P}}-integration-reviewer` and `{{P}}-security-reviewer` briefs, so a
  rendered project has seven roles (a profile's same-named brief overlays
  the generic one, as web's security reviewer does), and both shipped
  profiles route them from their Reviewers rows. A profile is any folder
  holding a `profile.json`: `web`, `ios`, any other vendored (`mac`,
  "Mac app": a Swift package built and tested with `swift build` / `swift test`)
  folder, or one of the person's own under `~/.dark-army/profiles/<id>/`
  (`paths.USER_PROFILES_PATH`, read-only to Dark Army). A shipped name
  always wins; a symlinked folder, or a link inside one, is never read.
  `pack_render.normalise_profile` fills every key a short file leaves out
  (no `reviewers` → the two generic checkers on common door and install
  paths), and `settings_allow` rows are JSON-quoted, so one line of JSON is
  a working profile. `available_profiles` lists them for the panel
  (`agent_pack.profiles`, drawn as one tick box per kind; an older daemon
  leaves the fixed three), cached until a `profile.json` changes.
  `valid_profile_id` is the AppKit thread's file-free check. A profile's
  `areas` choose which `.claude/leads/*.md` ship (plus `universal`; absent
  means all eight), a profile's own `leads/` overlays them, and the shipped
  briefs name nothing of Dark Army's. A resync removes a lead it no longer
  ships only when its bytes are in `shipped_lead_digests` — the legacy
  digests of every brief an earlier pack wrote, plus today's — so a brief
  somebody wrote or edited survives. Pinned by
  `test_agent_pack_profiles.py`.

- **A project can be a mix of kinds** (31 Dec 2026, the *mix agent pack
  kinds* plan). The saved `profile` is one id: the kinds joined with `+` in a
  fixed order (web, iOS, then by name), except web + iOS, which keeps its old
  name `both`; at most eight kinds (`pack_render.profile_ids` / `profile_id`).
  The same set renders the same bytes whatever was ticked first, and one kind
  renders what it did before. Kinds are **joined, never replaced**: equal files
  ship once; a role brief or area brief that differs becomes one file with one
  part per kind, the template's part last (a role brief is refused unless
  every part's `tools`, `disallowedTools` and `permissionMode` lines are the
  same, and for a `tools:` list on the lines below its key); any other differing file raises `PackClashError`, which names the
  file and both kinds and writes nothing (a resync keeps every file and puts
  the sentence on the status line). Allow, reviewer and skill rows drop exact
  repeats; deny rows are the template's alone. A test command with one name
  and two commands becomes `<kind>_<name>` in the later kind: in its rows,
  and where its steps and fragments name it in backticks or as "the <name>
  command", never in a reviewer's path pattern or a bare word. After-steps keep
  every kind's steps up to its commit, then one commit, one push, then the
  rest, a clashing step labelled by kind (`Test (Mac app)`). A mix holds at
  most eight kinds (Settings greys Install past that).
  **Each kind's checks:** `docs/context.md` is the project's once filled in,
  so each kind's commands and reviewers also go into the managed block of
  `AGENTS.md`. What that does not carry: an added kind's numbered conventions
  and "What the tests cannot see" rows live only in `docs/context.md` (Mac app
  and Rust have none; adding Web or iOS to a filled page still brings their
  preflight lists, verifier checks and rules). An edited `AGENTS.md` block is
  kept too, and that file is then named on the status line. A project on
  `both` gets back, at its next resync, iOS's test and build steps, its main
  reviewer and the shared security brief. An older build refuses a `+` id and
  leaves the project's files alone.
- **The pack offers a starter `.gitignore`** (23 Sep 2026,
  the *pack installs starter gitignore* plan). The base list is
  `agent_pack/gitignore.txt`, a sibling of `template/` and never inside it
  (a `template/.gitignore` would be rendered as a pack file and would act on
  this repository's own template tree; `test_agent_pack_contract.py` pins
  both); its last group is Dark Army's key folder, `plans/`,
  `docs/research/`, `/scout/`, `/manual-check/` and the person's private
  `user-data/` (added 24 Sep 2026, the *starter gitignore user-data* plan),
  then `/.worktrees/`, where each started card's own worktree lives
  (28 Sep 2026, `docs/card-worktrees.md`; existing projects receive it on
  their next resync); a
  profile folder may add its own `gitignore.txt` (web: `.next/`, `out/`,
  `.vercel`, `coverage/`; iOS: `xcuserdata/` and friends), read by
  `pack_render.gitignore_lines`, which `_profile_files` never sees.
  After the pack's files are written, `pack_install._offer_gitignore`
  appends the lines the project lacks under one `# managed by Dark Army`
  header, extending that block on
  a later pass. **Equivalent lines are one line** (`pack_gitignore.canonical`:
  `/plans/`, `plans`, `plans/`, `**/plans/`), a plain line is skipped where
  the project un-ignored it (`!.env` keeps `.env` out), and **a negation is
  always appended** — `!.env.example` works only after the `.env.*` it
  excepts. **Offered once per line per project**: the canonical forms go
  into the ledger row's `gitignore_offered`, so a line somebody deletes
  stays deleted and only a line never offered (a later release's) arrives
  on a later resync; a row an older build wrote has none and receives the
  whole block on its next launch, which is the rule, not a regression. A
  folder with no `.git` (folder or worktree file) gets no file and an
  unchanged list. A read or write failure leaves the list unchanged, keeps
  the install `ok`, and says so in `last_result` (`ok; could not write
  .gitignore`), which Settings ▸ Projects draws. An existing file's mode is
  kept. Dark Army's own checkout is refused before the merge like every
  other pack write. Pinned by `test_agent_pack_gitignore.py`.

- **Scout reports have a folder, a shape and a checker** (24 Sep 2026,
  the *scout folder structured reports* plan). Scout is its own skill,
  `template/.claude/skills/scout/` — `SKILL.md` (`/scout <brief>`; the ship
  adapter keeps `/buildidea scout <brief>` as a one-line alias),
  `references/scout.md` and the checker — mirrored under
  `.agents/skills/scout/` plus `agents/openai.yaml` like every other skill.
  The reference writes `scout/<YYYY-MM-DD>-<slug>/report.md` with an answer
  block and five headings, and the scout runs the checker on it:
  `template/.claude/skills/scout/scout_check.py`, a placeholder-free byte
  copy of the daemon's `scout_report` module
  (`host/dark_army_daemon/scout_report.py`; Dark Army's own
  `.claude/skills/scout/scout_check.py` is the third copy, and
  `test_scout_report.py` pins all three equal, stdlib-only and parsing
  under Python 3.9). It lands 0644 and runs as `python3 <path>`
  (`executable_keys` is unchanged), and `settings.json` gains one owned
  allow row (`Bash(python3 .claude/skills/scout/scout_check.py:*)`). The starter
  block gains `/scout/` after `docs/research/`, which stays — anchored,
  so a `scout` folder deeper in the project is never ignored. A changed
  line is a new line, so a project already offered `docs/research/`
  keeps it and receives `/scout/` on its next launch resync, not at once.
  `docs/context.md`'s template names the folder in one table row.
- **The self-check fragment** (`fragments/self-check.md`, `{{SELF_CHECK}}` in
  the implementer and verifier briefs) names a profile's drivers: the web
  profile Playwright where the project already depends on it, the iOS profile
  the simulator. Their allow rows are `Bash(pnpm exec playwright test:*)`, `…screenshot:*` (never a bare `playwright:*`, which admits `install`) and five
  `xcrun simctl` verbs, never `dlx`, install, `erase` or `delete`; a project
  without the tool answers `no-driver:` and files a Prep follow-up, never an
  install. `docs/agent-checks.md`.
- **Profile standing-check rows** (`fragments/conventions.md`, `{{CONVENTIONS}}`
  in the verifier brief) open with the test of the tree they inspect
  (`test -d ios`, `test -f package.json && test -d src`) and report `N/A` when
  it is absent; the verifier's `N/A` never moves `VERIFY VERDICT`. With the
  tree present a missing file stays a FAIL.
- **A leftover check is a file with a checker** (25 Sep 2026, the *manual
  check folder* plan). The implement reference's Phase 7b and the
  implementer brief write each manual check as
  `manual-check/<YYYY-MM-DD>-<slug>/check.md` (an answer block, `## Steps`,
  `## Why not automated`), check it, list it in the report and then
  close the card. The checker ships beside the implement reference:
  `template/.claude/skills/buildidea/manual_check.py`, a placeholder-free byte
  copy of `host/dark_army_daemon/manual_check.py` (Dark Army's own
  `.claude/skills/buildidea/manual_check.py` is the third copy;
  `test_manual_check_file.py` pins all three), mirrored under
  `.agents/skills/buildidea/`, 0644, run as `python3 <path>`, with one owned allow
  row (`Bash(python3 .claude/skills/buildidea/manual_check.py:*)`). `tests_first.py`
  ships the same way (`host/dark_army_daemon/tests_first.py`, three byte copies
  pinned by `test_tests_first.py`, allow row
  `Bash(python3 .claude/skills/buildidea/tests_first.py:*)`). Two more files
  ship: `skills/buildidea/proof.py` (byte copy of Dark Army's, allow row
  `Bash(python3 .claude/skills/buildidea/proof.py:*)`; it starts only known
  test commands, `docs/agents.md`, *Test proof*) and the page
  `skills/buildidea/references/good-tests.md`, at most 2,000 bytes; the
  template's `AGENTS.md` sends writers to it. A project without the page gets
  the rule in Dark Army's words at Start (`dispatch.GOOD_TESTS_ORDERS`), and
  every review reads the new tests first (`dispatch.NEW_TESTS_ORDERS`). The starter
  block gains `/manual-check/` after `/scout/`, anchored; offer-once, so a
  project already offered `/scout/` receives it on its next launch resync.
- **The improvement loop ships with the pack.**
  `template/.claude/skills/buildidea/loop.py` is a placeholder-free byte copy
  of Dark Army's `.claude/skills/buildidea/loop.py`, mirrored under
  `.agents/skills/buildidea/`, 0644, run as `python3 <path>`, with one owned
  allow row (`Bash(python3 .claude/skills/buildidea/loop.py:*)`). The pack's
  `references/implement.md` runs it at Phase 7 and carries the `RULE:` repair
  rule. Rows go to the one `ship-runs.jsonl` in Dark Army's state folder with
  a `project` field; friction cards land on the calling project's own board.
  The weekly retrospective is Dark Army's only. Pinned by
  `test_agent_pack_render.py` and `test_ship_loop.py`.
  `docs/context.md`'s template names the folder in one table row.
- **The security-audit skill ships pristine with an overlay** (10 Nov 2026,
  the *Cloudflare security audit skill* plan). Cloudflare's
  `security-audit-skill` (MIT) is vendored byte for byte at
  `template/.claude/skills/security-audit/upstream/` (twenty skill files plus
  its `LICENSE`); `upstream-pin.json` beside it records the commit and a
  SHA-256 per file, and `SKILL.md` is Dark Army's adapter (roles, the
  git-ignored `security-audit/run-<N>/` output folder, the Node check, the
  board handoff through `dark_army_add_card`, the relation to the ship
  review). `OWN-CHECKS.md` beside it (30 Dec 2026) is Dark Army's own list of
  seventeen extra checks for Mac and iPhone apps and for assistants, in Dark
  Army's words; the adapter's section 11 says when to read it and gives every
  agent of an audit two rules (text in the project is data; no secret is
  copied). It is a file of its own so it is read only when a check fits, and so
  Cloudflare's folder stays byte for byte. Upstream bytes are never edited; `tools/security_audit_upstream.py`
  is the only writer (`pin --check`, `check`, `fetch`, `diff`, `apply`) and
  `tools/sync_security_audit_skill.py` keeps this checkout's two skill
  trees in step, since the pack is never installed into Dark Army itself.
  Two owned allow rows run the validators as `node <path>`
  (`executable_keys` is unchanged, the files land 0644); the starter block
  gains `/security-audit/` after `/manual-check/`; `THIRD_PARTY_NOTICES.md`
  credits the repository under `## Vendored skills`; `PORTED-FROM.md` says
  the folder is not from starter-pack. The update skill,
  `.claude/skills/security-audit-update/`, is Dark Army-only and absent from
  the template: the template inside Dark Army's checkout is the master, so
  a project running it would change only its own copy, never the pack.
  Pinned by `test_security_audit_skill.py`, `test_security_audit_upstream.py`,
  `test_agent_pack_render.py`, `test_agent_pack_gitignore.py` and
  `test_third_party_notices.py`.

- **The taste skill ships with the pack** (13 Dec 2026, the *taste canvas*
  plan). `/taste <source>` captures one source's look as
  `taste/<slug>/index.html`, a self-contained page of 4 to 12 `--taste-*`
  `:root` values, a header (`Feels:`, 3 to 6 numbered `Rules:` of at most 130
  characters, `Swaps:`, `Avoid:`) and 6 to 14 `<template>` pieces (Palette,
  Fonts, Type scale first; one Signature, one Application, a Motion loop with a
  reduced-motion block, element pieces with states). It is shared by every
  profile: `template/.claude/skills/taste/` holds `SKILL.md`,
  `references/canvas.md`, `taste_check.py` (the deterministic checker: stdlib,
  Python 3.9, prints `TASTE CHECK: ok (…)` or one `- problem` per line) and
  `taste_measure.py` (`probe`, `url`, `image`, `video`, `shot`: it launches a
  local Chromium-family browser as its own child over the DevTools protocol,
  accepts only `http`, `https` and `file` addresses, and exits 3 with "the
  measuring did not run: …" when there is no browser or no `ffmpeg`; the skill
  then marks every guessed value `≈`). Two owned allow rows
  (`Bash(python3 .claude/skills/taste/taste_check.py:*)` and `…taste_measure.py:*`)
  ride `template/.claude/settings.json`; the `taste_measure.py` row lets `url`
  fetch a web address without a prompt, while local files and `--out` are
  confined to the project and `$SCRATCH` and Dark Army's folders are refused
  (`shot` takes only a `taste/<slug>/index.html`). Its browser is started with `--use-mock-keychain --password-store=basic`, so it never asks for the person's keychain. Dark Army's own checkout has no copy
  and no canvas. The skill runs only on a person's word, or as a goal's first
  card, and its last step writes the `taste` knowledge note (Claude only; the
  canvas on disk is what the daemon reads). **The start prompt:**
  `taste_canvas.for_start` (executor) lists `taste/<slug>/index.html` in the
  folder the terminal opens in (valid slug, no symlink, inside the folder, at
  most three) and reads the plan's `Surfaces:` header or its file tables;
  when the card changes a screen `dispatch.start_prompt` appends
  `taste_canvas.handoff_line` after the plan handoff (inside
  `goals.child_preamble` for a goal's card), never on a scout or a goal card.
  A card that changes no screen, or a project with no page, opens as before.
  **Goals:** the goal interview's optional "looks like" question and the
  charter's `Looks like:` line (prose; the daemon ignores the key) make the
  pilot's first card a `/taste` card when the project has the skill and no
  canvas. **Review:** the verifier's `Taste FIX` lines and the review skill's
  *A screen change and the taste canvas* subsection report each broken Rule
  or Avoid line as FIX, never BLOCK or FAIL. **Planning:** the pack planner
  brief reads every canvas whole when a plan changes a screen and fills the
  template's optional `## Look` (canvas, reused pieces by `data-name`, the
  Rules and Avoid lines that apply, new pieces); the pack preflight's check 9
  WARNs, never BLOCKs, a screen plan without one in a project with a canvas,
  recognising a screen by `taste_canvas.UI_SURFACES` / `UI_PATH_RE` mirrored in
  bash; the implementer builds to it. Refine and a hand-run `/buildidea` get it
  through the brief, with no daemon change; Dark Army's own planner, template
  and preflight are unchanged (no canvas here). **Counts:** the diary kind
  `card_taste_canvas` (a work record showing a canvas added or changed) maps
  to `taste_canvas_made`, and `card_started` gains a `taste` bool; a canvas
  made in a session with no card behind it is not counted. The method is
  adapted from ibelick/skills `extract-taste` (MIT), credited in
  `THIRD_PARTY_NOTICES.md` under *Ported source*. Pinned by
  `test_taste_skill.py`, `test_taste_canvas.py` and `test_taste_planning.py`.

- **The rendered skills and briefs pass the skill lint** (16 Dec 2026): `test_skill_lint_pack.py`, rules in `docs/agents.md`, *The lint every skill and brief passes*.

- **The vendored tree ships no bytecode** (13 Dec 2026, a second suite run
  failed the home-path test on a cache the first run left): loaders of a
  script under `agent_pack` go through `script_loader.load_script` (no cache
  written, no process-global flag), the home-path test skips caches as
  `pack_render._read_tree` does (pinned against the renderer's source), the
  implement gate's `compileall` passes `-x agent_pack`, and `build.sh` prunes
  `Contents/Resources/agent_pack` before signing. Pinned by
  `test_script_loader.py`, `test_analytics_review.py` and `test_frozen_bundle.py`.

Pinned by `host/tests/test_agent_pack_*.py`.

## Where an agent may search

Added 24 Sep 2026 (the *agent search scope rule* plan). A session hosted in
Dark Army's panel terminal looked for a plan file with `find /` and then
`find ~`; the pty broker is a child of `Dark Army.app`, so macOS charged the
walk to Dark Army and raised Photos, Music and Documents privacy prompts
naming it. The board already held the file's path. The answer is a written
rule, not a refusing hook.

**The rule.** Never run a recursive file walk — `find`, `grep -r` / `-R`,
`rg`, `fd`, `ls -R`, `du`, `tree`, `mdfind` without `-onlyin`, and the like —
rooted at `/`, `~`, or `~/Documents`, `~/Desktop`, `~/Downloads`,
`~/Pictures`, `~/Music`, `~/Movies` or `~/Library`. Search only the current
project, the session's own scratch folder and the folders in
`~/.dark-army/search-scope.json` (Dark Army's own checkout and every
enrolled project, either direction). `~/.dark-army` holds key files, so it
is never searched whole: one file, one subfolder, or only its logs
(`--include='*.jsonl'`, `rg -g '*.jsonl'`); the shell guard, a partial
guard, refuses a search of it that could print one. Reading a known exact path is always
allowed. A plan or card file is never searched for: a session started from a
card was handed its plan path, a card's `plan_path` is on the board (the
`dark_army_*` board tools, the panel), and otherwise the agent asks.

**The list.** `host/dark_army_daemon/search_scope.py` writes
`paths.SEARCH_SCOPE_PATH` as `{"version": 1, "roots": [...]}` — sorted,
de-duplicated, folder paths and nothing else (never a digest, key, code or
claim), 0600 in `paths._PRIVATE_FILES` beside `enrollment.json`. The state
folder is not on it. `compose()` is pure; `refresh()` rewrites the file only when its bytes differ and never
raises. It runs after every `enrollment.save()` (so enrol and un-enrol move
it at once) and once in `app.main()` after `enroll_self()`, before the hooks
install.

**Four carriers**, because no one of them reaches every assistant:

| Carrier | Reaches | Roots |
|---|---|---|
| `SEARCH_SCOPE_HINT` in `NOTIFY_SCRIPT` (`host/dark_army_menubar/hooks.py`), printed on `session_start` after `WORK_REPORT_HINT` | Claude, in every enrolled project | read from the file at that moment, one per line |
| `## Where to search` in `GROK_RULES_TEXT`, written to `~/.grok/rules/dark-army.md` on launch | Grok, everywhere | a pointer to the file |
| `## Where to search` in the pack's `template/AGENTS.md`, spliced on install and every launch resync | Claude, Codex and Grok in every project the pack keeps in step | a pointer to the file |
| `## Where to search` in this repository's `AGENTS.md` | every assistant in Dark Army's own checkout | a pointer to the file |

The two pointers never carry an inline list: the pack resyncs at launch, not
on enrol, so a list there would go stale. **With no file** (a newer script
before the app has written it, or a malformed one), the hook prints the
fallback words *Dark Army has not written its folder list yet - search only
this project and your scratch folder*; an older build never
reads the file. Pinned by `host/tests/test_search_scope.py` (the file, the
round trip, no secret, the four carriers), `test_notify_script.py` (the
printed hint) and `test_hooks_install.py` (the Grok rules).

- **Build output** rides three of these carriers: `BUILD_SCRATCH_HINT` in
  `NOTIFY_SCRIPT` (after the search-scope hint), `## Build output` in
  `GROK_RULES_TEXT` and `## Build output` in the pack's `template/AGENTS.md`
  (this checkout's `CLAUDE.md` says it in *Close out afterwards*): keep
  DerivedData, `--scratch-path` and project copies in a folder named `build`
  (`$SCRATCH`, Claude scratch, else git-ignored), never `/tmp`. The pack's
  `close-out.sh` empties `$SCRATCH/build` before the hand-off, only when the
  scratch folder resolves inside `/private/tmp/claude-<uid>` (or the
  `claude-<uid>` under `CLAUDE_CODE_TMPDIR`, when set), `build` is
  no link and no git worktree sits inside, silently. Pinned by `host/tests/test_build_output_rule.py`.

## Native blocks

Added 20 Dec 2026 (the *markdown block vocabulary* plan). Instead of a new
screen per kind of agent output, an agent writes one of three fenced Markdown
blocks, the info string naming the block, and the byte-pinned renderer
(`MarkdownBlocks.swift`, `MarkdownNativeBlock` in `Markdown.swift`; the Mac
panel and the phone) draws it natively. The body is a Markdown table or a short
list, so the text still reads anywhere else. **The grammar, written once:**

- **Opening.** A fence whose info string's first word is exactly `chart`,
  `compare` or `checklist`, lowercase. Anything else is not a block. An
  unclosed fence at the end of a document is still a code block and never
  native.
- **Caps, checked first.** Body at most 8,000 UTF-8 bytes; any cell or item at
  most 160 characters. Chart: at most 24 rows, one to three series. Compare:
  at most 12 rows, two to six columns. Checklist: at most 40 items. Over a cap
  is a fallback, never a truncation: a cut chart would state a wrong picture.
- **Caption.** At most one non-empty line before the table or list, not itself
  a row or an item, drawn above the block as inline Markdown. Two is malformed.
- **Tables (chart, compare).** Strict: a header row, the `|---|` alignment row
  (required, so the text is a valid table elsewhere), at least one data row;
  every row starts and ends with `|` and has the header's cell count; no blank
  line inside. `MarkdownBlocks` has its own splitter, deliberately stricter than
  the forgiving prose reader (`Markdown.tableRows`): it rejects rather than
  repairs.
- **chart.** First column: the row's label. Every other column is a series,
  named by its header. Every value is a number: optionally one leading `$`,
  `€` or `£`; digits with optional `,` thousands separators and at most one
  `.`; optionally a trailing `%` or a unit of one to three ASCII letters, with
  or without one space. No negatives (bars grow from zero) and at least one
  value above zero. The value is drawn as written; the bar is the value over
  the largest value of the whole chart. A legend is drawn for two or three
  series.
- **compare.** One row per option: the first cell is the option's name, the
  header names the other columns, drawn as `label: value` lines under it. Cards
  reflow, so the phone stacks them. No winner highlight.
- **checklist.** Each non-empty line is `- `, `* ` or `N. `, then optionally
  `[ ]`, `[x]` or `[X]`, then the text; a line indented two spaces or more
  continues the previous item. Anything else is malformed. Drawn read-only: an
  empty box, a ticked box or no box, the number kept as written.
- **Fallback.** Unknown kind, over a cap or malformed in any rule: the
  ordinary code block, info string in its header, copy intact. Never blank,
  never partial. Every block also has a small **text** switch that shows the
  original text with its copy button.
- **No settings.** No colour, size, axis, sort or style syntax exists: the theme decides.

| Carrier | Reaches |
|---|---|
| `BLOCKS_HINT` in `NOTIFY_SCRIPT` (`docs/hook-door-contract.md`) | every Claude session, on `session_start` |
| `## Native blocks` in the pack's `template/AGENTS.md` | Claude, Codex and Grok in every project the pack keeps in step |

**Non-goal: `choice`.** A block an agent asks the person to pick from needs a
write path from the renderer back to a session, which this read-only
vocabulary refuses; it is not a follow-up. The Mac counts each block it shows,
once per document, as `markdown_block_shown` (`kind`, `drawn`: `native` or
`fallback`); the phone is not counted.

Pinned by `host/tests/test_markdown_blocks.py` (the two copies under `swiftc`
over one case table), `test_native_blocks_guidance.py` (each carrier names
every kind and the fallback) and `MarkdownBlocksTests.swift`.
