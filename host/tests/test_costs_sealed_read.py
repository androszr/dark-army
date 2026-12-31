"""The `costs` read: loopback `GET /api/costs`, the sealed kind `costs` at home
and away (a **closed** projection: no session id, folder or account) and the
plaintext LAN refusal. `docs/sealed-reads-contract.md`, *`costs` is a sealed
read*.
"""
from __future__ import annotations

import copy
import json

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import devices, relay
from dark_army_daemon.api_server import (
    COSTS_BODY_KEYS, COSTS_HELPER_KEYS, COSTS_ITEM_KEYS, COSTS_ROLE_KEYS,
    COSTS_STEP_KEYS, ApiServer,
)
from dark_army_daemon.daemon import BobDaemon
from tests.test_home_seal import (  # noqa: F401 — fixtures, used by name
    server, ledger, machine, attach_dir, _no_fleet_snapshot,
    pair_plain, inner, fetch,
)
from tests.xcode_project import member_problems

SECRETS = ("/Users/me/secret", "sess-4242", "work-account", "helper-id-77")


def _tree(items: int = 2) -> dict:
    """A report as the daemon composes it, with things planted at every depth
    that must never leave."""
    planted = {"session_id": "sess-4242", "cwd": "/Users/me/secret",
               "account": "work-account", "helper_id": "helper-id-77"}
    item = {"kind": "card", "card_id": "c1", "title": "Show the costs",
            "usd": 1.0, "turns": 3,
            "steps": [{"key": "building", "name": "Building", "usd": 1.0,
                       **planted}],
            "helpers": [{"name": "", "count": 1, "usd": 1.0,
                         "dearest_usd": 1.0, **planted}], **planted}
    rows = [dict(copy.deepcopy(item), card_id=f"c{i}", title="t" * 80)
            for i in range(items)]
    return {"available": True, "range": "today", "as_of": 1.0,
            "counting": False, "total_usd": float(items), "turns": 3 * items,
            "unpriced_turns": 0, "split_unknown_turns": 0, "codex_turns": 0,
            "roles": [{"key": "build", "name": "Building cards",
                       "usd": float(items), "turns": 3 * items,
                       "items": rows, **planted}], **planted}


@pytest.fixture
def stub(server):
    api, daemon, port = server
    calls = []
    fixture = {"report": _tree()}

    async def costs_report(range_key):
        calls.append(range_key)
        return copy.deepcopy(fixture["report"])

    daemon.costs_report = costs_report
    return api, daemon, port, calls, fixture


@pytest.mark.asyncio
async def test_three_doors_give_the_same_bytes(stub, monkeypatch):
    api, daemon, port, calls, _ = stub
    recorded = []
    daemon.record_remote_action = lambda *a: recorded.append(a)
    status, out = await fetch("/api/costs?range=7d", port=api._port)
    assert status == 403 and calls == []
    status, desk = await fetch("/api/costs?range=7d", port=api._port,
                               headers={"X-Bob-Token": api.token})
    assert status == 200
    phone = await pair_plain(port)
    did = devices.device_for_home_channel(
        relay.channel_id(phone["key"], ns=relay.HOME))
    monkeypatch.setattr(relay, "lease_valid", lambda _: False)
    status, home = await inner(port, phone["key"], "costs", {"range": "7d"}, 1)
    assert status == 200
    status, _ctype, away = await api._remote_run("costs", {"range": "7d"}, did)
    assert status == 200
    assert desk.decode() == home == away.decode()
    assert calls == ["7d", "7d", "7d"]
    assert recorded == []
    await api._costs_for({"range": "forever"})
    await api._costs_for({"range": []})
    await api._costs_for(None)
    assert calls[3:] == ["today"] * 3
    # The plain LAN address refuses and records it.
    calls.clear()
    seen = []
    orig = api._record_access
    api._record_access = lambda *a, **k: (seen.append(a), orig(*a, **k))[1]
    status, out = await fetch("/api/costs?range=today", port=port)
    assert status == 426
    assert json.loads(out)["error"] == api_mod.HOME_UPDATE_REFUSAL
    assert any(a[0] == "lan" and a[2] == "plaintext" for a in seen)
    assert calls == []
    # A read: on neither action list, and the Mac says it serves it.
    assert not {"costs"} & (set(ApiServer.LAN_ACTIONS)
                            | set(ApiServer.REMOTE_ACTIONS))
    assert BobDaemon()._pipeline_writable()["costs_supported"] is True
    # And the phone project compiles the new files.
    assert member_problems({
        "BobPhone/CostBreakdown.swift": frozenset({"BobPhone"}),
        "BobPhone/CostsView.swift": frozenset({"BobPhone"}),
        "BobPhoneTests/CostsTests.swift": frozenset({"BobPhoneTests"}),
    }) == []


@pytest.mark.asyncio
async def test_keys_are_closed_at_every_depth(stub):
    api = stub[0]
    _s, _c, raw = await api._costs_for({"range": "today"})
    body = json.loads(raw)
    assert set(body) <= set(COSTS_BODY_KEYS)
    roles = body["roles"]
    items = [item for role in roles for item in role["items"]]
    assert {k for role in roles for k in role} <= set(COSTS_ROLE_KEYS)
    assert {k for item in items for k in item} <= set(COSTS_ITEM_KEYS)
    assert {k for i in items for s in i["steps"] for k in s} <= set(COSTS_STEP_KEYS)
    assert {k for i in items for h in i["helpers"] for k in h} <= set(COSTS_HELPER_KEYS)
    text = raw.decode()
    planted = SECRETS + ("session_id", "cwd", "account", "helper_id")
    assert [needle for needle in planted if needle in text] == []
    # Over 64 KB rows fold into `more` and the sums hold.
    fixture = stub[4]
    fixture["report"] = _tree(items=400)
    _s, _c, raw = await api._costs_for({})
    assert len(raw) <= 64 * 1024
    role = json.loads(raw)["roles"][0]
    assert role["items"][-1]["kind"] == "more"
    assert sum(round(i["usd"] * 100) for i in role["items"]) == 40000
    assert sum(i["turns"] for i in role["items"]) == 1200
