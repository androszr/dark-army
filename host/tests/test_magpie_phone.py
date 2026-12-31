"""Magpie on the phone, host side: the two verbs on every tuple, the refusals,
a fake `bin/magpie` round trip through `_lan_run`, the section on the wire,
the preference and the panel's row. Never the real Magpie, `open` or
`~/Library`: every folder is a tmp dir and both programs are shell scripts."""

import asyncio
import json
import plistlib
import re
import textwrap
import time
import types
from pathlib import Path

import pytest

from dark_army_daemon import api_server
from dark_army_daemon import daemon_magpie
from dark_army_daemon import magpie_bridge as mb
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.daemon_magpie import MagpieMixin
from dark_army_menubar.app import BobCompanionApp
from dark_army_menubar.preferences import DEFAULTS

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
VERBS = ("magpie_add", "magpie_ask")


def _tuple_body(name: str, which: int = 0) -> str:
    source = (ROOT / "host" / "dark_army_daemon" / "api_server.py").read_text()
    start = [m.start() for m in re.finditer(name + r" = (frozenset\(\{|\()",
                                            source)][which]
    return source[start:source.index("\n    )", start) + 6]


# --- the tuples -------------------------------------------------------------


def test_both_verbs_are_on_every_door_once():
    for name in VERBS:
        assert ApiServer.LAN_ACTIONS.count(name) == 1, name
        assert ApiServer.REMOTE_ACTIONS.count(name) == 1, name
        assert name in ApiServer.BOT_NEVER_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)


def test_no_loopback_twin():
    assert set(ApiServer.MAGPIE_FIELDS) == set(VERBS)
    assert ApiServer.MAGPIE_FIELDS == {
        "magpie_add": "url", "magpie_ask": "question"}


def test_the_section_rides_the_state_and_the_phone_picture():
    assert "magpie" in api_server._OMITTABLE_SECTIONS
    assert "magpie" not in api_server._LOOPBACK_ONLY_SECTIONS
    picture = api_server.phone_picture({"magpie": {"supported": True}})
    assert picture["magpie"] == {"supported": True}


def test_the_mixin_is_on_the_daemon_and_listed_in_the_package():
    assert issubclass(BobDaemon, MagpieMixin)
    assert BobDaemon.magpie_enabled is True
    setup = (ROOT / "host" / "setup.py").read_text()
    assert '"packages": ["dark_army_daemon"' in setup


# Magpie's real `ask --json` shape (`magpie/ask.py` `to_json_object`): the
# markdown ends in a Sources list of absolute links, which must never ride.
REAL_ASK = {
    "event": "answer", "status": "ok", "mode": "ask",
    "answer_markdown": (
        "Agents run retail [1].\n\n**Not covered by the notes:**\n- x\n\n"
        "## Sources\n\n1. [Note A](/Users/me/Magpie/Knowledge/a.md)"
        " \u2014 label\n"),
    "paragraphs": [{"text": "Agents run retail, see [here](/Users/me/x.md)"
                    " or https://evil.example/p.", "sources": [1]}],
    "sources": [{"n": 1, "title": "Note A",
                 "path": "/Users/me/Magpie/Knowledge/a.md", "label": "l"}],
    "not_covered": ["x"], "uncited": ["loose claim"],
    "saved_path": "/Users/me/Magpie/Knowledge/answers/a.md",
    "warnings": [], "error": None}


# --- a fake Magpie ------------------------------------------------------------


class Daemon(MagpieMixin):
    def __init__(self):
        self.events = []
        self.wakes = 0

    def _notify_board(self):
        self.wakes += 1

    def analytics(self):
        outer = self

        class _T:
            def track(self, event, props=None, **_):
                outer.events.append((event, props))
        return _T()


@pytest.fixture
def magpie(tmp_path, monkeypatch):
    support = tmp_path / "support"
    inbox = support / "inbox"
    inbox.mkdir(parents=True)
    repo = tmp_path / "repo"
    (repo / "bin").mkdir(parents=True)
    script = repo / "bin" / "magpie"
    log = tmp_path / "calls.log"
    script.write_text(textwrap.dedent(f"""\
        #!/bin/sh
        echo "$@" >> {log}
        case "$1" in
          enqueue)
            case "$4" in
              *bad*) echo '{{"event":"enqueued","status":"failed","id":"","error":"bad_url"}}'; exit 1;;
            esac
            echo '{{}}' > "{inbox}/job1.json"
            echo '{{"event":"enqueued","status":"ok","id":"job1","error":null}}';;
          ask)
            while [ -f "{tmp_path}/hold" ]; do sleep 0.05; done
            cat "{tmp_path}/ask.json";;
        esac
        """))
    script.chmod(0o755)
    (tmp_path / "ask.json").write_text(json.dumps(REAL_ASK))
    opener = tmp_path / "open"
    opener.write_text(f'#!/bin/sh\necho "open $@" >> {log}\n')
    opener.chmod(0o755)
    app = tmp_path / "Magpie.app"
    (app / "Contents").mkdir(parents=True)
    with open(app / "Contents" / "Info.plist", "wb") as fh:
        plistlib.dump({"MagpiePipelinePath": str(script),
                       "MagpieRepoPath": str(repo)}, fh)
    monkeypatch.setattr(mb, "app_candidates", lambda home=None: [app])
    monkeypatch.setattr(mb, "OPEN_BINARY", str(opener))
    monkeypatch.setattr(mb, "HISTORY_PATH", support / "app-history.json")
    monkeypatch.setattr(mb, "INBOX_DIR", inbox)
    return type("M", (), {"tmp": tmp_path, "inbox": inbox, "log": log,
                          "app": app, "script": script,
                          "history": support / "app-history.json"})


def run(daemon, action, payload):
    srv = object.__new__(ApiServer)
    srv._daemon = daemon

    async def go():
        status, _, body = await srv._lan_run(action, payload)
        tasks = list(daemon._mg()["tasks"])
        if tasks:
            await asyncio.gather(*tasks)
        return status, json.loads(body)
    return asyncio.run(go())


def test_a_link_joins_the_queue_and_wakes_magpie(magpie):
    d = Daemon()
    status, body = run(d, "magpie_add", {"url": "https://example.com/a"})
    assert status == 200 and body["ok"] and body["id"].startswith("s-")
    calls = magpie.log.read_text().splitlines()
    assert calls[0] == "enqueue --json -- https://example.com/a"
    assert calls[1] == f"open -g -a {magpie.app}"
    assert d.events == [("magpie_link_sent", {
        "outcome": "ok", "refusal_code": "none", "surface": "phone"})]
    section = d.magpie_snapshot()
    assert section["sends"][0]["state"] == "waiting"
    assert section["sends"][0]["url"] == "https://example.com/a"


def test_a_send_follows_magpie_to_filed(magpie):
    d = Daemon()
    run(d, "magpie_add", {"url": "https://example.com/a"})
    asyncio.run(d._magpie_refresh())
    assert d.magpie_snapshot()["sends"][0]["state"] == "waiting"
    (magpie.inbox / "job1.json").unlink()
    magpie.history.write_text(json.dumps({"jobs": [{
        "input": "https://example.com/a", "title": "A title",
        "state": {"type": "succeeded"}}]}))
    wakes = d.wakes
    asyncio.run(d._magpie_refresh())
    row = d.magpie_snapshot()["sends"][0]
    assert (row["state"], row["title"]) == ("filed", "A title")
    assert d.wakes > wakes


def test_an_ask_answers_with_numbered_sources(magpie, monkeypatch):
    # The module's clock stands still, so the counted seconds are the code's
    # and not how long a loaded Mac took to run the fake program.
    monkeypatch.setattr(daemon_magpie, "time", types.SimpleNamespace(
        monotonic=lambda: 1000.0, time=time.time))
    d = Daemon()
    status, body = run(d, "magpie_ask", {"question": "what about retail?"})
    assert status == 200 and body["ok"] and body["id"].startswith("a-")
    assert "ask --json -- what about retail?" in magpie.log.read_text()
    ask = d.magpie_snapshot()["asks"][0]
    assert ask["state"] == "answered"
    assert ask["answer_markdown"] == (
        "Agents run retail, see here or [1]\n\n"
        "**Not backed by a note:**\n- loose claim")
    assert "Sources" not in ask["answer_markdown"]
    assert "/Users/" not in json.dumps(d.magpie_snapshot())
    assert ask["sources"] == [{"n": 1, "title": "Note A"}]
    assert ask["not_covered"] == ["x"]
    assert d.events[-1] == ("magpie_question_asked", {
        "outcome": "answered", "sources_count": 1, "seconds": 0})
    assert d.magpie_snapshot()["busy"] is False


def test_one_ask_at_a_time(magpie):
    d = Daemon()
    (magpie.tmp / "hold").write_text("")

    async def go():
        srv = object.__new__(ApiServer)
        srv._daemon = d
        first = await srv._lan_run("magpie_ask", {"question": "one"})
        assert first[0] == 200 and d.magpie_snapshot()["busy"]
        second = await srv._lan_run("magpie_ask", {"question": "two"})
        (magpie.tmp / "hold").unlink()
        await asyncio.gather(*d._mg()["tasks"])
        return second
    status, _, body = asyncio.run(go())
    assert status == 409 and json.loads(body)["error"] == "ask_busy"
    assert json.loads(body)["detail"] == mb.BUSY_DETAIL


def test_refusals_in_words(magpie):
    d = Daemon()
    d.magpie_enabled = False
    for verb, field in (("magpie_add", "url"), ("magpie_ask", "question")):
        status, body = run(d, verb, {field: "https://example.com"})
        assert status == 409 and body["error"] == "magpie_off"
        assert body["detail"] == mb.OFF_DETAIL
    d.magpie_enabled = True
    magpie.app.rename(magpie.tmp / "Gone.app")
    d2 = Daemon()
    status, body = run(d2, "magpie_add", {"url": "https://example.com"})
    assert status == 409 and body["error"] == "magpie_missing"
    assert body["detail"] == mb.MISSING_DETAIL
    assert d2.events[0][1]["refusal_code"] == "magpie_missing"
    assert not magpie.log.exists()


def test_bad_input_is_refused_before_any_program_runs(magpie):
    d = Daemon()
    for url in ("file:///etc/passwd", "https://a b", "", "-x"):
        status, body = run(d, "magpie_add", {"url": url})
        assert (status, body["error"]) == (400, "bad_link"), url
    for q in ("", "x" * 2001):
        status, body = run(d, "magpie_ask", {"question": q})
        assert (status, body["error"]) == (400, "bad_question")
    assert not magpie.log.exists()


def test_a_wrong_typed_payload_is_a_400_not_a_run(magpie):
    d = Daemon()
    srv = object.__new__(ApiServer)
    srv._daemon = d
    status, _, _ = asyncio.run(srv._lan_run("magpie_add", {"url": 5}))
    assert status == 400
    assert not magpie.log.exists()


def test_too_many_sends(magpie, monkeypatch):
    monkeypatch.setattr(mb, "MAX_SENDS_PER_WINDOW", 2)
    d = Daemon()
    codes = [run(d, "magpie_add", {"url": f"https://e.com/{i}"})[0]
             for i in range(3)]
    assert codes == [200, 200, 429]


def test_magpie_saying_no_is_a_502_with_its_reason(magpie):
    d = Daemon()
    status, body = run(d, "magpie_add", {"url": "https://bad.example/x"})
    assert status == 502 and body["error"] == "enqueue_failed"
    assert "bad_url" in body["detail"]
    assert d.magpie_snapshot()["sends"][0]["state"] == "refused"
    assert "open" not in magpie.log.read_text()


def test_the_section_carries_no_path(magpie):
    d = Daemon()
    run(d, "magpie_add", {"url": "https://example.com/a"})
    run(d, "magpie_ask", {"question": "q"})
    text = json.dumps(d.magpie_snapshot())
    assert "/Users/" not in text and str(magpie.tmp) not in text
    assert set(d.magpie_snapshot()) == {
        "supported", "enabled", "installed", "takes_send_id", "sends",
        "asks", "busy"}


def test_the_snapshot_is_safe_before_any_look():
    section = Daemon().magpie_snapshot()
    assert section["supported"] and section["enabled"]
    assert section["installed"] is False and section["sends"] == []
    assert Daemon().magpie_installed_hint() is None


def test_the_last_twenty_are_kept(magpie):
    d = Daemon()
    rows = d._mg()["sends"]
    rows[:] = [{"id": str(i)} for i in range(25)]
    d._magpie_keep(rows)
    assert len(rows) == mb.KEEP == daemon_magpie.bridge.KEEP


def test_twenty_asks_an_hour_then_plain_words(magpie, monkeypatch):
    monkeypatch.setattr(mb, "MAX_ASKS_PER_HOUR", 2)
    d = Daemon()
    codes = [run(d, "magpie_ask", {"question": f"q{i}"}) for i in range(3)]
    assert [c[0] for c in codes] == [200, 200, 429]
    assert codes[2][1]["error"] == "too_many"
    assert "Claude usage" in codes[2][1]["detail"]
    assert mb.MAX_ASKS_PER_HOUR == 2 and mb.ASK_WINDOW_SECONDS == 3600


def test_the_picture_stays_small_with_twenty_full_asks():
    d = Daemon()
    rows = d._mg()["asks"]
    for i in range(20):
        rows.append({"id": f"a-{i}", "question": "q" * 2000, "at": "t",
                     "state": "answered", "answer_markdown": "w" * 8000,
                     "sources": [{"n": n, "title": "t" * 200}
                                 for n in range(20)],
                     "not_covered": ["n" * 300] * 10, "detail": ""})
    section = d.magpie_snapshot()
    full = [a for a in section["asks"] if len(a["answer_markdown"]) > 200]
    assert len(full) == mb.FULL_ANSWERS
    assert all(len(a["answer_markdown"]) <= mb.PREVIEW_CHARS
               for a in section["asks"][mb.FULL_ANSWERS:])
    assert api_server._embedded_bytes(section) < \
        api_server.PHONE_PICTURE_MAX_BYTES // 4


def test_a_switched_off_section_carries_no_sends_or_asks(magpie):
    d = Daemon()
    run(d, "magpie_add", {"url": "https://example.com/a"})
    run(d, "magpie_ask", {"question": "q"})
    d.magpie_enabled = False
    section = d.magpie_snapshot()
    assert section["enabled"] is False
    assert section["sends"] == [] and section["asks"] == []


def test_the_paired_bot_is_not_shown_the_section():
    srv = object.__new__(ApiServer)

    class _D:
        def state(self, **_):
            return {"magpie": {"supported": True}, "counts": {},
                    "generated_at": 1}
    srv.state = lambda done_review=False: _D().state()
    srv._daemon = _D()
    srv._phone_boards = {}
    srv._phone_prepared, srv._phone_beat, srv._phone_clock = {}, {}, float
    srv._remember_phone_board = lambda *a, **k: None
    phone = json.loads(srv._state_answer({})[2])
    bot = json.loads(srv._state_answer({}, headless=True)[2])
    assert "magpie" in phone and "magpie" not in bot


def test_a_send_nobody_picked_up_fails_after_two_minutes(magpie):
    d = Daemon()
    run(d, "magpie_add", {"url": "https://example.com/a"})
    (magpie.inbox / "job1.json").unlink()
    asyncio.run(d._magpie_refresh())
    assert d.magpie_snapshot()["sends"][0]["state"] == "waiting"
    d._mg()["sends"][0]["sent_mono"] -= mb.SEND_STALE_SECONDS + 1
    asyncio.run(d._magpie_refresh())
    row = d.magpie_snapshot()["sends"][0]
    assert (row["state"], row["detail"]) == ("failed", mb.STALE_SEND_DETAIL)


def test_an_earlier_send_of_the_same_link_is_not_this_ones_job(magpie):
    d = Daemon()
    run(d, "magpie_add", {"url": "https://example.com/a"})
    (magpie.inbox / "job1.json").unlink()
    magpie.history.write_text(json.dumps({"jobs": [{
        "input": "https://example.com/a", "title": "Old",
        "createdAt": "2020-01-01T00:00:00Z",
        "state": {"type": "succeeded"}}]}))
    asyncio.run(d._magpie_refresh())
    assert d.magpie_snapshot()["sends"][0]["state"] == "waiting"


def test_the_inbox_is_read_before_the_history(magpie, monkeypatch):
    order = []
    monkeypatch.setattr(mb, "inbox_holds",
                        lambda ident, inbox=None: order.append("inbox"))
    monkeypatch.setattr(mb, "read_history",
                        lambda path=None: order.append("history") or [])
    Daemon()._magpie_read_progress([{"magpie_id": "x"}])
    assert order == ["inbox", "history"]


def test_a_stop_kills_the_child_and_reaps_it(magpie):
    d = Daemon()
    (magpie.tmp / "hold").write_text("")

    async def go():
        srv = object.__new__(ApiServer)
        srv._daemon = d
        await srv._lan_run("magpie_ask", {"question": "slow"})
        await asyncio.sleep(0.3)
        await d._magpie_stop()
        return d._mg()["tasks"]
    assert asyncio.run(go()) == set()
    (magpie.tmp / "hold").unlink()


def test_the_wake_does_not_delay_the_reply(magpie, monkeypatch):
    d = Daemon()
    calls = []
    real = d._magpie_run

    async def slow(argv, cwd, timeout):
        if argv[0] == mb.OPEN_BINARY:
            calls.append("open-started")
            await asyncio.sleep(0.5)
            calls.append("open-done")
            return 0, b""
        return await real(argv, cwd, timeout)
    d._magpie_run = slow

    async def go():
        srv = object.__new__(ApiServer)
        srv._daemon = d
        out = await srv._lan_run("magpie_add", {"url": "https://example.com/a"})
        calls.append("replied")
        await asyncio.gather(*d._mg()["tasks"])
        return out
    asyncio.run(go())
    assert calls.index("replied") < calls.index("open-done")


def test_a_look_asked_for_off_the_loop_runs_on_the_daemons_loop(magpie):
    import threading
    d = Daemon()

    async def go():
        d._magpie_start()
        await asyncio.gather(*d._mg()["tasks"])
        assert d.magpie_installed_hint() is True
        d._mg()["detected_at"] = 0.0
        d._mg()["detection"] = None
        t = threading.Thread(target=d._magpie_refresh_soon)
        t.start()
        t.join()
        await asyncio.sleep(0.2)
        await asyncio.gather(*d._mg()["tasks"])
        return d.magpie_installed_hint()
    assert asyncio.run(go()) is True


def test_detection_is_only_repeated_when_the_cache_is_stale(magpie, monkeypatch):
    d = Daemon()
    seen = []
    real = mb.detect
    monkeypatch.setattr(mb, "detect", lambda *a: seen.append(1) or real(*a))
    asyncio.run(d._magpie_refresh())
    asyncio.run(d._magpie_refresh())
    assert len(seen) == 1


def test_the_daemon_starts_and_stops_magpie():
    import inspect
    from dark_army_daemon import daemon as daemon_mod
    source = inspect.getsource(daemon_mod.BobDaemon)
    assert "self._magpie_start()" in source
    assert "await self._magpie_stop()" in source


# --- the preference and the Mac's switch -------------------------------------


def test_the_preference_defaults_on_and_has_a_panel_action():
    assert DEFAULTS["magpie_enabled"] is True
    assert "set_magpie_enabled" in BobCompanionApp.PANEL_ACTIONS


def test_the_switch_saves_sets_the_daemon_and_republishes(monkeypatch):
    from dark_army_menubar import app as A
    saved = []
    monkeypatch.setattr(A, "save_preferences",
                        lambda updates: saved.append(updates))
    published = []

    class FakeDaemon:
        magpie_enabled = True

        async def _publish_board(self):
            published.append(1)

    def fake_threadsafe(coro, loop):
        coro.close()
        published.append("sent")
    monkeypatch.setattr(A.asyncio, "run_coroutine_threadsafe", fake_threadsafe)
    app = object.__new__(BobCompanionApp)
    app._settings = {}
    app._daemon = FakeDaemon()
    app._loop = object()
    app._set_magpie_enabled(False)
    assert saved == [{"magpie_enabled": False}]
    assert app._settings["magpie_enabled"] is False
    assert app._daemon.magpie_enabled is False
    assert published == ["sent"]


def test_the_menubar_loads_the_switch_into_the_daemon():
    from inspect import getsource
    source = getsource(BobCompanionApp)
    assert 'prefs.get("magpie_enabled", True)' in source
    assert "self._daemon.magpie_enabled = bool(" in source


# --- the Mac panel's row ----------------------------------------------------


def test_the_panel_row_and_its_words():
    settings = (PANEL / "Settings.swift").read_text()
    assert 'raw["magpie_enabled"] as? Bool' in settings
    assert "var magpieEnabled = true" in settings
    rows = (PANEL / "SettingsDeviceRows.swift").read_text()
    assert '"Magpie on the phone"' in rows
    assert 'action: "set_magpie_enabled"' in rows
    assert "Magpie was found on this Mac" in rows
    assert "Magpie is not installed on this Mac" in rows
    model = (PANEL / "SettingsMenuModel.swift").read_text()
    assert '"set_magpie_enabled",' in model


# --- the send id: each link reaches Magpie once --------------------------------


SEND = {"url": "https://example.com/a", "send_id": "abc-123"}


def enqueues(magpie) -> int:
    if not magpie.log.exists():
        return 0
    return sum(1 for line in magpie.log.read_text().splitlines()
               if line.startswith("enqueue"))


def test_the_same_send_id_twice_runs_magpie_once(magpie):
    d = Daemon()
    status, first = run(d, "magpie_add", dict(SEND))
    again_status, again = run(d, "magpie_add", dict(SEND))
    assert (status, again_status) == (200, 200)
    assert again["id"] == first["id"]
    assert enqueues(magpie) == 1
    assert len(d.magpie_snapshot()["sends"]) == 1
    assert [e for e, _ in d.events] == ["magpie_link_sent"]
    assert len(d._mg()["times"]) == 1
    section = d.magpie_snapshot()
    assert section["takes_send_id"] is True
    assert section["sends"][0]["send_id"] == "abc-123"


def test_two_copies_at_once_make_one_run(magpie):
    d = Daemon()
    srv = object.__new__(ApiServer)
    srv._daemon = d

    async def go():
        out = await asyncio.gather(srv._lan_run("magpie_add", dict(SEND)),
                                   srv._lan_run("magpie_add", dict(SEND)))
        await asyncio.gather(*d._mg()["tasks"])
        return out
    out = asyncio.run(go())
    assert [o[0] for o in out] == [200, 200]
    assert enqueues(magpie) == 1
    assert len(d.magpie_snapshot()["sends"]) == 1


def test_a_failed_send_id_answers_its_failure_without_a_run(magpie):
    d = Daemon()
    bad = {"url": "https://example.com/bad", "send_id": "x1"}
    status, body = run(d, "magpie_add", dict(bad))
    again_status, again = run(d, "magpie_add", dict(bad))
    assert (status, again_status) == (502, 502)
    assert again["detail"] == body["detail"]
    assert enqueues(magpie) == 1


@pytest.mark.parametrize("bad", ["", "a b", "x" * 65, "../x", 7, "a_b"])
def test_a_bad_send_id_is_treated_as_absent(magpie, bad):
    d = Daemon()
    for _ in range(2):
        status, _ = run(d, "magpie_add",
                        {"url": "https://example.com/a", "send_id": bad})
        assert status == 200
    assert enqueues(magpie) == 2
    assert [s["send_id"] for s in d.magpie_snapshot()["sends"]] == ["", ""]


def test_without_a_send_id_behaves_as_before(magpie):
    d = Daemon()
    run(d, "magpie_add", {"url": "https://example.com/a"})
    run(d, "magpie_add", {"url": "https://example.com/a"})
    assert enqueues(magpie) == 2


def test_a_refusal_before_a_row_leaves_none(magpie):
    d = Daemon()
    d.magpie_enabled = False
    status, body = run(d, "magpie_add", dict(SEND))
    assert (status, body["error"]) == (409, "magpie_off")
    d.magpie_enabled = True
    assert d.magpie_snapshot()["sends"] == []
    assert run(d, "magpie_add", dict(SEND))[0] == 200


def reborn() -> "Daemon":
    d = Daemon()

    async def go():
        d._magpie_start()
        await asyncio.gather(*d._mg()["tasks"])
    asyncio.run(go())
    return d


def test_the_sends_survive_a_new_daemon(magpie):
    d = Daemon()
    run(d, "magpie_add", dict(SEND))
    run(d, "magpie_ask", {"question": "what about retail?"})
    second = reborn()
    rows = second.magpie_snapshot()["sends"]
    assert [(r["send_id"], r["url"]) for r in rows] == [
        ("abc-123", "https://example.com/a")]
    assert second.magpie_snapshot()["asks"] == []
    assert run(second, "magpie_add", dict(SEND))[0] == 200
    assert enqueues(magpie) == 1


@pytest.mark.parametrize("text", [
    "not json", "[]", '{"version": 99, "sends": []}', '{"sends": 3}', ""])
def test_a_damaged_or_newer_saved_file_reads_as_empty(magpie, text):
    from dark_army_daemon import paths
    paths.MAGPIE_SENDS_PATH.write_text(text)
    assert reborn().magpie_snapshot()["sends"] == []


@pytest.mark.parametrize("since", ["1" + "0" * 400, "1e999"])
def test_a_saved_age_that_is_no_finite_number_reads_as_zero(magpie, since):
    from dark_army_daemon import paths
    paths.MAGPIE_SENDS_PATH.write_text(
        '{"version": 1, "sends": [{"id": "s-1", "url": "https://x.example",'
        ' "state": "waiting", "since": %s}]}' % since)
    d = reborn()
    assert d._mg()["sends"][0]["since"] == 0.0
    # Age zero is long ago, so the two-minute rule settles the row.
    assert d.magpie_snapshot()["sends"][0]["state"] == "failed"


def reserved_before_restart(magpie) -> None:
    """A row saved while its command was still out."""
    d = Daemon()

    async def go():
        real = d._magpie_run

        async def stop_here(argv, cwd, timeout):
            raise asyncio.CancelledError
        d._magpie_run = stop_here
        with pytest.raises(asyncio.CancelledError):
            await d.magpie_add("https://example.com/a", send_id="abc-123")
        d._magpie_run = real
    asyncio.run(go())


def test_a_row_reserved_before_a_restart_ends_filed_when_history_has_it(magpie):
    reserved_before_restart(magpie)
    magpie.history.write_text(json.dumps({"jobs": [{
        "input": "https://example.com/a", "title": "A title",
        "state": {"type": "succeeded"}}]}))
    d = reborn()
    row = d.magpie_snapshot()["sends"][0]
    assert (row["state"], row["send_id"]) == ("filed", "abc-123")


def test_a_row_reserved_before_a_restart_ends_failed_when_history_does_not(
        magpie, monkeypatch):
    reserved_before_restart(magpie)
    monkeypatch.setattr(mb, "SEND_STALE_SECONDS", -1)
    d = reborn()
    row = d.magpie_snapshot()["sends"][0]
    assert (row["state"], row["detail"]) == ("failed", mb.STALE_SEND_DETAIL)


def test_the_saved_file_is_private_and_holds_no_path_or_question(magpie):
    from dark_army_daemon import paths
    d = Daemon()
    run(d, "magpie_add", dict(SEND))
    run(d, "magpie_ask", {"question": "what about retail?"})
    path = paths.MAGPIE_SENDS_PATH
    assert path.stat().st_mode & 0o777 == 0o600
    text = path.read_text()
    assert str(magpie.tmp) not in text and "retail" not in text
    assert "sent_mono" not in text
    assert path.name in paths._PRIVATE_FILES


def test_switched_off_hides_the_saved_rows(magpie):
    d = Daemon()
    run(d, "magpie_add", dict(SEND))
    second = reborn()
    second.magpie_enabled = False
    assert second.magpie_snapshot()["sends"] == []
