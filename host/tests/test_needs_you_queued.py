"""A card that only waits in the queue is not in Needs you, and each stop of a
card carries its own mark (card c00a7fec). Temporary stores only."""
import asyncio
import json

from dark_army_daemon import bearings, board_queue, inbox_ack
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


def _daemon(tmp_path):
    daemon = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    daemon._inbox_acks = inbox_ack.InboxAckStore(tmp_path / "inbox.json")
    return daemon, store


def _ended(store, title="mine", sid="s1", when=1000.0):
    card, _ = store.create({"title": title, "project": "bob"})
    store.bind_session(card["id"], sid)
    store.mark_ended(card["id"], when)
    return card["id"]


def _published(daemon, cid):
    daemon._refresh_board_state()
    return next(c for c in daemon._board_state["cards"] if c["id"] == cid)


def _queue(store, cid):
    store.update(cid, {"queue_state": "queued", "queued_at": 5.0})


def _key(row):
    return ("c:" + row["id"], *inbox_ack.card_kind_and_fp(row))


def test_a_queued_card_with_an_ended_run_is_not_waiting(tmp_path):
    daemon, store = _daemon(tmp_path)
    try:
        cid = _ended(store)
        _queue(store, cid)
        row = _published(daemon, cid)
        assert row["needs_you"] is False
        assert "needs_you_line" not in row and "needs_you_mark" not in row
    finally:
        store.close()


def test_a_lost_queue_place_brings_it_back(tmp_path):
    daemon, store = _daemon(tmp_path)
    try:
        cid = _ended(store)
        _queue(store, cid)
        assert _published(daemon, cid)["needs_you"] is False
        store.update(cid, {"queue_state": "", "queued_at": None})
        row = _published(daemon, cid)
        assert row["needs_you"] is True
        assert row["needs_you_line"] == (
            "The run stopped before the card was closed: start it again, "
            "send it back or mark it done.")
        assert row["needs_you_mark"] == "s1:1000"
    finally:
        store.close()


def test_a_refused_queued_start_is_back_with_its_error(tmp_path):
    daemon, store = _daemon(tmp_path)
    try:
        cid = _ended(store)
        _queue(store, cid)

        async def run():
            await daemon._queue_hard_refusal(store.get(cid), "no such folder", True)

        asyncio.run(run())
        row = _published(daemon, cid)
        assert row["needs_you"] is True
        assert row["dispatch_error"] == "no such folder"
    finally:
        store.close()


def test_a_card_being_prepared_is_not_waiting_and_is_after_a_failure(tmp_path):
    daemon, store = _daemon(tmp_path)
    try:
        cid = _ended(store)
        daemon._worktree_preparing = {cid: {"phase": "create", "steps": (),
                                            "token": "t"}}
        assert _published(daemon, cid)["needs_you"] is False
        daemon._pop_preparing(cid, "t")
        store.update(cid, {"dispatch_error": "setup failed"})
        assert _published(daemon, cid)["needs_you"] is True
    finally:
        store.close()


def test_the_drift_check_reads_the_preparing_map(tmp_path):
    daemon, store = _daemon(tmp_path)
    try:
        cid = _ended(store)
        cards = store.cards()
        daemon._needs_you_drifted(cards, active=set())
        assert daemon._needs_you_seen == {cid: True}
        daemon._worktree_preparing = {cid: {"token": "t"}}
        assert daemon._needs_you_drifted(cards, active=set()) is True
        assert daemon._needs_you_seen == {cid: False}
    finally:
        store.close()


def _seven():
    cards = [{"id": f"q{i}", "title": f"Queued {i}", "column_name": "in_progress",
              "session_id": f"s{i}", "link_state": "ended",
              "queue_state": "queued", "project": "bob"} for i in range(6)]
    cards.append({"id": "p", "title": "Nothing to build",
                  "column_name": "prep", "project": "bob",
                  "no_work_note": "it already works."})
    for card in cards:
        card["needs_you"] = board_queue.needs_you(card)
        if card["needs_you"]:
            card["needs_you_mark"] = board_queue.needs_you_mark(card)
    return cards


def test_the_seven_live_cases_leave_one_entry():
    cards = _seven()
    listed = [c for c in cards if c["needs_you"]]
    assert [c["id"] for c in listed] == ["p"]
    assert board_queue.needs_you_words(listed[0]) == (
        "nothing to do, it already works: delete the card or refine it again")


def test_bearings_counts_them_as_queued_and_says_nothing_untrue():
    cards = _seven()
    tally = bearings.tally({}, cards)
    assert tally["queued"] == 6 and tally["stuck"] == 0
    rows = bearings.underway({}, cards)
    assert rows and all("queued to start again" in r["text"] for r in rows)
    calls = bearings.needs_your_call({}, {}, (), cards, ())
    assert [c["text"] for c in calls] == [
        "Nothing to build: nothing to do, it already works: delete the card "
        "or refine it again"]
    assert "finished and wants a look" not in json.dumps([rows, calls])


def test_a_run_health_warning_does_not_make_a_queued_card_stuck():
    card = dict(_seven()[0], run_health={"attention": True, "stuck": 3})
    assert bearings.tally({}, [card])["stuck"] == 0
    assert "needs attention" not in bearings.underway({}, [card])[0]["text"]
    stopped = dict(card, queue_state="")
    assert "needs attention" in bearings.underway({}, [stopped])[0]["text"]
    # A large context or many fix rounds is a run at work, not a stuck one.
    big = dict(stopped, session_id="s", link_state="live",
               run_health={"attention": True})
    rows = {"running": [{"session_id": "s", "name": "Vex"}]}
    assert bearings.tally(rows, [big])["stuck"] == 0
    assert "needs attention" not in bearings.underway(rows, [big])[0]["text"]
    dead = dict(big, session_id="gone")
    assert bearings.tally(rows, [dead])["stuck"] == 1
    said = {"id": "x", "title": "X", "column_name": "done", "closed_by": "s",
            "review_verdict": "stop"}
    assert "not merged: the review said STOP" in bearings.needs_your_call(
        {}, {}, (), [said], ())[0]["text"]


def test_a_card_being_prepared_counts_as_queued():
    card = {"id": "a", "column_name": "in_progress", "session_id": "s",
            "link_state": "ended", "worktree_prepare": {"state": "running"}}
    assert bearings.tally({}, [card])["queued"] == 1


def test_a_queued_card_has_no_stop_signature():
    from dark_army_daemon.daemon_chief import ChiefMixin
    sig = ChiefMixin._card_stop_sig
    card = {"column_name": "in_progress", "link_state": "ended"}
    assert sig(card) == "ended"
    assert sig(dict(card, queue_state="queued")) == ""
    assert sig(dict(card, worktree_prepare={"state": "running"})) == ""


def test_quiet_and_batch_words():
    quiet = {"column_name": "in_progress", "session_id": "s", "link_state": "live"}
    assert board_queue.needs_you_words(quiet).startswith("its assistant went quiet")
    unsent = dict(quiet, answer_unsent=True, decision_question="Keep it?",
                  decision_undelivered="Your answer has not reached it yet: "
                                       "it could not be sent.")
    assert board_queue.needs_you(unsent)
    assert board_queue.needs_you_mark(unsent).startswith("answer_unsent:")
    assert board_queue.needs_you_line(unsent) == unsent["decision_undelivered"]
    member = dict(quiet, link_state="ended", batch_id="b")
    assert board_queue.needs_you_words(member) == (
        "the run stopped before the card was closed: send it back or mark it done")


def test_every_stop_has_its_own_mark(tmp_path):
    daemon, store = _daemon(tmp_path)
    try:
        cid = _ended(store, when=1000.5)
        first = _published(daemon, cid)
        store.bind_session(cid, "s1")
        store.mark_ended(cid, 2000.0)
        again = _published(daemon, cid)
        store.bind_session(cid, "s2")
        store.mark_ended(cid, 2000.0)
        other = _published(daemon, cid)
        assert len({_key(first), _key(again), _key(other)}) == 3
    finally:
        store.close()


def test_a_hide_survives_quiet_then_ended(tmp_path):
    daemon, store = _daemon(tmp_path)
    try:
        card, _ = store.create({"title": "mine", "project": "bob"})
        cid = card["id"]
        store.bind_session(cid, "s1")
        daemon._agents_snapshot_cache = {}
        quiet = _published(daemon, cid)
        assert quiet["needs_you_mark"] == "s1:0"
        daemon._inbox_acks.ack(*_key(quiet))
        store.mark_ended(cid, 3000.0)
        ended = _published(daemon, cid)
        assert inbox_ack.ack_set(daemon._inbox_acks.records()) == {_key(ended)}
    finally:
        store.close()


def test_a_hide_ends_when_the_card_is_queued(tmp_path):
    daemon, store = _daemon(tmp_path)
    try:
        cid = _ended(store)
        daemon._agents_snapshot_cache = {}
        daemon._inbox_acks.ack(*_key(_published(daemon, cid)))
        _queue(store, cid)
        _published(daemon, cid)
        assert daemon._inbox_acks.records() == []
    finally:
        store.close()


def test_a_hide_is_kept_before_the_first_agents_snapshot(tmp_path):
    daemon, store = _daemon(tmp_path)
    try:
        cid = _ended(store)
        _queue(store, cid)
        daemon._inbox_acks.ack("c:" + cid, "ended_work", "ended_work:old")
        assert "_agents_snapshot_cache" not in daemon.__dict__
        daemon._refresh_board_state()
        assert len(daemon._inbox_acks.records()) == 1
    finally:
        store.close()


def test_settle_leaves_other_kinds_and_unknown_cards(tmp_path):
    acks = inbox_ack.InboxAckStore(tmp_path / "a.json")
    acks.ack("c:1", "manual_check", "manual_check:x")
    acks.ack("c:2", "ended_work", "ended_work:x")
    acks.settle_ended({"c:1": None})
    assert [r["key"] for r in acks.records()] == ["c:1", "c:2"]


def test_an_old_phone_can_still_dismiss_and_sees_it_hidden(tmp_path):
    daemon, store = _daemon(tmp_path)
    try:
        cid = _ended(store)
        daemon._agents_snapshot_cache = {}
        row = _published(daemon, cid)
        legacy = inbox_ack.LEGACY_ENDED_FP

        async def run():
            return await daemon.ack_inbox("c:" + cid, "ended_work", legacy)

        ok, detail = asyncio.run(run())
        assert ok, detail
        assert inbox_ack.ack_set(daemon._inbox_acks.records()) == {_key(row)}
        published = daemon.inbox_snapshot()["acks"]
        assert {"key": "c:" + cid, "kind": "ended_work", "fp": legacy} in published
        assert len(published) == 2
        saved = json.loads((tmp_path / "inbox.json").read_text())["acks"]
        assert len(saved) == 1 and saved[0]["fp"] != legacy
    finally:
        store.close()
