"""One notification when a blocking question joins the person's queue
(`docs/session-state-contract.md`, *A blocking question in the queue is its
own alert*): a Lead that stops on a question is heard once, on the Mac and the
phone, and never twice after a re-send or a restart."""

from __future__ import annotations

import json
import time
from unittest.mock import MagicMock

import pytest

from dark_army_daemon import alerts, chief, lead_route, live_activity, paths
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar import banner_answers, notifier

ASK = "Question for the Chief Agent: Which folder?\n1. Docs\n2. Tests"
NOW = time.time()
#: The asking tab as the queue names it, which is how the alert names it.
WHO = chief.who_of("main", "Velvet")


@pytest.fixture(autouse=True)
def _fresh_now(monkeypatch):
    """`NOW` as each test begins: a whole run reaches this file minutes after
    reading it, and a hold on the reading's clock has run out by then."""
    monkeypatch.setitem(globals(), "NOW", time.time())


def _daemon(monkeypatch):
    """A daemon whose delivery and counting are recorded, not performed."""
    d = BobDaemon()
    d.rows, d.events = [], []
    monkeypatch.setattr(d, "_deliver_batch", lambda batch: d.rows.extend(batch))
    monkeypatch.setattr(d, "track_event",
                        lambda name, props=None: d.events.append((name, props)))
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    d._board_state = {"cards": []}
    d._agents_snapshot_cache = {
        "sleeping": [{"session_id": "l1", "nickname": "Velvet"}]}
    return d


def _ask(d, words=ASK, sid="l1", **more):
    return d._chief_ask_open(d._chief_state(), sid, "main", "Velvet", words,
                             NOW, **more)


def _outcomes(d):
    return [p["outcome"] for n, p in d.events if n == "queue_item_notified"]


def test_exactly_one_row_for_a_leads_blocking_question(monkeypatch):
    d = _daemon(monkeypatch)
    _ask(d)
    (row,) = d.rows
    assert (row["rule"], row["kind"]) == ("queue_blocking", "question")
    assert row["need"] == chief.QUEUE_NOTIFY_NEED
    assert row["session_id"] == "l1" and "Which folder?" in row["body"]
    assert not any("Which folder" in str(row[k])
                   for k in ("title", "subtitle", "need"))
    assert row["character"] and row["actions"] == ["reveal", "mute"]
    assert d._alerts[-1] == row
    assert [p for n, p in d.events if n == "queue_item_notified"] == [
        {"source": "delegate", "outcome": "raised"}]     # no words


def test_a_risky_question_and_a_card_item_say_nothing(monkeypatch):
    d = _daemon(monkeypatch)
    _ask(d, "Question for the Chief Agent: Push this?\n1. Push\n2. Hold")
    card = {"source": "card", "lane": "blocking", "question": "Which?"}
    d._queue_notify(d._chief_state(), card, NOW)
    d._queue_notify(d._chief_state(),
                    {"source": "chief", "lane": "next", "question": "A"}, NOW)
    assert d.rows == [] and _outcomes(d) == []


def test_the_chief_agents_own_blocking_item_is_announced(monkeypatch):
    d = _daemon(monkeypatch)
    ok, _ = d.chief_queue_file("bob", "Which colour?", ["Red", "Blue"])
    (row,) = d.rows
    assert ok and row["nickname"] == chief.NAME and row["session_id"] == "bob"


def test_a_question_a_card_already_buzzes_for_is_skipped(monkeypatch):
    d = _daemon(monkeypatch)
    d._board_state = {"cards": [{"id": "c1"},
                                {"id": "c2", "decision_due": True}]}
    d._lead_routes["c1"] = lead_route.Route(
        "c1", "w1", stage=lead_route.STAGE_PERSON, kind="question")
    monkeypatch.setattr(d, "_lead_route_filed", lambda *a: None)
    _ask(d, route_card="c1")        # climbed: the item itself stays unlinked
    assert d.chief_queue_file("bob", "Which colour?", ["Red", "Blue"],
                              card_id="c1")[0]
    assert d.chief_queue_file("bob", "Which size?", ["Big", "Small"],
                              card_id="c2")[0]
    assert d.rows == [] and _outcomes(d) == []
    del d._lead_routes["c1"]        # answered and closed
    _ask(d, "Question for the Chief Agent: Which name?", route_card="c1")
    assert _outcomes(d) == ["raised"]


def test_a_later_report_on_a_climbed_hand_off_is_not_announced(monkeypatch):
    d = _daemon(monkeypatch)
    state = d._chief_state()
    state["delegations"]["l1"] = {
        "target": "mission", "label": "Velvet", "at": NOW, "route": "c1"}
    d._lead_routes["c1"] = lead_route.Route(
        "c1", "w1", stage=lead_route.STAGE_PERSON)
    row = {"session_id": "l1", "last_text": "Started."}
    d._agents_snapshot_cache = {"sleeping": [row]}
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "main", "session_id": "l1", "label": "Velvet"}]
        if target == "mission" else [])
    d._chief_answers(state, NOW)
    row["last_text"] = ASK
    d._chief_asks(state, now=NOW)
    assert [a["card_id"] for a in state["open_asks"]] == [""]
    assert d.rows == []


def test_a_repeat_of_the_same_question_stays_silent(monkeypatch):
    d = _daemon(monkeypatch)
    first = _ask(d)
    assert _ask(d) == first
    assert len(d.rows) == 1 and _outcomes(d) == ["raised", "repeat"]


def test_restart_never_announces_a_question_already_waiting(monkeypatch):
    d = _daemon(monkeypatch)
    # The file a parent build left: an open item and no `notified` map.
    _ask(d)
    raw = json.loads(paths.CHIEF_QUEUE_PATH.read_text())
    del raw["notified"]
    paths.CHIEF_QUEUE_PATH.write_text(json.dumps(raw))
    again = _daemon(monkeypatch)
    again._chief_state()
    assert again.rows == []
    _ask(again)
    assert again.rows == [] and _outcomes(again) == ["repeat"]


def test_restart_remembers_a_question_that_has_left_the_queue(monkeypatch):
    d = _daemon(monkeypatch)
    assert d._chief_ask_settle(ask_id=_ask(d))
    again = _daemon(monkeypatch)
    ident = _ask(again)
    assert again.rows == [] and _outcomes(again) == ["repeat"]
    # Asked again after the memory has run out, with no save in between.
    assert again._chief_ask_settle(ask_id=ident)
    kept = again._chief_state()["notified"]
    kept.update({k: v - chief.QUEUE_NOTIFIED_FORGET_SECONDS - 1
                 for k, v in kept.items()})
    _ask(again)
    assert len(again.rows) == 1 and _outcomes(again) == ["repeat", "raised"]


def test_the_notified_map_reads_back_and_shrugs_off_damage(tmp_path):
    path = tmp_path / "q.json"
    chief.save_queue(path, [], notified={"a": 5.0})
    assert chief.load_notified(path) == {"a": 5.0}
    path.write_text(json.dumps({"notified": {"a": "x", "b": True, "c": 2}}))
    assert chief.load_notified(path) == {"c": 2.0}
    path.write_text(json.dumps({"version": 1, "items": [], "notified": [1]}))
    assert chief.load_notified(path) == {}
    path.write_text("{not json")
    assert chief.load_notified(path) == {}
    assert "notified" not in chief.queue_payload([])


def test_old_closed_keys_are_dropped_and_open_ones_kept():
    old = NOW - chief.QUEUE_NOTIFIED_FORGET_SECONDS - 1
    many = {f"k{i}": NOW - i for i in range(chief.QUEUE_NOTIFIED_MAX + 5)}
    kept = chief.prune_notified({**many, "open": old, "gone": old},
                                {"open"}, NOW)
    assert "open" in kept and "gone" not in kept
    assert len(kept) == chief.QUEUE_NOTIFIED_MAX + 1
    assert "k0" in kept and f"k{chief.QUEUE_NOTIFIED_MAX}" not in kept


def test_a_muted_agent_is_counted_as_told_and_not_retried(monkeypatch):
    d = _daemon(monkeypatch)
    d._alert_policy = alerts.AlertPolicy()
    d.mute_session_alerts("l1")
    _ask(d)
    d._alert_policy.unmute("l1")
    _ask(d)
    assert d.rows == [] and _outcomes(d) == ["muted", "repeat"]


def test_a_quiet_project_stays_silent(monkeypatch):
    d = _daemon(monkeypatch)
    monkeypatch.setattr(d, "_quiet_session_ids", lambda sids: set(sids))
    _ask(d)
    assert d.rows == [] and _outcomes(d) == ["quiet"]


def test_the_phone_keeps_it_and_offers_no_reply(monkeypatch):
    d = _daemon(monkeypatch)
    _ask(d)
    assert BobDaemon._split_unlisted(d.rows, set()) == ([], d.rows)
    offers = {"channel": True, "reply_options": ["Docs", "Tests"]}
    assert BobDaemon._compose_push_act(d.rows, row=offers) == {}
    assert BobDaemon._compose_push_title(d.rows) == f"{WHO} asked you a question"
    assert BobDaemon._compose_push_need(d.rows) == chief.QUEUE_NOTIFY_NEED
    assert d._compose_push_subject(d.rows)["session_id"] == "l1"


def test_the_mac_banner_keeps_the_question_and_offers_no_answer(monkeypatch):
    d = _daemon(monkeypatch)
    _ask(d)
    offers = {"channel": True, "reply_options": ["Docs", "Tests"]}
    shown = banner_answers.compose(d.rows[0], offers, None, True)
    assert shown["body"] == "Which folder?"
    assert shown["title"] == f"{WHO} is waiting on your answer"
    assert shown["category"] == notifier.CATEGORY_ID


def test_banners_off_posts_nothing_and_on_posts_exactly_one(monkeypatch):
    from dark_army_menubar import app as A

    d = _daemon(monkeypatch)
    _ask(d)
    app = object.__new__(A.BobCompanionApp)
    app._notifier, app._daemon, app._loop = MagicMock(), MagicMock(), MagicMock()
    app._compose_alert = lambda alert: {}
    app._settings = {"notification_banners": False}
    app._post_alerts(d.rows)
    app._notifier.post.assert_not_called()
    app._settings["notification_banners"] = True
    app._post_alerts(d.rows)
    assert app._notifier.post.call_count == 1


def test_the_row_has_every_key_a_decided_alert_has():
    item = {"session_id": "l1", "question": "Q " * 300, "notify_key": "a" * 16}
    row = alerts.queue_alert(item, nickname="Velvet", character="",
                             now=NOW, need="n")
    decided = alerts.Alert(id="", session_id="", nickname="", title="",
                           body="", severity="", rule="", created_at=0.0)
    assert set(row) == set(decided.as_dict())
    assert len(row["body"]) <= 200 and row["id"] == "l1:queue_blocking:aaaaaaaa"


# --- held with the Chief Agent first (`docs/chief-agent.md`) ----------------


def _q(words):
    return "Done. Question for the Chief Agent: " + words


@pytest.mark.parametrize("words, route, held", [
    ("Which of the two folders do I use?\n1. Docs\n2. Tests", "", True),
    ("Push this now?\n1. Push\n2. Hold", "", False),
    ("The merge is stopped by a red test. Fix it?", "", False),
    ("The finished card sits until the other merge is in. Keep it in Done?",
     "", True),
    ("Which of the two folders do I use?", "c1", False),
    ("Which one?\n1. A\n2. B\n3. C\n4. D\n5. Delete it all", "", False),
], ids=["folder", "push", "stopped-merge", "merge-later", "routed",
        "fifth-option"])
def test_which_questions_wait_with_him(monkeypatch, words, route, held):
    d = _daemon(monkeypatch)
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    got = d._queue_hold_until("l1", "main", _q(words), NOW, route)
    assert got == (NOW + chief.HOLD_SECONDS if held else 0.0)


def _held(d, monkeypatch, words=ASK, chief_sid="bob"):
    monkeypatch.setattr(d, "_chief_session_id", lambda: chief_sid)
    until = d._queue_hold_until("l1", "main", words, NOW)
    return _ask(d, words, hold_until=until)


def test_a_held_question_calls_nobody(monkeypatch):
    d = _daemon(monkeypatch)
    ident = _held(d, monkeypatch)
    assert d.rows == []
    assert d.chief_asks_snapshot() == [] and d.chief_queue_awake() == []
    assert live_activity.queue_fields(d.chief_asks_snapshot()) == \
        live_activity.queue_fields([])
    (entry,) = d.chief_held_snapshot()["waiting"]
    assert entry["id"] == ident and entry["question"] == "Which folder?"
    assert "session_id" not in entry and "l1" not in json.dumps(entry)
    assert not [n for n, _p in d.events if n == "queue_item_filed"]
    # Settled before his line was sent: the line goes too.
    state = d._chief_state()
    state["lines"] = [d._queue_ask_line("l1", "main", ASK, "", NOW + 9)]
    assert d._chief_ask_settle(ask_id=ident) and state["lines"] == []
    # Words the queue marked risky before do not wait with him.
    state["risky_marks"] = chief.risk_keys(
        {"source": "delegate", "session_id": "l1",
         "question": "Which folder?"})
    assert d._queue_hold_until("l1", "main", ASK, NOW) == 0.0


def _ends(d):
    return [p["how"] for n, p in d.events if n == "queue_hold_ended"]


@pytest.mark.parametrize("how, chief_now, at", [
    ("timeout", "bob", [chief.HOLD_SECONDS + 1]),
    ("undelivered", "bob", [chief.HOLD_HANDED_SECONDS + 1]),
    ("chief_gone", "", [1, lead_route.CHIEF_GONE_SECONDS + 2]),
    ("chief_gone", "bob-after-clear", [1]),
], ids=["timeout", "undelivered", "chief-closed", "replaced-chat"])
def test_a_hold_ends_by_itself(monkeypatch, how, chief_now, at):
    d = _daemon(monkeypatch)
    ident = _held(d, monkeypatch)
    monkeypatch.setattr(d, "_chief_session_id", lambda: chief_now)
    for after in at:
        d._queue_holds_check(NOW + after)
    d._queue_holds_check(NOW + at[-1] + 1)
    (row,) = d.rows
    assert [a["id"] for a in d.chief_asks_snapshot()] == [ident]
    assert d.chief_held_snapshot()["waiting"] == []
    assert _ends(d) == [how] and row["session_id"] == "l1"


def test_a_hold_survives_a_restart(monkeypatch):
    d = _daemon(monkeypatch)
    _held(d, monkeypatch)
    again = _daemon(monkeypatch)
    monkeypatch.setattr(again, "_chief_session_id", lambda: "bob")
    (item,) = again._chief_state()["open_asks"]
    assert item["held_until"] == NOW + chief.HOLD_SECONDS
    again._queue_holds_check(NOW + 1)
    assert again.rows == [] and again.chief_asks_snapshot() == []

    # The oldest item, held, is not cut by the load's bound.
    full = paths.CHIEF_QUEUE_PATH.read_text()
    many = json.loads(full)
    many["items"] += [{**many["items"][0], "id": f"later{n}", "held_until": 0}
                      for n in range(chief.MAX_OPEN_ASKS + 4)]
    paths.CHIEF_QUEUE_PATH.write_text(json.dumps(many))
    loaded = chief.load_queue(paths.CHIEF_QUEUE_PATH)
    assert loaded[0]["id"] == item["id"]
    assert len(loaded) == chief.MAX_OPEN_ASKS + 5
    paths.CHIEF_QUEUE_PATH.write_text(full)

    raw = json.loads(paths.CHIEF_QUEUE_PATH.read_text())
    raw["items"][0]["held_until"] = NOW - 1
    paths.CHIEF_QUEUE_PATH.write_text(json.dumps(raw))
    late = _daemon(monkeypatch)
    monkeypatch.setattr(late, "_chief_session_id", lambda: "bob")
    assert len(late.chief_asks_snapshot()) == 1
    late._queue_holds_check(NOW + 2)
    late._queue_holds_check(NOW + 3)
    assert len(late.rows) == 1 and _ends(late) == ["timeout"]

    for key in ("held_until", "held_by"):
        raw["items"][0].pop(key, None)
    paths.CHIEF_QUEUE_PATH.write_text(json.dumps(raw))
    assert len(_daemon(monkeypatch).chief_asks_snapshot()) == 1
