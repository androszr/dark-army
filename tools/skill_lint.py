#!/usr/bin/env python3
"""Skill and brief linter: deterministic pass/fail rules, no network, no model.

Run by hand (`python3 tools/skill_lint.py [--root DIR] [--report]`) and by
`host/tests/test_skill_lint.py` inside the host suite, so CI refuses a skill
or helper brief that breaks a rule. The rules are described, with their
rationale, in `docs/agents.md`, *The lint every skill and brief passes*.

Subjects: every `.claude/skills/<name>/SKILL.md` (top level only) and every
`.claude/agents/*.md`. Every other `.md` file inside a skill's folder is read
for `references-exist` alone, resolved against the root, the skill's folder
or its own folder.

Where the figures come from. The idea is Uber's "code smell" checks for agent
skills (https://www.uber.com/us/en/blog/optimizing-ubers-agent-skills/):
numbered steps, a failure table where "try again" does not count, an
always-loaded name and description of about 100 tokens, a body under 500
lines, and no `.mcp.json` inside a skill. No tokenizer exists in the standard
library, so the listing budget counts characters: 512 for name plus
description (about 128 tokens at the usual four characters a token). The
hard ceilings (`name` at most 64 characters of `[a-z0-9-]`, `description` at
most 1024 characters) are the open Agent Skills format's own limits.

Structural rules bind every skill, copied-in ones included; style rules
(`numbered-steps`, `recovery-table`, `bare-retry`) skip `STYLE_EXEMPT`.
Today's shortfalls sit on `ALLOWLIST`, listed with a reason and ceilinged by
`ALLOWLIST_CEILING`; the test refuses an entry that has started passing.

The agent pack's skills and briefs are linted as `pack_render.render` fills
them in, through `lint_rendered`, by `host/tests/test_skill_lint_pack.py`,
which owns the render because the render needs `dark_army_menubar`; the
pack's exceptions live in that test.

A second, wider pass only warns: `shouting()` reads `CLAUDE.md`, `AGENTS.md`,
every `.md` inside every skill folder, every brief and the agent pack
template's copies for all-caps `MUST`, `NEVER`, `IMPORTANT` and for effort
phrases such as "think hard". It prints one `warning:` line per hit before the
ok line and never changes the exit code. The rule is described in
`docs/agents.md`, *The lint every skill and brief passes*.

Standard library only, Python 3.9 or newer.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

LISTING_BUDGET_CHARS = 512
DESCRIPTION_MAX_CHARS = 1024
NAME_MAX_CHARS = 64
BODY_MAX_LINES = 500

# Skills whose style is not ours to fix here: the key is a skill name, or a
# prefix when it ends in "-".
STYLE_EXEMPT = {
    "gitnexus-": "rewritten by `gitnexus analyze`; an edit is lost on the next index",
    "shunt": "master is the pack template; copied by `tools/sync_shunt_skill.py`",
    "knowledge": "master is the pack template; copied by `tools/sync_knowledge_skill.py`",
    "security-audit": (
        "master is the pack template; copied by `tools/sync_security_audit_skill.py`"
    ),
}

# (subject, string, reason): text that looks like a path and is not one.
NOT_REFERENCES = [
    (
        ".claude/skills/integration-pass/SKILL.md",
        "host/host/dist",
        "names the wrong path a stray cd produces",
    ),
    (
        ".claude/skills/shunt/SKILL.md",
        "docs/context.md",
        "a generic instruction-file name the guard recognises in any project; "
        "the pack template's text",
    ),
    (
        ".claude/skills/autopilot/SKILL.md",
        ".claude/skills/taste/SKILL.md",
        "the goal's project, where the agent pack installs the taste skill; "
        "this checkout carries it only in the pack template",
    ),
    (
        ".claude/skills/goal/SKILL.md",
        ".claude/skills/taste/SKILL.md",
        "the goal's project, where the agent pack installs the taste skill; "
        "this checkout carries it only in the pack template",
    ),
]

_NO_RECOVERY = (
    "no failure table yet; follow-up card: Skill lint: write failure tables "
    "for the nine listed skills"
)

# (subject path, rule id) -> reason naming the follow-up card.
ALLOWLIST = {}
for _skill in (
    "analytics",
    "autopilot",
    "buildidea",
    "daemon-probe",
    "goal",
    "integration-pass",
    "review",
    "security-audit-update",
):
    ALLOWLIST[(".claude/skills/%s/SKILL.md" % _skill, "recovery-table")] = _NO_RECOVERY
ALLOWLIST_CEILING = 8

RULES = (
    "frontmatter",
    "name",
    "description-max",
    "listing-budget",
    "body-length",
    "no-mcp-json",
    "references-exist",
    "numbered-steps",
    "recovery-table",
    "bare-retry",
)

COMMAND_PREFIXES = (
    "python3 ",
    "python ",
    "bash ",
    "sh ",
    "cd ",
    "git ",
    "gh ",
    "swift ",
    "xcodebuild ",
    "node ",
    "npx ",
    "curl ",
)
SHELL_TAGS = {"bash", "sh", "shell", "zsh", "console"}
BARE_RETRIES = {
    "try again",
    "try again later",
    "retry",
    "retry it",
    "retry later",
    "rerun",
    "rerun it",
    "re-run",
    "re-run it",
    "run again",
    "run it again",
}
_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w-]*)")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_STEP_ITEM_RE = re.compile(r"^\s*\d+\.\s+\S")
_STEP_HEADING_RE = re.compile(
    r"^#{2,4}\s+(?:(?:Step|Phase|Stage)\s+[A-Z]?\d+|\d+)[.):]?\s", re.IGNORECASE
)
_FAIL_HEADING_RE = re.compile(
    r"\b(fail|fails|failed|failure|failures|error|errors|recover|recovery|"
    r"troubleshoot|troubleshooting)\b|goes wrong",
    re.IGNORECASE,
)
_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}")
_TICKS_RE = re.compile(r"`([^`\n]+)`")
_LINK_RE = re.compile(r"\]\(([^)\s]+)\)")
_KEY_RE = re.compile(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$")
_PLACEHOLDER_CHARS = set("<>{}$*…|")


@dataclass
class Violation:
    path: str
    rule: str
    message: str
    allowed: bool = False

    def line(self):
        return "%s: %s: %s" % (self.path, self.rule, self.message)


@dataclass
class Subject:
    kind: str  # "skill", "brief" or "reference"
    name: str  # folder name or file stem
    path: Path  # the file
    rel: str  # repo-relative, posix
    folder: Path  # where a relative reference may also resolve


# --------------------------------------------------------------- frontmatter


def _unquote(value):
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return re.sub(r"\\(.)", r"\1", value[1:-1])
    if len(value) >= 2 and value[0] == "'" and value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def parse_frontmatter(text):
    """Return (fields, body_lines, error). A YAML subset: enough for every file."""
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != "---":
        return None, lines, "does not open with a --- line"
    end = None
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            end = i
            break
    if end is None:
        return None, lines, "the frontmatter is never closed by a --- line"
    block = lines[1:end]
    body = lines[end + 1 :]
    fields = {}
    i = 0
    while i < len(block):
        line = block[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        match = _KEY_RE.match(line) if not line[0].isspace() else None
        if not match:
            return None, body, "cannot parse frontmatter line %d: %r" % (i + 2, line[:60])
        key, value = match.group(1), match.group(2).strip()
        i += 1
        cont = []
        while i < len(block) and (not block[i].strip() or block[i][0].isspace()):
            cont.append(block[i])
            i += 1
        while cont and not cont[-1].strip():
            cont.pop()
        if value in (">", ">-", ">+", "|", "|-", "|+"):
            stripped = [c.strip() for c in cont]
            joiner = "\n" if value.startswith("|") else " "
            fields[key] = joiner.join(s for s in stripped if s or joiner == "\n").strip()
        else:
            parts = [value] + [c.strip() for c in cont if c.strip()]
            fields[key] = _unquote(" ".join(p for p in parts if p))
    return fields, body, None


# ------------------------------------------------------------------ markdown


def split_fences(lines):
    """Return (outside_lines, fence_tags): lines outside fenced code, and the
    info tag of each fenced block."""
    outside, tags = [], []
    fence = None
    for line in lines:
        match = _FENCE_RE.match(line)
        if fence is None:
            if match:
                fence = match.group(1)
                tags.append(match.group(2).lower())
            else:
                outside.append(line)
        elif match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence):
            fence = None
    return outside, tags


# ------------------------------------------------- the shouting warning scan

SHOUTED_WORDS = ("MUST", "NEVER", "IMPORTANT")
_SHOUT_RE = re.compile(r"(?<![\w-])(MUST|NEVER|IMPORTANT)(?![\w-])")
EFFORT_PHRASES_RE = re.compile(
    r"\bthink\s+(?:really\s+|very\s+)?hard(?:er)?\b|\bultrathink\b|\bbe\s+thorough\b",
    re.IGNORECASE,
)

# `gitnexus analyze` writes the block between these markers and rewrites it on
# every re-index, so an edit there is lost; the keep marker turns that off and
# leaves the block hand-written, so it is scanned.
TOOL_BLOCK_START = "<!-- gitnexus:start -->"
TOOL_BLOCK_END = "<!-- gitnexus:end -->"
TOOL_BLOCK_KEEP = "<!-- gitnexus:keep -->"

_PACK_TEMPLATE = "host/dark_army_menubar/agent_pack/template/"

# Text that is not ours to edit: a relative-path prefix, and why.
SHOUT_EXEMPT = {
    ".claude/skills/gitnexus-": "rewritten by `gitnexus analyze`; an edit is lost on the next index",
    ".claude/skills/security-audit/upstream/": (
        "Cloudflare's files byte for byte, pinned by upstream-pin.json, never edited by hand"
    ),
    _PACK_TEMPLATE + ".claude/skills/security-audit/upstream/": (
        "Cloudflare's files byte for byte, pinned by upstream-pin.json, never edited by hand"
    ),
}

_SHOUT_HINT = (
    "say why the rule holds in a plain sentence; a rule that must never break "
    "belongs in a deny row in .claude/settings.json or a hook, not in capitals"
)
_EFFORT_HINT = "drop it; set the effort level for the run instead of asking for effort in words"


@dataclass
class Finding:
    path: str
    lineno: int
    rule: str
    message: str
    hint: str

    def text(self):
        return "warning: %s:%d: %s: %s; fix: %s" % (
            self.path, self.lineno, self.rule, self.message, self.hint)


def _numbered_outside_fences(lines):
    """(line number, line) for each line outside fenced code, numbered from 1."""
    fence = None
    for number, line in enumerate(lines, 1):
        match = _FENCE_RE.match(line)
        if fence is None:
            if match:
                fence = match.group(1)
            else:
                yield number, line
        elif match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence):
            fence = None


def _tool_block_lines(lines):
    """Line numbers inside a tool-written block, markers included."""
    skipped = set()
    start = None
    for number, line in enumerate(lines, 1):
        if start is None:
            if TOOL_BLOCK_START in line:
                start = number
        elif TOOL_BLOCK_END in line:
            block = lines[start - 1:number]
            if not any(TOOL_BLOCK_KEEP in b for b in block):
                skipped.update(range(start, number + 1))
            start = None
    return skipped


def scan_text(rel, text):
    lines = text.splitlines()
    skipped = _tool_block_lines(lines)
    found = []
    for number, line in _numbered_outside_fences(lines):
        if number in skipped:
            continue
        bare = _TICKS_RE.sub("", line)
        for match in _SHOUT_RE.finditer(bare):
            found.append(Finding(rel, number, "shouting",
                                 'all-caps "%s"' % match.group(1), _SHOUT_HINT))
        for match in EFFORT_PHRASES_RE.finditer(bare):
            found.append(Finding(rel, number, "effort-phrase",
                                 '"%s"' % match.group(0), _EFFORT_HINT))
    return found


def instruction_files(root):
    found = set()
    for base in (root, root / _PACK_TEMPLATE):
        for name in ("CLAUDE.md", "AGENTS.md"):
            if (base / name).is_file():
                found.add(base / name)
        skills = base / ".claude" / "skills"
        if skills.is_dir():
            found.update(p for p in skills.rglob("*.md") if p.is_file())
        agents = base / ".claude" / "agents"
        if agents.is_dir():
            found.update(p for p in agents.glob("*.md") if p.is_file())
    return sorted(found)


def _shout_exempt(rel):
    return any(rel.startswith(prefix) for prefix in SHOUT_EXEMPT)


def shouting(root):
    out = []
    for path in instruction_files(root):
        rel = path.relative_to(root).as_posix()
        if _shout_exempt(rel):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        out.extend(scan_text(rel, text))
    return out


def _reference_candidates(outside_lines):
    found = []
    text = "\n".join(outside_lines)
    spans = _TICKS_RE.findall(text) + _LINK_RE.findall(text)
    for span in spans:
        cand = span.strip()
        if "/" not in cand or "://" in cand:
            continue
        if cand.startswith("~") or cand.startswith("/"):
            continue
        if any(ch in _PLACEHOLDER_CHARS for ch in cand) or re.search(r"\s", cand):
            continue
        cand = re.sub(r":\d+(-\d+)?$", "", cand)
        cand = cand.split("#", 1)[0]
        cand = cand.rstrip(".,:;)")
        if cand and "/" in cand and cand not in found:
            found.append(cand)
    return found


def _headings(lines):
    out = []
    for i, line in enumerate(lines):
        match = _HEADING_RE.match(line)
        if match:
            out.append((i, len(match.group(1)), match.group(2)))
    return out


def _has_table(section_lines):
    rows = [ln for ln in section_lines if "|" in ln]
    for i, row in enumerate(rows):
        if _SEPARATOR_RE.match(row) and i >= 1:
            cells = [c for c in rows[i - 1].strip().strip("|").split("|")]
            data = [r for r in rows[i + 1 :] if not _SEPARATOR_RE.match(r)]
            if len(cells) >= 2 and data:
                return True
    return False


def _has_recovery_table(outside_lines):
    heads = _headings(outside_lines)
    for n, (idx, level, text) in enumerate(heads):
        if not (2 <= level <= 4) or not _FAIL_HEADING_RE.search(text):
            continue
        stop = len(outside_lines)
        for later_idx, later_level, _ in heads[n + 1 :]:
            if later_level <= level:
                stop = later_idx
                break
        if _has_table(outside_lines[idx + 1 : stop]):
            return True
    return False


def _bare_retry_items(outside_lines):
    hits = []
    for line in outside_lines:
        texts = []
        item = re.match(r"^\s*(?:[-*+]|\d+\.)\s+(.*)$", line)
        if item:
            texts.append(item.group(1))
        if "|" in line and not _SEPARATOR_RE.match(line):
            texts.extend(line.strip().strip("|").split("|"))
        for text in texts:
            norm = re.sub(r"[*_`]", "", text).strip().rstrip(".!,;: ").lower()
            if norm in BARE_RETRIES:
                hits.append(text.strip())
    return hits


# ------------------------------------------------------------------- the lint


def _subjects(root):
    out = []
    skills = root / ".claude" / "skills"
    if skills.is_dir():
        for folder in sorted(skills.iterdir()):
            md = folder / "SKILL.md"
            if folder.is_dir() and md.is_file():
                rel = md.relative_to(root).as_posix()
                out.append(Subject("skill", folder.name, md, rel, folder))
    agents = root / ".claude" / "agents"
    if agents.is_dir():
        for md in sorted(agents.glob("*.md")):
            rel = md.relative_to(root).as_posix()
            out.append(Subject("brief", md.stem, md, rel, agents))
    return out


def _style_exempt(name):
    for key in STYLE_EXEMPT:
        if key.endswith("-") and name.startswith(key):
            return True
        if name == key:
            return True
    return False


def _exists(root, subject, cand):
    return (
        (root / cand).exists()
        or (subject.folder / cand).exists()
        or (subject.path.parent / cand).exists()
    )


def _reference_files(subject):
    """Every `.md` file in a skill's folder other than its own SKILL.md."""
    if subject.kind != "skill":
        return []
    return sorted(
        p for p in subject.folder.rglob("*.md") if p.is_file() and p != subject.path
    )


def _collect_refs(root, subject, lines, pending):
    outside, _tags = split_fences(lines)
    cands = _reference_candidates(outside)
    for cand in cands:
        first = cand.split("/", 1)[0]
        if (
            (root / first).exists()
            or (subject.folder / first).exists()
            or (subject.path.parent / first).exists()
        ):
            pending.append((subject, cand))
    return outside, _tags, cands


def _git_ignored(root, cands):
    if not cands:
        return set()
    try:
        done = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "--stdin"],
            input="\n".join(cands) + "\n",
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if done.returncode not in (0, 1):
        return set()
    return {ln.strip() for ln in done.stdout.splitlines() if ln.strip()}


def _mcp_json_files(root):
    bases = [
        root / ".claude" / "skills",
        root / ".agents" / "skills",
        root / ".claude" / "plugins",
    ]
    pack = root / "host" / "dark_army_menubar" / "agent_pack"
    bases += [pack / "template" / ".claude" / "skills", pack / "template" / ".agents" / "skills"]
    profiles = pack / "profiles"
    if profiles.is_dir():
        bases += sorted(p / "skills" for p in profiles.iterdir())
    found = []
    for base in bases:
        if not base.is_dir():
            continue
        for dirpath, _dirs, files in os.walk(str(base)):
            for fname in files:
                if fname == ".mcp.json":
                    found.append(Path(dirpath) / fname)
    return sorted(found)


def lint(root, git_ignore=True):
    root = Path(root)
    violations = []
    pending_refs = []  # (subject, candidate)

    def add(rel, rule, message):
        violations.append(Violation(rel, rule, message))

    for subject in _subjects(root):
        text = subject.path.read_text(encoding="utf-8", errors="replace")
        fields, body, error = parse_frontmatter(text)
        if fields is None:
            add(subject.rel, "frontmatter", error)
            continue
        name = fields.get("name", "")
        desc = fields.get("description", "")
        if not name or not desc:
            add(subject.rel, "frontmatter", "needs a name and a non-empty description")
        if name:
            if not _NAME_RE.match(name) or len(name) > NAME_MAX_CHARS:
                add(subject.rel, "name", "%r is not a lowercase-hyphen name of at most %d characters"
                    % (name, NAME_MAX_CHARS))
            elif name != subject.name:
                add(subject.rel, "name", "%r does not match %r" % (name, subject.name))
        if len(desc) > DESCRIPTION_MAX_CHARS:
            add(subject.rel, "description-max",
                "description is %d characters, over %d" % (len(desc), DESCRIPTION_MAX_CHARS))
        listing = len(name) + len(desc)
        if listing > LISTING_BUDGET_CHARS:
            add(subject.rel, "listing-budget",
                "name+description is %d characters, over %d" % (listing, LISTING_BUDGET_CHARS))
        if len(body) > BODY_MAX_LINES:
            add(subject.rel, "body-length",
                "body is %d lines, over %d" % (len(body), BODY_MAX_LINES))

        outside, tags, cands = _collect_refs(root, subject, body, pending_refs)

        if subject.kind == "skill" and not _style_exempt(subject.name):
            _style_rules(root, subject, outside, tags, cands, add)
        elif subject.kind == "brief":
            for hit in _bare_retry_items(outside):
                add(subject.rel, "bare-retry", "recovery step %r is only a retry" % hit)

    for skill in _subjects(root):
        for md in _reference_files(skill):
            text = md.read_text(encoding="utf-8", errors="replace")
            lines = text.split("\n")
            if lines and lines[0].rstrip() == "---":
                fields, fm_body, error = parse_frontmatter(text)
                lines = lines if fields is None and error else fm_body
            ref = Subject("reference", skill.name, md, md.relative_to(root).as_posix(),
                          skill.folder)
            _collect_refs(root, ref, lines, pending_refs)

    _check_references(root, pending_refs, add, git_ignore)

    for mcp in _mcp_json_files(root):
        add(mcp.relative_to(root).as_posix(), "no-mcp-json",
            "a server-connection file does not belong in a skill folder")

    for v in violations:
        v.allowed = (v.path, v.rule) in ALLOWLIST
    return violations


def lint_rendered(mapping):
    """Lint a rendered tree held in memory: `{relative path: bytes}`.

    The files are written under a temporary folder that is deleted on return;
    nothing is git-ignored there. Violation paths are relative to that root.
    """
    for key in mapping:
        if not key or key.startswith("/") or ".." in key.split("/"):
            raise ValueError("rendered path %r is outside its folder" % (key,))
    with tempfile.TemporaryDirectory(prefix="skill-lint-pack-") as d:
        tmp = Path(d).resolve()
        for key, data in mapping.items():
            target = tmp / key
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return lint(tmp, git_ignore=False)


def pack_master_path(vendor, rel, prefix, profile_dirs):
    """The file to edit for a rendered path, relative to `vendor`, or None."""
    vendor = Path(vendor)
    parts = rel.split("/")
    master_rel = rel
    prefixed = rel
    if len(parts) >= 3 and parts[:2] == [".claude", "agents"]:
        if parts[-1].startswith(prefix + "-"):
            parts[-1] = "{{P}}-" + parts[-1][len(prefix) + 1:]
        master_rel = "/".join(parts)
        prefixed = master_rel
    for name in reversed(list(profile_dirs)):
        for kind, folder in ((".claude/skills/", "skills"), (".claude/agents/", "agents")):
            if prefixed.startswith(kind):
                cand = Path("profiles") / name / folder / prefixed[len(kind):]
                if (vendor / cand).is_file():
                    return cand.as_posix()
    cand = Path("template") / master_rel
    if (vendor / cand).is_file():
        return cand.as_posix()
    return None


def _style_rules(root, subject, outside, tags, cands, add):
    is_workflow = bool(SHELL_TAGS & set(tags))
    if not is_workflow:
        for line in outside:
            for span in _TICKS_RE.findall(line):
                if span.startswith(COMMAND_PREFIXES):
                    is_workflow = True
    for hit in _bare_retry_items(outside):
        add(subject.rel, "bare-retry", "recovery step %r is only a retry" % hit)
    if not is_workflow:
        return
    local = [outside]
    folder = subject.folder.resolve()
    for cand in cands:
        if not cand.endswith(".md"):
            continue
        for base in (root, subject.folder):
            target = base / cand
            if target.is_file():
                try:
                    target.resolve().relative_to(folder)
                except ValueError:
                    continue
                if target.resolve() == subject.path.resolve():
                    break
                ref_text = target.read_text(encoding="utf-8", errors="replace")
                local.append(split_fences(ref_text.split("\n"))[0])
                break
    steps = 0
    for lines in local:
        for line in lines:
            if _STEP_ITEM_RE.match(line) or _STEP_HEADING_RE.match(line):
                steps += 1
    if steps < 2:
        add(subject.rel, "numbered-steps",
            "a workflow skill needs at least 2 numbered steps; found %d" % steps)
    if not any(_has_recovery_table(lines) for lines in local):
        add(subject.rel, "recovery-table",
            "a workflow skill needs a failure heading followed by a table of what to do")


def _check_references(root, pending, add, git_ignore=True):
    excused = {(s, string) for s, string, _reason in NOT_REFERENCES}
    missing = []
    for subject, cand in pending:
        if _exists(root, subject, cand):
            continue
        if any(subject.rel == s and string in cand for s, string in excused):
            continue
        missing.append((subject, cand))
    asked = sorted({c.rstrip("/") for _s, c in missing})
    # A directory pattern such as `dist/` only matches a path that ends in a
    # slash when the directory itself is absent, so ask both ways.
    ignored = _git_ignored(root, asked + [c + "/" for c in asked]) if git_ignore else set()
    for subject, cand in missing:
        bare = cand.rstrip("/")
        if bare in ignored or bare + "/" in ignored:
            continue
        add(subject.rel, "references-exist", "%r does not exist" % cand)


# ------------------------------------------------------------------------ CLI


def _measure(root):
    rows = []
    for subject in _subjects(root):
        text = subject.path.read_text(encoding="utf-8", errors="replace")
        fields, body, _err = parse_frontmatter(text)
        if fields is None:
            continue
        listing = len(fields.get("name", "")) + len(fields.get("description", ""))
        rows.append((subject.rel, listing, len(body)))
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description="Lint skills and helper briefs.")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root)
    violations = lint(root)
    failing = [v for v in violations if not v.allowed]
    allowed = [v for v in violations if v.allowed]
    for v in failing:
        print(v.line())
    if args.report:
        for v in allowed:
            print("allowed: " + v.line())
        for rel, listing, body in _measure(root):
            print("%s: name+description %d chars, body %d lines" % (rel, listing, body))
    for w in shouting(root):
        print(w.text())
    if failing:
        return 1
    subjects = _subjects(root)
    skills = sum(1 for s in subjects if s.kind == "skill")
    print("skill-lint: ok (%d skills, %d briefs, %d allowlisted)"
          % (skills, len(subjects) - skills, len(allowed)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
