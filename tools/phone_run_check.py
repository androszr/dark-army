#!/usr/bin/env python3
"""phone_run_check.py: a phone command that cannot start is turned away before
it joins the test line.

    python3 tools/phone_run_check.py check -- <command...>    exit 0, or 77 and why
    python3 tools/phone_run_check.py classes [--ios DIR] <name...>
                                                              -only-testing: words, or exit 2

`check` reads an `xcodebuild` command as its shell expands it, without running
it: the same shell runs the text with a function named `xcodebuild` in front
that only prints its words, and an empty `PATH`. A command it cannot read with
certainty is left alone, and so is every answer that is not one of the known
refusals: a wrong refusal is worse than a missed one.

`tools/suite_lock.py` also asks `only_builds` for its short lane. Stdlib only
and Python 3.9-compatible. The contract is `docs/machine-load.md`, *One suite
at a time*.
"""

from __future__ import annotations

import difflib
import importlib.util
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

EXIT_REFUSED = 77
SHELLS = ("sh", "bash", "zsh")
SHELL_TIMEOUT = 5.0
SETTINGS_TIMEOUT = 20.0
MARK = "@@phone-run-check@@"
PRINTER = ('xcodebuild() { printf \'%s\\0\' "' + MARK + '" "$PWD" "$@"; }\n')
#: What stands between `cd` and `xcodebuild`, and nothing else.
JOINS = re.compile(r"(?:&&|;|\n)+")
#: Expansions that can run code of their own (zsh flags, array subscripts).
RUNS_CODE = re.compile(r"\$\{[^}]*[(\[@]|\$\[")
ACTIONS = ("analyze", "archive", "build", "build-for-testing", "clean", "install",
           "installsrc", "test", "test-without-building")
BUILDS = ("build", "build-for-testing")
#: Left out of the question: a missing phone takes a minute to answer, and the
#: result paths must not be made before the real run.
LEFT_OUT = ("-destination", "-resultBundlePath", "-resultStreamPath")
REFUSALS = ("Unknown build action '", "invalid option '", "requires an argument",
            "does not contain a scheme named")
SIMULATOR = "platform=iOS Simulator,"
NAME = re.compile(r"^[A-Za-z0-9_/()]+$")
DECLARED = re.compile(r"\b(?:class|struct|actor)\s+(\w+)")


def _guard():
    """`phone_test_guard.py`'s reading of shell text, loaded from beside this file."""
    path = Path(__file__).with_name("phone_test_guard.py")
    spec = importlib.util.spec_from_file_location("phone_test_guard_for_check", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- reading the command ---------------------------------------------------------


def _unwrapped(words: "List[str]") -> "List[str]":
    """Without `low-priority.sh` and `<shell> …/gate.sh simulator --` in front."""
    words = list(words)
    while words:
        first = os.path.basename(words[0])
        if first == "low-priority.sh":
            words = words[1:]
        elif (first in SHELLS and len(words) > 1
              and os.path.basename(words[1]) == "low-priority.sh"):
            words = words[2:]
        elif (first in SHELLS and len(words) > 3 and os.path.basename(words[1]) == "gate.sh"
              and words[2:4] == ["simulator", "--"]):
            words = words[4:]
        else:
            break
    return words


def _plain_shape(text: str) -> bool:
    """Whether the text is only `cd <folder>` and one bare `xcodebuild`."""
    guard = _guard()
    text = text.replace("\\\n", " ")
    if RUNS_CODE.search(text):
        return False
    substitutions: list = []
    outer, _ = guard._scan(text, 0, "", substitutions)
    if substitutions:
        return False
    lex = guard.shlex.shlex(outer, posix=True, punctuation_chars=guard.PUNCTUATION)
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    for token in lex:
        if token and all(c in guard.PUNCTUATION for c in token) and not JOINS.fullmatch(token):
            return False
    commands = guard._commands(outer)
    if len(commands) == 2 and commands[0][0] == "cd" and len(commands[0]) == 2:
        commands = commands[1:]
    return len(commands) == 1 and commands[0][0] == "xcodebuild"


def expanded(command: "List[str]") -> "Optional[Tuple[str, List[str]]]":
    """(folder, the words after `xcodebuild`) as the command's shell expands
    them, or None when that cannot be told without running something."""
    try:
        words = _unwrapped(command)
        if not words:
            return None
        if words[0] == "xcodebuild":
            return os.getcwd(), words[1:]
        if (len(words) != 3 or os.path.basename(words[0]) not in SHELLS or words[1] != "-c"
                or not _plain_shape(words[2])):
            return None
        shell = shutil.which(words[0])  # found now: the run's own PATH is empty
        if shell is None:
            return None
        with tempfile.TemporaryDirectory() as empty:
            done = subprocess.run(
                [shell, "-c", PRINTER + words[2]], capture_output=True, text=True,
                errors="surrogateescape", timeout=SHELL_TIMEOUT,
                env=dict(os.environ, PATH=empty))
        said = done.stdout.split(MARK + "\0")
        if done.returncode != 0 or len(said) != 2 or not said[1].endswith("\0"):
            return None
        parts = said[1][:-1].split("\0")
        return parts[0], parts[1:]
    except Exception:  # anything unreadable goes ahead as it always did
        return None


def _options_and_actions(words: "List[str]") -> "List[str]":
    """The words that are not options, their values or build settings."""
    valued = _guard().VALUED
    found, value = [], False
    for word in words:
        if value:
            value = False
        elif word in valued:
            value = True
        elif not word.startswith("-") and "=" not in word:
            found.append(word)
    return found


def only_builds(command: "List[str]") -> bool:
    """Every action is a build, with no test and nothing unrecognised."""
    read = expanded(command)
    if read is None:
        return False
    try:
        actions = _options_and_actions(read[1])
    except Exception:
        return False
    return (any(a in BUILDS for a in actions)
            and all(a in BUILDS or a == "clean" for a in actions))


# --- why it cannot start ---------------------------------------------------------


def _value(words: "List[str]", option: str) -> "List[str]":
    return [words[i + 1] for i, word in enumerate(words[:-1]) if word == option]


def _devices() -> "Tuple[Set[str], Set[str]]":
    """(names, ids) of every simulator this Mac's folder records."""
    names, ids = set(), set()
    folder = Path.home() / "Library/Developer/CoreSimulator/Devices"
    for path in folder.glob("*/device.plist"):
        try:
            with open(str(path), "rb") as handle:
                data = plistlib.load(handle)
            names.add(str(data["name"]))
            ids.add(str(data["UDID"]))
        except Exception:  # one unreadable phone must not refuse the rest
            continue
    return names, ids


def _missing_phone(words: "List[str]") -> "Optional[str]":
    wanted = _value(words, "-destination")
    if not wanted:
        return None
    names, ids = _devices()
    if not names:
        return None
    for destination in wanted:
        if not destination.startswith(SIMULATOR):
            continue
        fields = dict(f.partition("=")[::2] for f in destination[len(SIMULATOR):].split(","))
        if fields.get("id"):
            if fields["id"] not in ids:
                return "no simulator with id %s on this Mac" % fields["id"]
        elif fields.get("name") and fields["name"] not in names:
            return "no simulator named %s on this Mac" % fields["name"]
    return None


def _targets(project: Path) -> "Set[str]":
    text = (project / "project.pbxproj").read_text(encoding="utf-8", errors="replace")
    return set(re.findall(r'isa = PBXNativeTarget;.*?\bname = "?([^";]+)"?;', text, re.S))


def _sources(folder: Path) -> str:
    return "\n".join(p.read_text(encoding="utf-8", errors="replace")
                     for p in sorted(folder.rglob("*.swift")))


def _missing_test(words: "List[str]", project: Path) -> "Optional[str]":
    asked = []
    for word in words:
        head, colon, ident = word.partition(":")
        if colon and head in ("-only-testing", "-skip-testing") and NAME.match(ident):
            asked.append(ident.split("/"))
    if not asked:
        return None
    targets = _targets(project)
    if not targets:
        return None
    for parts in asked:
        target = parts[0]
        if target not in targets:
            return "no test target named %s in %s" % (target, project.name)
        folder = project.parent / target
        if len(parts) < 2 or len(parts) > 3 or not folder.is_dir():
            continue
        text = _sources(folder)
        if parts[1] not in DECLARED.findall(text):
            return "no test class %s under ios/%s" % (parts[1], target)
        if len(parts) == 3:
            method = parts[2].partition("(")[0]
            if method and not re.search(r"\bfunc\s+%s\b" % re.escape(method), text):
                return "no test named %s under ios/%s" % (method, target)
    return None


def _refused_by_xcodebuild(folder: str, words: "List[str]") -> "Optional[str]":
    asked, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif word in LEFT_OUT:
            skip = True
        else:
            asked.append(word)
    done = subprocess.run(["xcodebuild", *asked, "-showBuildSettings"], cwd=folder,
                          capture_output=True, text=True, errors="replace",
                          timeout=SETTINGS_TIMEOUT)
    if done.returncode not in (64, 65, 66):
        return None
    for line in (done.stderr + "\n" + done.stdout).splitlines():
        if any(message in line for message in REFUSALS):
            return "xcodebuild says: %s" % line.split("error: ", 1)[-1].strip()
    return None


def why_not(command: "List[str]") -> "Optional[str]":
    """One sentence saying why this command cannot start, or None. Only an
    `xcodebuild` naming a project that is on disk is judged."""
    try:
        read = expanded(command)
        if read is None:
            return None
        folder, words = read
        named = _value(words, "-project")
        if not named:
            return None
        project = Path(folder) / named[0]
        if not (project / "project.pbxproj").is_file():
            return None
        return (_missing_phone(words) or _missing_test(words, project)
                or _refused_by_xcodebuild(folder, words))
    except Exception:  # a check that cannot answer never stops a run
        return None


# --- class names to words --------------------------------------------------------


class Unknown(Exception):
    """A name that matches no test, with the closest ones that do."""


def _refuse(what: str, word: str, among) -> None:
    close = difflib.get_close_matches(word, sorted(set(among)), 3)
    raise Unknown("no %s %s%s" % (what, word,
                                  "; closest: " + ", ".join(close) if close else ""))


def test_classes(ios: Path) -> "Dict[str, Dict[str, str]]":
    """target -> class -> the text of the target's sources."""
    targets: Set[str] = set()
    for project in ios.glob("*.xcodeproj"):
        targets |= _targets(project)
    found = {}
    for target in sorted(targets):
        if target.endswith("Tests") and (ios / target).is_dir():
            text = _sources(ios / target)
            found[target] = {name: text for name in DECLARED.findall(text)}
    return found


def classes(ios: Path, words: "List[str]") -> "List[str]":
    """One `-only-testing:` word for each `Class`, `Class/testName` or
    `Target/Class`."""
    for word in words:
        if not NAME.match(word):
            raise Unknown("not a test name: %r" % word)
    found = test_classes(ios)
    out = []
    for word in words:
        parts = word.split("/")
        target = ""
        if parts[0] in found:
            target, parts = parts[0], parts[1:]
        elif len(parts) > 2:
            _refuse("test target named", parts[0], found)
        if not parts or len(parts) > 2:
            _refuse("test class", word, [c for t in found.values() for c in t])
        name = parts[0]
        holding = [t for t in found if name in found[t] and target in ("", t)]
        if not holding:
            # `Target/Class` with the target misspelled.
            if not target and len(parts) == 2 and any(parts[1] in n for n in found.values()):
                raise Unknown("no test target named %s; targets: %s"
                              % (name, ", ".join(sorted(found))))
            _refuse("test class", name,
                    [c for t, names in found.items() for c in names if target in ("", t)])
        if len(holding) > 1:
            raise Unknown("%s is in %s; write Target/%s" % (name, " and ".join(holding), name))
        target = holding[0]
        method = parts[1].partition("(")[0] if len(parts) == 2 else ""
        if method:
            funcs = re.findall(r"\bfunc\s+(\w+)", found[target][name])
            if method not in funcs:
                _refuse("test named", method, funcs)
        out.append("-only-testing:" + "/".join([target, name, *parts[1:]]))
    return out


def main(argv: "Optional[List[str]]" = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    mode, rest = (args[0], args[1:]) if args else ("", [])
    if mode == "check":
        why = why_not(rest[1:] if rest[:1] == ["--"] else rest)
        if why is None:
            return 0
        print(why)
        return EXIT_REFUSED
    if mode == "classes":
        ios = Path(__file__).resolve().parents[1] / "ios"
        if rest[:1] == ["--ios"] and len(rest) > 1:
            ios, rest = Path(rest[1]), rest[2:]
        if rest[:1] == ["--"]:
            rest = rest[1:]
        try:
            if not rest:
                raise Unknown("no test name given")
            lines = classes(ios, rest)
        except (Unknown, OSError) as err:
            print("phone_run_check: %s" % err, file=sys.stderr)
            return 2
        print("\n".join(lines))
        return 0
    print("usage: phone_run_check.py check -- <command...> | classes [--ios DIR] <name...>",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
