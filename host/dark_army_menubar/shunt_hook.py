#!/usr/bin/env python3
"""dark-army-shunt - the shunt guard for Dark Army.

Reads a PreToolUse hook payload (Claude Code, Codex or Grok) from stdin.
When the tool is a whole-file read (`Read` / `read_file`, or a shell
`cat` / `head` / `tail` / `less` / `more`) of a file longer than the
project's shunt threshold, it prints a deny that names the shunt skill;
otherwise it prints nothing. Armed only inside a project that carries
`.claude/skills/shunt/SKILL.md`; never for a reviewer; never for a
session with an exemption marker; never for an instruction file (a skill,
an agent brief, a plan, the root contract), which is read whole because a
summary of a procedure drops the steps.

It has a second job, done first: a command (or a `Read`) that would print
one of Dark Army's protected key files is refused, in every project, for
reviewers too. That half reads the command's text, so it is a partial
guard, not a lock on the file. It also refuses a recursive search that would
print one of those files by sweeping up Dark Army's own folder, whole or
from above. Anything it cannot parse is an allow. It never opens a protected
file. No external dependencies.
"""
# SHUNT_SCRIPT_VERSION: 2027-01-01-search-gaps-4
# boxed-browser: this guard only reads the words of a typed command.

import fnmatch
import functools
import json
import os
import re
import shlex
import stat
import sys

DEFAULT_MIN_LINES = 350
SKILL_MARKER = os.path.join(".claude", "skills", "shunt", "SKILL.md")
SETTINGS_REL = os.path.join(".claude", "settings.json")
# Under the state folder. On a machine upgraded from the old install the old
# `~/.bob-companion` is a link to this same folder, so a marker an older
# wrapper wrote through the old name is found here too.
EXEMPT_DIR_NAME = os.path.join(".dark-army", "shunt-exempt")
# The read-only roles, by the tail of their `agent_type` (`bc-verifier`,
# `xy-bug-auditor`, ...): whichever prefix a project's pack renders.
# Instruction files, relative to the project root: the text an agent
# follows, never surveys. A cheap helper's summary of a runbook loses the
# very steps the run needs, so these are read whole whatever their length.
# Markdown only: a script under a skill folder is code like any other.
INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md",
                     os.path.join("docs", "context.md"))
INSTRUCTION_DIRS = (os.path.join(".claude", "skills"),
                    os.path.join(".agents", "skills"),
                    os.path.join(".claude", "agents"),
                    os.path.join(".claude", "leads"),
                    "plans")
INSTRUCTION_SUFFIX = ".md"
REVIEWER_SUFFIXES = ("-verifier", "-bug-auditor",
                     "-integration-reviewer", "-security-reviewer")
READ_TOOLS = ("Read", "read_file")
SHELL_TOOLS = ("Bash", "bash", "shell")
# The shell commands that put a whole file into the transcript. `grep`,
# `rg`, `sed -n`, `awk`, `wc` and anything piped through another command
# are not on it, and `head` / `tail` with a count at or under the
# threshold are allowed below.
WHOLE_FILE_COMMANDS = ("cat", "head", "tail", "less", "more")
SESSION_ID_KEYS = ("session_id", "sessionId", "parentSessionId",
                   "parent_session_id")
SESSION_ENV_KEYS = ("CLAUDE_CODE_SESSION_ID", "GROK_SESSION_ID",
                    "CODEX_THREAD_ID", "CODEX_SESSION_ID")
MAX_WALK_DEPTH = 40
# Bounded reads: the settings file and the counted file. A file past the
# scan cap is reported as "more than" the lines counted so far.
MAX_SETTINGS_BYTES = 1 << 20
MAX_SCAN_BYTES = 4 << 20
CHUNK = 1 << 16
REASON = ("{lines} lines{scope}: over Dark Army's {threshold}-line shunt "
          "threshold. Use the shunt skill - python3 "
          ".claude/skills/shunt/bulk_read.py --question '...' {path} - or, "
          "if you are a read-only reviewer, "
          "python3 .claude/skills/shunt/exempt.py on. A writer reads a "
          "section with sed -n or Read with limit.")


def _first(payload, *keys):
    for key in keys:
        value = payload.get(key)
        if value not in (None, ""):
            return value
    return None


def _home():
    try:
        return os.path.realpath(os.path.expanduser("~"))
    except OSError:
        return ""


def _project_root(cwd):
    """The nearest ancestor of `cwd` (home skipped) carrying the shunt
    skill, or "". The same walk as the notify script's `_project_key`,
    for the same reason: a session under $HOME must never arm on a
    skill somebody mirrored into `~/.claude/skills/`."""
    try:
        start = os.path.realpath(cwd or os.getcwd())
    except OSError:
        return ""
    home = _home()
    here = start
    for _ in range(MAX_WALK_DEPTH):
        if not here:
            break
        if here != home and os.path.isfile(os.path.join(here, SKILL_MARKER)):
            return here
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return ""


def _positive_int(value):
    try:
        if isinstance(value, bool):
            return 0
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def _threshold(root):
    """`BOB_SHUNT_MIN_LINES` in the environment, else `env.BOB_SHUNT_MIN_LINES`
    in the project's `.claude/settings.json` (read here so Codex and Grok
    honour it too), else the default."""
    from_env = _positive_int(os.environ.get("BOB_SHUNT_MIN_LINES"))
    if from_env:
        return from_env
    try:
        with open(os.path.join(root, SETTINGS_REL), "r", encoding="utf-8") as fh:
            settings = json.loads(fh.read(MAX_SETTINGS_BYTES))
    except (OSError, ValueError):
        settings = None
    if isinstance(settings, dict):
        env = settings.get("env")
        if isinstance(env, dict):
            from_project = _positive_int(env.get("BOB_SHUNT_MIN_LINES"))
            if from_project:
                return from_project
    return DEFAULT_MIN_LINES


def _session_ids(payload):
    ids = []
    for key in SESSION_ID_KEYS:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            ids.append(value.strip())
    for key in SESSION_ENV_KEYS:
        value = os.environ.get(key, "")
        if value.strip():
            ids.append(value.strip())
    return ids


def _exempt(payload):
    agent = _first(payload, "agent_type", "agentType", "subagent_type",
                   "subagentType")
    if isinstance(agent, str):
        name = agent.strip().lower()
        if any(name.endswith(suffix) for suffix in REVIEWER_SUFFIXES):
            return True
    folder = os.path.join(os.path.expanduser("~"), EXEMPT_DIR_NAME)
    for sid in _session_ids(payload):
        if "/" in sid or sid in (".", ".."):
            continue
        if os.path.isfile(os.path.join(folder, sid)):
            return True
    return False


def _looks_binary(chunk):
    """A NUL byte or a UTF-8 failure inside the first chunk (a cut
    multibyte character at its very end is not one) means a PNG, a PDF,
    a database: its newline bytes are not lines and it is never over."""
    if b"\x00" in chunk:
        return True
    try:
        chunk.decode("utf-8")
    except UnicodeDecodeError as err:
        return err.start < len(chunk) - 3
    return False


def _count_lines(path, byte_cap=None, from_end=False):
    """`(lines, complete)` for a regular text file, `None` for anything
    else. Opened O_NONBLOCK on a regular-fd test so a FIFO or a device
    can never hang the hook; read in chunks up to the scan cap, or up to
    `byte_cap` when the read itself is bounded in bytes (`head -c`),
    counted from `size - byte_cap` when it is `tail -c`'s bound
    (`from_end`), so only the bytes that read would show are counted."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return None
        cap = MAX_SCAN_BYTES if byte_cap is None else min(byte_cap, MAX_SCAN_BYTES)
        mid_file = False
        if from_end and byte_cap is not None and info.st_size > byte_cap:
            os.lseek(fd, info.st_size - byte_cap, os.SEEK_SET)
            mid_file = True
        lines = 0
        seen = 0
        last = b""
        first = True
        while seen < cap:
            chunk = os.read(fd, min(CHUNK, cap - seen))
            if not chunk:
                break
            if first:
                first = False
                probe = chunk
                if mid_file:
                    # A seek can land inside a multibyte character; its
                    # continuation bytes are not a sign of a binary.
                    skip = 0
                    while skip < 3 and skip < len(probe) and 0x80 <= probe[skip] < 0xC0:
                        skip += 1
                    probe = probe[skip:]
                if _looks_binary(probe):
                    return None
            seen += len(chunk)
            lines += chunk.count(b"\n")
            last = chunk
        if seen >= cap:
            return lines, False
        if last and not last.endswith(b"\n"):
            lines += 1
        return lines, True
    except OSError:
        return None
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _resolve(raw, cwd):
    text = str(raw or "").strip()
    if not text:
        return ""
    text = os.path.expanduser(text)
    if not os.path.isabs(text):
        text = os.path.join(cwd or os.getcwd(), text)
    return os.path.realpath(text)


def _instruction_file(path, root):
    """Whether the resolved `path` is one of the project's instruction
    files: a root contract named in `INSTRUCTION_FILES`, or a markdown file
    anywhere under an `INSTRUCTION_DIRS` folder."""
    if not path or not root or not path.endswith(INSTRUCTION_SUFFIX):
        return False
    try:
        rel = os.path.relpath(path, root)
    except ValueError:
        return False
    if rel.startswith(os.pardir + os.sep) or rel == os.pardir:
        return False
    if rel in INSTRUCTION_FILES:
        return True
    return any(rel.startswith(folder + os.sep) for folder in INSTRUCTION_DIRS)


def _over(path, threshold, byte_cap=None, from_end=False):
    """`(lines_text, over)`: the count as words for the reason, and
    whether it is over the threshold. A path that is not a readable
    regular text file is never over. With `byte_cap` only the bytes
    that read would show are counted (the first N, or the last N with
    `from_end`), so bytes are never compared to lines."""
    counted = _count_lines(path, byte_cap, from_end)
    if counted is None:
        return "", False
    lines, complete = counted
    if lines <= threshold:
        return str(lines), False
    return (str(lines) if complete else "more than " + str(lines)), True


def _bounded_read(tool_input, threshold):
    """A `Read` that asks for a slice at or under the threshold is an
    edit reading its section, not a whole-file read."""
    limit = _positive_int(tool_input.get("limit"))
    if limit and limit <= threshold:
        return True
    start = _positive_int(tool_input.get("start_line"))
    end = _positive_int(tool_input.get("end_line"))
    if start and end and end >= start and end - start + 1 <= threshold:
        return True
    return False


def _check_read(tool_input, cwd, threshold, root=""):
    """The offending `(path, lines)` for a Read, or None."""
    raw = _first(tool_input, "file_path", "path", "filePath")
    if not isinstance(raw, str):
        return None
    if tool_input.get("pages"):
        return None     # a PDF read, paged by the harness itself
    if _bounded_read(tool_input, threshold):
        return None
    path = _resolve(raw, cwd)
    if not path or _instruction_file(path, root):
        return None
    lines, over = _over(path, threshold)
    return (raw, lines, "") if over else None


def _shell_text(command):
    """The command as one string. Codex's `shell` carries an argv list,
    usually `["bash", "-lc", "<command>"]`; the last element is the
    command a person would have typed."""
    if isinstance(command, list):
        parts = [str(p) for p in command]
        shell = os.path.basename(parts[0]) in ("bash", "sh", "zsh")
        if len(parts) >= 3 and shell and parts[1] in ("-lc", "-c", "-lic", "-ic"):
            return parts[-1]
        return " ".join(parts)
    return str(command or "")


_SEGMENTS = re.compile(r"\|\||&&|;|\n")
_COUNT_FLAG = re.compile(r"^-(n|c)?(\d+)$")
# `<<EOF`, `<< EOF`, `<<-EOF`, `<<'EOF'`; never the here-string `<<<`.
_HEREDOC = re.compile(r"""(?<!<)<<(?!<)-?\s*(['"]?)([A-Za-z_][\w.-]*)\1""")
# A token sending the segment's stdout to a file: `>`, `>>`, `1>`, `&>`,
# attached (`>copy.txt`) or not. `2>` is stderr and `>&2` is no file.
_STDOUT_TO_FILE = re.compile(r"^(&?>>?|1>>?)(?!&)")


def _count_value(text, command):
    """`(kind, n)` for one count word, `None` when it is unbounded: a
    `+`-prefixed tail count (`tail -n +2`, everything from line 2) and
    a `-`-prefixed head count (`head -n -5`, everything but the last 5)
    each read nearly the whole file."""
    text = str(text)
    if text.startswith("+"):
        if command == "tail":
            return None
        text = text[1:]
    elif text.startswith("-"):
        if command == "head":
            return None
        text = text[1:]
    n = _positive_int(text)
    return n if n else None


def _count_arg(command, tokens):
    """`head` / `tail`'s own bound, when it has one: `("lines", N)` for
    `-n N`, `-nN`, `-N`, `--lines=N`; `("bytes", N)` for `-c N`,
    `--bytes=N`. None when unbounded."""
    for i, tok in enumerate(tokens):
        if tok in ("-n", "--lines", "-c", "--bytes"):
            if i + 1 >= len(tokens):
                return None
            n = _count_value(tokens[i + 1], command)
            if n is None:
                return None
            return ("bytes" if tok in ("-c", "--bytes") else "lines"), n
        if tok.startswith("--lines=") or tok.startswith("--bytes="):
            n = _count_value(tok.split("=", 1)[1], command)
            if n is None:
                return None
            return ("bytes" if tok.startswith("--bytes=") else "lines"), n
        m = _COUNT_FLAG.match(tok)
        if m:
            n = _positive_int(m.group(2)) or 1
            return ("bytes" if m.group(1) == "c" else "lines"), n
    return None


def _strip_heredocs(text):
    """The command text with every heredoc body removed: from the line
    after a `<<WORD` token to the line that is only `WORD`. A `cat
    <<'EOF' > script.sh` whose body says `cat big.py` writes a file, it
    reads none."""
    out = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        m = _HEREDOC.search(line)
        if not m:
            continue
        word = m.group(2)
        dash = m.group(0).startswith("<<-")
        while i < len(lines):
            body = lines[i]
            i += 1
            if (body.lstrip("\t") if dash else body) == word:
                break
    return "\n".join(out)


def _check_shell(tool_input, cwd, threshold, root=""):
    """The offending `(path, lines)` for a shell command, or None."""
    text = _shell_text(_first(tool_input, "command", "cmd"))
    if not text.strip():
        return None
    workdir = _first(tool_input, "workdir", "cwd", "working_directory")
    if isinstance(workdir, str) and workdir.strip():
        cwd = workdir.strip()
    for segment in _SEGMENTS.split(_strip_heredocs(text)):
        if "|" in segment:
            continue      # piped through something else: bounded by it
        try:
            tokens = shlex.split(segment, posix=True)
        except ValueError:
            tokens = segment.split()
        while tokens and ("=" in tokens[0] and not tokens[0].startswith("-")):
            tokens = tokens[1:]     # FOO=bar cat big.py
        if not tokens:
            continue
        command = os.path.basename(tokens[0])
        if command == "cd" and len(tokens) > 1:
            cwd = _resolve(tokens[1], cwd) or cwd   # cd sub && cat ../big.py
            continue
        if command not in WHOLE_FILE_COMMANDS:
            continue
        args = tokens[1:]
        if any(_STDOUT_TO_FILE.match(tok) for tok in args):
            continue      # cat big.py > copy.txt: a file, not the transcript
        byte_cap = None
        from_end = False
        if command in ("head", "tail"):
            bound = _count_arg(command, args)
            if bound is not None:
                kind, n = bound
                if n <= threshold:
                    continue      # N lines, or N bytes holding at most N lines
                if kind == "bytes":
                    byte_cap = n
                    from_end = command == "tail"
        candidates = []
        skip = False
        read_next = False
        for tok in args:
            if skip:
                skip = False
                continue
            if tok.startswith("<<"):
                break     # a heredoc: the rest of the line is its word
            if tok in ("2>", "2>>"):
                skip = True
                continue
            if tok == "<":
                read_next = True
                continue
            if tok.startswith("-") and not read_next:
                continue
            read_next = False
            candidates.append(tok)
        for raw in candidates:
            path = _resolve(raw, cwd)
            if not path or _instruction_file(path, root):
                continue
            lines, over = _over(path, threshold, byte_cap, from_end)
            if over:
                scope = ""
                if byte_cap is not None and lines.startswith("more than"):
                    scope = " in the %s %d bytes" % (
                        "last" if from_end else "first", byte_cap)
                return raw, lines, scope
    return None


# --- the key check ------------------------------------------------------------

# A protected file is `key` in one of these folders (anywhere but directly
# under the home folder), or one of `STATE_SECRETS` in Dark Army's own.
KEY_DIR_NAMES = (".dark-army", ".bob-companion")
STATE_SECRETS = ("api-token", "relay.json", "devices.json", "grok-bot.json",
                 "grok-bot.secrets", "grok-bot-mcp-token", "offsite.env",
                 "router-settings.json", "analytics.json")
# Let through inside `$(...)` alone: a probe recipe holds the session token in
# a variable and never prints it.
CAPTURABLE = "api-token"
KEY_REASON = (
    "Refused by Dark Army: this command would print a protected key file. "
    "If this was a `grep -r` over a project, add --exclude-dir=.dark-army "
    "and run it again (rg: -g '!.dark-army'; a folder with the old name: "
    "--exclude-dir=.bob-companion). In "
    "~/.dark-army that does not help: search one file, one subfolder, or "
    "only the logs (--include='*.jsonl', rg -g '*.jsonl'). "
    "Do not try another spelling; if you truly need the file, ask the person.")
MAX_COMMAND_CHARS = 200000
MAX_NESTING = 3
SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
SHELL_VALUE_FLAGS = ("--rcfile", "--init-file")
# The words that run the command after them, and the options of each that take
# the next word as their value (`-n` is a number to `nice`, a switch to `sudo`).
WRAPPERS = {
    "command": (), "nohup": (), "time": ("-o",), "nice": ("-n",),
    "exec": ("-a",), "env": ("-u", "-C", "-P", "-S"),
    "sudo": ("-u", "-g", "-C", "-D", "-R", "-T", "-U", "-h", "-p")}
# These run a command found among their own arguments.
CARRIERS = ("xargs", "find")
KEYWORDS = ("if", "then", "else", "elif", "do", "while", "until", "!", "{",
            "}", "fi", "done", "esac")
NAME_ONLY = ("ls", "stat", "test", "[", "[[", "rm", "chmod", "mkdir",
             "touch", "echo", "printf")
# These print the text they are piped, and open none of the files it names.
TEXT_FILTERS = (
    "head", "tail", "sort", "uniq", "wc", "cat", "grep", "egrep", "fgrep",
    "rg", "sed", "cut", "tr", "awk", "tee", "nl", "column", "less", "more")
# The option that makes one open them, as far as it can be cut short: GNU's
# `--files0-from`, and `--from` of the assistant's own `grep`.
LIST_OPTIONS = {"sort": "--fil", "grep": "--from"}
GROUP_ENDS = ("}", "fi", "done", "esac")
NAME_ONLY_GIT = ("check-ignore", "ls-files", "status", "add", "rm", "log")
GIT_VALUE_FLAGS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace")
GREPS = ("grep", "egrep", "fgrep")
INTERPRETERS = ("python", "perl", "ruby", "node", "osascript",
                "awk", "gawk")
# Search options that take a value, per family.
GREP_SHORT = "efmABCDd"
RG_SHORT = "efgtTmABCEMdjr"
GIT_GREP_SHORT = "efmABC"
LONG_VALUES = frozenset((
    "--regexp", "--file", "--max-count", "--after-context", "--before-context",
    "--context", "--exclude", "--include", "--exclude-dir", "--include-dir",
    "--label", "--directories", "--devices", "--binary-files", "--glob",
    "--iglob", "--type", "--type-not", "--type-add", "--encoding",
    "--max-columns", "--max-depth", "--threads", "--replace", "--sort",
    "--sortr", "--colors", "--max-filesize", "--pre", "--pre-glob",
    "--ignore-file", "--context-separator", "--engine"))
# `--include-dir` and `--exclude-dir` as far as they can be cut short.
CUT_FOLDER_FLAGS = ("--include-d", "--exclude-d")
TIMEOUTS = ("timeout", "gtimeout")
TIMEOUT_VALUE_FLAGS = ("-s", "-k", "--signal", "--kill-after")
MAX_BRACE_WORDS = 64
MAX_BRACE_CHARS = 4096
_ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*\+?=")
_ENV_PREFIX = re.compile(r"^\$(\{HOME\}|HOME\b|\{PWD\}|PWD\b)")
_SPELLED = re.compile("(?:%s)/(?:%s)(?![\\w.-])" % (
    "|".join(map(re.escape, KEY_DIR_NAMES)),
    "|".join(map(re.escape, ("key",) + STATE_SECRETS))), re.IGNORECASE)
_SPELLED_STOP = " \t\n'\"`(),;=:<>[]{}|&"
_META = "*?["
# A class stops at a nested `[`, or a run of `[:` takes cubic time.
_BRACKET = re.compile(r"\[[!^]?\]?(?:\[[:.=][^\[\]]*\]|[^\]])*\]")


@functools.lru_cache(maxsize=1024)
def _loose(pattern):
    """A typed pattern with each bracket and escaped character read as `?`.
    Python and the tools read those differently (`[^a]`, `[[:alpha:]]`), and
    Python 3.9 raises on `[e-a]`, which would end the whole check."""
    if len(pattern) > MAX_BRACE_CHARS:
        return "*"
    read = _BRACKET.sub("?", re.sub(r"\\.", "?", pattern))
    # An opener left over is slow to translate; `?` takes in as much.
    return read.replace("[", "?").lower()


class _Word:
    """One shell word: its text, the same text as an `fnmatch` pattern
    (quoted metacharacters made literal) and whether it is a wildcard."""

    def __init__(self):
        self.text = []
        self.pattern = []
        self.magic = False
        self.bracket = False
        self.brace = False

    def add(self, chars, quoted):
        for c in chars:
            if c == "{" and not quoted:
                self.brace = True
            self.text.append(c)
            if c not in _META:
                self.pattern.append(c)
            elif quoted:
                self.pattern.append("[" + c + "]")
            else:
                self.pattern.append(c)
                if c == "[":
                    self.bracket = True
                else:
                    self.magic = True
        if not quoted and "]" in chars and self.bracket:
            self.magic = True

    def done(self):
        self.value = "".join(self.text)
        self.glob = "".join(self.pattern)
        return self


class _Command:
    def __init__(self, piped=False):
        self.words = []
        self.inputs = []
        self.subs = []      # `(text, captured)` of its substitutions
        self.piped = piped
        self.sinks = []     # the texts of its `>(...)`
        self.redirected = False
        self.listed = False  # what it prints may be read as file names
        self.enter = False  # it follows a `(`
        self.leave = False  # it follows a `)`


def _closing_paren(text, start):
    """The index of the `)` closing the `(` just before `start`; quote
    aware. ValueError when there is none."""
    depth = 1
    i = start
    size = len(text)
    while i < size:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c in "'\"`":
            end = i + 1
            while end < size and text[end] != c:
                end += 2 if (text[end] == "\\" and c != "'") else 1
            if end >= size:
                raise ValueError("unbalanced quote")
            i = end + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if not depth:
                return i
        i += 1
    raise ValueError("unbalanced parenthesis")


def _substitution(text, i, subs):
    """A `$(...)` or backtick substitution at `i`: record its inner text and
    return the index past it, or 0 when `i` starts neither."""
    if text.startswith("$(", i):
        end = _closing_paren(text, i + 2)
        subs.append((text[i + 2:end], True))
        return end + 1
    if text[i] == "`":
        end = i + 1
        while end < len(text) and text[end] != "`":
            end += 2 if text[end] == "\\" else 1
        if end >= len(text):
            raise ValueError("unbalanced backtick")
        subs.append((text[i + 1:end], True))
        return end + 1
    return 0


def _lex(text):
    """The commands of a shell text: a small scanner that
    knows quotes, comments, redirections and separators, so a `;` or a key's
    name inside a quoted message is only text. Raises ValueError."""
    commands = [_Command()]
    word = None
    target = ""     # where the word being read goes: "", "in" or "skip"
    i = 0
    size = len(text)

    def flush():
        nonlocal word, target
        if word is None:
            return
        word.done()
        if target == "in":
            commands[-1].inputs.append(word)
        elif target != "skip":
            commands[-1].words.append(word)
        word = None
        target = ""

    def current():
        nonlocal word
        if word is None:
            word = _Word()
        return word

    while i < size:
        c = text[i]
        if c in " \t\r":
            flush()
            i += 1
        elif c == "\\":
            if text[i + 1:i + 2] != "\n":
                current().add(text[i + 1:i + 2], True)
            i += 2
        elif c == "'" or text.startswith("$'", i):
            start = i + (2 if c == "$" else 1)
            end = text.find("'", start)
            if end < 0:
                raise ValueError("unbalanced quote")
            current().add(text[start:end], True)
            i = end + 1
        elif c == '"':
            i += 1
            current()
            while i < size and text[i] != '"':
                if text[i] == "\\" and text[i + 1:i + 2] in ('"', "\\", "$", "`"):
                    current().add(text[i + 1], True)
                    i += 2
                    continue
                past = _substitution(text, i, commands[-1].subs)
                if past:
                    current().add("$()", True)
                    i = past
                    continue
                current().add(text[i], True)
                i += 1
            if i >= size:
                raise ValueError("unbalanced quote")
            i += 1
        elif c == "`" or text.startswith("$(", i):
            i = _substitution(text, i, commands[-1].subs)
            current().add("$()", True)
        elif c == "#" and word is None:
            end = text.find("\n", i)
            i = size if end < 0 else end
        elif c in "<>" and text[i + 1:i + 2] == "(":
            flush()
            end = _closing_paren(text, i + 2)
            commands[-1].subs.append((text[i + 2:end], False))
            if c == ">":
                commands[-1].sinks.append(text[i + 2:end])
            target = ""     # it was the redirect's own target
            i = end + 1
        elif c in "<>":
            commands[-1].redirected = True
            if word is not None and "".join(word.text).isdigit():
                word = None     # the file descriptor of `2>`
            flush()
            if text.startswith("<<<", i):
                target, i = "skip", i + 3
            elif text.startswith("<<", i):
                target, i = "skip", i + (3 if text[i + 2:i + 3] == "-" else 2)
            elif text[i + 1:i + 2] == "&":
                target, i = "skip", i + 2
            elif c == "<":
                target, i = "in", i + 1
            else:
                target = "skip"
                i += 2 if text[i + 1:i + 2] in (">", "|") else 1
        elif text.startswith("&>", i):
            commands[-1].redirected = True
            flush()
            target = "skip"
            i += 3 if text.startswith("&>>", i) else 2
        elif c in "\n;&|()":
            flush()
            target = ""
            last = commands[-1]
            if c == "\n" and last.piped and not (
                    last.words or last.redirected or last.subs
                    or last.enter or last.leave):
                i += 1      # the pipe goes on: on the next line
                continue
            pipe = c == "|" and text[i + 1:i + 2] != "|"
            commands.append(_Command(piped=pipe))
            commands[-1].enter = c == "("
            commands[-1].leave = c == ")"
            i += 2 if text[i:i + 2] in ("||", "&&", "|&") else 1
        else:
            current().add(c, False)
            i += 1
    flush()
    return commands


def _without_heredocs(text):
    """`text` without its heredoc bodies. A `<<` inside quotes, a comment or
    arithmetic opens none, and neither does one whose closing word never
    comes: text that only looks like a heredoc must hide nothing."""
    if "<<" not in text:
        return text
    out, last, i, size = [], 0, 0, len(text)
    stack = [""]        # "" commands, ")" inside parentheses, '"' quoted
    pending = []
    while i < size:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if stack[-1] == '"':
            if c == '"':
                stack.pop()
            elif text.startswith("$(", i) and not text.startswith("$((", i):
                stack.append(")")
                i += 1
            i += 1
            continue
        if c == "'":
            end = text.find("'", i + 1)
            if end < 0:
                break
            i = end + 1
            continue
        if c == "#" and (i == 0 or text[i - 1] in " \t\n;&|("):
            end = text.find("\n", i)
            i = size if end < 0 else end
            continue
        if text.startswith("((", i):
            end = text.find("))", i + 2)
            if end >= 0:
                i = end + 2
                continue
        if text.startswith("<<<", i):
            i += 3
            continue
        if text.startswith("<<", i):
            match = _HEREDOC.match(text, i)
            if match:
                pending.append((match.group(2),
                                match.group(0).startswith("<<-")))
            i = match.end() if match else i + 2
            continue
        if c == '"':
            stack.append('"')
        elif c == "(":
            stack.append(")")
        elif c == ")" and len(stack) > 1:
            stack.pop()
        elif c == "\n" and pending:
            after = i + 1
            for word, dash in pending:
                closing = re.compile(r"^%s%s$" % (
                    r"\t*" if dash else "", re.escape(word)), re.M)
                found = closing.search(text, after)
                if not found:
                    break
                after = found.end() + 1
            pending = []
            if after > i + 1:
                out.append(text[last:i + 1])
                last = i = after
                continue
        i += 1
    out.append(text[last:])
    return "".join(out)


def _first_brace(text):
    """The alternatives of the first `{a,b}` list in `text`, or None."""
    start = text.find("{")
    while start >= 0:
        depth, commas = 0, []
        for end in range(start, len(text)):
            c = text[end]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if not depth:
                    break
            elif c == "," and depth == 1:
                commas.append(end)
        if not depth and commas:
            edges = [start] + commas + [end]
            return [text[:start] + text[a + 1:b] + text[end + 1:]
                    for a, b in zip(edges, edges[1:])]
        start = text.find("{", start + 1)
    return None


def _braces(text):
    """`text` with its brace lists written out; itself when there is none,
    or too many."""
    if "{" not in text or len(text) > MAX_BRACE_CHARS:
        return [text]
    done, todo = [], [text]
    while todo:
        if len(done) + len(todo) > MAX_BRACE_WORDS:
            return [text]
        item = todo.pop(0)
        parts = _first_brace(item)
        if parts is None:
            done.append(item)
        else:
            todo[:0] = parts
    return done


def _expanded(words):
    """The words as the shell hands them on: unquoted braces written out."""
    out = []
    for word in words:
        values = _braces(word.value) if word.brace else []
        globs = _braces(word.glob) if word.brace else []
        if not values or len(values) != len(globs):
            out.append(word)
            continue
        for value, glob_text in zip(values, globs):
            piece = _Word()
            piece.value, piece.glob, piece.magic = value, glob_text, word.magic
            out.append(piece)
    return out


def _expand(raw, cwd):
    """`raw` with a leading `~`, `$HOME` or `$PWD` filled in."""
    match = _ENV_PREFIX.match(raw)
    if match:
        base = _home() if "HOME" in match.group(1) else cwd
        return base + raw[match.end():] if base else raw
    if raw == "~" or raw.startswith("~/"):
        return _home() + raw[1:]
    return os.path.expanduser(raw) if raw.startswith("~") else raw


def _is_protected(path):
    parent, name = os.path.split(path)
    above, folder = os.path.split(parent)
    name = name.lower()     # the disk ignores letter case
    if folder.lower() not in KEY_DIR_NAMES:
        return False
    at_home = os.path.realpath(above).lower() == _home().lower()
    if name == "key":
        return not at_home
    return at_home and name in STATE_SECRETS


def _protected(raw, cwd):
    """The protected, existing file the literal path `raw` names, or "".
    A link is followed; the file itself is only ever `lstat`ed."""
    if not raw or "\0" in raw:
        return ""
    path = _expand(raw, cwd)
    if not os.path.isabs(path):
        if not cwd:
            return ""
        path = os.path.join(cwd, path)
    for candidate in (os.path.normpath(path), os.path.realpath(path)):
        if _is_protected(candidate) and os.path.lexists(candidate):
            return candidate
    return ""


def _key_folders(start):
    """The key folders holding a key at `start` or above it, the home folder
    skipped: the notify script's walk. No folder is ever listed."""
    found = []
    if not start:
        return found
    home = _home()
    here = os.path.realpath(start)
    for _ in range(MAX_WALK_DEPTH):
        if here.lower() != home.lower():
            for name in KEY_DIR_NAMES:
                folder = os.path.join(here, name)
                if os.path.lexists(os.path.join(folder, "key")):
                    found.append(folder)
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return found


def _component_matches(pattern, name):
    if name.startswith(".") and not pattern.startswith((".", "[.]")):
        return False    # a leading dot has to be typed
    return fnmatch.fnmatchcase(name.lower(), _loose(pattern))


def _path_matches(pattern, path):
    wanted = pattern.split("/")
    parts = path.split("/")
    return (len(wanted) == len(parts)
            and all(_component_matches(w, p) for w, p in zip(wanted, parts)))


def _absolute_pattern(glob_text, cwd):
    """A wildcard word as an absolute, normalised pattern, its literal
    leading folders resolved; "" when it cannot be placed."""
    literal = lambda text: re.sub(r"([*?[])", r"[\1]", text)
    match = _ENV_PREFIX.match(glob_text)
    if match:
        base = _home() if "HOME" in match.group(1) else cwd
        glob_text = literal(base) + glob_text[match.end():]
    elif glob_text == "~" or glob_text.startswith("~/"):
        glob_text = literal(_home()) + glob_text[1:]
    if not os.path.isabs(glob_text):
        if not cwd:
            return ""
        glob_text = literal(cwd) + "/" + glob_text
    parts = os.path.normpath(glob_text).split("/")
    cut = next((i for i, p in enumerate(parts) if any(c in p for c in _META)),
               len(parts))
    if cut > 1:
        head = os.path.realpath("/".join(parts[:cut]))
        parts = head.split("/") + parts[cut:]
    return "/".join(parts)


def _glob_hits(word, cwd):
    """The existing protected files a wildcard word reaches, matched against
    the short list of known ones: nothing is listed or walked."""
    pattern = _absolute_pattern(word.glob, cwd)
    if not pattern:
        return []
    home = _home()
    known = [os.path.join(home, folder, name)
             for folder in KEY_DIR_NAMES for name in STATE_SECRETS]
    known += [os.path.join(folder, "key") for folder in _key_folders(cwd)]
    # A key folder spelled out under another literal folder.
    parts = pattern.split("/")
    for i, part in enumerate(parts):
        prefix = "/".join(parts[:i]) or "/"
        if any(c in prefix for c in _META):
            break
        for name in KEY_DIR_NAMES:
            if (_component_matches(part, name)
                    and prefix.lower() != home.lower()):
                known.append(os.path.join(prefix, name, "key"))
    return [path for path in known
            if _path_matches(pattern, path) and os.path.lexists(path)]


def _word_hits(word, cwd):
    """The protected files one argument names."""
    values = [(word.value, word.glob)]
    if "=" in word.value:
        values.append((word.value.split("=", 1)[1],
                       word.glob.split("=", 1)[-1]))
    # curl's `@file`, alone or after an `=`.
    values += [(value[1:], glob_text[1:]) for value, glob_text in values
               if value.startswith("@")]
    hits = []
    for value, glob_text in values:
        if word.magic:
            piece = _Word()
            piece.value, piece.glob = value, glob_text
            hits.extend(_glob_hits(piece, cwd))
        else:
            found = _protected(value, cwd)
            if found:
                hits.append(found)
    return hits


def _spelled_hits(text, cwd):
    """The protected files an inline program's text spells."""
    hits = []
    for match in _SPELLED.finditer(text):
        start = match.start()
        floor = max(0, start - 4096)
        while start > floor and text[start - 1] not in _SPELLED_STOP:
            start -= 1
        found = _protected(text[start:match.end()], cwd)
        if found:
            hits.append(found)
    return hits


def _refused(hits, captured):
    """Whether any hit is one this place may not print."""
    return any(not (captured and os.path.basename(h) == CAPTURABLE)
               for h in hits)


def _parse_search(words, shorts):
    """`(flags, values, positionals)` of a search command's arguments:
    `flags` the option names, `values` the `(option, word)` pairs of the
    options that take one."""
    flags, values, positionals = [], [], []
    i = 0
    ended = False
    while i < len(words):
        word = words[i]
        text = word.value
        i += 1
        if ended or not text.startswith("-") or text == "-":
            positionals.append(word)
            continue
        if text == "--":
            ended = True
            continue
        name, value = "", None
        if text.startswith("--"):
            name, eq, rest = text.partition("=")
            flags.append(name)
            if eq:
                value = rest
            elif (name not in LONG_VALUES
                    and not name.startswith(CUT_FOLDER_FLAGS)):
                continue
        else:
            for at, letter in enumerate(text[1:], 1):
                flags.append("-" + letter)
                if letter in shorts:
                    name, value = "-" + letter, text[at + 1:] or None
                    break
            if not name:
                continue
        if value is None:
            if i >= len(words):
                continue
            values.append((name, words[i]))
            i += 1
        else:
            piece = _Word()
            piece.add(value, True)
            values.append((name, piece.done()))
    return flags, values, positionals


def _folder_name(text):
    """The folder an exclusion glob names: `**/.dark-army/**` is the folder."""
    text = text.rstrip("/")
    while text.endswith(("/**", "/*")):
        text = text.rsplit("/", 1)[0]
    while text.startswith(("**/", "./", "/")):
        text = text.split("/", 1)[1]
    return text


def _absolute(raw, cwd):
    """The real path a literal word names, or "" when it cannot be placed."""
    path = _expand(raw, cwd)
    if not os.path.isabs(path):
        if not cwd:
            return ""
        path = os.path.join(cwd, path)
    return os.path.realpath(path)


def _sweeps(targets, excluded, cwd, inside, below):
    """Whether a recursive search of `targets` would read a key. `inside`
    judges a key folder the search names or starts in, `below` one it meets
    on the way down, where an exclusion can leave it out."""
    for word in targets:
        if word.magic:
            pattern = _absolute_pattern(word.glob, cwd)
            if any(_path_matches(pattern, k) and inside(k)
                   for k in _key_folders(cwd)):
                return True
            continue
        path = _absolute(word.value, cwd)
        if not path or not os.path.isdir(path):
            continue
        here = path.lower()
        for folder in _key_folders(cwd) + _key_folders(path):
            low = folder.lower()
            if here == low or here.startswith(low + os.sep):
                if inside(folder):
                    return True
            elif (low.startswith(here.rstrip(os.sep) + os.sep)
                    and not any(_leaves_out(e, os.path.basename(folder))
                                for e in excluded)
                    and below(folder)):
                return True
    return False


def _self_ignoring(folder):
    """Whether the key folder's own ignore file is exactly `*`."""
    try:
        fd = os.open(os.path.join(folder, ".gitignore"),
                     os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return False
        return os.read(fd, 64).strip() == b"*"
    except OSError:
        return False
    finally:
        os.close(fd)


def _in_git(folder):
    """Whether a `.git` sits at or above `folder`; `rg` reads no
    `.gitignore` outside a repository."""
    here = folder
    for _ in range(MAX_WALK_DEPTH):
        if os.path.lexists(os.path.join(here, ".git")):
            return True
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return False


def _dot():
    word = _Word()
    word.add(".", True)
    return word.done()


def _exclusions(texts):
    return [_folder_name(part) for text in texts for part in _braces(text)]


def _may_include_key(globs):
    """Whether a search limited to these file globs can still read `key`."""
    return not globs or any(
        fnmatch.fnmatchcase("key", os.path.basename(part))
        # Read the brackets first: a comma in one splits no brace list.
        for glob_text in globs for part in _braces(_loose(glob_text)))


# --- Dark Army's own folder ---------------------------------------------------
# Its secrets are known by name, so the question is whether a search could
# read one: no folder is listed and no file is opened. Unsure means read.

# Options that print file names or counts, never a line. `-L` is one only for
# `grep` and `git grep`; `rg` follows links with it. `--json` prints lines.
NAMES_ONLY_FLAGS = ("-l", "-c", "-q", "--files-with-matches",
                    "--files-without-match", "--count", "--quiet")
# The assistant's `grep` is `ugrep`: more ways to pick files, and `-2` or
# `--depth` goes down folders with no `-r`.
UGREP_FILTERS = frozenset((
    "-g", "--glob", "--iglob", "-O", "--file-extension", "-t", "--file-type",
    "-M", "--file-magic", "--include-from", "--exclude-from"))
UGREP_DEPTH = frozenset(["--depth", "--max-depth"]
                        + ["-%d" % n for n in range(1, 10)])


def _unsure(pattern):
    return "[" in pattern or "\\" in pattern


def _includes(pattern, name):
    """Whether an inclusion glob may take `name` in: by base name, any case."""
    if _unsure(pattern) or "{" in pattern:
        return True     # a one-item brace is not written out
    return fnmatch.fnmatchcase(name, os.path.basename(pattern).lower())


def _grep_takes(pattern, path, targets, cwd):
    """Whether a `grep --include` may take the file `path` in. The Mac's
    `grep` holds it against the whole path as well, spelled from the target as
    typed, and `*` crosses a `/` there."""
    if pattern.endswith("/"):
        return True     # the assistant's own `grep` reads it as a folder
    pattern, path = _loose(pattern), path.lower()
    if fnmatch.fnmatchcase(os.path.basename(path), os.path.basename(pattern)):
        return True
    for word in targets:
        top = cwd if word.magic else _absolute(word.value, cwd)
        typed = "" if word.magic else _expand(word.value, cwd).lower()
        if fnmatch.fnmatchcase(os.path.join(typed, os.path.relpath(
                path, top.lower() or os.sep)), pattern):
            return True
        if word.magic:
            # The shell writes the folder out beside what was typed before it.
            folder, name = os.path.split(path)
            typed = _expand(os.path.dirname(word.value.rstrip("/")), cwd)
            if fnmatch.fnmatchcase(os.path.join(
                    typed.lower(), os.path.basename(folder), name), pattern):
                return True
    return False


def _leaves_out(pattern, name):
    """Whether an exclusion glob surely drops `name`."""
    if "/" in pattern or _unsure(pattern):
        return False
    return fnmatch.fnmatchcase(name, pattern)


def _rg_globs(values):
    """`rg`'s globs as `(is_exclusion, glob, any_depth, fold_case)`, in the
    order it applies them: every `-g` first, then every `--iglob`."""
    found = []
    for options, fold in ((("-g", "--glob"), False), (("--iglob",), True)):
        for option, word in values:
            if option not in options:
                continue
            excluded = word.value.startswith("!")
            for part in _braces(word.value[1:] if excluded else word.value):
                any_depth = part.startswith("**/")
                while part.startswith("**/"):
                    part = part[3:]
                found.append((excluded, part.lower() if fold else part,
                              any_depth, fold))
    return found


def _takes_back(flags, values):
    """Whether a file filter may take back what another left out: one of the
    assistant's own, or a glob that starts with `!`."""
    return bool(UGREP_FILTERS.intersection(flags)) or any(
        name.startswith(("--include", "--exclude"))
        and word.value.startswith("!") for name, word in values)


def _file_filters(family, flags, values, pathspecs):
    """The search's file filters in order, each `(is_inclusion, glob)`."""
    filters = []
    if family == "grep":
        if _takes_back(flags, values):
            return []       # they widen what is read: take it all as read
        for name, word in values:
            if name in ("--include", "--exclude"):
                filters.append((name == "--include", word.value))
    elif family == "rg":
        filters = [(not excluded, part)
                   for excluded, part, _, _ in _rg_globs(values)]
    else:
        filters = list(pathspecs)
    return filters


def _survives(family, filters, name, takes):
    """Whether the file filters leave `name` to be read: the last filter that
    matches wins; with none, an inclusion elsewhere drops it."""
    verdict = None
    for included, pattern in filters:
        if (takes if included else _leaves_out)(pattern, name):
            verdict = included
    if verdict is not None:
        return verdict
    if family == "grep":
        return not (filters and filters[0][0])
    return not any(included for included, _ in filters)


def _starts_in(folder, cwd):
    """Whether the command runs in `folder` itself. `rg` reads its globs from
    there, so no glob matches the folder's own name, however it is reached."""
    return bool(cwd) and (os.path.realpath(cwd).lower()
                          == os.path.realpath(folder).lower())


def _folder_left_out(family, values, left_out, folder, target, cwd):
    """Whether a folder exclusion keeps a search from reading `folder`. Names
    are compared as typed; only `--iglob` ignores letter case."""
    name = os.path.basename(folder)
    if family == "grep":
        if any(option.startswith("--include-d") or (
                option.startswith("--exclude-d") and word.value.startswith("!"))
                for option, word in values):
            return False
        return any(option == "--exclude-dir" and _leaves_out(word.value, name)
                   for option, word in values)
    if family == "rg":
        if _starts_in(folder, cwd):
            return False
        whole = contents = False
        above = os.path.dirname(folder).lower()
        for excluded, part, any_depth, fold in _rg_globs(values):
            body = part.rstrip("/")
            inside = body.endswith(("/**", "/*"))
            while body.endswith(("/**", "/*")):
                body = body.rsplit("/", 1)[0]
            if not excluded:
                contents = False    # a later inclusion takes files back
            # A glob with a path in it is read from the working folder.
            if (not any_depth and "/" in part.rstrip("/")
                    and not above == target.lower() == cwd.lower()):
                continue
            if not _leaves_out(body, name.lower() if fold else name):
                continue
            if inside:
                contents = contents or excluded
            else:
                whole = excluded
        return whole or contents
    # git's pathspecs are read from the working folder.
    relative = os.path.relpath(folder, cwd or os.sep)
    for pattern in left_out:
        body = pattern.rstrip("/")
        while body.endswith(("/**", "/*")):
            body = body.rsplit("/", 1)[0]
        if not _unsure(body) and body == relative:
            return True
    return False


def _rg_enters(values, name, from_inside=False):
    """Whether an `rg` inclusion matches the dot folder `name`, which takes
    the search into it without `--hidden`. Run `from_inside` that folder, no
    exclusion matches it."""
    entered = False
    for excluded, part, _, _ in _rg_globs(values):
        body = part.rstrip("/")
        if excluded:
            if not from_inside and _leaves_out(body, name):
                entered = False
        elif _includes(body, name.lower()):
            entered = True
    return entered


def _own_positions():
    """`(folder, is_link, names, real)` for each of Dark Army's own folders
    holding a secret: where it sits under home and where it really is."""
    found = []
    home = _home()
    if not home:
        return found
    for folder_name in KEY_DIR_NAMES:
        folder = os.path.join(home, folder_name)
        names = [n for n in STATE_SECRETS
                 if os.path.lexists(os.path.join(folder, n))]
        if not names:
            continue
        real = os.path.realpath(folder)
        link = os.path.islink(folder)
        found.append((folder, link, names, real))
    return found


def _reaches(family, flags, values, left_out, word, cwd, shallow=False):
    """For each own folder a search of the target `word` goes into, the names
    of the secrets it holds. `shallow` reads the named folder alone."""
    follow = (family == "grep" and bool(
        {"-R", "-S", "--dereference-recursive"}.intersection(flags))) or (
        family == "rg" and bool({"-L", "--follow"}.intersection(flags)))
    hidden = (family != "rg" or "--hidden" in flags or "-." in flags
              or flags.count("-u") + flags.count("--unrestricted") > 1)
    pattern = path = ""
    if word.magic:
        pattern = _absolute_pattern(word.glob, cwd)
        if not pattern:
            return
    else:
        path = _absolute(word.value, cwd)
        if not path or not os.path.isdir(path):
            return
    for folder, link, names, real in _own_positions():
        if pattern:
            # The wildcard names the folder itself, or one above it.
            if (_path_matches(pattern, folder)
                    or _path_matches(pattern, real)):
                yield names
                continue
        elif path.lower() == real.lower():
            yield names
            continue
        if shallow:
            continue
        positions = [(folder, link)]
        if real.lower() != folder.lower():
            positions.append((real, False))
        for position, is_link in positions:
            if pattern:
                parts = position.split("/")
                above = [c for c in ("/".join(parts[:i]) or "/"
                                     for i in range(1, len(parts)))
                         if _path_matches(pattern, c)]
            else:
                stem = path.lower().rstrip(os.sep) + os.sep
                above = [path] if position.lower().startswith(stem) else []
            for target in above:
                steps = os.path.relpath(position, target).split(os.sep)
                if not hidden and any(
                        s.startswith(".")
                        and not (family == "rg" and _rg_enters(
                            values, s, _starts_in(position, cwd)))
                        for s in steps):
                    continue
                if is_link and not follow:
                    continue
                if _folder_left_out(family, values, left_out, position,
                                    target, cwd):
                    continue
                yield names


def _own_folder(family, flags, values, targets, cwd, captured,
                pathspecs=(), left_out=(), shallow=False, listed=False):
    """Whether a recursive search would print a secret of Dark Army's own."""
    quiet = set(NAMES_ONLY_FLAGS)
    if family != "rg":
        quiet.add("-L")
    if not listed and quiet.intersection(flags) and "--json" not in flags:
        return False
    filters = _file_filters(family, flags, values, pathspecs)

    @functools.lru_cache(maxsize=None)
    def takes(pattern, name):
        return _includes(pattern, name) or (family == "grep" and _grep_takes(
            pattern, os.path.join(_home(), ".dark-army", name), targets, cwd))

    for word in targets:
        for names in _reaches(family, flags, values, left_out, word, cwd,
                              shallow):
            for name in names:
                if captured and name == CAPTURABLE:
                    continue
                if _survives(family, filters, name, takes):
                    return True
    return False


def _git_pathspecs(words, cwd):
    """`(passes, left_out)` of `git grep`'s positionals. Each pass is
    `(targets, pathspecs)`: the plain paths, and, apart from them, the quoted
    wildcards, which add files under the working folder to what is read.
    Pathspec magic this does not know reads that folder unfiltered."""
    targets, wild, left_out = [], [], []
    unknown = False
    for word in words:
        text = word.value
        for magic in (":!", ":^", ":(exclude)"):
            if text.startswith(magic):
                left_out.append(text[len(magic):])
                break
        else:
            if text.startswith(":"):
                unknown = True
            elif not word.magic and any(c in text for c in _META):
                wild.append(text)
            else:
                targets.append(word)
    # A literal name is left out only where it is read from; a `*...` pattern
    # reaches every level.
    at_folder = any(os.path.realpath(cwd or os.sep).lower() == real.lower()
                    for _, _, _, real in _own_positions())
    drops = [(False, text) for text in left_out
             if at_folder or text.startswith("*")]
    passes = [(targets, drops)] if targets else []
    if wild:
        passes.append(([_dot()], [(True, text) for text in wild] + drops))
    if unknown:
        passes.append(([_dot()], []))
    return passes or [([_dot()], drops)], left_out


def _search(family, words, command, cwd, captured, harness=False):
    """Whether a `grep`, `rg` or `git grep` would print a key: by naming one,
    or by sweeping up a key folder it would not skip."""
    shorts = {"grep": GREP_SHORT, "rg": RG_SHORT, "git": GIT_GREP_SHORT}[family]
    flags, values, positionals = _parse_search(words, shorts)
    if family == "rg" and "--files" in flags:
        return False    # names only
    given = {"-e", "--regexp", "-f", "--file"}
    if not given.intersection(flags) and positionals:
        positionals = positionals[1:]     # the pattern, not a file
    named = [w for name, w in values if name in ("-f", "--file")]
    for word in positionals + named + command.inputs:
        if _refused(_word_hits(word, cwd), captured):
            return True
    excluded = []
    if family == "grep":
        if not {"-r", "-R", "--recursive",
                "--dereference-recursive"}.intersection(flags):
            # The assistant's own `grep` reads the files of a named folder.
            if not harness:
                return False
            deep = bool(UGREP_DEPTH.intersection(flags)) or any(
                name in ("-d", "--directories") and "recurse" in word.value
                for name, word in values)
            return _own_folder(
                family, flags, values,
                positionals or ([_dot()] if deep else []), cwd, captured,
                shallow=not deep, listed=command.listed)
        if _own_folder(family, flags, values, positionals or [_dot()], cwd,
                       captured, listed=command.listed):
            return True
        # A filter excuses only as the Mac's `grep` obeys it.
        plain = not _takes_back(flags, values)
        included = [w.value for name, w in values if name == "--include"]
        if plain and not included and any(
                name == "--exclude" and _leaves_out(w.value, "key")
                for name, w in values):
            return False    # `--exclude=key` leaves the file out by name
        targets = positionals or [_dot()]
        # File names and counts show no key, until something reads the list.
        names_only = not command.listed and bool(
            {"-L"}.union(NAMES_ONLY_FLAGS).intersection(flags))

        @functools.lru_cache(maxsize=None)
        def inside(folder):
            # Naming it is asking for it, ignore files or not.
            return not (plain and included) or any(
                _grep_takes(glob_text, os.path.join(folder, "key"), targets,
                            cwd) for glob_text in included)

        def below(folder):
            # Which `grep` a shell runs cannot be told from here, so it is
            # taken to be the Mac's own, which reads ignored files. The ignore
            # file still has to hold for a names-only search, as the
            # assistant's own `grep` has more ways to print a line.
            return (inside(folder)
                    and not _folder_left_out(
                        family, values, (), folder, "", cwd)
                    and not (names_only and "--no-ignore-files" not in flags
                             and _self_ignoring(folder)))
    elif family == "rg":
        if not positionals and command.piped:
            return False    # it reads the pipe
        globs = [w.value for name, w in values
                 if name in ("-g", "--glob", "--iglob")]
        if _own_folder(family, flags, values, positionals or [_dot()], cwd,
                       captured, listed=command.listed):
            return True
        if not _may_include_key([g for g in globs if not g.startswith("!")]):
            return False
        excluded = _exclusions(g[1:] for g in globs if g.startswith("!"))
        targets = positionals or [_dot()]
        unrestricted = flags.count("-u") + flags.count("--unrestricted")
        unignored = (unrestricted > 0 or "--no-ignore" in flags
                     or "--no-ignore-vcs" in flags)
        hidden = unrestricted > 1 or "--hidden" in flags or "-." in flags

        def inside(folder):
            return (unignored or not _self_ignoring(folder)
                    or not ("--no-require-git" in flags or _in_git(folder)))

        def below(folder):
            return hidden and inside(folder)   # the folder is a dot folder
    else:
        if not {"--no-index", "--no-exclude-standard"}.intersection(flags):
            return False
        passes, excludes = _git_pathspecs(positionals, cwd)
        if any(_own_folder(family, flags, values, own_targets, cwd, captured,
                           pathspecs, excludes, listed=command.listed)
               for own_targets, pathspecs in passes):
            return True
        targets, left_out = [], []
        for word in positionals:
            text = word.value
            for magic in (":!", ":^", ":(exclude)"):
                if text.startswith(magic):
                    left_out.append(text[len(magic):])
                    break
            else:
                targets.append(word)
        excluded = _exclusions(left_out)
        targets = targets or [_dot()]

        def inside(folder):
            return True

        below = inside
    return _sweeps(targets, excluded, cwd, inside, below)


def _args_refused(words, command, cwd, captured):
    for word in list(words) + command.inputs:
        if _refused(_word_hits(word, cwd), captured):
            return True
    return False


def _shell_operand(args):
    """`(inline, index)` of a shell's first operand: the program text when
    `-c` was given, else a script. `-o pipefail` takes the word after it."""
    inline = False
    at = 0
    while at < len(args):
        text = args[at].value
        if text in ("-", "--"):
            at += 1
            break
        if text.startswith("--"):
            at += 2 if text in SHELL_VALUE_FLAGS else 1
        elif text[:1] in ("-", "+") and len(text) > 1:
            inline = inline or (text[0] == "-" and "c" in text)
            at += 2 if text[-1] in "oO" else 1
        else:
            break
    return inline, at


def _command_refused(command, words, cwd, depth, real, captured):
    """Whether one simple command would print a key. `real` says a program
    run here is the one on disk, not the assistant's shell function."""
    if _args_refused((), command, cwd, captured):
        return True     # a `<` target, whatever reads it
    words = _expanded(words)
    i = 0
    while i < len(words):
        value = words[i].value
        name = os.path.basename(value)
        if _ASSIGNMENT.match(value) or value in KEYWORDS:
            i += 1
        elif name in WRAPPERS:
            real = real or name != "time"
            i += 1
            while i < len(words) and words[i].value.startswith("-"):
                i += 2 if words[i].value in WRAPPERS[name] else 1
        elif name in TIMEOUTS:
            real = True
            i += 1
            while i < len(words) and words[i].value.startswith("-"):
                i += 2 if words[i].value in TIMEOUT_VALUE_FLAGS else 1
            i += 1      # the duration
        else:
            break
    if i >= len(words):
        return False
    head = words[i].value
    name = os.path.basename(head)
    args = words[i + 1:]
    real = real or "/" in head
    if name == "eval":
        return (depth < MAX_NESTING
                and _text_refused(" ".join(w.value for w in args), cwd,
                                  depth + 1, real, captured, command.listed))
    if name in SHELLS:
        inline, at = _shell_operand(args)
        if inline:
            return (at < len(args) and depth < MAX_NESTING
                    and _text_refused(args[at].value, cwd, depth + 1, True,
                                      captured, command.listed))
        if at < len(args) and os.path.basename(args[at].value) == "gate.sh":
            name, args = "gate.sh", args[at + 1:]
    if name == "gate.sh":
        for at, word in enumerate(args):
            if word.value == "--":
                if _args_refused(args[:at], command, cwd, captured):
                    return True
                return (depth < MAX_NESTING
                        and _command_refused(command, args[at + 1:], cwd,
                                             depth + 1, True, captured))
    if name in NAME_ONLY:
        return False
    if name in CARRIERS and depth < MAX_NESTING:
        for at, word in enumerate(args):
            if (os.path.basename(word.value) in SHELLS
                    and _command_refused(command, args[at:], cwd, depth + 1,
                                         True, captured)):
                return True
    if name == "find" and not any(w.value in ("-exec", "-execdir", "-ok", "-okdir")
                                  for w in args):
        return False
    if name == "git":
        at = 0
        while at < len(args) and args[at].value.startswith("-"):
            if args[at].value == "-C" and at + 1 < len(args):
                cwd = _moved(args[at + 1].value, cwd)
            at += 2 if args[at].value in GIT_VALUE_FLAGS else 1
        sub = args[at].value if at < len(args) else ""
        if sub in NAME_ONLY_GIT:
            return False
        if sub == "grep":
            return _search("git", args[at + 1:], command, cwd, captured)
    if name in GREPS:
        return _search("grep", args, command, cwd, captured,
                       harness=name == "grep" and not real)
    if name == "rg":
        return _search("rg", args, command, cwd, captured)
    if name.rstrip("0123456789.") in INTERPRETERS:   # `python3.11` too
        for word in args:
            if _refused(_spelled_hits(word.value, cwd), captured):
                return True
    return _args_refused(args, command, cwd, captured)


def _moved(target, cwd):
    """The working folder after `cd target`; unchanged when it is no folder."""
    path = _expand(target, cwd)
    if not os.path.isabs(path):
        if not cwd:
            return cwd
        path = os.path.join(cwd, path)
    return os.path.realpath(path) if os.path.isdir(path) else cwd


def _folder_change(words):
    """`(verb, operands)` when the command moves the shell, else None; seen
    past keywords, braces and assignments."""
    i = 0
    while i < len(words):
        value = words[i].value
        if not (_ASSIGNMENT.match(value) or value in KEYWORDS
                or value in ("builtin", "command")):
            break
        i += 1
    if i >= len(words) or words[i].value not in ("cd", "pushd", "popd"):
        return None
    return words[i].value, [w.value for w in words[i + 1:]
                            if w.value == "-" or not w.value.startswith("-")]


def _program(command):
    """The base name of the program a command runs, keywords and assignments
    skipped; "=" when it only assigns, "" when there is none."""
    name = ""
    for word in command.words:
        if _ASSIGNMENT.match(word.value):
            name = "="
        elif word.value not in KEYWORDS:
            return os.path.basename(word.value)
    return name


def _opens_list(command, depth=0):
    """Whether a command piped a list of names may open what it names."""
    program = _program(command)
    option = LIST_OPTIONS.get(program)
    return (program not in TEXT_FILTERS
            or bool(option) and any(
                w.value.startswith(option) for w in command.words)
            or _sinks_open(command, depth))


def _sinks_open(command, depth=0):
    """Whether something a `>(...)` of the command runs may open the names."""
    for text in command.sinks:
        if depth >= MAX_NESTING:
            return True
        try:
            inner = _lex(text)
        except (ValueError, RecursionError):
            return True
        if any(c.words and _opens_list(c, depth + 1) for c in inner):
            return True
    return False


def _mark_listed(commands, listed):
    """Say of each command whether what it prints may be read as file names:
    it is piped, straight or out of its group, into more than text filters.
    `listed` says it of the whole text, which a pipe into `wc` keeps to a
    count."""
    after, outside = None, []
    for command in reversed(commands):
        if after and after.piped:
            command.listed = bool(
                (after.listed and _program(after) != "wc")
                or _opens_list(after)
                or after.words[:1] and after.words[0].value in KEYWORDS)
        else:
            command.listed = listed
        command.listed = command.listed or _sinks_open(command)
        if command.words and command.words[0].value in GROUP_ENDS:
            listed = command.listed
        if command.leave:       # a `(...)` ends here, read backwards
            outside.append(listed)
            listed = command.listed
        if command.enter and outside:
            listed = outside.pop()
        after = command


def _text_refused(text, cwd, depth, real, captured, listed=False):
    """Whether any command in a shell text would print a key. A text this
    cannot parse is an allow."""
    try:
        commands = _lex(_without_heredocs(text))
    except (ValueError, RecursionError):
        return False
    _mark_listed(commands, listed)
    previous, pushed, shells = cwd, [], []
    for command in commands:
        if command.enter:
            shells.append((cwd, previous, list(pushed)))
        elif command.leave and shells:
            cwd, previous, pushed = shells.pop()    # a subshell's cd ends
        if depth < MAX_NESTING:
            # Once for the command: each reading goes through all its sinks.
            program = _program(command)
            opens = bool(command.subs) and _opens_list(command)
            for inner, is_capture in command.subs:
                # `$(…)` puts the names on the command line, `<(…)` in a file.
                harmless = NAME_ONLY + ("wc",) if is_capture else TEXT_FILTERS
                if _text_refused(
                        inner, cwd, depth + 1, real, captured or is_capture,
                        command.listed or program not in harmless
                        or (not is_capture and opens)):
                    return True
        move = _folder_change(command.words)
        if move is None:
            if _command_refused(command, command.words, cwd, depth, real,
                                captured):
                return True
            continue
        verb, operands = move
        if verb == "popd":
            if pushed:
                previous, cwd = cwd, pushed.pop()
        elif operands[:1] == ["-"]:
            cwd, previous = previous, cwd
        elif operands or verb == "cd":
            if verb == "pushd":
                pushed.append(cwd)
            previous, cwd = cwd, _moved(operands[0] if operands else "~", cwd)
    return False


def key_refusal(payload):
    """The reason to refuse a tool call that would print a protected key
    file, or None. Armed everywhere: no skill marker, no exemption."""
    if not isinstance(payload, dict):
        return None
    event = _first(payload, "hook_event_name", "hookEventName")
    if event not in (None, "PreToolUse", "pre_tool_use"):
        return None
    tool = _first(payload, "tool_name", "toolName")
    tool_input = _first(payload, "tool_input", "toolInput")
    if not isinstance(tool_input, dict):
        return None
    cwd = _first(payload, "cwd", "workingDirectory")
    cwd = os.path.realpath(cwd) if isinstance(cwd, str) and cwd else ""
    if tool in READ_TOOLS:
        raw = _first(tool_input, "file_path", "path", "filePath")
        if isinstance(raw, str) and _protected(raw.strip(), cwd):
            return KEY_REASON
        return None
    if tool not in SHELL_TOOLS:
        return None
    text = _shell_text(_first(tool_input, "command", "cmd"))
    if not text.strip() or len(text) > MAX_COMMAND_CHARS:
        return None
    workdir = _first(tool_input, "workdir", "cwd", "working_directory")
    if isinstance(workdir, str) and workdir.strip():
        cwd = _moved(workdir.strip(), cwd)
    # Only Claude's own `Bash` may have a `grep` function of its own, which
    # reads a named folder without `-r`. Codex names its shell `Bash` too;
    # `turn_id` is a field only Codex sends.
    real = tool != "Bash" or "turn_id" in payload
    if _text_refused(text, cwd, 0, real, False):
        return KEY_REASON
    return None


# --- a browser in a home-made box ---------------------------------------------

# A browser program, as a path or by name. Bounded on purpose: these run over
# a whole command.
_BROWSER_PROGRAM = re.compile(
    r"(?:Chrom|Edge|Brave)[^/\n]{0,80}\.app/Contents/MacOS/|\bchrome-headless-shell\b")
# `sandbox-exec` as a command of its own: at the start of a line or after a
# separator or quote, past the words that only run what follows. Every repeat
# is bounded: without that a long line of quotes takes minutes.
_OWN_BOX = re.compile(
    r"""(?:^|[;&|(`'"\n])[ \t]*"""
    r"(?:(?:nohup|env|time|nice|exec|command|sudo|do|then|else|elif|if|while|until|!"
    r"|g?timeout(?:[ \t]+-[^\s;&|]{1,60}){0,8}(?:[ \t]+[\d.]+[smhd]?)?)[ \t]+"
    r"|[A-Za-z_]\w{0,60}=[^\s;&|]{0,200}[ \t]+){0,12}"
    r"""(?:[^\s;&|'"]{0,200}/)?sandbox-exec(?=[\s'"]|$)""")
# `cd` reads nothing and starts nothing, so it keeps a reading command reading.
READING_COMMANDS = ("grep", "rg", "git", "sed", "cat", "head", "tail", "ls", "cd")
BOX_REASON = (
    "A browser in a home-made box crashes at start and opens a crash window on "
    "the person's screen. In Dark Army's checkout use `python3 -I "
    "host/dark_army_daemon/boxed_browser.py run --profile <file> -- <browser> "
    "<args>`: it asks first and tries once. Elsewhere run the browser without "
    "the box, or report that you could not.")


def _only_reads(text):
    """Every simple command is a reading one and there is no heredoc."""
    if _HEREDOC.search(text):
        return False
    for command in _lex(text):
        if command.subs:
            return False
        words = [w.value for w in command.words]
        while words and _ASSIGNMENT.match(words[0]):
            words.pop(0)
        if words and os.path.basename(words[0]) not in READING_COMMANDS:
            return False
    return True


def box_refusal(payload):
    """The reason to refuse a shell command that puts a browser in a box, or
    None. A pointer to the safe way, not a wall: it reads the typed command
    alone, never a script on disk."""
    if not isinstance(payload, dict):
        return None
    event = _first(payload, "hook_event_name", "hookEventName")
    if event not in (None, "PreToolUse", "pre_tool_use"):
        return None
    if _first(payload, "tool_name", "toolName") not in SHELL_TOOLS:
        return None
    tool_input = _first(payload, "tool_input", "toolInput")
    if not isinstance(tool_input, dict):
        return None
    text = _shell_text(_first(tool_input, "command", "cmd"))
    if "sandbox-exec" not in text and "sandbox_init" not in text:
        return None
    if len(text) > MAX_COMMAND_CHARS or not _BROWSER_PROGRAM.search(text):
        return None
    if "boxed_browser.py" in text and not _OWN_BOX.search(text):
        return None
    if _only_reads(text):
        return None
    return BOX_REASON


def _deny(path, lines, scope, threshold):
    _write_deny(REASON.format(lines=lines, scope=scope, threshold=threshold,
                              path=path))


def _write_deny(reason):
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                  "permissionDecision": "deny",
                                  "permissionDecisionReason": reason}}
    sys.stdout.write(json.dumps(out) + "\n")
    sys.stdout.flush()


def decide(payload):
    """`(path, lines, scope, threshold)` to refuse, or None to say
    nothing."""
    if not isinstance(payload, dict):
        return None
    event = _first(payload, "hook_event_name", "hookEventName")
    if event not in (None, "PreToolUse", "pre_tool_use"):
        return None
    tool = _first(payload, "tool_name", "toolName")
    if tool not in READ_TOOLS and tool not in SHELL_TOOLS:
        return None
    tool_input = _first(payload, "tool_input", "toolInput")
    if not isinstance(tool_input, dict):
        return None
    cwd = _first(payload, "cwd", "workingDirectory")
    cwd = cwd if isinstance(cwd, str) else ""
    root = _project_root(cwd)
    if not root:
        return None
    if _exempt(payload):
        return None
    threshold = _threshold(root)
    if tool in READ_TOOLS:
        hit = _check_read(tool_input, cwd, threshold, root)
    else:
        hit = _check_shell(tool_input, cwd, threshold, root)
    if hit is None:
        return None
    return hit[0], hit[1], hit[2], threshold


def main():
    try:
        payload = json.loads(sys.stdin.read())
    except (ValueError, OSError):
        return
    try:
        refusal = key_refusal(payload)
    except Exception:
        refusal = None      # fail open, and still run the size guard
    if refusal is None:
        try:
            refusal = box_refusal(payload)
        except Exception:
            refusal = None
    try:
        if refusal is not None:
            _write_deny(refusal)
            return
        verdict = decide(payload)
        if verdict is not None:
            _deny(*verdict)
    except Exception:
        # A closed stdout on the deny write is an allow like every
        # other failure: exit 0, no traceback on stderr. The bytes the
        # failed write left in the interpreter's buffer would make its
        # exit flush fail again (exit 120), so fd 1 is pointed at
        # /dev/null before returning.
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        except OSError:
            pass
        return


if __name__ == "__main__":
    main()
