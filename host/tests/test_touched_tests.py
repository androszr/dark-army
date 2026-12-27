"""`tools/touched_tests.py`: the change goes in, the test files to run come out.
When the helper is unsure it picks what it can name beside the whole guard set and
says so on an `unsure:` line; `full` is for a picker that failed.

Every case runs on a throwaway repository laid out like this one.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests import guard_tier

REPO = Path(__file__).resolve().parents[2]
PICKER = REPO / "tools/touched_tests.py"
CANON_FULL = ".venv/bin/pytest -q -n 8 -p no:cacheprovider"
SMALL = [".venv/bin/pytest", "-q", "-n", "4", "-p", "no:cacheprovider"]

STUB_GUARD = '''\
REPO_WIDE = frozenset({"test_wide.py"})
SAFETY = frozenset({"test_door.py", "test_part.py::test_keep"})
NOT_SAFETY = {}


def guard_entries():
    return sorted("tests/" + n for n in REPO_WIDE | SAFETY)
'''
TOOLING = '''\
def asleep(changed):
    return [] if "tools/thing.py" in changed or not changed else ["test_helped_panel.py"]
'''
GUARD = ["tests/test_door.py", "tests/test_part.py::test_keep", "tests/test_wide.py"]
PANEL_WALKERS = {"tests/test_globs_panel.py", "tests/test_composes_panel.py",
                 }


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=cwd, check=True, capture_output=True, text=True).stdout


def _write(repo: Path, rel: str, text: str = "x = 1\n") -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _tree() -> dict[str, str]:
    files = {
        "host/tests/__init__.py": "",
        "host/tests/conftest.py": "",
        "host/tests/helpers.py": "x = 1\n",
        "host/tests/fixtures/data.json": "{}\n",
        "host/tests/guard_tier.py": STUB_GUARD,
        "host/tests/tooling_tier.py": TOOLING,
        "host/tests/slow_tier.py":
            'SLOW_MODULES = frozenset({\n    "test_slow_one.py",\n})\nLIMIT = 1\n',
        "host/pytest.ini": "[pytest]\n",
        "host/requirements-dev.txt": "pytest\n",
        "host/dark_army_daemon/__init__.py": "",
        "host/dark_army_daemon/small.py": "x = 1\n",
        "host/dark_army_daemon/broad.py": "x = 1\n",
        "host/dark_army_daemon/mixin.py": "x = 1\n",
        "host/dark_army_daemon/daemon.py": "from . import mixin\n",
        "host/dark_army_daemon/lonely.py": "x = 1\n",
        "host/dark_army_menubar/hooks.py": "x = 1\n",
        "panel/Sources/BoardView.swift": "// view\n",
        "docs/note.md": "# note\n",
        "README.md": "# readme\n",
        "tools/thing.py": "x = 1\n",
        "tools/unnamed.py": "x = 1\n",
        ".claude/skills/buildidea/gate.sh": "#!/bin/sh\n",
        "tools/touched_tests.py": "x = 1\n",
        "ruff.toml": "",
        "other/blob.bin": "1\n",
    }
    for name in ("wide", "part", "slow_one", "slow_two"):
        files[f"host/tests/test_{name}.py"] = "def test_keep():\n    pass\n"
    # The door's test goes through a helper to a module that imports `inner`.
    files["host/tests/test_door.py"] = "from tests.door_helper import door\n"
    files["host/tests/door_helper.py"] = "from dark_army_daemon import door\n"
    files["host/dark_army_daemon/door.py"] = "from . import inner\n"
    files["host/dark_army_daemon/inner.py"] = "x = 1\n"
    files["host/tests/test_inner.py"] = "from dark_army_daemon import inner\n"
    files["host/tests/test_small.py"] = "from dark_army_daemon import small\n"
    files["host/tests/test_small_more.py"] = "def test_x():\n    pass\n"
    files["host/tests/test_uses_small.py"] = "import dark_army_daemon.small\n"
    files["host/tests/test_names_small.py"] = 'PATH = "dark_army_daemon/small.py"\n'
    files["host/tests/test_hooks_text.py"] = "from dark_army_menubar.hooks import X\n"
    files["host/tests/test_view.py"] = 'NAME = "BoardView.swift"\n'
    files["host/tests/test_note.py"] = 'NAME = "note.md"\n'
    files["host/tests/test_thing_tool.py"] = 'NAME = "thing.py"\n'
    files["host/tests/test_blob.py"] = 'NAME = "blob.bin"\n'
    files["host/tests/test_broad.py"] = "def test_x():\n    pass\n"
    files["host/tests/test_daemon_route.py"] = "from dark_army_daemon import daemon\n"
    # Twenty-six files import `broad` and `mixin`: too many to run by name.
    for n in range(26):
        files[f"host/tests/test_user{n:02}.py"] = (
            "from dark_army_daemon import (\n    broad,\n    mixin as m,\n)\n")
    # Tests that reach a file in an app's tree without naming it.
    files["host/tests/walk_helper.py"] = (
        'def views(root):\n    return (root / "panel").rglob("*.swift")\n')
    files["host/tests/test_globs_panel.py"] = 'SEEN = (ROOT / "panel").rglob("*.swift")\n'
    files["host/tests/test_composes_panel.py"] = (
        'def source(name):\n    return f"panel/Sources/{name}.swift"\n')
    files["host/tests/test_helped_panel.py"] = "from tests.walk_helper import views\n"
    files["host/tests/test_globs_ios.py"] = 'SEEN = sorted((ROOT / "ios").iterdir())\n'
    # Neither of these can reach one: a tree walk over syntax is no file walk,
    # and a glob of another folder never mentions an app.
    files["host/tests/test_parses_panel.py"] = 'import ast\nast.walk(ast.parse("panel"))\n'
    files["host/tests/test_globs_docs.py"] = 'SEEN = (ROOT / "docs").glob("*.md")\n'
    # Filler, so a pick is under half of all test files.
    for n in range(80):
        files[f"host/tests/test_filler{n:02}.py"] = "def test_x():\n    pass\n"
    return files


@pytest.fixture(scope="module")
def _template(tmp_path_factory) -> Path:
    repo = tmp_path_factory.mktemp("touched-template") / "repo"
    repo.mkdir()
    for rel, text in _tree().items():
        _write(repo, rel, text)
    _git(repo, "init", "-q", ".")
    _git(repo, "config", "core.trustctime", "false")
    _git(repo, "config", "core.checkStat", "minimal")
    # No detached `git maintenance run` racing the copy (`test_merge_card`).
    _git(repo, "config", "maintenance.auto", "false")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    return repo


@pytest.fixture
def tree(tmp_path: Path, _template: Path):
    repo = tmp_path / "repo"
    shutil.copytree(_template, repo, symlinks=True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    return repo, scratch


def _pick(repo: Path, scratch: Path, *args: str) -> list[str]:
    done = subprocess.run(
        [sys.executable, str(PICKER), "--root", str(repo), "--scratch", str(scratch), *args],
        capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr + done.stdout
    return done.stdout.splitlines()


def _argv(lines: list[str]) -> list[str]:
    (line,) = [l for l in lines if l.startswith("argv: ")]
    return line[len("argv: "):].split()


def _small(lines: list[str]) -> list[str]:
    """The entries of a non-full answer."""
    assert lines[0].startswith("TOUCHED: ") and lines[0].endswith(" files + guard"), lines
    argv = _argv(lines)
    assert argv[:len(SMALL)] == SMALL
    entries = argv[len(SMALL):]
    assert entries == sorted(set(entries))
    return entries


def _picker():
    spec = importlib.util.spec_from_file_location("touched_tests", PICKER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _picked(lines: list[str]) -> set[str]:
    return set(_small(lines)) - set(GUARD)


def _full(lines: list[str]) -> str:
    assert lines[0].startswith("TOUCHED: full — "), lines
    assert " ".join(_argv(lines)) == CANON_FULL
    return lines[0]


def _unsure(lines: list[str]) -> str:
    """The `unsure:` lines of a small answer; the whole-tree checks are in it."""
    assert "tests/test_wide.py" in _small(lines), lines
    found = [l for l in lines if l.startswith("unsure: ")]
    assert found, lines
    return "\n".join(found)


def _edit(repo: Path, rel: str, text: str = "x = 2\n") -> None:
    _write(repo, rel, text)


def test_no_change_is_the_whole_tree_checks_alone(tree):
    assert _small(_pick(*tree)) == ["tests/test_wide.py"]


@pytest.mark.parametrize("change, expected", [
    pytest.param(lambda r: (r / "host/dark_army_daemon/small.py").unlink(), {"tests/test_small.py", "tests/test_uses_small.py", "tests/test_names_small.py"}, id="deleted-module"),
    pytest.param(lambda r: (r / "docs/note.md").rename(r / "docs/note2.md"), {"tests/test_note.py"}, id="rename"),
    pytest.param(lambda r: _edit(r, ".claude/skills/buildidea/gate.sh"), set(), id="the-gate-helper"),
    pytest.param(lambda r: _edit(r, "tools/touched_tests.py"), set(), id="the-picker"),
    pytest.param(lambda r: _edit(r, "host/tests/conftest.py"), set(), id="conftest"),
    pytest.param(lambda r: _edit(r, "host/tests/fixtures/data.json"), set(), id="fixture"),
    pytest.param(lambda r: _edit(r, "host/tests/helpers.py"), set(), id="shared-helper"),
    pytest.param(lambda r: _edit(r, "host/tests/new_helper.py"), set(), id="new-shared-helper"),
    pytest.param(lambda r: _edit(r, "host/pytest.ini"), set(), id="pytest-ini"),
    pytest.param(lambda r: _edit(r, "host/conftest.py"), set(), id="root-conftest"),
    pytest.param(lambda r: _edit(r, "host/requirements-dev.txt"), set(), id="requirements"),
    pytest.param(lambda r: _edit(r, "host/setup.py"), set(), id="setup-py"),
    pytest.param(lambda r: _edit(r, "host/build.sh"), set(), id="build-sh"),
    pytest.param(lambda r: _edit(r, "ruff.toml"), set(), id="ruff-toml"),
    pytest.param(lambda r: _edit(r, "tools/unnamed.py"), set(), id="unmapped-path"),
    pytest.param(lambda r: _edit(r, "other/new_thing.dat"), set(), id="unknown-new-path"),
    pytest.param(lambda r: _edit(r, "host/dark_army_daemon/lonely.py"), set(), id="module-no-test-names"),
    pytest.param(lambda r: _edit(r, "host/dark_army_daemon/__init__.py"), set(), id="package-init"),
    pytest.param(lambda r: _edit(r, "host/dark_army_daemon/mixin.py"), set(), id="wide-module-own-no-test"),
    pytest.param(lambda r: _edit(r, "host/tests/slow_tier.py",
                                 'SLOW_MODULES = frozenset({\n    "test_slow_one.py",\n})\nLIMIT = 2\n'), set(), id="registry-code-changed"),
    pytest.param(lambda r: _edit(r, "host/tests/swift_pin_keep.py", "INVARIANT_PINS = {}\n"), set(), id="new-registry"),
])
def test_an_unsure_change_runs_what_it_can_name(tree, change, expected):
    repo, scratch = tree
    change(repo)
    lines = _pick(repo, scratch)
    _unsure(lines)
    assert _picked(lines) == expected, lines


def test_a_broken_guard_registry_answers_full(tree):
    """With no guard set to fall back on, only the whole suite is left."""
    repo, scratch = tree
    _edit(repo, "host/tests/guard_tier.py", "raise RuntimeError('broken')\n")
    _full(_pick(repo, scratch))


def test_a_git_error_answers_full(tree):
    repo, scratch = tree
    (repo / ".git/index").write_bytes(b"not an index")
    assert "git " in _full(_pick(repo, scratch))


def test_a_fixture_folder_picks_the_tests_that_name_it(tree):
    repo, scratch = tree
    _write(repo, "host/tests/fixtures/helper_x/baseline.json", "{}\n")
    _write(repo, "host/tests/test_uses_folder.py", 'DATA = "fixtures/helper_x"\n')
    _commit(repo, scratch)
    _edit(repo, "host/tests/fixtures/helper_x/baseline.json", "[]\n")
    lines = _pick(repo, scratch)
    assert "baseline.json" in _unsure(lines)
    assert _picked(lines) == {"tests/test_uses_folder.py"}


def test_a_deleted_test_file_picks_the_files_that_import_it(tree):
    repo, scratch = tree
    _write(repo, "host/tests/test_slow_two.py", "from tests.test_slow_one import test_keep\n")
    _commit(repo, scratch)
    (repo / "host/tests/test_slow_one.py").unlink()
    lines = _pick(repo, scratch)
    _unsure(lines)
    assert _picked(lines) == {"tests/test_slow_two.py"}


@pytest.mark.parametrize("rel", [
    ".claude/rubrics/tests.md", ".claude/leads/universal.md", ".codex/agents/new.toml",
    ".agents/skills/x/SKILL.md", ".grok/agents/new.md", "docs/new.md", "README.md",
    "NEW.md", "relay/new.js",
    "relay-ws/new.js", "analytics/new.md",
])
def test_a_file_no_test_names_says_so(tree, rel):
    """A test may compose the name or glob the folder, so nobody naming a file
    is not evidence that nobody reads it."""
    repo, scratch = tree
    _edit(repo, rel, "changed\n")
    lines = _pick(repo, scratch)
    assert "no test names" in _unsure(lines)
    assert _picked(lines) == set()


@pytest.mark.parametrize("rel", ["panel/Sources/New.swift", "ios/BobPhone/New.swift"])
def test_an_app_tree_nothing_walks_says_so(tree, rel):
    repo, scratch = tree
    for name in ("globs_panel", "composes_panel", "helped_panel", "globs_ios"):
        (repo / f"host/tests/test_{name}.py").unlink()
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "no walkers")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    _edit(repo, rel, "// new\n")
    lines = _pick(repo, scratch)
    assert "no test names" in _unsure(lines)
    assert _picked(lines) == set()


def test_a_name_moved_between_two_lists_picks_its_file(tree):
    """`SAFETY` to `NOT_SAFETY` takes the file out of the guard set, so the
    change that does it has to run it."""
    repo, scratch = tree
    _write(repo, "host/tests/guard_tier.py", STUB_GUARD.replace(
        '"test_door.py", ', "").replace("NOT_SAFETY = {}", 'NOT_SAFETY = {"test_door.py": "why"}'))
    assert "tests/test_door.py" in _small(_pick(repo, scratch))


@pytest.mark.parametrize("head", [None, "", "0" * 40], ids=["missing", "empty", "unreadable"])
def test_a_missing_baseline_head_answers_full(tree, head):
    repo, scratch = tree
    path = scratch / "pre-ship-head.txt"
    if head is None:
        path.unlink()
    else:
        path.write_text(head, encoding="utf-8")
    assert "baseline" in _full(_pick(repo, scratch))


def test_a_picker_error_answers_full(tree):
    """A registry that will not import is an error inside the picker."""
    repo, scratch = tree
    _write(repo, "host/tests/guard_tier.py", "import no_such_module_anywhere\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "broken")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    assert "no_such_module_anywhere" in _full(_pick(repo, scratch))


def test_more_than_half_still_over_is_cut_to_the_guard_checks(tree):
    repo, scratch = tree
    for n in range(80):
        _edit(repo, f"host/tests/test_filler{n:02}.py", "def test_y():\n    pass\n")
    lines = _pick(repo, scratch)
    assert "half" in _unsure(lines)
    assert _picked(lines) == set()


def test_more_than_half_is_cut_to_the_changes_own_tests(tree):
    """Too many files name a changed document: the pick keeps the changed
    test, the changed module's own tests, the red file and the guard set."""
    repo, scratch = tree
    for n in range(80):
        _write(repo, f"host/tests/test_filler{n:02}.py", 'NAME = "README.md"\n')
    _commit(repo, scratch)
    _edit(repo, "README.md", "# more\n")
    _edit(repo, "host/dark_army_daemon/small.py")
    _edit(repo, "host/tests/test_view.py", 'NAME = "BoardView.swift"  # moved\n')
    (scratch / "ship-attempts.json").write_text(json.dumps(
        {"gate": "pytest-targeted", "exit": 1, "failing_ids": ["tests/test_broad.py::test_x"]}) + "\n",
        encoding="utf-8")
    lines = _pick(repo, scratch)
    assert "half" in _unsure(lines)
    assert _picked(lines) == {"tests/test_view.py", "tests/test_small.py",
                              "tests/test_small_more.py", "tests/test_broad.py"}


@pytest.mark.parametrize("rel, expected", [
    pytest.param("host/tests/test_slow_two.py", {"tests/test_slow_two.py"}, id="a-test-picks-itself"),
    pytest.param("host/tests/test_brand_new.py", {"tests/test_brand_new.py"}, id="a-new-test"),
    pytest.param("host/dark_army_daemon/small.py",
                 {"tests/test_small.py", "tests/test_small_more.py",
                  "tests/test_uses_small.py", "tests/test_names_small.py"}, id="a-module"),
    pytest.param("host/dark_army_menubar/hooks.py", {"tests/test_hooks_text.py"}, id="menubar-module"),
    pytest.param("panel/Sources/BoardView.swift", {"tests/test_view.py"} | PANEL_WALKERS,
                 id="a-named-panel-file-and-its-walkers"),
    pytest.param("panel/Sources/New.swift", PANEL_WALKERS, id="an-unnamed-swift-file"),
    pytest.param("panel/Package.resolved", PANEL_WALKERS, id="an-unnamed-panel-file"),
    pytest.param("ios/BobPhone/New.swift", {"tests/test_globs_ios.py"}, id="an-unnamed-phone-file"),
    pytest.param("docs/note.md", {"tests/test_note.py"}, id="docs-file"),
    pytest.param("tools/thing.py", {"tests/test_thing_tool.py"}, id="named-elsewhere"),
    pytest.param("other/blob.bin", {"tests/test_blob.py"}, id="anything-else-named"),
])
def test_the_pick_for_one_changed_path(tree, rel, expected):
    repo, scratch = tree
    _edit(repo, rel, "y = 2\n")
    lines = _pick(repo, scratch)
    assert _picked(lines) == expected, lines
    assert "tests/test_wide.py" in _small(lines)
    assert any(l.startswith("why: ") and rel in l for l in lines), lines


def test_a_module_read_by_more_than_25_files_runs_its_own_test(tree):
    repo, scratch = tree
    _edit(repo, "host/dark_army_daemon/broad.py")
    # `test_broad.py` does not reach `broad` at all, so nothing proves it.
    lines = _pick(repo, scratch)
    assert "broad.py" in _unsure(lines)
    assert _picked(lines) == {"tests/test_broad.py"}
    _write(repo, "host/tests/test_broad.py", "from dark_army_daemon import broad\n")
    _git(repo, "add", "host/tests/test_broad.py")
    _git(repo, "commit", "-qm", "broad test")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    _edit(repo, "host/dark_army_daemon/broad.py", "x = 3\n")
    assert _picked(_pick(repo, scratch)) == {"tests/test_broad.py"}


def test_a_wide_module_is_reached_through_one_importing_module(tree):
    """`mixin` has no test of its own; the change's test imports `daemon`,
    which imports it."""
    repo, scratch = tree
    _edit(repo, "host/dark_army_daemon/mixin.py")
    _edit(repo, "host/tests/test_daemon_route.py",
          "from dark_army_daemon import daemon\n\nx = 2\n")
    assert _picked(_pick(repo, scratch)) == {"tests/test_daemon_route.py"}


def test_a_test_another_test_imports_brings_its_importer(tree):
    repo, scratch = tree
    _write(repo, "host/tests/test_slow_two.py", "from tests.test_slow_one import test_keep\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "importer")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    _edit(repo, "host/tests/test_slow_one.py", "def test_keep():\n    assert 1\n")
    assert _picked(_pick(repo, scratch)) == {"tests/test_slow_one.py", "tests/test_slow_two.py"}


def test_a_registry_whose_entries_alone_changed_picks_the_named_files(tree):
    repo, scratch = tree
    _write(repo, "host/tests/slow_tier.py",
           'SLOW_MODULES = frozenset({\n    "test_slow_two.py",  # a new comment\n})\nLIMIT = 1\n')
    assert _picked(_pick(repo, scratch)) == {"tests/test_slow_one.py", "tests/test_slow_two.py"}


@pytest.mark.parametrize("name", ["PROTECTED_EXTRA", "PROTECTED_CODE", "PROTECTED_SWIFT"])
def test_a_protected_list_may_change_alone(tree, name):
    """The guard registry's never-remove lists are entries too: a change to
    one is not a change to the registry's code."""
    repo, scratch = tree
    listed = STUB_GUARD + name + ' = frozenset({"test_door.py"})\n'
    _write(repo, "host/tests/guard_tier.py", listed)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "protected list")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    _write(repo, "host/tests/guard_tier.py",
           listed.replace('{"test_door.py"})\n', '{"test_door.py", "test_filler00.py"})\n'))
    lines = _pick(repo, scratch)
    assert "tests/test_filler00.py" in _picked(lines)
    assert not [line for line in lines if line.startswith("unsure:")]


def test_the_ids_red_in_the_newest_red_pytest_row_are_picked_again(tree):
    repo, scratch = tree
    rows = [
        {"gate": "pytest-targeted", "attempt": 0, "exit": 1,
         "failing_ids": ["tests/test_filler00.py::test_x"]},
        {"gate": "pytest-touched", "attempt": 0, "exit": 1, "failing_ids": [],
         "all_failing_ids": ["tests/test_filler01.py::test_x[a b]",
                             "tests/test_gone.py::test_x"]},
        {"gate": "swift", "attempt": 0, "exit": 1, "failing_ids": ["error: boom"]},
        {"gate": "pytest-targeted", "attempt": 1, "exit": 0, "failing_ids": []},
    ]
    (scratch / "ship-attempts.json").write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert _picked(_pick(repo, scratch)) == {"tests/test_filler01.py"}


def test_the_same_tree_gives_the_same_argv_twice(tree):
    repo, scratch = tree
    _edit(repo, "host/dark_army_daemon/small.py")
    _edit(repo, "docs/note.md", "# more\n")
    assert _argv(_pick(repo, scratch)) == _argv(_pick(repo, scratch))


def test_the_guard_answer_is_the_guard_entries_alone(tree):
    repo, scratch = tree
    _edit(repo, "host/dark_army_daemon/small.py")
    lines = _pick(repo, scratch, "--guard")
    assert lines[0].startswith("GUARD: ")
    assert _argv(lines) == SMALL + GUARD


@pytest.mark.parametrize("rel, held", [
    ("host/dark_army_daemon/door.py", {"tests/test_door.py"}),    # what it protects
    ("host/dark_army_daemon/inner.py", {"tests/test_door.py"}),   # what that imports
    ("host/dark_army_daemon/small.py", set()),
    ("docs/note.md", set()),
    ("host/pytest.ini", set(GUARD)),                              # a doubt: all of it
])
def test_a_small_run_holds_the_safety_tests_a_change_can_affect(tree, rel, held):
    repo, scratch = tree
    _edit(repo, rel, "from . import inner\ny = 3\n")
    kept = set(_small(_pick(repo, scratch))) & set(GUARD)
    assert kept == held | {"tests/test_wide.py"}


def test_a_pick_no_whole_run_follows_holds_every_safety_entry(tree):
    """The real registry, not the stub, and what a fast track or a carried
    landing asks for: whatever changed, every safety test is in the run."""
    repo, scratch = tree
    for name in ("guard_tier.py", "swift_pin_keep.py"):
        shutil.copy(REPO / "host/tests" / name, repo / "host/tests" / name)
    for entry in guard_tier.guard_entries():
        _write(repo, "host/" + entry.split("::")[0], "def test_x():\n    pass\n")
    for n in range(500):
        _write(repo, f"host/tests/test_more{n:03}.py", "def test_x():\n    pass\n")
    _commit(repo, scratch)
    for rel in (None, "host/dark_army_daemon/small.py", "docs/note.md"):
        if rel:
            _edit(repo, rel, "y = 3\n")
        entries = set(_picker().pick(repo, scratch)[2].split())
        assert entries >= set(guard_tier.guard_entries())


@pytest.mark.parametrize("module, name", [
    ("api_server", "test_lan_door.py"), ("enrollment", "test_enrollment.py"),
    ("board", "test_board.py"), ("worktrees", "test_worktree_remove.py"),
    ("ptyhost", "test_pty_persist.py"), ("fast_track", "test_fast_track_daemon.py"),
])
def test_a_protected_module_wakes_its_own_safety_test(module, name):
    """This project's own tree, so the rule cannot go blind unnoticed."""
    picker = _picker()
    entries = picker.affected_guard(
        picker.Tree(REPO), [("M", f"host/dark_army_daemon/{module}.py")], set(), set())
    assert "tests/" + name in entries


def test_the_picker_is_stdlib_only_and_parses_as_python_39():
    import ast
    tree = ast.parse(PICKER.read_text(encoding="utf-8"), feature_version=(3, 9))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        else:
            continue
        for name in names:
            assert name.split(".")[0] in sys.stdlib_module_names, name


# --- files that say the changed piece's name ---------------------------------

_MODULE = """\
GRACE_SECONDS = 5


def _handoff_card(x):
    return x


def open_door(x):
    return _handoff_card(x)


def quiet():
    return 1


def __getattr__(name):
    return name
"""


def _commit(repo: Path, scratch: Path) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "named")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")


def _named_tree(tree, module: str, says: "dict[str, str]"):
    """`dark_army_daemon/<module>.py` holding `_MODULE`, and tests that only
    say a name in it, never the module."""
    repo, scratch = tree
    _write(repo, f"host/dark_army_daemon/{module}.py", _MODULE)
    for name, word in says.items():
        _write(repo, f"host/tests/{name}", f"def test_x(d):\n    d.{word}(1)\n")
    if module == "broad":
        _write(repo, "host/tests/test_broad.py", "from dark_army_daemon import broad\n")
    _commit(repo, scratch)
    return repo, scratch


def _change_module(repo: Path, module: str, old: str, new: str) -> None:
    path = repo / f"host/dark_army_daemon/{module}.py"
    path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")


_SAYS = {"test_says_handoff.py": "_handoff_card", "test_says_door.py": "open_door",
         "test_says_grace.py": "GRACE_SECONDS", "test_says_quiet.py": "quiet",
         "test_says_dunder.py": "__getattr__"}


def test_a_wide_module_picks_the_tests_named_for_its_changed_function(tree):
    repo, scratch = _named_tree(tree, "broad", _SAYS)
    _change_module(repo, "broad", "    return x\n", "    return x + 1\n")
    lines = _pick(repo, scratch)
    # The function and its direct caller, and nothing else in the file.
    assert _picked(lines) == {"tests/test_broad.py", "tests/test_says_handoff.py",
                              "tests/test_says_door.py"}, lines
    (why,) = [l for l in lines if l.startswith("why: ") and "broad.py" in l]
    assert "2 file(s)" in why, why


def test_a_changed_constant_is_picked_by_name(tree):
    repo, scratch = _named_tree(tree, "broad", _SAYS)
    _change_module(repo, "broad", "GRACE_SECONDS = 5", "GRACE_SECONDS = 9")
    assert _picked(_pick(repo, scratch)) == {"tests/test_broad.py", "tests/test_says_grace.py"}


def test_a_narrow_module_picks_the_named_tests_too(tree):
    repo, scratch = _named_tree(tree, "small", _SAYS)
    _change_module(repo, "small", "    return 1\n", "    return 2\n")
    picked = _picked(_pick(repo, scratch))
    assert "tests/test_says_quiet.py" in picked and "tests/test_small.py" in picked
    assert "tests/test_says_handoff.py" not in picked


def test_a_function_deleted_from_a_module_is_still_named(tree):
    repo, scratch = _named_tree(tree, "small", _SAYS)
    _change_module(repo, "small", "def quiet():\n    return 1\n\n\n", "")
    assert "tests/test_says_quiet.py" in _picked(_pick(repo, scratch))


def test_a_dunder_name_is_skipped_for_named_picks(tree):
    repo, scratch = _named_tree(tree, "small", _SAYS)
    _change_module(repo, "small", "    return name\n", "    return name * 2\n")
    assert "tests/test_says_dunder.py" not in _picked(_pick(repo, scratch))


@pytest.mark.parametrize("count, added", [(8, True), (9, False)])
def test_a_named_pick_is_only_made_up_to_eight_files(tree, count, added):
    says = {f"test_says{n}.py": "quiet" for n in range(count)}
    repo, scratch = _named_tree(tree, "small", says)
    _change_module(repo, "small", "    return 1\n", "    return 2\n")
    picked = _picked(_pick(repo, scratch))
    assert ({f"tests/{n}" for n in says} <= picked) is added, picked
    assert any(f"tests/{n}" in picked for n in says) is added


def test_an_unreached_wide_module_still_picks_by_name(tree):
    """`mixin` is wide and nothing of its own reaches it: the name of what
    changed is what is left."""
    repo, scratch = _named_tree(tree, "mixin", _SAYS)
    _change_module(repo, "mixin", "    return 1\n", "    return 2\n")
    lines = _pick(repo, scratch)
    assert "mixin.py" in _unsure(lines)
    assert _picked(lines) == {"tests/test_says_quiet.py"}


def test_a_named_module_that_does_not_parse_says_so(tree):
    repo, scratch = _named_tree(tree, "small", _SAYS)
    _change_module(repo, "small", "def quiet():", "def quiet(:")
    lines = _pick(repo, scratch)
    assert "does not parse" in _unsure(lines)
    assert _picked(lines) == {"tests/test_small.py", "tests/test_small_more.py",
                              "tests/test_uses_small.py", "tests/test_names_small.py"}
