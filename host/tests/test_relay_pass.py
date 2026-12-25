# host/tests/test_relay_pass.py
"""The relay asks for a pass before it touches storage.

The pass is the relay's credential (`docs/transport-contract.md`, *The relay
asks for a pass before it touches storage*): derived from the push password,
presented as a per-request tag in `X-Dark-Army-Pass`, checked by
`relay/lib/pass.js` (mailbox) and `relay-ws/pass.js` (socket) before any
storage command or held line. The tests here are the shared vector through
Python, node and `swiftc`; the byte-equal pin on the two `pass.js` copies;
the Mac's connectors (no secret sends nothing; each refusal worded); the
home door delivering the pass to a phone paired before; and the pass never
appearing on a snapshot.
"""

from __future__ import annotations

import asyncio
import base64
import filecmp
import json
import logging
import shutil
import socket
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import pytest_asyncio

from dark_army_daemon import access_log, attachments, devices, lan_hosts, paths, relay
from dark_army_daemon import api_server as api_mod
from dark_army_daemon import relay_client, relay_ws
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import BobDaemon

from tests import relay_pass_fake, swift_build
from tests import test_relay_client as mailbox_tests
from tests.free_ports import free_ports
from tests.pake_pair import pair_typed
from tests.test_relay_client import _Mailbox, mailbox  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[2]
VECTOR = json.loads(
    (Path(__file__).parent / "fixtures" / "relay-pass" / "vector.json").read_text())
BOX_PASS = ROOT / "relay" / "lib" / "pass.js"
WS_PASS = ROOT / "relay-ws" / "pass.js"
RELAY_PASS_SWIFT = ROOT / "ios" / "BobPhone" / "RelayPass.swift"


@pytest.fixture(autouse=True)
def _no_fleet_snapshot(monkeypatch):
    monkeypatch.setattr(BobDaemon, "_schedule_agents_push", lambda self: None)


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "RELAY_PATH", tmp_path / "relay.json")
    monkeypatch.setattr(paths, "DEVICES_PATH", tmp_path / "devices.json")
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path / "state")
    relay.reset()
    devices.reset()
    relay_pass_fake.store_secret()
    yield tmp_path / "relay.json"
    relay.reset()
    devices.reset()


# --- the vector ---------------------------------------------------------------


def _cases():
    return VECTOR["cases"]


def test_the_vector_through_python():
    secret = VECTOR["secret"]
    data = relay.load()
    data["push_secret"] = secret
    assert relay.save(data)
    for row in _cases():
        pass_bytes = relay.pass_for_channel(row["ch"])
        assert pass_bytes.hex() == row["pass"]
        assert relay.pass_header(pass_bytes, row["lane"], row["verb"],
                                 row["ch"], row["target"],
                                 now=row["t"]) == row["header"]
        assert relay_pass_fake.verify(
            row["header"], row["lane"], row["verb"], row["ch"], row["target"],
            secret=secret, now=row["t"]) == "ok"


def test_a_header_made_for_one_request_verifies_for_no_other():
    row = _cases()[0]
    for other in (dict(lane="ws"), dict(verb="POST"), dict(target="to-phone"),
                  dict(ch="0" * 31 + "2")):
        args = dict(lane=row["lane"], verb=row["verb"], ch=row["ch"],
                    target=row["target"])
        args.update(other)
        assert relay_pass_fake.verify(
            row["header"], args["lane"], args["verb"], args["ch"],
            args["target"], secret=VECTOR["secret"], now=row["t"]) \
            == "unauthorized", other
    assert relay_pass_fake.verify(
        row["header"], row["lane"], row["verb"], row["ch"], row["target"],
        secret=VECTOR["secret"], now=row["t"] + 301) == "clock"
    assert relay_pass_fake.verify(
        row["header"], row["lane"], row["verb"], row["ch"], row["target"],
        secret=VECTOR["secret"], now=row["t"] - 301) == "clock"


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_vector_through_node():
    script = (
        "const pass = require(process.argv[1]);"
        "const v = JSON.parse(require('fs').readFileSync(process.argv[2], 'utf8'));"
        "let bad = [];"
        "for (const r of v.cases) {"
        "  const p = pass.passFor(v.secret, r.ch).toString('hex');"
        "  const [t, tag] = r.header.split('.');"
        "  const mine = pass.tagFor(Buffer.from(p, 'hex'), r.lane, r.verb, r.ch, r.target, t).toString('hex');"
        "  const verdict = pass.verify(v.secret, r.header, r.lane, r.verb, r.ch, r.target, r.t);"
        "  if (p !== r.pass || mine !== tag || verdict !== 'ok') bad.push(r.header);"
        "}"
        "process.stdout.write(JSON.stringify(bad));"
    )
    for js in (BOX_PASS, WS_PASS):
        ran = subprocess.run(
            ["node", "-e", script, str(js),
             str(Path(__file__).parent / "fixtures" / "relay-pass" / "vector.json")],
            capture_output=True, text=True, timeout=30)
        assert ran.returncode == 0, ran.stderr
        assert json.loads(ran.stdout) == []


_SWIFT_HARNESS = r'''
import Foundation
struct Row: Decodable { let ch: String; let lane: String; let verb: String
    let target: String; let t: Int; let pass: String }
struct Vector: Decodable { let cases: [Row] }
let v = try! JSONDecoder().decode(Vector.self, from: FileHandle.standardInput.readDataToEndOfFile())
var out: [String] = []
for r in v.cases {
    let bytes = RelayPass.bytes(fromHex: r.pass)
    out.append(RelayPass.header(pass: bytes, lane: r.lane, verb: r.verb,
                                channel: r.ch, target: r.target,
                                now: Date(timeIntervalSince1970: TimeInterval(r.t))))
}
FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: out))
'''


@pytest.fixture(scope="module")
def swift_pass(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("relay-pass-probe")
    return swift_build.build([RELAY_PASS_SWIFT], name="RelayPassProbe",
                             harness=_SWIFT_HARNESS, flags=("-O",), timeout=280,
                             missing="skip", into=tmp)


def test_the_vector_through_swift(swift_pass):
    ran = subprocess.run(
        [str(swift_pass)], capture_output=True, text=True, timeout=60,
        input=json.dumps(VECTOR))
    assert ran.returncode == 0, ran.stderr
    assert json.loads(ran.stdout) == [row["header"] for row in _cases()]


def test_the_two_pass_files_are_byte_equal():
    assert filecmp.cmp(BOX_PASS, WS_PASS, shallow=False)
    assert "dark_army" not in BOX_PASS.read_text()
    assert BOX_PASS.read_text().count("require(") == 1  # node:crypto only


def test_the_swift_file_is_foundation_and_cryptokit_only_and_registered():
    text = RELAY_PASS_SWIFT.read_text()
    assert sorted(l for l in text.splitlines() if l.startswith("import ")) == [
        "import CryptoKit", "import Foundation"]
    pbx = (ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()
    assert sum("RelayPass.swift" in line for line in pbx.splitlines()) == 4
    assert sum("RelayPassTests.swift" in line for line in pbx.splitlines()) == 4


def test_the_fence_refuses_the_pass_key():
    assert "relay_pass" in access_log.FORBIDDEN_KEYS


# --- the Mac's pass ----------------------------------------------------------


def test_pass_for_device_is_empty_without_a_secret_or_a_channel():
    assert relay.pass_for_device("nobody") == ""
    assert relay.create_channel("dev-1")
    got = relay.pass_for_device("dev-1")
    assert len(got) == 64 and int(got, 16) >= 0
    chan = relay.channel_id(relay.channel_key("dev-1"))
    assert got == relay.pass_for_channel(chan).hex()
    data = relay.load()
    data["push_secret"] = ""
    assert relay.save(data)
    assert relay.pass_for_device("dev-1") == ""
    assert relay.pass_for_channel(chan) is None


def test_a_rotated_push_password_changes_every_pass():
    assert relay.create_channel("dev-1")
    first = relay.pass_for_device("dev-1")
    relay_pass_fake.store_secret(secret="another password")
    assert relay.pass_for_device("dev-1") != first


# --- the mailbox connector ----------------------------------------------------


async def _eventually(predicate, timeout: float = 30.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition never held")


@pytest.mark.asyncio
async def test_no_stored_push_password_sends_no_request_and_says_so_once(
        mailbox, monkeypatch, caplog):
    monkeypatch.setattr(relay_client, "RETRY_SECONDS", 0.02)
    conn, _srv, _daemon, _key = mailbox_tests._build_connector(mailbox)
    data = relay.load()
    data["push_secret"] = ""
    assert relay.save(data)
    relay.invalidate()
    with caplog.at_level(logging.WARNING):
        conn.start()
        try:
            await _eventually(lambda: conn.health_snapshot().get("state")
                              == relay_client.HEALTH_NO_PASS)
            await asyncio.sleep(0.2)  # several retries
        finally:
            await conn.stop()
    assert _Mailbox.passes == [] and _Mailbox.gets == []
    said = [r for r in caplog.records if "no push password" in r.getMessage()]
    assert len(said) == 1, [r.getMessage() for r in caplog.records]
    assert said[0].levelname == "WARNING"


@pytest.mark.asyncio
async def test_a_relay_with_no_push_secret_is_a_standing_not_a_failure(
        mailbox, monkeypatch, caplog):
    monkeypatch.setattr(relay_client, "RETRY_SECONDS", 0.02)
    _Mailbox.unconfigured = True
    conn, _srv, _daemon, _key = mailbox_tests._build_connector(mailbox)
    with caplog.at_level(logging.WARNING):
        conn.start()
        try:
            await _eventually(lambda: conn.health_snapshot().get("state")
                              == relay_client.HEALTH_UNCONFIGURED)
            snap = conn.health_snapshot()
            assert snap["status"] == 0 and snap["failures"] == 0
            await asyncio.sleep(0.15)
        finally:
            await conn.stop()
    said = [r for r in caplog.records if "no PUSH_SECRET set" in r.getMessage()]
    assert len(said) == 1


@pytest.mark.asyncio
async def test_a_refused_pass_is_failing_401_with_the_mismatch_line(
        mailbox, monkeypatch, caplog):
    monkeypatch.setattr(relay_client, "RETRY_SECONDS", 0.02)
    # The relay holds a different PUSH_SECRET than this Mac stored.
    monkeypatch.setattr(relay_pass_fake, "TEST_PUSH_SECRET", "the relay's own")
    conn, _srv, _daemon, _key = mailbox_tests._build_connector(mailbox)
    with caplog.at_level(logging.WARNING):
        conn.start()
        try:
            await _eventually(lambda: conn.health_snapshot().get("state")
                              == "failing")
            snap = conn.health_snapshot()
            assert snap["status"] == 401
        finally:
            await conn.stop()
    lines = [r.getMessage() for r in caplog.records
             if "does not match the relay's PUSH_SECRET" in r.getMessage()]
    assert len(lines) == 1


@pytest.mark.asyncio
async def test_a_clock_refusal_is_worded_as_the_clock(mailbox, monkeypatch, caplog):
    monkeypatch.setattr(relay_client, "RETRY_SECONDS", 0.02)
    monkeypatch.setattr(relay_pass_fake, "verify", lambda *a, **k: "clock")
    conn, _srv, _daemon, _key = mailbox_tests._build_connector(mailbox)
    with caplog.at_level(logging.WARNING):
        conn.start()
        try:
            await _eventually(lambda: conn.health_snapshot().get("state")
                              == "failing")
        finally:
            await conn.stop()
    assert any("more than five minutes off" in r.getMessage()
               for r in caplog.records)


@pytest.mark.asyncio
async def test_the_headers_the_connector_sends_verify_under_the_rule(mailbox):
    conn, _srv, _daemon, key = mailbox_tests._build_connector(mailbox)
    conn.start()
    try:
        await mailbox_tests._phone_send(key, mailbox, 1, "state", {})
        frame = await mailbox_tests._phone_receive(key, mailbox, 0)
        assert frame is not None and frame["kind"] == "reply"
    finally:
        await conn.stop()
    chan = relay.channel_id(key)
    seen = {(verb, direction) for verb, direction, header in _Mailbox.passes
            if relay_pass_fake.verify(header, "box", verb, chan, direction) == "ok"}
    assert ("GET", "to-mac") in seen and ("POST", "to-phone") in seen
    # Nothing the Mac sent was unsigned.
    assert all(header for _v, _d, header in _Mailbox.passes)


# --- the socket connector -------------------------------------------------------


@pytest.mark.asyncio
async def test_the_socket_connector_with_no_password_dials_nothing(monkeypatch, caplog):
    from tests import test_relay_ws as ws_tests
    monkeypatch.setattr(relay_ws, "WS_URL_RETRY_SECONDS", 0.02)
    fake = ws_tests._FakeRelay()
    import websockets
    server = await websockets.serve(fake.handler, "127.0.0.1", 0,
                                    process_request=fake.process_request)
    try:
        fake.url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        conn, _srv, _daemon, _key = ws_tests._build_connector(fake.url)
        data = relay.load()
        data["push_secret"] = ""
        assert relay.save(data)
        relay.invalidate()
        with caplog.at_level(logging.WARNING):
            conn.start()
            try:
                await _eventually(lambda: conn.health_snapshot().get("state")
                                  == relay_ws.HEALTH_NO_PASS)
                await asyncio.sleep(0.15)
            finally:
                await conn.stop()
        assert fake.upgrade_headers == [] and fake.attaches == []
        said = [r for r in caplog.records if "no push password" in r.getMessage()]
        assert len(said) == 1
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_the_socket_upgrade_header_verifies(monkeypatch):
    from tests import test_relay_ws as ws_tests
    import websockets
    fake = ws_tests._FakeRelay()
    server = await websockets.serve(fake.handler, "127.0.0.1", 0,
                                    process_request=fake.process_request)
    try:
        fake.url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        conn, _srv, _daemon, key = ws_tests._build_connector(fake.url)
        conn.start()
        try:
            await _eventually(lambda: "mac" in fake.attaches)
        finally:
            await conn.stop()
        chan = relay.channel_id(key)
        assert fake.upgrade_headers
        assert relay_pass_fake.verify(
            fake.upgrade_headers[0], "ws", "GET", chan, "mac") == "ok"
    finally:
        server.close()
        await server.wait_closed()


# --- the home door delivers the pass, the relay door never does ------------------


def _blocking_fetch(path, *, port, data=None, headers=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, headers=headers or {},
        method="POST" if data is not None else "GET")
    try:
        resp = urllib.request.urlopen(req, timeout=30)
        return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


async def fetch(*args, **kwargs):
    return await asyncio.to_thread(_blocking_fetch, *args, **kwargs)


@pytest.fixture(autouse=True)
def _machine(monkeypatch, tmp_path):
    monkeypatch.setattr(lan_hosts, "live_addrs", lambda: {"en0": ["192.168.1.5"]})
    monkeypatch.setattr(lan_hosts, "default_route_addr", lambda: "192.168.1.5")
    monkeypatch.setattr(socket, "gethostname", lambda: "test-mac")
    root = tmp_path / "attachments"
    root.mkdir()
    monkeypatch.setattr(attachments, "ATTACHMENTS_DIR", root)


@pytest_asyncio.fixture
async def server(tmp_path, monkeypatch):
    loop_port, lan_port = free_ports(2)
    monkeypatch.setattr(api_mod, "API_TOKEN_PATH", tmp_path / "api-token")
    monkeypatch.setattr(api_mod, "ensure_state_dir", lambda: tmp_path)
    monkeypatch.setattr(api_mod, "LAN_API_PORT", lan_port)
    daemon = BobDaemon()
    srv = ApiServer(daemon, port=loop_port)
    daemon._api = srv
    daemon.lan_access_enabled = True
    daemon.remote_access_enabled = True
    await srv.start()
    await srv.start_lan()
    try:
        yield srv, daemon, lan_port
    finally:
        await srv.stop()


async def _home(lan_port, key, kind, body, ctr):
    wire = relay.seal_frame(key, relay.DIR_PHONE_TO_MAC, ctr, kind, body,
                            ns=relay.HOME)
    status, out = await fetch(
        "/api/home", port=lan_port, data=wire.encode(),
        headers={"X-Bob-Channel": relay.channel_id(key, ns=relay.HOME),
                 "Content-Type": "text/plain"})
    assert status == 200, out
    frame, err = relay.open_frame(key, relay.DIR_MAC_TO_PHONE, out.decode(), 0,
                                  ns=relay.HOME)
    assert err == "", err
    return frame["body"]


@pytest.mark.asyncio
async def test_home_state_delivers_the_pass_an_already_paired_phone_verifies(server):
    """The success criterion: a device paired before the relay asked for a
    pass collects it on a home `state` reply, with no re-pair, and the tag it
    makes from it is one the relay's rule accepts."""
    _srv, _daemon, lan_port = server
    paired = await pair_typed(fetch, lan_port)
    device_id = paired["device_id"]
    key = paired["key"]
    # The paired-before phone: it never saw a pass.
    envelope = await _home(lan_port, key, "state", {}, 5)
    assert envelope["relay_pass"] == relay.pass_for_device(device_id)
    # The state body and the digest never carry it.
    assert "relay_pass" not in envelope["body"]
    assert envelope["relay_pass"] not in envelope["body"]
    # What the phone does with it: a tag the relay accepts.
    chan = relay.channel_id(base64.b64decode(paired["relay_key"]))
    phone_pass = bytes.fromhex(envelope["relay_pass"])
    header = relay.pass_header(phone_pass, "box", "POST", chan, "to-mac")
    assert relay_pass_fake.verify(header, "box", "POST", chan, "to-mac") == "ok"
    # Other kinds do not carry it.
    usage = await _home(lan_port, key, "usage", {}, 6)
    assert "relay_pass" not in usage


@pytest.mark.asyncio
async def test_home_state_carries_no_pass_when_none_is_stored(server):
    _srv, _daemon, lan_port = server
    paired = await pair_typed(fetch, lan_port)
    data = relay.load()
    data["push_secret"] = ""
    assert relay.save(data)
    relay.invalidate()
    envelope = await _home(lan_port, paired["key"], "state", {}, 5)
    assert "relay_pass" not in envelope


@pytest.mark.asyncio
async def test_the_pair_replies_carry_the_pass(server):
    srv, _daemon, lan_port = server
    paired = await pair_typed(fetch, lan_port)
    assert paired["relay_pass"] == relay.pass_for_device(paired["device_id"])
    assert len(paired["relay_pass"]) == 64
    # The sealed (QR) pair route.
    code = devices.begin(allow_plain=True)
    key = devices.pairing_home_key()
    wire = relay.seal_frame(key, relay.DIR_PHONE_TO_MAC, 3, "pair",
                            {"code": code, "name": "scanned"}, ns=relay.HOME)
    status, out = await fetch(
        "/api/pair", port=lan_port, data=wire.encode(),
        headers={"X-Bob-Channel": relay.channel_id(key, ns=relay.HOME),
                 "Content-Type": "text/plain"})
    assert status == 200, out
    frame, err = relay.open_frame(key, relay.DIR_MAC_TO_PHONE, out.decode(), 0,
                                  ns=relay.HOME)
    assert err == ""
    answer = json.loads(frame["body"]["body"])
    assert answer["relay_pass"] == relay.pass_for_device(answer["device_id"])
    assert "relay_pass" not in frame["body"]  # in the reply body, not beside it


@pytest.mark.asyncio
async def test_no_snapshot_carries_the_pass_and_the_devices_one_says_a_secret_is_set(server):
    srv, daemon, lan_port = server
    paired = await pair_typed(fetch, lan_port)
    pass_hex = relay.pass_for_device(paired["device_id"])
    for blob in (json.dumps(srv.state()), json.dumps(daemon.devices_snapshot())):
        assert "relay_pass" not in blob
        assert pass_hex not in blob
        assert relay_pass_fake.TEST_PUSH_SECRET not in blob
    assert daemon.devices_snapshot()["push_secret_set"] is True
    data = relay.load()
    data["push_secret"] = ""
    assert relay.save(data)
    relay.invalidate()
    assert daemon.devices_snapshot()["push_secret_set"] is False


# -- the socket relay's address, collected at home -------------------------

WS = "wss://sock.example"


def _set_socket(daemon, *, remote=True, ws=True, url=WS):
    daemon.remote_access_enabled = remote
    daemon.relay_ws_enabled = ws
    data = relay.load()
    data["ws_url"] = url
    assert relay.save(data)
    relay.invalidate()


@pytest.mark.asyncio
async def test_home_state_delivers_the_socket_address_to_a_phone_paired_before(server):
    """Success criterion: a phone paired while Socket link was off collects
    the live line's address on its next home check-in, with no re-pair."""
    _srv, daemon, lan_port = server
    _set_socket(daemon, ws=False)
    paired = await pair_typed(fetch, lan_port)
    key = paired["key"]
    before = await _home(lan_port, key, "state", {}, 5)
    assert "relay_ws_url" not in before
    _set_socket(daemon)
    envelope = await _home(lan_port, key, "state", {}, 6)
    assert envelope["relay_ws_url"] == WS
    # On the envelope, never added to the state body (whose `devices`
    # section publishes the address to the Mac's own sheet already).
    body = json.loads(envelope["body"])
    assert "relay_ws_url" not in body


@pytest.mark.asyncio
@pytest.mark.parametrize("remote,ws", [(False, True), (True, False)])
async def test_socket_address_needs_both_switches(server, remote, ws):
    _srv, daemon, lan_port = server
    _set_socket(daemon)
    paired = await pair_typed(fetch, lan_port)
    _set_socket(daemon, remote=remote, ws=ws)
    envelope = await _home(lan_port, paired["key"], "state", {}, 5)
    assert "relay_ws_url" not in envelope


@pytest.mark.asyncio
async def test_socket_address_is_not_handed_to_a_phone_with_no_relay_channel(server):
    _srv, daemon, lan_port = server
    _set_socket(daemon, remote=False)
    paired = await pair_typed(fetch, lan_port)
    assert relay.channel_key(paired["device_id"]) is None
    _set_socket(daemon)
    envelope = await _home(lan_port, paired["key"], "state", {}, 5)
    assert "relay_ws_url" not in envelope


@pytest.mark.asyncio
async def test_socket_address_rides_no_other_kind_and_never_a_bad_url(
        server, monkeypatch):
    _srv, daemon, lan_port = server
    _set_socket(daemon)
    paired = await pair_typed(fetch, lan_port)
    usage = await _home(lan_port, paired["key"], "usage", {}, 5)
    assert "relay_ws_url" not in usage
    monkeypatch.setattr(relay, "get_ws_url", lambda: "ws://plain.example")
    envelope = await _home(lan_port, paired["key"], "state", {}, 6)
    assert "relay_ws_url" not in envelope


def test_socket_address_is_refused_by_the_access_log_fence():
    assert "relay_ws_url" in access_log.FORBIDDEN_KEYS


def test_socket_address_is_in_neither_relay_door():
    daemon = Path(__file__).resolve().parents[1] / "dark_army_daemon"
    for name in ("relay_client.py", "relay_ws.py"):
        assert "relay_ws_url" not in (daemon / name).read_text()


@pytest.mark.asyncio
async def test_socket_address_is_never_handed_to_the_bot(server, monkeypatch):
    _srv, daemon, lan_port = server
    _set_socket(daemon)
    paired = await pair_typed(fetch, lan_port)
    monkeypatch.setattr(devices, "is_bot", lambda _device: True)
    envelope = await _home(lan_port, paired["key"], "state", {}, 5)
    assert "relay_ws_url" not in envelope
