"""No pack or checkout permission row pre-approves an open whole-file reader.

``Read`` deny rows are not a dependable guard over Bash, so an open-ended row
such as ``Bash(grep:*)`` lets an agent run that command on a file the pack
protects without this list having asked. This models the row spellings; it
does not run the CLI's matcher, and removing a row does not by itself promise
a prompt (the CLI runs some read-only commands inside the project unasked).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from dark_army_menubar import pack_render

HOST = Path(__file__).resolve().parents[1]
REPO = HOST.parent

#: Commands that print, page, search, transform or encode a whole file named
#: on their command line.
READERS = frozenset("""
    cat bat head tail less more most view grep egrep fgrep zgrep rg ag ack awk
    gawk nawk mawk sed gsed strings xxd od hexdump hd base64 base32 uuencode
    cut sort uniq nl tac rev paste join fold fmt pr column expand unexpand
    diff sdiff cmp comm look jq yq plutil xmllint textutil iconv dd zcat gzcat
    bzcat xzcat zless
""".split())

#: Commands that run whatever program their arguments spell out.
INTERPRETERS = frozenset(
    "python python3 perl ruby node deno bun osascript bash sh zsh php lua swift"
    .split())

#: Transparent prefixes: the command that matters comes after them.
WRAPPERS = frozenset("env xargs command nice nohup time sudo".split())

_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SEGMENTS = re.compile(r"&&|\|\||;|\|")


def _command(tokens: list[str]) -> tuple[str, list[str]]:
    """The command word's basename and what follows it, past any prefix."""
    wrapped = False
    while tokens:
        word = tokens[0]
        name = word.rsplit("/", 1)[-1]
        if _ASSIGNMENT.match(word):
            pass
        elif name in WRAPPERS or name.endswith("low-priority.sh"):
            wrapped = True
        elif not (wrapped and (word.startswith("-") or word.isdigit())):
            return name, tokens[1:]
        tokens = tokens[1:]
    return "", []


def _is_open_reader(row: str) -> bool:
    if row == "Bash":
        return True
    if not (row.startswith("Bash(") and row.endswith(")")):
        return False
    body = row[len("Bash("):-1].strip()
    if body in ("*", ":*"):
        return True
    ends_open = body.endswith("*")
    segments = _SEGMENTS.split(body)
    for index, segment in enumerate(segments):
        segment = segment.strip()
        if segment.endswith(":*"):
            segment = segment[:-2]
        segment = segment.rstrip("*")
        name, rest = _command(segment.split())
        # A reader with a wildcard anywhere takes an argument nobody named.
        if name in READERS and "*" in body:
            return True
        if not ends_open:
            continue
        # A bare wrapper left open: whatever command follows it is allowed.
        if not name and segment.strip() and index == len(segments) - 1:
            return True
        if name in INTERPRETERS and (not rest or rest[0].startswith("-")):
            return True
    return False


def unscoped_reader_rows(rows) -> list[str]:
    """The rows that pre-approve a whole-file reader with an open argument."""
    return [row for row in rows if _is_open_reader(row)]


@pytest.mark.parametrize("row", [
    "Bash(grep:*)",
    "Bash(awk:*)",
    "Bash(cat:*)",
    "Bash(plutil:*)",
    "Bash(grep -rn *)",
    "Bash(cat * notes.txt)",
    "Bash(cat*)",
    "Bash(cd host && sed:*)",
    "Bash(git status | head:*)",
    "Bash(xargs cat:*)",
    "Bash(env:*)",
    "Bash(xargs:*)",
    "Bash(sudo:*)",
    "Bash(env *)",
    "Bash(xargs -0:*)",
    "Bash(LANG=C nice -n 10 grep:*)",
    "Bash(../.claude/skills/buildidea/low-priority.sh cat:*)",
    "Bash(/usr/bin/head:*)",
    "Bash(python3:*)",
    "Bash(python3 *)",
    "Bash(python3 -c:*)",
    "Bash",
    "Bash(*)",
    "Bash(:*)",
])
def test_an_open_reader_row_is_flagged(row):
    assert unscoped_reader_rows([row]) == [row]


@pytest.mark.parametrize("row", [
    "Bash(plutil -extract aps-environment raw -o - -)",
    "Bash(python3 .claude/skills/scout/scout_check.py:*)",
    "Bash(python3 -m unittest discover -s scripts/tests -p 'test_*.py')",
    "Bash(git diff:*)",
    "Bash(swift build:*)",
    "mcp__dark-army",
    "Read(**/.dark-army/key)",
])
def test_a_scoped_row_passes(row):
    assert unscoped_reader_rows([row]) == []


#: `gate.sh` subcommands that run a command their caller spells out.
GATE_RUNS_A_COMMAND = frozenset(
    "run simulator simulator-boot simulator-own baseline".split())


def gate_rows_that_run_commands(rows) -> list[str]:
    """The `gate.sh` rows that are open, or name a subcommand that runs
    whatever its arguments spell."""
    bad = []
    for row in rows:
        _head, found, tail = row.partition("gate.sh")
        if not found or not row.startswith("Bash("):
            continue
        words = tail.rstrip(")").replace(":*", " *").split()
        if (not words or words[0] in GATE_RUNS_A_COMMAND
                or words[0].startswith("*")):
            bad.append(row)
    return bad


@pytest.mark.parametrize("row", [
    "Bash(bash .claude/skills/buildidea/gate.sh:*)",
    "Bash(bash .claude/skills/buildidea/gate.sh *)",
    "Bash(bash .claude/skills/buildidea/gate.sh run:*)",
    "Bash(bash .claude/skills/buildidea/gate.sh simulator:*)",
    "Bash(bash .claude/skills/buildidea/gate.sh simulator-boot:*)",
    "Bash(bash .claude/skills/buildidea/gate.sh simulator-own --:*)",
    "Bash(bash .claude/skills/buildidea/gate.sh baseline:*)",
])
def test_a_gate_row_that_runs_a_command_is_flagged(row):
    assert gate_rows_that_run_commands([row]) == [row]


@pytest.mark.parametrize("row", [
    "Bash(bash .claude/skills/buildidea/gate.sh chrome:*)",
    "Bash(bash .claude/skills/buildidea/gate.sh simulator-pick:*)",
    "Bash(bash .claude/skills/buildidea/gate.sh gitnexus:*)",
])
def test_a_gate_row_that_runs_nothing_passes(row):
    assert gate_rows_that_run_commands([row]) == []


def _allow(text: str) -> list[str]:
    return json.loads(text.replace("{{ALLOW_ROWS}}", ""))["permissions"]["allow"]


def _rendered(profile: str) -> list[str]:
    mapping = pack_render.render(profile, "xx", "sample-app")
    return pack_render.settings_allow_rows(mapping[pack_render.SETTINGS_KEY])


def _clean(rows: list[str], source: str) -> None:
    assert rows, f"no allow rows read from {source}"
    bad = unscoped_reader_rows(rows)
    assert not bad, (
        f"{source} pre-approves a whole-file reader with an open argument: "
        f"{bad}")
    gates = gate_rows_that_run_commands(rows)
    assert not gates, f"{source} pre-approves running any command: {gates}"


def test_the_raw_template_is_clean():
    template = (pack_render.vendor_dir() / "template" / ".claude"
                / "settings.json")
    _clean(_allow(template.read_text(encoding="utf-8")), str(template))


def test_every_shipped_profile_is_clean():
    profiles = sorted(
        (pack_render.vendor_dir() / "profiles").glob("*/profile.json"))
    assert profiles
    for path in profiles:
        rows = json.loads(path.read_text(encoding="utf-8")).get(
            "settings_allow") or []
        bad = unscoped_reader_rows(rows)
        assert not bad, f"{path} pre-approves an open whole-file reader: {bad}"
        assert not gate_rows_that_run_commands(rows), path


@pytest.mark.parametrize("profile", pack_render.PROFILES)
def test_the_rendered_settings_are_clean(profile):
    _clean(_rendered(profile), f"the rendered {profile} profile")


def test_this_checkouts_own_settings_are_clean():
    settings = REPO / ".claude" / "settings.json"
    _clean(_allow(settings.read_text(encoding="utf-8")), str(settings))


@pytest.mark.parametrize("profile", pack_render.PROFILES)
def test_no_rendered_profile_allows_grep_or_awk(profile):
    rows = _rendered(profile)
    assert "Bash(grep:*)" not in rows
    assert "Bash(awk:*)" not in rows
