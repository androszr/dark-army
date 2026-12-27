#!/usr/bin/env python3
"""touched_tests.py: the change goes in, the test files to run come out.

    python3 tools/touched_tests.py --root <checkout> --scratch <run scratch> [--guard | --asleep]

Prints `TOUCHED: <n> files + guard` or `TOUCHED: full — <reason>`, one `why:`
line a changed path, one `unsure:` line a path it could not be sure of, and the
`argv:` to run from `host/`. The change is the tree (committed, staged,
unstaged and untracked) against the commit in `<scratch>/pre-ship-head.txt`.
**Unsure never means the whole suite**: a deleted or renamed file, a shared
test helper, a configuration file, a module or path no test names, or more
than half of the test files picks what can be named beside the guard set and
says so (the one full run at the end catches the rest). `full` is for a picker
that failed: an unreadable baseline, a git error, an unreadable or empty guard
set, or any unexpected error. A `panel/` or `ios/` file also picks the tests
that walk that app without naming its files.

Every non-full answer holds the checks of the guard set
(`host/tests/guard_tier.py`) this change can affect, and the files of the ids
red in the newest red pytest row of `ship-attempts.json`: the whole suite runs
on the merge commit. A landing with no such run after it takes the guard set
whole (`landing_check.py` calls `pick` for it, whose own default that is).
`--guard` answers with the guard set alone, `--asleep` with the tests of the
test tools a whole run of this change may leave out
(`host/tests/tooling_tier.py`; nothing on any doubt). The rules, with their reasons, are
`docs/ship-efficiency.md`, *One full run per card*; `gate.sh` is the caller.

Stdlib only and Python 3.9-compatible: it runs under whatever `python3` the
agent's shell has. It reads and prints; it writes nothing.
"""

from __future__ import annotations

import argparse
import ast
import collections
import importlib
import json
import os
import re
import subprocess
import sys
import types
from pathlib import Path

SMALL_ARGV = ".venv/bin/pytest -q -n 4 -p no:cacheprovider"
FULL_ARGV = ".venv/bin/pytest -q -n 8 -p no:cacheprovider"
#: A module more test files than this import or name is not run by name.
WIDE = 25
#: A changed function's or constant's name picks the test files that say it,
#: when at most this many do: a name more files say is a common word.
NAMED = 8
PACKAGES = ("dark_army_daemon", "dark_army_menubar")
#: Test registries, and the literals in each whose entries may change alone.
REGISTRIES = {
    "host/tests/slow_tier.py": ("SLOW_MODULES", "SLOW_FIXTURES"),
    "host/tests/guard_tier.py": ("REPO_WIDE", "SAFETY", "NOT_SAFETY",
                                 "PROTECTED_EXTRA", "PROTECTED_CODE",
                                 "PROTECTED_SWIFT"),
    "host/tests/ui_counts.py": (
        "HELP_SITES", "CHATTER_CALL_SITES", "PHONE_LINE_LIMIT_CEILING",
        "PHONE_FIXED_SIZE_FLOOR", "PHONE_NAVIGATION_TITLES", "EXACT_COUNTS"),
    "host/tests/swift_pin_keep.py": (
        "INVARIANT_PINS", "NEEDLES", "KEEP_RULES", "KEEP_HELPERS", "KEEP_FILES"),
}
TEST_FILE = re.compile(r"host/tests/(test_\w+\.py)\Z")
#: The apps' trees, and how code says it is looking at one: a path piece or a
#: constant, not the word in a sentence.
APP_TREES = {
    "panel/": re.compile(
        r"""["'/]panel["'/]|(?<![\w-])(?:panel|PANEL)(?:/|["'_])|BobPanel|PanelTests|\bPANEL\b"""),
    "ios/": re.compile(
        r"""["'/]ios["'/]|(?<![\w-])(?:ios|IOS)(?:/|["'_])|BobPhone|BobFleet|\bPHONE(?:_|\b)"""),
}
#: The suite's own plumbing: marks, registries and the Swift build cache. A
#: test reads no app file through them (each walks or globs for itself, and
#: they would otherwise make a walker of nearly every test that builds Swift).
PLUMBING = frozenset({"conftest", "guard_tier", "slow_tier", "swift_build",
                      "swift_pin_keep", "swift_pin_static", "swift_pin_trace",
                      # The runners name the apps' folders to run suites there.
                      "tooling_tier", "landing_check", "touched_tests",
                      "suite_lock", "deploy_suites", "run_tmp", "panel_tests"})
#: What a file imports or loads by path: the helpers it goes through.
IMPORT_LINE = re.compile(
    r"^[ \t]*(?:from[ \t]+([\w.]+)[ \t]+)?import[ \t]+(\([^)]*\)|[^\n(]+)", re.M)
LOADED = re.compile(r"""(?<![\w-])(\w+)\.py["']""")
#: A call, or a composed or suffix-only Swift name, that reaches a file nobody
#: spelled out. `ast.walk` walks syntax, not folders.
REACHES = re.compile(
    r"(?<!ast\.)\b(?:glob|iglob|rglob|iterdir|walk|scandir|listdir)\(|ls-files|ls-tree"
    r"|(?:\}|%s|\*)[\w.-]*\.swift\b|[\"']\.swift[\"']")


class Full(Exception):
    """The reason the picker failed, so only the whole suite is left."""


class Unsure(Exception):
    """What can be named for a path the picker is not sure of, and why."""

    def __init__(self, reason: str, picked: "set[str]"):
        super().__init__(reason)
        self.picked = picked


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=str(root), capture_output=True,
                          env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"), timeout=120)
    if done.returncode != 0:
        raise Full("git %s failed: %s" % (args[0], done.stderr.decode("utf-8", "replace").strip()[:200]))
    return done.stdout.decode("utf-8", "surrogateescape")


def baseline_head(root: Path, scratch: Path) -> str:
    try:
        head = (scratch / "pre-ship-head.txt").read_text(encoding="utf-8").strip()
    except OSError:
        raise Full("no baseline head (pre-ship-head.txt is missing)")
    if not head:
        raise Full("no baseline head (pre-ship-head.txt is empty)")
    try:
        _git(root, "cat-file", "-e", head + "^{commit}")
    except Full:
        raise Full("the baseline head cannot be read as a commit")
    return head


def changes(root: Path, head: str) -> "list[tuple[str, str]]":
    """`(status, path)` for every path that differs from `head`; a rename is
    a delete and an add."""
    fields = _git(root, "diff", "--name-status", "--no-renames", "-z", head, "--").split("\0")
    found = {path: status for status, path in zip(fields[0::2], fields[1::2]) if path}
    for path in _git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        if path:
            found.setdefault(path, "A")
    return sorted((status, path) for path, status in found.items())


# --- reading the tests ----------------------------------------------------

def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


class Tree:
    """The checkout's test files and package modules, read once."""

    def __init__(self, root: Path):
        self.root = root
        self.tests = {p.name: _read(p) for p in sorted((root / "host/tests").glob("test_*.py"))}
        self.modules = {}
        for package in PACKAGES:
            for path in sorted((root / "host" / package).glob("*.py")):
                self.modules[(package, path.stem)] = _read(path)
        self._imports = {}
        self._walkers = {}
        self._used = {}

    def imports(self, key: str, text: str, own: "str | None" = None) -> "set[tuple[str, str]]":
        """`(package, module)` for everything `text` imports or names by its
        dotted or slashed path; `own` is the package of a module's relative
        imports."""
        if key in self._imports:
            return self._imports[key]
        found = set()
        for package in PACKAGES:
            found |= {(package, m) for m in re.findall(r"\b%s[./](\w+)" % package, text)}
        sources = [(p, p) for p in PACKAGES]
        if own:
            sources.append((r"\.", own))
            found |= {(own, m) for m in re.findall(r"^[ \t]*from[ \t]+\.(\w+)[ \t]+import", text, re.M)}
        for pattern, package in sources:
            for names in re.findall(
                    r"^[ \t]*from[ \t]+%s[ \t]+import[ \t]+(\([^)]*\)|[^\n(]+)" % pattern, text, re.M):
                bare = re.sub(r"#[^\n]*", "", names).strip("() \t")
                for name in bare.split(","):
                    words = name.split()
                    if words:
                        found.add((package, words[0]))
        self._imports[key] = found
        return found

    def test_reaches(self, name: str, package: str, module: str) -> bool:
        """Does this test file import or name the module?"""
        text = self.tests[name]
        return ((package, module) in self.imports("t:" + name, text)
                or re.search(r"(?<![\w-])%s\.py\b" % re.escape(module), text) is not None)

    def importers(self, package: str, module: str) -> "set[tuple[str, str]]":
        return {key for key, text in self.modules.items()
                if key != (package, module)
                and (package, module) in self.imports("m:%s.%s" % key, text, own=key[0])}

    def naming(self, path: str) -> "set[str]":
        """Test files that name `path`'s file."""
        base = path.rsplit("/", 1)[-1]
        stem, dot, suffix = base.rpartition(".")
        patterns = [r"(?<![\w.-])%s(?!\w)" % re.escape(base)]
        if dot and suffix == "swift":
            patterns.append(r"[\"']%s[\"']" % re.escape(stem))
        if dot and suffix == "py":
            patterns.append(r"(?m)^[ \t]*(?:from|import)[ \t]+(?:tools\.)?%s\b" % re.escape(stem))
        return {name for name, text in self.tests.items()
                if any(re.search(p, text) for p in patterns)}

    def _uses(self, stem: str, text: str) -> "set[str]":
        """The module names `text` imports, or names as a `.py` to load."""
        if stem not in self._used:
            words = set(LOADED.findall(text))
            for source, names in IMPORT_LINE.findall(text):
                words |= set(re.findall(r"\w+", source))
                words |= set(re.findall(r"\w+", re.sub(r"#[^\n]*", "", names)))
            # A test another test merely loads by name is not a helper of it.
            words -= {w for w in set(LOADED.findall(text)) if w.startswith("test_")}
            self._used[stem] = words
        return self._used[stem]

    def walkers(self, tree: str) -> "set[str]":
        """Test files that could reach a file under `tree` without naming it:
        theirs, or a helper's they go through, mentions the tree, and theirs or
        a helper's walks folders or composes Swift names."""
        if tree in self._walkers:
            return self._walkers[tree]
        # Helpers are what a test can go through: the shared modules and
        # tools, and any test another one imports.
        helpers = {p.stem: _read(p)
                   for folder in ("tools", "host/tests")
                   for p in sorted((self.root / folder).glob("*.py"))}
        found = set()
        for name in self.tests:
            seen, todo = set(), [name[:-3]]
            while todo:
                stem = todo.pop()
                if stem not in seen and stem in helpers and stem not in PLUMBING:
                    seen.add(stem)
                    todo.extend(self._uses(stem, helpers[stem]))
            if (any(APP_TREES[tree].search(helpers[s]) for s in seen)
                    and any(REACHES.search(helpers[s]) for s in seen)):
                found.add(name)
        self._walkers[tree] = found
        return found

    def importing_test(self, filename: str) -> "set[str]":
        """Test files that import another test file (its fixtures)."""
        stem = re.escape(filename[:-3])
        pattern = re.compile(
            r"^[ \t]*(?:from[ \t]+(?:tests\.|\.)?%s[ \t]+import\b"
            r"|(?:from[ \t]+tests[ \t]+)?import[ \t]+[^\n]*\b%s\b)" % (stem, stem), re.M)
        return {name for name, text in self.tests.items() if pattern.search(text)}


# --- the registries -------------------------------------------------------

def _literal(node: ast.AST) -> bool:
    """A value that is data: nothing in it runs code of this project's."""
    if isinstance(node, (ast.Constant, ast.Name)):
        return True
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(_literal(e) for e in node.elts)
    if isinstance(node, ast.Dict):
        return all(k is not None and _literal(k) for k in node.keys) and all(map(_literal, node.values))
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _literal(node.left) and _literal(node.right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id in ("frozenset", "set", "tuple") and not node.keywords:
        return all(map(_literal, node.args))
    return False


def _split_registry(source: str, names: "tuple[str, ...]") -> "tuple[str, collections.Counter]":
    """(the module with the named literals emptied, each `(literal, string)`
    in them), so a name moved between two lists counts as gone and as new."""
    tree = ast.parse(source)
    strings = collections.Counter()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        else:
            continue
        listed = [t.id for t in targets if isinstance(t, ast.Name) and t.id in names]
        if not listed:
            continue
        if not _literal(node.value):
            continue
        for inner in ast.walk(node.value):
            if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                strings[(listed[0], inner.value)] += 1
        node.value = ast.Constant(value=None)
    return ast.dump(tree), strings


def registry_pick(tree: Tree, head: str, status: str, path: str) -> "set[str]":
    """The files a registry's changed entries name; `Unsure` with the files
    that import or name it for anything else that changed in it."""
    names = REGISTRIES[path]
    if status == "A":
        raise Unsure("%s is new" % path, _naming_shared(tree, path))
    before = _git(tree.root, "show", "%s:%s" % (head, path))
    old_code, old = _split_registry(before, names)
    new_code, new = _split_registry(_read(tree.root / path), names)
    if old_code != new_code:
        raise Unsure("%s changed beyond its list entries" % path, _naming_shared(tree, path))
    moved = (old - new) + (new - old)
    picked = {s.split("::", 1)[0].rsplit("/", 1)[-1] for _, s in moved}
    if path.endswith("ui_counts.py") and _read(tree.root / path) != before:
        # Its keys name screens, not tests: the files that read the table.
        picked |= {n for n, text in tree.tests.items() if "ui_counts" in text}
    return picked & set(tree.tests)


# --- the rules, first match wins -------------------------------------------

def _config(path: str) -> bool:
    return (path in ("host/pytest.ini", "host/conftest.py", "host/setup.py", "host/build.sh")
            or re.match(r"host/requirements[^/]*\Z", path) is not None
            or path.rsplit("/", 1)[-1] == "ruff.toml")


def _naming_shared(tree: Tree, path: str) -> "set[str]":
    """Test files that import or name a shared file, and for one under
    `fixtures/<folder>/` those that name the folder."""
    picked = tree.naming(path)
    base = path.rsplit("/", 1)[-1]
    if base.endswith(".py"):
        picked |= tree.importing_test(base)
    folder = re.match(r"host/tests/fixtures/([^/]+)/", path)
    if folder:
        word = re.compile(r"(?<![\w.-])%s(?![\w.-])" % re.escape(folder.group(1)))
        picked |= {n for n, text in tree.tests.items() if word.search(text)}
    return picked


def _own_tests(tree: Tree, module: str) -> "set[str]":
    return {n for n in tree.tests
            if n == "test_%s.py" % module or n.startswith("test_%s_" % module)}


def module_pick(tree: Tree, package: str, module: str, changed_tests: "set[str]") -> "tuple[set, str]":
    named = _own_tests(tree, module)
    direct = {n for n in tree.tests if tree.test_reaches(n, package, module)}
    if len(direct) <= WIDE:
        picked = named | direct
        if not picked:
            raise Unsure("no test imports or names %s/%s.py" % (package, module), changed_tests)
        return picked, "%d test file(s) import or name it" % len(direct)
    candidates = named | changed_tests
    through = [(package, module)] + sorted(tree.importers(package, module))
    if not any(tree.test_reaches(n, p, m) for n in candidates for p, m in through):
        raise Unsure("%s/%s.py is read by %d test files and no test of its own or of this "
                     "change reaches it" % (package, module, len(direct)), candidates)
    return candidates, "read by %d test files: its own and the change's tests" % len(direct)


# --- the changed pieces' names ------------------------------------------------

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.M)


def _changed_lines(tree: Tree, head: str, path: str) -> "tuple[set, set]":
    """The line numbers `path` lost (in `head`'s copy) and gained."""
    old, new = set(), set()
    diff = _git(tree.root, "diff", "-U0", "--no-ext-diff", "--no-textconv", head, "--", path)
    for a, b, c, d in _HUNK.findall(diff):
        old.update(range(int(a), int(a) + int(b or 1)))
        new.update(range(int(c), int(c) + int(d or 1)))
    return old, new


def _functions(module: ast.AST) -> "list[tuple[int, int, str, ast.AST]]":
    """`(first line, last line, name, node)` of every function, decorators in."""
    return [(min([n.lineno] + [d.lineno for d in n.decorator_list]), n.end_lineno, n.name, n)
            for n in ast.walk(module) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _holding(module: ast.Module, lines: "set[int]") -> "set[str]":
    """The innermost function, or the top-level constant, holding each line."""
    functions = _functions(module)
    constants = []
    for node in module.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            constants += [(node.lineno, node.end_lineno, t.id)
                          for t in targets if isinstance(t, ast.Name)]
    found = set()
    for line in lines:
        inside = [(end - start, name) for start, end, name, _ in functions if start <= line <= end]
        if inside:
            found.add(min(inside)[1])
        else:
            found |= {name for start, end, name in constants if start <= line <= end}
    return found


def _callers(module: ast.Module, names: "set[str]") -> "set[str]":
    """The functions of `module` that call one of `names` by name."""
    found = set()
    for _start, _end, name, node in _functions(module):
        for inner in ast.walk(node):
            if isinstance(inner, ast.Call):
                called = getattr(inner.func, "id", None) or getattr(inner.func, "attr", None)
                if called in names:
                    found.add(name)
                    break
    return found


def named_pick(tree: Tree, head: str, path: str) -> "set[str]":
    """The test files that say the name of a changed function or constant of
    the module at `path`, or of a function there that calls one. A test can
    reach the piece through another module and never name this one."""
    old_lines, new_lines = _changed_lines(tree, head, path)
    new = ast.parse(_read(tree.root / path))
    names = _holding(new, new_lines)
    if old_lines:
        names |= _holding(ast.parse(_git(tree.root, "show", "%s:%s" % (head, path))), old_lines)
    names |= _callers(new, names)
    picked = set()
    for name in names:
        if name.startswith("__") and name.endswith("__"):
            continue
        word = re.compile(r"(?<!\w)%s(?!\w)" % re.escape(name))
        says = {test for test, text in tree.tests.items() if word.search(text)}
        if 1 <= len(says) <= NAMED:
            picked |= says
    return picked


def _source_pick(tree: Tree, head: str, status: str, path: str, package: str,
                 module: str, changed_tests: "set[str]") -> "tuple[set, str, str | None]":
    """The pick for a changed module of a package."""
    unsure = None
    try:
        picked, reason = module_pick(tree, package, module, changed_tests)
    except Unsure as exc:
        picked, reason, unsure = set(exc.picked), "what can be named", str(exc)
    if status == "M":
        try:
            named = named_pick(tree, head, path) - picked
        except SyntaxError:
            picked |= _own_tests(tree, module) | changed_tests
            return picked, reason, unsure or "%s does not parse" % path
        if named:
            picked = picked | named
            reason += "; %d file(s) more say a changed name" % len(named)
    return picked, reason, unsure


def _deleted_pick(tree: Tree, path: str) -> "set[str]":
    """The tests that name a file that is gone, and import it if it was code."""
    picked = tree.naming(path)
    test = TEST_FILE.match(path)
    if test:
        picked |= tree.importing_test(test.group(1))
    module = re.match(r"host/(dark_army_daemon|dark_army_menubar)/(\w+)\.py\Z", path)
    if module:
        picked |= {n for n in tree.tests if tree.test_reaches(n, *module.groups())}
    return picked & set(tree.tests)


def path_pick(tree: Tree, head: str, status: str, path: str,
              changed_tests: "set[str]") -> "tuple[set, str, str | None]":
    """`(test files, why, why unsure or None)` for one changed path."""
    base = path.rsplit("/", 1)[-1]
    if status == "D":
        return (_deleted_pick(tree, path), "what names the deleted file",
                "a file was deleted (%s)" % path)
    if base == "gate.sh" or path == "tools/touched_tests.py":
        return (tree.naming(path), "what names it",
                "the gate or the picker itself changed (%s)" % path)
    test = TEST_FILE.match(path)
    if test:
        name = test.group(1)
        return {name} | tree.importing_test(name), "a test file", None
    if path in REGISTRIES:
        try:
            return (registry_pick(tree, head, status, path),
                    "a test registry: only its entries changed", None)
        except Unsure as exc:
            return set(exc.picked), "what imports or names it", str(exc)
    if path.startswith("host/tests/"):
        return (_naming_shared(tree, path), "what names it",
                "a shared test file changed (%s)" % path)
    if _config(path):
        return (tree.naming(path), "what names it",
                "a build or test configuration changed (%s)" % path)
    module = re.match(r"host/(dark_army_daemon|dark_army_menubar)/(\w+)\.py\Z", path)
    if module:
        package, name = module.group(1), module.group(2)
        if name in ("__init__", "__main__"):
            return (tree.naming(path), "what names it",
                    "a package entry point changed (%s/%s.py)" % (package, name))
        return _source_pick(tree, head, status, path, package, name, changed_tests)
    # A file no test names is not a file no test reads: tests compose names
    # and glob folders. In an app's tree the tests that can do that are
    # picked beside the naming ones; anywhere else nobody naming it is unsure.
    naming = tree.naming(path)
    for folder in APP_TREES:
        if path.startswith(folder):
            walkers = tree.walkers(folder)
            if not walkers:
                return (naming, "%d test file(s) name it" % len(naming),
                        "no test names %s and none walks %s" % (path, folder) if not naming
                        else "no test walks %s" % folder)
            return (naming | walkers,
                    "%d test file(s) name it, %d walk %s" % (len(naming), len(walkers), folder), None)
    if path.startswith("host/dark_army_menubar/agent_pack/"):
        # The pack's own tests walk the template rather than naming a file.
        naming |= {n for n in tree.tests if n.startswith("test_agent_pack_")}
    if not naming:
        return naming, "no test names it", "no test names %s" % path
    return naming, "%d test file(s) name it" % len(naming), None


def red_files(scratch: Path, tree: Tree) -> "set[str]":
    """The files of the ids red in the newest red pytest row of the ledger."""
    found = []
    try:
        lines = _read(scratch / "ship-attempts.json").splitlines()
    except FileNotFoundError:
        return set()
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or not str(row.get("gate", "")).startswith("pytest"):
            continue
        ids = row.get("all_failing_ids") or row.get("failing_ids")
        if row.get("exit") and ids:
            found = ids
    names = {str(i).split("::", 1)[0].rsplit("/", 1)[-1] for i in found}
    return names & set(tree.tests)


def _registry(root: Path, module: str):
    """A registry under `host/tests/` of the checkout, loaded in a package of
    its own so no other `tests` package is picked up."""
    sys.dont_write_bytecode = True
    name = "_touched_guard"
    for loaded in [m for m in sys.modules if m == name or m.startswith(name + ".")]:
        del sys.modules[loaded]
    package = types.ModuleType(name)
    package.__path__ = [str(root / "host/tests")]
    sys.modules[name] = package
    return importlib.import_module(name + "." + module)


def asleep(root: Path, head: str) -> "list[str]":
    """The test tools' own test files that nothing changed since `head` wakes;
    none in a checkout older than the list."""
    if not (root / "host/tests/tooling_tier.py").is_file():
        return []
    return _registry(root, "tooling_tier").asleep([p for _, p in changes(root, head)])


def guard_entries(root: Path) -> "list[str]":
    """`guard_tier.guard_entries()` of the checkout."""
    entries = _registry(root, "guard_tier").guard_entries()
    if not entries:
        raise Full("the guard set is empty")
    return list(entries)


def _reached(tree: Tree, name: str) -> "set[tuple[str, str]]":
    """The app modules a test file imports or names, itself or through a
    shared test module, and what those import."""
    folder = tree.root / "host/tests"
    seen, todo, direct = set(), [name[:-3]], set()
    while todo:
        stem = todo.pop()
        path = folder / (stem + ".py")
        if stem in seen or stem in PLUMBING or not path.is_file():
            continue
        seen.add(stem)
        text = tree.tests.get(stem + ".py") or _read(path)
        todo.extend(tree._uses(stem, text))
        direct |= tree.imports("t:%s.py" % stem, text)
        said = set(LOADED.findall(text))
        direct |= {key for key in tree.modules if key[1] in said}
    found = set(direct)
    for key in direct & set(tree.modules):
        found |= tree.imports("m:%s.%s" % key, tree.modules[key], own=key[0])
    return found


def affected_guard(tree: Tree, changed: "list[tuple[str, str]]", files: "set[str]",
                   idle: "set[str]") -> "list[str]":
    """The guard entries this change can affect: the cheap checks over the
    whole tree that are not `idle`, a byte pin when an app's tree changed, and any entry whose
    file is picked or reaches a changed module."""
    registry = _registry(tree.root, "guard_tier")
    entries = guard_entries(tree.root)
    if not (hasattr(registry, "REPO_WIDE") and hasattr(registry, "SAFETY")):
        return entries  # a list of another shape: all of it
    always = registry.REPO_WIDE - getattr(registry, "NARROW", frozenset())
    apps = any(path.startswith(tuple(APP_TREES)) for _, path in changed)
    modules = {m.groups() for _, p in changed
               for m in [re.match(r"host/(dark_army_daemon|dark_army_menubar)/(\w+)\.py\Z", p)] if m}
    kept = []
    for entry in entries:
        name = entry.split("::", 1)[0].rsplit("/", 1)[-1]
        if (name in always - idle or name in files
                or apps and name not in registry.SAFETY | registry.REPO_WIDE
                or modules and modules & _reached(tree, name)):
            kept.append(entry)
    return kept


def _entries(guard: "list[str]", files: "set[str]") -> "list[str]":
    wanted = set(guard) | {"tests/" + f for f in files}
    out = sorted(e for e in wanted if "::" not in e or e.split("::", 1)[0] not in wanted)
    if any(e.split() != [e] for e in out):
        raise Full("a test path holds a space")
    return out


def _over_half(tree: Tree, entries: "list[str]") -> "tuple[bool, int]":
    run = {e.split("::", 1)[0] for e in entries}
    return len(run) * 2 > len(tree.tests), len(run)


def pick(root: Path, scratch: Path, whole_run_follows: bool = False) -> "tuple[str, list[str], str]":
    """(first line, why and unsure lines, argv). The whole guard set unless
    the whole suite runs on the merge commit after this."""
    why = []
    try:
        head = baseline_head(root, scratch)
        changed = changes(root, head)
        tree = Tree(root)
        changed_tests = {m.group(1) for _, p in changed for m in [TEST_FILE.match(p)] if m} & set(tree.tests)
        files = set()
        doubt = False
        for status, path in changed:
            picked, reason, unsure = path_pick(tree, head, status, path, changed_tests)
            why.append("why: %s — %s" % (path, reason))
            if unsure:
                doubt = doubt or not path.endswith(".md")
                why.append("unsure: %s — %s" % (path, unsure))
            files |= picked
        red = red_files(scratch, tree)
        if red:
            why.append("why: red in the newest red pytest run — %s" % " ".join(sorted(red)))
        # The test tools' own tests walk both apps, so an app file picks them all.
        idle = set(asleep(root, head)) - changed_tests
        files -= idle
        files |= red
        idle -= red
        guard = affected_guard(tree, changed, files, idle) if whole_run_follows and not doubt \
            else guard_entries(root)
        entries = _entries(guard, files)
        over, count = _over_half(tree, entries)
        if over:
            why.append("unsure: (the whole change) — more than half of all test files are "
                       "picked (%d of %d), cut to the change's own tests" % (count, len(tree.tests)))
            own = set(changed_tests) | red
            for _, path in changed:
                module = re.match(r"host/(?:dark_army_daemon|dark_army_menubar)/(\w+)\.py\Z", path)
                if module:
                    own |= _own_tests(tree, module.group(1))
            entries = _entries(guard, own)
            if _over_half(tree, entries)[0]:
                entries = _entries(guard, red)
        extra = [e for e in entries if e not in set(guard)]
        return ("TOUCHED: %d files + guard" % len(extra), why,
                SMALL_ARGV + " " + " ".join(entries))
    except Full as exc:
        return "TOUCHED: full — %s" % exc, why, FULL_ARGV
    except Exception as exc:  # unsure runs more, whatever went wrong
        return ("TOUCHED: full — the picker failed (%s: %s)"
                % (exc.__class__.__name__, " ".join(str(exc).split())[:200]), why, FULL_ARGV)


def guard_only(root: Path) -> "tuple[str, list[str], str]":
    try:
        entries = _entries(guard_entries(root), set())
        return "GUARD: %d entries" % len(entries), [], SMALL_ARGV + " " + " ".join(entries)
    except Exception as exc:
        return ("TOUCHED: full — the guard set cannot be read (%s: %s)"
                % (exc.__class__.__name__, " ".join(str(exc).split())[:200]), [], FULL_ARGV)


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(prog="touched_tests.py",
                                     description="Which tests does this change touch?")
    parser.add_argument("--root", required=True)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--guard", action="store_true", help="the guard set alone")
    parser.add_argument("--asleep", action="store_true",
                        help="the tests of the test tools this change does not wake")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.asleep:
        try:
            print(" ".join(asleep(root, baseline_head(root, Path(args.scratch)))))
        except Exception:  # a doubt leaves nothing out
            print("")
        return 0
    first, why, run = guard_only(root) if args.guard else pick(
        root, Path(args.scratch), whole_run_follows=True)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("\n".join([first] + why + ["argv: " + run]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
