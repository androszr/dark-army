"""The sealed `history_insights` read: the phone's History insights.

Loopback `GET /api/history-insights` (token-gated, carries each finding's
cards for the Mac), the sealed kind at home and away (a **closed** projection:
no card, no project folder, no title) and the plaintext LAN refusal.
`docs/sealed-reads-contract.md`, *`history_insights` is a sealed read*.
"""
from __future__ import annotations

import copy
import json
import time

import pytest

from dark_army_daemon import devices, insights, relay
from dark_army_daemon import api_server as api_mod
from dark_army_daemon.api_server import (
    HISTORY_INSIGHTS_BODY_KEYS, HISTORY_INSIGHTS_CHART_KEYS,
    HISTORY_INSIGHTS_FINDING_KEYS, HISTORY_INSIGHTS_MARKER_KEYS, ApiServer,
)
from dark_army_daemon.daemon import BobDaemon
from tests.test_home_seal import (  # noqa: F401 — fixtures, used by name
    server, ledger, machine, attach_dir, _no_fleet_snapshot,
    pair_plain, inner, fetch,
)
from tests.test_insights import NOW, board_card, facts, many, ts, turns_with, tok


def _report():
    now = time.time()
    f = facts(many(8, work=16 * 60, review=36_000, day=2))
    return insights.compose(
        facts=f, prior_facts=facts(many(4, day=40)),
        turns=turns_with(tokens=[tok("claude-opus", 300_000, "c2-0-s0")],
                         kept="2026-12-01"),
        board_cards=[board_card(1, title="Secret plan", root="/Users/me/secret")],
        releases=[{"ts": ts(3), "label": "v0.7.0", "project": "secret-project"}],
        range_key="30d", days=30, root="", scope_name="All projects", now=NOW)


@pytest.fixture
def stub(server):
    api, daemon, port = server
    calls = []
    fixture = {"report": _report()}

    async def insights_report(range_key, root="", board_cards=None):
        calls.append((range_key, root, board_cards))
        return copy.deepcopy(fixture["report"])

    daemon.insights_report = insights_report
    api._board = {"cards": [{
        "id": "b1", "title": "Secret plan", "column_name": "done",
        "root": "/Users/me/secret", "worktree_branch": "card/b1",
        "review_merge_offered": True, "review_merge_running": False,
        "prompt": "never copied"}]}
    return api, daemon, port, calls, fixture


def _all_strings(value, out=None):
    out = [] if out is None else out
    if isinstance(value, dict):
        for v in value.values():
            _all_strings(v, out)
    elif isinstance(value, list):
        for v in value:
            _all_strings(v, out)
    elif isinstance(value, str):
        out.append(value)
    return out


@pytest.mark.asyncio
async def test_loopback_needs_the_token_and_a_known_range(stub):
    api, _daemon, _port, calls, _ = stub
    status, out = await fetch("/api/history-insights", port=api._port)
    assert status == 403 and json.loads(out) == {"error": "forbidden"}
    headers = {"X-Bob-Token": api.token}
    status, out = await fetch("/api/history-insights?range=5y", port=api._port,
                              headers=headers)
    assert status == 400 and json.loads(out) == {"error": "unknown range"}
    status, out = await fetch("/api/history-insights?range=30d&root=" + "x" * 1025,
                              port=api._port, headers=headers)
    assert status == 400
    assert calls == []


@pytest.mark.asyncio
async def test_loopback_answers_with_the_findings_cards(stub):
    api, _daemon, _port, calls, _ = stub
    status, out = await fetch("/api/history-insights?range=90d", port=api._port,
                              headers={"X-Bob-Token": api.token})
    assert status == 200
    body = json.loads(out)
    assert body["findings"][0]["cards"][0]["card_id"] == "b1"
    assert calls[0][0] == "90d" and calls[0][1] == ""
    # The board cards handed over are a copy of a few fields only.
    assert calls[0][2][0] == {
        "id": "b1", "title": "Secret plan", "column": "done",
        "root": "/Users/me/secret", "worktree_branch": "card/b1",
        "review_merge_offered": True, "review_merge_running": False}


@pytest.mark.asyncio
async def test_projection_is_closed_and_carries_the_picture(stub):
    api = stub[0]
    status, _ctype, raw = await api._history_insights_for({"range": "30d"})
    assert status == 200
    body = json.loads(raw)
    assert set(body) <= set(HISTORY_INSIGHTS_BODY_KEYS)
    assert body["headline"] and len(body["figures"]) == 3
    assert set(body["chart"]) <= set(HISTORY_INSIGHTS_CHART_KEYS)
    for marker in body["chart"]["markers"]:
        assert set(marker) <= set(HISTORY_INSIGHTS_MARKER_KEYS)
    assert body["chart"]["markers"], "the release marker was dropped"
    finding = body["findings"][0]
    assert set(finding) <= set(HISTORY_INSIGHTS_FINDING_KEYS)
    assert finding["kind"] == "unmerged"
    assert finding["verb"] == "open_board" and finding["verb_label"] == "Open the board"
    text = raw.decode()
    for needle in ("Secret plan", "/Users/me/secret", "secret-project", "card_id",
                   '"cards"', '"project"', '"title": "Secret'):
        assert needle not in text
    assert not [s for s in _all_strings(body) if "/" in s]
    assert "title" not in finding or finding["title"] == "1 finished card is not merged"


@pytest.mark.asyncio
async def test_other_verbs_read_as_text_on_the_phone(stub):
    api, _daemon, _port, _calls, fixture = stub
    fixture["report"]["findings"].append({
        "kind": "second_runs", "tone": "red", "title": "x", "detail": "y",
        "verb": "show_cards", "verb_label": "Show the 3 cards", "count": 3,
        "cards": [{"card_id": "z", "title": "t", "on_board": False}]})
    _s, _c, raw = await api._history_insights_for({})
    findings = json.loads(raw)["findings"]
    assert len(findings) >= 2
    assert {(f["verb"], f["verb_label"]) for f in findings[1:]} == {("", "")}


@pytest.mark.asyncio
async def test_the_body_cannot_choose_a_root_or_an_unknown_range(stub):
    api, _daemon, _port, calls, _ = stub
    await api._history_insights_for({"range": "7d", "root": "/Users/me/secret"})
    await api._history_insights_for({"range": "forever"})
    await api._history_insights_for({"range": []})
    await api._history_insights_for({"range": {}})
    await api._history_insights_for(None)
    assert [(c[0], c[1]) for c in calls] == [("7d", ""), ("30d", ""), ("30d", ""),
                                             ("30d", ""), ("30d", "")]


@pytest.mark.asyncio
async def test_an_unavailable_answer_is_carried_as_such(stub):
    api, _daemon, _port, _calls, fixture = stub
    fixture["report"] = {"available": False, "reason": "the board is not open"}
    _s, _c, raw = await api._history_insights_for({})
    assert json.loads(raw) == {"available": False, "range": "30d",
                               "reason": "the board is not open"}
    api._daemon.insights_report = None
    _s, _c, raw = await api._history_insights_for({})
    assert json.loads(raw)["available"] is False


@pytest.mark.asyncio
async def test_a_page_over_64k_sets_truncated(stub):
    api, _daemon, _port, _calls, fixture = stub
    fixture["report"]["tokens"]["days"] = [
        {"day": f"2026-01-{i % 28 + 1:02d}", "label": "x" * 40, "tokens_k": i,
         "text": "y" * 40} for i in range(1500)]
    _s, _c, raw = await api._history_insights_for({})
    body = json.loads(raw)
    assert len(raw) <= 64 * 1024
    assert body["truncated"] is True and body["tokens"]["days"] == []


@pytest.mark.asyncio
async def test_the_sealed_kind_is_served_at_home_and_away(stub, monkeypatch):
    api, daemon, port, calls, _ = stub
    recorded = []
    daemon.record_remote_action = lambda *a: recorded.append(a)
    phone = await pair_plain(port)
    did = devices.device_for_home_channel(
        relay.channel_id(phone["key"], ns=relay.HOME))
    monkeypatch.setattr(relay, "lease_valid", lambda _: False)
    status, home = await inner(port, phone["key"], "history_insights",
                               {"range": "7d"}, 1)
    assert status == 200
    status, _ctype, away = await api._remote_run("history_insights", {"range": "7d"}, did)
    assert status == 200
    assert home == away.decode()
    assert json.loads(home)["available"] is True
    assert calls and all(c[0] == "7d" and c[1] == "" for c in calls)
    assert recorded == []


def test_the_read_is_on_neither_action_tuple_and_is_dispatched_twice():
    assert not {"history_insights"} & (set(ApiServer.LAN_ACTIONS) | set(ApiServer.REMOTE_ACTIONS))
    source = open(api_mod.__file__).read()
    assert source.count('"history_insights"') >= 2


@pytest.mark.asyncio
async def test_the_lan_door_refuses_the_plain_address_and_records_it(stub):
    _api, daemon, port, calls, _ = stub
    seen = []
    orig = _api._record_access
    _api._record_access = lambda *a, **k: (seen.append(a), orig(*a, **k))[1]
    status, out = await fetch("/api/history-insights", port=port)
    assert status == 426
    assert json.loads(out)["error"] == api_mod.HOME_UPDATE_REFUSAL
    assert any(a[0] == "lan" and a[2] == "plaintext" for a in seen)
    assert calls == []


def test_the_marker_rides_the_pipeline_flags():
    assert BobDaemon()._pipeline_writable()["history_insights_supported"] is True


@pytest.mark.asyncio
async def test_card_flow_is_a_closed_sealed_read_on_both_doors(stub, monkeypatch):
    api, daemon, port, _calls, _ = stub
    asked = []
    lane = {key: "" for key in api_mod.CARD_FLOW_LANE_KEYS}
    lane.update(id="c1", past=[{"column": "build", "seconds": 9, "root": "/Users/me/x"}],
                skipped=["check"], session_id="s-secret", root="/Users/me/x")

    async def card_flow_report(projects):
        asked.append(projects)
        return {**{key: 0 for key in api_mod.CARD_FLOW_BODY_KEYS},
                "available": True, "reason": "", "path": "/Users/me/x",
                "say": {"tone": "calm", "line": "1", "lane": "", "root": "/x"},
                "columns": [{"id": "start", "name": "Start", "short": "Start",
                             "half": 0, "root": "/x"}],
                "waiting": {"count": 0, "more": 0, "oldest": 0, "line": ""},
                "since_start": {key: 1 for key in api_mod.CARD_FLOW_SINCE_KEYS},
                "lanes": [dict(lane) for _ in range(60)] if projects == ["big"]
                else [lane]}

    daemon.card_flow_report = card_flow_report
    phone = await pair_plain(port)
    did = devices.device_for_home_channel(
        relay.channel_id(phone["key"], ns=relay.HOME))
    monkeypatch.setattr(relay, "lease_valid", lambda _: False)
    status, home = await inner(port, phone["key"], "card_flow",
                               {"projects": ["a", "b"]}, 1)
    assert status == 200
    status, _ctype, away = await api._remote_run(
        "card_flow", {"projects": ["a", "b"]}, did)
    assert status == 200 and home == away.decode()
    assert asked == [["a", "b"], ["a", "b"]]
    body = json.loads(home)
    assert set(body) == set(api_mod.CARD_FLOW_BODY_KEYS)
    assert set(body["lanes"][0]) == set(api_mod.CARD_FLOW_LANE_KEYS)
    assert set(body["lanes"][0]["past"][0]) == set(api_mod.CARD_FLOW_PAST_KEYS)
    assert "/Users/me" not in home and "s-secret" not in home

    status, out = await fetch("/api/flow?projects=a,b", port=api._port,
                              headers={"X-Bob-Token": api.token})
    assert status == 200 and json.loads(out) == body
    status, _out = await fetch("/api/flow", port=api._port)
    assert status == 403
    lane["title"] = "x" * 3000
    _s, _c, raw = await api._card_flow_for({"projects": ["big"]})
    big = json.loads(raw)
    assert len(raw) <= api_mod.CARD_FLOW_MAX_BYTES and big["truncated"] is True
    assert 0 < len(big["lanes"]) < 60 and big["more"] == 60 - len(big["lanes"])

    assert not {"card_flow"} & (set(ApiServer.LAN_ACTIONS) | set(ApiServer.REMOTE_ACTIONS))
    status, out = await fetch("/api/flow", port=port)
    assert status == 426
    assert json.loads(out)["error"] == api_mod.HOME_UPDATE_REFUSAL
    assert BobDaemon()._pipeline_writable()["card_flow_supported"] is True
