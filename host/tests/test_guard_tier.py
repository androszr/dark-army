"""The guard set's own checks (`tests/guard_tier.py`).

The guard set runs with every small (touched) run, so a safety test left out
of it would only be seen at the one full run. These tests hold the registry to
the tree: every entry is real, every safety-named file is either in the set or
excused by name, and the marker really lands.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

from tests import guard_tier, tooling_tier

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

#: A word in a test file's name that makes it a safety test until somebody
#: says otherwise. `lan` is a whole word (`test_plan_review.py` is no door);
#: the rest match the start of a word, and the two-word names anywhere.
WHOLE_WORDS = frozenset({"lan"})
WORD_STARTS = ("relay", "seal", "token", "enroll", "backup", "preferences",
               "pty", "kill", "schema", "permission")
PHRASES = ("state_dir", "state_fence", "worktree_remove")


def safety_named(filename: str) -> bool:
    stem = filename[len("test_"):-len(".py")]
    if any(p in stem for p in PHRASES):
        return True
    return any(w in WHOLE_WORDS or w.startswith(WORD_STARTS) for w in stem.split("_"))


def _listed() -> set[str]:
    return set(guard_tier.REPO_WIDE) | set(guard_tier.SAFETY)


def test_every_entry_is_a_test_file_that_exists():
    for entry in sorted(_listed() | set(guard_tier.NOT_SAFETY)):
        name = entry.split("::", 1)[0]
        assert name.startswith("test_") and name.endswith(".py"), entry
        assert (HERE / name).is_file(), entry


def test_every_named_function_exists():
    for entry in sorted(guard_tier.guard_entries()):
        path, _, node = entry.partition("::")
        assert path.startswith("tests/"), entry
        file = HERE.parent / path
        assert file.is_file(), entry
        if node:
            names = {n.name for n in ast.walk(ast.parse(file.read_text(encoding="utf-8")))
                     if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            assert node in names, entry


def test_the_byte_equal_pins_come_from_their_own_registry():
    from tests import swift_pin_keep
    files, nodes = swift_pin_keep.pin_index()
    entries = set(guard_tier.guard_entries())
    assert files <= entries
    for node in nodes:
        assert node in entries or node.split("::")[0] in entries, node


def test_guard_entries_are_sorted_and_never_name_a_file_twice():
    entries = guard_tier.guard_entries()
    assert entries == sorted(set(entries))
    files = {e for e in entries if "::" not in e}
    assert not [e for e in entries if "::" in e and e.split("::")[0] in files]


def test_no_safety_named_file_is_unclassified():
    unlisted = [f.name for f in sorted(HERE.glob("test_*.py"))
                if safety_named(f.name)
                and f.name not in guard_tier.SAFETY
                and f.name not in guard_tier.NOT_SAFETY]
    assert not unlisted, (
        "add each to SAFETY, or to NOT_SAFETY with a reason, in tests/guard_tier.py: "
        + ", ".join(unlisted))


def test_the_safety_name_rule_reads_whole_words():
    assert safety_named("test_lan_door.py") and safety_named("test_ptyhost.py")
    assert safety_named("test_state_dir_permissions.py") and safety_named("test_state_fence.py")
    assert not safety_named("test_plan_review.py")
    assert not safety_named("test_skill_load_context.py")


def test_a_file_excused_from_safety_says_why():
    assert not set(guard_tier.NOT_SAFETY) & set(guard_tier.SAFETY)
    for name, reason in guard_tier.NOT_SAFETY.items():
        assert reason.strip(), name


def test_every_protected_name_is_a_file_that_exists():
    for name in sorted(guard_tier.PROTECTED_EXTRA):
        file, _, one = name.partition("::")
        assert file.startswith("test_") and (HERE / file).is_file(), name
        assert not one or "def %s(" % one in (HERE / file).read_text(), name
    for path in sorted(guard_tier.PROTECTED_CODE):
        assert path.startswith("host/dark_army_") and (ROOT / path).is_file(), path
    for path in sorted(guard_tier.PROTECTED_SWIFT):
        assert path.startswith(("panel/Tests/", "ios/BobPhoneTests/")), path
        assert path.endswith(".swift") and (ROOT / path).is_file(), path


def test_the_protected_entries_hold_all_four_sources():
    from tests import swift_pin_keep
    files, nodes = swift_pin_keep.pin_index()
    entries = guard_tier.protected_entries()
    for names in (guard_tier.SAFETY, guard_tier.PROTECTED_EXTRA):
        assert {"tests/" + name for name in names} <= entries
    assert files | nodes <= entries
    assert guard_tier.PROTECTED_SWIFT <= entries
    assert "tests/test_claude_md_size.py" not in entries  # repo-wide is not protected


def test_the_protected_lists_do_not_join_the_guard_set():
    guarded = set(guard_tier.guard_entries())
    assert not guard_tier.PROTECTED_SWIFT & guarded
    assert "tests/test_refusals.py" not in guarded


def test_the_guard_marker_is_applied_to_this_run(request):
    """`guard_tier.py` is in its own set, so the registered plugin marks this."""
    assert request.node.get_closest_marker("guard") is not None


def test_the_guard_hook_marks_a_listed_file_and_a_listed_function_only(monkeypatch):
    class Item:
        def __init__(self, nodeid):
            self.nodeid, self.marks = nodeid, []

        def add_marker(self, mark):
            self.marks.append(mark)

    monkeypatch.setattr(guard_tier, "guard_entries",
                        lambda: ["tests/test_a.py", "tests/test_b.py::test_one"])
    items = [Item(n) for n in ("tests/test_a.py::test_x", "tests/test_b.py::test_one[c]",
                               "tests/test_b.py::test_two", "tests/test_c.py::test_x")]
    guard_tier.pytest_collection_modifyitems(None, items)
    assert [i.marks for i in items] == [["guard"], ["guard"], [], []]


def test_the_registry_imports_only_the_standard_library_and_the_pin_list():
    """The picker loads it under whatever `python3` there is, with no venv."""
    tree = ast.parse((HERE / "guard_tier.py").read_text(encoding="utf-8"), feature_version=(3, 9))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in sys.stdlib_module_names, alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                assert [a.name for a in node.names] == ["swift_pin_keep"]
            else:
                assert node.module.split(".")[0] in sys.stdlib_module_names, node.module


def test_the_guard_share_of_the_suite_is_printed():
    everything = len(list(HERE.glob("test_*.py")))
    files = {e.split("::")[0] for e in guard_tier.guard_entries()}
    print(f"guard set: {len(files)} of {everything} test files")
    assert len(files) < everything / 2, "past half, every small run is a full run"


def test_the_timing_list_holds_a_few_single_tests_and_no_safety_test():
    """A name on it stops guarding `main`, so what may be there is held here."""
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import landing_check as lc
    finally:
        sys.path.remove(str(ROOT / "tools"))
    assert len(lc.TIMING) <= lc.TIMING_MOST <= 8
    pinned = guard_tier.protected_entries()
    for name, why in lc.TIMING.items():
        assert re.search(r"\d+ \w{3} 20\d\d|red in ", why) and len(why) > 40, name
        if name.startswith("tests/"):
            path, _, test = name.partition("::")
            assert "def %s(" % test in (ROOT / "host" / path).read_text(encoding="utf-8")
            # The two files that test our own locks are protected as files; one
            # stopwatch in them guards nothing of the app.
            own = path[len("tests/"):] in tooling_tier.PROTECTED_TOOLS
            assert name not in pinned and (own or path not in pinned), name
        else:
            _bundle, kind, test = name.split("/")
            (path,) = [p for app in ("panel/Tests", "ios") for p in
                       (ROOT / app).glob("**/%s.swift" % kind)]
            assert "func %s(" % test in path.read_text(encoding="utf-8")
            assert str(path.relative_to(ROOT)) not in pinned, name
