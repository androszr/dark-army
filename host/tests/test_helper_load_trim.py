"""The helper-load trim lost no rule, and the GitNexus block is written once.

`host/tests/fixtures/helper_load_trim/baseline.json` records every paragraph
of four instruction files as they stood before the trim
(`ship_efficiency.baseline_paragraphs`) and a `homes` map: for each paragraph
that left its file, either the file now holding it word for word, or a named
file plus a folded `anchor` the new text carries and a `why`. The fixture is
deliberately not under `fixtures/ship_efficiency/`, which the efficiency tool
reads as run evidence.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "host" / "tests" / "fixtures" / "helper_load_trim" / "baseline.json"
REFS = ".claude/skills/buildidea/references/"
CODEX_ADAPTER = ".agents/skills/buildidea/SKILL.md"
CLAUDE_ADAPTER = ".claude/skills/buildidea/SKILL.md"

_spec = importlib.util.spec_from_file_location(
    "ship_efficiency", ROOT / "tools" / "ship_efficiency.py")
se = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(se)

DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))


def _text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _fold(text: str) -> str:
    return " ".join(text.split())


def _paragraph_cases():
    for path, entry in DATA["files"].items():
        for para in entry["paragraphs"]:
            yield path, para


def test_the_fixture_covers_the_four_edited_files():
    assert set(DATA["files"]) == {
        "AGENTS.md", REFS + "common.md", REFS + "implement.md", CODEX_ADAPTER}


@pytest.mark.parametrize("path", sorted(DATA["files"]))
def test_every_baseline_paragraph_has_a_home(path):
    now = se.paragraph_digests(_text(path))
    lost = []
    for para in DATA["files"][path]["paragraphs"]:
        digest = para["digest"]
        if digest in now:
            continue
        home = DATA["homes"].get(digest)
        if home is None:
            lost.append(f"{digest} {para['head']!r}: no home recorded")
            continue
        text = _text(home["home"])
        if "anchor" in home:
            if _fold(home["anchor"]) not in _fold(text):
                lost.append(f"{digest} {para['head']!r}: anchor missing from {home['home']}")
        elif digest not in se.paragraph_digests(text):
            lost.append(f"{digest} {para['head']!r}: not verbatim in {home['home']}")
    assert not lost, "\n".join(lost)


def test_no_home_is_stale():
    current = {path: se.paragraph_digests(_text(path)) for path in DATA["files"]}
    original = {para["digest"]: path for path, para in _paragraph_cases()}
    for digest, home in DATA["homes"].items():
        assert digest in original, f"{digest} was in none of the baseline files"
        assert digest not in current[original[digest]], \
            f"{digest} is still in {original[digest]}; it needs no home"
        assert (ROOT / home["home"]).is_file(), home["home"]
        assert se.inside_checkout(ROOT, home["home"]), home["home"]


def test_anchors_are_substantial():
    for digest, home in DATA["homes"].items():
        if "anchor" in home:
            assert len(_fold(home["anchor"])) >= 40, digest
            assert home.get("why", "").strip(), digest


# --- the GitNexus block is written once ------------------------------------------

def test_agents_md_gitnexus_region_is_the_keep_pointer():
    text = _text("AGENTS.md")
    assert text.count("<!-- gitnexus:start -->") == 1
    assert text.count("<!-- gitnexus:end -->") == 1
    start = text.index("<!-- gitnexus:start -->")
    end = text.index("<!-- gitnexus:end -->")
    assert start < end
    region = text[start:end + len("<!-- gitnexus:end -->")]
    assert "<!-- gitnexus:keep -->" in region
    for heading in ("## Always Do", "## Never Do", "## Resources", "## CLI"):
        assert heading not in region, heading
    for line in region.splitlines():
        assert not line.startswith(("Indexed as **", "indexed by GitNexus as **")), line
    assert "CLAUDE.md" in region
    assert len(region.encode("utf-8")) <= 600


def test_claude_md_keeps_the_full_block():
    text = _text("CLAUDE.md")
    assert text.count("<!-- gitnexus:start -->") == 1
    assert text.count("<!-- gitnexus:end -->") == 1
    for heading in ("## Always Do", "## Never Do", "## Resources", "## CLI"):
        assert re.search(rf"^{re.escape(heading)}$", text, re.M), heading


# --- Codex's execution notes live in Codex's adapter ------------------------------

def test_codex_execution_lives_in_the_codex_adapter():
    common = _text(REFS + "common.md")
    adapter = _text(CODEX_ADAPTER)
    assert "## Codex execution" not in common
    assert len(re.findall(r"^## Codex execution$", adapter, re.M)) == 1
    for token in ('fork_turns="none"', "followup_task", "agent_type"):
        assert token in adapter, token
    flat = _fold(common)
    for sentence in ("An async question is pending until answered; continue independent work meanwhile.",
                     "Never turn a workflow default into a new approval request when the person already authorized the action.",
                     "A missing capability is reported once."):
        assert sentence in flat, sentence
    assert "GitNexus impact requirement in `CLAUDE.md`" in flat


# --- the on-demand parts sit beside their triggers ---------------------------------

def _section(text: str, heading_re: str) -> str:
    match = re.search(rf"^(#+) {heading_re}.*\n", text, re.M)
    assert match, heading_re
    level = len(match[1])
    rest = text[match.end():]
    nxt = re.search(rf"^#{{1,{level}}} ", rest, re.M)
    return rest[:nxt.start()] if nxt else rest


def test_each_on_demand_file_is_named_beside_its_trigger():
    implement = _text(REFS + "implement.md")
    expected = {
        "implement-questions.md": ("Phase 6\\.5", "Phase 6\\.7: the one checker"),
        "implement-check-file.md": ("Phase 7b",),
        "implement-release.md": ("Phase 8",),
        "implement-batch.md": ("Batch",),
        "implement-speed-up.md": ("Phase 6: implement",),
    }
    for name, headings in expected.items():
        assert (ROOT / REFS / name).is_file(), name
        for heading in headings:
            assert f"references/{name}" in _section(implement, heading), (name, heading)
        assert se.on_demand_references(REFS + "implement.md", implement).count(REFS + name) == 1
        body = _text(REFS + name)
        assert body.startswith("# ship — implement mode, on demand: "), name
    for adapter in (CLAUDE_ADAPTER, CODEX_ADAPTER, REFS + "common.md", REFS + "plan.md"):
        assert "references/implement-" not in _text(adapter), adapter
