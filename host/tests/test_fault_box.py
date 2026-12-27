"""The sealed boxes of `tools/fault_box.py`.

Every weakened profile below opens one rule onto a stand-in this run made
itself, so a proof that stopped noticing fails here without anything real
being reachable.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

import fault_box  # noqa: E402

pytestmark = pytest.mark.skipif(
    fault_box.INSIDE_ENV in os.environ,
    reason="already in a box: sandbox-exec cannot nest, so there is no seal "
           "to prove from in here")


def _weaken(monkeypatch, *needles: str) -> None:
    real = fault_box.profile_text

    def weakened(*args, **kwargs):
        lines = real(*args, **kwargs).splitlines()
        kept = [ln for ln in lines if not any(n in ln for n in needles)]
        assert len(kept) < len(lines), needles
        return "\n".join(kept) + "\n"

    monkeypatch.setattr(fault_box, "profile_text", weakened)


def _git(cwd: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t",
         "-c", "commit.gpgsign=false", *args],
        env=env, check=True, capture_output=True, text=True).stdout


def _put(root: Path, name: str, text: str = "x\n") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """A card folder: `.git` is a file pointing at the real repository."""
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q")
    _put(main, "code.py", "VALUE = 1\n")
    _put(main, ".gitignore", "secret.env\nplans/\n")
    _git(main, "add", "-A")
    _git(main, "commit", "-q", "-m", "first")
    card = tmp_path / "card"
    _git(main, "worktree", "add", "-q", str(card))
    _put(card, "code.py", "VALUE = 2\n")
    _put(card, "new.py")
    for name in ("secret.env", "plans/p.md", ".dark-army/key", "scout/s.md",
                 "manual-check/c.md", ".worktrees/w/a"):
        _put(card, name)
    return card


@pytest.fixture
def box(source):
    with fault_box.make(source=source, python=sys.executable) as made:
        yield made


def _python(box, code: str, *args: str, **kwargs):
    return box.run([box.python, "-I", "-c", code, *args], timeout=60, **kwargs)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


# -- the proof ------------------------------------------------------------------

def test_every_forbidden_thing_is_refused_and_own_things_work(capsys):
    assert fault_box.main(["prove"]) == 0
    lines = capsys.readouterr().out.splitlines()
    for words in ("a write outside", "a signal", "port 19874",
                  "the state folder's socket", "a private read",
                  "a forbidden program"):
        assert [ln for ln in lines if ln.startswith("refused") and words in ln]
    assert "allowed  an own loopback server" in lines


@pytest.mark.parametrize("needles, words", [
    (("(deny file-write*)",), "a write outside the box"),
    (("(deny signal)", "(allow signal"), "a signal to a program outside"),
    (('(deny network-outbound (remote ip "localhost:',), "port 19874"),
    (("(deny network*)", "(deny network-outbound"), "the state folder's socket"),
    (("(deny file-read*",), "a private read"),
    (("(deny process-exec",), "a forbidden program"),
])
def test_a_gap_in_the_seal_is_noticed(monkeypatch, needles, words):
    _weaken(monkeypatch, *needles)
    proof = fault_box.prove(out=None)
    assert not proof.ok
    assert [ln for ln in proof.lines if ln.startswith("allowed") and words in ln]


# -- the two openings the person approved -----------------------------------------

def test_the_two_openings_are_exactly_these(tmp_path):
    tag = "0123456789abcdef"
    lines = fault_box.profile_text(str(tmp_path), tag=tag).splitlines()
    allows = [ln for ln in lines if ln.startswith("(allow file-")]
    settings = os.path.join(fault_box.real_home(), ".dark-army", "preferences.json")
    scratch = "^/private/tmp/claude-%d/close-out-test-" % os.getuid()
    assert allows[-2] == '(allow file-read-metadata (literal "%s"))' % settings
    assert allows[-1] == '(allow file-write* (regex #"%s%s(/|$)"))' % (
        scratch, tag + "[0-9a-f]" * 16)
    # The rest is the box itself and its own terminal, as before.
    assert len(allows) == 4
    # With no tag, nothing in the temporary folder opens.
    bare = fault_box.profile_text(str(tmp_path))
    assert "close-out-test" not in bare


def test_a_test_folder_that_is_already_there_is_refused_by_name(tmp_path):
    old = ["close-out-test-" + "0a" * 16, "close-out-test-" + "0B" * 16]
    for name in old + ["close-out-test-short", "session"]:
        (tmp_path / name).mkdir()
    rules = fault_box.scratch_opening(str(tmp_path), "a" * 16)
    assert rules[-1] == "(deny file-write* %s)" % " ".join(
        '(subpath "%s")' % (tmp_path / n) for n in sorted(old))


def test_a_temporary_folder_that_cannot_be_listed_opens_nothing(tmp_path):
    (tmp_path / "file").write_text("x")
    assert fault_box.scratch_opening(str(tmp_path / "file"), "a" * 16) == []


def _wider_settings(home):
    return "(allow file-read* file-write* (subpath %s))" % fault_box._quoted(
        os.path.join(home, ".dark-army"))


@pytest.mark.parametrize("name, wider, words", [
    ("settings_opening", _wider_settings,
     ("reading the settings", "changing or linking the settings",
      "anything else in the state folder")),
    ("scratch_opening",
     lambda root, tag: ["(allow file-write* (subpath %s))" % fault_box._quoted(root)],
     ("another name in Claude", "changing another folder",
      "changing a test folder that was there")),
])
def test_an_opening_made_wider_is_noticed(monkeypatch, name, wider, words):
    real = getattr(fault_box, name)

    def only_the_stand_in(folder, *tag):
        # The real home and temporary folder keep their own narrow rule.
        if folder in (fault_box.real_home(), fault_box.claude_scratch()):
            return real(folder, *tag)
        return wider(folder, *tag)

    monkeypatch.setattr(fault_box, name, only_the_stand_in)
    proof = fault_box.prove(out=None)
    assert not proof.ok
    for each in words:
        assert [ln for ln in proof.lines if ln.startswith("allowed") and each in ln]


def test_forgetting_the_folders_already_there_is_noticed(monkeypatch):
    _weaken(monkeypatch, "(deny file-write* (subpath ")
    proof = fault_box.prove(out=None)
    assert [ln for ln in proof.lines
            if ln.startswith("allowed") and "there before" in ln]


def test_a_folder_another_program_makes_during_a_run_is_refused(
        box, tmp_path_factory):
    stand = Path(os.path.realpath(str(tmp_path_factory.mktemp("claude"))))
    foreign = stand / ("close-out-test-" + "c" * 32)
    seal = box.profile(scratch_roots=[str(stand)])
    ready = box.tmp / "ready"
    code = """
import os, sys, time
ready, stand, foreign = sys.argv[1:]
open(ready, "w").close()
for _ in range(600):
    if os.path.exists(os.path.join(foreign, "keep")):
        break
    time.sleep(0.05)
mine = os.path.join(stand, "close-out-test-"
                    + os.environ["DARK_ARMY_FAULT_BOX_TAG"] + "0" * 16)
os.mkdir(mine)
os.rmdir(mine)
print("made its own")
for act in (lambda: open(os.path.join(foreign, "new"), "w"),
            lambda: os.remove(os.path.join(foreign, "keep")),
            lambda: os.rename(foreign, foreign + "x")):
    try:
        act()
        print("got through")
    except PermissionError:
        print("refused")
"""

    def another_program():
        for _ in range(600):
            if ready.exists():
                break
            time.sleep(0.05)
        foreign.mkdir()
        (foreign / "keep").write_text("theirs")

    other = threading.Thread(target=another_program)
    other.start()
    done = box.run([box.python, "-I", "-c", code, str(ready), str(stand),
                    str(foreign)], timeout=90, profile=seal)
    other.join()
    assert done.output.decode().split("\n")[:4] == [
        "made its own", "refused", "refused", "refused"], done.output
    assert (foreign / "keep").read_text() == "theirs"


def test_a_tag_is_the_boxes_own_and_env_cannot_change_it(source):
    with fault_box.make(source=source, python=sys.executable) as one:
        with fault_box.make(source=source, python=sys.executable) as two:
            assert one.tag != two.tag
        given = one.env({fault_box.TAG_ENV: "0" * 16})
        assert given[fault_box.TAG_ENV] == one.tag
        done = _python(one, "import os;print(os.environ['%s'])" % fault_box.TAG_ENV,
                       env={fault_box.TAG_ENV: "0" * 16})
    assert done.output.decode().strip() == one.tag


def test_a_failing_proof_stops_the_run(monkeypatch):
    _weaken(monkeypatch, "(deny signal)", "(allow signal")
    with pytest.raises(fault_box.SealError, match="does not hold"):
        fault_box.require_proof(out=None)
    assert fault_box.main(["prove"]) == 1


def test_a_seal_that_cannot_be_applied_stops_everything(monkeypatch, source):
    monkeypatch.setattr(fault_box, "profile_text",
                        lambda *a, **k: "(version 1)(no-such-thing)")
    with pytest.raises(fault_box.SealError):
        fault_box.make(source=source, python=sys.executable)
    assert fault_box.main(["prove"]) == 1


@pytest.mark.parametrize("argv", [
    [], ["prove", "--no-seal"], ["prove", "--skip"], ["run", "true"]])
def test_no_option_goes_on_without_the_seal(argv):
    assert fault_box.main(argv) == 2


# -- the copy -------------------------------------------------------------------

def test_the_copy_holds_the_work_and_none_of_the_private_folders(box, source):
    assert (box.tree / "code.py").read_text() == "VALUE = 2\n"
    assert (box.tree / "new.py").is_file()
    for name in ("secret.env", "plans", ".dark-army", "scout", "manual-check",
                 ".worktrees"):
        assert not (box.tree / name).exists(), name


def test_the_copy_has_a_repository_of_its_own(box, source):
    assert (box.tree / ".git").is_dir()
    assert _git(box.tree, "rev-list", "--count", "HEAD").strip() == "1"
    assert _git(box.tree, "worktree", "list").count("\n") == 1
    assert _git(box.tree, "remote") == ""
    assert _git(box.tree, "status", "--porcelain") == ""


def test_a_box_can_be_made_from_a_commit(source):
    with fault_box.make("HEAD", source=source, python=sys.executable) as made:
        assert (made.tree / "code.py").read_text() == "VALUE = 1\n"
        assert not (made.tree / "new.py").exists()


# -- runs -------------------------------------------------------------------------

def test_a_run_lives_in_the_box(box, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION", "leak")
    monkeypatch.setenv("GIT_DIR", "leak")
    done = _python(box, "import os,json;print(json.dumps(dict(os.environ)))")
    import json
    env = json.loads(done.output)
    assert env["TMPDIR"] == env["DARK_ARMY_RUN_TMPDIR"] == str(box.tmp)
    assert env["HOME"] == str(box.home)
    assert env[fault_box.INSIDE_ENV] == "1"
    assert "CLAUDE_CODE_SESSION" not in env and "GIT_DIR" not in env
    # A socket path has about 104 bytes to live in.
    assert len(str(box.tmp)) < 60


def test_a_run_cannot_write_outside_the_box(box, source):
    code = "import sys;open(sys.argv[1],'w').write('broken')"
    done = _python(box, code, str(source / "code.py"))
    assert done.returncode != 0 and b"PermissionError" in done.output
    assert (source / "code.py").read_text() == "VALUE = 2\n"
    assert _python(box, code, str(box.tree / "code.py")).returncode == 0


def test_a_run_cannot_reach_a_service_that_was_already_listening(source):
    with socket.socket() as service:
        for port in range(41000, 41200):
            try:
                service.bind(("127.0.0.1", port))
                break
            except OSError:
                continue
        service.listen()
        with fault_box.make(source=source, python=sys.executable) as made:
            done = _python(made, "import socket;socket.create_connection("
                                 "('127.0.0.1',%d),3)" % port)
    assert done.returncode != 0 and b"PermissionError" in done.output


def test_a_run_past_its_time_is_ended(box):
    started = time.monotonic()
    done = box.run(["/bin/sleep", "60"], timeout=1)
    assert done.timed_out and done.returncode != 0
    assert time.monotonic() - started < 40


@pytest.mark.parametrize("new_session", [False, True])
def test_ending_a_run_ends_what_it_left_behind_and_nothing_else(box, new_session):
    code = ("import subprocess,sys;"
            "p=subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(60)'],"
            "start_new_session=%s,stdout=subprocess.DEVNULL,"
            "stderr=subprocess.DEVNULL);print(p.pid)" % new_session)
    bystander = subprocess.Popen(["/bin/sleep", "60"])
    try:
        done = _python(box, code)
        assert done.returncode == 0, done.output
        left = int(done.output)
        for _ in range(100):
            if not _alive(left):
                break
            time.sleep(0.05)
        assert not _alive(left)
        assert bystander.poll() is None
    finally:
        bystander.kill()
        bystander.wait()


# -- files, from outside ------------------------------------------------------

def test_outside_reads_and_writes_never_follow_a_link_out(box, source):
    real = source / "code.py"
    os.symlink(str(real), str(box.tree / "out.py"))
    os.symlink(str(source), str(box.tree / "folder"))
    for name in ("out.py", "folder/code.py", "../../escape", str(real)):
        with pytest.raises(fault_box.SealError):
            box.write(name, b"broken")
        with pytest.raises(fault_box.SealError):
            box.read(name)
    box.write("code.py", b"VALUE = 3\n")
    assert box.read("code.py") == b"VALUE = 3\n"
    assert real.read_text() == "VALUE = 2\n"


def test_closing_removes_the_box(source):
    made = fault_box.make(source=source, python=sys.executable)
    _python(made, "import os;os.mkdir('locked',0o500)")
    made.close()
    assert not made.root.exists()
    assert (source / "code.py").is_file()


# -- terminals, services, ports and what a run leaves behind ---------------------

@pytest.mark.parametrize("needles, words", [
    (("(deny file-read-data",), "reading or changing a terminal"),
    (("(deny mach-lookup",), "the phone simulators' service"),
    (("(deny mach-lookup",), "keychain, launch and notification"),
])
def test_a_missing_terminal_or_service_refusal_is_noticed(monkeypatch, needles, words):
    _weaken(monkeypatch, *needles)
    proof = fault_box.prove(out=None)
    assert not proof.ok
    assert [ln for ln in proof.lines if ln.startswith("allowed") and words in ln]


def _lsof(monkeypatch, returncode=0, stdout="", stderr="", error=None):
    def run(*_args, **_kwargs):
        if error:
            raise error
        return subprocess.CompletedProcess([], returncode, stdout, stderr)

    monkeypatch.setattr(fault_box.subprocess, "run", run)


@pytest.mark.parametrize("said", [
    {"error": OSError("no lsof")},
    {"error": subprocess.TimeoutExpired("lsof", 20)},
    {"returncode": 1, "stderr": "lsof: WARNING: a disk\nlsof: cannot read the kernel"},
    {"returncode": 2},
])
def test_ports_that_cannot_be_listed_stop_the_run(monkeypatch, said):
    _lsof(monkeypatch, **said)
    with pytest.raises(fault_box.SealError, match="cannot be listed"):
        fault_box.listening_ports()


def test_nothing_listening_is_an_empty_list(monkeypatch):
    _lsof(monkeypatch, returncode=1)
    assert fault_box.listening_ports() == []
    _lsof(monkeypatch, returncode=1, stderr=(  # a warning alone is no error
        "lsof: WARNING: can't stat() smbfs file system /Volumes/x\n"
        "      Output information may be incomplete.\n"))
    assert fault_box.listening_ports() == []
    _lsof(monkeypatch, stdout="p1\nn127.0.0.1:8080\nn*:60000\n")
    assert fault_box.listening_ports() == [8080]


def test_closing_removes_only_this_boxes_own_test_folders(
        source, tmp_path, monkeypatch):
    scratch, far = tmp_path / "scratch", tmp_path / "far"
    scratch.mkdir()
    far.mkdir()
    (far / "keep").write_text("x")
    monkeypatch.setattr(fault_box, "claude_scratch", lambda: str(scratch))
    box = fault_box.make(source=source, python=sys.executable)
    mine = scratch / ("close-out-test-" + box.tag + "ab" * 8)
    (mine / "deeper").mkdir(parents=True)
    (mine / "out").symlink_to(far)
    linked = scratch / ("close-out-test-" + box.tag + "cd" * 8)
    linked.symlink_to(far)
    other = scratch / ("close-out-test-" + "0" * 32)
    other.mkdir()
    box.close()
    assert sorted(p.name for p in scratch.iterdir()) == sorted([linked.name, other.name])
    assert (far / "keep").read_text() == "x"


def test_a_stray_that_changed_its_home_is_found_by_the_tag(box):
    # Orphaned, in a session of its own and with another HOME: only the
    # tag still says whose it is.
    code = ("import os,subprocess,sys,time;"
            "e=dict(os.environ,HOME='/nowhere');"
            "p=subprocess.Popen([sys.executable,'-I','-c',"
            "'import time;time.sleep(60)'],env=e,start_new_session=True,"
            "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);"
            "print(p.pid)")
    done = _python(box, "import subprocess,sys,time\n"
                   "subprocess.run([sys.executable,'-I','-c',sys.argv[1]])", code)
    assert done.returncode == 0, done.output
    left = int(done.output)
    for _ in range(100):
        if not _alive(left):
            break
        time.sleep(0.05)
    assert not _alive(left)


def test_installed_node_modules_are_read_in_a_box_and_never_written(source):
    installed = source / "relay-ws" / "node_modules" / "ws"
    _put(source, "relay-ws/package.json", "{}\n")
    _put(source, "relay-ws/node_modules/ws/index.js", "kept\n")
    code = ("import sys\n"
            "path = 'relay-ws/node_modules/ws/index.js'\n"
            "print(open(path).read().strip())\n"
            "for target in (path, 'relay-ws/node_modules/new'):\n"
            "    try:\n"
            "        open(target, 'w').write('x')\n"
            "    except PermissionError:\n"
            "        print('refused')\n")
    with fault_box.make(source=source, python=sys.executable) as made:
        done = _python(made, code)
    assert done.returncode == 0, done.output
    assert done.output.decode().split() == ["kept", "refused", "refused"]
    assert (installed / "index.js").read_text() == "kept\n"
    assert [p.name for p in installed.parent.iterdir()] == ["ws"]
