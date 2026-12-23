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
#   SHIP_FAST_LINES    the fast lane's line ceiling (150)
#   SHIP_FAIL_REGEX    one extra regex whose first group is a failing test id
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
#   gate.sh gitnexus <cmd> [args…]         the GitNexus CLI, needs no SCRATCH; in a card worktree, main's runner and index (reads only)
#   gate.sh chrome [<path>…]               files starting Chrome without the keychain flags (exit 1), needs no SCRATCH
#
# Exit codes of `run`: the gate's own, or 3 when the attempt budget is spent
# and the gate did not run, or 4 when the same ids failed twice running —
# both mean stop and report `STATUS: partial`, never a fourth try; a failed run
# red only on PRE-EXISTING ids is not counted (two per gate per dispatch).
# Exit 5: `chrome` found a launch without the flags; nothing ran, no row and
# no attempt spent. Add them on the line it names and run again.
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
    if [ ! -x /usr/bin/lockf ]; then
        echo "simulator lock: unavailable (no /usr/bin/lockf); running without it" >&2
        return 0
    fi
    if ! mkdir -p "$dir" 2>/dev/null || ! ( : >> "$SIM_LOCK" ) 2>/dev/null; then
        echo "simulator lock: unavailable (cannot write $SIM_LOCK); running without it" >&2
        return 0
    fi
    # A run that has its turn in the test line waits briefly: everybody stands
    # behind it, and a run doing nothing for long is ended as stuck.
    [ -z "${DARK_ARMY_SUITE_LOCK_HELD:-}" ] || wait=120
    wait="${DARK_ARMY_SIMULATOR_LOCK_TIMEOUT:-$wait}"
    SIM_PREFIX=(env "DARK_ARMY_SIMULATOR_LOCK_HELD=$slug" /usr/bin/lockf -k -t "$wait" "$SIM_LOCK")
}

simulator_busy_line() {
    [ ${#SIM_PREFIX[@]} -gt 0 ] || return 0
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

# chrome [<path>…]: refuse a project file that would start a Chrome without the
# stand-in password store, which puts a "Keychain not found" message on the
# person's screen. Exit 1 with a `CHROME KEYCHAIN:` line per finding; it fails
# open (exit 0) outside git and on any git or read error. Needs no SCRATCH.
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
DRIVER_DEFAULTS_OFF = re.compile(r"ignoreDefaultArgs['\"]?\s*:\s*true")
BROWSER = re.compile(r"chrome|chromium|microsoft edge|msedge|brave", re.I)
SWITCH = re.compile(r"""(?<=["'` \t=(\[])--(?:headless|remote-debugging-port|remote-debugging-pipe|user-data-dir)""")


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout


def marked(text):
    if "real-keychain:" not in text:
        return False
    for line in text.split("\n"):
        if "real-keychain:" in line:
            opener = OPENER.search(line)
            if opener and REASON.search(line, opener.end()):
                return True
    return False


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
        at = launch_at(text)
        if at is not None:
            yield name, text.count("\n", 0, at) + 1


def say(line):
    sys.stdout.buffer.write((line + "\n").encode("utf-8", "replace"))


try:
    found = list(findings(sys.argv[1:]))
except Exception:  # fail open: only a finding refuses
    sys.exit(0)
if not found:
    sys.exit(0)
for name, line in found:
    say("CHROME KEYCHAIN: %s:%d starts Chrome without --use-mock-keychain and "
        "--password-store=basic, so macOS may show a \"Keychain not found\" "
        "message on the person's screen" % (name, line))
say("Adding those two flags on each line named is in scope for any run: add them and run again.")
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

# failing_ids <log>: the test ids a runner printed as failed — pytest's
# `FAILED path::id`, XCTest's `Test Case '-[Suite test]' failed`, swift-test's
# and Jest's `✘`/`✕ name`, Vitest's `FAIL file > name` — plus SHIP_FAIL_REGEX.
failing_ids() {
    python3 - "$1" "${SHIP_FAIL_REGEX:-}" <<'PY'
import re, sys
log, extra = sys.argv[1], sys.argv[2]
# The two header lines (argv, cwd) name the command; never read ids off them.
skip = 2
patterns = [
    r"^(?:FAILED|ERROR) (\S+)",
    r"Test Case '([^']+)' (?:failed|errored)",
    r"^\s*[✘✕×] (.+?)\s*(?:\(\d+ ?m?s\))?$",
    r"^ FAIL  (.+)$",
]
if extra:
    patterns.append(extra)
seen = []
with open(log, encoding="utf-8", errors="replace") as fh:
    for n, line in enumerate(fh):
        if n < skip:
            continue
        for pat in patterns:
            m = re.search(pat, line.rstrip("\n"))
            if m and m.group(1).strip() not in seen:
                seen.append(m.group(1).strip())
                break
print("\n".join(seen))
PY
}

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
    append_row dispatch null "" null "$n" "" "$reason"
    echo "dispatch $n ($reason) recorded in $LEDGER"
}

cmd_run() {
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
    "$@" 2>&1 | tee -a "$log"
    local code="${PIPESTATUS[0]}"
    if [ -n "$sim_device" ] && simulator_timed_out "$log" "$code"; then
        echo "LOCK TIMEOUT: another run held the $sim_device simulator; nothing ran — not an attempt"
        exit 75
    fi
    local ids="" id raw=""
    while IFS= read -r id; do
        [ -n "$id" ] || continue
        raw="${raw}${id}"$'\n'
        excluded "$id" && continue
        ids="${ids}${id}"$'\n'
    done < <(failing_ids "$log")
    # A command that never ran (127: not found) with no id parsed is an
    # operator error — cwd or argv — not a test failure: no attempt is spent
    # and the same-failure stop is not tripped.
    if [ -z "$ids" ] && [ "$code" = "127" ]; then
        echo "OPERATOR: the command was not found (exit 127) — fix cwd/argv; this run is not an attempt"
        exit "$code"
    fi
    if [ -z "$ids" ] && [ -z "$raw" ] && [ "$code" != "0" ]; then
        # No test id parsed at all; an id that was only excluded is not this case.
        # No test id to name: the first error line past the two header lines.
        ids="$(tail -n +3 "$log" | grep -m1 -iE 'error' || true)"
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
    *) sed -n '2,35p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
