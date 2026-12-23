#!/usr/bin/env python3
"""The checks a landing runs, on the merge commit itself.

Dark Army's merge check (`project_scripts.LANDING_TEXT`) runs this in the
card's folder, detached at the merge commit, before the main line moves
(`docs/card-worktrees.md`, *The checks*):

- the whole host suite, always;
- the Mac app's suite when `panel/` or `ios/` differs between the reviewed
  branch (`HEAD^2`) and the merge commit, the phone's when `ios/` does: equal
  trees are the input the review already tested. A `HEAD` that is not a merge
  runs all three.

It says which check is running in the words `merges.CheckProgress` reads.
The phone's suite also takes its simulator's own lock, once it has its turn
(`docs/machine-load.md`, *One simulator at a time*).

No failing test is run again. Exit 0 is green; 75 means nothing was proved
(the test queue gave up or ended a stuck run, or another run held the
simulator) and only those locks can cause it; anything else is red, and red
wins over a 75.

Stdlib only and Python 3.9-compatible: it runs under whatever `python3` the
app's shell has.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

EXIT_RED = 1
#: `tools/suite_lock.py`'s two "nothing was proved" codes; both leave as 75.
EXIT_TIMEOUT = 75
EXIT_STUCK = 76
#: Seconds the queue is waited on: less than the whole check's 1,800 s.
LOCK_WAIT_SECONDS = 900
#: The lines the queue, or the simulator's watch, prints when it, and not the
#: tests, ended a run. An exit
#: code alone is not proof: `xcodebuild` has a 75 of its own.
_QUEUE_LINES = {
    EXIT_TIMEOUT: (b"suite lock: gave up", b"suite lock: left the line",
                   b"SIMULATOR LOOPING"),
    EXIT_STUCK: (b"suite lock: this run proved nothing",),
}
#: What `lockf` says when another run kept the simulator the whole wait.
_SIMULATOR_BUSY = re.compile(rb"^lockf: .*simulator-.*: already locked\s*$")
#: Where `node`, `git` and friends live when the app's PATH is launchd's.
_TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin")


def environment(env) -> dict:
    """The checks' environment: the merge script's own `DARK_ARMY_*` names
    and the daemon's two git settings taken out (the suite runs as it does in
    a shell), a usable `PATH` and a UTF-8 locale."""
    out = {k: v for k, v in env.items()
           if k not in ("DARK_ARMY_ROOT", "DARK_ARMY_WORKTREE",
                        "DARK_ARMY_CARD_ID", "DARK_ARMY_BRANCH",
                        "GIT_OPTIONAL_LOCKS", "GIT_TERMINAL_PROMPT")}
    path = [p for p in out.get("PATH", "").split(os.pathsep) if p]
    out["PATH"] = os.pathsep.join(
        path + [d for d in _TOOL_DIRS if d not in path])
    if not (out.get("LANG") or out.get("LC_ALL")):
        out["LANG"] = "en_US.UTF-8"
    return out


def differs(root: Path, *paths: str) -> bool:
    """Whether these folders differ between the reviewed branch and the merge
    commit. True on any doubt, a `HEAD` that is not a merge included."""
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args],
                              stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=120).returncode
    try:
        if git("rev-parse", "-q", "--verify", "HEAD^2") != 0:
            return True
        return git("diff", "--quiet", "HEAD^2", "HEAD", "--", *paths) != 0
    except (OSError, subprocess.SubprocessError):
        return True


def gates(root: Path) -> list:
    keys = ["host_tests"]
    if differs(root, "panel", "ios"):
        keys.append("panel_tests")
    if differs(root, "ios"):
        keys.append("phone_tests")
    return keys


def venv_of(root: Path, main_root: str) -> "Path | None":
    """The host's venv: the folder's own, else the main checkout's."""
    for base in (str(root), main_root):
        if base and os.access(os.path.join(base, "host/.venv/bin/pytest"),
                              os.X_OK):
            return Path(base) / "host/.venv"
    return None


def queued(root: Path, label: str, command: list) -> list:
    """`command` at low priority, in the test queue."""
    argv = [sys.executable, str(root / "tools/suite_lock.py"),
            "--timeout", str(LOCK_WAIT_SECONDS)]
    if label:
        argv += ["--label", label]
    argv += ["--", *command]
    low = root / ".claude/skills/buildidea/low-priority.sh"
    return ["/bin/bash", str(low), *argv] if low.is_file() else argv


def on_simulator(root: Path, command: list) -> list:
    """`command` under the lock of the simulator it names. It goes inside the
    test queue, so a run still in line holds no iPhone."""
    gate = root / ".claude/skills/buildidea/gate.sh"
    return ["/bin/bash", str(gate), "simulator", "--", *command] \
        if gate.is_file() else command


def run(argv: list, cwd: Path, env: dict) -> "tuple[int, bool]":
    """Run one check, its output passed straight on. `(exit, the queue or the
    simulator's lock said it was the one that ended it)`."""
    sys.stdout.flush()
    try:
        proc = subprocess.Popen(argv, cwd=str(cwd), env=env,
                                stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
    except OSError as err:
        print("merge check: could not run %s: %s" % (argv[0], err.strerror))
        return EXIT_RED, False
    seen: set = set()

    def pass_on() -> None:
        out = sys.stdout.buffer
        for line in iter(proc.stdout.readline, b""):
            for code, words in _QUEUE_LINES.items():
                if line.startswith(words):
                    seen.add(code)
            if _SIMULATOR_BUSY.match(line):
                seen.add(EXIT_TIMEOUT)
            out.write(line)
            out.flush()

    reader = threading.Thread(target=pass_on, daemon=True)
    reader.start()
    code = proc.wait()
    # A program the check left behind may hold the pipe open.
    reader.join(timeout=5.0)
    return code, code in seen


def iphone(env: dict, root: "Path | None" = None) -> str:
    """The iPhone to test on, `""` with none. The gate helper names it, since
    it leaves out a phone that keeps crashing; its refusal is final. Without
    the helper: an available one, a booted one first."""
    gate = root / ".claude/skills/buildidea/gate.sh" if root else None
    if gate is not None and gate.is_file():
        try:
            picked = subprocess.run(
                ["/bin/bash", str(gate), "simulator-pick"], env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return ""
        if picked.returncode != 0:
            print("merge check: %s" % picked.stderr.decode(errors="replace").strip())
            return ""
        return picked.stdout.decode(errors="replace").strip()
    try:
        done = subprocess.run(
            ["xcrun", "simctl", "list", "devices", "available", "--json"],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=60)
        runtimes = json.loads(done.stdout).get("devices") or {}
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return ""
    found = [d for runtime, devices in sorted(runtimes.items(), reverse=True)
             if "iOS" in runtime for d in devices
             if str(d.get("name", "")).startswith("iPhone")]
    found.sort(key=lambda d: d.get("state") != "Booted")
    return str(found[0]["name"]) if found else ""


def check(key: str, root: Path, main_root: str, env: dict,
          runner) -> "tuple[int, bool]":
    if key == "host_tests":
        venv = venv_of(root, main_root)
        if venv is None:
            print("merge check: no host/.venv here or in the main checkout")
            return EXIT_RED, False
        return runner(queued(root, "", [
            str(venv / "bin/pytest"), "-q", "-n", "8", "-p",
            "no:cacheprovider"]), root / "host", env)
    if key == "panel_tests":
        return runner(queued(root, "", [
            "sh", "-c", "swift build --build-tests && swift test --skip-build"
        ]), root / "panel", env)
    name = iphone(env, root)
    if not name:
        print("merge check: no iPhone simulator is available")
        return EXIT_RED, False
    # The gate helper starts a phone that is off, inside its lock, and waits
    # for its home screen. A boot here would hide the cold start from it.
    build = tempfile.mkdtemp(prefix="dark-army-landing-phone-")
    try:
        return runner(queued(root, "phone", on_simulator(root, [
            "xcodebuild", "test", "-project", "BobPhone.xcodeproj",
            "-scheme", "BobPhone", "-destination",
            "platform=iOS Simulator,name=" + name,
            "-skipPackagePluginValidation", "-derivedDataPath", build,
        ])), root / "ios", env)
    finally:
        shutil.rmtree(build, ignore_errors=True)


def main(root: "Path | None" = None, env=None, runner=run) -> int:
    env = os.environ if env is None else env
    root = Path(root or env.get("DARK_ARMY_WORKTREE") or os.getcwd())
    main_root = env.get("DARK_ARMY_ROOT", "")
    child = environment(env)
    keys = gates(root)
    print("merge check: %d gate(s) to check" % len(keys))
    red = untested = False
    for key in keys:
        print("merge check: %s" % key, flush=True)
        code, queue_ended = check(key, root, main_root, child, runner)
        if code == 0:
            continue
        if queue_ended and code in (EXIT_TIMEOUT, EXIT_STUCK):
            untested = True
            print("merge check: %s not run: the test queue or the simulator's "
                  "lock did not let it finish" % key, flush=True)
        else:
            red = True
            print("merge check: %s failed (exit %d)" % (key, code), flush=True)
    if red:
        return EXIT_RED
    if untested:
        return EXIT_TIMEOUT
    print("merge check: %d gate(s) passed" % len(keys))
    return 0


if __name__ == "__main__":
    sys.exit(main())
