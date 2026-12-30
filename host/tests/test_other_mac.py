"""`tools/other_mac.py`: a run on another Mac, against a stand-in.

The stand-in is this Mac: the one ssh command is replaced by `/bin/sh` running
the same constant words with a home folder of its own, a small repository and a
`pytest` that only prints a summary. No other machine and no real suite is ever
reached.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from dark_army_daemon import enrollment, machine_runner, machine_watch

REPO = Path(__file__).resolve().parents[2]
ID = "0a1b2c3d"
#: What a quiet, plugged-in Mac answers, and no waiting.
CALM = '''
def power(text=None):
    there = lambda name: os.path.exists(os.path.expanduser("~/" + name))
    return (False, 9 if there("flat") else 26) if there("cable-out") else (True, 99)
stays_awake = lambda: True
on_screen = lambda: True
thermal = lambda: "normal"
disk_gb = lambda: 80
ticks = lambda: (0, 0, 0, 0)
busy = lambda before, after: 3.0
_said = said
said = lambda *argv: "yes" if "xcrun" in argv[0] else _said(*argv)
'''
SPEEDY = '''
LOOK, BEAT, POWER_EVERY, GIT = 0.0, 0.1, 0.0, %r
PATH = %r
find = lambda tool: "/bin/" + tool
xcode, metal = lambda: ("27.3", "27C47"), lambda: True
iphones = lambda: {"com.apple.CoreSimulator.SimRuntime.iOS-27-2": {"iPhone Air": "A-1"}}
swift_command = lambda kind, build, only, udid, real=swift_command: \\
    real(kind, build, only, udid).replace("swift build", "/bin/sh ../swift " + kind) \\
    .replace("xcodebuild test", "/bin/sh ../swift phone")
''' % (shutil.which("git"), os.environ["PATH"])
#: What stands for Swift and Xcode there: what was compiled before is still
#: beside it, and the words are the real tools' own.
SWIFT = r"""echo "$*" >> "$HOME/swift-said"
if [ -e "$HOME/pull" ]; then touch "$HOME/cable-out"; sleep 0.2; fi
if [ "$1" = panel ]; then
  [ ! -e "$HOME/broken" ] || echo "/x/A.swift:3:5: error: no such thing"
  [ ! -e "$HOME/broken" ] && [ ! -e "$HOME/no-net" ] && [ ! -e "$4/spoilt" ]; exit; fi
say() { echo "Test Case '-[BobPhoneTests.ArmTests $1]' started."
        [ "$2" != skipped ] || echo "x.swift:1: -[BobPhoneTests.ArmTests $1] : Test skipped - $3"
        echo "Test Case '-[BobPhoneTests.ArmTests $1]' $2 (0.1 seconds)."; }
say testA passed; say testB skipped "Set DARK_ARMY_LOOK_OUT to draw."
if [ -e "$HOME/red" ]; then say testC failed; fi
echo "Test Suite 'BobPhoneTests.xctest' passed at x."; echo " Executed 9 tests, with 0 failures (0 unexpected) in 1 s"
echo "Test Suite 'All tests' passed at x."; echo " Executed 3 tests, with 1 test skipped and 0 failures (0 unexpected) in 1 s"
[ ! -e "$HOME/red" ] || exit 65
"""
PANEL = r'''import os, sys
print("panel tests: 4 tests in 1 processes - logs in x")
print("panel tests: 2 of 4 after 10s")
print("panel class: BoardTests 0.1 4")
print("panel skip: -[BobPanelTests.BoardTests testPicture] : Test skipped - DARK_ARMY_LOOK_OUT is unset")
red, blind = (os.path.exists(os.path.expanduser("~/" + n)) for n in ("red", "blind"))
if blind:
    print("panel skip: -[BobPanelTests.BoardTests testRead] : Test skipped - Vision read no text")
if red:
    print("panel tests: failed: BobPanelTests.BoardTests/testA")
    print("panel tests: process 1 ended with code 1")
print("Executed 4 tests, with %d tests skipped and %d failures in 0.1 seconds" % (1 + blind, red))
sys.exit(red)
'''
#: What a run finds around it, and a red one when `$HOME/red` is there.
LOOKS = """{ umask; stat -f %Lp tests/test_a.py ../..; echo "${DARK_ARMY_ANALYTICS-unset}"; } > "$HOME/saw"
if [ -e "$HOME/red" ]; then
  for n in a "b[a word of theirs]" c d; do echo "FAILED tests/test_a.py::test_$n - boom"; done
  echo "5 failed, 1 passed in 0.1s"; exit 1
fi
"""
SAYS = {
    "green": 'echo "....  [ 60%]"; echo "5 passed, 1 skipped in 0.10s"',
    "red": 'echo "FAILED tests/test_a.py::test_x - boom"; '
           'echo "1 failed, 4 passed in 0.1s"; exit 1',
    "hang": 'echo $$ > "$HOME/pid"; sleep 60'}


def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_under_test",
                                                  REPO / "tools" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(root, *args) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        env=env, check=True, capture_output=True, text=True).stdout.strip()


def _script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + text + "\n")
    path.chmod(0o755)


@pytest.fixture(scope="module")
def ground(tmp_path_factory):
    """The card's folder, the other Mac's home and the programs sent there."""
    base = tmp_path_factory.mktemp("om")
    root, home = base / "p/.worktrees/card-0123abcd", base / "away"
    for name, text in (("host/requirements.txt", "a\n"), ("host/requirements-dev.txt", "b\n"),
                       ("host/tests/test_a.py", "x = 1\n"), (".gitignore", ".venv\nsecret\n"),
                       ("tools/panel_tests.py", PANEL), ("swift", SWIFT),
                       ("panel/Tests/BobPanelTests/BoardTests.swift", "final class BoardTests {\n" + "".join(
                           "    func test%s() {}\n" % n for n in ("A", "B", "Read", "Picture"))),
                       ("ios/BobPhoneTests/ArmTests.swift", "class ArmTests {\n" + "".join(
                           "    func test%s() {}\n" % n for n in "ABC")),
                       ("tools/suite_lock.py", "import os, sys\ndel sys.argv[:sys.argv.index('--')]\n"
                        "os.execvp(sys.argv[1], sys.argv[1:])\n")):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    _git(base, "init", "-q", "-b", "main", str(root))
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "one")
    there = home / ".dark-army-tests"
    (there / ".venv").mkdir(parents=True)
    _git(base, "clone", "-q", "--bare", str(root), str(there / "repo.git"))
    sources = base / "sources"
    shutil.copytree(REPO / "host/dark_army_daemon", sources, ignore=lambda _, names: [
        n for n in names if not n.startswith("machine_")])
    for name, more in (("machine_watch", CALM), ("machine_runner", SPEEDY)):
        with open(sources / (name + ".py"), "a") as handle:
            handle.write(more)
    return root, home, sources


@pytest.fixture
def away(ground, tmp_path, monkeypatch):
    """`(om, tool, folder, says)`: both tools set on the stand-in, a state folder
    with one machine that is on, and what `pytest` says there and here."""
    root, home, sources = ground
    om, tool = _load("other_mac"), _load("suite_lock")
    folder = tmp_path / "state"
    folder.mkdir()
    lock = folder / "l"
    for name in ("DARK_ARMY_SUITE_LOCK_HELD", "BOB_COMPANION_ORIGIN", "PYTEST_ADDOPTS",
                 "DARK_ARMY_TOOLING_ASLEEP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(lock))
    monkeypatch.chdir(root / "host")
    monkeypatch.setattr(om, "ROOT", root)
    monkeypatch.setattr(om, "SOURCES", sources)
    monkeypatch.setattr(om.link, "ssh_argv", lambda machine, where: [
        "/usr/bin/env", "HOME=%s" % home, "/bin/sh", "-c", om.link.REMOTE])
    monkeypatch.setattr(tool, "_elsewhere",
                        lambda *args: om.go(tool, *args))
    (folder / "test-machines.json").write_text(json.dumps(
        {"v": 1, "machines": [_machine()]}))
    copy = om.Copy(root)
    (home / ".dark-army-tests/.venv/dark-army-stamp").write_text(copy.take(_git(root, "rev-parse", "HEAD")).stamp())
    copy.close()

    def says(there="green", here="green"):
        _script(home / ".dark-army-tests/.venv/bin/pytest", SAYS[there])
        _script(root / "host/.venv/bin/pytest", SAYS[here])
    says()
    yield om, tool, folder, says
    _git(root, "reset", "-q", "HEAD")
    for name in _git(root, "ls-files", "-o", "--exclude-standard").splitlines():
        (root / name).unlink()


def _machine(key=ID, **more) -> dict:
    return {"id": key, "name": "Air", "address": "t@air.local", "on": True, "step": "done",
            "cores": 8, "memory_gb": 16, "kinds": {"cards": True, "merges": True}, **more}


def _run(tool, root) -> int:
    return tool.main(["--", str(root / "host/.venv/bin/pytest"), *tool.HOST_SUITE_ARGS])


def _rows(folder, name="suite-runs.jsonl") -> list:
    path = folder / name
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


# --- a run that ends there -------------------------------------------------------


def _a_project_run_over_the_same_wire(game, capfd) -> None:
    """Another project's checks, sent and played behind the wall: only a clear
    pass counts, the packages go once, and nothing of the run stays."""
    om, tool, folder, mod, _main, _card, first, home, _mine = game
    om.link.change_state(folder, ID, lambda s: s.update(projects={first: {"proved": True}}))
    there = home / ".dark-army-tests"
    capfd.readouterr()
    assert mod.main(tool, ["--run", "plays", "--variant", "1280x720", "--",
                           "smoke", "bad-one", "look", "skip"]) == 0
    assert json.loads(capfd.readouterr().out.splitlines()[-1]) == {
        "v": 1, "passed": ["smoke"], "failed": ["bad-one"], "left": ["skip", "look"], "why": ""}
    assert len(list((there / "packages").iterdir())) == 1
    assert not list((there / "runs").iterdir()) and not (home / ".model-trains").exists()
    listed = subprocess.run(["/bin/ps", "-axo", "command="], capture_output=True, text=True)
    assert "/bin/sleep 30" not in listed.stdout.splitlines()  # the child it left behind
    row = _rows(folder, "test-machine-runs.jsonl")[-1]
    assert (row["kind"], row["result"], row["passed"]) == ("project", "failed", 1)


def test_there_a_green_run_of_the_exact_copy_ends_there(ground, away, capfd, request):
    root, home, _sources = ground
    om, tool, folder, says = away
    says("green", "red")  # it must not run here
    (root / "new.txt").write_text("not committed\n")
    before = ((root / ".git/index").read_bytes(), _git(root, "count-objects"))
    assert _run(tool, root) == 0
    out = capfd.readouterr().out.splitlines()
    commit, tree = re.fullmatch(r"suite lock: tested on the other Mac: commit (\w{40}), "
                                r"tree (\w{40})", out[-2]).groups()
    assert re.fullmatch(r"5 passed, 1 skipped in \d+\.\d\ds", out[-1])
    assert ((root / ".git/index").read_bytes(), _git(root, "count-objects")) == before
    # The copy's tree is what a real commit of the same files has.
    _git(root, "add", "-A")
    assert _git(root, "write-tree") == tree != _git(root, "rev-parse", "HEAD^{tree}")
    [row] = _rows(folder)
    assert (row["elsewhere"], row["machine"], row["commit"], row["tree"], row["code"],
            row["suite"]) == (True, ID, commit, tree, 0, "host")
    [row] = _rows(folder, "test-machine-runs.jsonl")
    assert (row["machine"], row["kind"], row["card"], row["result"], row["passed"]) == \
        (ID, "cards", "0123abcd", "passed", 5)
    assert not (folder / "l.queue").exists()
    assert om.link.read_slots(folder / "l", ID) == []
    assert list((home / ".dark-army-tests/runs").iterdir()) == []
    if "DARK_ARMY_FAULT_BOX" not in os.environ:  # sandbox-exec cannot nest
        game = request.getfixturevalue("game")
        # Under load the stand-in's clear-up outlasts the wait before it is killed.
        request.getfixturevalue("monkeypatch").setattr(om, "GRACE", 60.0)
        _a_project_run_over_the_same_wire(game, capfd)


def test_cleared_told_to_stop_in_the_middle_leaves_nothing_there(ground, away, monkeypatch):
    root, home, _sources = ground
    om, tool, folder, says = away
    says("hang")
    (home / "pid").unlink(missing_ok=True)
    real = om.Talk.hear

    def hear(self, wait, told=None):
        if (home / "pid").exists():
            told.append(1)
            assert om.link.read_slots(folder / "l", ID)[0]["card"] == "0123abcd"
        return real(self, wait, told)
    monkeypatch.setattr(om.Talk, "hear", hear)
    assert _run(tool, root) == tool.EXIT_TIMEOUT
    assert _rows(folder)[0]["ended"] == "left"
    assert list((home / ".dark-army-tests/runs").iterdir()) == []
    with pytest.raises(ProcessLookupError):
        os.kill(int((home / "pid").read_text()), 0)


def test_swift_a_run_goes_there_and_a_few_red_ones_run_again_in_this_line(
        ground, away, said, monkeypatch, capfd, tmp_path):
    root, home, sources = ground
    om, tool, folder, _says = away
    monkeypatch.setattr(om, "_xcode_here", lambda: ("27.3", "27C47"))
    sim = "com.apple.CoreSimulator.SimRuntime.iOS-27-"
    monkeypatch.setattr(om, "_ask_xcode", lambda *_: json.dumps({"runtimes": [
        {"version": "27.2", "isAvailable": True, "identifier": sim + end}
        for end in ("1", "2", "2-iPhone19-4")]}))  # the last holds one model only
    (folder / "test-machines.json").write_text(json.dumps({"machines": [_machine(
        kinds={"cards": True, "panel": True, "phone": True})]}))
    # One copy of the folder for every run, which does not change meanwhile.
    frozen = om.Copy(root).freeze()
    close = frozen.close
    monkeypatch.setattr(frozen, "close", lambda: None)
    monkeypatch.setattr(frozen, "freeze", lambda: frozen)
    monkeypatch.setattr(om, "Copy", lambda _root: frozen)
    here = tmp_path / "bin"
    monkeypatch.setenv("PATH", "%s:%s" % (here, os.environ["PATH"]))
    marks = [home / n for n in ("red", "blind", "broken", "no-net", "pull", "flat", "cable-out")]

    def run(kind="panel", swift_here="exit 1", there=()):
        for mark in marks:
            mark.touch() if mark.name in there else mark.unlink(missing_ok=True)
        for name in ("swift", "xcodebuild"):
            _script(here / name, swift_here)
        text = tool.PANEL_SUITE if kind == "panel" else (
            'cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone '
            '-destination "platform=iOS Simulator,name=iPhone Air" '
            "-skipPackagePluginValidation -derivedDataPath x")
        monkeypatch.chdir(root / ("panel" if kind == "panel" else "."))
        code = tool.main(["--label", kind, "--", "sh", "-c", text])
        out = capfd.readouterr()
        return code, out.out.splitlines(), out.err

    assert om.link.not_now(_machine(kinds={"panel": True}), om.link.state_of({}, ID), "panel",
                           0, True) == "kind_off"  # switched on, but never tried
    om.link.change_state(folder, ID, lambda s: s.update(proved=["panel", "phone"]))
    kept = home / ".dark-army-tests/swift/tree"
    kept.mkdir(parents=True)
    (kept / "left.txt").write_text("of an earlier run")
    (kept / "swift").write_text("another's")
    shutil.copytree(root / "tools", kept / "tools")
    # What an earlier run's tests could plant: a filter that changes each file.
    repo = home / ".dark-army-tests/repo.git"
    (repo / "info").mkdir(exist_ok=True)
    (repo / "info/attributes").write_text("* filter=x\n")
    _git(repo, "config", "filter.x.smudge", "sed s/a/b/")
    # And a word that sends git to settings elsewhere, which start a program.
    shutil.copytree(repo, home / "planted", dirs_exist_ok=True)
    _git(home / "planted", "config", "core.fsmonitor", "touch %s; false" % (home / "ran"))
    _git(home / "planted", "config", "filter.x.smudge", "touch %s; cat" % (home / "ran"))
    (repo / "commondir").write_text(str(home / "planted"))
    same = (kept / "tools/panel_tests.py").stat().st_mtime_ns
    # The cable is pulled out meanwhile: the run goes on, and so does the machine.
    code, out, err = run("phone", there=["pull"])
    assert not err and (home / "cable-out").exists(), err
    assert (code, out[-1], out[-3]) == (
        0, "** TEST SUCCEEDED **", "Test Suite 'All tests' passed on the other Mac")
    assert out[-2].startswith("Executed 3 tests, with 1 tests skipped and 0 failures")
    assert "id=A-1" in (home / "swift-said").read_text()
    state = om.link.read_state(folder)[ID]
    assert (len(state["swift_times"]["phone"]), state["times"], state["rest_until"]) == (1, [], 0)
    # The kept folder holds exactly the copy, and an equal file keeps its date.
    assert (kept / "tools/panel_tests.py").stat().st_mtime_ns == same
    assert not (kept / "left.txt").exists() and (kept / "swift").read_text() == SWIFT
    # A build folder whose last build was cut off is made anew.
    build = kept.parent / "panel"
    build.mkdir()
    for name in ("spoilt", machine_runner.BUILDING):
        (build / name).write_text("")
    # Red there, or left out for that Mac's own reason: here, and only here, it counts.
    code, out, err = run(there=["red", "blind"], swift_here="exit 0")
    assert code == 0 and "1 failed on the other Mac and 1 could" in err
    assert out[-2].startswith("suite lock: tested on the other Mac: commit ")
    assert out[-1].startswith("Executed 4 tests, with 1 tests skipped and 0 failures in ")
    assert not (build / "spoilt").exists()
    assert not (home / "ran").exists() and not (build / machine_runner.BUILDING).exists()
    # A test can leave a link that leads out of it, even to nothing. A build's
    # own links stay in it.
    assert not machine_runner.leads_out(build)
    (build / "out").symlink_to(home / "nowhere")
    assert machine_runner.leads_out(build)
    (build / "out").unlink()
    (build / "good").write_text("")
    (build / "debug").symlink_to("good")
    os.link(build / "good", home / "second")
    assert machine_runner.leads_out(build)
    (home / "second").unlink()
    assert not machine_runner.leads_out(build)
    # A folder that cannot be listed, or not entered, may hide one: made new too.
    shut, listed = build / "shut", build / "listed"
    shut.mkdir()
    listed.mkdir()
    (listed / "link").symlink_to(home)
    shut.chmod(0o000)
    listed.chmod(0o400)
    assert machine_runner.leads_out(build)
    machine_watch.remove(build, "shut")
    assert not os.path.lexists(shut) and machine_runner.leads_out(build)
    machine_watch.remove(build, "listed")
    assert not os.path.lexists(listed) and not machine_runner.leads_out(build)
    # With such a link the folder is cleared before a build. A locked one outlives
    # that: then nothing is built there, though all else in it went.
    (build / "locked").symlink_to(home / "nowhere")
    os.chflags(build / "locked", stat.UF_IMMUTABLE, follow_symlinks=False)
    said_there = (home / "swift-said").read_text()
    code, out, err = run()
    os.chflags(build / "locked", 0, follow_symlinks=False)
    assert code and "chflags -h nouchg" in err and (home / "swift-said").read_text() == said_there
    assert os.listdir(build) == ["locked"]
    (build / "locked").unlink()
    (build / "good").write_text("")
    # Code that does not compile comes back at once: its folder stays, and
    # nothing rests.
    om.link.change_state(folder, ID, lambda s: s.update(swift_rest={}))
    code, out, err = run(there=["broken"])
    state = om.link.read_state(folder)[ID]
    assert code and "did not compile there" in err
    assert (state["rest_until"], state["swift_rest"]) == (0, {})
    assert (build / "good").exists() and not (build / machine_runner.BUILDING).exists()
    # Any other end before a test began is that Mac's: this kind rests there.
    code, out, err = run(there=["no-net"])
    state = om.link.read_state(folder)[ID]
    assert code and "did not start there" in err and list(state["swift_rest"]) == ["panel"]
    om.link.change_state(folder, ID, lambda s: s.update(swift_rest={}))
    said({"ready": True, "have": ""}, _done(
        code=1, failed=1, passed=3, unrun=[], names=["BobPanelTests.BoardTests/testA"]))
    assert run()[0] == 1
    assert [(r["kind"], r["result"], r["why_here"]) for r in
            _rows(folder, "test-machine-runs.jsonl")] == [
        ("phone", "passed", ""), ("panel", "passed", ""),
        *[("panel", "nothing", "unclear"), ("panel", "failed", "unclear")] * 3,
        ("panel", "failed", "")]
    close()
    # The few count for the card as the whole run they stand for.
    last = _rows(folder, tool.RECORD_NAME)[-1]
    assert (last["suite"], last["few"]) == ("panel", True)
    held = [{}]
    monkeypatch.setattr(tool, "going_places", lambda _: dict(enumerate(held)))
    monkeypatch.setattr(tool, "holder_kind", lambda _: "phone")
    assert [om.would_wait(tool, folder / "l", k) for k in ("cards", "panel", "phone")] \
        == [False, True, True]
    om.link.rest(folder, ID, "unclear", "panel")
    state = om.link.read_state(folder)[ID]
    ready = om.link.read_list(folder)[0]
    assert [om.link.not_now(ready, state, k, time.time(), True)
            for k in ("panel", "cards")] == ["resting", ""]
    # A class that never ran here proves nothing; one that skips here too is said.
    log = folder / "here.log"
    log.write_text("Test Case '-[M.A testB]' started.\n"
                   "x: -[M.A testB] : Test skipped - why\nTest Case '-[M.A testB]' skipped (0 s)\n")
    assert om._ran_here(str(log), "phone", ["M.A/testB"]) == 1
    assert om._ran_here(str(log), "phone", ["M.A/testB", "M.C/testB"]) is None
    assert not om._known(root, "phone")("BobPhoneWidgetTests.ArmTests")
    # It has the machine to itself, and one card says so.
    held = om.link.take_all(folder / "l", ID, {"kind": "panel"})
    assert om.link.take_slot(folder / "l", _machine(runs_at_once=2), {}) is None
    assert [r["kind"] for r in om.link.read_slots(folder / "l", ID, True)] == ["panel"]
    om._free(held)
    # A battery that is nearly flat ends it there. So does a crash count: a test
    # that began and never ended leaves no name, and then no name is enough.
    program = (sources / "machine_runner.py").read_text()
    assert "<= machine_link.BATTERY_STOP" in program and om.link.BATTERY_STOP == 10
    going = object.__new__(machine_runner.Run)
    going.__dict__.update(kind="phone", percent=0, last="", names=[], red=0, unrun=[],
                          top=False, strange=False, open=0, ran=set())
    going.swift("Test Case '-[BobPhoneTests.ArmTests testD]' started.")
    assert going.open == 1
    tree = root / "none"
    for name in ("BobPhoneTests", "BobPhoneWidgetTests"):
        (tree / "ios" / name).mkdir(parents=True)
    whole, one = {"only": []}, {"only": ["BobPhoneTests/ArmTests"]}
    assert machine_runner.all_asked(going, tree, one)
    assert not machine_runner.all_asked(going, tree, whole)  # a bundle never loaded
    for end, strange in (("5 before its last test", False), ("6", True)):
        going.swift("panel tests: process 2 ended with code " + end)
        assert going.strange is strange


# --- one that does not ------------------------------------------------------------


class Said:
    """A `Talk` that answers what it is given."""

    answers: list = []
    made = 0

    def __init__(self, machine, folder, head):
        type(self).made += 1
        self.head = head

    def send(self, data):
        pass

    def close(self):
        pass

    def hear(self, wait, told=None):
        got = self.answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got(self.head) if callable(got) else got

    first = lambda self, *_: self.hear(0)  # noqa: E731


@pytest.fixture
def said(away, monkeypatch):
    om, _tool, _folder, _says = away

    def give(*answers):
        monkeypatch.setattr(Said, "answers", list(answers))
        monkeypatch.setattr(Said, "made", 0)
        monkeypatch.setattr(om, "Talk", Said)
    return give


def _done(**more):
    return lambda head: {"done": True, "ids": [head["commit"], head["tree"]], "code": 0,
                         "seconds": 9, "passed": 5, "failed": 0, "skipped": 0, "other": 0,
                         "names": [], **more}


def test_off_it_runs_here_and_is_left_alone_for_a_while(ground, away, said, capfd):
    om, tool, folder, says = away
    says("green", "red")
    said(om.Nothing("battery"))
    assert _run(tool, ground[0]) == 1  # this Mac's own
    assert "its battery is under 25 %); running here as usual" in capfd.readouterr().err
    assert om.link.read_state(folder)[ID]["rest_why"] == "battery"
    assert _run(tool, ground[0]) == 1 and Said.made == 1  # not asked again
    assert "other Mac" not in capfd.readouterr().err
    assert [r["elsewhere_why"] for r in _rows(folder)] == ["battery", "resting"]
    assert [(r["machine"], r["why_here"], r["result"]) for r in
            _rows(folder, "test-machine-runs.jsonl")] == [
        ("", "battery", "failed"), ("", "resting", "failed")]


@pytest.mark.parametrize("words, why", [
    ("Host key verification failed.", "untrusted"), ("Connection refused", "unreachable")])
def test_off_a_connection_that_fails_has_its_own_word(away, monkeypatch, words, why):
    om, _tool, folder, _says = away
    monkeypatch.setattr(om.link, "ssh_argv", lambda *_: [
        "/bin/sh", "-c", "echo '%s' >&2; exit 255" % words])
    talk = om.Talk(_machine(), folder, {"do": "check"})
    try:
        with pytest.raises(om.Nothing, match=why):
            talk.first()
    finally:
        talk.close()


def test_hang_a_silent_machine_costs_its_time_limits_and_no_more(away, monkeypatch):
    om, _tool, folder, _says = away
    monkeypatch.setattr(om, "ASK", 0.02)
    monkeypatch.setattr(om, "GRACE", 0.05)
    monkeypatch.setattr(om.link, "ssh_argv", lambda *_: ["/bin/sleep", "60"])
    began = time.monotonic()
    talk = om.Talk(_machine(), folder, {"do": "check"})
    talk.send(b"x" * (1 << 20))  # nobody reads it
    with pytest.raises(om.Nothing, match="unreachable"):
        talk.first()
    talk.close()
    assert time.monotonic() - began < 5 and talk.proc.returncode is not None


def test_lost_only_a_clear_answer_counts(away):
    """Anything else is no answer at all: never green, never red."""
    om, _tool, _folder, _says = away
    head = {"commit": "a" * 40, "tree": "b" * 40}
    copy = type("C", (), head)

    def told(**more):
        return om.result_of(_done(**more)(head), copy, lambda name: "gone" not in name)
    assert told()["green"] and told()["total"] == 5
    assert not told(code=1, failed=1, names=["tests/test_a.py::t"])["green"]
    for bad in ({"ids": ["a" * 40, "c" * 40]}, {"done": 1}, {"passed": "5"}, {"passed": True},
                {"passed": 0}, {"passed": -1}, {"code": 1}, {"code": 76}, {"failed": 1},
                {"code": 1, "failed": 1, "names": ["tests/test_a.py::x\x1b[2J"]},
                {"code": 1, "failed": 1, "names": ["tests/test_gone.py::t"]},
                {"code": 1, "failed": 1, "names": ["tests/../../x.py::t"]},
                {"code": 1, "failed": 1, "names": "tests/test_a.py"},
                {"code": 1, "failed": 2, "names": ["tests/test_a.py::t"] * 2}):
        with pytest.raises(om.Nothing, match="unclear"):
            told(**bad)


def test_lost_in_the_middle_it_runs_here_in_its_first_place(ground, away, said, capfd):
    om, tool, folder, _says = away
    said({"ready": True, "have": ""}, {"beat": True, "percent": 5}, om.Nothing("lost"))
    began = time.time()
    assert _run(tool, ground[0]) == 0
    [row] = _rows(folder)
    assert "elsewhere" not in row and row["elsewhere_why"] == "lost"
    assert abs(row["joined"] / 1e9 - began) < 5 and row["kept"] is True
    assert "the other Mac proved nothing" in capfd.readouterr().err
    assert om.link.read_state(folder)[ID]["rest_until"] > began + 1000
    # Nor do 5 tests count where this Mac's last merge check had a hundred.
    (folder / "test-machines-state.json").write_text(json.dumps(
        {"machines": {ID: {"here_total": 100}}}))
    said({"ready": True, "have": ""}, _done())
    assert _run(tool, ground[0]) == 0 and _rows(folder)[-1]["elsewhere_why"] == "unclear"


@pytest.mark.parametrize("here, code", [("green", 0), ("red", 1)])
def test_red_there_only_this_macs_red_counts(ground, away, said, capfd, here, code):
    om, tool, folder, says = away
    says("green", here)
    said({"ready": True, "have": ""}, _done(code=1, failed=1, passed=4,
                                            names=["tests/test_a.py::test_x"]))
    assert _run(tool, ground[0]) == code
    row, out = _rows(folder)[-1], capfd.readouterr().out.splitlines()
    assert row["code"] == code and row["elsewhere"] is True
    assert row.get("there_only") == (None if code else 1)
    if not code:  # the limit on tests is judged here, whatever ran there
        rule = ground[0] / "tools/suite_budget.py"
        rule.write_text("print('test budget: host is over')\nraise SystemExit(1)\n")
        said({"ready": True, "have": ""}, _done())
        assert _run(tool, ground[0]) == 1
        assert capfd.readouterr().out.splitlines()[-3:] == [
            "test budget: host is over", "test budget: red", "5 passed in 9.00s"]
        with pytest.MonkeyPatch.context() as patch, pytest.raises(om.Nothing):
            patch.setattr(om, "_git", lambda *a, **k: str(ground[0]))
            patch.setattr(om.subprocess, "run", lambda argv, **k: (_ for _ in ()).throw(
                subprocess.TimeoutExpired(argv, 1)))
            om._over_budget(ground[0])
    if code:
        assert "FAILED tests/test_a.py::test_x - boom" in out
    else:
        assert out[-1] == "5 passed in 9.00s"


def test_red_a_stop_while_they_run_here_or_while_copying_starts_no_whole_run(
        ground, away, said, monkeypatch):
    om, tool, folder, _says = away
    stop = "kill -TERM %d" % os.getpid()
    _script(ground[0] / "host/.venv/bin/pytest", stop + "; sleep 1; exit 0")
    said({"ready": True, "have": ""}, _done(code=1, failed=1, names=["tests/test_a.py::t"]))
    assert _run(tool, ground[0]) == tool.EXIT_TIMEOUT

    def freeze(self):
        os.kill(os.getpid(), 15)
        raise fault
    monkeypatch.setattr(om.Copy, "freeze", freeze)
    for fault in (om.Nothing("unclear"), OSError()):
        assert _run(tool, ground[0]) == tool.EXIT_TIMEOUT
    assert [(r["ended"], r["code"]) for r in _rows(folder)] == [("left", tool.EXIT_TIMEOUT)] * 3
    assert om.link.read_state(folder)[ID]["rest_until"] == 0


def test_red_many_or_of_a_folder_that_moved_on_runs_whole_here(ground, away, said, capfd):
    root = ground[0]
    om, tool, folder, _says = away
    many = ["tests/test_a.py::t%d" % n for n in range(26)]

    def moved(head):
        (root / "later.txt").write_text("an edit meanwhile")
        return _done(code=1, failed=1, names=many[:1])(head)
    for answer, rests in ((_done(code=1, failed=26, names=many), True), (moved, False)):
        (folder / "test-machines-state.json").unlink(missing_ok=True)
        said({"ready": True, "have": ""}, answer)
        assert _run(tool, root) == 0
        assert "elsewhere" not in _rows(folder)[-1]
        assert (om.link.read_state(folder)[ID]["rest_until"] > time.time()) is rests


def test_frozen_a_new_file_like_a_key_keeps_the_run_here(ground, away):
    root = ground[0]
    om, _tool, _folder, _says = away
    assert set(enrollment._SECRET_GLOBS) <= set(om.SECRET_GLOBS)
    (root / "secret").write_text("ignored: it stays here and stops nothing")
    for name in (".env.local", ".ENV/plain", "ID_RSA", "Credentials-x.json", "a.pem"):
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).write_text("x")
        copy = om.Copy(root)
        with pytest.raises(om.Nothing, match="secret_file"):
            copy.freeze()
        copy.close()
        if name != "a.pem":
            (root / name).unlink()
    _git(root, "checkout", "-q", "-b", "side")
    _git(root, "add", "a.pem")
    _git(root, "commit", "-q", "-m", "a key, committed on the branch")
    _git(root, "mv", "a.pem", "notes.txt")
    _git(root, "commit", "-q", "-m", "and renamed: its commit would still travel")
    copy = om.Copy(root)
    try:
        for sent in (copy.freeze, lambda: copy.no_secrets(_git(root, "rev-parse", "HEAD"))):
            with pytest.raises(om.Nothing, match="secret_file"):
                sent()
    finally:
        copy.close()
        _git(root, "checkout", "-q", "main")
        _git(root, "branch", "-q", "-D", "side")
    _git(root, "add", "-f", "secret")  # the copy would lack it
    copy = om.Copy(root)
    with pytest.raises(om.Nothing, match="unclear"):
        copy.freeze()
    copy.close()


# --- who is asked --------------------------------------------------------------------


def test_wanted_only_an_ordinary_whole_run_of_a_work_folder(ground, away, monkeypatch):
    root = ground[0]
    om, tool, _folder, _says = away
    from types import SimpleNamespace as Args
    whole = [str(root / "host/.venv/bin/pytest"), *tool.HOST_SUITE_ARGS]

    def asks(command=whole, **more):
        return om.wanted(tool, command, Args(**{
            "front": False, "run_limit": None, "idle_limit": tool.IDLE_LIMIT,
            "memory_limit": tool.MEMORY_LIMIT, **more}))
    assert asks() == {"kind": "cards", "only": []}
    assert asks(whole + ["-x"]) is asks(front=True) is asks(run_limit=9.0) is None
    # The Mac app's tests and the iPhone's, whole or by class, as gate.sh says them.
    panel = "swift build --build-tests && python3 ../tools/panel_tests.py"
    phone = ('cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone '
             '-destination "platform=iOS Simulator,name=iPhone Air" '
             '-skipPackagePluginValidation -derivedDataPath "$SCRATCH/build/phone"')
    few = " -parallel-testing-enabled NO '-only-testing:BobPhoneTests/ArmTests'"
    behind = ["bash", ".claude/skills/buildidea/gate.sh", "simulator", "--", "sh", "-c"]
    monkeypatch.setenv("SCRATCH", "/s")
    air = {"kind": "phone", "only": [], "build": "/s/build/phone"}
    monkeypatch.chdir(root)
    assert asks(["sh", "-c", phone]) == asks([*behind, phone]) == air
    assert asks(["bash", "-c", phone + few]) == {**air, "only": ["BobPhoneTests/ArmTests"]}
    monkeypatch.setenv("IPHONE", "iPhone Air")
    assert asks(["sh", "-c", phone.replace("iPhone Air", "$IPHONE")]) == air
    assert asks(["sh", "-c", phone.replace("iPhone Air", "iPhone 17")]) is None
    own = ["bash", "gate.sh", "simulator-own", "--like", "iPhone Air", "--", "sh", "-c"]
    assert asks([*own, phone]) is None  # pictures: they land here
    assert asks(["sh", "-c", phone + " -resultBundlePath x"]) is asks(["sh", "-c", panel]) is None
    monkeypatch.chdir(root / "panel")
    assert asks(["sh", "-c", panel + " --only A B"]) == {"kind": "panel", "only": ["A", "B"]}
    assert asks(["sh", "-c", panel + " --write-times"]) is asks(["sh", "-c", phone]) is None
    assert asks(["sh", "-c", panel], front=True) is None
    assert om.wanted(tool, ["sh", "-c", panel], Args(
        front=False, run_limit=None, idle_limit=tool.IDLE_LIMIT,
        memory_limit=tool.MEMORY_LIMIT), "phone-pictures") is None
    for name, value in (("DARK_ARMY_LOOK_OUT", "/x"), ("BOB_COMPANION_ORIGIN",
                                                       "card-review-merge|x")):
        with monkeypatch.context() as patch:
            patch.setenv(name, value)
            assert asks(["sh", "-c", panel]) is None
    monkeypatch.chdir(root / "host")
    monkeypatch.setenv("BOB_COMPANION_ORIGIN", "card-review-merge|x")
    assert asks() is None
    monkeypatch.delenv("BOB_COMPANION_ORIGIN")
    monkeypatch.setattr(om, "ROOT", root / "elsewhere")
    assert asks() is None


def test_choose_the_fastest_that_may_and_two_at_most(away, monkeypatch):
    om, _tool, folder, _says = away
    link, asked = om.link, []
    keys = ["%08x" % n for n in range(6)]

    def listed(**more):
        machines = [_machine(k) for k in keys]
        for key, change in more.items():
            machines[int(key[1:])].update(change)
        (folder / "test-machines.json").write_text(json.dumps({"machines": machines}))

    def there(machine, *_args):
        asked.append(keys.index(machine["id"]))
        raise om.Nothing("busy")
    monkeypatch.setattr(om, "test_there", there)

    def order(kind="cards", **more):
        asked.clear()
        (folder / "test-machines-state.json").write_text(json.dumps({"machines": {
            keys[3]: {"times": [500, 510, 9000]}, keys[4]: {"times": [900]},
            **more.pop("states", {})}}))
        with pytest.raises(om.Nothing) as nothing:
            om.send(folder, folder / "l", kind, lambda: type("C", (), {"commit": "a" * 40}),
                    {}, **more)
        return list(asked), str(nothing.value)
    listed()
    assert order() == ([3, 4], "busy")
    now = time.time()
    listed(m0={"on": False}, m1={"kinds": {"cards": False}}, m2={"when": "busy"})
    assert order(states={keys[4]: {"seen": {"at": now, "thermal": "hot"}},
                         keys[3]: {"rest_until": now + 60},
                         keys[5]: {"seen": {"at": now, "charging": False}}}) == \
        ([], "hot")
    assert order(would_wait=True, states={keys[3]: {"rest_until": now + 60}})[0] == [4, 2]
    held = link.take_slot(folder / "l", link.clean(_machine(keys[3])), {})
    assert order()[0] == [4, 5]
    os.close(held)
    # Switched off, or another Mac, between the look and the place.
    listed()
    for change in ({"on": False}, {"address": "t@other"}):
        with monkeypatch.context() as patch:
            patch.setattr(link, "take_slot", lambda *args, real=link.take_slot: (
                listed(m3=change), real(*args))[1])
            assert order()[0] == [4, 0]
        listed()
    # One rule for its power: how full, and whether it would fall asleep.
    for power, word in (((True, 24, True, True), "battery"), ((False, 25, True, True), ""),
                        ((False, 90, True, False), "would_sleep"),
                        ((False, None, False, True), "unplugged"),
                        ((True, None, True, False), "")):
        assert link.power_says(*power) == word, power
    marks = {n: {m["id"]: m["words"] for m in om.looks({"battery": n}, "", ("27.3", "x", "iOS-27-2"))}
             for n in (24, 25)}
    assert (marks[24]["battery"], marks[25]["battery"], marks[25]["simulator"]) == (
        "Battery at 24 %", "Battery at 25 %", "No iPhone simulator with iOS 27.2")
    night = link.clean(_machine(when="night"))
    noon = time.mktime((2026, 12, 27, 12, 0, 0, 0, 0, -1))
    assert link.not_now(night, link.state_of({}, ID), "cards", noon, True) == "not_now"
    assert link.not_now(night, link.state_of({}, ID), "cards", noon - 9 * 3600, False) == ""


def test_the_one_command_beats_every_bad_setting(tmp_path, monkeypatch):
    link = _load("other_mac").link
    for bad in ("a.local", "-o@b", "a@-x", "a b@c", "a@b;c", "a@$(x)", "a@b:22", "a@b\n",
                "a@%h", "a@b/c", "ż@b", "a@" + "b" * 260, None):
        assert not link.valid_address(bad), bad
    monkeypatch.setenv("SECRET", "x")
    assert "SECRET" not in link.ssh_env() and set(link.ssh_env()) <= {
        "HOME", "USER", "LOGNAME", "PATH"}
    folder = tmp_path / "a b"
    (folder / "test-machines" / ID).mkdir(parents=True)
    (folder / "test-machines" / ID / "key").write_text("")  # ssh drops one it cannot find
    argv = link.ssh_argv(_machine(), folder)
    assert argv[:3] == ["/usr/bin/ssh", "-F", "/dev/null"] and argv[-3:] == \
        ["--", "t@air.local", link.REMOTE]
    told = subprocess.run([argv[0], "-G", *argv[1:-1]], capture_output=True,
                          text=True, check=True).stdout.splitlines()
    for line in ("batchmode yes", "stricthostkeychecking true", "identitiesonly yes",
                 "forwardagent no", "permitlocalcommand no", "hostkeyalias " + ID,
                 "clearallforwardings yes",
                 "globalknownhostsfile /dev/null", "requesttty false",
                 "identityfile %s/test-machines/%s/key" % (folder, ID),
                 "preferredauthentications publickey", "identityagent none"):
        assert line in told, line
    assert any(line.startswith("userknownhostsfile ") and "known_hosts" in line
               for line in told)


# --- preparing and the trial ----------------------------------------------------------------


def test_prepare_and_the_trial_prove_a_new_machine(ground, away, tmp_path, monkeypatch, capfd):
    _root, _home, sources = ground
    om, tool, folder, _says = away
    mine, home = tmp_path / "sources", tmp_path / "new"
    shutil.copytree(sources, mine)
    home.mkdir()
    with open(mine / "machine_runner.py", "a") as handle:
        handle.write("python = lambda: '/bin/python'\n"
                     "def pip(argv, gone):\n"
                     "    if 'venv' in argv:\n"
                     "        target = Path(argv[-1]) / 'bin'\n"
                     "        target.mkdir(parents=True)\n"
                     "        (target / 'pytest').write_text('''#!/bin/sh\n%s\n''')\n"
                     "        (target / 'pytest').chmod(0o755)\n" % (LOOKS + SAYS["green"]))
    monkeypatch.setattr(om, "SOURCES", mine)
    monkeypatch.setattr(om.link, "ssh_argv", lambda *_: [
        "/usr/bin/env", "HOME=%s" % home, "/bin/sh", "-c", om.link.REMOTE])
    lock = folder / "l"
    fd = om.link.take_slot(lock, om.link.clean(_machine()), {})
    assert om.prepare(folder, lock, ID, []) == 1 and "it is busy" in capfd.readouterr().out
    os.close(fd)
    held = om.link.take_all(lock, ID)
    assert om.link.take_slot(lock, om.link.clean(_machine()), {}) is None
    assert om.link.read_slots(lock, ID) == [] and om.link.read_slots(lock, ID, True)
    for fd in held:
        os.close(fd)
    # What is left of a copy of the project is no copy: Prepare makes it anew.
    broken = home / ".dark-army-tests.noindex/repo.git"
    (broken / "refs").mkdir(parents=True)
    (broken / "objects").symlink_to(mine)
    assert om.prepare(folder, lock, ID, []) == 0 and not (broken / "objects").is_symlink()
    assert list(mine.iterdir())
    assert json.loads(capfd.readouterr().out.splitlines()[-1]) == {"ok": True, "words": "Prepared"}
    assert os.readlink(home / ".dark-army-tests") == ".dark-army-tests.noindex"
    assert om.trial(folder, folder / "l", ID, []) == 0
    assert json.loads(capfd.readouterr().out.splitlines()[-1])["ok"] is True
    state = om.link.read_state(folder)[ID]
    assert state["proved"] == ["cards", "merges"] and len(state["times"]) == 1
    # Around the tests all is as on any Mac, inside a folder of the login's own.
    assert (home / "saw").read_text().split() == ["0022", "644", "700", "unset"]
    # A red one says which: all in a private file, no word of theirs in ours.
    (home / "red").touch()
    names = om.link.key_folder(folder, ID) / "trial-failed.txt"
    names.parent.mkdir(parents=True)
    assert om.trial(folder, folder / "l", ID, []) == 1
    words = json.loads(capfd.readouterr().out.splitlines()[-1])["words"]
    assert re.fullmatch(r"One whole run: 5 tests failed there, 0 min \d+ s\. First: "
                        r"test_a\.py::test_a, test_a\.py::test_b, test_a\.py::test_c\. "
                        r"The first 4 names: " + re.escape(str(names)), words)
    assert names.stat().st_mode & 0o777 == 0o600
    assert "::test_b[a word of theirs]\n" in names.read_text() and "1 more" in names.read_text()
    assert "test_a" not in (folder / "test-machine-runs.jsonl").read_text()
    # A test tool changed there since: nothing of a merge is tested with it.
    (home / ".dark-army-tests/.venv/bin/more").write_text("x")
    assert om.trial(folder, folder / "l", ID, []) == 1
    assert "needs Prepare again" in capfd.readouterr().out
    assert not names.exists(), "the trial before is still told of"
    assert tool is not None


# --- the merge check's shadow ------------------------------------------------------------


def test_matching_only_two_same_greens_count_and_one_wrong_yes_ends_it(away):
    om, _tool, _folder, _says = away

    def said(green, total=9, skipped=1):
        return {"green": green, "total": total, "skipped": skipped,
                "passed": total - skipped}
    state = {"trust": 4}
    for there, here, word, trust in (
            (said(True), said(True), "matched", 5), (said(True), said(True, 8), "", 5),
            (said(True), said(True, 9, 2), "", 5),
            (said(False), said(True), "only_there", 5), (said(False), said(False), "", 5),
            (None, said(True), "", 5), (said(True), None, "", 5),
            (said(True), said(False), "wrong_yes", 0)):
        assert om.compared(there, here) == word
        om.count_trust(state, word)
        assert state["trust"] == trust
    assert state["only_there"] == 1


def test_matching_the_shadow_tests_the_commit_and_reads_the_verdict(ground, away, monkeypatch):
    root = ground[0]
    om, tool, folder, _says = away
    monkeypatch.setattr(om.signal, "signal", lambda *_: None)
    monkeypatch.setattr(om.os, "nice", lambda _n: 0)
    (root / "later.txt").write_text("not part of the commit")
    commit, tree = _git(root, "rev-parse", "HEAD", "HEAD^{tree}").split()
    there = ground[1] / ".dark-army-tests"
    monkeypatch.setattr(om, "test_there", (lambda real: lambda machine, state, *rest: real(
        machine, {**state, "venv_digest": digest}, *rest))(om.test_there))
    verdict = folder / "test-machines" / "verdict-a.json"
    verdict.parent.mkdir(exist_ok=True)

    def follow(green=True, total=6):
        verdict.write_text(json.dumps({"commit": commit, "tree": tree, "green": green,
                                       "total": total, "passed": total - 1,
                                       "skipped": 1}))
        assert om.follow(tool, folder / "l", commit, root, verdict) == 0
        assert not verdict.exists()
        return om.link.state_of(om.link.read_state(folder), ID)["trust"]
    digest = "f" * 64  # test tools that somebody changed: nothing is compared
    assert follow() == 0
    digest = subprocess.run(
        [sys.executable, "-c", "import sys; from pathlib import Path; import machine_runner;"
         "print(machine_runner.digest(Path(sys.argv[1])))", str(there / ".venv")],
        env={"PYTHONPATH": str(om.SOURCES), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True, text=True, check=True).stdout.strip()
    (folder / "test-machines-state.json").unlink(missing_ok=True)
    assert follow() == 1
    assert om.link.read_state(folder)[ID]["here_total"] == 6
    assert follow(green=False) == 0
    assert [r["compared"] for r in _rows(folder, "test-machine-runs.jsonl")[-2:]] == [
        "matched", "wrong_yes"]
    assert not (folder / "suite-runs.jsonl").exists()  # it is no run of the line's


# --- another project's own checks --------------------------------------------------------

PLAYS = {"needs": {"node": 24, "chrome": True}, "packages": "pnpm",
         "command": ["node", "scripts/play.mjs", "{variant}", "{jobs}", "{names}"],
         "variants": ["1280x720"], "folders": ["STAND_IN_PLACES"], "results": "ok-failed",
         "trial": ["smoke", "rides"], "here": ["look"]}
#: What stands for `node` there is `/bin/sh`: this is its program. It says what
#: it was told by a play's name, and leaves a child behind that outlives it.
PLAYER = r"""variant=$1; shift 2; code=0
for n in "$@"; do
  case $n in
    bad*) echo "FAILED $n at $variant (1 s)"; code=1 ;;
    skip*) echo "NOT PLAYED $n at $variant (waited 1 s)"; [ $code = 1 ] || code=75 ;;
    *) echo "ok     $n at $variant (1 s)" ;;
  esac
done
/bin/sleep 30 >/dev/null 2>&1 &
[ -e .git ] && echo "ok     git-was-left at $variant (1 s)"
[ -r node_modules/x/index.js ] || code=1
exit $code
"""
SEALED = pytest.mark.skipif("DARK_ARMY_FAULT_BOX" in os.environ,
                            reason="already in a seal: sandbox-exec cannot nest")


def _declaration(**more) -> str:
    return json.dumps({"version": 1, "runs": {"plays": {**PLAYS, **more}}})


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    """`(main checkout, card folder, first commit)` of a small second project."""
    main = tmp_path_factory.mktemp("proj") / "game"
    for name, text in (("dark-army-tests.json", _declaration()), ("scripts/play.mjs", PLAYER),
                       (".gitignore", "node_modules\n.worktrees\n"), ("pnpm-lock.yaml", "v: 1\n")):
        (main / name).parent.mkdir(parents=True, exist_ok=True)
        (main / name).write_text(text)
    _git(main.parent, "init", "-q", "-b", "main", str(main))
    _git(main, "add", "-A")
    _git(main, "commit", "-q", "-m", "one")
    card = main / ".worktrees/card-89abcdef"
    _git(main, "worktree", "add", "-q", "-b", "card/x", str(card))
    for folder in (main, card):
        pack = folder / "node_modules/.pnpm/x@1/node_modules/x"
        pack.mkdir(parents=True)
        (pack / "index.js").write_text("1\n")
        (folder / "node_modules/.pnpm/lock.yaml").write_text("v: 1\n")
        (folder / "node_modules/x").symlink_to(".pnpm/x@1/node_modules/x")
    return main, card, _git(main, "rev-list", "--max-parents=0", "main")


@pytest.fixture
def game(ground, away, project, tmp_path, monkeypatch):
    """`away` with the project switched on, on both sides, and a stand-in Mac
    whose Node is `/bin/sh` and whose Chrome is a file."""
    _root, home, sources = ground
    om, tool, folder, _says = away
    main, card, first = project
    mine = tmp_path / "sources"
    shutil.copytree(sources, mine)
    for name, text in (
            ("machine_projects", "\nSWITCHED_ON = frozenset((%r,))\n" % first),
            ("machine_wall", "\nCHROME = os.path.expanduser('~/chrome')\n"
             "CHROME_SERVICES_PROVEN = True\n"
             "listening_ports = lambda: []\n"  # no real `lsof`
             "chrome_folders = lambda: [os.path.expanduser('~/T')]\n"),
            ("machine_watch", "\nlid_closed = lambda: False\n"),
            ("machine_runner", "\nfind = lambda tool: '/bin/sh'\nnode_major = lambda path: 24\n")):
        with open(mine / (name + ".py"), "a") as handle:
            handle.write(text)
    (home / "chrome").write_text("")
    for name in ("T", ".ssh"):
        (home / name).mkdir(exist_ok=True)
    (home / ".ssh/authorized_keys").write_text("a public key\n")  # as on any such Mac
    monkeypatch.setattr(om, "SOURCES", mine)
    monkeypatch.setattr(om.rules, "SWITCHED_ON", frozenset((first,)))
    monkeypatch.setenv("BOB_COMPANION_ORIGIN", "card-start|89abcdef")
    monkeypatch.chdir(card)
    return om, tool, folder, om.projects(), main, card, first, home, mine


@pytest.mark.parametrize("change", [
    {}, {"needs": {"node": 24, "xcode": True}}, {"surprise": 1}, {"version": 2},
    {"command": ["node", "scripts/play.mjs", "a; rm"]}, {"command": ["node", "../play.mjs"]},
    {"folders": ["DYLD_INSERT"]}, {"here": ["x" * 20000]}],
    ids=["good", "need", "key", "version", "shell", "dots", "dyld", "long"])
def test_project_declaration_is_read_strictly(change):
    from dark_army_daemon import machine_projects as rules
    body = dict(PLAYS, **{k: v for k, v in change.items() if k != "version"})
    text = json.dumps({"version": change.get("version", 1), "runs": {"plays": body}})
    if not change:
        assert rules.declared(text, "plays")["needs"] == {"node": 24, "chrome": True}
        return
    with pytest.raises(rules.Refused):
        rules.declared(text, "plays")


@pytest.mark.parametrize("case, why", [
    ("build", ""), ("review", "off"), ("main folder", "off"),
    ("changed", "test_tools_changed"), ("unproved", "kind_off")])
def test_project_who_may_go(game, monkeypatch, case, why):
    om, tool, folder, mod, main, card, first, _home, _mine = game
    om.link.change_state(folder, ID, lambda s: s.update(
        {} if case == "unproved" else {"projects": {first: {"proved": True}}}))
    if case == "review":
        monkeypatch.setenv("BOB_COMPANION_ORIGIN", "card-review-merge|x")
    if case == "changed":
        monkeypatch.setattr(mod, "_declaration_bytes", lambda _path: b"{}")

    def asks():
        return mod.may_go(tool, folder, str(main if case == "main folder" else card),
                          "plays", "1280x720", ["smoke", "look", "rides"])
    if why:
        with pytest.raises(om.Nothing, match=why):
            asks()
    else:
        got = asks()
        assert (got["send"], got["left"]) == (["smoke", "rides"], ["look"])
    assert mod._recorded("chrome_walled") == "not_ready"


@pytest.mark.parametrize("lines, code, want", [
    (["ok     a at v (1 s)", "ok     b at v (2 s)"], 0, (["a", "b"], [], [])),
    (["ok     a at v (1 s)", "FAILED b at v (2 s)", "--- b at v, all of it in x"], 1,
     (["a"], ["b"], [])),
    (["ok     a at v (1 s)", "NOT PLAYED b at v (not started)"], 75, (["a"], [], ["b"])),
    (["ok     a at v (1 s)", "ok     b at v (1 s)", "ok     b at v (1 s)"], 0, None),
    (["ok     a at v (1 s)"], 0, None),
    (["ok     a at v", "ok     b at v", "ok     other at v"], 0, None),
    (["ok     a at v (1 s)", "FAILED b at v (2 s)"], 0, None)],
    ids=["all", "red", "unplayed", "doubled", "missing", "stranger", "code"])
def test_project_answer_counts_only_a_clear_line_each(lines, code, want):
    from dark_army_daemon import machine_projects as rules
    got = rules.answer(lines, ["a", "b"], "v", code)
    assert got == (None if want is None else dict(zip(("passed", "failed", "left"), want)))


@pytest.mark.parametrize("spoil", ["lock", "link", "checksum"])
def test_project_packages_that_are_not_the_locked_ones_stay_here(tmp_path, spoil):
    from dark_army_daemon import machine_projects as rules
    packed, out = tmp_path / "nm", tmp_path / "p.tar"
    (packed / ".pnpm").mkdir(parents=True)
    (packed / ".pnpm/lock.yaml").write_text("v: 1\n")
    (tmp_path / "pnpm-lock.yaml").write_text("v: 2\n" if spoil == "lock" else "v: 1\n")
    if spoil == "link":
        (packed / "out").symlink_to("../pnpm-lock.yaml")
    with pytest.raises(rules.Refused):
        rules.locked(packed, (tmp_path / "pnpm-lock.yaml").read_bytes())
        total = rules.checksum(packed)
        rules.pack(packed, out)
        (tmp_path / "new").mkdir()
        rules.unpack(out, tmp_path / "new", total.replace(total[0], "0" if total[0] != "0" else "1"))


def test_project_trial_proves_it_and_a_lost_wall_takes_the_proof(game, monkeypatch, capfd):
    om, tool, folder, mod, main, card, first, _home, _mine = game
    proved = lambda: om.link.project_of(om.link.read_state(folder).get(ID, {}), first)["proved"]
    sent: list = []
    talk = type("T", (), {"send": lambda self, data: sent.append(data)})()

    def there(machine, state, folder_, copy, asleep, check, exists, tell, told, head, more,
              reader):
        more(talk, {"packages": True})  # it holds them already: not sent again
        assert not sent
        return reader({"done": True, "ids": [copy.commit, copy.tree], "code": 0, "seconds": 9,
                       "passed": head["names"], "failed": [], "left": []})
    monkeypatch.setattr(om, "test_there", there)
    assert mod.trial(tool, folder, folder / "l", ID, main, []) == 0 and proved()
    # The setup sheet's trial is the Python tests': a project's is not marked so.
    assert not _rows(folder, "test-machine-runs.jsonl")[-1].get("trial")
    helper = folder / "test-machines/elsewhere"
    assert helper.stat().st_mode & 0o777 == 0o700 and 'other_mac.py project "$@"' in helper.read_text()

    # A machine that rests is not asked for a project either.
    om.link.rest(folder, ID, "lost")
    capfd.readouterr()
    assert mod.main(tool, ["--run", "plays", "--variant", "1280x720", "--", "smoke"]) == 0
    assert json.loads(capfd.readouterr().out.splitlines()[-1])["why"] == "resting"
    om.link.change_state(folder, ID, lambda s: s.update(rest_until=0.0))

    def refused(*_args):
        raise om.Nothing("no_wall")
    monkeypatch.setattr(om, "test_there", refused)
    capfd.readouterr()
    assert mod.main(tool, ["--run", "plays", "--variant", "1280x720", "--", "smoke"]) == 0
    got = capfd.readouterr()
    assert json.loads(got.out.splitlines()[-1])["why"] == "no_wall" and "wall" in got.err
    assert not proved()
    om.link.change_state(folder, ID, lambda s: s.update(projects={first: {"proved": True}}))
    assert mod.trial(tool, folder, folder / "l", ID, main, []) == 1 and not proved()
    om.link.change_state(folder, ID, lambda s: s.update(projects={first: {"proved": True}}))
    assert mod.off(folder) == 0 and not helper.exists() and not proved()


@SEALED
def test_project_wall_that_cannot_be_put_up_is_said_before_anything_starts(tmp_path, monkeypatch):
    from dark_army_daemon import machine_runner, machine_wall
    monkeypatch.setattr(machine_wall, "SANDBOX", "/nonexistent")
    monkeypatch.setattr(machine_wall, "listening_ports", lambda: [])
    (tmp_path / "box").mkdir()
    # Chrome is refused before anyone asks whether it is installed.
    monkeypatch.setattr(machine_wall, "CHROME", "/nonexistent")
    found, wall = machine_runner.probe({"node": 1, "chrome": True}, tmp_path, tmp_path / "box")
    assert wall is None and ("wall", "no_wall") in found
    assert ("chrome", "chrome_walled") in found


def _listing_that_failed_is_not_an_empty_one(machine_wall, monkeypatch) -> None:
    def lsof(*_args, **_kwargs):
        return subprocess.CompletedProcess([], 1, "", said)
    with monkeypatch.context() as patched:
        patched.setattr(machine_wall.subprocess, "run", lsof)
        said = "lsof: WARNING: can't stat() a disk\n      Output may be incomplete.\n"
        assert machine_wall.listening_ports() == []
        said = "lsof: illegal option\n"
        with pytest.raises(machine_wall.WallError):
            machine_wall.listening_ports()


def test_project_look_names_every_missing_thing_and_sends_no_project(
        game, tmp_path, monkeypatch, capfd):
    om, _tool, folder, mod, main, _card, _first, home, mine = game
    _chrome_is_started_muted_whatever_the_project_asks(tmp_path)
    (home / "chrome").unlink()
    (home / ".netrc").write_text("never opened")
    (home / ".netrc").chmod(0o000)
    with open(mine / "machine_runner.py", "a") as handle:
        handle.write("\nnode_major = lambda path: 20\n")
    (home / ".dark-army-tests/packages").mkdir(exist_ok=True)
    sent = []
    real = om.Talk.send
    monkeypatch.setattr(om.Talk, "send", lambda self, data: (sent.append(data), real(self, data)))
    assert mod.look(folder, ID, main) == 1
    out = capfd.readouterr().out
    (home / ".netrc").unlink()
    assert "missing: it has no Google Chrome. Install it" in out
    assert "missing: it has no new enough Node" in out and ".netrc" in out
    assert not any(isinstance(d, Path) for d in sent) and len(sent) == 2


def _chrome_is_started_muted_whatever_the_project_asks(tmp_path) -> None:
    from dark_army_daemon import machine_wall
    script = tmp_path / "chrome"
    machine_wall.chrome_script(script, "/bin/echo")
    said = subprocess.run([str(script), "--headless", "--autoplay-policy=none"],
                          capture_output=True, text=True, check=True).stdout.split()
    assert said.index("--mute-audio") < said.index("--headless")
    assert "--no-sandbox" in said and "--use-mock-keychain" in said


def _sealed(tmp_path):
    from dark_army_daemon import machine_wall
    box, outside, home = tmp_path / "box", tmp_path / "beside", tmp_path / "home"
    for folder in (box, outside, home / ".ssh"):
        folder.mkdir(parents=True)
    (home / ".ssh/authorized_keys").write_text("a public key\n")
    (outside / "HEAD").write_text("ref\n")
    wall = machine_wall.build(box, ports=[])
    return machine_wall, wall, outside, home


@SEALED
def test_project_wall_refuses_every_way_out(tmp_path, monkeypatch):
    machine_wall, wall, outside, home = _sealed(tmp_path)
    _listing_that_failed_is_not_an_empty_one(machine_wall, monkeypatch)
    assert machine_wall._NO_CHROME in wall.text
    assert machine_wall._NO_CHROME not in machine_wall.build(wall.box, chrome=True, ports=[]).text
    machine_wall.check(wall, outside, outside / "HEAD", home)
    # With the bootstrap port left in place, a loaded job can be started.
    with monkeypatch.context() as patched:
        patched.setattr(machine_wall, "_LAUNCH",
                        "import os, sys; os.execv(sys.argv[1], sys.argv[1:])")
        with pytest.raises(machine_wall.WallError, match="kickstart"):
            machine_wall.check(wall, outside, outside / "HEAD", home)
    # And with the registered ports left in place, through one of them.
    launch = machine_wall._LAUNCH.replace("(ctypes.c_uint32 * 3)(0, 0, 0), 3", "None, 99")
    launch = launch.replace('sys.exit("the registered ports stayed")', "pass")
    assert launch != machine_wall._LAUNCH
    with monkeypatch.context() as patched:
        patched.setattr(machine_wall, "_LAUNCH", launch)
        with pytest.raises(machine_wall.WallError, match="registered"):
            machine_wall.check(wall, outside, outside / "HEAD", home)
    label = "dev.darkarmy.walltest.%d" % os.getpid()
    script = ('cat "$1/HEAD" && exit 1; echo x > "$1/new" && exit 2; mv "$1/HEAD" "$1/H" && exit 3;'
              ' ln "$1/HEAD" link && exit 4; kill -0 %d && exit 5;'
              ' /usr/bin/nc -z -G 1 192.0.2.1 80 && exit 6;'
              ' /bin/launchctl submit -l %s -- /usr/bin/true && exit 7; echo ran > inside'
              % (os.getpid(), label))
    try:
        done = subprocess.run(machine_wall.walled(["/bin/sh", "-c", script, "-", str(outside)], wall),
                              cwd=str(wall.box), capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, (done.returncode, done.stderr)
    finally:
        subprocess.run(["/bin/launchctl", "remove", label], capture_output=True)
    assert sorted(p.name for p in outside.iterdir()) == ["HEAD"]


@SEALED
def test_project_wall_each_line_taken_out_is_noticed(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    machine_wall, wall, outside, home = _sealed(tmp_path)
    lines = wall.text.splitlines()
    denies = [i for i, line in enumerate(lines) if line.startswith("(deny ")]
    assert {"(deny iokit-open*)", "(deny hid-control)"} <= set(lines)
    assert len(denies) >= 18
    machine_wall.check(wall, outside, outside / "HEAD", home)  # whole, it holds

    def noticed(at):
        weak = wall._replace(text="\n".join(lines[:at] + lines[at + 1:]) + "\n")
        try:
            machine_wall.check(weak, outside, outside / "HEAD", home)
        except machine_wall.WallError:
            return True
        return False
    with ThreadPoolExecutor(8) as pool:
        missed = [lines[at] for at, seen in zip(denies, pool.map(noticed, denies)) if not seen]
    assert not missed
