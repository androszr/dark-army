"""The Terminal app launcher: open a card's session in a plain macOS Terminal window.

`dispatch.spawn_terminal_app` is the caller; the contract is
`docs/terminal-launchers.md`.

**Property 5 of `dispatch.py` holds here and is the thing to protect.**
Terminal offers only `do script "<shell string>"`, so the prompt can never go
in that string. The daemon writes the argv, cwd and origin stamp as JSON to a
one-time 0600 spool file under a 0700 folder (`paths.LAUNCH_SPOOL_DIR`), and
the only thing ever handed to Terminal is `TERMINAL_APP_COMMAND` with a
sixteen-hex-digit token. The helper that string runs (`hooks.LAUNCH_SCRIPT`,
installed as `~/.dark-army/dark-army-launch`) reads the spool, writes its own
pid as the receipt and `execve`s the argv — the shell `exec`s the helper and
the helper `execve`s the agent, so **the receipt pid is the agent's own pid**
and `_pid_descends(pid, pid)` is true: the existing bind proof needs no new
binder.

**Dark Army's own Python settings never reach Terminal.** A Terminal that was
not running is started with the environment of the `osascript` that first
addressed it, and every shell in it inherits that: with the frozen app's
`PYTHONHOME` in there, the helper dies before its first line ("Failed to
import encodings module"). So `_osascript` runs under
`subprocess_env.clean_env`, and `TERMINAL_APP_COMMAND` clears
`PY2APP_ENV_VARS` first for a Terminal already started that way.

No OS-platform branch: this module is macOS by construction. Everything that touches Terminal is `osascript`, async,
under a timeout, never on the AppKit thread.

A Terminal window cannot be typed into by Dark Army (`do script ... in tab`
appends a newline, so a digit-only question burst is impossible and a misfired
Enter would confirm a dialog). `session_io.can_send_text` is therefore not
widened to this module, and the row says so.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import subprocess
import time
from typing import Optional

import psutil

from . import origin, paths, process_table, subprocess_env

logger = logging.getLogger("dark-army.terminal_app")

#: The token is the only variable part of what Terminal is handed.
TOKEN_RE = re.compile(r"\A[0-9a-f]{16}\Z")

#: How long to wait for the helper's receipt before falling back to a bind by
#: elimination. Terminal can take seconds to open a window on a loaded Mac.
LAUNCH_RECEIPT_SECONDS = 6.0
RECEIPT_POLL_SECONDS = 0.2

#: A spool or receipt file older than this is swept before the next write.
SPOOL_MAX_AGE_SECONDS = 120

#: The constant template: the shell `exec`s the helper, which `execve`s the
#: agent. Nothing from a card is ever formatted into it but the token.
#: `env` `exec`s the helper in the same pid, after clearing the frozen-app
#: names only; `TERM_PROGRAM` must survive (`_session_in_terminal_app`).
TERMINAL_APP_COMMAND = (
    "exec " + subprocess_env.PY2APP_UNSET_PREFIX
    + ' "$HOME/.dark-army/dark-army-launch" {token}')

OSASCRIPT_TIMEOUT_SECONDS = 10.0

TERMINAL_APP_AUTOMATION_REFUSAL = (
    "macOS has not let Dark Army control Terminal — open System Settings ▸ "
    "Privacy & Security ▸ Automation, switch Terminal on under Dark Army, "
    "and press Start again")
TERMINAL_APP_NO_RECEIPT_NOTE = (
    "the Terminal window gave no launch receipt in time; the card will bind "
    "by elimination instead of by the window's own process")

TERMINAL_APP_TIMEOUT_REFUSAL = (
    "Terminal did not answer in time — if macOS asked to let Dark Army "
    "control Terminal, allow it in System Settings ▸ Privacy & Security ▸ "
    "Automation and press again")
TERMINAL_APP_REVEAL_TIMEOUT_REFUSAL = (
    "Terminal did not answer in time — if macOS asked to let Dark Army "
    "control Terminal, allow it in System Settings ▸ Privacy & Security ▸ "
    "Automation and press Jump again")
TERMINAL_APP_CLOSE_TIMEOUT_REFUSAL = (
    "Terminal did not answer in time — it may be asking whether to close the "
    "window, or macOS may be waiting for you to let Dark Army control "
    "Terminal in System Settings ▸ Privacy & Security ▸ Automation")
TERMINAL_APP_OTHER_TABS_REFUSAL = (
    "this Terminal window has other tabs and Dark Army could not close just "
    "this one — allow Dark Army under System Settings ▸ Privacy & Security ▸ "
    "Accessibility, or close it there")
TERMINAL_APP_CONFIRM_PENDING_REFUSAL = (
    "The Terminal window is still open — Terminal asked to confirm closing "
    "it. Answer it there, then press Close again")
TERMINAL_APP_WINDOW_BUSY_REFUSAL = (
    "this session is still working in its Terminal window — close it "
    "there, or wait until it stops")

_AUTOMATION_DENIED = "-1743"
#: The reveal path must answer before the daemon reveal's own 5 s
#: bound, or the person reads an empty "reveal failed: ".
REVEAL_OSASCRIPT_SECONDS = 3.5
#: After `close w` the script polls for the tab to go, so the person can
#: answer Terminal's confirmation sheet: 10 rounds of 0.5 s (5 s), and the
#: `osascript` bound (6.5 s) covers them, so the whole close answers well
#: inside the phone's 8 s first-attempt timeout; a resend would run a second
#: close.
CLOSE_POLL_ROUNDS = 10
CLOSE_POLL_STEP_SECONDS = 0.5
CLOSE_POLL_SECONDS = CLOSE_POLL_ROUNDS * CLOSE_POLL_STEP_SECONDS
CLOSE_OSASCRIPT_SECONDS = CLOSE_POLL_SECONDS + 1.5
_TIMED_OUT = "timed out"
_FAILURE_TTL_SECONDS = 5.0

#: `/dev/ttysNNN` — the only shape a tty may take inside an AppleScript string
#: here. Anything else is refused before a script is built.
_TTY_RE = re.compile(r"\A/dev/ttys[0-9]+\Z")

_CACHE_MAX = 256
_terminal_cache: dict = {}


# ---- the spool -------------------------------------------------------------

def _spool_path(token: str):
    return paths.LAUNCH_SPOOL_DIR / f"{token}.json"


def _receipt_path(token: str):
    return paths.LAUNCH_SPOOL_DIR / f"{token}.pid"


def sweep_spool(now: Optional[float] = None) -> int:
    """Unlink spool and receipt files older than `SPOOL_MAX_AGE_SECONDS`.
    Returns how many went. Never raises."""
    now = time.time() if now is None else now
    gone = 0
    try:
        entries = list(paths.LAUNCH_SPOOL_DIR.iterdir())
    except OSError:
        return 0
    for entry in entries:
        name = entry.name
        stem, _, ext = name.rpartition(".")
        if ext not in ("json", "pid") or not TOKEN_RE.match(stem):
            continue
        try:
            if now - entry.stat().st_mtime > SPOOL_MAX_AGE_SECONDS:
                entry.unlink()
                gone += 1
        except OSError:
            continue
    return gone


def write_spool(argv: list, cwd: str, stamp: str = "") -> str:
    """Write one launch's spool file and return its token. Runs on the
    executor: it touches files. Created `O_EXCL` at 0600 inside a 0700 folder,
    `load_or_create_token`'s rule, so nothing is ever briefly world-readable.
    """
    if not argv or not all(isinstance(a, str) for a in argv):
        raise OSError("the launch argv must be a non-empty list of strings")
    folder = paths.LAUNCH_SPOOL_DIR
    paths.ensure_state_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    sweep_spool()
    env = {origin.ENV_VAR: stamp} if stamp else {}
    body = json.dumps({"argv": list(argv), "cwd": str(cwd), "env": env})
    for _ in range(8):
        token = secrets.token_hex(8)
        try:
            fd = os.open(_spool_path(token),
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(body)
        return token
    raise OSError("could not create a launch file")


def discard_spool(token: str) -> None:
    """Remove a spool and its receipt, quietly. For a launch that did not open."""
    if not TOKEN_RE.match(str(token or "")):
        return
    for path in (_spool_path(token), _receipt_path(token)):
        try:
            path.unlink()
        except OSError:
            pass


def command_for(token: str) -> str:
    """The one shell string Terminal is ever handed. Constant but for the
    token; it clears Dark Army's own Python settings before the helper's
    `python3` starts, so a Terminal already carrying them still launches."""
    if not TOKEN_RE.match(str(token or "")):
        raise ValueError("not a launch token")
    return TERMINAL_APP_COMMAND.format(token=token)


def _applescript_string(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


#: How long the tab path waits for ⌘T's new tab to appear before it gives up
#: and opens a window: 20 rounds of 0.1 s.
NEW_TAB_POLL_ROUNDS = 20
NEW_TAB_POLL_STEP_SECONDS = 0.1
#: At most this many ttys are handed to the tab path, so a project with a
#: crowd of shells cannot grow the script without bound.
HOST_TTYS_MAX = 32


def project_ttys(root: str) -> list:
    """The ttys of every process working inside `root` (its own folder or one
    below it, so a card worktree counts), in process order, at most
    `HOST_TTYS_MAX`. Blocking (one `psutil` walk); executor only.

    Not a Terminal check: the open script intersects these with the ttys of
    Terminal's own tabs, so a shell in another app or Dark Army's own pty in the same
    folder matches no tab and is ignored there."""
    base = os.path.realpath(str(root or "")).rstrip("/")
    if not base:
        return []
    found: list = []
    for proc in process_table.process_iter(["terminal"]):
        tty = (proc.info or {}).get("terminal") or ""
        if not _TTY_RE.match(tty) or tty in found:
            continue
        try:
            cwd = os.path.realpath(proc.cwd())
        except (psutil.Error, OSError):
            continue
        if cwd == base or cwd.startswith(base + "/"):
            found.append(tty)
            if len(found) >= HOST_TTYS_MAX:
                break
    return found


def _host_tab_lines(command: str, host_ttys: list) -> list:
    """With Terminal already running: find the first window with a tab on one
    of `host_ttys` (the project is open there), press ⌘T in it and run the
    command in the new tab. ⌘T is the only way to make a tab — Terminal's
    dictionary has no `make new tab` — so it goes through System Events and
    needs Accessibility once. Every miss ends in a plain `do script`, a new
    window: no such tab, no Accessibility, or no new tab within two seconds."""
    targets = "{" + ", ".join(_applescript_string(t) for t in host_ttys) + "}"
    return [f"set hostTTYs to {targets}",
            "set hostId to missing value",
            "try",
            "repeat with w in windows",
            "repeat with t in tabs of w",
            "if hostTTYs contains (tty of t) then",
            "set hostId to id of w",
            "exit repeat",
            "end if",
            "end repeat",
            "if hostId is not missing value then exit repeat",
            "end repeat",
            "end try",
            "set opened to false",
            "if hostId is not missing value then",
            "try",
            "set tabsBefore to count of tabs of window id hostId",
            "set index of window id hostId to 1",
            'tell application "System Events" to tell process "Terminal"',
            "set frontmost to true",
            'keystroke "t" using command down',
            "end tell",
            f"repeat {NEW_TAB_POLL_ROUNDS} times",
            f"delay {NEW_TAB_POLL_STEP_SECONDS}",
            "if (count of tabs of window id hostId) > tabsBefore then",
            "set opened to true",
            "exit repeat",
            "end if",
            "end repeat",
            "end try",
            "end if",
            "if opened then",
            f"do script {command} in selected tab of window id hostId",
            'return "tab"',
            "else",
            f"do script {command}",
            "end if"]


def open_script(token: str, host_ttys=()) -> list:
    """The `osascript` arguments that open a window for `token`: the constant
    template and the token, nothing else. When Terminal was not already
    running, `activate` makes its own window and the command runs `in window
    1` rather than leaving that stray window beside a second one — but only
    when Terminal has exactly one window with exactly one tab that is not
    busy. That is a guard against a window with a program running in it, not
    proof the window is the stray one: a window Terminal restored with an idle
    shell looks the same and is taken over. Any error falls back to a plain
    `do script`, which opens a new window.

    With Terminal running and `host_ttys` given (`project_ttys`, validated
    here), the command opens as a new tab of the window where the project is
    already open (`_host_tab_lines`) and the script answers `tab`."""
    command = _applescript_string(command_for(token))
    hosts = [t for t in (host_ttys or ()) if _TTY_RE.match(str(t or ""))]
    hosts = hosts[:HOST_TTYS_MAX]
    running = (_host_tab_lines(command, hosts) if hosts
               else [f"do script {command}"])
    lines = ['set wasRunning to (application "Terminal" is running)',
             'tell application "Terminal"',
             "activate",
             "if wasRunning then",
             *running,
             "else",
             "try",
             "if (count of windows) is 1 and (count of tabs of window 1) is 1 "
             "and (busy of tab 1 of window 1) is false then",
             f"do script {command} in window 1",
             "else",
             f"do script {command}",
             "end if",
             "on error",
             f"do script {command}",
             "end try",
             "end if",
             "end tell"]
    argv = ["osascript"]
    for line in lines:
        argv += ["-e", line]
    return argv


async def _osascript(argv: list,
                     timeout: float = OSASCRIPT_TIMEOUT_SECONDS) -> tuple:
    """Run `osascript`; `(returncode, stdout, stderr)`; returncode -1 on a
    timeout (stderr `timed out`) or a missing binary."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=subprocess_env.clean_env())
    except OSError as exc:
        return -1, "", str(exc)
    try:
        out, err = await asyncio.wait_for(
            proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except (ProcessLookupError, OSError):
            pass
        return -1, "", _TIMED_OUT
    return (proc.returncode, (out or b"").decode(errors="replace"),
            (err or b"").decode(errors="replace"))


async def open_window(token: str, host_ttys=()) -> tuple:
    """Open a Terminal window running the launch helper for `token` — a new
    tab of the project's window when `host_ttys` finds one. `(ok, detail)`;
    `detail` is `opened in a tab` or `opened`; a denied Automation permission
    is a refusal in words."""
    code, out, err = await _osascript(open_script(token, host_ttys))
    if code == 0:
        return True, ("opened in a tab" if out.strip() == "tab" else "opened")
    if _AUTOMATION_DENIED in err:
        return False, TERMINAL_APP_AUTOMATION_REFUSAL
    if code == -1 and err == _TIMED_OUT:
        return False, TERMINAL_APP_TIMEOUT_REFUSAL
    detail = err.strip().splitlines()[-1] if err.strip() else "no answer"
    return False, f"Terminal would not open a window: {detail}"


async def await_receipt(token: str) -> Optional[int]:
    """Poll for the helper's pid file; the pid, or `None` on timeout (a
    fallback to the bind by elimination, never a refusal)."""
    deadline = time.monotonic() + LAUNCH_RECEIPT_SECONDS
    path = _receipt_path(token)
    while True:
        try:
            raw = path.read_text(encoding="utf-8").strip()
            if raw.isdigit() and int(raw) > 0:
                return int(raw)
        except OSError:
            pass
        if time.monotonic() >= deadline:
            return None
        await asyncio.sleep(RECEIPT_POLL_SECONDS)


# ---- which sessions are in a Terminal window --------------------------------

def _session_in_terminal_app(pid: int) -> Optional[bool]:
    """True or False once the process's environment was read; `None` when it
    could not be. `ps -E` prints the command line and *then* the environment,
    so the **last** `TERM_PROGRAM=` token is the environment's: a prompt in
    the command line that spells one cannot spoof it."""
    try:
        raw = subprocess.check_output(
            ["ps", "-E", "-ww", "-p", str(pid), "-o", "command="],
            timeout=2.0).decode(errors="replace")
    except (OSError, subprocess.SubprocessError):
        return None
    if not raw.strip():
        return None
    found = None
    for tok in raw.split():
        if tok.startswith("TERM_PROGRAM="):
            found = tok.partition("=")[2]
    return found == "Apple_Terminal"


def _process_started(pid: int) -> Optional[float]:
    try:
        return psutil.Process(pid).create_time()
    except (psutil.Error, OSError, ValueError):
        return None


def _tty_of(pid: int) -> str:
    try:
        raw = subprocess.check_output(
            ["ps", "-p", str(pid), "-o", "tty="], timeout=2.0
        ).decode(errors="replace").strip()
    except (OSError, subprocess.SubprocessError):
        return ""
    if not raw or raw in ("??", "?"):
        return ""
    return raw if raw.startswith("/dev/") else "/dev/" + raw


def _inherited_only(pid: int) -> bool:
    """True when the process merely *inherited* `TERM_PROGRAM`: it runs on
    another program's pty (a tool or agent that opened its own terminal), so
    there is no Terminal tab to raise. Walks up while the tty stays the same;
    the first process off it is the pty's owner, and a tab's owner is
    Terminal itself. Anything unreadable answers False, the old reading."""
    try:
        proc = psutil.Process(pid)
        tty = proc.terminal()
        if not tty:
            return False
        for _ in range(64):
            proc = proc.parent()
            if proc is None:
                return False
            if proc.terminal() != tty:
                return proc.pid > 1 and proc.name() != "Terminal"
    except (psutil.Error, OSError, ValueError):
        pass
    return False


def _lookup(pid) -> tuple:
    """`(in_terminal_app, tty)` for a pid, cached by process start time. An
    answer read from the environment (and a tty read beside a yes) lives as
    long as the process; a failed read, or a yes whose tty could not be read,
    is kept `_FAILURE_TTL_SECONDS` so it is neither re-forked on every
    snapshot nor believed for ever."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False, ""
    if pid <= 0:
        return False, ""
    now = time.monotonic()
    started = _process_started(pid)
    cached = _terminal_cache.get(pid)
    if cached is not None:
        ok, tty, at, was_started, definitive = cached
        if was_started == started and (
                (definitive and started is not None)
                or now - at < _FAILURE_TTL_SECONDS):
            return ok, tty
    read = _session_in_terminal_app(pid)
    if read and _inherited_only(pid):
        read = False
    tty = ""
    definitive = read is not None
    if read:
        tty = _tty_of(pid)
        if not _TTY_RE.match(tty):
            tty, definitive = "", False
    if len(_terminal_cache) >= _CACHE_MAX:
        _terminal_cache.clear()
    _terminal_cache[pid] = (bool(read), tty, now, started, definitive)
    return bool(read), tty


def is_terminal_app(pid) -> bool:
    """Is this process running in a Terminal.app window? `TERM_PROGRAM ==
    "Apple_Terminal"` off `ps -E` (the last token, see
    `_session_in_terminal_app`), cached by start time."""
    return _lookup(pid)[0]


def owns(pid) -> Optional[str]:
    """The tty of a session in a Terminal window, or `None`. Cached with the
    environment answer: no fork per snapshot."""
    ok, tty = _lookup(pid)
    return tty if ok and tty else None


# ---- Jump and Close ---------------------------------------------------------

def _tab_script(tty: str, action: list) -> list:
    """An `osascript` that finds the tab whose tty is `tty` and runs `action`
    (AppleScript lines over `w` and `t`). The tty has matched `_TTY_RE`."""
    if not _TTY_RE.match(str(tty or "")):
        raise ValueError("not a Terminal tty")
    lines = ['tell application "Terminal"',
             "set found to false",
             "repeat with w in windows",
             "repeat with t in tabs of w",
             f"if tty of t is {_applescript_string(tty)} then",
             *action,
             # Straight out once the action ran: after a `close`, stepping the
             # `repeat` on past the closed window is error -1719.
             "return true",
             "end if",
             "end repeat",
             "end repeat",
             "return found",
             "end tell"]
    argv = ["osascript"]
    for line in lines:
        argv += ["-e", line]
    return argv


def reveal_script(tty: str) -> list:
    return _tab_script(tty, ["set selected of t to true",
                             "set frontmost of w to true",
                             "activate"])


def close_script(tty: str) -> list:
    """Close the matched tab: the window when it is the window's only tab,
    otherwise that one tab with ⌘W — selected, its window brought to the
    front, and the front window's selected tab re-read as `tty` just before
    the keystroke, so ⌘W can never land on another tab. Terminal has no
    AppleScript verb for closing a tab; ⌘W goes through System Events and
    needs Accessibility, and without it (or on any miss) the script answers
    `tabs` and closes nothing."""
    if not _TTY_RE.match(str(tty or "")):
        raise ValueError("not a Terminal tty")
    quoted = _applescript_string(tty)
    return _tab_script(tty, ["if (count of tabs of w) is not 1 then",
                             "set wid to id of w",
                             "set selected of t to true",
                             "set index of window id wid to 1",
                             "try",
                             'tell application "System Events" to tell '
                             'process "Terminal" to set frontmost to true',
                             "delay 0.2",
                             "if (id of front window) is not wid then",
                             'return "tabs"',
                             "end if",
                             f"if (tty of selected tab of front window) is not "
                             f"{quoted} then",
                             'return "tabs"',
                             "end if",
                             'tell application "System Events" to tell '
                             'process "Terminal" to keystroke "w" using '
                             "command down",
                             "on error",
                             'return "tabs"',
                             "end try",
                             "else",
                             "close w",
                             "end if",
                             # Terminal asks for confirmation whenever a
                             # process is running (`end_tty_processes` runs
                             # first so it normally has none), so the tab may
                             # go a moment later, once the person answers.
                             # Poll for the tab to disappear; a -1719 while
                             # the window list changes is "still there", not
                             # "no window matched".
                             f"repeat {CLOSE_POLL_ROUNDS} times",
                             f"delay {CLOSE_POLL_STEP_SECONDS}",
                             "set stillThere to false",
                             "try",
                             "repeat with w2 in windows",
                             "repeat with t2 in tabs of w2",
                             f"if tty of t2 is {quoted} then",
                             "set stillThere to true",
                             "end if",
                             "end repeat",
                             "end repeat",
                             "on error",
                             "set stillThere to true",
                             "end try",
                             "if not stillThere then",
                             "return true",
                             "end if",
                             "end repeat",
                             # Still standing: the sheet is unanswered or
                             # Cancel was pressed. Say so in words.
                             'return "pending"'])


#: How long `end_tty_processes` gives the tab's processes after SIGHUP, then
#: after SIGTERM, before SIGKILL. Short: the agent has already finished or the
#: person pressed Close; this only spares them Terminal's "terminate the
#: processes in this window?" sheet.
END_GRACE_SECONDS = 1.5


def end_tty_processes(tty: str) -> int:
    """End every process of this user on `tty` — the agent and whatever it
    started there (MCP servers, `caffeinate`) — so closing the tab leaves
    Terminal nothing to ask about. SIGHUP first (what closing the tab would
    send), then SIGTERM, then SIGKILL, each after `END_GRACE_SECONDS`. Never
    this process. The number signalled; 0 on a bad tty. Blocking; executor
    only. The caller has already decided the tab goes (a person's Close, a card
    finished), which is what Terminal's sheet would have asked."""
    if not _TTY_RE.match(str(tty or "")):
        return 0
    me = os.getpid()
    uid = os.getuid()
    procs = []
    for proc in process_table.my_processes(["terminal", "uids"]):
        info = proc.info or {}
        if info.get("terminal") != tty or proc.pid == me:
            continue
        uids = info.get("uids")
        if uids is None or uids.real != uid:
            continue
        procs.append(proc)
    if not procs:
        return 0
    alive = procs
    for sig in (1, 15, 9):  # SIGHUP, SIGTERM, SIGKILL
        for proc in alive:
            try:
                proc.send_signal(sig)
            except (psutil.Error, OSError):
                pass
        if sig == 9:
            break
        _gone, alive = psutil.wait_procs(alive, timeout=END_GRACE_SECONDS)
        if not alive:
            break
    return len(procs)


async def reveal(tty: str) -> tuple:
    """Raise the Terminal window whose tab owns `tty`. `(ok, detail)`."""
    try:
        argv = reveal_script(tty)
    except ValueError:
        return False, "not a Terminal window"
    code, out, err = await _osascript(argv, timeout=REVEAL_OSASCRIPT_SECONDS)
    if code != 0:
        if _AUTOMATION_DENIED in err:
            return False, TERMINAL_APP_AUTOMATION_REFUSAL
        if code == -1 and err == _TIMED_OUT:
            return False, TERMINAL_APP_REVEAL_TIMEOUT_REFUSAL
        return False, "Terminal would not raise the window"
    if out.strip().lower() == "true":
        return True, "shown in its Terminal window"
    return False, "that Terminal window is gone"


async def close(tty: str) -> Optional[dict]:
    """Close the Terminal window whose tab owns `tty` (resolved once by the
    caller, off the loop). `{"matched": True}` when the window closed;
    `{"matched": False, "error": <words>}` when it was refused in words (other
    tabs, a timeout, no Automation permission); `None` when nothing matched.
    When the tab could not be closed but its processes were already ended, the
    session is gone all the same: `{"matched": True, "tab_left_open": True,
    "note": <words>}`, so the caller forgets the session instead of reporting
    a refusal about a session it has just ended.
    Terminal asks the person to confirm when a process is still running; the
    script waits up to `CLOSE_POLL_SECONDS` for the window to go, and a tab
    still standing after that is refused in words."""
    try:
        argv = close_script(tty)
    except ValueError:
        return None
    loop = asyncio.get_running_loop()
    try:
        ended = await loop.run_in_executor(None, end_tty_processes, tty)
    except Exception:
        logger.debug("could not end the processes on %s", tty, exc_info=True)
        ended = 0
    code, out, err = await _osascript(argv, timeout=CLOSE_OSASCRIPT_SECONDS)
    if code != 0:
        if _AUTOMATION_DENIED in err:
            return {"matched": False, "error": TERMINAL_APP_AUTOMATION_REFUSAL}
        if code == -1 and err == _TIMED_OUT:
            return {"matched": False,
                    "error": TERMINAL_APP_CLOSE_TIMEOUT_REFUSAL}
        return None
    answer = out.strip().lower()
    if answer == "true":
        return {"matched": True}
    if answer == "false" and ended:
        # The tab closed itself once its processes ended (a profile set to
        # close when the shell exits): what Close asked for.
        return {"matched": True}
    if answer in ("tabs", "pending"):
        refusal = (TERMINAL_APP_OTHER_TABS_REFUSAL if answer == "tabs"
                   else TERMINAL_APP_CONFIRM_PENDING_REFUSAL)
        if ended:
            # The session's processes are already gone (`end_tty_processes`
            # ran first), so what Close asked for happened: the tab merely
            # stays on screen, finished. Report the close so the caller does
            # its bookkeeping, and keep the words for the log.
            return {"matched": True, "tab_left_open": True, "note": refusal}
        return {"matched": False, "error": refusal}
    return None


__all__ = [
    "TOKEN_RE", "LAUNCH_RECEIPT_SECONDS", "SPOOL_MAX_AGE_SECONDS",
    "TERMINAL_APP_COMMAND", "TERMINAL_APP_AUTOMATION_REFUSAL",
    "TERMINAL_APP_NO_RECEIPT_NOTE", "write_spool", "discard_spool",
    "sweep_spool", "open_window", "await_receipt", "is_terminal_app",
    "owns", "reveal", "close", "project_ttys", "end_tty_processes",
]
