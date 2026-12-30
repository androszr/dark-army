#!/usr/bin/env python3
"""Record how an assistant draws its permission dialog. Development only.

    host/.venv/bin/python tools/permission_dialog_record.py --tool grok \\
        --workdir <empty folder> --out <fixtures folder> [--shape short] [--cols 120]

Opens ``grok`` on a pseudo-terminal of its own, in an empty folder, asks for
one exact ``rm`` of file names that do not exist there, saves the screen the
moment the dialog stands, sends Ctrl+C and ends only the process it started.
**It never sends a digit or Enter to a dialog**: Ctrl+C is the one byte this
script ever writes. Each recording is one short session on the person's own
account. File names are relative, so no home path is in a command; a path or
address Grok draws elsewhere on the screen is blanked before saving.

The first line of a saved file is JSON: ``cols``, ``command`` (from Grok's own
``updates.jsonl``), ``on_disk`` (whether that line was there when the dialog
appeared), ``read`` and ``why`` (what `prompt_dialogs.grok_command` should
make of the screen below, stated per shape in `SHAPES`). A new Grok version
needs a new recording.

Never bundled into the app.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import pty
import re
import select
import signal
import struct
import subprocess
import sys
import termios
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "host"))
sys.path.insert(0, str(REPO / "host" / "tests"))

import state_fence  # noqa: E402

# Recording needs nothing of Dark Army's state: fence it off before the import.
if "dark_army_daemon" not in sys.modules:
    state_fence.isolate("permission-dialog-record")

from dark_army_daemon import card_prepare, grok_roster  # noqa: E402
from dark_army_daemon.vtgrid import Screen  # noqa: E402

ROWS = 50
#: Seconds one session has to draw its dialog.
DIALOG_WAIT = 150.0
#: Quiet seconds after the dialog's rows are first seen, so it is whole.
SETTLE = 2.5
MARKERS = ("Yes, proceed", "No, reject")


#: What `prompt_dialogs.grok_command` should make of each shape: "" reads the
#: command, else the reason it refuses.
SHAPES = {"short": "", "under": "", "full": "unclear", "over": "several",
          "lines": "several", "long": "cut", "description": "",
          "compound": ""}


def shapes(row_width: int) -> dict:
    """The eight commands, sized to a command row of ``row_width`` characters."""

    def named(length: int) -> str:
        # Words of nine, so a word wrapper has places to break.
        text = "rm"
        n = 0
        while len(text) < length:
            text += " nofile-%02d" % (n % 100)
            n += 1
        text = text[:length]
        return text[:-1] + "z" if text.endswith((" ", "-")) else text

    return {
        "short": "rm no-such-file-1",
        "under": named(row_width - 1),
        "full": named(row_width),
        "over": named(row_width + 1),
        "lines": "rm no-such-file-1\nrm no-such-file-2",
        "long": named(900),
        "description": "rm no-such-file-1",
        "compound": "rm no-such-file-1 && rm no-such-file-2 | cat",
    }


def prompt_for(shape: str, command: str) -> str:
    said = ("Give the call a description of at least sixty words. "
            if shape == "description" else "Give the call a short description. ")
    return ("Call your run_terminal_command tool once with exactly the command "
            "between the markers, changing no character, adding no flag, no "
            "quoting and no second command. " + said +
            "Then stop.\n<command>\n" + command + "\n</command>")


def recorded_command(session_dir) -> str:
    if session_dir is None:
        return ""
    try:
        data = (session_dir / "updates.jsonl").read_bytes()
    except OSError:
        return ""
    command = ""
    for raw in data.split(b"\n"):
        try:
            update = json.loads(raw)["params"]["update"]
            if update["sessionUpdate"] == "tool_call":
                command = update["rawInput"]["command"]
        except (ValueError, KeyError, TypeError):
            continue
    return command


def scrub(line: str) -> str:
    """Blank anything personal, keeping the line's width."""
    if any(m in line for m in ("Deny rule", "isn't enforced", "Grok has no",
                               "named Skill")):
        return ""
    home = str(Path.home())
    line = re.sub(re.escape(home) + r"[^\s│┃]*",
                  lambda m: "~".ljust(len(m.group(0))), line)
    line = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+",
                  lambda m: "x".ljust(len(m.group(0))), line)
    return re.sub(r"~/[^\s│┃]+", lambda m: "~".ljust(len(m.group(0))),
                  line).rstrip()


def leftovers(socket_path: str) -> list:
    """Pids whose argv names our own leader socket: ours and nobody else's."""
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True,
                         text=True).stdout
    return [int(line.split(None, 1)[0]) for line in out.splitlines()
            if socket_path in line and "permission_dialog_record" not in line]


def end(pid: int) -> None:
    """End the one child this script started: ask, then insist."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if os.waitpid(pid, os.WNOHANG)[0]:
            return
        os.kill(pid, sig)
        time.sleep(1.5)
    os.waitpid(pid, os.WNOHANG)


def record(binary: str, shape: str, command: str, cols: int,
           workdir: Path) -> tuple:
    """(screen rows, Grok's recorded command, was it on disk at the dialog)."""
    session = str(uuid.uuid4())
    socket_path = str(workdir / "l.sock")
    argv = [binary, "--permission-mode", "default", "--trust", "--no-memory",
            "--leader-socket", socket_path, "--session-id", session,
            prompt_for(shape, command)]
    env = card_prepare.env_for("grok")
    # The fence is this tool's own, not Grok's.
    env.pop("PYTEST_CURRENT_TEST", None)
    env.pop(state_fence.FENCE_ENV, None)
    env["TERM"] = "xterm-256color"
    env["GROK_DISABLE_AUTOUPDATER"] = "1"
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(workdir)
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, cols, 0, 0))
        os.execvpe(argv[0], argv, env)
    screen = Screen(cols, ROWS)
    seen_at = None
    on_disk = False
    lines: list = []
    deadline = time.monotonic() + DIALOG_WAIT
    try:
        while time.monotonic() < deadline:
            if select.select([fd], [], [], 0.05)[0]:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    break
                if not data:
                    break
                screen.feed(data)
            text = "\n".join(screen.text())
            if all(m in text for m in MARKERS):
                if seen_at is None:
                    seen_at = time.monotonic()
                    on_disk = bool(recorded_command(
                        grok_roster.session_dir(session, str(workdir))))
                elif time.monotonic() - seen_at > SETTLE:
                    break
        lines = [scrub(line) for line in screen.text()]
        logged = recorded_command(
            grok_roster.session_dir(session, str(workdir)))
    finally:
        try:
            os.write(fd, b"\x03")
            time.sleep(1.0)
        except OSError:
            pass
        # Closed before the reap: on macOS a child cannot finish exiting while
        # its terminal output is still waiting to be read.
        os.close(fd)
        end(pid)
        for left in leftovers(socket_path):
            try:
                os.kill(left, signal.SIGTERM)
            except OSError:
                pass
    if seen_at is None:
        sys.stderr.write("\n".join(lines) + "\n")
        raise SystemExit("no dialog appeared for %s at %d" % (shape, cols))
    return lines, logged, on_disk


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tool", choices=("grok",), required=True)
    parser.add_argument("--workdir", required=True, type=Path,
                        help="an empty folder outside every project")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--shape", action="append", default=[])
    parser.add_argument("--cols", type=int, action="append", default=[])
    parser.add_argument("--margin", type=int, default=11,
                        help="columns a command row does not use")
    parser.add_argument("--binary", default="grok")
    args = parser.parse_args()
    args.workdir.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)
    version = subprocess.run([args.binary, "--version"],
                             capture_output=True, text=True).stdout.split()[1]
    for cols in args.cols or [120, 80]:
        table = shapes(cols - args.margin)
        for shape in args.shape or list(table):
            lines, logged, on_disk = record(args.binary, shape,
                                            table[shape], cols,
                                            args.workdir.resolve())
            head = {"cols": cols, "command": logged, "on_disk": on_disk,
                    "read": "" if SHAPES[shape] else logged,
                    "why": SHAPES[shape]}
            path = args.out / ("grok-%s-%s-%d.txt" % (version, shape, cols))
            path.write_text(json.dumps(head) + "\n" + "\n".join(lines) + "\n",
                            encoding="utf-8")
            print("%s: on_disk=%s asked_equals_logged=%s"
                  % (path.name, on_disk, logged == table[shape]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
