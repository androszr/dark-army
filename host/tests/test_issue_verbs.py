"""Agent bug reports: the handler, the store and `open_issue`
(`docs/agent-issues.md`). `_run_gh` is a scripted fake; the board is a real
`BoardStore` on a temp `board.db`; nothing here reaches GitHub."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import sqlite3
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from dark_army_daemon import channel_server as cs
from dark_army_daemon import daemon_issues
from dark_army_daemon import devices
from dark_army_daemon import enrollment
from dark_army_daemon import issue_report as ir
from dark_army_daemon import paths
from dark_army_daemon import relay
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

GH = "/opt/homebrew/bin/gh"
SECRET = "channel-secret-0123456789"
PORT = 51000


class FakeGh:
    """Answers each `gh` argv with canned bytes, and records what it was asked."""

    def __init__(self, repo_url="https://github.com/a/b", visibility="PRIVATE",
                 issues=True, auth=0, existing=(), created=None, create_rc=0):
        self.calls = []
        self.repo = {"nameWithOwner": "a/b", "visibility": visibility,
                     "hasIssuesEnabled": issues, "url": repo_url}
        self.auth, self.existing, self.create_rc = auth, list(existing), create_rc
        self.created = created or (repo_url + "/issues/7")
        self.labels = []
        self.body_seen = ""
        self.body_existed = False
        self.repo_rc = 0

    async def __call__(self, argv, cwd):
        self.calls.append(list(argv))
        words = argv[1:3]
        if words == ["auth", "status"]:
            return self.auth, b"", b"You are not logged in" if self.auth else b""
        if words == ["repo", "view"]:
            return self.repo_rc, json.dumps(self.repo).encode(), b""
        if words == ["issue", "list"]:
            return 0, json.dumps(self.existing).encode(), b""
        if words == ["label", "list"]:
            return 0, json.dumps([{"name": n} for n in self.labels]).encode(), b""
        if words == ["label", "create"]:
            return 0, b"", b""
        if words == ["issue", "create"]:
            path = argv[argv.index("--body-file") + 1]
            self.body_existed = os.path.exists(path)
            self.body_seen = open(path, encoding="utf-8").read()
            self.body_path = path
            if self.create_rc:
                return self.create_rc, b"", b"HTTP 403: nope\nsecond line"
            return 0, (self.created + "\n").encode(), b""
        raise AssertionError("unexpected gh call %r" % argv)

    def verbs(self):
        return [tuple(c[1:3]) for c in self.calls]


@pytest.fixture
def world(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    root = tmp_path / "proj"
    root.mkdir()
    real = os.path.realpath(str(root))
    drafts = tmp_path / "drafts"
    monkeypatch.setattr(ir, "ISSUE_DRAFTS_DIR", drafts)
    monkeypatch.setattr(daemon_issues, "ISSUE_DRAFTS_DIR", drafts)
    d._handle_channel_message({
        "type": "channel_attach", "port": PORT, "pid": 4242, "cwd": str(root),
        "session_id": "s1", "is_channel": True, "secret": SECRET,
        "host": cs.HOST_CLAUDE})
    d._session_states["s1"] = {"pid": 4242, "last_event": 0, "project": "proj"}
    d._agents_snapshot_cache = {"running": [
        {"session_id": "s1", "cwd": str(root), "project": "proj"}]}
    monkeypatch.setattr(d, "_known_project_roots", lambda: {real})
    monkeypatch.setattr(d, "_board_projects",
                        lambda: [{"name": "proj", "root": real}])
    monkeypatch.setattr(enrollment, "root_enrolled",
                        lambda cwd: real if cwd else "")
    published = []

    async def publish():
        published.append(1)
    monkeypatch.setattr(d, "_publish_board", publish)
    monkeypatch.setattr(d, "_gh_binary", lambda: GH)
    # `git rev-parse` is the one subprocess this path owns outside `gh`.
    monkeypatch.setattr(d, "_short_commit", lambda folder: "abc1234")
    gh = FakeGh()
    monkeypatch.setattr(d, "_run_gh", gh)
    try:
        yield d, store, real, gh
    finally:
        store.close()


def _args(**over):
    base = {"type": "board_issue_request", "port": PORT, "secret": SECRET,
            "pid": 4242, "title": "Save button does nothing",
            "what_happened": "Pressing Save shows no toast. It stays blank.",
            "what_you_wanted": "A toast saying Saved.",
            "how_to_reproduce": "1. Open a card\n2. Press Save",
            "evidence": "tests/test_x.py::test_save FAILED",
            "cost": "ten minutes", "severity": "P2",
            "found_by": "bc-verifier", "reproducible": True}
    base.update(over)
    return base


async def _drain(d):
    while d.__dict__.get("_issue_tasks"):
        await asyncio.gather(*list(d._issue_tasks))
        await asyncio.sleep(0)


async def _file(d, **over):
    return await d._handle_board_issue_request(_args(**over))


def _bug_cards(store):
    return [c for c in store.cards() if c["title"].startswith("Bug: ")]


def _plant_keys(monkeypatch, d, root) -> dict:
    """Keys on disk as an agent could paste them: two folders of one project,
    a second project, the relay store, the device store and the analytics
    file, and the session token and another session's channel secret in memory,
    each 32-byte one in every usual spelling. Fake values."""
    second = Path(root).parent / "second"
    planted = {"new": "fake-enrolment-key-new-0001",
               "old": "fake-enrolment-key-old-0002",
               "password": "fake-relay-push-password-04",
               "push": "fake-apns-push-token-000005",
               "activity": "fake-apns-activity-token-06",
               # No `phx_` prefix: only the known-secret list can take it out.
               "analytics": "fake-analytics-personal-key-07"}
    raw = {name: bytes((i * step + 251) % 256 for i in range(32))
           for name, step in (("channel", 39), ("home", 57),
                              ("other", 93), ("session", 101),
                              ("inbox", 107))}
    b64 = {k: base64.b64encode(v).decode() for k, v in raw.items()}
    assert all("+" in v and "/" in v for v in b64.values())
    for name, value in raw.items():
        bare = b64[name].rstrip("=")
        planted[name + "_padded"] = b64[name]
        planted[name + "_bare"] = bare
        planted[name + "_urlsafe"] = bare.replace("+", "-").replace("/", "_")
        planted[name + "_escaped"] = bare.replace("/", "\\/")
        planted[name + "_hex"] = value.hex()
        planted[name + "_HEX"] = value.hex().upper()
    # The second project's key and the session token are stored URL-safe.
    planted["other"] = planted["other_urlsafe"]
    monkeypatch.setattr(d, "_api", SimpleNamespace(
        token="fake-desk-token-not-32-bytes-08",
        session_token=planted["session_urlsafe"]), raising=False)
    d._channels[PORT + 1] = {"session_id": "s2",
                             "secret": planted["inbox_urlsafe"]}
    for folder, rel, name in ((root, enrollment.KEY_RELATIVE, "new"),
                              (root, enrollment.LEGACY_KEY_RELATIVE, "old"),
                              (second, enrollment.KEY_RELATIVE, "other")):
        path = Path(folder) / rel
        path.parent.mkdir(parents=True)
        path.write_text(planted[name] + "\n")
    monkeypatch.setattr(enrollment, "enrolled_roots",
                        lambda: {str(root), str(second)})
    paths.RELAY_PATH.write_text(json.dumps({
        "version": 1, "push_secret": planted["password"],
        "channels": {"phone-1": {"key_b64": b64["channel"],
                                 "push_token": planted["push"],
                                 "activity_token": planted["activity"]}}}))
    paths.DEVICES_PATH.write_text(json.dumps({"version": 1, "devices": [
        {"id": "phone-1", "home_key_b64": b64["home"]}]}))
    relay.invalidate()
    devices.invalidate()
    monkeypatch.setattr(paths, "ANALYTICS_PATH",
                        Path(root).parent / "analytics.json")
    paths.ANALYTICS_PATH.write_text(json.dumps(
        {"personal_api_key": planted["analytics"]}))
    planted["pass"] = relay.pass_for_device("phone-1")
    assert len(planted["pass"]) == 64
    planted["pass_HEX"] = planted["pass"].upper()
    return planted


def _quoted(planted) -> str:
    return "\n".join("saw %s once" % v for v in planted.values())


# --- the handler ---------------------------------------------------------------

@pytest.mark.asyncio
async def test_files_a_bug_card_in_prep_with_the_six_headings(world):
    d, store, _root, _gh = world
    reply = await _file(d)
    assert reply["ok"] is True, reply
    cards = _bug_cards(store)
    assert len(cards) == 1
    card = cards[0]
    assert card["title"] == "Bug: Save button does nothing"
    assert card["column_name"] == "prep"
    spots = [card["prompt"].index(h) for h in ir.HEADINGS]
    assert spots == sorted(spots)
    found = card["prompt"].split("## Found by")[1]
    assert "Found by: bc-verifier" in found and "Project: proj" in found
    assert "Commit: abc1234" in found
    row = store.issue_row(card["id"])
    assert row["state"] == "held" and "P2: soon" in row["labels"]
    assert "agent-ready" in row["labels"]
    notes = [m["text"] for m in store.messages(card["id"])]
    assert any(n.startswith("Bug report filed by bc-verifier") for n in notes)
    assert "waits on the board" in reply["detail"]


@pytest.mark.asyncio
async def test_an_unattributed_request_is_refused_and_writes_nothing(world):
    d, store, _root, _gh = world
    reply = await d._handle_board_issue_request(_args(port=0))
    assert reply["ok"] is False and "which session" in reply["detail"]
    assert store.cards() == []


@pytest.mark.asyncio
async def test_a_missing_field_is_refused_in_words(world):
    d, store, _root, _gh = world
    reply = await _file(d, how_to_reproduce="")
    assert reply["ok"] is False and "how to reproduce" in reply["detail"]
    assert store.cards() == []


@pytest.mark.asyncio
async def test_the_third_report_from_one_run_is_refused(world):
    d, store, _root, _gh = world
    assert (await _file(d, title="Alpha widget exploded"))["ok"]
    assert (await _file(d, title="Gamma gizmo crashed hard"))["ok"]
    third = await _file(d, title="Omega thing leaks memory")
    assert third["ok"] is False
    assert third["detail"] == ir.ISSUE_CAP_REFUSAL
    assert len(_bug_cards(store)) == 2


@pytest.mark.asyncio
async def test_a_new_dispatch_of_the_same_card_is_a_new_run(world):
    d, store, root, _gh = world
    card, _ = store.create({"title": "Build thing", "project": "proj",
                            "root": root, "prompt": "p", "tool": "claude"})
    store.update(card["id"], {"column_name": "in_progress",
                              "session_id": "s1", "dispatched_at": 1000.0})
    assert (await _file(d, title="Alpha widget exploded"))["ok"]
    assert (await _file(d, title="Gamma gizmo crashed hard"))["ok"]
    assert (await _file(d, title="Omega thing leaks memory"))["ok"] is False
    store.update(card["id"], {"dispatched_at": 2000.0})
    again = await _file(d, title="Omega thing leaks memory")
    assert again["ok"] is True, again
    row = store.issue_row(_bug_cards(store)[0]["id"])
    assert row["from_card"] == card["id"]


@pytest.mark.asyncio
async def test_a_near_duplicate_adds_one_seen_again_note_and_no_card(world):
    d, store, _root, _gh = world
    assert (await _file(d, title="Save button does nothing"))["ok"]
    dup = await _file(d, title="The save button does nothing at all")
    assert dup["ok"] is True and "already on the board" in dup["detail"]
    cards = _bug_cards(store)
    assert len(cards) == 1
    seen = [m["text"] for m in store.messages(cards[0]["id"])
            if m["text"].startswith("Seen again")]
    assert len(seen) == 1
    # A duplicate spends none of the run's two.
    assert (await _file(d, title="Alpha widget exploded"))["ok"]


@pytest.mark.asyncio
async def test_a_planted_secret_never_reaches_the_card(world, monkeypatch):
    d, store, root, _gh = world
    token = "ghp_" + "Z" * 36
    planted = _plant_keys(monkeypatch, d, root)
    read_on = []
    real_read = daemon_issues._stored_secrets

    def read():
        read_on.append(threading.current_thread())
        return real_read()
    monkeypatch.setattr(daemon_issues, "_stored_secrets", read)
    # Spread over three fields, so no length limit can cut a value off.
    parts = [_quoted(dict(list(planted.items())[i::3])) for i in range(3)]
    reply = await _file(
        d, what_happened=parts[0], how_to_reproduce=parts[1],
        evidence="log\nexport API_KEY=abc\nused %s and %s\nat /Users/x/y\n%s" % (
            token, SECRET, parts[2]))
    assert reply["ok"]
    prompt = _bug_cards(store)[0]["prompt"]
    assert prompt.count("saw ") == len(planted)
    assert [v for v in planted.values() if v in prompt] == []
    assert read_on and threading.current_thread() not in read_on
    # A key the field's length limit cuts through leaves none of its start.
    room = ir.FIELD_LIMITS["evidence"] - 20
    await _file(d, title="Another fault entirely", evidence="x" * (room - 1)
                + " " + planted["new"])
    assert len(_bug_cards(store)) == 2
    assert not [c for c in _bug_cards(store)
                if planted["new"][:8] in c["prompt"]]
    assert token not in prompt and SECRET not in prompt
    assert "API_KEY" not in prompt and "/Users/x" not in prompt
    assert "things were removed before filing" in prompt


@pytest.mark.asyncio
async def test_the_switch_off_schedules_no_task(world):
    d, store, _root, gh = world
    reply = await _file(d)
    assert reply["ok"] and "waits on the board" in reply["detail"]
    assert not d.__dict__.get("_issue_tasks") and gh.calls == []


@pytest.mark.asyncio
async def test_the_switch_on_without_the_secret_schedules_no_task(world):
    d, store, root, gh = world
    d.set_agent_issue_roots({root: True})
    reply = await _file(d, secret="not-the-secret")
    assert reply["ok"] and "waits on the board" in reply["detail"]
    assert not d.__dict__.get("_issue_tasks") and gh.calls == []


@pytest.mark.asyncio
async def test_the_switch_on_with_the_secret_opens_a_private_repo_issue(world):
    d, store, root, gh = world
    d.set_agent_issue_roots({root: True})
    reply = await _file(d)
    assert "Dark Army will try to open it on GitHub" in reply["detail"]
    await _drain(d)
    card = _bug_cards(store)[0]
    assert store.issue_row(card["id"])["state"] == "opened"


@pytest.mark.asyncio
async def test_the_switch_on_but_a_public_repo_waits_for_the_person(world):
    d, store, root, gh = world
    gh.repo["visibility"] = "PUBLIC"
    d.set_agent_issue_roots({root: True})
    await _file(d)
    await _drain(d)
    row = store.issue_row(_bug_cards(store)[0]["id"])
    assert row["state"] == "held" and "public repository" in row["note"]
    assert ("issue", "create") not in gh.verbs()


# --- opening on GitHub -----------------------------------------------------------

async def _filed(d, store):
    assert (await _file(d))["ok"]
    return _bug_cards(store)[0]


@pytest.mark.asyncio
async def test_opened_link_on_snapshot(world):
    d, store, _root, gh = world
    card = await _filed(d, store)
    ok, detail = await d.open_issue(card["id"], by="person")
    assert (ok, detail) == (True, "opening")
    await _drain(d)
    heads = store.issue_heads()
    decorated = d._decorate_card_for_snapshot(
        store.get(card["id"]), {}, issue_heads=heads)
    assert decorated["issue"]["state"] == "opened"
    assert decorated["issue"]["url"] == "https://github.com/a/b/issues/7"
    assert decorated["issue"]["number"] == 7
    assert "#7" in decorated["issue"]["line"]
    assert decorated["issue"]["from_card"] == ""
    notes = [m["text"] for m in store.messages(card["id"])]
    assert "Opened as GitHub issue #7" in notes


@pytest.mark.asyncio
async def test_the_decoration_is_absent_where_there_is_no_row(world):
    d, store, root, _gh = world
    card, _ = store.create({"title": "Plain", "project": "proj", "root": root,
                            "prompt": "p", "tool": "claude"})
    assert "issue" not in d._decorate_card_for_snapshot(
        store.get(card["id"]), {}, issue_heads=store.issue_heads())


@pytest.mark.asyncio
async def test_the_happy_path_runs_the_expected_argv_in_order(world):
    d, store, _root, gh = world
    gh.labels = ["agent-found"]
    card = await _filed(d, store)
    await d.open_issue(card["id"])
    await _drain(d)
    assert gh.verbs() == [("auth", "status"), ("repo", "view"), ("issue", "list"),
                          ("label", "list"), ("label", "create"),
                          ("label", "create"), ("issue", "create")]
    created = [c for c in gh.calls if c[1:3] == ["label", "create"]]
    assert {c[3] for c in created} == {"P2: soon", "agent-ready"}
    create = gh.calls[-1]
    assert create[create.index("--title") + 1] == "Bug: Save button does nothing"
    labels = [create[i + 1] for i, w in enumerate(create) if w == "--label"]
    assert set(labels) <= {n for n, _c, _d in ir.LABELS}
    assert gh.body_path.startswith(str(daemon_issues.ISSUE_DRAFTS_DIR))
    assert gh.body_existed and not os.path.exists(gh.body_path)
    flat = " ".join(w for c in gh.calls for w in c)
    assert "--repo" not in flat and "--hostname" not in flat


@pytest.mark.asyncio
async def test_each_failure_is_said_in_words_and_publishes_nothing(world, monkeypatch):
    d, store, _root, gh = world
    card = await _filed(d, store)

    async def press():
        ok, _ = await d.open_issue(card["id"])
        assert ok
        await _drain(d)
        return store.issue_row(card["id"])

    monkeypatch.setattr(d, "_gh_binary", lambda: "")
    row = await press()
    assert row["state"] == "failed" and "not installed" in row["note"]
    monkeypatch.setattr(d, "_gh_binary", lambda: GH)
    gh.auth = 1
    row = await press()
    assert "not signed in" in row["note"]
    gh.auth = 0
    gh.repo_rc = 1
    row = await press()
    assert "no GitHub repository" in row["note"]
    gh.repo_rc = 0
    gh.repo["hasIssuesEnabled"] = False
    row = await press()
    assert "no GitHub repository" in row["note"]
    assert ("issue", "create") not in gh.verbs()
    # And a failed row keeps the press available.
    gh.repo["hasIssuesEnabled"] = True
    row = await press()
    assert row["state"] == "opened"


@pytest.mark.asyncio
async def test_a_public_repository_opens_on_the_persons_press(world):
    d, store, root, gh = world
    gh.repo["visibility"] = "PUBLIC"
    card = await _filed(d, store)
    await d.open_issue(card["id"], by="person")
    await _drain(d)
    assert store.issue_row(card["id"])["state"] == "opened"


@pytest.mark.asyncio
async def test_an_issue_already_open_on_github_is_linked_not_opened_twice(world):
    d, store, _root, gh = world
    gh.existing = [{"number": 3, "title": "Bug: Save button does nothing",
                    "url": "https://github.com/a/b/issues/3"}]
    card = await _filed(d, store)
    await d.open_issue(card["id"])
    await _drain(d)
    row = store.issue_row(card["id"])
    assert row["state"] == "duplicate" and row["number"] == "3"
    assert ("issue", "create") not in gh.verbs()
    assert "#3" in store.issue_heads()[card["id"]]["line"]


@pytest.mark.asyncio
async def test_a_second_press_while_one_is_in_flight_is_refused(world, monkeypatch):
    d, store, _root, gh = world
    card = await _filed(d, store)
    gate = asyncio.Event()
    real = gh.__call__

    async def slow(argv, cwd):
        await gate.wait()
        return await real(argv, cwd)
    monkeypatch.setattr(d, "_run_gh", slow)
    assert (await d.open_issue(card["id"]))[0] is True
    again = await d.open_issue(card["id"])
    assert again[0] is False and "already opening" in again[1]
    gate.set()
    await _drain(d)
    assert store.issue_row(card["id"])["state"] == "opened"
    final = await d.open_issue(card["id"])
    assert final[0] is False


@pytest.mark.asyncio
async def test_a_url_on_another_host_is_a_failure(world):
    d, store, _root, gh = world
    gh.created = "https://evil.example/a/b/issues/7"
    card = await _filed(d, store)
    await d.open_issue(card["id"])
    await _drain(d)
    row = store.issue_row(card["id"])
    assert row["state"] == "failed" and row["url"] == ""


@pytest.mark.asyncio
async def test_a_gh_error_is_the_first_line_redacted(world):
    d, store, _root, gh = world
    gh.create_rc = 1
    card = await _filed(d, store)
    await d.open_issue(card["id"])
    await _drain(d)
    row = store.issue_row(card["id"])
    assert row["state"] == "failed" and row["note"] == "HTTP 403: nope"
    assert not os.path.exists(gh.body_path)


@pytest.mark.asyncio
async def test_the_edited_prompt_is_what_is_sent_and_it_is_redacted_again(
        world, monkeypatch):
    d, store, root, gh = world
    card = await _filed(d, store)
    planted = _plant_keys(monkeypatch, d, root)
    store.update(card["id"], {"prompt": "Edited by me\npassword=hunter2\n%s/x.py\n%s"
                              % (root, _quoted(planted))})
    await d.open_issue(card["id"])
    await _drain(d)
    assert gh.body_seen.startswith("Edited by me")
    assert "hunter2" not in gh.body_seen and "<project>/x.py" in gh.body_seen
    assert [v for v in planted.values() if v in gh.body_seen] == []


@pytest.mark.asyncio
async def test_a_damaged_key_store_stops_no_report_and_logs_no_key(
        world, monkeypatch, caplog):
    d, store, root, _gh = world
    planted = _plant_keys(monkeypatch, d, root)
    paths.DEVICES_PATH.write_text("not json")
    devices.invalidate()
    paths.ANALYTICS_PATH.write_text('{"personal_api_key": ["x"]}')

    def broken():
        raise ValueError("bad store near %s" % planted["password"])
    monkeypatch.setattr(relay, "load", broken)
    caplog.set_level("DEBUG")
    reply = await _file(d, evidence="saw %s once" % planted["new"])
    assert reply["ok"]
    assert planted["new"] not in _bug_cards(store)[0]["prompt"]
    assert "relay unreadable (ValueError)" in caplog.text
    assert [v for v in planted.values() if v in caplog.text] == []


@pytest.mark.asyncio
async def test_a_card_that_is_not_a_bug_report_cannot_be_opened(world):
    d, store, root, gh = world
    card, _ = store.create({"title": "Plain", "project": "proj", "root": root,
                            "prompt": "p", "tool": "claude"})
    ok, detail = await d.open_issue(card["id"])
    assert ok is False and "not a bug report" in detail and gh.calls == []


@pytest.mark.asyncio
async def test_an_unenrolled_root_fails_before_any_gh_call(world, monkeypatch):
    d, store, _root, gh = world
    card = await _filed(d, store)
    monkeypatch.setattr(enrollment, "root_enrolled", lambda cwd: "")
    await d.open_issue(card["id"])
    await _drain(d)
    assert "not enrolled" in store.issue_row(card["id"])["note"]
    assert gh.calls == []


@pytest.mark.asyncio
async def test_board_open_issue_answers_200_and_409(world):
    d, store, _root, gh = world
    card = await _filed(d, store)
    srv = ApiServer(d, port=0)
    status, _t, body = await srv._board_action(
        "board_open_issue", {"card_id": card["id"]})
    assert status == 200 and json.loads(body) == {"ok": True, "detail": "opening"}
    await _drain(d)
    status, _t, body = await srv._board_action(
        "board_open_issue", {"card_id": card["id"]})
    assert status == 409 and json.loads(body)["ok"] is False
    status, _t, _b = await srv._board_action("board_open_issue", {})
    assert status == 400


def test_board_open_issue_is_loopback_only():
    assert "board_open_issue" in ApiServer.BOARD_ACTIONS
    assert "board_open_issue" not in ApiServer.LAN_ACTIONS
    assert "board_open_issue" not in ApiServer.REMOTE_ACTIONS
    assert "board_open_issue" not in ApiServer._LAN_BOARD


@pytest.mark.asyncio
async def test_a_done_bug_card_is_not_a_duplicate_target(world):
    d, store, _root, _gh = world
    assert (await _file(d, title="Save button does nothing"))["ok"]
    old = _bug_cards(store)[0]
    store.update(old["id"], {"column_name": "done"})
    again = await _file(d, title="Save button does nothing")
    assert again["ok"] and "already on the board" not in again["detail"]
    assert len(_bug_cards(store)) == 2
    assert not [m for m in store.messages(old["id"])
                if m["text"].startswith("Seen again")]


@pytest.mark.asyncio
async def test_a_redacted_title_is_clamped_so_the_press_can_still_open(world):
    d, store, _root, gh = world
    token = "ghp_" + "Z" * 36
    title = ("x" * 80) + " " + token + " " + ("y" * 40)
    assert (await _file(d, title=title))["ok"]
    card = _bug_cards(store)[0]
    assert len(card["title"]) <= ir.MAX_TITLE_CHARS
    assert (await d.open_issue(card["id"]))[0]
    await _drain(d)
    assert store.issue_row(card["id"])["state"] == "opened"


@pytest.mark.asyncio
async def test_no_draft_is_left_when_the_title_lost_its_prefix(world):
    d, store, _root, gh = world
    card = await _filed(d, store)
    store.update(card["id"], {"title": "renamed by hand"})
    await d.open_issue(card["id"])
    await _drain(d)
    assert store.issue_row(card["id"])["state"] == "failed"
    assert ("issue", "create") not in gh.verbs()
    folder = daemon_issues.ISSUE_DRAFTS_DIR
    assert not folder.exists() or list(folder.iterdir()) == []


@pytest.mark.asyncio
async def test_no_draft_is_left_when_gh_cannot_run(world, monkeypatch):
    d, store, _root, gh = world
    card = await _filed(d, store)

    async def boom(argv, cwd):
        if argv[1:3] == ["issue", "create"]:
            raise OSError("no exec")
        return await gh(argv, cwd)
    monkeypatch.setattr(d, "_run_gh", boom)
    await d.open_issue(card["id"])
    await _drain(d)
    assert store.issue_row(card["id"])["state"] == "failed"
    assert list(daemon_issues.ISSUE_DRAFTS_DIR.iterdir()) == []


def test_leftover_drafts_are_swept_at_start(world):
    folder = daemon_issues.ISSUE_DRAFTS_DIR
    folder.mkdir(parents=True)
    (folder / "issue-abc.md").write_text("old")
    (folder / "keep.txt").write_text("not ours")
    assert daemon_issues.IssueVerbsMixin._sweep_issue_drafts() == 1
    assert [p.name for p in folder.iterdir()] == ["keep.txt"]


# --- the store -----------------------------------------------------------------

@pytest.fixture
def store(tmp_path):
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    try:
        yield s
    finally:
        s.close()


def _card(store, title="Bug: x"):
    card, _ = store.create({"title": title, "project": "p", "root": "/tmp",
                            "prompt": "p", "tool": "claude"})
    return card["id"]


def test_claim_twice_gives_one_winner(store):
    cid = _card(store)
    assert store.create_issue_row(cid, "P2", ["P2: soon"], "c", "1", "s")
    assert store.claim_issue(cid) is True
    assert store.claim_issue(cid) is False


def test_record_is_refused_unless_the_row_is_opening(store):
    cid = _card(store)
    store.create_issue_row(cid)
    assert store.record_issue(cid, "opened", "u", 5) is False
    assert store.claim_issue(cid)
    assert store.record_issue(cid, "nonsense") is False
    assert store.record_issue(cid, "opened", "https://x/y/issues/5", 5)
    assert store.issue_row(cid)["state"] == "opened"
    assert store.claim_issue(cid) is False and store.record_issue(cid, "failed") is False


def test_a_failed_row_can_be_claimed_again(store):
    cid = _card(store)
    store.create_issue_row(cid)
    store.claim_issue(cid)
    store.record_issue(cid, "failed", note="no network")
    assert store.claim_issue(cid) is True


def test_a_restart_turns_opening_into_failed_with_the_note(tmp_path):
    path = tmp_path / "board.db"
    s = BoardStore(path)
    s.connect()
    cid = _card(s)
    s.create_issue_row(cid)
    s.claim_issue(cid)
    s.close()
    again = BoardStore(path)
    again.connect()
    try:
        row = again.issue_row(cid)
        assert row["state"] == "failed" and "check GitHub" in row["note"]
    finally:
        again.close()


def test_deleting_the_card_drops_the_row(store):
    cid = _card(store)
    store.create_issue_row(cid)
    ok, _ = store.delete(cid)
    assert ok and store.issue_row(cid) is None


def test_an_older_shaped_table_without_note_still_reads(tmp_path):
    path = tmp_path / "board.db"
    s = BoardStore(path)
    s.connect()
    cid = _card(s)
    s.close()
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE card_issues")
    conn.execute("CREATE TABLE card_issues (card_id TEXT PRIMARY KEY, "
                 "state TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '')")
    conn.execute("INSERT INTO card_issues(card_id, state, url) VALUES (?,?,?)",
                 (cid, "opened", "https://x/y/issues/2"))
    conn.commit()
    conn.close()
    again = BoardStore(path)
    again.connect()
    try:
        row = again.issue_row(cid)
        assert row["state"] == "opened" and row["note"] == ""
        assert again.issue_heads()[cid]["url"] == "https://x/y/issues/2"
    finally:
        again.close()


def test_an_orphan_row_is_swept_on_connect(tmp_path):
    path = tmp_path / "board.db"
    s = BoardStore(path)
    s.connect()
    s._conn.execute("INSERT INTO card_issues(card_id, state) VALUES ('ghost','held')")
    s._conn.commit()
    s.close()
    again = BoardStore(path)
    again.connect()
    try:
        assert again.issue_row("ghost") is None
    finally:
        again.close()


def test_issues_from_run_counts_by_card_and_run_or_by_session(store):
    a, b, c = _card(store, "Bug: a"), _card(store, "Bug: b"), _card(store, "Bug: c")
    store.create_issue_row(a, from_card="K", from_run_at="1", from_session="s")
    store.create_issue_row(b, from_card="K", from_run_at="1", from_session="s")
    store.create_issue_row(c, from_card="", from_run_at="", from_session="s9")
    assert store.issues_from_run("K", "1") == 2
    assert store.issues_from_run("K", "2") == 0
    assert store.issues_from_run("", "", "s9") == 1
    assert store.issues_from_run("", "", "s") == 0


def test_the_schema_is_not_writable_from_a_surface(store):
    from dark_army_daemon.board import BoardStore as B
    for name in ("card_issues", "issue", "url"):
        assert name not in B._WRITABLE
    assert not any("issue" in f for f in ApiServer._BOARD_FIELDS)


def test_the_short_commit_is_unknown_when_git_cannot_run(monkeypatch):
    def boom(*a, **k):
        raise OSError("no git")
    monkeypatch.setattr(daemon_issues.subprocess, "run", boom)
    assert daemon_issues.IssueVerbsMixin._short_commit("/x") == "unknown"
