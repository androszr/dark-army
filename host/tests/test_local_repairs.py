"""Repairs after the first review of the local model (`docs/local-model.md`):
`step_model` is the Mac's alone, a quiet live local row stays live, the
ledger has one lock, the tag shape refuses a trailing newline, a loaded model
is filtered like a listed one, the sealed `state` read carries the figures and
the panel's settings carry the helpers choice."""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

import pytest

from dark_army_daemon import dispatch, local_models, local_usage
from dark_army_daemon.api_server import ApiServer
from tests.test_local_launch import (CHOICE, TAG, _make, daemon)  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]


# --- 1: step_model is loopback-only -----------------------------------------


def test_the_door_payload_drops_step_model_on_both_writes():
    for action in ("board_update", "board_create"):
        out = ApiServer._door_payload(
            action, {"card_id": "c", "title": "t", "step_model": CHOICE},
            ApiServer.LAN_ACTIONS)
        assert "step_model" not in out and out["title"] == "t"
    # the loopback field list still carries it
    assert ApiServer(object())._board_fields({"step_model": CHOICE}) == {
        "step_model": CHOICE}


@pytest.mark.asyncio
@pytest.mark.parametrize("tuple_name", ["LAN_ACTIONS", "REMOTE_ACTIONS"])
@pytest.mark.parametrize("device", ["phone", "bot-device"])
@pytest.mark.parametrize("action", ["board_update", "board_reset",
                                    "board_reorder"])
async def test_a_sealed_board_write_leaves_step_model_unchanged(
        daemon, tmp_path, action, device, tuple_name):
    d, store = daemon
    goal = _make(store, tmp_path, kind="goal")
    store.update(goal["id"], {"step_model": CHOICE})
    srv = ApiServer(d)
    for value in ("", "local:other"):
        status, _c, body = await srv._sealed_run(
            "action", {"action": action, "card_id": goal["id"],
                       "step_model": value, "title": "renamed",
                       "column_name": "backlog", "position": 1},
            device, actions=getattr(srv, tuple_name), check_lease=False,
            record=False)
        assert store.get(goal["id"])["step_model"] == CHOICE, (status, body)


def test_the_door_payload_drops_step_model_for_every_action():
    for action in ("board_reset", "board_reorder", "anything_later"):
        out = ApiServer._door_payload(
            action, {"step_model": CHOICE, "x": 1}, ApiServer.LAN_ACTIONS)
        assert out == {"x": 1}


def test_a_save_runs_outside_the_ledger_lock(daemon):
    d, _ = daemon
    held = []
    real = local_usage.save

    def spy(path, state):
        # the ledger lock is free while the disk write runs
        got = d._local_lock().acquire(blocking=False)
        held.append(got)
        if got:
            d._local_lock().release()
        return real(path, state)

    local_usage.save = spy
    try:
        t = threading.Thread(target=d._local_save)
        t.start(); t.join()
    finally:
        local_usage.save = real
    assert held == [True]


# --- 2: a quiet live row is not an ended run ---------------------------------


def _row(alive):
    return {"session_id": "s1", "local_model": TAG, "alive": alive,
            "stop_failures": 0,
            "metrics": {"ctx_input_tokens": 5000, "ctx_output_tokens": 500,
                        "api_duration_ms": 10000, "duration_ms": 20000,
                        "local_model": TAG}}


def test_a_quiet_live_local_row_stays_live(daemon):
    d, _ = daemon
    d._observe_local_usage({"finished": [_row(True)]})
    entries = d._local_usage["entries"]
    assert [e["status"] for e in entries] == ["live"]
    # a real tombstone ends it, once
    d._observe_local_usage({"finished": [_row(False)]})
    assert [e["status"] for e in d._local_usage["entries"]] != ["live"]
    d._observe_local_usage({"finished": [_row(False)]})
    assert len(d._local_usage["entries"]) == 1


# --- 3: one lock over the ledger ---------------------------------------------


def test_a_helper_record_survives_an_observe_pass(daemon):
    d, _ = daemon
    d._record_local_helper("title", True, 2.0, TAG)
    d._observe_local_usage({"running": [_row(True)]})
    helpers = json.dumps(d._local_usage)
    entries = d._local_usage["entries"]
    assert "title" in helpers
    assert [e["kind"] for e in entries].count("helper") == 1
    assert len([e for e in entries if e["kind"] != "helper"]) == 1


def test_the_ledger_writers_share_one_reentrant_lock(daemon):
    d, _ = daemon
    lock = d._local_lock()
    assert lock is d._local_lock()
    with lock:
        with d._local_lock():
            pass
    errors = []

    def hammer(i):
        try:
            for _ in range(20):
                d._record_local_helper("title", True, 1.0, TAG)
                d._observe_local_usage({"running": [_row(True)]})
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=hammer, args=(i,)) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    entries = d._local_usage["entries"]
    # no lost update: every one of the 80 helper records is there
    assert len([e for e in entries if e["kind"] == "helper"]) == 80
    assert len([e for e in entries if e["kind"] != "helper"]) == 1


# --- 4: a trailing newline is not a tag --------------------------------------


@pytest.mark.parametrize("bad", [CHOICE + "\n", CHOICE + "\r\n"])
def test_a_tag_with_a_trailing_newline_is_refused(daemon, bad):
    d, store = daemon
    assert dispatch.local_tag(bad) == ""
    assert not local_usage.local_models.LOCAL_TAG_RE.fullmatch(TAG + "\n")
    d.set_helpers_local_model(bad)
    assert d._helpers_local_choice == ""
    card, _ = store.create({"title": "t", "project": "p", "root": "/x",
                            "prompt": "go", "tool": "claude",
                            "column_name": "backlog", "model": bad})
    assert card is None


# --- 5: loaded names are filtered like listed ones ---------------------------


def test_a_loaded_model_name_is_held_to_the_tag_rule():
    reading = local_models.parse_reading(
        {"version": "1"},
        {"models": [{"name": TAG, "capabilities": ["tools"]}]},
        {"models": [{"name": TAG}, {"name": "-x"}, {"name": "a b"},
                    {"name": "x\ny:z"}]})
    assert [m["name"] for m in reading["loaded"]] == [TAG]


def test_the_doc_names_the_api_key_helper_caveat():
    text = (ROOT / "docs" / "local-model.md").read_text()
    assert "apiKeyHelper" in text


# --- 6: the sealed state read carries all five figures -----------------------


@pytest.mark.asyncio
async def test_the_sealed_state_read_carries_the_figures(daemon):
    d, _ = daemon
    state = local_usage.empty()
    state, _, _ = local_usage.observe(state, [_row(True)], time.time())
    state, _, _ = local_usage.observe(state, [], time.time())
    d._local_usage = state
    srv = ApiServer(d)
    status, _c, body = await srv._sealed_run(
        "state", {}, "fixture", actions=srv.LAN_ACTIONS, check_lease=False,
        record=False)
    assert status == 200
    today = json.loads(body)["local_model"]["today"]
    for key in ("sessions", "tokens_in", "tokens_out", "tok_s", "saved_usd"):
        assert key in today, key
    assert today["sessions"] == 1


# --- 7: the panel's settings carry the helpers choice ------------------------


def test_the_settings_push_carries_helpers_local_model():
    text = (ROOT / "host" / "dark_army_menubar" / "app.py").read_text()
    assert re.search(r'"helpers_local_model":\s*str\(prefs\.get', text)
    push = text.split("settings={", 1)[1][:200]
    assert "**self._settings" in push
    swift = (ROOT / "panel" / "Sources" / "BobPanel" / "Settings.swift").read_text()
    assert 'raw["helpers_local_model"]' in swift
