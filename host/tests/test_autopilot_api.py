# host/tests/test_autopilot_api.py
"""The Autopilot page's reads on all three doors: loopback `GET
/api/autopilot` (token / Host / Bearer exactly as `/api/scout-reports`) and
the sealed `autopilot` kind on home and away. Reads: neither action tuple
grew. The reply holds no absolute path, token or raw rubric JSON."""
import asyncio
import inspect
import json
import os

import pytest

from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

CHARTER = """# Goal: Trains

- **Goal:** A layout editor
- **Done when:** Free track — branches | Station tool — place and move
- **Deadline:** 2999-12-26
- **Budget:** half
"""


class _Writer:
    def __init__(self):
        self.buf = bytearray()

    def write(self, data):
        self.buf.extend(data)

    async def drain(self):
        return None

    def close(self):
        return None

    async def wait_closed(self):
        return None


def _sql(store, card_id, **cols):
    sets = ", ".join(f"{k} = ?" for k in cols)
    with store._lock:
        store._conn.execute(f"UPDATE cards SET {sets} WHERE id = ?",
                            (*cols.values(), card_id))
        store._conn.commit()


@pytest.fixture
def setup(tmp_path):
    root = tmp_path / "proj"
    folder = root / "goals" / "2999-01-01-x"
    folder.mkdir(parents=True)
    charter = folder / "charter.md"
    charter.write_text(CHARTER)
    (folder / "progress.md").write_text(
        "## Done\n\n- Free track complete\n\n## Next\n\n- Do stations\n")
    real = os.path.realpath(root)
    daemon = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    goal, _ = store.create({"title": "Goal: Trains", "kind": "goal",
                            "root": real, "column_name": "in_progress"})
    kid, _ = store.create({"title": "Card one", "root": real,
                           "column_name": "done"})
    rubric = json.dumps({"tip": "t", "intent": "i", "door": "one-way",
                         "cleanup": "none", "recap": "Does it.",
                         "risk": "Low."})
    _sql(store, goal["id"], plan_path=os.path.realpath(charter))
    _sql(store, kid["id"], goal_id=goal["id"], worktree_branch="card/x",
         review_verdict="ship", review_tip="t", review_rubric=rubric,
         merge_state="merged")
    api = ApiServer(daemon, port=0)
    api.token = "token"
    yield api, daemon, {"goal": goal["id"], "kid": kid["id"], "root": real}
    store.close()


def _headers(token="token", host="localhost"):
    headers = {}
    if host is not None:
        headers["host"] = host
    if token is not None:
        headers["x-bob-token"] = token
    return headers


async def _get(api, target, headers=None):
    lines = [f"GET {target} HTTP/1.1"]
    for key, value in dict(headers or _headers()).items():
        lines.append(f"{key}: {value}")
    lines += ["", ""]
    reader = asyncio.StreamReader()
    reader.feed_data("\r\n".join(lines).encode())
    reader.feed_eof()
    writer = _Writer()
    await api._handle_client(reader, writer)
    head, _, body = bytes(writer.buf).partition(b"\r\n\r\n")
    return int(head.split()[1]), body


@pytest.mark.asyncio
async def test_loopback_list_and_detail(setup):
    api, _, env = setup
    status, body = await _get(api, "/api/autopilot")
    assert status == 200, body
    page = json.loads(body)
    assert page["supported"] is True and page["available"] is True
    assert [g["id"] for g in page["goals"]] == [env["goal"]]
    assert page["goals"][0]["done"] == 1 and page["goals"][0]["total"] == 1
    status, body = await _get(api, "/api/autopilot?goal=" + env["goal"])
    assert status == 200, body
    page = json.loads(body)
    assert page["available"] is True
    detail = page["detail"]
    assert detail["header"]["title"] == "Goal: Trains"
    assert detail["cards"][0]["door"] == "one-way"
    assert detail["cards"][0]["risk"] == "Low."
    assert detail["charter"]["next"] == ["Do stations"]
    assert [o["met"] for o in detail["charter"]["outcomes"]] == [True, None]


@pytest.mark.asyncio
async def test_reply_holds_no_path_token_or_raw_rubric(setup):
    api, _, env = setup
    for target in ("/api/autopilot", "/api/autopilot?goal=" + env["goal"]):
        _, body = await _get(api, target)
        text = body.decode()
        assert env["root"] not in text and "/tmp" not in text
        assert "token" not in text.lower()
        assert '"tip"' not in text and "plan_path" not in text


@pytest.mark.asyncio
async def test_unknown_goal_is_unavailable_in_words_and_bad_params_400(setup):
    api, _, _ = setup
    status, body = await _get(api, "/api/autopilot?goal=nope")
    assert status == 200
    page = json.loads(body)
    assert page["available"] is False and page["reason"]
    status, body = await _get(api, "/api/autopilot?goal=")
    assert status == 400 and "goal" in json.loads(body)["error"]
    status, _ = await _get(api, "/api/autopilot?goal=a&goal=b")
    assert status == 400
    status, _ = await _get(api, "/api/autopilot?goal=" + "x" * 200)
    assert status == 400


@pytest.mark.asyncio
async def test_a_goal_whose_charter_cannot_be_read_still_answers(setup):
    api, daemon, env = setup
    _sql(daemon._board, env["goal"], plan_path="/nowhere/charter.md")
    status, body = await _get(api, "/api/autopilot?goal=" + env["goal"])
    assert status == 200
    detail = json.loads(body)["detail"]
    assert detail["charter"] == {"outcomes": [], "next": []}
    assert detail["cards"]


@pytest.mark.asyncio
async def test_missing_token_bearer_and_foreign_host_are_403(setup):
    api, _, _ = setup
    status, _ = await _get(api, "/api/autopilot",
                           headers={"host": "localhost"})
    assert status == 403
    status, _ = await _get(api, "/api/autopilot", headers={
        "host": "localhost", "authorization": "Bearer token"})
    assert status == 403
    status, _ = await _get(api, "/api/autopilot", headers={
        "host": "evil.example", "x-bob-token": "token"})
    assert status == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["home", "away"])
async def test_sealed_kind_is_a_read_on_both_doors(setup, door):
    api, _, env = setup
    actions = api.LAN_ACTIONS if door == "home" else api.REMOTE_ACTIONS
    status, _, body = await api._sealed_run(
        "autopilot", {"goal": env["goal"]}, "device", actions=actions,
        check_lease=door == "away", record=False)
    assert status == 200, body
    assert json.loads(body)["detail"]["header"]["id"] == env["goal"]
    status, _, body = await api._sealed_run(
        "autopilot", {}, "device", actions=actions,
        check_lease=door == "away", record=False)
    assert len(json.loads(body)["goals"]) == 1


def test_the_lan_door_admits_the_kind_and_no_action_grew():
    assert '"autopilot"' in inspect.getsource(ApiServer._lan_home)
    assert "autopilot" not in ApiServer.LAN_ACTIONS
    assert "autopilot" not in ApiServer.REMOTE_ACTIONS
    assert "/api/autopilot" in __import__(
        "dark_army_daemon.api_server", fromlist=["x"]).SESSION_READS


def test_the_marker_is_published(setup):
    _, daemon, _ = setup
    assert daemon._pipeline_writable()["autopilot_supported"] is True


# --- Fix with an agent (`autopilot_fix`) --------------------------------


def _post_action(api, payload, token="token"):
    from dark_army_daemon.api_server import _Request
    headers = {"content-type": "application/json", "host": "localhost"}
    if token:
        headers["x-bob-token"] = token
    return _Request("POST", "/api/action", {}, headers,
                    json.dumps(payload).encode())


def test_autopilot_fix_is_on_both_phone_tuples_and_never_the_bots():
    assert "autopilot_fix" in ApiServer.LAN_ACTIONS
    assert "autopilot_fix" in ApiServer.REMOTE_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)
    assert "autopilot_fix" in ApiServer.BOT_NEVER_ACTIONS
    assert "autopilot_fix" not in ApiServer.BOARD_ACTIONS


def test_autopilot_fix_loopback_needs_the_token(setup):
    api, _, env = setup
    payload = {"action": "autopilot_fix", "goal": env["goal"]}
    assert api._autopilot_fix_request(_post_action(api, payload, None)) is None
    assert api._autopilot_fix_request(_post_action(api, payload)) == env["goal"]
    other = {"action": "spawn_terminal", "goal": "x"}
    assert api._autopilot_fix_request(_post_action(api, other)) is None


@pytest.mark.asyncio
async def test_autopilot_fix_loopback_answers_started_never_the_handle(setup):
    api, daemon, env = setup
    seen = []

    async def verb(goal):
        seen.append(goal)
        return True, "handle-9f3a"

    daemon.open_autopilot_fix = verb
    status, _, body = await api._autopilot_fix(env["goal"])
    assert status == 200 and seen == [env["goal"]]
    assert json.loads(body) == {"ok": True, "detail": "started"}


@pytest.mark.asyncio
async def test_autopilot_fix_bad_goal_is_400_and_reaches_nothing(setup):
    api, daemon, _ = setup
    seen = []

    async def verb(goal):
        seen.append(goal)
        return True, ""

    daemon.open_autopilot_fix = verb
    for goal in ("", "   ", "x" * 200):
        status, _, _ = await api._autopilot_fix(goal)
        assert status == 400
    status, _, _ = await api._sealed_run(
        "action", {"action": "autopilot_fix", "goal": 5}, "device",
        actions=api.LAN_ACTIONS, check_lease=False, record=False)
    assert status == 400
    assert seen == []


@pytest.mark.asyncio
async def test_autopilot_fix_refusal_is_409_in_the_daemons_words(setup):
    api, daemon, env = setup

    async def verb(goal):
        return False, "That goal has no trouble to fix"

    daemon.open_autopilot_fix = verb
    status, _, body = await api._autopilot_fix(env["goal"])
    assert status == 409
    assert json.loads(body)["detail"] == "That goal has no trouble to fix"


@pytest.mark.asyncio
async def test_autopilot_fix_on_the_home_door_hides_the_handle(setup):
    api, daemon, env = setup

    async def verb(goal):
        return True, "handle-9f3a"

    daemon.open_autopilot_fix = verb
    status, _, body = await api._sealed_run(
        "action", {"action": "autopilot_fix", "goal": env["goal"]}, "device",
        actions=api.LAN_ACTIONS, check_lease=False, record=False)
    assert status == 200
    assert json.loads(body) == {"ok": True, "detail": "started"}
    assert b"handle-9f3a" not in body


# --- a standing loop's page through the real daemon read ----------------


@pytest.mark.asyncio
async def test_the_loop_block_comes_through_the_real_view_with_a_seeded_ledger(
        setup, tmp_path):
    from datetime import datetime, timedelta
    from dark_army_daemon import loops
    api, daemon, env = setup
    today = datetime.now().date()
    charter = tmp_path / "proj" / "goals" / "2999-01-01-x" / "loop.md"
    charter.write_text(
        "# Loop: events\n\n- **Goal:** Keep the list honest.\n"
        "- **Keeps:** silent_events at most 3\n"
        f"- **Renews:** {(today + timedelta(days=5)).isoformat()}\n"
        "- **Open cards:** 2\n- **Budget:** half\n")
    _sql(daemon._board, env["goal"], plan_path=os.path.realpath(charter),
         created_at=datetime.now().timestamp() - 3600)
    ledger = None
    for back, value in ((2, 6), (1, 4), (0, 2)):
        ledger, _ = loops.with_reading(
            ledger, "silent_events", env["root"],
            (today - timedelta(days=back)).isoformat(), value,
            datetime.now().timestamp())
    daemon._loop_readings = ledger
    status, body = await _get(api, "/api/autopilot?goal=" + env["goal"])
    assert status == 200, body
    block = json.loads(body)["detail"]["loop"]
    assert [r["value"] for r in block["readings"]] == [2, 4, 6]
    assert [r["in_line"] for r in block["readings"]] == [True, False, False]
    assert block["bound"] == 3 and block["cap"] == 2
    assert block["renew_offered"] is True and block["lapsed"] is False
    assert env["root"] not in body.decode()
    status, body = await _get(api, "/api/autopilot")
    row = json.loads(body)["goals"][0]
    assert row["loop"] is True and row["state"] == "running"
