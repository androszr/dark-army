# The test budget

The number of tests, and the time they take, only go down. A change takes out
at least as many tests, and at least as much test time, as it adds, in each of
the three suites: host, panel and phone. `tools/suite_budget.py` holds the
rule.

## The rule

A change is red when, in any suite, it adds more cases than it removes, or
more reference seconds than it removes. The total, and any room under a limit,
do not matter. There is no margin.

- A case is one test as it runs: a table row counts. Folding rows into a loop
  takes a case away and saves nothing, so it does not count as taking a test
  out; do not do it to pay.
- A card branch is measured from where it left main
  (`git merge-base main HEAD`); a merge commit and a single-parent landing
  commit from their first parent. A test the other side already removed is not
  a removal of this change. A branch from before the budget is judged the same
  way at its merge.
- A table the source cannot count (computed), in a test file the change
  touches, is collected on both sides, `git archive` of the comparison commit
  beside the tree. Rows such a table gains because product code grew are not
  charged to the change: counting every table twice at every merge cost more
  than the rows. They show in the count beside the ceiling.
- A renamed or moved test, known by its body or its name, keeps its price.
- Renamed and edited at once, a test that pays nothing is set against a new one
  only when the two are evidently the same test: same file, the new one pays
  nothing too, and their names or bodies are alike. Nothing is paid; rows or
  time above the old test's price are still owed. Any other new test is an
  addition like any other.
- On main itself edits not yet committed are compared with `HEAD`. A total over
  the ceiling is printed and never red: it is no one change's debt.
- A shallow checkout without a comparison commit is reported and nothing fails.
  At a merge the first parent is always there, so there it is red, as it is
  wherever git cannot say what changed.

## The files

All under `host/tests/budget/`.

| File | Holds |
|---|---|
| `budget.json` | per suite: `promise` (27 Dec 2026), `ceiling` and `seconds`. It changes only at a ratchet, never in an ordinary card |
| `times.json` | reference seconds of each host function over 0.05 s and of each Swift class, the flat rate for the rest, and the case counts of computed tables |
| `retire_next.json` | what could go next, rows that run the same lines as one that stays, the dearest first |

**Only the person can raise a limit.** `ratchet` lowers a ceiling to the
tree's numbers and never raises one; there is no option to. A change that
raises or removes a limit in `budget.json` is red.

## How time is judged

No stopwatch decides. Each test has a reference time, and the total is the sum
of those of the tests that exist. Only a test the change adds is measured, and
its time is divided by how much slower than the table the known tests ran in
the same run. Under half a second it costs the flat rate, because one clock
reading of a quick test on a busy Mac proves nothing; its real price comes at
the next ratchet. A known test that became much slower in place is printed as
a warning and priced there too.

## Where it goes red

- `tools/landing_check.py`, first, before any suite and in every scope:
  `suite_budget.py landing --base HEAD^1`. It is a gate, not a test: never run
  again, never carried over from an earlier check.
- After a green panel or phone suite there, the time rule on the lines it
  printed.
- A whole host run (`tests/budget_watch.py`): the count, and the time outside
  GitHub, where time is printed only. A run of chosen files is not judged. A
  run red on the budget is not turned green by running flaky tests again.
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

In a merge conflict with a removal, take the removal, unless the other card
changed what the test asserts.

## Commands

| Command | Does |
|---|---|
| `card` | this change's cost, early |
| `check [--collect]` | each suite's count, ceiling and promise |
| `landing --base <commit>` | the rule, one line a suite, exit 1 when red |
| `suggest --cases N --seconds S` | tests that could go |
| `suggest --refresh [--record <file>]` | rebuild `retire_next.json` from `tools/fault_check.py record` |
| `ratchet [--times DUMP] [--panel-log L] [--phone-log L]` | new reference times and lower ceilings |
| `protected --since <commit>` | protected tests that are gone |
| `targets` | counts beside limits |
| `swift --log <file>` | the time rule on a Swift run's log |

A dump for `--times` comes from a whole quiet run with
`DARK_ARMY_BUDGET_TIMES=<path outside the checkout>` set.
