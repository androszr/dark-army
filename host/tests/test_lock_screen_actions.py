# host/tests/test_lock_screen_actions.py
"""Allow, Deny and Acknowledge on the phone's banner — the desk's consent,
the identifiers that ride the buzz, and the two ends' shapes.

Off, the push is byte-identical to today's. On, the buzz gains an `act`
word and one or two opaque ids (never the ask's words), only when exactly
one alert is pending, and `push.js` re-checks the same shapes before it
names the notification category iOS draws the buttons for.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.test_relay_client import connector, mailbox  # noqa: F401 — fixtures
from dark_army_daemon import alerts as alerting
from dark_army_daemon import relay, relay_client
from dark_army_daemon.daemon import BobDaemon

ROOT = Path(__file__).resolve().parents[2]
PUSH_JS = ROOT / "relay" / "api" / "push.js"
PHONE = ROOT / "ios" / "BobPhone"


def _alert(**over) -> dict:
    base = dict(id="s1:x", session_id="s1", nickname="Vex", title="t",
                subtitle="", body="b", severity="warn", rule="attention",
                created_at=0.0, actions=[], character="", state="",
                kind="attention", request_id="")
    base.update(over)
    return base


def test_a_permission_alert_carries_its_request_id():
    """The gate stamps the prompt's id on the alert it raises, so the push
    can name it; every other rule leaves it empty."""
    src = Path(alerting.__file__).read_text()
    body = src[src.index("def _permission("):]
    body = body[:body.index("\n    def ")]
    assert "request_id=rid" in body


def test_as_dict_states_request_id_even_when_empty():
    row = alerting.Alert(id="a", session_id="s", nickname="n", title="t",
                         body="b", severity="warn", rule="attention",
                         created_at=0.0).as_dict()
    assert row["request_id"] == ""


@pytest.mark.parametrize("pending,expected", [
    ([], {}),
    ([_alert(rule="permission", kind="permission", request_id="hook-1")],
     {"act": "permission", "request_id": "hook-1", "session_id": "s1"}),
    ([_alert(rule="permission", kind="permission", request_id="")], {}),
    ([_alert(kind="question")], {"act": "acknowledge", "session_id": "s1"}),
    ([_alert(kind="attention")], {"act": "acknowledge", "session_id": "s1"}),
    ([_alert(kind="finished")], {}),
    pytest.param([_alert(kind="picks", rule="review_picks", run_id="r-1")],
     {"act": "review", "run_id": "r-1"}, id="review-bound"),
    pytest.param([_alert(kind="picks", rule="review_picks", run_id="r-1", session_id="")],
     {"act": "review", "run_id": "r-1"}, id="review-unbound"),
    pytest.param([_alert(kind="picks", rule="review_picks", run_id="")], {}, id="review-no-run"),
    pytest.param([_alert(kind="picks", rule="review_picks", run_id="r-1"), _alert(kind="question")], {}, id="review-beside-another"),
    ([_alert(kind="security", session_id="")], {}),
    ([_alert(kind="question"), _alert(kind="question", session_id="s2")], {}),
])
def test_one_alert_alone_may_be_answered_from_the_banner(pending, expected):
    assert BobDaemon._compose_push_act(pending) == expected


def test_the_switch_is_per_device_and_off_by_default(tmp_path, monkeypatch):
    assert relay.create_channel("dev-1")
    assert relay.lock_screen_actions("dev-1") is False
    assert relay.lock_screen_actions("nobody") is False
    ok, detail = relay.set_lock_screen_actions("dev-1", True)
    assert ok, detail
    assert relay.lock_screen_actions("dev-1") is True
    assert relay.set_lock_screen_actions("dev-1", "yes")[0] is False
    assert relay.set_lock_screen_actions("nobody", True)[0] is False
    ok, _ = relay.set_lock_screen_actions("dev-1", False)
    assert ok and relay.lock_screen_actions("dev-1") is False


@pytest.mark.asyncio
async def test_push_alert_joins_act_fields_only_in_shape(connector):
    conn, _srv, _key, _url = connector
    calls = []

    async def fake_http(method, url, data=None, headers=None):
        calls.append(json.loads(data))
        return 200, b"ok"

    conn._http = fake_http
    relay.note_push_token("dev-1", "ab" * 32, "dev")
    base = {"title": "Vex needs you", "badge": 1, "kind": "permission"}
    assert await conn.push_alert("dev-1", dict(base, act="permission",
                                               request_id="hook-1",
                                               session_id="s-1"))
    assert await conn.push_alert("dev-1", dict(base, act="acknowledge",
                                               session_id="s-1"))
    assert await conn.push_alert("dev-1", dict(base, act="permission",
                                               session_id="s-1"))  # no rid
    assert await conn.push_alert("dev-1", dict(base, act="reboot",
                                               session_id="s-1"))
    assert await conn.push_alert("dev-1", dict(base, act="acknowledge",
                                               session_id="bad id!"))
    assert await conn.push_alert("dev-1", dict(base))
    first, second, no_rid, bad_act, bad_sid, plain = calls
    assert {k: first[k] for k in ("act", "request_id", "session_id")} == {
        "act": "permission", "request_id": "hook-1", "session_id": "s-1"}
    assert second["act"] == "acknowledge" and "request_id" not in second
    # The act leg is refused whole on a missing rid or an unknown act, but
    # the *subject* still rides: a shaped `session_id` is the buzz's subject
    # on every device (`_compose_push_subject`, 2026-09-20), joined before and
    # independently of the act. So `no_rid` and `bad_act` carry `session_id`
    # with no `act` and no `request_id`; `bad_sid` (out of `PUSH_ID_SHAPE`)
    # and `plain` (no subject at all) carry none of the three, exactly as
    # before — the subject never leaks into a body that had nothing to say.
    for posted in (no_rid, bad_act):
        assert "act" not in posted
        assert "request_id" not in posted
        assert posted["session_id"] == "s-1"
    for posted in (bad_sid, plain):
        assert "act" not in posted
        assert "session_id" not in posted
        assert "request_id" not in posted
    assert set(plain) == {"tok", "env", "title", "badge", "kind"}


@pytest.mark.asyncio
async def test_push_alert_joins_the_review_act_with_a_run_id_and_no_session(connector):
    conn, _srv, _key, _url = connector
    calls = []

    async def fake_http(method, url, data=None, headers=None):
        calls.append(json.loads(data))
        return 200, b"ok"

    conn._http = fake_http
    relay.note_push_token("dev-1", "ab" * 32, "dev")
    base = {"title": "Vex is waiting on your picks", "badge": 1, "kind": "picks"}
    assert await conn.push_alert("dev-1", dict(base, act="review", run_id="r-1"))
    assert await conn.push_alert("dev-1", dict(base, act="review", run_id="bad id!"))
    assert await conn.push_alert("dev-1", dict(base, act="review"))
    good, bad, missing = calls
    assert good["act"] == "review" and good["run_id"] == "r-1"
    assert "session_id" not in good and "request_id" not in good
    for posted in (bad, missing):
        assert "act" not in posted and "run_id" not in posted


def test_the_review_button_rides_every_device(monkeypatch):
    """The review act writes nothing, so it is not behind the per-device
    "Answer from the lock screen" switch; every other act still is."""
    import asyncio

    daemon = BobDaemon.__new__(BobDaemon)
    daemon.remote_access_enabled = True
    daemon._agents_snapshot_cache = {"waiting": []}
    daemon._cards_snapshot_cache = []
    posted = {}

    async def push(did, body):
        posted.setdefault(len(posted), {})[did] = body

    daemon._relay_connector = type("Connector", (), {"push_alert": staticmethod(push)})()
    monkeypatch.setattr(relay, "channel_ids", lambda: ["off", "on"])
    monkeypatch.setattr(relay, "push_token", lambda _: "token")
    monkeypatch.setattr(relay, "lock_screen_actions", lambda did: did == "on")

    async def run(pending):
        posted.clear()
        assert daemon._push_phone_alerts(pending) == "sent:2"
        await asyncio.sleep(0)
        return {did: body for entry in posted.values() for did, body in entry.items()}

    picks = asyncio.run(run([_alert(kind="picks", rule="review_picks",
                                    run_id="r-1")]))
    for did in ("off", "on"):
        assert picks[did]["act"] == "review" and picks[did]["run_id"] == "r-1"
    question = asyncio.run(run([_alert(kind="question")]))
    assert "act" not in question["off"]
    assert question["on"]["act"] == "acknowledge"


def test_the_mailbox_pins_the_same_acts_and_id_shape():
    text = PUSH_JS.read_text()
    acts = re.search(r'const ACTS = \[(.*?)\];', text)
    assert acts
    assert [a.strip().strip('"') for a in acts.group(1).split(",")] \
        == list(relay_client.PUSH_ACTS)
    shape = re.search(r"const ID_SHAPE = /(.*?)/;", text)
    assert shape and shape.group(1) == relay_client.PUSH_ID_SHAPE.pattern
    assert '"bob.permission"' in text and '"bob.acknowledge"' in text
    assert '"bob.review"' in text
    assert "payload.aps.category" in text


def test_the_phone_names_the_same_categories_and_verbs():
    swift = (PHONE / "LockScreenActions.swift").read_text()
    assert 'permissionCategory = "bob.permission"' in swift
    assert 'acknowledgeCategory = "bob.acknowledge"' in swift
    assert "PhoneActions.permissionVerdict" in swift
    assert "PhoneActions.dismiss" in swift
    # Three buttons, each `.authenticationRequired` (plus the doc line).
    assert swift.count("options: [.authenticationRequired") == 5
    # Open review: a foreground button, still behind the unlock.
    assert 'reviewCategory = "bob.review"' in swift
    assert '"Open review"' in swift
    assert "options: [.foreground, .authenticationRequired]" in swift
    assert "static func opens(" in swift
    assert "RemoteAuth" not in swift
    push = (PHONE / "Push.swift").read_text()
    assert "LockScreenActions.register()" in push
    assert "LockScreenActions.press(" in push
    assert "LockScreenActions.opens(" in push
    client = (PHONE / "Client.swift").read_text()
    write = client[client.index("func lockScreenWrite("):]
    write = write[:write.index("\n    }\n")]
    assert "quietPost(" in write
    assert "receipts" not in write and "RemoteAuth" not in write


def test_the_loopback_verb_takes_a_bare_bool_only():
    from dark_army_daemon import api_server
    src = Path(api_server.__file__).read_text()
    assert '"set_lock_screen_actions"' in src[src.index("def _devices_request"):
                                             src.index("async def _devices(")]
    body = src[src.index('if action == "set_lock_screen_actions":'):]
    assert "isinstance(enabled, bool)" in body[:600]
    for name in ("LAN_ACTIONS", "REMOTE_ACTIONS"):
        block = src[src.index(f"{name} = ("):]
        block = block[:block.index("\n    )")]
        assert "set_lock_screen_actions" not in block


@pytest.mark.asyncio
async def test_review_act_never_writes_a_request_id(connector):
    conn, _srv, _key, _url = connector
    calls = []

    async def fake_http(method, url, data=None, headers=None):
        calls.append(json.loads(data))
        return 200, b"ok"

    conn._http = fake_http
    relay.note_push_token("dev-1", "ab" * 32, "dev")
    assert await conn.push_alert("dev-1", {"title": "t", "badge": 1, "kind": "picks",
                                           "act": "review", "run_id": "r-1",
                                           "request_id": "hook-1"})
    assert calls[0]["act"] == "review" and "request_id" not in calls[0]


def test_review_act_is_not_behind_the_switch_in_the_loop():
    src = Path(BobDaemon.__module__.replace(".", "/") + ".py")
    text = (ROOT / "host" / src).read_text()
    assert 'act.get("act") == "review"' in text


def test_review_run_id_is_a_closed_field_on_the_alert():
    row = alerting.Alert(id="a", session_id="", nickname="n", title="t", body="b",
                         severity="warn", rule="review_picks", created_at=0.0,
                         run_id="r-1").as_dict()
    assert row["run_id"] == "r-1"


# --- the banner's reply: act question, a count of choices, reply by number ----------

def _row(**over) -> dict:
    row = {"session_id": "s1", "channel": True, "reply_options": [],
           "questions": [], "question": {}}
    row.update(over)
    return row


@pytest.mark.parametrize("row,expected", [
    (None, {"act": "acknowledge", "session_id": "s1"}),
    (_row(channel=False), {"act": "acknowledge", "session_id": "s1"}),
    (_row(questions=[{"question": "q"}]), {"act": "acknowledge", "session_id": "s1"}),
    (_row(), {"act": "question", "session_id": "s1"}),
    (_row(reply_options=["Yes", "No"]),
     {"act": "question", "session_id": "s1", "choices": 2,
      "offer": alerting.offer_stamp(_row(reply_options=["Yes", "No"]))}),
    (_row(reply_options=["a", "b", "c", "d", "e"]),
     {"act": "question", "session_id": "s1", "choices": 3,
      "offer": alerting.offer_stamp(_row(reply_options=["a", "b", "c", "d", "e"]))}),
    # A marker older than the person's last prompt is not an offer.
    (_row(reply_options=["Yes"], marker_at=1.0, prompt_at=2.0),
     {"act": "question", "session_id": "s1"}),
])
def test_a_question_that_can_take_typed_text_asks_for_the_reply_act(row, expected):
    assert BobDaemon._compose_push_act([_alert(kind="question")], row=row) == expected


def test_only_a_question_kind_gets_the_reply_act():
    row = _row(reply_options=["Yes"])
    assert BobDaemon._compose_push_act([_alert(kind="attention")], row=row) \
        == {"act": "acknowledge", "session_id": "s1"}
    assert BobDaemon._compose_push_act([_alert(kind="finished")], row=row) == {}


def _daemon_with(row, bucket="waiting"):
    daemon = BobDaemon.__new__(BobDaemon)
    daemon._agents_snapshot_cache = {bucket: [row] if row else []}
    return daemon


def test_the_row_is_found_in_stopped_buckets_only():
    assert _daemon_with(_row())._push_reply_row([_alert(kind="question")])["session_id"] == "s1"
    assert _daemon_with(_row(), "sleeping")._push_reply_row([_alert()]) is not None
    assert _daemon_with(_row(), "working")._push_reply_row([_alert()]) is None
    assert _daemon_with(_row())._push_reply_row([_alert(), _alert()]) is None


def test_the_buzz_loop_names_the_reply_act_on_a_switched_on_phone(monkeypatch):
    import asyncio
    daemon = _daemon_with(_row(reply_options=["Yes", "No"]))
    daemon.remote_access_enabled = True
    daemon._cards_snapshot_cache = []
    posted = {}

    async def push(did, body):
        posted[did] = body

    daemon._relay_connector = type("C", (), {"push_alert": staticmethod(push)})()
    monkeypatch.setattr(relay, "channel_ids", lambda: ["off", "on"])
    monkeypatch.setattr(relay, "push_token", lambda _: "token")
    monkeypatch.setattr(relay, "lock_screen_actions", lambda did: did == "on")

    async def run():
        assert daemon._push_phone_alerts([_alert(kind="question")]) == "sent:2"
        await asyncio.sleep(0)

    asyncio.run(run())
    assert "act" not in posted["off"] and "choices" not in posted["off"]
    assert posted["on"]["act"] == "question" and posted["on"]["choices"] == 2
    # Identifiers and a count only: the choice words never ride.
    assert "Yes" not in json.dumps(posted)


def _stamp(row):
    return alerting.offer_stamp(row)


def test_reply_option_text_happy_path_and_every_refusal():
    row = _row(reply_options=["Merge", "Hold", "Discard"])
    daemon = _daemon_with(row)
    stamp = _stamp(row)
    assert daemon.reply_option_text("s1", 2, 3, stamp) == ("Hold", "")
    # Offer omitted, or choices omitted/zero: nothing resolves.
    assert daemon.reply_option_text("s1", 1, 3, "")[0] == ""
    assert daemon.reply_option_text("s1", 1, 3)[0] == ""
    assert daemon.reply_option_text("s1", 1, 0, stamp)[0] == ""
    # A stamp that is not today's.
    assert daemon.reply_option_text("s1", 1, 3, "0" * 12)[0] == ""
    # Index outside the count, a count that is not the offer's.
    for index, count in ((0, 3), (4, 3), (1, 2), (1, 4)):
        text, refusal = daemon.reply_option_text("s1", index, count, stamp)
        assert text == "" and refusal
    assert daemon.reply_option_text("other", 1, 3, stamp)[0] == ""


def test_an_old_banner_never_picks_from_a_newer_offer():
    old = _row(reply_options=["Merge", "Hold", "Discard"])
    old_stamp = _stamp(old)
    # Same count, new turn: the agent asked again with different words.
    same_count = _daemon_with(_row(reply_options=["Delete branch", "Keep", "Rebase"]))
    text, refusal = same_count.reply_option_text("s1", 1, 3, old_stamp)
    assert text == "" and "moved on" in refusal
    # The offer grew.
    grown = _daemon_with(_row(reply_options=["Merge", "Hold", "Discard", "Rebase"]))
    assert grown.reply_option_text("s1", 1, 3, old_stamp)[0] == ""
    # Same words, but the marker was rewritten for a later turn.
    later = _daemon_with(_row(reply_options=["Merge", "Hold", "Discard"],
                              marker_at=9.0, prompt_at=1.0))
    assert later.reply_option_text("s1", 1, 3, old_stamp)[0] == ""
    # Marker older than the person's prompt, or not a stopped session.
    stale = _row(reply_options=["Yes"], marker_at=1.0, prompt_at=2.0)
    assert _daemon_with(stale).reply_option_text("s1", 1, 1, _stamp(stale))[0] == ""
    live = _row(reply_options=["Yes"])
    assert _daemon_with(live, "working").reply_option_text("s1", 1, 1, _stamp(live))[0] == ""


class _ReplyDaemon:
    reply_option_text = BobDaemon.reply_option_text
    _reply_row = BobDaemon._reply_row
    _REPLY_BUCKETS = BobDaemon._REPLY_BUCKETS

    def __init__(self, row):
        self._agents_snapshot_cache = {"waiting": [row]}
        self.sent = []

    async def reply_to_session(self, session_id, text):
        self.sent.append((session_id, text))
        return True, ""


@pytest.mark.asyncio
async def test_the_reply_verb_turns_an_option_number_into_the_words_when_it_fires():
    from dark_army_daemon.api_server import ApiServer
    row = _row(reply_options=["Yes", "No"])
    stamp = _stamp(row)
    daemon = _ReplyDaemon(row)
    srv = ApiServer(daemon, port=0)
    status, _ctype, _out = await srv._lan_run(
        "reply", {"session_id": "s1", "option": "2", "choices": "2", "offer": stamp})
    assert status == 200 and daemon.sent == [("s1", "No")]
    # The offer changed under the buzz: refused in words, nothing typed.
    daemon.sent.clear()
    status, _ctype, out = await srv._lan_run(
        "reply", {"session_id": "s1", "option": "2", "choices": "3", "offer": stamp})
    assert status == 409 and daemon.sent == []
    assert "changed" in json.loads(out)["detail"]
    status, _ctype, _out = await srv._lan_run(
        "reply", {"session_id": "s1", "option": "2", "choices": "2"})
    assert status == 409 and daemon.sent == []
    status, _ctype, _out = await srv._lan_run("reply", {"session_id": "s1", "option": "x"})
    assert status == 409 and daemon.sent == []
    # A typed line still goes through unchanged.
    status, _ctype, _out = await srv._lan_run("reply", {"session_id": "s1", "text": "hi"})
    assert status == 200 and daemon.sent == [("s1", "hi")]


def test_the_reply_verb_is_not_a_new_door():
    from dark_army_daemon.api_server import ApiServer
    assert "reply" in ApiServer.LAN_ACTIONS and "reply" in ApiServer.REMOTE_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)


@pytest.mark.asyncio
async def test_push_alert_joins_question_and_choices_only_in_shape(connector):
    conn, _srv, _key, _url = connector
    calls = []

    async def fake_http(method, url, data=None, headers=None):
        calls.append(json.loads(data))
        return 200, b"ok"

    conn._http = fake_http
    relay.note_push_token("dev-1", "ab" * 32, "dev")
    base = {"title": "t", "badge": 1, "kind": "question", "act": "question",
            "session_id": "s-1"}
    for choices in (2, 0, 4, "2", True, None):
        assert await conn.push_alert("dev-1", dict(base, choices=choices, offer="ab12cd34ef56"))
    assert await conn.push_alert("dev-1", dict(base, choices=2))  # no offer
    assert await conn.push_alert("dev-1", dict(base, choices=2, offer="bad id!"))
    assert await conn.push_alert("dev-1", dict(base, act="acknowledge", choices=2,
                                               offer="ab12cd34ef56"))
    assert [c.get("choices") for c in calls[:6]] == [2, None, None, None, None, None]
    assert calls[0]["offer"] == "ab12cd34ef56"
    assert all("offer" not in c for c in calls[1:9])
    assert [c.get("choices") for c in calls[6:8]] == [None, None]
    assert all(c["act"] == "question" for c in calls[:8])
    assert calls[8]["act"] == "acknowledge" and "choices" not in calls[8]


@pytest.mark.asyncio
async def test_an_old_relay_refusing_question_is_sent_acknowledge_and_remembered(connector):
    conn, _srv, _key, _url = connector
    calls = []

    async def old_relay(method, url, data=None, headers=None):
        fields = json.loads(data)
        calls.append(fields)
        if fields.get("act") == "question":
            return 400, b"bad act"
        return 200, b"ok"

    conn._http = old_relay
    relay.note_push_token("dev-1", "ab" * 32, "dev")
    buzz = {"title": "t", "badge": 1, "kind": "question", "act": "question",
            "session_id": "s-1", "choices": 2, "offer": "ab12cd34ef56"}
    assert await conn.push_alert("dev-1", dict(buzz))
    assert [(c["act"], "choices" in c, "offer" in c) for c in calls] == [
        ("question", True, True), ("acknowledge", False, False)]
    # Remembered: the next buzz goes out once, already as acknowledge.
    calls.clear()
    assert await conn.push_alert("dev-1", dict(buzz))
    assert [c["act"] for c in calls] == ["acknowledge"]
    # The refusal ages out: a redeployed relay is asked again.
    conn._push_question_until = 0.0
    calls.clear()
    assert await conn.push_alert("dev-1", dict(buzz))
    assert calls[0]["act"] == "question"


def test_the_mailbox_and_phone_name_the_question_categories():
    text = PUSH_JS.read_text()
    assert '"bob.question"' in text and '"bob.question.c"' in text
    swift = (PHONE / "LockScreenActions.swift").read_text()
    assert 'questionCategory = "bob.question"' in swift
    assert "UNTextInputNotificationAction" in swift
    assert '"\\(questionCategory).c\\(count)"' in swift
    assert "choicesMax = 3" in swift and relay_client.PUSH_CHOICES_MAX == 3
    assert "UNTextInputNotificationResponse" in (PHONE / "Push.swift").read_text()


def test_the_mailbox_pins_the_offer_stamp():
    text = PUSH_JS.read_text()
    assert "body.offer" in text and "payload.offer" in text


@pytest.mark.asyncio
async def test_a_replayed_banner_reply_is_typed_once(monkeypatch):
    """The phone's walk may retry another host or the relay after a timeout
    the Mac had already answered; the same `command_token` is the same press."""
    from dark_army_daemon.api_server import ApiServer
    daemon = _ReplyDaemon(_row())
    srv = ApiServer(daemon, port=0)
    monkeypatch.setattr(relay, "lease_valid", lambda _d: True)
    payload = {"action": "reply", "session_id": "s1", "text": "go ahead",
               "command_token": "11111111-2222-3333-4444-555555555555"}
    first = await srv._sealed_run("action", dict(payload), "dev-1",
                                  actions=ApiServer.LAN_ACTIONS,
                                  check_lease=False, record=False)
    again = await srv._sealed_run("action", dict(payload), "dev-1",
                                  actions=ApiServer.LAN_ACTIONS,
                                  check_lease=False, record=False)
    assert first[0] == 200 and again == first
    assert daemon.sent == [("s1", "go ahead")]


def test_the_phone_gives_a_banner_reply_a_token_and_returns_the_write():
    swift = (PHONE / "LockScreenActions.swift").read_text()
    assert "@MainActor @discardableResult" in swift
    assert "static func perform(_ press: Press) async -> Bool" in swift
    assert 'fields["command_token"] = UUID().uuidString' in swift
    assert 'let offer = userInfo["offer"] as? String' in swift
