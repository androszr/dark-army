#!/usr/bin/env python3
"""The improvement loop's helper: friction cards, rules from findings, the run record.

Three subcommands, all stdlib-only and parseable under Python 3.9 (it runs
under whatever `python3` the session has), and all always exit 0 and print
one plain line per fact. A figure that cannot be read is a missing figure,
never a failed close, so nothing here raises past `main`.

    loop.py dedup --title T [--root R] [--state-file F]
        NEW | DUPLICATE: <existing title> | UNKNOWN: <reason>

    loop.py tests-added --scratch S [--root R]
        TESTS ADDED: <n> in <m> new file(s)

    loop.py close --scratch S --card <title> --plan <abs path>
                  --friction "Friction: ..."|none [--rule "<#> => <id>"]...
                  --verify V --audit V --integration V --security V [--root R]
                  --closed yes|no --check-file <path>|none [--state-file F]

`close` is the procedure at the end of a build run (Phase 7 of
`references/implement.md`):

* Each `--rule "<finding> => <test id | path:line>"` is checked: a test id
  `path::name` is `RULE ok` when the file exists and holds `def name` or
  `func name`; `path:line` is `RULE ok` when the file has that line. A finding
  a reviewer blocked on leaves a check behind that really exists, or it is
  `RULE missing`.
* At most one friction card per run: a marker `friction.json` in the scratch
  folder makes a second call print `FRICTION already: <title>` and file
  nothing; `run.json` makes a second close replace this run's ledger row. The title carries the `Friction: ` prefix (the same convention as
  the `Scout:` prefix), is clamped to 120 characters and is checked against
  the board with `dedup`. The caller files only a `FRICTION NEW` title.
* One row is appended to `ship-runs.jsonl` in Dark Army's state folder (0600
  file, 0700 folder), bounded: past 2,000 lines it is rewritten to the newest
  1,500. The row is a persisted shape: `"v": 1`, unknown keys ignored,
  missing keys defaulted by readers, never renamed. `root` is the checkout the
  run ran in (a card's folder included); `project` is the project's main
  checkout, so rows from several projects can be told apart.
* `failed_tests` is `{gate: [ids]}`, the ids seen red in this run's attempt
  ledger (at most 200 a gate, 300 characters an id; `failed_tests_dropped`
  counts the cut ones); `{}` means no red run. `tests_added` is
  `{"functions", "files"}`: test functions added minus removed, and new test
  files, between `pre-ship-head.txt` and the tree. A row without either key
  means "not recorded", never "none".
* `test_proof` is what `proof.py report` wrote in the scratch folder, numbers
  only (`new`, `before`, `planted`, `weak`, `not_proven`, `mistakes`,
  `caught`, `seconds`, plus `first_weak` and `survived` over the whole run); absent when the card had no proof, never zeros.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

PREFIX = "Friction: "
TITLE_LIMIT = 120
SHIP_RUNS_NAME = "ship-runs.jsonl"
MAX_LINES = 2000
KEEP_LINES = 1500
JACCARD = 0.6
MAX_READ = 16 << 20
MAX_FAILED_IDS = 200
MAX_ID_CHARS = 300
#: No proxy: a machine-wide `http_proxy` must not carry a loopback request
#: away.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _state_home(env):
    """`~/.dark-army` where it exists, else the `~/.bob-companion` of a Mac
    still on the old install, else `~/.dark-army`. Never creates either."""
    home = env.get("HOME") or os.path.expanduser("~")
    new = os.path.join(home, ".dark-army")
    if os.path.isdir(new):
        return new
    old = os.path.join(home, ".bob-companion")
    if os.path.isdir(old):
        return old
    return new


def ship_runs_path(env):
    return os.path.join(_state_home(env), SHIP_RUNS_NAME)


# --- dedup -----------------------------------------------------------------

def normalise(title):
    """Lower-cased tokens: words of three or more letters, and any token
    holding a digit ("3" in "gate 3"), without a leading `bug:`,
    `friction:` or `scout:` (Dark Army's issue matcher applies the same
    rule)."""
    text = (title or "").strip().lower()
    text = re.sub(r"^(bug|friction|scout):\s*", "", text)
    return [w for w in re.findall(r"[a-z0-9]+", text)
            if len(w) >= 3 or any(c.isdigit() for c in w)]


def similar(a, b):
    wa, wb = normalise(a), normalise(b)
    if wa == wb:
        return bool(wa) or (a or "").strip().lower() == (b or "").strip().lower()
    sa, sb = set(wa), set(wb)
    if not sa or not sb:
        return False
    return len(sa & sb) / float(len(sa | sb)) >= JACCARD


def _real(path):
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return path


def default_root():
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=10)
        top = out.stdout.strip()
        if out.returncode == 0 and top:
            return _real(top)
    except (OSError, subprocess.SubprocessError):
        pass
    return _real(os.getcwd())


def project_root():
    """The project's main checkout: the parent of the git common dir, so a
    card's own folder (`<main>/.worktrees/card-…`) answers its project, not
    itself. A bare or odd layout falls back to `default_root()`. Never raises."""
    try:
        out = subprocess.run(["git", "rev-parse", "--git-common-dir"],
                             capture_output=True, text=True, timeout=10)
        common = out.stdout.strip()
        if out.returncode == 0 and common:
            if not os.path.isabs(common):
                common = os.path.join(os.getcwd(), common)
            common = _real(common)
            if os.path.basename(common) == ".git":
                return os.path.dirname(common)
    except (OSError, subprocess.SubprocessError):
        pass
    return default_root()


def api_port(env):
    """`BOB_COMPANION_API_PORT` only when it is all digits, else 19874."""
    port = str(env.get("BOB_COMPANION_API_PORT") or "")
    return port if port.isdigit() else "19874"


def read_state(state_file, env):
    """The board's `/api/state`, from a saved file (the test seam) or the
    daemon's loopback. Returns (dict, "") or (None, reason)."""
    try:
        if state_file:
            with open(state_file, "r", encoding="utf-8") as fh:
                return json.load(fh), ""
        port = api_port(env)
        url = "http://127.0.0.1:%s/api/state" % port
        with _OPENER.open(url, timeout=5) as resp:
            return json.loads(resp.read(MAX_READ).decode("utf-8")), ""
    except (OSError, ValueError) as exc:
        return None, "%s" % (str(exc) or exc.__class__.__name__)


def dedup(title, root, state_file, env, columns=None):
    state, reason = read_state(state_file, env)
    if state is None:
        return "UNKNOWN: %s" % reason
    board = state.get("board") if isinstance(state, dict) else None
    cards = board.get("cards") if isinstance(board, dict) else None
    if not isinstance(cards, list):
        return "UNKNOWN: no board cards in the state"
    want = _real(root or project_root())
    for card in cards:
        if not isinstance(card, dict):
            continue
        if _real(str(card.get("root") or "")) != want:
            continue
        if columns and str(card.get("column_name") or "").strip().lower() \
                not in columns:
            continue
        existing = str(card.get("title") or "")
        if existing and similar(title, existing):
            return "DUPLICATE: %s" % existing
    return "NEW"


# --- rules -----------------------------------------------------------------

def check_rule(spec):
    """(ok, finding, rule, detail) for `"<finding> => <id>"`."""
    finding, sep, rule = spec.partition("=>")
    finding, rule = finding.strip(), rule.strip()
    if not sep or not rule:
        return False, finding or spec.strip(), rule, "no `=>` target"
    if "::" in rule:
        path, name = rule.split("::", 1)
        name = re.split(r"[\[\s]", name.strip(), maxsplit=1)[0]
        try:
            with open(path.strip(), "r", encoding="utf-8", errors="replace") as fh:
                body = fh.read()
        except OSError:
            return False, finding, rule, "file not found"
        pat = r"(?:\bdef|\bfunc)\s+%s\b" % re.escape(name)
        if re.search(pat, body):
            return True, finding, rule, ""
        return False, finding, rule, "no def/func %s" % name
    m = re.match(r"^(.*):(\d+)$", rule)
    if m:
        try:
            with open(m.group(1).strip(), "r", encoding="utf-8",
                      errors="replace") as fh:
                count = sum(1 for _ in fh)
        except OSError:
            return False, finding, rule, "file not found"
        line = int(m.group(2))
        if 1 <= line <= count:
            return True, finding, rule, ""
        return False, finding, rule, "line out of range"
    return False, finding, rule, "not a test id or path:line"


# --- the record ------------------------------------------------------------

def _rows(path):
    out = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    out.append(row)
    except OSError:
        pass
    return out


def _count_lines(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return sum(1 for line in fh if line.strip())
    except OSError:
        return 0


def fold_ledger(scratch):
    dispatches, attempts = {}, {}
    for row in _rows(os.path.join(scratch, "ship-attempts.json")):
        if row.get("gate") == "dispatch":
            reason = str(row.get("reason") or "unknown")
            dispatches[reason] = dispatches.get(reason, 0) + 1
        elif row.get("gate"):
            gate = str(row["gate"])
            attempts[gate] = attempts.get(gate, 0) + 1
    return dispatches, attempts


def fold_seconds(scratch):
    """`{gate: {"cpu", "wall", "runs"}}` over the ledger rows that carry
    processor and wall seconds; a row without both figures folds to nothing."""
    out = {}
    for row in _rows(os.path.join(scratch, "ship-attempts.json")):
        gate, cpu, wall = row.get("gate"), row.get("cpu_s"), row.get("wall_s")
        if not gate or not all(isinstance(v, (int, float)) for v in (cpu, wall)):
            continue
        entry = out.setdefault(str(gate), {"cpu": 0, "wall": 0, "runs": 0})
        entry["cpu"] = round(entry["cpu"] + cpu, 1)
        entry["wall"] = round(entry["wall"] + wall, 1)
        entry["runs"] += 1
    return out


def fold_failed(scratch):
    """`({gate: [ids]}, dropped)`: the union of each gate's `all_failing_ids`
    (else `failing_ids`), first seen first. `(None, 0)` when there is no
    ledger to read, which is "not recorded"."""
    path = os.path.join(scratch, "ship-attempts.json")
    if not os.path.isfile(path):
        return None, 0
    seen, cut = {}, {}
    for row in _rows(path):
        gate = row.get("gate")
        if not gate or gate == "dispatch":
            continue
        ids = row.get("all_failing_ids") or row.get("failing_ids")
        if not isinstance(ids, list):
            continue
        for item in ids:
            if not item:
                continue
            item = str(item)[:MAX_ID_CHARS]
            kept = seen.setdefault(str(gate), {})
            if item in kept:
                continue
            if len(kept) < MAX_FAILED_IDS:
                kept[item] = True
            else:
                cut.setdefault(str(gate), set()).add(item)
    return ({g: list(v) for g, v in seen.items()},
            sum(len(v) for v in cut.values()))


# --- added tests -----------------------------------------------------------

def _test_rule():
    """`is_test_path` from the tests-first helper beside this file."""
    spec = importlib.util.spec_from_file_location(
        "loop_tests_first", os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "tests_first.py"))
    module = importlib.util.module_from_spec(spec)
    was, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = was
    return module.is_test_path


JS_ENDINGS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")


def is_test_file(path):
    """A Python, Swift, JavaScript or Blood file that holds tests, by name or
    folder."""
    parts = path.split("/")
    name = parts[-1]
    if name.endswith(".py"):
        return (name.startswith("test_") or name.endswith("_test.py")
                or "tests" in parts[:-1])
    if name.endswith(".swift"):
        return any(p.endswith("Tests") for p in parts[:-1]) \
            or name.endswith("Tests.swift")
    if name.endswith(JS_ENDINGS + (".blood",)):
        return _test_rule()(path)
    return False


def count_tests(path, lines):
    """Test functions among `lines`: Python `def test_`; JavaScript `it(` and
    `test(`; Blood `test "`; Swift `func test` and `@Test`, an `@Test` and the
    function under it counted once."""
    if path.endswith(".py"):
        return sum(1 for ln in lines
                   if re.match(r"\s*(async\s+)?def\s+test_", ln))
    if path.endswith(JS_ENDINGS):
        return sum(1 for ln in lines if re.match(
            r"\s*(it|test)(\.(only|each|skip|concurrent)(\(.*\))?)?\s*\(", ln))
    if path.endswith(".blood"):
        return sum(1 for ln in lines if re.match(r'\s*test\s+"', ln))
    found, marked = 0, False
    for ln in lines:
        if re.match(r"\s*//", ln):
            continue
        if re.search(r"@Test\b", ln):
            found += 1
            marked = not re.search(r"\bfunc\b", ln)
        elif re.search(r"\bfunc\s+test\w*\s*[(<]", ln):
            found += 0 if marked else 1
            marked = False
        elif re.search(r"\bfunc\b", ln):
            marked = False
    return found


def _git_out(root, argv):
    out = subprocess.run(["git", "-C", root, "-c", "core.quotePath=false"] + argv,
                         capture_output=True, timeout=60)
    if out.returncode != 0:
        raise ValueError("git %s failed" % argv[0])
    return out.stdout.decode("utf-8", "replace")


def tests_added(scratch, root=None):
    """`{"functions", "files"}` from `pre-ship-head.txt` to the tree, untracked
    files included. Raises `OSError` / `ValueError` when it cannot be told."""
    with open(os.path.join(scratch, "pre-ship-head.txt"), "r",
              encoding="utf-8") as fh:
        head = fh.read().strip()
    if not re.match(r"^[0-9a-f]{7,64}$", head):
        raise ValueError("pre-ship-head.txt holds no commit")
    root = _real(root) if root else default_root()
    functions = files = 0
    names = _git_out(root, ["diff", "--name-status", "-z", "-M", head]).split("\0")
    i = 0
    while i + 1 < len(names):
        status, old = names[i], names[i + 1]
        new = old
        i += 2
        if status[:1] in ("R", "C"):
            new = names[i]
            i += 1
        if not (is_test_file(new) or is_test_file(old)):
            continue
        body = _git_out(root, ["diff", "-M", "--unified=0", "--no-color",
                               "--no-ext-diff", head, "--"]
                        + sorted({old, new}))
        plus, minus, hunk = [], [], False
        for line in body.split("\n"):
            if line.startswith("diff --git"):
                hunk = False
            elif line.startswith("@@"):
                hunk = True
                plus.append("")
                minus.append("")
            elif hunk and line.startswith("+"):
                plus.append(line[1:])
            elif hunk and line.startswith("-"):
                minus.append(line[1:])
        gained = count_tests(new, plus)
        functions += gained - count_tests(old, minus)
        if status[:1] == "A" and gained:
            files += 1
    for path in _git_out(root, ["ls-files", "--others", "--exclude-standard",
                                "-z"]).split("\0"):
        if not path or not is_test_file(path):
            continue
        with open(os.path.join(root, path), "r", encoding="utf-8",
                  errors="replace") as fh:
            found = count_tests(path, fh.read().split("\n"))
        functions += found
        files += 1 if found else 0
    return {"functions": functions, "files": files}


def tests_added_line(scratch, root=None):
    try:
        found = tests_added(scratch, root)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return "TESTS ADDED: unknown (%s)" % (str(exc) or exc.__class__.__name__)
    return "TESTS ADDED: %d in %d new file(s)" % (found["functions"],
                                                  found["files"])


PROOF_KEYS = ("new", "before", "planted", "weak", "not_proven", "mistakes",
              "caught", "seconds")


def test_proof(scratch):
    """The numbers `proof.py report` left, or `None`: not recorded."""
    try:
        with open(os.path.join(scratch, "proof.json"), "r",
                  encoding="utf-8") as fh:
            found = json.load(fh)
        row = {k: int(found[k]) for k in PROOF_KEYS}
        row.update({k: int(found[k]) for k in ("first_weak", "survived")
                    if k in found})
        return row
    except (OSError, ValueError, KeyError, TypeError):
        return None


def append_row(path, row):
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    with open(path, "r", encoding="utf-8") as fh:
        lines = [ln for ln in fh.read().split("\n") if ln.strip()]
    if len(lines) > MAX_LINES:
        keep = lines[-KEEP_LINES:]
        fd2, tmp = tempfile.mkstemp(dir=folder, prefix=".ship-runs-")
        with os.fdopen(fd2, "w", encoding="utf-8") as fh:
            fh.write("\n".join(keep) + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)


def replace_row(path, at, card, plan, row):
    """Swap this run's row (same `at`, `card`, `plan`) for `row`, atomically.
    False when the ledger holds no such row."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            lines = [ln for ln in fh.read().split("\n") if ln.strip()]
    except FileNotFoundError:
        return False
    hit = False
    for i, ln in enumerate(lines):
        try:
            old = json.loads(ln)
        except ValueError:
            continue
        if (isinstance(old, dict) and old.get("at") == at
                and old.get("card") == card and old.get("plan") == plan):
            lines[i] = json.dumps(row, sort_keys=True)
            hit = True
    if hit:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".ship-runs-")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    return hit


def run_issues(card, root, state_file, env):
    """`[{"title", "state"}]` for the bug-report cards this run filed: the
    cards whose `issue.from_card` is the run's card (named by id, or by the
    title `--card` carries). `[]` when the state cannot be read or none match."""
    state, _reason = read_state(state_file, env)
    board = state.get("board") if isinstance(state, dict) else None
    cards = board.get("cards") if isinstance(board, dict) else None
    if not isinstance(cards, list):
        return []
    ids = {card} if card else set()
    for row in cards:
        if isinstance(row, dict) and card and str(row.get("title") or "") == card:
            ids.add(str(row.get("id") or ""))
    ids.discard("")
    out = []
    for row in cards:
        issue = row.get("issue") if isinstance(row, dict) else None
        if isinstance(issue, dict) and str(issue.get("from_card") or "") in ids:
            out.append({"title": str(row.get("title") or ""),
                        "state": str(issue.get("state") or "")})
    return out


def clamp_title(title):
    title = (title or "").strip()
    if not title.lower().startswith(PREFIX.lower()):
        title = PREFIX + title
    return title[:TITLE_LIMIT].rstrip()


def close(args, env, out):
    for spec in args.rule or []:
        ok, finding, rule, detail = check_rule(spec)
        if ok:
            out("RULE ok: %s => %s" % (finding, rule))
        else:
            out("RULE missing: %s => %s (%s)" % (finding, rule, detail))
    checked = [check_rule(s) for s in (args.rule or [])]
    rules = [{"finding": f, "rule": r, "ok": ok} for ok, f, r, _ in checked]

    marker = os.path.join(args.scratch, "friction.json")
    asked = (args.friction or "none").strip()
    has_friction = asked.lower() not in ("", "none")
    friction = {"title": "", "status": "none"}
    prior = None
    if os.path.exists(marker):
        try:
            with open(marker, "r", encoding="utf-8") as fh:
                prior = json.load(fh)
        except (OSError, ValueError):
            prior = {}
        if not isinstance(prior, dict):
            prior = {}
        if prior.get("status") == "unknown":
            prior = None  # the board could not be read then: try again
    if prior is not None:
        friction = {"title": str(prior.get("title") or ""),
                    "status": str(prior.get("status") or "none")}
        if has_friction:
            out("FRICTION already: %s" % friction["title"])
    elif has_friction:
        title = clamp_title(asked)
        verdict = dedup(title, args.root, args.state_file, env)
        if verdict == "NEW":
            friction = {"title": title, "status": "new"}
            out("FRICTION NEW: %s" % title)
        elif verdict.startswith("DUPLICATE: "):
            friction = {"title": title, "status": "duplicate"}
            out("FRICTION DUPLICATE: %s" % verdict[len("DUPLICATE: "):])
        else:
            friction = {"title": title, "status": "unknown"}
            out("FRICTION unknown: %s" % verdict.replace("UNKNOWN: ", "", 1))
        try:
            with open(marker, "w", encoding="utf-8") as fh:
                json.dump(friction, fh)
        except OSError:
            pass
    else:
        out("FRICTION none")

    run_marker = os.path.join(args.scratch, "run.json")
    at = int(time.time())
    try:
        with open(run_marker, "r", encoding="utf-8") as fh:
            at = int(json.load(fh)["at"])
        again = True
    except (OSError, ValueError, KeyError, TypeError):
        again = False

    dispatches, attempts = fold_ledger(args.scratch)
    # The two figures the card's handoff report copies, from the one fold the
    # row below is written from: repair rounds are the dispatches after the
    # first; gate attempts are the test-gate runs, a different count.
    out("TALLY repairs=%d gate_attempts=%d" % (
        max(0, sum(dispatches.values()) - dispatches.get("initial", 0)),
        sum(attempts.values())))
    check = (args.check_file or "none").strip()
    row = {
        "v": 1,
        "at": at,
        "root": _real(args.root) if args.root else default_root(),
        "project": _real(args.root) if args.root else project_root(),
        "card": args.card,
        "plan": args.plan,
        "dispatches": dispatches,
        "gate_attempts": attempts,
        "gate_seconds": fold_seconds(args.scratch),
        "pre_existing": _count_lines(os.path.join(args.scratch, "pre-existing.txt")),
        "in_flight": _count_lines(os.path.join(args.scratch, "in-flight.txt")),
        "verify": args.verify,
        "audit": args.audit,
        "integration": args.integration,
        "security": args.security,
        "closed": str(args.closed).lower() == "yes",
        "check_file": check.lower() not in ("", "none"),
        "friction": friction,
        "rules": rules,
        "issues": run_issues(args.card, args.root, args.state_file, env),
    }
    failed, dropped = fold_failed(args.scratch)
    if failed is not None:
        row["failed_tests"] = failed
        if dropped:
            row["failed_tests_dropped"] = dropped
    try:
        row["tests_added"] = tests_added(args.scratch, args.root)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass  # not recorded
    proven = test_proof(args.scratch)
    if proven is not None:
        row["test_proof"] = proven
    path = ship_runs_path(env)
    try:
        if not (again and replace_row(path, at, args.card, args.plan, row)):
            append_row(path, row)
        try:
            with open(run_marker, "w", encoding="utf-8") as fh:
                json.dump({"at": at}, fh)
        except OSError:
            pass
        out("RECORDED %s" % path)
    except (OSError, ValueError) as exc:
        out("RECORDED failed: %s" % (str(exc) or exc.__class__.__name__))


def build_parser():
    ap = argparse.ArgumentParser(prog="loop.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    d = sub.add_parser("dedup", help="is a title already on the board?")
    d.add_argument("--title", required=True)
    d.add_argument("--root")
    d.add_argument("--state-file")
    d.add_argument("--columns", help="only these column_name values count, "
                   "comma-separated (default: every column)")
    t = sub.add_parser("tests-added", help="count the tests this run added")
    t.add_argument("--scratch", required=True)
    t.add_argument("--root")
    c = sub.add_parser("close", help="record the run: rules, friction, ledger row")
    c.add_argument("--scratch", required=True)
    c.add_argument("--card", default="")
    c.add_argument("--plan", default="")
    c.add_argument("--friction", default="none")
    c.add_argument("--rule", action="append")
    c.add_argument("--verify", default="")
    c.add_argument("--audit", default="skipped")
    c.add_argument("--integration", default="none")
    c.add_argument("--security", default="none")
    c.add_argument("--closed", default="no")
    c.add_argument("--check-file", default="none")
    c.add_argument("--state-file")
    c.add_argument("--root")
    return ap


def main(argv=None, env=None, out=print):
    env = os.environ if env is None else env
    try:
        ap = build_parser()
        try:
            args = ap.parse_args(argv)
        except SystemExit:
            return 0
        if args.cmd == "dedup":
            cols = [c.strip().lower() for c in (args.columns or "").split(",")
                    if c.strip()]
            out(dedup(args.title, args.root, args.state_file, env, cols))
        elif args.cmd == "tests-added":
            out(tests_added_line(args.scratch, args.root))
        elif args.cmd == "close":
            close(args, env, out)
        else:
            ap.print_help()
    except Exception as exc:  # the helper never fails its caller
        out("ERROR: %s" % (str(exc) or exc.__class__.__name__))
    return 0


if __name__ == "__main__":
    sys.exit(main())
