#!/usr/bin/env python3
"""flaky_list.py: the tests that fail only because the Mac is busy.

    python3 tools/flaky_list.py [report]
    python3 tools/flaky_list.py prove

A **suspect** is a test red in a run with two waiting programs per core or
more, or red in two builds, and only a change that touched neither its file nor
a source, doc or data file it names counts; a red from before the test itself
was edited counts for nothing. `prove` runs each suspect three times alone on a
quiet Mac, on the same test text: one red is a real fault; green three times
puts it on the list only where a red on a busy Mac is on record. It writes `~/.dark-army/flaky-tests.json` (0600), which the night
run, the Settings line and `tools/suite_budget.py` read. `report` writes
nothing. The contract is `docs/test-budget.md`, *Tests that fail on a busy
Mac*. Stdlib only and Python 3.9-compatible.
"""
from __future__ import annotations

import argparse
import ast
import collections
import datetime
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import full_run  # noqa: E402  (beside this file)
import landing_check  # noqa: E402
import suite_budget  # noqa: E402

FLAKY_ENV = "DARK_ARMY_FLAKY_TESTS"
NAME = "flaky-tests.json"
#: Suspects one proof runs, and the seconds it may spend.
PROVE_MOST = 10
PROVE_SECONDS = 3600
#: How often a proof looks again while the Mac is busy.
CALM_WAIT = 30
#: How far back the records speak.
WINDOW = 30 * 86400.0
#: A build's own test runs are looked for this long before its row.
BUILD_SPAN = 86400.0
#: The day the list began: what was red before it has been dealt with.
SEED_AT = datetime.datetime(2026, 12, 30, tzinfo=datetime.timezone.utc).timestamp()
#: The tests the list started with, from past runs: `taken out`, `repaired`, or
#: `watched` (unchanged); each comes back only if it fails again.
_SWEEP = "tests/test_pty_persist.py::test_the_sweep_"
_LOCK = "tests/test_suite_lock.py::test_"
_SIM = "tests/test_simulator_lock.py::test_a_"
SEED = tuple(("host", name, state, why) for name, state, why in (
    ("tests/test_daemon.py::test_the_last_push_reflects_the_final_state",
     "taken out", "red in 1 build"),
    ("tests/test_cpu_watch.py::test_one_window_writes_a_private_line",
     "taken out", "red in 2 builds and on unchanged main"),
    ("tests/test_ci_phone_job.py::test_the_xcode_pick_sees_through_an_alias_to_a_release_candidate",
     "taken out", "red in 1 build"),
    ("tests/test_stop_quiet_verdict.py::test_asks_person_is_only_a_clear_question",
     "repaired", "red in 4 builds on a 2 s limit"),
    ("tests/test_agents_poll.py::test_poller_loop_survives_a_failing_poll",
     "repaired", "red in 1 build"),
    ("tests/test_relay_client.py::test_a_quiet_channel_polls_cheaply_and_backs_off",
     "repaired", "red in 1 build"),
    (_SWEEP + "leaves_a_pid_that_is_no_longer_that_broker", "repaired", "red in 1 build"),
    (_SWEEP + "spares_the_connected_and_recorded_brokers", "repaired", "red in 1 build"),
    (_LOCK + "end_to_end_an_app_that_exits_lets_a_hanging_xcodebuild_be_ended",
     "repaired", "red in 3 builds"),
    (_LOCK + "end_to_end_only_the_runs_own_phone_keeps_it_from_being_stuck",
     "repaired", "red in 2 builds"),
    (_LOCK + "an_app_that_finished_while_xcodebuild_hangs_ends_stuck",
     "watched", "red in 1 build, no cause found, unchanged"),
    (_LOCK + "memory_over_the_limit_on_two_looks_ends_on_one_does_not",
     "watched", "red in 1 build, no cause found, unchanged"),
    (_SIM + "looping_phone_beside_our_own_crash_is_counted",
     "repaired", "a stopwatch: red at load 79"),
    (_SIM + "lock_timeout_under_run_is_not_an_attempt",
     "repaired", "a stopwatch: a 1 s wait ran out late"),
    ("tests/test_daemon.py::test_a_change_landing_mid_push_still_lands_in_a_trailing_push",
     "repaired", "red in 2 builds, repaired in 4c03c7f2"),
)) + tuple(("phone", name, "taken out", why) for name, why in (
    ("ChatJumpTests.testFromFarUpItTakesAsLongAsFromTwoScreens", "a stopwatch, 94 s"),
    ("ChatJumpTests.testWithReducedMotionTheEndIsThereInTheNextFrame",
     "red in 3 phone runs"),
    ("IdeaFlowTests.testNewCardOverAnOpenSheetWaitsForItAndOpens", "red in 1 build"),
    ("ChatHoldsStillTests.testTheHelperPaneFollowsAtTheBottomAndStaysWhereItIsLeft",
     "red in about 1 run in 10"),
))

_OBJC = re.compile(r"^-\[(\w+)\.(\w+) (test\w+)\]$")
_SLASH = re.compile(r"^(\w+)[./](\w+)/(test\w+)$")


def state_path() -> Path:
    return Path(os.environ.get(FLAKY_ENV) or Path.home() / ".dark-army" / NAME)


def _rows(path: Path) -> list:
    """The objects of a JSON Lines record; a damaged line is skipped."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("at"), (int, float)):
            out.append(row)
    return out


def parse_id(text) -> "tuple[str, str] | None":
    """`(suite, id)` of a failed test's name in any of the records' spellings;
    None for a build error or anything else."""
    text = str(text or "").strip()
    if text.startswith("tests/") and "::" in text:
        return "host", text.split("[", 1)[0]
    found = _OBJC.match(text) or _SLASH.match(text)
    if not found:
        return None
    bundle, owner, name = found.groups()
    suite = "panel" if bundle.startswith("BobPanel") else "phone"
    return suite, "%s.%s" % (owner, name)


class Tree:
    """The tests of one checkout, found by `(suite, id)`."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._items: dict = {}

    def item(self, suite: str, key: str) -> "tuple[str, str] | None":
        """`(repository path, what the test does)`, or None where it is gone."""
        try:
            if suite == "host":
                rel = "host/" + key.split("::", 1)[0]
                if rel not in self._items:
                    self._items[rel] = suite_budget.items_of(
                        "host", rel, suite_budget._now(self.root, rel))
                found = self._items[rel].get(key)
            else:
                if suite not in self._items:
                    self._items[suite] = suite_budget.suite_items(self.root, suite)
                found = self._items[suite].get(key)
        except (suite_budget.Unreadable, OSError, ValueError):
            return None
        return None if found is None else (found[1], found[3])

    def gone(self, suite: str, key: str) -> bool:
        """Whether the test is surely no longer there: an unreadable file is
        not an answer."""
        try:
            if suite == "host":
                rel = "host/" + key.split("::", 1)[0]
                if not (self.root / rel).is_file():
                    return True
                return key not in suite_budget.items_of(
                    "host", rel, suite_budget._now(self.root, rel))
            return key not in suite_budget.suite_items(self.root, suite)
        except (suite_budget.Unreadable, OSError, ValueError):
            return False

    def text(self, suite: str, key: str) -> str:
        found = self.item(suite, key)
        return "" if found is None else hashlib.sha256(
            found[1].encode("utf-8")).hexdigest()[:16]


def run_name(suite: str, key: str, rel: str) -> str:
    """The name the test line runs it by."""
    if suite == "host":
        return key
    owner, _, test = key.partition(".")
    parts = rel.split("/")
    bundle = parts[2] if suite == "panel" else parts[1]
    return "%s%s%s/%s" % (bundle, "." if suite == "panel" else "/", owner, test)


# --- the list ---------------------------------------------------------------------


def load(path: Path) -> dict:
    """The record; a missing or damaged one is empty, a damaged row skipped."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data["tests"]
    except (OSError, ValueError, KeyError, TypeError):
        return {"version": 1, "tests": []}
    good = [r for r in rows if isinstance(r, dict)
            and r.get("suite") in suite_budget.SUITES
            and isinstance(r.get("id"), str) and isinstance(r.get("state"), str)] \
        if isinstance(rows, list) else []
    return dict(data, version=1, tests=good)


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    spare = path.with_name("%s.%d.tmp" % (path.name, os.getpid()))
    out = os.open(str(spare), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(out, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=1)
    os.replace(str(spare), str(path))


def entries(data: dict) -> dict:
    """`{(suite, id): entry}`, the first list under what was recorded since."""
    out = {(suite, key): {"suite": suite, "id": key, "state": state, "why": why,
                          "listed_at": SEED_AT, "since": SEED_AT}
           for suite, key, state, why in SEED}
    out.update({(r["suite"], r["id"]): dict(r) for r in data["tests"]})
    return out


def on_list(data: dict) -> list:
    return [r for r in data["tests"] if r["state"] == "proven"]


# --- the records -------------------------------------------------------------------


def _git(root: Path, *args: str) -> str:
    return suite_budget._git(root, *args) or ""


def build_merge(root: Path, folder: str) -> str:
    """The merge of the card built in `folder` into main, or `""`."""
    found = re.search(r"/card-([0-9a-f]{8})$", folder)
    if not found:
        return ""
    return _git(root, "log", "--first-parent", "--merges", "--format=%H", "-n1",
                "--fixed-strings", "--grep=Merge card/%s:" % found.group(1),
                "main").strip()


def changed_between(root: Path, old: str, new: str) -> "list | None":
    """The files that differ, or None where git cannot say."""
    out = suite_budget._git(root, "diff", "--name-only", "--no-renames", "-z",
                            old, new)
    return None if out is None else [p for p in out.split("\0") if p]


def build_changes(root: Path, folder: str) -> "list | None":
    """What the merged card built in `folder` changed, or None when its merge
    is not found."""
    merge = build_merge(root, folder)
    return (changed_between(root, merge + "^1", merge) or None) if merge else None


def card_of(text) -> str:
    """The card a worktree folder or a branch belongs to, else the text."""
    found = re.search(r"card[/-]([0-9a-f]{8})", str(text or ""))
    return found.group(1) if found else str(text or "")


def reaches(root: Path, changed: "list | None", path: Path) -> bool:
    """Whether `changed` reaches the test at `path`: the merge check's own
    reading, and the docs and data files the test names, a fixture it names
    read for what it names. True where that cannot be said."""
    if changed is None or landing_check.the_cards_own(root, changed, path):
        return True
    fed = [p for p in changed if p.startswith(("docs/", "plans/"))
           or p.endswith((".md", ".json"))]
    if not fed:
        return False
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        for data in (root / "host/tests/fixtures").rglob("*.json"):
            if data.name in text and data.parent.name in text:
                text += data.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True
    return any(Path(p).name in text for p in fed)


def _commit(text) -> str:
    """A commit's hash, or `""` for anything else a record holds."""
    text = str(text or "")
    return text if re.fullmatch(r"[0-9a-f]{7,64}", text) else ""


def same_test(root: Path, commit, suite: str, key: str, rel: str,
              read: dict) -> bool:
    """Whether the test reads now as it did at `commit`. False where that
    cannot be said. `read` holds the files already parsed."""
    commit = str(commit or "")
    if not _commit(commit.split("^", 1)[0]):
        return False
    texts = []
    for at in (commit, ""):
        if (at, rel) not in read:
            try:
                source = suite_budget._at(root, at, rel) if at \
                    else suite_budget._now(root, rel)
                read[(at, rel)] = suite_budget.items_of(suite, rel, source)
            except (suite_budget.Unreadable, OSError, ValueError):
                read[(at, rel)] = {}
        found = read[(at, rel)].get(key)
        texts.append(found[3] if found else "")
    return bool(texts[0]) and texts[0] == texts[1]


def _busy(load) -> bool:
    return isinstance(load, (int, float)) and \
        load >= landing_check.OVERLOAD_PER_CORE * (os.cpu_count() or 1)


def _busiest(runs: list, folder: str, after: float, before: float) -> "float | None":
    """The load of a red test run of `folder` in that time that was busy."""
    loads = [r["load_most"] for r in runs
             if after <= r["at"] <= before and r.get("code")
             and _busy(r.get("load_most"))
             and (str(r.get("cwd") or "") + os.sep).startswith(folder + os.sep)]
    return max(loads) if loads else None


def evidence(root: Path, home: Path, now: float) -> list:
    """Every red reading the records hold of a test that reads now as it did
    then: `(suite, id, at, where, load or None, the card or None)`. A red of a
    test edited since, or where that cannot be said, is dropped, as is one the
    change under test reaches."""
    out: list = []
    tree = Tree(root)
    read: dict = {}

    def path_of(name) -> "Path | None":
        found = parse_id(name)
        item = tree.item(*found) if found else None
        return root / item[0] if item else None

    def same(name, commit, path) -> bool:
        suite, key = parse_id(name)
        return same_test(root, commit, suite, key,
                         path.relative_to(root).as_posix(), read)

    def add(name, at, where, load=None, build=None):
        found = parse_id(name)
        if found and now - WINDOW <= at <= now + 60:
            out.append((*found, at, where, load, build))

    for row in _rows(home / landing_check.RERUN_NAME):
        path = path_of(row.get("test"))
        if path and same(row.get("test"), row.get("commit"), path):
            add(row.get("test"), row["at"], "a merge, then green alone",
                row.get("load") if _busy(row.get("load")) else None)
    for row in _rows(home / landing_check.STOPS_NAME):
        commit = _commit(row.get("commit"))
        changed = changed_between(root, commit + "^1", commit) if commit else None
        for one in row.get("tests") if isinstance(row.get("tests"), list) else []:
            if not isinstance(one, dict) or one.get("own", True):
                continue
            path = path_of(one.get("test"))
            if path and not reaches(root, changed, path) \
                    and same(one.get("test"), commit, path):
                add(one.get("test"), row["at"], "a merge",
                    row.get("load") if _busy(row.get("load")) else None,
                    card_of(row.get("branch")) or None)

    runs = _rows(home / "suite-runs.jsonl")
    built: dict = {}
    for row in _rows(home / "ship-runs.jsonl"):
        folder = str(row.get("root") or "")
        failed = row.get("failed_tests")
        if str(row.get("project")) != str(root) or not isinstance(failed, dict):
            continue
        load = _busiest(runs, folder, row["at"] - BUILD_SPAN, row["at"])
        if folder not in built:
            built[folder] = (build_merge(root, folder),
                             build_changes(root, folder))
        merge, changed = built[folder]
        then = _git(root, "rev-list", "-1", "--first-parent",
                    "--before=@%d" % row["at"], "HEAD").strip()
        for name in {n for ids in failed.values() if isinstance(ids, list)
                     for n in ids}:
            path = path_of(name)
            # The card's last tree, and main as it was at the run.
            if path and merge and not reaches(root, changed, path) \
                    and same(name, merge + "^2", path) \
                    and same(name, then, path):
                add(name, row["at"], "a card's build", load, card_of(folder))

    folder = str(root / full_run.FOLDER)
    for row in _rows(home / "full-runs.jsonl"):
        seconds = row.get("seconds")
        began = row["at"] - (seconds if isinstance(seconds, (int, float)) else 0)
        load = _busiest(runs, folder, began - BUILD_SPAN / 4, row["at"])
        for name in list(row.get("red") or []) + list(row.get("flaky") or []):
            path = path_of(name)
            if path and same(name, row.get("commit"), path):
                add(name, row["at"], "the night run", load)
    return out


def gather(root: Path, data: dict, home: Path, now: float) -> dict:
    """The list with what the records say now: new suspects, a proven or
    faulty test that is gone marked taken out, and an edited one starting again. A suspect
    no record supports any more goes, or says so where it was listed once."""
    tree = Tree(root)
    held = entries(data)
    for one in held.values():
        if one["state"] == "suspect":
            one["load"] = None  # only what the records still say can prove it
        if one["state"] in ("proven", "fault") \
                and tree.gone(one["suite"], one["id"]):
            one.update(state="taken out")
        elif one.get("text") and tree.item(one["suite"], one["id"]) \
                and tree.text(one["suite"], one["id"]) != one["text"]:
            one.update(state="repaired", since=now, text="")
    reds = collections.defaultdict(list)
    for suite, key, at, where, load, build in evidence(root, home, now):
        reds[(suite, key)].append((at, where, load, build))
    supported = set()
    for (suite, key), found in reds.items():
        one = held.get((suite, key))
        if one and one["state"] == "proven":
            continue
        since = one.get("since", 0.0) if one else 0.0
        found = sorted((r for r in found if r[0] > since), key=lambda r: r[0])
        if tree.item(suite, key) is None:
            continue
        busy = [r for r in found if r[2] is not None]
        builds = {r[3] for r in found if r[3]}
        if not busy and len(builds) < 2:
            continue
        at, where, load = (busy or found)[-1][:3]
        why = "red at load %d in %s" % (round(load), where) if load is not None \
            else "red in %d builds that did not touch it" % len(builds)
        supported.add((suite, key))
        held[(suite, key)] = {"suite": suite, "id": key, "state": "suspect",
                              "seen_at": at, "where": where, "why": why,
                              "load": None if load is None else round(load),
                              "since": since}
        if one and one.get("listed_at"):
            held[(suite, key)]["listed_at"] = one["listed_at"]
    for key, one in list(held.items()):
        if one["state"] != "suspect" or key in supported:
            continue
        if one.get("listed_at"):
            one["why"] = "no current record of it"
        else:
            del held[key]
    seeded = {(s, k): state for s, k, state, _why in SEED}
    return dict(data, tests=[
        one for key, one in sorted(held.items())
        if seeded.get(key) != one["state"] or one.get("text")
        or one.get("since") != SEED_AT])


# --- what goes with a test ----------------------------------------------------------


def first_sentence(root: Path, suite: str, key: str, rel: str) -> str:
    """The test's own first sentence, else its name in words."""
    name = re.split(r"::|\.", key)[-1]
    try:
        source = (root / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        source = ""
    said = ""
    if suite == "host":
        try:
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        and node.name == name:
                    said = ast.get_docstring(node) or ""
                    break
        except (SyntaxError, ValueError):
            pass
    else:
        above: list = []
        for line in source.splitlines():
            if re.search(r"\bfunc\s+%s\s*\(" % re.escape(name), line):
                said = " ".join(above)
                break
            if line.strip().startswith("///"):
                above.append(line.strip()[3:].strip())
            elif not line.strip().startswith("@"):
                above = []
    said = " ".join(said.split())
    if said:
        return re.split(r"(?<=[.!?]) ", said)[0][:200]
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).replace("_", " ")
    return re.sub(r"^test ", "", words.strip()).lower()[:200]


def lines_only_it_runs(record: "Path | None", key: str) -> "int | None":
    """The lines of the app that no other test runs, from the line record; None
    where the record does not hold the test."""
    if record is None:
        return None
    mine: set = set()
    others: set = set()
    seen = False
    try:
        with open(record, "rb") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                    here = {(path, n) for path, found in row["lines"].items()
                            for n in found}
                    name = row["id"].split("[", 1)[0]
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if name == key:
                    seen = True
                    mine |= here
                else:
                    others |= here
    except OSError:
        return None
    return len(mine - others) if seen else None


def describe(root: Path, tree: Tree, one: dict) -> None:
    """Fill in whether it is protected, what goes with it and what is gained."""
    suite, key = one["suite"], one["id"]
    rel = tree.item(suite, key)[0]
    one["protected"] = suite_budget.is_protected(
        suite, key, rel, suite_budget.protected_set(root))
    one["guard"] = bool(suite_budget.GUARDS.search(key)
                        or suite_budget.GUARDS.search(rel))
    alone = lines_only_it_runs(suite_budget.newest_record(), key) \
        if suite == "host" else None
    one["goes"] = first_sentence(root, suite, key, rel)
    one["lines"] = alone
    table = suite_budget.Table(suite, suite_budget.load_times(root))
    one["seconds"] = round(table.price(key, 1), 2)


# --- the proof ---------------------------------------------------------------------


def alone(root: Path, suite: str, key: str, name: str) -> str:
    """Three runs of one test by itself, through the merge check's own test
    line: `green`, `red`, or `none` when nothing was proved."""
    gate = suite + "_tests"
    env = landing_check.environment(os.environ)
    if suite == "panel":  # else `--only` runs whatever was built last
        built = landing_check.run(landing_check.queued(
            root, "", ["swift", "build", "--build-tests"],
            (landing_check.WAIT_SECONDS, landing_check.TEST_SECONDS),
            front=False), root / "panel", env)
        if built[0] != 0:
            return "none"
    for _ in range(landing_check.RERUN_TIMES if suite == "host" else 1):
        answer = landing_check.check(
            gate, root, str(root), env, landing_check.run,
            (landing_check.WAIT_SECONDS, landing_check.TEST_SECONDS),
            names=[name], front=False)
        if answer[0] == 0:
            continue
        proof = answer[4] if len(answer) > 4 else None
        named = landing_check.failed_tests(gate, proof) if proof else None
        return "red" if any(parse_id(n) == (suite, key)
                            for n in named or ()) else "none"
    return "green"


def quiet() -> bool:
    return os.getloadavg()[0] < (os.cpu_count() or 1)


def prove(root: Path, path: Path, *, run=alone, calm=quiet,
          now=time.time, sleep=time.sleep) -> dict:
    """Gather, then run each suspect. Writes the record and answers its counts."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = os.open(str(path.with_name(path.name + ".lock")),
                   os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("flaky list: a proof is already going")
            return {}
        started = now()
        data = gather(root, load(path), path.parent, started)
        save(path, data)
        suspects = [r for r in data["tests"] if r["state"] == "suspect"]
        proven = []
        tried = 0
        waited = 0
        # Those a green run can prove first.
        for one in sorted(suspects, key=lambda r: r.get("load") is None):
            if tried >= PROVE_MOST or now() - started > PROVE_SECONDS:
                break
            # The night's suites have just ended: give the Mac time to settle.
            while not calm() and waited < PROVE_SECONDS \
                    and now() - started < PROVE_SECONDS:
                sleep(CALM_WAIT)
                waited += CALM_WAIT
            if not calm():
                break
            tree = Tree(root)
            found = tree.item(one["suite"], one["id"])
            if found is None:
                one["state"] = "gone"
                continue
            tried += 1
            text = tree.text(one["suite"], one["id"])
            verdict = run(root, one["suite"], one["id"],
                          run_name(one["suite"], one["id"], found[0]))
            if Tree(root).text(one["suite"], one["id"]) != text:
                continue  # edited while it ran: nothing proved
            if verdict == "green" and one.get("load") is not None:
                one.update(state="proven", text=text, proven_at=round(now()),
                           listed_at=one.get("listed_at") or round(now()))
                describe(root, tree, one)
                proven.append(one)
            elif verdict == "red":
                # Only a red newer than this one suspects it again.
                one.update(state="fault", text=text, fault_at=round(now()),
                           since=round(now()))
            save(path, data)
        counts = {"suspects": len(suspects), "proven": len(proven),
                  "protected": sum(bool(r["protected"]) for r in proven)}
        data.update(proved_at=round(now()), last=counts)
        save(path, data)
    finally:
        os.close(lock)
    print("flaky list: %(suspects)d suspect(s), %(proven)d proven, "
          "%(protected)d of them protected" % counts)
    return counts


def stopped(home: Path, data: dict, since: float) -> list:
    """The merges since `since` that a test already on the list stopped."""
    listed = {key: one.get("listed_at") for key, one in entries(data).items()
              if one.get("listed_at")}
    out = []
    for row in _rows(home / landing_check.STOPS_NAME):
        if row["at"] < since:
            continue
        names = [one.get("test") for one in row.get("tests") or []
                 if isinstance(one, dict)]
        hit = [n for n in names if parse_id(n) in listed
               and row["at"] > listed[parse_id(n)]]
        if hit:
            out.append((row["at"], hit))
    return out


def report(root: Path, path: Path, now: float) -> list:
    data = load(path)
    tree = Tree(root)
    listed = on_list(data)
    out = ["flaky list: %d test(s) on the list" % len(listed)]
    for one in listed:
        out.append("  %s %s" % (one["suite"], one["id"]))
        out.append("    %s; %s; %s" % (
            one.get("why", ""),
            "protected: repair" if one.get("protected")
            else "looks like a safety check: repair it, or say why it may go"
            if one.get("guard") else "take out",
            "gone from the tree" if tree.item(one["suite"], one["id"]) is None
            else "still in the tree"))
        alone_lines = one.get("lines")
        out.append("    goes with it: %s (%s)" % (
            one.get("goes", ""), "lines only it runs: not measured"
            if alone_lines is None else "%d line(s) only it runs" % alone_lines))
    for state, title in (("suspect", "suspects, not proven yet"),
                         ("fault", "red alone on a quiet Mac, a real fault")):
        rows = [r for r in data["tests"] if r["state"] == state]
        if rows:
            out.append("%s: %d" % (title, len(rows)))
            out += ["  %s %s — %s" % (r["suite"], r["id"], r.get("why", ""))
                    for r in rows]
    history = [r for r in entries(data).values()
               if r["state"] in ("taken out", "repaired", "watched")]
    out.append("dealt with: %d" % len(history))
    out += ["  %s %s — %s, %s" % (r["suite"], r["id"], r["state"], r.get("why", ""))
            for r in sorted(history, key=lambda r: (r["suite"], r["id"]))]
    stops = stopped(path.parent, data, now - 14 * 86400)
    out.append("merges stopped by a listed test in the last 14 days: %d" % len(stops))
    out += ["  %s %s" % (datetime.datetime.fromtimestamp(at).strftime("%Y-%m-%d"),
                         ", ".join(names)) for at, names in stops]
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("verb", nargs="?", default="report",
                        choices=("report", "prove"))
    args = parser.parse_args(argv)
    try:
        root = full_run.main_checkout(Path(args.root))
    except (OSError, subprocess.SubprocessError) as error:
        print("flaky list: %s" % error)
        return 1
    if args.verb == "prove":
        prove(root, state_path())
    else:
        print("\n".join(report(root, state_path(), time.time())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
