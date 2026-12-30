#!/usr/bin/env python3
"""One safe way to try a browser inside a `sandbox-exec` box.

    python3 -I host/dark_army_daemon/boxed_browser.py ask --profile FILE
    python3 -I host/dark_army_daemon/boxed_browser.py run --profile FILE \\
        [--after ID] -- BROWSER ARGS...

A box that blocks a part of macOS Chrome reports to at start makes it crash at
once, with a crash window on the person's screen. So this asks first, from
inside the same box, and starts nothing where the answer is no. A crash at
start anyway is written down and no further start is made until somebody has
read the note and passed its id back once. There is no way around the asking.

Exit 0 / the browser's own code, 2 usage, 3 not started (the box says no),
4 the browser crashed at its start, 5 not started (an unread note). Stdlib
only, Python 3.9, runs alone: the daemon never imports it. See
`docs/machine-load.md`, *A browser in a box*.
"""

# boxed-browser: this is the module that asks first.

from __future__ import annotations

import argparse
import ctypes
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

#: Proved on Chrome 159.0.8154.113, macOS 27.2, 29 Dec 2026: taking this one
#: service away from an otherwise working box crashes Chrome at start.
MUST = "com.apple.coreservices.launchservicesd"
#: Proved *sufficient together* on the same versions and date (the last start
#: that worked); only `MUST` is proved necessary, the others were never taken
#: away one by one. A later Chrome may need another: add it with its proof,
#: never "allow all".
SERVICES = (MUST,) + tuple("com.apple." + name for name in (
    "lsd.mapdb", "lsd.modifydb", "metadata.mds", "pasteboard.1",
    "pbs.fetch_services", "powerlog.plxpclogger.xpc", "runningboard",
    "securityd.xpc", "spotlight.IndexAgent", "system.notification_center",
    "system.opendirectoryd.api", "system.opendirectoryd.libinfo",
    "system.opendirectoryd.membership", "tccd", "tccd.system",
    "touchbarserver.mig", "trustd.agent", "usernoted.client", "window_proxies",
    "windowmanager.server", "windowserver.active"))
#: Chrome's own name, `com.google.Chrome.MachPortRendezvousServer.<pid>`,
#: open in every trial; asked with a pid nobody has.
RENDEZVOUS = "com.google.Chrome.MachPortRendezvousServer.0"

DENIED = 1100       # bootstrap_look_up: the box refuses
SANDBOX = "/usr/bin/sandbox-exec"
ASK_SECONDS = 10
CRASH_SECONDS = 15
REPORT_WAIT = 5.0
REPORTS = "~/Library/Logs/DiagnosticReports"
REPORT_HEAD_BYTES = 8192
STDERR_KEEP = 4000
#: The caller's own stop, never a crash.
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGKILL)


def look_up(name):
    """What `bootstrap_look_up` answers for `name` from where this process
    stands: 0 reachable, 1100 refused, 1102 allowed and nobody by that name."""
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    bootstrap = ctypes.c_uint.in_dll(lib, "bootstrap_port")
    lib.bootstrap_look_up.argtypes = [ctypes.c_uint, ctypes.c_char_p,
                                      ctypes.POINTER(ctypes.c_uint)]
    lib.bootstrap_look_up.restype = ctypes.c_int
    port = ctypes.c_uint(0)
    answer = lib.bootstrap_look_up(bootstrap, name.encode(), ctypes.byref(port))
    if answer == 0 and port.value:
        task = ctypes.c_uint.in_dll(lib, "mach_task_self_")
        lib.mach_port_deallocate.argtypes = [ctypes.c_uint, ctypes.c_uint]
        lib.mach_port_deallocate(task, port)
    return answer


def _blocked(answers):
    return [name for name in (*SERVICES, RENDEZVOUS)
            if answers[name] == DENIED or (name == MUST and answers[name] != 0)]


def verdict(answers):
    """`(ok, reason)` for the answers `look` gave; missing or partial is no."""
    names = (*SERVICES, RENDEZVOUS)
    if not isinstance(answers, dict) or not all(
            isinstance(answers.get(name), int) for name in names):
        return False, ("Chrome was not started: could not ask from inside this "
                       "box; let it run %s first. Nothing was tried."
                       % os.path.realpath(sys.executable))
    blocked = _blocked(answers)
    if blocked:
        return False, ("Chrome was not started: this box blocks %s, and Chrome "
                       "crashes at start without them. Nothing was tried."
                       % ", ".join(blocked))
    return True, ""


def ask_profile(text):
    """`(ok, reason, blocked names)`, asked from inside the box `text` makes."""
    argv = [SANDBOX, "-p", text, os.path.realpath(sys.executable), "-I",
            os.path.abspath(__file__), "look"]
    answers, said = None, ""
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=ASK_SECONDS)
        if done.returncode == 0:
            answers = json.loads(done.stdout.decode("utf-8", "replace"))
        else:
            lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
            # Its own error line; a syntax error trails a backtrace after it.
            own = [line for line in lines if line.startswith("sandbox-exec:")]
            said = (own or lines)[-1][:300] if lines else ""
    except (OSError, ValueError, subprocess.SubprocessError):
        answers = None
    ok, reason = verdict(answers)
    blocked = [] if ok or "could not ask" in reason else _blocked(answers)
    if said:
        reason += " It said: %s" % said
    return ok, reason, blocked


# --- the one-try note ---------------------------------------------------------

class Refused(Exception):
    pass


def note_folder():
    """`boxed-browser` in `$SCRATCH`, else in the temporary folder. It may be
    shared, so a link, another owner or an open mode is refused."""
    base = os.environ.get("SCRATCH", "").strip() or tempfile.gettempdir()
    folder = os.path.join(base, "boxed-browser")
    try:
        try:
            os.mkdir(folder, 0o700)
        except FileExistsError:
            pass
        info = os.lstat(folder)
    except OSError as exc:
        raise Refused("the note folder %s cannot be used: %s" % (folder, exc))
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) & 0o077):
        raise Refused("the note folder %s is not a private folder of yours" % folder)
    return folder


def note_key(browser):
    """The browser and who is asking; **not the profile**, or a loop that
    changes the box each time would never be stopped."""
    who = ""
    for name in ("SCRATCH", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
        who = os.environ.get(name, "").strip()
        if who:
            break
    who = who or "group %d" % os.getpgid(os.getppid())
    return hashlib.sha256(("%s\0%s" % (browser, who)).encode(
        "utf-8", "surrogateescape")).hexdigest()[:12]


def newest_note(folder, key):
    """`(path, id, spent)` of the newest note for `key`, or None."""
    pattern = re.compile(r"%s-(\d+)-([0-9a-f]{8})\.json" % key)
    found = []
    for name in os.listdir(folder):
        match = pattern.fullmatch(name)
        if match:
            found.append((int(match.group(1)), match.group(2), name))
    if not found:
        return None
    _when, note_id, name = max(found)
    path = os.path.join(folder, name)
    return path, note_id, os.path.lexists(path[:-len(".json")] + ".spent")


def _create(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)


def find_report(pid, since):
    """The macOS crash report naming `pid`, or "": names and first lines only."""
    folder = os.path.expanduser(REPORTS)
    wanted = re.compile(rb'"pid"\s*:\s*%d\b' % pid)
    deadline = time.monotonic() + REPORT_WAIT
    while True:
        try:
            names = os.listdir(folder)
        except OSError:
            return ""
        for name in names:
            path = os.path.join(folder, name)
            try:
                if not name.endswith(".ips") or os.path.getmtime(path) < since - 1:
                    continue
                with open(path, "rb") as handle:
                    if wanted.search(handle.read(REPORT_HEAD_BYTES)):
                        return path
            except OSError:
                continue
        if time.monotonic() >= deadline:
            return ""
        time.sleep(0.25)


# --- the start ----------------------------------------------------------------

def _crashed(code, seconds):
    if seconds > CRASH_SECONDS:
        return False
    if code < 0:
        return -code not in STOP_SIGNALS
    if code == 250:
        return True
    return 128 < code < 160 and code - 128 not in STOP_SIGNALS


def _start(text, argv):
    """Start once under `text`; `(pid, code, seconds, stderr tail)`."""
    began = time.monotonic()
    # `--`: nothing after it is read as a `sandbox-exec` option, or a leading
    # `-D key=value` would widen the box the ask never saw.
    proc = subprocess.Popen([SANDBOX, "-p", text, "--", *argv], stdin=subprocess.DEVNULL,
                            stderr=subprocess.PIPE)
    tail = bytearray()

    def relay():
        while True:
            chunk = os.read(proc.stderr.fileno(), 4096)
            if not chunk:
                return
            tail.extend(chunk)
            del tail[:-STDERR_KEEP * 4]
            sys.stderr.write(chunk.decode("utf-8", "replace"))
            sys.stderr.flush()

    reader = threading.Thread(target=relay, daemon=True)
    reader.start()
    try:
        previous = signal.signal(signal.SIGTERM, lambda *_: proc.terminate())
    except ValueError:      # not the main thread
        previous = None
    try:
        code = proc.wait()
    except BaseException:
        proc.terminate()
        raise
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)
    seconds = time.monotonic() - began
    # A helper left behind can hold the pipe open; never wait on it.
    reader.join(2)
    return proc.pid, code, seconds, tail.decode("utf-8", "replace")[-STDERR_KEEP:]


def _save(path, note):
    """Whole or not at all."""
    _create(path + ".tmp", json.dumps(note, indent=2) + "\n")
    os.replace(path + ".tmp", path)


def run(text, argv, after=""):
    """Refuse on an unread note, ask, start once, write a crash down; one run
    of a key at a time, or parallel calls would all start."""
    browser = os.path.realpath(shutil.which(argv[0]) or argv[0])
    folder = note_folder()
    key = note_key(browser)
    lock = os.open(os.path.join(folder, key + ".lock"),
                   os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("another run of this browser is still going; wait for it")
        return _run_held(text, argv, after, browser, folder, key)
    finally:
        os.close(lock)


def _run_held(text, argv, after, browser, folder, key):
    last = newest_note(folder, key)
    if after:
        if last is None or last[1] != after or last[2]:
            raise Refused("--after %s is not the id of an unread crash note%s"
                          % (after, "" if last is None else "; the newest is %s" % last[0]))
    elif last is not None and not last[2]:
        raise Refused("a crash at start has not been read yet. Read %s, change "
                      "the box, then pass its id once with --after" % last[0])
    ok, reason, blocked = ask_profile(text)
    if not ok:
        print(reason, file=sys.stderr)
        return 3
    if after:
        try:
            _create(last[0][:-len(".json")] + ".spent", "")
        except FileExistsError:
            raise Refused("--after %s has already been used" % after)
    since = time.time()
    pid, code, seconds, tail = _start(text, argv)
    if not _crashed(code, seconds):
        return code if code >= 0 else 128 - code
    note = {
        "id": secrets.token_hex(4),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "browser": browser,
        "signal" if code < 0 else "exit_code": abs(code),
        "stderr": tail,
        "blocked": blocked,
        "report": "",
    }
    path = os.path.join(folder, "%s-%d-%s.json" % (key, time.time_ns(), note["id"]))
    # Written before the wait for macOS: a caller that kills this meanwhile
    # must still find the next start refused.
    _save(path, note)
    note["report"] = find_report(pid, since)
    _save(path, note)
    body = json.dumps(note, indent=2)
    print("The browser crashed at its start. Do not start it again before you "
          "have read this; the note is %s\n%s" % (path, body), file=sys.stderr)
    return 4


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["look"]:
        print(json.dumps({name: look_up(name) for name in (*SERVICES, RENDEZVOUS)}))
        return 0
    command = []
    if "--" in argv:
        at = argv.index("--")
        argv, command = argv[:at], argv[at + 1:]
    parser = argparse.ArgumentParser(prog="boxed_browser.py")
    sub = parser.add_subparsers(dest="mode", required=True)
    for mode in ("ask", "run"):
        one = sub.add_parser(mode)
        one.add_argument("--profile", required=True)
        if mode == "run":
            one.add_argument("--after", default="")
    try:
        args = parser.parse_args(argv)
        if (args.mode == "run") != bool(command):
            parser.error("run takes `-- BROWSER ARGS...`, ask takes none")
        if command and command[0].startswith("-"):
            parser.error("the browser cannot start with `-`")
        with open(args.profile, encoding="utf-8") as handle:
            text = handle.read()
    except SystemExit as exc:
        return int(exc.code or 0)
    except (OSError, UnicodeError) as exc:
        print("boxed_browser: %s" % exc, file=sys.stderr)
        return 2
    try:
        if args.mode == "ask":
            ok, reason, _blocked_names = ask_profile(text)
            print(reason if not ok else "everything Chrome needs can be reached")
            return 0 if ok else 3
        return run(text, command, args.after)
    except Refused as exc:
        print("Chrome was not started: %s." % exc, file=sys.stderr)
        return 5
    except OSError as exc:
        print("boxed_browser: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
