#!/usr/bin/env python3
"""flaky_tests.py: may a red test that nothing of the change owns be called
flaky, and which tests have been.

    python3 tools/flaky_tests.py check --root R --scratch S --pytest P --digest D <id>
    python3 tools/flaky_tests.py list [--days 30] [--json]

`check` is asked by `gate.sh classify` for an id that no file name owns and
that was green at the baseline. It answers one line, `FLAKY <id> (…)` or
`YOURS <id> (green at baseline) — <reason>`, and exits 0 for either. FLAKY is
said only when every part of this holds; any other outcome, error or timeout
is YOURS:

1. the whole change is known (the run's delta list, the tree against the
   baseline head, the tree against the merge base with main);
2. every changed path is a regular file that exists;
3. no name leads from a changed path to the test (`touched_tests.path_pick`);
4. the test passes alone under `sandbox-exec`, where opening any changed file,
   listing the folder of an added one, or reading git's folder kills the
   process that did it;
5. a control process that then reads a changed file in the same fence shows up
   in the system log, and nothing else with this run's tag does (a child a test
   ignored still leaves its line);
6. changed test files run in one process with the test do not break it;
7. the answer is written to the record.

The record is one JSON line per FLAKY in `~/.dark-army/flaky-tests.jsonl`
(`DARK_ARMY_FLAKY_RECORD` overrides). `list` counts it.

Stdlib only and Python 3.9-compatible: it runs under whatever `python3` the
agent's shell has.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import secrets
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import touched_tests  # noqa: E402 — the sibling tool, found by the line above

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
LOG = "/usr/bin/log"
LOW_PRIORITY = Path(__file__).resolve().parents[1] / ".claude/skills/buildidea/low-priority.sh"
RERUN_TIMEOUT_S = 900
CONTROL_TIMEOUT_S = 60
LOG_WAIT_S = 20
FAILURE_CHARS = 300
MAX_ROWS = 5000
KEEP_ROWS = 4000
#: A test named on this many cards is a fault to file.
LOOK_CARDS = 3


class Yours(Exception):
    """A line of the rule did not hold; the message says which."""


def new_tag() -> str:
    return "dark-army-flaky-" + secrets.token_hex(12)


def run_process(argv: "list[str]", cwd: str, timeout: float) -> "tuple[int, int, str]":
    """`(pid, exit code, output)`. Its own process group, so a run over time is
    ended whole and nothing else is touched."""
    proc = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise Yours("the rerun did not end in %d s" % timeout)
    return proc.pid, proc.returncode, out.decode("utf-8", "replace")


def read_log(tag: str, start: float) -> "list[tuple[int | None, str]]":
    """The sandbox's lines carrying `tag` since `start`, as `(pid, message)`."""
    since = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(start - 2))
    done = subprocess.run(
        [LOG, "show", "--style", "ndjson", "--start", since, "--predicate",
         'sender == "Sandbox" AND eventMessage CONTAINS "%s"' % tag],
        capture_output=True, timeout=60)
    if done.returncode != 0:
        raise Yours("the system log cannot be read")
    found = []
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        try:
            message = json.loads(line).get("eventMessage")
        except (ValueError, AttributeError):
            continue
        if message and tag in message:
            pid = re.search(r"\((\d+)\) deny", message)
            found.append((int(pid.group(1)) if pid else None, message))
    return found


# --- the change -----------------------------------------------------------

def whole_change(root: Path, scratch: Path) -> "tuple[dict, str, str]":
    """`({path: the commits it differs from}, baseline head, merge base)`."""
    try:
        head = touched_tests.baseline_head(root, scratch)
        base = touched_tests._git(root, "merge-base", "main", "HEAD").strip()
        changed: "dict[str, set[str]]" = {}
        for since in (head, base):
            for _status, path in touched_tests.changes(root, since):
                changed.setdefault(path, set()).add(since)
        listed = scratch / "ship-delta-paths.txt"
        if listed.exists():
            for path in listed.read_text(encoding="utf-8").splitlines():
                if path.strip():
                    changed.setdefault(path.strip(), set()).add(base)
    except (touched_tests.Full, OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Yours("the whole change cannot be read (%s)" % exc)
    if not changed:
        raise Yours("the change is empty, so there is nothing to judge it against")
    return changed, head, base


def watchable(root: Path, changed: "dict") -> None:
    for path in sorted(changed):
        if '"' in path or "\\" in path:
            raise Yours("a changed path holds a quote or a backslash")
        try:
            mode = os.lstat(str(root / path)).st_mode
        except OSError:
            mode = 0
        if not stat.S_ISREG(mode):
            raise Yours("%s cannot be watched (gone, renamed or not a plain file)" % path)


def _existed(root: Path, since: str, path: str) -> bool:
    try:
        touched_tests._git(root, "cat-file", "-e", "%s:%s" % (since, path))
    except touched_tests.Full:
        return False
    return True


def no_name_leads(root: Path, changed: "dict", test_file: str) -> None:
    tree = touched_tests.Tree(root)
    tests = {m.group(1) for p in changed for m in [touched_tests.TEST_FILE.match(p)] if m}
    tests &= set(tree.tests)
    for path, sinces in sorted(changed.items()):
        for since in sorted(sinces):
            status = "M" if _existed(root, since, path) else "A"
            picked = touched_tests.path_pick(tree, since, status, path, tests)[0]
            if test_file in picked:
                raise Yours("a name leads to the test: the pick for %s names %s" % (path, test_file))


def fenced(root: Path, changed: "dict", base: str) -> "tuple[list, list, list]":
    """Real paths: `(files, folders whose listing is fenced, whole trees)`."""
    real = os.path.realpath
    files = [real(str(root / p)) for p in sorted(changed)]
    folders = []
    for path in sorted(changed):
        if _existed(root, base, path):
            continue
        parent = os.path.dirname(path)
        while True:
            folders.append(real(str(root / parent)) if parent else real(str(root)))
            if not parent or _existed(root, base, parent):
                break
            parent = os.path.dirname(parent)
    common = touched_tests._git(root, "rev-parse", "--git-common-dir").strip()
    trees = [real(str(root / ".git")), real(os.path.join(str(root), common))]
    return files, sorted(set(folders)), sorted(set(trees))


def profile(files: "list[str]", folders: "list[str]", trees: "list[str]", tag: str) -> str:
    for path in files + folders + trees:
        if '"' in path or "\\" in path:
            raise Yours("a fenced path holds a quote or a backslash")
    then = '(with send-signal SIGKILL) (with message "%s")' % tag
    rules = ["(version 1)", "(allow default)"]
    rules += ['(deny file-read* (literal "%s") %s)' % (p, then) for p in files]
    rules += ['(deny file-read-data (literal "%s") %s)' % (p, then) for p in folders]
    rules += ['(deny file-read* (subpath "%s") %s)' % (p, then) for p in trees]
    # `ps` is setuid and cannot start inside a sandbox; it reads no project file.
    rules.append('(allow process-exec* (literal "/bin/ps") (with no-sandbox))')
    return "\n".join(rules)


def _passed(output: str, ident: str) -> bool:
    return any(line.startswith(ident + " PASSED") for line in output.splitlines())


def _next_log(scratch: Path) -> Path:
    n = 0
    while (scratch / ("flaky-%d.log" % n)).exists():
        n += 1
    return scratch / ("flaky-%d.log" % n)


def bounded(runner, clock, within: "float | None"):
    """`runner`, each run cut to what is left of `within` seconds; Yours once
    nothing is."""
    if within is None:
        return runner
    deadline = clock() + within

    def run(argv, cwd, timeout):
        left = deadline - clock()
        if left <= 1:
            raise Yours("the time for flaky checks is spent")
        return runner(argv, cwd, min(timeout, left))

    return run


def alone(root: Path, scratch: Path, pytest: str, ident: str, changed: "dict", base: str,
          runner, log_reader, clock, sleep) -> None:
    """Lines 4 and 5: green alone inside the fence, and nobody touched it."""
    files, folders, trees = fenced(root, changed, base)
    tag = new_tag()
    fence = [SANDBOX_EXEC, "-p", profile(files, folders, trees, tag)]
    started = clock()
    log = _next_log(scratch)
    _pid, code, output = runner(
        fence + [str(LOW_PRIORITY), pytest, "-v", "-p", "no:cacheprovider", ident],
        str(root / "host"), RERUN_TIMEOUT_S)
    log.write_text(output, encoding="utf-8")
    if code != 0 or not _passed(output, ident):
        raise Yours("it does not pass alone inside the fence (exit %s, %s)" % (code, log))
    # The control runs after the rerun: its line is what proves the log was
    # readable over the time the rerun's lines would have landed.
    control, _code, _out = runner(fence + ["/bin/cat", files[0]], str(root), CONTROL_TIMEOUT_S)
    deadline = clock() + LOG_WAIT_S
    while True:
        lines = log_reader(tag, started)
        if any(pid == control for pid, _ in lines):
            break
        if clock() >= deadline:
            raise Yours("the control read is not in the system log")
        sleep(0.5)
    others = sorted({str(pid) for pid, _ in lines if pid != control})
    if others:
        raise Yours("something the test started touched a changed file (pid %s)" % ", ".join(others))


def together(root: Path, pytest: str, ident: str, changed: "dict", runner) -> None:
    """Line 6: the changed test files, then the id, in one unfenced process."""
    files = sorted(p[len("host/"):] for p in changed if touched_tests.TEST_FILE.match(p))
    if not files:
        return
    _pid, _code, output = runner(
        [str(LOW_PRIORITY), pytest, "-v", "-p", "no:cacheprovider", *files, ident],
        str(root / "host"), RERUN_TIMEOUT_S)
    # A teardown that fails prints PASSED first and ERROR after it.
    red = any(line.startswith((ident + " FAILED", ident + " ERROR"))
              for line in output.splitlines())
    if red or not _passed(output, ident):
        raise Yours("it fails when the changed test files run in one process with it")


# --- the record -----------------------------------------------------------

def record_path() -> "Path | None":
    """None under the suite's state fence with no override, so no test reaches
    the real file."""
    override = os.environ.get("DARK_ARMY_FLAKY_RECORD")
    if override:
        return Path(override)
    if os.environ.get("DARK_ARMY_STATE_FENCE") == "1":
        return None
    return Path.home() / ".dark-army" / "flaky-tests.jsonl"


def parse_rows(text: str) -> "tuple[list[dict], int]":
    rows, broken = [], 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        if isinstance(row, dict) and isinstance(row.get("test"), str):
            rows.append(row)
        else:
            broken += 1
    return rows, broken


def _when(row: dict) -> "float | None":
    try:
        parsed = time.strptime(str(row.get("at")), "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None
    return float(__import__("calendar").timegm(parsed))


def _recent(row: dict, days: float, now: float) -> bool:
    at = _when(row)
    return at is None or at >= now - days * 86400


def add_row(path: Path, row: dict) -> int:
    """Append `row` under `flock` and say how often its test was named in the
    last 30 days. One row for each red gate log."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    while True:
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            # A trim replaces the file: a lock on the old one guards nothing.
            if os.fstat(fd).st_ino != os.stat(str(path)).st_ino:
                continue
            os.fchmod(fd, 0o600)
            with os.fdopen(os.dup(fd), "r", encoding="utf-8", errors="replace") as fh:
                fh.seek(0)
                text = fh.read()
            rows, _ = parse_rows(text)
            keys = ("test", "card", "digest", "log")
            if not any(all(r.get(k) == row[k] for k in keys) for r in rows):
                line = json.dumps(row) + "\n"
                if text and not text.endswith("\n"):
                    line = "\n" + line
                os.write(fd, line.encode("utf-8"))
                rows.append(row)
                if len(rows) > MAX_ROWS:
                    temp = path.with_name("%s.%d.tmp" % (path.name, os.getpid()))
                    out = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(out, "w", encoding="utf-8") as fh:
                        fh.writelines(json.dumps(r) + "\n" for r in rows[-KEEP_ROWS:])
                    os.replace(str(temp), str(path))
            now = time.time()
            return sum(1 for r in rows if r.get("test") == row["test"] and _recent(r, 30, now))
        finally:
            os.close(fd)


def red_failure(scratch: Path, ident: str) -> "tuple[str, str]":
    """`(failure text, log)` from the newest red pytest gate log naming `ident`."""
    logs = sorted(scratch.glob("gate-pytest*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    for log in logs:
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            for word in ("FAILED ", "ERROR "):
                rest = line[len(word):] if line.startswith(word) else None
                if rest is not None and (rest == ident or rest.startswith(ident + " - ")):
                    return rest[len(ident) + 3:][:FAILURE_CHARS], str(log)
    return "", ""


def record(root: Path, scratch: Path, digest: str, ident: str) -> int:
    path = record_path()
    if path is None:
        raise Yours("the record is fenced off in this run, so it cannot be written down")
    failure, log = red_failure(scratch, ident)
    card = re.match(r"card-(\w{8})\Z", root.name)
    row = {
        "v": 1,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "test": ident,
        "card": card.group(1) if card else "",
        "root": str(root),
        "head": touched_tests._git(root, "rev-parse", "HEAD").strip(),
        "digest": digest,
        "load": round(os.getloadavg()[0], 2),
        "cores": os.cpu_count() or 0,
        "failure": failure,
        "log": log,
    }
    try:
        return add_row(path, row)
    except OSError as exc:
        raise Yours("the record cannot be written (%s)" % exc)


# --- the two verbs --------------------------------------------------------

def check(root: str, scratch: str, pytest: str, digest: str, ident: str,
          runner=run_process, log_reader=read_log, clock=time.time, sleep=time.sleep,
          within: "float | None" = None) -> str:
    try:
        runner = bounded(runner, clock, within)
        top = Path(root).resolve()
        work = Path(scratch)
        changed, _head, base = whole_change(top, work)
        watchable(top, changed)
        test_file = ident.split("::", 1)[0].rsplit("/", 1)[-1]
        no_name_leads(top, changed, test_file)
        alone(top, work, pytest, ident, changed, base, runner, log_reader, clock, sleep)
        together(top, pytest, ident, changed, runner)
        named = record(top, work, digest, ident)
    except Yours as exc:
        return "YOURS %s (green at baseline) — %s" % (ident, " ".join(str(exc).split()))
    except Exception as exc:  # noqa: BLE001 — every doubt answers YOURS
        return "YOURS %s (green at baseline) — the check failed (%s: %s)" % (
            ident, exc.__class__.__name__, " ".join(str(exc).split())[:200])
    return "FLAKY %s (passes alone and the change does not reach it; named %d time(s) in 30 days)" % (
        ident, named)


def summarize(rows: "list[dict]", days: float, now: float) -> "list[dict]":
    seen: "dict[str, list[dict]]" = {}
    for row in rows:
        if _recent(row, days, now):
            seen.setdefault(row["test"], []).append(row)
    out = []
    for test, found in seen.items():
        found.sort(key=lambda r: str(r.get("at") or ""))
        stamps = [str(r["at"]) for r in found if r.get("at")]
        loads = [r["load"] for r in found if isinstance(r.get("load"), (int, float))]
        out.append({
            "test": test,
            "count": len(found),
            "cards": len({r["card"] for r in found if r.get("card")}),
            "first": stamps[0] if stamps else "",
            "last": stamps[-1] if stamps else "",
            "load": max(loads) if loads else 0,
            "failure": next((str(r["failure"]) for r in reversed(found) if r.get("failure")), ""),
        })
    out.sort(key=lambda t: (-t["count"], -t["cards"], t["test"]))
    return out


def list_record(days: float, as_json: bool) -> str:
    path = record_path()
    text = ""
    if path is not None and path.exists():
        text = path.read_text(encoding="utf-8", errors="replace")
    rows, broken = parse_rows(text)
    tests = summarize(rows, days, time.time())
    if as_json:
        return json.dumps({"tests": tests, "skipped": broken})
    lines = []
    for t in tests:
        lines.append("%s%s  %d time(s), %d card(s), first %s, last %s, load up to %s  %s" % (
            "LOOK " if t["cards"] >= LOOK_CARDS else "", t["test"], t["count"], t["cards"],
            t["first"] or "?", t["last"] or "?", t["load"], t["failure"]))
    if not tests:
        lines.append("no flaky test recorded in the last %g days" % days)
    if broken:
        lines.append("%d line(s) skipped: not readable as a row" % broken)
    return "\n".join(lines)


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(prog="flaky_tests.py", description="Flaky tests, with proof.")
    verbs = parser.add_subparsers(dest="verb", required=True)
    one = verbs.add_parser("check", help="may this red id be called flaky?")
    for name in ("--root", "--scratch", "--pytest", "--digest"):
        one.add_argument(name, required=True)
    one.add_argument("--within", type=float, help="seconds left for this check")
    one.add_argument("id")
    every = verbs.add_parser("list", help="the tests named flaky, most often first")
    every.add_argument("--days", type=float, default=30)
    every.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.verb == "check":
        print(check(args.root, args.scratch, args.pytest, args.digest, args.id,
                    within=args.within))
    else:
        print(list_record(args.days, args.json))
    return 0


if __name__ == "__main__":
    sys.exit(main())
