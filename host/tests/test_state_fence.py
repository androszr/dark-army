"""Test runs and tools cannot write into the real state folder.

The "real" folder here is always a throwaway `HOME`: a child's
`sitecustomize.py` makes the password database answer it, so nothing in these
tests can touch this account's own `~/.dark-army`.
"""

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from dark_army_daemon import paths
from tests import state_fence

HOST = Path(__file__).resolve().parents[1]
REPO = HOST.parent

#: Makes `pwd.getpwuid` answer the throwaway `HOME`, so both
#: `paths.real_state_dirs` and the fence treat it as the real account.
_FAKE_ACCOUNT = """
import os, pwd
_real = pwd.getpwuid
def _fake(uid):
    row = list(_real(uid))
    row[5] = os.environ["HOME"]
    return pwd.struct_passwd(row)
pwd.getpwuid = _fake
"""

_SEED = {"version": 1, "url": "https://mailbox.example", "push_secret": "s",
         "channels": {}}


def _throwaway(tmp_path, *, import_daemon: bool):
    home = tmp_path / "home"
    state = home / ".dark-army"
    state.mkdir(parents=True)
    store = state / "relay.json"
    store.write_text(json.dumps(_SEED))
    shim = tmp_path / "shim"
    shim.mkdir()
    body = _FAKE_ACCOUNT
    if import_daemon:
        body += "import dark_army_daemon.paths\n"
    (shim / "sitecustomize.py").write_text(body)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("DARK_ARMY_", "PYTEST_", "BOB_"))}
    env["HOME"] = str(home)
    env["PYTHONPATH"] = os.pathsep.join([str(shim), str(HOST)])
    return env, store


def _run(env, *args):
    return subprocess.run([sys.executable, *args], cwd=str(HOST), env=env,
                          capture_output=True, text=True, timeout=240)


@pytest.mark.slow
def test_the_21_december_run_is_refused(tmp_path):
    env, store = _throwaway(tmp_path, import_daemon=True)
    before = store.read_bytes()
    done = _run(env, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                "tests/test_route_push.py")
    out = done.stdout + done.stderr
    assert done.returncode == 4, out
    assert "imported dark_army_daemon before pytest" in out
    assert store.read_bytes() == before


@pytest.mark.slow
def test_without_the_startup_check_the_save_is_still_refused(tmp_path):
    env, store = _throwaway(tmp_path, import_daemon=True)
    plugin = tmp_path / "shim" / "no_start_check.py"
    plugin.write_text("from tests import state_fence\n"
                      "state_fence.check_start = lambda: None\n")
    before = store.read_bytes()
    done = _run(env, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                "-p", "no_start_check", "tests/test_route_push.py")
    out = done.stdout + done.stderr
    assert done.returncode not in (0, 4), out
    assert "real" in out and "state folder" in out
    assert store.read_bytes() == before


@pytest.mark.slow
def test_relay_save_itself_refuses_in_a_fenced_process(tmp_path):
    env, store = _throwaway(tmp_path, import_daemon=True)
    env[paths.STATE_FENCE_ENV] = "1"
    before = store.read_bytes()
    done = _run(env, "-c",
                "from dark_army_daemon import relay\n"
                "data = relay.load()\n"
                "data['url'] = 'https://other.example'\n"
                "relay.save(data)\n")
    assert done.returncode != 0
    assert "real state folder" in done.stderr
    assert store.read_bytes() == before


@pytest.mark.slow
def test_a_swallowed_refusal_still_fails_its_test(tmp_path):
    env, store = _throwaway(tmp_path, import_daemon=False)
    case = tmp_path / "case" / "test_swallow.py"
    case.parent.mkdir()
    case.write_text(
        "import os\n"
        "def test_swallows():\n"
        "    path = os.path.join(os.environ['HOME'], '.dark-army', 'x')\n"
        "    try:\n"
        "        open(path, 'w')\n"
        "    except Exception:\n"
        "        pass\n")
    done = _run(env, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                "-c", str(HOST / "pytest.ini"), "--rootdir", str(HOST),
                "-p", "tests.conftest", str(case))
    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert "real state folder" in out
    assert not (store.parent / "x").exists()


@pytest.fixture
def fake_real(tmp_path, monkeypatch):
    """A folder the hook treats as real for this test alone."""
    real = tmp_path / ".dark-army"
    real.mkdir()
    (real / "seed").write_text("seed")
    (real / "sub").mkdir()
    monkeypatch.setattr(state_fence, "ROOTS", (os.path.realpath(real),))
    start = len(state_fence.REFUSED)
    yield real
    del state_fence.REFUSED[start:]


@pytest.mark.parametrize("act", [
    lambda real, out: open(real / "new", "w"),
    lambda real, out: os.open(str(real / "seed"), os.O_WRONLY),
    lambda real, out: os.mkdir(real / "dir"),
    lambda real, out: os.rename(real / "seed", out / "moved"),
    lambda real, out: os.replace(out / "src", real / "seed"),
    lambda real, out: os.remove(real / "seed"),
    lambda real, out: os.rmdir(real / "sub"),
    lambda real, out: os.chmod(real / "seed", 0o600),
    lambda real, out: os.link(real / "seed", out / "hard"),
    lambda real, out: os.symlink(out / "src", real / "soft"),
    lambda real, out: os.truncate(real / "seed", 0),
    lambda real, out: os.utime(real / "seed"),
    lambda real, out: shutil.rmtree(real),
    lambda real, out: shutil.rmtree(real, ignore_errors=True),
], ids=["open-w", "os-open", "mkdir", "rename-from", "rename-to", "remove",
        "rmdir", "chmod", "link", "symlink", "truncate", "utime",
        "rmtree", "rmtree-ignoring-errors"])
def test_the_hook_refuses_every_write(fake_real, tmp_path, act):
    out = tmp_path / "out"
    out.mkdir()
    (out / "src").write_text("x")
    with pytest.raises(state_fence.RealStateRefused):
        act(fake_real, out)
    assert (fake_real / "seed").read_text() == "seed"
    assert (fake_real / "sub").is_dir()


def test_the_hook_refuses_sqlite_and_unix_sockets(fake_real, monkeypatch):
    import socket
    import sqlite3
    with pytest.raises(state_fence.RealStateRefused):
        sqlite3.connect(str(fake_real / "board.db"))
    # A unix address is at most 104 bytes; the hook fires before the file
    # is looked for, so a short folder that does not exist will do.
    monkeypatch.setattr(state_fence, "ROOTS", ("/nowhere/.dark-army",))
    with socket.socket(socket.AF_UNIX) as sock:
        with pytest.raises(state_fence.RealStateRefused):
            sock.connect("/nowhere/.dark-army/hook.sock")


def test_the_hook_allows_reads_and_writes_elsewhere(fake_real, tmp_path):
    assert (fake_real / "seed").read_text() == "seed"
    assert os.listdir(fake_real)
    other = tmp_path / "project" / ".dark-army"
    other.mkdir(parents=True)
    (other / "key").write_text("k")
    os.remove(other / "key")


def test_the_fence_env_name_is_the_daemons():
    assert state_fence.FENCE_ENV == paths.STATE_FENCE_ENV


def test_state_fenced_is_false_when_frozen(monkeypatch):
    monkeypatch.setenv(paths.STATE_FENCE_ENV, "1")
    assert paths.state_fenced() is True
    monkeypatch.setattr(sys, "frozen", "macosx_app", raising=False)
    assert paths.state_fenced() is False


def test_refuse_real_state_names_the_path():
    real = paths.real_state_dirs()[0]
    with pytest.raises(RuntimeError, match="real state folder"):
        paths.refuse_real_state(real / "relay.json")
    paths.refuse_real_state(real.parent / "elsewhere")


def test_isolate_refuses_once_the_daemon_is_imported():
    with pytest.raises(RuntimeError):
        state_fence.isolate("x")


#: Tools that import the daemon or the app and do not call `isolate(`, with
#: the reason each is safe.
_ALLOWED = {
    "compaction_boundary_audit.py": "reads transcripts, writes no state",
    "cpu_monitor.py": "writes the real folder on purpose (the CPU ledger)",
    "grok_leader_probe.py": "a probe of the live Grok leader, writes no state",
    "first_run_walkthrough.py": "checks its own throwaway HOME",
    "desktop_usability_fixture.py": "checks its own throwaway HOME",
    "demo_shots.py": "checks its own throwaway HOME",
    "ship_efficiency.py": "reads skill_costs, writes no state",
    "agent_wakes.py": "opens history.db read-only, writes no state",
    "waiting_helpers.py": "reads transcripts, writes no state",
    "sync_security_audit_skill.py": "copies repo files only",
    "sync_shunt_skill.py": "copies repo files only",
}


def _imports_the_product(tree) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        elif isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        else:
            continue
        if any(n.split(".")[0] in ("dark_army_daemon", "dark_army_menubar")
               for n in names):
            return True
    return False


def test_every_tool_that_imports_the_daemon_is_fenced_or_named():
    missing = []
    for tool in sorted((REPO / "tools").glob("*.py")):
        source = tool.read_text(encoding="utf-8")
        if not _imports_the_product(ast.parse(source)):
            continue
        if "isolate(" not in source and tool.name not in _ALLOWED:
            missing.append(tool.name)
    assert missing == []
