"""A channel re-announces itself before every tool call, so a board call made
just after Dark Army restarts is attributed (21 Dec 2026: three
`dark_army_add_card` calls 13 to 25 s after a restart were refused with
"Dark Army could not tell which session asked", because the channel's next
heartbeat was still up to 30 s away)."""

from __future__ import annotations

import io
import json

import dark_army_daemon.channel_server as cs

#: The real method, before conftest's autouse fixture swaps it for a no-op.
_REAL_REATTACH = cs.ChannelServer.reattach


def _server(active=True):
    return cs.ChannelServer(stdin=io.StringIO(), stdout=io.StringIO(),
                            name=cs.CURRENT_NAME, active=active,
                            host=cs.HOST_CLAUDE)


class _Sock:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def sendall(self, data):
        self.log.append(json.loads(data))

    def settimeout(self, t):
        pass

    def makefile(self, *a, **k):
        # The daemon answers an attach with nothing and closes: an empty read.
        self.log.append("read")
        return io.StringIO("")


def test_reattach_sends_the_heartbeats_attach_line_and_waits_for_the_close(monkeypatch):
    monkeypatch.setattr(cs.ChannelServer, "reattach", _REAL_REATTACH)
    server = _server()
    log = []
    server._connect_daemon = lambda timeout: _Sock(log)
    assert server.reattach() is True
    assert log[0]["type"] == "channel_attach"
    assert log[0]["port"] == server.port and log[0]["secret"] == server.secret
    assert log[1] == "read"
    assert log[0] == json.loads(json.dumps(server._keyed(server._attach_msg())))


def test_reattach_never_raises_when_no_daemon_answers(monkeypatch):
    monkeypatch.setattr(cs.ChannelServer, "reattach", _REAL_REATTACH)
    server = _server()

    def refuse(timeout):
        raise OSError("nothing listening")

    server._connect_daemon = refuse
    assert server.reattach() is False


def test_a_passive_copy_never_reattaches(monkeypatch):
    monkeypatch.setattr(cs.ChannelServer, "reattach", _REAL_REATTACH)
    server = _server(active=False)
    server._connect_daemon = lambda timeout: (_ for _ in ()).throw(AssertionError)
    assert server.reattach() is False


def test_every_tool_call_reattaches_before_it_reaches_the_daemon(monkeypatch):
    order = []
    monkeypatch.setattr(cs.ChannelServer, "reattach",
                        lambda self: order.append("attach") or True)
    server = _server()

    def call(msg):
        order.append(msg.get("type"))
        return {"ok": True, "project": "dark-army"}

    server.call_daemon = call
    result = server.call_tool({"name": cs.tool_name("add_card", server.name),
                               "arguments": {"title": "A card"}})
    assert not result["isError"]
    assert order[:2] == ["attach", "board_card_request"]
