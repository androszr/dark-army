"""An agent on Dark Army's terminal starts through the person's own shell,
so what their profile exports — a Keychain key among them — reaches it.

18 Oct 2026: ``MESHY_API_KEY``, exported in ``~/.zshrc`` from the Keychain,
was missing in every card's session, because the broker and its terminals
start under launchd and no profile ever ran."""
import asyncio
import os
import signal
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dark_army_daemon import subprocess_env  # noqa: E402
from dark_army_daemon.ptyhost import PtyHost  # noqa: E402


@pytest.fixture
def shell_on(monkeypatch):
    monkeypatch.setattr(subprocess_env, "USER_SHELL_ENV", True)


def test_the_argv_runs_through_the_shell_which_execs_it(shell_on):
    assert subprocess_env.shell_argv(["claude", "--x"], shell="/bin/zsh") == [
        "/bin/zsh", "-l", "-i", "-c", 'exec "$@"', "zsh", "claude", "--x"]


def test_unchanged_when_off_empty_or_no_known_shell(monkeypatch, shell_on):
    assert subprocess_env.shell_argv([], shell="/bin/zsh") == []
    assert subprocess_env.shell_argv(["a"], shell="") == ["a"]
    monkeypatch.setattr(subprocess_env, "USER_SHELL_ENV", False)
    assert subprocess_env.shell_argv(["a"], shell="/bin/zsh") == ["a"]


def test_the_suite_never_runs_the_machine_profile():
    """conftest turns the wrap off for every test."""
    assert subprocess_env.shell_argv(["a"]) == ["a"]


@pytest.mark.parametrize("shell,want", [
    ("/bin/zsh", "/bin/zsh"),
    ("/bin/bash", "/bin/bash"),
    ("/opt/homebrew/bin/fish", ""),
    ("zsh", ""),
    ("", ""),
])
def test_only_a_known_absolute_shell_is_used(monkeypatch, shell, want):
    class Entry:
        pw_shell = shell
    monkeypatch.setattr(subprocess_env.pwd, "getpwuid", lambda uid: Entry())
    assert subprocess_env.user_shell() == want


def test_an_unreadable_account_entry_means_no_shell(monkeypatch):
    def boom(uid):
        raise KeyError(uid)
    monkeypatch.setattr(subprocess_env.pwd, "getpwuid", boom)
    assert subprocess_env.user_shell() == ""


def test_claude_is_found_where_only_the_login_shell_finds_it(
        monkeypatch, tmp_path, shell_on):
    """A version manager's install: the answer is untrusted text, read as soon
    as its line is in (a helper the profile left running holds the pipe open),
    every wait is bounded, the profile is not run for ever, and the folder
    joins PATH (`node` is there)."""
    from dark_army_daemon import agents_poll
    bin_dir = tmp_path / "nvm" / "bin"
    bin_dir.mkdir(parents=True)
    claude = bin_dir / "claude"
    claude.write_text("#!/bin/sh\n")
    claude.chmod(0o755)
    answer, held, killed, asks = [], [], [], []

    class Shell:
        """A login shell whose output pipe never closes."""
        pid = 4242

        def __init__(self, argv, **kwargs):
            assert argv[1:4] == ["-l", "-i", "-c"]
            assert kwargs["start_new_session"] is True
            assert kwargs["cwd"] == os.path.expanduser("~")
            asks.append(argv)
            read, write = os.pipe()
            held.append(write)
            os.write(write, f"noise\n{answer[-1]}\n".encode())
            self.stdout = os.fdopen(read, "rb")

        def wait(self, timeout=None):
            assert timeout is not None
            if answer[-1] == "":
                raise subprocess.TimeoutExpired("shell", timeout)

    monkeypatch.setattr(subprocess_env.subprocess, "Popen", Shell)
    monkeypatch.setattr(subprocess_env.os, "killpg",
                        lambda pid, sig: killed.append(pid))
    monkeypatch.setattr(subprocess_env, "user_shell", lambda: "/bin/zsh")
    monkeypatch.setattr(subprocess_env, "SHELL_WHICH_SECONDS", 0.05)

    def said(text):
        answer.append(f"dark-army-which:{text}" if text is not None else "")
        return subprocess_env.login_shell_which("claude")

    assert said("claude: aliased to x") == said("claude") == ""
    assert said(tmp_path / "gone") == said(bin_dir) == ""
    real = os.path.realpath(claude)
    assert said(claude) == real and killed == []
    bin_dir.chmod(0o777)  # anybody could swap the program
    assert said(claude) == ""
    bin_dir.chmod(0o755)
    # ...or swap what a link leads to, or the folder above it.
    loose = tmp_path / "loose"
    inner = loose / "inner"
    inner.mkdir(parents=True)
    (inner / "claude").write_text("#!/bin/sh\n")
    (inner / "claude").chmod(0o755)
    link = bin_dir / "linked"
    link.symlink_to(inner / "claude")
    inner.chmod(0o777)
    assert said(link) == ""
    inner.chmod(0o755)
    loose.chmod(0o777)
    assert said(link) == said(inner / "claude") == ""
    loose.chmod(0o1777)  # sticky: nobody else can rename what is in it
    assert said(inner / "claude") == os.path.realpath(inner / "claude")
    loose.chmod(0o755)
    assert said(None) == "" and killed == [4242]  # silent: ended, not waited on

    asks.clear()
    clock = [0.0]
    monkeypatch.setattr(subprocess_env.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(subprocess_env, "SHELL_WHICH_SECONDS", 1.0)
    remembered = subprocess_env.ShellAsk("claude")
    answer.append("dark-army-which:")

    def later():
        clock[0] += subprocess_env.SHELL_ASK_AGAIN_SECONDS
        return remembered.ask()

    later(), later(), later(), later(), later()
    assert len(asks) == subprocess_env.SHELL_MISSES
    remembered.look_again()
    later(), later()
    assert len(asks) == subprocess_env.SHELL_MISSES + 1
    monkeypatch.undo()

    monkeypatch.setattr(subprocess_env, "login_shell_which", lambda name: real)
    monkeypatch.setenv("PATH", "/nowhere")
    monkeypatch.setattr(agents_poll, "CLAUDE_CANDIDATES", ())
    monkeypatch.setattr(agents_poll, "claude_shell",
                        subprocess_env.ShellAsk("claude"))
    assert agents_poll.find_claude_binary() is None  # never asks by itself
    assert agents_poll.ask_login_shell_for_claude() == real
    assert os.environ["PATH"] == f"/nowhere:{os.path.dirname(real)}"
    for write in held:
        os.close(write)


@pytest.mark.slow
@pytest.mark.skipif(not os.access("/bin/zsh", os.X_OK), reason="no zsh")
def test_the_profile_export_reaches_the_agent_and_the_pid_is_kept(
        tmp_path, shell_on, monkeypatch):
    """A real zsh, a throwaway profile: the export the profile computes is
    in the program's environment, and the pid is the program's own."""
    (tmp_path / ".zshrc").write_text(
        'export DARK_ARMY_TEST_KEY="$(echo from-profile)"\n')
    argv = subprocess_env.shell_argv(
        ["/bin/sh", "-c", 'echo "$$ $DARK_ARMY_TEST_KEY"'], shell="/bin/zsh")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path),
           "ZDOTDIR": str(tmp_path)}
    proc = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            text=True)
    out, _ = proc.communicate(timeout=60)
    pid, value = out.strip().splitlines()[-1].split(" ", 1)
    assert int(pid) == proc.pid
    assert value == "from-profile"

    # The lookup, against the two profiles that leave something holding the
    # output open: an ordinary `&`, and a helper in a session of its own.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    claude = bin_dir / "claude"
    claude.write_text("#!/bin/sh\n")
    claude.chmod(0o755)
    pids = tmp_path / "pids"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ZDOTDIR", str(tmp_path))
    monkeypatch.setattr(subprocess_env, "user_shell", lambda: "/bin/zsh")
    own_session = (f"{sys.executable} -c 'import subprocess; print(subprocess"
                   ".Popen([\"sleep\", \"30\"], start_new_session=True).pid)'")
    try:
        for_both = f'export PATH="{bin_dir}:$PATH"\n'
        (tmp_path / ".zshrc").write_text(
            f'{for_both}sleep 30 &\necho $! >> "{pids}"\n')
        ordinary = subprocess_env.login_shell_which("claude")
        (tmp_path / ".zshrc").write_text(f'{for_both}{own_session} >> "{pids}"\n')
        detached = subprocess_env.login_shell_which("claude")
    finally:
        started = pids.read_text().split() if pids.exists() else []
        for helper in started:  # this test's own two sleeps
            try:
                os.kill(int(helper), signal.SIGKILL)
            except ProcessLookupError:
                pass
    assert ordinary == detached == os.path.realpath(claude)
    assert len(started) == 2


def test_the_broker_is_sent_the_shell_wrapped_argv(monkeypatch, shell_on):
    monkeypatch.setattr(subprocess_env, "user_shell", lambda: "/bin/zsh")
    host = PtyHost(persist=True, sock_path="/tmp/unused-dark-army-test.sock")
    host._broker_login_path = True
    sent = {}

    async def attach():
        return True

    async def rpc(op, **kw):
        sent.update(kw, op=op)
        return {"ok": False, "detail": "stub"}

    host.attach = attach
    host._rpc = rpc
    asyncio.run(host._broker_start("/tmp", ["claude", "go"], "agent"))
    assert sent["op"] == "start"
    assert sent["argv"] == ["/bin/zsh", "-l", "-i", "-c", 'exec "$@"', "zsh",
                            "claude", "go"]
