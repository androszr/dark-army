"""Skills that fill facts in as they load (`docs/ship-efficiency.md`,
*Load-time context*).

Claude Code runs an inline ``!`command` `` in a skill body when the skill
opens and inlines the output; a command that is not allowed or exits non-zero
stops the skill from loading. So the list of injected commands is closed here,
each is read-only, bounded and always exits 0, and the step it replaces stays
written as the fallback.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INLINE = re.compile(r"(?:^|(?<=\s))!`([^`]+)`", re.M)
FENCED = re.compile(r"```!")

TREES = (
    ROOT / ".claude/skills",
    ROOT / ".agents/skills",
    ROOT / "host/dark_army_menubar/agent_pack/template/.claude/skills",
)

_FACTS = (
    "git rev-parse --abbrev-ref HEAD 2>/dev/null | head -n 1",
    "git rev-parse --show-toplevel 2>/dev/null | head -n 1",
    "ls -1d CLAUDE.md host/.venv/bin/pytest 2>/dev/null | head -n 2",
    "which swift 2>/dev/null | head -n 1",
)

LOAD_COMMANDS: dict[str, tuple[str, ...]] = {
    "review": (
        "grep -o '\"lastCommit\": *\"[0-9a-f]*\"' .gitnexus/meta.json 2>/dev/null | head -n 1",
        "git rev-parse --short=12 HEAD 2>/dev/null | head -n 1",
        "git status --porcelain 2>/dev/null | wc -l",
        "git log -5 --format='%h %s' 2>/dev/null | head -n 5 | cut -c1-120",
        "git rev-parse --show-toplevel 2>/dev/null | head -n 1",
    ),
    "buildidea": _FACTS
    + ("cat ${CLAUDE_SKILL_DIR}/banners/intro.txt 2>/dev/null | head -n 30",),
    "scout": _FACTS
    + ("cat .claude/skills/buildidea/banners/intro.txt 2>/dev/null | head -n 30",),
}

# (skill name, SKILL.md path) for every skill file in the scanned trees
SKILL_FILES = sorted(
    (p.parent.name, p) for tree in TREES for p in tree.glob("*/SKILL.md")
)
COMMANDS_DIR = ROOT / ".claude/commands"
EXTRA_FILES = sorted(COMMANDS_DIR.glob("*.md")) if COMMANDS_DIR.is_dir() else []

ALL_COMMANDS = [(s, c) for s, cs in LOAD_COMMANDS.items() for c in cs]
# ".." is refused by Claude Code's permission check, and a refused line stops
# the whole skill from opening (probed in a real session, docs/ship-efficiency.md).
FORBIDDEN = ("..", ";", "&&", "||", "$(", "`", "~", "$HOME", ".dark-army", "token", "key", "curl", "python")
STARTS = ("git rev-parse ", "git status ", "git log ", "grep -o ", "ls -1d ", "which ", "cat ")
ENDS = (
    re.compile(r"\| head -n (\d+)$"),
    re.compile(r"\| wc -l$"),
    re.compile(r"\| (?:head -n \d+ \| )?cut -c1-(\d+)$"),
)


def _skill_dir(skill: str) -> Path:
    return ROOT / ".claude/skills" / skill


def _section(text: str, heading: str) -> str:
    m = re.search(rf"^{re.escape(heading)}\n(.*?)(?=^## |^\*\*This file is|\Z)", text, re.M | re.S)
    assert m, f"no {heading} section"
    return m.group(1)


def test_every_injected_command_is_on_the_closed_list():
    seen: dict[str, set[str]] = {}
    for skill, path in SKILL_FILES:
        for cmd in INLINE.findall(path.read_text()):
            assert cmd in LOAD_COMMANDS.get(skill, ()), f"{path}: unlisted injection {cmd!r}"
            seen.setdefault(skill, set()).add(cmd)
    for path in EXTRA_FILES:
        assert not INLINE.search(path.read_text()), f"{path} injects a command"
    for skill, cmds in LOAD_COMMANDS.items():
        canonical = ROOT / ".claude/skills" / skill / "SKILL.md"
        found = set(INLINE.findall(canonical.read_text()))
        assert found == set(cmds), f"{canonical} does not hold exactly its listed commands"


def test_the_list_names_exactly_the_three_converted_skills():
    assert set(LOAD_COMMANDS) == {"review", "buildidea", "scout"}


def test_no_fenced_injection_block_anywhere():
    for _skill, path in SKILL_FILES:
        assert not FENCED.search(path.read_text()), f"{path} has a fenced ```! block"
    for path in EXTRA_FILES:
        assert not FENCED.search(path.read_text()), f"{path} has a fenced ```! block"


def test_a_stray_injection_in_prose_would_be_caught():
    assert INLINE.findall("see !`rm -rf x` here") == ["rm -rf x"]
    assert INLINE.findall("line\n!`git log`") == ["git log"]
    assert INLINE.findall("a `!` b") == []


@pytest.mark.parametrize("skill,cmd", ALL_COMMANDS)
def test_command_shape_is_safe(skill, cmd):
    probe = cmd.replace("2>/dev/null", "").replace("${CLAUDE_SKILL_DIR}", "")
    for bad in FORBIDDEN:
        assert bad not in probe, f"{skill}: {cmd!r} holds {bad!r}"
    assert ">" not in probe, f"{skill}: {cmd!r} redirects"
    assert cmd.startswith(STARTS), f"{skill}: {cmd!r} starts outside the read-only set"
    for pat in ENDS:
        m = pat.search(cmd)
        if m:
            limit = int(m.group(1)) if m.groups() else 0
            if "cut" in pat.pattern:
                assert limit <= 200
            elif "head" in pat.pattern:
                assert limit <= 30
            break
    else:
        pytest.fail(f"{skill}: {cmd!r} is not bounded by head, wc or cut")
    assert "$" not in probe, f"{skill}: {cmd!r} expands a variable"


def _prepared(cmd: str, skill: str) -> str:
    return cmd.replace("${CLAUDE_SKILL_DIR}", str(_skill_dir(skill)))


def _run(shell: str, cmd: str, cwd: Path):
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd)}
    return subprocess.run(
        [shell, "-c", cmd], cwd=cwd, capture_output=True, text=True, timeout=30, env=env
    )


@pytest.fixture
def non_git(tmp_path):
    d = tmp_path / "plain"
    d.mkdir()
    return d


@pytest.mark.parametrize("shell", ["/bin/bash", "/bin/zsh"])
@pytest.mark.parametrize("skill,cmd", ALL_COMMANDS)
def test_command_exits_zero_and_is_bounded_from_anywhere(skill, cmd, shell, non_git):
    if not Path(shell).exists():
        pytest.skip(f"{shell} not installed")
    for cwd in (ROOT, ROOT / "host", non_git):
        r = _run(shell, _prepared(cmd, skill), cwd)
        assert r.returncode == 0, f"{cmd!r} from {cwd}: {r.stderr}"
        assert len(r.stdout.splitlines()) <= 30
        assert len(r.stdout.encode()) <= 4096


def _git(repo: Path, *args: str):
    subprocess.run(
        [
            "git", "-c", "user.name=t", "-c", "user.email=t@t",
            "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args,
        ],
        cwd=repo, check=True, capture_output=True,
    )


def _snapshot(repo: Path):
    files = {
        str(p.relative_to(repo)): p.read_bytes()
        for p in sorted(repo.rglob("*"))
        if p.is_file() and ".git" not in p.relative_to(repo).parts
    }
    def out(*a):
        return subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True).stdout
    return files, out("rev-parse", "HEAD"), out("for-each-ref"), out("stash", "list")


def test_commands_leave_a_repository_untouched(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.txt").write_text("one\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", "first")
    (repo / "a.txt").write_text("two\n")
    (repo / "new.txt").write_text("untracked\n")
    (repo / ".gitnexus").mkdir()
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    (repo / ".gitnexus/meta.json").write_text('{"lastCommit": "%s"}\n' % sha)
    for skill in ("buildidea", "scout"):
        (repo / ".claude/skills" / skill).mkdir(parents=True, exist_ok=True)
    banner = repo / ".claude/skills/buildidea/banners"
    banner.mkdir(parents=True)
    (banner / "intro.txt").write_text("banner\n")
    before = _snapshot(repo)
    for skill, cmd in ALL_COMMANDS:
        sub = cmd.replace("${CLAUDE_SKILL_DIR}", str(repo / ".claude/skills" / skill))
        r = _run("/bin/bash", sub, repo)
        assert r.returncode == 0
    assert _snapshot(repo) == before
    # the values really come out
    got = _run("/bin/bash", LOAD_COMMANDS["review"][0], repo).stdout
    assert sha in got
    assert _run("/bin/bash", LOAD_COMMANDS["review"][2], repo).stdout.strip() == "4"  # a.txt, new.txt, .gitnexus/, .claude/


@pytest.mark.parametrize("skill", sorted(LOAD_COMMANDS))
def test_at_load_section_carries_the_fallback(skill):
    text = (ROOT / ".claude/skills" / skill / "SKILL.md").read_text()
    assert len(re.findall(r"^## At load$", text, re.M)) == 1
    assert "was not filled in at load" in _section(text, "## At load")


def test_the_fallback_steps_are_still_written():
    review = (ROOT / ".claude/skills/review/SKILL.md").read_text()
    assert re.search(r"```bash\n[^`]*git -C \"<main>\" rev-parse HEAD \| cut -c1-12", review)
    assert re.search(r"```bash\n[^`]*git status --porcelain", review)
    common = (ROOT / ".claude/skills/buildidea/references/common.md").read_text()
    assert "git rev-parse --abbrev-ref HEAD" in common
    assert "gate.sh snapshot" in common


def test_the_review_twin_is_byte_identical():
    assert (ROOT / ".agents/skills/review/SKILL.md").read_bytes() == (
        ROOT / ".claude/skills/review/SKILL.md"
    ).read_bytes()


def test_banner_files_fit_under_the_head_bound():
    banners = [
        ROOT / ".claude/skills/buildidea/banners/intro.txt",
    ]
    for skill, cmds in LOAD_COMMANDS.items():
        for cmd in cmds:
            if cmd.startswith("cat "):
                path = (ROOT / _prepared(cmd, skill).split()[1]).resolve()
                assert path in [b.resolve() for b in banners]
                assert len(path.read_text().splitlines()) <= 30


@pytest.mark.parametrize("skill", sorted(LOAD_COMMANDS))
def test_at_load_names_no_references_path(skill):
    text = (ROOT / ".claude/skills" / skill / "SKILL.md").read_text()
    assert "references/" not in _section(text, "## At load")
