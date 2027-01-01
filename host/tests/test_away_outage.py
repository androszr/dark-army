"""A broken away link is published for the panel after five minutes."""

import asyncio
import json
import time

import pytest

from dark_army_daemon import (away_outage, devices, paths, relay,
                              relay_client)
from dark_army_daemon.daemon import BobDaemon


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(BobDaemon, "_schedule_agents_push", lambda self: None)
    relay.reset()
    yield
    relay.reset()


class _Connector:
    def __init__(self):
        self.health = {}
        self.stopped = False

    def health_snapshot(self):
        return dict(self.health)

    async def stop(self):
        self.stopped = True


class _Api:
    def __init__(self):
        self.broadcasts = 0
        self.lan_listening = False
        self._lan_port = None

    def _broadcast(self):
        self.broadcasts += 1


class _Observer:
    def __init__(self):
        self.rows = []

    def on_alerts(self, rows):
        self.rows.extend(rows)


class _Tracker:
    def __init__(self):
        self.events = []

    def track(self, event, props=None, **_kw):
        self.events.append((event, dict(props or {})))
        return True


def _failing(seconds, status=0):
    return {"state": "failing", "status": status, "failures": 9,
            "failing_for": float(seconds), "last_ok_at": 0.0}


@pytest.fixture
def daemon(monkeypatch):
    d = BobDaemon()
    d._api = _Api()
    d._relay_connector = _Connector()
    d.remote_access_enabled = True
    d.tracker = _Tracker()
    monkeypatch.setattr(d, "analytics", lambda: d.tracker)
    d.observer = _Observer()
    d._observers = [d.observer]
    return d


def test_299_seconds_of_failure_shows_nothing():
    assert away_outage.judge(_failing(299.0), 1000.0) is None


def test_300_seconds_raises_with_the_moment_it_started():
    verdict = away_outage.judge(_failing(300.0), 1000.0)
    assert verdict["reason"] == "no_answer"
    assert verdict["since"] == 700.0
    assert "cannot reach this Mac away from home" in verdict["line"]
    assert verdict["line"].endswith(".")


def test_each_reason_has_its_own_sentence():
    healths = [{**_failing(600, status), "state": state} for state, status in (
        ("failing", 401), ("failing", 503), ("no-pass", 0),
        ("unconfigured", 0), ("bad-address", 0))]
    verdicts = [away_outage.judge(health, 1000.0) for health in healths]
    assert [v["reason"] for v in verdicts] == [
        "refused", "error", "no_pass", "unconfigured", "bad_address"]
    assert all(v["line"].endswith(".") for v in verdicts)


def test_a_live_socket_lane_means_only_the_notifications_are_lost():
    verdict = away_outage.judge(_failing(600), 1000.0, socket_ok=True)
    assert "notifications are not reaching" in verdict["line"]
    assert "cannot reach this Mac" not in verdict["line"]


def test_a_healthy_or_absent_link_is_nothing():
    assert away_outage.judge({}, 1.0) is None
    assert away_outage.judge({"state": "ok", "failing_for": 0.0}, 1.0) is None


def test_five_minutes_of_failure_is_published_for_the_panel(daemon):
    daemon._relay_connector.health = _failing(299)
    daemon._on_relay_tick()
    assert "away_outage" not in daemon.devices_snapshot()
    daemon._relay_connector.health = _failing(301)
    daemon._on_relay_tick()
    published = daemon.devices_snapshot()["away_outage"]
    assert set(published) == {"reason", "line", "since"}
    assert published["reason"] == "no_answer"
    assert abs(published["since"] - (time.time() - 301)) < 5


def test_a_flap_under_the_threshold_says_nothing(daemon):
    for health in (_failing(200), {"state": "ok"}, _failing(120)):
        daemon._relay_connector.health = health
        daemon._on_relay_tick()
    assert daemon._api.broadcasts == 0
    assert daemon.observer.rows == []


def test_one_broadcast_and_one_notice_per_outage_and_since_holds(daemon):
    daemon._relay_connector.health = _failing(301)
    daemon._on_relay_tick()
    since = daemon.devices_snapshot()["away_outage"]["since"]
    for seconds in (306, 311, 316):
        daemon._relay_connector.health = _failing(seconds)
        daemon._on_relay_tick()
    assert daemon._api.broadcasts == 1
    assert daemon.devices_snapshot()["away_outage"]["since"] == since
    assert [r["id"] for r in daemon.observer.rows] == ["away-link"]
    assert daemon.observer.rows[0]["kind"] == "notice"


def test_a_change_of_reason_keeps_the_line_and_its_since(daemon):
    daemon._relay_connector.health = _failing(301)
    daemon._on_relay_tick()
    since = daemon.devices_snapshot()["away_outage"]["since"]
    daemon._relay_connector.health = {**_failing(2), "state": "no-pass"}
    daemon._on_relay_tick()
    now = daemon.devices_snapshot()["away_outage"]
    assert now["reason"] == "no_pass" and now["since"] == since
    assert daemon._api.broadcasts == 2
    assert len(daemon.observer.rows) == 1


def test_recovery_clears_and_counts_the_outage(daemon):
    daemon._relay_connector.health = _failing(301)
    daemon._on_relay_tick()
    daemon._relay_connector.health = {"state": "ok"}
    daemon._on_relay_tick()
    assert "away_outage" not in daemon.devices_snapshot()
    names = [e for e, _ in daemon.tracker.events]
    assert names == ["away_outage_raised", "away_outage_cleared"]
    assert daemon.tracker.events[0][1] == {"reason": "no_answer",
                                           "notice": True}
    assert daemon.tracker.events[1][1]["duration_seconds"] >= 300


def test_stopping_the_connector_clears_the_outage(daemon):
    daemon._relay_connector.health = _failing(301)
    daemon._on_relay_tick()
    asyncio.run(daemon._stop_relay_connector())
    assert daemon._away_outage is None
    daemon.remote_access_enabled = False
    daemon._on_relay_tick()
    assert "away_outage" not in daemon.devices_snapshot()


def test_the_notice_waits_while_the_mac_is_offline(daemon):
    daemon._vitals = {"available": True, "online": False}
    daemon._relay_connector.health = _failing(301)
    daemon._on_relay_tick()
    assert daemon.observer.rows == []
    assert "away_outage" in daemon.devices_snapshot()
    daemon._vitals = {"available": True, "online": True}
    daemon._on_relay_tick()
    assert daemon.observer.rows == []  # the link gets its chance to answer
    daemon._away_offline_at -= away_outage.NOTICE_SETTLE_SECONDS
    daemon._on_relay_tick()
    daemon._on_relay_tick()
    assert len(daemon.observer.rows) == 1


def test_an_outage_raised_just_after_the_mac_is_back_waits_too(daemon):
    daemon._vitals = {"available": True, "online": False}
    daemon._relay_connector.health = _failing(295)
    daemon._on_relay_tick()
    daemon._vitals = {"available": True, "online": True}
    daemon._relay_connector.health = _failing(301)
    daemon._on_relay_tick()
    assert "away_outage" in daemon.devices_snapshot()
    assert daemon.observer.rows == []


def test_an_outage_that_was_only_this_mac_offline_sends_no_notice(daemon):
    daemon._vitals = {"available": True, "online": False}
    daemon._relay_connector.health = _failing(301)
    daemon._on_relay_tick()
    daemon._vitals = {"available": True, "online": True}
    daemon._on_relay_tick()
    daemon._relay_connector.health = {"state": "ok"}
    daemon._on_relay_tick()
    assert daemon.observer.rows == []
    assert "away_outage" not in daemon.devices_snapshot()


def test_the_notice_never_reaches_the_phone_leg(daemon, monkeypatch):
    reached = []
    monkeypatch.setattr(daemon, "_start_phone_leg",
                        lambda *a, **kw: reached.append(a))
    daemon._relay_connector.health = _failing(301)
    daemon._on_relay_tick()
    assert daemon.observer.rows and not reached
    assert daemon._undelivered == []


def _pair(*ids):
    devices.save({"version": devices.LEDGER_VERSION,
                  "devices": [{"id": i, "digest": "d"} for i in ids]})


def test_the_orphan_sweep_keeps_paired_phones_and_the_bot():
    for did in ("phone", "bot", "dev-1"):
        relay.create_channel(did)
    assert relay.drop_orphan_channels(["phone", "bot"]) == 1
    assert set(relay.load()["channels"]) == {"phone", "bot"}


def test_the_orphan_sweep_does_nothing_on_an_empty_paired_list():
    relay.create_channel("phone")
    assert relay.drop_orphan_channels([]) == 0
    assert set(relay.load()["channels"]) == {"phone"}


def test_starting_the_connector_sweeps_and_hangs_the_tick(daemon, monkeypatch):
    class _Fake(_Connector):
        on_tick = None

        def start(self):
            pass

    daemon._relay_connector = _Fake()
    _pair("phone")
    for did in ("phone", "dev-1"):
        relay.create_channel(did)
    daemon._start_relay_connector()
    assert set(relay.load()["channels"]) == {"phone"}
    assert daemon._relay_connector.on_tick == daemon._on_relay_tick


def test_a_refused_address_is_counted_without_the_address(daemon):
    relay.set_refusal_reporter(daemon._on_relay_address_refused)
    try:
        paths.RELAY_PATH.write_text(json.dumps(
            {"url": "ftp://somewhere.invalid", "channels": {}}))
        relay.invalidate()
        relay.load()
        relay.invalidate()
        relay.load()
    finally:
        relay.set_refusal_reporter(None)
    assert daemon.tracker.events == [("relay_address_refused", {
        "lane": "mailbox", "where": "load", "kept": "none"})]
