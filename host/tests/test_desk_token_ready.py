"""The daemon tells its observers the moment the desk token exists
(`BobDaemon._start_loopback_api`), so the panel never writes with none."""

import asyncio

import pytest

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
async def test_observers_hear_once_the_token_is_minted():
    d = BobDaemon()
    d._api = _Api()
    obs = _Observer(d)
    d._observers.append(obs)
    await d._start_loopback_api()
    assert obs.seen == ["minted"]


@pytest.mark.asyncio
async def test_a_failed_bind_announces_nothing(monkeypatch):
    """Another account holds the port: the panel is told not to connect, no
    token is announced, and the bind is tried until it takes."""
    monkeypatch.setattr(daemon_module, "API_RETRY_SECONDS", 0.001)
    d = BobDaemon()
    d._api = _Api(fail=True)
    obs = _Observer(d)
    d._observers.append(obs)
    await d._start_loopback_api()
    assert obs.seen == [] and "another account" in d.api_blocked()
    d._api.fail = False
    await asyncio.wait_for(d._api_retry_task, 1)
    assert d.api_blocked() == "" and d.desk_token() == "minted"
