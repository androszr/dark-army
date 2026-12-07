"""Two usage rings when two Claude accounts are connected.

plans/2026-12-06-two-claude-account-rings.md. `/api/usage` carries one set
of bars per account — Main's first, labelled only once another account is
present, every other account's last — and never an email or a folder: the
door is read on loopback, on the LAN and through the relay. The menu bar's
limits worker works out the second account's ring and every account's email
from the same readings, and the email reaches the panel on its stdin alone.
"""
import json
from types import SimpleNamespace

import pytest

from dark_army_daemon import api_server, limits

NOW = 1_800_000_000.0

MAIN_EMAIL = "main.person@example.com"
WORK_EMAIL = "work.person@example.org"


def _reading(five, seven=None, resets=NOW + 3600):
    out = {"five_hour_pct": five, "five_hour_resets_at": resets,
           "received_at": NOW - 30, "source": "live", "seen_at": NOW - 60}
    if seven is not None:
        out.update(seven_day_pct=seven, seven_day_resets_at=NOW + 86400)
    return out


@pytest.fixture
def homes(tmp_path, monkeypatch):
    """Main's `.claude.json` and the Work folder's, each naming an email."""
    main = tmp_path / "claude.json"
    main.write_text(json.dumps({"oauthAccount": {"emailAddress": MAIN_EMAIL}}))
    work = tmp_path / "work"
    work.mkdir()
    (work / ".claude.json").write_text(
        json.dumps({"oauthAccount": {"emailAddress": WORK_EMAIL}}))
    monkeypatch.setattr(limits, "CLAUDE_CONFIG_PATH", main)
    monkeypatch.setattr(limits, "CLAUDE_LIMITS_CACHE_PATH", tmp_path / "none.json")
    return SimpleNamespace(main=main, work=work)


def _daemon(homes, *, enabled=True, readings=None):
    accounts = [{"id": "ab12", "label": "Work", "config_dir": str(homes.work),
                 "managed": True}]
    if readings is None:
        readings = {"main": _reading(18.0, 42.0),
                    "ab12": _reading(61.0, 7.0)}
    return SimpleNamespace(
        _history=None,
        launch_accounts_enabled=enabled,
        launch_accounts=accounts,
        launch_account_readings=lambda now=None: dict(readings),
        codex_usage_snapshot=lambda: {"available": False, "bars": []},
    )


@pytest.fixture
def report(monkeypatch):
    monkeypatch.setattr(api_server.time, "time", lambda: NOW)
    monkeypatch.setattr(api_server.grok_billing, "get_snapshot",
                        lambda: {"percent": 30.0, "resets_at": NOW + 9000})
    # No real Codex journals are read: the spenders group is not this test's.
    monkeypatch.setattr(api_server.codex_spenders, "reader", SimpleNamespace(
        snapshot=lambda key, bars: {"provider": "codex", "available": False,
                                    "models": []}))

    async def run(daemon):
        server = api_server.ApiServer(daemon)
        server._agents = {"running": [
            {"provider": "claude", "metrics": {
                "five_hour_pct": 18.0, "five_hour_resets_at": NOW + 3600,
                "seven_day_pct": 42.0, "seven_day_resets_at": NOW + 86400,
                "received_at": NOW - 10}}],
            "sleeping": [], "waiting": []}
        status, _, body = await server._usage_report_for("")
        assert status == 200
        return body
    return run


@pytest.mark.asyncio
async def test_main_bars_come_first_and_the_other_account_last(homes, report):
    data = json.loads(await report(_daemon(homes)))
    bars = data["limits"]["bars"]
    assert [(b.get("provider", "claude"), b.get("account"), b["kind"])
            for b in bars] == [
        ("claude", "main", "session"), ("claude", "main", "weekly_all"),
        ("grok", None, "grok_weekly"),
        ("claude", "ab12", "session"), ("claude", "ab12", "weekly_all")]
    assert bars[0]["account_label"] == "Main"
    assert bars[0]["title"] == "Current session"
    assert bars[3]["account_label"] == "Work"
    assert bars[3]["title"] == "Current session · Work"
    assert bars[3]["percent"] == 61.0


@pytest.mark.asyncio
async def test_dashboard_gets_one_session_bar_per_account(homes, report):
    """The success criterion: both Dashboards draw a ring or chip per bar,
    so two connected accounts are two `session` bars, each its own."""
    bars = json.loads(await report(_daemon(homes)))["limits"]["bars"]
    sessions = [b for b in bars if b["kind"] == "session"]
    assert [b["account"] for b in sessions] == ["main", "ab12"]
    ids = [f"{b.get('provider', 'claude')}:{b.get('account', '')}:"
           f"{b['kind']}:{b['title']}" for b in bars]
    assert len(set(ids)) == len(ids)
    # An older client keys on provider:kind:title alone — still unique.
    old = [f"{b.get('provider', 'claude')}:{b['kind']}:{b['title']}" for b in bars]
    assert len(set(old)) == len(old)


@pytest.mark.asyncio
async def test_the_door_carries_no_email_and_no_folder(homes, report):
    body = await report(_daemon(homes))
    text = body.decode()
    assert MAIN_EMAIL not in text and WORK_EMAIL not in text
    assert "@" not in text
    assert str(homes.work) not in text and "config_dir" not in text


@pytest.mark.asyncio
async def test_switched_off_the_body_is_a_single_accounts(homes, report):
    off = json.loads(await report(_daemon(homes, enabled=False)))
    alone = _daemon(homes)
    alone.launch_accounts = []
    empty = json.loads(await report(alone))
    assert off == empty
    assert "account" not in json.dumps(off["limits"])


@pytest.mark.asyncio
async def test_an_account_with_no_reading_adds_nothing(homes, report):
    quiet = json.loads(await report(_daemon(
        homes, readings={"main": _reading(18.0), "ab12": {"seen_at": None}})))
    alone = _daemon(homes)
    alone.launch_accounts = []
    assert quiet == json.loads(await report(alone))


@pytest.mark.asyncio
async def test_a_failing_reading_degrades_to_mains_bars(homes, report, caplog):
    daemon = _daemon(homes)

    def boom(now=None):
        raise RuntimeError("no")

    daemon.launch_account_readings = boom
    data = json.loads(await report(daemon))
    assert {b.get("account") for b in data["limits"]["bars"]} == {None}


# --- the menu bar's limits worker -------------------------------------------


def _worker_app(homes, readings, *, enabled=True):
    from dark_army_menubar.app import BobCompanionApp
    app = object.__new__(BobCompanionApp)
    app._settings = {}
    app._daemon = _daemon(homes, enabled=enabled, readings=readings)
    return app


def test_the_worker_rings_the_first_account_with_a_reading(homes):
    app = _worker_app(homes, {"main": _reading(18.0), "ab12": _reading(61.0)})
    facts = app._account_ring_facts(app._daemon.launch_account_readings(), NOW)
    ring = facts["ring"]
    assert ring["id"] == "ab12" and ring["label"] == "Work"
    assert ring["usage"] == "61%" and ring["percent"] == 61.0
    assert ring["email"] == WORK_EMAIL
    assert facts["emails"] == {"main": MAIN_EMAIL, "ab12": WORK_EMAIL}
    assert facts["spoken"] == (("Work", WORK_EMAIL, "61%"),)


def test_the_worker_reads_nothing_while_switched_off(homes, monkeypatch):
    opened = []
    monkeypatch.setattr(limits, "account_email_for",
                        lambda path: opened.append(path) or "x@y.z")
    app = _worker_app(homes, {"ab12": _reading(61.0)}, enabled=False)
    facts = app._account_ring_facts(app._daemon.launch_account_readings(), NOW)
    assert facts == {"ring": None, "spoken": (), "emails": {}}
    assert opened == []


def test_the_worker_has_no_ring_without_a_reading(homes):
    app = _worker_app(homes, {"main": _reading(18.0), "ab12": {"seen_at": None}})
    facts = app._account_ring_facts(app._daemon.launch_account_readings(), NOW)
    assert facts["ring"] is None and facts["spoken"] == ()
