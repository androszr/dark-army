"""The static half of the Swift-pin audit: which tests read the apps' Swift.

Shared by `tests/conftest.py` (the `swift_pin` marker, applied per test) and
`tools/swift_pin_audit.py` (the report). Stdlib only, `ast` only: it never
imports the module it judges and never runs a test.

Not a test module (no `test_` prefix), so pytest never collects it. Its own
tests are `test_swift_pin_audit.py`.

**The rule.** A module-level name *reaches* app source when its definition
holds a string naming a Swift or project file (`.swift`, `.pbxproj`,
`panel/Sources`, `ios/` …), a path built from the app folders, or a name that
itself reaches; an import reaches when it names a helper that reads Swift
(`tests.swift_source`, `tests.xcode_project`, `tests.swift_build`,
`tests.ui_counts`) or a definition in another test module that reaches. A test
reads the apps' Swift when its body, decorators, defaults or fixture
parameters reach. Comments are not in the syntax tree, so a `.swift` named
only in a comment is not a reader, and a docstring is never a path.

`reads()` answers `True`, `False` or `None` — *cannot tell* (a class with
bases, a dynamically generated test, `getfixturevalue`, a file that does not
parse). The caller treats `None` as a reader.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

#: A string constant that names an app source file or folder.
SWIFT_TEXT = re.compile(
    r"\.swift\b|\.pbxproj\b|panel/(?:Sources|Tests)|\bios/|\bBobPhone(?:Tests)?/"
    r"|\bBobPanel(?:Tests)?/")

#: A path segment that, joined onto a root, names an app folder.
SWIFT_SEGMENTS = frozenset({
    "ios", "panel", "Sources", "BobPhone", "BobPanel", "BobPhoneTests",
    "BobPanelTests", "BobPhoneWidget", "BobFleetWidget"})

#: Test helpers that read Swift by construction, by module name.
READ_HELPERS = frozenset({
    "swift_source", "xcode_project", "swift_build", "ui_counts"})
#: Helpers that byte-pin a Swift block against another copy.
BYTE_PIN_HELPERS = frozenset({"swift_source"})
#: Helpers whose tests compile or run Swift.
RUN_HELPERS = frozenset({"swift_build"})
#: Helpers behind the deliberate UI-count table.
COUNT_HELPERS = frozenset({"ui_counts"})

_JOIN_CALLS = frozenset({"join", "joinpath"})

#: The audit's own machinery names app folders in patterns and registries but
#: opens none of them: a test importing these is not a reader by that import.
AUDIT_MODULES = frozenset({
    "swift_pin_static", "swift_pin_keep", "swift_pin_trace"})

#: Tests that read app source through product code or a generator, so no path
#: appears in the test itself. Found by `tools/swift_pin_audit.py check-marker`
#: against a traced run, each named once: file name -> the test functions (every
#: case of a parametrised one), or `None` where the whole module reads through
#: one cached helper whose first caller alone would show in a trace.
INDIRECT_READERS: dict[str, frozenset[str] | None] = {
    "test_design_system.py": frozenset({
        "test_native_token_copies_match_generated_outputs"}),
    "test_product_name.py": None,
    "test_release_version.py": frozenset({
        "test_the_real_checkout_passes_the_gate_when_untagged_is_allowed",
        "test_the_real_phone_project_declares_one_marketing_version"}),
    "test_supported_versions.py": frozenset({
        "test_the_matched_pair_has_one_source_of_truth",
        "test_the_phone_declares_exactly_one_version_and_the_document_names_it"}),
}


def _is_docstring(node: ast.AST, parent: ast.AST | None) -> bool:
    return (isinstance(node, ast.Constant) and isinstance(node.value, str)
            and isinstance(parent, ast.Expr))


def _own_nodes(root: ast.AST):
    """Every node under `root` with its parent, docstrings skipped."""
    stack: list[tuple[ast.AST, ast.AST | None]] = [(root, None)]
    while stack:
        node, parent = stack.pop()
        if _is_docstring(node, parent):
            continue
        yield node, parent
        for child in ast.iter_child_nodes(node):
            stack.append((child, node))


def _names_swift(node: ast.AST, parent: ast.AST | None) -> bool:
    """True when this one node names an app folder or file."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if SWIFT_TEXT.search(node.value):
            return True
        # `ROOT / "ios" / "BobPhone"` and `os.path.join(root, "panel", …)`
        if (node.value in SWIFT_SEGMENTS
                and isinstance(parent, ast.BinOp)
                and isinstance(parent.op, ast.Div)):
            return True
        if (node.value in SWIFT_SEGMENTS and isinstance(parent, ast.Call)):
            fn = parent.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            return name in _JOIN_CALLS
    return False


class _Facts:
    """What one module defines and what each definition touches."""

    def __init__(self, path: Path, root: Path | None, loader):
        self.path = path
        self.root = root
        self.loader = loader
        self.tree: ast.Module | None = None
        self.defs: dict[str, ast.AST] = {}
        self.imports: dict[str, tuple[str, str | None]] = {}
        self.classes: dict[str, ast.ClassDef] = {}
        self.autouse: list[str] = []
        self.dynamic = False
        self._memo: dict[tuple[str, str], bool | None] = {}
        try:
            self.tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            self.tree = None
            return
        for stmt in self.tree.body:
            self._index(stmt)

    def _index(self, stmt: ast.stmt) -> None:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.defs[stmt.name] = stmt
            text = " ".join(ast.unparse(d) for d in stmt.decorator_list)
            if "fixture" in text and "autouse=True" in text:
                self.autouse.append(stmt.name)
            if stmt.name == "pytest_generate_tests":
                self.dynamic = True
        elif isinstance(stmt, ast.ClassDef):
            self.defs[stmt.name] = stmt
            self.classes[stmt.name] = stmt
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = (stmt.targets if isinstance(stmt, ast.Assign)
                       else [stmt.target])
            for target in targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name):
                        self.defs[sub.id] = stmt
        elif isinstance(stmt, ast.ImportFrom):
            module = stmt.module or ""
            for alias in stmt.names:
                self.imports[alias.asname or alias.name] = (module, alias.name)
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                bound = alias.asname or alias.name.split(".")[0]
                self.imports[bound] = (alias.name, None)
        elif isinstance(stmt, (ast.If, ast.Try, ast.With, ast.For)):
            for child in ast.iter_child_nodes(stmt):
                if isinstance(child, ast.stmt):
                    self._index(child)

    # ---- the three questions: reads, runs, byte-pins ----------------------

    def name_flag(self, name: str, flavor: str, seen: frozenset) -> bool:
        """Does the module-level `name` reach the `flavor` of Swift use?"""
        key = (name, flavor)
        guard = (str(self.path), name, flavor)
        if guard in seen:
            return False
        if key in self._memo:
            return bool(self._memo[key])
        seen = seen | {guard}
        result = False
        if name in self.imports:
            result = self._import_flag(name, flavor, seen)
        elif name in self.defs:
            result = self.node_flag(self.defs[name], flavor, seen)
        self._memo[key] = result
        return result

    def _import_flag(self, name: str, flavor: str, seen: frozenset) -> bool:
        module, attr = self.imports[name]
        tail = module.split(".")[-1]
        helpers = _helpers(flavor)
        if tail in helpers or (attr in helpers):
            return True
        return self._foreign_flag(module, attr, flavor, seen)

    def _foreign_flag(self, module: str, attr: str | None, flavor: str,
                      seen: frozenset) -> bool:
        if self.root is None:
            return False
        parts = module.split(".")
        if parts[0] != "tests":
            return False
        target_name = parts[1] if len(parts) > 1 else attr
        if target_name is None or target_name in AUDIT_MODULES:
            return False
        target = self.root / f"{target_name}.py"
        if not target.is_file() or target == self.path:
            return False
        other = self.loader(target)
        if other.tree is None:
            return False
        if len(parts) > 1 and attr and attr in (other.defs.keys() | other.imports.keys()):
            return other.name_flag(attr, flavor, seen)
        return other.module_flag(flavor, seen)

    def module_flag(self, flavor: str, seen: frozenset) -> bool:
        return any(self.name_flag(n, flavor, seen)
                   for n in list(self.defs) + list(self.imports))

    def node_flag(self, node: ast.AST, flavor: str, seen: frozenset) -> bool:
        """Does anything inside `node` reach the flavor, by text or by name?"""
        for sub, parent in _own_nodes(node):
            if flavor == "reads" and _names_swift(sub, parent):
                return True
            if isinstance(sub, ast.Name):
                if self.name_flag(sub.id, flavor, seen):
                    return True
            elif isinstance(sub, ast.arg):
                if self.name_flag(sub.arg, flavor, seen):
                    return True
            elif isinstance(sub, ast.Attribute):
                base = sub.value
                if isinstance(base, ast.Name) and base.id in self.imports:
                    module, attr = self.imports[base.id]
                    if attr is None and module.split(".")[-1] in _helpers(flavor):
                        return True
        return False


def _helpers(flavor: str) -> frozenset:
    return {"reads": READ_HELPERS, "runs": RUN_HELPERS,
            "bytepin": BYTE_PIN_HELPERS, "counts": COUNT_HELPERS}[flavor]


class Analyser:
    """One analyser per tests folder; parses each module once."""

    def __init__(self, tests_root: Path):
        self.root = Path(tests_root)
        self._cache: dict[Path, _Facts] = {}
        self._conftest: _Facts | None = None

    def _load(self, path: Path) -> _Facts:
        path = Path(path)
        facts = self._cache.get(path)
        if facts is None:
            facts = self._cache[path] = _Facts(path, self.root, self._load)
        return facts

    def _conf(self) -> _Facts | None:
        if self._conftest is None:
            path = self.root / "conftest.py"
            if path.is_file():
                self._conftest = self._load(path)
        return self._conftest

    def _test_node(self, facts: _Facts, name: str, cls: str | None):
        """(node, extra-nodes-the-test-also-inherits) or None."""
        if cls is None:
            node = facts.defs.get(name)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node, []
            return None
        klass = facts.classes.get(cls)
        if klass is None or klass.bases or klass.keywords:
            return None
        method = None
        extra: list[ast.AST] = []
        for stmt in klass.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if stmt.name == name:
                    method = stmt
                elif (stmt.name.startswith("setup") or any(
                        "fixture" in ast.unparse(d) for d in stmt.decorator_list)):
                    extra.append(stmt)
            else:
                extra.append(stmt)
        if method is None:
            return None
        return method, extra

    def flag(self, path: Path, name: str, cls: str | None = None,
             flavor: str = "reads") -> bool | None:
        """Does the test `name` (in class `cls`) in `path` touch `flavor`?

        `True` / `False`, or `None` where the rule cannot tell.
        """
        facts = self._load(Path(path))
        if facts.tree is None:
            return None
        if flavor == "reads" and Path(path).name in INDIRECT_READERS:
            listed = INDIRECT_READERS[Path(path).name]
            if listed is None or name in listed:
                return True
        found = self._test_node(facts, name, cls)
        if found is None:
            return None
        node, extra = found
        if any(isinstance(sub, ast.Attribute) and sub.attr == "getfixturevalue"
               for sub in ast.walk(node)):
            return None
        seen: frozenset = frozenset()
        if facts.node_flag(node, flavor, seen):
            return True
        if any(facts.node_flag(e, flavor, seen) for e in extra):
            return True
        if any(facts.name_flag(a, flavor, seen) for a in facts.autouse):
            return True
        if facts.dynamic and facts.name_flag("pytest_generate_tests", flavor, seen):
            return True
        conf = self._conf()
        if conf is not None and facts is not conf:
            for arg in node.args.args + node.args.kwonlyargs:
                if arg.arg not in facts.defs and arg.arg not in facts.imports:
                    if conf.name_flag(arg.arg, flavor, seen):
                        return True
        return False

    def reads(self, path, name, cls=None):
        return self.flag(path, name, cls, "reads")

    def runs_swift(self, path, name, cls=None):
        return self.flag(path, name, cls, "runs")

    def byte_pins(self, path, name, cls=None):
        return self.flag(path, name, cls, "bytepin")

    def uses_counts(self, path, name, cls=None):
        return self.flag(path, name, cls, "counts")

    def module_reads(self, path: Path) -> bool | None:
        """Does the module touch Swift anywhere at its top level?"""
        facts = self._load(Path(path))
        if facts.tree is None:
            return None
        return facts.module_flag("reads", frozenset())


def test_ids_of(path: Path) -> list[tuple[str | None, str]]:
    """Every `test_*` function (and class method) in `path`, for a caller
    that wants the whole file's list without collecting it."""
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return []
    out: list[tuple[str | None, str]] = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and stmt.name.startswith("test"):
            out.append((None, stmt.name))
        elif isinstance(stmt, ast.ClassDef) and stmt.name.startswith("Test"):
            for sub in stmt.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        and sub.name.startswith("test"):
                    out.append((stmt.name, sub.name))
    return out
