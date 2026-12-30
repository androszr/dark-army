"""Did a card's run keep the procedure CLAUDE.md says it MUST? Pure and
stdlib-only: the three rules scored against a run's tool calls, no model
(`docs/card-worktrees.md`, *Did the run keep the procedure*).

Each rule answers `kept`, `missed` or `not_applicable`. The reading is
information only: it gates nothing, and a run that could not be read fully
(`None`) says nothing, never "missed". The stored shape is JSON,
`{"v": 1, "rules": {id: state}, "kept": n, "applicable": m, "calls": n}`;
`kept` and `applicable` are recomputed from `rules` on every encode and
decode, and a rule id from a newer build is kept so its counts still add up.
"""

from __future__ import annotations

import json
import re
import shlex
from typing import NamedTuple, Optional

STATES = ("kept", "missed", "not_applicable")
VERSION = 1


class Rule(NamedTuple):
    id: str
    label: str
    #: The sentence in CLAUDE.md this rule enforces, verbatim (a test pins it).
    source: str


RULES = (
    Rule("impact_before_edit", "impact before edit",
         "MUST run impact before editing"),
    Rule("detect_before_commit", "change check before commit",
         "MUST analyze graph changes before committing"),
    Rule("close_out", "close-out at the end",
         "bash .claude/skills/buildidea/close-out.sh"),
)

#: The other MUST lines in CLAUDE.md, each with the reason it is not scored.
NOT_CHECKED = {
    "MUST warn on HIGH/CRITICAL": "a judgement about the reply, not a call",
    "MUST treat `risk: UNKNOWN` as unresolved": "a judgement",
    "MUST use `query(": "which tool to prefer, not a step that must happen",
}

#: Words a command may start with before the program it runs.
_WRAPPERS = frozenset(("sudo", "env", "time", "command", "exec", "nice",
                       "nohup", "caffeinate"))
#: Programs that run GitNexus: its own CLI, its runner script, a package
#: runner, or a shell running Dark Army's `gate.sh`.
_GITNEXUS_RUNNERS = frozenset(("gitnexus", "node", "npx", "bunx", "pnpm",
                               "yarn", "bash", "sh", "zsh"))
_SHELLS = frozenset(("bash", "sh", "zsh"))
_GIT_ARG_OPTS = frozenset(("-C", "-c", "--git-dir", "--work-tree",
                           "--namespace", "--exec-path"))


def _base(word: str) -> str:
    return word.rsplit("/", 1)[-1]


_HEREDOC_RE = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")


def _drop_heredoc_bodies(command: str) -> str:
    """The command with every heredoc's body removed: it is text a program
    reads, never commands (`cat <<'EOF'`, a commit message's `$(cat <<EOF`)."""
    out: list = []
    ends: list = []
    for line in command.split("\n"):
        if ends:
            if line.strip() == ends[0]:
                ends.pop(0)
            continue
        out.append(line)
        ends.extend(_HEREDOC_RE.findall(line))
    return "\n".join(out)


def _segments(command: str) -> list:
    """The command's simple commands, each a list of words, in order.
    Quotes are respected, so a commit message or an `echo`'s text is one
    word and never a command; a heredoc's body is dropped. A newline
    outside quotes ends a command. A string the shell lexer refuses (an
    unbalanced quote) is split on whitespace instead."""
    text = _drop_heredoc_bodies(command.replace("\\\n", " "))
    try:
        lex = shlex.shlex(text, posix=True, punctuation_chars=";&|()\n")
        lex.whitespace = " \t\r"
        lex.whitespace_split = True
        lex.commenters = ""
        words = list(lex)
    except ValueError:
        words = text.replace("\n", " ; ").split()
    out: list = []
    current: list = []
    for word in words:
        if word and set(word) <= set(";&|()\n"):
            if current:
                out.append(current)
            current = []
        else:
            current.append(word)
    if current:
        out.append(current)
    return out


def _program(words: list) -> list:
    """The words from the program on: leading `VAR=value` assignments and
    wrappers (`sudo`, `env`, `time`, ...) dropped."""
    i = 0
    while i < len(words):
        w = words[i]
        if "=" in w and not w.startswith(("-", "/", ".")) \
                and w.split("=", 1)[0].replace("_", "").isalnum():
            i += 1
        elif _base(w) in _WRAPPERS:
            i += 1
        else:
            break
    return words[i:]


#: The public names of `_segments` and `_program`, for `project_pace`.
segments = _segments
program = _program


def _gitnexus_verb(words: list) -> str:
    """The GitNexus subcommand a simple command runs, or `""`."""
    words = _program(words)
    if not words or _base(words[0]) not in _GITNEXUS_RUNNERS \
            and not _base(words[0]).endswith("gate.sh"):
        return ""
    for i, w in enumerate(words):
        name = _base(w)
        if name == "gitnexus" or name.startswith("gitnexus@") \
                or name == "run.cjs":
            # `cat .gitnexus/run.cjs impact` never gets here: `cat` runs
            # nothing; for a shell, the script it runs must be `gate.sh`.
            if _base(words[0]) in _SHELLS and not any(
                    _base(x).endswith("gate.sh") for x in words[1:i]):
                return ""
            rest = [x for x in words[i + 1:] if x]
            return rest[0] if rest else ""
    return ""


def _is_commit_words(words: list) -> bool:
    words = _program(words)
    if not words or _base(words[0]) != "git":
        return False
    i = 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in _GIT_ARG_OPTS else 1
    return i < len(words) and words[i] == "commit"


def _is_close_out_words(words: list) -> bool:
    words = _program(words)
    if not words:
        return False
    if _base(words[0]) == "close-out.sh":
        return True
    return (_base(words[0]) in _SHELLS and len(words) > 1
            and _base(words[1]) == "close-out.sh")


def _command(call) -> str:
    given = call.get("input")
    cmd = given.get("command") if isinstance(given, dict) else None
    return cmd if isinstance(cmd, str) else ""


def _is_bash(call) -> bool:
    return call.get("name") == "Bash"


def _mcp_ends(call, tails) -> bool:
    name = str(call.get("name") or "").lower()
    return "gitnexus" in name and name.endswith(tails)


def events(call) -> list:
    """What one call did, in order: `impact`, `detect`, `commit`,
    `close_out` or `edit`. One shell command can do several things
    (`detect-changes && git commit`), each its own event."""
    if _mcp_ends(call, ("impact",)):
        return ["impact"]
    if _mcp_ends(call, ("detect_changes", "detect-changes")):
        return ["detect"]
    if is_code_edit(call):
        return ["edit"]
    if not _is_bash(call):
        return []
    out: list = []
    for words in _segments(_command(call)):
        verb = _gitnexus_verb(words)
        if verb == "impact":
            out.append("impact")
        elif verb in ("detect-changes", "detect_changes"):
            out.append("detect")
        elif _is_commit_words(words):
            out.append("commit")
        elif _is_close_out_words(words):
            out.append("close_out")
    return out


def is_impact(call) -> bool:
    return "impact" in events(call)


def is_detect(call) -> bool:
    return "detect" in events(call)


def is_code_edit(call) -> bool:
    if call.get("name") not in ("Edit", "MultiEdit"):
        return False
    given = call.get("input")
    path = given.get("file_path") if isinstance(given, dict) else None
    return isinstance(path, str) and path.endswith((".py", ".swift"))


def is_commit(call) -> bool:
    return "commit" in events(call)


def is_close_out(call) -> bool:
    return "close_out" in events(call)


def _counts(rules: dict) -> tuple:
    kept = sum(1 for s in rules.values() if s == "kept")
    missed = sum(1 for s in rules.values() if s == "missed")
    return kept, kept + missed


def check(calls, *, code_index: bool, pack: bool, shared: bool) -> dict:
    """Score `calls` (`{"name", "input", "ts"}`, any order). `code_index`:
    the card's checkout has a `.gitnexus` folder; `pack`: it carries the
    buildidea close-out helper; `shared`: the session carried several cards."""
    ordered = sorted(calls, key=lambda c: float(c.get("ts") or 0.0))
    stream = [e for call in ordered for e in events(call)]

    # impact_before_edit
    impact = "not_applicable"
    if code_index:
        seen_impact = False
        for event in stream:
            if event == "impact":
                seen_impact = True
            elif event == "edit":
                impact = "kept" if seen_impact else "missed"
                break

    # detect_before_commit
    detect = "not_applicable"
    if code_index:
        seen_detect = False
        for event in stream:
            if event == "detect":
                seen_detect = True
            elif event == "commit":
                if not seen_detect:
                    detect = "missed"
                    break
                detect = "kept"
                seen_detect = False

    # close_out
    if shared or not pack:
        close = "not_applicable"
    else:
        close = "kept" if "close_out" in stream else "missed"

    rules = {"impact_before_edit": impact, "detect_before_commit": detect,
             "close_out": close}
    kept, applicable = _counts(rules)
    return {"v": VERSION, "rules": rules, "kept": kept,
            "applicable": applicable, "calls": len(ordered)}


def encode(reading) -> str:
    """The stored text: JSON with the counts recomputed, or `''` for
    anything malformed."""
    if not isinstance(reading, dict):
        return ""
    rules = reading.get("rules")
    if not isinstance(rules, dict):
        return ""
    clean = {str(k): v for k, v in rules.items() if v in STATES}
    kept, applicable = _counts(clean)
    try:
        calls = max(int(reading.get("calls") or 0), 0)
    except (TypeError, ValueError):
        calls = 0
    return json.dumps({"v": VERSION, "rules": clean, "kept": kept,
                       "applicable": applicable, "calls": calls},
                      sort_keys=True)


def decode(text) -> Optional[dict]:
    """A reading from stored text, or `None`. States outside `STATES` are
    dropped; rule ids this build does not know stay."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        raw = json.loads(text)
    except ValueError:
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("rules"), dict):
        return None
    rules = {str(k): v for k, v in raw["rules"].items()
             if isinstance(v, str) and v in STATES}
    kept, applicable = _counts(rules)
    try:
        calls = max(int(raw.get("calls") or 0), 0)
    except (TypeError, ValueError):
        calls = 0
    try:
        version = int(raw.get("v") or VERSION)
    except (TypeError, ValueError):
        version = VERSION
    return {"v": version, "rules": rules, "kept": kept,
            "applicable": applicable, "calls": calls}


def _missed(reading: dict) -> list:
    rules = reading.get("rules") or {}
    known = [r.id for r in RULES if rules.get(r.id) == "missed"]
    known_ids = {r.id for r in RULES}
    return known + [k for k, v in rules.items()
                    if v == "missed" and k not in known_ids]


def _label(rule_id: str) -> str:
    for rule in RULES:
        if rule.id == rule_id:
            return rule.label
    return rule_id.replace("_", " ")


def words(reading) -> str:
    """The sentence both clients draw verbatim."""
    if not isinstance(reading, dict):
        return ""
    kept, applicable = _counts(reading.get("rules") or {})
    if applicable == 0:
        return "Procedure: no rule applied to this run"
    head = "Procedure: %d of %d kept" % (kept, applicable)
    missed = _missed(reading)
    if not missed:
        return head
    return head + "; missed: " + ", ".join(_label(m) for m in missed)


def analytics_props(reading) -> dict:
    """`{procedure, procedure_missed}`, both enums."""
    if not isinstance(reading, dict):
        return {"procedure": "not_checked", "procedure_missed": "none"}
    _kept, applicable = _counts(reading.get("rules") or {})
    if applicable == 0:
        return {"procedure": "none_applied", "procedure_missed": "none"}
    missed = _missed(reading)
    if not missed:
        return {"procedure": "all_kept", "procedure_missed": "none"}
    known = {r.id for r in RULES}
    one = missed[0] if len(missed) == 1 and missed[0] in known else "several"
    return {"procedure": "some_missed", "procedure_missed": one}
