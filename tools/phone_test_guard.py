#!/usr/bin/env python3
"""phone_test_guard.py: a direct phone test is answered with the queue.

Reads one PreToolUse hook payload from stdin. When a shell command starts
`xcodebuild test` or `test-without-building` outside the project's test
queue, it prints a deny whose reason is the queue's own command; otherwise it
prints nothing. It always exits 0.

It is a pointer, not a security boundary: every failure is an allow, and a
command spelled another way (a script file, `eval`, an alias) gets through.
The command is only read, never run. Stdlib only and Python 3.9-compatible;
no socket, no program started, no file read.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys

TOOLS = ("Bash", "Monitor")
ACTIONS = ("test", "test-without-building")
SHELLS = ("sh", "bash", "zsh")
MAX_DEPTH = 5
#: A run of these is one token: what ends a command, or redirects one.
PUNCTUATION = ";&|()<>\n"
#: Stands where a `$(...)` or backticks stood; its body is judged by itself.
SUBSTITUTED = "_SUBSTITUTED_"
ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*\+?=")
# `<<EOF`, `<< EOF`, `<<-EOF`, `<<'EOF'`; never the here-string `<<<`.
HEREDOC = re.compile(r"""(?<!<)<<(?!<)-?\s*(['"]?)([A-Za-z_][\w.-]*)\1""")
KEYWORDS = ("if", "then", "elif", "else", "do", "while", "until", "!", "{",
            "}")
#: Wrapper -> its options that take the next word.
WRAPPERS = {
    "env": ("-u", "-C", "-P"),
    "nice": ("-n",),
    "timeout": ("-k", "-s", "--kill-after", "--signal"),
    "time": ("-o",),
    "nohup": (),
    "command": (),
    "exec": ("-a",),
    "xcrun": ("-sdk", "--sdk", "-toolchain", "--toolchain"),
    "low-priority.sh": (),
}
#: Options of these wrappers that only look a program up and run nothing.
LOOKUPS = {"command": ("-v", "-V"),
           "xcrun": ("-f", "--find", "-find")}
#: xcodebuild options whose next word is a value, never an action.
VALUED = frozenset("""
    -project -workspace -scheme -target -configuration -destination -sdk -arch
    -derivedDataPath -resultBundlePath -resultBundleVersion -resultStreamPath
    -xcconfig -toolchain -jobs -archivePath -exportPath -exportOptionsPlist
    -xctestrun -testPlan -testProductsPath -testLanguage -testRegion
    -test-iterations -test-timeouts-enabled -default-test-execution-time-allowance
    -maximum-test-execution-time-allowance -only-test-configuration
    -skip-test-configuration -destination-timeout -enableCodeCoverage
    -enableAddressSanitizer -enableThreadSanitizer -parallel-testing-enabled
    -parallel-testing-worker-count -maximum-parallel-testing-workers
    -maximum-concurrent-test-simulator-destinations
    -maximum-concurrent-test-device-destinations -collect-test-diagnostics
    -clonedSourcePackagesDirPath -packageCachePath
""".split())

REASON = """\
This is not a ban: the phone tests and look pictures need no approval when \
they go through the project's test queue. Only a direct `xcodebuild test` is \
turned away. Run the tests like this, with the name `bash \
.claude/skills/buildidea/gate.sh simulator-pick` prints for <iPhone>:

python3 tools/suite_lock.py --label phone -- bash .claude/skills/buildidea/gate.sh simulator -- sh -c 'cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone -destination "platform=iOS Simulator,name=<iPhone>" -skipPackagePluginValidation -derivedDataPath "$SCRATCH/build/phone"'

Just a few test classes (in a /buildidea run; it picks the iPhone itself):

SCRATCH=<scratch> bash .claude/skills/buildidea/gate.sh run phone-targeted <dispatch> -- <Class> <Class/testName>

Look pictures:

python3 tools/suite_lock.py -- python3 tools/phone_look_pictures.py --device '<iPhone>' --derived-data <dir> --drawings <dir> --out <dir>

Why, and the other forms: docs/machine-load.md, "The phone's simulator tests"."""


def _strip_heredocs(text):
    """The text without any heredoc body: a body is data, not a command."""
    out = []
    lines = text.split("\n")
    index = 0
    while index < len(lines):
        line = lines[index]
        out.append(line)
        index += 1
        for found in HEREDOC.finditer(line):
            word = found.group(2)
            dash = found.group(0).startswith("<<-")
            while index < len(lines):
                body = lines[index]
                index += 1
                if (body.lstrip("\t") if dash else body) == word:
                    break
    return "\n".join(out)


def _scan(text, start, closer, found):
    """`(text without comments and substitutions, end)` from `start` up to
    `closer`. Each `$(...)` or backtick body is appended to `found`."""
    out = []
    quote = ""
    depth = 0
    index = start
    while index < len(text):
        char = text[index]
        if quote == "'":
            out.append(char)
            if char == "'":
                quote = ""
            index += 1
            continue
        if char == "\\":
            out.append(text[index:index + 2])
            index += 2
            continue
        if char == "`":
            end = text.find("`", index + 1)
            if end < 0:
                raise ValueError("unclosed backtick")
            inner = []
            body, _ = _scan(text[index + 1:end], 0, "", inner)
            found.append(body)
            found.extend(inner)
            out.append(SUBSTITUTED)
            index = end + 1
            continue
        if text.startswith("$(", index):
            body, index = _scan(text, index + 2, ")", found)
            found.append(body)
            out.append(SUBSTITUTED)
            continue
        if quote == '"':
            out.append(char)
            if char == '"':
                quote = ""
            index += 1
            continue
        if char in "'\"":
            quote = char
        elif char == "#" and (index == start or text[index - 1] in " \t\n;&|("):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        elif closer and char == "(":
            depth += 1
        elif closer and char == closer:
            if not depth:
                return "".join(out), index + 1
            depth -= 1
        out.append(char)
        index += 1
    if quote or closer:
        raise ValueError("unclosed quote or substitution")
    return "".join(out), index


def _commands(text):
    """The text split into commands, each a list of words. Quoted text stays
    one word; a redirection and its target are dropped."""
    lex = shlex.shlex(text, posix=True, punctuation_chars=PUNCTUATION)
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    commands = [[]]
    skip = False
    for token in lex:
        if token and all(char in PUNCTUATION for char in token):
            redirect = (("<" in token or ">" in token)
                        and not any(char in ";()\n" for char in token))
            skip = redirect
            if not redirect:
                commands.append([])
            continue
        if skip:
            skip = False
            continue
        commands[-1].append(token)
    return [words for words in commands if words]


def _unwrapped(words):
    """The words from the program on: assignments, shell keywords and plain
    wrappers taken off the front."""
    words = list(words)
    while words:
        first = words[0]
        name = os.path.basename(first)
        if ASSIGNMENT.match(first) or first in KEYWORDS:
            words = words[1:]
            continue
        if name not in WRAPPERS:
            break
        words = words[1:]
        while words and words[0].startswith("-"):
            option = words.pop(0)
            if option in LOOKUPS.get(name, ()):
                return []
            if option in WRAPPERS[name] and words:
                words.pop(0)
        if name == "timeout":
            words = words[1:]      # the duration
    return words


def _runs_tests(arguments):
    """Whether one of xcodebuild's actions is a test."""
    value = False
    for word in arguments:
        if value:
            value = False
        elif word in VALUED:
            value = True
        elif word in ACTIONS:
            return True
    return False


def _after_dashes(words):
    return words[words.index("--") + 1:] if "--" in words else []


def _suite_lock(arguments):
    """The command `suite_lock.py` would run unjudged: none under the phone's
    label, which is the queue."""
    index = 0
    while index < len(arguments) and arguments[index].startswith("-"):
        option = arguments[index]
        if option == "--":
            index += 1
            break
        if option == "--label=phone":
            return []
        if option == "--label" and arguments[index + 1:index + 2] == ["phone"]:
            return []
        index += 1 if "=" in option else 2
    return arguments[index:]


def _direct(words, depth):
    """Whether this one command starts a phone test outside the queue."""
    words = _unwrapped(words)
    if not words or depth > MAX_DEPTH:
        return False
    name = os.path.basename(words[0])
    arguments = words[1:]
    if name == "xcodebuild":
        return _runs_tests(arguments)
    if name == "suite_lock.py":
        return _direct(_suite_lock(arguments), depth + 1)
    if name == "gate.sh":
        if (arguments[:2] == ["simulator", "--"]
                or arguments[:2] == ["run", "phone"]
                or arguments[:1] == ["simulator-own"]):
            return False
        return _direct(_after_dashes(arguments), depth + 1)
    if name.startswith("python"):
        for index, word in enumerate(arguments):
            if os.path.basename(word) == "suite_lock.py":
                return _direct(arguments[index:], depth + 1)
        return False
    if name in SHELLS:
        has_command = False
        for index, word in enumerate(arguments):
            if word.startswith("-") or word.startswith("+"):
                has_command = has_command or ("c" in word[1:]
                                              and not word.startswith("--"))
                continue
            if has_command:
                return _refused(word, depth + 1)
            return _direct(arguments[index:], depth + 1)   # a script file
    return False


def _refused(text, depth=0):
    """Whether any command in the shell text starts a direct phone test."""
    if depth > MAX_DEPTH:
        return False
    text = _strip_heredocs(text.replace("\\\n", " "))
    substitutions = []
    outer, _ = _scan(text, 0, "", substitutions)
    return any(_direct(words, depth)
               for part in [outer] + substitutions
               for words in _commands(part))


def decide(payload):
    """The reason to refuse this call, or None to say nothing."""
    if not isinstance(payload, dict) or payload.get("tool_name") not in TOOLS:
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    command = tool_input.get("command")
    if not isinstance(command, str) or "xcodebuild" not in command:
        return None
    try:
        return REASON if _refused(command) else None
    except (ValueError, RecursionError):
        return None


def main():
    try:
        verdict = decide(json.loads(sys.stdin.read()))
        if verdict is not None:
            sys.stdout.write(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": verdict}}) + "\n")
            sys.stdout.flush()
    except Exception:
        # Every failure is an allow. A failed write leaves bytes that would
        # fail the exit flush too, so fd 1 goes to /dev/null.
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        except OSError:
            pass


if __name__ == "__main__":
    main()
