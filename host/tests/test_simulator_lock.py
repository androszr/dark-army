"""One simulator at a time, in both gate helpers.

Two test runs that name the same iPhone run one after the other; runs naming
different iPhones do not wait for each other; in Dark Army's own helper a run
takes the iPhone only once it has its turn in the test line. The contract is
`docs/machine-load.md`, *One simulator at a time*.

Every case points the simulator locks and the test line at `tmp_path` and
drops the re-entry variables, so nothing here queues behind a real run. The
"iPhone" is a `lockf` on a temp file and the "test run" a shell command.
"""
from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from dark_army_menubar import pack_render

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / ".claude/skills/buildidea/gate.sh"
PACK = ROOT / "host/dark_army_menubar/agent_pack/template/.claude/skills/buildidea/gate.sh"
HELPERS = pytest.mark.parametrize("gate", [LOCAL, PACK], ids=["local", "pack"])

_OPEN = "# --- simulator lock (shared with the pack's gate.sh"
_CLOSE = "# --- end simulator lock ---"

sys.path.insert(0, str(ROOT / "tools"))
import landing_check  # noqa: E402  (needs the path above)

_spec = importlib.util.spec_from_file_location("suite_lock_for_sim",
                                               ROOT / "tools/suite_lock.py")
suite_lock = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(suite_lock)


def _dest(name: str = "iPhone 17") -> str:
    return f'-destination "platform=iOS Simulator,name={name}"'


def _script(body: str, name: str = "iPhone 17") -> "list[str]":
    """A command that names a simulator the way a phone gate does."""
    return ["bash", "-c", f": xcodebuild test {_dest(name)}\n{body}"]


#: No case may reach a real simulator: this `xcrun` is first on every PATH. It
#: serves the device list, the boot and the service list, and writes down each
#: call. With no device file it knows nothing, so a run goes ahead unbooted.
STUB_XCRUN = """#!/bin/sh
[ -n "$XCRUN_CALLS" ] && echo "$*" >> "$XCRUN_CALLS"
case "$2" in
  create|shutdown|delete) exec python3 -I "$XCRUN_STUB_PY" "$@" ;;
  list)
    if [ "$3" = devicetypes ]; then
      echo '{"devicetypes": [{"name": "iPhone 17", "identifier": "type.iPhone-17"}, {"name": "iPhone Air", "identifier": "type.iPhone-Air"}]}'
      exit 0
    fi
    [ -e "$XCRUN_CALLS.blind" ] && exit 1
    [ -f "$XCRUN_DEVICES" ] || exit 1; cat "$XCRUN_DEVICES" ;;
  bootstatus)
    if [ -n "$XCRUN_BOOT_LOCK" ]; then
      /usr/bin/lockf -s -k -t 0 "$XCRUN_BOOT_LOCK" true 2>/dev/null
      [ $? = 75 ] && echo held >> "$XCRUN_CALLS" || echo free >> "$XCRUN_CALLS"
    fi
    [ -n "$XCRUN_BOOT_SLEEP" ] && exec sleep "$XCRUN_BOOT_SLEEP"
    [ "${XCRUN_BOOT_EXIT:-0}" = 0 ] && python3 -I "$XCRUN_STUB_PY" "$@" 2>/dev/null
    exit ${XCRUN_BOOT_EXIT:-0} ;;
  spawn)
    n=$(cat "$XCRUN_CALLS.spawns" 2>/dev/null || echo 0); n=$((n+1))
    echo $n > "$XCRUN_CALLS.spawns"
    [ -n "$XCRUN_GARBAGE" ] && { echo "not a service list"; exit 0; }
    pid=100
    [ $n -le ${XCRUN_CHANGES:-0} ] && pid=$((500+n))
    printf 'PID\\tStatus\\tLabel\\n%s\\t0\\tcom.apple.SpringBoard\\n' $pid ;;
esac
"""


#: `create`, `shutdown` and `delete` change the same pretend device file.
STUB_PY = """import json, os, sys
path = os.environ["XCRUN_DEVICES"]
with open(path) as handle:
    listing = json.load(handle)
verb, rest = sys.argv[2], sys.argv[3:]
if verb == "create":
    if os.environ.get("XCRUN_CREATE_FAIL"):
        sys.exit(1)
    udid = "OWN-%d" % os.getpid()
    listing["devices"].setdefault(rest[2], []).append(
        {"name": rest[0], "udid": udid, "state": "Shutdown",
         "deviceTypeIdentifier": rest[1]})
    print(udid)
    if os.environ.get("XCRUN_BLIND_AFTER_CREATE"):
        open(os.environ["XCRUN_CALLS"] + ".blind", "w").close()
else:
    for devices in listing["devices"].values():
        for device in list(devices):
            if device["udid"] == rest[0]:
                if verb == "delete":
                    devices.remove(device)
                else:
                    device["state"] = "Booted" if verb == "bootstatus" else "Shutdown"
with open(path + ".new", "w") as handle:
    json.dump(listing, handle)
os.replace(path + ".new", path)
"""


def _env(tmp_path: Path, **extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in (
        "DARK_ARMY_SUITE_LOCK_HELD", "DARK_ARMY_SIMULATOR_LOCK_HELD",
        "DARK_ARMY_SIMULATOR_LOCK_TIMEOUT", "DARK_ARMY_SUITE_LOCK_TIMEOUT",
        "DARK_ARMY_SIMULATOR_OWN")}
    env["DARK_ARMY_SIMULATOR_LOCK_DIR"] = str(tmp_path / "locks")
    env["DARK_ARMY_SUITE_LOCK"] = str(tmp_path / "suite.lock")
    env["SCRATCH"] = str(tmp_path / "scratch")
    stubs = tmp_path / "xcrun-stub"
    stubs.mkdir(exist_ok=True)
    (stubs / "xcrun").write_text(STUB_XCRUN)
    (stubs / "xcrun").chmod(0o755)
    (stubs / "xcrun.py").write_text(STUB_PY)
    env["XCRUN_STUB_PY"] = str(stubs / "xcrun.py")
    env["PATH"] = f"{stubs}{os.pathsep}{env['PATH']}"
    env["XCRUN_CALLS"] = str(tmp_path / "xcrun-calls")
    env["XCRUN_DEVICES"] = str(tmp_path / "devices.json")
    env["DARK_ARMY_CRASH_DIR"] = str(tmp_path / "crashes")
    env["DARK_ARMY_CRASH_WAIT"] = "0"
    env.update(extra)
    return env


def _run(gate: Path, tmp_path: Path, *args: str, env=None, cwd=None):
    return subprocess.run(["bash", str(gate), *args], cwd=cwd or tmp_path,
                          env=env or _env(tmp_path), capture_output=True,
                          text=True, timeout=60)


def _lock_file(tmp_path: Path, slug: str) -> Path:
    return tmp_path / "locks" / f"simulator-{slug}.lock"


def _free(path: Path) -> bool:
    return subprocess.run(["/usr/bin/lockf", "-s", "-k", "-t", "0",
                           str(path), "true"]).returncode == 0


@pytest.fixture
def hold(tmp_path):
    """Hold a simulator's lock from another process, until the file `until`
    appears (else for 30 s); the file `released` appears just before it lets
    go."""
    procs = []

    def _hold(slug: str, until: "Path | None" = None):
        path = _lock_file(tmp_path, slug)
        path.parent.mkdir(exist_ok=True)
        ready, released = tmp_path / "ready", tmp_path / "released"
        wait = (f"while [ ! -e '{until}' ]; do sleep 0.05; done" if until
                else "sleep 30")
        proc = subprocess.Popen(
            ["/usr/bin/lockf", "-k", str(path), "sh", "-c",
             f"touch '{ready}'; {wait}; touch '{released}'"],
            start_new_session=True)
        procs.append(proc)
        deadline = time.time() + 10
        while not ready.exists():
            assert time.time() < deadline, "the holder never took the lock"
            time.sleep(0.02)
        return released

    yield _hold
    for proc in procs:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass        # macOS says EPERM for a group that has already exited
        proc.wait()


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.txt").write_text("a\n")

    def git(*args):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=repo, check=True, capture_output=True, text=True).stdout

    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "base")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    for name in ("pre-ship.patch", "pre-ship-staged.patch",
                 "pre-ship-status.txt"):
        (scratch / name).write_text("")
    (scratch / "pre-ship-head.txt").write_text(git("rev-parse", "HEAD"))
    repo_git = git
    repo_path = repo
    return type("Repo", (), {"path": repo_path, "scratch": scratch,
                             "git": staticmethod(repo_git)})


UDID_17, UDID_16 = "AAAA-17", "AAAA-16"


def _devices(tmp_path: Path, *booted: str, extra: "dict | None" = None) -> None:
    runtimes = {"com.apple.CoreSimulator.SimRuntime.iOS-27-2": [
        {"name": name, "udid": udid,
         "state": "Booted" if name in booted else "Shutdown"}
        for name, udid in (("iPad Pro", "PAD"), ("iPhone 17", UDID_17),
                           ("iPhone 16", UDID_16))]}
    runtimes.update(extra or {})
    (tmp_path / "devices.json").write_text(json.dumps({"devices": runtimes}))


def _calls(tmp_path: Path) -> "list[str]":
    path = tmp_path / "xcrun-calls"
    return path.read_text().splitlines() if path.exists() else []


def _quick(tmp_path: Path, **extra: str) -> dict:
    return _env(tmp_path, DARK_ARMY_SIMULATOR_SETTLE="0.2",
                DARK_ARMY_SIMULATOR_SETTLE_POLL="0.05", **extra)


def _boot(gate: Path, tmp_path: Path, env=None):
    return _run(gate, tmp_path, "simulator", "--",
                *_script(f"touch '{tmp_path}/ran'"),
                env=env or _quick(tmp_path))


@HELPERS
def test_a_shut_down_phone_is_started_once_and_the_command_runs_after_it_settles(
        gate, tmp_path):
    _devices(tmp_path)
    done = _boot(gate, tmp_path, _quick(
        tmp_path, XCRUN_BOOT_LOCK=str(_lock_file(tmp_path, "iphone-17"))))
    assert done.returncode == 0, done.stderr
    calls = _calls(tmp_path)
    assert calls.count(f"simctl bootstatus {UDID_17} -b") == 1
    assert "held" in calls, "the phone was started outside its lock"
    assert f"simctl spawn {UDID_17} launchctl list" in calls
    assert "simulator: started iPhone 17, settled after " in done.stderr
    assert (tmp_path / "ran").exists()


@HELPERS
def test_a_phone_already_on_is_not_started_again(gate, tmp_path):
    _devices(tmp_path, "iPhone 17")
    done = _boot(gate, tmp_path)
    assert done.returncode == 0, done.stderr
    assert "simulator: iPhone 17 already up" in done.stderr
    assert not [c for c in _calls(tmp_path) if "bootstatus" in c or "spawn" in c]


@HELPERS
def test_a_home_screen_that_changes_restarts_the_wait(gate, tmp_path):
    _devices(tmp_path)
    done = _boot(gate, tmp_path, _quick(tmp_path, XCRUN_CHANGES="6"))
    assert done.returncode == 0, done.stderr
    assert "settled after" in done.stderr
    # Six changing pids, then at least two looks at the one that stayed.
    assert int((tmp_path / "xcrun-calls.spawns").read_text()) >= 8


@HELPERS
@pytest.mark.parametrize("extra", [
    {"XCRUN_CHANGES": "100000"}, {"XCRUN_GARBAGE": "1"}, {"XCRUN_BOOT_EXIT": "1"},
], ids=["never-settles", "unreadable-list", "start-fails"])
def test_a_wait_that_cannot_succeed_still_runs_the_command(gate, extra, tmp_path):
    _devices(tmp_path)
    done = _boot(gate, tmp_path, _quick(
        tmp_path, DARK_ARMY_SIMULATOR_SETTLE_MAX="0.5", **extra))
    assert done.returncode == 0, done.stderr
    assert "running anyway" in done.stderr
    assert "error" not in done.stderr.lower()
    assert (tmp_path / "ran").exists()


@HELPERS
def test_an_unreadable_device_list_still_runs_the_command(gate, tmp_path):
    (tmp_path / "devices.json").write_text("iOS 27.0\n")
    done = _boot(gate, tmp_path)
    assert done.returncode == 0, done.stderr
    assert "running anyway" in done.stderr
    assert (tmp_path / "ran").exists()


@HELPERS
def test_the_helper_never_switches_a_healthy_phone_off(gate, tmp_path):
    _devices(tmp_path)
    assert _boot(gate, tmp_path).returncode == 0
    assert not [c for c in _calls(tmp_path) if "shutdown" in c or "erase" in c]
    text = gate.read_text()
    block = text[text.index(_OPEN):text.index(_CLOSE)]
    assert '"erase"' not in block and "simctl erase" not in block
    # The real waits: 20 s on one home screen, at most 90 s, looked at every 2 s.
    for name, value in (("SETTLE", 20), ("SETTLE_MAX", 90), ("SETTLE_POLL", 2),
                        ("BOOT_BUDGET", 150), ("LATE_WAIT", 3),
                        ("OWN_DRAIN", 10), ("KILL_AFTER", 10)):
        assert f'seconds("{name}", {value})' in block


@HELPERS
@pytest.mark.parametrize("slept,budget,said", [
    ("60", "3", "could not start iPhone 17"), ("0", "10", "home screen not settled"),
], ids=["a-start-that-hangs", "a-settle-that-gets-what-is-left"])
def test_the_start_and_the_settle_share_one_deadline(gate, slept, budget, said, tmp_path):
    _devices(tmp_path)
    began = time.monotonic()
    done = _boot(gate, tmp_path, _quick(
        tmp_path, XCRUN_BOOT_SLEEP=slept, XCRUN_CHANGES="100000",
        DARK_ARMY_SIMULATOR_BOOT_BUDGET=budget, DARK_ARMY_SIMULATOR_SETTLE_MAX="60"))
    assert done.returncode == 0, done.stderr
    assert said in done.stderr, done.stderr
    assert (tmp_path / "ran").exists()
    # Far under the hanging start and the settle's own limit.
    assert time.monotonic() - began < 30


def _pick(gate: Path, tmp_path: Path, *args: str):
    env = _env(tmp_path)
    del env["SCRATCH"]
    return _run(gate, tmp_path, "simulator-pick", *args, env=env)


@HELPERS
def test_pick_prefers_a_phone_that_is_on_and_free(gate, tmp_path, hold):
    _devices(tmp_path, "iPhone 17", "iPhone 16")
    assert _pick(gate, tmp_path).stdout == "iPhone 17\n"
    hold("iphone-17")
    assert _pick(gate, tmp_path).stdout == "iPhone 16\n"


@HELPERS
def test_pick_falls_back_to_a_busy_phone_and_then_to_one_that_is_off(
        gate, tmp_path, hold):
    _devices(tmp_path, "iPhone 17")
    hold("iphone-17")
    assert _pick(gate, tmp_path).stdout == "iPhone 17\n"
    _devices(tmp_path)
    assert _pick(gate, tmp_path).stdout == "iPhone 17\n"


AIR = "AIR-1"


def _air(tmp_path: Path, *booted: str, extra: "dict | None" = None,
         air: bool = True) -> None:
    runtimes = {"com.apple.CoreSimulator.SimRuntime.iOS-27-2": [
        {"name": name, "udid": udid,
         "state": "Booted" if name in booted else "Shutdown"}
        for name, udid in (("iPhone 17", UDID_17), ("iPhone Air", AIR))
        if air or name != "iPhone Air"]}
    runtimes.update(extra or {})
    (tmp_path / "devices.json").write_text(json.dumps({"devices": runtimes}))


@HELPERS
@pytest.mark.parametrize("booted", [("iPhone 17", "iPhone Air"), ("iPhone 17",), ()],
                         ids=["on", "off", "nothing-on"])
def test_pick_names_the_standard_iphone_on_or_off(gate, tmp_path, hold, booted):
    _air(tmp_path, *booted)
    done = _pick(gate, tmp_path)
    assert done.stdout == "iPhone Air\n" and done.stderr == "", done.stderr
    hold("iphone-air")  # busy: the phone runs take turns
    assert _pick(gate, tmp_path).stdout == "iPhone Air\n"


@HELPERS
def test_pick_says_why_it_is_not_the_standard_iphone(gate, tmp_path):
    _air(tmp_path, "iPhone 17")
    locks = tmp_path / "locks"
    locks.mkdir(exist_ok=True)
    (locks / ("simulator-looped-" + AIR)).write_text("")
    done = _pick(gate, tmp_path)
    assert done.stdout == "iPhone 17\n" and "iPhone Air" in done.stderr
    assert "crash" in done.stderr
    (locks / ("simulator-looped-" + AIR)).unlink()
    _air(tmp_path, "iPhone 17", air=False)
    done = _pick(gate, tmp_path)
    assert done.stdout == "iPhone 17\n" and "iPhone Air" in done.stderr


@HELPERS
def test_pick_looks_only_in_the_newest_plain_runtime(gate, tmp_path):
    old = {"com.apple.CoreSimulator.SimRuntime.iOS-9-0": [
        {"name": "iPhone Air", "udid": "OLD-AIR", "state": "Booted"}]}
    _air(tmp_path, "iPhone 17", extra=old, air=False)
    assert _pick(gate, tmp_path).stdout == "iPhone 17\n"
    variant = {"com.apple.CoreSimulator.SimRuntime.iOS-28-0-iPhone19-4": [
        {"name": "iPhone 28", "udid": "V", "state": "Booted"}]}
    _air(tmp_path, "iPhone 17", extra=variant)
    assert _pick(gate, tmp_path).stdout == "iPhone Air\n"


@HELPERS
def test_pick_booted_and_not_with_the_standard_iphone(gate, tmp_path):
    _air(tmp_path, "iPhone 17")
    assert _pick(gate, tmp_path, "--booted").stdout == "iPhone 17\n"
    _air(tmp_path, "iPhone 17", "iPhone Air")
    assert _pick(gate, tmp_path, "--booted").stdout == "iPhone Air\n"
    assert _pick(gate, tmp_path, "--not", "iPhone Air").stdout == "iPhone 17\n"


@HELPERS
def test_pick_can_leave_one_out_and_stays_in_its_runtime(gate, tmp_path):
    other = {"com.apple.CoreSimulator.SimRuntime.iOS-9-0": [
        {"name": "iPhone old", "udid": "OLD", "state": "Booted"}]}
    _devices(tmp_path, "iPhone 17", "iPhone 16", extra=other)
    assert _pick(gate, tmp_path, "--not", "iPhone 17").stdout == "iPhone 16\n"
    _devices(tmp_path, "iPhone 17", extra=other)
    assert _pick(gate, tmp_path, "--not", "iPhone 17").stdout == "iPhone 16\n"
    done = _pick(gate, tmp_path, "--not", "iPhone 17", "--booted")
    assert done.returncode == 2 and done.stdout == "", done.stdout
    assert "no " in done.stderr


@HELPERS
def test_pick_booted_never_names_a_phone_that_is_off(gate, tmp_path):
    _devices(tmp_path)
    done = _pick(gate, tmp_path, "--booted")
    assert done.returncode == 2 and done.stdout == "", done.stdout
    (tmp_path / "devices.json").unlink()
    assert _pick(gate, tmp_path).returncode == 2


def test_the_simulator_block_is_byte_equal_in_both_helpers():
    def block(path: Path) -> str:
        text = path.read_text()
        start = text.index(_OPEN)
        return text[start:text.index(_CLOSE, start) + len(_CLOSE)]

    assert block(LOCAL) == block(PACK)


@HELPERS
def test_a_run_waits_for_another_run_on_the_same_iphone(gate, tmp_path, hold):
    # The holder lets go only once the run has said it is waiting, so a slow
    # machine cannot start the run after the iPhone is already free.
    go, said = tmp_path / "go", tmp_path / "said"
    released = hold("iphone-17", until=go)
    with open(said, "w") as err:
        proc = subprocess.Popen(
            ["bash", str(gate), "simulator", "--",
             *_script(f"test -f '{released}' && touch '{tmp_path}/after'")],
            cwd=tmp_path, env=_env(tmp_path), stderr=err)
    try:
        deadline = time.time() + 30
        while "waiting for another run on iPhone 17" not in said.read_text():
            assert time.time() < deadline, said.read_text()
            time.sleep(0.05)
        assert not (tmp_path / "after").exists()
        go.touch()
        assert proc.wait(timeout=30) == 0, said.read_text()
    finally:
        proc.kill()
        proc.wait()
    assert (tmp_path / "after").exists()


@HELPERS
def test_a_project_file_named_like_a_library_is_never_run(gate, tmp_path):
    (tmp_path / "shlex.py").write_text(
        f"open({str(tmp_path / 'imported')!r}, 'w').close()\n")
    done = _run(gate, tmp_path, "simulator", "--", *_script("exit 0"))
    assert done.returncode == 0, done.stderr
    assert "simulator-lock: iPhone 17 " in done.stderr
    assert not (tmp_path / "imported").exists()


@HELPERS
def test_a_wait_that_runs_out_runs_nothing(gate, tmp_path, hold):
    hold("iphone-17")
    done = _run(gate, tmp_path, "simulator", "--",
                *_script(f"touch '{tmp_path}/ran'"),
                env=_env(tmp_path, DARK_ARMY_SIMULATOR_LOCK_TIMEOUT="1"))
    assert done.returncode == 75, done.stderr
    assert not (tmp_path / "ran").exists()


@HELPERS
def test_a_lock_timeout_under_run_is_not_an_attempt(gate, tmp_path, hold, repo):
    # Held until the test is over: a holder that lets go after 30 s hands the
    # iPhone to a helper a busy Mac was slow to start.
    hold("iphone-17", until=tmp_path / "test-over")
    done = _run(gate, tmp_path, "run", "sim", "1", "--",
                *_script(f"touch '{tmp_path}/ran'"), cwd=repo.path,
                env=_env(tmp_path, DARK_ARMY_SIMULATOR_LOCK_TIMEOUT="1"))
    assert done.returncode == 75, done.stdout + done.stderr
    assert ("LOCK TIMEOUT: another run held the iPhone 17 simulator; "
            "nothing ran — not an attempt") in done.stdout
    assert not (tmp_path / "ran").exists()
    ledger = repo.scratch / "ship-attempts.json"
    assert not ledger.exists() or '"sim"' not in ledger.read_text()


@HELPERS
def test_an_exit_75_of_the_tests_own_is_still_counted(gate, tmp_path, repo):
    done = _run(gate, tmp_path, "run", "sim", "1", "--",
                *_script("exit 75"), cwd=repo.path)
    assert done.returncode == 75
    assert "LOCK TIMEOUT: another run held" not in done.stdout
    assert '"sim"' in (repo.scratch / "ship-attempts.json").read_text()


@HELPERS
def test_runs_on_different_iphones_do_not_wait_for_each_other(gate, tmp_path):
    def meet(mine: str, other: str) -> str:
        return (f"touch '{tmp_path}/{mine}'; for i in $(seq 300); do "
                f"[ -f '{tmp_path}/{other}' ] && exit 0; sleep 0.1; done; exit 1")

    procs = [subprocess.Popen(
        ["bash", str(gate), "simulator", "--", *_script(meet(a, b), name)],
        cwd=tmp_path, env=_env(tmp_path))
        for a, b, name in (("x", "y", "iPhone 17"), ("y", "x", "iPhone 16"))]
    assert [p.wait(timeout=50) for p in procs] == [0, 0]


@HELPERS
def test_a_command_naming_no_simulator_takes_no_lock(gate, tmp_path):
    done = _run(gate, tmp_path, "simulator", "--", "bash", "-c",
                "ps -o args= -p $PPID; true")
    assert done.returncode == 0, done.stderr
    assert "lockf" not in done.stdout
    assert "simulator-lock:" not in done.stderr
    assert not (tmp_path / "locks").exists()


@HELPERS
def test_a_run_already_holding_the_iphone_does_not_wait_on_itself(
        gate, tmp_path, hold):
    hold("iphone-17")
    done = _run(gate, tmp_path, "simulator", "--", *_script("echo ran"),
                env=_env(tmp_path, DARK_ARMY_SIMULATOR_LOCK_HELD="iphone-17",
                         DARK_ARMY_SIMULATOR_LOCK_TIMEOUT="1"))
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ran"


@HELPERS
def test_simulator_needs_no_scratch_and_keeps_the_exit_status(gate, tmp_path):
    env = _env(tmp_path)
    del env["SCRATCH"]
    done = _run(gate, tmp_path, "simulator", "--", *_script("exit 7"), env=env)
    assert done.returncode == 7, done.stderr
    assert "simulator-lock: iPhone 17 " in done.stderr
    assert _run(gate, tmp_path, "simulator", env=env).returncode == 2


@HELPERS
def test_an_unusable_lock_folder_never_stops_a_run(gate, tmp_path, repo):
    (tmp_path / "file").write_text("")
    env = _env(tmp_path, DARK_ARMY_SIMULATOR_LOCK_DIR=str(tmp_path / "file/x"))
    done = _run(gate, tmp_path, "run", "sim", "1", "--",
                *_script(f"touch '{tmp_path}/ran'"), cwd=repo.path, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "simulator lock: unavailable (" in done.stdout
    assert (tmp_path / "ran").exists()


#: The command's parent is the watch; the lock is its parent's parent.
_LOCKF_ARGS = "ps -o args= -p $(ps -o ppid= -p $PPID); true"


@HELPERS
def test_a_destination_given_as_its_own_word_is_keyed_by_id(gate, tmp_path):
    done = _run(gate, tmp_path, "simulator", "--", "sh", "-c",
                _LOCKF_ARGS, "xcodebuild", "-destination",
                "platform=iOS Simulator,id=ABCD-1234")
    assert done.returncode == 0, done.stderr
    assert str(_lock_file(tmp_path, "abcd-1234")) in done.stdout


@HELPERS
@pytest.mark.parametrize("extra,wait", [
    ({}, "1800"),
    ({"DARK_ARMY_SUITE_LOCK_HELD": "1"}, "120"),
    ({"DARK_ARMY_SUITE_LOCK_HELD": "1",
      "DARK_ARMY_SIMULATOR_LOCK_TIMEOUT": "7"}, "7"),
], ids=["outside-the-line", "inside-the-line", "the-variable-wins"])
def test_how_long_a_run_waits_for_the_iphone(gate, extra, wait, tmp_path):
    done = _run(gate, tmp_path, "simulator", "--",
                *_script(_LOCKF_ARGS),
                env=_env(tmp_path, **extra))
    assert done.returncode == 0, done.stderr
    assert f"lockf -k -t {wait} " in done.stdout


@HELPERS
def test_a_generic_build_destination_takes_no_lock(gate, tmp_path):
    done = _run(gate, tmp_path, "simulator", "--", "sh", "-c", "true",
                "xcodebuild", "-destination", "generic/platform=iOS Simulator")
    assert done.returncode == 0, done.stderr
    assert "simulator-lock:" not in done.stderr
    assert not (tmp_path / "locks").exists()


# --- the pack's real iOS row, in the form the pack's briefs prescribe --------

#: The one way to write a `'` inside a single-quoted shell word.
QUOTE_TOKEN = "'\\''"


def _brief(role: str) -> str:
    """A rendered iOS brief, as an enrolled project holds it, on one line."""
    text = pack_render.render("ios", "xx", "sample-app")[
        f".claude/agents/xx-{role}.md"].decode()
    return " ".join(text.split())


def _rules(role: str) -> "list[str]":
    """Every replacement the brief tells its reader to write for a `'`."""
    return re.findall(r"each `'` inside it written `([^`]+)`", _brief(role))


def _ios_row(key: str = "ios_test_gate") -> str:
    """The rendered Identity table's own command, as an enrolled iOS project
    holds it."""
    text = pack_render.render("ios", "xx", "sample-app")["docs/context.md"]
    found = re.search(r"^\| `%s` \| `(.+)` \|$" % key, text.decode(), re.M)
    assert found, key
    return found.group(1)


def test_the_pack_briefs_hand_the_whole_row_to_one_shell():
    assert "-- bash -c '<the table's command>'" in _brief("implementer")
    assert "gate.sh simulator -- bash -c '<command>'" in _brief("verifier")
    # Each brief carries its own rule and the self-check's.
    assert _rules("implementer") == [QUOTE_TOKEN, QUOTE_TOKEN]
    assert _rules("verifier") == [QUOTE_TOKEN, QUOTE_TOKEN]
    fragment = (PACK.parents[4] / "profiles/ios-swift-testflight/fragments/"
                "self-check.md").read_text()
    assert f"written `{QUOTE_TOKEN}`" in " ".join(fragment.split())
    for role in ("implementer", "verifier"):
        assert "'\\\\''" not in _brief(role)
        assert "`run_in_background: true`" in _brief(role)


@pytest.fixture
def ios_stubs(tmp_path, repo):
    """`xcrun` and `xcodebuild` that write down whether iPhone 16's lock was
    held while they ran."""
    stubs = tmp_path / "bin"
    stubs.mkdir()
    lock = _lock_file(tmp_path, "iphone-16")
    seen = tmp_path / "seen"
    for name in ("xcrun", "xcodebuild"):
        (stubs / name).write_text(
            "#!/bin/sh\n"
            '[ "$1 $2" = "simctl list" ] && exit 1\n'
            f"/usr/bin/lockf -s -k -t 0 '{lock}' true 2>/dev/null\n"
            "[ $? = 75 ] && state=held || state=free\n"
            f"echo \"{name} $state\" >> '{seen}'\n"
            'echo "Executed 1 test, with ${STUB_FAILURES:-0} failures"\n'
            "exit ${STUB_FAILURES:-0}\n")
        (stubs / name).chmod(0o755)
    lock.parent.mkdir(exist_ok=True)
    env = _env(tmp_path, PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}")
    return env, seen


def _shell(repo, env, line: str):
    return subprocess.run(["bash", "-c", line], cwd=repo.path, env=env,
                          capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("verb", ["run ios_test_gate 1", "simulator"])
def test_the_real_ios_row_holds_the_iphone_around_xcodebuild(
        verb, repo, ios_stubs):
    env, seen = ios_stubs
    # Quoted exactly as the brief that prescribes this verb says to.
    role = "implementer" if verb.startswith("run") else "verifier"
    quoted = "'" + _ios_row().replace("'", _rules(role)[0]) + "'"
    done = _shell(repo, env, f"bash '{PACK}' {verb} -- bash -c {quoted}")
    assert done.returncode == 0, done.stdout + done.stderr
    assert seen.read_text().splitlines() == ["xcrun held", "xcodebuild held"]
    if verb.startswith("run"):
        assert '"ios_test_gate"' in (
            repo.scratch / "ship-attempts.json").read_text()


@pytest.mark.parametrize("busy", [False, True], ids=["free", "busy"])
def test_a_baseline_replay_of_the_ios_row_takes_the_iphone_too(
        busy, repo, ios_stubs, hold):
    env, seen = ios_stubs
    env["SHIP_BASELINE_CMD"] = _ios_row() + " -only-testing:{id}"
    env["STUB_FAILURES"] = "1"
    if busy:
        hold("iphone-16")
        env["DARK_ARMY_SIMULATOR_LOCK_TIMEOUT"] = "1"
    else:
        # The stubbed `xcrun` fails too here: replay `xcodebuild` alone.
        env["SHIP_BASELINE_CMD"] = env["SHIP_BASELINE_CMD"].replace(
            "xcrun simctl bootstatus 'iPhone 16' -b && ", "")
    done = _shell(repo, env, f"bash '{PACK}' classify Tests/testA; "
                             f"bash '{PACK}' baseline --remove")
    if busy:
        assert "PRE-EXISTING" not in done.stdout, done.stdout
        assert "did not run at baseline" in done.stdout, done.stdout
        assert not seen.exists()
    else:
        assert "PRE-EXISTING Tests/testA" in done.stdout, done.stdout
        assert seen.read_text().splitlines() == ["xcodebuild held"]


def _argv_line(log: Path) -> str:
    return log.read_text().splitlines()[0]


@pytest.mark.parametrize("own_wrapper", [False, True],
                         ids=["helper-wraps", "caller-wraps"])
def test_the_iphone_stays_free_while_a_run_stands_in_the_test_line(
        own_wrapper, tmp_path, repo):
    lock = _lock_file(tmp_path, "iphone-17")
    command = _script(
        f"/usr/bin/lockf -s -k -t 0 '{lock}' true; code=$?\n"
        f'[ $code = 75 ] && [ -n "$DARK_ARMY_SUITE_LOCK_HELD" ] '
        f"&& touch '{tmp_path}/both'")
    if own_wrapper:
        command = [sys.executable, str(ROOT / "tools/suite_lock.py"),
                   "--label", "phone", "--", *command]
    held = open(tmp_path / "suite.lock", "a+")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    log = repo.scratch / "gate-phone-d1-a0.log"
    try:
        proc = subprocess.Popen(
            ["bash", str(LOCAL), "run", "phone", "1", "--", *command],
            cwd=repo.path, env=_env(tmp_path), stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        deadline = time.time() + 30
        while not (log.exists() and "suite lock: waiting" in log.read_text()):
            assert time.time() < deadline, "the run never stood in the line"
            time.sleep(0.05)
        lock.parent.mkdir(exist_ok=True)
        assert _free(lock), "a run still waiting holds the iPhone"
    finally:
        held.close()
    assert proc.wait(timeout=60) == 0, log.read_text()
    assert (tmp_path / "both").exists()


PHONE_SCRIPT = (
    "cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone "
    '-destination "platform=iOS Simulator,name=iPhone 17" '
    '-skipPackagePluginValidation -derivedDataPath "$SCRATCH/build/phone"')


def test_the_logged_command_is_unchanged_so_a_green_phone_run_is_reused(
        tmp_path, repo):
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, body in {
        "xcodebuild": ('[ "$1" = "-version" ] && { echo "Xcode 27.0"; exit 0; }\n'
                       'echo "Test Suite \'All tests\' passed at 2026-12-22."\n'
                       'echo "Executed 3 tests, with 0 failures (0 unexpected) '
                       'in 1.0 (1.0) seconds"\necho "** TEST SUCCEEDED **"'),
        "xcode-select": "echo /Applications/Xcode.app/Contents/Developer",
        "xcrun": "echo iOS 27.0",
    }.items():
        (stubs / name).write_text(f"#!/bin/sh\n{body}\n")
        (stubs / name).chmod(0o755)
    (repo.path / "ios").mkdir()
    (repo.path / "ios/A.swift").write_text("let a = 1\n")
    repo.git("add", "-A")
    repo.git("commit", "-qm", "phone")
    env = _env(tmp_path, PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}")
    done = _run(LOCAL, tmp_path, "run", "phone", "1", "--", "bash", "-c",
                PHONE_SCRIPT, cwd=repo.path, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    log = repo.scratch / "gate-phone-d1-a0.log"
    assert "gate.sh simulator" not in _argv_line(log)
    assert "simulator-lock: iPhone 17 " in log.read_text()
    reused = _run(LOCAL, tmp_path, "reuse", "phone", cwd=repo.path, env=env)
    assert reused.stdout.startswith("REUSE "), reused.stdout + reused.stderr


@HELPERS
def test_a_retry_on_another_iphone_takes_that_iphones_lock(gate, tmp_path):
    words = ["bash", str(gate), "simulator", "--", *_script("true")]
    renamed = suite_lock.renamed(words, "iPhone 17", "iPhone 16")
    done = subprocess.run(renamed, cwd=tmp_path, env=_env(tmp_path),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert _lock_file(tmp_path, "iphone-16").exists()
    assert not _lock_file(tmp_path, "iphone-17").exists()


# --- a phone that keeps crashing -------------------------------------------

POSTER = "PosterBoard"


def _report(folder: Path, proc: str = POSTER, udid: str = UDID_17, at: float = 2,
            app: bool = True, ident: str = "", indicator: str = "Trace/BPT trap: 5",
            tag: str = "") -> None:
    """One crash report, its file time `at` seconds from now."""
    body = {"procName": proc,
            "procPath": (f"/Volumes/V/*/{proc}.app/{proc}" if app
                         else f"/usr/libexec/{proc}"),
            "bundleInfo": {"CFBundleIdentifier": ident or f"com.apple.{proc}"},
            "coalitionName": f"com.apple.CoreSimulator.SimDevice.{udid}",
            "termination": {"indicator": indicator}}
    folder.mkdir(exist_ok=True)
    path = folder / f"{proc}-{udid}-{int(at)}{tag}.ips"
    path.write_text(json.dumps({"app_name": proc}) + "\n" + json.dumps(body))
    when = time.time() + at
    os.utime(path, (when, when))


def _twice(folder: Path, **kwargs) -> None:
    # Far enough ahead that a slow start of the helper is never after them: only
    # reports newer than its own start count.
    _report(folder, at=60, **kwargs)
    _report(folder, at=70, **kwargs)


def _crashing(tmp_path: Path, **extra: str) -> dict:
    extra.setdefault("DARK_ARMY_SIMULATOR_LATE_WAIT", "0")
    extra.setdefault("DARK_ARMY_SIMULATOR_KILL_AFTER", "1")
    # The Mac's report folder is always there to be watched.
    (tmp_path / "crashes").mkdir(exist_ok=True)
    return _quick(tmp_path, **extra)


def _lands(tmp_path: Path, then: str) -> str:
    """Shell that lets the staged reports arrive mid-run, each whole and with
    its own file time, then does `then`."""
    return (f"mkdir -p '{tmp_path}/crashes'; "
            f"mv '{tmp_path}'/staged/*.ips '{tmp_path}/crashes/'; {then}")


def _at_the_end(gate: Path, tmp_path: Path, then: str):
    """The reports are there only once the command has ended: with no folder
    to wait on, the watch can ask nowhere but at the end."""
    env = _crashing(tmp_path)
    (tmp_path / "crashes").rmdir()
    return _watched(gate, tmp_path, _lands(tmp_path, then), env=env)


def _watched(gate: Path, tmp_path: Path, body: str, env=None, **kwargs):
    return subprocess.run(
        ["bash", str(gate), "simulator", "--", *_script(body)], cwd=tmp_path,
        env=env or _crashing(tmp_path), capture_output=True, text=True,
        timeout=60, **kwargs)


def _switched_off(tmp_path: Path, udid: str = UDID_17) -> int:
    return _calls(tmp_path).count(f"simctl shutdown {udid}")


def _marker(tmp_path: Path, udid: str = UDID_17) -> Path:
    return tmp_path / "locks" / f"simulator-looped-{udid}"


@HELPERS
def test_a_looping_phone_ends_the_run_and_is_switched_off(gate, tmp_path):
    _devices(tmp_path, "iPhone 17")
    _twice(tmp_path / "staged")
    began = time.monotonic()
    done = _watched(gate, tmp_path, _lands(tmp_path, "sleep 30"))
    assert done.returncode == 75, done.stdout + done.stderr
    assert time.monotonic() - began < 20
    assert f"simulator-looped: {UDID_17}" in done.stderr.splitlines()
    assert ("SIMULATOR LOOPING: Apple's PosterBoard on iPhone 17 crashed 2 times "
            "in 10 s; switched off; nothing was proved, not a test failure; "
            "run it once more on the iPhone simulator-pick names") in done.stderr
    assert _switched_off(tmp_path) == 1
    assert _marker(tmp_path).exists()


@HELPERS
def test_a_looping_phone_at_the_settle_never_starts_the_command(gate, tmp_path):
    _devices(tmp_path)
    _twice(tmp_path / "crashes")
    done = _watched(gate, tmp_path, f"touch '{tmp_path}/ran'",
                    env=_crashing(tmp_path, XCRUN_CHANGES="100000"))
    assert done.returncode == 75, done.stdout + done.stderr
    assert not (tmp_path / "ran").exists()
    assert _switched_off(tmp_path) == 1


@HELPERS
def test_a_looping_phone_seen_after_a_green_end_stays_green(gate, tmp_path):
    _devices(tmp_path, "iPhone 17")
    _twice(tmp_path / "staged")
    done = _at_the_end(gate, tmp_path, "exit 0")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "SIMULATOR LOOPING: Apple's PosterBoard on iPhone 17" in done.stderr
    assert _switched_off(tmp_path) == 1


@HELPERS
def test_a_looping_phone_seen_after_a_red_end_is_not_the_runs_result(gate, tmp_path):
    _devices(tmp_path, "iPhone 17")
    _twice(tmp_path / "staged")
    done = _at_the_end(gate, tmp_path, "exit 65")
    assert done.returncode == 75, done.stdout + done.stderr


def _one(folder):
    _report(folder)


def _far_apart(folder):
    _report(folder, at=2)
    _report(folder, at=63)


def _two_apps(folder):
    _report(folder, at=2)
    _report(folder, "SpringBoard", at=12)


def _other_phone(folder):
    _twice(folder, udid=UDID_16)


def _a_service(folder):
    _twice(folder, app=False)


def _told_to_stop(folder):
    _twice(folder, indicator="XPC_EXIT_REASON_SIGTERM_TIMEOUT")


def _our_app(folder):
    _twice(folder, proc="BobPhone", ident="com.robertandrosz.bobphone")


@HELPERS
@pytest.mark.parametrize("stage", [
    _one, _far_apart, _two_apps, _other_phone, _a_service, _told_to_stop,
    _our_app,
], ids=["one", "apart", "two-apps", "another-phone", "a-service",
        "stopped-at-switch-off", "our-own-app"])
def test_no_looping_is_read_into_an_ordinary_crash(gate, stage, tmp_path):
    _devices(tmp_path, "iPhone 17")
    stage(tmp_path / "staged")
    done = _watched(gate, tmp_path, _lands(tmp_path, "sleep 0.5; exit 3"))
    assert done.returncode == 3, done.stdout + done.stderr
    assert "SIMULATOR LOOPING" not in done.stderr
    assert _switched_off(tmp_path) == 0
    assert not _marker(tmp_path).exists()


@HELPERS
def test_a_looping_phone_of_a_run_without_the_lock_is_only_named(gate, tmp_path):
    _devices(tmp_path, "iPhone 17")
    _twice(tmp_path / "staged")
    done = subprocess.run(
        ["bash", str(gate), "simulator-boot", "iPhone 17", "--", "sh", "-c",
         _lands(tmp_path, "sleep 30")],
        cwd=tmp_path, env=_crashing(tmp_path), capture_output=True, text=True,
        timeout=60)
    assert done.returncode == 75, done.stdout + done.stderr
    assert "left on, not this run's" in done.stderr
    assert _switched_off(tmp_path) == 0


@HELPERS
def test_a_looping_phone_somebody_holds_by_id_is_only_named(gate, tmp_path, hold):
    _devices(tmp_path, "iPhone 17")
    hold("aaaa-17")
    _twice(tmp_path / "staged")
    done = _watched(gate, tmp_path, _lands(tmp_path, "sleep 30"))
    assert done.returncode == 75, done.stdout + done.stderr
    assert "left on, not this run's" in done.stderr
    assert _switched_off(tmp_path) == 0


@HELPERS
def test_a_report_still_being_written_is_read_again_for_looping(gate, tmp_path):
    _devices(tmp_path, "iPhone 17")
    _twice(tmp_path / "staged")
    half = tmp_path / "crashes"
    half.mkdir(exist_ok=True)
    staged = sorted((tmp_path / "staged").glob("*.ips"))
    # The second report is created half written and finished in place, which
    # no folder event announces. `staged` keeps its text.
    body = (f"mv '{staged[0]}' '{half}/'; printf '{{half' > '{half}/{staged[1].name}'; "
            f"sleep 0.5; cat '{staged[1]}' > '{half}/{staged[1].name}'; sleep 30")
    done = _watched(gate, tmp_path, body)
    assert done.returncode == 75, done.stdout + done.stderr


@HELPERS
def test_a_watched_run_without_a_report_folder_still_runs_looping_aside(gate, tmp_path):
    _devices(tmp_path, "iPhone 17")
    env = _crashing(tmp_path)
    (tmp_path / "crashes").rmdir()
    done = _watched(gate, tmp_path, "cat; exit 7", env=env, input="words\n")
    assert done.returncode == 7, done.stderr
    assert done.stdout == "words\n"


@HELPERS
def test_a_watched_looping_check_forwards_a_stop(gate, tmp_path):
    _devices(tmp_path, "iPhone 17")
    body = (f"trap 'exit 9' TERM; touch '{tmp_path}/ready'; "
            "while :; do sleep 0.1; done")
    proc = subprocess.Popen(
        ["bash", str(gate), "simulator-boot", "iPhone 17", "--", "sh", "-c", body],
        cwd=tmp_path, env=_crashing(tmp_path), start_new_session=True,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _until((tmp_path / "ready").exists)
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=30) == 9
    finally:
        _kill_group(proc)


@HELPERS
def test_a_looping_run_ends_its_grandchildren_and_nothing_else(gate, tmp_path):
    _devices(tmp_path, "iPhone 17")
    _twice(tmp_path / "staged")
    bystander = subprocess.Popen(["sleep", "30"])
    try:
        body = (f"sh -c 'trap \"\" TERM; sleep 30' & echo $! > '{tmp_path}/gpid'; "
                + _lands(tmp_path, "wait"))
        done = subprocess.run(
            ["bash", str(gate), "simulator-boot", "iPhone 17", "--", "sh", "-c", body],
            cwd=tmp_path, env=_crashing(tmp_path), stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=60)
        assert done.returncode == 75
        pid = int((tmp_path / "gpid").read_text())
        _until(lambda: not _alive(pid))
        assert bystander.poll() is None
    finally:
        bystander.kill()
        bystander.wait()


def test_a_looping_report_reader_ignores_a_project_file_named_json(tmp_path):
    _devices(tmp_path, "iPhone 17")
    (tmp_path / "json.py").write_text(
        f"open({str(tmp_path / 'imported')!r}, 'w').close()\n")
    assert _pick(LOCAL, tmp_path).stdout == "iPhone 17\n"
    assert not (tmp_path / "imported").exists()


def _until(done, seconds: float = 20) -> None:
    deadline = time.time() + seconds
    while not done():
        assert time.time() < deadline, "it never happened"
        time.sleep(0.05)


def _alive(pid: int) -> bool:
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                           capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def _kill_group(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait()


@HELPERS
def test_pick_never_offers_an_own_phone_or_one_looping_lately(gate, tmp_path):
    own = {"com.apple.CoreSimulator.SimRuntime.iOS-27-3": [
        {"name": "own-card-0a1b2c3d", "udid": "OWN-1", "state": "Booted"}]}
    _devices(tmp_path, "iPhone 17", "iPhone 16", extra=own)
    (tmp_path / "locks").mkdir()
    _marker(tmp_path).touch()
    assert _pick(gate, tmp_path).stdout == "iPhone 16\n"
    _marker(tmp_path, UDID_16).touch()
    done = _pick(gate, tmp_path)
    assert done.returncode == 2 and done.stdout == "", done.stdout
    assert "crashing" in done.stderr
    old = time.time() - 13 * 3600
    os.utime(_marker(tmp_path), (old, old))
    assert _pick(gate, tmp_path).stdout == "iPhone 17\n"


# --- a phone of one's own ---------------------------------------------------


def _own_env(tmp_path: Path, **extra: str) -> dict:
    extra.setdefault("DARK_ARMY_SIMULATOR_OWN_DRAIN", "0")
    env = _crashing(tmp_path, **extra)
    del env["SCRATCH"]
    return env


def _own(gate: Path, tmp_path: Path, body: str, *options: str, env=None):
    return _run(gate, tmp_path, "simulator-own", *options, "--", "sh", "-c", body,
                env=env or _own_env(tmp_path))


def _made(tmp_path: Path) -> "tuple[list[str], list[str]]":
    calls = _calls(tmp_path)
    return ([c for c in calls if c.startswith("simctl create ")],
            [c.split()[-1] for c in calls if c.startswith("simctl delete ")])


def _left(tmp_path: Path) -> "list[str]":
    listing = json.loads((tmp_path / "devices.json").read_text())
    return [d["name"] for devices in listing["devices"].values() for d in devices
            if not d["name"].startswith(("iPhone", "iPad"))]


def _records(tmp_path: Path) -> "list[Path]":
    return sorted((tmp_path / "locks").glob("simulator-own-*.json"))


@HELPERS
@pytest.mark.parametrize("code", [0, 4], ids=["green", "red"])
def test_simulator_own_makes_one_phone_and_removes_it(gate, code, tmp_path):
    _devices(tmp_path, "iPhone 17")
    done = _own(gate, tmp_path,
                'echo "own=$DARK_ARMY_SIMULATOR_OWN held=$DARK_ARMY_SIMULATOR_LOCK_HELD"; '
                f"cat '{tmp_path}'/locks/simulator-own-*.json; "
                f"stat -f %Lp '{tmp_path}'/locks/simulator-own-*.json; exit {code}")
    assert done.returncode == code, done.stderr
    created, deleted = _made(tmp_path)
    assert len(created) == 1 and len(deleted) == 1
    words = created[0].split()
    assert re.fullmatch(r"own-.+-[0-9a-f]{8}", words[2])
    assert words[-1] == "com.apple.CoreSimulator.SimRuntime.iOS-27-2"
    assert f"own={deleted[0]} held={deleted[0].lower()}" in done.stdout
    assert f'"name": "{words[2]}"' in done.stdout and "600" in done.stdout
    assert _left(tmp_path) == [] and _records(tmp_path) == []


@HELPERS
def test_simulator_own_is_removed_when_it_keeps_looping(gate, tmp_path):
    _devices(tmp_path, "iPhone 17")
    body = (f"mkdir -p '{tmp_path}/crashes'; for i in 1 2; do "
            "printf '{}\\n{\"procName\":\"PosterBoard\",\"procPath\":\"/x/PosterBoard.app/P\","
            "\"bundleInfo\":{\"CFBundleIdentifier\":\"com.apple.PosterBoard\"},"
            "\"coalitionName\":\"com.apple.CoreSimulator.SimDevice.%s\"}' "
            f"\"$DARK_ARMY_SIMULATOR_OWN\" > '{tmp_path}'/crashes/P$i.ips; done; sleep 30")
    done = _own(gate, tmp_path, body)
    assert done.returncode == 75, done.stdout + done.stderr
    assert "switched off" in done.stderr
    created, deleted = _made(tmp_path)
    assert len(created) == 1 and len(deleted) == 1
    assert _switched_off(tmp_path, deleted[0]) == 1
    assert _left(tmp_path) == [] and _records(tmp_path) == []


def _start_own(gate: Path, tmp_path: Path, env: dict):
    proc = subprocess.Popen(
        ["bash", str(gate), "simulator-own", "--", "sh", "-c",
         f"touch '{tmp_path}/ready'; exec sleep 30"],
        cwd=tmp_path, env=env, start_new_session=True,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _until((tmp_path / "ready").exists)
    return proc


@HELPERS
def test_simulator_own_told_to_stop_removes_its_phone_at_once(gate, tmp_path):
    _devices(tmp_path, "iPhone 17")
    proc = _start_own(gate, tmp_path, _own_env(
        tmp_path, DARK_ARMY_SIMULATOR_OWN_DRAIN="30"))
    try:
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=20) == 128 + signal.SIGTERM
    finally:
        _kill_group(proc)
    created, deleted = _made(tmp_path)
    assert len(created) == 1 and len(deleted) == 1
    assert _left(tmp_path) == [] and _records(tmp_path) == []


@pytest.mark.parametrize("sweeper", ["simulator-own", "baseline"])
@HELPERS
def test_simulator_own_cut_off_is_swept_by_the_next(gate, sweeper, tmp_path, repo):
    _devices(tmp_path, "iPhone 17")
    proc = _start_own(gate, tmp_path, _own_env(tmp_path))
    proc.kill()
    proc.wait()
    _kill_group(proc)
    assert len(_left(tmp_path)) == 1 and len(_records(tmp_path)) == 1
    if sweeper == "baseline":
        done = _run(gate, tmp_path, "baseline", "--remove", cwd=repo.path,
                    env=_env(tmp_path))
    else:
        done = _own(gate, tmp_path, "true")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "removed 1 phone" in done.stderr
    assert _left(tmp_path) == [] and _records(tmp_path) == []


def _record(tmp_path: Path, name: str, folder: str) -> Path:
    path = tmp_path / "locks" / f"simulator-own-{name}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"name": name, "folder": folder, "at": time.time()}))
    return path


def _checkout(gate: Path) -> str:
    return str(gate.resolve().parents[3])


@HELPERS
def test_simulator_own_sweeps_only_its_own_recorded_phones(gate, tmp_path):
    names = ["own-other-00000000", "own-live-00000000", "own-mine-00000000",
             "own-unrecorded-00000000"]
    phones = {"com.apple.CoreSimulator.SimRuntime.iOS-26-0": [
        {"name": name, "udid": name.upper(), "state": "Booted"}
        for name in names + ["own-mine-00000000x"]]}
    _devices(tmp_path, "iPhone 17", extra=phones)
    _record(tmp_path, "own-other-00000000", "/somewhere/else")
    live = _record(tmp_path, "own-live-00000000", _checkout(gate))
    _record(tmp_path, "own-mine-00000000", _checkout(gate))
    broken = tmp_path / "locks" / "simulator-own-own-broken-00000000.json"
    broken.write_text("{half")
    with open(live) as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        assert _own(gate, tmp_path, "true").returncode == 0
    assert sorted(_left(tmp_path)) == sorted(
        n for n in names + ["own-mine-00000000x"] if n != "own-mine-00000000")
    assert [p.name for p in _records(tmp_path)] == [
        "simulator-own-own-broken-00000000.json",
        "simulator-own-own-live-00000000.json",
        "simulator-own-own-other-00000000.json"]


@HELPERS
def test_simulator_own_copies_a_device_type_that_no_phone_has(gate, tmp_path):
    _devices(tmp_path)
    assert _own(gate, tmp_path, "true", "--like", "iPhone Air").returncode == 0
    created, _deleted = _made(tmp_path)
    assert "type.iPhone-Air com.apple.CoreSimulator.SimRuntime.iOS-27-2" in created[0]


@HELPERS
def test_simulator_own_that_cannot_make_a_phone_runs_nothing(gate, tmp_path):
    _devices(tmp_path)
    done = _own(gate, tmp_path, f"touch '{tmp_path}/ran'",
                env=_own_env(tmp_path, XCRUN_CREATE_FAIL="1"))
    assert done.returncode == 2, done.stdout + done.stderr
    assert "could not make a phone" in done.stderr
    assert not (tmp_path / "ran").exists() and _records(tmp_path) == []
    assert _own(gate, tmp_path, "true", "--like", "No Such Phone").returncode == 2
    assert _run(gate, tmp_path, "simulator-own", env=_own_env(tmp_path)).returncode == 2


@HELPERS
def test_simulator_own_keeps_its_id_when_the_device_list_goes_quiet(gate, tmp_path):
    _devices(tmp_path)
    done = _own(gate, tmp_path, 'echo "own=$DARK_ARMY_SIMULATOR_OWN"',
                env=_own_env(tmp_path, XCRUN_BLIND_AFTER_CREATE="1"))
    assert done.returncode == 0, done.stdout + done.stderr
    created, deleted = _made(tmp_path)
    assert len(created) == 1 and len(deleted) == 1
    assert f"own={deleted[0]}" in done.stdout
    assert _records(tmp_path) == []


#: A child whose exit event is delivered before it can be reaped, as macOS
#: sometimes does: `poll()` says running until somebody waits for it.
LATE_REAP = """
import subprocess, sys

class Late:
    def __init__(self):
        self.real = subprocess.Popen(["sleep", "0.3"])
        self.pid, self.reaped = self.real.pid, False
    def poll(self):
        return self.real.returncode if self.reaped else None
    def wait(self):
        self.real.wait()
        self.reaped = True
        return self.real.returncode

program = sys.stdin.read().split("\\nmode, rest = sys.argv[1]")[0]
exec(compile(program, "simulator", "exec"))
print(watch(Late(), 0, "none"))
"""


@HELPERS
def test_a_looping_watch_ends_when_the_exit_is_heard_before_it_can_be_reaped(
        gate, tmp_path):
    text = gate.read_text()
    start = text.index("SIMULATOR_PY <<'PY' || true\n")
    program = text[text.index("\n", start) + 1:text.index("\nPY\n", start)]
    env = _crashing(tmp_path)
    done = subprocess.run(["python3", "-I", "-c", LATE_REAP], input=program,
                          env=env, capture_output=True, text=True, timeout=20)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "None\n"


#: A command already ended when the second report is read: `watch` must leave
#: that to the end check, which keeps a green run green.
ENDED = """
import subprocess, sys

class Ended:
    def __init__(self):
        self.real = subprocess.Popen(["sleep", "5"])
        self.pid = self.real.pid
    def poll(self):
        return 0
    def wait(self):
        return 0

program = sys.stdin.read().split("\\nmode, rest = sys.argv[1]")[0]
exec(compile(program, "simulator", "exec"))
child = Ended()
print(looping(0, "AAAA-17") is not None, watch(child, 0, "AAAA-17"))
child.real.kill()
child.real.wait()
"""


@HELPERS
def test_a_looping_report_read_with_the_exit_does_not_end_an_ended_run(
        gate, tmp_path):
    text = gate.read_text()
    start = text.index("SIMULATOR_PY <<'PY' || true\n")
    program = text[text.index("\n", start) + 1:text.index("\nPY\n", start)]
    env = _crashing(tmp_path)
    _twice(tmp_path / "crashes")
    done = subprocess.run(["python3", "-I", "-c", ENDED], input=program,
                          env=env, capture_output=True, text=True, timeout=20)
    assert done.stdout == "True None\n", done.stderr


@HELPERS
@pytest.mark.parametrize("how,code", [
    ("sleep 30", 70), ("exit 75", 70), ("exit 0", 0),
], ids=["ended-mid-run", "red-at-the-end", "green-at-the-end"])
def test_a_looping_phone_beside_our_own_crash_is_counted(gate, how, code, tmp_path):
    _devices(tmp_path, "iPhone 17")
    _twice(tmp_path / "staged")
    # As far ahead as the two above: a slow start of the helper is never after it.
    _report(tmp_path / "staged", "BobPhone", ident="com.robertandrosz.bobphone", at=65)
    if how == "sleep 30":
        done = _watched(gate, tmp_path, _lands(tmp_path, how))
    else:
        done = _at_the_end(gate, tmp_path, how)
    assert done.returncode == code, done.stdout + done.stderr
    assert "not a test failure" not in done.stderr
    said = [l for l in done.stderr.splitlines() if l.startswith("SIMULATOR ")]
    assert len(said) == 1 and said[0].startswith("SIMULATOR LOOP, COUNTED: ")
    assert "a crash of our own is there too" in said[0]
    # The merge check reads that line as nothing but a result.
    assert not said[0].encode().startswith(
        landing_check._QUEUE_LINES[landing_check.EXIT_TIMEOUT])
