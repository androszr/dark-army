# Testing machines

Other Macs of the person's that run Dark Army's own tests: the host's, the Mac
app's (`panel`) and the iPhone app's (`phone`). So this Mac's line is shorter. With none listed nothing here runs, and nothing is printed.

| Part | File |
|---|---|
| The list, its bounds, the one ssh command, the slots | `host/dark_army_daemon/machine_link.py` |
| The program sent there for a run, and for readings | `machine_runner.py`, `machine_watch.py` beside it |
| Who may go, the exact copy, choosing, the checked answer | `tools/other_mac.py`, called by `tools/suite_lock.py` and `tools/landing_check.py` |
| The section, the page's answer, the verbs, the helpers | `host/dark_army_daemon/daemon_test_machines.py` |
| Another project's own checks | `machine_projects.py`, `machine_wall.py` beside them, `tools/other_mac_projects.py` |

`machine_link.py`, the two programs and `other_mac.py` are stdlib only and run
under the system's Python 3.9. `usable` in the section is false without Dark
Army's own checkout on this Mac: only its own tests can be sent.

## Files

All in `~/.dark-army`, all the person's alone (0600, folders 0700). An older
build ignores them.

- `test-machines.json`: the list. Only the daemon writes it, on a person's
  press. An unknown key is kept; a damaged file reads empty and is set aside.
- `test-machines-state.json`: what each has shown (`trust`, `proved`, `times`,
  `swift_times`, `rest_until`, `rest_why`, `venv_digest`, `venv_stamp`, `only_there`, `seen`).
  The test tool and the daemon write it under `test-machines/state.lock`.
- `test-machine-runs.jsonl`: the last 500 runs. No name, address or words from
  the other Mac.
- `test-machines/<id>/`: `key`, `key.pub`, `known_hosts`, and
  `trial-failed.txt`: which tests failed in the last trial, at most 50 names. The
  next trial and *Remove* clear it.
- `<suite lock>.machine-<id>.<n>`: held by `flock` while run `n` goes there. The
  lock is the truth; its line only says what goes.

## A run that goes there

Only an ordinary run started in a card's folder: a whole host run, or one of the
two Swift kinds below. A person's run, a review's, a merge check (`--front`), a
run with limits of its own and every other command stay here.

1. It joins this Mac's line only if no other Mac takes it. A machine is left out
   when it is off, its kind is off, `when` says not now, it is resting, all its
   places are taken, or a reading under 90 s old says low battery, about to
   sleep, hot, critical, under 10 GB or nobody signed in. Of the rest the smallest median time goes
   first. Two are asked at most, 20 s each.
2. What is sent is one commit made in a throwaway repository: the folder as it
   stands, new files included, ignored ones not. A file the branch has added
   since `main` with a secret's name anywhere in its path keeps the run here,
   also when a later commit deleted it: the commits travel too. The same holds
   for the merge below. Nothing is written in the real repository.
3. There the code is checked out anew, its ids are compared before and after,
   the tree's id is worked out from the files on the disk too, and the folder is
   removed. Before the first git command, and again before the fetch, the copy of
   the project gets our own settings and loses everything else git would read at
   its top. A copy that has lost a part, or holds a link anywhere (git
   writes and deletes through some), takes no run; Prepare
   always makes it anew. Closing the connection ends everything there.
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

## The Mac app's tests and the iPhone's

`panel` and `phone` are switches of their own (`kinds`), and each counts only once
a trial of that kind was green there (`proved`):
`other_mac.py trial --id ID --kind panel|phone`. What goes:

- **panel**: the whole run as `CLAUDE.md` writes it, and `panel_tests.py --only …`.
- **phone**: `xcodebuild test` of `BobPhone`, whole or with `-only-testing`, also
  through `gate.sh simulator`, when it names the iPhone Air (or `$IPHONE`, which is
  read as the shell would) and holds no option `other_mac.py` does not know.

Never: runs that draw pictures (they have to land here), another iPhone model, and
whatever stays here above. The command itself is not sent, only the kind and the
names of classes; the words run there are the runner's own.

- Both Macs need the same Xcode, to the build number; Check says so. For the
  iPhone there must be an iPhone Air on the iOS version this Mac would test on.
  Dark Army makes, stops and erases no simulator there. It uses the one that is
  on, never starts a second beside it, and an interrupted run may leave it on.
- A Swift run has the machine to itself: it takes every place there.
- **Red there is never red** here either. When the failures are in at most six
  classes, only those run again here, in this Mac's line; more run whole here.
  Each of those tests must really have run here, by the tools' own lines, and for
  the card's allowance the few count as the whole run they stand for.
- **No list of what cannot run there.** A test that skips itself for that Mac's
  own reason (nobody at the screen, say) runs again here. One that skips because
  a `DARK_ARMY_` or `BOB_` variable is not set would skip here too, and counts
  as skipped.
- A crash, a test that began and never ended, a test bundle or an asked class of
  which nothing began, or no clear total is no answer.
- While it is built a build folder holds a mark. Still there, that build was cut
  off, and the folder is made anew before the next one.
- Code that does not compile there runs here at once, and the machine does not
  rest. Any other end before a test began (a package that did not load, a test
  host that did not start), and any other answer that proves nothing, rests this
  kind alone (`swift_rest`); the page says until when.
- A run ends 30 minutes after its program began there, before this Mac stops
  waiting. A class nobody has stays here and is told here.
- Their times are kept apart (`swift_times`) and never reach the limit on tests.

**The build folder is kept there**, one a kind (`swift/panel`, `swift/phone`), with
one checked-out copy (`swift/tree`): compiling from nothing costs minutes.
Each run still checks its code out anew and compares the ids; then the kept copy is
made equal to it, file by file, an equal file keeps its date, and after the tests
it must still be equal. For trust it means this: a test there could leave a
changed compiled file behind, and a later run could answer green on it. The build
folder is not all that outlives a run: so do the package checkouts in it, that
login's own SwiftPM and Xcode caches, and in the simulator the app's data, settings
and keychain. A host run keeps nothing compiled: its cache is in its own folder.
So a green Swift run there stands for a card's run only; every merge check still
runs here.
Before it is used, only the kept folder itself is looked at, not the links inside
it; a check of those follows.

## A project's own checks

Another project's checks may go there too. One project is switched on, by its
first commit (`machine_projects.SWITCHED_ON`).

**A project that needs Chrome cannot go yet.** Behind the wall Chrome aborts as
it starts: it registers with `com.apple.coreservices.launchservicesd`, which is
app launching and is not on the wall's list (`CHROME_SERVICES_PROVEN` is false,
`SERVICES` is empty). Such a project is refused with `chrome_walled` and nothing
of it starts. Opening that service is a person's decision; after it the list
still has to be proved by real plays.

**The declaration** is `dark-army-tests.json` at the project's root, at most
16 KB:

```json
{"version": 1, "runs": {"plays": {
  "needs": {"node": 24, "chrome": true},
  "packages": "pnpm",
  "command": ["node", "scripts/play/run.mjs", "all", "--size", "{variant}", "--jobs", "{jobs}", "{names}"],
  "variants": ["1280x720", "1440x900"],
  "folders": ["MODEL_TRAINS_PLAY_PLACES", "MODEL_TRAINS_PLAY_PASSES", "MODEL_TRAINS_NIGHTLY"],
  "results": "ok-failed",
  "trial": ["smoke", "driving-bar", "ideas", "rides"],
  "here": ["look", "camera", "fumble-long"]}}}
```

It is untrusted input, and an unknown key or word is refused. `needs` is a closed
list: `node` (a whole number) and `chrome` (`true`). The command is run by
`execve`, never a shell: word one is `node`, word two a `.mjs` or `.js` file of
the checked-out tree. A `folders` name gets a new empty folder of the run.

**Asked** from a card's folder:
`~/.dark-army/test-machines/elsewhere --run plays --variant 1280x720 -- smoke rides`.
It exits 0 with one JSON line, `{"v":1,"passed":[],"failed":[],"left":[],"why":""}`;
every asked name is in one list, and `failed` and `left` are for the caller to
run here. Any other end means: run them all here. It goes only from a card's
folder in a build or verify terminal, with the declaration byte for byte main's,
at most 8 names, none from `here`, to a machine where a trial was green.

**What goes:** one exact copy of the folder, and `node_modules` as installed here
(only when `.pnpm/lock.yaml` is the lockfile), kept there under its checksum in
`packages` (the two newest, none unused for 7 days) and cloned into each run.
Nothing is downloaded or installed there. A run has the machine to itself, plays
`max(1, min(4, cores // 3))` at a time and is silent. Only a line each
`ok|FAILED|NOT PLAYED <name> at <variant>` that agrees with the exit code counts;
anything else is no answer and rests this project alone. No pass note is written
here, and **no merge counts on a project's result from there** until the Chief
Agent says so.

**Commands.** `other_mac.py project-look --id ID --root FOLDER` names everything
missing there and the possible secrets in that login (by name, never opened);
it sends no project. `trial --id ID --kind project --root FOLDER`, from Dark
Army's main checkout, runs the `trial` names of the project's main; all green
writes the proof and the `elsewhere` helper. The trial plays only the first run
by name, and its proof covers the whole project. `project-off` takes both away. The
order on a real Mac: look, the person's steps, look again, trial. The proof is
`projects` in `test-machines-state.json`; a missing one reads as not proved.

### The wall

`machine_wall.walled` is the only way a project's command starts. A small
launcher of ours first takes away the bootstrap port and the registered ports
(the first of which reaches `launchd` too), then becomes
`/usr/bin/sandbox-exec`. With either, walled code could ask `launchd` to start
a job the login already has loaded, which runs outside the wall, and no profile
line refuses that. Chrome needs named services through the same port: this fix
cannot be used as it is for a Chrome run, and the hole has to be closed again
before Chrome is opened.

Refused: all writes, and all reads and program starts under `/Users`,
`/Volumes`, `/private/tmp`, `/private/var`'s temporary folders and the system
keychains, but for the run's own folder (and, with Chrome, names starting
`com.google.Chrome` in the login's temporary and cache folders); Google Chrome
for a run that did not ask for it; signals to others; all network but loopback;
on loopback, the ports below 49152 that this login is listening on, and always
22, 445, 548, 631, 3283, 5900 and 19873 to 19877; devices (`iokit-open`, HID);
other programs' task ports;
other terminals; other processes' information; shared memory; Apple events, app
opening, `launchd` jobs, registering or looking up any Mach service, mounting,
preference writes.

Before every run the same text is tried, started the same way: each attempt must
be answered "not permitted", the run's own things must work, and a marker beside
the test tools must be untouched. One attempt is a real one to start a harmless
job of the check's own that is already loaded (loaded for the check, unloaded
and seen gone after), and a registered port left to the run counts as a failure. Anything else and nothing of the project runs (`no_wall`),
and the proof is taken away. Two lines are checked as text: the `launchd` job
line, since macOS answers "refused" to the question under any text, and the
Chrome line, since trying it would start Chrome.

**What it does not stop:** a fault in macOS; a port below 49152 that another
login's program listens on (`lsof` without root does not list it); other high
loopback ports; a program that detaches and wipes its environment (walled for
life, but it can use power); and it is one login, so this is a fence, not a
separate machine. The answer is the project's own word, as a card's test always
was. `sandbox-exec` is deprecated: if a macOS update changes it, the checks fail
and everything runs here.

## Battery and sleep

Runs go there from **25 %** battery up, on the charger or not
(`machine_link.BATTERY_LEAST`). Pulling the cable out for a moment ends, pauses and
fails nothing. A run that is going ends only at 10 % off the charger
(`BATTERY_STOP`), and is then done here. When the level cannot be read, a run goes
only on the charger. Off the charger, with the lid closed and without
`disablesleep`, the Mac would fall asleep: it gets no run, and the page names the
setting. Dark Army changes no setting there.

## Room there

What is kept: the test tools, the copy of the project, one build folder a kind.
`machine_watch.clear_up` takes the rest away after every run, and once a day the
reading helper does it too, commits only old runs needed included. It never works
while a run is there: a run holds `room.lock` shared, a clearing holds it whole.

| What | When it goes |
|---|---|
| A run's own folder | at its end; after a lost connection, by the next look (10 minutes) |
| Temporary files (`tmp`, the runs' `TMPDIR`), result bundles, old test tools | after every run |
| A build folder nobody used for 7 days | after a run, or that day |
| The build folder used longest ago | when all of our folder is over 15 GB |
| Every build folder | with less than 20 GB free on the disk |
| Anything else in our folder older than a day | once a day |

It deletes only inside `~/.dark-army-tests` there, and only when that is a real
folder of the test login's in its own home. Every folder on the way is opened from
the one before, a link is taken away itself, never followed, and a disk mounted
there is left alone. Every folder that stays between runs is looked at before it
is used, and made new when a link stands in its place. A build folder is
also walked through before each build: with a link in it that leads out, or a file
that has a second name, or a folder that cannot be read, it is made new, for a build
would write there. A locked file in it keeps that kind refused on that Mac until it is unlocked
there by hand (`chflags -h nouchg`); Prepare does not cure it. Builds of
both apps leave only links inside. The iPhone app stays installed in the simulator, once: each run replaces it.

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

A reading says the free and the whole disk space (`disk_gb`, `disk_total_gb`), the
size of Dark Army's folder there (`tests_gb`, measured at most every 10 minutes),
when it was last cleared and how much that freed (`cleared_at`, `cleared_gb`), and
whether the Mac stays awake (`stays_awake`).

Every figure in the section is rounded and stays until it has moved a whole
step, and is shown at most every 30 s, so a quiet machine resends nothing. No age
is in it; `old_since` appears once, after three missing readings.

`here.stays` says why a run is on this Mac while another is free, in a closed word
with an end time where there is one. Holder lines and tickets say what a run is for
(`use`). When no reason is certain it says none. `here.line` names at most 20 runs;
`waiting` counts them all.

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
| Another project's code goes over that key | It runs behind the wall (*The wall*), tried before every run; without it nothing of it starts |
| An agent adds a Mac | It has no desk token. **Not a wall**: a program running as the person can edit the file |
| Secrets travel | No ignored file, no commit that added a file named like a secret, four environment names |
| A test poisons a later run there | The runner's words come from here each time and run under the system's Python; the code is new each time; the test tools' digest is kept here; no compiled Python file is read, and no host run finds another's compiled Swift. The Swift kinds do keep things (*The Mac app's tests and the iPhone's*). A hostile program left running under that login is **not** stopped by this: switch *Checks before a merge* off for such a Mac |

## Setting one up

On the other Mac, once, as its administrator: add a **standard** login for tests,
switch *Remote Login* on for it, sign in to it on the screen once, and keep the
Mac awake on its charger (`sudo pmset -a disablesleep 1`; a closed Mac must then
lie open to the air). It needs Xcode, Python 3.11 or newer and node. For the Swift
kinds: the same Xcode as here, its Metal Toolchain
(`xcodebuild -downloadComponent MetalToolchain`) and the iOS simulator.

Then in Dark Army: add it by `login@name`; paste the one line it shows in
Terminal there, as the test login; compare the code that line prints with the one
Dark Army shows; press Check, Prepare and Try. The trial is one whole run of
`main`; after it the machine is on. A trial that fails names the first three
tests and the file with the rest.

The line adds one entry, `restrict ssh-ed25519 … dark-army:<id>`, to
`~/.ssh/authorized_keys` there. Removing the machine deletes its key here and
shows a line that clears the entry and the test folder there.
