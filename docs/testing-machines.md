# Testing machines

Other Macs of the person's that run Dark Army's own host tests, so this Mac's
line is shorter. With none listed nothing here runs, and nothing is printed.

| Part | File |
|---|---|
| The list, its bounds, the one ssh command, the slots | `host/dark_army_daemon/machine_link.py` |
| The program sent there for a run, and for readings | `machine_runner.py`, `machine_watch.py` beside it |
| Who may go, the exact copy, choosing, the checked answer | `tools/other_mac.py`, called by `tools/suite_lock.py` and `tools/landing_check.py` |
| The section, the page's answer, the verbs, the helpers | `host/dark_army_daemon/daemon_test_machines.py` |

`machine_link.py`, the two programs and `other_mac.py` are stdlib only and run
under the system's Python 3.9. `usable` in the section is false without Dark
Army's own checkout on this Mac: only its own tests can be sent.

## Files

All in `~/.dark-army`, all the person's alone (0600, folders 0700). An older
build ignores them.

- `test-machines.json`: the list. Only the daemon writes it, on a person's
  press. An unknown key is kept; a damaged file reads empty and is set aside.
- `test-machines-state.json`: what each has shown (`trust`, `proved`, `times`,
  `rest_until`, `rest_why`, `venv_digest`, `venv_stamp`, `only_there`, `seen`).
  The test tool and the daemon write it under `test-machines/state.lock`.
- `test-machine-runs.jsonl`: the last 500 runs. No name, address or words from
  the other Mac.
- `test-machines/<id>/`: `key`, `key.pub`, `known_hosts`, and
  `trial-failed.txt`: which tests failed in the last trial, at most 50 names. The
  next trial and *Remove* clear it.
- `<suite lock>.machine-<id>.<n>`: held by `flock` while run `n` goes there. The
  lock is the truth; its line only says what goes.

## A run that goes there

Only an ordinary whole host run started in a card's folder. A person's run, a
review's, a run with limits of its own and every other command stay here.

1. It joins this Mac's line only if no other Mac takes it. A machine is left out
   when it is off, its kind is off, `when` says not now, it is resting, all its
   places are taken, or a reading under 90 s old says unplugged, hot, critical,
   under 10 GB or nobody signed in. Of the rest the smallest median time goes
   first. Two are asked at most, 20 s each.
2. What is sent is one commit made in a throwaway repository: the folder as it
   stands, new files included, ignored ones not. A file the branch has added
   since `main` with a secret's name anywhere in its path keeps the run here,
   also when a later commit deleted it: the commits travel too. The same holds
   for the merge below. Nothing is written in the real repository.
3. There the code is checked out anew, its ids are compared before and after,
   and the folder is removed. Closing the connection ends everything there.
   The code and its tests have the ordinary umask (022) inside a folder that is
   the login's alone (0700). Their environment is small and switches
   nothing off that a test looks at, analytics included: a test keeps its state in
   a temporary folder, where no real key is.
4. **Only a clear answer counts**: these ids, whole numbers, at least one test
   passed, and about as many tests as this Mac's last merge check had, when one
   is known. Anything else runs here, in the place in the line it would have had.
5. **Red there is never red.** Up to 25 failed tests run again here, and only
   this Mac's answer counts. More than that runs whole here and leaves the machine
   alone for a while; so does, without the rest, a folder that has changed since.

The limit on tests (`docs/test-budget.md`) is judged on this Mac, after the
answer: main, the limits and the person's yes are here, and the run there does
not judge itself.

The last two lines are `suite lock: tested on the other Mac: commit …, tree …`
and pytest's own shape of summary. `tools/suite_line_report.py --elsewhere` says
how many went and why others did not. After a failure a machine rests:
`machine_link.REST`.

## A merge, tested on both

With *Checks before a merge* on, `tools/landing_check.py` starts
`other_mac.py follow` beside its whole host run. **This Mac alone decides.** The
follower has its own session and its own log, shares no pipe with the check, is
never waited for, and everything slow (the bundle too) is its own. When this
Mac's verdict is final the check leaves one small file with the commit, the tree,
the verdict and the numbers of tests; the follower compares. Its run there ends
within 32 minutes, and it waits for the verdict as long as the check lives. The
limit on tests comes before all this: a merge over it starts no suite and no
comparison, and a host run red on it alone leaves no verdict.

| There | Here | `trust.matching` |
|---|---|---|
| green, same commit, tree and numbers of tests: all, passed, skipped | green | +1 |
| green | red | 0 |
| red | green | unchanged; `only_there` +1 |
| anything else, or no answer | any | unchanged |

Before it starts, the digest of the test tools there must be the one kept here at
the last Prepare. `trust.alone` stays false: no merge counts on another Mac's
word.

## Readings

One helper a machine that is on: one ssh, held open. It is asked every 30 s
while somebody looks (the page, or the dashboard) or a run goes there, else every
5 minutes. No word from this Mac for 11 minutes ends it there. After a drop it
is tried again after 30 s, 2 minutes, then every 5 minutes. One that sends more
than about a reading a second is dropped, and only known words, yes or no and
numbers in range are kept of what it says.

Every figure in the section is rounded and stays until it has moved a whole
step, and is shown at most every 30 s, so a quiet machine resends nothing. No age
is in it; `old_since` appears once, after three missing readings.

## Prepare and a change of identity

Prepare holds every place of the machine, so no run is there while its test tools
are swapped; with a run there it answers busy. Trusting a different identity on a
machine that was set up forgets all it has shown, switches it off and goes back to
the checks, as a new address does.

## Doors

`/api/state["test_machines"]` is on the Mac's own door only and holds no address,
key, path or fingerprint. `GET /api/test-machines` and every verb of
`daemon_test_machines.ACTIONS` take the desk token: no session token, phone, bot
or proposal reaches them (`setting_asks.HANDS_ONLY`).

| Worry | What holds |
|---|---|
| A wrong Mac answers | The person compares two codes, the daemon looks again before it writes, and ssh checks strictly against that one file |
| This Mac's ssh settings weaken it | `-F /dev/null`; one key, no agent, no forwarding, four environment names |
| The key is stolen | It opens a plain login that runs tests, with no terminal and no forwarding (`restrict`) |
| An agent adds a Mac | It has no desk token. **Not a wall**: a program running as the person can edit the file |
| Secrets travel | No ignored file, no commit that added a file named like a secret, four environment names |
| A test poisons a later run there | The runner's words come from here each time and run under the system's Python; the code is new each time; the test tools' digest is kept here; no compiled file is read. A hostile program left running under that login is **not** stopped by this: switch *Checks before a merge* off for such a Mac |

## Setting one up

On the other Mac, once, as its administrator: add a **standard** login for tests,
switch *Remote Login* on for it, sign in to it on the screen once, and keep the
Mac awake on its charger (`sudo pmset -a disablesleep 1`; a closed Mac must then
lie open to the air). It needs Xcode, Python 3.11 or newer and node.

Then in Dark Army: add it by `login@name`; paste the one line it shows in
Terminal there, as the test login; compare the code that line prints with the one
Dark Army shows; press Check, Prepare and Try. The trial is one whole run of
`main`; after it the machine is on. A trial that fails names the first three
tests and the file with the rest.

The line adds one entry, `restrict ssh-ed25519 … dark-army:<id>`, to
`~/.ssh/authorized_keys` there. Removing the machine deletes its key here and
shows a line that clears the entry and the test folder there.
