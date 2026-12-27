# host/tests/test_command_receipts.py
"""The command-token ledger: replay, mismatch, bounds, expiry, and where it
sits in `_sealed_run`.

The ordering is the safety case and it is tested rather than asserted in
prose: the ledger sits **below** the action allow-list and **below** the away
lease check, and answers only with a status this same daemon produced. A
lookup above either would let a token minted at home replay out of a lapsed
away window.
"""

from __future__ import annotations

import asyncio
import inspect
import json

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import command_receipts, devices, relay, steering
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.command_receipts import (MAX_RECEIPTS,
                                                   RECEIPT_SECONDS, TOKEN_RE,
                                                   CommandReceipts)
from dark_army_daemon.daemon import BobDaemon


# --- the ledger itself --------------------------------------------------------


def test_a_recorded_answer_replays_verbatim():
    ledger = CommandReceipts()
    answer = (200, "application/json", b'{"ok": true}')
    ledger.record("dev", "abcd1234", answer)
    assert ledger.look_up("dev", "abcd1234") == answer


def test_two_devices_do_not_share_a_receipt():
    ledger = CommandReceipts()
    ledger.record("one", "abcd1234", (200, "application/json", b"{}"))
    assert ledger.look_up("two", "abcd1234") is None


def test_an_unknown_token_is_no_dedupe():
    ledger = CommandReceipts()
    assert ledger.look_up("dev", "neverseen1") is None


def test_a_malformed_token_is_neither_recorded_nor_matched():
    """An absent or malformed token means today's behaviour exactly, which is
    what keeps a phone older than this ledger working."""
    ledger = CommandReceipts()
    for bad in ("", "short", "has spaces in it", "x" * 200, None, 7):
        assert CommandReceipts.usable(bad) == ""
        ledger.record("dev", bad, (200, "application/json", b"{}"))
    assert len(ledger) == 0
    assert TOKEN_RE.match("a" * 8)
    assert not TOKEN_RE.match("a" * 7)


def test_the_ledger_evicts_past_its_cap():
    ledger = CommandReceipts(max_receipts=4)
    for n in range(10):
        ledger.record("dev", f"token{n:04d}", (200, "application/json", b"{}"))
    assert len(ledger) == 4
    assert ledger.look_up("dev", "token0000") is None
    assert ledger.look_up("dev", "token0009") is not None


def test_the_ledger_forgets_past_the_ttl(monkeypatch):
    clock = {"now": 1_000.0}
    monkeypatch.setattr(command_receipts.time, "time", lambda: clock["now"])
    ledger = CommandReceipts(ttl=100)
    ledger.record("dev", "abcd1234", (200, "application/json", b"{}"))
    clock["now"] += 99
    assert ledger.look_up("dev", "abcd1234") is not None
    clock["now"] += 2
    assert ledger.look_up("dev", "abcd1234") is None


def test_the_bounds_are_what_the_module_states():
    assert MAX_RECEIPTS == 256
    assert RECEIPT_SECONDS == 900


def test_the_module_imports_nothing_from_the_daemon():
    """A data structure, not a capability."""
    src = open(command_receipts.__file__).read()
    for line in src.splitlines():
        stripped = line.strip()
        if stripped.startswith("from .") or stripped.startswith("import bob_"):
            raise AssertionError(line)


# --- where it sits in `_sealed_run` ------------------------------------------


class _CountingDaemon:
    """Just enough daemon for `_sealed_run`'s action branch."""

    def __init__(self):
        self.runs = 0

    def record_remote_action(self, *_a, **_kw):
        pass


def _server(monkeypatch, statuses):
    """An `ApiServer` whose `_lan_run` counts calls and answers in turn."""
    daemon = _CountingDaemon()
    srv = ApiServer(daemon, port=0)
    answers = list(statuses)

    async def fake_lan_run(action, payload, device_id=""):
        daemon.runs += 1
        status = answers.pop(0) if answers else 200
        return status, "application/json", json.dumps(
            {"ok": status == 200, "run": daemon.runs}).encode()

    monkeypatch.setattr(srv, "_lan_run", fake_lan_run)
    return srv, daemon


@pytest.mark.asyncio
async def test_a_replayed_token_returns_the_original_and_runs_once(monkeypatch):
    srv, daemon = _server(monkeypatch, [200])
    payload = {"action": "dismiss", "session_id": "s",
               "command_token": "abcd1234"}
    first = await srv._sealed_run("action", payload, "dev",
                                  actions=("dismiss",), check_lease=False,
                                  record=False)
    second = await srv._sealed_run("action", dict(payload), "dev",
                                   actions=("dismiss",), check_lease=False,
                                   record=False)
    assert first == second
    assert daemon.runs == 1
    assert json.loads(first[2])["run"] == 1


@pytest.mark.asyncio
async def test_a_409_is_recorded_and_replayed(monkeypatch):
    """Both are final answers about this press; a person's RETRY mints a new
    token, so recording a refusal freezes nobody out."""
    srv, daemon = _server(monkeypatch, [409])
    payload = {"action": "dismiss", "command_token": "abcd1234"}
    first = await srv._sealed_run("action", payload, "dev",
                                  actions=("dismiss",), check_lease=False,
                                  record=False)
    assert first[0] == 409
    second = await srv._sealed_run("action", dict(payload), "dev",
                                   actions=("dismiss",), check_lease=False,
                                   record=False)
    assert second == first
    assert daemon.runs == 1


@pytest.mark.asyncio
async def test_an_absent_token_runs_every_time(monkeypatch):
    srv, daemon = _server(monkeypatch, [200, 200])
    for _ in range(2):
        await srv._sealed_run("action", {"action": "dismiss"}, "dev",
                              actions=("dismiss",), check_lease=False,
                              record=False)
    assert daemon.runs == 2


@pytest.mark.asyncio
async def test_a_malformed_token_runs_every_time(monkeypatch):
    srv, daemon = _server(monkeypatch, [200, 200])
    for _ in range(2):
        await srv._sealed_run(
            "action", {"action": "dismiss", "command_token": "nope"}, "dev",
            actions=("dismiss",), check_lease=False, record=False)
    assert daemon.runs == 2


@pytest.mark.asyncio
async def test_an_unchosen_action_404s_before_the_ledger(monkeypatch):
    srv, daemon = _server(monkeypatch, [200])
    status, _ctype, _body = await srv._sealed_run(
        "action", {"action": "stop_session", "command_token": "abcd1234"},
        "dev", actions=("dismiss",), check_lease=False, record=False)
    assert status == 404
    assert daemon.runs == 0
    assert srv._receipts.look_up("dev", "abcd1234") is None


@pytest.mark.asyncio
async def test_a_lapsed_lease_refuses_before_the_ledger_is_consulted(
        monkeypatch):
    """A token minted at home must never replay out of a lapsed away window,
    which is the whole reason the lookup sits below the lease check."""
    srv, daemon = _server(monkeypatch, [200])
    payload = {"action": "dismiss", "command_token": "abcd1234"}
    # At home first: the answer is recorded.
    await srv._sealed_run("action", dict(payload), "dev",
                          actions=("dismiss",), check_lease=False, record=False)
    assert srv._receipts.look_up("dev", "abcd1234") is not None

    monkeypatch.setattr(relay, "lease_valid", lambda _d: False)
    status, _ctype, body = await srv._sealed_run(
        "action", dict(payload), "dev", actions=("dismiss",),
        check_lease=True, record=False)
    assert status == 403
    assert json.loads(body)["detail"] == relay.LEASE_REFUSAL
    assert daemon.runs == 1


# --- prepare_card's lost reply -------------------------------------------------


@pytest.mark.asyncio
async def test_a_prepare_still_being_written_is_a_202_the_ledger_skips(monkeypatch):
    """The phone's PREPARE from away (21 Sep 2026): a reply lost on the relay
    is asked for again under the same `command_token`. A replay of a press
    still running waits for it (`..._hands_the_copy_the_draft`); the busy
    answer is what a press meets while the helper is writing for **another**
    one. It is a 202 — **not recorded** — so asking again under the same
    mark reaches the daemon and, once a draft is written, is handed it from
    the ledger ever after."""
    from dark_army_daemon import daemon_board

    daemon = _CountingDaemon()
    srv = ApiServer(daemon, port=0)
    outcomes = [
        (None, daemon_board.PREPARE_BUSY_DETAIL),
        ({"prompt": "Do the thing.", "workflow": ""}, ""),
    ]

    async def fake_prepare(_fields):
        daemon.runs += 1
        return outcomes.pop(0)

    daemon.prepare_card_text = fake_prepare
    payload = {"action": "prepare_card", "summary": "s", "root": "/tmp",
               "command_token": "press-0001-prepare"}
    run = lambda: srv._sealed_run(  # noqa: E731
        "action", dict(payload), "dev", actions=("prepare_card",),
        check_lease=False, record=False)
    busy = await run()
    assert busy[0] == 202
    body = json.loads(busy[2])
    assert body["ok"] is False
    assert body["detail"] == daemon_board.PREPARE_BUSY_DETAIL
    assert len(srv._receipts) == 0
    done = await run()
    assert done[0] == 200
    assert json.loads(done[2])["prompt"] == "Do the thing."
    assert len(srv._receipts) == 1
    replayed = await run()
    assert replayed == done
    assert daemon.runs == 2


@pytest.mark.asyncio
async def test_every_other_prepare_refusal_is_still_a_409():
    daemon = _CountingDaemon()
    srv = ApiServer(daemon, port=0)

    async def fake_prepare(_fields):
        return None, "a card needs a description"

    daemon.prepare_card_text = fake_prepare
    status, _ctype, body = await srv._prepare({"summary": ""})
    assert status == 409
    assert json.loads(body)["detail"] == "a card needs a description"


def test_the_busy_sentence_has_one_spelling():
    """`daemon_board.prepare_card_text` answers it and `api_server._prepare`
    recognises it; a second spelling on either side would turn the 202 back
    into a recorded 409."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "dark_army_daemon"
    board_src = (root / "daemon_board.py").read_text()
    api_src = (root / "api_server.py").read_text()
    assert board_src.count("already writing one") == 1
    assert "already writing one" not in api_src
    assert "detail == daemon_board.PREPARE_BUSY_DETAIL" in api_src



# --- a press that is still running ---------------------------------------------


class _Held:
    """`_lan_run` held on an event: what each run saw, and the answers to give
    once released. An answer that is an exception is raised."""

    def __init__(self, monkeypatch, answers=()):
        self.daemon = _CountingDaemon()
        self.daemon.tracked = []
        self.daemon.remote = []
        self.daemon.track_event = lambda event, props=None, source="": \
            self.daemon.tracked.append((event, props, source))
        self.daemon.record_remote_action = \
            lambda *a: self.daemon.remote.append(a)
        self.srv = ApiServer(self.daemon, port=0)
        self.answers = list(answers)
        self.release = asyncio.Event()
        self.callers = []
        self.cancelled = 0
        monkeypatch.setattr(self.srv, "_lan_run", self._lan_run)

    async def _lan_run(self, action, payload, device_id=""):
        self.daemon.runs += 1
        run = self.daemon.runs
        self.callers.append(steering.CALLER.get())
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        answer = self.answers.pop(0) if self.answers else 200
        if isinstance(answer, Exception):
            raise answer
        return answer, "application/json", json.dumps({"run": run}).encode()

    def press(self, device="dev", *, token="press-0001", actions=("dismiss",),
              check_lease=False, record=False):
        payload = {"action": "dismiss"}
        if token is not None:
            payload["command_token"] = token
        return asyncio.ensure_future(self.srv._sealed_run(
            "action", payload, device, actions=actions,
            check_lease=check_lease, record=record))


async def _settle():
    for _ in range(5):
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_a_running_press_runs_once_and_both_copies_share_it(monkeypatch):
    held = _Held(monkeypatch)
    first, second = held.press(), held.press()
    await _settle()
    held.release.set()
    assert await first == await second
    assert held.daemon.runs == 1
    assert len(held.srv._receipts) == 1
    assert held.srv._receipts.in_progress() == []


@pytest.mark.asyncio
async def test_a_running_press_is_shared_between_the_home_and_away_doors(
        monkeypatch):
    held = _Held(monkeypatch)
    monkeypatch.setattr(relay, "lease_valid", lambda _d: True)
    first = held.press(actions=ApiServer.LAN_ACTIONS)
    await _settle()
    second = held.press(actions=ApiServer.REMOTE_ACTIONS, check_lease=True,
                        record=True)
    await _settle()
    held.release.set()
    assert await first == await second
    assert held.daemon.runs == 1


@pytest.mark.asyncio
async def test_a_running_press_is_not_read_past_a_lapsed_lease(monkeypatch):
    held = _Held(monkeypatch)
    monkeypatch.setattr(relay, "lease_valid", lambda _d: True)
    first = held.press(check_lease=True)
    await _settle()
    monkeypatch.setattr(relay, "lease_valid", lambda _d: False)
    status, _ctype, body = await asyncio.wait_for(
        held.press(check_lease=True), 5)
    assert status == 403
    assert json.loads(body)["detail"] == relay.LEASE_REFUSAL
    held.release.set()
    assert (await first)[0] == 200
    assert held.daemon.runs == 1


@pytest.mark.asyncio
async def test_a_running_press_is_not_read_by_a_bot_with_write_off(
        monkeypatch):
    held = _Held(monkeypatch)
    grant = {"on": True}
    monkeypatch.setattr(devices, "is_bot", lambda _d: True)
    monkeypatch.setattr(relay, "materialise_bot_grants", lambda _d: None)
    monkeypatch.setattr(relay, "bot_grant_valid", lambda _d, _s: grant["on"])
    first = held.press()
    await _settle()
    grant["on"] = False
    status, _ctype, body = await asyncio.wait_for(held.press(), 5)
    assert status == 403
    assert json.loads(body)["detail"] == relay.BOT_WRITE_REFUSAL
    held.release.set()
    assert (await first)[0] == 200
    assert held.daemon.runs == 1


@pytest.mark.asyncio
async def test_a_running_press_on_another_device_is_its_own_run(monkeypatch):
    held = _Held(monkeypatch)
    first, second = held.press("one"), held.press("two")
    await _settle()
    held.release.set()
    await asyncio.gather(first, second)
    assert held.daemon.runs == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [202, 503])
async def test_a_running_press_shares_an_unkept_answer_then_forgets_it(
        monkeypatch, status):
    held = _Held(monkeypatch, [status, 200])
    first, second = held.press(), held.press()
    await _settle()
    held.release.set()
    assert await first == await second
    assert (await first)[0] == status
    assert held.daemon.runs == 1
    assert len(held.srv._receipts) == 0
    assert held.srv._receipts.in_progress() == []
    assert (await held.press())[0] == 200
    assert held.daemon.runs == 2


@pytest.mark.asyncio
async def test_a_running_press_that_raises_leaves_nothing_behind(monkeypatch):
    held = _Held(monkeypatch, [RuntimeError("boom")])
    first, second = held.press(), held.press()
    await _settle()
    held.release.set()
    for copy in (first, second):
        with pytest.raises(RuntimeError, match="boom"):
            await copy
    assert held.daemon.runs == 1
    assert held.srv._receipts.in_progress() == []
    assert (await held.press())[0] == 200
    assert held.daemon.runs == 2


@pytest.mark.asyncio
async def test_a_running_press_that_raises_with_nobody_waiting_is_logged(
        monkeypatch, caplog):
    held = _Held(monkeypatch, [RuntimeError("boom")])
    first = held.press()
    await _settle()
    first.cancel()
    await _settle()
    held.release.set()
    await _settle()
    assert held.srv._receipts.in_progress() == []
    [record] = [r for r in caplog.records
                if r.getMessage() == "action dismiss from device dev raised"]
    assert record.levelname == "WARNING"
    assert str(record.exc_info[1]) == "boom"


@pytest.mark.asyncio
async def test_a_running_press_outlives_the_copy_that_started_it(monkeypatch):
    held = _Held(monkeypatch)
    first = held.press()
    await _settle()
    first.cancel()
    await _settle()
    assert held.cancelled == 0
    held.release.set()
    await _settle()
    resent = await held.press()
    assert resent[0] == 200
    assert json.loads(resent[2])["run"] == 1
    assert held.daemon.runs == 1


@pytest.mark.asyncio
async def test_a_running_press_outlives_a_cancelled_waiting_copy(monkeypatch):
    held = _Held(monkeypatch)
    first, second = held.press(), held.press()
    await _settle()
    second.cancel()
    await _settle()
    held.release.set()
    assert (await first)[0] == 200
    assert second.cancelled()
    assert held.cancelled == 0


@pytest.mark.asyncio
async def test_a_running_press_is_counted_and_recorded_once(monkeypatch):
    held = _Held(monkeypatch)
    first = held.press(actions=ApiServer.REMOTE_ACTIONS, record=True)
    second = held.press(actions=ApiServer.REMOTE_ACTIONS, record=True)
    await _settle()
    held.release.set()
    await asyncio.gather(first, second)
    events = [event for event, _props, _source in held.daemon.tracked]
    assert events.count("phone_action_sent") == 1
    assert events.count("phone_press_joined") == 1
    assert ("phone_press_joined", {"action": "dismiss"}, "phone_away") \
        in held.daemon.tracked
    assert held.daemon.remote == [("dev", "dismiss", True)]


@pytest.mark.asyncio
@pytest.mark.parametrize("token", [None, "nope"])
async def test_without_a_mark_a_running_press_is_not_shared(monkeypatch,
                                                            token):
    held = _Held(monkeypatch)
    first, second = held.press(token=token), held.press(token=token)
    await _settle()
    assert held.daemon.runs == 2
    assert held.srv._receipts.in_progress() == []
    second.cancel()
    await _settle()
    assert held.cancelled == 1
    held.release.set()
    assert (await first)[0] == 200


@pytest.mark.asyncio
async def test_a_running_press_is_tagged_as_the_phones(monkeypatch):
    held = _Held(monkeypatch)
    before = steering.CALLER.get()
    first = held.press()
    await _settle()
    assert steering.CALLER.get() == before
    held.release.set()
    await first
    assert steering.CALLER.get() == before
    assert held.callers[0].source == "phone"
    assert held.callers[0].dedupe == steering.dedupe_digest("dev",
                                                            "press-0001")


@pytest.mark.asyncio
async def test_a_running_press_of_prepare_hands_the_copy_the_draft():
    daemon = _CountingDaemon()
    srv = ApiServer(daemon, port=0)
    release = asyncio.Event()

    async def fake_prepare(_fields):
        daemon.runs += 1
        await release.wait()
        return {"prompt": "Do the thing.", "workflow": ""}, ""

    daemon.prepare_card_text = fake_prepare
    payload = {"action": "prepare_card", "summary": "s", "root": "/tmp",
               "command_token": "press-0001-prepare"}
    copies = [asyncio.ensure_future(srv._sealed_run(
        "action", dict(payload), "dev", actions=("prepare_card",),
        check_lease=False, record=False)) for _ in range(2)]
    await _settle()
    release.set()
    first, second = await asyncio.gather(*copies)
    assert first == second
    assert first[0] == 200
    assert json.loads(first[2])["prompt"] == "Do the thing."
    assert daemon.runs == 1


@pytest.mark.asyncio
async def test_a_finished_running_press_does_not_remove_a_newer_one():
    ledger = CommandReceipts()
    loop = asyncio.get_running_loop()
    old, new = loop.create_future(), loop.create_future()
    ledger.begin("dev", "abcd1234", old)
    old.set_result(None)
    # The callback has not run yet: a finished run is never joined.
    assert ledger.running("dev", "abcd1234") is None
    ledger.begin("dev", "abcd1234", new)
    await _settle()
    assert ledger.running("dev", "abcd1234") is new
    assert ledger.in_progress() == [new]
    new.set_result(None)
    await _settle()
    assert ledger.in_progress() == []


@pytest.mark.asyncio
async def test_quit_gives_a_running_press_its_grace(monkeypatch):
    monkeypatch.setattr(api_mod, "PRESS_SHUTDOWN_GRACE_SECONDS", 0.2)
    held = _Held(monkeypatch)
    first = held.press()
    await _settle()
    asyncio.get_running_loop().call_later(0.02, held.release.set)
    await held.srv.finish_presses()
    assert held.srv._receipts.look_up("dev", "press-0001") is not None
    assert (await first)[0] == 200


@pytest.mark.asyncio
async def test_quit_stops_a_running_press_that_overstays(monkeypatch):
    monkeypatch.setattr(api_mod, "PRESS_SHUTDOWN_GRACE_SECONDS", 0.02)
    held = _Held(monkeypatch)
    first = held.press()
    await _settle()
    await asyncio.wait_for(held.srv.finish_presses(), 5)
    assert held.cancelled == 1
    assert held.srv._receipts.in_progress() == []
    assert len(held.srv._receipts) == 0
    with pytest.raises(asyncio.CancelledError):
        await first


def test_quit_ends_a_running_press_between_the_lanes_and_the_stores():
    source = inspect.getsource(BobDaemon._teardown)
    assert source.index("_stop_steering") < source.index("finish_presses") \
        < source.index("_CLOSED_AT_SHUTDOWN")
