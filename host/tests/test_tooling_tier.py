"""The tests that may sleep (`tests/tooling_tier.py`) hide nothing of the app,
and wake for everything they read."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from tests import guard_tier, tooling_tier as tier

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FOLDERS = {"dark_army_daemon": "host/dark_army_daemon/",
           "dark_army_menubar": "host/dark_army_menubar/"}


def _local(module: str) -> "str | None":
    """The repository file an imported name is, or None for a library."""
    head, _, rest = module.partition(".")
    if head in FOLDERS:
        inner = rest.split(".")[0]
        return FOLDERS[head] + (inner + ".py" if inner else "__init__.py")
    if head == "tests":
        return "host/tests/%s.py" % (rest.split(".")[0] or "__init__")
    return next((rel for rel in ("tools/%s.py" % head, "host/tests/%s.py" % head)
                 if not rest and (ROOT / rel).is_file()), None)


def _names(node: ast.AST) -> "list[str]":
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if isinstance(node, ast.ImportFrom) and node.module and not node.level:
        inner = [node.module + "." + a.name for a in node.names]
        return inner if node.module in (*FOLDERS, "tests") else [node.module]
    if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)) \
            and getattr(node.func, "attr", getattr(node.func, "id", "")) in (
                "import_module", "__import__") \
            and node.args and isinstance(node.args[0], ast.Constant):
        return [str(node.args[0].value)]
    return []


def _anchored(tree: ast.Module) -> "set[str]":
    """Every path the file spells from the checkout's root: `ROOT / "a" / "b"`,
    through the module's own constants (`GATE = ROOT / ...`)."""
    known = {}
    found = set()

    def path_of(node) -> "str | None":
        if isinstance(node, ast.Name):
            return known.get(node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            left = path_of(node.left)
            if left is None or not isinstance(node.right, ast.Constant):
                return left
            return "%s/%s" % (left, node.right.value) if left else str(node.right.value)
        source = ast.unparse(node)
        ups = re.search(r"__file__\)\.resolve\(\)\.parents\[(\d)\]$", source)
        if ups:
            return {"0": "host/tests", "1": "host", "2": ""}.get(ups.group(1))
        return "host/tests" if re.search(r"__file__\)(\.resolve\(\))?\.parent$", source) \
            else None

    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            value = path_of(node.value)
            if value is not None:
                known[node.targets[0].id] = value
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp):
            value = path_of(node)
            if value:
                found.add(value)
    return {p for p in found if (ROOT / p).is_file()}


def reads(name: str) -> "set[str]":
    """What a test file imports, itself or through a tool or a shared test
    module, and every file it spells from the root."""
    seen, todo = set(), ["host/tests/" + name]
    while todo:
        rel = todo.pop()
        if rel in seen or not (ROOT / rel).is_file():
            continue
        seen.add(rel)
        if rel.startswith(tuple(FOLDERS.values())):
            continue  # listed itself; what it imports has tests of its own
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        todo += [r for n in ast.walk(tree) for one in _names(n)
                 for r in [_local(one)] if r]
        if rel == "host/tests/" + name:
            seen |= _anchored(tree)
    return seen


@pytest.mark.parametrize("name", sorted(tier.TOOLING))
def test_a_sleeping_test_wakes_for_everything_it_reads(name):
    missed = sorted(rel for rel in reads(name)
                    if not rel.startswith(tier.ALWAYS) and name in tier.asleep([rel]))
    assert not missed, "%s reads these and does not list them: %s" % (name, missed)


def test_a_product_import_that_is_not_listed_is_seen():
    """The rule itself: a daemon import and a spelled product path both count."""
    assert "host/dark_army_daemon/merges.py" in reads("test_landing_check.py")
    assert "host/dark_army_menubar/build_check.py" in reads("test_build_check.py")
    assert "host/dark_army_daemon/board.py" in reads("test_board.py")
    assert "test_landing_check.py" not in tier.asleep(["host/dark_army_daemon/merges.py"])


def test_no_safety_test_sleeps():
    assert not set(tier.TOOLING) & guard_tier.SAFETY
    assert set(tier.TOOLING) & guard_tier.PROTECTED_EXTRA == tier.PROTECTED_TOOLS
    # One area's tests, not a place to put slow ones.
    assert len(tier.TOOLING) <= 20


@pytest.mark.parametrize("changed", [[], ["host/tests/conftest.py", "README.md"],
                                     ["host/requirements-dev.txt"]])
def test_a_doubt_leaves_nothing_out(changed):
    assert tier.asleep(changed) == []


def test_only_a_registered_file_can_be_left_out(monkeypatch):
    monkeypatch.setenv(tier.ENV, "test_run_tmp.py test_board.py")
    left = [name for name in ("test_run_tmp.py", "test_board.py", "test_fault_box.py")
            if tier.pytest_ignore_collect(HERE / name, None)]
    assert left == ["test_run_tmp.py"]
    monkeypatch.delenv(tier.ENV)
    assert tier.pytest_ignore_collect(HERE / "test_run_tmp.py", None) is None
