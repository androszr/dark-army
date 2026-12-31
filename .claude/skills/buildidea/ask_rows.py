"""Permission rows that ask: what they stop, and a narrower row.

A settings row under `permissions.ask` wins over every permission already
given, so one written too wide stops commands that only look at a file. This
module matches a command against such rows the way Claude Code 2.1.352 was
measured to (`tests/fixtures/ask_rows_measured.json`; the contract is
`docs/goal-readiness.md`, *An ask row that also stops reading*).

It reads files and prints; it writes nothing and answers nothing. Standard
library only, Python 3.9: three byte copies run it (the daemon, this
project's skills folder and the agent pack).

    python3 ask_rows.py check [--root DIR] [--base REV]
    python3 ask_rows.py plan PLAN.md
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys

_SETTINGS = (".claude/settings.json", ".claude/settings.local.json")
_FILE_BYTES = 256 * 1024
_WALK_ENTRIES = 20000
_WALK_DEPTH = 5
_WALK_SKIP = frozenset((
    ".git", ".worktrees", "node_modules", ".venv", "build", "DerivedData"))

# --- splitting a command into steps ----------------------------------------

_LEADING = frozenset((
    "if", "then", "elif", "else", "while", "until", "do", "!", "{", "}",
    "fi", "done", "esac"))
_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=", re.DOTALL)
_SPACES = re.compile(r"[ \t]+")


class Step:
    """One command of a chain: its words as written and unquoted."""

    def __init__(self, raw, plain, writes=False, subst=False, inside=False,
                 unfinished=False):
        self.raw = raw
        self.words = plain
        self.writes = writes
        self.subst = subst
        self.inside = inside
        self.unfinished = unfinished


class _Scan:
    def __init__(self, text, whole):
        self.text = text
        self.whole = whole
        self.found = []
        self.ok = True

    def level(self, i, closer, inside):
        """Read steps from `i` until `closer`; the index after it."""
        text, end = self.text, len(self.text)
        raw, plain, word, bare = [], [], [], []
        started = [False]
        flags = {"writes": False, "subst": False, "redirect": ""}
        heredocs = []
        depth = 0

        def put(as_written, as_meant):
            word.append(as_written)
            bare.append(as_meant)
            started[0] = True

        def end_word():
            if not started[0]:
                return
            one, meant = "".join(word), "".join(bare)
            del word[:], bare[:]
            started[0] = False
            op, flags["redirect"] = flags["redirect"], ""
            if not op:
                raw.append(one)
                plain.append(meant)
                return
            copy = op.endswith("&") and (meant.isdigit() or meant == "-")
            if ">" in op and meant != "/dev/null" and not copy:
                flags["writes"] = True

        def end_step(unfinished=False):
            end_word()
            while raw and raw[0] in _LEADING:
                del raw[0], plain[0]
            if raw and not all(_ASSIGN.match(w) for w in raw):
                self.found.append(Step(
                    [_SPACES.sub(" ", w) for w in raw],
                    [_SPACES.sub(" ", w) for w in plain],
                    flags["writes"], flags["subst"], inside, unfinished))
            del raw[:], plain[:]
            flags.update(writes=False, subst=False, redirect="")

        def substitute(at, close, shown):
            flags["subst"] = True
            put(shown, shown)
            return self.level(at, close, True)

        while i < end:
            c = text[i]
            after = text[i + 1] if i + 1 < end else ""
            if c == "\\":
                if after and after != "\n":
                    put(c + after, after)
                i += 2
            elif c == "'" or (c == "$" and after == "'"):
                start = i + (2 if c == "$" else 1)
                j = start
                while j < end and text[j] != "'":
                    j += 2 if c == "$" and text[j] == "\\" else 1
                if j >= end:
                    self.ok = False
                put(text[i:j + 1], text[start:j])
                i = j + 1
            elif c == '"':
                put(c, "")
                i += 1
                while i < end and text[i] != '"':
                    if text[i] == "\\" and i + 1 < end:
                        nxt = text[i + 1]
                        if nxt != "\n":
                            put(text[i:i + 2],
                                nxt if nxt in '"\\$`' else text[i:i + 2])
                        i += 2
                    elif text.startswith("$((", i):
                        self.ok = False
                        put("$", "$")
                        i += 1
                    elif text.startswith("$(", i):
                        i = substitute(i + 2, ")", "$(\u2026)")
                    elif text[i] == "`" and closer != "`":
                        i = substitute(i + 1, "`", "`\u2026`")
                    else:
                        put(text[i], text[i])
                        i += 1
                if i >= end:
                    self.ok = False
                put('"', "")
                i += 1
            elif c == "`":
                if closer == "`":
                    end_step()
                    return i + 1
                i = substitute(i + 1, "`", "`\u2026`")
            elif text.startswith("$((", i):
                self.ok = False
                put("$", "$")
                i += 1
            elif c == "$" and after == "(":
                i = substitute(i + 2, ")", "$(\u2026)")
            elif c in "<>" and after == "(":
                i = substitute(i + 2, ")", c + "(\u2026)")
            elif c == "#" and not started[0]:
                while i < end and text[i] != "\n":
                    i += 1
            elif c in " \t":
                end_word()
                i += 1
            elif c == "\n":
                end_step()
                i += 1
                for mark, tabs in heredocs:
                    closed = False
                    while i < end and not closed:
                        stop = text.find("\n", i)
                        stop = end if stop < 0 else stop
                        line = text[i:stop]
                        closed = (line.lstrip("\t") if tabs else line) == mark
                        i = stop + 1
                    if not closed:
                        self.ok = False
                del heredocs[:]
            elif c == "<" and after == "<" and not text.startswith("<<<", i):
                end_word()
                match = re.compile(
                    r"<<(-?)[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\""
                    r"|\\?([^\s;&|<>()]+))").match(text, i)
                if not match:
                    self.ok = False
                    i += 2
                    continue
                mark = next(g for g in match.groups()[1:] if g is not None)
                heredocs.append((mark, match.group(1) == "-"))
                i = match.end()
            elif c in "<>" or (c == "&" and after == ">"):
                if started[0] and "".join(word).isdigit():
                    del word[:], bare[:]
                    started[0] = False
                end_word()
                op = re.compile(r"<<<|&>>?|>>|>\||>&|<&|<>|>|<").match(text, i)
                flags["redirect"] = op.group(0)
                i = op.end()
            elif c in ";&|":
                end_step()
                i += 2 if after in ("&", "|", ";") else 1
            elif c == "(":
                end_step()
                depth += 1
                i += 1
            elif c == ")":
                end_step()
                if depth:
                    depth -= 1
                elif closer == ")":
                    return i + 1
                else:
                    self.ok = False
                i += 1
            else:
                put(c, c)
                i += 1
        end_step(unfinished=not self.whole)
        if closer or heredocs or depth:
            self.ok = False
        return end


def steps(command, whole=True):
    """`(steps, understood)`. A chain is matched step by step; comments,
    here-document bodies and redirects are not part of a step. An unclosed
    quote, substitution or here-document, `$((` or a cut command makes
    `understood` false; in a cut command the step the text ran out in is
    marked unfinished."""
    scan = _Scan(str(command or ""), whole)
    try:
        scan.level(0, "", False)
    except RecursionError:
        return [], False
    return scan.found, scan.ok and whole


# --- matching a row ---------------------------------------------------------

_BASH_ROW = re.compile(r"^\s*Bash\((.*)\)\s*$", re.DOTALL)
_TAKES_ARG = {
    "env": ("-u", "--unset", "-C", "--chdir"),
    "timeout": ("-k", "--kill-after", "-s", "--signal"),
    "nice": ("-n",),
    "xargs": ("-n", "-I", "-P", "-L", "-d", "-E", "-s"),
    "nohup": (), "stdbuf": ("-i", "-o", "-e"), "time": (), "command": (),
    "exec": ("-a",),
}


def _spec(row):
    match = _BASH_ROW.match(str(row or ""))
    return _SPACES.sub(" ", match.group(1)).strip() if match else ""


def _program_at(words):
    """Where the program starts, past assignments and wrappers."""
    i, end = 0, len(words)
    while i < end:
        word = words[i]
        if _ASSIGN.match(word):
            i += 1
            continue
        if word not in _TAKES_ARG or i + 1 >= end:
            break
        if word == "command" and words[i + 1] in ("-v", "-V"):
            break
        i += 1
        while i < end and (words[i].startswith("-") or (
                word == "env" and _ASSIGN.match(words[i]))):
            i += 2 if words[i] in _TAKES_ARG[word] else 1
        if word == "timeout":
            i += 1
    return i if i < end else 0


def _texts(step):
    """Every form of one step a row is tried on."""
    at = _program_at(step.words)
    for words in (step.raw, step.words):
        yield " ".join(words)
        rest = words[at:]
        yield " ".join(rest)
        if rest and "/" in rest[0]:
            yield " ".join([rest[0].rsplit("/", 1)[-1]] + rest[1:])


def _wild(parts, text):
    """Whether `text` is the literal `parts` with anything between them. One
    pass left to right: a project writes its own rows, and a pattern engine
    would backtrack for ever on a row with many stars."""
    head, tail = parts[0], parts[-1]
    if not text.startswith(head):
        return False
    at = len(head)
    for part in parts[1:-1]:
        at = text.find(part, at)
        if at < 0:
            return False
        at += len(part)
    return len(text) - len(tail) >= at and text.endswith(tail)


def catches(row, step):
    """Whether one `Bash(...)` row stops one step."""
    spec = _spec(row)
    if not spec or (step.unfinished and not spec.endswith("*")):
        return False
    if spec.endswith(":*"):
        prefix = spec[:-2].strip()
        if not prefix or "*" in prefix:
            return False
        return any(t == prefix or t.startswith(prefix + " ")
                   for t in _texts(step))
    if "*" not in spec:
        return any(t == spec for t in _texts(step))
    if spec.endswith(" *") and spec.count("*") == 1:
        bare = spec[:-2]
        return any(t == bare or t.startswith(bare + " ")
                   for t in _texts(step))
    parts = spec.split("*")
    return any(_wild(parts, t) for t in _texts(step))


def caught(rows, command):
    """Whether any row stops any step of `command`."""
    found, _ = steps(command)
    return any(catches(row, step) for row in rows for step in found)


# --- what a permission prompt shows ------------------------------------------

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f"}


def visible(input_preview, description):
    """`(command, whole)` from a prompt row. The preview is the tool input as
    JSON, cut with an ellipsis; a cut one is read as far as it goes."""
    preview = str(input_preview or "")
    text, whole = None, True
    try:
        data = json.loads(preview)
        if isinstance(data, dict) and isinstance(data.get("command"), str):
            text = data["command"]
    except (ValueError, RecursionError):
        start = re.search(r'"command"\s*:\s*"', preview)
        if start:
            out, i, whole = [], start.end(), False
            while i < len(preview):
                c = preview[i]
                if c == '"':
                    whole = True
                    break
                if c == "\\":
                    code = preview[i + 1:i + 2]
                    if code == "u":
                        digits = preview[i + 2:i + 6]
                        if not re.fullmatch(r"[0-9a-fA-F]{4}", digits):
                            break
                        out.append(chr(int(digits, 16)))
                        i += 6
                        continue
                    if not code or code == "\u2026":
                        break
                    out.append(_ESCAPES.get(code, code))
                    i += 2
                    continue
                out.append(c)
                i += 1
            text = "".join(out)
            if not whole and preview.endswith("\u2026"):
                text = text.rstrip("\u2026") + "\u2026"
    if text is None:
        text = str(description or "")
    if text.endswith("\u2026"):
        text, whole = text[:-1], False
    return text, whole


# --- a step that only looks ---------------------------------------------------

_LOOKS = frozenset("""
    cat head tail wc ls cmp diff grep egrep fgrep cd pwd echo printf stat file
    shasum cut true test [""".split())
_GIT_LOOKS = frozenset(
    "diff log show status ls-files blame grep rev-parse".split())
_ADDRESS = r"(?:\d+|\$|/(?:[^/\\]|\\.)*/)"
_PRINT = r"(?:%s(?:,\+?%s)?)?p" % (_ADDRESS, _ADDRESS)
_PRINT_ONLY = re.compile(r"\s*%s(?:\s*;\s*%s)*\s*;?\s*" % (_PRINT, _PRINT))


def _sed_prints(args):
    if "-n" not in args:
        return False
    scripts, files, i = [], [], 0
    while i < len(args):
        arg = args[i]
        if arg == "-e":
            scripts.extend(args[i + 1:i + 2])
            i += 2
            continue
        if arg.startswith("-") and arg not in ("-n", "-E", "-r"):
            return False
        if not arg.startswith("-"):
            files.append(arg)
        i += 1
    scripts = scripts or files[:1]
    return bool(scripts) and all(_PRINT_ONLY.fullmatch(s) for s in scripts)


def only_reads(step):
    """Whether a step is on the closed list of commands that only look."""
    if step.writes or step.subst or step.inside or step.unfinished:
        return False
    words = step.words
    while words and _ASSIGN.match(words[0]):
        words = words[1:]
    if not words:
        return True
    name, args = words[0], words[1:]
    if name in _LOOKS:
        return True
    if name == "sed":
        return _sed_prints(args)
    if name == "find":
        return not any(a in ("-exec", "-execdir", "-ok", "-okdir", "-delete",
                             "-fls") or a.startswith("-fprint") for a in args)
    if name == "git" and args and args[0] in _GIT_LOOKS:
        return not any(
            a.startswith(("--output", "--ext-diff", "--textconv",
                          "--open-files-in-pager"))
            or (args[0] == "grep" and a.startswith("-O")) for a in args)
    return False


_INTERPRETER = re.compile(r"(?:python[0-9.]*|bash|sh|zsh|perl)\Z")


def feeds_interpreter(step):
    """Whether a step can run what another step printed: an interpreter given
    no script, or one started by `xargs`."""
    words = step.words
    at = _program_at(words)
    if words[:1] == ["sudo"]:
        at = max(at, 1)
    rest = words[at:]
    if not rest or not _INTERPRETER.match(rest[0].rsplit("/", 1)[-1]):
        return False
    return "xargs" in words[:at] or all(w.startswith("-") for w in rest[1:])


# --- what a row guards --------------------------------------------------------

_SECRET = frozenset(
    "env key token secret password passwd credential pem".split())
_TOOL = frozenset("""
    device adb fastboot flash mtk install deploy publish release push upload
    delete remove rm pay buy""".split())


def guarded(row):
    """The name a row that starts with `*` can catch by accident, else ""."""
    spec = _spec(row)
    if not spec.startswith("*"):
        return ""
    if spec.endswith(":*"):
        spec = spec[:-2]
    names = [n for n in re.findall(r"[A-Za-z0-9_.-]+", spec)
             if len(n) >= 3 and not n.startswith("-")]
    return names[-1] if names else ""


def _holds(text, words):
    parts = re.split(r"[^a-z0-9]+", text.lower())
    return any(p in words or (p.endswith("s") and p[:-1] in words)
               for p in parts)


def is_secret(name, row):
    return _holds(name + " " + str(row), _SECRET)


def _found(root, name):
    """The project's regular files called `name`: a bounded walk, no links."""
    out, seen = [], 0
    top = os.path.realpath(root)
    for here, dirs, files in os.walk(top):
        depth = here[len(top):].count(os.sep)
        dirs[:] = sorted(d for d in dirs if d not in _WALK_SKIP)
        if depth >= _WALK_DEPTH:
            dirs[:] = []
        seen += len(files) + len(dirs)
        if name in files:
            path = os.path.join(here, name)
            try:
                if stat.S_ISREG(os.lstat(path).st_mode):
                    out.append(path[len(top) + 1:])
            except OSError:
                pass
        if seen > _WALK_ENTRIES:
            break
    return out


def kind(root, name, row):
    """`secret`, `tool` or `script`; the first that fits. A device or
    publishing word anywhere in the row makes it a `tool` rule."""
    if is_secret(name, row):
        return "secret"
    files = _found(root, name) if name else []
    if any(_holds(text, _TOOL) for text in [name, _spec(row)] + files):
        return "tool"
    return "script" if name.endswith(".py") and files else "tool"


RUNS = (
    "python3 {n}", "python3 {n} a", "python3 tools/{n} a", "python3 tools/{n}",
    "/usr/bin/python3 tools/{n} a", "python3 -I tools/{n} a",
    "cd tools && python3 {n} a", "V=1 python3 tools/{n} a",
    "env V=1 python3 tools/{n} a", "timeout 5 python3 tools/{n} a",
    "bash -c 'python3 tools/{n} a'", "sh -c 'python3 tools/{n} a'",
    "echo a | xargs python3 tools/{n}", "echo $(python3 tools/{n} a)",
    'python3 "tools/{n}" a')

_READS = ("cat", "sed -n 1,20p", "grep -n x", "ls -l", "wc -l", "cmp", "diff",
          "git diff --", "git log --")
READS = tuple(
    command + " tools/{n}" + tail
    for command in _READS for tail in ("", " notes.txt")
) + ("cd sub; head -5 ../tools/{n}", "cd sub; head -5 ../tools/{n} ../notes.txt",
     "grep -n {n} notes.txt")

_RUNNER = re.compile(
    r"\b(pytest|unittest|swift test|xcodebuild test|npm (?:run )?test"
    r"|yarn test|pnpm test|go test|cargo test|jest|vitest|tox|node --test)\b")


def _read(root, rel):
    """A regular file inside `root`, bounded; None when there is none."""
    path = os.path.realpath(os.path.join(root, rel))
    if not path.startswith(os.path.realpath(root).rstrip(os.sep) + os.sep):
        return None
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None
        with open(path, "rb") as handle:
            return handle.read(_FILE_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return None


def _permissions(text, key):
    """The strings under `permissions.<key>`; None when the text is not
    settings at all."""
    try:
        data = json.loads(text)
        perms = data.get("permissions") or {}
        return [r.strip() for r in perms.get(key) or []
                if isinstance(r, str) and r.strip()]
    except (ValueError, AttributeError, TypeError, RecursionError):
        return None


def project_tests(root, name):
    """The test commands a project runs, and the two usual ones for `name`."""
    out = []
    for rel in _SETTINGS:
        for row in _permissions(_read(root, rel) or "", "allow") or []:
            spec = _spec(row)
            spec = spec[:-2] if spec.endswith(":*") else spec.replace("*", "")
            out.append(spec.strip())
    out += re.findall(r"`([^`\n]+)`", _read(root, "docs/context.md") or "")
    out = [c for c in out if _RUNNER.search(c)]
    if name:
        out += ["python3 -m unittest tests/test_" + name,
                ".venv/bin/pytest -q tests/test_" + name]
    return out


def _reads(name):
    return [c.replace("{n}", name or "notes.txt") for c in READS]


def narrower(name, old_rows, root):
    """The seven measured rows that start with the program, or [] where they
    are not proven: not a script, an executable one, an old row that by itself
    stops no plain python run (it guards something else), a run form the old
    rows stop and the new would not, or a reading or test command still
    stopped."""
    if not name or not old_rows:
        return []
    if any(kind(root, name, row) != "script" for row in old_rows):
        return []
    for rel in _found(root, name):
        try:
            if os.stat(os.path.join(root, rel)).st_mode & 0o111:
                return []
        except OSError:
            return []
    rows = ["Bash(python* %s)", "Bash(python* %s *)", "Bash(python* */%s)",
            "Bash(python* */%s *)", "Bash(bash *%s*)", "Bash(sh *%s*)",
            "Bash(zsh *%s*)"]
    rows = [row % name for row in rows]
    plain = [form.replace("{n}", name) for form in RUNS[:4]]
    if not all(any(caught([old], run) for run in plain) for old in old_rows):
        return []
    for form in RUNS:
        command = form.replace("{n}", name)
        if caught(old_rows, command) and not caught(rows, command):
            return []
    for command in _reads(name) + project_tests(root, name):
        if caught(rows, command):
            return []
    return rows


def ask_rows_of(root):
    """`(rows, unreadable)`: the project's Bash ask rows, once each."""
    rows, unreadable = [], []
    for rel in _SETTINGS:
        text = _read(root, rel)
        if text is None:
            if os.path.lexists(os.path.join(root, rel)):
                unreadable.append(rel)
            continue
        got = _permissions(text, "ask")
        if got is None:
            unreadable.append(rel)
            continue
        rows += [r for r in got if _spec(r) and r not in rows]
    return rows, unreadable


def wide(root, row):
    """`(kind, name, stopped command)` for a row that also stops reading or
    testing, else None. A rule about a secret is left alone."""
    name = guarded(row)
    if is_secret(name, row):
        return None
    for command in _reads(name) + project_tests(root, name):
        if caught([row], command):
            return kind(root, name, row), name, command
    return None


def wide_scripts(root):
    """`[(row, name)]` of the wide rows that guard a script of the project."""
    rows, _ = ask_rows_of(root)
    found = [(row, wide(root, row)) for row in rows]
    return [(row, got[1]) for row, got in found if got and got[0] == "script"]


# --- the command line ----------------------------------------------------------


def _plain(text):
    return "".join(c if c.isprintable() else " " for c in str(text))


def _finding(level, root, row, got, rows):
    _, name, command = got
    offer = narrower(name, [r for r in rows if guarded(r) == name] or [row],
                     root)
    words = ("narrower: " + ", ".join("`%s`" % r for r in offer)
             + " (proven for python and shell runs only; read what the "
             "script does first)" if offer
             else "no narrower row is proven: a person decides")
    print("%s: %s also stops `%s`; %s" % (
        level, _plain(row), _plain(command), words))


def _git(root, *argv):
    try:
        # A partial clone would fetch a missing object with a program its
        # own git settings name.
        done = subprocess.run(
            ["git", "--no-pager", "-C", root] + list(argv),
            env=dict(os.environ, GIT_NO_LAZY_FETCH="1"),
            stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode:
        return None
    return done.stdout.decode("utf-8", errors="replace")


def _check(root, base):
    before = None
    if base is not None:
        # git runs with the named folder's own settings, so only this
        # project's is ever asked.
        if os.path.realpath(root) != os.path.realpath(_root_of_script()):
            print("BLOCK: --base compares only the project this script is in, "
                  "so no row was compared")
            return 1
        commit = None
        if re.fullmatch(r"[A-Za-z0-9_./~^-]+", base) and base[0] != "-":
            commit = _git(root, "rev-parse", "--verify", "--quiet",
                          base + "^{commit}")
        if commit is None:
            print("BLOCK: --base names no commit here, so no row was compared")
            return 1
        shown = _git(root, "show", commit.strip() + ":./" + _SETTINGS[0])
        before = set(_permissions(shown or "", "ask") or [])
    rows, unreadable = ask_rows_of(root)
    for rel in unreadable:
        print("WARN: %s could not be read, so its rows were not tried" % rel)
    # Only the settings file git holds can bring a new row into a review.
    shared = set(_permissions(_read(root, _SETTINGS[0]) or "", "ask") or [])
    said, blocked = bool(unreadable), False
    for row in rows:
        got = wide(root, row)
        if not got:
            continue
        said = True
        new = (before is not None and got[0] == "script" and row in shared
               and row not in before)
        blocked = blocked or new
        _finding("BLOCK" if new else "WARN", root, row, got, rows)
    if not said:
        print("ask rows: nothing too wide (%d tried)" % len(rows))
    return 1 if blocked else 0


def _section(text, title):
    match = re.search(r"^## %s[ \t]*$(.*?)(?=^## |\Z)" % title, text,
                      re.MULTILINE | re.DOTALL)
    return match.group(1) if match else ""


def _plan(root, path):
    try:
        with open(path, "rb") as handle:
            text = handle.read(_FILE_BYTES).decode("utf-8", errors="replace")
    except OSError:
        print("BLOCK: the plan could not be read, so no ask row was tried")
        return 1
    lines = re.findall(
        r"^[ \t]*(?:(?:[-*+]|\d+\.)[ \t]+)?(?:\*\*)?Ask row:(?:\*\*)?(.*)$",
        text, re.MULTILINE)
    rows = [r for line in lines for r in re.findall(r"`([^`]+)`", line)
            if _spec(r)]
    blocked = False
    for row in rows:
        got = wide(root, row)
        if not got:
            continue
        script = got[0] == "script"
        blocked = blocked or script
        _finding("BLOCK" if script else "WARN", root, row, got, rows)
    if (not lines and re.search(r"ask rows?", text, re.IGNORECASE)
            and re.search(r"^\|[^|\n]*\.claude/settings\.json",
                          _section(text, "Files to change"), re.MULTILINE)):
        print("WARN: this plan changes .claude/settings.json and speaks of an "
              "ask row but names none; put each on its own line as Ask row: "
              "`Bash(<command> *)`, or write Ask row: none")
    if rows:
        first = re.search(r"^1\.[ \t](.*?)(?=^2\.[ \t]|\Z)",
                          _section(text, "Steps"), re.MULTILINE | re.DOTALL)
        if not first or "settings.json" not in first.group(1):
            names = ", ".join(dict.fromkeys(
                guarded(r) or _spec(r) for r in rows))
            print("WARN: make Step 1 the row itself, with Read and Edit: it "
                  "counts from the next command; in a card folder first run "
                  "git update-index --no-skip-worktree .claude/settings.json; "
                  "until then no command names " + _plain(names))
    return 1 if blocked else 0


def _root_of_script():
    """The project whose `.claude` tree holds this copy, else where it runs."""
    here = os.path.realpath(__file__)
    for _ in range(3):
        here = os.path.dirname(here)
    if os.path.basename(here) in (".claude", ".agents"):
        return os.path.dirname(here)
    return os.getcwd()


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["plan"] and len(args) == 2:
        return _plan(_root_of_script(), args[1])
    if args[:1] == ["check"] and len(args) % 2 == 1:
        options = dict(zip(args[1::2], args[2::2]))
        if set(options) <= {"--root", "--base"}:
            root = os.path.abspath(options.get("--root") or _root_of_script())
            return _check(root, options.get("--base"))
    print("usage: ask_rows.py check [--root DIR] [--base REV] | plan FILE")
    return 2


if __name__ == "__main__":
    sys.exit(main())
