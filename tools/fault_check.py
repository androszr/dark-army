#!/usr/bin/env python3
"""fault_check.py: plant small mistakes in sealed copies and see which tests notice.

    python3 tools/fault_check.py clean [--protected] [--commit SHA]
    python3 tools/fault_check.py record [--commit SHA]
    python3 tools/fault_check.py baseline [--rebuild] [--commit SHA]
    python3 tools/fault_check.py plan --sample guide|blind --card NN --count N \\
        --seed S [--kinds code,data,...]
    python3 tools/fault_check.py run [--card NN] [--sample guide|blind]
    python3 tools/fault_check.py judge --card NN [--list FILE ...] [--union]
    python3 tools/fault_check.py confirm --card NN
    python3 tools/fault_check.py report --check --card NN
    python3 tools/fault_check.py trial --count 40 --seed 7

Every copy is a ``fault_box`` box and nothing runs outside one. Anything that
runs tests goes through ``suite_lock.py`` in portions that end themselves
within 13 minutes; each portion proves the seal first, and a stopped run
carries on where it was. Data lives in ``~/.dark-army/test-quality/``, written
by this process only, never from inside a box.

The contract is ``docs/machine-load.md``, *The sealed fault check*.
"""

from __future__ import annotations

import argparse
import ast
import collections
import fcntl
import functools
import hashlib
import importlib.util
import json
import os
import queue
import random
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent


def _load(name):
    full = "dark_army_fault_check_" + name
    if full not in sys.modules:
        spec = importlib.util.spec_from_file_location(full, str(HERE / (name + ".py")))
        module = importlib.util.module_from_spec(spec)
        sys.modules[full] = module
        spec.loader.exec_module(module)
    return sys.modules[full]


fault_box = _load("fault_box")

DATA = Path(os.path.expanduser("~/.dark-army/test-quality"))
PRODUCT = ("host/dark_army_daemon/", "host/dark_army_menubar/", "tools/",
           ".claude/skills/")
NOT_PRODUCT = ("host/dark_army_menubar/agent_pack/",)

#: A portion starts nothing new after this, and nothing may run past `HARD`
#: (one turn stays under a quarter of an hour; the queue ends a run at 1200 s).
PORTION = 780.0
HARD = 870.0
MORE = 3
SEAL = 2
WORKERS = 6
CHUNKS = 6
SUITE_WORKERS = 8
#: Planning reads the whole record; it starts only early in a portion.
PLAN_BEFORE = 480.0
#: After this many hung tests one fault stops running the rest: each costs a
#: whole time-out, and a test that did not run is never said to have noticed.
MOST_HANGS = 3
#: A fault whose tests cost more than this runs against the cheapest of them.
FAULT_SECONDS = 60.0
CONTROL_BATCH = 60.0
#: Over this share of faults set aside, the baseline is too old to judge by.
TOO_OLD = 0.25

#: `confirm`: every test that ran a fault was removed or renamed.
GONE = "its tests are gone"

#: `report --check`: what a result must hold.
NEED_BLIND = 1000
NEED_PROTECTED = 200
NEED_DATA = 200
MOST_LOST = 0.01

CODE_KINDS = ("compare", "andor", "not", "cond", "bool", "number", "drop", "return")
PATTERN_KINDS = ("alternative", "quantifier", "class", "anchor")
TABLE_KINDS = ("entry",)
DATA_KINDS = PATTERN_KINDS + TABLE_KINDS
KIND_GROUPS = {"code": CODE_KINDS, "pattern": PATTERN_KINDS,
               "table": TABLE_KINDS, "data": DATA_KINDS}


class Stop(RuntimeError):
    """The check cannot go on; the message says why."""


# --- files of our own -------------------------------------------------------------

def private_dir(path):
    """``path`` and every missing parent, for this user only."""
    path = Path(path)
    if not path.is_dir():
        private_dir(path.parent)
        path.mkdir(mode=0o700, exist_ok=True)


#: Held until the process ends: folder lock path -> descriptor.
_CLAIMS = {}


def claim(folder):
    """One command at a time on a tree's results: a second would forget or
    overwrite what the first is queued to read."""
    private_dir(folder)
    path = str(folder / "lock")
    if path in _CLAIMS:
        return
    handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(handle)
        raise Stop("another fault_check command is working on this tree; "
                   "wait for it to finish")
    _CLAIMS[path] = handle


def write_atomic(path, text, mode=0o600):
    path = Path(path)
    temporary = path.with_name(".%s.%d" % (path.name, os.getpid()))
    fd = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(str(temporary), str(path))


def write_json(path, value, mode=0o600):
    write_atomic(path, json.dumps(value, indent=1, sort_keys=True) + "\n", mode)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def add_line(path, row):
    """One line per finished thing. A broken last line is closed first, so it
    never swallows the next."""
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        size = os.fstat(fd).st_size
        lead = b"\n" if size and os.pread(fd, 1, size - 1) != b"\n" else b""
        os.write(fd, lead + json.dumps(row, sort_keys=True).encode() + b"\n")
    finally:
        os.close(fd)


def read_lines(path):
    """Every whole line; a broken one is dropped, so its work is done again."""
    rows = []
    try:
        with open(path, "rb") as handle:
            for line in handle:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    except FileNotFoundError:
        pass
    return rows


# --- planting -----------------------------------------------------------------------

_SWAPPED = {ast.Lt: ">=", ast.LtE: ">", ast.Gt: "<=", ast.GtE: "<", ast.Eq: "!=",
            ast.NotEq: "==", ast.In: "not in", ast.NotIn: "in", ast.Is: "is not",
            ast.IsNot: "is"}
_RE_CALLS = ("compile", "match", "search", "fullmatch", "sub", "subn", "findall",
             "finditer", "split")


def _class_end(pattern, start):
    at = start + 1
    if pattern[at:at + 1] == "^":
        at += 1
    if pattern[at:at + 1] == "]":
        at += 1
    while at < len(pattern):
        if pattern[at] == "\\":
            at += 2
            continue
        if pattern[at] == "]":
            return at
        at += 1
    return -1


def pattern_changes(pattern):
    """``(kind, changed pattern)`` for one pattern: an alternative dropped, a
    quantifier or character class changed, an anchor dropped."""
    found = []

    def cut(kind, start, end, new=""):
        found.append((kind, pattern[:start] + new + pattern[end:]))

    groups = [{"from": 0, "bars": []}]
    closed = []
    at = 0
    while at < len(pattern):
        char = pattern[at]
        if char == "\\":
            letter = pattern[at + 1:at + 2]
            if letter in ("b", "A", "Z"):
                cut("anchor", at, at + 2)
            elif letter in ("d", "w", "s", "D", "W", "S"):
                cut("class", at + 1, at + 2, letter.swapcase())
            at += 2
            continue
        if char == "[":
            end = _class_end(pattern, at)
            if end < 0:
                break
            inside = pattern[at + 1:end]
            if inside.startswith("^"):
                cut("class", at + 1, at + 2)
            elif len(inside) > 1 and re.fullmatch(r"[A-Za-z0-9_ ,;:.!?'\"/=<>#@%&]+", inside):
                cut("class", at + 1, at + 2)
            else:
                cut("class", at + 1, at + 1, "^")
            at = end + 1
            continue
        if char == "(":
            start = at + 1
            if pattern[start:start + 1] == "?":
                # `(?:`, `(?=`, `(?<name>` and their kin are not quantifiers.
                head = re.match(r"\?(?:P<\w+>|P=\w+|<[=!]|[:=!>]|[aiLmsux-]+:?)?",
                                pattern[start:])
                start += head.end()
            groups.append({"from": start, "bars": []})
            at = start
            continue
        if char == ")" and len(groups) > 1:
            group = groups.pop()
            group["to"] = at
            closed.append(group)
        elif char == "|":
            groups[-1]["bars"].append(at)
        elif char in "^$":
            cut("anchor", at, at + 1)
        elif char in "*+?" and at:
            if pattern[at - 1] not in "*+?}" or pattern[at - 2:at - 1] == "\\":
                cut("quantifier", at, at + 1, {"*": "+", "+": "*", "?": ""}[char])
        elif char == "{":
            count = re.match(r"\{(\d*)(,?)(\d*)\}", pattern[at:])
            if count and (count.group(1) or count.group(3)):
                low, comma, high = count.groups()
                if high:
                    changed = "{%s%s%d}" % (low, comma, int(high) + 1)
                else:
                    changed = "{%d%s}" % (int(low) + 1, comma)
                cut("quantifier", at, at + count.end(), changed)
                at += count.end()
                continue
        at += 1
    for group in closed + [dict(groups[0], to=len(pattern))]:
        bars = group["bars"]
        if bars:
            edges = [group["from"] - 1] + bars + [group["to"]]
            for n in range(len(edges) - 1):
                if n == 0:
                    cut("alternative", group["from"], edges[1] + 1)
                else:
                    cut("alternative", edges[n], edges[n + 1])
    out, seen = [], {pattern}
    for kind, new in found:
        if new in seen:
            continue
        seen.add(new)
        try:
            re.compile(new)
        except (re.error, OverflowError, ValueError):
            continue
        out.append((kind, new))
    return out


def _pattern_constants(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        yield from _pattern_constants(node.left)
        yield from _pattern_constants(node.right)


def _changes_at(node, segment):
    """``(kind, node to replace, replacement text)`` at one syntax node."""
    out = []
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        out.append(("compare", node, "(%s %s %s)" % (
            segment(node.left), _SWAPPED[type(node.ops[0])],
            segment(node.comparators[0]))))
    elif isinstance(node, ast.BoolOp):
        joiner = " or " if isinstance(node.op, ast.And) else " and "
        out.append(("andor", node, "(%s)" % joiner.join(
            "(%s)" % segment(v) for v in node.values)))
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        out.append(("not", node, "bool(%s)" % segment(node.operand)))
    elif isinstance(node, (ast.If, ast.IfExp, ast.While)):
        out.append(("cond", node.test, "(not (%s))" % segment(node.test)))
    elif isinstance(node, ast.Return):
        if node.value is not None and segment(node.value) != "None":
            out.append(("return", node, "return None"))
    elif isinstance(node, ast.Constant) and type(node.value) is bool:
        out.append(("bool", node, str(not node.value)))
    elif isinstance(node, ast.Constant) and type(node.value) in (int, float):
        out.append(("number", node, repr(node.value + 1)))
    elif isinstance(node, ast.Expr) and isinstance(node.value, (ast.Call, ast.Await)):
        out.append(("drop", node, "pass"))
    elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
          and isinstance(node.func.value, ast.Name) and node.func.value.id == "re"
          and node.func.attr in _RE_CALLS and node.args
          and not re.search(r"\bre\.(VERBOSE|X)\b", segment(node))):
        for constant in _pattern_constants(node.args[0]):
            for kind, new in pattern_changes(constant.value):
                out.append((kind, constant, repr(new)))
    elif isinstance(node, (ast.Set, ast.List)) and len(node.elts) > 1:
        if isinstance(node, ast.Set) or isinstance(node.ctx, ast.Load):
            opening, closing = ("{", "}") if isinstance(node, ast.Set) else ("[", "]")
            parts = [segment(e) for e in node.elts]
            for n in range(len(parts)):
                out.append(("entry", node, opening + ", ".join(
                    parts[:n] + parts[n + 1:]) + closing))
    elif isinstance(node, ast.Dict) and len(node.keys) > 1:
        parts = ["**(%s)" % segment(v) if k is None
                 else "%s: %s" % (segment(k), segment(v))
                 for k, v in zip(node.keys, node.values)]
        for n in range(len(parts)):
            out.append(("entry", node, "{%s}" % ", ".join(parts[:n] + parts[n + 1:])))
    return out


def apply_change(source, span, new):
    """``source`` (bytes) with the bytes of ``span`` replaced."""
    first, column, last, end = span
    lines = source.split(b"\n")
    head = lines[first - 1][:column]
    tail = lines[last - 1][end:]
    return b"\n".join(lines[:first - 1] + [head + new.encode() + tail] + lines[last:])


def still_parses(source, fault):
    try:
        ast.parse(apply_change(source, fault["span"], fault["new"]))
    except (SyntaxError, ValueError):
        return False
    return True


def faults_in(source, check=True):
    """Every fault one file can take. ``source`` is bytes; each result still
    parses (``check=False`` leaves that to the caller: one parse per fault of a
    large file is minutes). ``name`` is set for a module or class constant (it runs at import,
    so no line record says who notices), ``function`` for code in a function."""
    text = source.decode("utf-8")
    tree = ast.parse(text)
    lines = source.split(b"\n")

    def segment(node):
        if node.lineno == node.end_lineno:
            return lines[node.lineno - 1][node.col_offset:node.end_col_offset].decode()
        parts = lines[node.lineno - 1:node.end_lineno]
        parts[-1] = parts[-1][:node.end_col_offset]
        parts[0] = parts[0][node.col_offset:]
        return b"\n".join(parts).decode()

    out = []

    def walk(node, function, qualname, name, statement):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            qualname = qualname + (node.name,)
            if not isinstance(node, ast.ClassDef):
                for child in node.body:
                    walk(child, node, qualname, None, child.lineno)
                return  # decorators and defaults run at import
            function = None
        if isinstance(node, ast.If) and function is None:
            guard = segment(node.test)
            if "__name__" in guard or "TYPE_CHECKING" in guard:
                return
        if isinstance(node, ast.stmt):
            statement = node.lineno
            if function is None:
                name = None
                targets = (node.targets if isinstance(node, ast.Assign)
                           else [node.target] if isinstance(node, ast.AnnAssign) else [])
                if (len(targets) == 1 and isinstance(targets[0], ast.Name)
                        and targets[0].id != "__all__"):
                    name = targets[0].id
        if function is not None or name is not None:
            for kind, target, new in _changes_at(node, segment):
                span = [target.lineno, target.col_offset,
                        target.end_lineno, target.end_col_offset]
                if check and not still_parses(source, {"span": span, "new": new}):
                    continue
                out.append({"kind": kind, "span": span, "new": new,
                            "line": target.lineno, "end": target.end_lineno,
                            "statement": statement,
                            "function": ".".join(qualname) if function else None,
                            "name": None if function else name})
        for field, value in ast.iter_fields(node):
            if field in ("annotation", "returns", "decorator_list"):
                continue
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    walk(child, function, qualname, name, statement)

    walk(tree, None, (), None, 1)
    return out


def is_product(path):
    return (path.startswith(PRODUCT) and path.endswith(".py")
            and not path.startswith(NOT_PRODUCT))


def definition(source, dotted):
    """The dump of the function (or module constant) named ``dotted``, or None."""
    try:
        node = _parsed(source)
    except (SyntaxError, ValueError):
        return None
    for part in dotted.split("."):
        for child in ast.iter_child_nodes(node):
            names = [getattr(child, "name", None)]
            if isinstance(child, ast.Assign):
                names = [t.id for t in child.targets if isinstance(t, ast.Name)]
            elif isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
                names = [child.target.id]
            if part in names:
                node = child
                break
        else:
            return None
    return ast.dump(node)


# --- choosing ----------------------------------------------------------------------

def load_record(path, unclean=()):
    """The line record as ``(ids, seconds, {(file, line): [test numbers]})``.
    The last row for an id wins; a test that is not clean is left out."""
    last = {}
    with open(path, "rb") as handle:
        for line in handle:
            try:
                row = json.loads(line)
                last[row["id"]] = row
            except (ValueError, KeyError):
                pass
    ids, seconds, covered = [], [], collections.defaultdict(list)
    for name in sorted(last):
        row = last[name]
        if row["outcome"] != "passed" or name in unclean:
            continue
        number = len(ids)
        ids.append(name)
        seconds.append(row["seconds"])
        for path_, found in row["lines"].items():
            for each in found:
                covered[(path_, each)].append(number)
    return ids, seconds, covered


def _names_in(source):
    """``{name: [line]}`` for every name and attribute a file reads."""
    found = collections.defaultdict(list)
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            found[node.id].append(node.lineno)
        elif isinstance(node, ast.Attribute):
            found[node.attr].append(node.lineno)
    return found


def cheapest(numbers, seconds, limit=FAULT_SECONDS):
    """The cheapest of ``numbers`` that fit in ``limit`` seconds, one at least."""
    chosen, total = [], 0.0
    for number in sorted(numbers, key=lambda n: (seconds[n], n)):
        if chosen and total + seconds[number] > limit:
            break
        chosen.append(number)
        total += seconds[number]
    return chosen, total


class Sampler:
    """Which faults can be planted, and which tests each one runs against."""

    def __init__(self, sources, tests, record):
        """``sources``: ``{product path: bytes}``; ``tests``: ``{"tests/x.py":
        bytes}``; ``record``: what ``load_record`` gave."""
        self.sources = sources
        self.ids, self.seconds, self.covered = record
        self.faults = collections.defaultdict(list)
        self.naming = collections.defaultdict(set)  # name -> product lines
        for path, source in sources.items():
            try:
                found = faults_in(source, check=False)
                for name, lines in _names_in(source).items():
                    self.naming[name].update((path, line) for line in lines)
            except (SyntaxError, ValueError, UnicodeDecodeError):
                continue
            for fault in found:
                self.faults[(path, fault["line"])].append(fault)
        by_file = collections.defaultdict(list)
        for number, name in enumerate(self.ids):
            by_file[name.split("::")[0]].append(number)
        # A test can read a constant without running one product line.
        self.test_naming = collections.defaultdict(set)
        for path, source in tests.items():
            try:
                tree = ast.parse(source)
            except (SyntaxError, ValueError):
                continue
            inside = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    used = {n.id if isinstance(n, ast.Name) else n.attr
                            for n in ast.walk(node)
                            if isinstance(n, (ast.Name, ast.Attribute))}
                    inside.update(id(n) for n in ast.walk(node))
                    numbers = [n for n in by_file.get(path, ())
                               if self.ids[n].split("[")[0].split("::")[-1] == node.name]
                    if not node.name.startswith("test"):
                        numbers = by_file.get(path, [])
                    for name in used:
                        self.test_naming[name].update(numbers)
            for node in ast.walk(tree):
                if id(node) not in inside and isinstance(node, (ast.Name, ast.Attribute)):
                    name = node.id if isinstance(node, ast.Name) else node.attr
                    self.test_naming[name].update(by_file.get(path, ()))

    def running(self, path, fault):
        """The numbers of the tests to run for ``fault``."""
        found = set()
        if fault["name"] is None:
            for line in range(fault["line"], fault["end"] + 1):
                found.update(self.covered.get((path, line), ()))
            if not found:
                found.update(self.covered.get((path, fault["statement"]), ()))
        else:
            for point in self.naming.get(fault["name"], ()):
                found.update(self.covered.get(point, ()))
            found.update(self.test_naming.get(fault["name"], ()))
        return found

    def sample(self, count, seed, kinds, taken=(), now=None, data_share=0.0):
        """Up to ``count`` faults, one per line, drawn by ``seed``. ``now`` maps
        a path to the working tree's bytes: a fault whose function or constant
        differs there is set aside and counted."""
        rng = random.Random(seed)
        pools = [(int(count * data_share), tuple(k for k in kinds if k in DATA_KINDS)),
                 (count, tuple(kinds))]
        used = set(taken)
        chosen, aside = [], 0
        for target, wanted in pools:
            points = sorted(p for p, found in self.faults.items()
                            if any(f["kind"] in wanted for f in found))
            rng.shuffle(points)
            for path, line in points:
                if len(chosen) >= target:
                    break
                if (path, line) in used:
                    continue
                fault = dict(rng.choice([f for f in self.faults[(path, line)]
                                         if f["kind"] in wanted]))
                if not still_parses(self.sources[path], fault):
                    continue
                numbers = self.running(path, fault)
                if not numbers:
                    continue
                if now is not None:
                    dotted = fault["function"] or fault["name"]
                    if (definition(self.sources[path], dotted)
                            != definition(now.get(path, b""), dotted)):
                        used.add((path, line))
                        aside += 1
                        continue
                used.add((path, line))
                run, cost = cheapest(numbers, self.seconds)
                fault.update(
                    file=path, cost=round(cost, 3),
                    longest=round(max(self.seconds[n] for n in run), 3),
                    ids=[self.ids[n] for n in run],
                    every=sorted(self.ids[n] for n in numbers),
                    key="%s:%d:%d:%s" % (path, line, fault["span"][1],
                                         hashlib.sha256(fault["new"].encode())
                                         .hexdigest()[:8]))
                chosen.append(fault)
        if now is not None and aside > TOO_OLD * (aside + len(chosen)):
            raise Stop("%d of %d faults set aside: the baseline is too old to judge by"
                       % (aside, aside + len(chosen)))
        return chosen, aside


# --- test texts ----------------------------------------------------------------------

def function_text(source, name):
    """What a test id's function says: its body and, apart, the rows of its
    ``parametrize`` tables, written there or named. None when it is not there."""
    return _function_text(source, name.split("[")[0])


@functools.lru_cache(maxsize=None)
def _parsed(source):
    return ast.parse(source)


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _named_table(holders, name):
    """The list or tuple ``name`` stands for, when exactly one assignment of a
    class or module body says it and nothing else there touches it."""
    for holder in holders:
        uses = [s for s in holder.body
                if not isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(s))]
        if not uses:
            continue
        first = uses[0]
        targets = (first.targets if isinstance(first, ast.Assign)
                   else [first.target] if isinstance(first, ast.AnnAssign) else [])
        if (len(uses) == 1 and len(targets) == 1
                and getattr(targets[0], "id", None) == name
                and isinstance(first.value, (ast.List, ast.Tuple))):
            return first.value
        return None
    return None


def _value_id(node):
    """The id pytest makes of one literal value, or None."""
    sign = ""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        sign, node = "-", node.operand
    if not isinstance(node, ast.Constant):
        return None
    value = node.value
    if isinstance(value, str):
        plain = value and value.isascii() and value.isprintable() and "\\" not in value
        return value if plain and not sign else None
    if value is None or isinstance(value, (bool, int, float)):
        return sign + str(value)
    return None


def _row_id(row):
    values = [row]
    if isinstance(row, ast.Call) and getattr(row.func, "attr", "") == "param":
        for word in row.keywords:
            if word.arg == "id":
                return getattr(word.value, "value", None)
        values = row.args
    elif isinstance(row, (ast.Tuple, ast.List)):
        values = row.elts
    parts = [_value_id(v) for v in values]
    return None if None in parts or not parts else "-".join(parts)


def _row_ids(call, rows):
    given = next((w.value for w in call.keywords if w.arg == "ids"), None)
    if given is None:
        found = [_row_id(row) for row in rows]
    elif isinstance(given, (ast.List, ast.Tuple)) and len(given.elts) == len(rows):
        found = [getattr(e, "value", None) for e in given.elts]
    else:
        return {}
    if len(set(found)) != len(found):
        return {}  # pytest renumbers ids that repeat
    return {each: _hash(ast.dump(call.args[0]) + ast.dump(row))
            for each, row in zip(found, rows) if isinstance(each, str)}


@functools.lru_cache(maxsize=None)
def _function_text(source, name):
    # Cached: one fault can name thousands of rows of the same functions.
    parts = name.split("::")[1:]
    try:
        node = _parsed(source)
    except (SyntaxError, ValueError):
        return None
    holders = [node]
    for part in parts:
        node = next((c for c in ast.iter_child_nodes(node)
                     if getattr(c, "name", None) == part), None)
        if node is None:
            return None
        if isinstance(node, ast.ClassDef):
            holders.insert(0, node)
    rows, kept, ids, tables, resolved = [], [], {}, 0, True
    for decorator in getattr(node, "decorator_list", []):
        if (isinstance(decorator, ast.Call) and len(decorator.args) > 1
                and getattr(decorator.func, "attr", "") == "parametrize"):
            tables += 1
            table = decorator.args[1]
            if isinstance(table, ast.Name):
                table = _named_table(holders, table.id)
            if isinstance(table, (ast.List, ast.Tuple)):
                rows += [ast.dump(decorator.args[0]) + ast.dump(row)
                         for row in table.elts]
                ids = _row_ids(decorator, table.elts)
                kept += [ast.dump(w) for w in decorator.keywords if w.arg != "ids"]
                continue
            resolved = False
        kept.append(ast.dump(decorator))
    body = "".join(kept) + ast.dump(node.args) + "".join(ast.dump(s) for s in node.body)
    return {"body": _hash(body), "rows": sorted(_hash(r) for r in rows),
            "ids": ids if tables == 1 else {}, "tables": tables,
            "resolved": resolved}


def same_text(before, now, name):
    """Unchanged: the same body, no table row that was not there, and the row
    this id stands for still in place. Where that row cannot be told, every row
    must still be there; a table that cannot be read proves nothing."""
    if (before is None or now is None or before["body"] != now["body"]
            or not set(now["rows"]) <= set(before["rows"])):
        return False
    if "[" not in name:
        return True
    if not (before["tables"] and before["resolved"] and now["resolved"]):
        return False
    row = before["ids"].get(name[name.index("[") + 1:-1])
    if row is not None:
        return now["ids"].get(name[name.index("[") + 1:-1]) == row
    return now["rows"] == before["rows"]


def listed(name, removed):
    """Whether a removal list names ``name``, its function, class or file."""
    return (name in removed or name.split("[")[0] in removed
            or any(name.startswith(r + "::") for r in removed))


# --- judging --------------------------------------------------------------------------

def judge_faults(faults, removed, texts, now_text):
    """``faults``: ``[{"key", "catchers"}]``. A fault is lost when a test that
    catches it is removed and none that catches it is still there unchanged.
    Returns ``(lost keys, keys whose catchers another change took)``."""
    lost, elsewhere = [], []
    for fault in faults:
        catchers = fault["catchers"]
        if not catchers:
            continue
        ours = [c for c in catchers if listed(c, removed)]
        if any(c not in ours and same_text(texts.get(c), now_text(c), c)
               for c in catchers):
            continue
        if ours:
            lost.append(fault["key"])
        elif all(now_text(c) is None for c in catchers):
            elsewhere.append(fault["key"])
    return lost, elsewhere


def protected_code(repo=REPO):
    """``guard_tier.PROTECTED_CODE``, read from the source without importing."""
    tree = ast.parse((repo / "host" / "tests" / "guard_tier.py").read_bytes())
    for node in tree.body:
        target = getattr(node, "target", None) or (getattr(node, "targets", None) or [None])[0]
        if getattr(target, "id", "") == "PROTECTED_CODE":
            value = node.value
            if isinstance(value, ast.Call):
                value = value.args[0]
            return set(ast.literal_eval(value))
    raise Stop("guard_tier.py names no PROTECTED_CODE")


def read_list(path):
    value = read_json(path)
    if isinstance(value, dict):
        value = value.get("removed")
    if not isinstance(value, list):
        raise Stop("not a list of removed test ids: %s" % path)
    return sorted(set(value))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def baseline_file(repo):
    return repo / "host" / "tests" / "budget" / "baseline.json"


def baseline_commit(repo):
    entry = (read_json(baseline_file(repo)) or {}).get("host")
    if not entry:
        raise Stop("there is no baseline yet: run fault_check.py baseline")
    return entry["commit"]


def load_sample(folder, card, sample):
    """A sample with each fault's catchers, the ones that fail with nothing
    planted struck."""
    stem = "%s-%s" % (card, sample)
    held = read_json(folder / "samples" / (stem + ".json"))
    if held is None:
        raise Stop("no %s sample for card %s: run fault_check.py plan" % (sample, card))
    results = {r["key"]: r for r in read_lines(folder / "samples" / (stem + ".results.jsonl"))}
    control = read_lines(folder / "samples" / (stem + ".control.jsonl"))
    struck = {r["id"] for r in control if not r["ok"]}
    missing = [f for f in held["faults"] if f["key"] not in results]
    if missing:
        raise Stop("%d faults of %s are not run yet: fault_check.py run" % (len(missing), stem))
    unproved = ({c for f in held["faults"] for c in results[f["key"]]["catchers"]}
                - {r["id"] for r in control})
    if unproved:
        raise Stop("%d catching tests of %s have not run with nothing planted: "
                   "fault_check.py run" % (len(unproved), stem))
    for fault in held["faults"]:
        fault["catchers"] = [c for c in results[fault["key"]]["catchers"] if c not in struck]
    return held


def judge(card, lists, *, repo=REPO, data=DATA, out=print):
    """One look: each list in ``lists`` (files) with every other card's list,
    against the GUIDE and BLIND samples. Writes ``quality/<card>.json``."""
    budget = repo / "host" / "tests" / "budget"
    folder = data / baseline_commit(repo)[:12]
    own_file = budget / "removed" / (card + ".json")
    lists = [Path(p) for p in lists] or [own_file]
    own = {p.stem: read_list(p) for p in lists}
    others = set()
    for path in sorted((budget / "removed").glob("*.json")):
        if path.stem != card:
            others.update(read_list(path))
    samples = {name: load_sample(folder, card, name) for name in ("guide", "blind")}
    stamp = folder / "samples" / (card + "-blind.stamp")
    look = sorted(digest(v) for v in own.values())
    first = read_json(stamp)
    if first is None:
        write_json(stamp, look)
    elif not set(look) <= set(first):
        raise Stop("the BLIND sample of card %s was already judged with other lists; "
                   "draw a new one: fault_check.py plan --sample blind" % card)

    cache = {}

    def now_text(name):
        path = name.split("::")[0]
        if path not in cache:
            try:
                cache[path] = (repo / "host" / path).read_bytes()
            except OSError:
                cache[path] = None
        return function_text(cache[path], name) if cache[path] is not None else None

    code = protected_code(repo)
    result = {"card": card, "lists": {}, "samples": {}, "rescues": {},
              "blind_redraws": len(list((folder / "samples").glob(
                  card + "-blind.judged*.stamp"))),
              "removed_elsewhere_digest": digest(sorted(others))}
    for name, held in samples.items():
        caught = [f for f in held["faults"] if f["catchers"]]
        result["samples"][name] = {
            "seeds": held["seeds"], "planted": len(held["faults"]), "caught": len(caught),
            "protected": sum(f["file"] in code for f in caught),
            "data": sum(f["kind"] in DATA_KINDS for f in caught),
            "digest": digest([f["key"] for f in held["faults"]])}
    for label, removed in own.items():
        entry = {"digest": digest(removed), "removed": len(removed)}
        for name, held in samples.items():
            lost, elsewhere = judge_faults(held["faults"], set(removed) | others,
                                           held["texts"], now_text)
            guarded = [f["key"] for f in held["faults"]
                       if f["file"] in code and f["key"] in lost]
            entry[name] = {"lost": lost, "lost_protected": guarded,
                           "gone_elsewhere": elsewhere}
            out("%s %s: caught %d, lost %d, in protected code %d, gone with another "
                "change %d" % (label, name.upper(), result["samples"][name]["caught"],
                               len(lost), len(guarded), len(elsewhere)))
        caught = result["samples"]["blind"]["caught"]
        entry["passes"] = (not entry["guide"]["lost"]
                           and not entry["guide"]["lost_protected"]
                           and not entry["blind"]["lost_protected"]
                           and len(entry["blind"]["lost"]) <= MOST_LOST * caught)
        out("%s: %s" % (label, "passes" if entry["passes"] else "does not pass"))
        result["lists"][label] = entry
    passing = [(e["removed"], label) for label, e in result["lists"].items() if e["passes"]]
    result["landed"] = max(passing)[1] if passing else None
    (budget / "quality").mkdir(parents=True, exist_ok=True)
    write_json(budget / "quality" / (card + ".json"), result, mode=0o644)
    return result


def archive_blind(samples, card):
    """Set a judged BLIND sample aside before another is drawn. Its file stays
    in ``samples``, so the new one is drawn from points it did not use."""
    stem = card + "-blind"
    if not (samples / (stem + ".stamp")).exists():
        return
    number = 1 + len(list(samples.glob(stem + ".judged*.stamp")))
    for suffix in (".json", ".results.jsonl", ".control.jsonl", ".stamp"):
        try:
            os.rename(str(samples / (stem + suffix)),
                      str(samples / ("%s.judged%d%s" % (stem, number, suffix))))
        except FileNotFoundError:
            pass


def report_check(card, *, repo=REPO, out=print):
    result = read_json(repo / "host" / "tests" / "budget" / "quality" / (card + ".json"))
    if result is None:
        out("no result for card %s: run fault_check.py judge" % card)
        return 1
    bad = []
    blind = result["samples"]["blind"]
    for have, need, what in ((blind["caught"], NEED_BLIND, "caught BLIND faults"),
                             (blind["protected"], NEED_PROTECTED, "in protected code"),
                             (blind["data"], NEED_DATA, "in patterns and tables")):
        if have < need:
            bad.append("%d %s, %d needed" % (have, what, need))
    entry = result["lists"].get(result.get("landed") or "")
    if entry is None:
        bad.append("no list passed")
    else:
        lost = entry["blind"]["lost"]
        if len(lost) > MOST_LOST * blind["caught"]:
            bad.append("%d BLIND faults lost before rescue" % len(lost))
        unsaved = [k for k in lost if not result["rescues"].get(k)]
        if unsaved:
            bad.append("%d lost faults name no rescue" % len(unsaved))
        if entry["guide"]["lost"]:
            bad.append("%d GUIDE faults lost" % len(entry["guide"]["lost"]))
        guarded = entry["guide"]["lost_protected"] + entry["blind"]["lost_protected"]
        if guarded:
            bad.append("%d faults in protected code lost" % len(guarded))
    for line in bad or ["card %s holds: %s of %d BLIND faults lost before rescue"
                        % (card, len(entry["blind"]["lost"]), blind["caught"])]:
        out(line)
    return 1 if bad else 0


# --- runs in the box -----------------------------------------------------------------

#: Written into each box: one line per thing that happened.
PLUGIN = r'''
import json, os, time

_out = os.environ.pop("FAULT_CHECK_OUT", None)


def _write(*row):
    if _out:
        with open(_out, "a") as handle:
            handle.write(json.dumps(row) + "\n")


def _reason(report):
    if hasattr(report, "wasxfail"):
        return "xfail: " + report.wasxfail
    text = report.longrepr
    return str(text[2] if isinstance(text, tuple) else text)


def pytest_runtest_logstart(nodeid, location):
    _write("start", nodeid, time.time())


def pytest_runtest_logreport(report):
    if report.failed:
        _write("fail", report.nodeid)
    elif report.skipped:
        _write("skip", report.nodeid, _reason(report))
    _write("time", report.nodeid, report.duration)


def pytest_runtest_logfinish(nodeid, location):
    _write("end", nodeid)


def pytest_collectreport(report):
    if report.failed:
        _write("collect", report.nodeid)
    elif report.skipped:
        _write("skip", report.nodeid, _reason(report))


def pytest_collection_finish(session):
    for item in session.items:
        _write("item", item.nodeid)
'''


class Outcome:
    """What one pytest run in a box said."""

    def __init__(self, rows, result):
        self.started, self.ended, self.failed, self.skipped = [], set(), set(), set()
        self.broken, self.seconds = set(), collections.defaultdict(float)
        self.started_at, self.reasons, self.items = {}, {}, set()
        for row in rows:
            what, name = row[0], row[1]
            if what == "start":
                self.started.append(name)
                if len(row) > 2:
                    self.started_at[name] = row[2]
            elif what == "end":
                self.ended.add(name)
            elif what == "fail":
                self.failed.add(name)
            elif what == "skip":
                self.skipped.add(name)
                if len(row) > 2:
                    # A box's own path says nothing about why.
                    self.reasons[name] = re.sub(r"[^\s'\"(]*/host/", "host/", row[2])
            elif what == "time":
                self.seconds[name] += row[2]
            elif what == "collect":
                self.broken.add(name)
            elif what == "item":
                self.items.add(name)
        self.returncode, self.timed_out = result.returncode, result.timed_out
        self.output = result.output

    def hung(self):
        """Tests that started and never ended."""
        return [n for n in self.started if n not in self.ended]

    def tail(self):
        return self.output[-3000:].decode("utf-8", "replace")


def _rows(text):
    rows = []
    for line in text.splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def pytest_in(box, args, *, timeout, extra=(), env=None):
    """Run pytest over ``args`` (ids or files, relative to ``host``) in ``box``."""
    listing = box.tmp / "fc-args.txt"
    events = box.tmp / "fc-events.jsonl"
    # An earlier fault may have removed the temporary folder itself.
    if os.path.islink(str(box.tmp)) or not os.path.isdir(str(box.tmp)):
        if os.path.lexists(str(box.tmp)):
            os.unlink(str(box.tmp))
        os.mkdir(str(box.tmp), 0o700)
    box.write(box.root / "fault_check_plugin.py", PLUGIN.encode())
    box.write(listing, ("\n".join(args) + "\n").encode())
    box.write(events, b"")
    result = box.run(
        [box.python, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-p", "fault_check_plugin", "--continue-on-collection-errors"]
        + list(extra) + ["@" + str(listing)],
        cwd="host", timeout=timeout,
        env=dict({"PYTHONPATH": str(box.root), "FAULT_CHECK_OUT": str(events)},
                 **(env or {})))
    try:
        said = box.read(events)
    except (OSError, fault_box.SealError):
        said = b""  # the run took its own record away: nothing is known to have run
    return Outcome(_rows(said), result)


def skips_outside(names, source, python):
    """Why the files of ``names`` skip on the real tree, nothing planted."""
    files = sorted({n.split("::")[0] for n in names
                    if (source / "host" / n.split("::")[0]).is_file()})
    if not files:
        return {}
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "fault_check_plugin.py").write_text(PLUGIN)
        events = Path(folder, "events.jsonl")
        events.write_bytes(b"")
        done = subprocess.run(
            [python, "-m", "pytest", "-q", "-p", "no:cacheprovider",
             "-p", "fault_check_plugin", "--continue-on-collection-errors"] + files,
            cwd=str(source / "host"), capture_output=True, timeout=600,
            env=dict(os.environ, PYTHONPATH=folder, FAULT_CHECK_OUT=str(events),
                     PYTHONDONTWRITEBYTECODE="1"))
        return Outcome(_rows(events.read_bytes()),
                       fault_box.RunResult(done.returncode, False, b"")).reasons


def test_files(box):
    folder = box.tree / "host" / "tests"
    found = []
    for base, _, names in os.walk(str(folder)):
        for name in names:
            if name.startswith("test_") and name.endswith(".py"):
                found.append(os.path.relpath(os.path.join(base, name),
                                             str(box.tree / "host")))
    return sorted(found)


def protected_in(box):
    """The host entries of ``guard_tier.protected_entries()`` in this tree."""
    done = box.run([box.python, "-c",
                    "import json; from tests import guard_tier as g; "
                    "print('PROTECTED ' + json.dumps(sorted(g.protected_entries())))"],
                   cwd="host", timeout=120)
    rows = [r for r in done.output.decode("utf-8", "replace").splitlines()
            if r.startswith("PROTECTED ")]
    if done.returncode or not rows:
        raise Stop("the protected list could not be read: %s"
                   % done.output[-2000:].decode("utf-8", "replace"))
    return [e for e in json.loads(rows[-1][len("PROTECTED "):]) if e.startswith("tests/")]


class Portion:
    """One turn in the queue: the job, its boxes and its clock."""

    def __init__(self, job):
        self.job = job
        self.source = Path(job["source"])
        self.data = Path(job["data"])
        self.folder = self.data / job["key"]
        self.began = time.monotonic()
        self.boxes = []
        self.stopping = threading.Event()
        self.guard = threading.RLock()

    def elapsed(self):
        return time.monotonic() - self.began

    def box(self):
        box = fault_box.make(self.job["commit"], source=self.source,
                             python=self.job.get("python"))
        with self.guard:
            self.boxes.append(box)
            if self.stopping.is_set():
                box.end()
        if not self.job["commit"] and tree_key(self.source) != self.job["key"]:
            raise Stop("the tree changed while it was being measured; start the "
                       "command again")
        return box

    def drop(self, box):
        with self.guard:
            if box not in self.boxes:
                return  # already taken
            self.boxes.remove(box)
        box.close()

    def stop(self):
        self.stopping.set()
        with self.guard:
            for box in self.boxes:
                box.end()

    def close(self):
        for box in list(self.boxes):
            self.drop(box)

    # -- the whole suite, in chunks ---------------------------------------------

    def suite(self, name, recording):
        """``clean``, ``protected`` or ``record``: chunk by chunk, one line per
        finished chunk. True when every chunk is in."""
        done_file = self.folder / (name + ".jsonl")
        done = {r["chunk"] for r in read_lines(done_file)}
        box = self.box()
        protected = protected_in(box)
        if name == "protected":
            files = {e for e in protected if "::" not in e}
            args = sorted(files | {e for e in protected
                                   if e.split("::")[0] not in files})
        else:
            args = test_files(box)
        chunks = [c for c in (args[n::CHUNKS] for n in range(CHUNKS)) if c]
        longest, ran = 150.0, 0
        for number, chunk in enumerate(chunks):
            if number in done:
                continue
            if self.elapsed() + longest * 1.2 > PORTION and ran:
                break
            env = {}
            if recording:
                record = box.root / ("record-%d" % number)
                os.mkdir(str(box.path(record)), 0o700)
                env["DARK_ARMY_LINE_RECORD"] = str(record)
            started = self.elapsed()
            outcome = pytest_in(box, chunk, timeout=HARD - started, env=env,
                                extra=["-n", str(job_workers(self.job))])
            if self.stopping.is_set() or outcome.timed_out:
                if ran:
                    break
                raise Stop("chunk %d of %s did not finish in one portion" % (number, name))
            if outcome.returncode not in (0, 1) or not outcome.ended and not outcome.broken:
                raise Stop("the suite did not run in the box (exit %s):\n%s"
                           % (outcome.returncode, outcome.tail()))
            unclean = sorted(outcome.failed | outcome.broken | set(outcome.hung()))
            if recording:
                # Appended before the chunk is marked done: a repeated chunk
                # adds later rows, and the last row for an id wins.
                for each in sorted(os.listdir(str(record))):
                    for row in box.read(record / each).splitlines():
                        try:
                            add_line(self.folder / "record.rows.jsonl", json.loads(row))
                        except ValueError:
                            pass
            add_line(done_file, {
                "chunk": number, "unclean": unclean, "ran": len(outcome.ended),
                "protected_skips": {n: why for n, why in outcome.reasons.items()
                                    if is_protected(n, protected)},
                "skipped": len(outcome.skipped),
                "seconds": {n: round(s, 4) for n, s in outcome.seconds.items()}
                if name == "clean" else {}})
            longest, ran = max(longest if ran else 0.0, self.elapsed() - started), ran + 1
            print("fault check: %s chunk %d of %d: %d tests, %d not clean, %.0f s"
                  % (name, number + 1, len(chunks), len(outcome.ended), len(unclean),
                     self.elapsed() - started), flush=True)
        self.drop(box)
        finished = {r["chunk"] for r in read_lines(done_file)} >= set(range(len(chunks)))
        rows = read_lines(done_file)
        guarded = sorted({n for r in rows for n in r["unclean"]
                          if is_protected(n, protected)})
        if guarded:
            write_json(self.folder / (name + ".failed.json"), guarded)
            raise Stop("protected tests fail inside the seal with no fault planted:\n  "
                       + "\n  ".join(guarded))
        return finished

    # -- choosing ----------------------------------------------------------------

    def plan(self, spec):
        path = self.folder / "samples" / (spec["name"] + ".json")
        held = read_json(path) or {"faults": [], "texts": {}, "seeds": [], "plans": []}
        if spec["id"] in held["plans"]:
            return True
        unclean = {n for r in read_lines(self.folder / "record.jsonl") for n in r["unclean"]}
        unclean |= {n for r in read_lines(self.folder / "clean.jsonl") for n in r["unclean"]}
        record = load_record(self.folder / "record.rows.jsonl", unclean)
        box = self.box()
        sources, tests = {}, {}
        for base, folders, names in os.walk(str(box.tree)):
            folders[:] = [f for f in folders if f not in (".git", "__pycache__", ".venv")]
            for name in names:
                full = os.path.join(base, name)
                rel = os.path.relpath(full, str(box.tree))
                if is_product(rel) and not os.path.islink(full):
                    sources[rel] = box.read(full)
        for name in test_files(box):
            tests[name] = box.read("host/" + name)
        now = None
        if self.job["commit"]:
            now = {p: (self.source / p).read_bytes() for p in sources
                   if (self.source / p).is_file()}
        taken = [(f["file"], f["line"]) for f in held["faults"]]
        for other in (self.folder / "samples").glob("*.json"):
            if other != path:
                taken += [(f["file"], f["line"]) for f in read_json(other)["faults"]]
        sampler = Sampler(sources, tests, record)
        chosen, aside = sampler.sample(spec["count"], spec["seed"], spec["kinds"],
                                       taken=taken, now=now,
                                       data_share=spec.get("data_share", 0.0))
        if len(chosen) < spec["count"]:
            raise Stop("only %d faults can be planted, %d asked for"
                       % (len(chosen), spec["count"]))
        for fault in chosen:
            for name in fault["every"]:
                if name not in held["texts"]:
                    held["texts"][name] = function_text(
                        tests.get(name.split("::")[0], b""), name)
        held["faults"] += chosen
        held["seeds"].append(spec["seed"])
        held["plans"].append(spec["id"])
        write_json(path, held)
        print("fault check: planned %d faults (%d set aside)" % (len(chosen), aside),
              flush=True)
        self.drop(box)
        return True

    # -- the faults ----------------------------------------------------------------

    def pool(self, items, work):
        """``work(box, item) -> box`` over ``items`` on ``WORKERS`` threads,
        each with a box of its own, until the portion's time is up."""
        waiting = queue.Queue()
        for item in items:
            waiting.put(item)
        errors = []

        def worker(done):
            box = None
            try:
                while not self.stopping.is_set():
                    try:
                        item = waiting.get_nowait()
                    except queue.Empty:
                        break
                    if self.elapsed() > min(PORTION, HARD - allowed(item)):
                        break
                    box = work(box or self.fresh(), item)
            except BaseException as error:  # carried to the main thread
                errors.append(error)
                self.stop()
            finally:
                try:
                    if box is not None:
                        self.drop(box)
                finally:
                    done.set()

        finished = [threading.Event() for _ in range(min(WORKERS, len(items)))]
        threads = [threading.Thread(target=worker, args=(done,)) for done in finished]
        try:
            for thread in threads:
                thread.start()
            for done in finished:
                done.wait()
        finally:
            # A signal lands here: the workers end their runs before any box
            # is removed under them.
            if not all(done.is_set() for done in finished):
                self.stop()
                for thread, done in zip(threads, finished):
                    if thread.ident is not None:  # one that was started
                        done.wait()
        if errors:
            raise errors[0]

    def fresh(self):
        box = self.box()
        box.status = self.tidy(box)
        return box

    def tidy(self, box):
        """Empty the box's home and temporary folder, from inside the seal, and
        say what differs in its tree."""
        done = box.run(["/bin/sh", "-c",
                        'mkdir -p "$HOME" "$TMPDIR"; rm -rf "$HOME"/* "$HOME"/.[!.]* "$TMPDIR"/* "$TMPDIR"/.[!.]* '
                        '2>/dev/null; git -c core.fsmonitor=false status --porcelain'],
                       timeout=120)
        return done.output

    def try_fault(self, box, fault):
        """Plant ``fault``, run its tests, put the file back. Returns
        ``(catchers, note)``; None when the portion ran out under it."""
        original = box.read(fault["file"])
        longest = per_test(fault["longest"])
        remaining, catchers, note = list(fault["ids"]), set(), ""
        began, hangs = time.monotonic(), 0
        try:
            box.write(fault["file"], apply_change(original, fault["span"], fault["new"]))
            while remaining:
                limit = max(1.0, min(allowed(fault), HARD - self.elapsed()))
                asked = time.time()
                outcome = pytest_in(box, remaining, timeout=limit,
                                    extra=["--timeout", str(longest)])
                if self.stopping.is_set() or (outcome.timed_out and limit < allowed(fault)):
                    return None
                catchers |= outcome.failed & set(remaining)
                catchers |= {n for n in remaining
                             if n.split("::")[0] in outcome.broken}
                hung = [n for n in outcome.hung() if n in remaining]
                if outcome.timed_out:
                    # The fault's whole time is up. A test still running noticed
                    # something only if it was past its own limit by then.
                    hung = [n for n in hung
                            if asked + limit - outcome.started_at.get(n, asked + limit)
                            >= longest]
                    if not hung:
                        note = "ran out of time"
                        break
                if hung:
                    # The test that hung caught it; the rest still have to run.
                    catchers |= set(hung)
                    note = "a test hung"
                    remaining = [n for n in remaining
                                 if n not in outcome.ended and n not in hung]
                    hangs += 1
                    if hangs < MOST_HANGS and time.monotonic() - began < allowed(fault):
                        continue
                    break
                if not outcome.ended and not outcome.broken:
                    note = "nothing ran (exit %s)" % outcome.returncode
                break
        finally:
            box.write(fault["file"], original)
        return sorted(catchers), note

    def witness(self, box, ids, longest, cost):
        """Run ``ids`` with nothing planted: id -> whether it passed. A test
        that hangs is marked alone and the ones never started run again; what
        the portion cut off is left out."""
        remaining, found = list(ids), {}
        limit_each = per_test(longest)
        while remaining and not self.stopping.is_set():
            budget = allowed({"cost": cost, "longest": longest})
            limit = max(1.0, min(budget, HARD - self.elapsed()))
            asked = time.time()
            outcome = pytest_in(box, remaining, timeout=limit,
                                extra=["--timeout", str(limit_each)])
            for name in remaining:
                if name in outcome.ended:
                    found[name] = name not in outcome.failed
                elif name.split("::")[0] in outcome.broken:
                    found[name] = False
            if self.stopping.is_set() or (outcome.timed_out and limit < budget):
                break
            for name in outcome.hung():
                if name in remaining and (
                        not outcome.timed_out
                        or asked + limit - outcome.started_at.get(name, asked + limit)
                        >= limit_each):
                    found[name] = False
            left = [n for n in remaining if n not in found]
            if len(left) == len(remaining):
                raise Stop("the tests did not run with nothing planted (exit %s):\n%s"
                           % (outcome.returncode, outcome.tail()))
            remaining = left
        return found

    def run_sample(self, name):
        folder = self.folder / "samples"
        held = read_json(folder / (name + ".json"))
        results = folder / (name + ".results.jsonl")
        done = {r["key"] for r in read_lines(results)}
        pending = [f for f in held["faults"] if f["key"] not in done]

        def work(box, fault):
            began = time.monotonic()
            found = self.try_fault(box, fault)
            if found is None:
                return box
            with self.guard:
                add_line(results, {"key": fault["key"], "catchers": found[0],
                                   "note": found[1],
                                   "seconds": round(time.monotonic() - began, 1)})
            if self.tidy(box) != box.status:
                self.drop(box)  # a planted fault wrote into its own tree
                return self.fresh()
            return box

        self.pool(pending, work)
        left = len(held["faults"]) - len(read_lines(results))
        print("fault check: %s: %d faults left" % (name, left), flush=True)
        return left <= 0

    def control(self, name):
        """Every test that caught something, run with nothing planted: one that
        fails here noticed nothing."""
        folder = self.folder / "samples"
        results = read_lines(folder / (name + ".results.jsonl"))
        record_file = folder / (name + ".control.jsonl")
        done = {r["id"] for r in read_lines(record_file)}
        seconds = {}
        held = read_json(folder / (name + ".json"))
        for fault in held["faults"]:
            for each in fault["ids"]:
                seconds[each] = max(seconds.get(each, 0.0), fault["longest"])
        catchers = sorted({c for r in results for c in r["catchers"]} - done)
        batches, batch, total, longest = [], [], 0.0, 0.0
        for each in catchers:
            batch.append(each)
            total += min(seconds.get(each, 1.0), 2.0)
            longest = max(longest, seconds.get(each, 30.0))
            if total >= CONTROL_BATCH or len(batch) >= 400:
                batches.append({"ids": batch, "cost": total, "longest": longest})
                batch, total, longest = [], 0.0, 0.0
        if batch:
            batches.append({"ids": batch, "cost": total, "longest": longest})

        def work(box, item):
            found = self.witness(box, item["ids"], item["longest"], item["cost"])
            with self.guard:
                for each, ok in found.items():
                    add_line(record_file, {"id": each, "ok": ok})
            if self.tidy(box) != box.status:
                self.drop(box)
                return self.fresh()
            return box

        self.pool(batches, work)
        finished = {r["id"] for r in read_lines(record_file)}
        return all(c in finished for r in results for c in r["catchers"])

    # -- the finished suite -----------------------------------------------------------

    def collected(self, pending):
        """The ids pytest knows now, of the files the faults name."""
        box = self.box()
        files = sorted({e.split("::")[0] for f in pending for e in f["every"]}
                       & set(test_files(box)))
        items = set()
        if files:
            outcome = pytest_in(box, files, timeout=max(1.0, HARD - self.elapsed()),
                                extra=["--collect-only"])
            if outcome.timed_out or outcome.broken or not outcome.items:
                raise Stop("the tests could not be listed (exit %s):\n%s"
                           % (outcome.returncode, outcome.tail()))
            items = outcome.items
        self.drop(box)
        return items

    def confirm(self, card):
        """Each caught fault of both samples against the tests as they are now.
        A test counts only if it also passes with nothing planted."""
        results = self.folder / "samples" / (card + "-confirm.jsonl")
        proved = self.folder / "samples" / (card + "-confirm.control.jsonl")
        done = {r["key"] for r in read_lines(results)}
        passes = {r["id"]: r["ok"] for r in read_lines(proved)}
        pending = []
        for name in ("guide", "blind"):
            held = load_sample(Path(self.job["samples"]), card, name)
            for fault in held["faults"]:
                if fault["catchers"] and fault["key"] not in done:
                    pending.append(fault)
        if not pending:
            return True
        current = self.collected(pending)

        def work(box, fault):
            present = [e for e in fault["every"] if e in current]
            dotted = fault["function"] or fault["name"]
            span = None
            try:
                source = box.read(fault["file"])
                matching = [f for f in every_fault(source)
                            if (f["function"] or f["name"]) == dotted
                            and f["kind"] == fault["kind"] and f["new"] == fault["new"]]
                for each in sorted(matching, key=lambda f: abs(f["line"] - fault["line"])):
                    if still_parses(source, {"span": each["span"], "new": each["new"]}):
                        span = each["span"]
                        break
            except (OSError, SyntaxError, ValueError):
                pass
            row = {"key": fault["key"], "catchers": [], "note": ""}
            if span is None:
                row["note"] = "set aside: the code changed"
            elif not present:
                row["note"] = GONE
            else:
                first = [c for c in fault["catchers"] if c in present]
                for ids in (first, [c for c in present if c not in first]):
                    if not ids or row["catchers"]:
                        continue
                    found = self.try_fault(box, dict(fault, span=span, ids=ids))
                    if found is None:
                        return box
                    catchers, note = found
                    if not catchers and (note == "ran out of time"
                                         or note.startswith("nothing ran")):
                        row["error"] = note
                        break
                    if self.tidy(box) != box.status:
                        self.drop(box)
                        box = self.fresh()
                    unproved = [c for c in catchers if c not in passes]
                    if unproved:
                        said = self.witness(box, unproved, fault["longest"], fault["cost"])
                        with self.guard:
                            passes.update(said)
                            for each, ok in said.items():
                                add_line(proved, {"id": each, "ok": ok})
                    if any(c not in passes for c in catchers):
                        return box
                    row["catchers"] = [c for c in catchers if passes[c]]
            with self.guard:
                add_line(results, row)
            if self.tidy(box) != box.status:
                self.drop(box)
                return self.fresh()
            return box

        self.pool(pending, work)
        finished = {r["key"] for r in read_lines(results)}
        return all(f["key"] in finished for f in pending)

    # -- the turn ------------------------------------------------------------------------

    def run(self):
        fault_box.require_proof(python=self.job.get("python"), out=None)
        print("fault check: the seal holds", flush=True)
        private_dir(self.folder / "samples")
        for stage in self.job["stages"]:
            what = stage["stage"]
            if self.elapsed() > PORTION:
                return MORE
            if what in ("clean", "protected", "record"):
                marker = self.folder / (what + ".done")
                if not marker.exists():
                    if not self.suite(what, what == "record"):
                        return MORE
                    write_atomic(marker, "")
            elif what == "plan":
                if self.elapsed() > PLAN_BEFORE:
                    return MORE
                self.plan(stage)
            elif what == "run":
                if not self.run_sample(stage["name"]):
                    return MORE
            elif what == "control":
                if not self.control(stage["name"]):
                    return MORE
            elif what == "confirm":
                if not self.confirm(stage["card"]):
                    return MORE
        return 0


def job_workers(job):
    return job.get("suite_workers", SUITE_WORKERS)


def allowed(item):
    """The longest one fault or batch may take, always short enough that a
    fresh portion can start it."""
    return min(HARD - 200.0, item["cost"] * 4 + max(60.0, item.get("longest", 0.0) * 4))


def per_test(longest):
    """One test's own time limit, from the longest it took unfaulted."""
    return max(30, int(longest * 4) + 1)


@functools.lru_cache(maxsize=None)
def every_fault(source):
    """Unparsed candidates, once per file: ``still_parses`` is asked of the one
    that is planted, never of thousands."""
    return tuple(faults_in(source, check=False))


def is_protected(name, protected):
    return (name in protected or name.split("::")[0] in protected
            or name.split("[")[0] in protected)


def portion(job_path):
    turn = Portion(read_json(job_path))

    handled = []

    def told(signum, _frame):
        for each in handled:  # one is enough; a second would cut the clean-up
            signal.signal(each, signal.SIG_IGN)
        turn.stop()
        raise SystemExit(128 + signum)

    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        if signal.getsignal(signum) != signal.SIG_IGN:
            handled.append(signum)
            signal.signal(signum, told)
    try:
        return turn.run()
    except fault_box.SealError as error:
        print("fault check: %s" % error, file=sys.stderr)
        return SEAL
    except Stop as error:
        print("fault check: %s" % error, file=sys.stderr)
        return 1
    finally:
        turn.close()


def tree_key(source):
    """A name for the tree as it stands: every file a box would copy."""
    hasher = hashlib.sha256()
    for name in sorted(fault_box._source_files(source)):
        try:
            with open(os.path.join(str(source), name), "rb") as handle:
                body = handle.read()
        except OSError:
            continue
        hasher.update(name.encode() + b"\0" + hashlib.sha256(body).digest())
    return "tree-" + hasher.hexdigest()[:12]


def commit_sha(source, commit):
    return fault_box._git(source, "rev-parse", "--verify", "--end-of-options",
                          commit + "^{commit}").decode().strip()


def make_job(stages, *, commit=None, source=REPO, data=DATA, **more):
    source = Path(source).resolve()
    if commit:
        commit = commit_sha(source, commit)
    key = commit[:12] if commit else tree_key(source)
    claim(Path(data) / key)
    return dict(more, stages=stages, commit=commit, key=key, source=str(source),
                data=str(data), python=more.get("python") or fault_box.find_python(source))


def drive(job, *, queued=True):
    """Run a job to its end, one portion a turn in the queue."""
    folder = Path(job["data"]) / job["key"]
    private_dir(folder / "samples")
    path = folder / "job.json"
    # A failed run is forgotten, or it would be repeated to whoever asks next.
    for stage in job["stages"]:
        name = stage["stage"]
        if (folder / (name + ".failed.json")).exists():
            forget(folder, name + ".done", name + ".jsonl", name + ".failed.json")
            if name == "record":
                forget(folder, "record.rows.jsonl")
    write_json(path, job)
    command = [job["python"], str(Path(__file__).resolve()), "portion", str(path)]
    if queued:
        command = [sys.executable, str(HERE / "suite_lock.py"), "--label",
                   "fault-check", "--"] + command
    waited = 0
    while True:
        code = subprocess.call(command)
        if code == MORE:
            waited = 0
            continue
        if code == 75 and not waited:
            waited = 1
            continue
        return code


def forget(folder, *names):
    for name in names:
        try:
            os.unlink(str(folder / name))
        except FileNotFoundError:
            pass


def suite_stage(job, name):
    """Start a finished run over; carry on with a stopped one."""
    folder = Path(job["data"]) / job["key"]
    if (folder / (name + ".done")).exists():
        forget(folder, name + ".done", name + ".jsonl", name + ".failed.json")
        if name == "record":
            forget(folder, "record.rows.jsonl")


def summary(folder, name, source, python):
    """Print what a finished run says; the protected tests that skip only in
    the box, which could never notice anything, are excused too. Returns how
    many of those there are."""
    rows = read_lines(folder / (name + ".jsonl"))
    unclean = sorted({n for r in rows for n in r["unclean"]})
    print("tests run: %d, skipped: %d" % (sum(r["ran"] for r in rows),
                                          sum(r["skipped"] for r in rows)))
    skipped = {}
    for row in rows:
        skipped.update(row.get("protected_skips", {}))
    outside = skips_outside(skipped, source, python)
    boxed = sorted(n for n, why in skipped.items() if outside.get(n) != why)
    for each in sorted(skipped):
        print("protected, skipped%s: %s (%s)" % (
            " only in the box" if each in boxed else " outside the box too", each,
            " ".join(skipped[each].split())[:200]))
    for each in sorted(set(unclean) | set(boxed)):
        print("excused (never counted as noticing): %s" % each)
    print("excused: %d" % len(set(unclean) | set(boxed)))
    return len(boxed)


def measure(commit, stages, source=REPO, data=DATA, queued=True):
    job = make_job([{"stage": s} for s in stages], commit=commit, source=source, data=data)
    for stage in stages:
        suite_stage(job, stage)
    code = drive(job, queued=queued)
    if code == 0:
        for stage in stages:
            if stage != "record" and summary(Path(job["data"]) / job["key"], stage,
                                             Path(job["source"]), job["python"]):
                code = 1
    return code, job


def baseline(rebuild, commit, repo=REPO, data=DATA, queued=True):
    if rebuild:
        commit = commit or baseline_commit(repo)
    commit = commit_sha(repo, commit or fault_box._git(
        repo, "merge-base", "main", "HEAD").decode().strip())
    folder = data / commit[:12]
    claim(folder)
    for name in ("clean", "record"):
        if rebuild:
            forget(folder, name + ".done", name + ".jsonl", name + ".failed.json")
    if rebuild:
        forget(folder, "record.rows.jsonl")
    job = make_job([{"stage": "clean"}, {"stage": "record"}], commit=commit,
                   source=repo, data=data)
    code = drive(job, queued=queued)
    if code:
        return code
    if summary(folder, "clean", Path(job["source"]), job["python"]):
        return 1
    rows = read_lines(folder / "clean.jsonl")
    times = {n: s for r in rows for n, s in r["seconds"].items()}
    write_json(folder / "times.json", times)
    held = read_json(baseline_file(repo)) or {}
    # No digest of the times: they are measured anew by every rebuild.
    held["host"] = {"commit": commit, "tests": len(times),
                    "unclean_digest": digest(sorted({n for r in rows for n in r["unclean"]}))}
    baseline_file(repo).parent.mkdir(parents=True, exist_ok=True)
    write_json(baseline_file(repo), held, mode=0o644)
    print("baseline: %s" % commit)
    return 0


def print_trial(folder, name):
    held = read_json(folder / "samples" / (name + ".json"))
    results = {r["key"]: r for r in read_lines(folder / "samples" / (name + ".results.jsonl"))}
    struck = {r["id"] for r in read_lines(folder / "samples" / (name + ".control.jsonl"))
              if not r["ok"]}
    caught = 0
    for fault in held["faults"]:
        catchers = [c for c in results[fault["key"]]["catchers"] if c not in struck]
        where = "%s:%d %s" % (fault["file"], fault["line"], fault["kind"])
        if catchers:
            caught += 1
            print("caught  %s by %d, e.g. %s" % (where, len(catchers), catchers[0]))
        else:
            note = results[fault["key"]]["note"]
            print("missed  %s (%d tests run%s)" % (where, len(fault["ids"]),
                                                  ", " + note if note else ""))
    print("planted: %d" % len(held["faults"]))
    print("caught: %d" % caught)


def trial(count, seed, source=REPO, data=DATA, queued=True, commit=None):
    """Record the tree, plant ``count`` faults, say which tests noticed each."""
    name = "trial-%d-%d" % (count, seed)
    job = make_job([], commit=commit, source=source, data=data)
    folder = Path(job["data"]) / job["key"]
    if (folder / (name + ".done")).exists():
        for suffix in (".json", ".results.jsonl", ".control.jsonl"):
            forget(folder / "samples", name + suffix)
        forget(folder, name + ".done")
    job["stages"] = [
        {"stage": "record"},
        {"stage": "plan", "name": name, "id": name, "count": count, "seed": seed,
         "kinds": list(CODE_KINDS + DATA_KINDS), "data_share": 0.25},
        {"stage": "run", "name": name},
        {"stage": "control", "name": name}]
    code = drive(job, queued=queued)
    if code:
        return code
    write_atomic(folder / (name + ".done"), "")
    print_trial(folder, name)
    return 0


def kinds_of(text):
    kinds = []
    for word in text.split(","):
        found = KIND_GROUPS.get(word, (word,))
        if not set(found) <= set(CODE_KINDS + DATA_KINDS):
            raise Stop("no such kind of fault: %s" % word)
        kinds += found
    return kinds


def parser():
    root = argparse.ArgumentParser(prog="fault_check.py")
    verbs = root.add_subparsers(dest="verb", required=True)
    clean = verbs.add_parser("clean")
    clean.add_argument("--protected", action="store_true")
    for verb in (clean, verbs.add_parser("record")):
        verb.add_argument("--commit")
    base = verbs.add_parser("baseline")
    base.add_argument("--rebuild", action="store_true")
    base.add_argument("--commit")
    plan = verbs.add_parser("plan")
    plan.add_argument("--sample", choices=("guide", "blind"), required=True)
    plan.add_argument("--card", required=True)
    plan.add_argument("--count", type=int, required=True)
    plan.add_argument("--seed", type=int, required=True)
    plan.add_argument("--kinds", default="code,data")
    run = verbs.add_parser("run")
    run.add_argument("--card")
    run.add_argument("--sample", choices=("guide", "blind"))
    judged = verbs.add_parser("judge")
    judged.add_argument("--card", required=True)
    judged.add_argument("--list", action="append", default=[])
    judged.add_argument("--union", action="store_true",
                        help="accepted, changes nothing: every other card's "
                             "list is counted in any case")
    verbs.add_parser("confirm").add_argument("--card", required=True)
    report = verbs.add_parser("report")
    report.add_argument("--check", action="store_true", required=True)
    report.add_argument("--card", required=True)
    one = verbs.add_parser("trial")
    one.add_argument("--count", type=int, default=40)
    one.add_argument("--seed", type=int, default=7)
    verbs.add_parser("portion").add_argument("job")
    return root


def confirm(card, repo=REPO, data=DATA, queued=True):
    samples = data / baseline_commit(repo)[:12]
    job = make_job([{"stage": "confirm", "card": card}], source=repo, data=data,
                   samples=str(samples))
    here = Path(job["data"]) / job["key"] / "samples"
    # A finished confirmation starts over; a stopped one carries on.
    if (here / (card + "-confirm.done")).exists():
        forget(here, card + "-confirm.done", card + "-confirm.jsonl",
               card + "-confirm.control.jsonl")
    code = drive(job, queued=queued)
    if code:
        return code
    write_atomic(here / (card + "-confirm.done"), "")
    rows = read_lines(Path(job["data"]) / job["key"] / "samples" / (card + "-confirm.jsonl"))
    unknown = [r for r in rows if r.get("error")]
    missed = [r for r in rows
              if not r["catchers"] and not r["note"] and not r.get("error")]
    path = repo / "host" / "tests" / "budget" / "quality" / (card + ".json")
    result = read_json(path)
    if result:
        lost = {k for e in result["lists"].values() for k in e["blind"]["lost"]}
        result["rescues"] = {r["key"]: r["catchers"][0] for r in rows
                             if r["key"] in lost and r["catchers"]}
        write_json(path, result, mode=0o644)
    for row in missed:
        print("not caught any more: %s" % row["key"])
    for row in rows:
        if row["note"] == GONE:
            print("%s: %s" % (GONE, row["key"]))
    for row in unknown:
        print("could not be checked: %s (%s)" % (row["key"], row["error"]))
    print("confirmed: %d, set aside: %d, not caught: %d" % (
        sum(bool(r["catchers"]) for r in rows), sum(bool(r["note"]) for r in rows),
        len(missed)))
    return 1 if missed or unknown else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    python = fault_box.find_python(REPO)
    if sys.version_info < (3, 11) and python != sys.executable:
        os.execv(python, [python, str(Path(__file__).resolve())] + list(argv))
    args = parser().parse_args(argv)
    try:
        if args.verb == "portion":
            return portion(args.job)
        if args.verb == "clean":
            return measure(args.commit, ["protected" if args.protected else "clean"])[0]
        if args.verb == "record":
            code, job = measure(args.commit, ["record"])
            if code == 0:
                print("record: %s/%s/record.rows.jsonl" % (job["data"], job["key"]))
            return code
        if args.verb == "baseline":
            return baseline(args.rebuild, args.commit)
        if args.verb == "plan":
            commit = baseline_commit(REPO)
            name = "%s-%s" % (args.card, args.sample)
            kinds = kinds_of(args.kinds)
            job = make_job([{
                "stage": "plan", "name": name, "count": args.count, "seed": args.seed,
                "kinds": kinds, "id": "%d:%d:%s" % (args.count, args.seed, ",".join(kinds))}],
                commit=commit)
            if args.sample == "blind":
                archive_blind(DATA / commit[:12] / "samples", args.card)
            return drive(job)
        if args.verb == "run":
            commit = baseline_commit(REPO)
            names = sorted(p.name[:-len(".json")] for p in
                           (DATA / commit[:12] / "samples").glob("*.json")
                           if re.fullmatch(r"%s-%s" % (args.card or r"\w+",
                                                       args.sample or "(guide|blind)"),
                                           p.name[:-len(".json")]))
            if not names:
                raise Stop("no sample to run: fault_check.py plan")
            stages = [{"stage": s, "name": n} for n in names for s in ("run", "control")]
            return drive(make_job(stages, commit=commit))
        if args.verb == "judge":
            judge(args.card, args.list)
            return 0
        if args.verb == "confirm":
            return confirm(args.card)
        if args.verb == "report":
            return report_check(args.card)
        return trial(args.count, args.seed)
    except (Stop, fault_box.SealError, RuntimeError) as error:
        print("fault check: %s" % error, file=sys.stderr)
        return SEAL if isinstance(error, fault_box.SealError) else 1


if __name__ == "__main__":
    sys.exit(main())
