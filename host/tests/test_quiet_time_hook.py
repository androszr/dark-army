"""The pause as the installed hook handler runs it (`docs/quiet-time.md`)."""

import json
import socket
import threading
import time

from tests.free_ports import free_port
from tests.test_notify_script import _run_notify_script

STAMP = "card-start|c1|build"


def _project(tmp_path, **record):
    home = tmp_path / "home"
    root = tmp_path / "project"
    (home / ".dark-army").mkdir(parents=True)
    (root / ".dark-army").mkdir(parents=True)
    (root / ".dark-army" / "key").write_text("k" * 64)
    now = time.time()
    (home / ".dark-army" / "quiet-time.json").write_text(json.dumps(
        dict({"version": 1, "id": "q1", "start": now - 60,
              "until": now + 3600, "finishing": ["run-9"]}, **record)))
    return home, root


def _hook(home, root, event="PreToolUse", stamp=STAMP, **extra):
    """One run of the script: what it printed and what it sent."""
    server = socket.socket()
    port = free_port()
    server.bind(("127.0.0.1", port))
    server.listen(1)
    server.settimeout(30)
    got = []

    def listen():
        try:
            conn, _ = server.accept()
        except OSError:
            return
        with conn:
            conn.settimeout(30)
            data = b""
            while chunk := conn.recv(65536):
                data += chunk
        got.append(json.loads(data))

    thread = threading.Thread(target=listen)
    thread.start()
    payload = dict({"hook_event_name": event, "session_id": "s-1",
                    "cwd": str(root), "tool_name": "Bash",
                    "tool_input": {"command": "ls"}}, **extra)
    env = {"BOB_COMPANION_ORIGIN": stamp} if stamp else {}
    done = _run_notify_script(payload, port, home=home, env_extra=env)
    thread.join(30)
    server.close()
    return done.stdout.decode().strip(), got[0]


def test_a_stamped_claude_session_is_stopped_and_says_so(tmp_path):
    home, root = _project(tmp_path)
    out, msg = _hook(home, root)
    answer = json.loads(out)
    assert answer["continue"] is False
    assert answer["stopReason"].startswith("Quiet time")
    assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert msg["quiet_paused"] is True
    dropped = home / ".dark-army" / "quiet-sessions" / "s-1.json"
    assert json.loads(dropped.read_text())["session_id"] == "s-1"
    assert dropped.stat().st_mode & 0o777 == 0o600


def test_others_are_left_to_work(tmp_path):
    home, root = _project(tmp_path)
    for stamp, extra in (
            ("", {}),
            (STAMP, {"agent_type": "chief-agent"}),
            ("review|run-9|deploy", {})):
        out, msg = _hook(home, root, stamp=stamp, **extra)
        assert (out, "quiet_paused" in msg) == ("", False), (stamp, extra)
    # The Chief Agent's helper, whose calls name the helper's type instead.
    _hook(home, root, agent_type="chief-agent")
    assert _hook(home, root, agent_type="Explore", agent_id="h1")[0] == ""
    over = tmp_path / "over"
    home, root = _project(over, until=time.time() - 1)
    assert _hook(home, root)[0] == ""


def test_a_persons_prompt_gives_a_pass_and_a_machine_prompt_takes_it(tmp_path):
    home, root = _project(tmp_path)
    _hook(home, root, "UserPromptSubmit", prompt="go on anyway")
    assert _hook(home, root)[0] == ""
    _hook(home, root, "UserPromptSubmit",
          prompt="<task-notification>done</task-notification>")
    assert json.loads(_hook(home, root)[0])["continue"] is False
