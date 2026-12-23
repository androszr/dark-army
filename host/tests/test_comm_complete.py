# host/tests/test_comm_complete.py
"""The chat composer's `/` and `@` completion (`comm_complete.py`,
`GET /api/comm/complete`): loopback only, the daemon's own folder, the home
folder refused, capped, ignored folders unseen, an unknown session a 404."""

import asyncio
import json
import urllib.error
import urllib.request

import pytest
import pytest_asyncio

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import comm_complete
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import BobDaemon
from tests.free_ports import free_port

PORT = free_port()


def _tree(root, names):
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")


def test_files_match_fuzzily_on_path_segments(tmp_path):
    _tree(tmp_path, ["src/app/main.py", "src/lib/util.py", "docs/main.md",
                     "README.md"])
    names = lambda q: [i["name"] for i in comm_complete.complete(  # noqa: E731
        "file", str(tmp_path), q)["items"]]
    assert "src/app/main.py" in names("main")
    assert names("s/a/m") == ["src/app/main.py"]
    assert names("readme") == ["README.md"]
    assert names("zzz") == []


def test_ignored_and_hidden_folders_are_never_walked(tmp_path):
    _tree(tmp_path, [".git/config", "node_modules/pkg/index.js",
                     ".venv/bin/python", "build/out.o", ".env", "src/ok.py"])
    found = [i["name"] for i in comm_complete.complete(
        "file", str(tmp_path), "")["items"]]
    assert "src/ok.py" in found
    for bad in (".git", "node_modules", ".venv", "build", ".env"):
        assert not any(bad in name for name in found), bad


def test_an_answer_is_capped_and_the_walk_is_bounded(tmp_path):
    _tree(tmp_path, [f"f{i:03}.txt" for i in range(40)])
    assert len(comm_complete.complete(
        "file", str(tmp_path), "")["items"]) == comm_complete.MAX_RESULTS
    deep = tmp_path / "/".join(f"d{i}" for i in range(comm_complete.MAX_DEPTH + 3))
    deep.mkdir(parents=True)
    (deep / "buried.txt").write_text("x")
    assert comm_complete.complete("file", str(tmp_path), "buried")["items"] == []


def test_a_symlinked_folder_is_not_followed(tmp_path):
    outside = tmp_path / "outside"
    _tree(outside, ["secret.txt"])
    root = tmp_path / "proj"
    root.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    assert comm_complete.complete("file", str(root), "secret")["items"] == []


def test_the_home_folder_and_what_holds_it_are_refused(tmp_path):
    home = tmp_path / "home"
    _tree(home, ["notes.txt"])
    for cwd in (home, tmp_path, "/"):
        body = comm_complete.complete("file", str(cwd), "", home=home)
        assert body["items"] == [] and body["reason"], cwd
    assert not comm_complete.complete("file", str(home / "p"), "", home=home)["items"]
    (home / "p").mkdir()
    _tree(home / "p", ["a.py"])
    body = comm_complete.complete("file", str(home / "p"), "", home=home)
    assert [i["name"] for i in body["items"]] == ["a.py"]


def test_slash_lists_project_user_and_built_in_commands(tmp_path):
    home = tmp_path / "home"
    proj = home / "proj"
    skill = proj / ".claude" / "skills" / "deploy"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: ship-it\ndescription: Ship the thing\n---\nBody\n")
    cmds = proj / ".claude" / "commands"
    cmds.mkdir(parents=True)
    (cmds / "triage.md").write_text("---\ndescription: Sort the inbox\n---\n")
    mine = home / ".claude" / "commands"
    mine.mkdir(parents=True)
    (mine / "mine.md").write_text("# My own command\n")
    items = {i["name"]: i["detail"] for i in comm_complete.complete(
        "slash", str(proj), "", home=home)["items"]}
    assert items["/ship-it"] == "Ship the thing"
    # Capped, so ask by name for the rest.
    def one(q):
        return comm_complete.complete("slash", str(proj), q, home=home)["items"]
    assert one("triage")[0] == {"name": "/triage", "detail": "Sort the inbox"}
    assert one("mine")[0] == {"name": "/mine", "detail": "My own command"}
    assert one("/comp")[0]["name"] == "/compact"
    # A home-folder session keeps the user's and the built-ins, no project's.
    at_home = [i["name"] for i in comm_complete.complete(
        "slash", str(home), "mine", home=home)["items"]]
    assert at_home == ["/mine"]


# --- the route ---------------------------------------------------------------


@pytest.fixture
def token_path(tmp_path, monkeypatch):
    path = tmp_path / "api-token"
    monkeypatch.setattr(api_mod, "API_TOKEN_PATH", path)
    monkeypatch.setattr(api_mod, "ensure_state_dir", lambda: tmp_path)
    return path


@pytest_asyncio.fixture
async def server(token_path, monkeypatch, tmp_path):
    monkeypatch.setattr(BobDaemon, "_schedule_agents_push", lambda self: None)
    daemon = BobDaemon()
    proj = tmp_path / "proj"
    _tree(proj, ["src/app.py", "src/util.py"])
    rows = {"s1": {"session_id": "s1", "cwd": str(proj)}}
    monkeypatch.setattr(daemon, "_inbox_session_entry",
                        lambda sid: (rows.get(sid), None))
    srv = ApiServer(daemon, port=PORT)
    await srv.start()
    try:
        yield srv
    finally:
        await srv.stop()


def _get(path, token=None, host=None):
    headers = {}
    if token:
        headers["X-Bob-Token"] = token
    if host:
        headers["Host"] = host
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", headers=headers)
    try:
        resp = urllib.request.urlopen(req, timeout=30)
        return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


async def get(*a, **k):
    return await asyncio.to_thread(_get, *a, **k)


@pytest.mark.asyncio
async def test_the_route_answers_the_desk_token_only(server, token_path):
    path = "/api/comm/complete?session=s1&kind=file&q=app"
    assert (await get(path))[0] == 403
    # The file's session token is not the desk's.
    assert (await get(path, token_path.read_text().strip()))[0] == 403
    status, body = await get(path, server.token)
    assert status == 200
    assert [i["name"] for i in json.loads(body)["items"]] == ["src/app.py"]
    status, body = await get(path, server.token, host="evil.com")
    assert status != 200


@pytest.mark.asyncio
async def test_the_route_refuses_a_bad_request_and_an_unknown_session(server):
    base = "/api/comm/complete?"
    for query in ("kind=file", "session=s1", "session=s1&kind=dir",
                  "session=s1&kind=file&q=a&q=b",
                  "session=s1&kind=file&q=" + "x" * 201):
        assert (await get(base + query, server.token))[0] == 400, query
    status, body = await get(base + "session=nope&kind=slash", server.token)
    assert status == 404
    assert "not watching" in json.loads(body)["error"]


@pytest.mark.asyncio
async def test_a_client_cannot_name_a_folder(server):
    status, body = await get(
        "/api/comm/complete?session=s1&kind=file&cwd=/&path=/etc&q=passwd",
        server.token)
    assert status == 200
    assert json.loads(body)["items"] == []


def test_the_route_is_on_no_sealed_door():
    for actions in (ApiServer.LAN_ACTIONS, ApiServer.REMOTE_ACTIONS):
        assert not any("complete" in str(a) for a in actions)
    assert "/api/comm/complete" not in api_mod.SESSION_READS


def test_a_huge_flat_folder_is_read_only_up_to_the_cap(tmp_path, monkeypatch):
    """Security review, 13 Dec 2026: the walk sorted a folder's whole listing
    before counting, so one flat folder cost a full read on every keystroke."""
    import os as _os
    from dark_army_daemon import comm_complete as cc
    monkeypatch.setattr(cc, "MAX_ENTRIES", 50)
    for n in range(400):
        (tmp_path / f"f{n:04d}.txt").write_text("")
    pulled = {"n": 0}
    real = _os.scandir

    class Counting:
        def __init__(self, path):
            self._it = real(path)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._it.close()

        def __iter__(self):
            for entry in self._it:
                pulled["n"] += 1
                yield entry

    monkeypatch.setattr(cc.os, "scandir", Counting)
    cc.walk(tmp_path, "f")
    assert pulled["n"] <= 51


def test_a_skill_folder_without_a_regular_skill_file_is_skipped(tmp_path):
    from dark_army_daemon import comm_complete as cc
    (tmp_path / "odd" / "SKILL.md").mkdir(parents=True)
    (tmp_path / "ok").mkdir()
    (tmp_path / "ok" / "SKILL.md").write_text("---\nname: ok\ndescription: fine\n---\n")
    names = [n for n, _ in cc._skills(tmp_path)]
    assert names == ["/ok"]
