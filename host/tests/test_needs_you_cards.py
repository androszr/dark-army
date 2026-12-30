"""One published answer for cards whose assistant has gone, on both clients."""
from pathlib import Path

import pytest

from dark_army_daemon import board_queue, merges
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


def _board_daemon(tmp_path):
    daemon = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    return daemon, store


def _bind(daemon, store, session_id="s1"):
    daemon._session_states[session_id] = {"pid": 4242, "last_event": 0}


def _running(*session_ids):
    return {"running": [{"session_id": sid} for sid in session_ids],
            "waiting": [], "sleeping": [], "finished": []}


@pytest.mark.parametrize("fields, active, expected", [
    ({"link_state": "ended"}, None, True),
    ({"link_state": "live"}, {"s1"}, False),
    ({"link_state": "live"}, set(), True),
    ({"link_state": "live"}, None, False),
    ({"link_state": "dispatching"}, set(), False),
    ({"session_id": ""}, set(), False),
    ({"column_name": "backlog"}, set(), False),
    ({"column_name": "prep"}, set(), False),
    ({"closed_by": "s1"}, set(), False),
    ({"column_name": "done"}, set(), False),
    ({"link_state": ""}, set(), False),
])
def test_predicate(fields, active, expected):
    card = {"column_name": "in_progress", "session_id": "s1",
            "link_state": "ended", "closed_by": ""}
    card.update(fields)
    assert board_queue.needs_you(card, active) is expected


def test_no_card_needs_nobody():
    assert board_queue.needs_you(None, set()) is False


@pytest.mark.parametrize("mid_turn, expected", [
    (None, True), (set(), True), ({"other"}, True), ({"s1"}, False),
])
def test_a_session_lost_mid_turn_is_working_not_lost(mid_turn, expected):
    """Silence inside a turn is a long tool call, not an abandoned card."""
    card = {"column_name": "in_progress", "session_id": "s1",
            "link_state": "live", "closed_by": ""}
    assert board_queue.needs_you(card, set(), mid_turn) is expected


def test_an_ended_link_asks_for_a_person_whatever_the_last_state_was():
    """The mid-turn reading softens silence alone; a real end still counts."""
    card = {"column_name": "in_progress", "session_id": "s1",
            "link_state": "ended", "closed_by": ""}
    assert board_queue.needs_you(card, set(), {"s1"}) is True


def _tombstone(daemon, sid, reason, state):
    daemon._finished[sid] = {"end_reason": reason, "stub": {"state": state},
                             "finished_at": 0.0, "finished_mono": 0.0}


@pytest.mark.parametrize("reason, states, expected", [
    # Wall-clock eviction mid-turn: the terminal, the process and the work
    # are all where they were, so the card is not the person's problem yet.
    ("evicted", ("working",), False),
    # Quiet because the turn ended — the case the predicate was built for.
    ("evicted", ("", "idle"), True),
    # A dead process is a real end, never merely our bookkeeping.
    ("no process", ("working",), True),
])
def test_the_snapshot_reads_the_tombstone(tmp_path, reason, states, expected):
    daemon, store = _board_daemon(tmp_path)
    try:
        card, _ = store.create({"title": "mine", "project": "bob"})
        store.bind_session(card["id"], "s1")
        _bind(daemon, store)
        daemon._agents_snapshot_cache = _running("s1")
        daemon._session_states.pop("s1")
        for state in states:
            _tombstone(daemon, "s1", reason, state)
            row = next(c for c in daemon._build_board_state()["cards"]
                       if c["id"] == card["id"])
            assert row["needs_you"] is expected, repr(state)
    finally:
        store.close()


def test_a_session_evicted_mid_turn_buys_no_needs_you_frame(tmp_path):
    """The drift check reads the same tombstone the snapshot does."""
    daemon, store = _board_daemon(tmp_path)
    try:
        # The cost-and-time line's own drift term is a sibling with its own
        # tests (`test_run_figures.py`); hold it still so this asserts on
        # the needs-you bit alone.
        daemon._run_figures_drifted = lambda: False
        card, _ = store.create({"title": "mine", "project": "bob"})
        store.bind_session(card["id"], "s1")
        _bind(daemon, store)
        daemon._reconcile_board(_running("s1"))
        daemon._session_states.pop("s1")
        _tombstone(daemon, "s1", "evicted", "working")
        assert daemon._reconcile_board(_running("s1")) is False
        # Thinking is mid-turn too.
        _tombstone(daemon, "s1", "evicted", "thinking")
        row = next(c for c in daemon._build_board_state()["cards"]
                   if c["id"] == card["id"])
        assert row["needs_you"] is False
        assert daemon._needs_you_seen == {card["id"]: False}
        # The tombstone expiring is a change the person must see.
        daemon._finished.pop("s1")
        assert daemon._reconcile_board(_running("s1")) is True
        assert daemon._needs_you_seen == {card["id"]: True}
    finally:
        store.close()


@pytest.mark.parametrize("state, active, expected", [
    ("ended", False, True), ("live", True, False), ("live", False, True),
])
def test_snapshot_publishes_the_decision(tmp_path, state, active, expected):
    daemon, store = _board_daemon(tmp_path)
    try:
        card, _ = store.create({"title": "mine", "project": "bob"})
        store.bind_session(card["id"], "s1")
        _bind(daemon, store)
        daemon._agents_snapshot_cache = _running("s1")
        if not active:
            daemon._session_states.pop("s1")
        if state == "ended":
            store.mark_ended(card["id"])
        row = next(c for c in daemon._build_board_state()["cards"]
                   if c["id"] == card["id"])
        assert row["needs_you"] is expected
        assert "needs_you" not in store.get(card["id"])
    finally:
        store.close()


def test_a_waiting_session_is_still_present(tmp_path):
    daemon, store = _board_daemon(tmp_path)
    try:
        card, _ = store.create({"title": "mine", "project": "bob"})
        store.bind_session(card["id"], "s1")
        _bind(daemon, store)
        daemon._session_states["s1"]["state"] = "waiting"
        daemon._agents_snapshot_cache = {"waiting": [{"session_id": "s1"}]}
        assert daemon._build_board_state()["cards"][0]["needs_you"] is False
    finally:
        store.close()


def test_a_live_card_going_quiet_alone_buys_a_frame(tmp_path):
    daemon, store = _board_daemon(tmp_path)
    try:
        # The cost-and-time line's own drift term is a sibling with its own
        # tests (`test_run_figures.py`); hold it still so this asserts on
        # the needs-you bit alone.
        daemon._run_figures_drifted = lambda: False
        card, _ = store.create({"title": "mine", "project": "bob"})
        store.bind_session(card["id"], "s1")
        _bind(daemon, store)
        daemon._reconcile_board(_running("s1"))
        assert daemon._reconcile_board(_running("s1")) is False
        daemon._session_states.pop("s1")
        assert daemon._reconcile_board(_running("s1")) is True
        assert daemon._needs_you_seen == {card["id"]: True}
        assert daemon._reconcile_board(_running("s1")) is False
        _bind(daemon, store)
        assert daemon._reconcile_board(_running("s1")) is True
        assert daemon._needs_you_seen == {card["id"]: False}
    finally:
        store.close()


def test_prep_cards_do_not_enter_the_drift_map(tmp_path):
    daemon, store = _board_daemon(tmp_path)
    try:
        card, _ = store.create({"title": "mine", "project": "bob"})
        store.bind_session(card["id"], "s1")
        store.mark_ended(card["id"])
        store.update(card["id"], {"column_name": "prep"})
        assert daemon._needs_you_drifted(store.cards(), active=set()) is False
        assert daemon._needs_you_seen == {}
    finally:
        store.close()


def test_existing_verbs_are_chosen_on_both_phone_doors():
    for verb in ("board_update", "board_reset"):
        assert verb in ApiServer.LAN_ACTIONS
        assert verb in ApiServer.REMOTE_ACTIONS


def test_send_back_rule_matches_dispatch_expiry():
    root = Path(__file__).resolve().parents[2]
    panel = (root / "panel/Sources/BobPanel/BoardModels.swift").read_text()
    daemon = (root / "host/dark_army_daemon/daemon_board.py").read_text()
    assert "var sendBackColumn: BoardColumn { planPath.isEmpty ? .prep : .backlog }" in panel
    assert '"backlog" if str(card.get("plan_path")' in daemon


def _merge_stops(daemon, store, cid, row, chief, monkeypatch):
    """Every way a merge stops for good, with a reviewed card and nobody
    there: listed with its reason, gone on the next press, back after it."""
    assert store.mark_reviewed(cid)
    for state, note, kind, said in (
            ("conflict", "clashed in a.py", "conflict", "clashed"),
            ("checks_failed", "host tests failed", "checks_failed", "failed"),
            ("blocked", merges.OVERLAP_REFUSAL.format("a.py"), "unsaved",
             "a.py"),
            ("blocked", merges.DIRTY_FOLDER_REFUSAL, "folder_dirty", "folder"),
            ("blocked", merges.TIP_CHANGED_REFUSAL, "blocked", "branch")):
        store.record_merge(cid, state, note)
        seen = row()
        assert seen["needs_you"] is True, kind
        assert seen["needs_you_mark"] == seen["merge_stop_mark"]
        assert seen["merge_stop_mark"].startswith(f"merge_stop:{kind}:")
        assert said in seen["needs_you_line"]
        store.record_merge(cid, "", "")             # pressed again
        assert row()["needs_you"] is False

    store.record_merge(cid, "conflict", "clashed in a.py")
    mark = row()["merge_stop_mark"]
    # A Lead who follows but was not told does not carry it.
    daemon._card_leads = {cid: "Vex"}
    for told, listed in (({}, True), ({cid: mark}, False),
                         ({cid: "merge_stop:conflict:0"}, True)):
        daemon._card_leads_told = told
        assert row()["needs_you"] is listed
    daemon._card_leads_told = {}
    for name, value in (("_review_merge_running", lambda c: True),
                        ("_merge_continuing", frozenset({cid})),
                        ("_batch_of", lambda c: {"cards": [cid], "head": cid}),
                        ("_merge_fixer", lambda c, p: (True, ""))):
        with monkeypatch.context() as m:
            m.setattr(daemon, name, value)
            assert row()["needs_you"] is False, name

    daemon._reconcile_board(_running())
    chief["sid"] = "bob"
    assert daemon._reconcile_board(_running()) is True
    assert daemon._reconcile_board(_running()) is False
    chief["sid"] = ""
    # Dismissed, then pressed again and stopped the same way: listed again.
    from dark_army_daemon import inbox_ack
    daemon._refresh_board_state()
    kind_fp = inbox_ack.card_kind_and_fp(row())
    daemon._inbox_acks.ack("c:" + cid, *kind_fp)
    store.record_merge(cid, "", "")
    daemon._refresh_board_state()
    assert daemon._inbox_acks.records() == []
    store.record_merge(cid, "conflict", "clashed in a.py")
    assert row()["needs_you"] is True

    # A STOP on approved test limits is none, until the branch changes.
    store.record_merge(cid, "", "")
    store.record_review_verdict(cid, "stop", "c" * 40)
    word = ["approved"]
    monkeypatch.setattr(daemon, "_limits_stop", lambda card: word[0])
    seen = row()
    assert seen["needs_you"] is False and "merge_stop_mark" not in seen
    word[0] = "changed"
    assert row()["needs_you"] is True


def test_stop_unwatched_asks_when_nobody_carries_the_verdict(tmp_path,
                                                             monkeypatch):
    """A review's STOP belongs to the Chief Agent or the card's Lead while one
    is there; with neither, the card itself calls the person."""
    daemon, store = _board_daemon(tmp_path)
    try:
        card, _ = store.create({"title": "mine", "project": "bob"})
        cid = card["id"]
        store.update(cid, {"column_name": "done"}, bump=False)
        store.record_review_verdict(cid, "stop", "a" * 40)

        def row():
            return next(c for c in daemon._build_board_state()["cards"]
                        if c["id"] == cid)

        chief = {"sid": ""}
        monkeypatch.setattr(daemon, "_chief_session_id", lambda: chief["sid"])
        seen = row()
        assert seen["needs_you"] is True
        assert seen["needs_you_mark"] == "review_stop:" + "a" * 40
        assert "said STOP" in seen["needs_you_line"]
        # A new version judged is a new ask; the mark is what a dismissal keeps.
        store.record_review_verdict(cid, "stop", "b" * 40)
        assert row()["needs_you_mark"] == "review_stop:" + "b" * 40
        daemon._run_figures_drifted = lambda: False
        daemon._reconcile_board(_running())
        # Dismissed, it stays so while the Chief Agent comes and goes.
        from dark_army_daemon import inbox_ack
        daemon._inbox_acks = inbox_ack.InboxAckStore(None)
        daemon._agents_snapshot_cache = {}
        kind, fp = inbox_ack.card_kind_and_fp(row())
        daemon._inbox_acks.ack("c:" + cid, kind, fp)
        for sid in ("bob", ""):
            chief["sid"] = sid
            daemon._refresh_board_state()
            assert [a["fp"] for a in daemon._inbox_acks.records()] == [fp]
        chief["sid"] = "bob"
        assert row()["needs_you"] is False
        assert daemon._reconcile_board(_running()) is True   # it clears itself
        chief["sid"] = ""
        assert row()["needs_you"] is True
        monkeypatch.setattr(daemon, "_review_merge_running", lambda c: True)
        assert row()["needs_you"] is False
        monkeypatch.undo()
        monkeypatch.setattr(daemon, "_chief_session_id", lambda: chief["sid"])
        store.record_review_verdict(cid, "ship", "b" * 40)
        assert row()["needs_you"] is False
        _merge_stops(daemon, store, cid, row, chief, monkeypatch)
    finally:
        store.close()
