"""Strip what a child Dark Army starts must never inherit: py2app's leaked Python
vars, and the identity of whatever assistant session Dark Army itself was started
from.

py2app's launcher stub setenv()s ``PYTHONHOME`` (and friends) into the running
.app, pointing at ``Contents/Resources``. Every child inherits them, so
``host/.venv/bin/python`` and ``pytest`` boot against the bundle's frozen
stdlib instead of the venv — the bundle has no pytest, and the venv's
site-packages never load. Rebuild already stripped these before ``build.sh``;
agent sessions, the Grok leader client, Prepare helpers and ``code`` CLI
spawns did not, which is how a Grok session Dark Army started could not run the
host tests.

**And a session's identity.** The menu-bar app is routinely relaunched by a
dev rebuild from *inside* an assistant's terminal, and the pty broker it
starts keeps that environment for days. An assistant started on Dark Army's own pty
then inherits ``GROK_SESSION_ID`` / ``CLAUDE_CODE_SESSION_ID`` / a stale
``BOB_COMPANION_ORIGIN`` from a session that is not it: the hook stamps it as
the wrong provider (so liveness evicts a live claude as "PID gone"), its
channel announces somebody else's session id (refused as "already held") and
its row says it was opened to plan a card it never saw. ``SESSION_ENV_VARS``
is that list; a deliberate stamp is put back by the caller *after* the strip
(`PtyHost.start`'s merge order).
"""
from __future__ import annotations

import os
import pwd
import selectors
import signal
import stat
import subprocess
import threading
import time
from typing import Mapping, Optional


#: Names py2app writes into the frozen app's environment. A child that should
#: run against a real interpreter (venv pytest, grok, claude, ``code``) must
#: not see them. PATH and HOME stay (PATH gains the login entries).
PY2APP_ENV_VARS = (
    "PYTHONHOME",
    "PYTHONPATH",
    "PYTHONEXECUTABLE",
    "PYTHONDONTWRITEBYTECODE",
    "PYTHONOPTIMIZE",
    "PYTHONUNBUFFERED",
    "RESOURCEPATH",
    "EXECUTABLEPATH",
    "ARGVZERO",
    "_PY2APP_LAUNCHED_",
)

#: The shell form of the same list: the start of a command line that runs its
#: program without the frozen-app names. `hooks.HOOK_COMMAND` spells the same
#: line (`host/tests/test_launch_env_scrub.py` holds the two together).
PY2APP_UNSET_PREFIX = "/usr/bin/env " + " ".join(
    f"-u {name}" for name in PY2APP_ENV_VARS)

#: Names that say *which session and which terminal program this process is*.
#: A child Dark Army starts is a new session on Dark Army's own terminal, so every one of
#: these is somebody else's if inherited. ``BOB_COMPANION_ORIGIN`` is here
#: too: the stamp a spawn carries is set by its caller after the strip, and
#: an inherited one names the press that started *the app*, not this child.
#: Settings a person sets stay — ``CLAUDE_CODE_DISABLE_TERMINAL_TITLE``,
#: ``CLAUDE_CONFIG_DIR``, ``ANTHROPIC_*`` — which is why this is a list and
#: a few prefixes, never ``CLAUDE_*`` whole.
SESSION_ENV_VARS = (
    "GROK_SESSION_ID",
    "GROK_AGENT",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDECODE",
    "CLAUDE_PID",
    "CLAUDE_EFFORT",
    "CLAUDE_CODE_SSE_PORT",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_EXECPATH",
    "CLAUDE_CODE_CHILD_SESSION",
    "CODEX_THREAD_ID",
    "CODEX_SESSION_ID",
    "BOB_COMPANION_ORIGIN",
    "TERM_PROGRAM",
    "TERM_PROGRAM_VERSION",
)

#: Families of per-session names Claude Code mints and renames between
#: versions (the messaging socket and token, the bridge session id, the
#: attended flag). A prefix, because the exact spelling moves.
SESSION_ENV_PREFIXES = (
    "CLAUDE_CODE_SESSION_",
    "CLAUDE_CODE_MESSAGING_",
    "CLAUDE_CODE_BRIDGE_",
)

#: Every exact name ``clean_env`` removes; the prefixes are on top.
STRIPPED_ENV_VARS = PY2APP_ENV_VARS + SESSION_ENV_VARS


def is_stripped(name: str) -> bool:
    """Whether ``clean_env`` drops ``name``: an exact member of
    ``STRIPPED_ENV_VARS`` or under one of ``SESSION_ENV_PREFIXES``."""
    return name in STRIPPED_ENV_VARS or name.startswith(SESSION_ENV_PREFIXES)


#: Where macOS keeps a login shell's PATH: `/usr/libexec/path_helper` reads
#: this file, then every file in the folder in name order, one entry a line.
PATHS_FILE = "/etc/paths"
PATHS_DIR = "/etc/paths.d"


def login_path_entries(paths_file: Optional[str] = None,
                       paths_dir: Optional[str] = None) -> list[str]:
    """The entries a login shell's `path_helper` would put on PATH, in its
    order. A file that cannot be read contributes nothing; never raises.
    The module's `PATHS_FILE` / `PATHS_DIR` are read at call time."""
    paths_file = PATHS_FILE if paths_file is None else paths_file
    paths_dir = PATHS_DIR if paths_dir is None else paths_dir
    files = [paths_file]
    try:
        files += [os.path.join(paths_dir, name)
                  for name in sorted(os.listdir(paths_dir))]
    except OSError:
        pass
    out: list[str] = []
    for name in files:
        try:
            with open(name, encoding="utf-8") as handle:
                lines = handle.read().splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for line in lines:
            entry = line.strip()
            if entry and not entry.startswith("#") and entry not in out:
                out.append(entry)
    return out


def with_login_path(path: str, entries) -> str:
    """``path`` with every login entry it lacks appended, in order. What is
    already there keeps its place, so nothing a person put first is shadowed."""
    have = [p for p in str(path or "").split(os.pathsep) if p]
    for entry in entries:
        if entry not in have:
            have.append(entry)
    return os.pathsep.join(have)


def adopt_login_path(environ=None) -> str:
    """Give *this process* a login shell's PATH, once, at its own start.

    `clean_env` fixes the PATH of each child built through it, but only
    where the running code has it: the pty broker outlives app restarts on
    purpose, so a broker started before that fix went on handing every new
    terminal the bare launchd PATH (`node` missing on a Mac that has it,
    22 Sep 2026), and the app's own lookups (`env node` for the Codex board
    helper) never went through `clean_env` at all. Called first thing in
    the app's and the broker's `main`, every later child inherits the full
    PATH whatever builds its environment. Appends only; idempotent."""
    env = os.environ if environ is None else environ
    env["PATH"] = with_login_path(env.get("PATH", ""), login_path_entries())
    return env["PATH"]


#: Whether an agent on Dark Army's terminal starts through the person's own
#: shell (`shell_argv`). The suite turns it off (`conftest.py`), so no test
#: ever runs the machine's `~/.zshrc`.
USER_SHELL_ENV = True

#: The shells `shell_argv` knows the `-lic 'exec "$@"'` form of. Anything
#: else (fish, nu) keeps the bare argv rather than a guessed syntax.
USER_SHELLS = ("zsh", "bash")


def user_shell() -> str:
    """The person's login shell from the account database, or "" when it
    is not one of `USER_SHELLS` or cannot be read. Never `$SHELL`: Dark Army
    is started by launchd, whose environment may not carry it."""
    try:
        shell = pwd.getpwuid(os.getuid()).pw_shell or ""
    except (KeyError, OSError):
        return ""
    if os.path.basename(shell) not in USER_SHELLS or not os.path.isabs(shell):
        return ""
    return shell if os.access(shell, os.X_OK) else ""


#: The longest a login shell may take to say where a program is, and how long
#: it gets to leave once it has said it.
SHELL_WHICH_SECONDS = 10.0
SHELL_EXIT_SECONDS = 2.0

_WHICH_MARK = "dark-army-which:"
_WHICH_READ_BYTES = 1 << 20


def _marked(data: bytes) -> Optional[str]:
    """What the marker line says, once the whole line is in; else None."""
    for line in data.split(b"\n")[:-1]:
        if line.startswith(_WHICH_MARK.encode()):
            return line[len(_WHICH_MARK):].decode("utf-8", "replace").strip()
    return None


def _read_until_marked(pipe) -> str:
    """The marker line's answer, "" at the deadline or at end of output.

    Never waits for the pipe to close: a profile that leaves a helper running
    (`something &`, or one in a session of its own) holds it open for good."""
    deadline = time.monotonic() + SHELL_WHICH_SECONDS
    seen = b""
    with selectors.DefaultSelector() as selector:
        selector.register(pipe, selectors.EVENT_READ)
        while True:
            left = deadline - time.monotonic()
            if left <= 0 or not selector.select(left):
                return ""
            chunk = os.read(pipe.fileno(), 4096)
            if not chunk:
                return ""
            seen = (seen + chunk)[-_WHICH_READ_BYTES:]
            found = _marked(seen)
            if found is not None:
                return found


def _end_shell(proc, answered: bool) -> None:
    """Reap the shell, every wait bounded. One that will not leave, or never
    answered, is ended with what it started: its own session, so nobody
    else's is in the group. A helper the profile left behind a shell that
    did leave is the person's and is left running."""
    try:
        proc.wait(timeout=SHELL_EXIT_SECONDS if answered else 0)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        proc.wait(timeout=SHELL_EXIT_SECONDS)
    except subprocess.TimeoutExpired:
        pass


def _anyone_may_write(path: str) -> bool:
    try:
        return bool(os.stat(path).st_mode & stat.S_IWOTH)
    except OSError:
        return True


def _swappable(folder: str) -> bool:
    """Whether anyone could put something else where `folder`'s entry is:
    the folder itself writable by everyone, or any folder above it without
    the sticky bit (with it, others cannot rename what is not theirs)."""
    if _anyone_may_write(folder):
        return True
    above = os.path.dirname(folder)
    while above != folder:
        folder, above = above, os.path.dirname(above)
        try:
            mode = os.stat(folder).st_mode
        except OSError:
            return True
        if mode & stat.S_IWOTH and not mode & stat.S_ISVTX:
            return True
    return False


def login_shell_which(name: str) -> str:
    """Where the person's login, interactive shell finds `name`, or "".

    For a program installed by a tool that only a shell profile puts on PATH
    (nvm, volta, asdf, mise, fnm, pnpm). The program is looked up, never run.
    **Blocking** (the person's profile runs, at most `SHELL_WHICH_SECONDS`
    and the exit waits): worker threads only. The answer is untrusted text, so
    only an absolute path to an existing executable file comes back, and
    nobody else may be able to swap it: not the file, not its folder or a
    folder above, on the path it was found by or where a link leads. Off with
    `USER_SHELL_ENV`, and for a shell `user_shell` does not know."""
    shell = user_shell() if USER_SHELL_ENV else ""
    if not shell:
        return ""
    # A PATH search alone: an alias or a shell function is not a program.
    ask = "whence -p" if os.path.basename(shell) == "zsh" else "type -P"
    script = f'printf "\\n{_WHICH_MARK}%s\\n" "$({ask} {name})"'
    try:
        proc = subprocess.Popen(
            [shell, "-l", "-i", "-c", script], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=clean_env(), cwd=os.path.expanduser("~"),
            start_new_session=True)
    except OSError:
        return ""
    found = ""
    try:
        found = _read_until_marked(proc.stdout)
    finally:
        proc.stdout.close()
        _end_shell(proc, bool(found))
    if not (os.path.isabs(found) and os.path.isfile(found)
            and os.access(found, os.X_OK)):
        return ""
    # The folder resolved, the name kept: fnm answers through a per-shell
    # link that goes with that shell.
    folder = os.path.realpath(os.path.dirname(found))
    found = os.path.join(folder, os.path.basename(found))
    target = os.path.realpath(found)
    if _anyone_may_write(target) or _swappable(folder) \
            or _swappable(os.path.dirname(target)):
        return ""
    return found


#: A miss is asked again no sooner than this, and after `SHELL_MISSES` in a
#: row only when a person looks (`ShellAsk.look_again`) or on a relaunch:
#: asking runs their whole profile.
SHELL_ASK_AGAIN_SECONDS = 300.0
SHELL_MISSES = 3


class ShellAsk:
    """`login_shell_which` for one program, remembered and rationed."""

    def __init__(self, name: str):
        self.name = name
        self.found = ""
        self._asked_at: Optional[float] = None
        self._misses = 0
        self._lock = threading.Lock()

    def ask(self) -> str:
        """The answer, asking when one is due. **Blocking, but bounded**:
        worker threads only."""
        with self._lock:
            if self.found and os.access(self.found, os.X_OK):
                return self.found
            now = time.monotonic()
            if self._asked_at is not None and (
                    self._misses >= SHELL_MISSES
                    or now - self._asked_at < SHELL_ASK_AGAIN_SECONDS):
                return ""
            self._asked_at = now
            self.found = login_shell_which(self.name)
            self._misses = 0 if self.found else self._misses + 1
            return self.found

    def look_again(self) -> None:
        """A person is looking: one more ask is allowed, still no sooner than
        `SHELL_ASK_AGAIN_SECONDS` after the last. Takes no lock, so the
        AppKit thread may call it."""
        self._misses = min(self._misses, SHELL_MISSES - 1)


def shell_argv(argv, shell: Optional[str] = None) -> list:
    """``argv`` run through the person's login, interactive shell, which
    then ``exec``s it: ``zsh -lic 'exec "$@"' zsh <argv…>``.

    **Why.** Dark Army, its pty broker and every terminal they open start
    under launchd, so nothing a person exports in ``~/.zprofile`` or
    ``~/.zshrc`` reaches an agent on Dark Army's terminal — a key read from
    the Keychain there (``export MESHY_API_KEY="$(security
    find-generic-password …)"``) was missing in every card's session while
    the same agent in a VS Code terminal had it (18 Oct 2026). The broker's
    ``env`` allow-list takes one origin key on purpose, and a secret in the
    argv would show in ``ps``; the shell computes the exports inside the
    child, so neither moves. ``exec`` keeps the pid: the pid the broker
    reports is still the agent's own once the profile has run, exactly as
    ``/usr/bin/env PATH=…`` already relies on. The session identity
    `clean_env` strips is gone before the shell starts, and a profile does
    not set it. Unchanged when `USER_SHELL_ENV` is off, the argv is empty
    or the shell is not one `shell_argv` knows."""
    argv = [str(a) for a in argv]
    if not USER_SHELL_ENV or not argv:
        return argv
    shell = user_shell() if shell is None else shell
    if not shell:
        return argv
    return [shell, "-l", "-i", "-c", 'exec "$@"',
            os.path.basename(shell), *argv]


def clean_env(base: Optional[Mapping] = None) -> dict:
    """A copy of ``base`` (or ``os.environ``) with the frozen-app Python vars
    and the inherited session identity gone, and PATH made a login shell's.

    **The PATH.** Dark Army is started by launchd like any app, so it — and
    the pty broker it starts, and every child of either — inherits the bare
    `/usr/bin:/bin:/usr/sbin:/sbin`. macOS adds `/etc/paths.d` (Homebrew's
    `/opt/homebrew/bin` among them) only in a *login* shell, and the
    assistants' shells are not one: an agent on Dark Army's own terminal
    could not find `node`, `npm`, `gh` or `brew`, and the host suite's node
    tests failed as "no node" on a Mac that has it (22 Sep 2026). The login
    entries are appended, never put first."""
    src = os.environ if base is None else base
    out = {k: v for k, v in src.items() if not is_stripped(k)}
    out["PATH"] = with_login_path(out.get("PATH", ""), login_path_entries())
    return out


def unset_payload() -> dict:
    """JSON-null map the VS Code extension uses to *delete* these from a
    spawned terminal. ``createTerminal({env})`` merges; a null value removes.
    A caller adding its own stamp merges it **after** this map. The prefixed
    families cannot be named here — a null needs an exact key — so a VS Code
    terminal keeps those; its shell is not a session's child the way Dark Army's
    pty is, and the exact names carry the identity that misroutes."""
    return {name: None for name in STRIPPED_ENV_VARS}
