"""The `/review` skill: one canonical text, two byte copies, a fixed contract.

`.claude/skills/review/SKILL.md` is the master. `.agents/skills/review/SKILL.md`
(Codex and Grok) is a byte-identical twin and **fails** here when it drifts.
`~/.claude/skills/review/SKILL.md` is the personal mirror two other repos read;
it is **reported**, never enforced, because a machine without it is not out of
step. `tools/sync_review_skill.py` repairs both.

The content contract — the target question in three forms, the four grades,
the SHIP/STOP verdict, the card rules and the CLI form of every GitNexus call —
is pinned as text: the dialogs themselves are drawn by three assistant runtimes
this suite cannot reach. The description every session's skill listing carries
stays under 512 characters with its triggers, in the canonical and in the pack
template alike.
"""

from __future__ import annotations

import json
import os
import re
import sys
import warnings
from pathlib import Path

import pytest

from dark_army_daemon import session_stats

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import sync_review_skill  # noqa: E402  (tools/ is not a package)

CANONICAL = ROOT / ".claude/skills/review/SKILL.md"
TWIN = ROOT / ".agents/skills/review/SKILL.md"
MANIFEST = ROOT / ".agents/skills/review/agents/openai.yaml"
BUG_AUDITOR = ROOT / ".claude/agents/bc-bug-auditor.md"

GRADE_LINES = [
    "**BLOCK** — must be fixed before this ships.",
    "**FIX** — should be fixed; shipping without it is still defensible.",
    "**WARN** — worth knowing; a risk accepted knowingly.",
    "**NOTE** — informational.",
]

_ACTIONS_LINE = re.compile(r"<!--\s*bob-actions:\s*(.*?)\s*-->")


def _text() -> str:
    assert CANONICAL.is_file(), f"missing canonical skill: {CANONICAL}"
    return CANONICAL.read_text(encoding="utf-8")


# tools/skill_lint.py's LISTING_BUDGET_CHARS (plans/2026-12-13-skill-linter.md).
# Pinned here too because the linter reads .claude/skills only, never the
# pack template every enrolled project receives.
LISTING_BUDGET_CHARS = 512
TRIGGERS = ("/review", '"review my changes"', '"is this safe to commit/merge"',
            '"what could this break"', "/code-review",
            "BLOCK / FIX / WARN / NOTE", "VERDICT: SHIP", "Backlog")


def _frontmatter_description(path: Path) -> str:
    lines = path.read_text(encoding="utf-8").split("\n")
    assert lines[0] == "---"
    end = lines.index("---", 1)
    found = [ln for ln in lines[1:end] if ln.startswith("description: ")]
    assert len(found) == 1, f"{path}: one description line expected"
    value = found[0][len("description: "):]
    assert value.startswith('"') and value.endswith('"'), (
        "keep the description one double-quoted line: "
        "pack_render._frontmatter reads no block scalar")
    return json.loads(value)


def test_twin_is_byte_identical():
    assert TWIN.is_file(), (
        f"{TWIN} is missing; run python3 tools/sync_review_skill.py")
    assert TWIN.read_bytes() == CANONICAL.read_bytes(), (
        ".agents/skills/review/SKILL.md has drifted from the canonical "
        ".claude/skills/review/SKILL.md; run python3 tools/sync_review_skill.py")


def test_twin_manifest_names_the_skill():
    assert MANIFEST.is_file()
    text = MANIFEST.read_text(encoding="utf-8")
    for key in ("display_name:", "short_description:", "default_prompt:"):
        assert key in text
    assert text.count("$review") == 1


def test_personal_mirror_is_reported_not_enforced():
    # The real home, read-only, on purpose: `paths._home()` is redirected under
    # pytest and would never see the developer's mirror.
    personal = Path.home() / ".claude/skills/review/SKILL.md"
    if not personal.is_file():
        return
    if personal.read_bytes() != CANONICAL.read_bytes():
        warnings.warn(
            "personal /review mirror is behind; run tools/sync_review_skill.py",
            UserWarning,
        )


def test_personal_mirror_drift_warns_and_passes(tmp_path, monkeypatch):
    home = tmp_path / "home"
    mirror = home / ".claude/skills/review/SKILL.md"
    mirror.parent.mkdir(parents=True)
    mirror.write_text("older text\n", encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    with pytest.warns(UserWarning, match="tools/sync_review_skill.py"):
        test_personal_mirror_is_reported_not_enforced()


def test_frontmatter_and_kept_sections():
    text = _text()
    assert text.startswith("---\nname: review\n")
    for needle in (
        "## Step 0",
        "## Step 1: choose the target",
        "## Step 8",
        ".claude/review.md",
        "--repair-fts",
        "Backlog only",
        "At most 8 cards",
        "Never file a card unasked",
        "Nothing below `likely`",
        "list_repos",
    ):
        assert needle in text, needle
    assert "`summary` is not the title again" in text


def test_grade_set_is_fixed():
    text = _text()
    positions = []
    for line in GRADE_LINES:
        assert text.count(line) == 1, line
        positions.append(text.index(line))
    assert positions == sorted(positions), "grades are not in BLOCK/FIX/WARN/NOTE order"
    # Each definition is its own bullet, and nothing but the bullet marker
    # precedes it on the line.
    for line in GRADE_LINES:
        assert f"\n- {line}\n" in text, line


def test_verdict_rule():
    text = _text()
    assert "VERDICT: SHIP" in text
    assert "VERDICT: STOP" in text
    assert "Any BLOCK → `STOP` regardless of count" in text
    assert text.count("cannot be outvoted by a low total") == 1
    # The auditor wraps the sentence across a line break; compare the words.
    ancestor = " ".join(BUG_AUDITOR.read_text(encoding="utf-8").split())
    assert ancestor.count("cannot be outvoted by a low total") == 1


def test_three_question_forms():
    text = _text()
    for needle in (
        "AskUserQuestion",
        "ask_user_question",
        "numbered list",
        "<!-- bob-tldr:",
        "<!-- bob-actions:",
        "ends the turn",
    ):
        assert needle in text, needle
    offers = _ACTIONS_LINE.findall(text)
    assert offers, "no bob-actions line to check"
    for raw in offers:
        labels = session_stats._parse_actions(raw)
        assert labels, f"bob-actions line does not parse: {raw!r}"
        assert len(labels) <= session_stats.MAX_ACTIONS
        for label in labels:
            assert len(label) <= session_stats.MAX_ACTION_CHARS, label
        # The parser refuses the whole row on one over-long label; make sure
        # nothing was silently dropped from what the skill offered.
        assert len(labels) == len([p for p in raw.split("|") if p.strip()])


TEMPLATE = ROOT / "host/dark_army_menubar/agent_pack/template/.claude/skills/review/SKILL.md"
_BOTH = [pytest.param(CANONICAL, id="canonical"), pytest.param(TEMPLATE, id="template")]
_RUN = 'node "<main>/.gitnexus/run.cjs" '


@pytest.mark.parametrize("path", _BOTH)
def test_gitnexus_calls_have_a_cli_form(path):
    text = path.read_text(encoding="utf-8")
    for verb in ("detect-changes", "impact", "context"):
        assert f"{_RUN}{verb}" in text
    assert text.count('--repo "<main>"') >= 3
    assert "--repo ." not in text
    lists = re.findall(r"`node \"<main>/\.gitnexus/run\.cjs\" list[^`]*`", text)
    assert lists, "no CLI form of list"
    assert all("--repo" not in span for span in lists)
    assert "gitnexus-pr-review" not in text
    assert "gitnexus-impact-analysis" in text


@pytest.mark.parametrize("path", _BOTH)
def test_card_folder_route_is_written_in_both_texts(path):
    flat = " ".join(path.read_text(encoding="utf-8").split())
    for needle in (
        "--path-format=absolute --git-common-dir",
        "card folder",
        "never run `analyze` there",
        "UNKNOWN",
        "In a card folder skip this step",
        "the CLI form: it diffs this folder",
    ):
        assert needle in flat, needle
    assert "!`git rev-parse --path-format" not in flat  # never injected at load


def _git(cwd, *argv):
    import subprocess

    return subprocess.run(
        ["git", "-C", str(cwd), *argv], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.mark.slow
@pytest.mark.parametrize("path", _BOTH)
def test_the_cli_lines_reach_the_main_checkout_from_a_card_folder(path, tmp_path):
    import shlex
    import subprocess

    text = path.read_text(encoding="utf-8")
    main = tmp_path / "proj"
    main.mkdir()
    _git(main, "init", "-q")
    _git(main, "config", "user.email", "t@example.com")
    _git(main, "config", "user.name", "t")
    (main / "a.txt").write_text("a")
    _git(main, "add", "a.txt")
    _git(main, "commit", "-q", "-m", "one")
    main_sha = _git(main, "rev-parse", "HEAD")
    (main / ".gitnexus").mkdir()
    meta = main / ".gitnexus/meta.json"
    meta.write_text(json.dumps({"lastCommit": main_sha}))
    (main / ".gitnexus/run.cjs").write_text("")
    (main / ".git/info/exclude").write_text(".gitnexus/\n.worktrees/\n")
    card = main / ".worktrees/card-1"
    _git(main, "worktree", "add", "-q", "-b", "card/x", str(card))
    (card / "b.txt").write_text("b")
    _git(card, "add", "b.txt")
    _git(card, "commit", "-q", "-m", "two")
    assert _git(card, "rev-parse", "HEAD") != main_sha
    meta_bytes = meta.read_bytes()

    step0 = text[text.index("## Step 0"):]
    block = re.search(r"```bash\n(.*?)```", step0, re.S).group(1)
    check_lines = [ln for ln in block.splitlines() if "<main>" in ln]
    assert len(check_lines) == 2
    spans = re.findall(r"`(node \"<main>/\.gitnexus/run\.cjs\" [^`]*)`", text)
    assert len(spans) >= 4

    fake = tmp_path / "bin"
    fake.mkdir()
    argv_file = tmp_path / "argv.txt"
    (fake / "node").write_text(
        '#!/bin/bash\nprintf "%s\\n" "$@" > "$ARGV_FILE"\n'
    )
    (fake / "node").chmod(0o755)
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "ARGV_FILE": str(argv_file)}

    for here in (card, main):
        common = _git(here, "rev-parse", "--path-format=absolute", "--git-common-dir")
        resolved = str(Path(common).parent)
        assert resolved == str(main.resolve())
        for line in check_lines:
            out = subprocess.run(
                ["/bin/bash", "-c", line.replace("<main>", resolved)],
                cwd=here, env=env, check=True, capture_output=True, text=True,
            ).stdout.strip()
            assert out == main_sha[:12]
        for span in spans:
            cmd = (span.replace("<main>", resolved).replace("<symbol>", "Foo")
                   .replace("<base>", "HEAD"))
            subprocess.run(["/bin/bash", "-c", cmd], cwd=here, env=env, check=True)
            argv = argv_file.read_text().splitlines()
            assert argv[0] == f"{resolved}/.gitnexus/run.cjs", shlex.quote(cmd)
            if " list" in span.split("run.cjs", 1)[1][:6]:
                assert "--repo" not in argv
            else:
                assert argv[argv.index("--repo") + 1] == resolved
        assert _git(card, "status", "--porcelain", "--untracked-files=all") == ""
        assert meta.read_bytes() == meta_bytes


def test_card_call_is_the_bare_tool_name():
    text = _text()
    assert "mcp__dark-army__dark_army_add_card" not in text
    assert "mcp__bob__bob_add_card" not in text
    assert text.count("dark_army_add_card") >= 2
    assert "dark-army-board" in text


def test_sync_is_idempotent_and_atomic(tmp_path):
    canonical = tmp_path / "canonical/SKILL.md"
    canonical.parent.mkdir()
    canonical.write_text("---\nname: review\n---\nbody\n", encoding="utf-8")
    twin = tmp_path / "twin/SKILL.md"
    personal = tmp_path / "home/.claude/skills/review/SKILL.md"

    first = sync_review_skill.sync(canonical, [twin, personal], write=True)
    assert first == {twin: "updated", personal: "updated"}
    assert twin.read_bytes() == canonical.read_bytes()
    assert personal.read_bytes() == canonical.read_bytes()
    assert os.stat(twin).st_mode & 0o777 == 0o644
    stamps = (twin.stat().st_mtime_ns, personal.stat().st_mtime_ns)

    second = sync_review_skill.sync(canonical, [twin, personal], write=True)
    assert second == {twin: "in step", personal: "in step"}
    assert (twin.stat().st_mtime_ns, personal.stat().st_mtime_ns) == stamps

    twin.write_text("hand edit\n", encoding="utf-8")
    os.chmod(twin, 0o600)
    dry = sync_review_skill.sync(canonical, [twin, personal], write=False)
    assert dry == {twin: "updated", personal: "in step"}
    assert twin.read_text(encoding="utf-8") == "hand edit\n"

    repaired = sync_review_skill.sync(canonical, [twin, personal], write=True)
    assert repaired == {twin: "updated", personal: "in step"}
    assert twin.read_bytes() == canonical.read_bytes()
    assert os.stat(twin).st_mode & 0o777 == 0o600, "mode is preserved on rewrite"
    assert not [p for p in twin.parent.iterdir() if p.name != "SKILL.md"], (
        "a temporary file was left beside the target")

    personal.unlink()
    missing = sync_review_skill.sync(canonical, [twin, personal], write=False)
    assert missing == {twin: "in step", personal: "missing"}


def test_sync_copies_a_crlf_canonical_byte_for_byte(tmp_path):
    # A text round-trip folds CRLF to LF, leaving a twin that sync calls
    # "in step" while the byte comparison above fails forever.
    canonical = tmp_path / "canonical.md"
    canonical.write_bytes(b"---\r\nname: review\r\n---\r\nbody\r\n")
    twin = tmp_path / "twin.md"

    assert sync_review_skill.sync(canonical, [twin], write=True) == {twin: "updated"}
    assert twin.read_bytes() == canonical.read_bytes()
    assert b"\r\n" in twin.read_bytes()
    assert sync_review_skill.sync(canonical, [twin], write=False) == {twin: "in step"}


def test_check_exit_codes(tmp_path, monkeypatch, capsys):
    canonical = tmp_path / "canonical.md"
    canonical.write_text("the text\n", encoding="utf-8")
    twin = tmp_path / "twin.md"
    personal = tmp_path / "personal.md"
    monkeypatch.setattr(sync_review_skill, "CANONICAL", canonical)
    monkeypatch.setattr(sync_review_skill, "TWIN", twin)
    monkeypatch.setattr(sync_review_skill, "PERSONAL", personal)

    # Twin missing → out of step.
    assert sync_review_skill.main(["--check"]) == 1
    assert twin.exists() is False, "--check must not write"

    twin.write_text("the text\n", encoding="utf-8")
    # Twin in step, personal missing → 0, and the mirror is mentioned.
    assert sync_review_skill.main(["--check"]) == 0
    assert "personal mirror" in capsys.readouterr().out

    personal.write_text("older\n", encoding="utf-8")
    assert sync_review_skill.main(["--check"]) == 0
    assert personal.read_text(encoding="utf-8") == "older\n"

    twin.write_text("drifted\n", encoding="utf-8")
    assert sync_review_skill.main(["--check"]) == 1
    assert sync_review_skill.main(["--check", "--no-personal"]) == 1

    canonical.unlink()
    assert sync_review_skill.main(["--check"]) == 2


# --- the Review section's handoff (docs/review-runs.md) -------------------------

@pytest.mark.parametrize("path", [CANONICAL, TEMPLATE], ids=["canonical", "template"])
def test_description_fits_the_listing_budget(path):
    size = len("review") + len(_frontmatter_description(path))
    assert size <= LISTING_BUDGET_CHARS, (
        f"{path}: name + description is {size} characters, "
        f"over the {LISTING_BUDGET_CHARS} listing budget")


@pytest.mark.parametrize("path", [CANONICAL, TEMPLATE], ids=["canonical", "template"])
def test_description_keeps_its_triggers(path):
    desc = _frontmatter_description(path)
    for needle in TRIGGERS:
        assert needle in desc, f"{path}: description lost {needle!r}"


def test_canonical_and_template_share_the_description():
    assert _frontmatter_description(CANONICAL) == _frontmatter_description(TEMPLATE)


@pytest.mark.parametrize("path", [CANONICAL, TEMPLATE], ids=["canonical", "template"])
def test_both_texts_carry_the_dark_army_handoff(path):
    text = path.read_text(encoding="utf-8")
    assert text.count("## When Dark Army runs it") == 1
    assert text.index("## When Dark Army runs it") < text.index("## Ending the turn")
    for needle in ("/review remote", "findings.md", "picks.json", "steps.md",
                   "STEP ", "DONE", "@{u}", "pty broker"):
        assert needle in text, needle
    flat = " ".join(text.split())
    assert "authorised steps are the only ones" in flat
    assert "a step the block does not list is a step the person did not ask for" in flat


@pytest.mark.parametrize("path", [CANONICAL, TEMPLATE], ids=["canonical", "template"])
def test_both_texts_grade_a_broken_taste_rule_fix_never_block(path):
    text = path.read_text(encoding="utf-8")
    assert text.count("### A screen change and the taste canvas") == 1
    section = text.split("### A screen change and the taste canvas", 1)[1]
    section = section.split("\n## ", 1)[0]
    flat = " ".join(section.split())
    for needle in ("taste/*/index.html", "`Rules:`", "`Avoid:`", "graded **FIX**",
                   "never BLOCK", "never turns the verdict to STOP"):
        assert needle in flat, needle


def test_the_template_keeps_the_grade_list_once_too():
    text = TEMPLATE.read_text(encoding="utf-8")
    for line in GRADE_LINES:
        assert text.count(line) == 1, line
