# The test budget

The number of tests, and the time they take, only go down. A change takes out
at least as many tests, and at least as much test time, as it adds (but for the
capped tenth of time below), in each of
the suites: host, panel and phone, and `other`, every test file outside those
three by its name. `tools/suite_budget.py` holds the rule.

## The rule

A change is red when, in any suite, it adds more cases than it removes, or
more reference seconds than it removes, past the 10% below. The suite's total,
and any room under a limit, do not matter. The number of tests gets no margin.

What is worth adding is what `.claude/skills/buildidea/references/good-tests.md`
says: a test that fails when the thing it names breaks. A card's new tests are
proven by somebody else (`docs/agents.md`, *Test proof*); taking out a weak new
one always settles it.

- A case is one test as it runs: a table row counts. A loop over a list written
  out in the test's file, with a check in its body, counts every entry after the
  first against what the change took out, so folding a table into a loop pays
  for nothing. Taking such a loop out pays for no other test.
- A card branch is measured from where it left main
  (`git merge-base main HEAD`); a merge commit and a single-parent landing
  commit from their first parent. A test the other side already removed is not
  a removal of this change. A branch from before the budget is judged the same
  way at its merge.
- Tests the source does not show (a computed table, inherited or generated
  tests, a fixture with values), in a test file the change
  touches, are collected on both sides, `git archive` of the comparison commit
  beside the tree. Rows such a table gains because product code grew are not
  charged to the change: counting every table twice at every merge cost more
  than the rows. They show in `check --collect`, and a whole run prints how
  many more tests it found than the source shows.
- A change to what decides about tests in other files (`pytest.ini`, a hook, a
  fixture with values or a star import in `conftest.py`, tests in a helper file)
  is counted by collecting the whole suite on both sides, about a minute.
- A test file the running Python cannot read is red. A Swift `@Test` counts, and
  a new Swift class counts the tests it inherits.
- **Not seen by the gate:** a test added to a Swift class that others already
  inherit counts once; the arguments of a Swift `@Test`; names made with
  `globals()` or `setattr`; what a plugin outside `conftest.py` adds. On the
  host the whole run's printed line shows them; nothing charges them.
- A renamed or moved test, known by its body or its name, keeps its price.
- Renamed and edited at once, a test that pays nothing is set against a new one
  only when the two are evidently the same test: same file, the new one pays
  nothing too, and their names or bodies are alike. Nothing is paid; rows or
  time above the old test's price are still owed. Any other new test is an
  addition like any other.
- On main itself edits not yet committed are compared with `HEAD`. There a total
  over the ceiling is printed by a test run and red at a deploy.
- A shallow checkout without a comparison commit is reported and nothing fails.
  At a merge the first parent is always there, so there it is red, as it is
  wherever git cannot say what changed.

## The 10% on time

A card may be over in time by up to a tenth of the time that the test files it
changes already took, by the price list of the comparison commit, but never by
more than 5 seconds. A new file adds nothing to that, so a card with only new
test files gets no tenth. Time only: a test too many is red as before, no test
is dropped or skipped, and no limit moves.

All such overruns together stay under **10 s for the host, 5 s for the panel,
5 s for the phone and none for `other`**. A change may be over by the smallest
of its tenth, 5 s and what is left. Inside that, the check is green and says
`test budget: host: 1.01 s over, inside the 10% (2.68 s); 6.2 of 10 s used`.
Over it, the whole sum is owed as before, with a
`test budget: only 0.39 s over is allowed here (...)` line.

**The running total** is a git note, `refs/notes/test-time`, on each commit a
merge check judged: `{suite: [over, used]}`, where `over` is the change's net
seconds and `used` is the earlier `used` plus `over`, never below 0. Time taken
out pays it back. A raise the person allowed counts as 0. A change is judged
against the nearest note on the first-parent line of its comparison commit, so
a merge that never landed is never read. No note, or one that cannot be read,
means no tenth.

- **Who writes:** the source gate (`landing`), the whole host run
  (`budget_watch.py`) and the Swift time rule, only in a detached merge commit,
  only for a suite that passed and only where time is judged. A later one
  overwrites its suite's figure. A merge's note is also written on the branch's
  tip, so a suite a repeated check skips keeps what it measured: that figure is
  charged to the total in full, also past what is left by then, and is never red
  by itself. A tenth that
  was used and cannot be written down is red.
- **A train** notes each card's commit in turn, so the next card sees what the
  one before used. Its joint runs are judged as one change: one tenth, one cap.
- **A suite that ran again** states its own figure, `0.00` too, ending in
  `measured in this run`; that line replaces what the source gate said. A
  figure the gate took from an earlier check says so.
- **The card** carries those lines after a merge: in a train every card does,
  worded as the cards tested together, and a suite that was not run adds up
  the gate's line for each card. The log's trim keeps them.
- **A ratchet** leaves the total alone. Taking tests out pays it back.
- **Other machines.** Notes are not pushed or fetched, so another Mac and
  GitHub have no tenth; GitHub only prints time, and a run on another Mac is
  judged here by `card`.
- **`card`** on a branch reads main's tip and says what the merge will say; it
  writes nothing. Edits on main itself get no tenth.
- A commit on main by hand has no note; the nearest earlier one counts.

## The files

All under `host/tests/budget/`.

| File | Holds |
|---|---|
| `budget.json` | per suite: `promise` (27 Dec 2026), `ceiling`, `seconds` and `merge_minutes`. It changes only at a ratchet, never in an ordinary card (a listed flaky test's removal lowers `ceiling`) |
| `times.json` | reference seconds of each host function over 0.05 s and of each Swift class, the flat rate for the rest, and the case counts of computed tables |
| `retire_next.json` | what could go next, rows that run the same lines as one that stays, the dearest first |

A change is priced by the `times.json` of the commit it is measured from, so it
cannot set its own prices.

**The opening numbers** are set once, on the tree that brings the limits to
main: `python3 tools/suite_budget.py opening` collects the host tests and sets
every limit to exactly this tree's numbers. It refuses as soon as main has a
`budget.json`.
That one change is measured against no earlier main, which had no limits: what
came before them is no debt, and its suites are held to the numbers it opens
with. Every later merge meets a main with limits, an old branch's too.

## Raising a limit

**The answer is no.** The person set the limit on purpose. A request to raise
it is refused where it is made, with one fixed sentence (`chief.RAISE_REFUSAL`:
take other tests out until the change fits), and nothing reaches the person's
queue: filed by the Chief Agent, parked on a card
(`dark_army_needs_decision`), ending a Lead's report, or asked in a pop-up a
Lead can take. `chief.raise_question` recognises it, and each refusal is
counted (`test_limit_refused`).

**Only the person can raise one, and only after asking for it.** `ratchet`
lowers a ceiling to the tree's numbers and never raises one. A change that
raises or removes a limit in `budget.json` is red, whatever reason it gives,
until the person has pressed yes to it:

1. The person writes in the Chief Agent's chat that they want this limit
   raised. On the branch, `suite_budget.py ask-raise --suite <suite> --reason
   "…" --asked "<their words>"` writes the raise into `budget.json` and prints
   one line: the numbers, the branch, a digest of the tests that came, went or
   changed size, and the reason. Without `--asked` it writes nothing.
2. The Chief Agent files that line with `dark_army_queue_ask`, `card_id`
   `test-limits`, the person's words in `persons_word`. Dark Army looks for
   them itself: in a line the person typed into his chat, at most 48 hours
   old, not a button's text, whose sentence asks for a higher limit and denies
   nothing ("stop asking me to raise tests" opens nothing), and that has not
   opened a question for another branch. The sentence opens only the question. A No or a Dismiss
   spends it: that sentence opens nothing again.
   Dark Army writes the question, the two answers and the lane (`risky`):
   "Raise the test limit for the main part by 3 tests and 0.42 seconds, for
   “<card>”?", and under it the person's sentence and the agent's reason. A
   raise already allowed or already asked before this rule keeps working, and
   one whose question was lost is filed again.
3. Only the person's press on **Yes, raise it** counts, or their own
   answer in the Chief Agent's chat that Dark Army carried in itself
   (`docs/chief-agent.md`, *Risky ones*); never a group press or
   bulk words; one confirming press may cover several, each spelled out
   (`daemon_test_limits.py`). The merge check of that card is
   told of it by Dark Army, from its memory, in `DARK_ARMY_TEST_RAISES`. The
   check counts again: another branch, other tests, more of them, more time or a
   higher limit than was named is red. Editing a test's body keeps the yes; the
   reviewer reads bodies.
4. Once the branch is on main its yes is gone.

**A review held up by the limit alone says so.** Its orders (only where the
project holds `tools/suite_budget.py`) have it take tests out first. Only if
it still cannot fit does it write under its `VERDICT: STOP` and form the one
line `Stop cause: the test limits and nothing else`, with the tool's `test
budget: <suite> is over: still owes N tests and S s` lines straight under it
(`daemon_test_limits.stop_wishes`; a review already running may write raise
lines; prose is never read, and a missing, extra or damaged line leaves an
ordinary stop). The card then carries one word, `limits_stop`:

| Word | What it means |
|---|---|
| `refused` | no yes stands and no question is open: other tests have to be taken out |
| `waiting` | a raise the person asked for is open |
| `approved` | every one was allowed: the card reads as waiting to merge, with no raised hand |
| `changed` | the branch is not at the reviewed commit, or cannot be read |

A card held by the limit alone (`refused`, `changed`, or a red merge check on
it) goes back to its Lead, who presses Review & merge once; that review starts
by taking tests out. If it stops again, nobody presses: the Lead reports what
could be its own card (`docs/chief-agent.md`, `limits_stopped`).

Any commit after the review takes a yes back for the card, tests or not:
nobody has reviewed it. A yes merges nothing and is no passed review; the next
Review & merge judges the card again.

**What this cannot catch.** A question in plain prose at the end of an
ordinary session, or a pop-up no Lead can take (the Chief Agent closed, a Codex
or Grok session, a session with no card), can still be seen, and odd wording
can slip past the recogniser. No answer to either raises anything: only the
filed question does. With the Chief Agent closed no milestone is sent, and the
card stands as stopped, which is a state and not a question.

The record that carries this across a restart is `~/.dark-army/test-limits.json`
(0600). A run outside a merge check reads it, to say what the merge will say.
It is not a wall against a program running as the same user, which could write
that file, or the question's words in `chief-queue.json`, before a restart, or
commit on main by hand.

A local branch of Dark Army's own checkout with no card can be asked for too,
when it is found by its exact name, holds work main has not got, and is not a
`card/`, `factory/` or `review-batch/` branch; all of the rules above hold for
it. Land it by itself, never merged on top of others: make the merge commit on
main's tip as usual, run `git merge --ff-only <that commit>` in the branch's own
clean folder, run `tools/landing_check.py` there with `DARK_ARMY_ROOT` set to
the main checkout, then fast-forward main. If main moved meanwhile, do it again.
A check in a detached folder finds no yes, and neither does a train. The yes
goes at the next card landing after the branch is on main or gone, and a card
made later for the branch has to ask again. Once main has the branch, delete it
and start further work under a new branch name: a commit added to the same
branch before that card lands would find the old yes still held.

## How time is judged

No stopwatch decides. Each test has a reference time, and the total is the sum
of those of the tests that exist. Only a test the change adds is measured, and
its time is divided by how much slower than the table the known tests ran in
the same run. Under half a second it costs the flat rate, because one clock
reading of a quick test on a busy Mac proves nothing; its real price comes at
the next ratchet. A test that became much slower in place (three times, and half
a second) is charged when the change edited it or its file's helpers; a Swift
one by its class. Any other is printed as a warning and priced at the ratchet.
Before a host run's readings make a change red, its dearest charged tests (8, in
60 s) are timed again, alone, and the lower reading counts. One the change did
not add that cannot be timed again is said and not charged. One that was there and
has no reference time (it took 0.05 s or less at the last ratchet, or came after
it) is timed as it was before the change too, and only the difference counts; where
that cannot be timed it is said and not charged. What such tests gain in steps of
under half a second is priced at the next ratchet. An excess under
0.005 s is nothing.

## Where it goes red

- `tools/landing_check.py`, first, before any suite and in every scope:
  `suite_budget.py landing --base HEAD^1`. It is a gate, not a test: never run
  again, never carried over from an earlier check. The first parent's own copy
  of the tool judges, so a change to the rule holds from the next merge on, and
  a change that edits the rule is named in the output for the reviewer. It runs
  under the main checkout's Python, never the card folder's own. A card over the limit says so
  in its own sentence, and whoever repairs it is told what it owes and how
  (`merges.red_notes`). Not so
  `landing_check.py` and `train_blame.py`, which run as the merge commit has them: an edit
  there could switch this gate, or any suite, off in the same merge, and only
  the reviewer reading the diff stands there. Nor `times.json`: an edited price
  counts from the next change on, so the reviewer asks for a ratchet's reason.
- A deploy (`tools/deploy_suites.py`): main over a ceiling is red, a reused
  green run included. That is what meets a commit made on main by hand.
- A merge train (`docs/card-worktrees.md`) is judged card by card, each merge
  commit against its own first parent, by the rule main had before the train.
  Who owes is named with the train's `at fault` lines and leaves it alone. A
  card with the person's yes lands by itself.
- After a green panel or phone suite there, the time rule on the lines it
  printed.
- A whole host run (`tests/budget_watch.py`): the count, and the time outside
  GitHub, where time is printed only. A run of chosen files is not judged. A
  run red on the budget is not turned green by running flaky tests again. A card's
  run that went to another Mac is not judged there: `tools/other_mac.py` asks
  `suite_budget.py card` here once the answer is in
  (`docs/testing-machines.md`).
- Every small run holds two cheap checks (`test_suite_budget.py`): no protected
  test is gone, and the Swift suites are inside their budget.

## Protected tests are never payment

The list is `guard_tier.protected_entries()`: security, secrets, the phone's
locked doors, data loss, destructive actions and the byte-equal copies. Taking
out such a test, or one of its rows, pays nothing, and a protected test that is
in no protected file any more turns the change red. It may be moved into
another protected file. A feature that is itself removed goes in
`PROTECTED_RETIRED` in `tools/suite_budget.py`, with its reason.

A test whose name or file says it guards access, a secret, a locked door,
containment, approval or destruction (`suite_budget.GUARDS`) pays nothing either, listed or not; it may
still be taken out. `suggest` is wider again (`NOT_OFFERED`) and never prints
an id a push scanner would take for a key.

## Tests that fail on a busy Mac

A test that fails only because the Mac is busy is listed by
`tools/flaky_list.py`, and taken out or, where it is protected, repaired.

**A suspect** is a test red in a run with two waiting programs per core or more,
or red in two builds. A build or a stopped merge counts only where the change
under test touched neither the test's file nor a source file it names
(`landing_check.the_cards_own`), and a card counts once however often it built
or pressed to merge. "A file it names" here counts the docs and data files too,
a fixture it names read for what it names. **A red counts only while the test reads as it did then:** its own text at the
record's commit (a build, which names none: the card's merged tree, and main as
it was at the run) against the text now. It is dropped where that cannot be
said, and a suspect no record supports any more is removed. A change elsewhere
does not drop it, so **a real fault that was since fixed can be listed**; the
weekly card is where somebody reads each one. The records read are `overload-reruns.jsonl`,
`merge-stops.jsonl` (a suite that stopped a merge, written by
`landing_check.py`), `ship-runs.jsonl` and `full-runs.jsonl`, the last two
joined to the load in `suite-runs.jsonl` (`load_most`).

**`prove`** runs after a green night run, as its child, and waits for the load
to fall under one per core before each suspect. Each runs three times alone
through the merge check's own test line (the Mac window's tests are built
first). One red is a real fault: it gets a Prep card of its own, and only a red
newer than that verdict suspects it again. Green three times on the same test
text puts it on the list **only where a red on a busy Mac is on record**; two
builds alone leave it a suspect, as does anything else. At most ten a night,
the busy ones first. Each entry says when, where, the load, protected or not,
whether its name looks like a safety check (`suite_budget.GUARDS`: repair it,
or say why it may go), and what goes with it: the test's own first sentence and
the lines only it runs (the line record; *not measured* without one, and for a
Swift test).

The record is `~/.dark-army/flaky-tests.json` (0600).
`python3 tools/flaky_list.py report` prints the list, the reason for each, and
the merges a listed test stopped in the last 14 days, a test that failed again
included; the night check's line in Settings says the count. Newly proven tests
make one Prep card, at most one a week and one open at a time, holding as many
rows as its prompt takes and leaving the rest for the next. An edited test
leaves the list and starts again: it comes back only if it fails again. A
proven or faulty test that is gone from the tree is marked taken out.

**A listed test pays nothing** when it is taken out, is never offered by
`suggest`, and lowers the ceiling as it goes: a change that takes out listed
cases leaves `ceiling` that much lower. No automatic fix may edit
`tools/flaky_list.py` (`factory_fix.never`).

**The list started** on 30 December 2026 with 19 tests from past runs
(`flaky_list.SEED`): seven taken out, eight protected ones made to wait for the
thing itself, two already repaired before that day, and two
(`test_an_app_that_finished_while_xcodebuild_hangs_ends_stuck`,
`test_memory_over_the_limit_on_two_looks_ends_on_one_does_not`) kept unchanged
and watched: each was red in one build and no cause was found.

**Watched only, too:** `test_terminal_socket.py::test_the_sealed_paint_stays_under_the_frame_cap_in_order`
failed in two builds with no busy Mac shown.

**The Mac window's seconds are a list price**, not a clock: most of its
classes stand at a placeholder of 0.004 s a test, and a whole run really takes
about 620 s. Real prices would put it far over a limit only the person may
raise, so the 30 December step left those prices as they were.

**Minutes for a merge** stand beside the limits (`merge_minutes`): host 5.5,
Mac 2.7, iPhone 16 to start. `ratchet` lowers one to the median of the last 20
green merge checks and nothing raises one but the person: a rise in
`budget.json` is red at a merge, and `settle` keeps the lower of two sides.

## How to take a test out

1. `python3 tools/suite_budget.py card` says what the change adds and still
   owes.
2. `python3 tools/suite_budget.py suggest --cases N --seconds S` lists rows that
   run the same lines and take the same jumps as a row that stays. Each branch
   starts at its own place in the list: when two changes take out the same row,
   only the first to land is paid for it.
3. **Read the row before taking it out.** The record cannot see a changed
   pattern or value: a row that is the only example of its kind stays.
4. Never a protected one. `python3 tools/suite_budget.py protected --since
   <commit>` must say `gone: 0`.

A merge that stops on `budget.json`: `python3 tools/suite_budget.py settle`
writes main's numbers plus what this branch moved, then `git add` it.

In a merge conflict with a removal, take the removal, unless the other card
changed what the test asserts.

## Commands

| Command | Does |
|---|---|
| `card` | this change's cost, early |
| `check [--collect]` | each suite's count, ceiling and promise |
| `landing --base <commit>` | the rule, one line a suite, exit 1 when red; writes the note in a merge check |
| `ask-raise --suite S --reason "…" --asked "…"` | the wish for a higher limit the person asked for, for their press |
| `suggest --cases N --seconds S` | tests that could go |
| `suggest --refresh [--record <file>]` | rebuild `retire_next.json` from `tools/fault_check.py record` |
| `ratchet [--times DUMP] [--panel-log L] [--phone-log L]` | new reference times, lower ceilings and lower merge minutes |
| `opening` | the first limits, only while main has none |
| `settle` | `budget.json` of a merge both sides changed it in |
| `protected --since <commit>` | protected tests that are gone |
| `targets` | counts beside limits |
| `swift --log <file>` | the time rule on a Swift run's log |

A dump for `--times` comes from a whole quiet run with
`DARK_ARMY_BUDGET_TIMES=<path outside the checkout>` set.
