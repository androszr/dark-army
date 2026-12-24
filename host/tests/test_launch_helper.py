"""`hooks.LAUNCH_SCRIPT` — the helper a Terminal window runs.

It is a string installed as a file and run under whatever `python3` the
person's shell finds, so it is held to `NOTIFY_SCRIPT`'s rule: standard
library only, nothing newer than 3.9. The bind proof is run for real: the pid
the helper writes as its receipt is the pid of the process it becomes.
"""

from __future__ import annotations

import ast
import json
import os
import stat
import subprocess
import sys

import pytest

from dark_army_daemon import origin, subprocess_env, terminal_app
from dark_army_menubar import hooks

TOKEN = "0123456789abcdef"


def test_the_script_is_stdlib_only_and_parses_as_python_3_9():
    tree = ast.parse(hooks.LAUNCH_SCRIPT, feature_version=(3, 9))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported
    assert imported <= set(sys.stdlib_module_names), imported
    assert "dark_army" not in hooks.LAUNCH_SCRIPT.replace("dark-army", "")
    assert not any(isinstance(n, ast.Match) for n in ast.walk(tree))
    assert hooks.LAUNCH_SCRIPT.startswith("#!/usr/bin/env python3\n")


def test_the_helper_pins_the_same_token_and_env_shapes_as_the_daemon():
    assert terminal_app.TOKEN_RE.pattern in hooks.LAUNCH_SCRIPT
    assert origin.ENV_VAR in hooks.LAUNCH_SCRIPT
    assert "sys.platform" not in hooks.LAUNCH_SCRIPT


@pytest.fixture()
def home(tmp_path):
    folder = tmp_path / ".dark-army" / "launch"
    folder.mkdir(parents=True)
    os.chmod(folder, 0o700)
    script = tmp_path / ".dark-army" / "dark-army-launch"
    script.write_text(hooks.LAUNCH_SCRIPT)
    os.chmod(script, 0o755)
    return tmp_path


def _spool(home, body, token=TOKEN, mode=0o600):
    path = home / ".dark-army" / "launch" / f"{token}.json"
    path.write_text(body if isinstance(body, str) else json.dumps(body))
    os.chmod(path, mode)
    return path


def _run(home, *args):
    env = {"HOME": str(home), "PATH": os.environ.get("PATH", ""),
           "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(
        [sys.executable, str(home / ".dark-army" / "dark-army-launch"), *args],
        env=env, capture_output=True, text=True, timeout=30)


def test_the_receipt_pid_is_the_agents_own_pid(home, tmp_path):
    """`pid_is_the_agent`: the shell `exec`s the helper and the helper
    `execve`s the agent, so the pid in the receipt is the agent's pid and
    `_pid_descends(pid, pid)` — the existing bind proof — holds."""
    work = tmp_path / "work"
    work.mkdir()
    stamp = origin.stamp("card-start", "abc", "")
    probe = ("import json, os; print(json.dumps([os.getpid(), os.getcwd(), "
             "os.environ.get('BOB_COMPANION_ORIGIN'), os.environ.get('HOME')]))")
    spool = _spool(home, {"argv": [sys.executable, "-c", probe],
                          "cwd": str(work), "env": {origin.ENV_VAR: stamp}})
    done = _run(home, TOKEN)
    assert done.returncode == 0, done.stderr
    pid, cwd, got_stamp, got_home = json.loads(done.stdout)
    receipt = home / ".dark-army" / "launch" / f"{TOKEN}.pid"
    assert int(receipt.read_text()) == pid
    assert stat.S_IMODE(receipt.stat().st_mode) == 0o600
    assert os.path.realpath(cwd) == os.path.realpath(str(work))
    assert got_stamp == stamp
    assert got_home == str(home)
    assert not spool.exists()


def test_no_stamp_adds_no_variable(home, tmp_path):
    probe = "import os; print(os.environ.get('BOB_COMPANION_ORIGIN'))"
    _spool(home, {"argv": [sys.executable, "-c", probe], "cwd": str(tmp_path),
                  "env": {}})
    done = _run(home, TOKEN)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "None"


def test_a_hostile_prompt_reaches_the_agent_as_one_untouched_argument(home, tmp_path):
    prompt = "x\" ; touch PWNED $(touch PWNED) `touch PWNED`\n'y'"
    probe = "import sys, json; print(json.dumps(sys.argv[1:]))"
    _spool(home, {"argv": [sys.executable, "-c", probe, prompt],
                  "cwd": str(tmp_path), "env": {}})
    done = _run(home, TOKEN)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [prompt]
    assert not (tmp_path / "PWNED").exists()


@pytest.mark.parametrize("body", [
    "not json",
    "[]",
    {"argv": "claude", "cwd": "{cwd}", "env": {}},
    {"argv": [], "cwd": "{cwd}", "env": {}},
    {"argv": ["/bin/echo", 3], "cwd": "{cwd}", "env": {}},
    {"argv": ["/bin/echo"], "cwd": "/no/such/folder", "env": {}},
    {"argv": ["/bin/echo"], "cwd": "{cwd}", "env": []},
    {"argv": ["/bin/echo"], "cwd": "{cwd}", "env": {"PATH": "/evil"}},
    {"argv": ["/bin/echo"], "cwd": "{cwd}", "env": {origin.ENV_VAR: 5}},
    {"argv": ["/no/such/binary"], "cwd": "{cwd}", "env": {}},
])
def test_a_malformed_spool_execs_nothing_and_prints_one_line(home, tmp_path, body):
    if isinstance(body, dict):
        body = json.loads(json.dumps(body).replace("{cwd}", str(tmp_path)))
    _spool(home, body)
    done = _run(home, TOKEN)
    assert done.returncode == 2
    assert done.stdout == ""
    assert len(done.stderr.strip().splitlines()) == 1
    assert done.stderr.startswith("dark-army-launch:")


@pytest.mark.parametrize("args", [
    [], ["a", "b"], ["../../etc/passwd"], ["0123456789ABCDEF"], ["0123456789abcde"],
    ["0123456789abcdef0"],
])
def test_a_bad_token_is_refused_before_any_file_is_read(home, args):
    done = _run(home, *args)
    assert done.returncode == 2 and done.stdout == ""
    assert len(done.stderr.strip().splitlines()) == 1


def test_a_missing_spool_and_a_loose_spool_are_refused(home, tmp_path):
    assert _run(home, TOKEN).returncode == 2
    _spool(home, {"argv": ["/bin/echo", "hi"], "cwd": str(tmp_path), "env": {}},
           mode=0o644)
    done = _run(home, TOKEN)
    assert done.returncode == 2 and done.stdout == ""
    assert "private" in done.stderr
    assert not (home / ".dark-army" / "launch" / f"{TOKEN}.pid").exists()


# --- a Terminal carrying Dark Army's own Python settings ---------------------

#: What today's Terminal was handed before the fix (the 21 Dec 2026 failure).
OLD_COMMAND = 'exec "$HOME/.dark-army/dark-army-launch" {token}'


def _poisoned(home):
    """The environment a Terminal has when Dark Army's own `osascript` was
    what started it: every py2app name set, `PYTHONHOME` at a bundle that is
    not there."""
    tools = home / "bin"
    tools.mkdir()
    (tools / "python3").symlink_to(sys.executable)
    empty = home / "empty"
    empty.mkdir()
    resources = home / "Dark Army.app" / "Contents" / "Resources"
    env = {name: "1" for name in subprocess_env.PY2APP_ENV_VARS}
    env.update({"HOME": str(home), "PATH": f"{tools}:/usr/bin:/bin",
                "PYTHONHOME": str(resources), "PYTHONPATH": str(empty),
                "PYTHONEXECUTABLE": str(home / "frozen-python"),
                "RESOURCEPATH": str(resources)})
    return env


def _window(env, command):
    """Run the line the way the Terminal window's shell does."""
    return subprocess.run(["/bin/sh", "-c", command], env=env,
                          capture_output=True, text=True, timeout=30)


def _probe_spool(home):
    probe = ("import json, os; "
             "print(json.dumps([os.getpid(), sorted(os.environ)]))")
    _spool(home, {"argv": [sys.executable, "-c", probe], "cwd": str(home),
                  "env": {origin.ENV_VAR: origin.stamp("adhoc")}})


def test_the_old_command_dies_under_the_poisoned_environment(home):
    env = _poisoned(home)
    _probe_spool(home)
    done = _window(env, OLD_COMMAND.format(token=TOKEN))
    assert done.returncode != 0
    assert "Python path configuration" in done.stderr
    assert not (home / ".dark-army" / "launch" / f"{TOKEN}.pid").exists()


def test_the_terminal_command_starts_the_agent_under_the_poisoned_environment(home):
    env = _poisoned(home)
    _probe_spool(home)
    done = _window(env, terminal_app.command_for(TOKEN))
    assert done.returncode == 0, done.stderr
    pid, names = json.loads(done.stdout)
    receipt = home / ".dark-army" / "launch" / f"{TOKEN}.pid"
    assert int(receipt.read_text()) == pid
    assert not set(names) & set(subprocess_env.PY2APP_ENV_VARS)
    assert origin.ENV_VAR in names
