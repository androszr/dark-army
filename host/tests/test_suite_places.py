"""`tools/suite_lock.py`: two big test runs at most.

The start rule as one table, the kinds, the room guard, the setting, and real
processes (old copies included) on a lock under `tmp_path`. Nothing here ever
touches the real line. Real-process cases that need a second run replace the
room guard through a small driver, never an environment switch.
"""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from dark_army_menubar import app as menubar_app
from dark_army_menubar.preferences import DEFAULTS

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools" / "suite_lock.py"
FIXTURES = REPO / "host/tests/fixtures/suite_lock"
OLD_TOOLS = (FIXTURES / "suite_lock_2026_12_22.py", FIXTURES / "suite_lock_2026_12_24.py")

#: Words that make a `python -c` command read as a kind (the start rule reads words).
WORDS = {"host": "pytest", "panel": "swift test", "phone": "simctl", "other": "plain"}

DRIVER = """import importlib.util, sys
spec = importlib.util.spec_from_file_location("suite_lock_driven", sys.argv[1])
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
tool.room = lambda *a: None
sys.exit(tool.main(sys.argv[2:]))
"""


def _load():
    spec = importlib.util.spec_from_file_location("suite_lock_places_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = _load()


@pytest.fixture
def lock(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "l"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(path))
    monkeypatch.delenv("DARK_ARMY_SUITE_LOCK_HELD", raising=False)
    monkeypatch.delenv("DARK_ARMY_SUITE_LOCK_TIMEOUT", raising=False)
    (tmp_path / "driver.py").write_text(DRIVER)
    return path


def _child(marks: Path, name: str, seconds: "float | None") -> str:
    """Marks its start and end. `None` seconds: it goes on until `let_go`, so
    no test counts on how fast a loaded Mac starts the next run."""
    pause = "time.sleep(%s)" % seconds if seconds is not None else (
        "[time.sleep(0.05) for _ in range(1200) if not os.path.exists(%r)]"
        % str(_gate(marks, name)))
    return ("import os, time; f=open(%r,'a'); f.write('start %s\\n'); f.flush(); %s; "
            "f.write('end %s\\n'); f.close()" % (str(marks), name, pause, name))


def _gate(marks: Path, name: str) -> Path:
    return marks.with_name("go-" + name)


@pytest.fixture
def runs(lock, tmp_path):
    """Start runs on the made-up line; all are ended when the test leaves."""
    started = []
    marks = tmp_path / "marks"

    def run(name: str, kind: str, seconds: "float | None" = 0.3, *flags: str, tool_path=None, wait=True):
        before = len(_tickets(lock))
        command = [sys.executable, "-c", _child(marks, name, seconds), WORDS[kind]]
        if tool_path is None:
            argv = [sys.executable, str(tmp_path / "driver.py"), str(TOOL)]
        else:
            argv = [sys.executable, str(tool_path)]
        with open(tmp_path / (name + ".err"), "w") as err:
            proc = subprocess.Popen([*argv, "--label", name, *flags, "--", *command],
                                    stdout=subprocess.DEVNULL, stderr=err,
                                    start_new_session=True)
        proc.said = Path(err.name).read_text
        started.append(proc)
        if wait:  # until it is in the line or already running
            _until(lambda: len(_tickets(lock)) > before or name in _started(marks))
        return proc

    run.marks = marks
    run.let_go = lambda name: _gate(marks, name).touch()
    yield run
    for proc in started:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            proc.wait()


def _tickets(lock: Path) -> list:
    folder = Path(str(lock) + ".queue")
    if not folder.is_dir():
        return []
    return sorted(n for n in os.listdir(folder) if not n.startswith("."))


def _until(check, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.05)
    raise AssertionError("the condition never came true")


def _events(marks: Path) -> list:
    if not marks.is_file():
        return []
    return [tuple(line.split()) for line in marks.read_text().splitlines()]


def _started(marks: Path) -> list:
    return [name for what, name in _events(marks) if what == "start"]


def _most_at_once(marks: Path, names=None) -> int:
    going, most = set(), 0
    for what, name in _events(marks):
        if names is not None and name not in names:
            continue
        going.add(name) if what == "start" else going.discard(name)
        most = max(most, len(going))
    return most


def _finish(*procs) -> list:
    codes = [proc.wait(timeout=90) for proc in procs]
    said = [proc.said() for proc in procs]
    assert codes == [0] * len(procs), said
    return said


def _setting(lock: Path, value) -> None:
    (lock.parent / "preferences.json").write_text(json.dumps({"suite_parallel": value}))


def _rows(lock: Path) -> list:
    path = lock.parent / "suite-runs.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


# --- the start rule, as one table ----------------------------------------------

NO_ROOM = "the Mac is busy"

# (id, mine, ahead, going {place: kind}, two allowed, room, place, words in why)
TURNS = [
    ("nothing-going-host-takes-second", "host", [], {}, True, None, 2, ""),
    ("nothing-going-phone-takes-first", "phone", [], {}, True, None, 1, ""),
    ("nothing-going-unknown-takes-first", "", [], {}, True, None, 1, ""),
    ("nothing-going-no-room-still-starts", "panel", [], {}, True, NO_ROOM, 2, ""),
    ("one-at-a-time-takes-first", "host", [], {}, False, None, 1, ""),
    ("host-beside-panel", "host", [], {2: "panel"}, True, None, 1, ""),
    ("panel-beside-host", "panel", [], {1: "host"}, True, None, 2, ""),
    ("phone-beside-host", "phone", [], {2: "host"}, True, None, 1, ""),
    ("phone-beside-panel", "phone", [], {2: "panel"}, True, None, 1, ""),
    ("host-beside-phone", "host", [], {1: "phone"}, True, None, 2, ""),
    ("host-beside-host", "host", [], {2: "host"}, True, None, None, "another host run is going"),
    ("panel-beside-panel", "panel", [], {1: "panel"}, True, None, None,
     "another panel run is going"),
    ("phone-beside-phone", "phone", [], {1: "phone"}, True, None, None,
     "another phone run is going"),
    ("unknown-goes-alone", "", [], {2: "host"}, True, None, None, "goes alone"),
    ("beside-an-unknown", "host", [], {1: ""}, True, None, None, "goes alone"),
    ("phone-waits-for-first-place", "phone", [], {1: "host"}, True, None, None, "first place"),
    ("two-going", "phone", [], {1: "host", 2: "panel"}, True, None, None, "two runs are going"),
    ("setting-one", "panel", [], {2: "host"}, False, None, None, "Settings allows one at a time"),
    ("no-room", "panel", [], {2: "host"}, True, NO_ROOM, None, NO_ROOM),
    ("ahead-that-fits-goes-first", "panel", ["host"], {}, True, None, None,
     "the run ahead starts first"),
    ("first-place-kept-for-unknown", "phone", [""], {2: "host"}, True, None, None,
     "the run ahead starts first"),
    ("kept-place-leaves-the-second-free", "panel", [""], {1: "host"}, True, None, 2, ""),
    ("kept-place-held-for-the-phone-ahead", "host", ["phone"], {2: "panel"}, True, None, None,
     "the run ahead starts first"),
    ("a-later-kind-passes-a-waiter-that-may-not", "panel", ["phone"], {1: "phone"}, True, None,
     2, ""),
    ("a-front-run-ahead-of-all", "host", ["panel"], {}, True, None, None,
     "the run ahead starts first"),
    ("a-same-kind-waiter-does-not-block", "panel", ["host"], {2: "host"}, True, None, 1, ""),
]


@pytest.mark.parametrize("mine, ahead, going, both, room, place, why",
                         [row[1:] for row in TURNS], ids=[row[0] for row in TURNS])
def test_turn(mine, ahead, going, both, room, place, why):
    got, said = tool.turn(mine, ahead, going, both, lambda: room)
    assert got == place, said
    assert why in (said or "")


def test_kinds_are_read_from_the_command():
    py = "python3"
    host = ["/x/host/.venv/bin/pytest", "-q", "-n", "8", "-p", "no:cacheprovider"]
    panel = ["sh", "-c", "swift build --build-tests && python3 ../tools/panel_tests.py"]
    phone = ["bash", "-c", "cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme "
             'BobPhone -destination "platform=iOS Simulator,name=iPhone Air" '
             '-skipPackagePluginValidation -derivedDataPath "/s/build/phone"']
    low = "/r/.claude/skills/buildidea/low-priority.sh"
    wrap = [low, "bash", "/r/.claude/skills/buildidea/gate.sh", "simulator", "--"]
    cases = [
        (host, "host"), (panel, "panel"), (phone, "phone"),
        ([low, *host], "host"), ([low, *panel], "panel"), (wrap + phone, "phone"),
        ([py, "-m", "pytest", "-q", "tests/test_x.py"], "host"),
        (["sh", "-c", "cd panel && swift test --filter X"], "panel"),
        # The merge check's second try of a few panel tests: no build before it.
        ([py, "../tools/panel_tests.py", "--only", "BoardTests"], "panel"),
        (["xcodebuild", "build", "-scheme", "BobPhone"], "phone"),
        (["bash", "gate.sh", "simulator-own", "--", "sh", "-c", "echo"], "phone"),
        (["xcrun", "simctl", "list"], "phone"),
        ([py, "tools/phone_look_pictures.py"], ""),
        ([py, "tools/phone_archive_check.py", "--since", "x"], ""),
        (["sh", "-c", "swift test && pytest"], ""),
        (["sh", "-c", "xcodebuild test && swift build"], ""),
        ([py, "-c", "pass"], ""),
        ([py, "-c", "open('/tmp/pytest-of-me/pytest-1/marks')"], ""),
    ]
    got = [(" ".join(c), tool.kind_of(c)) for c, _ in cases]
    assert got == [(" ".join(c), want) for c, want in cases]


def test_a_holder_line_says_the_kind_and_an_old_one_is_read_by_its_label():
    me = os.getpid()
    cases = [({"pid": me, "label": "x", "kind": "panel"}, "panel"),
             ({"pid": me, "label": "pytest-full"}, "host"),
             ({"pid": me, "label": "pytest-fast"}, "host"),
             ({"pid": me, "label": "swift"}, "panel"),
             ({"pid": me, "label": "phone"}, ""),
             ({"pid": me, "label": "sh"}, ""),
             ({"pid": 2 ** 30, "label": "pytest", "kind": "host"}, ""),
             ({}, "")]
    assert [tool.holder_kind(info) for info, _ in cases] == [want for _, want in cases]


# --- the room guard ------------------------------------------------------------


@pytest.mark.parametrize("load, pressure, free, age, has_room", [
    (14.3, 1, 45, 61, True),
    (14.4, 1, 45, 61, False),
    (1.0, 2, 60, 61, False),
    (1.0, 1, 44, 61, False),
    (1.0, 1, 60, 59, False),
    (None, 1, 60, 61, False),
    (1.0, None, 60, 61, False),
    (1.0, 1, None, 61, False),
], ids=["just-inside", "load", "pressure", "memory", "just-started",
        "no-load-reading", "no-pressure-reading", "no-memory-reading"])
def test_room_needs_every_figure(monkeypatch, load, pressure, free, age, has_room):
    readings = {"kern.memorystatus_vm_pressure_level": pressure, "kern.memorystatus_level": free}

    def loadavg():
        if load is None:
            raise OSError("no load")
        return (load, 0.0, 0.0)

    monkeypatch.setattr(tool.os, "cpu_count", lambda: 18)
    monkeypatch.setattr(tool.os, "getloadavg", loadavg)
    monkeypatch.setattr(tool, "read_sysctl", readings.get)
    why = tool.room(time.time() - age)
    assert (why is None) is has_room, why


def test_the_kernel_figures_read_on_this_mac():
    assert tool.read_sysctl("kern.memorystatus_vm_pressure_level") in (1, 2, 4)
    assert 0 <= tool.read_sysctl("kern.memorystatus_level") <= 100
    assert tool.read_sysctl("kern.no_such_figure") is None


# --- the setting ---------------------------------------------------------------


@pytest.mark.parametrize("stored, number", [
    (None, 2), ({}, 2), ({"suite_parallel": 1}, 1), ({"suite_parallel": 2}, 2),
    ({"suite_parallel": 3}, 1), ({"suite_parallel": "2"}, 1), ({"suite_parallel": True}, 1),
    ("{broken", 1), ([], 1),
], ids=["no-file", "no-key", "one", "two", "three", "a-word", "true", "broken", "a-list"])
def test_the_setting_is_read_beside_the_lock(tmp_path, stored, number):
    if stored is not None:
        text = stored if isinstance(stored, str) else json.dumps(stored)
        (tmp_path / "preferences.json").write_text(text)
    assert tool.both_places(tmp_path / "l") is (number == 2)
    if isinstance(stored, dict) and "suite_parallel" in stored:
        assert menubar_app._suite_parallel(stored["suite_parallel"]) == number


def test_the_tool_and_the_app_ship_the_same_number():
    assert tool.SUITE_PARALLEL_DEFAULT == DEFAULTS["suite_parallel"] == 2
    assert menubar_app._suite_parallel(DEFAULTS["suite_parallel"]) == 2


# --- real processes ------------------------------------------------------------


def test_a_host_and_a_panel_run_go_side_by_side(lock, runs):
    host = runs("h", "host", None)
    _until(lambda: _started(runs.marks) == ["h"])
    _finish(runs("p", "panel", 0.2))
    runs.let_go("h")
    _finish(host)
    assert _most_at_once(runs.marks) == 2
    rows = {row["label"]: row for row in _rows(lock)}
    assert rows["h"]["kind"] == "host" and rows["h"]["place"] == 2
    assert rows["p"]["kind"] == "panel" and "place" not in rows["p"]


@pytest.mark.parametrize("kind, why", [("host", "another host run is going"),
                                       ("phone", "another phone run is going")])
def test_two_of_one_kind_go_one_after_the_other(lock, runs, kind, why):
    first = runs("a", kind, None)
    _until(lambda: _started(runs.marks) == ["a"])
    second = runs("b", kind)
    _until(lambda: "waiting for" in second.said())
    runs.let_go("a")
    _, waited = _finish(first, second)
    assert _most_at_once(runs.marks) == 1
    assert "0 ahead of you: %s" % why in waited
    assert f"waiting for another suite (pid {first.pid}" in waited


def test_setting_one_stops_the_next_pair(lock, runs):
    _setting(lock, 2)
    host = runs("h", "host", None)
    _until(lambda: _started(runs.marks) == ["h"])
    _setting(lock, 1)
    panel = runs("p", "panel")
    _until(lambda: "waiting for" in panel.said())
    runs.let_go("h")
    _, waited = _finish(host, panel)
    assert _most_at_once(runs.marks) == 1
    assert "Settings allows one at a time" in waited


def test_a_killed_second_place_holder_frees_it(lock, runs):
    first = runs("a", "host", 60.0)
    _until(lambda: _started(runs.marks) == ["a"])
    first.send_signal(signal.SIGKILL)
    first.wait(timeout=60)
    try:
        started = time.monotonic()
        _finish(runs("b", "host"))
        assert time.monotonic() - started < 15
    finally:
        # The killed wrapper's sleeping child: its own session, started here.
        try:
            os.killpg(first.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def test_a_front_run_goes_next_and_a_later_kind_passes_a_waiter(lock, runs):
    host = runs("h1", "host", None)
    _until(lambda: _started(runs.marks) == ["h1"])
    waiting = runs("h2", "host")
    front = runs("h3", "host", 0.3, "--front")
    _finish(runs("p", "panel"))  # joined last, may go now
    runs.let_go("h1")
    _finish(host, waiting, front)
    started = _started(runs.marks)
    assert started.index("p") < started.index("h3") < started.index("h2"), started
    assert _most_at_once(runs.marks, {"h1", "h2", "h3"}) == 1


@pytest.mark.parametrize("old", OLD_TOOLS, ids=["12-22", "12-24"])
def test_old_copies_never_put_two_phone_runs_together(lock, runs, old):
    procs = [runs("%s%d" % (which, i), "phone", 0.2,
                  tool_path=old if which == "old" else None, wait=False)
             for i in range(2) for which in ("old", "new")]
    _finish(*procs)
    assert len(_started(runs.marks)) == 4
    assert _most_at_once(runs.marks) == 1


@pytest.mark.parametrize("old", OLD_TOOLS, ids=["12-22", "12-24"])
def test_an_old_waiter_gets_in_while_new_ones_keep_arriving(lock, runs, old):
    first = runs("p", "phone", None)
    _until(lambda: _started(runs.marks) == ["p"])
    before = len(_tickets(lock))
    waiter = runs("old", "phone", 0.2, tool_path=old, wait=False)
    if old != OLD_TOOLS[0]:  # the oldest copy polls the lock and takes no ticket
        _until(lambda: len(_tickets(lock)) > before)
    later = [runs("n%d" % i, "phone") for i in range(3)]
    runs.let_go("p")
    _finish(first, waiter, *later)
    started = _started(runs.marks)
    if old != OLD_TOOLS[0]:
        assert started[:2] == ["p", "old"], started
    assert "old" in started and _most_at_once(runs.marks) == 1


@pytest.mark.parametrize("front, old_copy", [(False, False), (True, False), (True, True)],
                         ids=["short-build", "front-run", "old-copys-front-run"])
def test_a_passer_does_not_undo_the_one_that_went_ahead(lock, monkeypatch, front, old_copy):
    """One front or short run goes ahead of a waiting test run, then the
    waiter: a run that passes into the other place must not reset that."""
    monkeypatch.setattr(tool, "room", lambda *a: None)
    # The 10-minute break of a quiet Mac: a merge being tested holds no new run.
    monkeypatch.setattr(tool, "merge_holds", lambda *a: False)
    short = not front
    queue = Path(str(lock) + ".queue")
    queue.mkdir()
    waiter = tool.Ticket(queue, kind="phone")
    waiter.write()
    fd = os.open(str(lock), os.O_RDWR | os.O_CREAT, 0o600)
    held = []
    try:
        if old_copy:  # an old copy writes its holder line and nothing else
            os.pwrite(fd, (json.dumps({"pid": os.getpid(), "label": "swift", "front": True,
                                       "since": int(time.time()) + 1}) + "\n").encode(), 0)
            fcntl.flock(fd, fcntl.LOCK_EX)
            turns = []
        else:
            turns = [tool.acquire(fd, lock, 0.0, "first", front, short, "phone")]
            assert turns[0] is not None and turns[0].place == 1
        other = os.open(str(lock), os.O_RDWR)
        held.append(other)
        passer = tool.acquire(other, lock, 0.0, "passer", kind="host")
        assert passer is not None and passer.place == 2
        held.append(passer.fd)
        fcntl.flock(fd, fcntl.LOCK_UN)  # the first run ends
        nxt = tool.Ticket(queue, front=front, short=short, kind="phone")
        mark = tool.FRONT_MARK if front else tool.SHORT_MARK
        assert nxt.target(fd).startswith(waiter.name + mark)
        # And the waiter is the one the place goes to.
        assert tool.acquire(fd, lock, 0.0, "second", front, short, "phone") is None
    finally:
        for extra in held:
            os.close(extra)
        os.close(fd)
        waiter.remove()


def test_merge_tested_an_ordinary_run_of_another_kind_waits_and_says_why(lock, runs):
    front = runs("f", "panel", None, "--front")
    _until(lambda: _started(runs.marks) == ["f"])
    other = runs("o", "host", 0.2)
    why = "a merge is being tested, so this run starts after it"
    _until(lambda: why in other.said())
    assert _started(runs.marks) == ["f"]
    runs.let_go("f")
    _finish(front, other)
    assert _started(runs.marks) == ["f", "o"] and _most_at_once(runs.marks) == 1


def test_merge_tested_during_a_rest_a_new_run_may_start(lock, runs):
    Path(str(lock) + ".slowed").write_text(json.dumps(
        {"slowed": [], "rest_until": time.time() + 500, "slowed_s": 2700,
         "ended": time.time()}))
    front = runs("f", "panel", None, "--front")
    _until(lambda: _started(runs.marks) == ["f"])
    other = runs("o", "host", 0.2)
    _finish(other)
    assert _started(runs.marks) == ["f", "o"]
    runs.let_go("f")
    _finish(front)


@pytest.mark.parametrize("line, holds", [
    ({"front": True}, True), ({"front": 1}, False), ({}, False)],
    ids=["front", "not-true", "ordinary"])
def test_merge_tested_only_a_living_merge_check_counts(tmp_path, line, holds):
    live = dict(line, pid=os.getpid())
    assert tool.merge_holds(tmp_path / "l", {1: live}) is holds
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    assert tool.merge_holds(tmp_path / "l", {1: dict(line, pid=dead.pid)}) is False


def test_merge_tested_a_front_run_beside_an_ordinary_one_as_before(lock, runs):
    first = runs("o", "host", None)
    _until(lambda: _started(runs.marks) == ["o"])
    front = runs("f", "panel", 0.2, "--front")
    _finish(front)
    assert _started(runs.marks) == ["o", "f"]
    runs.let_go("o")
    _finish(first)


# --- a program paused while it holds the turn lock ------------------------------

HELD_UP = "another program has held up the line for over a minute, so runs go one at a time"

#: Passes a held turn lock at once, with short sleeps. `PAUSE` stops the run
#: itself inside its first look, after the line and the places were read and
#: before a place is taken: the turn lock is held, every time.
PASSING = """import importlib.util, os, signal, sys, time
spec = importlib.util.spec_from_file_location("suite_lock_driven", %r)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
tool.room = lambda *a: None
tool.TURN_HELD = 0
tool.RECORD_WAIT = 0.05
sleep = time.sleep
time.sleep = lambda seconds: sleep(min(seconds, 0.05))
%s
sys.exit(tool.main(sys.argv[1:]))
"""
PAUSE = """real, seen = tool.both_places, []
def both_places(lock):
    if not seen:
        seen.append(True)
        os.kill(os.getpid(), signal.SIGSTOP)
    return real(lock)
tool.both_places = both_places"""


def _free(path: str) -> bool:
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    else:
        return True
    finally:
        os.close(fd)


def _stopped(proc) -> bool:
    state = subprocess.run(["/bin/ps", "-o", "state=", "-p", str(proc.pid)],
                           capture_output=True, text=True, timeout=30).stdout
    return state.strip().startswith("T")


def test_a_waiter_paused_with_the_turn_lock_is_passed_and_runs_once_later(lock, runs, tmp_path):
    plain, pausing = tmp_path / "passing.py", tmp_path / "pausing.py"
    plain.write_text(PASSING % (str(TOOL), ""))
    pausing.write_text(PASSING % (str(TOOL), PAUSE))
    # The front run here slows nobody else's programs on this Mac.
    (lock.parent / "preferences.json").write_text(json.dumps({"quiet_merges": False}))

    paused = runs("r", "host", 0.2, tool_path=pausing)
    _until(lambda: _stopped(paused))
    assert not _free(str(lock) + ".turn")
    assert _free(str(lock)) and _free(str(lock) + ".2")
    [ticket] = _tickets(lock)
    old = time.time() - 120
    os.utime(Path(str(lock) + ".queue") / ticket, (old, old))

    front = runs("f", "host", 0.2, "--front", tool_path=plain)
    _finish(front)
    other = runs("o", "host", None, tool_path=plain)
    _until(lambda: _started(runs.marks) == ["f", "o"])
    assert not _free(str(lock) + ".2")

    paused.send_signal(signal.SIGCONT)
    _until(lambda: "waiting for" in paused.said())
    assert _started(runs.marks) == ["f", "o"]
    runs.let_go("o")
    _finish(other, paused)

    assert _started(runs.marks) == ["f", "o", "r"]
    assert _most_at_once(runs.marks) == 1
    rows = {row["label"]: row.get("no_turn") for row in _rows(lock)}
    assert rows == {"f": True, "o": True, "r": None}


@pytest.fixture
def held(lock, monkeypatch):
    """The turn lock held by the test itself, which to a waiter is a paused
    program. `open` hands out descriptors, all closed afterwards."""
    monkeypatch.setattr(tool, "room", lambda *a: None)
    opened = []

    def open_(suffix: str = "", locked: bool = False) -> int:
        fd = os.open(str(lock) + suffix, os.O_RDWR | os.O_CREAT, 0o600)
        opened.append(fd)
        if locked:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd

    open_.turn = open_(".turn", locked=True)
    yield open_
    for fd in opened:
        os.close(fd)


def test_a_briefly_busy_turn_lock_is_only_waited_for(lock, held, monkeypatch, capsys):
    assert tool.TURN_HELD == tool.STALE_TICKET
    looks, touched = [], []
    real = tool._look
    monkeypatch.setattr(tool, "_look", lambda *a: looks.append(a) or real(*a))
    monkeypatch.setattr(tool.Ticket, "touch", lambda self: touched.append(self.name))
    fd = held()
    assert tool.acquire(fd, lock, 0.0, "a", kind="host") is None
    assert not looks and touched
    assert HELD_UP not in capsys.readouterr().err
    fcntl.flock(held.turn, fcntl.LOCK_UN)
    mine = tool.acquire(fd, lock, 0.0, "a", kind="host")
    assert mine.place == 2 and mine.also is None
    try:
        assert tool.holder(mine.fd)["kind"] == "host"
        assert _free(str(lock))
    finally:
        os.close(mine.fd)


@pytest.mark.parametrize("front", [False, True], ids=["ordinary", "front"])
def test_past_a_held_turn_lock_a_run_takes_both_places(lock, held, monkeypatch, capsys, front):
    monkeypatch.setattr(tool, "TURN_HELD", 0)
    fd = held()
    mine = tool.acquire(fd, lock, 0.0, "a", front, kind="host")
    assert mine.place == 1 and mine.fd == fd and mine.also is not None
    try:
        assert not _free(str(lock)) and not _free(str(lock) + ".2")
        assert tool.holder(fd)["kind"] == ""
        assert Path(str(lock) + ".2").read_text() == ""
        assert HELD_UP in capsys.readouterr().err
        assert tool.acquire(held(), lock, 0.0, "b", kind="panel") is None
    finally:
        os.close(mine.also)


@pytest.mark.parametrize("taken", ["", ".2"], ids=["first-in-use", "second-in-use"])
def test_past_a_held_turn_lock_a_place_in_use_is_waited_for(lock, held, monkeypatch,
                                                            capsys, taken):
    monkeypatch.setattr(tool, "TURN_HELD", 0)
    busy = held(taken, locked=True)
    assert tool.acquire(held(), lock, 0.0, "a", kind="host") is None
    assert ": %s — " % HELD_UP in capsys.readouterr().err
    fcntl.flock(busy, fcntl.LOCK_UN)
    assert _free(str(lock)) and _free(str(lock) + ".2")


def test_past_a_held_turn_lock_a_second_place_lost_gives_back_the_first(lock, held,
                                                                        monkeypatch):
    monkeypatch.setattr(tool, "TURN_HELD", 0)
    other = held(".2")

    def taken_meanwhile(_lock):
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True

    monkeypatch.setattr(tool, "both_places", taken_meanwhile)
    fd = held()
    assert tool.acquire(fd, lock, 0.0, "a", True, kind="host") is None
    assert _free(str(lock))
    assert os.fstat(fd).st_size == 0 and not Path(str(lock) + ".last").exists()

    def no_lock(*_args):
        raise AssertionError("the probe took a lock")

    monkeypatch.setattr(tool.fcntl, "flock", no_lock)
    assert list(tool.going_places(lock)) == [2]
