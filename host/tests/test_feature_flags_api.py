# host/tests/test_feature_flags_api.py
"""Feature flags over the loopback API: the `flags` section, the two write
verbs (desk token, panel only), the revision guard, `GET /api/flags` and the
restart seam. The `server` fixture is `test_api_server.py`'s."""

import json
import subprocess

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import devices, enrollment, paths
from dark_army_daemon import feature_flags as ff
from dark_army_daemon.daemon import BobDaemon
from tests.test_api_server import (  # noqa: F401  (fixtures are used by name)
    _no_fleet_snapshot, _post, brisk_floor, fetch, server, token_path)

ROOT = "/work/alpha"


@pytest.fixture
def flags_env(tmp_path, monkeypatch):
    path = tmp_path / "feature-flags.json"
    monkeypatch.setattr(paths, "FEATURE_FLAGS_PATH", path)
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {ROOT})
    monkeypatch.setattr(devices, "paired",
                        lambda: [{"id": "dev1", "name": "Rob's iPhone"}])
    ff.reset()
    yield path
    ff.reset()


def _flag(**over):
    base = {"action": "flag_save", "key": "try-me", "enabled": "true",
            "projects": ROOT, "audiences": "mac", "description": "d",
            "location": "a.py:f", "from_version": "", "from_commit": ""}
    base.update(over)
    return base


async def _save(srv, **over):
    status, body = await _post(_flag(**over), srv.token)
    return status, json.loads(body)


async def _flags(srv):
    status, body = await fetch("/api/state")
    assert status == 200
    return json.loads(body)["flags"]


@pytest.mark.asyncio
async def test_the_section_is_stated_and_is_an_omittable_section(
        flags_env, server):
    srv, _ = server
    sec = await _flags(srv)
    assert sec["available"] is True and sec["flags"] == []
    assert "flags" in api_mod._OMITTABLE_SECTIONS
    assert "flags" not in api_mod._LOOPBACK_ONLY_SECTIONS


@pytest.mark.asyncio
async def test_save_with_the_desk_token_creates_and_the_section_shows_it(
        flags_env, server):
    srv, _ = server
    status, body = await _save(srv)
    assert status == 200 and body["ok"] is True
    assert body["current"]["revision"] == 1
    sec = await _flags(srv)
    assert [f["key"] for f in sec["flags"]] == ["try-me"]
    assert sec["flags"][0]["summary"] == "on · 1 project · this Mac"
    assert sec["flags"][0]["on"] == [0]
    assert json.loads(flags_env.read_text())["flags"][0]["key"] == "try-me"
    assert oct(flags_env.stat().st_mode & 0o777) == "0o600"


@pytest.mark.asyncio
async def test_bearer_and_the_session_token_are_refused(flags_env, server):
    srv, _ = server
    body = json.dumps(_flag()).encode()
    status, _ = await fetch("/api/action", body,
                            {"Authorization": f"Bearer {srv.token}"})
    assert status == 403
    status, raw = await _post(_flag(), srv.session_token)
    assert status == 403
    assert json.loads(raw)["detail"] == api_mod.DESK_TOKEN_REFUSAL
    status, _ = await _post(_flag(), "guessed")
    assert status == 403
    assert (await _flags(srv))["flags"] == []


@pytest.mark.asyncio
async def test_a_wrong_origin_is_refused(flags_env, server):
    srv, _ = server
    status, _ = await _post(_flag(), srv.token, Origin="https://evil.example")
    assert status == 403


@pytest.mark.asyncio
async def test_a_duplicate_key_is_refused_with_the_stored_flag(flags_env, server):
    srv, _ = server
    await _save(srv)
    status, body = await _save(srv)
    assert status == 409 and body["ok"] is False
    assert "already exists" in body["detail"]
    assert body["current"]["key"] == "try-me"


@pytest.mark.asyncio
async def test_an_edit_steps_the_revision_and_keeps_unknown_keys(
        flags_env, server):
    srv, daemon = server
    await _save(srv)
    stored = daemon._flags_state().store["flags"][0]
    stored["future_key"] = [1]
    status, body = await _save(srv, expected_revision="1", enabled="false")
    assert status == 200 and body["current"]["revision"] == 2
    assert body["current"]["enabled"] is False
    assert body["current"]["future_key"] == [1]
    assert json.loads(flags_env.read_text())["flags"][0]["future_key"] == [1]


@pytest.mark.asyncio
async def test_a_stale_revision_is_refused_with_current(flags_env, server):
    srv, _ = server
    await _save(srv)
    await _save(srv, expected_revision="1", description="changed")
    status, body = await _save(srv, expected_revision="1", description="mine")
    assert status == 409
    assert "changed this flag" in body["detail"]
    assert body["current"]["description"] == "changed"
    assert body["current"]["revision"] == 2


@pytest.mark.asyncio
async def test_an_edit_of_a_flag_that_is_gone_is_refused(flags_env, server):
    srv, _ = server
    status, body = await _save(srv, expected_revision="1")
    assert status == 409 and "no longer exists" in body["detail"]


@pytest.mark.asyncio
async def test_an_unenrolled_project_and_an_unknown_phone_are_refused_in_words(
        flags_env, server):
    srv, _ = server
    status, body = await _save(srv, projects="/nowhere")
    assert status == 409 and "not an enrolled project" in body["detail"]
    status, body = await _save(srv, audiences="phone:ghost")
    assert status == 409 and "not paired" in body["detail"]
    status, _ = await _save(srv, audiences="phone:dev1")
    assert status == 200
    assert not flags_env.exists() or len(
        json.loads(flags_env.read_text())["flags"]) == 1


@pytest.mark.asyncio
async def test_a_malformed_key_is_a_400(flags_env, server):
    srv, _ = server
    status, _ = await _post({"action": "flag_save", "key": 7}, srv.token)
    assert status == 400
    status, _ = await _post({"action": "flag_delete"}, srv.token)
    assert status == 400


@pytest.mark.asyncio
async def test_delete_needs_the_revision_and_is_guarded_by_it(flags_env, server):
    srv, _ = server
    await _save(srv)
    status, _ = await _post({"action": "flag_delete", "key": "try-me"},
                            srv.token)
    assert status == 400
    await _save(srv, expected_revision="1", description="somebody else")
    status, raw = await _post({"action": "flag_delete", "key": "try-me",
                               "expected_revision": "1"}, srv.token)
    body = json.loads(raw)
    assert status == 409 and body["current"]["revision"] == 2
    assert len((await _flags(srv))["flags"]) == 1
    status, raw = await _post({"action": "flag_delete", "key": "try-me",
                               "expected_revision": "2"}, srv.token)
    assert status == 200 and json.loads(raw)["ok"] is True
    assert (await _flags(srv))["flags"] == []
    assert json.loads(flags_env.read_text())["flags"] == []


@pytest.mark.asyncio
async def test_delete_with_a_bearer_header_deletes_nothing(flags_env, server):
    srv, _ = server
    await _save(srv)
    body = json.dumps({"action": "flag_delete", "key": "try-me",
                       "expected_revision": "1"}).encode()
    status, _ = await fetch("/api/action", body,
                            {"Authorization": f"Bearer {srv.token}"})
    assert status == 403
    assert len((await _flags(srv))["flags"]) == 1


def test_neither_verb_is_on_any_other_tuple():
    for verbs in (api_mod.ApiServer.LAN_ACTIONS, api_mod.ApiServer.REMOTE_ACTIONS,
                  api_mod.SESSION_ACTIONS, api_mod.ApiServer.BOARD_ACTIONS):
        assert "flag_save" not in verbs and "flag_delete" not in verbs
    assert set(api_mod.ApiServer.REMOTE_ACTIONS) <= set(
        api_mod.ApiServer.LAN_ACTIONS)
    assert "/api/flags" not in api_mod.SESSION_READS


@pytest.mark.asyncio
async def test_the_flags_read_answers_from_the_held_composition_and_never_spawns(
        flags_env, server, monkeypatch):
    srv, _ = server
    await _save(srv)

    def boom(*a, **k):
        raise AssertionError("spawned")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    status, raw = await fetch("/api/flags")
    assert status == 200
    report = json.loads(raw)
    assert report["projects"][0]["flags"][0] == {
        "key": "try-me", "on": True, "why": "on"}
    status, raw = await fetch(f"/api/flags?root={ROOT}")
    assert status == 200
    body = json.loads(raw)
    assert body["root"] == ROOT and body["flags"][0]["key"] == "try-me"
    assert body["flags"][0]["on"] is True
    status, _ = await fetch("/api/flags?root=/nowhere")
    assert status == 400
    status, _ = await fetch("/api/flags?root=")
    assert status == 400


@pytest.mark.asyncio
async def test_the_flags_read_needs_no_token_but_a_write_does(flags_env, server):
    status, _ = await fetch("/api/flags")
    assert status == 200
    status, _ = await fetch("/api/action", json.dumps(_flag()).encode())
    assert status == 403


@pytest.mark.asyncio
async def test_a_saved_flag_survives_a_restart(flags_env, server):
    srv, _ = server
    await _save(srv)
    fresh = BobDaemon()
    sec = fresh.flags_snapshot()
    assert [f["key"] for f in sec["flags"]] == ["try-me"]
    assert sec["revision"] == 1
    assert ff.enabled("try-me", root=ROOT) is True


@pytest.mark.asyncio
async def test_a_damaged_store_refuses_every_write_and_is_not_overwritten(
        flags_env, tmp_path):
    flags_env.write_text("{broken")
    daemon = BobDaemon()
    result = await daemon.save_flag(_flag())
    assert result["ok"] is False and "damaged" in result["detail"]
    assert flags_env.read_text() == "{broken"
    assert daemon.flags_snapshot()["available"] is False


@pytest.mark.asyncio
async def test_the_flag_count_and_the_section_size_are_bounded(
        flags_env, server, monkeypatch):
    srv, _ = server
    monkeypatch.setattr(ff, "MAX_FLAGS", 1)
    assert (await _save(srv))[0] == 200
    status, body = await _save(srv, key="second")
    assert status == 409 and "at most" in body["detail"]
    monkeypatch.setattr(ff, "MAX_FLAGS", 64)
    monkeypatch.setattr(ff, "SECTION_MAX_BYTES", 200)
    status, body = await _save(srv, key="third")
    assert status == 409 and body["detail"] == ff.TOO_BIG


@pytest.mark.asyncio
async def test_a_save_announces_the_moved_section(flags_env, server):
    srv, daemon = server
    seen = []
    daemon._notify_board = lambda: seen.append(1)
    await _save(srv)
    assert seen, "a saved flag must ride the next frame"
