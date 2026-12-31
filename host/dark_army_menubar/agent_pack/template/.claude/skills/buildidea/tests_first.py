"""Tests first: the one rule for what a test file is, and the red-run record.

This file lives in THREE places and they must stay byte-identical: here (the
daemon imports `is_test_path`, so the Done card's file order and the record
use one rule), `.claude/skills/buildidea/tests_first.py` (Dark Army's own
runs) and the agent pack's template copy. Edit this file and copy it over the
other two; never edit a copy. `host/tests/test_tests_first.py` pins all three.

Pure standard library, so it runs under any project's own `python3` (3.9
included). It carries no double-brace placeholder, because the pack renderer
substitutes those in every template file.

A restarted card may hold product files an earlier run left
(`pre-ship-inherited.txt`, written by `gate.sh snapshot`): no test can be
shown to have failed before those, and the record says so (`inherited`).

`read_run` is the one reader of a test runner's output (pytest, XCTest,
Swift Testing, Node, Vitest, Blood) and `list_tests` the one reader of the
tests a file holds; `proof.py` uses both. A red run that broke before a test
ran (a collection, import or compile error) is recorded as *never ran*, not as
red, and the record names the tests that failed, that were already green and
that never ran, where the runner prints names.

The CLI (`red`, `none`, `check`) is the implementer's and the verifier's
helper: the implementer runs the plan's tests before any product code and
saves a record that they failed; the verifier reads the record. The line it
prints is a report, never a gate.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime

RECORD_NAME = "tests-first.json"
LOG_NAME = "tests-first-red.log"
BASELINE_NAME = "pre-ship-status.txt"
INHERITED_NAME = "pre-ship-inherited.txt"
RECORD_VERSION = 1
RED_TIMEOUT_SECONDS = 1800
MIN_REASON = 10
TAIL_LINES = 20

_TEST_DIRS = ("tests", "test", "__tests__", "spec", "specs")
_TEST_NAMES = ("test_*.py", "*_test.py", "conftest.py", "*_test.go",
               "*Tests.swift", "*Test.swift", "*_tests.blood", "*_test.blood")
_JS_EXTS = ("js", "jsx", "ts", "tsx", "mjs", "cjs")
#: A shell that stopped on the command itself: `bash: line 1: syntax error …`.
_SHELL_ERROR = re.compile(
    r"^\S*(?:sh|bash|zsh): .*(?:syntax error|parse error|command not found)", re.M)
_NOT_PRODUCT = ("plans/", "manual-check/")


def is_test_path(path) -> bool:
    """Whether `path` (repo-relative, `/`-separated) is a test file."""
    parts = [p for p in str(path or "").split("/") if p]
    if not parts:
        return False
    for folder in parts[:-1]:
        if folder in _TEST_DIRS or folder.endswith("Tests"):
            return True
    name = parts[-1]
    for pattern in _TEST_NAMES:
        if fnmatch.fnmatchcase(name, pattern):
            return True
    pieces = name.split(".")
    if len(pieces) >= 3 and pieces[-1] in _JS_EXTS \
            and pieces[-2] in ("test", "spec"):
        return True
    return False


# --- the runners' output -------------------------------------------------------

#: A red test that could not start is not one that failed its own check.
_CANNOT_START = re.compile(
    r"^(?:E\s+)?(?:ImportError|ModuleNotFoundError|AttributeError|NameError|"
    r"SyntaxError|IndentationError|UnboundLocalError|ReferenceError|"
    r"FixtureLookupError)\b"
    r"|TypeError\b.*(?:unexpected keyword argument|positional argument)"
    r"|is not a function|is not defined|ERR_MODULE_NOT_FOUND|Cannot find module")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_PY_LINE = re.compile(r"^(PASSED|FAILED|ERROR) (.+?)(?: - (.*))?$")
_PY_VERBOSE = re.compile(r"^(\S+::\S+) (PASSED|FAILED|ERROR)\b")
_PY_COUNT = re.compile(r"\b(\d+) (passed|failed|errors?)\b.* in [\d.]+s")
_PY_TRACE = re.compile(r"^(?:ModuleNotFoundError|ImportError|SyntaxError):", re.M)
_XCTEST = re.compile(r"^Test Case '-\[(?:\w+\.)?(\w+) (\w+)\]' (passed|failed)")
_SWIFT_TESTING = re.compile(
    r'^\S+ Test (?:"([^"]+)"|(\w+)\(.*?\))(?: with \d+ test cases?)? '
    r"(passed|failed) after")
_SWIFT_BROKE = re.compile(
    r"^.+:\d+:\d+: error: |^error: (?:Build failed|fatalError)"
    r"|\*\* (?:TEST )?BUILD FAILED \*\*", re.M)
_NODE = re.compile(r"^\s*([\u2714\u2716]) (.+?) \([\d.]+ms\)(?: #.*)?$")
_TAP = re.compile(r"^\s*(not ok|ok) \d+ - (.+?)(?: # .*)?$")
_VITEST = re.compile(
    r"^\s*([\u2713\u00d7])\s+(\S+\.[cm]?[jt]sx?) > (.+?)(?:\s+[\d.]+m?s)?$")
_VITEST_FAIL = re.compile(r"^\s*FAIL\s+(\S+\.[cm]?[jt]sx?) > (.+?)(?:\s+[\d.]+m?s)?$")
_BLOOD_TEST = re.compile(r"^(\S+?\..+?) \(depth \d+, \w+\)(?: \w+)?$")
_BLOOD_SUM = re.compile(
    r"^(?:ok )?listed=\d+ picked=\d+ executed=\d+ passed=(\d+) failed=(\d+) "
    r"skipped=\d+ refused=(\d+)")


def _tap_error(lines, at) -> str:
    """The `error:` of the YAML block under a TAP `not ok` line."""
    for i in range(at + 2, len(lines)):
        line = lines[i].strip()
        if line == "...":
            break
        if line.startswith("error:"):
            value = line[len("error:"):].strip()
            if value in ("|", "|-", ">", ">-") and i + 1 < len(lines):
                value = lines[i + 1].strip()
            return value.strip("'\"")
    return ""


def read_run(output) -> dict:
    """What a test run's output says.

    `failed` (by the test's own check), `never_ran` (could not start) and
    `passed` (`None` where the runner prints no names) hold the runner's own
    names; `broke` says the run broke before a test ran; `ran` is how many
    ran, `None` when unknown; `readable` is false for output nobody here
    knows."""
    lines = _ANSI.sub("", str(output or "")).splitlines()
    text = "\n".join(lines)
    failed, passed, never = {}, {}, {}
    broke = readable = nameless = False
    blood = None
    node_word = ""

    def red(name, message):
        if _CANNOT_START.search(message.strip()):
            failed.pop(name, None)
            never[name] = True
        elif name not in never:
            failed[name] = True

    for i, line in enumerate(lines):
        after = lines[i + 1].strip() if i + 1 < len(lines) else ""
        m = _PY_LINE.match(line)
        if m and ("::" in m.group(2) or m.group(2).endswith(".py")):
            readable = True
            word, name, message = m.group(1), m.group(2), m.group(3) or ""
            if word == "PASSED":
                passed[name] = True
            elif "::" not in name:
                broke = True
            elif word == "ERROR":
                never[name] = True
            else:
                red(name, message)
            continue
        m = _PY_VERBOSE.match(line)
        if m:
            readable = True
            if m.group(2) == "PASSED":
                passed[m.group(1)] = True
            continue
        counts = _PY_COUNT.search(line)
        if counts:
            readable = True
            if counts.group(2) == "passed" or " passed" in line:
                nameless = True
        if "error during collection" in line or "errors during collection" in line:
            readable = broke = True
        m = _XCTEST.match(line)
        if m:
            readable = True
            name = "%s.%s" % (m.group(1), m.group(2))
            if m.group(3) == "passed":
                passed[name] = True
            else:
                failed[name] = True
            continue
        m = _SWIFT_TESTING.match(line)
        if m:
            readable = True
            name = m.group(1) or m.group(2)
            (passed if m.group(3) == "passed" else failed)[name] = True
            continue
        m = _NODE.match(line) or _TAP.match(line)
        if m:
            readable = True
            node_word, name = m.group(1), m.group(2)
            if re.search(r"\.[cm]?[jt]sx?$", name) and node_word != "ok":
                continue  # a whole file that failed to load
            if node_word in ("\u2714", "ok"):
                passed[name] = True
            else:
                red(name, _tap_error(lines, i) if after == "---" else after)
            continue
        m = _VITEST.match(line) or _VITEST_FAIL.match(line)
        if m:
            readable = True
            groups = m.groups()
            path, name = groups[-2], groups[-1]
            full = "%s::%s" % (path, name)
            if len(groups) == 3 and groups[0] == "\u2713":
                passed[full] = True
            else:
                red(full, after.lstrip("\u2192 "))
            continue
        if re.search(r"Failed Suites \d+|^\s*(?:Test Files|Tests)\s+\d+ ", line):
            readable = True
            if "Failed Suites" in line:
                broke = True
            elif re.search(r"\d+ passed", line):
                nameless = True
        m = _BLOOD_TEST.match(line)
        if m and after.startswith("fail"):
            failed[m.group(1)] = True
            continue
        m = _BLOOD_SUM.match(line)
        if m:
            readable = True
            done = int(m.group(1)) + int(m.group(2))
            blood = max(blood or 0, done)
            if int(m.group(3)) and not done:
                broke = True
    nothing = not (failed or passed or never)
    if nothing and blood is None:
        if _PY_TRACE.search(text) or _SWIFT_BROKE.search(text) \
                or "ERR_MODULE_NOT_FOUND" in text:
            readable = broke = True
    elif "ERR_MODULE_NOT_FOUND" in text and node_word:
        broke = broke or not (failed or passed)
    names = list(passed)
    if blood is not None or (nameless and not passed):
        names = None
    ran = blood if blood is not None else len(failed) + len(passed) or None
    return {"failed": list(failed), "passed": names, "never_ran": list(never),
            "broke": broke, "readable": readable, "ran": ran}


def short_name(test) -> str:
    """A test's own name out of a runner's id: no path, class or parameters."""
    name = str(test)
    if ".py::" in name:
        # Parameters may hold anything, `::` and ` - ` too.
        return name.split("[", 1)[0].split("::")[-1]
    name = name.split("::")[-1]
    return re.sub(r"\[.*\]$", "", name)


# --- the tests a file holds ----------------------------------------------------

_SWIFT_TEST = re.compile(
    r'@Test(?:\s*\(\s*(?:"(?P<shown>[^"]*)")?[^\n]*?\))?[\s\w]*?\bfunc\s+(?P<a>\w+)'
    r"|\bfunc\s+(?P<b>test\w*)\s*[(<]")
_JS_TEST = re.compile(
    r"^[ \t]*(?:it|test)(?:\.(?:only|skip|concurrent|each\([^\n]*?\)))?\(\s*"
    r"(?P<q>['\"`])(?P<name>(?:\\.|(?!(?P=q)).)*)(?P=q)", re.M)
_BLOOD_NAME = re.compile(r'^test "(?P<name>(?:\\.|[^"\\])*)"', re.M)


def _slices(text, matches, name_of):
    """`{name: the text from that test to the next one}`."""
    found = {}
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        found[name_of(m)] = text[m.start():end].rstrip()
    return found


def list_tests(path, text) -> dict:
    """`{name: body}` for every test in a Python, Swift, JavaScript or Blood
    test file; `{}` for any other file."""
    ext = str(path).rsplit(".", 1)[-1]
    if ext == "py":
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return _slices(text, list(re.finditer(
                r"^[ \t]*(?:async )?def (test_\w+)", text, re.M)),
                lambda m: m.group(1))
        lines = text.split("\n")
        found = {}

        def walk(body, prefix):
            for node in body:
                if isinstance(node, ast.ClassDef):
                    walk(node.body, prefix + node.name + "::")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        and node.name.startswith("test_"):
                    first = min([node.lineno] + [d.lineno for d in
                                                 node.decorator_list])
                    found[prefix + node.name] = "\n".join(
                        lines[first - 1:node.end_lineno])
        walk(tree.body, "")
        return found
    if ext == "swift":
        return _slices(text, list(_SWIFT_TEST.finditer(text)),
                       lambda m: m.group("shown") or m.group("a") or m.group("b"))
    if ext in _JS_EXTS:
        return _slices(text, list(_JS_TEST.finditer(text)),
                       lambda m: m.group("name"))
    if ext == "blood":
        return _slices(text, list(_BLOOD_NAME.finditer(text)),
                       lambda m: m.group("name"))
    return {}


# --- git and files -------------------------------------------------------------

def _git(root, *args) -> str:
    try:
        done = subprocess.run(['git', '-C', root] + list(args),
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout if done.returncode == 0 else ""


def _root(given) -> str:
    if given:
        return os.path.abspath(given)
    top = _git(os.getcwd(), "rev-parse", "--show-toplevel").strip()
    return top or os.getcwd()


def _baseline_paths(scratch) -> set:
    paths = set()
    try:
        with open(os.path.join(scratch, BASELINE_NAME), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return paths
    for line in lines:
        text = line[3:] if len(line) > 3 else ""
        if " -> " in text:
            text = text.split(" -> ", 1)[1]
        text = text.strip().strip('"')
        if text:
            paths.add(text)
    return paths


def file_digest(root, path) -> str:
    """A file's fingerprint, or `absent`; a link is its target, a nested
    repository `dir`."""
    full = os.path.join(root, path)
    try:
        if os.path.islink(full):
            data = os.fsencode(os.readlink(full))
        elif os.path.isdir(full):
            return "dir"
        elif not os.path.exists(full):
            return "absent"
        else:
            with open(full, "rb") as fh:
                data = fh.read()
    except OSError:
        return "unreadable"
    return hashlib.sha256(data).hexdigest()


def _inherited(scratch) -> dict:
    """`{path: fingerprint}` of what an earlier run of this card left."""
    found = {}
    try:
        with open(os.path.join(scratch, INHERITED_NAME), encoding="utf-8",
                  errors="surrogateescape") as fh:
            lines = fh.read().split("\n")
    except OSError:
        return found
    for line in lines:
        digest, gap, path = line.partition("  ")
        if gap and path:
            found[path] = digest
    return found


def _left_as_inherited(root, scratch) -> list:
    """The inherited files nothing has changed since, when a product file is
    among them; else nothing, so tests the earlier run wrote before any
    product code still count."""
    left = sorted(p for p, digest in _inherited(scratch).items()
                  if not p.startswith(_NOT_PRODUCT)
                  and file_digest(root, p) == digest)
    return left if any(not is_test_path(p) for p in left) else []


def _changed_paths(root, scratch) -> list:
    found = set()
    for out in (_git(root, "diff", "-z", "--name-only", "HEAD"),
                _git(root, "ls-files", "-z", "--others", "--exclude-standard")):
        found.update(p for p in out.split("\0") if p)
    return sorted((found - _baseline_paths(scratch)) | set(_inherited(scratch)))


def _digest(root, tests) -> str:
    h = hashlib.sha256()
    for path in tests:
        h.update(path.encode("utf-8"))
        h.update(b"\0")
        try:
            with open(os.path.join(root, path), "rb") as fh:
                h.update(fh.read())
        except OSError:
            pass
        h.update(b"\0")
    return h.hexdigest()[:16]


def _new_tests(root, tests) -> list:
    """The names of the tests the changed test files hold and `HEAD` did not."""
    found = []
    for path in tests:
        try:
            with open(os.path.join(root, path), encoding="utf-8",
                      errors="replace") as fh:
                now = list_tests(path, fh.read())
        except OSError:
            continue
        was = list_tests(path, _git(root, "show", "HEAD:" + path))
        found += [short_name(name) for name in now if name not in was]
    return found


def _with_names(argv) -> list:
    """A pytest run asked to name what passed (`-rA`); any other as given."""
    if any(os.path.basename(word) == "pytest" for word in argv):
        return list(argv) + ["-rA"]
    return list(argv)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _write_record(scratch, record) -> None:
    os.makedirs(scratch, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tests-first-", dir=scratch)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, os.path.join(scratch, RECORD_NAME))
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _record_path(scratch) -> str:
    return os.path.join(scratch, RECORD_NAME)


# --- red and none ----------------------------------------------------------------

def cmd_red(args) -> int:
    scratch = args.scratch
    if os.path.exists(_record_path(scratch)):
        print("TESTS-FIRST: refused - already recorded; a re-dispatch keeps "
              "the first record")
        return 2
    argv = list(args.argv)
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        print("TESTS-FIRST: refused - no test command after --")
        return 2
    root = _root(args.root)
    left = _left_as_inherited(root, scratch)
    changed = [p for p in _changed_paths(root, scratch) if p not in left]
    tests = sorted(p for p in changed if is_test_path(p))
    others = sorted(p for p in changed if not is_test_path(p)
                    and not p.startswith(_NOT_PRODUCT))
    if not tests:
        print("TESTS-FIRST: refused - no test file has changed; write the "
              "plan's tests first")
        return 3
    os.makedirs(scratch, exist_ok=True)
    log = os.path.abspath(os.path.join(scratch, LOG_NAME))
    timeout = RED_TIMEOUT_SECONDS
    try:
        timeout = float(os.environ.get("TESTS_FIRST_TIMEOUT") or timeout)
    except ValueError:
        pass
    never = ""
    try:
        done = subprocess.run(_with_names(argv), capture_output=True, text=True,
                              timeout=timeout,
                              env=dict(os.environ, COLUMNS="1000"))
        code, output = done.returncode, (done.stdout or "") + (done.stderr or "")
        if "No module named pytest" in output:
            never = "the test runner is not installed"
        elif code in (126, 127) or _SHELL_ERROR.search(output):
            never = "the shell could not run the command"
        elif code in (4, 5) and any("pytest" in word for word in argv):
            never = "pytest found no test to run (a wrong path or folder)"
    except subprocess.TimeoutExpired:
        code, output = 124, "timed out after %s s\n" % timeout
        never = "the command timed out"
    except OSError as exc:
        code, output = 127, "could not run %s: %s\n" % (argv[0], exc)
        never = "the command could not be run"
    with open(log, "w", encoding="utf-8") as fh:
        fh.write(output)
    if never:
        print("TESTS-FIRST: refused - %s, so no test ran; fix the command"
              % never)
        return 5
    if code == 0:
        print("TESTS-FIRST: refused - the new tests already pass, so they do "
              "not test the change yet")
        return 4
    cwd = os.path.relpath(os.getcwd(), root)
    read = read_run(output)
    new = _new_tests(root, tests)
    failed = [short_name(n) for n in read["failed"]]
    never_ran = [short_name(n) for n in read["never_ran"]]
    green = [n for n in new
             if n in {short_name(p) for p in read["passed"] or []}]
    broke = not failed and (read["broke"] or bool(never_ran))
    if broke and read["broke"]:
        never_ran = sorted(set(never_ran) | set(new))
    record = {
        "v": RECORD_VERSION, "kind": "red", "at": _now(),
        "head": _git(root, "rev-parse", "HEAD").strip(),
        "cwd": cwd, "command": argv, "exit": code, "log": log,
        "tests": tests, "tests_digest": _digest(root, tests),
        "others": others, "tail": output.splitlines()[-TAIL_LINES:],
        "reason": "", "failed": sorted(set(failed)),
        "already_green": sorted(set(green)),
        "never_ran": sorted(set(never_ran)), "broke": broke,
        "test_files": {path: file_digest(root, path) for path in tests},
    }
    if left:
        record["inherited"] = left
    _write_record(scratch, record)
    if broke:
        print("TESTS-FIRST: never ran - %d test file(s) could not start (exit "
              "%d), which is not red; write the smallest stub, or let the "
              "proof decide" % (len(tests), code))
        return 0
    notes = ""
    if record["already_green"]:
        notes += "; already green: %s" % ", ".join(record["already_green"])
    if record["never_ran"]:
        notes += "; never ran: %s" % ", ".join(record["never_ran"])
    print("TESTS-FIRST: recorded - %d test file(s) red (exit %d)%s"
          % (len(tests), code, notes))
    return 0


def cmd_none(args) -> int:
    reason = " ".join(str(args.reason or "").split())
    if os.path.exists(_record_path(args.scratch)):
        print("TESTS-FIRST: refused - already recorded")
        return 2
    if len(reason) < MIN_REASON:
        print("TESTS-FIRST: refused - the reason must be at least %d "
              "characters" % MIN_REASON)
        return 2
    root = _root(args.root)
    left = [p for p in _left_as_inherited(root, args.scratch)
            if not is_test_path(p)]
    record = {
        "v": RECORD_VERSION, "kind": "inherited" if left else "none",
        "at": _now(),
        "head": _git(root, "rev-parse", "HEAD").strip(),
        "cwd": os.path.relpath(os.getcwd(), root), "command": [], "exit": 0,
        "log": "", "tests": [], "tests_digest": "", "others": [], "tail": [],
        "reason": reason,
    }
    if left:
        record["inherited"] = left
    _write_record(args.scratch, record)
    if left:
        print("TESTS-FIRST: inherited - %d product file(s) from an earlier "
              "run; %s" % (len(left), reason))
    else:
        print("TESTS-FIRST: none - %s" % reason)
    return 0


# --- check -----------------------------------------------------------------------

def _plan_paths(plan) -> set:
    named = set()
    if not plan:
        return named
    try:
        with open(plan, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return named
    inside = False
    for line in lines:
        if line.startswith("## "):
            title = line[3:].strip().lower()
            inside = title in ("files to change", "new files")
            continue
        if inside:
            for found in re.findall(r"`([^`]+)`", line):
                named.add(found.strip())
    return named


def _field(record, key, default):
    value = record.get(key, default)
    return value if isinstance(value, type(default)) else default


def _inherited_line(record) -> str:
    count = len([p for p in _field(record, "inherited", [])
                 if not is_test_path(p)])
    return ("TESTS-FIRST: inherited — %d product file(s) were already here "
            "from an earlier run, so red-before cannot be shown for them"
            % count)


def cmd_check(args) -> int:
    path = _record_path(args.scratch)
    if not os.path.exists(path):
        print("TESTS-FIRST: not-recorded")
        return 1
    try:
        with open(path, encoding="utf-8") as fh:
            record = json.load(fh)
    except (OSError, ValueError) as exc:
        print("TESTS-FIRST: invalid — unreadable record (%s)" % exc)
        return 2
    if not isinstance(record, dict) or record.get("v") != RECORD_VERSION:
        print("TESTS-FIRST: invalid — unknown record version")
        return 2
    kind = record.get("kind")
    if kind == "none":
        print("TESTS-FIRST: none — %s" % _field(record, "reason", ""))
        return 0
    if kind == "inherited":
        print(_inherited_line(record))
        return 0
    if kind != "red":
        print("TESTS-FIRST: invalid — unknown record kind")
        return 2
    root = _root(args.root)
    tests = [str(t) for t in _field(record, "tests", [])]
    for test in tests:
        if not os.path.exists(os.path.join(root, test)):
            print("TESTS-FIRST: invalid — a test written first was "
                  "removed: %s" % test)
            return 2
    others = [str(o) for o in _field(record, "others", [])]
    planned = _plan_paths(args.plan)
    first = [o for o in others if o in planned]
    unplanned = [o for o in others if o not in planned]
    at = _field(record, "at", "")
    code = record.get("exit")
    if first:
        print("TESTS-FIRST: not-first — %s" % ", ".join(first))
    elif record.get("broke") is True:
        print("TESTS-FIRST: never-ran — %d test file(s) could not start (exit "
              "%s) at %s; nothing was shown red" % (len(tests), code, at))
    elif _field(record, "inherited", []):
        print("%s ; %d new test file(s) failed first"
              % (_inherited_line(record), len(tests)))
    else:
        print("TESTS-FIRST: red-before — %d test file(s) failed (exit %s) "
              "at %s; no planned file had changed" % (len(tests), code, at))
    for test in tests:
        print("TESTS: %s" % test)
    was = _field(record, "test_files", {})
    changed = [t for t in tests if t in was and file_digest(root, t) != was[t]]
    if changed:
        print("CHANGED SINCE: %s" % ", ".join(changed))
    for key, label in (("already_green", "ALREADY GREEN"),
                       ("never_ran", "NEVER RAN")):
        names = [str(n) for n in _field(record, key, [])]
        if names:
            print("%s: %s" % (label, ", ".join(names)))
    command = [str(c) for c in _field(record, "command", [])]
    print("RERUN: cd %s && %s" % (shlex.quote(_field(record, "cwd", ".") or "."),
                                  " ".join(shlex.quote(c) for c in command)))
    if unplanned:
        print("ALSO DIRTY (not in the plan): %s" % ", ".join(unplanned))
    return 0


# --- entry -----------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tests_first.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    red = sub.add_parser("red")
    red.add_argument("--scratch", required=True)
    red.add_argument("--root", default="")
    red.add_argument("argv", nargs=argparse.REMAINDER)
    none = sub.add_parser("none")
    none.add_argument("--scratch", required=True)
    none.add_argument("--root", default="")
    none.add_argument("--reason", required=True)
    check = sub.add_parser("check")
    check.add_argument("--scratch", required=True)
    check.add_argument("--root", default="")
    check.add_argument("--plan", default="")
    args = parser.parse_args(argv)
    return {"red": cmd_red, "none": cmd_none, "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
