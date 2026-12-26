"""A running channel picks up a replaced script without a restart.

Claude Code reads `tools/list` once, when it spawns the channel, and a
terminal the pty broker keeps alive outlives every rebuild — so a Lead Agents
tab opened before a verb was added never had it. The active copy re-execs
itself when its script is replaced, keeping its port and its secret, and tells
Claude Code the list changed (`channel_server.RESUME_ENV`).

These run the real script as a subprocess against a stand-in daemon socket in
a private folder: nothing reaches the live daemon.
"""
from __future__ import annotations

import json
import os
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from dark_army_daemon import channel_server as cs

SOURCE = Path(cs.__file__).read_text(encoding="utf-8")


def _fast(text: str) -> str:
    out = text.replace("RELOAD_CHECK_SECONDS = 20.0", "RELOAD_CHECK_SECONDS = 0.2")
    assert out != text
    return out


class _FakeDaemon:
    """A unix socket that records every line the channel sends up."""

    def __init__(self, path: str):
        self.lines: list[dict] = []
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(path)
        self._sock.listen(16)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with conn:
                data = conn.makefile("r", encoding="utf-8").readline()
                if data.strip():
                    self.lines.append(json.loads(data))

    def attaches(self):
        return [m for m in self.lines if m.get("type") == "channel_attach"]

    def close(self):
        self._sock.close()


@pytest.fixture
def rig():
    # A short folder: a unix socket path must stay under 104 bytes on macOS.
    base = Path(tempfile.mkdtemp(prefix="dach", dir="/tmp"))
    script = base / "dark-army-channel"
    script.write_text(_fast(SOURCE), encoding="utf-8")
    daemon = _FakeDaemon(str(base / "h.sock"))
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("DARK_ARMY_", "BOB_", "CLAWD_"))}
    env.update({"DARK_ARMY_HOOK_SOCKET": str(base / "h.sock"),
                "HOME": str(base)})
    proc = subprocess.Popen([sys.executable, str(script), "--name=dark-army"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            env=env, cwd=str(base))
    try:
        yield proc, script, daemon
    finally:
        proc.kill()
        proc.wait(timeout=60)
        daemon.close()
        shutil.rmtree(base, ignore_errors=True)


def _send(proc, msg):
    proc.stdin.write((json.dumps(msg) + "\n").encode())
    proc.stdin.flush()


def _read(proc, timeout=30.0):
    ready, _, _ = select.select([proc.stdout], [], [], timeout)
    if not ready:
        return None
    line = proc.stdout.readline()
    return json.loads(line) if line else None


def _wait(cond, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def _handshake(proc):
    _send(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18"}})
    reply = _read(proc)
    assert reply["result"]["capabilities"]["tools"]["listChanged"] is True
    _send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})


def test_a_replaced_script_is_reloaded_keeping_port_and_secret(rig):
    proc, script, daemon = rig
    _handshake(proc)
    # The first copy attaches twice, at start and on the handshake. Both are in
    # before the count, which is taken before the swap: the new copy attaches
    # from a thread and may be heard before its note is.
    assert _wait(lambda: len(daemon.attaches()) >= 2)
    first = daemon.attaches()[0]
    seen = len(daemon.attaches())

    script.write_text(_fast(SOURCE) + "\n# a newer build\n", encoding="utf-8")
    note = _read(proc, timeout=30.0)
    assert note == {"jsonrpc": "2.0",
                    "method": "notifications/tools/list_changed"}
    assert proc.poll() is None          # the same process, re-exec'd in place

    assert _wait(lambda: len(daemon.attaches()) > seen)
    after = daemon.attaches()[-1]
    assert (after["port"], after["secret"]) == (first["port"], first["secret"])
    assert after["pid"] == first["pid"]

    _send(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [t["name"] for t in _read(proc)["result"]["tools"]]
    assert cs.tool_name("handoff_action", "dark-army") in names

    # The handed-over secret still opens the kept port.
    with socket.create_connection(("127.0.0.1", first["port"]), 2) as s:
        s.sendall(json.dumps({"type": "event", "secret": first["secret"],
                              "content": "hello"}).encode() + b"\n")
    pushed = _read(proc)
    assert pushed["method"] == "notifications/claude/channel"
    assert pushed["params"]["content"] == "hello"


def test_after_a_reload_an_ask_still_carries_the_kept_secret(rig):
    proc, script, daemon = rig
    _handshake(proc)
    assert _wait(lambda: len(daemon.attaches()) >= 2)
    first = daemon.attaches()[0]
    script.write_text(_fast(SOURCE) + "\n# a newer build\n", encoding="utf-8")
    assert _read(proc, timeout=30.0)["method"] == (
        "notifications/tools/list_changed")

    _send(proc, {"jsonrpc": "2.0",
                 "method": "notifications/claude/channel/permission_request",
                 "params": {"request_id": "abcde", "tool_name": "Bash",
                            "description": "d", "input_preview": "p"}})
    asks = lambda: [m for m in daemon.lines
                    if m.get("type") == "channel_permission_request"]
    assert _wait(asks)
    assert asks()[0]["secret"] == first["secret"]
    assert daemon.attaches()[-1]["proves_asks"] is True


def test_a_broken_replacement_is_not_reloaded(rig):
    proc, script, daemon = rig
    _handshake(proc)
    script.write_text(_fast(SOURCE) + "\ndef broken(:\n", encoding="utf-8")
    assert _read(proc, timeout=1.0) is None     # no list_changed
    _send(proc, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert _read(proc)["result"]["tools"]
    assert proc.poll() is None


def test_an_open_permission_prompt_holds_the_reload(tmp_path):
    script = tmp_path / "dark-army-channel"
    script.write_text(SOURCE, encoding="utf-8")
    server = cs.ChannelServer(name="dark-army", active=True, parent="claude",
                              script=str(script), argv=["--name=dark-army"])
    server.listen()
    try:
        script.write_text(SOURCE + "\n# newer\n", encoding="utf-8")
        server.pending["abc"] = {}
        assert server._reload_due() is False
        server.pending.clear()
        assert server._reload_due() is True
    finally:
        server._sock.close()


def test_a_copy_that_cannot_resume_is_left_alone(tmp_path):
    script = tmp_path / "dark-army-channel"
    script.write_text(SOURCE, encoding="utf-8")
    server = cs.ChannelServer(name="dark-army", active=True, parent="claude",
                              script=str(script), argv=["--name=dark-army"])
    server.listen()
    try:
        script.write_text(SOURCE.replace(cs.RESUME_ENV, "OLD_NAME"),
                          encoding="utf-8")
        assert server._reload_due() is False
    finally:
        server._sock.close()


def test_only_the_speaking_copy_promises_a_changing_list():
    active = cs.initialize_result("2025-06-18", cs.HOST_CLAUDE, "dark-army")
    assert active["capabilities"]["tools"]["listChanged"] is True
    codex = cs.initialize_result("2025-06-18", cs.HOST_CODEX, "dark-army")
    assert codex["capabilities"]["tools"]["listChanged"] is False
