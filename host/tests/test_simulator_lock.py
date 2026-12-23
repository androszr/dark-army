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
  list) [ -f "$XCRUN_DEVICES" ] || exit 1; cat "$XCRUN_DEVICES" ;;
  bootstatus)
    if [ -n "$XCRUN_BOOT_LOCK" ]; then
      /usr/bin/lockf -s -k -t 0 "$XCRUN_BOOT_LOCK" true 2>/dev/null
      [ $? = 75 ] && echo held >> "$XCRUN_CALLS" || echo free >> "$XCRUN_CALLS"
    fi
    [ -n "$XCRUN_BOOT_SLEEP" ] && exec sleep "$XCRUN_BOOT_SLEEP"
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


def _env(tmp_path: Path, **extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in (
        "DARK_ARMY_SUITE_LOCK_HELD", "DARK_ARMY_SIMULATOR_LOCK_HELD",
        "DARK_ARMY_SIMULATOR_LOCK_TIMEOUT", "DARK_ARMY_SUITE_LOCK_TIMEOUT")}
    env["DARK_ARMY_SIMULATOR_LOCK_DIR"] = str(tmp_path / "locks")
    env["DARK_ARMY_SUITE_LOCK"] = str(tmp_path / "suite.lock")
    env["SCRATCH"] = str(tmp_path / "scratch")
    stubs = tmp_path / "xcrun-stub"
    stubs.mkdir(exist_ok=True)
    (stubs / "xcrun").write_text(STUB_XCRUN)
    (stubs / "xcrun").chmod(0o755)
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
def test_the_helper_never_switches_a_phone_off(gate, tmp_path):
    _devices(tmp_path)
    assert _boot(gate, tmp_path).returncode == 0
    assert not [c for c in _calls(tmp_path) if "shutdown" in c or "erase" in c]
    text = gate.read_text()
    block = text[text.index(_OPEN):text.index(_CLOSE)]
    assert '"shutdown"' not in block and "simctl shutdown" not in block
    # The real waits: 20 s on one home screen, at most 90 s, looked at every 2 s.
    for name, value in (("SETTLE", 20), ("SETTLE_MAX", 90), ("SETTLE_POLL", 2),
                        ("BOOT_BUDGET", 150)):
        assert f'seconds("{name}", {value})' in block


@HELPERS
@pytest.mark.parametrize("slept,said", [
    ("60", "could not start iPhone 17"), ("1", "home screen not settled"),
], ids=["a-start-that-hangs", "a-settle-that-gets-what-is-left"])
def test_the_start_and_the_settle_share_one_deadline(gate, slept, said, tmp_path):
    _devices(tmp_path)
    began = time.monotonic()
    done = _boot(gate, tmp_path, _quick(
        tmp_path, XCRUN_BOOT_SLEEP=slept, XCRUN_CHANGES="100000",
        DARK_ARMY_SIMULATOR_BOOT_BUDGET="3", DARK_ARMY_SIMULATOR_SETTLE_MAX="60"))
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
    hold("iphone-17")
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


@HELPERS
def test_a_destination_given_as_its_own_word_is_keyed_by_id(gate, tmp_path):
    done = _run(gate, tmp_path, "simulator", "--", "sh", "-c",
                "ps -o args= -p $PPID; true", "xcodebuild", "-destination",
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
                *_script("ps -o args= -p $PPID; true"),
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
        assert "longest timeout" in _brief(role)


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
