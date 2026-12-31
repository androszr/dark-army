# Deploy

The board's **Deploy** group is the Mac's Ship panel (the box in the
Board's toolbar) and the phone's Ship page, where its press reads **Ship**. It lists, per project, what is merged to main but not yet on the
project's remote: the cards whose merge commit is unpushed, the other commits
beside them and the files nobody has committed. One press, **DEPLOY** on a
project or **DEPLOY ALL**, reviews it, fixes what the review finds, checks it
for secrets, commits and pushes. This is the long-form contract;
`docs/context-host.md`, `docs/context-panel.md` and `docs/review-runs.md`
point here. The plan is the 5 Dec 2026 Lead Agents build (no plan file:
built directly at the person's word).

## Not a column

A fast track's commit is listed like any merge, and a deploy is refused while
one is landing (`docs/fast-track.md`).

No card moves into Deploy and nothing is stored about it. A merged card stays
in Done (`merge_state == "merged"`) and is listed in Deploy too while its
merge commit is not on the remote. The group is the daemon's reading, drawn
verbatim; it is absent when nothing is unpushed and against an older Mac.

## The reading (`deploys.py`, `daemon_deploy.py`)

`_reconcile_deploy` is the executor's own guarded step beside
`_reconcile_review` on the full push. Passes are serialised (`_deploy_pass_lock`),
so an older pass never publishes over a newer one. It reads at most
`MAX_REFRESH_PER_PASS` (3) projects per pass, and reuses a reading for
`deploys.REFRESH_SECONDS` (20 s). A project whose newest run changed state or
whose setting changed (`_deploy_forget` marks it dirty) is read first and
keeps its old reading until the new one replaces it; a dirty mark the cap
did not reach waits for the next pass. Deploy all reads every project with
no reading before it chooses (`_reconcile_deploy(full=True)`). **A timed
refresh of an unmoved repository costs one `git status`**: when nothing
under `.git` moved since the last full reading (`git_fingerprint.py` — stat
stamps of `HEAD`, the ref folders, `packed-refs`, `FETCH_HEAD`, `config`,
taken before and after the reading and kept only when they agree) and the
loose-file count is the same, the reading is reused, up to
`deploys.REUSE_MAX_SECONDS` (300 s; it also names board cards, which the
fingerprint does not see). A dirty mark or a run's state change always
reads in full. Once `git status` has confirmed the count, it is trusted
for `deploys.STATUS_RECHECK_SECONDS` (60 s) while `.git` stays unmoved, so
most timed refreshes ask git nothing (`deploy.reading_reused_unasked`); an
uncommitted edit shows within that minute, a commit at the next pass. The CPU ledger measured ~300 git processes a minute from
this sweep before the reuse (`deploy.reading_reused` counts it now;
`test_deploy.py`, `test_git_fingerprint.py`). Per project, through
`_git_blocking`: the branch (`symbolic-ref`), `status --porcelain` (the loose
files), `remote -v`, the upstream, the tracking ref, and
`log --first-parent HEAD ^refs/remotes/<remote>/<branch>`. Without a tracking
ref, the log is `--not --remotes=<remote>`. `--first-parent` makes a card one
row, its merge commit (`Merge card/<id8>…: <title>` or git's
`Merge branch 'card/<id8>…'`). Each id8 is looked up with one
`BoardStore.cards_by_short_ids` read. **No network**: what is "on the remote"
is the last fetch's tracking ref.

The entry: `root, project, branch, remote, remote_url, visibility, ahead,
cards [{id, title, sha, at}], read_failed, other [{sha, subject}], more, changed, offered,
reason, run`. It lists at most `MAX_COMMITS` (200) commits, and `more` counts
the rest; a card two commits name is listed once, `at` is when it landed, and
a joint landing ("Land two finished cards together: <id8>, <id8>") names every
card. **A failed read is not an empty one**: when `remote -v`, the log, the
bodies or the card lookup fails, the entry says `read_failed`, is not reused,
is never judged by Live and never a 0 on the Map, whose *Ready for deploy* box
reads this same cache (`docs/fleet-map-contract.md`, *The road*). A project is listed while it has something unpushed or uncommitted,
while its deploy run is live, or for `SHOW_FINISHED_SECONDS` (15 min) after
that run finished. A live run makes the entry `offered: false` with
`BUSY_REFUSAL`; a finished run whose terminal is still open **and whose
session is still working or waiting on a person** (which `start_review`
refuses as busy) gives `TERMINAL_OPEN_REFUSAL`, read on the loop by
`_deploy_note_terminals` because the pty table is the loop's. A finished run
whose session is idle, sleeping or gone (or never bound) is *stale*: it holds
nothing — see the held run below. A
checkout on a branch other than the trunk is refused in words
(`NOT_TRUNK_REFUSAL`), and the check **fails closed**: when Dark Army cannot
name the trunk, only `main` or `master` is offered (`TRUNK_UNKNOWN_REFUSAL`).
A branch name that is not ref-safe (`safe_branch`) is refused before it
reaches a command (`UNSAFE_NAME_REFUSAL`).

It is published as `board.deploy` (`deploy_snapshot`, the last reading,
nothing computed on the snapshot path), with `deploy_writable` on
`_pipeline_writable()`.

A project with no remote at all is listed for that only once a `Merge card/`
commit exists: before that there is nothing to deploy and nowhere to send it.

## The remote and its visibility (the setting)

`deploy_remote_by_root` in `preferences.json` holds
`{root: {"remote": <git remote name or URL>, "public": bool}}`, and either
key may be absent. It is set in **Settings ▸ Projects ▸ <project> ▸ Deploy**:
**Set the remote…** asks for the name or URL, and the chips are **Private**,
**Public — stricter security check** and **Not said — checked as public**.
The panel sends `set_deploy_remote_root` on its stdin channel. The menu bar
cleans the value (`deploys.clean_remote`: never `-…`, no whitespace or
control character, a remote name, an `https/ssh/git/file` URL, an scp-style
`user@host:path` or an absolute path, at most 512 characters), stores it and
calls `set_deploy_remote`. A web address with a name, password or token before
its `@`, or an `ssh://` one with a password there (plain `git@` stays), is refused (`deploys.holds_secret`): Settings shows the address. One
kept by an older build still works and is drawn without that part. The startup feed is `set_deploy_remotes`.

Unset, the remote is **only** the remote the branch already tracks; with no
upstream the project is refused (`NO_UPSTREAM_REFUSAL`) — a Deploy press
never guesses a push target the person has not named. The resolved name must
pass `safe_name` (a remote named like an option or a shell word in
`.git/config` is refused). A set remote must be **one of the project's own git remotes**,
by name or by URL (credentials and a trailing `.git` ignored). Anything else
is `UNKNOWN_REMOTE_REFUSAL`, in words, with the URL redacted. Dark Army never
adds a remote to a project's git config.

**Published from a separate copy.** When the setting is a GitHub page
(`deploys.page_name`: `https://github.com/<owner>/<repo>` or
`git@github.com:<owner>/<repo>`, one trailing `/` or `.git` dropped, nothing
else) and the folder has **no remote at all**, the project is refused with
`SEPARATE_PAGE_REFUSAL`, which advises neither a repository nor
`git remote add`. The entry carries `page: "<owner>/<repo>"` (no other entry
has the key), which the Map draws
(`docs/fleet-map-contract.md`). Like a project with no remote, it stays out of
the Deploy section until a card has been merged. When `remote -v` failed, such
a project is refused with `REMOTES_UNREAD_REFUSAL` instead: no page, and it is
not kept out of the section.

**An address alone opens nothing.** When the setting matched a remote by its
address (it is not the remote's name) and the branch's upstream is not on that
remote, Deploy also needs `refs/remotes/<remote>/<branch>` to be an ancestor of
HEAD (`deploys.argv_holds_remote`); a missing ref or a failed command is
refused with `ADDRESS_ONLY_REFUSAL`, and the entry carries `address_only: true`
so the Map says so in its own words. It is asked only of a project otherwise
offered, and again by the fresh reading at the press. A plain push would only
be turned away in these cases, except into an empty repository; there, type the
remote's name. Every published URL goes through
`redact_url`: a scheme URL loses everything up to the last `@` before its
path (an unencoded `@` in a password included) and its query and fragment;
an scp-style `user@host:path` keeps its user only when it is `git`. The
settings sheet refuses a typed remote `clean_remote` would drop, in words
(`DeployRemoteSetting.problem`, pinned against `clean_remote`).

## The deploy run

`start_deploy(root)` takes a fresh reading and refuses in words unless the
project is `offered`. It then calls `start_review(root, "claude", [],
deploy=plan)`, so every launch rule is the review run's: the launcher switch,
`dispatch.adhoc_guard` and its cooldown, the launch bounds, one live run per
project (a busy project answers `deploys.BUSY_REFUSAL`), the run folder and
the terminal name. The record carries `mode: "deploy"`, `remote` and
`visibility` (`review_run.RECORD_DEFAULTS`, forward-compatible), and
`run.json` names the mode.

`deploys.steps_for` gives exactly four steps, in order:

1. **security**: read every outgoing commit one by one (`git log -p
   <remote>/<branch>..HEAD`, or `git log -p HEAD --not --remotes=<remote>`
   with no tracking ref) — a secret added and later deleted still travels —
   plus what is about to be committed, and refuse secrets (keys,
   tokens, passwords, private keys, `.env`, credential or keychain exports,
   cookies, signing material, a URL with `user:password@`), Dark Army's own
   private files and a large binary nobody meant to add. A public remote, or
   one **not marked**, also refuses personal data, home-folder paths, internal
   hosts and IPs, and private repository URLs. A secret already in a commit
   is a failure, because a new commit cannot remove it. A failed check writes
   `STEP commit: skipped` and `STEP push: skipped` and stops.
2. **commit**: one commit of exactly the files the security step read,
   staged by name (never `git add -A` or `commit -a`), `git diff --cached`
   read first; the message names the cards from their `Merge card/…`
   subjects. No card title or other board text is put inside a step.
   Dark Army's own merge commits already carry the review's rubric as a
   body and trailers (`merges.merge_body`, `docs/card-worktrees.md`), cleaned of
   home paths, URL credentials, emails, IPv4 addresses, home-network names
   and issue references (`merges.public_text`), so the push takes it to the
   remote and step 1 should not trip on Dark Army's own merge text. Card titles
   in subjects are the person's own words and are not scrubbed.
3. **push**: `git push <remote> refs/heads/<branch>:refs/heads/<branch>`,
   never `--force`, so a HEAD moved meanwhile never reaches the trunk. A
   moved remote is a failed step in git's words.
4. **ci**: only after the push is done, the run follows the GitHub Actions
   runs the pushed commit started (`gh run list --commit`, `gh run watch`)
   to their end. A run that failed before any of its own steps ran — no
   runner acquired, runner lost, cancelled or timed out while queued — is
   dropped: infrastructure, not the code. **A repository that has
   `rerun-dropped.yml`** (Dark Army's, *When GitHub goes red*) starts it
   again by itself, so the run never starts, re-runs or dispatches a dropped
   run there, whatever the Settings count says: it reads the status lines
   once and follows the other runs to their end; a `RUNNING` line is followed
   to that run's end and a `PASSED` or `FAILED` one has ended. When a followed
   `RUNNING` run ends red, and only then, it reads the status lines again and
   applies the same rule. Only for a
   `WAITING FOR A GITHUB MACHINE` line does it write `STEP ci: waiting —
   waiting for a GitHub machine: <workflow>, tried again by itself until
   <time> <run URL>`, leaving the time out when the line names none. A run that failed by itself, or a `GAVE UP` line, still
   makes the step `failed`. **Every other repository** keeps the count: the
   run is tried again — a fresh run of the same workflow (`gh workflow run
   <file> --ref <branch>`) when it has `workflow_dispatch`, since a workflow
   may refuse a re-run (stockHODL's TestFlight build number refuses
   `run_attempt` above 1), else `gh run rerun --failed` — at most
   `deploy_ci_reruns` times — the preference behind Settings → Board →
   *Re-run checks GitHub never started* (Off, 1, 2 or 3; default
   `deploys.CI_RERUNS`, 2; clamped by
   `DeployVerbsMixin.set_deploy_ci_reruns`). A repository that re-runs such a
   run some other way is waited for first and that attempt counts as one of
   the tries, so nothing uploads twice.
   Dark Army's own review run's TestFlight step (`review_run.OWN_STEPS`)
   follows the same rule (`deploys.rerun_rule`). It reads the status lines
   first: it starts no build beside a running or waiting one, and on
   `UNKNOWN` or exit 1 starts none and reports the step failed, saying why.
   Otherwise it starts the workflow and follows it to its end; a dropped run
   is left to `rerun-dropped.yml`, never re-run by the step, and a run that
   failed in its own steps is named. No workflow is edited, started or cancelled. No
   workflows, no working `gh` or no push is `STEP ci: skipped`. (Added 8 Dec
   2026 after a TestFlight build sat unrun because GitHub gave it no
   runner.) A deploy's run that failed in its own steps **asks first**
   (*A red test after the push asks first*). Only with the switch on does it
   get **one repair round** by itself (`deploys.CI_REPAIR`): read
   `gh run view --log-failed`, write
   `STEP ci: started — <root cause>`, make the smallest fix (a test that
   holds only on this Mac — OCR of the screen, Reduce Motion, a key window, a
   real display, a wall-clock budget — adapts or skips on the runner with its
   reason), run the covering tests, commit those files by name, push again
   without force and follow the new runs; a second failure is reported. (Added
   14 Dec 2026: 0.3.0 and 0.4.0 both went red on CI with tests that held on
   the Mac, each left for a person.) Dark Army's own TestFlight step is not
   repaired this way.

### A red test after the push asks first

`ci_how(reruns, repairs=False)` picks `CI_ASK` unless the person's switch
`deploy_repairs` is on (read when the deploy starts; the panel's row *Deploy:
repairs a failed GitHub test by itself*, off at first, pressed by no
hand-off and no door). The run follows every check to its end, changes,
commits and pushes nothing, writes `STEP ci: started — waiting for an answer:
<test and why>` (`review_run.ASK_WORDS`; `started` keeps the run live, while
`waiting` would settle it), and ends its turn on a question with the buttons
*Repair and push* and *Leave it red*. Only a clear yes allows the repair;
silence, a note or a closed pop-up never does. On a yes it repairs by the
same rules, runs the security step again over everything outgoing and pushes
once. The row is a waiting row under Needs you like any finished turn.

Both texts hold `NO_CANCEL` (before a repair is pushed, wait up to 60 minutes
for other runs on the branch and never cancel one) and `TEST_RULE` (a repair
that changes how a test judges is its own `NOTE` finding beginning *Changes
how a test judges:*). The rule is words in the prompt: nothing blocks a push.

**Who pressed** is on the record (`pressed_by`, `pressed_tab`,
`pressed_terminal`, `pressed_label`; only `_handoff_deploy` names a Lead, and
absent reads as the person). A Lead's Deploy sends its question to that tab
too (`daemon_chief._deploy_ask_pass`, `chief.deploy_ask_text`), once per
question, only while the tab is on the same terminal. The person may always
answer first.

**A Lead on a live hand-off** (`docs/chief-agent.md`) may `deploy_stop` (the
person's own Stop, `stop_session_recorded`, with the run's terminal and
binding re-checked; pushed commits and unfinished edits stay, and the answer
counts the unsaved files), `deploy_note` (one line under a head that says it
is no answer) and, only the Lead that pressed, `deploy_answer`. A stopped run
ends `exited` with the error *stopped by <name>*, and its line stays for
`SHOW_FAILED_CHECK_SECONDS`, until a newer deploy.

While a question waits the project's next Deploy, a review, a branch merge
and the Chief Agent's own rebuild answer busy; ending the run frees them.
`deploy_question_ended` counts each question's end.

**The row says when a run waits or was stopped** (`DeployRules.runLine`, both
copies): *Pushed — a GitHub test failed; waiting for an answer: …* in red;
after a stop, *Pushed, then stopped by <name> before the GitHub checks ended*
(*its terminal closed* for any other exit), or *Not pushed — stopped by
<name>*. A stop while the push was under way reads *Stopped by <name>
during the push; whether it reached GitHub is not known*.

**A failed check after a landed push stays on the row.** The line reads
*Pushed, but the GitHub check failed*, in red, with **Open the failed
check** under it when the step's words held a GitHub Actions run link
(`review_run.step_url`; the client accepts only `https` on `github.com`).
While the run is `done`, or `ended` because it closed itself
(`closed_itself`, also written when a next press closes its idle terminal
first), the project stays listed for
`SHOW_FAILED_CHECK_SECONDS` (a week) rather than 15 minutes, until a newer
deploy replaces the line; a run the person ended is gone at once. The
version words read *released* once the push is done, with *next vX* beside
them when the finished failed-check project has something new
(`DeployRules.versionLine`). A card
listed afterwards was not that run's deploy, so its rail does not show it
as pushed.

**A check still waiting for a machine is not a failure.** With `ci`
`waiting` the line reads *Pushed — waiting for a GitHub machine when last
checked; it is tried again by itself for up to a day*, in the quiet tone, with
**Open the GitHub run** under it (`DeployRules.checkLinkLabel`; the same
link rule) and *next vX* named as for a failed check. Such a run closes its
own terminal like a failed check and keeps its row for
`SHOW_WAITING_CHECK_SECONDS` (24 hours). Dark Army does not ask GitHub again,
so the line says when it was last true. An older client draws the unknown
word as the plain *Deployed* line.

A project whose own review steps leave the push out (the pack's
`after_steps`; `review_offer`'s `push_allowed`) is refused
(`NO_PUSH_STEP_REFUSAL`): Deploy reaches no further than that project's
review.

`deploys.prompt` leads with `/review remote`, then a `Dark Army deploy run:`
block. **There is no picks pause.** The assistant writes `findings.md`, fixes
every BLOCK and FIX finding itself (a FIX finding it judges wrong is
`STEP fix: skipped — why`), leaves WARN and NOTE alone, runs the covering
tests, then **runs every suite the project's CI runs, whole**
(`deploys.FULL_SUITE`: in Dark Army `python3 tools/deploy_suites.py` (*The
suites, in one command*, below), and the phone app's release build,
`tools/phone_archive_check.py --since <remote>/<branch>` through
`tools/suite_lock.py`, whose exit 1 or 2 is a BLOCK and whose `GAP:` line is
repeated word for word in the `STEP push` line; *When GitHub goes red*) and
the security scan, `host/.venv/bin/python tools/semgrep_gate.py scan`, outside
the suite queue: exit 4 is a BLOCK; exit 3 does not stop the push, and its
`NOT SCANNED` line is repeated word for word in the `STEP push` line
(`docs/security-scan.md`). Covering tests never reach
the repository-wide guards — a role's context budget, the tooltip allowlist,
a byte cap — which fail on files the change never touched; each failure is a
BLOCK, fixed and the suite rerun whole, and a suite still red or not runnable
is `STEP push: skipped`. (Added 16 Dec 2026: twice that day a change green on
its own tests went red on CI through such a guard.) Any BLOCK left unfixed, for any reason,
means no push. The `/review` skill's own *A deploy run* section says the
same, so the skill's wait and its card offer never stall a deploy.
Install, restart, rebuild, tag, release, force-push and history rewrites are
not authorised. `_observe_review_runs` moves a deploy run from `reviewing`
straight to `fixing` when the findings land, or when step lines appear
without a parseable report, and keeps following the findings file while it
grows. So a deploy never raises the `review_picks` Needs you entry or the
picks buzz. `done` and `exited` are the review run's own rules. The run is
published in the snapshot's `review` section like any other, with `mode`.

**The press is the permission.** DEPLOY is armed then confirmed on both
clients, and the confirmation names what happens ("Review, commit and
push?"). It authorises commit and push for that run and nothing else.

### The suites, in one command

`tools/deploy_suites.py [--suite lint|host|panel|all]` (default `all`, stdlib
only) prints one result line per suite:

- **lint**: `ruff check .`, always.
- **host**: red at once when main holds more tests than its limit
  (`docs/test-budget.md`). Then `gate.sh reuse pytest-full`. A readable `REUSE` of a run on this
  commit prints `REUSED host — passed <time>, <n> tests, same code` and runs
  the guard set alone (`gate.sh run pytest-guard`). Anything else, an error or
  an unreadable answer included, runs the whole suite on eight workers in the
  shared queue (`gate.sh run pytest-full <n> --closing`) and says how long it
  waited.
- **panel**: `gate.sh reuse swift` on the same terms, else the build and test
  through `gate.sh run swift`.

Exit 0 only when every suite asked for is green; 1 a red one (a BLOCK,
whoever caused it: it never calls `classify`); 75 `WAITED OUT`, nothing ran;
76 `STUCK`, the queue ended the run. After 75 run it again; after 76 once more,
and a second `STUCK` is a BLOCK. One call can outlast a tool call, so run it in
the background or one `--suite` at a time.

**What is reused** is an earlier deploy's run on the same commit and files:
`gate.sh`'s proof covers every file's bytes and mode, untracked files and the
tools, and the script also requires the run's `head:` to be the current commit
(`reuse` alone accepts an ancestor). A card's run is never reused, so a reuse
helps a deploy pressed again on unchanged code (a stopped security step, a
refused push, a run that died). The logs and `ship-attempts.json` live in
`~/.dark-army/deploy-suites` (0700), shared by deploys; the logs of the newest
10 calls are kept, and each gate's newest run.

A deploy gets this command once the app is rebuilt; until then it runs the
older, slower one.

## When GitHub goes red

Two things turn a deploy that passed here red on GitHub: its machine builds
the phone app with a different Xcode, or it had no machine free. Every check
stays as strict as before; nothing here skips or loosens one.

### What the runs of 7 to 22 Dec 2026 showed

| What failed | Cause | What covers it |
|---|---|---|
| TestFlight 51001987667, 51008985301: Archive | Swift 6.4.2 (Xcode 27.2) crashed in its `CopyPropagation` pass; 6.4.4 here built the same commit | The gap is named before the push; the fallback machine tries |
| TestFlight 50365411498, 49921347378, 49913964168 and Tests 51001987722: job cancelled after about 15 min with no steps | "The job was not acquired by Runner": no machine, **not the time limit** | Two machine kinds, then a dropped run keeps trying |
| TestFlight 49006677040, 49120963559: Archive | Xcode 26 could not type-check an expression the Debug tests passed | The release build before the push |
| Tests 50540165159 | The runner's older SQLite; no log named its version | `tests.yml`'s Install step prints the Python and SQLite versions |
| Tests 49862720618 | A repository-wide guard the covering tests never ran | A deploy runs whole suites |

**The time limit stays 45 minutes.** No run has reached it: the successful
archive jobs took 8 to 12 minutes. A cancel at 15 minutes with no steps is a
missing machine.

### The release build before the push

`tools/phone_archive_check.py [--since <ref>]` runs the Archive step's own
command (Release, signing off, nothing uploaded; a test holds the two equal)
in a temporary folder. With `--since` it builds only when `ios/` or
`testflight.yml` changed, and an unreadable ref builds. Exit 0 pass or skip,
1 the app did not build, 2 it could not run.

It reads GitHub's Xcode from the newest `phone-dd-` cache key. An installed
`/Applications/Xcode*.app` with that build is used through `DEVELOPER_DIR`
(never `xcode-select -s`); otherwise the selected Xcode builds and a `GAP:`
line names both versions, or says GitHub's is unknown. A gap never changes the
exit code, and **a pass with a gap is not proof**: a fault in the other
compiler cannot show here. Installing GitHub's Xcode beside this one closes it.

### The fallback machine

`testflight.yml`'s `upload_fallback` (`macos-26`) runs when no machine took
`upload`, or when `upload`'s Archive step failed. A failed export or upload
never starts it, because the build number may already be used. When only the
fallback could build, the verdict job says so in a warning; keep it, or a
broken first machine hides behind a green run. From April 2027 that machine's
older Xcode is refused by the existing guard.

### A dropped run keeps trying

`rerun-dropped.yml` runs `tools/ci_rerun_dropped.py --sweep` from the default
branch, both when Tests or TestFlight ends red and on a schedule at minutes 7
and 37 of each hour, one at a time (`concurrency` group `rerun-dropped`,
never cancelling). The sweep is needed because GitHub limits chained
`workflow_run` events and may delay or drop either kind; nothing from the
event reaches the script. It reads the Tests and TestFlight runs of the last
24 hours and decides each finished red one. An error on one does not stop the
others.

**What is started again.** Only a run with a job dropped for want of a
machine, no other job failed (TestFlight's verdict job aside) and no build
uploaded. A cancel without GitHub's "was not acquired by Runner" note stops.
Tests re-runs its failed jobs. TestFlight re-runs whole when the gate or the
phone job was dropped (nothing ran after them); when only an upload was
dropped it re-runs that one job (`actions/jobs/{id}/rerun`, so the phone pass
is kept; not `rerun-failed-jobs`, since `upload` carries
`continue-on-error`); when only the verdict job was dropped it stops, as a
build may have gone up.

**Which run.** Tests: its commit is still the branch's newest (`tests.yml`
cancels an older run on the same branch). TestFlight: it is the newest
TestFlight run on its branch and its commit is still on that branch, so a
docs-only push does not end the retries and a build started by hand ends the
older run's. An unreadable answer stops.

**When.** The first three attempts restart at once; later ones wait 28
minutes (`SPACING_SECONDS`, 1680) from the attempt's start. **The hard end:**
24 hours from the run's first start (`created_at`) or 48 restarts, whichever
comes first, leaving two of GitHub's 50 re-runs for a person. An attempt
number or time that cannot be read, or a start more than five minutes ahead
of the clock, stops too. The tool never sleeps, and one pass sends at most one
restart per run; a refused one is reported, not repeated.

**Reading it.** `tools/ci_rerun_dropped.py --status --commit <full 40-character
sha>` prints one line for Tests and one for TestFlight, from the newest run of
each on that commit, and never starts anything:
`<name>: PASSED | FAILED | RUNNING | WAITING FOR A GITHUB MACHINE | GAVE UP |
NOT RUN — <words> <run URL>`. A waiting line names the try and the time it
gives up; an unfinished run whose open jobs are all still queued is waiting
too, and its line names that time only when the sweep would try it again (not
a tag's, a superseded or an expired run). A fork's run is never read or
restarted by `--status` or `--sweep`. Exit 0 when GitHub answered, 1 when it did not, and that line then says
`UNKNOWN`, which is not a pass. Once a commit is tagged its newest Tests run is
the tag's, which is never restarted, so read the lines before the tag. A release reads these
lines before the tag (`releasing` skill), and Dark Army's own TestFlight step
starts no build beside one that is running or waiting, or when the lines
could not be read.

**The phone tests' pass.** TestFlight's `gate` job
(`tools/ci_phone_gate.py --commit SHA`) asks whether the phone job passed in
Tests for exactly this commit, before running the tests itself. It trusts
only a `tests.yml` run of a `push` to `main`, with this full SHA, in this
repository for both `repository` and `head_repository`, so a pull request, a
fork or another branch cannot supply a pass. `passed` needs exactly one phone
job that completed `success` on a runner with steps; the Tests run's own
conclusion is never read. A phone job that ran and failed or timed out ships
nothing. Skipped, cancelled, dropped, missing, incomplete or still unfinished
after 50 minutes means TestFlight runs the phone tests itself. The gate holds
`actions: read` and `contents: read`, no secret and no environment.

**`macos-26` for the phone tests** is left out: nothing in the source needs
iOS 27 (the target is iOS 17), but today's code has not been built with
Xcode 26 since 18 Dec 2026 and no such Xcode is here to prove it. A failure
there would count as ran and failed and end the retries. The `major < 27`
guard in `phone-tests.yml` stays until a trial on GitHub passes.

**Limits.** The token's `actions: write` is more than re-running: it also
allows dispatching, cancelling and disabling workflows and deleting caches and
logs. The protection is that only the default branch's code runs, never the
finished run's, and the script only re-runs. Both triggers work only from the
default branch. A drop is recognised by GitHub's own words (`NOT_ACQUIRED`);
if they change, nothing restarts. The workflow's own runs attach to the
default branch's newest commit and show in `gh run list --commit`, usually as
`skipped`: they are not checks, so a skipped or failed one is never a red
check and is not watched with `--exit-status`.

## Deploy all

`deploy_all()` reconciles, then starts the first offered project at once. The
rest are a detached task, `DISPATCH_COOLDOWN + 1` seconds apart, so the
cooldown never refuses them. It answers at once in words ("Deploying A; then
B, C, one after another."). A later project met by a transient refusal
(`dispatch.is_transient`) is retried up to `DEPLOY_RETRIES` (6) times; a
lasting one is kept (`_deploy_refusals`) and shown as that row's reason until
the project is next started. One away press therefore reaches several
projects, each through the same start verb and its guards.

## Versions (`releases.py`)

Every Deploy is a numbered release. Its version is the newer of the last
recorded release and the project's highest `vX.Y.Z` tag, with the minor
number bumped when cards go out and the patch number otherwise (`0.1.0`
first). It rides the reading as `next_version` and the run line as
`version`. A `version` step comes before the security check: notes go to
`release.md` in the run folder and into the body of the `Release X.Y.Z:`
commit, and a root manifest's own version field is bumped. **Never a
tag.** Once push reads `done`, the release is recorded once in
`releases.json` (private ring). `board.deploy.releases` carries the newest
40, which both clients list as **Releases**.

## Live (`live_cards.py`)

Built 6 Dec 2026 at the person's word (no plan file). **Live** is the road's
last stage, drawn under Deploy on the Mac's board: a merged Done card whose
merge reached the remote lands here, stays `LIVE_SECONDS` (7 days) and then
drops out on its own. **Clear <project> (n)** retires one project's rows and
**Clear every project (n)** retires every card shown (each armed, then
confirmed). Hiding never deletes: the card stays in the Done column of
`board.db`, in the archive like any old Done card.

**The record.** `paths.LIVE_CARDS_PATH` (`live-cards.json`, private ring):
`{cards: {id: {at, title, project, root, cleared}}}`, tolerant on read (`root`
is `""` on a record from an older build; an older build drops the key on its
next write and the backfill restores it), pruned at
`KEEP_SECONDS` (60 days) and `MAX_RECORDS` (500). A card is recorded once;
its first moment stands, and a cleared or expired card is never re-added.

**Detection.** `_live_note`, on the executor inside `_reconcile_deploy`, over
the readings this pass took afresh. Only a trustworthy reading judges: a
remote with a tracking ref, the trunk checked out (`main`/`master` when the
trunk is unknown) and `more == 0`. Its candidates are
`BoardStore.merged_done_since` (Done, `merge_state == "merged"`, finished
within `CANDIDATE_SECONDS`, 7 days) of the reading's project (label or root);
a candidate is deployed when it is not in the reading's unpushed `cards` and
was last written **before** the reading began (a merge recorded after the git
read could be absent from it for that reason alone). So a push by Deploy, by
hand or by anybody else is noticed the same way, and the first pass after
this build moves every recent merged card already on the remote.

**One project.** `root` is the card's folder (the reading's where the card
has none), filled once per run for blank records from the board
(`_live_backfill_roots`). `_live_scope_of` resolves a record to one enrolled
project: its own folder, else its card's, else its label when exactly one
enrolled project carries it, else none (only the every-project clear or the
seven days remove it). `clear_live(root)` accepts an enrolled root and
retires the shown rows of that project only; it never writes the board, and
clearing Done never writes a Live record.

**The wire.** `board.live`: `{available, days, cards [{id, title, project,
deployed_at}], off_done, done_recorded, scopes [{root, project, count}]}`.
`scopes` counts the shown rows per project; both clients draw it rather than
grouping by name. `off_done` is the snapshot's own
cards that are recorded at all (shown or retired), which the Mac leaves off
Done's rows (`BoardVisible.compute`); `done_recorded` is how many cards in
the whole Done column are recorded (`done_count_among`), which the Done
heading (`Board.doneShownCount`) and the dashboard pipeline take off Done's
count. `counts.done` itself is unchanged: it is Clear Done's confirmed scope.
`live_clear {}` or `{root}` on `/api/action` (`ApiServer.LIVE_ACTIONS`,
loopback only, on neither phone tuple) calls `clear_live`; a `root` that is
present but blank, not a string or over 1024 characters is a 400, never every
project. Lead Agents' `hide_live` hand-off action is the same verb for one
project.

**The dashboard.** The pipeline reads Prep → Backlog → In progress → Done →
Deploy (the unpushed cards in `board.deploy`) → Live (`board.live.cards`).

**The phone** (7 Dec 2026) decodes `board.live` through the same
`LiveGroup` / `LiveRules` (in the byte-equal `DeployGroup.swift`), draws
the group under Deploy (`PhoneLiveGroupView`), leaves `off_done` off Done's
rows (`Board.shownCards(in:)`) and takes `done_recorded` off the Done
heading (`Board.doneShownCount`). It offers no Clear: `live_clear` rides
neither phone tuple.

## Branches not merged (`branch_merges.py`)

Built 6 Dec 2026 at the person's word (no plan file). Each project's reading
also lists its **local branches not yet part of the trunk that no card on
the board owns** — work a session left on a branch or in a worktree without a
card. The trunk is `_merge_trunk_sync`'s; with none, nothing is listed (fails
closed). Per project: `for-each-ref --no-merged=refs/heads/<trunk>` newest
first, `worktree list --porcelain` (which folder holds each branch) and one
`rev-list --count <trunk>..<branch>` per listed row. The trunk, the branch the
main checkout is on and a `card/<id8>…` branch whose card is on the board
(one `cards_by_short_ids` read; an unreadable board counts every card branch
as owned) are never rows: a card's branch has its card's own **Review &
merge**. At most `MAX_BRANCHES` (12) rows, `branches_more` counts the rest; a
name `safe_branch` refuses is dropped.

The entry gains `branches [{name, sha, subject, at, ahead, worktree}]`,
`branches_more`, `trunk`, `merge_offered`, `merge_reason` and `merge_run`
(`run_line` plus `branch`). A project is listed for its branches alone; its
DEPLOY is then not offered and says nothing (`reason` empty). `merge_offered`
needs rows and the main checkout on the trunk (`NOT_ON_TRUNK_REFUSAL`); a live
deploy or merge run turns both offers off (`BUSY_REFUSAL`), a finished one
with its terminal open turns REVIEW & MERGE off as it does DEPLOY.
That refusal (`TERMINAL_OPEN_REFUSAL`) is never a dead end: the entry's
`held_run` names the run whose terminal is open (`""` otherwise), `held_note`
is one plain line saying why (`deploys.HELD_NOTES`: stale, still working,
still waiting on you) and `held_stale` is true when that run's session is idle
or gone. An idle holder's note says what will happen: on a row that offers
Deploy, *Deploy closes it first, then starts a new one*; on a row that offers
none, *End that run closes it*. Where the holder is idle and Deploy is offered
(`DeployRules.deployBesideEnd`) both clients draw Deploy beside (on the phone,
above) End that run and not in the row's heading; never both. Both clients draw `held_note` and **End that run** beside it — armed,
then confirmed — which sends `review_end {run_id}` (the Mac, and the phone
through the sealed door; `review_end` is on both `LAN_ACTIONS` and
`REMOTE_ACTIONS`). A stale holder keeps DEPLOY and REVIEW & MERGE offered:
`start_review` (under `_dispatch_lock`) closes each stale run's terminal first
(`_review_close_run`, `end_review`'s body: the terminal must wear
`pty_name(run_id)`, else `REVIEW_IDENTITY_REFUSAL`) and refuses with the
close's own words if it cannot; an active holder still refuses as busy.
The session's state is `_reconciled_categories`, never re-derived. Both keys
default on read (`""`, `false`) in the tolerant decoders. `end_review` re-checks the terminal's name before
closing it; once it is ended, the next pass offers DEPLOY and REVIEW & MERGE
again, so a run stopped halfway (a `/clear`, a skipped step) is restarted with
the same press that started it.

**A branch is one line on the Mac** (`DeployBranchLine`), a card line's own
parts and height: its last commit's words, then its name and commits, quiet,
and **Review & merge**, always drawn. What is cut, the hash and the folder are
in the hover text and VoiceOver. The confirming question, the run and a
refusal stand under the line.

**Review & merge** (armed, then confirmed: "Review, fix and merge?") sends
`branch_merge_start {root, branch}`. `start_branch_merge` takes a fresh
reading and refuses unless the branch is one of its rows
(`NOT_LISTED_REFUSAL`; a name off the wire is matched, never trusted) and the
merge is offered, then calls `start_review(root, "claude", [], merge=plan)`:
every launch rule is the review run's, one run per project. The record carries
`mode: "merge"`, `branch`, `trunk`, `worktree` (`RECORD_DEFAULTS`); both
`deploy` and `merge` are `review_run.AUTO_FIX_MODES`, so no picks pause. The
prompt (`branch_merges.prompt`) leads with `/review <branch>`, has the
assistant write `findings.md`, fix every BLOCK and FIX **on the branch** — in
the folder that has it checked out, or a `.worktrees/merge-<run>` folder it
makes and removes (never `--force`) — stop untouched when that folder holds
unsaved work, merge the trunk into the branch there on a conflict, then
perform one step: `git merge --no-ff --no-edit refs/heads/<branch>` in the
main checkout, refusing in git's words over uncommitted files (never stash,
discard or reset) and running the covering tests. Any BLOCK left is no merge.
**It never pushes** and deletes no branch: what lands shows in this group as
unpushed, for DEPLOY. The action is **loopback only** (`ApiServer.
BRANCH_MERGE_ACTIONS`, on neither phone tuple); the phone decodes the rows
(the shared `DeployGroup.swift`) but draws no press.

## The wire

`deploy_start {root}` and `deploy_all {}` are on `/api/action`
(`ApiServer.DEPLOY_ACTIONS`, through the review verbs' route
`_review_request` / `_review_run`), and on both `LAN_ACTIONS` and
`REMOTE_ACTIONS`. Their reach is `review_start`'s with commit and push
ticked, plus the security step ahead of the push. Away, they ride the lease,
Face ID and the receipt token like every write.

## What each client draws

`DeployGroup.swift` holds the models and `DeployRules` (the words, the
counts, the run line and its tone). It is Foundation-only and **the whole
file** is byte-equal between `panel/Sources/BobPanel/` and `ios/BobPhone/`,
pinned and run by `test_deploy_rules.py`. The Mac draws `DeployGroupView`
in the Ship panel, one card for each project, observing `BoardFeed`, with the
phone's words (`ShipWords`, byte-equal); a card row reveals the card. Each
press opens one question with the destination in it, *Ship all* sends exactly
the projects its question named, and an answer to a question whose facts have
moved sends nothing. The phone draws the same group on its Ship page
(`ShipView`, pushed from Done), with `deploy_writable` for the presses and
each asked once; a card row opens the card. Neither client derives a fact. An
armed press or an open question goes, and old refusals clear, whenever
`DeployRules.signature` changes
(a project's offer, what it would push or its run). On the phone both verbs
are on `neverReplayed`: a lost reply is never sent again.

**Each run is its own rail** (6 Dec 2026). `CardJourney.runRails` — inside
the byte-pinned `CardJourney` rule — draws, beside a card's build journey,
a **Prep** rail (START → INTERVIEW → PLAN → FILED, from `refine_state`,
`bc-planner` on the trail and `plan_path`), a **Review & merge** rail
(`docs/card-worktrees.md`) and, for a card listed here, a **Deploy** rail
(REVIEW → FIX → SECURITY → COMMIT → PUSH from the run's state and step
lines, FIX skipped with no findings, caption `DeployRules.runLine`). Drawn on
the Mac's opened tile, card window and agent detail (a deploy run's own
terminal, origin `review`, draws the Deploy rail alone) and on the phone's
agent and card screens; nothing is derived on the daemon but
`review_merge_phase`.

## Not here

Fetching before reading (the group trusts the last fetch). Pushing one card
on its own (a push carries everything before it on the branch, so DEPLOY is
per project and the row says so). Adding or editing git remotes. A deploy
pipeline beyond `git push` (TestFlight, a release): those remain the person's
own presses and skills.
