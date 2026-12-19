# host/tests/test_analytics_review.py
"""The daily analytics review (`docs/analytics.md`, *The daily review*).

Seams: a temp ledger path, a fake `analytics_pull` module with canned
`run_query` replies, a stubbed Mission Control (`mission_snapshot`, the
reconciled categories, prompts, `last_event`), a stubbed `session_io.send_text`
and a real `BoardStore` on a temp file.
"""
import asyncio
import json
import os
import sys
import time

from pathlib import Path

import pytest

from dark_army_daemon import analytics_review as ar
from dark_army_daemon import daemon_analytics_review as dar
from dark_army_daemon import dispatch, enrollment, paths, session_io
from dark_army_daemon.api_server import ApiServer, _Request
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

MISSION = "mission-session"
KEY = "phx_SUPERSECRETKEY123"

CATALOGUE = """# Analytics

- **App id:** demo-app

| Event | When it fires | Properties | Question | Status |
|---|---|---|---|---|
| `app_opened` | on open | — | Is it used? | live |
| `old_event` | long ago | — | Still used? | live |
| `idea_event` | someday | — | Maybe | planned |
"""


class FakePull:
    """The pack's `analytics_pull`, with canned replies and no network."""

    def __init__(self, events=None, failures=None, creds=True, fail=False):
        self.events = events if events is not None else [
            ["app_opened", 3, 20, 80, 5],
            ["setup_checked", 1, 2, 3, 1],
            ["evil event/'x", 9, 9, 9, 9],
        ]
        self.failures = failures if failures is not None else [
            ["card_start_failed", "cooldown", 4],
            ["card_start_failed", "has a space", 2],
        ]
        self.creds = creds
        self.fail = fail
        self.queries = []

    def load_config(self):
        cfg = {"api_host": "https://eu.posthog.com"}
        if self.creds:
            cfg.update(project_id="1", personal_api_key=KEY)
        return cfg

    def run_query(self, cfg, hogql):
        self.queries.append(hogql)
        if self.fail:
            raise OSError("boom")
        if "like '%_failed'" in hogql:
            return {"results": self.failures}
        return {"results": self.events}


def _at(hour, day=14):
    return time.mktime((2026, 12, day, hour, 0, 0, 0, 0, -1))


class _FrozenTime:
    """The `time` module with `time()` held at one instant."""

    def __init__(self, now):
        self._now = now

    def time(self):
        return self._now

    def __getattr__(self, name):
        return getattr(time, name)


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "analytics").mkdir(parents=True)
    (root / "analytics" / "events.md").write_text(CATALOGUE)
    norm = dispatch.normalise_root(str(root))
    monkeypatch.setattr(paths, "ANALYTICS_REVIEW_PATH",
                        tmp_path / "analytics-review.json")
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {norm})
    pull = FakePull()
    monkeypatch.setattr(ar, "pull_module", lambda: pull)
    # The review window opens at a fixed 14 Dec 10:00 (`_at`), but the verb
    # and the text read the wall clock: hold that clock inside the window, or
    # every test that opens a review fails once the real time passes it.
    monkeypatch.setattr(dar, "time", _FrozenTime(_at(10) + 60))

    d = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    d._mission = {"brief_digest": "digest-1"}
    monkeypatch.setattr(d, "mission_snapshot",
                        lambda: {"alive": True, "session_id": MISSION})
    monkeypatch.setattr(d, "_current_brief_digest", lambda: "digest-1")
    monkeypatch.setattr(d, "_known_project_roots", lambda: {norm})
    monkeypatch.setattr(d, "_board_projects",
                        lambda: [{"root": norm, "name": "demo"}])
    monkeypatch.setattr(d, "_reconciled_categories",
                        lambda: {MISSION: "sleeping"})
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
    monkeypatch.setattr(d, "_ensure_session_pid", lambda sid, st: 4242)
    monkeypatch.setattr(d, "_roster_pid", lambda sid: 4242)
    d._session_states[MISSION] = {"last_event": _at(8)}
    d._questions = {}
    d._pending_questions = {}

    async def fresh(port):
        return MISSION

    monkeypatch.setattr(d, "_board_request_session_fresh", fresh)

    typed = []
    steered = []

    async def steer(kind, sid, payload, *, work=None, key=None):
        steered.append(kind)
        return await work()

    monkeypatch.setattr(d, "_steer", steer)

    async def send_text(pid, session, text, still_clear=None):
        typed.append(text)
        return {"sent": True}

    monkeypatch.setattr(session_io, "send_text", send_text)

    logged = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **f: logged.append((kind, f)))

    opened = []

    async def no_open(*a, **k):
        opened.append(a)
        return False, "no"

    monkeypatch.setattr(d, "open_mission", no_open)
    for name in ("spawn_local", "spawn_terminal_app"):
        monkeypatch.setattr(dispatch, name, no_open, raising=False)

    class Env:
        pass

    e = Env()
    e.d, e.store, e.root, e.norm, e.pull = d, store, root, norm, pull
    e.typed, e.logged, e.opened, e.steered = typed, logged, opened, steered
    e.tmp = tmp_path
    try:
        yield e
    finally:
        store.close()
        if d._analytics_review_executor is not None:
            d._analytics_review_executor.shutdown(wait=False)


def _entries(env, kind):
    return [f.get("detail") for k, f in env.logged if k == kind]


def _propose(env, **over):
    msg = {"app": "demo-app", "kind": "improve", "event": "app_opened",
           "title": "Make opening faster", "summary": "It is slow.",
           "notes": "80 opens in 30 days"}
    msg.update(over)
    return env.d.propose_analytics_card(MISSION, msg)


async def _open_review(env, hour=10):
    assert await env.d._analytics_review_pass(_at(hour)) == "sent"


# --- the digest ---------------------------------------------------------------

def test_digest_renders_four_lists_and_drops_unsafe_names(env):
    projects = ar.projects_for({env.norm})
    assert projects[0][0] == "demo-app"
    text = ar.digest("2026-12-14", ar.gather(projects, env.pull))
    assert "## App `demo-app`" in text
    assert "`app_opened` | 3 | 20 | 80 | 5" in text
    assert "Seen in the data but not in the catalogue" in text
    assert "`setup_checked`" in text.split("not in the catalogue")[1].split("\n")[0]
    assert "Listed as live but silent for 30 days: `old_event`" in text
    assert "Planned but not yet sent: `idea_event`" in text
    assert "`card_start_failed` because `cooldown`: 4" in text
    for bad in ("evil", "has a space", "'x", "/"):
        assert bad not in text.replace("http://", "").replace("`/", "")


def test_digest_revalidates_names_that_were_not_gathered_by_us():
    text = ar.digest("2026-12-14", {"demo-app": {
        "root": "/x", "catalogue": [("ok_one", "live"), ("bad name", "live")],
        "events": [("fine_event", 1, 1, 1, 1), ("not fine", 1, 1, 1, 1)],
        "failures": [("x_failed", "ok", 1), ("Robert's", "ok", 1)]}})
    assert "fine_event" in text and "not fine" not in text
    assert "bad name" not in text and "Robert" not in text


def test_catalogue_reader_refuses_a_symlink_and_an_oversize_file(tmp_path):
    root = tmp_path / "p"
    (root / "analytics").mkdir(parents=True)
    real = tmp_path / "elsewhere.md"
    real.write_text(CATALOGUE)
    os.symlink(real, root / "analytics" / "events.md")
    assert ar.read_catalogue(root) == ("", [])
    os.unlink(root / "analytics" / "events.md")
    (root / "analytics" / "events.md").write_text(
        CATALOGUE + "x" * (ar.MAX_CATALOGUE_BYTES + 1))
    assert ar.read_catalogue(root) == ("", [])
    (root / "analytics" / "events.md").write_text(CATALOGUE)
    app, rows = ar.read_catalogue(root)
    assert app == "demo-app" and ("app_opened", "live") in rows


def test_duplicate_app_ids_keep_the_first_root_sorted(tmp_path):
    roots = []
    for name in ("b", "a"):
        r = tmp_path / name
        (r / "analytics").mkdir(parents=True)
        (r / "analytics" / "events.md").write_text(CATALOGUE)
        roots.append(r)
    found = ar.projects_for(roots)
    assert len(found) == 1 and found[0][1].endswith("/a")


def test_secret_key_and_phx_prefix_never_reach_any_output(env):
    async def go():
        await _open_review(env)
        text = env.d.analytics_review_text()
        line = env.typed[0]
        reply = await _propose(env)
        assert reply[0] is not None
        card = env.store.get(reply[0]["id"])
        status, _ctype, body = ApiServer(env.d)._route(
            _Request("GET", "/api/analytics-review", {}, {}, b""))
        assert status == 200
        blobs = [text, line, card["prompt"], card["summary"], card["title"],
                 body.decode(), json.dumps([f for _k, f in env.logged],
                                           default=str)]
        for blob in blobs:
            assert KEY not in blob and "phx_" not in blob
    asyncio.run(go())


# --- the keeper --------------------------------------------------------------

@pytest.mark.asyncio
async def test_no_pass_before_nine(env):
    assert await env.d._analytics_review_pass(_at(8)) == "before nine"
    assert env.typed == []


@pytest.mark.parametrize("mutate, reason", [
    ("switch", "other"), ("consent", "other"), ("creds", "no_credentials"),
    ("mission_off", "mission_off"), ("stale", "mission_stale"),
    ("running", "mission_busy"), ("prompt", "mission_busy"),
    ("question", "mission_busy"), ("recent", "mission_busy"),
])
@pytest.mark.asyncio
async def test_a_pass_does_nothing_unless_every_condition_holds(
        env, monkeypatch, mutate, reason):
    d = env.d
    if mutate == "switch":
        d.set_analytics_review_enabled(False)
    elif mutate == "consent":
        d._analytics_enabled = False
    elif mutate == "creds":
        env.pull.creds = False
    elif mutate == "mission_off":
        monkeypatch.setattr(d, "mission_snapshot",
                            lambda: {"alive": False, "session_id": MISSION})
    elif mutate == "stale":
        monkeypatch.setattr(d, "_current_brief_digest", lambda: "digest-2")
    elif mutate == "running":
        monkeypatch.setattr(d, "_reconciled_categories",
                            lambda: {MISSION: "running"})
    elif mutate == "prompt":
        monkeypatch.setattr(d, "_prompts_by_session",
                            lambda: {MISSION: {"id": "p"}})
    elif mutate == "question":
        d._questions = {MISSION: {"q": 1}}
    elif mutate == "recent":
        d._session_states[MISSION] = {"last_event": _at(10) - 120}
    assert await d._analytics_review_pass(_at(10)) != "sent"
    assert env.typed == [] and env.pull.queries == []
    assert d._analytics_review_last_reason == reason
    assert env.opened == []


@pytest.mark.asyncio
async def test_one_pass_types_one_line_and_a_second_does_nothing(env):
    await _open_review(env)
    assert len(env.typed) == 1
    assert env.typed[0].startswith("\x15")
    assert "ANALYTICS REVIEW 2026-12-14" in env.typed[0]
    assert "/api/analytics-review" in env.typed[0]
    assert env.steered == ["analytics_review"]
    assert ar.Ledger.load().last_day == "2026-12-14"
    # two queries for the one app
    assert len(env.pull.queries) == 2
    assert await env.d._analytics_review_pass(_at(11)) != "sent"
    assert len(env.typed) == 1
    assert _entries(env, "analytics_review")[0]["status"] == "sent"
    assert env.opened == []


@pytest.mark.asyncio
async def test_a_failed_send_leaves_last_day_unset_and_closes_the_window(
        env, monkeypatch):
    async def refuse(pid, session, text, still_clear=None):
        return {"sent": False}

    monkeypatch.setattr(session_io, "send_text", refuse)
    assert await env.d._analytics_review_pass(_at(10)) != "sent"
    assert ar.Ledger.load().last_day == ""
    assert env.d.analytics_review_text() == ""
    assert env.d._analytics_review_window is None


@pytest.mark.asyncio
async def test_a_failed_query_notes_query_failed_once_and_backs_off(env):
    env.pull.fail = True
    assert await env.d._analytics_review_pass(_at(10)) == "the query failed"
    assert env.typed == []
    first = len(env.pull.queries)
    await env.d._analytics_review_pass(_at(10) + 60)
    assert len(env.pull.queries) == first   # waiting to retry
    failed = [e for e in _entries(env, "analytics_review")
              if e["status"] == "failed"]
    assert failed == [{"status": "failed", "reason": "query_failed"}]


@pytest.mark.asyncio
async def test_a_missed_day_is_logged_once(env, monkeypatch):
    monkeypatch.setattr(env.d, "mission_snapshot",
                        lambda: {"alive": False, "session_id": ""})
    await env.d._analytics_review_pass(_at(10, day=14))
    await env.d._analytics_review_pass(_at(10, day=15))
    await env.d._analytics_review_pass(_at(11, day=15))
    missed = [e for e in _entries(env, "analytics_review")
              if e["status"] == "missed"]
    assert missed == [{"status": "missed", "reason": "mission_off"}]
    assert ar.Ledger.load().missed_logged == "2026-12-14"


@pytest.mark.asyncio
async def test_the_window_closes_and_a_late_proposal_is_refused(env):
    await _open_review(env)
    window = env.d._analytics_review_window
    assert window["ends_at"] <= _at(10) + ar.REVIEW_WINDOW_SECONDS
    env.d._expire_analytics_review_window(window["ends_at"] + 1)
    assert env.d.analytics_review_text() == ""
    card, detail, status = await _propose(env)
    assert card is None and status == "refused" and "no analytics review" in detail
    closed = [e for e in _entries(env, "analytics_review")
              if e["status"] == "closed"]
    assert closed == [{"status": "closed", "count": 0, "projects": 1}]


@pytest.mark.asyncio
async def test_the_endpoint_says_404_without_a_review_and_serves_markdown(env):
    server = ApiServer(env.d)
    req = _Request("GET", "/api/analytics-review", {}, {}, b"")
    assert server._route(req)[0] == 404
    await _open_review(env)
    status, ctype, body = server._route(req)
    assert status == 200 and ctype.startswith("text/markdown")
    assert b"Daily analytics review" in body


# --- the verb ----------------------------------------------------------------

@pytest.mark.asyncio
async def test_refusals_in_order(env):
    d = env.d
    card, detail, status = await d.propose_analytics_card("someone-else", {})
    assert card is None and "only Mission Control" in detail
    card, detail, _s = await _propose(env)
    assert "no analytics review is open" in detail
    await _open_review(env)
    d.set_analytics_review_enabled(False)
    assert "switched off" in (await _propose(env))[1]
    d.set_analytics_review_enabled(True)
    assert "not in today's review" in (await _propose(env, app="other"))[1]
    assert "kind must be" in (await _propose(env, kind="delete"))[1]
    assert "snake case" in (await _propose(env, event="Not Snake"))[1]
    assert "title" in (await _propose(env, title="  "))[1]
    assert env.store.cards() == []
    statuses = [e["status"] for e in _entries(env, "analytics_proposal")]
    assert statuses == []   # only the handler logs; direct calls do not


@pytest.mark.asyncio
async def test_cap_three_cards_files_prep_and_refuses_fourth(env):
    await _open_review(env)
    filed = []
    for event in ("app_opened", "old_event", "idea_event"):
        card, detail, status = await _propose(env, event=event)
        assert status == "filed", detail
        filed.append(card)
    card, detail, status = await _propose(env, event="setup_checked")
    assert card is None and status == "capped"
    state = env.d._build_board_state()
    shown = [c for c in state["cards"] if c.get("source") == "analytics"]
    assert len(shown) == 3
    for c in shown:
        assert c["column_name"] == "prep"
        assert c["prompt"].startswith("From analytics: 2026-12-14 · improve · ")
        assert c["filed_by"] == "analytics" and c["finding_key"]
        assert c["session_id"] == "" and not c.get("dispatched_at")
        assert c["project"] == "demo"
    assert env.opened == []


@pytest.mark.asyncio
async def test_the_same_finding_is_refused_naming_the_open_card(env):
    await _open_review(env)
    assert (await _propose(env))[2] == "filed"
    card, detail, status = await _propose(env, title="Another way")
    assert card is None and status == "duplicate"
    assert "Make opening faster" in detail


@pytest.mark.asyncio
async def test_a_finding_done_within_thirty_days_is_refused_and_after_it_is_not(env):
    await _open_review(env)
    card, _d, status = await _propose(env)
    assert status == "filed"
    env.store.update(card["id"], {"column_name": "done"})
    _c, detail, status = await _propose(env)
    assert status == "duplicate" and "thirty days" in detail
    # a key from 31 days ago is forgotten
    ledger = await env.d._analytics_review_ledger()
    for row in ledger.proposals:
        row["day"] = "2026-11-13"
    ledger.prune("2026-12-14")
    assert ledger.proposals == []
    env.store._conn.execute("DELETE FROM cards")
    env.store._conn.commit()
    assert (await _propose(env))[2] == "filed"


@pytest.mark.asyncio
async def test_two_calls_at_the_cap_minus_one_file_exactly_one(env):
    await _open_review(env)
    for event in ("app_opened", "old_event"):
        assert (await _propose(env, event=event))[2] == "filed"
    results = await asyncio.gather(
        _propose(env, event="idea_event"), _propose(env, event="setup_checked"))
    assert sorted(r[2] for r in results) == ["capped", "filed"]
    assert len([c for c in env.store.cards()
                if c["filed_by"] == "analytics"]) == 3


@pytest.mark.asyncio
async def test_the_handler_logs_each_outcome_and_refuses_the_wrong_caller(
        env, monkeypatch):
    await _open_review(env)
    msg = {"type": "board_propose_request", "port": 7, "app": "demo-app",
           "kind": "add", "event": "idea_event", "title": "Track it"}
    reply = await env.d._handle_board_propose_request(msg)
    assert reply["ok"] is True and reply["card_id"]
    reply = await env.d._handle_board_propose_request(msg)
    assert reply["ok"] is False
    statuses = [e["status"] for e in _entries(env, "analytics_proposal")]
    assert statuses == ["filed", "duplicate"]
    assert {e["kind"] for e in _entries(env, "analytics_proposal")} == {"add"}

    async def stranger(port):
        return "not-mission"

    monkeypatch.setattr(env.d, "_board_request_session_fresh", stranger)
    reply = await env.d._handle_board_propose_request(msg)
    assert reply["ok"] is False and "only Mission Control" in reply["detail"]


# --- the ledger --------------------------------------------------------------

def test_the_ledger_round_trips_prunes_and_tolerates_junk(tmp_path):
    path = tmp_path / "l.json"
    ledger = ar.Ledger(path)
    ledger.last_day = "2026-12-14"
    ledger.add("/r", "improve:x", "2026-12-14", "c1")
    ledger.add("/r", "add:y", "2026-11-01", "c0")
    ledger.prune("2026-12-14")
    assert [p["key"] for p in ledger.proposals] == ["improve:x"]
    ledger.save()
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    again = ar.Ledger.load(path)
    assert again.last_day == "2026-12-14" and again.count_today(
        "/r", "2026-12-14") == 1
    assert again.has_key("/r", "improve:x", "2026-12-20")
    assert not again.has_key("/r", "improve:x", "2027-02-01")
    data = json.loads(path.read_text())
    data["future_key"] = {"a": 1}
    data["proposals"].append({"root": 1, "key": "nope"})
    path.write_text(json.dumps(data))
    assert ar.Ledger.load(path).last_day == "2026-12-14"
    path.write_text("{not json")
    assert ar.Ledger.load(path).proposals == []
    assert ar.Ledger.load(tmp_path / "missing.json").last_day == ""


def test_the_ledger_file_is_in_the_private_ring():
    assert paths.ANALYTICS_REVIEW_NAME in paths._PRIVATE_FILES


def test_the_review_reasons_match_the_diary_mapping():
    from dark_army_daemon import analytics
    event, props = analytics.event_from_diary(
        "analytics_review", {"detail": {"status": "missed",
                                        "reason": "a sentence", "count": 0}})
    assert event == "analytics_review_ran"
    assert props["reason"] == "other"
    event, props = analytics.event_from_diary(
        "analytics_proposal", {"detail": {"status": "filed", "kind": "add",
                                          "title": "never"}})
    assert event == "analytics_card_proposed" and "title" not in props


# --- the loop reading (`docs/standing-loops.md`) --------------------------------

def test_the_digest_lists_exactly_what_silent_events_returns(env):
    projects = ar.projects_for({env.norm})
    gathered = ar.gather(projects, env.pull)
    silent = ar.silent_events(gathered["demo-app"])
    assert silent == ["old_event"]
    text = ar.digest("2026-12-14", gathered)
    assert "Listed as live but silent for 30 days: %s" % ar._trim(silent) in text
    assert ar.silent_events({}) == []
    assert ar.silent_events({"catalogue": [("app_opened", "live"),
                                           ("x", "bad status!")],
                             "events": []}) == ["app_opened"]


@pytest.mark.asyncio
async def test_the_review_records_each_projects_silent_count_as_a_loop_reading(
        env):
    from dark_army_daemon import loops
    await _open_review(env)
    rows = loops.readings_for(env.d._loop_readings_now(), "silent_events",
                              env.norm)
    assert [r["value"] for r in rows] == [1]
    assert loops.load(paths.LOOP_READINGS_PATH)["readings"]


@pytest.mark.asyncio
async def test_a_raise_while_recording_a_reading_leaves_the_review_unchanged(
        env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("the ledger is broken")

    monkeypatch.setattr(env.d, "_record_loop_readings", boom)
    assert await env.d._analytics_review_pass(_at(10)) == "sent"
    assert env.typed


def test_loading_the_read_back_writes_no_bytecode_beside_it(tmp_path, monkeypatch):
    from dark_army_menubar import pack_install
    real = (Path(ar.__file__).resolve().parents[1] / "dark_army_menubar"
            / "agent_pack" / ar.PULL_RELPATH)
    target = tmp_path / ar.PULL_RELPATH
    target.parent.mkdir(parents=True)
    target.write_bytes(real.read_bytes())
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    monkeypatch.setattr(sys, "pycache_prefix", None)  # conftest redirects caches; undo here
    monkeypatch.setattr(pack_install, "pack_root", lambda: str(tmp_path))
    module = ar.pull_module()
    assert module is not None
    assert callable(module.load_config)
    assert not list(tmp_path.rglob("__pycache__"))
    assert not list(tmp_path.rglob("*.pyc"))
    assert sys.dont_write_bytecode is False
    # the edges: no root, and a root without the file
    monkeypatch.setattr(pack_install, "pack_root", lambda: None)
    assert ar.pull_module() is None
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(pack_install, "pack_root", lambda: str(empty))
    assert ar.pull_module() is None
    assert not list(empty.rglob("*"))
