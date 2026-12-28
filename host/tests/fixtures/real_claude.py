"""A throwaway real `claude` on a `PtyHost`, for the opt-in cases of
`test_typed_line_sent.py`: its own config and home, no hooks, no network but a
loopback stand-in for the model (this file, run as a program), which writes
down every prompt it is sent."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "sk-ant-probe-0000000000000000000000000000000000000000"


class _Running:
    def __init__(self, host, handle, pid, log):
        self.host, self.handle, self.pid, self.log = host, handle, pid, log

    def prompts(self) -> list:
        """Each typed line the model was sent, oldest first."""
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]


@contextlib.asynccontextmanager
async def running(tmp_path, *, permission_mode: str = "", args: tuple = (),
                  cols: int = 100):
    """One throwaway `claude`. `args` are extra launch arguments."""
    from dark_army_daemon import input_draft
    from dark_army_daemon.ptyhost import PtyHost

    home, config, project = (tmp_path / n for n in ("home", "cfg", "proj"))
    for folder in (home, config, project):
        folder.mkdir()
    root = os.path.realpath(project)
    (config / ".claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "theme": "dark", "numStartups": 5,
        "customApiKeyResponses": {"approved": [KEY[-20:]], "rejected": []},
        "projects": {root: {"hasTrustDialogAccepted": True,
                            "hasCompletedProjectOnboarding": True}}}))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = str(tmp_path / "prompts.jsonl")
    api = subprocess.Popen([sys.executable, "-I", __file__, str(port), log])
    claude = shutil.which("claude")
    path = os.pathsep.join([os.path.dirname(claude), "/usr/bin", "/bin"])
    argv = ["/usr/bin/env", "-i", f"HOME={home}",
            f"CLAUDE_CONFIG_DIR={config}", f"PATH={path}",
            "TERM=xterm-256color", f"ANTHROPIC_API_KEY={KEY}",
            f"ANTHROPIC_BASE_URL=http://127.0.0.1:{port}",
            "HTTPS_PROXY=http://127.0.0.1:1", "HTTP_PROXY=http://127.0.0.1:1",
            "NO_PROXY=127.0.0.1,localhost",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1",
            "DISABLE_AUTOUPDATER=1", "DISABLE_TELEMETRY=1",
            # It clones from GitHub on start, over SSH, past the proxies.
            "GIT_ALLOW_PROTOCOL=file", "GIT_SSH_COMMAND=/usr/bin/false",
            "GIT_TERMINAL_PROMPT=0",
            claude, *args, "--model",
            "claude-sonnet-4-6" if permission_mode else "claude-sonnet-4-5"]
    if permission_mode:
        argv += ["--permission-mode", permission_mode]
    host = PtyHost()
    handle = ""
    try:
        ok, detail, pid = await host.start(root, argv, "probe",
                                           cols=cols, rows=40)
        assert ok, detail
        handle = host.owns(pid)
        deadline = time.monotonic() + 30
        while input_draft.read(host.screen(handle)).state != input_draft.EMPTY:
            assert time.monotonic() < deadline, "no input box appeared"
            await asyncio.sleep(0.05)
        await asyncio.sleep(1.0)
        yield _Running(host, handle, pid, log)
    finally:
        if handle:
            await host.close(handle, grace=1.0)
        api.terminate()
        api.wait()


def _serve(port: int, log: str) -> None:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, body: bytes) -> None:
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._json(b"{}")

        def do_HEAD(self):
            self._json(b"")

        def do_POST(self):
            size = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(size) or b"{}")
            if "count_tokens" in self.path:
                self._json(b'{"input_tokens":5}')
                return
            last = (body.get("messages") or [{}])[-1]
            content = last.get("content")
            blocks = ([content] if isinstance(content, str) else
                      [b.get("text", "") for b in content or []
                       if isinstance(b, dict)])
            if body.get("tools") and last.get("role") == "user":
                for text in blocks:
                    if "word0 " in text and "<system-reminder>" not in text:
                        with open(log, "a", encoding="utf-8") as fh:
                            fh.write(json.dumps(text) + "\n")
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()

            def event(kind, data):
                data["type"] = kind
                self.wfile.write(
                    f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode())
                self.wfile.flush()

            event("message_start", {"message": {
                "id": "msg_1", "type": "message", "role": "assistant",
                "model": body.get("model", "m"), "content": [],
                "stop_reason": None, "stop_sequence": None,
                "usage": {"input_tokens": 5, "output_tokens": 1}}})
            event("content_block_start", {
                "index": 0, "content_block": {"type": "text", "text": ""}})
            event("content_block_delta", {
                "index": 0, "delta": {"type": "text_delta", "text": "ok"}})
            event("content_block_stop", {"index": 0})
            event("message_delta", {
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 3}})
            event("message_stop", {})

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    _serve(int(sys.argv[1]), sys.argv[2])
