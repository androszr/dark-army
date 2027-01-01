"""`tools/quiet_mac.py`: running cards step back while a merge is tested.

Lists of made-up programs for the rules, real throwaway processes for the
effect. Every real-process case sets `DARK_ARMY_SUITE_LOCK` under `tmp_path`,
and the tool then never touches a program working outside that folder: no case
here may reach a real card.
"""

from __future__ import annotations

import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools" / "suite_lock.py"
QUIET = REPO / "tools" / "quiet_mac.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = _load("suite_lock_quiet_test", TOOL)
quiet = _load("quiet_mac_under_test", QUIET)

CARD = "/p/.worktrees/card-12345678"
OTHER = "/q/.worktrees/card-9abcdef0"
MERGING = "/p/.worktrees/card-aaaaaaaa"


# -- the rule: what is slowed ------------------------------------------------------


def _table(*rows):
    """rows of (pid, ppid, program, folder)."""
    table = {pid: (ppid, "s%d" % pid, 0.0, program) for pid, ppid, program, _ in rows}
    folders = {pid: folder for pid, _, _, folder in rows}
    return table, folders.get


def _picked(rows, spare_folder=None, spare_pids=(), within=None):
    table, folder_of = _table(*rows)
    return sorted(quiet.pick(table, folder_of, spare_folder, set(spare_pids), within))


#: An assistant, its own helpers and one command with a tree below it.
SESSION = [(10, 1, "claude", CARD),
           (11, 10, "/usr/bin/python3", CARD),
           (12, 10, "caffeinate", CARD),
           (13, 10, "/bin/zsh", CARD),
           (14, 13, "/opt/node", CARD),
           (15, 14, "Google Chrome", "/"),
           (16, 13, "/usr/local/bin/pytest", CARD)]


@pytest.mark.parametrize("rows, kwargs, expected", [
    (SESSION, {}, [13, 14, 15, 16]),
    ([(20, 1, "/opt/node", CARD), (21, 20, "Chrome", "/")], {}, [20, 21]),
    ([(20, 1, "/opt/node", CARD), (21, 20, "claude", CARD),
      (22, 21, "/bin/sh", CARD)], {}, [22]),
    ([(30, 1, "codex", CARD), (31, 30, "-bash", CARD)], {}, [31]),
    ([(30, 1, "grok", CARD), (31, 30, "/bin/dash", CARD), (32, 31, "fish", CARD)], {}, [31, 32]),
    # A nested assistant: skipped, with its helpers, but not its commands.
    ([(10, 1, "claude", CARD), (13, 10, "zsh", CARD), (17, 13, "claude", CARD),
      (18, 17, "python3", CARD), (19, 17, "bash", CARD), (20, 19, "swift", CARD)],
     {}, [13, 19, 20]),
    # The terminal's own shell is above the assistant, never below it.
    ([(1000, 1, "/bin/zsh", "/Users/me"), (10, 1000, "claude", CARD),
      (13, 10, "zsh", CARD)], {}, [13]),
    # A person's apps and a session in a main checkout.
    ([(40, 1, "Safari", "/"), (41, 1, "claude", "/Users/me/project"),
      (42, 41, "zsh", "/Users/me/project"), (43, 1, "node", "/Users/me/project")], {}, []),
    # The merging card's own folder, its review session too.
    ([(10, 1, "claude", MERGING), (13, 10, "zsh", MERGING), (14, 13, "node", CARD),
      (50, 1, "node", MERGING + "/host")], {"spare_folder": MERGING}, []),
    # The front run's tree and an old copy's tree.
    (SESSION, {"spare_pids": [13]}, []),
    ([(10, 1, "claude", CARD), (13, 10, "zsh", CARD), (14, 13, "python3", CARD),
      (15, 14, "pytest", CARD), (16, 10, "zsh", CARD)], {"spare_pids": [14]}, [13, 16]),
    # Two projects at once.
    ([(10, 1, "claude", CARD), (11, 10, "zsh", CARD),
      (20, 1, "claude", OTHER), (21, 20, "sh", OTHER)], {}, [11, 21]),
    # Nothing outside `within`, whatever the rest says.
    ([(10, 1, "claude", CARD), (11, 10, "zsh", CARD),
      (20, 1, "claude", OTHER), (21, 20, "sh", OTHER)], {"within": "/p"}, [11]),
    # A program no folder can be read for is left when `within` is set.
    ([(10, 1, "claude", CARD), (11, 10, "zsh", CARD), (12, 11, "sleep", None)],
     {"within": "/p"}, [11]),
    ([(10, 1, "claude", "/p/.worktrees-x/card"), (11, 10, "zsh", CARD)], {}, []),
], ids=["a-shells-tree", "an-orphan", "orphan-over-an-assistant", "codex", "grok",
        "nested-assistant", "terminal-shell", "apps-and-main-checkout", "merging-folder",
        "front-run-tree", "old-copys-tree", "two-projects", "within", "unreadable-folder",
        "not-a-card-folder"])
def test_picks_only_what_a_card_started(rows, kwargs, expected):
    assert _picked(rows, **kwargs) == expected


class Box:
    """A made-up Mac for the keeper: a table, folders and what was done to pids."""

    def __init__(self, lock: Path, rows, **kwargs):
        self.slowed, self.restored = [], []
        self.words: dict = {}
        self.set(rows)
        self.keeper = quiet.Keeper(
            lock, tool, owner=kwargs.pop("owner", 999999), spare_folder=None, within=None,
            read=lambda: self.table, folder_of=lambda pid: self.folders(pid),
            argv_of=lambda pid: self.words.get(pid),
            slow_one=lambda pid, start: self.slowed.append(pid),
            restore_one=lambda pid: self.restored.append(pid),
            birth=lambda pid: (self.table[pid][0], self.table[pid][1])
            if self.table and pid in self.table else None,
            children_of=lambda pid: [p for p, r in (self.table or {}).items() if r[0] == pid])

    def set(self, rows):
        self.table, self.folders = _table(*rows)


def test_picks_nothing_seen_only_once(tmp_path):
    box = Box(tmp_path / "l", SESSION)
    box.keeper.step()
    assert box.slowed == []
    box.keeper.step()
    assert sorted(box.slowed) == [13, 14, 15, 16]
    record = quiet.read_record(tmp_path / "l")
    assert sorted(p for p, _ in record["slowed"]) == [13, 14, 15, 16]
    assert record["cards"] == ["12345678"] and record["most"] == 4
    assert record["pid"] == os.getpid() and record["owner"] == 999999
    assert os.stat(str(tmp_path / "l.slowed")).st_mode & 0o777 == 0o600


def test_picks_a_short_hook_is_never_slowed(tmp_path):
    box = Box(tmp_path / "l", SESSION)
    box.keeper.step()
    box.set(SESSION[:3])
    box.keeper.step()
    assert box.slowed == []


def test_picks_the_old_copys_run_is_spared_by_its_holder_line(tmp_path, monkeypatch):
    lock = tmp_path / "l"
    monkeypatch.setattr(tool, "going_places",
                        lambda path: {1: {"pid": 13}, 2: {"pid": 99, "slowable": True}})
    box = Box(lock, SESSION)
    box.keeper.step()
    box.keeper.step()
    assert box.slowed == []


# -- the plays -----------------------------------------------------------------------

TRAINS = "/p/model-trains/.worktrees/card-12345678"
NEIGHBOUR = "/p/model-trains/.worktrees/card-9abcdef0"

#: One slowed shell with a build, then everything a play starts below it and
#: the look-alikes that stay slowed. (pid, ppid, program, folder), and words.
BUILD = [(10, 1, "claude", TRAINS), (13, 10, "zsh", TRAINS), (14, 13, "node", TRAINS)]
PLAY = [(21, 20, "node", TRAINS), (22, 21, "/opt/bin/node", TRAINS),
        (23, 22, "Google Chrome", TRAINS), (24, 23, "Google Chrome Helper", "/"),
        (25, 13, "node", TRAINS), (26, 20, "node scripts/play/run.mjs fumble", TRAINS),
        (27, 26, "Google Chrome", TRAINS)]
ALIKE = [(20, 13, "node", TRAINS), (30, 13, "node", TRAINS), (31, 13, "node", TRAINS),
         (32, 13, "node", "/p/other/.worktrees/card-12345678"), (33, 13, "node", TRAINS),
         (34, 13, "zsh", TRAINS), (35, 13, "node scripts/play/run.mjs start", TRAINS),
         (36, 13, "node", TRAINS)]
WORDS = {14: ["node", "scripts/build.mjs"],
         20: ["node", "/x/bin/pnpm", "play", "all"],
         21: ["node", "scripts/play/run.mjs", "all"],
         22: ["/opt/bin/node", TRAINS + "/scripts/play/run.mjs", "fumble"],
         25: ["node", "scripts/look/speed.mjs"],
         30: ["node", "/x/bin/vitest", "run", "scripts/look/marks.test.mjs"],
         31: ["node", "scripts/play/run.mjs", "start"],
         32: ["node", "scripts/play/run.mjs", "all"],
         36: ["node", "scripts/look/screen.mjs"],  # takes no place
         34: ["/bin/zsh", "-c", "node scripts/play/run.mjs all"],
         # A title written over the words (`pnpm play`): what follows is leftovers.
         26: ["node scripts/play/run.mjs fumble", "USER=me", ""],
         35: ["node scripts/play/run.mjs start", "", ""]}


def test_plays_keep_full_speed_while_the_rest_steps_back(tmp_path):
    lock = tmp_path / "l"
    box = Box(lock, BUILD)
    box.words.update(WORDS)
    box.keeper.step()
    box.keeper.step()
    assert sorted(box.slowed) == [13, 14]

    # Born below the slowed shell, so born slow: exactly the plays' trees are freed.
    box.set(BUILD + PLAY + ALIKE)
    box.keeper.step()
    assert sorted(box.restored) == [21, 22, 23, 24, 25, 26, 27]
    stays = [13, 14] + [row[0] for row in ALIKE]
    assert quiet.slowed_of(quiet.read_record(lock)) == {pid: "s%d" % pid for pid in stays}
    box.keeper.step()
    assert sorted(box.restored) == [21, 22, 23, 24, 25, 26, 27]

    # A shell becomes the play under the same pid and start time.
    becomes = [(40, 13, "zsh", TRAINS)]
    box.set(BUILD + PLAY + ALIKE + becomes)
    box.keeper.step()
    assert 40 in quiet.slowed_of(quiet.read_record(lock))
    box.words[40] = ["node", "scripts/play/run.mjs", "cheer"]
    box.set(BUILD + PLAY + ALIKE + [(40, 13, "node", TRAINS)])
    box.restored.clear()
    box.keeper.step()
    assert 40 in box.restored and 40 not in quiet.slowed_of(quiet.read_record(lock))

    # The play has gone and left its browser to launchd, in the card and elsewhere.
    box.set(BUILD + [(23, 1, "Google Chrome", TRAINS),
                     (24, 1, "Google Chrome Helper", "/private/tmp")])
    box.slowed.clear()
    box.keeper.step()
    box.keeper.step()
    assert box.slowed == []
    assert sorted(quiet.slowed_of(quiet.read_record(lock))) == [13, 14]

    # With `within`, a new play outside it is not touched.
    box.keeper.within = TRAINS
    box.words[50] = ["node", "scripts/play/run.mjs", "all"]
    box.set(BUILD + [(50, 13, "node", NEIGHBOUR)])
    box.restored.clear()
    box.keeper.step()
    box.keeper.step()
    assert 50 not in box.restored and 50 not in box.slowed


# -- the limits ----------------------------------------------------------------------

NOW = 1_000_000.0


@pytest.mark.parametrize("record, resting, slowed_s, rest_until", [
    ({}, False, 0.0, 0.0),
    ({"slowed_s": 44 * 60, "ended": NOW - 5}, False, 44 * 60, 0.0),
    ({"slowed_s": 45 * 60, "ended": NOW - 5}, True, 45 * 60, NOW + 600),
    ({"slowed_s": 45 * 60, "ended": NOW - 100, "rest_until": NOW + 500}, True,
     45 * 60, NOW + 500),
    ({"slowed_s": 45 * 60, "ended": NOW - 700, "rest_until": NOW - 1}, False, 0.0, 0.0),
    ({"slowed_s": 2000, "ended": NOW - 300}, False, 2000, 0.0),
    ({"slowed_s": 2000, "ended": NOW - 700}, False, 0.0, 0.0),
    ({"slowed_s": 2000, "ended": NOW + 5000}, False, 2000, 0.0),
    ({"slowed_s": 45 * 60, "ended": NOW - 5, "rest_until": NOW + 90000}, True,
     45 * 60, NOW + 600),
    ({"slowed_s": "junk", "ended": None, "rest_until": float("nan")}, False, 0.0, 0.0),
], ids=["fresh", "44-min", "45-min", "during-the-rest", "after-the-rest",
        "second-check-within-ten-minutes", "second-check-after-a-long-gap",
        "clock-set-back", "rest-far-ahead", "broken"])
def test_limits_phase(record, resting, slowed_s, rest_until):
    got = quiet.phase(record, NOW)
    assert (got["resting"], got["slowed_s"], got["rest_until"]) == (resting, slowed_s, rest_until)


def test_limits_the_documented_figures():
    assert (quiet.HOLD_MOST, quiet.REST) == (2700.0, 600.0)


def test_limits_a_hold_restores_at_the_limit(tmp_path):
    lock = tmp_path / "l"
    quiet.write_record(lock, {"slowed_s": 45 * 60, "ended": time.time() - 5})
    box = Box(lock, SESSION)
    box.keeper.step()
    box.keeper.step()
    assert box.slowed == []
    assert quiet.resting(lock, time.time())


# -- undoing ---------------------------------------------------------------------------


def _undo(tables, slowed, within=None, birth=None):
    """Run `undo` over successive tables; returns the pids given back."""
    given, seen = [], list(tables)

    def read():
        table = seen.pop(0) if len(seen) > 1 else seen[0]
        return table[0] if table else None

    folders = (tables[-1] or tables[0] or ({}, None))
    quiet.undo(slowed, read, folders[1] or (lambda pid: None), given.append,
               birth or (lambda pid: None), lambda pid: [], within)
    return sorted(given)


def test_undo_catches_children_born_during_a_pass():
    before = _table((5, 1, "zsh", "/x"), (6, 5, "node", "/x"))
    after = _table((5, 1, "zsh", "/x"), (6, 5, "node", "/x"), (7, 6, "node", "/x"))
    assert _undo([before, after], {5: "s5"}) == [5, 6, 7]


def test_undo_sweeps_every_program_in_a_card_folder():
    table = _table((5, 1, "zsh", "/x"), (8, 1, "node", CARD), (9, 1, "node", "/x"))
    assert _undo([table], {5: "s5"}) == [5, 8]


def test_undo_sweeps_only_within():
    table = _table((8, 1, "node", CARD), (9, 1, "node", OTHER))
    assert _undo([table], {77: "s77"}, within="/p") == [8]


def test_undo_leaves_a_pid_that_came_round():
    table = _table((5, 1, "zsh", "/x"))
    assert _undo([table], {5: "another start"}) == []


def test_undo_works_through_the_kernel_when_ps_is_refused():
    def birth(pid):
        return (1, "s%d" % pid)

    given = []
    quiet.undo({5: "s5", 6: "gone"}, lambda: None, lambda pid: None, given.append,
               birth, lambda pid: [50] if pid == 5 else [], None)
    assert sorted(given) == [5, 50]


def _at(seconds: float) -> str:
    """A start time in `ps`'s own words."""
    return " ".join(time.asctime(time.localtime(seconds)).split())


@pytest.mark.parametrize("ppid, born, folder, within, restored", [
    (1, 5.0, "/private/tmp", None, [8, 9]),
    (1, 0.0, "/private/tmp", None, [8, 9]),
    (1, -60.0, "/private/tmp", None, []),
    (400, 5.0, "/private/tmp", None, []),
    (1, 5.0, "/q/elsewhere", "/p", []),
    (1, 5.0, "/p/elsewhere", "/p", [8, 9]),
], ids=["born-since", "born-in-the-same-second", "born-before", "has-a-parent",
        "outside-within", "inside-within"])
def test_undo_reaches_a_program_left_to_launchd_since_the_hold(ppid, born, folder, within,
                                                              restored):
    first = 1_700_000_000.5
    table = {8: (ppid, _at(first + born), 0.0, "adb"), 9: (8, _at(first + born), 0.0, "worker")}
    given: list = []
    quiet.undo({}, lambda: table, lambda pid: folder, given.append, lambda pid: None,
               lambda pid: [], within, first=first)
    assert sorted(given) == restored


@pytest.mark.parametrize("helper_died", [False, True], ids=["at-the-end", "left-by-a-dead-helper"])
def test_undo_keeps_the_moment_the_hold_first_slowed(tmp_path, monkeypatch, helper_died):
    lock = tmp_path / "l"
    box = Box(lock, SESSION)
    box.keeper.step()
    assert not quiet.read_record(lock)["first"]
    box.keeper.step()
    first = quiet.read_record(lock)["first"]
    assert abs(first - time.time()) < 60
    # Born under a slowed command whose parent left before the next look.
    table = {88: (1, _at(time.time()), 0.0, "adb")}
    if not helper_died:
        box.keeper.read = lambda: table
        box.keeper.folder_of = lambda pid: "/private/tmp"
        box.keeper.finish()
        assert 88 in box.restored
    else:
        record = quiet.read_record(lock)
        record["slowed"] = []  # its commands had ended when the helper died
        quiet.write_record(lock, record)
        given: list = []
        monkeypatch.setattr(quiet, "restore", given.append)
        monkeypatch.setattr(quiet, "folder_of", lambda pid: "/private/tmp")
        fake = type("T", (), {"read_ps": staticmethod(lambda: table),
                              "birth": staticmethod(lambda pid: None),
                              "children_of": staticmethod(lambda pid: [])})
        monkeypatch.delenv("DARK_ARMY_SUITE_LOCK", raising=False)
        quiet.undo_left(lock, fake)
        assert given == [88]
    assert not quiet.read_record(lock)["first"]


@pytest.mark.parametrize("text", ["", "not json", "[1]", '{"slowed": "x"}',
                                  '{"slowed": [["a", 1], [], 3]}'],
                         ids=["empty", "junk", "list", "string", "bad-pairs"])
def test_undo_reads_a_broken_record_as_nothing(tmp_path, text):
    (tmp_path / "l.slowed").write_text(text)
    assert quiet.slowed_of(quiet.read_record(tmp_path / "l")) == {}
    quiet.undo_left(tmp_path / "l", tool)


def test_undo_left_waits_for_a_living_helper(tmp_path, monkeypatch):
    lock = tmp_path / "l"
    quiet.write_record(lock, {"slowed": [[5, "s5"]]})
    given = []
    monkeypatch.setattr(quiet, "restore", given.append)
    held = os.open(str(lock) + ".quiet", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        import fcntl
        fcntl.flock(held, fcntl.LOCK_EX)
        quiet.undo_left(lock, tool)
        assert quiet.slowed_of(quiet.read_record(lock)) == {5: "s5"}
    finally:
        os.close(held)


def test_undo_the_keeper_restores_a_moved_program(tmp_path):
    box = Box(tmp_path / "l", SESSION)
    box.keeper.step()
    box.keeper.step()
    # The command's shell ended and its child left the card folder.
    box.set([(10, 1, "claude", CARD), (14, 1, "/opt/node", "/private/tmp")])
    box.keeper.step()
    assert 14 in box.restored
    assert quiet.read_record(tmp_path / "l")["slowed"] == []


def test_undo_the_keeper_finishes_with_an_empty_record(tmp_path):
    lock = tmp_path / "l"
    box = Box(lock, SESSION)
    box.keeper.step()
    box.keeper.step()
    box.keeper.finish()
    assert set(box.restored) >= {13, 14, 15, 16}
    record = quiet.read_record(lock)
    assert record["slowed"] == [] and record["cards"] == []


# -- the switch ------------------------------------------------------------------------


@pytest.mark.parametrize("stored, on", [
    (None, True), ('{"quiet_merges": true}', True), ('{"quiet_merges": false}', False),
    ('{}', True), ("broken", True), ('{"quiet_merges": 0}', True), ("[false]", True),
], ids=["absent", "true", "false", "no-key", "broken", "zero", "not-a-dict"])
def test_switch_only_false_is_off(tmp_path, stored, on):
    if stored is not None:
        (tmp_path / "preferences.json").write_text(stored)
    assert quiet.switched_on(tmp_path / "l") is on


def test_switch_off_during_a_hold_restores(tmp_path):
    lock = tmp_path / "l"
    box = Box(lock, SESSION)
    box.keeper.step()
    box.keeper.step()
    (tmp_path / "preferences.json").write_text('{"quiet_merges": false}')
    box.keeper.step()
    assert set(box.restored) >= {13, 14, 15, 16}
    assert quiet.read_record(lock)["slowed"] == []
    box.keeper.step()
    box.keeper.step()
    assert len(box.slowed) == 4


def test_switch_off_holds_nobody_back(tmp_path):
    lock = tmp_path / "l"
    going = {1: {"pid": os.getpid(), "front": True}}
    assert tool.merge_holds(lock, going)
    (tmp_path / "preferences.json").write_text('{"quiet_merges": false}')
    assert not tool.merge_holds(lock, going)


# -- real programs ----------------------------------------------------------------------


def _real_hold_going() -> bool:
    """A real merge check is slowing real cards, so it may slow these too."""
    try:
        record = json.loads(Path.home().joinpath(
            ".dark-army", "heavy-suite.lock.slowed").read_text(encoding="utf-8"))
        return bool(record.get("slowed")) and tool._alive(int(record.get("pid") or 0))
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def _priority(pid: int) -> int:
    done = subprocess.run(["/bin/ps", "-o", "pri=", "-p", str(pid)],
                          capture_output=True, text=True, timeout=10)
    return int(done.stdout.split()[0])


def _until(check, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.05)
    raise AssertionError("the condition never came true")


class World:
    """A made-up card with one assistant and its spinning command."""

    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.lock = tmp_path / "l"
        self.card = tmp_path / "model-trains" / ".worktrees" / "card-12345678"
        self.card.mkdir(parents=True)
        self.started = []

    def start(self, argv, **kwargs) -> subprocess.Popen:
        proc = subprocess.Popen(argv, start_new_session=True, **kwargs)
        self.started.append(proc)
        return proc

    def assistant(self, command: str = "while :; do :; done") -> int:
        """The pid of the command's shell, below a fake assistant."""
        script = self.tmp / "command.sh"
        script.write_text(command + "\n")
        inner = "/bin/sh %s; true" % script
        proc = self.start(["/bin/bash", "-c", 'exec -a claude /bin/bash -c "$1"', "x", inner],
                          cwd=str(self.card))
        _until(lambda: tool.children_of(proc.pid))
        self.assistant_proc = proc
        return tool.children_of(proc.pid)[0]

    def front(self) -> subprocess.Popen:
        """A merge check going until `go` is written; its command exits 7."""
        go = self.tmp / "go"
        code = ("import os, sys, time\n"
                "for _ in range(2400):\n"
                "    if os.path.exists(sys.argv[1]): sys.exit(7)\n"
                "    time.sleep(0.05)\n")
        return self.start([sys.executable, str(TOOL), "--front", "--", sys.executable,
                           "-c", code, str(go)], cwd=str(self.tmp),
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def finish(self):
        (self.tmp / "go").touch()

    def record(self) -> dict:
        return quiet.read_record(self.lock)

    def end(self):
        (self.tmp / "go").touch()
        for proc in self.started:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            proc.wait()


@pytest.fixture
def world(tmp_path, monkeypatch):
    if _real_hold_going():
        pytest.skip("a real merge is being tested: its hold would reach these programs")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(tmp_path / "l"))
    monkeypatch.setenv("DARK_ARMY_QUIET_LOOK", "0.3")
    monkeypatch.delenv("DARK_ARMY_SUITE_LOCK_HELD", raising=False)
    monkeypatch.delenv("BOB_COMPANION_ORIGIN", raising=False)
    made = World(tmp_path)
    yield made
    made.end()


def _slow(pid: int) -> bool:
    return _priority(pid) <= 4


def test_merge_quiet_slows_and_then_gives_full_speed_back(world):
    # Two stand-in plays, each with a spinning child as its browser, started on a
    # signal: one as `node <script>`, one with that line written over its name.
    play = world.card / "scripts" / "play" / "run.mjs"
    play.parent.mkdir(parents=True)
    pidfiles = [world.tmp / "cheer.pids", world.tmp / "fumble.pids"]
    body = ("/bin/sh -c 'while :; do :; done' &\necho $$ $! > %s/$1.pids\n"
            "while :; do :; done\n" % world.tmp)
    play.write_text(body)
    (world.tmp / "renamed.sh").write_text(body)
    (world.tmp / "plain.sh").write_text("exec -a node /bin/bash scripts/play/run.mjs cheer\n")
    (world.tmp / "titled.sh").write_text(
        "exec -a 'node scripts/play/run.mjs fumble' /bin/bash %s/renamed.sh fumble\n" % world.tmp)
    shell = world.assistant("trap '/bin/bash %s/plain.sh & /bin/bash %s/titled.sh &' USR1; "
                            "while :; do :; done" % (world.tmp, world.tmp))
    assert not _slow(shell)
    front = world.front()
    # The record first: a crowded machine lowers a priority by itself.
    _until(lambda: shell in quiet.slowed_of(world.record()))
    _until(lambda: _slow(shell))
    record = world.record()
    assert shell in quiet.slowed_of(record) and record["cards"] == ["12345678"]
    within = os.path.realpath(str(world.tmp))
    for pid in quiet.slowed_of(record):
        folder = quiet.folder_of(pid)
        assert folder is None or folder == within or folder.startswith(within + "/")
    os.kill(shell, signal.SIGUSR1)
    _until(lambda: all(f.exists() and len(f.read_text().split()) == 2 for f in pidfiles))
    pids = [int(word) for f in pidfiles for word in f.read_text().split()]
    # Born slow below the slowed shell, and freed while the shell stays slow.
    _until(lambda: not any(_slow(pid) for pid in pids))
    assert _slow(shell) and front.poll() is None
    world.finish()
    assert front.wait(timeout=30) == 7
    _until(lambda: not _slow(shell))
    _until(lambda: world.record()["slowed"] == [])
    assert world.assistant_proc.poll() is None  # nothing was stopped


def test_merge_quiet_ends_when_the_check_is_force_killed(world):
    shell = world.assistant()
    front = world.front()
    _until(lambda: _slow(shell))
    front.kill()
    front.wait(timeout=10)
    _until(lambda: not _slow(shell), 20)


def test_merge_quiet_is_ended_by_the_next_run_when_the_helper_died_too(world):
    shell = world.assistant()
    front = world.front()
    _until(lambda: _slow(shell))
    helper = world.record()["pid"]
    os.kill(helper, signal.SIGKILL)  # the helper this test's own run started
    front.kill()
    front.wait(timeout=10)
    _until(lambda: not tool._alive(helper))
    assert _slow(shell)
    done = subprocess.run([sys.executable, str(TOOL), "--", "true"], cwd=str(world.tmp),
                          capture_output=True, timeout=60)
    assert done.returncode == 0
    _until(lambda: not _slow(shell), 20)
    assert world.record()["slowed"] == []


def test_merge_quiet_gives_back_a_detached_program_born_while_slowed(world):
    """A program started by a slowed command whose parent leaves at once and
    which works outside the card folder: nobody records it."""
    pidfile = world.tmp / "detached.pid"
    (world.tmp / "spin.sh").write_text("while :; do :; done\n")
    (world.tmp / "detach.sh").write_text(
        "cd %s\n/bin/sh spin.sh &\necho $! > %s\n" % (world.tmp, pidfile))
    shell = world.assistant("trap '/bin/sh %s' USR1; while :; do :; done"
                            % (world.tmp / "detach.sh"))
    front = world.front()
    _until(lambda: _slow(shell))
    os.kill(shell, signal.SIGUSR1)
    _until(lambda: pidfile.exists() and pidfile.read_text().strip())
    detached = int(pidfile.read_text())
    try:
        _until(lambda: tool.birth(detached)[0] == 1)
        _until(lambda: _slow(detached))  # it inherited the policy
        assert detached not in quiet.slowed_of(world.record())
        world.finish()
        assert front.wait(timeout=30) == 7
        _until(lambda: not _slow(detached), 20)
    finally:
        os.kill(detached, signal.SIGKILL)  # the program this test started


def test_merge_quiet_lets_the_slowed_command_end_by_its_own_code(world):
    world.assistant("trap 'exit 5' USR1; while :; do :; done")
    front = world.front()
    shell = tool.children_of(world.assistant_proc.pid)[0]
    _until(lambda: _slow(shell))
    os.kill(shell, signal.SIGUSR1)  # its own exit, while slowed
    _until(lambda: world.assistant_proc.poll() is not None, 60)
    world.finish()
    assert front.wait(timeout=30) == 7


def test_the_tool_is_python_39_and_stdlib_only():
    import ast
    tree = ast.parse(QUIET.read_text(encoding="utf-8"), feature_version=(3, 9))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.add((node.module or "").split(".")[0])
    assert names and names <= set(sys.stdlib_module_names), names - set(sys.stdlib_module_names)


def test_the_folder_of_a_live_program_reads(tmp_path):
    child = subprocess.Popen(["sleep", "30"], cwd=str(tmp_path))
    try:
        assert quiet.folder_of(child.pid) == os.path.realpath(str(tmp_path))
    finally:
        child.kill()
        child.wait()
