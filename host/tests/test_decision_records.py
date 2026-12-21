"""The decision records under ``docs/decisions/`` keep their shape.

A record without a "Revisit if" is a "no" nobody can ever reopen, and a
record missing from the index is one nobody finds. The checker is a pure
function over text, so the doctored case never touches disk.
"""

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
FOLDER = REPO_ROOT / "docs" / "decisions"

NAME_RE = re.compile(r"^(\d{4})-[a-z0-9]+(-[a-z0-9]+)*\.md$")
STATUS_RE = re.compile(
    r"^- \*\*Status:\*\* (standing|superseded by \d{4}|revisited \d{4}-\d{2}-\d{2})$",
    re.M,
)
DECIDED_RE = re.compile(r"^- \*\*Decided:\*\* \d{4}-\d{2}-\d{2}$", re.M)
SOURCE_RE = re.compile(r"^- \*\*Source:\*\* \S", re.M)
SECTIONS = ("Decision", "Why", "Alternatives rejected", "Revisit if")


def record_problems(name: str, text: str) -> list[str]:
    """Everything wrong with one record's file name and text."""
    problems = []
    match = NAME_RE.match(name)
    if not match:
        return [f"{name}: file name is not NNNN-slug.md"]
    first = text.splitlines()[0] if text else ""
    if not re.match(rf"^# {match.group(1)}\. \S", first):
        problems.append(f"{name}: first line is not '# {match.group(1)}. <title>'")
    if not STATUS_RE.search(text):
        problems.append(f"{name}: no valid Status line")
    if not DECIDED_RE.search(text):
        problems.append(f"{name}: no valid Decided line")
    if not SOURCE_RE.search(text):
        problems.append(f"{name}: no Source line")
    heads = [(m.start(), m.group(1)) for m in re.finditer(r"^## (.+?)\s*$", text, re.M)]
    seen = [h for _, h in heads if h in SECTIONS]
    for section in SECTIONS:
        if seen.count(section) != 1:
            problems.append(f"{name}: '## {section}' appears {seen.count(section)} times")
    if [h for h in seen if h in SECTIONS] != [s for s in SECTIONS if s in seen]:
        problems.append(f"{name}: sections out of order")
    for i, (start, head) in enumerate(heads):
        if head not in SECTIONS:
            continue
        end = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        body = text[start:end].split("\n", 1)[1] if "\n" in text[start:end] else ""
        if not body.strip():
            problems.append(f"{name}: '## {head}' is empty")
    return problems


def records() -> list[Path]:
    return sorted(p for p in FOLDER.glob("*.md") if p.name != "README.md")


def test_the_folder_holds_the_seeded_records():
    assert len(records()) >= 8


def test_every_record_is_named_numbered_and_unique():
    numbers = []
    for path in records():
        match = NAME_RE.match(path.name)
        assert match, f"{path.name} is not NNNN-slug.md"
        numbers.append(int(match.group(1)))
    assert numbers == list(range(1, len(numbers) + 1)), "numbers are not contiguous from 0001"


@pytest.mark.parametrize("path", records(), ids=lambda p: p.name)
def test_every_record_has_every_part(path):
    assert record_problems(path.name, path.read_text(encoding="utf-8")) == []


def test_every_record_has_a_revisit_if():
    for path in records():
        text = path.read_text(encoding="utf-8")
        assert len(re.findall(r"^## Revisit if$", text, re.M)) == 1, path.name


def test_the_index_links_every_record_once_and_no_missing_file():
    readme = (FOLDER / "README.md").read_text(encoding="utf-8")
    linked = re.findall(r"\]\((\d{4}-[^)\s]+\.md)\)", readme)
    assert sorted(linked) == sorted(p.name for p in records())
    assert len(linked) == len(set(linked))
    for name in linked:
        assert (FOLDER / name).is_file(), f"README links missing {name}"


@pytest.mark.parametrize("root", ["CLAUDE.md", "AGENTS.md"])
def test_the_root_documents_point_at_the_folder(root):
    assert "docs/decisions/" in (REPO_ROOT / root).read_text(encoding="utf-8")


def test_a_record_missing_its_revisit_if_is_reported():
    path = records()[0]
    text = path.read_text(encoding="utf-8")
    doctored = text.split("## Revisit if")[0]
    problems = record_problems(path.name, doctored)
    assert any("Revisit if" in p for p in problems)


def test_a_record_with_an_empty_section_or_bad_status_is_reported():
    path = records()[0]
    text = path.read_text(encoding="utf-8")
    assert record_problems(path.name, text.replace("standing", "maybe", 1))
    assert record_problems("0001-x.md", re.sub(r"## Why\n\n.*?\n\n", "## Why\n\n", text, flags=re.S))


def test_a_bad_file_name_is_reported():
    assert record_problems("one-macos.md", "# x\n")


def test_the_word_the_docs_scan_forbids_is_absent():
    for path in FOLDER.glob("*.md"):
        low = path.read_text(encoding="utf-8").lower()
        assert "changelog" not in low
