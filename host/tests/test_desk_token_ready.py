"""The daemon tells its observers the moment the desk token exists
(`BobDaemon._start_loopback_api`), so the panel never writes with none."""

import asyncio

import pytest

from dark_army_daemon import api_server
from dark_army_daemon import daemon as daemon_module
from dark_army_daemon.daemon import BobDaemon


class _Api:
    def __init__(self, fail=False):
        self.token = ""
        self.fail = fail

    async def start(self):
        if self.fail:
            raise OSError("address in use")
        self.token = "minted"


class _Observer:
    def __init__(self, daemon):
        self.daemon = daemon
        self.seen = []

    def on_desk_token_ready(self):
        # The token is readable by the time the observer hears of it.
        self.seen.append(self.daemon.desk_token())


@pytest.mark.asyncio
async def test_observers_hear_once_the_token_is_minted(monkeypatch):
    d = BobDaemon()
    d._api = _Api()
    obs = _Observer(d)
    d._observers.append(obs)
    await d._start_loopback_api()
    assert obs.seen == ["minted"]

    # The real server holds its desk token back until the bind has succeeded.
    api = api_server.ApiServer(d, port=0)
    during = []

    async def bind(*_args, **_kwargs):
        during.append(api.token)
        return object()

    monkeypatch.setattr(api_server, "load_or_create_token", lambda: "session")
    monkeypatch.setattr(api_server.asyncio, "start_server", bind)
    d._api = api
    await d._start_loopback_api()
    assert during == [""] and api.token and obs.seen[-1] == api.token


@pytest.mark.asyncio
async def test_a_failed_bind_announces_nothing(monkeypatch):
    """Another account holds the port: the panel is told not to connect, no
    token is announced, and the port is taken only once it has stayed free for
    longer than its holder's restart."""
    monkeypatch.setattr(daemon_module, "API_RETRY_SECONDS", 0.001)
    monkeypatch.setattr(daemon_module, "API_FREE_SECONDS", 0.08)
    holder = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    d = BobDaemon()
    d._api = _Api(fail=True)
    d._api.port = holder.sockets[0].getsockname()[1]
    obs = _Observer(d)
    d._observers.append(obs)
    await d._start_loopback_api()
    assert obs.seen == [] and "another account" in d.api_blocked()
    d._api.fail = False
    await asyncio.sleep(0.02)
    assert d.desk_token() == ""  # still theirs
    holder.close()
    await holder.wait_closed()
    await asyncio.sleep(0.02)
    assert d.desk_token() == ""  # free, but not for long enough
    await asyncio.wait_for(d._api_retry_task, 1)
    assert d.api_blocked() == "" and d.desk_token() == "minted"
