"""`docs/2026-09-06-supported-versions.md` must keep agreeing with the tree.

The document is the supported-versions contract: which components are matched
by construction, which two may lag by one release, and where the floors sit
today. Every number it states is re-derivable from a symbol, so this module
reads the document as its *input* and asks the tree the same question:

- the phone declares exactly one version and the document names it;
- every repository path the document cites still opens;
- both inventory tables have the shape the policy needs (a removable row
  cannot be filed without a follow-on card);
- the protected markers are live symbols in daemon source.

Shape follows ``test_docs_current.py`` (same ``REPO_ROOT`` derivation, same
raw-text ``PATH_RE``) without importing from it: a test that imports another
test module makes both undeletable. The only product module imported is
``dark_army_menubar.build_check`` (stdlib only, never imported by the
runtime).
"""

import os
import re
from pathlib import Path

import pytest

from dark_army_menubar import build_check

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCUMENT = REPO_ROOT / "docs" / "2026-09-06-supported-versions.md"
DAEMON_SOURCE_DIR = REPO_ROOT / "host" / "dark_army_daemon"

# Scan the *raw* text rather than backtick pairs — see test_docs_current.py's
# note on fenced code re-pairing the backticks (measured: 2 of 11 found). A
# `path.py:123` citation still matches up to the extension.
PATH_RE = re.compile(
    r"(?<![\w/~.-])"
    r"((?:host|panel|tools|ios|relay|vscode-extension|assets|plans)/"
    r"[\w./-]*\.(?:py|swift|sh|json|md|toml))"
)

#: The capability markers the document's protected table names as the phone
#: half of the policy. Each must be in the document *and* in daemon source.
PROTECTED_MARKERS = (
    "outcomes_supported",
    "queue_writable",
    "preferences_writable",
    "home_sealed",
    "dispatch_enabled",
    "prepare_enabled",
    "knowledge_supported",
)

REMOVABLE_HEADING = "## What the policy makes removable"
FLOORS_HEADING = "## Floors today"


def _document() -> str:
    assert DOCUMENT.is_file(), f"{DOCUMENT} is missing"
    return DOCUMENT.read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    """The body under ``heading`` up to the next ``## `` line."""
    start = text.find(f"\n{heading}\n")
    assert start >= 0, f"document has no {heading!r} section"
    body = text[start + len(heading) + 2:]
    nxt = re.search(r"^## ", body, re.MULTILINE)
    return body[: nxt.start()] if nxt else body


def _table_rows(section: str) -> list:
    """Every `| a | b |` data row as a list of stripped cells, skipping the
    header and the `|---|` separator."""
    rows = []
    for line in section.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if all(re.fullmatch(r":?-+:?", c) for c in cells):
            continue
        rows.append(cells)
    return rows[1:]  # drop the header


def _floor_cell(document_text: str, component: str) -> str:
    for cells in _table_rows(_section(document_text, FLOORS_HEADING)):
        if cells and cells[0] == component:
            assert len(cells) >= 3, f"floor row for {component!r} is short"
            return cells[1]
    raise AssertionError(f"no floor row for {component!r}")


# --- the cases --------------------------------------------------------------


def test_the_phone_declares_exactly_one_version_and_the_document_names_it():
    versions = build_check.ios_marketing_versions(REPO_ROOT)
    assert len(versions) == 1, f"the phone declares {versions}; release_gate refuses this too"
    assert f"`{versions[0]}`" in _floor_cell(_document(), "Phone")


def test_the_document_cites_only_paths_that_exist():
    cited = PATH_RE.findall(_document())
    assert len(cited) >= 10, f"only {len(cited)} citations found; the regex is not matching"
    # `plans/` is git-ignored, so a fresh clone (CI) checks every other path —
    # even when a branch force-adds one plan and so creates the folder.
    plans_kept = (REPO_ROOT / "plans").is_dir() and not os.environ.get("CI")
    missing = sorted({c for c in cited if not (REPO_ROOT / c).exists()
                      and (plans_kept or not c.startswith("plans/"))})
    assert not missing, f"cited paths that do not exist: {missing}"


def test_the_protected_rows_name_live_symbols():
    text = _document()
    sources = "\n".join(p.read_text(encoding="utf-8")
                        for p in sorted(DAEMON_SOURCE_DIR.glob("*.py")))
    problems = []
    for marker in PROTECTED_MARKERS:
        if marker not in text:
            problems.append(f"{marker} is not in the document")
        if f'"{marker}"' not in sources:
            problems.append(f"{marker} is not a key written in host/dark_army_daemon/")
    assert not problems, "\n".join(problems)


def test_the_removable_table_is_fully_filled_in():
    """A row cannot be filed without a follow-on card."""
    rows = _table_rows(_section(_document(), REMOVABLE_HEADING))
    assert len(rows) >= 4, f"only {len(rows)} removable rows parsed"
    for cells in rows:
        assert len(cells) == 4, f"removable row has {len(cells)} cells: {cells[0]!r}"
        assert all(cells), f"removable row has an empty cell: {cells[0]!r}"


@pytest.mark.slow
def test_the_matched_pair_has_one_source_of_truth():
    versions = build_check.release_versions(REPO_ROOT)
    for key in ("app", "panel_embedded", "phone"):
        assert key in versions, f"release_versions() lacks {key!r}"
    assert "release_versions" in _document()
