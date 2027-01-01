"""Quiet time through the daemon: what is held, what waits, what rests and how
each paused agent is carried on (`docs/quiet-time.md`)."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from dark_army_daemon import dispatch, merges, paths, session_io
from dark_army_daemon.daemon import BobDaemon
from tests.test_limit_resume import _due
from tests.test_limit_resume import card as limit_card
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _done_card, _make, _settle, _stub_spawn, _template_repo, daemon, repo)


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "QUIET_TIME_PATH", tmp_path / "quiet-time.json")
    monkeypatch.setattr(paths, "QUIET_SESSIONS_DIR",
                        tmp_path / "quiet-sessions")
    monkeypatch.setattr(paths, "CHIEF_LINES_PATH",
                        tmp_path / "chief-lines.json")


def _session(d, sid, **extra):
    d._session_states[sid] = dict(
        {"state": "working", "last_event": time.time(),
         "last_event_monotonic": time.monotonic(), "subagents": set(),
         "pid": 4242, "provider": "claude", "origin": "card|c|main"}, **extra)


async def _quiet(d, op="start", length="1h"):
    ok, detail = await d.quiet_time_set(op, {"length": length})
    assert ok, detail


async def _over(d, now=None):
    """The end reached on the clock, as the tick sees it."""
    now = now or time.time()
    d._quiet_record["start"] = now - 7200
    d._quiet_record["until"] = now - 1
    await d._quiet_tick(now)


@pytest.mark.asyncio
async def test_nothing_starts_by_itself_and_no_try_is_spent(tmp_path,
                                                            monkeypatch):
    d = BobDaemon(headless=True)
    d.board_dispatch_enabled = d.board_autostart_enabled = True
    from tests.typing_seam import foreign_terminal
    monkeypatch.setattr(foreign_terminal(monkeypatch), "can_send_text",
                        lambda pid, tty="": True)
    d._session_states["s1"] = {"pid": 4242, "last_event": 0}
    d._active_notifications["s1"] = limit_card("limit reached|1000000000")
    scout = {"id": "a", "project": "p", "root": str(tmp_path), "kind": "scout",
             "queue_state": "queued", "column_name": "backlog"}
    snapshot = {"needs_you": [{"session_id": "s1", "provider": "claude",
                               "pid": 4242}]}
    d._fast_tracks = {"c": {"card": "c", "stage": "working",
                            "working_since": time.time() - 7300}}
    await _quiet(d)
    first = d._quiet_record["id"]
    await _quiet(d, length="2h")
    assert d._quiet_record["id"] == first    # a pass given for it still counts
    assert d._quiet_hold() == "quiet"
    assert d._auto_start_hold(str(tmp_path)).startswith("Quiet until ")
    assert d._restart_hold() == "quiet"
    assert d._queue_decision([scout]) == []
    assert d._slot_refusal(scout, [scout])
    d._decide_limit_resumes(snapshot)
    assert d._limit_resume_queue == [] and "_limit_resume" not in d.__dict__
    assert d._steer_nowait("autocompact", "s1", None) is None
    for chore in ("_maintenance_tick", "_factory_look", "_standing_look",
                  "_scout_look"):
        work = getattr(d, chore)
        result = (work(time.time()) if chore in ("_factory_look",
                                                 "_scout_look") else work())
        if asyncio.iscoroutine(result):
            await result
    await _over(d)
    assert d._quiet_hold() == ""
    # Quiet time counts toward no work limit.
    assert time.time() - d._fast_tracks["c"]["working_since"] < 200
    assert d._queue_decision([scout]) == ["a"]
    _due(d, monkeypatch)    # opens the episode only now
    d._decide_limit_resumes(snapshot)
    assert [sid for sid, _pid in d._limit_resume_queue] == ["s1"]


@pytest.mark.asyncio
async def test_a_pressed_start_and_merge_wait_and_go_at_the_end(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    d.board_dispatch_enabled = d.board_autostart_enabled = True
    done = await _done_card(d, store, repo)
    waiting = _make(store, repo, title="next", column_name="backlog")
    await _quiet(d)
    ok, detail = await d.dispatch_card(waiting["id"], allow_unplanned=True)
    assert not ok and str(detail).startswith("Quiet until ")
    assert store.get(waiting["id"])["queue_state"] == "queued"
    ok, detail = await d.merge_cards([(done["id"], None)])
    assert (ok, detail) == (True, merges.HELD_FOR_QUIET_NOTE)
    assert d._merge_why(done["id"]).startswith("waits until ")
    await d._flush_card_press_waiting()
    assert opened == [] and store.get(done["id"])["merge_state"] != "merged"
    await _over(d)
    await d._flush_card_press_waiting()
    await _settle(d)
    assert store.get(done["id"])["merge_state"] == "merged"
    await d._flush_queue_dispatches(d._queue_decision(store.cards()))
    assert store.get(waiting["id"])["link_state"] == "dispatching"


@pytest.mark.asyncio
async def test_a_landing_under_way_finishes_and_the_next_one_waits():
    d = BobDaemon(headless=True)
    d._review_runs = [{"id": "run-9", "mode": "merge", "state": "reviewing"},
                      {"id": "run-8", "mode": "review", "state": "reviewing"}]
    d._merging = {"c1": {"root": "/r", "since": time.time(), "token": "t"}}
    await _quiet(d)
    assert d._quiet_record["finishing"] == ["run-9"]
    assert list(d._merging) == ["c1"]
    view = d.quiet_time_view(time.time())
    assert (view["state"], view["finishing"]) == ("on", 2)
    ok, detail = await d.merge_cards([("c2", "a" * 40)])
    assert not ok


@pytest.mark.asyncio
async def test_a_paused_agent_sleeps_is_kept_and_raises_nothing(monkeypatch):
    d = BobDaemon(headless=True)
    monkeypatch.setattr(d, "_enrolled_root", lambda msg: "/p")
    _session(d, "s1", hosted=True)
    await _quiet(d)
    await d._handle_message(
        {"event": "tool_use", "hook": "PreToolUse", "session_id": "s1",
         "provider": "claude", "tool_name": "AskUserQuestion", "pid": 4242,
         "question": {"question": "Which?"}, "quiet_paused": True})
    entry = d._session_states["s1"]
    assert entry["quiet_paused_at"] > 0
    assert d._reconciled_categories()["s1"] == "sleeping"
    assert d._active_notifications == {} and not d._questions.get("s1")
    assert d.quiet_time_view(time.time())["paused"] == 1
    # The idle reminder a minute later asks nobody anything either.
    await d._handle_message(
        {"event": "add", "hook": "Notification", "session_id": "s1",
         "provider": "claude", "message": "Waiting for input"})
    assert d._active_notifications == {}
    assert d._reconciled_categories()["s1"] == "sleeping"
    # A word alone rests nobody: no stamp of its own, or not a true `True`.
    _session(d, "s2", origin="")
    d._quiet_note("s2", {"quiet_paused": True})
    d._quiet_note("s1", {"quiet_paused": "yes"})
    assert not d._session_states["s2"].get("quiet_paused_at")
    # A helper paused beside its session's open question hides no question,
    # and no line is ever typed into one.
    _session(d, "s3", subagents={"h1"})
    with monkeypatch.context() as m:
        m.setattr(d, "_question_open", lambda sid: sid == "s3")
        d._quiet_note("s3", {"quiet_paused": True, "agent_id": "h1"})
        assert not d._session_states["s3"].get("quiet_paused_at")
        assert d._session_states["s3"]["subagents"] == set()
        d._session_states["s3"]["quiet_paused_at"] = time.time()
        m.setattr(d, "_quiet_hold", lambda: "easing")
        assert not (await d._quiet_resume_now("s3"))[0]
        await d._quiet_wake(time.time(), ["s3"])
        assert not d._quiet_woken
    d._session_states.pop("s3")
    later = [time.strftime("%H:%M", time.localtime(time.time() + 3600 * h))
             for h in (2, 3)]
    ok, _detail = await d.quiet_time_set(
        "start", {"length": "between", "from": later[0], "to": later[1]})
    assert not ok and d._quiet_hold() == "quiet"
    # No line of Dark Army's own is typed into a Lead while it is quiet.
    sent = await d._delegate_send("chief", "s1", "mission", "Build it", "Alpha",
                                  kind="handoff")
    assert sent == (False, session_io.PTY_DRAFT_REFUSAL)
    assert not await d._lead_line("s1", "a note")
    entry["last_event_monotonic"] -= 3600
    d._evict_stale_sessions()
    assert "s1" in d._session_states
    # A background result or a peer's message is not the work going on: the
    # agent is still owed its carry-on line. A person's prompt is.
    for nobody in ("machine_prompt", "peer_prompt"):
        await d._handle_message(
            {"event": "dismiss", "hook": "UserPromptSubmit",
             "session_id": "s1", "provider": "claude", nobody: True})
    assert d._session_states["s1"].get("quiet_paused_at")
    await d._handle_message(
        {"event": "dismiss", "hook": "UserPromptSubmit", "session_id": "s1",
         "provider": "claude"})
    assert not d._session_states["s1"].get("quiet_paused_at")


@pytest.mark.asyncio
async def test_two_are_woken_at_a_time_and_a_restart_forgets_none(
        tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    for sid in ("s1", "s2"):
        _session(d, sid, quiet_paused_at=time.time() - 60, hosted=True)
    # Paused while nobody listened: only the hook's note says so.
    _session(d, "s3", last_event=time.time() - 7200)
    d._persist_sessions()
    now = time.time()
    await _quiet(d)
    paths.QUIET_SESSIONS_DIR.mkdir()
    (paths.QUIET_SESSIONS_DIR / "s3.json").write_text(json.dumps(
        {"session_id": "s3", "at": now, "quiet_id": d._quiet_record["id"]}))
    d._quiet_record["until"] = now - 1
    d._quiet_record["start"] = now - 14400
    d._quiet_save()
    assert d._quiet_hold() == "easing"    # before any look at the clock
    # A hand-off waiting since before a four-hour quiet time.
    paths.CHIEF_LINES_PATH.write_text(json.dumps({"queued": {"t1": [
        {"text": "Build it", "at": now - 14460, "target": "mission"}]}}))

    again = BobDaemon(sessions_path=tmp_path / "sessions.json")
    again._quiet_load()
    again._chief_load_lines()
    again._quiet_read_notes()
    sent: list = []

    def steer(kind, sid, work, **kw):
        sent.append((kind, sid))
        future = asyncio.get_running_loop().create_future()
        future.set_result((True, ""))
        return future

    monkeypatch.setattr(again, "_steer_nowait", steer)
    for offset, count in ((0, 2), (10, 2), (46, 3)):
        await again._quiet_tick(now + offset)
        await asyncio.sleep(0)
        assert len(sent) == count, offset
        assert again._quiet_hold() == ("easing" if count < 3 else "")
    assert {kind for kind, _sid in sent} == {"quiet_resume"}
    assert not any(s.get("quiet_paused_at")
                   for s in again._session_states.values())
    await again._quiet_tick(now + 92)
    assert not paths.QUIET_TIME_PATH.exists()
    await again._chief_saves_done()
    # It has waited its own minute, not four hours: not handed back.
    assert now - json.loads(paths.CHIEF_LINES_PATH.read_text())[
        "queued"]["t1"][0]["at"] < 200


@pytest.mark.asyncio
async def test_a_damaged_record_ends_it(tmp_path, monkeypatch):
    paths.QUIET_TIME_PATH.write_text("{not json")
    d = BobDaemon(headless=True)
    d._quiet_load()
    assert d._quiet_hold() == ""
    assert not paths.QUIET_TIME_PATH.exists()
    assert d.quiet_time_view(time.time())["state"] == "off"

    # A Deploy read from the file is never run; a press refused for a passing
    # reason is kept; a phone no longer paired deploys nothing.
    now, ran, refined = time.time(), [], [dispatch.COOLDOWN_REFUSAL, ""]
    batch = [f"A card: {dispatch.PROJECT_BUSY_REFUSAL}", ""]
    paths.QUIET_TIME_PATH.write_text(json.dumps(
        {"id": "q", "start": now - 60, "until": now + 60, "held": [
            {"verb": "deploy", "root": str(tmp_path)},
            {"verb": "refine", "card": "c"},
            {"verb": "refine_cards", "cards": ["a", "b"]}]}))

    async def deploy(root, pressed=None):
        ran.append((root, pressed))
        return True, ""

    async def refine(card):
        words = refined.pop(0)
        return not words, words

    async def refine_many(cards):
        words = batch.pop(0)
        return not words, words

    monkeypatch.setattr(d, "refine_cards", refine_many)
    monkeypatch.setattr(d, "start_deploy", deploy)
    monkeypatch.setattr(d, "refine_card", refine)
    d._board = SimpleNamespace(cards=list)
    d._quiet_load()
    assert [p["verb"] for p in d._quiet_record["held"]] == [
        "refine", "refine_cards"]
    lead = {"tab": "t1", "terminal": "h1", "label": "Alpha"}
    d._quiet_keep_deploy("/q", lead)
    d._quiet_deploys = (*d._quiet_deploys,
                        {"root": "/p", "at": now, "device": "gone"})
    await _over(d, now)
    # The Lead that pressed it may still answer that deploy's question.
    assert len(d._quiet_record["held"]) == 2 and ran == [("/q", lead)]
    assert d._quiet_deploys == ()
    # One agent that still cannot be woken holds the presses up no longer than
    # the easing, and is itself not forgotten.
    _session(d, "s1", quiet_paused_at=now)
    with monkeypatch.context() as m:
        m.setattr(d, "_question_open", lambda sid: True)
        await d._quiet_tick(now + 60)
        assert refined and batch
        d._quiet_record["easing_since"] = now - 1000
        await d._quiet_tick(now + 1000)
    assert refined == batch == []
    assert d._quiet_paused_ids() == ["s1"] and d._quiet_record["ended"]
    d._session_states.pop("s1")
    await d._quiet_tick(now + 3600)
    assert d._quiet_record is None

    # A record that cannot be written is a refusal, never a quiet in memory.
    def full(*a, **k):
        raise OSError("full")

    monkeypatch.setattr(paths, "atomic_write_json", full)
    ok, _detail = await d.quiet_time_set("start", {"length": "1h"})
    assert not ok and d._quiet_hold() == ""
