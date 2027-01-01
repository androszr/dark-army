#!/usr/bin/env python3
"""promises.py - a plan's acceptance commands, run by a program.

    promises.py run --plan <p> --scratch <dir> [--closing] [--dispatch <n>]
    promises.py proof --scratch <dir> --fault <#> -- <command>

Every row is PASS, FAIL, JUDGE (ran, a reader decides), HAND (not run, or
could not be told), MANUAL or AT THE FULL RUN. Every doubt ends in JUDGE or
HAND. A command is split into words and never handed to a shell; only the
shapes below are run. The standing rows (the touched tests, or a project's
gates) follow the plan's. A command it runs cannot start `run` on the same
checkout again.

Exit 0 no FAIL, 1 a FAIL, 2 unreadable plan, usage or a crash, 3 the tree
moved.
Stdlib only, Python 3.9.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

PASS, FAIL, JUDGE, HAND = "PASS", "FAIL", "JUDGE", "HAND"
MANUAL, FULL = "MANUAL", "AT THE FULL RUN"
TIMEOUT = 600
KEY_FOLDERS = (".dark-army", ".bob-companion")
PLAIN = {"grep", "test", "cmp", "ls", "wc", "head", "tail", "sort", "uniq"}
VENV_PROGRAMS = {"pytest", "ruff", "python"}

# The flags each program may carry: (short, short taking a value, long, long
# taking a value). Anything else is a doubt, and a doubt is HAND.
def spec(short="", valued="", long="", long_valued=""):
    return set(short), set(valued), set(long.split()), set(long_valued.split())


GREP = spec("cnqlLivwxEFGHhosrIaz", "efmABC",
            "count quiet line-number recursive ignore-case",
            "include exclude exclude-dir regexp file")
FLAGS = {
    "grep": GREP,
    "cmp": spec("lsx"),
    "ls": spec("1aAlRdhtrSF"),
    "wc": spec("lwcm"),
    "head": spec("q", "nc"),
    "tail": spec("qr", "nc"),
    "sort": spec("nrufbhVgs", "kt"),
    "uniq": spec("cdui"),
    "pytest": spec("qvxs", "kmnpr", "collect-only co no-header quiet verbose",
                   "maxfail tb deselect ignore"),
    "ruff": spec("q", "", "check diff no-fix quiet statistics no-cache",
                 "select ignore output-format"),
    "cargo": spec("q", "p", "workspace all-targets quiet release all-features",
                  "manifest-path package"),
    "swift": spec("", "c", "build-tests skip-build",
                  "package-path filter configuration"),
}
_DIFF = "name-only name-status stat numstat shortstat no-color no-renames"
GIT = {
    "diff": spec("wb", "U", _DIFF + " cached staged exit-code quiet check",
                 "diff-filter unified"),
    "log": spec("p", "nSG",
                _DIFF + " oneline reverse no-merges merges first-parent",
                "diff-filter format pretty since max-count grep"),
    "show": spec("s", "", _DIFF + " oneline no-patch", "format pretty"),
    "status": spec("sbz", "", "porcelain short branch", "porcelain"),
    "ls-files": spec("omdcz", "", "others exclude-standard modified deleted "
                     "cached error-unmatch"),
    "grep": spec("nclLiwEFqhHoIv", "efmABC", "count quiet line-number "
                 "files-with-matches cached", "regexp"),
    "rev-parse": spec("q", "", "show-toplevel abbrev-ref short verify quiet "
                      "is-inside-work-tree", "short"),
    "merge-base": spec("", "", "is-ancestor"),
    "check-ignore": spec("qv", "", "quiet verbose"),
}
# Values that are patterns or words, never files.
NOT_A_PATH = {"e", "regexp", "S", "G", "grep", "format", "pretty", "k", "m",
              "select", "filter"}
GATE_READS = {"venv", "digest", "fingerprint", "reuse", "lane", "phone",
              "touched"}
NPM_WORDS = {"test", "lint", "typecheck", "check", "build"}
SHIPPING = re.compile(r"deploy|publish|release|install|push|upload", re.I)
MERGE_BASE = "$(git merge-base main HEAD)"
# Set on every command run here; `run` refuses the checkout it names.
INSIDE = "PROMISES_INSIDE"
# These read more words out of a file named `@file`, past the flag list.
TAKE_ARGS_FILES = {"pytest", "ruff", "swift", "cargo"}
# A repository script held to its reading forms: (words one of which must be
# there, words none of which may be).
READING_ONLY = {
    "ci_rerun_dropped.py": ({"--status", "--dry-run"}, set()),
    "full_run.py": ({"green"}, {"run"}),
    "landing_check.py": (set(), set()),
}
# compileall's flags that take the next word.
COMPILE_VALUED = {"-d", "-s", "-p", "-x", "-i", "-j", "-o", "-e", "-r",
                  "--invalidation-mode", "--hardlink-dupes"}


class Hand(Exception):
    """This program does not run the line; a checker does."""


# ---------------------------------------------------------------- reading

def criteria(text):
    """The items under `## Acceptance criteria`, continuation lines joined."""
    items, inside, current = [], False, None
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.strip() == "## Acceptance criteria"
            current = None
            continue
        if not inside:
            continue
        match = re.match(r"^- \[[ xX]\] (.*)$", line)
        if match:
            current = len(items)
            items.append(match.group(1).strip())
        elif current is not None and line.startswith((" ", "\t")) and line.strip():
            items[current] += " " + line.strip()
        else:
            current = None
    return items


def is_manual(item):
    head = item.split("`", 1)[0]
    return "MANUAL:" in head


def parts_of(item):
    """(command, expectation). No backticked command: (None, None)."""
    lead = re.match(r"^\s*\([^)]*\)", item)
    start = lead.end() if lead and lead.group(0).count("`") % 2 == 0 else 0
    match = re.compile(r"`([^`]+)`").search(item, start)
    if not match:
        return None, None
    after = re.search(r"\bafter:\s*(.*)$", item[match.end():])
    return match.group(1).strip(), after.group(1).strip() if after else None


def second_command(item):
    """Another backticked command between the first and `now:` or `after:`."""
    command = parts_of(item)[0]
    rest = item[item.find("`%s" % command) + len(command) + 2:] if command else ""
    return bool(re.search(r"`[^`]+`", re.split(r"\b(?:now|after):", rest, maxsplit=1)[0]))


def tokens(command):
    """[(connector, words)] for a command made of plain words, `&&` and `|`."""
    out, words, word, join = [], [], None, ""
    i, n = 0, len(command)

    def flush():
        nonlocal word
        if word is not None:
            words.append(word)
        word = None

    def expands(at):
        return command[at] == "`" or (
            command[at] == "$" and at + 1 < n
            and re.match(r"[A-Za-z_({0-9?@*#!-]", command[at + 1]))

    while i < n:
        c = command[i]
        if c == "'":
            end = command.find("'", i + 1)
            if end < 0:
                raise Hand("an unclosed quote")
            word = (word or "") + command[i + 1:end]
            i = end + 1
            continue
        if c == '"':
            word = word or ""
            i += 1
            while i < n and command[i] != '"':
                if command[i] == "\\" and i + 1 < n and command[i + 1] in '"\\$`':
                    word += command[i + 1]
                    i += 2
                    continue
                if expands(i):
                    raise Hand("a shell expansion")
                word += command[i]
                i += 1
            if i >= n:
                raise Hand("an unclosed quote")
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            word = (word or "") + command[i + 1]
            i += 2
            continue
        if c in " \t":
            flush()
        elif command.startswith("&&", i) or (c == "|" and not command.startswith("||", i)):
            flush()
            if not words:
                raise Hand("an empty part")
            out.append((join, words))
            words, join = [], "&&" if c == "&" else "|"
            i += len(join)
            continue
        elif (c in ";<>&|()\n" or expands(i)
              or command.startswith(("$'", '$"'), i)):
            raise Hand("a shell operator or expansion (%s)" % c.strip())
        elif c in "*?[{" and not (c == "[" and word is None):
            raise Hand("a pattern a shell would expand")
        elif c in "~#" and word is None:
            raise Hand("a shell expansion or comment")
        else:
            word = (word or "") + c
        i += 1
    flush()
    if not words:
        raise Hand("an empty part")
    out.append((join, words))
    return out


def inside(path, roots):
    real = os.path.realpath(path)
    return any(real == r or real.startswith(r + os.sep)
               for r in (os.path.realpath(str(x)) for x in roots))


# ---------------------------------------------------------------- allowing

def names_key(text):
    return any(k in text.lower() for k in KEY_FOLDERS)


def check_paths(words, cwd, root, scratch):
    for word in words:
        if word.startswith("-"):
            word = word.split("=", 1)[1] if "=" in word else word[2:]
        if not word:
            continue
        full = os.path.join(str(cwd), os.path.expanduser(word))
        # Where it really lands, links followed: no key folder, by any name.
        parts = os.path.realpath(full).lower().split(os.sep)
        if names_key(word) or any(k in parts for k in KEY_FOLDERS):
            raise Hand("names a key folder")
        if (word.startswith(("/", "~")) or "/" in word or word == ".."
                or os.path.islink(full)):
            if not inside(full, (root, scratch)):
                raise Hand("a path outside the checkout: %s" % word)


def read_flags(args, allowed, numbers=False):
    """(operands, [(flag, value)]) for a command whose every flag is listed."""
    short, valued, long, long_valued = allowed
    operands, values, rest = [], [], list(args)
    while rest:
        arg = rest.pop(0)
        if arg == "--":
            operands += rest
            break
        if arg == "-" or not arg.startswith("-"):
            operands.append(arg)
            continue
        if arg.startswith("--"):
            name, eq, value = arg[2:].partition("=")
            if not eq and name in long:
                values.append((name, None))
            elif name in long_valued and (eq or rest):
                values.append((name, value if eq else rest.pop(0)))
            else:
                raise Hand("a flag that is not on the list: %s" % arg)
            continue
        if numbers and re.match(r"^-\d+$", arg):
            continue
        for at, letter in enumerate(arg[1:], 1):
            if letter in valued:
                value = arg[at + 1:] or (rest.pop(0) if rest else "")
                if not value:
                    raise Hand("a flag with no value: %s" % arg)
                values.append((letter, value))
                break
            if letter not in short:
                raise Hand("a flag that is not on the list: %s" % arg)
            values.append((letter, None))
    return operands, values


def listed(args, allowed, cwd, root, scratch, pattern=False, numbers=False):
    """`read_flags`, with every file it names held inside the checkout. A grep's
    first word is its pattern unless a flag gave one."""
    operands, values = read_flags(args, allowed, numbers)
    paths = operands
    if pattern and not any(f in ("e", "f", "regexp", "file") for f, _ in values):
        paths = operands[1:]
    check_paths(paths + [v for f, v in values
                         if v is not None and f not in NOT_A_PATH],
                cwd, root, scratch)
    return operands, values


def publishes(words):
    if any(SHIPPING.search(w) for w in words):
        raise Hand("a script or argument that may publish")


def bare(words):
    """`python3`'s own switches off the front."""
    rest = list(words)
    while rest and rest[0] in ("-I", "-B", "-u"):
        rest.pop(0)
    return rest


def compiles(args):
    """A `compileall` with no path compiles everything it can import."""
    skip = False
    for word in args:
        if skip:
            skip = False
        elif word.startswith("-"):
            skip = word in COMPILE_VALUED
        else:
            return
    raise Hand("compileall needs a path")


def held_script(name, root):
    """`name` as a file in the checkout, its real path."""
    path = os.path.join(*name)
    if not inside(path, (root,)) or not os.path.isfile(path):
        raise Hand("no such script in the checkout: %s" % name[1])
    return os.path.realpath(path)


def script_of(words, cwd, root):
    """The file `python3` or `node` is asked to run, or a safe module."""
    rest = bare(words[1:])
    if not rest:
        raise Hand("no script")
    if "--" in rest:
        raise Hand("a script handed a command after --")
    if rest[0] == "-m" and words[0] != "node":
        if rest[1:2] and rest[1] in ("compileall", "unittest"):
            publishes(rest[2:])
            if rest[1] == "compileall":
                compiles(rest[2:])
            return
        raise Hand("python -m runs only compileall or unittest")
    if words[0] == "node" and rest[0] == "--test":
        if not rest[1:] or any(w.startswith("-") for w in rest[1:]):
            raise Hand("node --test takes only files")
        for name in rest[1:]:
            held_script((str(cwd), name), root)
        publishes(rest[1:])
        return
    if rest[0].startswith("-"):
        raise Hand("a flag before the script: %s" % rest[0])
    real = held_script((str(cwd), rest[0]), root)
    base = os.path.basename(real)
    if base == "promises.py":
        raise Hand("the promises do not run themselves")
    if base == "proof.py" and rest[1:2] not in (["list"], ["report"], ["figures"]):
        raise Hand("proof.py runs tests, but for list, report and figures")
    if base in READING_ONLY:
        need, never = READING_ONLY[base]
        if not need & set(rest[1:]) or never & set(rest[1:]):
            raise Hand("%s is not run from a plan line in this form" % base)
    if base == "suite_lock.py":
        raise Hand("the suite lock runs what follows it: give it after --")
    if base == "tests_first.py" and rest[1:2] != ["check"]:
        raise Hand("tests_first.py runs what follows it, but for check")
    publishes([os.path.relpath(real, os.path.realpath(str(root)))] + rest[1:])


def allow_git(args, cwd, root, scratch):
    rest = list(args)
    # No `-C`: it moves git away from the folder the paths are checked against.
    while rest[:1] == ["--no-pager"]:
        del rest[0]
    if not rest or rest[0] not in GIT:
        raise Hand("git runs only the reading commands")
    listed(rest[1:], GIT[rest[0]], cwd, root, scratch,
           pattern=rest[0] == "grep", numbers=rest[0] == "log")


def allow(words, cwd, root, scratch):
    """The argv to run for one stage, or `Hand`."""
    program, args = words[0], words[1:]
    if any(names_key(w) for w in words):
        raise Hand("names a key folder")
    if re.match(r"^(\.venv/bin/|(\.\./)?host/\.venv/bin/)", program):
        program = program.rsplit("/", 1)[1]
        if program not in VENV_PROGRAMS:
            raise Hand("an unknown program: %s" % words[0])
    elif "/" in program:
        raise Hand("an unknown program: %s" % program)
    if program in TAKE_ARGS_FILES and any(a.startswith("@") for a in args):
        raise Hand("an @file of more arguments")
    if program == "python":
        script_of(["python"] + args, cwd, root)
        check_paths(args, cwd, root, scratch)
        return [venv_program(program, cwd, root, scratch)] + args
    if program == "pytest":
        _, values = listed(args, FLAGS[program], cwd, root, scratch)
        if any(f == "p" and not v.startswith("no:") for f, v in values):
            raise Hand("pytest may only switch a plugin off")
        return [venv_program(program, cwd, root, scratch)] + args
    if program == "ruff":
        if args[:1] not in (["check"], ["format"]):
            raise Hand("ruff runs only check or format --check")
        _, values = listed(args[1:], FLAGS[program], cwd, root, scratch)
        if args[0] == "format" and not {"check", "diff"} & {f for f, _ in values}:
            raise Hand("ruff would write")
        return [venv_program(program, cwd, root, scratch)] + args
    if program in ("python3", "node"):
        script_of([program] + args, cwd, root)
        check_paths(args, cwd, root, scratch)
    elif program == "test":
        check_paths(args, cwd, root, scratch)
    elif program in PLAIN:
        operands, _ = listed(args, FLAGS[program], cwd, root, scratch,
                             pattern=program == "grep",
                             numbers=program in ("head", "tail"))
        # uniq stops reading flags at its first file: the next word it writes.
        if program == "uniq" and operands and (
                len(operands) > 1 or args[-1] != operands[0]):
            raise Hand("uniq would write")
        if program == "grep":
            args = ["--exclude-dir=%s" % k for k in KEY_FOLDERS] + args
    elif program == "git":
        allow_git(args, cwd, root, scratch)
    elif program == "bash":
        script = os.path.normpath(os.path.join(str(cwd), args[0])) if args else ""
        if (not re.search(r"\.(claude|agents)/skills/buildidea/gate\.sh$", script)
                or not inside(script, (root,))
                or args[1:2] == [] or args[1] not in GATE_READS):
            raise Hand("bash runs only a reading verb of gate.sh")
        check_paths(args, cwd, root, scratch)
    elif program == "swift":
        if args[:1] not in (["build"], ["test"]):
            raise Hand("swift runs only build or test")
        listed(args[1:], FLAGS[program], cwd, root, scratch)
    elif program == "cargo":
        if args[:1] not in (["build"], ["test"], ["check"], ["clippy"]):
            raise Hand("cargo runs only build, test, check or clippy")
        listed(args[1:], FLAGS[program], cwd, root, scratch)
    elif program in ("npm", "pnpm"):
        if args != ["test"] and (
                len(args) != 2 or args[0] != "run"
                or re.split(r"[:._-]", args[1])[0] not in NPM_WORDS
                or SHIPPING.search(args[1])):
            raise Hand("%s runs only a test, lint or build script" % program)
    else:
        raise Hand("an unknown program: %s" % program)
    return [program] + args


def venv_program(name, cwd, root, scratch):
    for folder in (Path(cwd) / ".venv", root / "host" / ".venv", root / ".venv"):
        if (folder / "bin" / name).exists():
            return str(folder / "bin" / name)
    answer = gate(root, scratch, "venv")
    if answer[0] == 0 and answer[1].strip():
        path = Path(answer[1].strip().splitlines()[-1]) / "bin" / name
        if path.exists():
            return str(path)
    raise Hand("no %s in the checkout's environment" % name)


def merge_base(command, root):
    if MERGE_BASE not in command:
        return command
    done = subprocess.run(["git", "-C", str(root), "merge-base", "main", "HEAD"],
                          capture_output=True, text=True)
    if done.returncode != 0:
        raise Hand("no merge base with main")
    return command.replace(MERGE_BASE, done.stdout.strip())


def plan_of(command, root, scratch):
    """The chains to run: [(cwd, [argv, ...])], or `Hand`."""
    if names_key(command):
        raise Hand("names a key folder")
    if re.search(r"<[A-Za-z][A-Za-z0-9 _.|-]*>", command):
        raise Hand("a placeholder to fill in")
    stages = tokens(merge_base(command, root))
    cwd = root
    if stages[0][1][0] == "cd":
        words = stages[0][1]
        if len(words) != 2 or len(stages) < 2 or stages[1][0] != "&&":
            raise Hand("cd stands only first, before &&")
        cwd = root / words[1]
        check_paths(words[1:], root, root, scratch)
        if not inside(cwd, (root,)) or not cwd.is_dir():
            raise Hand("cd leaves the checkout")
        stages = stages[1:]
    chains = []
    for index, (join, words) in enumerate(stages):
        words = unlocked(words)
        argv = allow(words, cwd, root, scratch)
        if index and join == "|":
            chains[-1][1].append(argv)
        else:
            chains.append((cwd, [argv]))
    return chains


def unlocked(words):
    """The command inside the suite lock, however often it is wrapped."""
    while words[:1] == ["python3"]:
        rest = bare(words[1:])
        if not (rest and rest[0].endswith("tools/suite_lock.py")
                and "--" in rest[:-1]):
            break
        words = rest[rest.index("--") + 1:]
    return words


def one_whole(words, cd):
    """`whole_run` for one command standing in folder `cd`."""
    if not words:
        return None
    name = words[0].rsplit("/", 1)[-1]
    if name in ("bash", "sh", "python", "python3"):
        rest = bare(words[1:])
        if rest[:2] == ["-m", "pytest"]:
            words, name = rest[1:], "pytest"
        elif rest and rest[0].rsplit("/", 1)[-1] == "build.sh":
            return ""
        elif rest and rest[0].rsplit("/", 1)[-1] == "panel_tests.py":
            return None if "--only" in rest else "swift" if len(rest) == 1 else ""
    if name == "build.sh":
        return ""
    if name == "xcodebuild":
        only = any(w.startswith(("-only-testing", "-skip-testing")) for w in words)
        return "phone" if "test" in words and not only else ""
    if name == "swift" and words[1:2] == ["test"]:
        if any(w.startswith("--filter") for w in words):
            return None
        rest, folder = words[2:], cd or "."
        if rest[:1] == ["--package-path"] and len(rest) > 1:
            folder, rest = os.path.join(folder, rest[1]), rest[2:]
        elif rest and rest[0].startswith("--package-path="):
            folder, rest = os.path.join(folder, rest[0].split("=", 1)[1]), rest[1:]
        panel = os.path.basename(os.path.normpath(folder)) == "panel"
        return "swift" if panel and not rest else ""
    if name != "pytest":
        return None
    paths, left_out, skip = [], False, False
    for word in words[1:]:
        if skip:
            skip = False
        elif word.startswith(("-k", "-m")):
            return None
        elif word.startswith(("--deselect", "--ignore")):
            left_out, skip = True, "=" not in word
        elif word in ("-n", "-p", "-o", "-c", "-r", "--maxfail", "--tb",
                      "--rootdir"):
            skip = True
        elif not word.startswith("-"):
            paths.append(os.path.normpath(os.path.join(cd, word)))
    everything = {".", "host", "tests", "host/tests"}
    if not set(paths or ["."]) <= everything:
        return None
    return "" if left_out else "pytest-full"


def looked_through(words):
    """The command behind the suite lock, leading `NAME=value` words and the
    gate helper's wrappers. For telling what a line is, never for running it."""
    while True:
        words = unlocked(words)
        if words and re.match(r"^[A-Za-z_]\w*=", words[0]):
            words = words[1:]
        elif (len(words) > 2 and words[0] in ("bash", "sh")
              and words[1].endswith("gate.sh")):
            if words[2] in ("simulator", "simulator-own"):
                words = words[3:]
                words = words[1:] if words[:1] == ["--"] else words
            elif words[2] == "run" and "--" in words:
                words = words[words.index("--") + 1:]
            else:
                return words
        else:
            return words


def whole_run(command):
    """What a command is to a whole suite or app build: the `gate.sh reuse`
    name when it is exactly one; "" when it is one no recorded run can stand
    for; "?" when one hides in a longer command; None for anything narrower."""
    probe = command.replace(MERGE_BASE, "HEAD").replace("$SCRATCH", "scratch")
    try:
        stages = tokens(probe)
    except Hand:
        return None
    cd = ""
    while len(stages) > 1 and stages[0][1][0] == "cd" and len(stages[0][1]) == 2:
        cd, stages = os.path.join(cd, stages[0][1][1]), stages[1:]
    parts = [looked_through(words) for _, words in stages]
    if (len(parts) == 1 and len(parts[0]) == 3
            and parts[0][:2] in (["sh", "-c"], ["bash", "-c"])):
        inner = parts[0][2]
        return whole_run("cd %s && %s" % (shlex.quote(cd), inner) if cd else inner)
    # The panel's suite is written as its build and then its tests.
    if (len(parts) == 2 and stages[1][0] == "&&"
            and parts[0] == ["swift", "build", "--build-tests"]
            and one_whole(parts[1], cd) == "swift"):
        return "swift"
    found = [one_whole(words, cd) for words in parts]
    if len(found) == 1:
        return found[0]
    return "?" if any(name is not None for name in found) else None


# ---------------------------------------------------------------- running

def limit():
    try:
        return float(os.environ.get("PROMISES_TIMEOUT", "") or TIMEOUT)
    except ValueError:
        return TIMEOUT


def gate_path(root):
    for folder in (".claude", ".agents"):
        path = root / folder / "skills" / "buildidea" / "gate.sh"
        if path.is_file():
            return path
    return None


def gate(root, scratch, *argv):
    path = gate_path(root)
    if path is None:
        return 127, ""
    try:
        done = subprocess.run(
            ["bash", str(path), *argv], cwd=str(root), capture_output=True,
            text=True, errors="replace", timeout=limit() if limit() > 60 else 60,
            env=dict(os.environ, SCRATCH=str(scratch)))
    except (OSError, subprocess.TimeoutExpired):
        return 124, ""
    return done.returncode, done.stdout


def one(argv, cwd, stdin, deadline, env):
    """(exit or None when it never finished, stdout, stderr)."""
    try:
        child = subprocess.Popen(
            argv, cwd=str(cwd), env=env, start_new_session=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as err:
        return None, "", "could not start: %s" % err
    try:
        out, err = child.communicate(stdin, timeout=max(0.1, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except OSError:
            pass
        # A grandchild in its own session can hold the pipe for ever.
        try:
            out, err = child.communicate(timeout=min(5, limit()))
        except subprocess.TimeoutExpired:
            for pipe in (child.stdin, child.stdout, child.stderr):
                pipe.close()
            child.poll()
            out = b""
        return None, out.decode("utf-8", "replace"), "timed out"
    return (child.returncode, out.decode("utf-8", "replace"),
            err.decode("utf-8", "replace"))


def execute(chains, root, scratch):
    """The outcome of a command's chains, joined by `&&`."""
    env = dict(os.environ, SCRATCH=str(scratch), GIT_PAGER="cat", PAGER="cat")
    env[INSIDE] = os.path.realpath(str(root))
    low = root / ".claude/skills/buildidea/low-priority.sh"
    deadline = time.monotonic() + limit()
    stdout, noise, code, broken, pytest_red, last = [], [], 0, False, False, ""
    for cwd, stages in chains:
        feed = b""
        for index, argv in enumerate(stages):
            name = os.path.basename(argv[0])
            last = "grep" if name == "grep" or argv[:2] == ["git", "grep"] else name
            run = [str(low)] + argv if os.access(str(low), os.X_OK) else argv
            status, out, err = one(run, cwd, feed, deadline, env)
            noise.append(err)
            if status is None or status < 0 or status in (75, 76, 126, 127):
                return {"lost": err.strip().splitlines()[-1] if status is None
                        else "ended with %s" % status,
                        "stdout": out, "both": out + err, "code": status}
            code = status
            pytest_red = pytest_red or (name == "pytest" and status == 1)
            feed = out.encode("utf-8")
            if index < len(stages) - 1:
                broken = broken or (status != 0 and not (last == "grep" and status == 1))
        stdout.append(out)
        if code != 0:
            break
    text = "".join(stdout)
    return {"lost": "", "code": code, "stdout": text, "broken": broken,
            "both": text + "".join(noise), "grep": last == "grep",
            "pytest_red": pytest_red}


def judge(expect, got):
    if expect is None:
        return JUDGE, "no `after:` to hold it to"
    text = re.sub(r"\s*\(success criterion\)$", "", expect.strip().rstrip("."))
    text = text.strip().rstrip(".")
    code, out = got["code"], got["stdout"].strip()
    wanted = re.match(r"^exits? (\d+)$", text)
    if wanted:
        return (PASS if code == int(wanted.group(1)) else FAIL), ""
    ran = code == 0 or (code == 1 and got.get("grep"))
    if text == "prints nothing":
        return (PASS if ran and not got["both"].strip() else FAIL), ""
    exact = re.match(r"^`([^`]*)`$", text)
    if exact:
        return (PASS if ran and out == exact.group(1) else FAIL), ""
    if re.match(r"^\d+$", text):
        return (PASS if ran and out == text else FAIL), ""
    least = re.match(r"^(?:(\d+) or more|at least (\d+))$", text)
    if least:
        if ran and not out.isdigit():
            return JUDGE, "the output is not one number"
        need = int(least.group(1) or least.group(2))
        return (PASS if ran and int(out) >= need else FAIL), ""
    passed = re.match(r"^(\d+) passed$", text)
    if passed:
        good = (code == 0 and re.search(r"(?<!\d)%s passed\b" % passed.group(1), out)
                and not re.search(r"\b\d+ (failed|errors?)\b", out))
        return (PASS if good else FAIL), ""
    return JUDGE, "the expectation is prose"


def red_ids(output):
    return list(dict.fromkeys(
        re.findall(r"^(?:FAILED|ERROR) (.+?)(?: - .*)?$", output, re.M)))


def classified(ids, root, scratch):
    """(verdict, note) for red tests: only this card's are a FAIL."""
    lines = gate(root, scratch, "classify", *ids)[1].splitlines()
    words = []
    for test in ids:
        line = next((l for l in lines if " %s " % test in l + " "), "")
        words.append(line.split(" ", 1)[0])
    note = "; ".join("%s %s" % (w or "unclassed", t) for w, t in zip(words, ids))
    if "YOURS" in words:
        return FAIL, note
    if all(w in ("PRE-EXISTING", "IN-FLIGHT") for w in words):
        return JUDGE, note
    return HAND, "could not class the red tests: %s" % note


# ---------------------------------------------------------------- rows

def row(kind, criterion, command, verdict, note="", code=None, output=""):
    return {"kind": kind, "criterion": criterion, "command": command,
            "verdict": verdict, "note": note, "exit": code, "output": output}


def run_command(kind, criterion, command, expect, root, scratch):
    try:
        chains = plan_of(command, root, scratch)
    except Hand as why:
        return row(kind, criterion, command, HAND, str(why))
    got = execute(chains, root, scratch)
    if got["lost"]:
        return row(kind, criterion, command, HAND, got["lost"], got["code"],
                   got["both"])
    if got["pytest_red"] and red_ids(got["both"]) and not re.match(
            r"^exits? [1-9]", expect or ""):
        verdict, note = classified(red_ids(got["both"]), root, scratch)
    elif got["broken"]:
        verdict, note = JUDGE, "an earlier part of the pipe failed"
    else:
        verdict, note = judge(expect, got)
    return row(kind, criterion, command, verdict, note, got["code"], got["both"])


def standing_reuse(name, root, scratch, closing):
    """A whole run: PASS only while its recorded green run still stands."""
    code, out = gate(root, scratch, "reuse", name)
    if code == 0 and out.startswith("REUSE"):
        return PASS, out.splitlines()[0], 0
    note = (out.strip().splitlines() or ["no run recorded"])[0]
    if closing:
        last = None
        try:
            for line in (scratch / "ship-attempts.json").read_text().splitlines():
                record = json.loads(line)
                if record.get("gate") == name and record.get("attempt") is not None:
                    last = record
        except (OSError, ValueError):
            last = None
        if (last and last.get("exit") != 0 and last.get("failing_ids")
                and last.get("delta_digest") == gate(root, scratch, "digest")[1].strip()):
            verdict, why = classified(last["failing_ids"], root, scratch)
            return verdict, why, last.get("exit")
    return FULL, note, None


def exits_zero(expect):
    return bool(re.match(r"^exits? 0\.?(\s*\(success criterion\))?\.?$",
                         (expect or "").strip()))


def plan_row(item, root, scratch, own, closing):
    if is_manual(item):
        return row("plan", item, "", MANUAL)
    command, expect = parts_of(item)
    if command is None:
        return row("plan", item, "", HAND, "no command to run")
    name = whole_run(command) if own else None
    if name is None:
        done = run_command("plan", item, command, expect, root, scratch)
    elif name == "?":
        return row("plan", item, command, HAND,
                   "a whole suite inside a longer command")
    elif not name:
        return row("plan", item, command, HAND,
                   "not checked: nothing runs an app build or a narrowed suite "
                   "here or at the merge")
    else:
        verdict, note, code = standing_reuse(name, root, scratch, closing)
        if verdict == PASS and not exits_zero(expect):
            verdict = JUDGE
        done = row("plan", item, command, verdict, note, code)
    if done["verdict"] in (PASS, FAIL) and second_command(item):
        done["verdict"] = JUDGE
        done["note"] = "a second command in the line was not run"
    return done


def changed(root, scratch):
    listed = scratch / "ship-delta-paths.txt"
    if listed.is_file():
        return listed.read_text().split("\n")
    try:
        head = (scratch / "pre-ship-head.txt").read_text().strip()
    except OSError:
        head = "HEAD"
    out = []
    for argv in (["diff", "--name-only", head], ["ls-files", "--others",
                                                "--exclude-standard"]):
        done = subprocess.run(["git", "-C", str(root), *argv],
                              capture_output=True, text=True)
        out += done.stdout.split("\n")
    return out


def trusted(label, argv, cwd, root, scratch):
    """A standing gate: the checkout's own command, not a plan's."""
    got = execute([(cwd, [argv])], root, scratch)
    command = shlex.join(argv)
    if got["lost"]:
        return row("standing", label, command, HAND, got["lost"], got["code"],
                   got["both"])
    if got["code"] != 0 and red_ids(got["both"]):
        verdict, note = classified(red_ids(got["both"]), root, scratch)
    else:
        verdict, note = (PASS if got["code"] == 0 else FAIL), ""
    return row("standing", label, command, verdict, note, got["code"], got["both"])


def project_gates(root):
    """[(name, command or None when the cell cannot be read)], from every
    Identity section of the project's page."""
    try:
        page = (root / "docs/context.md").read_text(encoding="utf-8")
    except OSError:
        return []
    found = []
    for section in re.split(r"(?m)^## ", page):
        if section.split("\n", 1)[0].strip() != "Identity":
            continue
        for name, cell_text in re.findall(
                r"^\|\s*`(\w+_gate)`\s*\|(.*)\|\s*$", section, re.M):
            text = cell_text.strip()
            if (text.strip("`*_ ").lower() in ("n/a", "-", "\u2014", "")
                    or ("`" not in text.strip("`")
                        and re.match(r"none\b", text.strip("`*_ "), re.I))):
                continue
            # One command, and perhaps a note in brackets after it.
            command = re.match(r"^`([^`]+)`(?:\s*\([^`]*\))?$", text)
            entry = (name, command.group(1) if command else None)
            if entry not in found:
                found.append(entry)
    return found


def standing(root, scratch, own, closing):
    rows = []
    if own:
        code, out = gate(root, scratch, "reuse", "pytest-touched")
        if code == 0 and out.startswith("REUSE"):
            rows.append(row("standing", "touched tests", "", PASS,
                            out.splitlines()[0], 0))
        else:
            picked = gate(root, scratch, "touched")[1]
            argv = re.findall(r"^argv: (.*)$", picked, re.M)
            if picked.startswith("TOUCHED: full"):
                verdict, note, exit_code = standing_reuse(
                    "pytest-full", root, scratch, closing)
                rows.append(row("standing", "touched tests", "", verdict, note,
                                exit_code))
            elif not argv:
                rows.append(row("standing", "touched tests", "", HAND,
                                "the pick could not be read"))
            else:
                words = shlex.split(argv[-1])
                try:
                    words[0] = venv_program(os.path.basename(words[0]),
                                            root / "host", root, scratch)
                    rows.append(trusted("touched tests", words, root / "host",
                                        root, scratch))
                except Hand as why:
                    rows.append(row("standing", "touched tests", argv[-1], HAND,
                                    str(why)))
        paths = changed(root, scratch)
        for folder, name in (("panel/", "swift"), ("ios/", "phone")):
            if any(p.startswith(folder) for p in paths):
                verdict, note, exit_code = standing_reuse(name, root, scratch,
                                                          closing)
                rows.append(row("standing", "%s tests" % name, "", verdict,
                                note, exit_code))
        packages = [p for p in ("dark_army_daemon", "dark_army_menubar")
                    if (root / "host" / p).is_dir()]
        if packages and any(p.startswith("host/") and p.endswith(".py")
                            for p in paths):
            try:
                python = venv_program("python", root / "host", root, scratch)
                rows.append(trusted(
                    "byte-compile", [python, "-m", "compileall", "-q"] + packages,
                    root / "host", root, scratch))
            except Hand as why:
                rows.append(row("standing", "byte-compile", "", HAND, str(why)))
    else:
        helper = gate_path(root)
        gates = project_gates(root)
        if not gates:
            rows.append(row("standing", "gates", "", HAND,
                            "no gate could be read in docs/context.md"))
        for name, command in gates:
            if command is None:
                rows.append(row("standing", name, "", HAND,
                                "the cell is not one command in backticks"))
                continue
            argv = ["bash", "-c", command]
            if re.search(r"\b(simctl|xcodebuild)\b", command) and helper:
                argv = ["bash", str(helper), "simulator", "--"] + argv
            got = trusted(name, argv, root, root, scratch)
            got["command"] = command
            rows.append(got)
    checker = root / ".claude/skills/analytics/analytics_check.py"
    if (root / "analytics/events.md").is_file() and checker.is_file():
        rows.append(trusted("analytics", [sys.executable, str(checker)], root,
                            root, scratch))
    return rows


def tests_first(root, scratch, plan):
    """The `Tests first:` line. Reported, never gated."""
    script = Path(__file__).resolve().parent / "tests_first.py"
    if not script.is_file():
        return "Tests first: not recorded"
    done = subprocess.run(
        [sys.executable, str(script), "check", "--scratch", str(scratch),
         "--plan", str(plan)], cwd=str(root), capture_output=True, text=True,
        errors="replace")
    out = done.stdout
    status = re.search(r"^TESTS-FIRST: (.*)$", out, re.M)
    line = "Tests first: %s" % (status.group(1) if status else "not recorded")
    again = re.search(r"^RERUN: (.*)$", out, re.M)
    if again and status and status.group(1).startswith(
            ("red-before", "never-ran", "not-first", "inherited")):
        whole = whole_run(again.group(1))
        if whole is not None:
            return line + " - rerun now: %s" % (FULL if whole else "not checked")
        rerun = run_command("first", "tests first", again.group(1), "exits 0",
                            root, scratch)
        line += " - rerun now: %s%s" % (
            rerun["verdict"], " (%s)" % rerun["note"] if rerun["note"] else "")
    return line


def digest_of(record):
    text = re.sub(r"\bin \d+(\.\d+)?s\b|\(\d+:\d\d(:\d\d)?\)", "",
                  record["output"])
    return hashlib.sha256(("%s\n%s" % (record["exit"], text)).encode(
        "utf-8", "replace")).hexdigest()[:16]


def cell(text, size=160):
    text = " ".join(str(text).split()).replace("|", "\\|")
    return text if len(text) <= size else text[:size - 3] + "..."


def cmd_run(args, root):
    if os.environ.get(INSIDE) == os.path.realpath(str(root)):
        print("promises: already running on this checkout")
        return 2
    scratch = Path(args.scratch).resolve()
    out_dir = scratch / "promises"
    table = scratch / "promises.md"
    if table.exists():
        table.unlink()
    try:
        plan = Path(args.plan).resolve()
        items = criteria(plan.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as err:
        print("promises: cannot read the plan: %s" % err)
        return 2
    if not items:
        print("promises: the plan has no acceptance criteria to run")
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    before = {}
    try:
        for record in json.loads((out_dir / "rows.json").read_text()):
            before[record["criterion"]] = record.get("digest")
    except (OSError, ValueError, KeyError, TypeError):
        before = {}
    helper = gate_path(root)
    own = bool(helper) and "cmd_reuse" in helper.read_text(errors="replace")
    start = gate(root, scratch, "digest")
    if start[0] != 0 or not start[1].strip():
        print("TREE MOVED: the tree could not be read, so nothing was run")
        return 3
    rows = [plan_row(item, root, scratch, own, args.closing) for item in items]
    rows += standing(root, scratch, own, args.closing)
    first = tests_first(root, scratch, plan)
    if gate(root, scratch, "digest")[1] != start[1]:
        print("TREE MOVED: the files changed while the promises ran; "
              "no verdicts. Run it again.")
        return 3
    lines = ["# Promises: %s%s" % (
        plan.name, " (dispatch %d)" % args.dispatch if args.dispatch else ""),
        "", "| # | Promise | Verdict | Exit | Note | Log |",
        "|---|---|---|---|---|---|"]
    for number, record in enumerate(rows, 1):
        log = out_dir / ("row-%d.log" % number)
        log.write_text("$ %s\n%s\nexit: %s\n" % (
            record["command"], record["output"], record["exit"]),
            encoding="utf-8", errors="replace")
        record["n"], record["log"] = number, str(log)
        record["digest"] = digest_of(record)
        if record["verdict"] == JUDGE and before.get(record["criterion"]) == record["digest"]:
            record["note"] = ("unchanged; " + record["note"]).rstrip("; ")
        tail = record.pop("output").strip().splitlines()[-2:]
        if record["verdict"] in (JUDGE, FAIL) and tail:
            record["note"] = "%s [%s]" % (record["note"], " / ".join(tail))
        lines.append("| %d | %s | %s | %s | %s | %s |" % (
            number, cell(record["criterion"], 400), record["verdict"],
            "" if record["exit"] is None else record["exit"],
            cell(record["note"]), log))
    counts = {v: sum(1 for r in rows if r["verdict"] == v)
              for v in (PASS, FAIL, JUDGE, HAND, MANUAL, FULL)}
    total = ("PROMISES: %d pass, %d fail, %d judge, %d hand, %d manual, "
             "%d at the full run" % (counts[PASS], counts[FAIL], counts[JUDGE],
                                     counts[HAND], counts[MANUAL], counts[FULL]))
    lines += ["", first, "", total]
    table.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / "rows.json").write_text(json.dumps(rows, indent=1) + "\n",
                                       encoding="utf-8")
    for record in rows:
        print("%d %s %s" % (record["n"], record["verdict"],
                            cell(record["criterion"], 100)))
    print(first)
    print("table: %s" % table)
    print(total)
    return 1 if counts[FAIL] else 0


def cmd_proof(args, root):
    scratch = Path(args.scratch).resolve()
    words = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not words:
        print("promises: proof needs a command after --")
        return 2
    command = words[0] if len(words) == 1 else shlex.join(words)
    if whole_run(command) is not None:
        print("HAND: a whole suite or app build is never started here - NOT PROVEN")
        return 2
    out_dir = scratch / "promises"
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        chains = plan_of(command, root, scratch)
    except Hand as why:
        print("HAND: %s - NOT PROVEN" % why)
        return 2
    digest = gate(root, scratch, "digest")[1].strip()
    got = execute(chains, root, scratch)
    code = got["code"]
    # A test that could not run (collection, usage, nothing found) proves
    # nothing: it is not red.
    programs = [os.path.basename(argv[0]) for _, stages in chains
                for argv in stages]
    tests = "pytest" in programs
    ran = not got["lost"] and not got.get("broken")
    if ran and tests:
        ran = code in (0, 1)
    elif ran and code != 0:
        # grep and its kind answer 2 when they could not look; a test that
        # cannot be imported was never run.
        looked = got.get("grep") or programs[-1] in ("test", "cmp", "git")
        ran = not (looked and code >= 2) and not re.search(
            r"ModuleNotFoundError|ImportError|No module named", got["both"])
    reader = "" if tests else " a reader must judge the red;"
    ledger = out_dir / "proofs.jsonl"
    seen = []
    try:
        seen = [json.loads(line) for line in ledger.read_text().splitlines()]
    except (OSError, ValueError):
        seen = []
    record = {"fault": args.fault, "command": command, "exit": code,
              "digest": digest,
              "state": "not run" if not ran else "green" if code == 0 else "red"}
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")
    if record["state"] == "not run":
        print("fault %s: the command did not run - NOT PROVEN" % args.fault)
        return 1
    if record["state"] == "red":
        print("fault %s: red (exit %s);%s run it again after the fix"
              % (args.fault, code, reader))
        return 1
    if digest and any(s.get("state") == "red" and s.get("command") == command
                      and s.get("fault") == args.fault
                      and s.get("digest") != digest for s in seen):
        print("fault %s:%s PROVEN" % (args.fault, reader))
        return 0
    print("fault %s: NOT PROVEN - never seen red" % args.fault)
    return 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="promises.py")
    subs = parser.add_subparsers(dest="verb", required=True)
    run = subs.add_parser("run")
    run.add_argument("--plan", required=True)
    run.add_argument("--scratch", required=True)
    run.add_argument("--closing", action="store_true")
    run.add_argument("--dispatch", type=int, default=0)
    proof = subs.add_parser("proof")
    proof.add_argument("--fault", required=True)
    proof.add_argument("--scratch", default=os.environ.get("SCRATCH") or None)
    proof.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if not args.scratch:
        parser.error("--scratch (or SCRATCH) is required")
    done = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                          capture_output=True, text=True)
    root = Path(done.stdout.strip() if done.returncode == 0 else os.getcwd()).resolve()
    try:
        return (cmd_run if args.verb == "run" else cmd_proof)(args, root)
    except Exception:
        # A traceback exits 1, which a reader takes for a FAIL.
        traceback.print_exc()
        print("promises: it broke, so there are no verdicts")
        return 2


if __name__ == "__main__":
    sys.exit(main())
