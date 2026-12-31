"""The Map's Flow view: one lane per moving card (`card_flow.py`,
`daemon_card_flow.py`, `docs/fleet-map-contract.md`, *Flow*).

`compose_ms` at the foot is the speed check the plan runs by hand; it is not a
test."""
import os
import tempfile
import time
from pathlib import Path

import pytest

from dark_army_daemon import card_flow, daemon_card_flow
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

NOW = 1_700_000_000.0
MIN = 60.0


def spawns(*steps):
    return [[role, NOW - ago * MIN] for role, ago in steps]


def moment(kind, ago, card="a", reason="", root="/p"):
    return {"card_id": card, "kind": kind, "ts": NOW - ago * MIN,
            "reason": reason, "root": root}


def attempt(card, started, ended=None, root="/p", disposition=None):
    return {"card_id": card, "root": root, "started_at": NOW - started * MIN,
            "ended_at": None if ended is None else NOW - ended * MIN,
            "disposition": disposition or ("open" if ended is None else "completed")}


def card(cid, column="in_progress", **fields):
    out = {"id": cid, "column_name": column, "title": "Card " + cid,
           "project": "p", "root": "/p", "root_key": "/p", "tool": "claude",
           "session_id": "s-" + cid, "being_worked": True,
           "dispatched_at": NOW - 40 * MIN}
    out.update(fields)
    return out


def facts(cards, moments=(), attempts=(), queue=(), **extra):
    out = {"cards": cards, "history": {"moments": list(moments),
                                       "attempts": list(attempts),
                                       "queue": list(queue)},
           "rows": {}, "reported": set(), "tickets": [], "runs": [],
           "projects": []}
    out.update(extra)
    return out


def flow(data):
    return card_flow.compose(data, usual=card_flow.usual(data["history"], NOW),
                             now=NOW)


def lanes(answer):
    return {lane["id"]: lane for lane in answer["lanes"]}


def store_at(path):
    store = BoardStore(path)
    store.connect()
    return store


def made(store, title="Card", column="prep", **fields):
    row, why = store.create({"title": title, "root": "/p", "project": "p",
                             "tool": "claude", "prompt": "go",
                             "column_name": column})
    assert row is not None, why
    if fields:
        store._conn.execute(
            f"UPDATE cards SET {', '.join(k + ' = ?' for k in fields)} WHERE id = ?",
            (*fields.values(), row["id"]))
        store._conn.commit()
    return store.get(row["id"])


def moments_of(store, kind):
    return [m for m in store.flow_history(0)["moments"] if m["kind"] == kind]


def daemon_with(store, tmp_path, sid, *steps):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d._board = store
    d._session_states[sid] = {"subagent_spawns": spawns(*steps)}
    return d


def test_helper_starts_tell_building_checking_and_each_repair_round(tmp_path):
    store = store_at(tmp_path / "board.db")
    a = made(store, column="in_progress", dispatched_at=NOW - 100 * MIN)
    d = daemon_with(store, tmp_path, "s", ("general-purpose", 99), ("bc-implementer", 90),
                    ("bc-verifier", 70), ("bc-bug-auditor", 69),
                    ("bc-implementer", 50), ("bc-verifier", 40),
                    ("x-implementer", 20), ("web-fetch", 10))
    d._flow_note_helpers(a, "s", None, None)
    d._flow_note_helpers(a, "s", None, None)
    got = [(m["kind"], round((NOW - m["ts"]) / MIN))
           for m in store.flow_history(0)["moments"]]
    assert got == [("flow_checking", 70), ("flow_repairing", 50),
                   ("flow_checking", 40), ("flow_repairing", 20)]
    run = {"start": NOW - 100 * MIN, "end": None, "silent": False}
    story = card_flow.story(run, store.flow_history(0)["moments"])
    assert [(step, round((NOW - since) / MIN)) for step, since, _end in story] == [
        ("build", 100), ("check", 70), ("repair", 50)]
    lane = lanes(flow(facts([card("a", dispatched_at=NOW - 100 * MIN)],
                            [dict(m, card_id="a") for m in
                             store.flow_history(0)["moments"]],
                            [attempt("a", 100)])))["a"]
    assert (lane["column"], lane["doing"]) == ("repair", "Repairing, round 2")

    # A helper Dark Army cannot name yet stops the pass: nothing is guessed.
    b = made(store, title="B", column="in_progress", dispatched_at=NOW - 100 * MIN)
    d._session_states["u"] = {"subagent_spawns": spawns(
        ("a5ef36af63236e492", 90), ("bc-verifier", 80))}
    d._flow_note_helpers(b, "u", None, None)
    assert [m for m in store.flow_history(0)["moments"]
            if m["card_id"] == b["id"]] == []


def test_a_run_without_steps_keeps_one_stretch_and_says_so():
    answer = flow(facts(
        [card("codex", tool="codex"), card("quiet"),
         card("young", dispatched_at=NOW - 5 * MIN),
         card("built", dispatched_at=NOW - 40 * MIN),
         card("done", "done", worktree_branch="card/x", done_at=NOW - 5 * MIN)],
        attempts=[attempt("codex", 2), attempt("done", 60, 5)],
        reported={"built"}))
    got = lanes(answer)
    joined = ("build_check", "build", ["check"], "This run reports no steps")
    assert [(got[c]["step"], got[c]["column"], got[c]["skipped"], got[c]["line"])
            for c in ("codex", "quiet")] == [joined, joined]
    assert got["young"]["step"] == got["built"]["step"] == "build"
    assert got["young"]["line"] == ""
    assert got["done"]["column"] == "wait"
    assert [p["column"] for p in got["done"]["past"]] == ["build"]
    assert got["done"]["skipped"] == ["check", "repair"]

    # Only a red run is a failed one: a killed, turned back or unstarted one
    # proves nothing.
    def noted(code):
        return flow(facts([card("t", worktree_path="/p/t")],
                          runs=[{"ended": "own", "code": code, "cwd": "/p/t",
                                 "at": NOW - MIN}]))["lanes"][0]["note"]

    assert [noted(c) for c in (0, -9, 75, 76, 126, 127, 130, 137)] == [""] * 8
    assert noted(1) == "a test run failed"


def test_usual_needs_ten_and_amber_is_only_above_the_85th():
    def history(n):
        return [attempt(f"old{i}", 1000 + i * 10, 1000 + i * 10 - i, root="/p")
                for i in range(1, n + 1)]

    def lane(n, age):
        return lanes(flow(facts(
            [card("a", dispatched_at=NOW - age * MIN)],
            attempts=history(n) + [attempt("a", age)], reported={"a"})))["a"]

    # Finished runs with no checker are build_check, never build.
    short = [dict(a) for a in history(10)]
    builds = [moment("flow_checking", 1000 + i * 10 - i, card=a["card_id"])
              for i, a in enumerate(short, 1)]

    def build_lane(n, age):
        return lanes(flow(facts(
            [card("a", dispatched_at=NOW - age * MIN)],
            builds[:n], history(n) + [attempt("a", age)], reported={"a"})))["a"]

    nine = build_lane(9, 100)
    assert (nine["known"], nine["half"], nine["state"]) == (False, 0, "moving")
    ten = build_lane(10, 9)
    assert (ten["known"], ten["half"], ten["slow_at"]) == (True, 5 * MIN, 9 * MIN)
    assert ten["state"] == "moving"
    assert build_lane(10, 10)["state"] == "slow"
    assert lane(10, 100)["known"] is False


def test_every_moving_card_has_one_lane_with_step_time_usual_and_state_in_order():
    cards = [
        card("queued", "backlog", queue_state="queued", queue_place=1,
             queued_at=NOW - 30 * MIN, queue_wait="Waits for a free place"),
        card("planning", "prep", refine_state="live", session_id=""),
        card("building"),
        card("idle", being_worked=False, dispatched_at=NOW - 80 * MIN),
        card("waiting", "done", worktree_branch="card/w", done_at=NOW - 20 * MIN),
        card("reviewing", "done", worktree_branch="card/r", done_at=NOW - 50 * MIN,
             merge_spot={"state": "reviewing", "since": NOW - MIN},
             review_since=NOW - 4 * MIN,
             review_session_id="rev"),
        card("merged", "done", worktree_branch="card/m", merge_state="merged",
             done_at=NOW - 60 * MIN),
        card("old", "done", worktree_branch="card/o", merge_state="merged",
             done_at=NOW - 600 * MIN),
        card("main", "done", done_at=NOW - MIN),
        card("goal", kind="goal"), card("scout", kind="scout"),
        card("idea", "prep", refine_state="", session_id=""),
    ]
    moments = [moment("refine_started", 6, "planning"),
               moment("flow_merged", 5, "merged"),
               moment("flow_merged", 300, "old")]
    answer = flow(facts(cards, moments, rows={"rev": "Vex", "s-building": "Zosia"}))
    assert [(lane["id"], lane["column"], lane["state"]) for lane in answer["lanes"]] == [
        ("merged", "main", "merged"), ("reviewing", "merge", "moving"),
        ("waiting", "wait", "waiting"), ("idle", "build", "waiting"),
        ("building", "build", "moving"), ("queued", "start", "waiting"),
        ("planning", "start", "waiting")]
    got = lanes(answer)
    assert got["reviewing"]["since"] == NOW - 4 * MIN
    assert got["planning"]["step"] == "plan"
    assert got["planning"]["since"] == NOW - 6 * MIN
    assert got["planning"]["doing"] == "Being planned"
    assert got["queued"]["line"] == "Waits for a free place"
    assert got["idle"]["line"] == "Nobody is working on it now"
    assert got["reviewing"]["face"] == "vex"
    assert got["building"]["face"] == "zosia"
    assert got["idle"]["face"] == ""
    assert got["waiting"]["since"] == NOW - 20 * MIN
    assert answer["say"] == {"tone": "calm", "lane": "",
                             "line": "7 in the normal range"}
    assert [c["id"] for c in answer["columns"]] == [
        "start", "build", "check", "repair", "wait", "merge", "main"]
    assert flow(facts([]))["say"] == {"tone": "empty", "lane": "",
                                      "line": "Nothing is moving."}


def test_a_stop_is_red_says_why_with_no_path_and_shows_through_the_retry():
    stopped = card("a", "done", worktree_branch="card/a", merge_state="conflict",
                   merge_note="clash in /Users/me/secret.py",
                   done_at=NOW - 90 * MIN)
    moments = [moment("flow_merge_review", 40), moment("flow_merge_stopped", 30,
                                                       reason="conflict")]
    answer = flow(facts([stopped], moments, [attempt("a", 200, 90)]))
    lane = lanes(answer)["a"]
    assert (lane["column"], lane["state"], lane["doing"]) == ("merge", "stopped", "Stopped")
    assert lane["since"] == NOW - 30 * MIN
    assert lane["line"].startswith("Its changes clash with main")
    assert "/Users" not in repr(answer)
    assert answer["say"] == {"tone": "stopped", "lane": "a", "line": "1 stopped"}
    # The day's counts begin at this Mac's own midnight.
    midnight = answer["since_start"]["since"]
    assert time.localtime(midnight)[2:6] == (time.localtime(NOW)[2], 0, 0, 0)
    day = [dict(moments[1], ts=midnight + off) for off in (-1, 1)]
    assert flow(facts([stopped], day))["since_start"]["stopped"] == 1

    def retry(ago):
        again = card("a", "done", worktree_branch="card/a", done_at=NOW - 90 * MIN,
                     merge_spot={"state": "reviewing", "since": NOW - ago * MIN})
        return lanes(flow(facts([again], moments, [attempt("a", 200, 90)])))["a"]

    lane = retry(7)
    second = card("a", "done", worktree_branch="card/a", done_at=NOW - 90 * MIN,
                  review_since=NOW - 40 * MIN, round_started=NOW - 2 * MIN)
    again = lanes(flow(facts([second], moments, [attempt("a", 200, 90)])))["a"]
    assert (again["state"], again["since"]) == ("retrying", NOW - 40 * MIN)
    assert (lane["state"], lane["doing"]) == ("retrying", "Stopped, trying again")
    assert lane["line"].startswith("Its changes clash with main")
    assert retry(9)["state"] == "moving"


def test_queued_cards_fold_after_three_and_goals_and_scouts_have_no_lane():
    queued = [card(f"q{i}", "backlog", queue_state="queued", queue_place=i,
                   queued_at=NOW - (10 + i) * MIN,
                   queue_reason="Queued: 1 agent is working") for i in range(1, 8)]
    answer = flow(facts(queued + [
        card("g", "backlog", kind="goal", queue_state="queued", queue_place=1),
        card("s", "backlog", kind="scout", queue_state="queued", queue_place=1)]))
    assert [lane["id"] for lane in answer["lanes"]] == ["q3", "q2", "q1"]
    assert answer["waiting"] == {"count": 7, "more": 4, "oldest": NOW - 17 * MIN,
                                 "line": "4 more waiting to start"}
    many = [card(f"b{i}", dispatched_at=NOW - i * MIN) for i in range(1, 66)]
    answer = flow(facts(many))
    assert len(answer["lanes"]) == 60 and answer["more"] == 5


def test_record_merge_stamps_a_change_once(tmp_path, monkeypatch):
    store = store_at(tmp_path / "board.db")
    a = made(store, column="done")
    store.record_merge(a["id"], "")
    store.record_merge(a["id"], "blocked", "tests")
    store.record_merge(a["id"], "blocked", "tests again")
    store.record_merge(a["id"], "merged")
    store.record_merge(a["id"], "merged", "again")
    # A scout's and a goal's runs and waits are no project's usual.
    for kind in ("scout", "goal", ""):
        row = made(store, title=kind or "plain", column="done", kind=kind)
        store._conn.execute(
            "INSERT OR IGNORE INTO lifecycle_cards(card_id,root,title,tracking_since)"
            " VALUES(?,'/p','t',0)", (row["id"],))
        store._conn.execute(
            "INSERT INTO lifecycle_attempts(card_id,started_at,ended_at,disposition,"
            "phase,sequence) VALUES(?,1,2,'completed','implementation',1)",
            (row["id"],))
        store._conn.execute(
            "INSERT INTO lifecycle_episodes(card_id,kind,started_at,ended_at,"
            "disposition,provenance) VALUES(?,'queue',1,2,'completed','queue')",
            (row["id"],))
    store._conn.commit()
    got = store.flow_history(0)
    assert [r["card_id"] for r in got["attempts"]] == [row["id"]]
    assert [r["card_id"] for r in got["queue"]] == [row["id"]]
    assert [(m["kind"], m["reason"]) for m in store.flow_history(0)["moments"]
            if m["kind"].startswith("flow_")] == [
        ("flow_merge_stopped", "blocked"), ("flow_merged", "")]

    def broken(*_a, **_k):
        raise RuntimeError("ledger")

    monkeypatch.setattr(store, "_flow_moment_locked", broken)
    b = made(store, title="B", column="done")
    row, _ = store.record_merge(b["id"], "conflict", "no")
    assert row["merge_state"] == "conflict"
    assert len(moments_of(store, "flow_merge_stopped")) == 1


def test_one_reconcile_pass_records_starts_and_a_batch_review_without_writing_cards(
        tmp_path, monkeypatch):
    store = store_at(tmp_path / "board.db")
    building = made(store, title="A", column="in_progress", session_id="s",
                    link_state="live", dispatched_at=NOW - 100 * MIN)
    head = made(store, title="Head", column="done", worktree_branch="card/h")
    member = made(store, title="Member", column="done", worktree_branch="card/m")
    d = daemon_with(store, tmp_path, "s", ("bc-implementer", 90), ("bc-verifier", 70))
    d._batch_put({"token": "t", "head": head["id"],
                  "cards": [head["id"], member["id"]]})
    d._consults[head["id"]] = {"purpose": "review_merge", "started": NOW - 3 * MIN,
                               "session_id": "r"}
    monkeypatch.setattr(d, "_record_card_stages", lambda *a, **k: False)
    monkeypatch.setattr(d, "_bind_consults", lambda *a, **k: False)
    store._conn.executescript(
        "CREATE TEMP TABLE seen(n); CREATE TEMP TRIGGER w AFTER UPDATE ON cards "
        "BEGIN INSERT INTO seen VALUES(1); END;")
    snapshot = {"running": [{"session_id": "s"}]}
    d._reconcile_board(snapshot)
    d._reconcile_board(snapshot)
    assert store._conn.execute("SELECT COUNT(*) FROM seen").fetchone()[0] == 0
    # The same press, waiting to land and then merging, writes nothing new.
    pressed = d._consults.pop(head["id"])["started"]
    d._review_merge_pending[head["id"]] = {"since": NOW - 60, "review_since": pressed}
    d._reconcile_board(snapshot)
    del d._review_merge_pending[head["id"]]
    d._merging = {head["id"]: {"root": "/p", "since": NOW, "review_since": pressed}}
    d._reconcile_board(snapshot)
    got = sorted((m["kind"], m["card_id"]) for m in store.flow_history(0)["moments"])
    assert got == sorted([("flow_checking", building["id"]),
                          ("flow_merge_review", head["id"]),
                          ("flow_merge_review", member["id"])])

    # A round Dark Army starts after a stop: the merge is still timed from the
    # press, and a card waiting for that round's room keeps the clock.
    del d._merging[head["id"]]
    d._consults[head["id"]] = {"purpose": "review_merge", "started": NOW + 60,
                               "review_since": pressed}
    d._reconcile_board(snapshot)
    marks = [m for m in store.flow_history(0)["moments"]
             if m["card_id"] == head["id"]]
    marks[1:1] = [dict(marks[0], kind="flow_merge_stopped", ts=NOW)]
    marks.append(dict(marks[0], kind="flow_merged", ts=NOW + 200))
    assert card_flow.usual({"moments": marks}, NOW + 300)[("/p", "merge")][0] \
        == NOW + 200 - pressed
    assert daemon_card_flow.press_start(
        "h", {}, {}, {}, {"h": {"verb": "review_merge"}},
        {"h": {"review_since": pressed}}) == pressed


@pytest.mark.asyncio
async def test_the_answer_holds_the_asked_projects_and_follows_the_board(
        tmp_path, monkeypatch):
    store = store_at(tmp_path / "board.db")
    now = time.time()
    # Finished days ago and never merged: the board's own frame leaves it off.
    old = made(store, title="Old", column="done", worktree_branch="card/o",
               worktree_path="/p/o", done_at=now - 3 * 86400)
    made(store, title="Other", column="done", worktree_branch="card/x",
         project="q", root="/q", done_at=now - 60)
    line = tmp_path / "heavy-suite.lock.queue"
    line.mkdir()
    monkeypatch.setattr(daemon_card_flow.paths, "STATE_DIR", tmp_path)
    for joined, pid in ((now - 300, os.getpid()), (now - 900, 2 ** 22 + 1)):
        (line / f"10-{int(joined * 1e9):020d}-{pid}").write_text('{"cwd": "/p/o"}')
    d = daemon_with(store, tmp_path, "s")
    clock = [1000.0]
    monkeypatch.setattr(daemon_card_flow.time, "monotonic", lambda: clock[0])
    assert (await d.card_flow_report(["p"]))["available"] is False
    d._board_state = {"cards": []}
    first = await d.card_flow_report(["p"])
    assert [(x["title"], x["column"], x["note"]) for x in first["lanes"]] == [
        ("Old", "wait", "in the test line 5 min")]
    assert first["since_start"]["in_test_line"] == 1
    assert len((await d.card_flow_report([]))["lanes"]) == 2
    assert await d.card_flow_report(["p"]) is first
    # Three seconds on, the pane's gap between asks, a change shows.
    store.record_merge(old["id"], "conflict", "no")
    clock[0] += 3
    assert [x["state"] for x in (await d.card_flow_report(["p"]))["lanes"]] == [
        "stopped"]


def compose_ms() -> float:
    """30 cards and 11,000 moments in a store on disk, the first answer, cold."""
    with tempfile.TemporaryDirectory() as folder:
        store = store_at(Path(folder) / "board.db")
        now = time.time()
        ids = [made(store, title=f"c{i}", column="in_progress" if i % 2 else "done",
                    dispatched_at=now - 600, worktree_branch="" if i % 2 else "card/x",
                    done_at=None if i % 2 else now - 60)["id"] for i in range(30)]
        rows = []
        for i in range(11_000):
            kind = ("flow_checking", "flow_repairing", "flow_merge_review",
                    "flow_merged")[i % 4]
            rows.append((ids[i % 30], now - 20 * 86400 + i * 100, kind))
        store._conn.executemany(
            "INSERT OR IGNORE INTO lifecycle_cards"
            "(card_id,root,title,tracking_since) VALUES(?,'/p','t',0)",
            [(cid,) for cid in ids])
        store._conn.executemany(
            "INSERT INTO lifecycle_boundaries(card_id,ts,kind) VALUES(?,?,?)", rows)
        store._conn.commit()
        d = BobDaemon(sessions_path=Path(folder) / "sessions.json")
        d._board = store
        d._board_state = {"cards": store.cards()}
        inputs = d._flow_inputs()
        began = time.perf_counter()
        answer = d._flow_compose_sync((), inputs, now)
        took = (time.perf_counter() - began) * 1000
        store.close()
        assert answer["available"] and answer["lanes"]
        return took
