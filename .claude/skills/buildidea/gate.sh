#!/bin/bash
# gate.sh — the buildidea run's gate helper: the attempt ledger, the baseline
# replay, the failure classes and the lane, in one place instead of five
# hundred characters of inline shell per gate.
#
# Why a script: the 21 Sep 2026 audit of four implement runs found each
# helper retyping the ledger row, the delta digest and the worktree recipe
# by hand — slowly, and not always the same way — and every run spending its
# attempts working out which red tests were its own. The rules are the
# briefs'; this file only makes them one command each. It needs `SCRATCH`
# (the run's scratch directory), `git`, `python3` and, for the baseline
# replay, `host/.venv/bin/pytest` (or `SHIP_PYTEST`). `SHIP_PRIORITY=normal`
# is a person's switch: every gate and baseline replay otherwise runs at low
# priority through low-priority.sh.
#
#   gate.sh snapshot [--plan <p>] [--shared]   Phase 0 baseline (text only), kept once a plan's is taken; links a card folder's host/.venv
#                                          (inherited.py: an earlier run's work is this card's; --shared: a batch, whose folder holds other cards')
#   gate.sh dispatch <n> <reason>          the orchestrator's row at every spawn
#   gate.sh run <gate> <dispatch> -- <cmd…> run a gate, log it, count it, stop it
#   gate.sh touched                        the tests this change touches, and why (tools/touched_tests.py); runs nothing
#   gate.sh run pytest-touched|pytest-guard <dispatch>   no command: the pick (or the guard set) is computed; `full` (a failed picker) becomes pytest-full
#   gate.sh run pytest-full <dispatch> --closing -- <cmd…>   the coordinator's one full run: its own budget, spent by red runs only
#                                          (without --closing it is refused: exit 2, nothing runs)
#   gate.sh run phone-targeted <dispatch> [--on <iPhone>] -- <Class | Class/testName | Target/Class>…   just those phone tests
#   gate.sh run swift-targeted <dispatch> -- <Class>…   just those panel test classes
#   gate.sh baseline <id…> | --remove      replay failing ids at the pre-ship tree
#   gate.sh classify <id…>                 YOURS / PRE-EXISTING / IN-FLIGHT per id (+ clean HEAD when a commit landed)
#   gate.sh lane                           fast (door: small | looks) or full, from the delta alone
#   gate.sh digest                         the delta digest the ledger rows carry
#   gate.sh fingerprint <gate>             the tree + toolchain fingerprint (pytest-full | swift | phone); `ios` is ios/ alone; writes nothing
#                                          (a commit of the same tracked files leaves those unchanged; `reuse` wants the run's commit in HEAD's history)
#   gate.sh reuse <gate>                   REUSE <log> or RERUN <reason>: may the last green pytest-full | pytest-touched | swift | phone run stand?
#   gate.sh phone [--final]                run or skip the phone's simulator tests, from the delta; without --final also `later`
#                                          (ios/ unchanged since the newest phone run, which was green: wait for the final run)
#   gate.sh phone --ran                    has this run's newest phone run, targeted or whole, passed? exit 0 `PHONE: skip` (no ios/ path) or `PHONE: ran`
#                                          (green, or red only on excluded ids), else exit 1 `PHONE: not run` or `PHONE: red`
#   gate.sh venv                           the venv the gates use, the path alone on stdout (notes on stderr); a card worktree with none borrows the main checkout's (exit 2: none)
#   gate.sh simulator -- <cmd…>            run once the simulator the command names is free; needs no SCRATCH (`run` does this itself)
#   gate.sh simulator-boot <device> -- <cmd…>   start that phone if off, wait for it, run; needs no SCRATCH
#   gate.sh simulator-pick [--not <name>] [--booted]   the iPhone to test on (exit 2: none); needs no SCRATCH
#   gate.sh simulator-own [--like <iPhone>] -- <cmd…>   run on a phone made for it, removed after; needs no SCRATCH
#   gate.sh gitnexus <cmd> [args…]         the GitNexus CLI, needs no SCRATCH; in a card worktree, main's runner and index (reads only)
#
# A linked worktree with no host/.venv of its own borrows the main checkout's,
# read-only: `run` rewrites argv words that begin `.venv/bin/` to the borrowed
# folder (never inside an `sh -c` string), logs the command as given plus a
# `venv:` line, and nothing is copied, linked or installed.
#
# `run` goes into host/ by itself for the pytest, compileall and bundle gates and
# into panel/ for swift and swift-targeted (a leading `cd` there is dropped); any other gate runs in the folder the caller is in.
#
# Each gate row carries `cpu_s` and `wall_s` (the lock wait left out).
# A red row's `failing_ids` are pytest's ids for a pytest gate; for any other
# gate the failed test names, else compile errors or one error line, else
# nothing (the shared failure reader below). Empty lists never stop a run.
#
# Exit codes of `run`: the gate's own; 3 when the budget is spent and nothing ran,
# or a confirming run was red; 4 when the same ids failed twice running — stop,
# report `STATUS: partial`. A stopped gate whose tree changed since its red run
# gets one confirming run (never pytest-full). Green pytest-targeted/-touched runs
# and runs red only on PRE-EXISTING ids (two a gate) are not counted. `pytest-full`,
# `pytest-fast`, `swift`, `swift-targeted`, `phone` and `phone-targeted` queue on the machine-wide suite lock
# (tools/suite_lock.py); exit 75 is that wait running out (start it again, it keeps
# its place; `STILL WAITING` after three hours), exit 76 the lock ending
# a stuck run. `pytest-touched` and `pytest-guard` do not queue but are watched by
# the same stuck rule (`--watch-only`): neither is an attempt, and two 76s for a gate end the dispatch (3).
# Exit 77 is tools/suite_lock.py turning a command away, never an attempt, told
# apart by what it prints: `suite lock: not queued: …` (it cannot start) is
# reported as NOT QUEUED and stays 77; `CARD RUNS USED` or `STUCK TWICE ON THIS
# CARD` (the card's run allowance) ends the dispatch: `run` repeats that line
# and exits 3.
set -u

# --- gitnexus route (shared with the pack's gate.sh; test_agent_pack_gate.py pins it) ---
# gitnexus <cmd> [args…]: the GitNexus CLI, needing no SCRATCH. A card worktree
# has no .gitnexus/, so the main checkout's runner and index serve it, read-only:
# read commands get --repo <main>, `list` and friends pass through, and every
# command that could write (analyze, clean, wiki, cypher, …) is refused.
gitnexus_route() {
    local g_repo g_main runner="" borrowed="" arg skip="" last
    g_repo="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
    g_main="$(dirname "$(git -C "$g_repo" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" 2>/dev/null)"
    [ -d "$g_main" ] || g_main="$g_repo"
    if [ -f "$g_repo/.gitnexus/run.cjs" ]; then
        runner="$g_repo/.gitnexus/run.cjs"
    elif [ "$g_main" != "$g_repo" ] && [ -f "$g_main/.gitnexus/run.cjs" ]; then
        runner="$g_main/.gitnexus/run.cjs"
        borrowed=1
    else
        echo "gate.sh gitnexus: no .gitnexus/run.cjs in $g_repo or $g_main — bootstrap it in the main checkout (npx gitnexus analyze)" >&2
        return 2
    fi
    local args=()
    if [ -n "$borrowed" ]; then
        case "${1:-}" in
            query|context|impact|trace|detect-changes|detect_changes|check|status)
                for arg in "$@"; do
                    if [ -n "$skip" ]; then skip=""; continue; fi
                    case "$arg" in
                        --repo) skip=1 ;;
                        --repo=*) ;;
                        *) args+=("$arg") ;;
                    esac
                done
                args+=(--repo "$g_main") ;;
            list|doctor|help|-h|--help|-V|--version)
                args=("$@") ;;
            *)
                echo "gate.sh: gitnexus ${1:-<no command>} is refused from a card worktree — the index is the main checkout's ($g_main); refresh it from there" >&2
                return 2 ;;
        esac
        last="$(sed -n 's/.*"lastCommit"[[:space:]]*:[[:space:]]*"\([0-9a-fA-F]*\)".*/\1/p' "$g_main/.gitnexus/meta.json" 2>/dev/null | head -n 1 | cut -c1-12)"
        echo "gitnexus: using the main checkout's index ($g_main, last analyzed at ${last:-unknown}); detect-changes reads this folder's diff; a symbol only on this branch is not in it — treat it as UNKNOWN" >&2
    else
        args=("$@")
    fi
    exec "${SHIP_NODE:-node}" "$runner" ${args[@]+"${args[@]}"}
}
# --- end gitnexus route ---
if [ "${1:-}" = gitnexus ]; then shift; gitnexus_route "$@"; exit $?; fi

# --- simulator lock (shared with the pack's gate.sh; test_simulator_lock.py pins it) ---
# One test run per iPhone simulator at a time. A command whose words name a
# `platform=<OS> Simulator` destination takes a lock keyed by that text
# (macOS's lockf, which the kernel releases when its holder dies) before it
# runs. Exit 75: the wait ran out and nothing ran. The lock is never the reason
# a run cannot happen. `docs/machine-load.md`, *One simulator at a time*.
SIMULATOR_SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)/$(basename "${BASH_SOURCE[0]}")"

# simulator_device <words…>: the destination's id, else its name; `unnamed`
# for a simulator with neither; empty for no simulator.
simulator_device() {
    # -I: a project file named like a stdlib module must never be imported.
    python3 -I - "$@" <<'PY'
import re, shlex, sys
# `generic/platform=...` builds for no device in particular: it drives none.
destination = re.compile(r"""(?<!generic/)platform=[A-Za-z]+ Simulator((?:,[^,"'\n]*)*)""")
simulator = False
for word in sys.argv[1:]:
    try:
        tokens = shlex.split(word)
    except ValueError:
        tokens = []
    for text in tokens + [word]:
        for found in destination.finditer(text):
            simulator = True
            fields = {}
            for field in found.group(1).split(","):
                key, _, value = field.partition("=")
                fields[key.strip()] = value.strip().rstrip("\\").strip()
            device = fields.get("id") or fields.get("name")
            if device:
                print(device)
                sys.exit(0)
if simulator:
    print("unnamed")
PY
}

# The one Python program of this block, and the one reader of the device list
# and of the crash reports. `docs/machine-load.md`, *A phone that keeps
# crashing* and *A phone of your own*.
#   boot <since> <device> -- <cmd…>   start it if off, wait for its home screen, run, watch
#   udid <device>                     its id
#   pick [--not <name>] [--booted]    the iPhone to test on
#   own <gate.sh> [--like <iPhone>] -- <cmd…>   a phone made for this run, then removed
#   sweep <gate.sh>                   remove the phones a cut-off `own` left
#   notes <since> / crashed <since> <udid>      the crash reports
IFS= read -r -d '' SIMULATOR_PY <<'PY' || true
import fcntl, json, os, re, select, signal, subprocess, sys, time

STANDARD_IPHONE = "iPhone Air"  # what every full phone run tests on
LOOP_SPAN = 60              # two crashes this close are a loop
LOOPED_FOR = 12 * 3600      # how long `pick` leaves a looping phone out
STOPS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


def simctl(*args, limit=20):
    try:
        done = subprocess.run(["xcrun", "simctl", *args], capture_output=True,
                              text=True, errors="replace", timeout=limit)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def seconds(name, default):
    try:
        return float(os.environ["DARK_ARMY_SIMULATOR_" + name])
    except (KeyError, ValueError):
        return default


def keyed_runtimes(limit, available=True):
    """(runtime, devices): newest iOS first, a plain runtime before a variant
    of it, any other system last."""
    def age(key):
        found = re.match(r"([A-Za-z]*)((?:-\d+)*)(.*)", key.split("SimRuntime.")[-1])
        return (found.group(1) == "iOS",
                [int(n) for n in re.findall(r"\d+", found.group(2))], not found.group(3))
    words = ["list", "devices"] + (["available"] if available else []) + ["-j"]
    try:
        listing = json.loads(simctl(*words, limit=limit))["devices"]
        return [(key, [d for d in listing[key] if isinstance(d, dict)])
                for key in sorted(listing, key=age, reverse=True)]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def runtimes(limit):
    keyed = keyed_runtimes(limit)
    return None if keyed is None else [devices for _, devices in keyed]


def resolve(listing, device):
    """By id, else by exact name in the newest runtime holding it."""
    for key in ("udid", "name"):
        for devices in listing:
            for found in devices:
                if found.get(key) == device:
                    return found
    return None


def lock_folder():
    return os.environ.get("DARK_ARMY_SIMULATOR_LOCK_DIR") \
        or os.path.join(os.path.expanduser("~"), ".dark-army")


def slugged(key):
    return re.sub(r"[^a-z0-9]+", "-", str(key or "").lower()).strip("-")[:64]


def unheld(slug):
    """Nobody holds that key's lock."""
    try:
        fd = os.open(os.path.join(lock_folder(), "simulator-%s.lock" % slug), os.O_RDONLY)
    except OSError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        return False
    finally:
        os.close(fd)
    return True


def free(device):
    return all(unheld(slug) for slug in
               (slugged(device.get("name")), slugged(device.get("udid"))) if slug)


def looped_marker(udid):
    return os.path.join(lock_folder(), "simulator-looped-%s" % udid)


def looped_lately(udid):
    try:
        return time.time() - os.stat(looped_marker(udid)).st_mtime < LOOPED_FOR
    except OSError:
        return False


def say(line):
    print("simulator: " + line, file=sys.stderr, flush=True)


# --- the crash reports: the top level of the Mac's report folder only --------

PARSED = {}


def crash_folder():
    return os.environ.get("DARK_ARMY_CRASH_DIR") or os.path.join(
        os.path.expanduser("~"), "Library", "Logs", "DiagnosticReports")


def new_reports(since):
    try:
        entries = sorted(os.scandir(crash_folder()), key=lambda e: e.name)
    except OSError:
        return
    for entry in entries:
        try:
            if not entry.name.endswith(".ips"):
                continue
            stat = entry.stat()
        except OSError:
            continue
        if stat.st_mtime >= since:
            yield entry.path, stat


def read(path, stat):
    """(header, body), or None for a report that cannot be read (yet)."""
    key = (stat.st_mtime_ns, stat.st_size)
    if path in PARSED and PARSED[path][0] == key:
        return PARSED[path][1]
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            head, _, body = handle.read().partition("\n")
        head, body = json.loads(head), json.loads(body)
    except (OSError, ValueError):
        return None
    if not (isinstance(head, dict) and isinstance(body, dict)):
        return None
    PARSED[path] = (key, (head, body))
    return head, body


def facts(head, body):
    proc = str(body.get("procName") or head.get("app_name") or "unknown")
    bundle = body.get("bundleInfo")
    ident = str((bundle if isinstance(bundle, dict) else {}).get("CFBundleIdentifier")
                or head.get("bundleID") or body.get("codeSigningID") or "")
    # Ours: not Apple's, or the test runner, which is Apple's by name alone.
    ours = (proc == "xctest" or proc.endswith("-Runner")
            or not ident.startswith("com.apple."))
    return proc, ours, str(body.get("coalitionName") or "").lower()


def one_line(text):
    return " ".join(str(text).split())[:80]


def crash_times(since):
    """{(udid, app): file times} of Apple's own apps that crashed in a
    simulator. A service outside an app, and one that only did not stop in
    time at a switch-off, are not counted."""
    found = {}
    for path, stat in new_reports(since):
        data = read(path, stat)
        if data is None:
            continue
        proc, ours, coalition = facts(*data)
        body = data[1]
        _, marker, udid = coalition.rpartition("simdevice.")
        if (ours or not marker or ".app/" not in str(body.get("procPath") or "")
                or "SIGTERM_TIMEOUT" in json.dumps(body.get("termination") or {})):
            continue
        found.setdefault((udid, proc), []).append(stat.st_mtime)
    return found


def loops(since):
    """{(udid, app): (count, span)} for two or more crashes within a minute."""
    out = {}
    for key, times in crash_times(since).items():
        times.sort()
        if any(b - a <= LOOP_SPAN for a, b in zip(times, times[1:])):
            out[key] = (len(times), round(times[-1] - times[0]))
    return out


def looping(since, udid):
    for (device, app), (count, span) in sorted(loops(since).items()):
        if device == udid.lower():
            return app, count, span
    return None


def recent(since, udid):
    now = time.time()
    return any(device == udid.lower() and now - max(times) < LOOP_SPAN
               for (device, _), times in crash_times(since).items())


def unfinished(since):
    """A report still being written: worth another look in a moment."""
    now = time.time()
    return any(now - stat.st_mtime < 10 and read(path, stat) is None
               for path, stat in new_reports(since))


# --- the watched run ----------------------------------------------------------

def processes():
    try:
        done = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,stat=,lstart="],
                              capture_output=True, text=True, errors="replace", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return {}
    table = {}
    for line in done.stdout.splitlines():
        words = line.split(None, 3)
        if len(words) == 4 and words[0].isdigit() and words[1].isdigit():
            table[int(words[0])] = (int(words[1]), words[2], words[3])
    return table


def end_tree(child):
    """The command and what descends from it, by parent id, never by name."""
    seen = {}

    def gather(table):
        frontier = {child.pid} | set(seen)
        while frontier:
            fresh = {pid for pid, row in table.items()
                     if pid in frontier or row[0] in frontier} - set(seen)
            for pid in fresh:
                seen[pid] = table[pid][2]
            frontier = fresh

    def alive(table):
        return [pid for pid, born in seen.items() if pid in table
                and table[pid][2] == born and not table[pid][1].startswith("Z")]

    def signal_all(pids, number):
        for pid in pids:
            try:
                os.kill(pid, number)
            except OSError:
                pass

    table = processes()
    gather(table)
    if child.poll() is None:
        child.terminate()
    signal_all(alive(table), signal.SIGTERM)
    deadline = time.monotonic() + seconds("KILL_AFTER", 10)
    left = []
    while time.monotonic() < deadline:
        child.poll()
        table = processes()
        left = alive(table)
        if not left and child.poll() is not None:
            return
        gather(table)
        time.sleep(0.2)
    signal_all(alive(processes()), signal.SIGKILL)
    if child.poll() is None:
        child.kill()
    child.wait()


def watch(child, since, udid):
    """The loop found while the command runs, else None. It sleeps in one wait
    on the report folder and the command's exit; if the watch itself fails the
    caller only waits for the command."""
    queue = folder = None
    try:
        queue = select.kqueue()
        folder = os.open(crash_folder(), os.O_RDONLY)
        queue.control([
            select.kevent(folder, filter=select.KQ_FILTER_VNODE,
                          flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                          fflags=select.KQ_NOTE_WRITE),
            select.kevent(child.pid, filter=select.KQ_FILTER_PROC,
                          flags=select.KQ_EV_ADD, fflags=select.KQ_NOTE_EXIT)], 0)
        while True:
            # Ended first: a loop seen with the exit is the end check's,
            # which keeps a green run green.
            if child.poll() is not None:
                return None
            found = looping(since, udid)
            if found:
                return found
            events = queue.control(None, 4, 2.0 if unfinished(since) else None)
            # The exit is heard once, and macOS can tell it before the command
            # can be reaped: wait for it here, or `poll` still says running.
            if any(e.filter == select.KQ_FILTER_PROC for e in events):
                child.wait()
    except Exception:
        return None
    finally:
        if folder is not None:
            os.close(folder)
        if queue is not None:
            queue.close()


def switch_off(udid, name, own):
    """What became of a looping phone. Only one this run holds or made is
    switched off."""
    if not own:
        held = os.environ.get("DARK_ARMY_SIMULATOR_LOCK_HELD")
        keys = [slugged(name), slugged(udid)]
        if held not in keys or not all(unheld(k) for k in keys if k != held):
            return "left on, not this run's"
    device = resolve(runtimes(20) or [], udid)
    if device is None:
        return "left as it is, the device list could not be read"
    if device.get("state") != "Booted":
        return "already off"
    if simctl("shutdown", udid, limit=30) is None:
        return "left on, it would not switch off"
    return "switched off"


def ours_crashed(since, udid):
    """Our own app or test runner crashed on that phone during this run."""
    for path, stat in new_reports(since):
        data = read(path, stat)
        if data is None:
            continue
        _, ours, coalition = facts(*data)
        if ours and coalition.endswith("simdevice." + udid.lower()):
            return True
    return False


def looped(found, since, udid, name, own, green=False):
    """Deal with a looping phone and say so. True when a crash of our own is
    there too: that run counts, so it must not read as one that proved
    nothing."""
    app, count, span = found
    state = switch_off(udid, name, own)
    try:
        os.makedirs(lock_folder(), exist_ok=True)
        with open(looped_marker(udid), "a"):
            pass
        os.utime(looped_marker(udid))
    except OSError:
        pass
    ours = ours_crashed(since, udid)
    # Its own opening words: the merge check reads "SIMULATOR LOOPING" beside
    # a 75 as "not run".
    opening = "SIMULATOR LOOP, COUNTED" if ours else "SIMULATOR LOOPING"
    if ours:
        after = "a crash of our own is there too, and it counts"
    elif green:
        after = "the run itself ended green"
    else:
        after = ("nothing was proved, not a test failure; "
                 "run it once more on the iPhone simulator-pick names")
    print("simulator-looped: %s" % udid, file=sys.stderr)
    print("%s: Apple's %s on %s crashed %d times in %d s; %s; %s"
          % (opening, app, name, count, span, state, after), file=sys.stderr, flush=True)
    return ours


class Stopped(BaseException):
    """Told to stop while the phone was still being started."""


class Run:
    def __init__(self):
        self.child, self.stop, self.interrupt, self.spoiled = None, 0, False, False

    def told(self, number, frame):
        self.stop = number
        if self.child is not None:
            self.child.send_signal(number)
        elif self.interrupt:
            self.interrupt = False
            raise Stopped()

    def catch(self):
        for number in STOPS:
            if signal.getsignal(number) != signal.SIG_IGN:
                signal.signal(number, self.told)

    def watched(self, command, since, udid, name, own, env=None):
        """The command as a child in this process group: its stdin, its exit
        code and a forwarded stop pass through."""
        self.catch()
        try:
            self.child = subprocess.Popen(command, env=env, close_fds=False)
        except OSError as err:
            print("simulator: %s: %s" % (command[0], err.strerror), file=sys.stderr)
            return 127 if isinstance(err, FileNotFoundError) else 126
        if self.stop:
            self.child.send_signal(self.stop)
        found = watch(self.child, since, udid) if udid else None
        if found:
            self.spoiled = True
            end_tree(self.child)
            return 70 if looped(found, since, udid, name, own) else 75
        code = self.child.wait()
        code = 128 - code if code < 0 else code
        if udid and not self.stop:
            found = looping(since, udid)
            if not found and recent(since, udid):
                time.sleep(seconds("LATE_WAIT", 3))
                found = looping(since, udid)
            if found:
                self.spoiled = True
                ours = looped(found, since, udid, name, own, green=code == 0)
                if code:
                    code = 70 if ours else 75
        return code


def springboard(udid, limit):
    out = simctl("spawn", udid, "launchctl", "list", limit=limit) or ""
    for line in out.splitlines():
        words = line.split()
        if len(words) == 3 and words[2] == "com.apple.SpringBoard" and words[0].isdigit():
            return words[0]
    return None


def boot(wanted, since):
    """Start the phone if it is off and wait until its home screen has kept
    one process: (id, name, the loop seen meanwhile). It never switches
    anything off; every failure is one line."""
    # One deadline for the start and the settle together: behind a 120 s wait
    # for the iPhone, more would pass the test line's 300 s idle limit.
    end = time.monotonic() + seconds("BOOT_BUDGET", 150)
    listing = runtimes(20)
    if listing is None:
        say("could not read the device list; running anyway")
        return None, wanted, None
    device = resolve(listing, wanted)
    if device is None or not device.get("udid"):
        say("%s is not in the device list; running anyway" % wanted)
        return None, wanted, None
    name, udid = device.get("name", wanted), device["udid"]
    if device.get("state") == "Booted":
        say("%s already up" % name)
        return udid, name, looping(since, udid)
    started = time.monotonic()
    if simctl("bootstatus", udid, "-b", limit=max(1, end - time.monotonic())) is None:
        say("could not start %s; running anyway" % name)
        return udid, name, looping(since, udid)
    settle = seconds("SETTLE", 20)
    most = seconds("SETTLE_MAX", 90)
    poll = seconds("SETTLE_POLL", 2)
    waited = time.monotonic()
    deadline = min(waited + most, end)
    pid, kept = None, 0.0
    while True:
        found = looping(since, udid)
        if found:
            return udid, name, found
        seen = springboard(udid, max(1, min(10, deadline - time.monotonic())))
        now = time.monotonic()
        if seen is None or seen != pid:
            pid, kept = seen, now
        elif now - kept >= settle:
            say("started %s, settled after %d s" % (name, round(now - started)))
            break
        if now >= deadline:
            say("started %s, home screen not settled after %d s; running anyway"
                % (name, round(now - waited)))
            break
        time.sleep(poll)
    return udid, name, looping(since, udid)


def boot_and_run(args):
    since, wanted, command = float(args[0]), args[1], args[3:]
    udid, name, found = None, wanted, None
    try:
        udid, name, found = boot(wanted, since)
    except Exception:
        say("could not check the phone; running anyway")
    own = bool(udid) and os.environ.get("DARK_ARMY_SIMULATOR_OWN") == udid
    if found:
        return 70 if looped(found, since, udid, name, own) else 75
    return Run().watched(command, since, udid, name, own)


# --- a phone of one's own -----------------------------------------------------

def checkout(script):
    path = os.path.realpath(script)
    for _ in range(4):
        path = os.path.dirname(path)
    return path


def model(like):
    """(device type, runtime) to copy: a device's by name or id, else a device
    type's name on the newest iOS."""
    keyed = keyed_runtimes(20) or []
    for field in ("udid", "name"):
        for runtime, devices in keyed:
            for device in devices:
                if device.get(field) == like:
                    return device.get("deviceTypeIdentifier") or device.get("name"), runtime
    try:
        types = json.loads(simctl("list", "devicetypes", "-j"))["devicetypes"]
        kind = next(t["identifier"] for t in types if t.get("name") == like)
        return kind, next(r for r, _ in keyed if "SimRuntime.iOS" in r)
    except (ValueError, KeyError, TypeError, AttributeError, StopIteration):
        return None


def discard(name, udid=None):
    """Switch off and delete every phone of exactly this name: (all gone, how
    many were removed)."""
    keyed = keyed_runtimes(10, available=False)
    mine = [d for _, devices in keyed or [] for d in devices
            if d.get("name") == name and d.get("udid")]
    if keyed is None and udid:
        mine = [{"udid": udid, "state": "Booted"}]
    gone, removed = keyed is not None or bool(mine), 0
    for device in mine:
        if device.get("state") != "Shutdown":
            simctl("shutdown", device["udid"], limit=10)
        if simctl("delete", device["udid"], limit=30) is None:
            gone = False
        else:
            removed += 1
    return gone, removed


def sweep(folder):
    """Phones whose maker is dead (the kernel dropped its lock), recorded by
    this checkout. Anything else is left alone."""
    removed = 0
    try:
        names = sorted(os.listdir(lock_folder()))
    except OSError:
        return
    for entry in names:
        if not (entry.startswith("simulator-own-") and entry.endswith(".json")):
            continue
        path = os.path.join(lock_folder(), entry)
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            record = json.loads(os.read(fd, 65536).decode("utf-8"))
            name = record["name"]
            if record["folder"] != folder or not name.startswith("own-") \
                    or not os.path.exists(path):
                continue
            gone, count = discard(name)
            removed += count
            if gone:
                os.unlink(path)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        finally:
            os.close(fd)
    if removed:
        print("simulator-own: removed %d phone%s an earlier run left behind"
              % (removed, "" if removed == 1 else "s"), file=sys.stderr, flush=True)


def own(args):
    script, rest, like = args[0], args[1:], "iPhone 17"
    if len(rest) > 1 and rest[0] == "--like":
        like, rest = rest[1], rest[2:]
    if len(rest) < 2 or rest[0] != "--":
        print("gate.sh simulator-own: needs [--like <iPhone>] -- <command>", file=sys.stderr)
        return 2
    command, folder = rest[1:], checkout(script)
    sweep(folder)

    def refused(why):
        print("simulator-own: could not make a phone (%s); nothing ran" % why,
              file=sys.stderr, flush=True)
        return 2

    copied = model(like)
    if copied is None:
        return refused("no iPhone or device type called %s" % like)
    name = "own-%s-%s" % (slugged(os.path.basename(folder))[:40] or "card",
                          os.urandom(4).hex())
    run = Run()
    run.catch()
    path = os.path.join(lock_folder(), "simulator-own-%s.json" % name)
    # The record, and its lock, before the device: no moment is unrecorded.
    try:
        os.makedirs(lock_folder(), exist_ok=True)
        record = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        fcntl.flock(record, fcntl.LOCK_EX)
        os.write(record, json.dumps(
            {"name": name, "folder": folder, "at": time.time()}).encode("utf-8"))
    except OSError:
        return refused("cannot record it in %s" % lock_folder())
    udid, ended = None, False
    try:
        udid = (simctl("create", name, copied[0], copied[1], limit=60) or "").strip()
        if not udid:
            return refused("simctl create failed")
        if run.stop:
            return 128 + run.stop
        since, found = int(time.time()), None
        run.interrupt = True
        try:
            # Only the loop: the id and the name are ours already, and a
            # list that cannot be read must not lose them.
            found = boot(udid, since)[2]
        except Exception:
            say("could not check the phone; running anyway")
        run.interrupt = False
        if found:
            return 70 if looped(found, since, udid, name, True) else 75
        env = dict(os.environ, DARK_ARMY_SIMULATOR_OWN=udid,
                   DARK_ARMY_SIMULATOR_LOCK_HELD=slugged(udid))
        code = run.watched(command, since, udid, name, True, env=env)
        ended = not run.spoiled
        return code
    except Stopped:
        return 128 + run.stop
    finally:
        # After a normal end, so a redraw is not cut off. Never when told to
        # stop: the test line kills what is left after 15 s.
        until = time.monotonic() + (seconds("OWN_DRAIN", 10) if ended else 0)
        while time.monotonic() < until and not run.stop:
            time.sleep(0.2)
        for number in STOPS:
            signal.signal(number, signal.SIG_IGN)
        if discard(name, udid or None)[0]:
            try:
                os.unlink(path)
            except OSError:
                pass
        os.close(record)


def standard(keyed, booted):
    """(True, "") when the standard iPhone is the one: in the newest plain iOS
    runtime with an iPhone, not crashing lately, and on when `booted`. Off is
    fine (`simulator-boot` starts it) and so is busy (phone runs take turns)."""
    for key, devices in keyed:
        if not re.search(r"SimRuntime\.iOS(-\d+)+$", key):
            continue
        phones = {}
        for device in devices:
            if str(device.get("name", "")).startswith("iPhone"):
                phones.setdefault(device["name"], device)
        if not phones:
            continue
        found = phones.get(STANDARD_IPHONE)
        if found is None:
            return False, "the newest iOS has none"
        if looped_lately(found.get("udid")):
            return False, "it kept crashing in the last 12 hours"
        if booted and found.get("state") != "Booted":
            return False, "it is off"
        return True, ""
    return False, "no iOS with an iPhone was found"


def pick(args):
    left_out = args[args.index("--not") + 1] if "--not" in args else None
    keyed = keyed_runtimes(15) or []
    listing = [devices for _, devices in keyed]
    if left_out is None and listing:
        chosen, why = standard(keyed, "--booted" in args)
        if chosen:
            print(STANDARD_IPHONE)
            return
        print("simulator-pick: not %s: %s" % (STANDARD_IPHONE, why), file=sys.stderr)
    if left_out is not None:
        listing = [d for d in listing if any(x.get("name") == left_out for x in d)][:1]
    # One entry a name: the newest, which is the one a `name=` destination gets.
    found = {}
    for devices in listing:
        for device in devices:
            name = str(device.get("name", ""))
            if name.startswith("iPhone") and name != left_out:
                found.setdefault(name, device)
    looping_lately = [n for n, d in found.items() if looped_lately(d.get("udid"))]
    for name in looping_lately:
        del found[name]
    on = [d for d in found.values() if d.get("state") == "Booted"]
    order = [d for d in on if free(d)] + on
    if "--booted" not in args:
        order += list(found.values())
    if not order:
        print("simulator-pick: no %siPhone is %s%s" % (
            "other " if left_out else "", "already on" if "--booted" in args else "available",
            "; %d left out for crashing over and over in the last 12 hours"
            % len(looping_lately) if looping_lately else ""), file=sys.stderr)
        sys.exit(2)
    print(order[0]["name"])


# --- the report readers --------------------------------------------------------

def crashed(since, udid):
    """0, naming what crashed, when Apple's home screen or a looping app of
    that phone did and nothing of ours did."""
    home = False
    for path, stat in new_reports(since):
        data = read(path, stat)
        if data is None:
            return 1            # it may be ours
        proc, ours, coalition = facts(*data)
        if not coalition.endswith("simdevice." + udid.lower()):
            continue
        if ours:
            return 1
        home = home or proc == "SpringBoard"
    found = looping(since, udid)
    if not found and not home:
        return 1
    app = found[0] if found else "SpringBoard"
    print("home screen" if app == "SpringBoard" else one_line(app))
    return 0


def notes(since):
    found, looped_apps = {}, loops(since)
    for path, stat in new_reports(since):
        data = read(path, stat)
        if data is None:
            proc, reason, forked = os.path.basename(path).split("-2")[0], "unreadable report", False
        else:
            head, body = data
            proc, ours, coalition = facts(head, body)
            if ("simdevice." in coalition and not ours and proc != "SpringBoard"
                    and (coalition.rpartition("simdevice.")[2], proc) not in looped_apps):
                continue
            ended = body.get("termination") or {}
            raised = body.get("exception") or {}
            reason = (ended.get("indicator") or raised.get("signal")
                      or raised.get("type") or "unknown reason")
            forked = "crashed on child side of fork pre-exec" in json.dumps(body.get("asi") or {})
        entry = found.setdefault(one_line(proc), [0, one_line(reason), False])
        entry[0] += 1
        entry[2] = entry[2] or forked
    for proc, (count, reason, forked) in found.items():
        print("CRASH REPORT: %s \u00d7%d \u2014 %s%s (may belong to another run on this Mac)" % (
            proc, count, reason,
            "; a forked child; start a fresh interpreter instead" if forked else ""))


mode, rest = sys.argv[1], sys.argv[2:]
if mode == "pick":
    pick(rest)
elif mode == "udid":
    device = resolve(runtimes(30) or [], rest[0])
    print((device or {}).get("udid", ""))
elif mode == "boot":
    sys.exit(boot_and_run(rest))
elif mode == "own":
    sys.exit(own(rest))
elif mode == "sweep":
    try:
        sweep(checkout(rest[0]))
    except Exception:
        pass                    # never the reason the caller fails
elif mode == "crashed":
    sys.exit(crashed(float(rest[0]), rest[1]))
else:
    notes(float(rest[0]))
PY

simulator_devices() { python3 -I -c "$SIMULATOR_PY" "$@"; }

# simulator-boot <device> -- <cmd…>: the command, on a phone that is on and
# settled, watched for a phone that keeps crashing. `simulator_prefix` puts it
# inside the device's lock.
simulator_boot() {
    local device="${1:-}" since
    [ $# -eq 0 ] || shift
    [ "${1:-}" != "--" ] || shift
    if [ -z "$device" ] || [ $# -eq 0 ]; then
        echo "gate.sh simulator-boot: needs <device> -- <command>" >&2
        return 2
    fi
    # This run's turn starts here, inside both locks: a report older than
    # this belongs to whoever held them.
    since="$(date +%s)"
    echo "simulator-since: $since" >&2
    command -v python3 >/dev/null 2>&1 || exec "$@"
    exec python3 -I -c "$SIMULATOR_PY" boot "$since" "$device" -- "$@"
}

simulator_pick() { simulator_devices pick "$@"; }

# simulator-own [--like <iPhone>] -- <cmd…>: the command on a phone made for it
# and removed after it. `simulator_sweep` removes what a cut-off run left.
simulator_own() { exec python3 -I -c "$SIMULATOR_PY" own "$SIMULATOR_SELF" "$@"; }
simulator_sweep() { simulator_devices sweep "$SIMULATOR_SELF" || true; }

# crash_notes <since-epoch>: one line a process that left a crash report. It
# never changes an exit code.
crash_notes() {
    simulator_devices notes "$1" || true
}

# simulator_crashed <since-epoch> <udid>: Apple's home screen on that phone
# crashed, or an app of Apple's kept crashing, and nothing of ours did; prints
# which.
simulator_crashed() {
    simulator_devices crashed "$1" "$2"
}

# simulator_since <log> <fallback>: when the run in this log got its iPhone,
# the last try's when the test line repeated it.
simulator_since() {
    local seen
    seen="$(sed -n 's/^simulator-since: \([0-9][0-9]*\)$/\1/p' "$1" 2>/dev/null | tail -n 1)"
    echo "${seen:-$2}"
}

# simulator_spoiled <since> <code> <device> <log> <gate> <dispatch>: 0 when a
# red run is not to be counted because Apple's home screen crashed under it, or
# an app of Apple's kept crashing there, once per gate and dispatch.
simulator_spoiled() {
    local since="$1" code="$2" device="$3" log="$4" gate="$5" dispatch="$6"
    [ "$code" != 0 ] && [ "$code" != 75 ] && [ -n "$device" ] || return 1
    local other udid marker what
    # The test line's repeat: the result came from the other iPhone.
    other="$(sed -n 's/^suite lock: trying once more on \(.*\) instead of .*$/\1/p' "$log" | tail -n 1)"
    [ -z "$other" ] || device="$other"
    udid="$(simulator_devices udid "$device" 2>/dev/null)"
    [ -n "$udid" ] || return 1
    what="$(simulator_crashed "$since" "$udid")" || return 1
    marker="$SCRATCH/.simulator-crash-$gate-d$dispatch"
    if [ -e "$marker" ]; then
        echo "SIMULATOR CRASHED AGAIN: Apple's $what on $device crashed a second time for $gate in dispatch $dispatch — this run is counted; it is worth a person's look"
        return 1
    fi
    : > "$marker"
    mv "$log" "${log%.log}.simcrash.log"
    echo "SIMULATOR CRASHED: Apple's $what on $device crashed during this run — not an attempt; run it again"
    return 0
}

# simulator_prefix <words…>: sets SIM_DEVICE, SIM_LOCK and SIM_PREFIX (empty
# when no lock is to be taken).
simulator_prefix() {
    SIM_DEVICE="" SIM_LOCK="" SIM_PREFIX=()
    SIM_DEVICE="$(simulator_device "$@")"
    [ -n "$SIM_DEVICE" ] || return 0
    local slug dir wait=1800
    slug="$(printf '%s' "$SIM_DEVICE" | LC_ALL=C tr '[:upper:]' '[:lower:]' \
        | LC_ALL=C sed -e 's/[^a-z0-9][^a-z0-9]*/-/g' -e 's/^-//' -e 's/-$//' | cut -c1-64)"
    [ -n "$slug" ] || slug=unnamed
    # Re-entry: a run that already holds this device never waits on itself.
    [ "${DARK_ARMY_SIMULATOR_LOCK_HELD:-}" != "$slug" ] || return 0
    dir="${DARK_ARMY_SIMULATOR_LOCK_DIR:-$HOME/.dark-army}"
    SIM_LOCK="$dir/simulator-$slug.lock"
    # The boot step: inside the lock, directly before the command.
    local boot=()
    [ "$SIM_DEVICE" = unnamed ] || boot=(/bin/bash "$SIMULATOR_SELF" simulator-boot "$SIM_DEVICE" --)
    if [ ! -x /usr/bin/lockf ]; then
        echo "simulator lock: unavailable (no /usr/bin/lockf); running without it" >&2
        SIM_PREFIX=(${boot[@]+"${boot[@]}"})
        return 0
    fi
    if ! mkdir -p "$dir" 2>/dev/null || ! ( : >> "$SIM_LOCK" ) 2>/dev/null; then
        echo "simulator lock: unavailable (cannot write $SIM_LOCK); running without it" >&2
        SIM_PREFIX=(${boot[@]+"${boot[@]}"})
        return 0
    fi
    # A run that has its turn in the test line waits briefly: everybody stands
    # behind it, and a run doing nothing for long is ended as stuck.
    [ -z "${DARK_ARMY_SUITE_LOCK_HELD:-}" ] || wait=120
    wait="${DARK_ARMY_SIMULATOR_LOCK_TIMEOUT:-$wait}"
    SIM_PREFIX=(env "DARK_ARMY_SIMULATOR_LOCK_HELD=$slug" /usr/bin/lockf -k -t "$wait" "$SIM_LOCK"
        ${boot[@]+"${boot[@]}"})
}

simulator_busy_line() {
    [ "${SIM_PREFIX[0]:-}" = env ] || return 0
    /usr/bin/lockf -s -k -t 0 "$SIM_LOCK" true 2>/dev/null
    [ $? -ne 75 ] || echo "simulator lock: waiting for another run on $SIM_DEVICE — $SIM_LOCK" >&2
}

# simulator_exec [--] <cmd…>: run the command once its simulator is free.
simulator_exec() {
    [ "${1:-}" != "--" ] || shift
    if [ $# -eq 0 ]; then
        echo "gate.sh simulator: no command" >&2
        return 2
    fi
    simulator_prefix "$@"
    [ -z "$SIM_DEVICE" ] || echo "simulator-lock: $SIM_DEVICE $SIM_LOCK" >&2
    simulator_busy_line
    exec ${SIM_PREFIX[@]+"${SIM_PREFIX[@]}"} "$@"
}

# simulator_timed_out <log> <exit code>: whether a wrapped run ended because the
# wait for the simulator ran out, so nothing ran.
simulator_timed_out() {
    [ "$2" = 75 ] && grep -q 'lockf:' "$1" && grep -q 'already locked' "$1"
}
# --- end simulator lock ---
if [ "${1:-}" = simulator ]; then shift; simulator_exec "$@"; exit $?; fi
if [ "${1:-}" = simulator-boot ]; then shift; simulator_boot "$@"; exit $?; fi
if [ "${1:-}" = simulator-pick ]; then shift; simulator_pick "$@"; exit $?; fi
if [ "${1:-}" = simulator-own ]; then shift; simulator_own "$@"; exit $?; fi

SCRATCH="${SCRATCH:-}"
if [ -z "$SCRATCH" ]; then
    echo "gate.sh: SCRATCH is not set — export the run's scratch directory first" >&2
    exit 2
fi
mkdir -p "$SCRATCH"
REPO="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
LEDGER="$SCRATCH/ship-attempts.json"
# The main checkout: the parent of the common git dir (a linked worktree's
# own .git is a file). Falls back to $REPO when git cannot say.
MAIN="$(dirname "$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" 2>/dev/null)"
[ -d "$MAIN" ] || MAIN="$REPO"
# resolve_venv sets VENV (empty when none) and VENV_BORROWED (1 when it is the
# main checkout's). Read-only: nothing is created, linked or installed.
VENV=""
VENV_BORROWED=""
resolve_venv() {
    if [ -x "$REPO/host/.venv/bin/pytest" ]; then
        VENV="$REPO/host/.venv"
        # The snapshot's link to the main checkout's venv is still borrowed.
        if [ "$MAIN" != "$REPO" ] && [ -L "$REPO/host/.venv" ] \
            && [ "$(realpath "$REPO/host/.venv")" = "$(realpath "$MAIN/host/.venv" 2>/dev/null)" ]; then
            VENV_BORROWED=1
        fi
    elif [ "$MAIN" != "$REPO" ] && [ -x "$MAIN/host/.venv/bin/pytest" ]; then
        VENV="$MAIN/host/.venv"
        VENV_BORROWED=1
    fi
}
resolve_venv
PYTEST="${SHIP_PYTEST:-${VENV:-$REPO/host/.venv}/bin/pytest}"
# This script's own folder and checkout, resolved once before any `cd`: a
# relative ${BASH_SOURCE[0]} stops resolving after `run` moves into host/ or
# panel/, and the suite lock was then skipped without a word.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOLS_ROOT="$(cd "$SCRIPT_DIR/../../.." 2>/dev/null && pwd)"
# The priority policy lives in low-priority.sh, found beside this script
# (never through $REPO, which is the cwd's repository, not this checkout).
LOW_PRIORITY="$SCRIPT_DIR/low-priority.sh"
PRE_EXISTING="$SCRATCH/pre-existing.txt"
IN_FLIGHT="$SCRATCH/in-flight.txt"
# A pytest run red only on PRE-EXISTING ids is not counted, this many per gate per dispatch.
FREE_RUNS=2
FAST_LINES="${SHIP_FAST_LINES:-150}"
# The short review's second door: a change that only redraws a screen.
LOOKS_LINES=300
# Binary artifacts a `git diff` cannot replay with `git apply` (no full
# index line); a dirty packaged binary must not poison the baseline patch.
SNAPSHOT_EXCLUDES=(
    ':(exclude)*.vsix'
    ':(exclude)*.png'
    ':(exclude)*.gif'
    ':(exclude)*.jpg'
    ':(exclude)*.jpeg'
    ':(exclude)*.webp'
    ':(exclude)*.icns'
    ':(exclude)*.zip'
)

# The path and content floors the review phases grep for. Kept here so the
# lane and `references/implement.md` cannot drift apart: the reference names
# this script, this script holds the patterns.
# Who is refused the short review, and nothing else: wider than the integration
# review's floor, so a short change to these still meets the bug auditor.
FULL_LANE_PATHS='host/setup\.py|host/build\.sh|host/requirements|dark_army_menubar/(hooks|first_run|preferences|notifier|panel_process)\.py|dark_army_daemon/(api_server|session_store|jobs_store|signals)\.py|panel/(Package\.swift|Sources/BobPanel/(BoardModels|EnrollmentModels|TerminalModels|ActionModels|BoardClient|Fetchers|OutcomeClient|Lifecycle|Models|DaemonClient)\.swift)'
# The integration review: installing and packaging (hooks and the pack),
# saved data and what comes back after a restart, and a press that ends or
# deletes something.
INTEGRATION_PATHS='host/setup\.py|host/build\.sh|host/requirements|dark_army_menubar/(hooks|first_run|preferences|notifier|panel_process|pack_[A-Za-z0-9_]*)\.py|dark_army_menubar/agent_pack/|dark_army_daemon/(paths|board|[A-Za-z0-9_]*_store)\.py|panel/(Package\.swift|Sources/BobPanel/Lifecycle\.swift)|ios/BobPhone/(Receipts|Outbox)\.swift'
# Read on product lines only (`product_lines`). A whole word is spelled with
# bracket classes, which macOS grep -E reads.
INTEGRATION_CONTENT='atomic_write|os\.replace|(CREATE|ALTER) TABLE|_PRIVATE_FILES|save_[A-Za-z0-9_]*\(|_[A-Za-z0-9_]*save\(|\.save\(|restoreHeld|UserDefaults|@AppStorage|close_terminal|stop_session|delete_[A-Za-z0-9_]*|board_delete|clear_done|press(Done|Stop|Close|Delete)|rmtree|unlink\(|removeItem|SIGTERM|SIGKILL|(^|[^A-Za-z0-9_])kill\('
# The same kind in the apps' camel case.
INTEGRATION_CONTENT="$INTEGRATION_CONTENT"'|(^|[^A-Za-z0-9_])delete[A-Z][A-Za-z0-9_]*\(|[A-Za-z0-9_]*[a-z0-9]Delete[A-Za-z0-9_]*\(|\.delete\(|[A-Za-z0-9_]*[cC]lear[A-Za-z]*Done[A-Za-z0-9_]*\(|boardReset|boardManualClear|(close|forceClose|dismiss)Terminal|closeTab|missionEnd|missionTabClose|stopSession|unpair[A-Za-z]*\(|unenrol[A-Za-z]*\(|forget(Pairing|PairedState)|revoke[A-Za-z]*\(|dismissAll\(|discard(Edits|StagedAttachments)|abandon\(|([Cc]lient|actions)[?!]?\.(stop|end)[A-Za-z]*\(|[Oo]utbox[?!]?\.(remove|clearDraft)\('
# The phone passes the verb as a value.
INTEGRATION_CONTENT="$INTEGRATION_CONTENT"'|PhoneActions\.([A-Za-z]*(Delete|ClearDone|ManualClear|End|Stop|Close)|delete|stop|close|end)[A-Za-z]*'
# The looks door: drawing files, told by how they are named (anything else is
# not one), the tests and docs beside them, and no line holding a listed
# sending spelling (SENDING_CALLS; a view helper outside the list still passes).
DRAWING_PATHS='^(panel/Sources/BobPanel|ios/BobPhone)/[^/]*(View|Views|Screen|Sheet|Pane|Rail|Bar|Bars|Card|Cards|Row|Rows|Banner|Tile|Tiles|Page|Pages|Tabs|Ring|Pill|Glass|Theme|Look|LookControls|Motion|Column|Header|Heading|Stack|Dense|Layout|Window)\.swift$'
BESIDE_PATHS='^(host/tests/(test_[^/]*|ui_counts|slow_tier|swift_pin_keep)\.py|panel/Tests/.*|ios/BobPhoneTests/.*|docs/.*\.md)$'
# Fails closed on the receiver: any method on something that talks to the Mac,
# then the write verbs and bare calls the apps spell without one.
SENDING_CALLS='(^|[^A-Za-z0-9_])[A-Za-z0-9_]*([Cc]lient|[Hh]ome|[Oo]utbox|[Tt]ransport|[Aa]ctions)(\(\))?[?!]?\.[A-Za-z_][A-Za-z0-9_]*[[:space:]]*[({]'
SENDING_CALLS="$SENDING_CALLS"'|(action|perform|on[A-Z][A-Za-z]*):[[:space:]]*[A-Za-z0-9_.?!]*([Cc]lient|[Aa]ctions)[?!]?\.|PhoneActions\.|enqueue\('
SENDING_CALLS="$SENDING_CALLS"'|\.(act|post|send|perform|dispatch|press[A-Z]|start[A-Z]|stop|answer|approve|save|delete|unpairDevice|enroll|unenroll|setAway|terminalInput|outcomeWrite|scoutingDelete|upload|mergeAll|reviewMerge|reviewAndMerge|flagDelete|clearDone|closeTerminal|moveCard|refine|retry|createEpic|renameEpic|enrol|dismiss|lowPriority|switchLocal|wrapUp|reply|board(Delete|Update|Reorder|Reset|Review|Merge|Start|Create|Promote|Unqueue|Manual|SetProjectShown|ClearDone|EpicDelete|Dispatch))[A-Za-z0-9_]*[[:space:]]*[({]'
SENDING_CALLS="$SENDING_CALLS"'|(^|[^A-Za-z0-9_.])(send|post|approve|answer[A-Z]|press[A-Z]|delete[A-Z]|dispatch[A-Z]|startCard)[A-Za-z0-9_]*\(|URLSession|URLRequest|httpMethod|\.resume\(\)'
# The client handed to another object's method (the leading dot leaves a view's
# constructor alone), and the listed sending helpers of a view.
SENDING_CALLS="$SENDING_CALLS"'|\.[a-z][A-Za-z0-9_]*\(.*client:[[:space:]]*[A-Za-z0-9_.]*[Cc]lient'
SENDING_HELPERS='(deploy|deployAll|endHeld|merge|mergeAll|mergeAllStop|reviewAndMerge|runReview|fixMerge|unqueue|promote|start|delete)'
SENDING_CALLS="$SENDING_CALLS"'|(^|[^A-Za-z0-9_.])'"$SENDING_HELPERS"'\(|self\??\.'"$SENDING_HELPERS"'\(|(action|perform):[[:space:]]*(self\.)?'"$SENDING_HELPERS"'([^A-Za-z0-9_(:.]|$)'
SECURITY_PATHS='ios/BobPhone/(Client|Pairing|Push|RelayTransport|RemoteAuth|HomeTransport|HostAddress|Outbox|LeaseReminder|BobPhoneApp)\.swift|ios/BobPhoneWidget/|dark_army_daemon/(relay|relay_client|devices|lan_hosts|enrollment|paths|channel_server|terminal_stream|command_receipts|api_server)\.py|panel/Sources/BobPanel/(PairingView|RelaySheet)\.swift'
SECURITY_CONTENT='LAN_ACTIONS|REMOTE_ACTIONS|_home_open|SealedCodec|note_lan_proof|set_lease_days|_PRIVATE_FILES|X-Bob-Token'
# The phone's simulator tests run on this Mac only for a phone change. CI's
# `changes` job in tests.yml matches this and, as well, the two workflow files
# (`^ios/|^\.github/workflows/(tests|phone-tests)\.yml$`), a superset: the
# workflow files are proved by running them in CI, which a local simulator run
# cannot do, so they are CI's alone. Everything the phone shares lives in ios/.
PHONE_PATHS='^ios/'

# The canonical inner commands of the two reusable gates, exactly the `argv:`
# text `cmd_run` records once the suite-lock wrapper is stripped (`$*` drops the
# quotes around `sh -c`'s script). The briefs name the same commands; the pin
# test in host/tests/test_ship_gate_briefs.py fails the moment they drift apart.
CANON_PYTEST_FULL='.venv/bin/pytest -q -n 8 -p no:cacheprovider'
CANON_SWIFT="sh -c swift build --build-tests && python3 ../tools/panel_tests.py"
# The phone's, run from the checkout's root; only the iPhone's name is free.
CANON_PHONE='bash -c cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone -destination "platform=iOS Simulator,name=iPhone" -skipPackagePluginValidation -derivedDataPath "$SCRATCH/build/phone"'

delta_digest() {
    (cd "$REPO" && { git diff HEAD; git ls-files --others --exclude-standard | xargs -I{} cat {} 2>/dev/null; } \
        | shasum -a 256 | cut -c1-16)
}

# fingerprint <gate>: 16 hex over every tracked-or-untracked-not-ignored
# path with its mode and content bytes (or its absence, or its link target) and
# whether git tracks it, and the gate's toolchain. No HEAD for the four reusable
# gates, so a commit of the same tracked files keeps it (`reuse` checks the
# commit itself); any other name keeps HEAD. Stronger than
# delta_digest, which omits untracked names, modes and the toolchain. It writes nothing (no git add, no
# write-tree), so a read-only sandbox can run it. A SCRATCH inside the repo that
# is not git-ignored changes the fingerprint on every log write: always RERUN,
# which is safe.
#
# `phone` prints `unreadable` when Xcode, its path or the simulator runtimes
# cannot be read. `ios` is ios/ alone (no HEAD, no toolchain): it only says
# whether a phone run may wait, never that one passed; it prints nothing when
# any of it cannot be read.
fingerprint() {
    python3 - "$REPO" "${1:-}" "${VENV:-$REPO/host/.venv}" <<'PY'
import glob, hashlib, os, subprocess, sys
repo, gate, venv = sys.argv[1:4]
env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")

def out(argv, cwd=repo):
    try:
        done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=60)
        return (done.stdout + done.stderr).strip() if done.returncode == 0 else "absent"
    except (OSError, subprocess.SubprocessError):
        return "absent"

h = hashlib.sha256()
def put(*parts):
    for part in parts:
        h.update(part if isinstance(part, bytes) else str(part).encode("utf-8", "surrogateescape"))
        h.update(b"\0")

reusable = gate in ("pytest-full", "pytest-touched", "swift", "phone")
if gate != "ios" and not reusable:
    put("head", out(["git", "rev-parse", "HEAD"]))
tracked = set()
if reusable:
    cached = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-z", "--cached"],
                            cwd=repo, env=env, capture_output=True)
    tracked = set(cached.stdout.split(b"\0"))
done = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-z", "-co", "--exclude-standard"]
                      + (["--", "ios"] if gate == "ios" else []), cwd=repo, env=env, capture_output=True)
if gate == "ios" and done.returncode != 0:
    sys.exit(1)
listing = done.stdout
for raw in sorted(set(p for p in listing.split(b"\0") if p)):
    path = os.path.join(repo.encode(), raw)
    if reusable:
        put("tracked" if raw in tracked else "untracked")
    if os.path.islink(path):
        put("path", raw, "L", os.readlink(path))
    elif os.path.isfile(path):
        try:
            with open(path, "rb") as fh:
                digest = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            if gate == "ios":
                sys.exit(1)
            digest = "unreadable"
        put("path", raw, "X" if os.access(path, os.X_OK) else "-", digest)
    else:
        put("path", raw, "D")
if gate in ("pytest-full", "pytest-touched"):
    put("python", out([os.path.join(venv, "bin/python"), "-VV"]))
    dists = sorted(os.path.basename(d) for d in glob.glob(os.path.join(venv, "lib/python*/site-packages/*.dist-info")))
    put("dists", "\n".join(dists), "addopts", os.environ.get("PYTEST_ADDOPTS", ""))
elif gate == "swift":
    put("swift", out(["swift", "--version"]), "xcode", out(["xcode-select", "-p"]))
elif gate == "phone":
    for argv in (["xcodebuild", "-version"], ["xcode-select", "-p"], ["xcrun", "simctl", "list", "runtimes"]):
        # stdout alone: a service starting up talks on stderr.
        try:
            read = subprocess.run(argv, cwd=repo, env=env, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            read = None
        if read is None or read.returncode != 0 or not read.stdout.strip():
            print("unreadable")
            sys.exit(0)
        put(argv[0], read.stdout.strip())
print(h.hexdigest()[:16])
PY
}

# ledger_field <gate> <dispatch> <what> [closing] [digest] [over]: `attempts`
# (rows so far, names the log), `spent` (rows that count against the budget: a
# green pytest-targeted, pytest-touched, swift-targeted or phone-targeted row is free, and so is a pytest row red
# only on ids on pre-existing.txt as read now, the first FREE_RUNS per gate),
# `confirm` (`ended` when a confirming run was red on more than those ids, `offer` when this gate is
# stopped — `over` budget, or the same ids red twice — its last row is red and
# `digest` differs from that row's: one run is due) or `last` (the last row's failing ids minus every id classed since, one per
# line). The ledger is JSON Lines; a reader that expects one document is
# wrong, so this one reads a line at a time. `spent` and `last` read one class
# of run, the closing ones (`closing` non-empty) or the others, never both;
# `spent` counts a closing run only when it was red.
ledger_field() {
    python3 - "$LEDGER" "$1" "$2" "$3" "$PRE_EXISTING" "$IN_FLIGHT" "$FREE_RUNS" "${4:-}" "${5:-}" "${6:-}" <<'PY'
import json, sys
path, gate, dispatch, what, pre_path, fly_path, free_cap, closing, digest, over = sys.argv[1:]
def read_ids(p):
    try:
        with open(p, encoding="utf-8") as fh:
            return set(l.rstrip("\n") for l in fh if l.strip())
    except (OSError, IOError):
        return set()
rows = []
try:
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("gate") == gate and str(row.get("dispatch")) == dispatch and row.get("attempt") is not None:
                rows.append(row)
except FileNotFoundError:
    pass
if what == "attempts":
    print(len(rows))
    sys.exit(0)
rows = [r for r in rows if bool(r.get("closing")) == bool(closing)]
pre = read_ids(pre_path)
def pre_only(row):
    ids = row.get("all_failing_ids")
    return (str(row.get("gate", "")).startswith("pytest") and row.get("exit") == 1
            and isinstance(ids, list) and bool(ids) and all(i in pre for i in ids))
def still_red(row, skip):
    return [i for i in (row.get("failing_ids") or []) if i not in skip]
if what == "confirm":
    if any(r.get("confirm") and r.get("exit") != 0 and not pre_only(r) for r in rows):
        print("ended")
        sys.exit(0)
    if (gate not in ("pytest-targeted", "pytest-touched", "swift", "swift-targeted", "phone", "phone-targeted")
            or not rows or any(r.get("confirm") for r in rows)
            or rows[-1].get("exit") == 0 or rows[-1].get("delta_digest") == digest):
        sys.exit(0)
    skip = pre | read_ids(fly_path)
    red = [sorted(still_red(r, skip)) for r in rows[-2:] if r.get("exit") != 0]
    if over or (len(red) == 2 and red[0] and red[0] == red[1]):
        print("offer")
elif what == "spent":
    if closing or gate in ("pytest-targeted", "pytest-touched", "swift-targeted", "phone-targeted"):
        rows = [r for r in rows if r.get("exit") != 0]
    free = 0
    for row in rows:
        if pre_only(row) and free < int(free_cap):
            free += 1
    print(len(rows) - free)
elif rows:
    skip = pre | read_ids(fly_path)
    print("\n".join(still_red(rows[-1], skip)))
PY
}

append_row() {
    python3 - "$LEDGER" "$@" <<'PY'
import json, sys
path, gate, attempt, digest, code, dispatch, ids = sys.argv[1:8]
row = {"gate": gate,
       "attempt": None if attempt == "null" else int(attempt),
       "failing_ids": [i for i in ids.split("\n") if i],
       "delta_digest": digest,
       "exit": None if code == "null" else int(code),
       "dispatch": int(dispatch)}
if len(sys.argv) > 8:
    row["reason"] = sys.argv[8]
import os
if os.environ.get("ROW_FINGERPRINT"):
    row["fingerprint"] = os.environ["ROW_FINGERPRINT"]
if os.environ.get("ROW_ALL_IDS"):
    row["all_failing_ids"] = [i for i in os.environ["ROW_ALL_IDS"].split("\n") if i]
for key, name in (("cpu_s", "ROW_CPU_S"), ("wall_s", "ROW_WALL_S")):
    if os.environ.get(name):
        row[key] = float(os.environ[name])
if os.environ.get("ROW_CLOSING"):
    row["closing"] = True
if os.environ.get("ROW_CONFIRM"):
    row["confirm"] = True
if os.environ.get("ROW_IOS_DIGEST"):
    row["ios_digest"] = os.environ["ROW_IOS_DIGEST"]
with open(path, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(row) + "\n")
PY
}

# failing_ids <log>: the ids off pytest's `FAILED <id> - <msg>` / `ERROR <id>`
# lines, one per line, whole. A bare word split cut `[ /clear]` at its space,
# so the id never matched the pre-existing list. Rule: head = text to the first
# space; no `[` in head -> head is the id; else walk bracket depth from that
# `[` and, if it closes at depth 0 with an empty or ` - ` tail, the id runs
# through the close; otherwise (never closes, closes early) cut at ` - `.
failing_ids() {
    python3 - "$1" <<'PY'
import re, sys
ids = set()
with open(sys.argv[1], encoding="utf-8", errors="replace") as fh:
    for line in fh:
        m = re.match(r"(?:FAILED|ERROR) (.*?)\r?\n?$", line)
        if not m:
            continue
        rest = m.group(1)
        head = rest.split(" ", 1)[0]
        if "[" not in head:
            ident = head
        else:
            ident = None
            depth = 0
            for j in range(rest.index("["), len(rest)):
                c = rest[j]
                if c == "[":
                    depth += 1
                elif c == "]":
                    depth -= 1
                    if depth == 0:
                        tail = rest[j + 1:]
                        if tail == "" or tail.startswith(" - "):
                            ident = rest[:j + 1]
                        if tail == "":
                            # Closing only at end of line: an unmatched `[` in
                            # the id let the walk run into a message ending in
                            # `]`; the earliest `] - ` is the real boundary.
                            k = rest.find("] - ", rest.index("["))
                            if k != -1:
                                ident = rest[:k + 1]
                        break
            if ident is None:
                ident = rest.split(" - ", 1)[0]
        if ident:
            ids.add(ident)
if ids:
    print("\n".join(sorted(ids)))
PY
}

# --- failure reader (shared with the pack's gate.sh; test_agent_pack_gate.py pins it) ---
# What a red gate's ledger row names, read only from lines where a runner says
# "this test failed". A guessed id makes two unrelated failures look the same
# and stops a run for nothing; an empty list never does.
#   failed_tests <log>  the failed test names, distinct, in the order printed:
#                       pytest, XCTest, Swift Testing, Xcode's `Failing
#                       tests:` list, Node (spec and TAP), Jest, Vitest, plain
#                       scripts and SHIP_FAIL_REGEX (a pattern with no group
#                       names the whole line). A trailing duration is no part
#                       of a name. No name or error line passes 500 characters.
#   error_lines <log>   only when no test was named: the compile errors, else
#                       one careful error line, else nothing.
read_failures() {
    python3 - "$1" "$2" "${SHIP_FAIL_REGEX:-}" <<'PY'
import re, sys

what, path, extra = sys.argv[1:4]
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# The helper's own lines, after the two header lines (argv, cwd).
OWN = re.compile(r"(?:venv|fingerprint-[a-z]+|suite lock|priority|exit):")
lines = []
with open(path, encoding="utf-8", errors="replace") as fh:
    for n, line in enumerate(fh):
        line = ANSI.sub("", line.rstrip("\r\n"))
        if n >= 2 and not OWN.match(line):
            lines.append(line)

# A parameter may hold spaces: `t.py::t[a b] - message` is read to its bracket.
PYTEST_FAILED = re.compile(r"^FAILED (\S+?\[.*?\](?= - |\s*$)|\S+)")
PYTEST_ERROR = re.compile(
    r"^ERROR (\S*(?:::|\.py)\S*?\[.*?\](?= - |\s*$)|\S*(?:::|\.py)\S*)")
CASE_RED = re.compile(r"Test [Cc]ase '(.+?)' (?:failed|errored)")
CASE_STARTED = re.compile(r"Test [Cc]ase '(.+?)' started")
CASE_ENDED = re.compile(r"Test [Cc]ase '(.+?)' (?:passed|failed|errored|skipped)")
CRASHED = re.compile(r"unexpected signal code|Restarting after unexpected exit")
SWIFT_TOTAL = re.compile(r"^\s*✘ (?:Suite |Test run with \d)")
SWIFT_TESTING = re.compile(
    r"^\s*✘ Test (.+?) (?:recorded an issue|failed after|with \d+ test cases? failed after)")
NODE = re.compile(r"^\s*✖ (.+) \(\d+(?:\.\d+)?ms\)$")
TAP = re.compile(r"^\s*not ok \d+ - (.+)$")
TAP_NOT_RED = re.compile(r"(?<!\\)#\s*(?:TODO|SKIP)\b", re.I)
DURATION = r"(?:\s*[(\[]\d+(?:\.\d+)? ?m?s[)\]])?\s*$"
# Vitest and Jest may print the time bare: `× adds numbers 5ms`. One time is
# cut, bracketed or else bare `ms`: `retries after 1s (3 ms)` keeps its `1s`.
MARKED = re.compile(
    r"^\s*[✘✕×] (.+?)(?:\s*[(\[]\d+(?:\.\d+)? ?m?s[)\]]|\s+\d+(?:\.\d+)?ms)?\s*$")
# A whole line named by the project's own pattern (Go prints `0.123s` bare).
LINE_TIME = re.compile(
    r"(?:\s*[(\[]\d+(?:\.\d+)? ?m?s[)\]]|\s+\d+(?:\.\d+)?m?s)?\s*$")
FAIL_FILE = re.compile(r"^ ?FAIL {1,2}(.+?)" + DURATION)
LISTED = re.compile(r"^[ \t]+([^\s/][^()]*\([^()]*\))\s*$")


def named_tests():
    found = []      # (line number, name)
    listed = []     # (line number, entry) from Xcode's `Failing tests:`
    started, ended = [], {}
    crashed = listing = False
    for n, line in enumerate(lines):
        if CRASHED.search(line):
            crashed = True
        m = CASE_STARTED.search(line)
        if m:
            started.append((n, m.group(1)))
        m = CASE_ENDED.search(line)
        if m:
            ended[m.group(1)] = True
        if line.strip() == "Failing tests:":
            listing = True
            continue
        if listing:
            m = LISTED.match(line)
            if m:
                listed.append((n, m.group(1).strip()))
                continue
            # Xcode interleaves its result-bundle lines into the list.
            if line.strip() and not line[0].isspace() and not line.startswith("Test session results"):
                listing = False
        name = None
        taken = False
        m = PYTEST_FAILED.match(line) or PYTEST_ERROR.match(line) or CASE_RED.search(line)
        if m:
            name, taken = m.group(1), True
        elif SWIFT_TOTAL.match(line):
            taken = True
        else:
            m = SWIFT_TESTING.match(line) or NODE.match(line)
            if m:
                name, taken = m.group(1), True
            else:
                m = TAP.match(line)
                if m:
                    taken = True
                    if not TAP_NOT_RED.search(m.group(1)):
                        name = re.sub(r"\\([#\\])", r"\1", m.group(1))
                else:
                    m = MARKED.match(line) or FAIL_FILE.match(line)
                    if m:
                        name, taken = m.group(1), True
        if not taken and extra:
            m = re.search(extra, line)
            if m:
                # With no group the match is often a constant (`^--- FAIL`).
                name = m.group(1) if m.re.groups else LINE_TIME.sub("", line, count=1)
        if name and name.strip():
            found.append((n, name.strip()))
    if crashed:
        found += [(n, name) for n, name in started if name not in ended]
    words = [set(re.findall(r"\w+", name)) for _, name in found]
    for n, entry in listed:
        parts = re.findall(r"\w+", entry.split("(", 1)[0])[-2:]
        if parts and not any(set(parts) <= have for have in words):
            found.append((n, entry))
    out = []
    for _, name in sorted(found, key=lambda pair: pair[0]):
        if name not in out:
            out.append(name)
    return out


COMPILE = [re.compile(p) for p in (
    r"^(?!\s)[^:]+:\d+(?::\d+)?: (?:fatal )?error: ",
    r"^(?:[\w.+-]+: )?(?:fatal )?error: ",
    r"\berror TS\d+:",
    r"^\s*\d+:\d+\s+error\s",
    r"^[^:\s][^:]*:\d+:\d+: [A-Z]+\d+ ",  # a linter's row: `a.py:1:1: F401 …`
)]
# Says that something failed, not what.
ONLY_FAILED = re.compile(
    r"Build failed|Testing failed|[Tt]he following (?:build )?commands? failed"
    r"|failed with a nonzero exit code|[Cc]ommand failed with exit code"
    r"|^npm (?:error|ERR!) "
    r"|^g?make(?:\[\d+\])?: \*\*\* .*\bError \d+"
    r"|Process '.*' exited with|^error: fatalError$"
    r"|^\s*Found \d+ errors?\b")
OWN_TOOLS = ("Command line invocation:", "Test Suite '", "Building for ")
ERROR_WORD = re.compile(r"\b[Ee][Rr][Rr][Oo][Rr]\b|\b\w+Error\b")
NOT_AN_ERROR = re.compile(
    r"^\s*(?:✔|✓|ok\b|PASS\b)|^\s*(?:export \w+|[A-Za-z_]\w*\s+=(?:\s|$))"
    r"|^\s*[$>+] |warning:|\b(?:[Nn]o|0) errors?\b")


def error_lines():
    said = [line for line in lines if not ONLY_FAILED.search(line)]
    compiled = sorted({line.strip() for line in said
                       if any(p.search(line) for p in COMPILE)})
    if compiled:
        return compiled[:50]
    # Xcode and SwiftPM print their real errors as `error:`; the rest is noise.
    if any(line.startswith(OWN_TOOLS) for line in lines):
        return []
    for line in said:
        if ERROR_WORD.search(line) and not NOT_AN_ERROR.search(line):
            return [line.strip()]
    return []


out = named_tests() if what == "tests" else error_lines()
if out:
    print("\n".join(dict.fromkeys(name[:500] for name in out)))
PY
}

failed_tests() { read_failures tests "$1"; }

error_lines() { read_failures errors "$1"; }
# --- end failure reader ---

# excluded <id>: an id already classed PRE-EXISTING or IN-FLIGHT never lands
# in `failing_ids`, so it cannot trip the same-failure stop.
excluded() {
    { [ -f "$PRE_EXISTING" ] && grep -qxF -- "$1" "$PRE_EXISTING"; } ||
    { [ -f "$IN_FLIGHT" ] && grep -qxF -- "$1" "$IN_FLIGHT"; }
}

# prune_stale_worktrees: forget git's registrations whose folders are gone
# (a baseline tree whose scratch folder was deleted without `git worktree
# remove`). Literal guard: git also prunes a PRESENT folder whose own `.git`
# marker file was deleted, so the whole prune is refused when any prunable
# entry's path is still a directory. Never removes a folder, never fails
# the caller; prints nothing on success, one line when it does not prune.
prune_stale_worktrees() {
    local list
    list="$(git -C "$REPO" worktree list --porcelain 2>/dev/null)" || return 0
    if ! printf '%s\n' "$list" | python3 -c '
import os, sys
path, prunable, bad = "", False, ""
entries = []
for line in sys.stdin.read().splitlines() + ["worktree "]:
    if line.startswith("worktree "):
        if path and prunable:
            entries.append(path)
        path, prunable = line[len("worktree "):], False
    elif line == "prunable" or line.startswith("prunable "):
        prunable = True
for p in entries:
    if os.path.isdir(p):
        print(p)
        sys.exit(1)
' > "$SCRATCH/.prune-blocked"; then
        echo "gate.sh: not pruning worktrees: git would forget $(cat "$SCRATCH/.prune-blocked"), a folder that is still there" >&2
        rm -f "$SCRATCH/.prune-blocked"
        return 0
    fi
    rm -f "$SCRATCH/.prune-blocked"
    git -C "$REPO" worktree prune >/dev/null 2>&1 \
        || echo "gate.sh: git worktree prune failed — not pruning worktrees" >&2
    return 0
}

# worktree_registered <path>: 0 when `git worktree list --porcelain` names
# that realpath (the folder need not exist).
worktree_registered() {
    git -C "$REPO" worktree list --porcelain 2>/dev/null | python3 -c '
import os, sys
want = os.path.realpath(sys.argv[1])
for line in sys.stdin.read().splitlines():
    if line.startswith("worktree ") and os.path.realpath(line[9:]) == want:
        sys.exit(0)
sys.exit(1)
' "$1"
}

# A card's own folder (.worktrees/<card>/) is a fresh checkout and git ignores
# host/.venv, so it has no test environment while every gate calls
# host/.venv/bin/pytest. Link the main checkout's environment in, but only
# where that is safe: never over anything that exists, never when the
# environment is an editable install of the main checkout's code (the tests
# would run main's code), and never unless git already ignores the link —
# a pattern with a trailing slash matches directories only and git judges a
# link as a file. Always returns 0; one line says what happened.
link_card_venv() {
    local gitdir common main hostreal
    gitdir=$(git -C "$REPO" rev-parse --absolute-git-dir 2>/dev/null) || return 0
    common=$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 0
    [ "$(realpath "$gitdir")" = "$(realpath "$common")" ] && return 0
    [ "$(basename "$common")" = ".git" ] || return 0
    main=$(realpath "$(dirname "$common")")
    [ "$(realpath "$(dirname "$REPO")")" = "$main/.worktrees" ] || return 0
    [ -d "$REPO/host" ] && [ ! -L "$REPO/host" ] || return 0
    hostreal=$(realpath "$REPO/host")
    [ "$hostreal" = "$(realpath "$REPO")/host" ] || return 0
    if [ -e "$REPO/host/.venv" ] || [ -L "$REPO/host/.venv" ]; then
        if [ -L "$REPO/host/.venv" ] && [ ! -e "$REPO/host/.venv" ]; then
            echo "gate.sh: not linking host/.venv: it is a link that leads nowhere — left alone" >&2
        fi
        return 0
    fi
    if [ ! -f "$main/host/.venv/bin/pytest" ] || [ ! -x "$main/host/.venv/bin/pytest" ]; then
        echo "gate.sh: not linking host/.venv: the main checkout has no host/.venv/bin/pytest to share" >&2
        return 0
    fi
    local editable
    editable=$(python3 -I - "$main" <<'PY'
import glob, json, os, sys
main = sys.argv[1]
names = {main, os.path.realpath(main)}
sp = os.path.join(main, "host", ".venv", "lib")
def read(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        return os.read(fd, 65536).decode("utf-8", "replace")
    finally:
        os.close(fd)
def names_main(text):
    return any(n in text for n in names)
cands = []
for site in glob.glob(os.path.join(sp, "python*", "site-packages")):
    cands += glob.glob(os.path.join(site, "*.pth"))
    cands += glob.glob(os.path.join(site, "__editable__*"))
    cands += glob.glob(os.path.join(site, "*.egg-link"))
    for du in glob.glob(os.path.join(site, "*.dist-info", "direct_url.json")):
        try:
            data = json.loads(read(du))
            if (data.get("dir_info") or {}).get("editable"):
                cands.append(du)
        except Exception:
            print(du)
            sys.exit(0)
for c in cands:
    try:
        text = read(c)
    except OSError:
        print(c)
        sys.exit(0)
    if c.endswith("direct_url.json") or names_main(text):
        if c.endswith("direct_url.json") and not names_main(text):
            continue
        print(c)
        sys.exit(0)
PY
    ) || editable="unreadable"
    if [ -n "$editable" ]; then
        echo "gate.sh: not linking host/.venv: $editable is an editable install or cannot be read, so the tests would run the main checkout's code. Set one up: cd host && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt" >&2
        return 0
    fi
    if ! git -C "$REPO" check-ignore -q host/.venv; then
        echo "gate.sh: not linking host/.venv: this folder's ignore rules would let a link be committed (a card branch older than the 'host/.venv' ignore line)" >&2
        return 0
    fi
    if ! python3 -I -c 'import os,sys; os.symlink(sys.argv[1], sys.argv[2])' "$main/host/.venv" "$REPO/host/.venv" 2>/dev/null; then
        return 0
    fi
    if [ -n "$(git -C "$REPO" status --porcelain --untracked-files=all -- host/.venv)" ]; then
        [ -L "$REPO/host/.venv" ] && rm "$REPO/host/.venv"
        echo "gate.sh: removed the host/.venv link it just made: git did not ignore it" >&2
        return 0
    fi
    echo "gate.sh: this card folder had no host/.venv — linked the main checkout's ($main/host/.venv); git ignores the link"
    return 0
}

# Line 1 of the snapshot's scope file: `card`, `shared`, or nothing.
run_scope() { head -n 1 "$SCRATCH/pre-ship-scope.txt" 2>/dev/null || true; }

# What a shared-folder run changed, noted beside its plan for a later start
# (inherited.py). Says nothing when there is nothing to note; never stops a gate.
inherited_record() {
    [ "$(run_scope)" = shared ] && [ -n "$(sed -n 2p "$SCRATCH/pre-ship-scope.txt")" ] || return 0
    python3 "$SCRIPT_DIR/inherited.py" record --repo "$REPO" --scratch "$SCRATCH" "$@" >/dev/null 2>&1 \
        || echo "gate.sh: could not write the run record: a restart would not know this run's files" >&2
    return 0
}

cmd_snapshot() {
    local plan="" shared=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --plan) plan="${2:?gate.sh snapshot --plan <plan path>}"; shift 2 ;;
            --shared) shared=--shared; shift ;;
            *) echo "gate.sh snapshot: unknown argument $1" >&2; exit 2 ;;
        esac
    done
    [ -z "$plan" ] || [[ "$plan" == /* ]] || plan="$PWD/$plan"
    prune_stale_worktrees
    link_card_venv
    # A second snapshot of one run changes nothing: retaken, this run's own
    # work would read as inherited. Another plan's is retaken.
    local taken
    taken="$(sed -n 2p "$SCRATCH/pre-ship-scope.txt" 2>/dev/null || true)"
    if [ -n "$taken" ] && { [ -z "$plan" ] || [ "$plan" = "$taken" ]; }; then
        echo "snapshot kept $SCRATCH/pre-ship.patch (taken for $taken)"
        return 0
    fi
    local report="" ok=""
    local -a keep_out=()
    rm -f "$SCRATCH/pre-ship-scope.txt" "$SCRATCH/pre-ship-inherited.txt" "$SCRATCH/.snapshot-exclude"
    if report="$(python3 "$SCRIPT_DIR/inherited.py" baseline --repo "$REPO" --scratch "$SCRATCH" --plan "$plan" $shared)"; then
        ok=1
        local spec
        while IFS= read -r -d '' spec; do keep_out+=("$spec"); done < "$SCRATCH/.snapshot-exclude"
    else
        rm -f "$SCRATCH/pre-ship-scope.txt" "$SCRATCH/pre-ship-inherited.txt"
        report=""
        echo "gate.sh: inherited.py is missing or failed: plain snapshot, so anything already here counts as older work" >&2
    fi
    rm -f "$SCRATCH/.snapshot-exclude"
    if [ -n "$ok" ] && [ "$(run_scope)" = card ]; then
        # Everything here is this card's: nothing to set aside.
        : > "$SCRATCH/pre-ship.patch"
        : > "$SCRATCH/pre-ship-staged.patch"
        : > "$SCRATCH/pre-ship-status.txt"
    else
        git -C "$REPO" diff -- . "${SNAPSHOT_EXCLUDES[@]}" ${keep_out[@]+"${keep_out[@]}"} > "$SCRATCH/pre-ship.patch"
        git -C "$REPO" diff --cached -- . "${SNAPSHOT_EXCLUDES[@]}" ${keep_out[@]+"${keep_out[@]}"} > "$SCRATCH/pre-ship-staged.patch"
        git -C "$REPO" status --porcelain --untracked-files=all -- . ${keep_out[@]+"${keep_out[@]}"} > "$SCRATCH/pre-ship-status.txt"
        git -C "$REPO" rev-parse HEAD > "$SCRATCH/pre-ship-head.txt"
    fi
    echo "snapshot $SCRATCH/pre-ship.patch"
    [ -z "$report" ] || printf '%s\n' "$report"
}

# Drop binary hunks a leftover hand-rolled patch may still carry, so one
# binary line cannot mark the whole baseline unbuildable.
strip_binary_patch() {
    python3 - "$1" "$2" <<'PY'
import re, sys
src, dst = sys.argv[1], sys.argv[2]
text = open(src, encoding="utf-8", errors="replace").read()
chunks = re.split(r"(?=^diff --git )", text, flags=re.M)
kept = []
for chunk in chunks:
    if not chunk.strip():
        continue
    if "Binary files " in chunk or "GIT binary patch" in chunk:
        continue
    kept.append(chunk)
open(dst, "w", encoding="utf-8").write("".join(kept))
PY
}

cmd_dispatch() {
    local n="${1:?dispatch ordinal}" reason="${2:?reason}"
    [[ "$n" =~ ^[0-9]+$ ]] || { echo "gate.sh dispatch: <n> is the dispatch's number (1, 2, …), not '$n'" >&2; exit 2; }
    inherited_record
    append_row dispatch null "" null "$n" "" "$reason"
    echo "dispatch $n ($reason) recorded in $LEDGER"
    # A repair round, said once for the card's journey rail: copy this line
    # into one dark_army_report_step call (references/implement.md).
    if [ "$reason" != initial ]; then
        echo "REPORT: dark_army_report_step step=repair round=$((n - 1)) cause=$reason"
    fi
}

# The pick (tools/touched_tests.py, beside the suite-lock tool). A picker that
# is missing, fails or says nothing usable is the whole suite.
pick_tests() {
    local picker out
    picker="$TOOLS_ROOT/tools/touched_tests.py"
    if [ -f "$picker" ] \
        && out="$(python3 "$picker" --root "$REPO" --scratch "$SCRATCH" "$@" 2>&1)" \
        && printf '%s\n' "$out" | grep -q '^argv: ' \
        && printf '%s\n' "$out" | head -n 1 | grep -qE '^(TOUCHED|GUARD): '; then
        printf '%s\n' "$out"
        return 0
    fi
    echo "TOUCHED: full — the picker is missing or failed ($picker)"
    [ -z "${out:-}" ] || printf '%s\n' "$out" | tail -n 3 | sed 's/^/why: /'
    echo "argv: $CANON_PYTEST_FULL"
}

# cpu_seconds <times-file>: the children's user + system seconds off the
# shell's own `times` (its second line). In the C locale: under one that writes
# `0,1` the ledger row could not be read back, and no attempt was ever recorded.
cpu_seconds() {
    LC_ALL=C awk 'NR == 2 { gsub(",", "."); n = 0
                   for (i = 1; i <= NF; i++) { split($i, p, /[ms]/); n += p[1] * 60 + p[2] }
                   printf "%.3f", n }' "$1"
}

# lock_wait <log>: seconds the suite-lock wrapper says it waited.
lock_wait() {
    sed -n 's/^suite lock: acquired .* after \([0-9][0-9]*\)m \([0-9][0-9]*\)s$/\1 \2/p' "$1" |
        awk '{ n += $1 * 60 + $2 } END { printf "%d", n }'
}

# stuck_logs <gate> <dispatch>: how many runs the test line has ended.
stuck_logs() {
    local f n=0
    for f in "$SCRATCH/gate-$1-d$2"-a*.stuck*.log; do
        [ -e "$f" ] && n=$(( n + 1 ))
    done
    echo "$n"
}

# targeted_command <iPhone, or ''> <name…>: the phone's canonical command with
# one -only-testing word a name, into TARGETED. Exit 2: nothing was built.
targeted_command() {
    local on="$1" lines line only=""
    local iphone='^iPhone[A-Za-z0-9 ().-]*$'
    local nothing="gate.sh run phone-targeted: nothing was built, not an attempt"
    shift
    lines="$(python3 "$TOOLS_ROOT/tools/phone_run_check.py" classes --ios "$REPO/ios" -- "$@")" \
        || { echo "$nothing" >&2; exit 2; }
    [ -n "$on" ] || on="$(simulator_pick)" || { echo "$nothing" >&2; exit 2; }
    [[ "$on" =~ $iphone ]] || { echo "gate.sh run phone-targeted: not an iPhone's name: $on" >&2; echo "$nothing" >&2; exit 2; }
    while IFS= read -r line; do only="$only '$line'"; done <<< "$lines"
    # A few classes run on the phone that is on: starting copies takes longer.
    TARGETED=(bash -c "cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone -destination \"platform=iOS Simulator,name=$on\" -skipPackagePluginValidation -derivedDataPath \"\$SCRATCH/build/phone\" -parallel-testing-enabled NO$only")
}

# targeted_panel <Class…>: the panel's build and just those test classes, into
# TARGETED. Exit 2: nothing was built.
targeted_panel() {
    local name word='^[A-Za-z_][A-Za-z0-9_]*$'
    [ $# -gt 0 ] || { echo "gate.sh run swift-targeted: name a test class; nothing was built, not an attempt" >&2; exit 2; }
    for name in "$@"; do
        if ! [[ "$name" =~ $word ]] || ! grep -rqE "class +$name\\b" "$REPO/panel/Tests" 2>/dev/null; then
            echo "gate.sh run swift-targeted: no test class $name under panel/Tests; nothing was built, not an attempt" >&2
            exit 2
        fi
    done
    TARGETED=(sh -c "swift build --build-tests && python3 ../tools/panel_tests.py --only $*")
}

# at_home <folder> <words…>: the words into HOMED with a leading `cd <folder> &&`
# of an `sh -c` script dropped: the gate already runs there. A `bash -c` of the
# panel's own command becomes the `sh -c` that `reuse` compares with.
at_home() {
    local folder="$1"
    shift
    HOMED=("$@")
    [ $# -eq 3 ] && [ "$2" = "-c" ] || return 0
    case "$1" in sh|bash) ;; *) return 0 ;; esac
    HOMED[2]="${3#"cd $folder && "}"
    [ "sh -c ${HOMED[2]}" != "$CANON_SWIFT" ] || HOMED[0]=sh
}

cmd_run() {
    [[ "${2:-}" =~ ^[0-9]+$ ]] || { echo "gate.sh run: <dispatch> is the dispatch's number (1, 2, …), not '${2:-}'; nothing ran, not an attempt" >&2; exit 2; }
    local gate="${1:?gate}" dispatch="${2:?dispatch}" budget=""
    shift 2
    if [ "${1:-}" = "--budget" ]; then budget="$2"; shift 2; fi
    local closing=""
    if [ "${1:-}" = "--closing" ]; then
        [ "$gate" = pytest-full ] || { echo "gate.sh run: --closing is for pytest-full only" >&2; exit 2; }
        closing=1
        shift
    fi
    # A whole suite runs once a stage: after the reviews, with --closing. A
    # failed picker sets the gate further down, so it still gets its run.
    if [ "$gate" = pytest-full ] && [ -z "$closing" ]; then
        echo "gate.sh run: the whole suite runs once, after the reviews (--closing); use \`gate.sh run pytest-touched <dispatch>\` now. Nothing ran, not an attempt." >&2
        exit 2
    fi
    local on=""
    if [ "$gate" = phone-targeted ] && [ "${1:-}" = "--on" ]; then
        on="${2:-}"
        shift 2
    fi
    [ "${1:-}" = "--" ] && shift
    if [ "$gate" = phone-targeted ]; then
        local -a TARGETED=()
        targeted_command "$on" "$@"
        set -- "${TARGETED[@]}"
    elif [ "$gate" = swift-targeted ]; then
        local -a TARGETED=()
        targeted_panel "$@"
        set -- "${TARGETED[@]}"
    fi
    case "$gate" in
        pytest-touched|pytest-guard)
            if [ $# -gt 0 ]; then
                echo "gate.sh run: $gate computes its own command; give none" >&2
                exit 2
            fi
            local answer
            if [ "$gate" = pytest-guard ]; then answer="$(pick_tests --guard)"; else answer="$(pick_tests)"; fi
            printf '%s\n' "$answer" | grep -v '^argv: '
            # The ledger never calls a full run a small one: its own name,
            # command, lock and budget.
            case "$answer" in
                "TOUCHED: full"*) gate=pytest-full; budget="" ;;
            esac
            local line
            line="$(printf '%s\n' "$answer" | sed -n 's/^argv: //p' | tail -n 1)"
            [ "$gate" != pytest-full ] || line="$CANON_PYTEST_FULL"
            local -a picked=()
            read -r -a picked <<< "$line"
            set -- "${picked[@]}"
            ;;
    esac
    [ $# -gt 0 ] || { echo "gate.sh run: no command after --" >&2; exit 2; }
    inherited_record
    # A destination `reuse phone` would refuse (an `id=`, say) is refused
    # before anything is built: no log, no ledger row, no attempt.
    local destination='-destination "platform=iOS Simulator,name=iPhone[A-Za-z0-9 ().-]*"'
    if [ "$gate" = phone ] && [[ "$*" == *-destination* ]] && ! grep -qE -- "$destination" <<< "$*"; then
        echo 'gate.sh run phone: the destination must be "platform=iOS Simulator,name=iPhone …" (name= only, never id=); nothing was built, not an attempt' >&2
        exit 2
    fi
    if [ -z "$budget" ]; then
        case "$gate" in pytest-full) budget=2 ;; *) budget=3 ;; esac
    fi
    local attempt spent over="" due="" confirm=""
    attempt="$(ledger_field "$gate" "$dispatch" attempts)"
    spent="$(ledger_field "$gate" "$dispatch" spent "$closing")"
    [ "$spent" -lt "$budget" ] || over=1
    due="$(ledger_field "$gate" "$dispatch" confirm "$closing" "$(delta_digest)" "$over")"
    if [ "$due" = ended ]; then
        echo "CONFIRMING RUN RED: $gate had its one confirming run in dispatch $dispatch — stop and report STATUS: partial"
        exit 3
    fi
    [ "$due" != offer ] || confirm=1
    if [ -n "$over" ] && [ -z "$confirm" ]; then
        echo "BUDGET SPENT: $gate has used its $budget counted attempt(s) in dispatch $dispatch — stop and report STATUS: partial"
        exit 3
    fi
    # Two runs of one gate ended by the test line stop the dispatch.
    if [ "$(stuck_logs "$gate" "$dispatch")" -ge 2 ]; then
        echo "STUCK TWICE: the test line ended $gate twice in dispatch $dispatch — stop and report STATUS: partial"
        exit 3
    fi
    [ -z "$confirm" ] || echo "CONFIRMING RUN: the tree changed since the red run — one run, then stop"
    local log="$SCRATCH/gate-$gate-d$dispatch-a$attempt.log"
    local venv_line=""
    echo "gate $gate · dispatch $dispatch · attempt $attempt · log $log"
    # Pytest, the interpreter and the bundle live in host/. A run from the repo
    # root 127s on `.venv/bin/…`, so those gates cd here when host/ exists.
    local -a HOMED=("$@")
    if [[ "$gate" == pytest* || "$gate" == compileall || "$gate" == bundle ]] && [ -d "$REPO/host" ]; then
        cd "$REPO/host" || exit 2
        at_home host "$@"
    fi
    # Its composed command says `cd ios`, from the checkout's root.
    if [ "$gate" = phone-targeted ]; then
        cd "$REPO" || exit 2
    fi
    if [[ "$gate" == swift* ]] && [ -d "$REPO/panel" ]; then
        cd "$REPO/panel" || exit 2
        at_home panel "$@"
    fi
    set -- "${HOMED[@]}"
    # Whole-suite gates take their turn on the machine-wide suite lock. The
    # wrapper is found from this script's own path, not $REPO (a throwaway repo
    # in the tests has no tools/), and skipped when it is not there or the
    # argv already goes through it.
    case "$gate" in
        pytest-full|pytest-fast|swift|swift-targeted|phone|phone-targeted)
            local suite_lock w named=""
            suite_lock="$TOOLS_ROOT/tools/suite_lock.py"
            for w in "$@"; do case "$w" in *suite_lock.py*) named=1 ;; esac; done
            if [ -z "$named" ] && [ -f "$suite_lock" ]; then
                set -- python3 "$suite_lock" --label "$gate" -- "$@"
            elif [ -z "$named" ] && [ -d "$TOOLS_ROOT/tools" ]; then
                echo "WARNING: $suite_lock is missing — this run goes without the suite lock"
            fi
            ;;
    esac
    # A closing run leaves out the tests of our own test tools that nothing in
    # this change wakes. No baseline (a deploy has none) or any doubt: all run.
    if [ -n "$closing" ] && [ -f "$TOOLS_ROOT/tools/touched_tests.py" ]; then
        DARK_ARMY_TOOLING_ASLEEP="$(python3 "$TOOLS_ROOT/tools/touched_tests.py" --root "$REPO" --scratch "$SCRATCH" --asleep 2>/dev/null || true)"
        export DARK_ARMY_TOOLING_ASLEEP
        [ -z "$DARK_ARMY_TOOLING_ASLEEP" ] || echo "left out, nothing they read changed: $DARK_ARMY_TOOLING_ASLEEP"
    fi
    # A borrowed venv: the words that begin `.venv/bin/` point at the main
    # checkout's folder. The log keeps the command as given (`reuse` compares
    # it with the canonical text). Words inside an `sh -c` string are not
    # rewritten.
    local logged_argv="$*"
    if [[ "$gate" == pytest* || "$gate" == compileall ]] && [ -n "$VENV_BORROWED" ] && [ ! -e .venv/bin/pytest ]; then
        local rewritten=() word
        for word in "$@"; do
            case "$word" in
                .venv/bin/*) rewritten+=("$VENV/bin/${word#.venv/bin/}") ;;
                *) rewritten+=("$word") ;;
            esac
        done
        set -- ${rewritten[@]+"${rewritten[@]}"}
        venv_line="venv: $VENV (borrowed from the main checkout $MAIN)"
        echo "$venv_line"
    fi
    # A command naming a simulator takes that device's lock once the run has
    # its turn: the `simulator` verb goes directly before the inner command,
    # after the suite lock's own `--`, never in front of the suite lock. The
    # logged argv stays without these words.
    local sim_device="" sim_wrapped=""
    sim_device="$(simulator_device "$@")"
    if [ -n "$sim_device" ]; then
        local -a words=("$@")
        local at=0 i=0
        while [ "$i" -lt "${#words[@]}" ]; do
            case "${words[$i]}" in
                *suite_lock.py)
                    at=$(( i + 1 ))
                    # Past its options, each of which takes a value.
                    while [ "$at" -lt "${#words[@]}" ]; do
                        case "${words[$at]}" in
                            --) at=$(( at + 1 )); break ;;
                            --*=*) at=$(( at + 1 )) ;;
                            --*) at=$(( at + 2 )) ;;
                            *) break ;;
                        esac
                    done
                    break ;;
                # A shell string that runs the suite lock itself cannot be
                # entered, and the simulator's lock never goes outside the line.
                *suite_lock.py*) at=-1; break ;;
            esac
            i=$(( i + 1 ))
        done
        if [ "$at" -ge 0 ]; then
            set -- ${words[@]+"${words[@]:0:$at}"} bash "$SIMULATOR_SELF" simulator -- "${words[@]:$at}"
            sim_wrapped=1
        fi
    fi
    # The small runs take no turn in the line but keep its stuck rule, so a
    # frozen one ends as exit 76. Added after `logged_argv`: `reuse` compares
    # the command without it.
    case "$gate" in
        pytest-touched|pytest-guard)
            if [ -f "$TOOLS_ROOT/tools/suite_lock.py" ]; then
                set -- python3 "$TOOLS_ROOT/tools/suite_lock.py" --watch-only --label "$gate" -- "$@"
            fi
            ;;
    esac
    # The reusable gates carry a fingerprint taken before and after the run,
    # and an exit line, so `reuse` can re-prove the log later (see `reuse`).
    local fp0="" fp1="" ios0="" ios_digest=""
    case "$gate" in pytest-full|pytest-touched|swift|phone) fp0="$(fingerprint "$gate")" ;; esac
    [ "$gate" != phone ] || ios0="$(fingerprint ios)"
    echo "argv: $logged_argv" > "$log"
    echo "cwd: $(pwd)" >> "$log"
    [ -n "$venv_line" ] && echo "$venv_line" >> "$log"
    [ -n "$fp0" ] && echo "head: $(git -C "$REPO" rev-parse HEAD 2>/dev/null)" >> "$log"
    [ -n "$fp0" ] && echo "fingerprint-start: $fp0" >> "$log"
    # `times` in this shell, never in a substitution: a subshell has no
    # children of its own yet.
    local started cpu0 cpu1
    times > "$SCRATCH/.times"
    cpu0="$(cpu_seconds "$SCRATCH/.times")"
    started="$(date +%s)"
    "$LOW_PRIORITY" "$@" 2>&1 | tee -a "$log"
    local code="${PIPESTATUS[0]}"
    # A run the helper ended on a looping phone: its 75 is no lock wait's.
    [ "$code" != 75 ] || ! grep -q '^simulator-looped: ' "$log" || code=70
    # The card's run allowance turned the run away: no row, not an attempt, and
    # nothing more to run in this dispatch.
    local allowance=""
    [ "$code" != 77 ] || allowance="$(grep -E -m1 '^(suite lock: )?(CARD RUNS USED|STUCK TWICE ON THIS CARD)' "$log")"
    if [ -n "$allowance" ]; then
        echo "$allowance"
        echo "nothing ran — not an attempt; stop and report STATUS: partial"
        exit 3
    fi
    # Turned away before the line: nothing was tested, so no row.
    if [ "$code" = 77 ] && grep -q '^suite lock: not queued: ' "$log"; then
        echo "NOT QUEUED: $(sed -n 's/^suite lock: not queued: \(.*\); nothing ran — not a test failure$/\1/p' "$log" | tail -n 1); not an attempt"
        exit 77
    fi
    local wall=$(( $(date +%s) - started ))
    # A red phone run waits for its reports to land before anything reads them.
    [ "$code" = 0 ] || [ -z "$sim_device" ] || sleep "${DARK_ARMY_CRASH_WAIT:-3}"
    started="$(simulator_since "$log" "$started")"
    crash_notes "$started"
    times > "$SCRATCH/.times"
    cpu1="$(cpu_seconds "$SCRATCH/.times")"
    rm -f "$SCRATCH/.times"
    wall=$(( wall - $(lock_wait "$log") ))
    [ "$wall" -ge 0 ] || wall=0
    local cpu
    cpu="$(LC_ALL=C awk -v a="$cpu0" -v b="$cpu1" 'BEGIN { d = b - a; printf "%.1f", (d > 0 ? d : 0) }')"
    echo "priority: ${SHIP_PRIORITY:-low}" >> "$log"
    if [ -n "$fp0" ]; then
        fp1="$(fingerprint "$gate")"
        echo "fingerprint-end: $fp1" >> "$log"
        echo "exit: $code" >> "$log"
    fi
    # Recorded only when ios/ held still for the whole run.
    if [ -n "$ios0" ] && [ "$ios0" = "$(fingerprint ios)" ]; then ios_digest="$ios0"; fi
    # Exit 76: the test line ended the run, so it proved nothing. Asked before
    # any failing id or error line is read, since a phone log always holds one.
    if [ "$code" = "76" ] && { [[ "$gate" == pytest* ]] || [[ "$gate" == swift* ]] || [[ "$gate" == phone* ]]; }; then
        local ended
        ended=$(( $(stuck_logs "$gate" "$dispatch") + 1 ))
        mv "$log" "${log%.log}.stuck$ended.log"
        if [ "$ended" -ge 2 ]; then
            echo "STUCK TWICE: the test line ended $gate twice in dispatch $dispatch; nothing was proved — stop and report STATUS: partial"
            exit 3
        fi
        echo "STUCK: the run was ended by the test line; nothing was proved — not an attempt; run it once more"
        exit 76
    fi
    if [ -n "$sim_wrapped" ] && simulator_timed_out "$log" "$code"; then
        local held
        held="$(sed -n 's/^simulator-lock: \([^/]*\) \/.*\.lock$/\1/p' "$log" | tail -n 1)"
        echo "LOCK TIMEOUT: another run held the ${held:-$sim_device} simulator; nothing ran — not an attempt; run it once more, never in a loop"
        exit 75
    fi
    # After exit 76 above: an ended run is never also a home screen crash.
    if simulator_spoiled "$started" "$code" "$sim_device" "$log" "$gate" "$dispatch"; then
        exit 75
    fi
    local ids="" id raw="" digest
    digest="$(delta_digest)"
    case "$gate" in
        pytest*)
            while IFS= read -r id; do
                [ -n "$id" ] || continue
                raw="${raw}${id}"$'\n'
                excluded "$id" && continue
                ids="${ids}${id}"$'\n'
            done < <(failing_ids "$log")
            ;;
        *)
            if [ "$code" != "0" ]; then
                while IFS= read -r id; do
                    [ -n "$id" ] || continue
                    raw="${raw}${id}"$'\n'
                    excluded "$id" && continue
                    ids="${ids}${id}"$'\n'
                done < <(failed_tests "$log")
                # Only excluded tests is not this case: no error line replaces them.
                [ -n "$raw" ] || ids="$(error_lines "$log")"
            fi
            ;;
    esac
    local count
    count="$(printf '%s' "$ids" | grep -c . || true)"
    # Command-not-found / pytest usage / no tests collected with no parsed
    # ids is an operator error, not a test failure: do not spend an attempt
    # and do not trip the same-failure stop.
    if [[ "$gate" == pytest* ]] && [ "$count" -eq 0 ] && { [ "$code" = "127" ] || [ "$code" = "4" ] || [ "$code" = "5" ]; }; then
        echo "OPERATOR: no failing ids parsed (exit $code) — cwd/argv, not a test failure; this run is not an attempt"
        exit "$code"
    fi
    if [ "$count" -eq 0 ] && [ "$code" = "75" ] && { [[ "$gate" == pytest* ]] || [[ "$gate" == swift* ]] || [[ "$gate" == phone* ]]; }; then
        if grep -q '^suite lock: STILL WAITING' "$log"; then
            echo "STILL WAITING: the test line never gave this run its turn; nothing is wrong with the change — not an attempt, never a failure; a build stops and reports STATUS: partial, a review answers VERDICT: WAIT"
        else
            echo "LOCK TIMEOUT: another suite held the machine's suite lock; nothing ran — not an attempt; start it again, it keeps its place"
        fi
        exit 75
    fi
    local previous
    previous="$(ledger_field "$gate" "$dispatch" last "$closing")"
    ROW_FINGERPRINT="$fp1" ROW_ALL_IDS="$raw" ROW_CPU_S="$cpu" ROW_WALL_S="$wall" ROW_CLOSING="$closing" ROW_CONFIRM="$confirm" ROW_IOS_DIGEST="$ios_digest" append_row "$gate" "$attempt" "$digest" "$code" "$dispatch" "$ids"
    echo "gate $gate · attempt $attempt · exit $code · $count failing id(s) counted · ledger $LEDGER"
    local all_pre=""
    if [[ "$gate" == pytest* ]] && [ "$code" = "1" ] && [ -n "$raw" ] && [ -f "$PRE_EXISTING" ]; then
        all_pre=1
        while IFS= read -r id; do
            [ -n "$id" ] || continue
            grep -qxF -- "$id" "$PRE_EXISTING" || all_pre=""
        done <<< "$raw"
        if [ -n "$all_pre" ]; then
            if [ "$(ledger_field "$gate" "$dispatch" spent "$closing")" -le "$spent" ]; then
                echo "PRE-EXISTING ONLY: every red id was red at the baseline too — this run is not counted (free run, at most $FREE_RUNS per gate per dispatch); list them under PRE-EXISTING: and carry on"
            else
                echo "PRE-EXISTING ONLY: every red id was red at the baseline too, but the $FREE_RUNS free runs are used — this run is counted"
            fi
        fi
    fi
    # A confirming run red only on PRE-EXISTING ids proved the fix.
    if [ -n "$confirm" ] && [ "$code" != "0" ] && [ -z "$all_pre" ]; then
        echo "CONFIRMING RUN RED: $gate is still red after the fix — stop and report STATUS: partial"
        exit 3
    fi
    # Empty id lists never count as "the same ids twice" (a 127 or a
    # missing file is not a test failure).
    if [ "$count" -gt 0 ] && [ "$(printf '%s' "$ids" | sort)" = "$(printf '%s\n' "$previous" | sort)" ]; then
        echo "SAME FAILURE TWICE: the same ids were red on attempt $((attempt - 1)) — stop and report STATUS: partial"
        exit 4
    fi
    exit "$code"
}

# cmd_reuse <gate>: may the last green full run of this gate stand in for a
# second one? Prints `REUSE <log>` (exit 0) or `RERUN <reason>` (exit 1) on its
# first line and writes nothing: no ledger row, nothing under $SCRATCH. The
# verifier calls it itself and re-proves the run; it never takes a report's word.
cmd_reuse() {
    local gate="${1:-}" helper=".claude/skills/buildidea/gate.sh"
    case "$gate" in
        pytest-full|pytest-touched|swift|phone) ;;
        *) echo "RERUN not a reusable gate"; return 1 ;;
    esac
    # The judge must be the reviewed copy: a helper that is untracked or
    # differs from HEAD cannot vouch for anything. A tree with no copy at all
    # (a throwaway repository) has nothing to compare.
    if [ -e "$REPO/$helper" ] || git -C "$REPO" ls-files --error-unmatch -- "$helper" > /dev/null 2>&1; then
        if ! git -C "$REPO" ls-files --error-unmatch -- "$helper" > /dev/null 2>&1 \
            || ! git -C "$REPO" diff --quiet HEAD -- "$helper" 2> /dev/null; then
            echo "RERUN the gate helper itself changed"
            return 1
        fi
    fi
    # The touched run's canonical command is the one the picker computes now.
    local canon="$CANON_PYTEST_FULL"
    if [ "$gate" = pytest-touched ]; then
        local answer
        answer="$(pick_tests)"
        case "$answer" in
            "TOUCHED: full"*) echo "RERUN the pick is now the whole suite: ask reuse pytest-full"; return 1 ;;
        esac
        canon="$(printf '%s\n' "$answer" | sed -n 's/^argv: //p' | tail -n 1)"
    fi
    local now
    now="$(fingerprint "$gate")"
    if [ "$gate" = phone ] && [ "$now" = unreadable ]; then
        echo "RERUN toolchain unreadable"
        return 1
    fi
    python3 - "$LEDGER" "$SCRATCH" "$REPO" "$gate" "$now" "$canon" "$CANON_SWIFT" "$CANON_PHONE" <<'PY'
import json, os, re, subprocess, sys
ledger, scratch, repo, gate, now, canon_pytest, canon_swift, canon_phone = sys.argv[1:9]

def rerun(reason):
    print("RERUN " + reason)
    sys.exit(1)

last = None
try:
    with open(ledger, encoding="utf-8") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("gate") == gate and row.get("attempt") is not None:
                last = row
except OSError:
    pass
if last is None:
    rerun("no run recorded")
if last.get("exit") != 0:
    rerun("last run was red")
log = os.path.join(scratch, "gate-%s-d%s-a%s.log" % (gate, last.get("dispatch"), last.get("attempt")))
try:
    with open(log, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
except OSError:
    rerun("log missing")

def first(prefix):
    for line in lines:
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return None

def final(prefix):
    for line in reversed(lines):
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return None

argv, cwd, head = first("argv: "), first("cwd: "), first("head: ")
start, end, code = first("fingerprint-start: "), final("fingerprint-end: "), final("exit: ")
if None in (argv, cwd, head, start, end, code) or not re.fullmatch(r"[0-9a-f]{40,64}", head):
    rerun("log incomplete")
if "unreadable" in (start, end):
    rerun("toolchain unreadable")
if code != "0" or str(last.get("exit")) != code:
    rerun("log and ledger disagree")
if last.get("fingerprint") not in (None, end):
    rerun("log and ledger disagree")
# The suite-lock and low-priority wrappers are not part of the command.
inner = argv
while True:
    stripped = re.sub(r"^python3 \S*suite_lock\.py(?: --label \S+)? -- ", "", inner)
    stripped = re.sub(r"^\S*low-priority\.sh ", "", stripped)
    if stripped == inner:
        break
    inner = stripped
pytest_gate = gate.startswith("pytest")
if gate == "phone":
    want_cwd = repo
    pattern = re.escape(canon_phone).replace(re.escape('name=iPhone"'), 'name=iPhone[A-Za-z0-9 ().-]*"')
    canonical = re.fullmatch(pattern, inner) is not None
else:
    want_cwd = os.path.join(repo, "host" if pytest_gate else "panel")
    canonical = inner == (canon_pytest if pytest_gate else canon_swift)
if not canonical or os.path.realpath(cwd) != os.path.realpath(want_cwd):
    rerun("not the canonical command")
if start != end:
    rerun("files moved during the run")
if now != end:
    rerun("files changed since the run")
# The fingerprint holds no HEAD: the run's commit must still be in this history.
if subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", head, "HEAD"],
                  capture_output=True).returncode != 0:
    rerun("the run's commit is not in HEAD's history")
passed = 0
if pytest_gate:
    summary = None
    for line in lines:
        m = re.match(r"^=*\s*(.*?) in [0-9.]+s", line)
        if m:
            summary = m.group(1)
    if summary is not None:
        m = re.search(r"(\d+) passed", summary)
        if m and int(m.group(1)) > 0 and not re.search(r"failed|error", summary):
            passed = int(m.group(1))
elif gate == "phone":
    # Every bundle's line, not the last: a red one beside a green one is red.
    # The totals nest (class, bundle, "All tests"), so only the line under
    # "All tests" is counted, its skips left out.
    # On several copies of the phone at once Xcode prints no totals, only
    # `Test case 'Class.name()' passed on 'Clone 1 of …'`: those are counted.
    ran, clean, top, cases = 0, True, False, set()
    for line in lines:
        m = re.match(r"Test case '(.+?)' (passed|failed|errored) on '", line)
        if m and m.group(2) == "passed":
            cases.add(m.group(1))
        elif m:
            clean = False
        if line.startswith("Test Suite '"):
            top = line.startswith("Test Suite 'All tests' passed")
        if re.search(r"Executed \d+ tests?\b", line):
            m = re.search(r"Executed (\d+) tests?, with (?:(\d+) tests? skipped and )?(\d+) failures?", line)
            if not m or int(m.group(3)):
                clean = False
            elif top:
                ran += int(m.group(1)) - int(m.group(2) or 0)
    if clean and any("** TEST SUCCEEDED **" in l for l in lines) \
            and not any("** TEST FAILED **" in l for l in lines):
        passed = ran or len(cases)
else:
    total = None
    for line in lines:
        m = re.search(r"Executed (\d+) tests?, with (?:(\d+) tests? skipped and )?(\d+) failures?", line)
        if m:
            total = (int(m.group(1)) - int(m.group(2) or 0), int(m.group(3)))
    if total and total[0] > 0 and total[1] == 0:
        passed = total[0]
if not passed:
    rerun("no passing summary")
print("REUSE " + log)
print("fingerprint: %s (recomputed now, matches the log)" % now)
print("exit: 0")
print("passed: %d" % passed)
PY
}

# baseline_prepare: the pre-ship tree as a second worktree beside this one —
# never a checkout or a reset of it. Prints nothing; returns 1 when the
# baseline cannot be rebuilt, which every id then reports as UNAVAILABLE.
baseline_prepare() {
    local base="$SCRATCH/baseline" head
    [ -f "$base/.unavailable" ] && return 1
    [ -d "$base/.git" ] || [ -f "$base/.git" ] && return 0
    head="$(cat "$SCRATCH/pre-ship-head.txt" 2>/dev/null || true)"
    [ -n "$head" ] || return 1
    prune_stale_worktrees
    git -C "$REPO" worktree add --detach "$base" "$head" >/dev/null 2>&1 || return 1
    local filtered="$SCRATCH/.apply-patch"
    for patch in "$SCRATCH/pre-ship-staged.patch" "$SCRATCH/pre-ship.patch"; do
        [ -s "$patch" ] || continue
        strip_binary_patch "$patch" "$filtered"
        [ -s "$filtered" ] || continue
        if ! git -C "$base" apply "$filtered" >/dev/null 2>&1; then
            touch "$base/.unavailable"
            return 1
        fi
    done
    # Untracked files the baseline held: copied from the tree as it stands,
    # the nearest thing to their bytes the run still has.
    if [ -f "$SCRATCH/pre-ship-status.txt" ]; then
        while IFS= read -r line; do
            case "$line" in "?? "*) ;; *) continue ;; esac
            local rel="${line#\?\? }"
            rel="${rel%/}"
            if [ -f "$REPO/$rel" ] && [ ! -e "$base/$rel" ]; then
                mkdir -p "$base/$(dirname "$rel")" && cp "$REPO/$rel" "$base/$rel"
            elif [ -d "$REPO/$rel" ] && [ ! -e "$base/$rel" ]; then
                mkdir -p "$base/$(dirname "$rel")" && cp -R "$REPO/$rel" "$base/$rel"
            fi
        done < "$SCRATCH/pre-ship-status.txt"
    fi
    return 0
}

# remove_scratch_tree <path>: take down a second tree this helper cut. Only a
# registered path is named to `remove --force` (own tree, patched dirty by
# design); a registration whose folder is gone is forgotten by the prune,
# which also tidies what other runs left. 0 when it was registered and no
# longer is.
remove_scratch_tree() {
    local was=1 gone=1
    worktree_registered "$1" && was=0
    if [ "$was" -eq 0 ] && [ -d "$1" ]; then
        git -C "$REPO" worktree remove --force "$1" >/dev/null 2>&1 && gone=0
    fi
    prune_stale_worktrees
    if [ "$was" -eq 0 ] && ! worktree_registered "$1"; then gone=0; fi
    return "$gone"
}

# cmd_baseline <id…>: one line per id — PRE-EXISTING (red at baseline too),
# YOURS (green there), UNAVAILABLE (never collected there). Only a test the
# baseline collected and ran can be called PRE-EXISTING; the rule fails
# toward fixing.
cmd_baseline() {
    if [ "${1:-}" = "--remove" ]; then
        # The phones a cut-off `simulator-own` of this checkout left.
        simulator_sweep
        if remove_scratch_tree "$SCRATCH/baseline"; then
            echo "baseline worktree removed"
        else
            echo "no baseline worktree to remove"
        fi
        if worktree_registered "$SCRATCH/clean-head" && remove_scratch_tree "$SCRATCH/clean-head"; then
            echo "clean-HEAD worktree removed"
        fi
        inherited_record --remove
        return 0
    fi
    [ $# -gt 0 ] || { echo "gate.sh baseline: no test ids" >&2; exit 2; }
    if ! baseline_prepare; then
        for id in "$@"; do echo "UNAVAILABLE $id (baseline could not be rebuilt: treat as yours)"; done
        return 0
    fi
    local n log
    n="$(ls "$SCRATCH"/baseline-*.log 2>/dev/null | wc -l | tr -d ' ')"
    log="$SCRATCH/baseline-$n.log"
    : > "$log"
    # One pytest run per id: a single id pytest cannot find aborts the whole
    # invocation ("ERROR: not found"), which would report every other id as
    # never collected.
    for id in "$@"; do
        echo "=== $id" >> "$log"
        (cd "$SCRATCH/baseline/host" && "$LOW_PRIORITY" "$PYTEST" -v -p no:cacheprovider "$id") >> "$log" 2>&1
        if grep -qF -- "$id PASSED" "$log"; then
            echo "YOURS $id (green at baseline)"
        elif grep -qF -- "$id FAILED" "$log" || grep -qF -- "$id ERROR" "$log"; then
            echo "PRE-EXISTING $id (red at baseline too — never fix it in this run)"
            grep -qxF -- "$id" "$PRE_EXISTING" 2>/dev/null || printf '%s\n' "$id" >> "$PRE_EXISTING"
        else
            echo "UNAVAILABLE $id (not collected at baseline: treat as yours)"
        fi
    done
    echo "baseline log $log"
}

# clean_head_prepare <commit>: that commit as committed, in a second tree with
# no patch and no untracked file, so no uncommitted work is in it. One folder
# serves HEAD and the clean baseline in turn, and HEAD can move between two
# calls, so a tree is reused only at that very commit. Returns 1 when there is
# none to use; a plain folder at the path is left be.
clean_head_prepare() {
    local tree="$SCRATCH/clean-head" head
    head="$(git -C "$REPO" rev-parse --verify --quiet "$1^{commit}" 2>/dev/null)" || return 1
    if [ -e "$tree/.git" ] && worktree_registered "$tree"; then
        [ "$(git -C "$tree" rev-parse HEAD 2>/dev/null)" != "$head" ] || return 0
        remove_scratch_tree "$tree" || return 1
    fi
    [ ! -e "$tree" ] || return 1
    prune_stale_worktrees
    git -C "$REPO" worktree add --detach "$tree" "$head" >/dev/null 2>&1
}

# clean_head_once <id> <log>: one run in that tree, judged on its own output
# (a second run must not find the first one's line in the log).
clean_head_once() {
    local out
    out="$(cd "$SCRATCH/clean-head/host" && "$LOW_PRIORITY" "$PYTEST" -v -p no:cacheprovider "$1" 2>&1)"
    printf '=== %s\n%s\n' "$1" "$out" >> "$2"
    if grep -qF -- "$1 PASSED" <<< "$out"; then echo GREEN
    elif grep -qF -- "$1 FAILED" <<< "$out" || grep -qF -- "$1 ERROR" <<< "$out"; then echo RED
    else echo UNAVAILABLE
    fi
}

# clean_head_replay <commit> <failures> <id…>: RED (failed that many times
# running), GREEN or UNAVAILABLE per id. It records nothing: cmd_classify owns
# the two lists.
clean_head_replay() {
    local commit="$1" failures="$2" id n log verdict
    shift 2
    if ! clean_head_prepare "$commit"; then
        for id in "$@"; do echo "UNAVAILABLE $id"; done
        return 0
    fi
    n="$(ls "$SCRATCH"/clean-head-*.log 2>/dev/null | wc -l | tr -d ' ')"
    log="$SCRATCH/clean-head-$n.log"
    echo "# at $commit" > "$log"
    for id in "$@"; do
        verdict="$(clean_head_once "$id" "$log")"
        if [ "$verdict" = "RED" ] && [ "$failures" -eq 2 ]; then
            [ "$(clean_head_once "$id" "$log")" = "RED" ] || verdict=GREEN
        fi
        echo "$verdict $id"
    done
}

# landed_commits: `<base7> <head7> <list>` and 0 when commits landed since the
# baseline and clean HEAD can speak for them; else one reason word and 1. In a
# card's own folder only the card commits, so such a commit is its own work.
landed_commits() {
    local base head branch changed path count list
    base="$(cat "$SCRATCH/pre-ship-head.txt" 2>/dev/null || true)"
    head="$(git -C "$REPO" rev-parse HEAD 2>/dev/null || true)"
    branch="$(git -C "$REPO" symbolic-ref --quiet --short HEAD 2>/dev/null || true)"
    if [ -z "$base" ] || [ "$base" = "$head" ] || [[ "$branch" == card/* ]]; then
        echo same
        return 1
    fi
    git -C "$REPO" merge-base --is-ancestor "$base" "$head" 2>/dev/null || { echo diverged; return 1; }
    [ -s "$SCRATCH/ship-delta-paths.txt" ] || { echo no-delta; return 1; }
    changed="$(git -C "$REPO" -c core.quotePath=false diff --name-only --no-renames "$base" "$head" 2>/dev/null)" \
        || { echo diverged; return 1; }
    # A delta line ending in / is a whole new folder: anything under it counts.
    path="$(printf '%s\n' "$changed" | awk '
        NR == FNR { if (/\/$/) dirs[$0]; else files[$0]; next }
        $0 in files { print; exit }
        { for (d in dirs) if (index($0, d) == 1) { print; exit } }
    ' "$SCRATCH/ship-delta-paths.txt" -)"
    [ -z "$path" ] || { echo "overlap:$path"; return 1; }
    count="$(git -C "$REPO" rev-list --count "$base..$head")"
    list="$(git -C "$REPO" rev-list --abbrev-commit --abbrev=7 --reverse "$base..$head" \
        | head -5 | paste -sd, - | sed 's/,/, /g')"
    [ "$count" -le 5 ] || list="$list +$((count - 5)) more"
    echo "${base:0:7} ${head:0:7} $list"
}

# candidate_paths <id>: the test file, the module it is named after, and —
# for source-grep tests — the trees those tests actually read, including
# ios/BobPhone/, docs/, and the agent trees .claude/agents/,
# .codex/agents/, .grok/agents/. A test that reads a repo tree outside
# host/ lists that tree here. A trailing slash matches every path under it.
# A trailing-slash or load-set (CLAUDE.md, AGENTS.md) candidate owns only
# after a baseline replay; the test file, module and named files own at once.
candidate_paths() {
    local file="${1%%::*}" name
    name="$(basename "$file" .py)"
    name="${name#test_}"
    echo "host/$file"
    echo "host/dark_army_daemon/$name.py"
    echo "host/dark_army_menubar/$name.py"
    case "$file" in
        tests/test_phone_*|tests/test_agent_chatter.py|tests/test_detail_tabs.py|tests/test_card_title_in_agent_detail.py)
            echo "ios/BobPhone/"
            ;;
    esac
    case "$file" in
        tests/test_agent_chatter.py|tests/test_detail_tabs.py)
            echo "panel/Sources/BobPanel/"
            ;;
    esac
    case "$file" in
        tests/test_ship_context.py|tests/test_ship_efficiency.py)
            echo "docs/"
            echo "CLAUDE.md"
            echo "AGENTS.md"
            ;;
    esac
    case "$file" in
        tests/test_agent_briefs.py|tests/test_card_preparer_brief.py|tests/test_ship_context.py|tests/test_crew.py|tests/test_objective_carried.py|tests/test_review_skill.py|tests/test_ship_follow_up_filing.py|tests/test_board_workflow.py|tests/test_ship_gate.py|tests/test_ship_gate_briefs.py)
            echo ".claude/agents/"
            ;;
    esac
    case "$file" in
        tests/test_agent_briefs.py|tests/test_agent_models_own_checkout.py|tests/test_card_preparer_brief.py|tests/test_ship_context.py)
            echo ".codex/agents/"
            ;;
    esac
    case "$file" in
        tests/test_agent_briefs.py|tests/test_card_preparer_brief.py)
            echo ".grok/agents/"
            ;;
    esac
    case "$file" in
        tests/test_ship_follow_up_filing.py|tests/test_ship_gate.py|tests/test_ship_gate_briefs.py)
            echo ".claude/skills/buildidea/"
            ;;
    esac
    case "$file" in
        tests/test_agent_models_own_checkout.py)
            echo "host/dark_army_daemon/agent_models.py"
            ;;
    esac
    case "$file" in
        tests/test_no_change"lo"g.py)
            echo ".claude/"
            echo ".agents/"
            echo ".codex/"
            echo ".grok/agents/"
            echo "tools/"
            echo "host/dark_army_menubar/agent_pack/"
            echo "docs/"
            ;;
    esac
}

# in_list <needle> <haystack-lines>: exact file, or prefix when needle ends /.
in_list() {
    python3 - "$1" "$2" <<'PY'
import sys
needle, blob = sys.argv[1], sys.argv[2]
lines = [ln for ln in blob.splitlines() if ln]
if needle.endswith("/"):
    sys.exit(0 if any(
        ln.startswith(needle) or ln.rstrip("/") == needle.rstrip("/")
        for ln in lines) else 1)
sys.exit(0 if needle in lines else 1)
PY
}

# first_flight: a candidate dirty now, clean at baseline, absent from delta.
# Candidates arrive on stdin; the Python program is a -c string so stdin
# stays the pipe (a heredoc would swallow it).
first_flight() {
    local now="$1" then="$2" delta="$3" cands
    cands="$(cat)"
    python3 -c '
import sys
now = set(ln for ln in sys.argv[1].splitlines() if ln)
then = set(ln for ln in sys.argv[2].splitlines() if ln)
delta = set(ln for ln in sys.argv[3].splitlines() if ln)
cands = [ln for ln in sys.argv[4].splitlines() if ln]
for cand in cands:
    if cand.endswith("/"):
        prefix = cand
        hits = [p for p in now
                if (p.startswith(prefix) or p.rstrip("/") == prefix.rstrip("/"))
                and p not in then
                and p not in delta
                and not any(d.endswith("/") and p.startswith(d) for d in delta)]
        if hits:
            print(sorted(hits)[0])
            sys.exit(0)
    elif cand in now and cand not in then and cand not in delta:
        print(cand)
        sys.exit(0)
sys.exit(1)
' "$now" "$then" "$delta" "$cands"
}

# cmd_classify <id…>: ownership is split in two. An *exact* owner — the
# test's own file, the module it is named after, or one named file such as
# agent_models.py — is YOURS at once, no replay: the delta edited the very
# thing the test is about. A *broad* owner — a trailing-slash tree the test
# greps (ios/BobPhone/, docs/, the agent trees .claude/agents/,
# .codex/agents/, .grok/agents/) or the inventory load set CLAUDE.md /
# AGENTS.md — only suggests ownership: on 6 Dec 2026 a docs/ delta made an
# inventory failure that was red before the card began YOURS. So a broad-
# owned id is replayed at baseline in the one cmd_baseline call: red there
# is PRE-EXISTING, green there is YOURS, and an unbuildable or uncollected
# baseline is YOURS too (the rule fails toward fixing). The note goes after
# the closing parenthesis. Before any of that, a candidate dirty now, clean
# at baseline and absent from the delta is IN-FLIGHT (another run's work),
# and an id with no owner at all is replayed and then checked the same way.
# A file dirty at baseline and changed again stays YOURS.
#
# A commit landing mid-run leaves the tree clean, so that rule cannot see it:
# on 13 Dec 2026 `683edf0` landed on main during a run and its red pins came
# back `YOURS (green at baseline)`. So an id green at baseline is held back,
# and when HEAD has moved it is replayed at clean HEAD: red there is IN-FLIGHT
# with the commits named. Never on a `card/` branch, without a delta list, off
# the baseline's history, or when those commits touch a delta path (clean HEAD
# might hold the run's own work): each of those, and a replay that cannot run,
# leaves the id YOURS. Two failures are wanted, so a test that fails by chance
# stays the run's. "Green at baseline" includes the patches and untracked
# files, which clean HEAD lacks, so an id red there must also pass, first
# time, at the baseline commit with neither: else it needed uncommitted work,
# and red at clean HEAD says nothing about the landed commit.
cmd_classify() {
    [ $# -gt 0 ] || { echo "gate.sh classify: no test ids" >&2; exit 2; }
    local paths_file="$SCRATCH/ship-delta-paths.txt"
    local status_now status_then delta_blob
    status_now="$(git -C "$REPO" status --porcelain --untracked-files=all 2>/dev/null | awk '{print $2}')"
    status_then="$(awk '{print $2}' "$SCRATCH/pre-ship-status.txt" 2>/dev/null || true)"
    # A card's own folder holds nobody else's work, so nothing is IN-FLIGHT.
    [ "$(run_scope)" != card ] || status_now=""
    delta_blob=""
    [ -f "$paths_file" ] && delta_blob="$(cat "$paths_file")"
    local -a pending=() replay=() replay_owned=() held_ids=() held_lines=()
    local id cand owned broad flight
    for id in "$@"; do
        owned=""
        broad=""
        while IFS= read -r cand; do
            [ -n "$cand" ] || continue
            if [[ "$cand" == */ || "$cand" == "CLAUDE.md" || "$cand" == "AGENTS.md" ]]; then
                if [ -z "$broad" ] && in_list "$cand" "$delta_blob"; then broad="$cand"; fi
            elif in_list "$cand" "$delta_blob"; then
                owned="$cand"
                break
            fi
        done < <(candidate_paths "$id")
        if [ -n "$owned" ]; then
            # The test file is the first candidate, so owning it can mask a
            # later dirty tree candidate: check for foreign candidates first.
            if [[ "$owned" == "host/${id%%::*}" ]]; then
                flight="$(candidate_paths "$id" | first_flight "$status_now" "$status_then" "$delta_blob" || true)"
                if [ -n "$flight" ]; then
                    echo "IN-FLIGHT $id ($flight changed by another run since this one's baseline — report it, never fix or count it)"
                    grep -qxF -- "$id" "$IN_FLIGHT" 2>/dev/null || printf '%s\n' "$id" >> "$IN_FLIGHT"
                    continue
                fi
            fi
            echo "YOURS $id (the delta touches $owned)"
        elif [ -n "$broad" ]; then
            flight="$(candidate_paths "$id" | first_flight "$status_now" "$status_then" "$delta_blob" || true)"
            if [ -n "$flight" ]; then
                echo "IN-FLIGHT $id ($flight changed by another run since this one's baseline — report it, never fix or count it)"
                grep -qxF -- "$id" "$IN_FLIGHT" 2>/dev/null || printf '%s\n' "$id" >> "$IN_FLIGHT"
                continue
            fi
            replay+=("$id")
            replay_owned+=("$broad")
        else
            pending+=("$id")
        fi
    done
    [ $((${#pending[@]} + ${#replay[@]})) -gt 0 ] || return 0
    local -a all=()
    [ ${#pending[@]} -eq 0 ] || all+=("${pending[@]}")
    [ ${#replay[@]} -eq 0 ] || all+=("${replay[@]}")
    local verdicts line i
    verdicts="$(cmd_baseline "${all[@]}")"
    if [ ${#replay[@]} -gt 0 ]; then
        for i in "${!replay[@]}"; do
            id="${replay[$i]}"
            line="$(printf '%s\n' "$verdicts" | grep -F -- " $id " | head -1)"
            case "$line" in
                "PRE-EXISTING "*) echo "$line" ;;
                "YOURS "*)
                    held_ids+=("$id")
                    held_lines+=("YOURS $id (the delta touches ${replay_owned[$i]}) — green at baseline")
                    ;;
                *) echo "YOURS $id (the delta touches ${replay_owned[$i]}) — not replayed at baseline: treat as yours" ;;
            esac
        done
    fi
    if [ ${#pending[@]} -gt 0 ]; then
        for id in "${pending[@]}"; do
            line="$(printf '%s\n' "$verdicts" | grep -F -- " $id " | head -1)"
            case "$line" in
                "PRE-EXISTING "*) echo "$line"; continue ;;
            esac
            flight="$(candidate_paths "$id" | first_flight "$status_now" "$status_then" "$delta_blob" || true)"
            if [ -n "$flight" ]; then
                echo "IN-FLIGHT $id ($flight changed by another run since this one's baseline — report it, never fix or count it)"
                grep -qxF -- "$id" "$IN_FLIGHT" 2>/dev/null || printf '%s\n' "$id" >> "$IN_FLIGHT"
                continue
            fi
            line="YOURS $id ${line#*"$id" }"
            case "$line" in
                *"(green at baseline)") held_ids+=("$id"); held_lines+=("$line") ;;
                *) echo "$line" ;;
            esac
        done
    fi
    # Settle the green-at-baseline ids, held back until here.
    [ ${#held_ids[@]} -gt 0 ] || return 0
    local landed base7 head7 list why=""
    if ! landed="$(landed_commits)"; then
        case "$landed" in
            diverged) why="HEAD moved off this run's baseline" ;;
            no-delta) why="no delta list yet" ;;
            overlap:*) why="a commit since this run's baseline touches ${landed#overlap:} in its delta" ;;
        esac
        [ -z "$why" ] || why=" — $why: not replayed at clean HEAD, treat as yours"
        for line in "${held_lines[@]}"; do echo "$line$why"; done
        return 0
    fi
    read -r base7 head7 list <<< "$landed"
    # The very commit landed_commits checked: HEAD may have moved on since.
    verdicts="$(clean_head_replay "$head7" 2 "${held_ids[@]}")"
    local -a red=()
    for id in "${held_ids[@]}"; do
        grep -qxF -- "RED $id" <<< "$verdicts" && red+=("$id")
    done
    local clean=""
    [ ${#red[@]} -eq 0 ] \
        || clean="$(clean_head_replay "$(cat "$SCRATCH/pre-ship-head.txt")" 1 "${red[@]}")"
    for i in "${!held_ids[@]}"; do
        id="${held_ids[$i]}"
        line="${held_lines[$i]}"
        if grep -qxF -- "RED $id" <<< "$verdicts"; then
            if grep -qxF -- "RED $id" <<< "$clean"; then
                echo "$line — red at clean HEAD $head7, but red at a clean baseline $base7 too: treat as yours"
                continue
            elif ! grep -qxF -- "GREEN $id" <<< "$clean"; then
                echo "$line — red at clean HEAD $head7, but the clean baseline $base7 could not be replayed: treat as yours"
                continue
            fi
            echo "IN-FLIGHT $id (red at clean HEAD $head7: landed after this run's baseline $base7 in $list — report it, never fix or count it)"
            grep -qxF -- "$id" "$IN_FLIGHT" 2>/dev/null || printf '%s\n' "$id" >> "$IN_FLIGHT"
        elif grep -qxF -- "GREEN $id" <<< "$verdicts"; then
            echo "$line — green at clean HEAD $head7 too"
        else
            echo "$line — clean HEAD $head7 could not be replayed: treat as yours"
        fi
    done
}

# product_lines <patch>: the changed lines outside test folders, docs/ and
# .md files, told by the `diff --git` header above them. A line under no
# header counts.
product_lines() {
    LC_ALL=C awk '
        /^diff --git / {
            path = $0
            sub(/^.* "?b\//, "", path)
            sub(/"$/, "", path)
            skip = (path ~ /(^|\/)(tests|Tests|BobPhoneTests)\// || path ~ /^docs\// || path ~ /\.md$/)
            headed = 1
            body = 0
            next
        }
        /^@@/ { body = 1; next }
        headed && !body { next }
        !skip && /^[+-]/ && (body || !/^(\+\+\+|---) /) { print }
    ' "$1"
}

cmd_lane() {
    local paths="$SCRATCH/ship-delta-paths.txt" patch="$SCRATCH/ship-delta.patch"
    if [ ! -f "$paths" ] || [ ! -f "$patch" ]; then
        echo "LANE: full (no delta identity under $SCRATCH — refresh it first)"
        return 0
    fi
    # Bytes, not characters: a patch holding a byte that is not UTF-8 must be
    # read whole, and one that cannot be read is the full lane.
    local LC_ALL=C
    export LC_ALL
    local lines product count integration words security content refused
    if ! product="$(product_lines "$patch")"; then
        echo "LANE: full (the delta patch cannot be read)"
        return 0
    fi
    lines="$(grep -cE '^[+-][^+-]' "$patch" || true)"
    count="$(printf '%s' "$product" | grep -c '' || true)"
    integration="$(grep -E "$INTEGRATION_PATHS" "$paths" | tr '\n' ' ')"
    words="$(printf '%s\n' "$product" | sed 's/^[+-]//' | grep -oE "$INTEGRATION_CONTENT" | sed 's/^[^A-Za-z0-9_@.]*//' | sort -u | tr '\n' ' ')"
    security="$(grep -E "$SECURITY_PATHS" "$paths" | tr '\n' ' ')"
    content="$(grep -aoE "$SECURITY_CONTENT" "$patch" | sort -u | tr '\n' ' ')"
    refused="$integration$words$security$content$(grep -E "$FULL_LANE_PATHS" "$paths" | tr '\n' ' ' || true)"
    local lane="full" door="none"
    if [ -z "$refused" ]; then
        if [ "$lines" -le "$FAST_LINES" ]; then
            door="small"
        elif [ "$count" -le "$LOOKS_LINES" ] \
            && grep -qE "$DRAWING_PATHS" "$paths" \
            && ! grep -vE "$BESIDE_PATHS" "$paths" | grep . | grep -E -v "$DRAWING_PATHS" | grep -q . \
            && ! printf '%s\n' "$product" | grep -qE "$SENDING_CALLS"; then
            door="looks"
        fi
    fi
    [ "$door" = none ] || lane="fast"
    echo "LANE: $lane"
    echo "lines: $lines (fast at or under $FAST_LINES)"
    echo "door: $door (product lines: $count)"
    echo "integration: ${integration:-$([ -n "$words" ] || echo no)}${words:+content: $words}"
    echo "security: ${security:-no}${content:+ content: $content}"
}

# phone_deferred: prints the dispatch of the newest phone run when it was
# green on the ios/ in the tree now. An unreadable ledger or digest fails, and
# the phone is built.
phone_deferred() {
    local digest
    digest="$(fingerprint ios)" || return 1
    [ -n "$digest" ] || return 1
    python3 - "$LEDGER" "$digest" 2>/dev/null <<'PY'
import json, sys
last = None
with open(sys.argv[1], encoding="utf-8") as fh:
    for line in fh:
        if line.strip():
            row = json.loads(line)
            if row.get("gate") == "phone" and row.get("attempt") is not None:
                last = row
if not last or last.get("exit") != 0 or last.get("ios_digest") != sys.argv[2]:
    sys.exit(1)
print(int(last["dispatch"]))
PY
}

# phone_newest: `ran` when this run's newest `phone` or `phone-targeted` row is green, or red only
# on ids now on pre-existing.txt or in-flight.txt; else `red`, or `not run` when
# there is no row (an unreadable ledger included).
phone_newest() {
    python3 - "$LEDGER" "$PRE_EXISTING" "$IN_FLIGHT" <<'PY'
import json, sys
last = None
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("gate") in ("phone", "phone-targeted") and row.get("attempt") is not None:
                last = row
except (OSError, ValueError):
    last = None
excluded = set()
for path in sys.argv[2:]:
    try:
        with open(path, encoding="utf-8") as fh:
            excluded.update(line.rstrip("\n") for line in fh if line.strip())
    except (OSError, ValueError):
        pass
if last is None:
    print("not run")
    sys.exit(0)
ids = last.get("all_failing_ids")
only_excluded = isinstance(ids, list) and bool(ids) and all(i in excluded for i in ids)
print("ran" if last.get("exit") == 0 or only_excluded else "red")
PY
}

# cmd_phone: PHONE: run (exit 0) when the delta has an ios/ path, else
# PHONE: skip (exit 1) — use it as `gate.sh phone && gate.sh run phone …`, never
# inside `gate.sh run`, so a skip is not ledgered as a failure. The delta is
# $SCRATCH/ship-delta-paths.txt when present; before the orchestrator writes
# it, the status lines that differ from the Phase 0 snapshot; with no snapshot
# at all, the whole tree status (fail toward running, as CI does). Known
# limit: an ios/ file already dirty before the run whose status line is
# unchanged reads as the person's and answers skip in the fallback; CI's phone
# job and the always-on swiftc parse floor still cover it.
cmd_phone() {
    local final="" ran=""
    case "${1:-}" in
        "") ;;
        --final) final=1 ;;
        --ran) ran=1 ;;
        *) echo "gate.sh phone: unknown argument $1" >&2; exit 2 ;;
    esac
    local paths="$SCRATCH/ship-delta-paths.txt" snap="$SCRATCH/pre-ship-status.txt" lines matched
    if [ -f "$paths" ]; then
        lines="$(cat "$paths")"
    elif [ "$(run_scope)" = card ]; then
        lines="$(git -C "$REPO" diff --name-only --no-renames "$(cat "$SCRATCH/pre-ship-head.txt")"
                 git -C "$REPO" ls-files --others --exclude-standard)"
    else
        lines="$(git -C "$REPO" status --porcelain --untracked-files=all)"
        if [ -f "$snap" ]; then
            lines="$(printf '%s\n' "$lines" | grep -vxFf "$snap" || true)"
        fi
        lines="$(printf '%s\n' "$lines" | sed -e 's/^...//' -e 's/^.* -> //')"
    fi
    matched="$(printf '%s\n' "$lines" | grep -E "$PHONE_PATHS" | tr '\n' ' ' | sed 's/ $//' || true)"
    if [ -n "$ran" ]; then
        if [ -z "$matched" ]; then
            echo "PHONE: skip — no ios/ path in this delta"
            return 0
        fi
        local newest
        newest="$(phone_newest)"
        echo "PHONE: ${newest:-not run}"
        [ "$newest" = ran ]
        return
    fi
    if [ -n "$matched" ]; then
        local since
        if [ -z "$final" ] && since="$(phone_deferred)"; then
            echo "PHONE: later — ios/ is unchanged since the green run of dispatch $since; the final run settles it"
            return 1
        fi
        echo "PHONE: run"
        echo "phone: $matched"
        return 0
    fi
    echo "PHONE: skip — no ios/ path in this delta; CI's phone job runs it when one is pushed"
    return 1
}

# venv: print the venv the gates use. Writes nothing.
# The answer on stdout is the path alone, because callers paste it into a
# command; every note goes to stderr.
cmd_venv() {
    if [ -z "$VENV" ]; then
        echo "gate.sh venv: no venv — checked $REPO/host/.venv and $MAIN/host/.venv (no bin/pytest); set it up with the line in CONTRIBUTING.md" >&2
        exit 2
    fi
    echo "$VENV"
    [ -n "$VENV_BORROWED" ] || return 0
    if [ -L "$REPO/host/.venv" ]; then
        echo "borrowed: this worktree's host/.venv is a link to the main checkout's ($MAIN). Tests import this worktree's host/ code. Never pip install through it." >&2
    else
        echo "borrowed: this worktree has no host/.venv; using the main checkout's ($MAIN). Tests import this worktree's host/ code. Never pip install through it." >&2
    fi
    local f
    for f in "$REPO"/host/requirements*.txt "$MAIN"/host/requirements*.txt; do
        [ -e "$f" ] || continue
        if ! cmp -s "$REPO/host/$(basename "$f")" "$MAIN/host/$(basename "$f")"; then
            echo "warning: host/requirements*.txt differ from the main checkout's — a new dependency is not in the borrowed venv; report it, never install it." >&2
            break
        fi
    done
}

case "${1:-}" in
    snapshot) shift; cmd_snapshot "$@" ;;
    dispatch) shift; cmd_dispatch "$@" ;;
    run) shift; cmd_run "$@" ;;
    touched) pick_tests ;;
    baseline) shift; cmd_baseline "$@" ;;
    classify) shift; cmd_classify "$@" ;;
    lane) cmd_lane ;;
    digest) delta_digest ;;
    fingerprint) shift; fingerprint "${1:-}" ;;
    reuse) shift; cmd_reuse "$@" ;;
    phone) shift; cmd_phone "$@" ;;
    venv) cmd_venv ;;
    *) sed -n '2,/^set -u$/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//'; exit 2 ;;
esac
