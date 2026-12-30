# Agents run their own checks and attach the proof

The long-form contract for how a card's checks are made. `CLAUDE.md` points at
the subject documents; no role loads this one, and the briefs name it where the
task reaches it.

## Manual checks are off (13 Dec 2026)

Dark Army no longer takes a manual check in any project.
`BoardVerbsMixin.MANUAL_CHECKS_TAKEN` is `False`: `dark_army_needs_manual_check`
is answered "nothing was flagged" (not an error) and the card is left alone,
so it closes to Done like any other; and the daemon clears every card's
outstanding check once at startup (`drop_manual_checks`, the person's own
clear verb). The machinery below stays, tested with the switch on, so turning
it back on is one line. `host/tests/test_manual_checks_off.py` pins this.
Since 15 Dec 2026 the buildidea references, the briefs, autopilot, the pack's
copies and the SessionStart hint ask for no flag either; turning checks back
on means reverting those too.

## Try first

Before an agent writes a check for a person it drives the check itself, with
the tool for that kind of screen. A check no tool can make is the only chore
left. The independent verifier holds the builder to it: a `MANUAL:` criterion
whose observation a driver below could make here is `FAIL` against the plan.

| Surface | Driver |
|---|---|
| A website | `pnpm exec playwright test`, or `pnpm exec playwright screenshot <url> <file>`, against `pnpm dev` on a spare port, where the project already depends on `@playwright/test`; the dev server is stopped afterwards; a Chrome started by hand passes `--use-mock-keychain --password-store=basic`, or macOS can show a keychain message; never in a hand-made box; `boxed_browser.py` asks first |
| Dark Army's panel | the `DemoShotsTests` offscreen render (`BOB_DEMO_SHOTS_OUT`, `tools/demo_shots.py panel`); its live port is hard-wired to 19874, so it cannot be pointed at a sandbox |
| Dark Army's daemon | `tools/first_run_walkthrough.py`, the in-process seams of the suite |
| A phone screen | `xcrun simctl io booted screenshot`, and the project's UI-test scheme through `xcodebuild test` |
| A booted, driven app | reserved for the UI browser checker plan, which writes `evidence.md` in the shape below |

The pack never installs anything. A project without the driver answers
`no-driver:` and files a Prep follow-up to add it.

## The evidence file

`manual-check/<YYYY-MM-DD>-<slug>/evidence.md`, in the run's dated check
folder, with its screenshots and logs beside it. `python3
.claude/skills/buildidea/manual_check.py --evidence-template` prints the shape
and `--evidence <file>` checks it: an answer block (`Card`, `Project`, `Ran at`,
`Driver`, `Result`), then `## Checks` (one numbered line per check: the exact
command, passed or failed, what it showed) and `## Files` (one `name.ext` per
line; one path component of `[A-Za-z0-9._-]`, an extension in `png jpg jpeg txt
log json html`, at most twelve).

An agent never writes Passed into a person's check: Dark Army is the single
writer of a check's `Status`, `Outcome` and `Checked at`, and an agent that wrote
its own pass would be the lie this contract exists to end.

## The close carries it

`dark_army_close_card` takes an optional `evidence`, the absolute path of that
file. The daemon (`_evidence_path_refusal`, on the executor) admits only
`<enrolled root>/manual-check/<folder>/evidence.md`, a regular file and not a
symlink, hoists a side-folder copy with the files it names (each a regular
file, at most 10 MiB, never overwriting different bytes), requires the shape,
requires `Result: passed` (read from the same header block the shape check reads) and every listed file to exist, and a `Card:` line equal to the closing card's title after trimming and collapsing whitespace, so another card's passing proof cannot close this one. Otherwise the close is
refused in words and nothing is written to the board. The hoist runs before `declare_done`, so a close refused after it leaves the copied, git-ignored files behind in the main checkout's dated folder; they are inert and a retry finds the same bytes already there. `board.declare_done` stores
`evidence_path` (single writer, in `REVISED_COLUMNS`, cleared with `closed_by`
when a card leaves Done). The card read carries `evidence` on both shapes
(`{available, path, text, files, reason}`, the text bounded at 64 KiB, only file
names and paths, never bytes): the Mac draws the text and each picture under
"Closed by"; the phone draws the text and names the pictures.

## What is left for a person

A check left is `check.md` (`manual_check.py --template`) whose first line under
`## Why not automated` begins with one of five words (`manual_check.REASONS`):

- `feel:` a timing or a sense
- `device:` a real phone or machine
- `judgement:` taste or wording
- `outside:` something outside the computer
- `no-driver:` no tool could run here, and the line says what was tried

"It needs a real window" is not a reason. The flag refuses a file without one
(`check_reason`, also `manual_check.py --reason`); `check` and the scan do not,
so a file written before the rule still lists.

## Review & merge is not a pass

Pressing Review & merge on a card whose check is still open records `Status:
unchecked` with "Not checked — left to Review & merge"
(`_record_unchecked_for_merge`, under the same lock as a person's press); the
merge gate reads it as settled. The Checks list has a NOT CHECKED filter. A
check a person passed or failed is untouched. A downgraded daemon reads
`unchecked` as malformed, and an older client draws `UNCHECKED`: accepted
degradation, since the alternative is writing a lie.

A goal card on autopilot is merged without a person, so its review helper
is ordered to make the open check's steps itself before its verdict
(`dispatch.goal_check_orders`): the project's driver, else an automated test
that observes the step, committed on the card branch. A failing step is a
STOP; a step only a person could make is named in the answer under `Left for
a person:` and does not hold the merge. The file still reads `unchecked`.
