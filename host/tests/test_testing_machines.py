"""The testing machines' section, verbs and helpers
(`dark_army_daemon/daemon_test_machines.py`), with a stand-in for the other
Mac and for `tools/other_mac.py`. Everything lives in `tmp_path`."""

from __future__ import annotations

import asyncio
import base64
import fcntl
import json
import os
import shutil
import stat
import subprocess
import time
import types
from pathlib import Path

import pytest

from dark_army_daemon import api_server, paths, setting_asks
from dark_army_daemon import daemon_test_machines as dtm
from dark_army_daemon import machine_link as link
from dark_army_daemon.api_server import ApiServer, _Request
from tests import waits

REPO = Path(__file__).resolve().parents[2]
REAL_KEY = dtm.make_key
BLOB = b"\0\0\0\x0bssh-ed25519\0\0\0 " + bytes(range(32))
KEY = base64.b64encode(BLOB).decode()
SEEN = dtm.host_key("air ssh-ed25519 %s\n" % KEY)[0]
#: `tools/other_mac.py`, as far as the daemon knows it.
TOOL = '''
import json, sys
kind = sys.argv[1]
if "--kind" in sys.argv and kind == "trial":
    print(json.dumps({"ok": False, "words": "2 failed of " + sys.argv[-1]}))
    raise SystemExit
print(json.dumps({"percent": 40, "words": "Working"}), flush=True)
if kind == "check":
    print(json.dumps({"checks": [{"id": "power", "state": "ok", "words": "w", "fix": "",
                                  "copy": ""}], "ok": True, "cores": 10, "memory_gb": 24}))
else:
    print(json.dumps({"ok": True, "words": "Good", "seconds": 3}))
'''


@pytest.fixture
def desk(tmp_path, monkeypatch):
    folder, root = tmp_path / "state", tmp_path / "code"
    folder.mkdir()
    (root / "tools").mkdir(parents=True)
    (root / "tools/other_mac.py").write_text(TOOL)

    def make_key(folder, key):
        home = link.key_folder(folder, key)
        home.mkdir(parents=True)
        (home / "key").write_text("PRIVATE")
        (home / "key.pub").write_text("ssh-ed25519 %s dark-army:%s\n" % (KEY, key))
    monkeypatch.setattr(dtm, "make_key", make_key)
    monkeypatch.setattr(dtm, "scan", lambda address: (SEEN, "ssh-ed25519 " + KEY))
    monkeypatch.setattr(link, "ssh_argv", lambda *_: ["/usr/bin/false"])
    events: list = []
    desk = dtm.MachineDesk(
        folder, checkout=lambda: str(root), vitals=lambda: {"cpu": 12.4},
        titles=lambda: {"0123abcd": "A card"}, changed=lambda: None,
        track=lambda event, props: events.append((event, props)))
    desk.events = events
    return desk


async def _ready(desk, **more) -> str:
    """A machine that has been through every step."""
    ok, words, key = await desk.act("test_machine_add", {
        "name": "Air", "address": "tests@air.local"})
    assert ok, words
    link.write_list(desk.folder, lambda machines: [link.clean({
        **m, "step": "done", "on": True, "cores": 10, "memory_gb": 24,
        "kinds": {"cards": True, "merges": True}, **more}) for m in machines])
    desk.refresh()
    return key


@pytest.mark.asyncio
async def test_list_empty_is_quiet_and_a_damaged_one_is_put_aside(desk):
    desk.refresh()
    desk.reconcile(time.time())
    assert os.listdir(desk.folder) == [] and desk.watches == {}
    section = desk.section
    assert (section["available"], section["usable"], section["machines"]) == (True, True, [])
    assert section["here"] == {"reading": dtm.BLANK, "runs": [], "waiting": 0, "line": [],
                               "stays": []}
    (desk.folder / link.LIST_NAME).write_text("{not json")
    desk.refresh()
    assert desk.section["machines"] == []
    assert (await desk.act("test_machine_add", {"name": "Air", "address": "t@a"}))[0]
    path = desk.folder / link.LIST_NAME
    doc = json.loads(path.read_text())
    doc["machines"][0].update(step="later", on=True, extra=1)
    odd = {"id": "?", "of": "a newer build"}
    path.write_text(json.dumps({**doc, "machines": [odd, *doc["machines"]]}))
    link.write_list(desk.folder, lambda machines: [{**m, "name": "Den"} for m in machines])
    assert json.loads(path.read_text())["machines"] == [
        {**doc["machines"][0], "name": "Den"}, odd]
    path.write_text(json.dumps({**doc, "machines": doc["machines"] * 2}))
    assert (await desk.act("test_machine_set", {
        "id": doc["machines"][0]["id"], "changes": {"on": False}}))[0]
    [row] = json.loads(path.read_text())["machines"]  # Off sticks in a newer build
    assert (row["on"], row["step"]) == (False, "later")
    kept = [n for n in os.listdir(desk.folder) if n.startswith(link.LIST_NAME + ".")]
    assert [(desk.folder / n).read_text() for n in kept] == ["{not json"]


@pytest.mark.asyncio
async def test_trust_every_step_from_the_address_to_the_first_run(desk):
    async def press(action, key="", **more):
        got = await desk.act("test_machine_" + action, {"id": key, **more})
        while desk.jobs:
            await asyncio.sleep(0.005)
        await asyncio.sleep(0)
        return got[:2]
    for name, address, no in (("", "t@a", "name"), ("A", "a.local", "login@name"),
                              ("A", "-oProxyCommand=x@a", "login@name")):
        ok, words = await press("add", name=name, address=address)
        assert not ok and no in words
    ok, _words, key = await desk.act("test_machine_add", {"name": "Air", "address": "t@a"})
    assert ok and desk.section["machines"][0]["state"] == "setting_up"
    assert await press("add", name="B", address="T@A") == (
        False, "That Mac is on the list already")
    assert not (await press("check", key))[0]  # nobody has said it is the right one
    known = link.key_folder(desk.folder, key) / "known_hosts"
    assert await press("look", key) == (True, "") and not known.exists()
    assert desk.page()["machines"][0]["fingerprint_seen"] == SEEN
    assert not (await press("trust", key, fingerprint="SHA256:" + "A" * 43))[0]
    assert not known.exists()
    assert (await press("trust", key, fingerprint=SEEN))[0]
    assert known.read_text() == "%s ssh-ed25519 %s\n" % (key, KEY)
    assert stat.S_IMODE(known.stat().st_mode) == 0o600
    assert not (await press("set", key, changes={"on": True}))[0]
    assert (await desk.act("test_machine_check", {"id": key}))[0]
    [going] = desk.page()["machines"]  # a window opened now can tell
    assert (going["job"]["kind"], going["checks"]) == ("check", [])
    for action, step in (("", "prepare"), ("prepare", "trial"), ("trial", "done")):
        assert (await press(action, key))[0] or not action
        assert desk.machines[0]["step"] == step
    [row] = desk.page()["machines"]
    assert row["on"] and row["cores"] == 10 and row["runs_most"] == 2 and row["job"] is None
    assert {k: v["on"] for k, v in row["kinds"].items()} == {
        "cards": True, "merges": True, "panel": False, "phone": False}
    assert [c["id"] for c in row["checks"]] == ["power", "prepare", "trial"]
    assert [(p["step"], p["tests"]) for e, p in desk.events
            if e == "test_machine_step"] == [
        ("address", "none"), ("trust", "none"), ("trust", "none"), ("checks", "none"),
        ("prepare", "none"), ("trial", "host")]
    # A trial of one more kind is said on its own row and switches nothing on;
    # what is missing there for a kind stands beside it.
    link.add_row(desk.folder, machine=key, kind="phone", trial=True, result="failed", seconds=9)
    assert (await press("trial", key, kind="phone"))[0]
    assert not (await press("trial", key, kind="relay"))[0]
    [row] = desk.page()["machines"]
    phone, panel = row["kinds"]["phone"], row["kinds"]["panel"]
    assert (phone["said"], phone["missing"], phone["last"]["result"], phone["on"]) == (
        "2 failed of phone", "", "failed", False)
    assert panel == {"on": False, "tried": False, "said": "", "last": None, "missing": "",
                     "fix": "", "copy": ""}
    assert row["checks"][-2]["words"] == "Good" and desk.events[-1][1] == {
        "step": "trial", "ok": False, "tests": "phone", "machines": 1}
    (Path(desk.root) / "tools/other_mac.py").write_text(TOOL.replace(
        '"power", "state": "ok"', '"metal", "state": "warn"').replace(
        '"copy": ""', '"copy": "paste me"'))
    assert (await press("trial", key, kind="panel"))[0]  # looked at first, and not sent
    kinds = desk.page()["machines"][0]["kinds"]
    assert (kinds["panel"]["missing"], kinds["panel"]["copy"], kinds["panel"]["said"]) == (
        "Mac app tests need one more part of Xcode there.", "paste me", "")
    assert kinds["phone"]["missing"] and not kinds["cards"]["missing"]
    assert desk.events[-1][1]["step"] == "checks"
    assert (await press("trial", key))[0] and desk.events[-1][1]["ok"]  # Python as before


def test_trust_the_line_to_paste_adds_one_restricted_key_once(desk, tmp_path):
    REAL_KEY(desk.folder, "0a1b2c3d")
    made = link.key_folder(desk.folder, "0a1b2c3d")
    assert stat.S_IMODE((made / "key").stat().st_mode) == 0o600
    assert stat.S_IMODE(made.stat().st_mode) == stat.S_IMODE(made.parent.stat().st_mode) == 0o700
    public = (made / "key.pub").read_text().split()[1]
    line = dtm.paste_line(desk.folder, "0a1b2c3d")
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    keys = home / ".ssh/authorized_keys"
    keys.write_text("ssh-rsa AAAA somebody")
    for _ in range(2):
        subprocess.run(["/bin/zsh", "-fc", line], env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
                       capture_output=True, timeout=10)
    assert keys.read_text().splitlines() == [
        "ssh-rsa AAAA somebody", "restrict ssh-ed25519 %s dark-army:0a1b2c3d" % public]
    assert stat.S_IMODE(keys.stat().st_mode) == 0o600
    (made / "key.pub").write_text("ssh-ed25519 '; x'")
    assert dtm.paste_line(desk.folder, "0a1b2c3d") == ""


@pytest.mark.asyncio
async def test_set_keeps_its_bounds_and_a_new_address_is_trusted_for_nothing(desk):
    key = await _ready(desk)

    async def change(**changes):
        return (await desk.act("test_machine_set", {"id": key, "changes": changes}))[:2]
    assert (await change(name="Den", runs_at_once=9, side_by_side=99, when="night",
                         kinds={"cards": False, "merges": True, "panel": False}))[0]
    [m] = desk.machines
    assert (m["name"], m["runs_at_once"], m["when"], m["kinds"]["cards"]) == (
        "Den", 2, "night", False)
    assert m["side_by_side"] == link.bounds(m)[1]
    assert await change(kinds={"phone": True}) == (False, "Not tried on that Mac yet")
    link.change_state(desk.folder, key, lambda s: s.update(proved=["panel"]))
    assert (await change(kinds={"panel": True, "merges": True}))[0]
    assert desk.events[-1] == ("test_machine_kind_set", {"kind": "panel", "on": True})
    for bad in ({}, {"id": "x"}, {"on": 1}, {"runs_at_once": True}, {"when": "never"},
                {"address": "a b@c"}):
        assert not (await change(**bad))[0], bad
    link.change_state(desk.folder, key, lambda s: s.update(trust=4, venv_digest="d"))
    fd = link.take_slot(desk.lock, desk.machines[0], {})
    assert (await change(address="t@other"))[1] == \
        "Change its address when nothing is running there"
    os.close(fd)
    assert (await change(address="t@other"))[0]
    [m] = desk.machines
    assert (m["step"], m["on"]) == ("trust", False)
    assert link.state_of(link.read_state(desk.folder), key)["trust"] == 0


@pytest.mark.asyncio
async def test_trust_another_identity_forgets_all_the_first_one_showed(desk, monkeypatch):
    key = await _ready(desk)

    async def trust(code):
        return (await desk.act("test_machine_trust", {"id": key, "fingerprint": code}))[0]
    known = link.key_folder(desk.folder, key) / "known_hosts"
    known.write_text("%s ssh-ed25519 %s\n" % (key, KEY))
    link.change_state(desk.folder, key, lambda s: s.update(trust=4, proved=["cards"]))
    assert await trust(SEEN) and desk.machines[0]["on"]  # the same Mac: nothing changes
    other = base64.b64encode(BLOB[:-1] + b"x").decode()
    code = dtm.host_key("air ssh-ed25519 %s" % other)[0]
    monkeypatch.setattr(dtm, "scan", lambda address: (code, "ssh-ed25519 " + other))
    fd = link.take_slot(desk.lock, desk.machines[0], {})
    assert not await trust(code) and KEY in known.read_text()
    os.close(fd)
    assert await trust(code) and other in known.read_text()
    assert (desk.machines[0]["step"], desk.machines[0]["on"]) == ("checks", False)
    assert link.state_of(link.read_state(desk.folder), key)["proved"] == []


@pytest.mark.asyncio
async def test_remove_takes_the_key_and_says_what_is_left_there(desk):
    key = await _ready(desk)
    fd = link.take_slot(desk.lock, desk.machines[0], {})
    assert not (await desk.act("test_machine_remove", {"id": key}))[0]
    os.close(fd)
    assert (await desk.act("test_machine_remove", {"id": key}))[0]
    assert not link.key_folder(desk.folder, key).exists() and desk.section["machines"] == []
    [left] = desk.page()["leftovers"]
    assert "dark-army:%s$" % key in left["copy"] and left["words"].startswith("Air ")
    assert (await desk.act("test_machine_check", {"id": key}))[1] == dtm.GONE


def _shape(value, at: str) -> set:
    """Every name in it, with where it is."""
    if isinstance(value, list):
        return {at}.union(*(_shape(row, at) for row in value))
    return {at}.union(*(_shape(v, "%s.%s" % (at, k)) for k, v in value.items())) \
        if isinstance(value, dict) else {at}


@pytest.mark.asyncio
async def test_section_a_run_there_and_nothing_private(desk):
    key = await _ready(desk)
    link.write_private(link.key_folder(desk.folder, key) / "known_hosts", "x")
    fd = link.take_slot(desk.lock, desk.machines[0], {
        "pid": os.getpid(), "machine": key, "kind": "cards", "card": "0123abcd",
        "since": 5, "percent": 43, "commit": "c" * 40, "label": "x"})
    desk.refresh()
    [row] = desk.section["machines"]
    assert row["state"] == "testing"
    assert (row["runs"][0]["title"], row["runs"][0]["percent"]) == ("A card", 40)
    seen = _shape(desk.section, "section")
    os.close(fd)
    line = json.dumps({"pid": os.getpid(), "front": True, "since": 7})
    with open(desk.lock, "w+") as here:  # its line alone says nothing: the lock does
        here.write(line)
        here.flush()
        desk.refresh()
        assert desk.section["here"]["runs"] == []
        fcntl.flock(here, fcntl.LOCK_EX)
        desk.refresh()
        assert [r["kind"] for r in desk.section["here"]["runs"]] == ["merges"]
        # Why each run is here while the other Mac is free, first in line first.
        queue = Path("%s.queue" % desk.lock)
        queue.mkdir()
        card = "/x/.worktrees/card-0123abcd/host"
        for at, (kind, cwd, use) in enumerate((
                ("panel", card, "tests"), ("phone", card, "tests"), ("panel", card, "build"),
                ("host", "/x/host", "tests"), ("host", card, "tests"), ("host", card, "review"),
                ("phone", card, ""))):
            (queue / ("%020d-%d" % (at, os.getpid()))).write_text(
                json.dumps({"kind": kind, "cwd": cwd, "use": use}))
        rest = int(time.time()) + 600
        link.change_state(desk.folder, key, lambda s: s.update(
            proved=["phone"], swift_rest={"phone": rest}))
        desk.watches[key] = watch = dtm.Watch()
        watch.hear({"cpu": 5}, time.time())
        desk.refresh()
        here = desk.section["here"]
        assert (here["line"], here["waiting"]) == (
            ["panel", "phone", "panel", "cards", "cards", "cards", "phone"], 7)
        assert [(s["kind"], s["why"]) for s in here["stays"]] == [
            ("panel", "not_tried"), ("phone", "kind_off"), ("panel", "no_suite"),
            ("cards", "no_folder"), ("cards", "review"), ("merges", "decides")]
        desk.machines[0]["kinds"]["phone"] = True
        desk.compose(time.time())
        here, [row] = desk.section["here"], desk.section["machines"]
        assert here["stays"][1] == {"kind": "phone", "machine": key, "why": "resting",
                                    "until": rest}
        assert row["rests"] == [{"kind": "phone", "until": rest}]
        desk.compose(rest + 1)
        assert desk.section["machines"][0]["rests"] == []
        assert "/x/" not in json.dumps(here) and "front" not in here["runs"][0]
        seen |= _shape(desk.section, "section")
    del desk.watches[key]
    desk.refresh()
    before = desk.section["serial"]
    link.add_row(desk.folder, machine=key, kind="cards", card="0123abcd", result="passed",
                 seconds=130)
    desk.refresh()
    [row] = desk.section["machines"]
    assert (row["state"], row["last"]["result"]) == ("unknown", "passed")
    assert desk.section["serial"] == before + 1
    # What the panel's tests read is what is really sent, name for name.
    # The page repeats a machine's row of the section, which nobody reads there.
    desk._note(key, "trial", True, "Good")
    desk.rows[-1]["trial"] = True
    page = desk.page()
    page["machines"] = [{k: v for k, v in m.items() if k == "id" or k not in row}
                        for m in page["machines"]]
    seen |= _shape(desk.section, "section") | _shape(page, "page")
    fixture = json.loads((REPO / "panel/Tests/Fixtures/test-machines.json").read_text())
    assert seen == _shape(fixture["section"], "section") | _shape(fixture["page"], "page")
    told = json.dumps(desk.section) + json.dumps(desk.events)
    for private in ("air.local", KEY, SEEN, "PRIVATE", str(desk.folder), "known_hosts"):
        assert private not in told
    assert desk.events[-1] == ("test_machine_run_ended", {
        "kind": "cards", "result": "passed", "why": "none", "compared": "none",
        "minutes": 2})


def test_quiet_a_wobble_shows_nothing_and_silence_is_told_once():
    watch = dtm.Watch()
    assert watch.hear({"cpu": 41.0, "chip_c": 60.2, "thermal": "hot", "charging": True}, 1000)
    assert watch.reading(1000) == {**dtm.BLANK, "cpu": 40, "chip_c": 60, "thermal": "hot",
                                   "charging": True}
    assert not watch.hear({"cpu": 44.9, "chip_c": 61.9, "thermal": "hot",
                           "charging": True}, 1100)
    assert not watch.hear({"cpu": 90.0}, 1010)  # too soon after the last frame
    assert watch.hear({"cpu": 90.0, "thermal": "boiling", "chip_c": True}, 1200)
    assert watch.reading(1200) == {**dtm.BLANK, "cpu": 90}
    # Near a limit a figure is exact, and what is known of the disk is kept.
    raw = {"battery": 24, "disk_gb": 9, "disk_total_gb": 228, "tests_gb": 14.24,
           "cleared_at": 5, "cleared_gb": 3.4, "stays_awake": True}
    assert dtm.rounded(raw, {"battery": 25, "disk_gb": 10, "tests_gb": 14.0}) == {
        **dtm.BLANK, "battery": 24, "disk_gb": 9, "disk_total_gb": 228, "tests_gb": 14.0,
        "cleared_at": 5, "cleared_gb": 3.4}
    assert dtm.known(raw)["stays_awake"] is True
    assert watch.reading(1200 + 899)["old_since"] is None
    assert watch.reading(1200 + 901)["old_since"] == watch.reading(9000)["old_since"] == 1200


@pytest.mark.asyncio
async def test_there_one_helper_answers_and_goes_with_the_machine(desk, monkeypatch, tmp_path):
    sources = tmp_path / "sources"
    sources.mkdir()
    for name in ("machine_sensors.py", "machine_watch.py"):
        shutil.copy(dtm.SOURCES / name, sources / name)
    with open(sources / "machine_watch.py", "a") as handle:
        handle.write("\npower = lambda text=None: (False, 20)\nthermal = lambda: 'normal'\n"
                     "busy = lambda before, after: 3.0\nticks = lambda: (0, 0, 0, 0)\n"
                     "on_screen = lambda: True\nlid_closed = lambda: False\n")
    monkeypatch.setattr(dtm, "SOURCES", sources)
    monkeypatch.setattr(link, "ssh_argv", lambda *_: ["/bin/sh", "-c", link.REMOTE])
    key = await _ready(desk)
    desk.reconcile(time.time())
    watch = desk.watches[key]
    # The helper starts a second Python and measures for a second first.
    until = time.monotonic() + waits.PROCESS_WAIT_S
    while not (key in link.read_state(desk.folder) and watch.shown):
        assert time.monotonic() < until, watch.dropped or "no reading came"
        await asyncio.sleep(0.005)
    proc = watch.proc
    desk.refresh()
    [row] = desk.section["machines"]
    assert (row["state"], row["why"], row["reading"]["battery"]) == ("not_ready", "battery", 20)
    seen = link.read_state(desk.folder)[key]["seen"]
    assert (seen["charging"], seen["battery"], seen["lid_closed"]) == (False, 20, False)
    assert "stays_awake" in seen
    await desk.act("test_machine_set", {"id": key, "changes": {"on": False}})
    desk.reconcile(time.time())
    assert desk.watches == {} and desk.section["machines"][0]["state"] == "paused"
    await asyncio.wait_for(proc.wait(), 5)
    await desk.stop()


@pytest.mark.asyncio
async def test_hang_a_machine_that_floods_is_dropped_and_ends_at_once(desk, monkeypatch):
    key = await _ready(desk)
    writes = []
    monkeypatch.setattr(link, "change_state", lambda *args: writes.append(args))
    monkeypatch.setattr(link, "program", lambda *_: b"")

    def says(line):
        monkeypatch.setattr(link, "ssh_argv", lambda *_: [
            "/usr/bin/yes", line])
        return desk._listen(dtm.Watch(), desk.machines[0])
    began = time.monotonic()
    assert await says('{"thermal": "%s", "cpu": 1e999}' % ("x" * 9000)) == "unclear"
    assert len(writes) == 1
    with pytest.raises((RecursionError, ValueError)):
        await says("[" * 60000)
    desk.reconcile(time.time())
    watch = desk.watches[key]
    while not watch.dropped:
        await asyncio.sleep(0.005)
    desk.refresh()
    assert desk.section["machines"][0]["state"] == "offline" and not watch.task.done()
    await desk.stop()
    assert time.monotonic() - began < 4
    assert dtm.known({"thermal": ["hot"], "cpu": float("nan"), "disk_gb": True, "screen": 1,
                      "disk_total_gb": 100001, "tests_gb": "14", "cleared_gb": -1,
                      "cleared_at": time.time() + 3600}) \
        == dtm.known({})


# --- the doors -----------------------------------------------------------------------


def _daemon():
    """No class: `tools/suite_budget.py` would count its methods as tests."""
    asked: list = []

    async def act(action, payload):
        asked.append(action)
        return False, "No", ""

    async def page():
        return {"machines": []}
    return types.SimpleNamespace(_agents_poller=None, asked=asked,
                                 test_machine_action=act, test_machines_page=page)


@pytest.mark.asyncio
async def test_person_only_every_verb_and_the_page():
    daemon = _daemon()
    server = ApiServer(daemon)
    server.token, server.session_token = "desk", "session"

    def post(action, token, origin=""):
        headers = {"content-type": "application/json", "x-bob-token": token}
        return _Request("POST", "/api/action", {}, {**headers, **(
            {"origin": origin} if origin else {})}, json.dumps({"action": action}).encode())
    for action in dtm.ACTIONS:
        assert server._test_machine_request(post(action, "session")) is None
        assert server._route(post(action, "session"))[0] == 403
        assert server._test_machine_request(post(action, "desk", "http://x.example")) is None
        assert server._test_machine_request(post(action, "desk"))[0] == action
        for others in (ApiServer.LAN_ACTIONS, ApiServer.REMOTE_ACTIONS,
                       api_server.SESSION_ACTIONS):
            assert action not in others
        assert action in setting_asks.HANDS_ONLY
    assert "/api/test-machines" not in api_server.SESSION_READS
    assert daemon.asked == []
    status, _type, body = await server._test_machine_action(dtm.ACTIONS[0], {})
    assert status == 409 and json.loads(body) == {"ok": False, "detail": "No", "id": ""}
    assert (await server._test_machine_action("quit", {}))[0] == 404


@pytest.mark.asyncio
async def test_person_only_the_page_over_a_real_connection():
    server = ApiServer(_daemon())
    server.token, server.session_token = "desk", "session"
    listening = await asyncio.start_server(server._handle_client, "127.0.0.1", 0)
    port = listening.sockets[0].getsockname()[1]
    try:
        for token, status in (("", 403), ("session", 403), ("desk", 200)):
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(("GET /api/test-machines HTTP/1.1\r\nHost: localhost:%d\r\n"
                          "X-Bob-Token: %s\r\nConnection: close\r\n\r\n" % (port, token)).encode())
            assert (await reader.readline()).split()[1] == b"%d" % status
            writer.close()
    finally:
        listening.close()


def test_private_the_files_and_the_keys_are_the_persons_alone():
    assert {link.LIST_NAME, link.STATE_NAME, link.RUNS_NAME} <= set(paths._PRIVATE_FILES)
    assert paths.TEST_MACHINES_DIR.name == "test-machines"


def test_clearing_takes_what_tests_left_and_never_leaves_our_own_folder(tmp_path, monkeypatch):
    """There the program deletes. A link is taken away itself and never followed,
    wherever it stands; what the tests need stays; nothing goes while a run is
    there; and with no folder that is surely ours nothing is touched at all."""
    from dark_army_daemon import machine_runner as runner
    from dark_army_daemon import machine_watch as watch
    monkeypatch.setenv("HOME", str(tmp_path))
    base, theirs = tmp_path / ".dark-army-tests.noindex", tmp_path / "theirs"
    for folder in ("photos", "swift", "runs"):
        (theirs / folder).mkdir(parents=True)
        (theirs / folder / "keep.txt").write_text("the person's")
    sizes = {"gb": 3.0, "free": 76}
    monkeypatch.setattr(watch, "size_gb", lambda _base: sizes["gb"])
    monkeypatch.setattr(watch, "disk_gb", lambda: sizes["free"])
    monkeypatch.setattr(watch, "said", lambda *_: "")  # no program is asked: `ps` is slow

    def whole() -> bool:
        return sorted(str(p.relative_to(theirs)) for p in theirs.rglob("*.txt")) == [
            "photos/keep.txt", "runs/keep.txt", "swift/keep.txt"]
    (tmp_path / ".dark-army-tests").symlink_to("theirs")
    assert watch.own_folder() is None and not watch.clear_up(True) and whole()
    (tmp_path / ".dark-army-tests").unlink()
    (tmp_path / ".dark-army-tests").symlink_to(base.name)
    over, going = "a" * 16, "b" * 16
    for folder in ("repo.git", "venvs/now", "venvs/old", "swift/tree", "swift/panel/Logs",
                   "swift/phone", "tmp/panel-tests-x", "tmp/dark-army-tests-swift", "probe",
                   "runs/%s/tree" % over, "runs/" + going):
        (base / folder).mkdir(parents=True)
        (base / folder / "out").symlink_to(theirs / "photos")
    (base / ".venv").symlink_to("venvs/now")
    (base / "runs" / over / "lock").touch()
    (base / "swift/panel/Logs/read-only").mkdir(mode=0o500)
    (base / "tmp/link").symlink_to(theirs / "swift")
    (base / "runs/link").symlink_to(theirs / "runs")
    old = time.time() - 8 * 86400
    os.utime(base / "swift/phone", (old, old))
    os.utime(base / "probe", (old, old))
    held = os.open(base / "runs" / going / "lock", os.O_RDWR | os.O_CREAT)
    fcntl.flock(held, fcntl.LOCK_EX)
    assert not watch.clear_up(True) and (base / "probe").exists()  # a run is there
    os.close(held)
    assert watch.clear_up(True) and whole()
    assert sorted(str(p.relative_to(base)) for p in base.glob("*/*") if p.name != "out") == [
        "swift/panel", "swift/tree", "venvs/now"]
    assert not (base / "probe").exists() and (base / "repo.git").exists()
    assert set(watch.notes(base)) == {"at", "freed_gb", "whole_at"}
    # The kept code, or the folder it is in, swapped for a link: the next run
    # makes a real one, and a read-only folder left in it goes too.
    new = tmp_path / "new"
    (new / "sub").mkdir(parents=True)
    (new / "sub/a.swift").write_text("a")
    for swapped, at in (("swift/tree", theirs / "photos"), ("swift", theirs)):
        watch.remove(base, *swapped.split("/"))
        (base / swapped).symlink_to(at)
        runner.mirror(new, base, "swift", "tree")
        assert whole() and runner.holds(new, base / "swift/tree")
        (base / "swift/tree/old/deep").mkdir(parents=True)
        (base / "swift/tree/old").chmod(0o500)
        runner.mirror(new, base, "swift", "tree")
        assert sorted(os.listdir(base / "swift/tree")) == ["sub"]
    (base / "swift/panel").mkdir()
    (base / "room.json.new").symlink_to(theirs / "photos/keep.txt")
    # The copy of the project is one only with no link anywhere in it, and what
    # git kept of ended runs goes without following one.
    repo = base / "repo.git"
    for part in ("objects", "refs/kept"):
        (repo / part).mkdir(parents=True)
    assert watch.plain_repo(base)
    for link_at in ("worktrees", "worktrees/x", "packed-refs", "refs/kept/1"):
        (repo / link_at).parent.mkdir(exist_ok=True)
        (repo / link_at).symlink_to(theirs / "photos")
        assert not watch.plain_repo(base)
        (base / "runs" / over).mkdir()
        (base / "runs" / over / "lock").touch()
        assert runner.sweep() == 0 and not os.path.lexists(repo / "worktrees") and whole()
        watch.remove(repo, *link_at.split("/"))
    assert watch.plain_repo(base)
    # Too big, or too little room on the disk: the build folders go, link or not.
    sizes["gb"] = 16.0
    (base / "swift/panel").rmdir()
    (base / "swift/panel").symlink_to(theirs / "swift")
    assert watch.clear_up(False) and whole() and list((base / "swift").iterdir()) == []
    (base / "swift").rmdir()
    (base / "swift").symlink_to(theirs)  # on the way, not at the end
    sizes.update(gb=3.0, free=19)
    watch.remove(base, "swift", "photos")
    assert watch.clear_up(False) and whole()
    with pytest.raises(ValueError):
        watch.remove(base, "..", "theirs")
