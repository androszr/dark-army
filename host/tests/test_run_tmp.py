"""`tools/run_tmp.py`: every run uses a small temporary folder and clears it.

Real processes throughout: the point of the module is what happens when a run
passes, fails, is stopped or is cut off, and only real processes show that.
Each case points the shared temporary folder at an empty one under
`tmp_path`, so "left nothing behind" is a listing of that folder.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools" / "suite_lock.py"
RUN_TMP = REPO / "tools" / "run_tmp.py"
CONFTEST = REPO / "host" / "tests" / "conftest.py"
PYCACHE = "dark-army-tests-pycache"


def _load():
    spec = importlib.util.spec_from_file_location("run_tmp_under_test", RUN_TMP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def shared(tmp_path, monkeypatch) -> Path:
    """The stand-in for the Mac's shared temporary folder, with no run folder
    and no queue inherited from the run this file itself is part of."""
    folder = tmp_path / "shared"
    folder.mkdir()
    for name in ("DARK_ARMY_RUN_TMPDIR", "DARK_ARMY_SHARED_TMPDIR",
                 "DARK_ARMY_SUITE_LOCK_HELD", "DARK_ARMY_SUITE_LOCK_TIMEOUT",
                 "PYTHONPYCACHEPREFIX"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TMPDIR", str(folder))
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(tmp_path / "lock"))
    # A card's folder would count these runs against its allowance.
    monkeypatch.chdir(tmp_path)
    return folder


def _wait(condition, seconds: float = 20.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return bool(condition())


def _text(path: Path) -> str:
    try:
        return path.read_text()
    except OSError:
        return ""


def _wrapper(*args: str, tool: Path = TOOL, **kwargs) -> subprocess.Popen:
    kwargs.setdefault("stdout", subprocess.PIPE)
    kwargs.setdefault("stderr", subprocess.PIPE)
    return subprocess.Popen([sys.executable, str(tool), *args], text=True, **kwargs)


def _run(*args: str, tool: Path = TOOL, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(tool), *args], text=True,
                          capture_output=True, timeout=timeout)


def _says_folder(code: int = 0) -> str:
    return ("import os,sys,tempfile; print(tempfile.gettempdir()); "
            f"open(os.path.join(tempfile.gettempdir(),'f'),'w').close(); sys.exit({code})")


def _is_run_folder(path: str) -> bool:
    return path.startswith("/tmp/da-run-")


# -- through the queue --------------------------------------------------------

@pytest.mark.parametrize("code", [0, 3])
def test_a_queued_run_uses_its_own_folder_and_leaves_nothing(shared, code):
    done = _run("--", sys.executable, "-c", _says_folder(code))
    assert done.returncode == code, done.stderr
    folder = done.stdout.strip()
    assert _is_run_folder(folder)
    assert not os.path.lexists(folder)
    assert os.listdir(shared) == []


def test_a_stopped_run_leaves_nothing(shared, tmp_path):
    mark = tmp_path / "mark"
    child = (f"import os,time; open({str(mark)!r},'w').write(os.environ['TMPDIR']); "
             "time.sleep(60)")
    wrapper = _wrapper("--", sys.executable, "-c", child)
    assert _wait(lambda: _text(mark))
    wrapper.send_signal(signal.SIGTERM)
    wrapper.communicate(timeout=30)
    assert _is_run_folder(_text(mark))
    assert not os.path.lexists(_text(mark))
    assert os.listdir(shared) == []


def test_a_killed_wrapper_keeps_the_folder_until_its_command_ends(shared, tmp_path):
    mark = tmp_path / "mark"
    child = (f"import os,time; open({str(mark)!r},'w').write("
             "os.environ['TMPDIR']+' '+str(os.getpid())); time.sleep(60)")
    wrapper = _wrapper("--", sys.executable, "-c", child,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert _wait(lambda: len(_text(mark).split()) == 2)
    folder, pid = _text(mark).split()
    try:
        wrapper.send_signal(signal.SIGKILL)
        wrapper.wait(timeout=30)
        time.sleep(1.0)
        assert os.path.isdir(folder), "removed under a command still running"
    finally:
        os.kill(int(pid), signal.SIGKILL)
    assert _wait(lambda: not os.path.lexists(folder))
    assert os.listdir(shared) == []


def test_a_run_the_queue_ends_leaves_nothing(shared, tmp_path):
    mark = tmp_path / "mark"
    child = (f"import os,time; open({str(mark)!r},'w').write(os.environ['TMPDIR']); "
             "time.sleep(60)")
    # Long enough for a busy runner to start Python and write the mark.
    done = _run("--run-limit", "8", "--idle-limit", "0", "--", sys.executable, "-c", child)
    assert done.returncode == 76, done.stderr
    assert _is_run_folder(_text(mark))
    assert not os.path.lexists(_text(mark))
    assert os.listdir(shared) == []


# -- a pytest run outside the queue -------------------------------------------

BEGIN = "# --- the run's own temporary folder"
END = "# --- end of the run's own folder"


def _project(tmp_path: Path, body: str) -> Path:
    """A throwaway checkout holding only the conftest's top block."""
    source = CONFTEST.read_text()
    block = source[source.index(BEGIN):source.index(END)]
    host = tmp_path / "proj" / "host"
    (host / "tests").mkdir(parents=True)
    (tmp_path / "proj" / "tools").mkdir()
    shutil.copy(RUN_TMP, tmp_path / "proj" / "tools" / "run_tmp.py")
    (host / "pytest.ini").write_text("[pytest]\n")
    (host / "tests" / "conftest.py").write_text(
        "import os\nimport sys\nimport tempfile\n" + block)
    (host / "tests" / "test_it.py").write_text(
        "import os, tempfile, time\n\n\ndef test_it():\n" + body)
    return host


def _inner(mark: Path, then: str) -> str:
    return (f"    open({str(mark)!r}, 'w').write(tempfile.gettempdir())\n"
            "    tempfile.mkdtemp()\n"
            f"    {then}\n")


PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]


@pytest.mark.parametrize("then, code", [("pass", 0), ("assert False", 1)],
                         ids=["pass", "fail"])
def test_a_pytest_run_that_ends_leaves_nothing(shared, tmp_path, then, code):
    mark = tmp_path / "mark"
    host = _project(tmp_path, _inner(mark, then))
    done = subprocess.run(PYTEST, cwd=host, capture_output=True, text=True, timeout=60)
    assert done.returncode == code, done.stdout + done.stderr
    assert _is_run_folder(_text(mark))
    assert not os.path.lexists(_text(mark))
    assert set(os.listdir(shared)) <= {PYCACHE}


@pytest.mark.parametrize("how", [signal.SIGTERM, signal.SIGKILL],
                         ids=["SIGTERM", "SIGKILL"])
def test_a_pytest_run_that_is_cut_off_leaves_nothing(shared, tmp_path, how):
    mark = tmp_path / "mark"
    host = _project(tmp_path, _inner(mark, "time.sleep(60)"))
    run = subprocess.Popen(PYTEST, cwd=host, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    try:
        assert _wait(lambda: _text(mark))
        time.sleep(0.2)
    finally:
        run.send_signal(how)
        run.wait(timeout=30)
    assert _is_run_folder(_text(mark))
    assert _wait(lambda: not os.path.lexists(_text(mark)))
    assert set(os.listdir(shared)) <= {PYCACHE}


# -- one folder per outermost run ---------------------------------------------

def test_a_nested_wrapper_and_pytest_reuse_the_outer_folder(shared, tmp_path):
    mark = tmp_path / "mark"
    host = _project(tmp_path, _inner(mark, "pass"))
    outer = f"""
import os, subprocess, sys
mine = os.environ['TMPDIR']
print(mine)
env = dict(os.environ, DARK_ARMY_SUITE_LOCK={str(tmp_path / 'other')!r})
del env['DARK_ARMY_SUITE_LOCK_HELD']
inner = subprocess.run([sys.executable, {str(TOOL)!r}, '--', sys.executable, '-c',
                        'import os; print(os.environ["TMPDIR"])'],
                       env=env, capture_output=True, text=True)
print(inner.stdout.strip())
assert os.path.isdir(mine)
subprocess.run({PYTEST!r}, cwd={str(host)!r}, check=True, stdout=subprocess.DEVNULL)
print(open({str(mark)!r}).read())
assert os.path.isdir(mine)
"""
    done = _run("--", sys.executable, "-c", outer)
    assert done.returncode == 0, done.stdout + done.stderr
    folders = done.stdout.split()
    assert len(folders) == 3 and len(set(folders)) == 1, folders
    assert not os.path.lexists(folders[0])


def test_two_runs_at_once_have_their_own_folders(shared, tmp_path):
    module = _load()
    first, second = module.make(), module.make()
    try:
        assert first.path != second.path
        assert first.remove()
        assert not os.path.lexists(first.path) and os.path.isdir(second.path)
    finally:
        second.remove()
    assert not os.path.lexists(second.path)


# -- what removal refuses -----------------------------------------------------

def test_removal_refuses_a_link_in_the_folders_place(shared, tmp_path):
    module = _load()
    folder, neighbour = module.make(), module.make()
    aside = tmp_path / "aside"
    os.rename(folder.path, aside)
    os.symlink(aside, folder.path)
    try:
        assert not folder.remove()
        assert os.path.islink(folder.path) and aside.is_dir()
        assert os.path.isdir(neighbour.path)
    finally:
        os.unlink(folder.path)
        os.rename(aside, folder.path)
        assert folder.remove()
        neighbour.remove()


def test_removal_refuses_another_folder_at_the_same_path(shared, tmp_path):
    module = _load()
    folder = module.make()
    aside = folder.path + "-aside"
    os.rename(folder.path, aside)
    os.mkdir(folder.path, 0o700)
    try:
        assert not folder.remove()
        assert os.path.isdir(folder.path)
    finally:
        os.rmdir(folder.path)
        os.rename(aside, folder.path)
        assert folder.remove()


def test_removal_refuses_a_name_without_the_prefix(shared, tmp_path):
    module = _load()
    other = tmp_path / "not-a-run"
    other.mkdir()
    st = os.lstat(other)
    folder = module.RunFolder(str(other), st.st_dev, st.st_ino, str(shared))
    assert not folder.remove()
    assert other.is_dir()


def test_removal_clears_read_only_folders_and_keeps_a_links_target(shared, tmp_path):
    module = _load()
    target = tmp_path / "target"
    target.mkdir()
    (target / "keep").write_text("x")
    folder = module.make()
    root = Path(folder.path)
    (root / "a" / "b").mkdir(parents=True)
    (root / "a" / "b" / "f").write_text("x")
    os.symlink(target, root / "link")
    os.chmod(root / "a" / "b", 0o000)
    os.chmod(root / "a", 0o500)
    assert folder.remove()
    assert not os.path.lexists(folder.path)
    assert (target / "keep").read_text() == "x"


# -- when it cannot be made ---------------------------------------------------

def _tools(tmp_path: Path, parent: "str | None" = None) -> Path:
    """A copy of the queue tool, with `run_tmp.py` pointed at `parent`, or
    without it at all."""
    folder = tmp_path / "copy" / "tools"
    folder.mkdir(parents=True)
    shutil.copy(TOOL, folder / "suite_lock.py")
    if parent is not None:
        source = RUN_TMP.read_text()
        assert 'PARENT = "/tmp"' in source
        (folder / "run_tmp.py").write_text(
            source.replace('PARENT = "/tmp"', f"PARENT = {parent!r}"))
    return folder / "suite_lock.py"


def test_a_parent_that_cannot_be_written_still_runs_the_command(shared, tmp_path):
    closed = tmp_path / "closed"
    closed.mkdir(mode=0o500)
    done = _run("--", sys.executable, "-c", _says_folder(3),
                tool=_tools(tmp_path, str(closed)))
    assert done.returncode == 3, done.stderr
    assert done.stdout.strip() == str(shared)
    lines = [line for line in done.stderr.splitlines() if line.startswith("run folder:")]
    assert len(lines) == 1 and "using the shared one" in lines[0]


def test_a_missing_run_tmp_still_runs_the_command_and_says_nothing(shared, tmp_path):
    done = _run("--", sys.executable, "-c", _says_folder(),
                tool=_tools(tmp_path))
    assert done.returncode == 0
    assert done.stdout.strip() == str(shared)
    assert "run folder" not in done.stderr and "run_tmp" not in done.stderr
    assert "WARNING:" not in done.stderr


# -- the helper ---------------------------------------------------------------

def test_the_runs_output_closes_when_the_run_ends_not_when_the_helper_does(shared):
    script = f"""
import importlib.util, subprocess
spec = importlib.util.spec_from_file_location('r', {str(RUN_TMP)!r})
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
folder = module.make()
holder = subprocess.Popen(['sleep', '30'], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, pass_fds=(folder.fd,),
                          start_new_session=True)
print(folder.path, holder.pid)
"""
    started = time.monotonic()
    done = subprocess.run([sys.executable, "-c", script], capture_output=True,
                          text=True, timeout=25)
    folder, pid = done.stdout.split()
    try:
        assert time.monotonic() - started < 20
        assert os.path.isdir(folder), "the helper should still be waiting"
    finally:
        os.kill(int(pid), signal.SIGKILL)
    assert _wait(lambda: not os.path.lexists(folder))


# -- Swift's own lock files ---------------------------------------------------

def test_swift_locks_stay_shared(shared, tmp_path, monkeypatch):
    module = _load()
    home = tmp_path / "home"
    work = tmp_path / "work"
    home.mkdir()
    work.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("DARK_ARMY_SHARED_TMPDIR", str(shared))

    def m(path) -> str:
        return os.path.realpath(path).replace("/", "_")

    existing = [f"{m(home)}_.swiftpm_x.lock", f"{m(home)}_Library_y.lock",
                f"{m(work)}_.other.lock"]
    for name in existing + ["unrelated.lock", f"{m(work)}_not-a-lock"]:
        (shared / name).write_text("")
    folder = module.make()
    folder.link_swift_locks(str(work))
    root = Path(folder.path)
    absent = [f"{m(home)}_.swiftpm.lock",
              f"{m(work)}_.build.lock",
              f"{m(work / 'panel')}_.build_workspace-state.json.lock"]
    for name in existing + absent:
        assert (root / name).is_symlink(), name
        assert os.readlink(root / name) == str(shared / name)
    assert not (root / "unrelated.lock").exists()
    assert not os.path.lexists(root / f"{m(work)}_not-a-lock")
    # An absent target is made through the link, in the shared folder.
    (root / absent[1]).write_text("")
    assert (shared / absent[1]).is_file()
    assert folder.remove()
    assert (shared / absent[1]).is_file()
    assert all((shared / name).is_file() for name in existing)


# -- the module itself --------------------------------------------------------

def test_the_module_is_stdlib_only_and_parses_as_python_39():
    source = RUN_TMP.read_text()
    tree = ast.parse(source, feature_version=(3, 9))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or "").split(".")[0])
    assert names - set(sys.stdlib_module_names) - {"__future__"} == set()


def test_the_default_socket_path_fits_under_the_folder(shared):
    folder = _load().make()
    try:
        path = os.path.join(os.path.realpath(folder.path), "dark-army-tests-9999999",
                            ".dark-army", "pty.sock")
        assert len(path.encode()) < 104, path
    finally:
        folder.remove()
