"""Which of a project's hard rules are enforced and which are only asked for
(`docs/goal-readiness.md`, *Hard rules: enforced or only asked for*).

Pure and stdlib only: nothing here reads a file, runs a command or touches
git. The daemon hands over the file texts, the parsed settings and the
workflow texts it read on the executor (`_measure_hard_rules`); this module
extracts every "never" / "always" sentence, sorts each by fixed rules (no
model is asked) and writes the one line every client draws verbatim.

It **reports and never gates**: nothing in `dispatch.py` reads this module.
"""

import fnmatch
import re
from typing import Iterable, Optional

#: The kinds a rule can be, in the order the window lists their groups.
PROSE = "prose"
DENY = "deny"
ASK = "ask"
HOOK = "hook"
CI = "ci"
JUDGMENT = "judgment"
KINDS = (PROSE, DENY, ASK, HOOK, CI, JUDGMENT)
ENFORCED_KINDS = (DENY, ASK, HOOK, CI)

#: Bounds on what is read and kept.
MAX_FILES = 40
MAX_RULES = 400
MAX_TEXT_CHARS = 240
MAX_LINE_CHARS = 140

#: A sentence is a hard rule when it carries one of these words.
TRIGGER = re.compile(
    r"\b(never|always|must not|must|do not|don['\u2019]t)\b", re.IGNORECASE)

#: The marker that says a line's rules are meant to stay as words.
JUDGMENT_MARK = "<!-- judgment -->"

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z*`(])")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_FENCE = re.compile(r"^\s*(```|~~~)")
_BACKTICKED = re.compile(r"`([^`\n]+)`")

#: The first word of a backticked span that names a command a rule can bar.
COMMAND_WORDS = frozenset("""
    git rm curl wget sudo npm pnpm yarn pip brew find grep rg kill pkill
    launchctl xcodebuild swift python3 bash sh cat chmod chown mv cp docker
    gh ruff pytest node""".split())

_TEST_FILE = re.compile(
    r"^(test_[\w.\-]*\.py|[\w.\-]*Tests?\.swift|[\w.\-]*\.test\.[\w.]+)$")


def is_test_file(name) -> bool:
    """Whether a bare file name is a test file by the project's patterns."""
    return bool(_TEST_FILE.match(str(name or "")))


#: Plain-word git verbs, each with the action it names. Counted when the
#: sentence also says `git`, or, with a "never"-style word, when it names
#: two or more of them as a list ("Never commit, push, tag, ...").
WORD_SUBJECTS = (
    (re.compile(r"\bforce[- ]push", re.IGNORECASE), "git push --force"),
    (re.compile(r"\bpush(?:es|ed|ing)?\b(?<!force-push)", re.IGNORECASE),
     "git push"),
    (re.compile(r"\bcommit\b", re.IGNORECASE), "git commit"),
    (re.compile(r"\btag\b", re.IGNORECASE), "git tag"),
    (re.compile(r"\bstash\b", re.IGNORECASE), "git stash"),
    (re.compile(r"\breset --hard\b", re.IGNORECASE), "git reset --hard"),
    (re.compile(r"\bcheckout\b", re.IGNORECASE), "git checkout"),
    (re.compile(r"\brestore\b", re.IGNORECASE), "git restore"),
    (re.compile(r"\bdelete (?:a |the )?branch", re.IGNORECASE),
     "git branch -D"),
)
_NEGATOR = re.compile(r"\b(never|must not|do not|don['\u2019]t)\b",
                      re.IGNORECASE)

#: A path is a subject only with one of these actions in the sentence.
_ACCESS_VERB = re.compile(
    r"\b(rm|delete[sd]?|remov\w*|writ\w*|edit\w*|read\w*|kill\w*|"
    r"overwrit\w*|cat|modif\w*|touch\w*|mv|mov\w*|truncat\w*|"
    r"clobber\w*|chmod|chown|open\w*)\b", re.IGNORECASE)

#: Subjects shorter than this are noise.
MIN_SUBJECT_CHARS = 3


#: `(subject, words)`: the hard rules Dark Army's own start prompts state
#: (`dispatch.py`), every card started in any project carries them. `words`
#: is copied from the prompts and a test keeps it there. "Never merge into
#: trunk" is deliberately absent: the merge-fix run itself runs `git merge`.
LAUNCH_SOURCE = "Dark Army's start prompts"
LAUNCH_PROMPT_RULES = (
    ("git stash", "Never stash"),
    ("git reset --hard", "never `git reset --hard`"),
    ("git checkout", "never `git checkout`"),
    ("git restore", "restore a file"),
    ("git push", "never push"),
    ("git tag", "tag, install, release"),
    ("git branch -D", "delete a branch"),
)

#: Runners that make a present test file count as run by CI.
_CI_RUNNERS = ("pytest", "swift test", "xcodebuild test", "node --test",
               "vitest", "jest")

#: Hook events that can refuse or check before work lands.
HOOK_EVENTS = ("PreToolUse", "Stop")

#: A hook command that only reports, never refuses.
_REPORTING_HOOKS = ("dark-army-notify", "bob-companion-notify")


def _fold(text: str) -> str:
    return " ".join(str(text or "").split()).lower()


def _blocks(text: str):
    """`(start_line, joined text, marked)` per paragraph, bullet or table
    row, outside fenced code. Headings are skipped."""
    out = []
    current: list = []
    start = 0
    marked = False
    in_fence = False

    def flush():
        nonlocal current, start, marked
        if current:
            out.append((start, " ".join(current), marked))
        current, start, marked = [], 0, False

    for number, raw in enumerate(str(text or "").splitlines(), 1):
        if _FENCE.match(raw):
            flush()
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") \
                or stripped.startswith("<!--") and stripped.endswith("-->") \
                and JUDGMENT_MARK not in stripped:
            flush()
            continue
        if stripped.startswith("|") or _BULLET.match(raw):
            flush()
        has_mark = JUDGMENT_MARK in stripped
        body = stripped.replace(JUDGMENT_MARK, " ")
        body = _BULLET.sub("", body).strip()
        if stripped.startswith("|"):
            body = " ".join(c.strip() for c in body.strip("|").split("|"))
        if not current:
            start = number
        current.append(body)
        marked = marked or has_mark
        if stripped.startswith("|"):
            flush()
    flush()
    return out


def _path_subject(span: str, sentence: str) -> bool:
    """Whether one backticked word is a path a rule can bar: a test file, or
    a file path with an access verb in the sentence. Pointers (markdown
    files, slash commands, `$VAR` paths, bare directories) are not."""
    if is_test_file(span):
        return True
    if not ("/" in span or span.startswith((".", "~"))):
        return False
    if (len(span) < MIN_SUBJECT_CHARS or span.endswith("/")
            or span.lower().endswith(".md") or span.startswith("$")
            or (span.startswith("/") and span.count("/") == 1)):
        return False
    return bool(_ACCESS_VERB.search(sentence))


def subjects(sentence: str) -> list:
    """The checkable actions a sentence names, in order, without repeats.
    When unsure a phrase is an action it is left out: the rule then reads as
    left to judgement, never as a gap."""
    text = str(sentence or "")
    found: list = []

    def add(value: str) -> None:
        value = value.strip()
        if len(value) >= MIN_SUBJECT_CHARS and value not in found:
            found.append(value)

    for span in _BACKTICKED.findall(text):
        span = span.strip()
        words = span.split()
        if not words:
            continue
        if words[0] in COMMAND_WORDS:
            add(span)
        elif len(words) == 1 and _path_subject(span, text):
            add(span)
    plain = [subject for pattern, subject in WORD_SUBJECTS
             if pattern.search(text)]
    if "git push --force" in plain and "git push" in plain:
        plain.remove("git push")
    if re.search(r"\bgit\b", text, re.IGNORECASE) or (
            _NEGATOR.search(text) and len(plain) >= 2):
        for subject in plain:
            if not any(f.startswith(subject) for f in found):
                add(subject)
    return found


def extract(texts: dict) -> tuple:
    """`(rows, truncated)` from `{relpath: text}`. Rows are unclassified:
    `kind` is `prose` or `judgment` until `classify` runs."""
    rows: list = []
    seen: set = set()
    truncated = False
    for rel in sorted(texts or {})[:MAX_FILES]:
        for line_no, block, marked in _blocks(texts.get(rel)):
            for sentence in _SENTENCE_SPLIT.split(block):
                sentence = " ".join(sentence.split())
                if not sentence or not TRIGGER.search(sentence):
                    continue
                key = _fold(sentence)
                if key in seen:
                    continue
                if len(rows) >= MAX_RULES:
                    return rows, True
                seen.add(key)
                found = subjects(sentence)
                rows.append({
                    "text": sentence[:MAX_TEXT_CHARS],
                    "source": "%s:%d" % (rel, line_no),
                    "line": line_no, "kind": PROSE, "how": "",
                    "subject": found[0] if found else "",
                    "subjects": found, "marked": bool(marked),
                    "negated": bool(_NEGATOR.search(sentence))})
    return rows, truncated


def launch_rows() -> list:
    """The launch-prompt rules as unclassified rows."""
    rows = []
    for subject, words in LAUNCH_PROMPT_RULES:
        rows.append({
            "text": words[:1].upper() + words[1:],
            "source": LAUNCH_SOURCE, "line": 0, "kind": PROSE, "how": "",
            "subject": subject, "subjects": [subject], "marked": False,
            "negated": True})
    return rows


def deny_covers(rule, subject) -> bool:
    """Whether one settings row (`Bash(git reset:*)`) bars one subject."""
    match = re.match(r"^\s*(\w+)\((.*)\)\s*$", str(rule or ""), re.DOTALL)
    subject = str(subject or "").strip()
    if not match or not subject:
        return False
    tool, spec = match.group(1), match.group(2).strip()
    if tool == "Bash":
        if spec.endswith(":*"):
            prefix = spec[:-2].strip()
            return bool(prefix) and (
                subject == prefix or subject.startswith(prefix + " "))
        # A trailing ` *` also bars the command with nothing after it.
        if spec.endswith(" *") and subject == spec[:-2]:
            return True
        return fnmatch.fnmatchcase(subject, spec)
    if tool in ("Read", "Edit", "Write"):
        if " " in subject or not spec:
            return False
        for variant in (spec.replace("**/", "*/"), spec.replace("**/", "")):
            variant = variant.replace("**", "*")
            if fnmatch.fnmatchcase(subject, variant):
                return True
        return False
    return False


def _first_deny(rules, subject):
    for rule, where in rules:
        if deny_covers(rule, subject):
            return rule, where
    return None


def run_text(workflow: str) -> str:
    """Only the commands a workflow runs: every `run:` value, one line or a
    block scalar. Never the `paths:` filters, triggers or step names."""
    lines = str(workflow or "").splitlines()
    out: list = []
    n = 0
    while n < len(lines):
        match = re.match(r"^(\s*)(?:-\s+)?run:\s*(.*)$", lines[n])
        n += 1
        if not match:
            continue
        indent, rest = len(match.group(1)), match.group(2).strip()
        if rest[:1] in ("|", ">"):
            while n < len(lines) and (
                    not lines[n].strip()
                    or len(lines[n]) - len(lines[n].lstrip()) > indent):
                out.append(lines[n].strip())
                n += 1
        elif rest:
            out.append(rest)
    return "\n".join(out)


def _in_text(subject: str, text: str) -> bool:
    """The subject whole, on word boundaries, never a substring of a longer
    word or path."""
    return bool(re.search(
        r"(?<![\w/.-])" + re.escape(subject) + r"(?![\w-])", str(text or "")))


def _cover(subject, *, deny, ask, bypass, hooks, runs, tests_present,
           negated=False):
    """`(kind, how)` for one subject, or `None` where nothing stops it."""
    hit = _first_deny(deny, subject)
    if hit:
        return DENY, "Blocked by %s in %s" % (hit[0], hit[1])
    if not bypass:
        hit = _first_deny(ask, subject)
        if hit:
            return ASK, "Asks you first: %s in %s" % (hit[0], hit[1])
    if subject.split()[0] in COMMAND_WORDS:
        for hook in hooks:
            text = str(hook.get("text") or "")
            if any(mark in text for mark in _REPORTING_HOOKS) \
                    or str(hook.get("event") or "") not in HOOK_EVENTS:
                continue
            if _in_text(subject, text):
                return HOOK, "Checked by a %s hook in %s" % (
                    hook.get("event"), hook.get("file"))
    # A workflow that RUNS a barred command is the opposite of a block: for
    # a prohibition no `run:` match counts, so the rule stays only asked for.
    if negated:
        return None
    is_test = bool(_TEST_FILE.match(subject)) and subject in tests_present
    for where, text in runs:
        if _in_text(subject, text) or (is_test and any(
                runner in text for runner in _CI_RUNNERS)):
            return CI, "Run by CI: %s" % where
    return None


def classify(row: dict, *, deny: Iterable = (), ask: Iterable = (),
             bypass: bool = False, hooks: Iterable = (),
             workflows: Iterable = (), tests_present: Iterable = ()) -> dict:
    """The row with its `kind`, `how` and first `subject` set.

    A rule is enforced only when **every** checkable subject is covered, by
    the strongest of deny, ask, hook, ci for that subject; one uncovered
    subject makes it `prose` and `how` says what is and is not covered. A
    marked rule or one with no subject is `judgment`.

    `deny` / `ask`: `(rule, file)`. `hooks`: dicts of `event`, `file` and
    `text` (the command and the in-root script it names). `workflows`:
    `(file, text)`; only their `run:` commands count. `tests_present`: test
    file names found under the root.
    """
    row = dict(row)
    found = list(row.get("subjects") or [])
    if row.get("marked"):
        row.update(kind=JUDGMENT, how="Marked as judgement")
        return row
    if not found:
        row.update(kind=JUDGMENT, how="Nothing a machine can check")
        return row
    deny, ask = list(deny), list(ask)
    # Recorded at extraction from the whole sentence; a row built by hand
    # falls back to its (clamped) text.
    negated = bool(row["negated"]) if "negated" in row else bool(
        _NEGATOR.search(str(row.get("text") or "")))
    runs = [(where, run_text(text)) for where, text in workflows]
    present = set(tests_present or ())
    covers = [(subject, _cover(subject, deny=deny, ask=ask, bypass=bypass,
                               hooks=list(hooks), runs=runs,
                               tests_present=present, negated=negated))
              for subject in found]
    row["subject"] = found[0]
    done = [c for _s, c in covers if c]
    gaps = [s for s, c in covers if not c]
    if not gaps:
        order = (DENY, ASK, HOOK, CI)
        if len(covers) == 1:
            how = done[0][1]
        else:
            how = "; ".join("%s \u2014 %s" % (s_, c[1])
                            for s_, c in covers)
        row.update(kind=min((c[0] for c in done), key=order.index), how=how)
    elif done:
        row.update(kind=PROSE, how="Partly: %s; nothing stops %s" % (
            "; ".join("%s \u2014 %s" % (s_, c[1]) for s_, c in covers if c),
            ", ".join(gaps)))
    elif not negated:
        # Something to do, not something to stop: no deny row can cover it
        # and an uncovered one is not a gap a person could close.
        row.update(kind=JUDGMENT, how="Nothing a machine can check")
    else:
        row.update(kind=PROSE, how="Only asked for \u2014 nothing stops it")
    return row


def summary(rows, truncated: bool = False) -> dict:
    """`{total, enforced, judgment, prose_only, truncated, line}`."""
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    out = {
        "total": len(rows),
        "enforced": sum(1 for r in rows if r.get("kind") in ENFORCED_KINDS),
        "judgment": sum(1 for r in rows if r.get("kind") == JUDGMENT),
        "prose_only": sum(1 for r in rows if r.get("kind") == PROSE),
        "truncated": bool(truncated), "line": ""}
    out["line"] = line(out)
    return out


def line(summary_: Optional[dict]) -> str:
    """`3 rules are only asked for · 12 enforced · 40 left to judgement`."""
    s = summary_ if isinstance(summary_, dict) else {}
    gaps = int(s.get("prose_only") or 0)
    if gaps == 0:
        head = "No checkable rule is only asked for"
    elif gaps == 1:
        head = "1 rule is only asked for"
    else:
        head = "%d rules are only asked for" % gaps
    text = "%s \u00b7 %d enforced \u00b7 %d left to judgement" % (
        head, int(s.get("enforced") or 0), int(s.get("judgment") or 0))
    return text[:MAX_LINE_CHARS]


def counts(summary_: Optional[dict]) -> tuple:
    """What `hard_rules_counted` watches for a change."""
    s = summary_ if isinstance(summary_, dict) else {}
    return tuple(int(s.get(k) or 0) for k in (
        "prose_only", "enforced", "judgment", "total"))
