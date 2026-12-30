#!/bin/bash
# gate.sh — the buildidea run's gate helper: the attempt ledger, the delta, the
# baseline replay, the failure classes and the lane, one command each instead
# of a hand-typed shell recipe per gate. Generic: it knows no test runner and
# no project layout; the Identity table's commands are passed to it.
#
# It needs `SCRATCH` (the run's scratch directory, holding Phase 0's
# `pre-ship*.patch|txt` files), `git` and `python3`. Optional:
#   SHIP_BASELINE_CMD  the test row's command narrowed to one test, with `{id}`
#                      where the id goes, run inside the baseline worktree —
#                      unset, every baseline replay is UNAVAILABLE (= yours)
#   SHIP_FAST_LINES    the short review's line ceiling (150)
#   SHIP_FAIL_REGEX    one extra regex whose first group is a failing test id
#                      (with no group, the whole line)
#                      (a red row names failed tests, else compile errors or one
#                      error line, else nothing: the shared failure reader below)
#   SHIP_SOURCE_TREES  `<test-file regex>=<tree/>;…` — trees a test greps
#                      beyond its own file (a phone source-grep test reading
#                      `ios/App/`), so a sibling dirty there is IN-FLIGHT
#
#   gate.sh snapshot                       Phase 0 text-only baseline (no binaries)
#   gate.sh dispatch <n> <reason>          the orchestrator's row at every spawn
#   gate.sh run <gate> <dispatch> -- <cmd…> run a gate, log it, count it, stop it
#   gate.sh delta                          the run's own changes, minus the baseline
#   gate.sh baseline <id…> | --remove      replay failing ids at the pre-ship tree
#   gate.sh classify <id…>                 YOURS / PRE-EXISTING / IN-FLIGHT per id
#   gate.sh lane [<path regex>…]           fast or full, from the delta alone
#   gate.sh digest                         the delta digest the ledger rows carry
#   gate.sh simulator -- <cmd…>            run once the simulator the command names is free; needs no SCRATCH (`run` does this itself)
#   gate.sh simulator-boot <device> -- <cmd…>   start that phone if off, wait for it, run; needs no SCRATCH
#   gate.sh simulator-pick [--not <name>] [--booted]   the iPhone to test on (exit 2: none); needs no SCRATCH
#   gate.sh simulator-own [--like <iPhone>] -- <cmd…>   run on a phone made for it, removed after; needs no SCRATCH
#   gate.sh gitnexus <cmd> [args…]         the GitNexus CLI, needs no SCRATCH; in a card worktree, main's runner and index (reads only)
#   gate.sh chrome [<path>…]               files starting Chrome without the keychain flags, or a browser in a box (exit 1), needs no SCRATCH
#
# Exit codes of `run`: the gate's own, or 3 when the attempt budget is spent
# and the gate did not run, or 4 when the same ids failed twice running —
# both mean stop and report `STATUS: partial`, never a fourth try; a failed run
# red only on PRE-EXISTING ids is not counted (two per gate per dispatch).
# Exit 5: `chrome` found a launch without the flags, or a browser put in a box
# unasked; nothing ran, no row and no attempt spent. Fix the line it names and
# run again.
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

# chrome [<path>…]: refuse a project file that would start a Chrome without the
# stand-in password store, which puts a "Keychain not found" message on the
# person's screen. Exit 1 with a `CHROME KEYCHAIN:` line per finding; it fails
# open (exit 0) outside git and on any git or read error. Needs no SCRATCH.
# A second finding, `CHROME BOX:`, is a browser put inside a `sandbox-exec` box
# by a file that does not ask first: it crashes and opens a crash window.
# boxed-browser: this check names both only to look for them.
chrome_route() {
    # -I: a project file named like a stdlib module must never be imported.
    python3 -I - "$@" <<'PY'
import os, re, subprocess, sys

SUFFIXES = (".mjs", ".cjs", ".js", ".jsx", ".ts", ".tsx", ".py", ".sh", ".rb", ".json")
FLAGS = ("--use-mock-keychain", "--password-store=basic")
# A comment opener, then the marker with a reason, on one line. Two searches:
# one regex would rescan the rest of the line from every opener (quadratic).
OPENER = re.compile(r"#|//|/\*|^\s*\*")
REASON = re.compile(r"real-keychain:[ \t]*(?!\*/)\S")
BOX_REASON = re.compile(r"boxed-browser:[ \t]*(?!\*/)\S")
DRIVER_DEFAULTS_OFF = re.compile(r"ignoreDefaultArgs['\"]?\s*:\s*true")
BROWSER = re.compile(r"chrome|chromium|microsoft edge|msedge|brave", re.I)
SWITCH = re.compile(r"""(?<=["'` \t=(\[])--(?:headless|remote-debugging-port|remote-debugging-pipe|user-data-dir)""")
BOX = re.compile(r"sandbox-exec|sandbox_init")
PROGRAM = re.compile(r"(?:Chrom|Edge|Brave)[^/\n]{0,80}\.app/Contents/MacOS/|chrome-headless-shell")


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout


def marked(text, word="real-keychain:", reason=REASON):
    if word not in text:
        return False
    for line in text.split("\n"):
        if word in line:
            opener = OPENER.search(line)
            if opener and reason.search(line, opener.end()):
                return True
    return False


def box_at(text):
    """Where a browser in a box that was not asked for starts, or None."""
    if "boxed_browser" in text or not BOX.search(text):
        return None
    hit = PROGRAM.search(text) or (SWITCH.search(text) if BROWSER.search(text) else None)
    if hit is None or marked(text, "boxed-browser:", BOX_REASON):
        return None
    return hit.start()


def launch_at(text):
    """Where an unflagged launch starts in `text`, or None."""
    if all(flag in text for flag in FLAGS) or marked(text):
        return None
    lower = text.lower()
    if "playwright" in lower or "puppeteer" in lower:
        hit = DRIVER_DEFAULTS_OFF.search(text)
    else:
        hit = SWITCH.search(text) if BROWSER.search(text) else None
    return None if hit is None else hit.start()


def findings(paths):
    repo = os.fsdecode(git("rev-parse", "--show-toplevel")).rstrip("\n")
    # A path means what it means in the caller's folder; none is the whole project.
    listed = git("ls-files", "-z", "-co", "--full-name", "--exclude-standard", "--", *(paths or [":/"]))
    for name in sorted(set(os.fsdecode(listed).split("\0"))):
        if not name.endswith(SUFFIXES) or "node_modules" in name.split("/"):
            continue
        full = os.path.join(repo, name)
        try:
            if os.path.islink(full) or not os.path.isfile(full) or os.path.getsize(full) > 1 << 20:
                continue
            with open(full, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            continue
        for kind, at in (("KEYCHAIN", launch_at(text)), ("BOX", box_at(text))):
            if at is not None:
                yield kind, name, text.count("\n", 0, at) + 1


def say(line):
    sys.stdout.buffer.write((line + "\n").encode("utf-8", "replace"))


try:
    found = list(findings(sys.argv[1:]))
except Exception:  # fail open: only a finding refuses
    sys.exit(0)
if not found:
    sys.exit(0)
for kind, name, line in found:
    if kind == "KEYCHAIN":
        say("CHROME KEYCHAIN: %s:%d starts Chrome without --use-mock-keychain and "
            "--password-store=basic, so macOS may show a \"Keychain not found\" "
            "message on the person's screen" % (name, line))
    else:
        say("CHROME BOX: %s:%d starts a browser inside a box without asking first; "
            "it would crash and open a window" % (name, line))
kinds = {kind for kind, _name, _line in found}
if "KEYCHAIN" in kinds:
    say("Adding those two flags on each line named is in scope for any run: add them and run again.")
if "BOX" in kinds:
    say("Ask first with boxed_browser.py (in Dark Army's checkout), run the browser without "
        "the box, or add a comment `boxed-browser: <reason>`; fixing each file named is in "
        "scope for any run.")
sys.exit(1)
PY
}
if [ "${1:-}" = chrome ]; then shift; chrome_route "$@"; exit $?; fi

SCRATCH="${SCRATCH:-}"
if [ -z "$SCRATCH" ]; then
    echo "gate.sh: SCRATCH is not set — export the run's scratch directory first" >&2
    exit 2
fi
mkdir -p "$SCRATCH"
REPO="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
LEDGER="$SCRATCH/ship-attempts.json"
PRE_EXISTING="$SCRATCH/pre-existing.txt"
IN_FLIGHT="$SCRATCH/in-flight.txt"
# A failed run red only on PRE-EXISTING ids is not counted, this many per gate per dispatch.
FREE_RUNS=2
DELTA_PATHS="$SCRATCH/ship-delta-paths.txt"
DELTA_PATCH="$SCRATCH/ship-delta.patch"
FAST_LINES="${SHIP_FAST_LINES:-150}"
# Binary artifacts a `git diff` cannot replay with `git apply` (no full
# index line): a dirty packaged build or image must not poison the baseline.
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

delta_digest() {
    (cd "$REPO" && { git diff HEAD; git ls-files --others --exclude-standard | xargs -I{} cat {} 2>/dev/null; } \
        | shasum -a 256 | cut -c1-16)
}

# ledger_field <gate> <dispatch> <what>: `attempts` (rows so far, names the
# log), `spent` (rows that count against the budget: a failed run red only on
# ids on pre-existing.txt as read now is free, the first FREE_RUNS per gate)
# or `last` (the last row's failing ids minus every id classed since, one per
# line). The ledger is JSON Lines; a reader that expects one document is
# wrong, so this one reads a line at a time.
ledger_field() {
    python3 - "$LEDGER" "$1" "$2" "$3" "$PRE_EXISTING" "$IN_FLIGHT" "$FREE_RUNS" <<'PY'
import json, sys
path, gate, dispatch, what, pre_path, fly_path, free_cap = sys.argv[1:]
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
elif what == "spent":
    pre = read_ids(pre_path)
    free = 0
    for row in rows:
        all_ids = row.get("all_failing_ids")
        if (row.get("exit") not in (0, 127, None)
                and isinstance(all_ids, list) and all_ids and all(i in pre for i in all_ids)
                and free < int(free_cap)):
            free += 1
    print(len(rows) - free)
elif rows:
    skip = read_ids(pre_path) | read_ids(fly_path)
    print("\n".join(i for i in (rows[-1].get("failing_ids") or []) if i not in skip))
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
if os.environ.get("ROW_ALL_IDS"):
    row["all_failing_ids"] = [i for i in os.environ["ROW_ALL_IDS"].split("\n") if i]
with open(path, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(row) + "\n")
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

cmd_snapshot() {
    prune_stale_worktrees
    git -C "$REPO" diff -- . "${SNAPSHOT_EXCLUDES[@]}" > "$SCRATCH/pre-ship.patch"
    git -C "$REPO" diff --cached -- . "${SNAPSHOT_EXCLUDES[@]}" > "$SCRATCH/pre-ship-staged.patch"
    git -C "$REPO" status --porcelain --untracked-files=all > "$SCRATCH/pre-ship-status.txt"
    git -C "$REPO" rev-parse HEAD > "$SCRATCH/pre-ship-head.txt"
    echo "snapshot $SCRATCH/pre-ship.patch"
}

# Drop binary hunks a hand-rolled patch may still carry, so one such line
# cannot mark the whole baseline unbuildable.
strip_binary_patch() {
    python3 - "$1" "$2" <<'PY'
import re, sys
src, dst = sys.argv[1], sys.argv[2]
text = open(src, encoding="utf-8", errors="replace").read()
kept = [c for c in re.split(r"(?=^diff --git )", text, flags=re.M)
        if c.strip() and "Binary files " not in c and "GIT binary patch" not in c]
open(dst, "w", encoding="utf-8").write("".join(kept))
PY
}

cmd_dispatch() {
    local n="${1:?dispatch ordinal}" reason="${2:?reason}"
    [[ "$n" =~ ^[0-9]+$ ]] || { echo "gate.sh dispatch: <n> is the dispatch's number (1, 2, …), not '$n'" >&2; exit 2; }
    append_row dispatch null "" null "$n" "" "$reason"
    echo "dispatch $n ($reason) recorded in $LEDGER"
}

cmd_run() {
    [[ "${2:-}" =~ ^[0-9]+$ ]] || { echo "gate.sh run: <dispatch> is the dispatch's number (1, 2, …), not '${2:-}'; nothing ran, not an attempt" >&2; exit 2; }
    local gate="${1:?gate}" dispatch="${2:?dispatch}" budget=""
    shift 2
    if [ "${1:-}" = "--budget" ]; then budget="$2"; shift 2; fi
    [ "${1:-}" = "--" ] && shift
    [ $# -gt 0 ] || { echo "gate.sh run: no command after --" >&2; exit 2; }
    # Only a finding (1) refuses: the check itself fails open.
    chrome_route
    [ $? -ne 1 ] || exit 5
    if [ -z "$budget" ]; then
        case "$gate" in *-full) budget=2 ;; *) budget=3 ;; esac
    fi
    local attempt spent
    attempt="$(ledger_field "$gate" "$dispatch" attempts)"
    spent="$(ledger_field "$gate" "$dispatch" spent)"
    if [ "$spent" -ge "$budget" ]; then
        echo "BUDGET SPENT: $gate has used its $budget counted attempt(s) in dispatch $dispatch — stop and report STATUS: partial"
        exit 3
    fi
    local log="$SCRATCH/gate-$gate-d$dispatch-a$attempt.log"
    echo "gate $gate · dispatch $dispatch · attempt $attempt · log $log"
    # The Identity table's commands are written from the project root; a
    # gate run from a subdirectory 127s on a relative tool path.
    cd "$REPO" || exit 2
    echo "argv: $*" > "$log"
    echo "cwd: $(pwd)" >> "$log"
    local sim_device
    sim_device="$(simulator_device "$@")"
    [ -z "$sim_device" ] || set -- bash "$SIMULATOR_SELF" simulator -- "$@"
    local started
    started="$(date +%s)"
    "$@" 2>&1 | tee -a "$log"
    local code="${PIPESTATUS[0]}"
    # A run the helper ended on a looping phone: its 75 is no lock wait's.
    [ "$code" != 75 ] || ! grep -q '^simulator-looped: ' "$log" || code=70
    # A red phone run waits for its reports to land before anything reads them.
    [ "$code" = 0 ] || [ -z "$sim_device" ] || sleep "${DARK_ARMY_CRASH_WAIT:-3}"
    started="$(simulator_since "$log" "$started")"
    crash_notes "$started"
    if [ -n "$sim_device" ] && simulator_timed_out "$log" "$code"; then
        echo "LOCK TIMEOUT: another run held the $sim_device simulator; nothing ran — not an attempt"
        exit 75
    fi
    if simulator_spoiled "$started" "$code" "$sim_device" "$log" "$gate" "$dispatch"; then
        exit 75
    fi
    local ids="" id raw=""
    if [ "$code" != "0" ]; then
        while IFS= read -r id; do
            [ -n "$id" ] || continue
            raw="${raw}${id}"$'\n'
            excluded "$id" && continue
            ids="${ids}${id}"$'\n'
        done < <(failed_tests "$log")
    fi
    # A command that never ran (127: not found) with no id parsed is an
    # operator error — cwd or argv — not a test failure: no attempt is spent
    # and the same-failure stop is not tripped.
    if [ -z "$ids" ] && [ "$code" = "127" ]; then
        echo "OPERATOR: the command was not found (exit 127) — fix cwd/argv; this run is not an attempt"
        exit "$code"
    fi
    # No test named at all (an id that was only excluded is not this case):
    # compile errors or one error line, kept out of `raw`, which counts tests.
    if [ -z "$raw" ] && [ "$code" != "0" ]; then
        ids="$(error_lines "$log")"
    fi
    local previous
    previous="$(ledger_field "$gate" "$dispatch" last)"
    ROW_ALL_IDS="$raw" append_row "$gate" "$attempt" "$(delta_digest)" "$code" "$dispatch" "$ids"
    local count
    count="$(printf '%s' "$ids" | grep -c . || true)"
    echo "gate $gate · attempt $attempt · exit $code · $count failing id(s) counted · ledger $LEDGER"
    if [ "$code" != "0" ] && [ -n "$raw" ] && [ -f "$PRE_EXISTING" ]; then
        local all_pre=1
        while IFS= read -r id; do
            [ -n "$id" ] || continue
            grep -qxF -- "$id" "$PRE_EXISTING" || all_pre=""
        done <<< "$raw"
        if [ -n "$all_pre" ]; then
            if [ "$(ledger_field "$gate" "$dispatch" spent)" -le "$spent" ]; then
                echo "PRE-EXISTING ONLY: every red id was red at the baseline too — this run is not counted (free run, at most $FREE_RUNS per gate per dispatch); list them under PRE-EXISTING: and carry on"
            else
                echo "PRE-EXISTING ONLY: every red id was red at the baseline too, but the $FREE_RUNS free runs are used — this run is counted"
            fi
        fi
    fi
    # An empty id list is never "the same ids twice".
    if [ "$count" -gt 0 ] && [ "$(printf '%s' "$ids" | sort)" = "$(printf '%s\n' "$previous" | sort)" ]; then
        echo "SAME FAILURE TWICE: the same ids were red on attempt $((attempt - 1)) — stop and report STATUS: partial"
        exit 4
    fi
    exit "$code"
}

# cmd_delta: the run's own changes — every path dirty now that was clean at
# the Phase 0 snapshot, plus every baseline-dirty path whose diff has moved
# since. Writes `ship-delta-paths.txt` and `ship-delta.patch` under $SCRATCH.
# A baseline-dirty path that changed again cannot be told from the person's
# own edit, so it counts as the run's: toward reviewing, never away from it.
cmd_delta() {
    python3 - "$REPO" "$SCRATCH" <<'PY'
import re, subprocess, sys
from pathlib import Path
repo, scratch = Path(sys.argv[1]), Path(sys.argv[2])
def git(*args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True).stdout
def status_paths(text):
    out = set()
    for line in text.splitlines():
        if len(line) > 3:
            path = line[3:].strip()
            if " -> " in path:
                path = path.split(" -> ", 1)[1]
            out.add(path.rstrip("/"))
    return out
def per_file(patch):
    files, cur = {}, None
    for line in patch.splitlines():
        m = re.match(r"^diff --git a/(.*?) b/(.*)$", line)
        if m:
            cur = m.group(2)
            files[cur] = []
        if cur is not None:
            files[cur].append(line)
    return {k: "\n".join(v) for k, v in files.items()}
then_status = status_paths((scratch / "pre-ship-status.txt").read_text() if (scratch / "pre-ship-status.txt").exists() else "")
then_patch = per_file((scratch / "pre-ship.patch").read_text() if (scratch / "pre-ship.patch").exists() else "")
then_staged = per_file((scratch / "pre-ship-staged.patch").read_text() if (scratch / "pre-ship-staged.patch").exists() else "")
now_status = status_paths(git("status", "--porcelain", "--untracked-files=all"))
now_patch = per_file(git("diff", "HEAD"))
delta = set()
for path in now_status:
    if path not in then_status:
        delta.add(path)
    elif now_patch.get(path, "") != (then_patch.get(path, "") or then_staged.get(path, "")):
        delta.add(path)
tracked = sorted(p for p in delta if p in now_patch)
untracked = sorted(p for p in delta if p not in now_patch)
patch = git("diff", "HEAD", "--", *tracked) if tracked else ""
for path in untracked:
    full = repo / path
    if full.is_file():
        try:
            body = full.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        patch += f"diff --git a/{path} b/{path}\n+++ b/{path}\n" + "".join("+" + l + "\n" for l in body.splitlines())
(scratch / "ship-delta-paths.txt").write_text("\n".join(sorted(delta)) + ("\n" if delta else ""))
(scratch / "ship-delta.patch").write_text(patch)
print(f"delta: {len(delta)} path(s) → {scratch / 'ship-delta-paths.txt'}, patch {scratch / 'ship-delta.patch'}")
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

# baseline_verdict <exit code>: one id's replay output on stdin -> GREEN, RED
# or NOT-RUN. "Ran" is the runner's own closing tally (unittest `Ran N tests`,
# a pytest `N failed in 0.1s`, XCTest `Executed N tests, with`, Swift Testing
# `Test run with N tests`) with N >= 1 and no loader/collection failure —
# a test that is missing or cannot load is reported by unittest as `Ran 1 test`
# too, and is NOT-RUN. Error words (a missing-file message) never decide it: a test
# that ran and failed with one is RED.
baseline_verdict() {
    python3 -c '
import re, sys
code = int(sys.argv[1])
out = sys.stdin.read()
if not out.strip():
    print("NOT-RUN"); sys.exit()
if re.search(r"unittest\.loader\._FailedTest|Failed to import test module|ERROR collecting|errors? during collection", out):
    print("NOT-RUN"); sys.exit()
tallies = []
# unittest
tallies += [int(n) for n in re.findall(r"^Ran (\d+) tests? in ", out, re.M)]
# pytest closing line
for line in out.splitlines():
    if re.search(r"\bin [0-9.]+s\b", line):
        n = sum(int(x) for x in re.findall(r"(\d+) (?:passed|failed|errors?)", line))
        if n or re.search(r"no tests ran", line, re.I):
            tallies.append(n)
# XCTest (`swift test`) and Swift Testing; one `swift test` can print both
tallies += [int(n) for n in re.findall(r"\bExecuted (\d+) tests?, with ", out)]
tallies += [int(n) for n in re.findall(r"\bTest run with (\d+) tests?\b", out)]
count = max(tallies) if tallies else None
if count is None:
    print("GREEN" if code == 0 else "NOT-RUN")
elif count == 0:
    print("NOT-RUN")
else:
    print("GREEN" if code == 0 else "RED")
' "$1"
}

# cmd_baseline <id…>: one line per id — PRE-EXISTING (red at baseline too),
# YOURS (green there), UNAVAILABLE (never ran there). The replay command is
# SHIP_BASELINE_CMD with `{id}` substituted, run in the worktree; a project's
# dependencies must already resolve there (a link to the main checkout's, or
# the main checkout's tool binary), or every id is UNAVAILABLE — which the
# rule reads as yours, toward fixing. "Ran" is decided by baseline_verdict from
# the runner's own summary in that id's own output; error words in a test that
# ran never make it UNAVAILABLE.
cmd_baseline() {
    if [ "${1:-}" = "--remove" ]; then
        # The phones a cut-off `simulator-own` of this checkout left.
        simulator_sweep
        # Only a registered path is named to `remove --force` (own tree,
        # patched dirty by design); a registration whose folder is gone is
        # forgotten by the prune, which also tidies what other runs left.
        local was=1 gone=1
        worktree_registered "$SCRATCH/baseline" && was=0
        if [ "$was" -eq 0 ] && [ -d "$SCRATCH/baseline" ]; then
            git -C "$REPO" worktree remove --force "$SCRATCH/baseline" >/dev/null 2>&1 && gone=0
        fi
        prune_stale_worktrees
        if [ "$was" -eq 0 ] && ! worktree_registered "$SCRATCH/baseline"; then gone=0; fi
        if [ "$gone" -eq 0 ]; then echo "baseline worktree removed"; else echo "no baseline worktree to remove"; fi
        return 0
    fi
    [ $# -gt 0 ] || { echo "gate.sh baseline: no test ids" >&2; exit 2; }
    if [ -z "${SHIP_BASELINE_CMD:-}" ]; then
        for id in "$@"; do echo "UNAVAILABLE $id (SHIP_BASELINE_CMD is not set: treat as yours)"; done
        return 0
    fi
    if ! baseline_prepare; then
        for id in "$@"; do echo "UNAVAILABLE $id (baseline could not be rebuilt: treat as yours)"; done
        return 0
    fi
    local n log
    n="$(ls "$SCRATCH"/baseline-*.log 2>/dev/null | wc -l | tr -d ' ')"
    log="$SCRATCH/baseline-$n.log"
    : > "$log"
    local part="$SCRATCH/.baseline-part"
    for id in "$@"; do
        echo "=== $id" >> "$log"
        local cmd="${SHIP_BASELINE_CMD//\{id\}/$id}"
        # Through the `simulator` verb: a replayed simulator test waits its
        # turn too. A wait that runs out ran no test: UNAVAILABLE, never red.
        (cd "$SCRATCH/baseline" && bash "$SIMULATOR_SELF" simulator -- bash -c "$cmd") > "$part" 2>&1
        local code=$?
        cat "$part" >> "$log"
        local verdict
        verdict="$(baseline_verdict "$code" < "$part")"
        rm -f "$part"
        case "$verdict" in
            GREEN) echo "YOURS $id (green at baseline)" ;;
            RED)
                echo "PRE-EXISTING $id (red at baseline too — never fix it in this run)"
                grep -qxF -- "$id" "$PRE_EXISTING" 2>/dev/null || echo "$id" >> "$PRE_EXISTING"
                ;;
            *) echo "UNAVAILABLE $id (did not run at baseline: treat as yours)" ;;
        esac
    done
    echo "baseline log $log"
}

# candidate_path <id>: the file part of a test id — `path::name`,
# `path > name`, `path:name` — as the seam a red test's ownership is read from.
candidate_path() {
    local id="$1"
    id="${id%%::*}"; id="${id%% > *}"; id="${id%%:*}"
    echo "$id"
}

# candidate_paths <id>: the test's file plus, from SHIP_SOURCE_TREES, every
# tree a test matching the pair's regex greps. A trailing slash is a prefix.
candidate_paths() {
    local file pair regex tree
    file="$(candidate_path "$1")"
    [ -n "$file" ] && echo "$file"
    local IFS=';'
    for pair in ${SHIP_SOURCE_TREES:-}; do
        [ -n "$pair" ] || continue
        regex="${pair%%=*}"; tree="${pair#*=}"
        if [ -n "$file" ] && printf '%s' "$file" | grep -qE -- "$regex"; then echo "$tree"; fi
    done
}

# in_list <needle> <haystack-lines>: exact file, or prefix when needle ends /.
in_list() {
    python3 - "$1" "$2" <<'PY'
import sys
needle, lines = sys.argv[1], [ln for ln in sys.argv[2].splitlines() if ln]
if needle.endswith("/"):
    sys.exit(0 if any(ln.startswith(needle) or ln.rstrip("/") == needle.rstrip("/") for ln in lines) else 1)
sys.exit(0 if needle in lines else 1)
PY
}

# first_flight <now> <then> <delta>: the first candidate (stdin) dirty now,
# clean at the baseline and absent from the delta — a prefix candidate
# matches any file under it that is not in the delta.
first_flight() {
    local cands
    cands="$(cat)"
    python3 -c '
import sys
now = set(sys.argv[1].splitlines()) - {""}
then = set(sys.argv[2].splitlines()) - {""}
delta = set(sys.argv[3].splitlines()) - {""}
for cand in [c for c in sys.argv[4].splitlines() if c]:
    if cand.endswith("/"):
        hits = [p for p in now if p.startswith(cand) and p not in then and p not in delta
                and not any(d.endswith("/") and p.startswith(d) for d in delta)]
        if hits:
            print(sorted(hits)[0]); sys.exit(0)
    elif cand in now and cand not in then and cand not in delta:
        print(cand); sys.exit(0)
sys.exit(1)
' "$1" "$2" "$3" "$cands"
}

# cmd_classify <id…>: ownership is split. The test's own file is an *exact*
# owner: YOURS at once, no replay. A tree from SHIP_SOURCE_TREES (a trailing
# slash) is a *broad* owner and only suggests ownership — a docs-only delta
# once made an inventory test that was red before the card began YOURS — so a
# broad-owned id is replayed at baseline in the one cmd_baseline call: red
# there is PRE-EXISTING, green there is YOURS, and a baseline that cannot run
# is YOURS too, the reason after the closing parenthesis. A candidate dirty
# now, clean at baseline and absent from the delta is IN-FLIGHT — another
# run's half-built work, reported, never fixed, never counted. An id with no
# owner is replayed and then checked the same way.
cmd_classify() {
    [ $# -gt 0 ] || { echo "gate.sh classify: no test ids" >&2; exit 2; }
    [ -f "$DELTA_PATHS" ] || cmd_delta >/dev/null
    local status_now status_then delta_blob
    status_now="$(git -C "$REPO" status --porcelain --untracked-files=all 2>/dev/null | cut -c4-)"
    status_then="$(cut -c4- "$SCRATCH/pre-ship-status.txt" 2>/dev/null || true)"
    delta_blob="$(cat "$DELTA_PATHS")"
    local -a pending=() replay=() replay_owned=()
    local id cand owned broad flight
    for id in "$@"; do
        owned=""
        broad=""
        while IFS= read -r cand; do
            [ -n "$cand" ] || continue
            if [[ "$cand" == */ ]]; then
                if [ -z "$broad" ] && in_list "$cand" "$delta_blob"; then broad="$cand"; fi
            elif in_list "$cand" "$delta_blob"; then
                owned="$cand"
                break
            fi
        done < <(candidate_paths "$id")
        if [ -n "$owned" ]; then
            echo "YOURS $id (the delta touches $owned)"
        elif [ -n "$broad" ]; then
            # A sibling in the tree that another run dirtied since the
            # baseline still wins over the replay.
            flight="$(candidate_paths "$id" | first_flight "$status_now" "$status_then" "$delta_blob" || true)"
            if [ -n "$flight" ]; then
                echo "IN-FLIGHT $id ($flight changed by another run since this one's baseline — report it, never fix or count it)"
                grep -qxF -- "$id" "$IN_FLIGHT" 2>/dev/null || echo "$id" >> "$IN_FLIGHT"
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
    local verdicts line tail i
    verdicts="$(cmd_baseline "${all[@]}")"
    if [ ${#replay[@]} -gt 0 ]; then
        for i in "${!replay[@]}"; do
            id="${replay[$i]}"
            line="$(printf '%s\n' "$verdicts" | grep -F -- " $id " | head -1)"
            case "$line" in
                "PRE-EXISTING "*) echo "$line" ;;
                "YOURS "*) echo "YOURS $id (the delta touches ${replay_owned[$i]}) — green at baseline" ;;
                *)
                    tail="${line#* $id (}"; tail="${tail%)}"
                    echo "YOURS $id (the delta touches ${replay_owned[$i]}) — $tail"
                    ;;
            esac
        done
    fi
    [ ${#pending[@]} -gt 0 ] || return 0
    for id in "${pending[@]}"; do
        line="$(printf '%s\n' "$verdicts" | grep -F -- " $id " | head -1)"
        case "$line" in
            "PRE-EXISTING "*) echo "$line"; continue ;;
        esac
        flight="$(candidate_paths "$id" | first_flight "$status_now" "$status_then" "$delta_blob" || true)"
        if [ -n "$flight" ]; then
            echo "IN-FLIGHT $id ($flight changed by another run since this one's baseline — report it, never fix or count it)"
            grep -qxF -- "$id" "$IN_FLIGHT" 2>/dev/null || echo "$id" >> "$IN_FLIGHT"
        else
            echo "YOURS $id ${line#* $id }"
        fi
    done
}

# cmd_lane [<regex>…]: fast when the delta is at or under FAST_LINES added
# and deleted lines and no delta path matches any Reviewers-table regex
# given; full otherwise. The regexes are the table's, pasted by the caller.
cmd_lane() {
    cmd_delta >/dev/null
    local lines matched="" regex hit
    lines="$(grep -cE '^[+-][^+-]' "$DELTA_PATCH" || true)"
    for regex in "$@"; do
        hit="$(grep -E "$regex" "$DELTA_PATHS" | tr '\n' ' ')"
        [ -z "$hit" ] || matched="${matched}${regex} → ${hit}; "
    done
    local lane="fast"
    [ "$lines" -le "$FAST_LINES" ] || lane="full"
    [ -z "$matched" ] || lane="full"
    echo "LANE: $lane"
    echo "lines: $lines (fast at or under $FAST_LINES)"
    echo "reviewers: ${matched:-no path matched}"
}

case "${1:-}" in
    snapshot) cmd_snapshot ;;
    dispatch) shift; cmd_dispatch "$@" ;;
    run) shift; cmd_run "$@" ;;
    delta) cmd_delta ;;
    baseline) shift; cmd_baseline "$@" ;;
    classify) shift; cmd_classify "$@" ;;
    lane) shift; cmd_lane "$@" ;;
    digest) delta_digest ;;
    *) sed -n '2,37p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
