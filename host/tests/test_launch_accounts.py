# host/tests/test_launch_accounts.py
"""Which Claude account the sessions Dark Army opens use
(`docs/launch-accounts.md`).

The pure module first — names, folders, attribution, readings, the choice and
the ledger — then the daemon: every Claude launch seam with the spawners
stubbed, the account lead on the argv, what the card records, and the places
that stay on Main whatever the choice says."""

import asyncio
import json
import os
import stat
import time
from types import SimpleNamespace

import pytest

from dark_army_daemon import dispatch
from dark_army_daemon import launch_accounts as la
from dark_army_daemon import origin
from dark_army_daemon.daemon import UNNAMED_SESSION
from dark_army_daemon import limits
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar import menu_format

HOME = "/Users/someone"
ACC_ID = "a1b2c3d4"
ACC2_ID = "b2c3d4e5"


def _acc(folder, acc_id=ACC_ID, label="Work", **kw):
    entry = {"id": acc_id, "label": label, "config_dir": str(folder)}
    entry.update(kw)
    return entry


# --- a review never opens on a spent account ---------------------------------

_NOW = 1_800_000_000.0
_WORK = {"id": ACC_ID, "label": "Work", "ready": True}


def _used(pct, *, resets=_NOW + 3600, received=_NOW):
    return {"five_hour_pct": pct, "five_hour_resets_at": resets,
            "received_at": received}


def _unspent(readings, *, enabled=True, choice="auto", spent=None, now=_NOW,
             accounts=(_WORK,)):
    acc, _reason, until = la.choose_unspent(
        list(accounts), readings, enabled=enabled, choice=choice,
        ceiling=90, seven_day_ceiling=97, spent=spent, now=now)
    return (acc and acc["id"]), until


@pytest.mark.parametrize("enabled,choice,target", [
    (False, "auto", "main"), (True, "main", "main"), (True, ACC_ID, ACC_ID)])
def test_unspent_off_main_and_pinned(enabled, choice, target):
    def run(pct):
        return _unspent({target: _used(pct)}, enabled=enabled, choice=choice)

    assert run(10) == (target, None)
    assert run(99) == (target, None)
    assert run(100) == (None, _NOW + 3600)


def test_unspent_pinned_not_ready_falls_to_main():
    waiting = dict(_WORK, ready=False)
    assert _unspent({}, choice=ACC_ID, accounts=(waiting,)) == ("main", None)
    assert _unspent({"main": _used(100)}, choice=ACC_ID,
                    accounts=(waiting,))[0] is None


def test_unspent_automatic_takes_room_then_the_least_used():
    assert _unspent({"main": _used(10), ACC_ID: _used(5)})[0] == "main"
    assert _unspent({"main": _used(95), ACC_ID: _used(20)})[0] == ACC_ID
    assert _unspent({"main": _used(100), ACC_ID: _used(98)})[0] == ACC_ID
    assert _unspent({"main": _used(95), ACC_ID: _used(98)})[0] == "main"


def test_unspent_no_reading_is_room():
    assert _unspent({})[0] == "main"
    assert _unspent({"main": _used(100)})[0] == ACC_ID


def test_unspent_unknown_reset_expires():
    full = {"main": _used(100, resets=None)}
    assert _unspent(full, enabled=False) == (None, None)
    assert _unspent(full, enabled=False, now=_NOW + 1801) == ("main", None)
    # A fresh weekly figure does not renew a full five-hour one.
    full["main"].update(received_at=_NOW + 1800, five_hour_received_at=_NOW,
                        seven_day_pct=10, seven_day_received_at=_NOW + 1800)
    assert _unspent(full, enabled=False, now=_NOW + 1801) == ("main", None)


def test_unspent_a_remembered_stop_holds_at_99_percent():
    spent = {"main": _NOW + 600}
    readings = {"main": _used(99)}
    assert _unspent(readings, enabled=False, spent=spent) == (
        None, _NOW + 600)
    assert _unspent(readings, enabled=False, spent=spent,
                    now=_NOW + 601)[0] == "main"


def test_unspent_until_is_the_earliest_room():
    readings = {"main": _used(100, resets=_NOW + 7200),
                ACC_ID: _used(100, resets=_NOW + 900)}
    assert _unspent(readings) == (None, _NOW + 900)


# --- names and folders -------------------------------------------------------


@pytest.mark.parametrize("label,ok", [
    ("Work", True), ("  Side job ", True), ("", False), ("   ", False),
    (None, False), (7, False), ("x" * 25, False), ("bad\x07name", False),
    ("Main", False), ("other", False), ("AUTO", False),
])
def test_label_refusal(label, ok):
    assert (la.label_refusal(label) == "") is ok


def test_slug_and_new_folder():
    assert la.slug("Side Job #2") == "side-job-2"
    assert la.slug("!!!") == "account"
    assert la.new_folder_for("Work", HOME) == \
        __import__("pathlib").Path(HOME) / ".claude-work"


@pytest.mark.parametrize("folder,words", [
    ("", "choose a folder"),
    ("relative/dir", "not a full path"),
    (HOME, "home folder"),
    ("/", "home folder"),
    (HOME + "/.claude", "main account"),
    (HOME + "/.claude/sub", "main account"),
    (HOME + "/.dark-army/acct", "Dark Army's own"),
    (HOME + "/.bob-companion", "Dark Army's own"),
    ("/tmp/acct\nx", "control characters"),
])
def test_folder_refusal_says_why(folder, words):
    assert words in la.folder_refusal(folder, HOME)


def test_a_sibling_of_the_main_folder_is_allowed():
    assert la.folder_refusal(HOME + "/.claude-work", HOME) == ""


def test_normalise_drops_bad_entries_and_keeps_order(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    raw = [
        "not a dict",
        _acc(a, acc_id="ZZZZ"),                       # bad id
        _acc(a, label=""),                            # bad label
        _acc("relative"),                             # relative
        _acc(HOME + "/.claude"),                      # the main folder
        _acc(b, acc_id="00000001", label="Second", extra="kept out"),
        _acc(a),
        _acc(a, acc_id="00000002", label="Dup dir"),  # duplicate folder
        _acc(tmp_path / "c", acc_id=ACC_ID, label="Dup id"),
        _acc(tmp_path / "d", acc_id="00000003", label="work"),  # duplicate label
    ]
    out = la.normalise(raw, HOME)
    assert [e["id"] for e in out] == ["00000001", ACC_ID]
    assert out[0] == {"id": "00000001", "label": "Second",
                      "config_dir": os.path.realpath(str(b)), "managed": False}
    assert la.normalise("nope", HOME) == []


def test_normalise_caps_the_list(tmp_path):
    raw = [_acc(tmp_path / f"f{i}", acc_id=f"0000000{i}", label=f"A{i}")
           for i in range(la.MAX_ACCOUNTS + 2)]
    assert len(la.normalise(raw, HOME)) == la.MAX_ACCOUNTS


def test_normalise_choice():
    accounts = [{"id": ACC_ID}]
    assert la.normalise_choice(None, accounts) == "auto"
    assert la.normalise_choice("auto", accounts) == "auto"
    assert la.normalise_choice("main", accounts) == "main"
    assert la.normalise_choice(ACC_ID, accounts) == ACC_ID
    assert la.normalise_choice("deadbeef", accounts) == "main"   # gone
    assert la.normalise_choice("whatever!", accounts) == "auto"


def test_label_for():
    accounts = [{"id": ACC_ID, "label": "Work"}]
    assert la.label_for("main", accounts) == ""
    assert la.label_for("", accounts) == ""
    assert la.label_for(ACC_ID, accounts) == "Work"
    assert la.label_for("other", accounts) == la.OTHER_LABEL


# --- attribution -------------------------------------------------------------


def test_attribute_main_registered_component_aware_and_other():
    accounts = [{"id": ACC_ID, "config_dir": "/a/acct"}]
    main = "/u/.claude"
    assert la.attribute("", accounts, main) == "main"
    assert la.attribute(None, accounts, main) == "main"
    assert la.attribute("/u/.claude/projects/p/s.jsonl", accounts, main) == "main"
    assert la.attribute("/a/acct/projects/p/s.jsonl", accounts, main) == ACC_ID
    assert la.attribute("/a/acct2/projects/p/s.jsonl", accounts, main) == "other"
    assert la.attribute("/elsewhere/s.jsonl", accounts, main) == "other"


def test_attribute_follows_a_link(tmp_path):
    real = tmp_path / "real"
    (real / "projects").mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(real)
    accounts = [{"id": ACC_ID, "config_dir": os.path.realpath(str(real))}]
    path = str(link / "projects" / "s.jsonl")
    assert la.attribute(path, accounts, "/nowhere/.claude") == ACC_ID


# --- readings ----------------------------------------------------------------


def test_reading_takes_the_later_figure_live_or_remembered():
    now = 1000.0
    live = [{"five_hour_pct": 40, "received_at": 990.0}]
    ledger = {ACC_ID: {"reading": {"five_hour_pct": 80, "received_at": 500.0}}}
    got = la.reading(ACC_ID, live, ledger, now)
    assert got["five_hour_pct"] == 40 and got["source"] == "live"
    got = la.reading(ACC_ID, [], ledger, now)
    assert got["five_hour_pct"] == 80 and got["source"] == "ledger"
    # A live line without the figure never hides the remembered one.
    got = la.reading(ACC_ID, [{"seven_day_pct": 3, "received_at": 995.0}],
                     ledger, now)
    assert (got["five_hour_pct"], got["seven_day_pct"]) == (80, 3)
    # Nor does a lower figure for the same window that arrived later.
    full = {"five_hour_pct": 100, "five_hour_resets_at": 2000,
            "received_at": 500.0}
    got = la.reading(ACC_ID, [dict(full, five_hour_pct=40, received_at=990.0)],
                     {ACC_ID: {"reading": full}}, now)
    assert (got["five_hour_pct"], got["source"]) == (100, "ledger")


def test_a_passed_reset_reads_zero_and_no_source_reads_none():
    now = 1000.0
    got = la.reading(ACC_ID, [{"five_hour_pct": 95, "five_hour_resets_at": 900,
                               "received_at": 800}], {}, now)
    assert got["five_hour_pct"] == 0.0
    assert la.reading(ACC_ID, [], {}, now) is None
    # With no reset, a window is over once it is older than it is long.
    lines = [{"five_hour_pct": 95, "seven_day_pct": 30, "received_at": 800}]
    held = la.reading(ACC_ID, lines, {}, 800 + 5 * 3600 - 1)
    over = la.reading(ACC_ID, lines, {}, 800 + 5 * 3600)
    assert (held["five_hour_pct"], over["five_hour_pct"],
            over["seven_day_pct"]) == (95, 0.0, 30)


def test_near_limit():
    now = 1000.0
    assert la.near_limit(None, None, now) is None
    assert la.near_limit({}, None, now) is None
    assert la.near_limit({"five_hour_pct": 89.9}, None, now) is False
    assert la.near_limit({"five_hour_pct": 90}, None, now) is True
    # A full seven-day window counts as full.
    assert la.near_limit({"five_hour_pct": 1, "seven_day_pct": 100}, None, now) is True
    # A window whose reset has passed does not hold.
    assert la.near_limit({"five_hour_pct": 99, "five_hour_resets_at": 900},
                         None, now) is False
    assert la.near_limit({"five_hour_pct": 60}, 50, now) is True


def test_the_swap_point_is_the_strips_red_line():
    assert la.SWAP_AT_PERCENT == menu_format.USAGE_CRIT_PERCENT


# --- the choice --------------------------------------------------------------


def _ready(acc_id=ACC_ID, label="Work", ready=True):
    return {"id": acc_id, "label": label, "config_dir": f"/x/{label}",
            "ready": ready}


def test_choose_off_is_main():
    acc, why = la.choose([_ready()], {}, enabled=False, choice=ACC_ID)
    assert acc["id"] == "main" and why == "off"


def test_choose_main_is_main_even_full():
    acc, why = la.choose([_ready()], {"main": {"five_hour_pct": 99}},
                         enabled=True, choice="main")
    assert acc["id"] == "main" and why == "main chosen"


def test_choose_pinned_is_used_even_near_its_limit():
    acc, why = la.choose([_ready()], {ACC_ID: {"five_hour_pct": 99}},
                         enabled=True, choice=ACC_ID)
    assert acc["id"] == ACC_ID and why == "pinned, near its limit"
    acc, why = la.choose([_ready()], {}, enabled=True, choice=ACC_ID)
    assert why == "pinned"


def test_choose_pinned_not_ready_is_main_with_the_reason():
    acc, why = la.choose([_ready(ready=False)], {}, enabled=True, choice=ACC_ID)
    assert acc["id"] == "main" and why == "Work is not ready"


def test_choose_auto_stays_on_main_under_the_line():
    acc, why = la.choose([_ready()], {"main": {"five_hour_pct": 89}},
                         enabled=True, choice="auto")
    assert acc["id"] == "main" and why == "automatic"


def test_choose_auto_moves_to_a_ready_account_with_no_reading():
    acc, why = la.choose([_ready()], {"main": {"five_hour_pct": 92}},
                         enabled=True, choice="auto")
    assert acc["id"] == ACC_ID and why == "automatic, no reading yet"


def test_choose_auto_skips_an_account_that_is_not_ready():
    acc, why = la.choose([_ready(ready=False)], {"main": {"five_hour_pct": 92}},
                         enabled=True, choice="auto")
    assert acc["id"] == "main" and why == "every account is near its limit"


def test_choose_auto_walks_past_a_full_account():
    readings = {"main": {"five_hour_pct": 95}, ACC_ID: {"five_hour_pct": 97},
                ACC2_ID: {"five_hour_pct": 10}}
    acc, why = la.choose([_ready(), _ready(ACC2_ID, "Side")], readings,
                         enabled=True, choice="auto")
    assert acc["id"] == ACC2_ID and why == "automatic, Main near its limit"


def test_unknown_holds_skips_an_account_with_no_reading():
    acc, why = la.choose([_ready()], {"main": {"five_hour_pct": 92}},
                         enabled=True, choice="auto", unknown_holds=True)
    assert acc["id"] == "main" and why == "every account is near its limit"


def test_a_ceiling_picks_the_first_account_under_it():
    readings = {"main": {"five_hour_pct": 60}, ACC_ID: {"five_hour_pct": 55},
                ACC2_ID: {"five_hour_pct": 20}}
    acc, _ = la.choose([_ready(), _ready(ACC2_ID, "Side")], readings,
                       enabled=True, choice="auto", ceiling=50)
    assert acc["id"] == ACC2_ID


def test_card_line():
    assert la.card_line("Work") == "Ran on account Work"
    assert la.card_line("") == ""
    assert la.card_line(None) == ""


# --- the argv lead -----------------------------------------------------------


def test_account_argv():
    argv = ["/bin/claude", "--model", "opus", "go"]
    assert dispatch.account_argv(argv, "") == argv
    led = dispatch.account_argv(argv, "/x/acct")
    assert led == ["/usr/bin/env", "CLAUDE_CONFIG_DIR=/x/acct"] + argv
    assert led[-1] == "go"
    assert argv == ["/bin/claude", "--model", "opus", "go"]   # not mutated


def test_argv_config_dir_reads_back_the_account_lead():
    # Its exact inverse: the launch's trust write must land in the very
    # `.claude.json` the session reads.
    argv = ["/bin/claude", "go"]
    assert dispatch.argv_config_dir(argv) == ""
    assert dispatch.argv_config_dir(dispatch.account_argv(argv, "")) == ""
    assert dispatch.argv_config_dir(
        dispatch.account_argv(argv, "/x/acct")) == "/x/acct"
    assert dispatch.argv_config_dir([]) == ""
    assert dispatch.argv_config_dir(None) == ""


# --- the ledger --------------------------------------------------------------


def test_the_ledger_round_trips_private(tmp_path):
    path = tmp_path / "readings.json"
    assert la.load(path) == {}
    ledger, changed = la.observe({}, ACC_ID, {"five_hour_pct": 12.4,
                                              "received_at": 5.0}, 100.0)
    assert changed and ledger[ACC_ID]["seen_at"] == 100.0
    assert la.save(ledger, path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert la.load(path) == json.loads(path.read_text())


def test_the_ledger_writes_once_per_whole_percent(tmp_path):
    ledger, changed = la.observe({}, ACC_ID, {"five_hour_pct": 12.1}, 100.0)
    assert changed
    ledger, changed = la.observe(ledger, ACC_ID, {"five_hour_pct": 12.8}, 101.0)
    assert not changed
    ledger, changed = la.observe(ledger, ACC_ID, {"five_hour_pct": 13.0}, 102.0)
    assert changed
    assert ledger[ACC_ID]["seen_at"] == 100.0
    ledger, changed = la.observe(ledger, ACC_ID, {"seven_day_pct": 4}, 103.0)
    assert changed and ledger[ACC_ID]["reading"]["five_hour_pct"] == 13.0


def test_the_ledger_keeps_the_later_figure_of_each_window():
    def see(ledger, pct, week, reset, at):
        return la.observe(ledger, ACC_ID, {
            "five_hour_pct": pct, "five_hour_resets_at": reset,
            "seven_day_pct": week, "seven_day_resets_at": 900_000,
            "received_at": at}, at)

    def kept(ledger):
        held = ledger[ACC_ID]["reading"]
        return held["five_hour_pct"], held["seven_day_pct"]

    ledger, _ = see({}, 91, 74, 18_000, 100.0)
    ledger, changed = see(ledger, 12, 71, 18_000, 200.0)
    assert not changed and kept(ledger) == (91, 74)
    ledger, _ = see(ledger, 0, 74, 36_000, 300.0)
    assert kept(ledger) == (0, 74)
    ledger, changed = see(ledger, 91, 74, 18_000, 400.0)
    assert not changed and kept(ledger) == (0, 74)


def test_the_ledger_never_records_other(tmp_path):
    ledger, changed = la.observe({}, la.OTHER_ID, {"five_hour_pct": 1}, 1.0)
    assert not changed and ledger == {}


def test_a_corrupt_ledger_reads_empty(tmp_path):
    path = tmp_path / "readings.json"
    path.write_text("{not json")
    assert la.load(path) == {}
    path.write_text(json.dumps({ACC_ID: "nope", "x": {"seen_at": 1}}))
    assert la.load(path) == {"x": {"seen_at": 1}}


# --- the daemon --------------------------------------------------------------


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.board_dispatch_enabled = True
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    try:
        yield d, store
    finally:
        store.close()


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "acct-work"
    f.mkdir()
    return f


def _accounts_on(d, folder, *, choice="auto", seen=True, status="current"):
    d.set_launch_accounts_enabled(True)
    d.set_launch_accounts([_acc(folder, status=status)])
    d.set_launch_account_choice(choice)
    d._account_ledger = ({ACC_ID: {"seen_at": time.time()}} if seen else {})


def _main_at(d, pct):
    """A live Main session reporting `pct` of its five-hour window."""
    path = os.path.expanduser("~/.claude/projects/p/main.jsonl")
    d._session_metrics["main-1"] = {
        "five_hour_pct": pct, "five_hour_resets_at": time.time() + 3600,
        "received_at": time.time(), "transcript_path": path}


def _account_at(d, folder, pct):
    d._session_metrics["acc-1"] = {
        "five_hour_pct": pct, "five_hour_resets_at": time.time() + 3600,
        "received_at": time.time(),
        "transcript_path": os.path.join(os.path.realpath(str(folder)),
                                        "projects", "p", "acc.jsonl")}


def _lead(folder):
    return ["/usr/bin/env", f"CLAUDE_CONFIG_DIR={os.path.realpath(str(folder))}"]


def _record_spawns(monkeypatch, opened, *, ok=True):
    async def spawn(root, argv, name, *, stamp="", **_kw):
        opened.append({"root": root, "argv": list(argv), "name": name,
                       "stamp": stamp})
        return (ok, "terminal" if ok else "no host", 4242 if ok else None)

    monkeypatch.setattr(dispatch, "spawn_local", spawn)
    monkeypatch.setattr(dispatch, "spawn_terminal_app", spawn)
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: f"/usr/local/bin/{tool}")


def _make(store, root, **kw):
    fields = {"title": "do the thing", "project": "proj", "root": str(root),
              "prompt": "go", "tool": "claude", "column_name": "backlog"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


async def _start(d, store, monkeypatch, root, **kw):
    monkeypatch.setattr(d, "_known_project_roots",
                        lambda: {dispatch.normalise_root(str(root))})
    card = _make(store, root, **kw)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    return card, ok, detail


@pytest.mark.asyncio
async def test_start_near_limit_runs_on_ready_second_account(
        daemon, folder, tmp_path, monkeypatch):
    """The success criterion's automatable half: Automatic, Main at 92%, a
    ready account — the session opens on it and the card says so."""
    d, store = daemon
    _accounts_on(d, folder)
    _main_at(d, 92)
    opened = []
    _record_spawns(monkeypatch, opened)
    card, ok, detail = await _start(d, store, monkeypatch, tmp_path)
    assert ok, detail
    argv = opened[0]["argv"]
    assert argv[0:2] == _lead(folder)
    assert argv[2] == "/usr/local/bin/claude"
    stored = store.get(card["id"])
    assert stored["run_account"] == "Work"
    decorated = d._decorate_card_for_snapshot(stored, {})
    assert decorated["account_line"] == "Ran on account Work"


@pytest.mark.asyncio
async def test_the_phone_picture_carries_the_account_line_and_no_folder(
        daemon, folder, tmp_path, monkeypatch):
    """The phone's card screen draws `account_line`; the sealed doors'
    picture keeps it and never a folder (`docs/phone-contract.md`)."""
    from dark_army_daemon import api_server
    d, store = daemon
    _accounts_on(d, folder)
    _main_at(d, 92)
    _record_spawns(monkeypatch, [])
    card, ok, detail = await _start(d, store, monkeypatch, tmp_path)
    assert ok, detail
    decorated = d._decorate_card_for_snapshot(store.get(card["id"]), {})
    picture = api_server.phone_picture(
        {"board": {"available": True, "cards": [decorated]}})
    kept = picture["board"]["cards"][0]
    assert kept["account_line"] == "Ran on account Work"
    assert set(kept) == set(decorated)
    blob = json.dumps(picture)
    assert str(folder) not in blob
    assert "config_dir" not in blob


@pytest.mark.asyncio
async def test_pinned_choice_runs_on_named_account(
        daemon, folder, tmp_path, monkeypatch):
    """Pinned means pinned: Main has room and the account is at 95%."""
    d, store = daemon
    _accounts_on(d, folder, choice=ACC_ID)
    _main_at(d, 0)
    _account_at(d, folder, 95)
    opened = []
    _record_spawns(monkeypatch, opened)
    card, ok, detail = await _start(d, store, monkeypatch, tmp_path)
    assert ok, detail
    assert opened[0]["argv"][0:2] == _lead(folder)
    assert store.get(card["id"])["run_account"] == "Work"


@pytest.mark.asyncio
async def test_automatic_under_the_line_stays_on_main(
        daemon, folder, tmp_path, monkeypatch):
    d, store = daemon
    _accounts_on(d, folder)
    _main_at(d, 40)
    opened = []
    _record_spawns(monkeypatch, opened)
    card, ok, _ = await _start(d, store, monkeypatch, tmp_path)
    assert ok
    assert opened[0]["argv"][0] == "/usr/local/bin/claude"
    stored = store.get(card["id"])
    assert stored["run_account"] == "Main"
    assert d._decorate_card_for_snapshot(stored, {})["account_line"] == \
        "Ran on account Main"


@pytest.mark.asyncio
async def test_feature_off_argv_is_unchanged(daemon, folder, tmp_path, monkeypatch):
    """Off, the argv is byte-equal to what Start always sent, nothing is
    recorded and the card carries no line — even with an account registered
    and Main full."""
    d, store = daemon
    d.set_agent_models({"claude": {"main": ""}})
    d.set_agent_efforts({"claude": {"main": ""}})
    d.set_launch_accounts([_acc(folder, status="current")])
    d._account_ledger = {ACC_ID: {"seen_at": time.time()}}
    _main_at(d, 99)
    opened = []
    _record_spawns(monkeypatch, opened)
    card, ok, detail = await _start(d, store, monkeypatch, tmp_path)
    assert ok, detail
    assert opened[0]["argv"] == [
        "/usr/local/bin/claude", dispatch.REMOTE_CONTROL_FLAG,
        "--name", "do the thing", "go"]
    stored = store.get(card["id"])
    assert stored["run_account"] == ""
    assert "account_line" not in d._decorate_card_for_snapshot(stored, {})


@pytest.mark.asyncio
async def test_a_refused_spawn_leaves_run_account_unwritten(
        daemon, folder, tmp_path, monkeypatch):
    d, store = daemon
    _accounts_on(d, folder, choice=ACC_ID)
    opened = []
    _record_spawns(monkeypatch, opened, ok=False)
    card, ok, _ = await _start(d, store, monkeypatch, tmp_path)
    assert not ok
    assert store.get(card["id"])["run_account"] == ""


@pytest.mark.asyncio
async def test_a_vanished_folder_launches_on_main(
        daemon, folder, tmp_path, monkeypatch):
    d, store = daemon
    _accounts_on(d, folder, choice=ACC_ID)
    folder.rmdir()
    opened = []
    _record_spawns(monkeypatch, opened)
    card, ok, _ = await _start(d, store, monkeypatch, tmp_path)
    assert ok
    assert opened[0]["argv"][0] == "/usr/local/bin/claude"
    assert store.get(card["id"])["run_account"] == "Main"


@pytest.mark.asyncio
async def test_an_account_not_yet_seen_is_not_chosen(
        daemon, folder, tmp_path, monkeypatch):
    """Ready means set up *and* reported once — a folder nobody has signed
    in to is never handed a session."""
    d, store = daemon
    _accounts_on(d, folder, choice=ACC_ID, seen=False)
    opened = []
    _record_spawns(monkeypatch, opened)
    _, ok, _ = await _start(d, store, monkeypatch, tmp_path)
    assert ok
    assert opened[0]["argv"][0] == "/usr/local/bin/claude"


@pytest.mark.asyncio
async def test_a_queued_card_chooses_with_readings_at_replay_time(
        daemon, folder, tmp_path, monkeypatch):
    """The choice is made at the launch, not the press: Main filled up while
    the card waited, so the replay opens on the account."""
    d, store = daemon
    _accounts_on(d, folder)
    _main_at(d, 10)
    first = d._launch_account_for("claude")[0]
    assert first["id"] == "main"
    _main_at(d, 93)
    opened = []
    _record_spawns(monkeypatch, opened)
    _, ok, _ = await _start(d, store, monkeypatch, tmp_path)
    assert ok
    assert opened[0]["argv"][0:2] == _lead(folder)


# --- every seam --------------------------------------------------------------


def _stub_guards(d, monkeypatch, root, card):
    """Everything between a press and its spawn that is not this feature:
    the guards pass, the folders and branches exist. What runs for real is
    the seam's own argv, the account wrap and the spawn call."""
    canonical = dispatch.normalise_root(str(root))
    ok = lambda *a, **k: (True, "")  # noqa: E731 — a one-line stand-in

    async def no_refusal(*_a, **_k):
        return ""

    async def none(*_a, **_k):
        return None

    async def gate(card_id, **_k):
        return "", store_get(card_id), canonical, "card/x", canonical

    async def folder_(*_a, **_k):
        return canonical, ""

    async def trunk(*_a, **_k):
        return "main"

    async def tip(*_a, **_k):
        return "abc123"

    store_get = d._board.get
    for name in ("refine_guard", "consult_guard", "helper_guard", "adhoc_guard"):
        monkeypatch.setattr(dispatch, name, ok)
    monkeypatch.setattr(d, "_known_project_roots", lambda: {canonical})
    monkeypatch.setattr(d, "_enrollment_refusal", no_refusal)
    monkeypatch.setattr(d, "_attach_named_plan", none)
    monkeypatch.setattr(d, "_helper_gate", gate)
    monkeypatch.setattr(d, "_merge_folder", folder_)
    monkeypatch.setattr(d, "_merge_trunk", trunk)
    monkeypatch.setattr(d, "_merge_tip", tip)
    monkeypatch.setattr(d, "_merge_uncarry", no_refusal)
    from dark_army_daemon import enrollment
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {canonical})
    monkeypatch.setattr(enrollment, "enrolled_label", lambda _c: "proj")
    monkeypatch.setattr(d, "review_offer", lambda _root: {
        "root": canonical, "available": True, "reason": "", "project": "proj",
        "steps": [{"id": "tests", "label": "Tests", "how": "run the suite"}],
        "scope": "uncommitted",
        "scope_line": "the uncommitted work", "upstream": "",
        "push_allowed": False})
    monkeypatch.setattr(d, "_review_write_file", lambda *a, **k: None)


async def _seam_start(d, card, root):
    return await d.dispatch_card(card["id"], allow_unplanned=True)


async def _seam_refine(d, card, root):
    return await d._refine_card_locked(card["id"])


async def _seam_batch_refine(d, card, root):
    other = _make(d._board, root, title="second", column_name="prep",
                  tool=card["tool"])
    return await d._refine_cards_locked([card["id"], other["id"]])


async def _seam_consult(d, card, root):
    return await d._ask_card_consult_locked(card, "why is this slow?")


async def _seam_adhoc(d, card, root):
    return await d.open_adhoc_terminal(str(root), card["tool"])


async def _seam_merge_fix(d, card, root):
    return await d._spawn_merge_fix_locked(card["id"])


async def _seam_card_review(d, card, root):
    return await d._spawn_card_review_locked(card["id"])


async def _seam_review_merge(d, card, root):
    return await d._spawn_review_merge_locked(card["id"])


async def _seam_start_review(d, card, root):
    return await d.start_review(str(root), card["tool"], ["tests"])


SEAMS = [
    ("start", _seam_start, "backlog"),
    ("refine", _seam_refine, "prep"),
    ("batch-refine", _seam_batch_refine, "prep"),
    ("consult", _seam_consult, "backlog"),
    ("adhoc", _seam_adhoc, "backlog"),
    ("merge-fix", _seam_merge_fix, "done"),
    ("card-review", _seam_card_review, "done"),
    ("review-merge", _seam_review_merge, "done"),
    ("start-review", _seam_start_review, "backlog"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("name,seam,column", SEAMS, ids=[s[0] for s in SEAMS])
async def test_every_claude_launch_seam_carries_the_lead(
        daemon, folder, tmp_path, monkeypatch, name, seam, column):
    d, store = daemon
    root = tmp_path / "proj"
    root.mkdir()
    _accounts_on(d, folder, choice=ACC_ID)
    opened = []
    _record_spawns(monkeypatch, opened)
    card = _make(store, root, column_name=column)
    _stub_guards(d, monkeypatch, root, card)
    ok, detail = await seam(d, card, root)
    assert ok, f"{name}: {detail}"
    assert len(opened) == 1, name
    argv = opened[0]["argv"]
    assert argv[0:2] == _lead(folder), name
    assert argv[2] == "/usr/local/bin/claude", name
    assert argv.count(dispatch.REMOTE_CONTROL_FLAG) == 1, name
    wanted = SEAM_NAMES.get(name)
    if wanted:
        assert argv[argv.index("--name") + 1] == wanted, name
    elif name == "adhoc":
        assert "--name" not in argv, name


#: What each seam's session is called in the Claude app. The batch names
#: itself (`dispatch.stacked_title`), and + Terminal gets none.
SEAM_NAMES = {
    "start": "do the thing", "refine": "refine: do the thing",
    "consult": "ask: do the thing", "merge-fix": "fix: do the thing",
    "card-review": "review: do the thing",
    "review-merge": "review+merge: do the thing",
    "start-review": "Review · proj",
}


CODEX_SEAMS = [s for s in SEAMS if s[0] in ("start", "adhoc", "merge-fix",
                                            "start-review")]


@pytest.mark.asyncio
@pytest.mark.parametrize("name,seam,column", CODEX_SEAMS,
                         ids=[s[0] for s in CODEX_SEAMS])
async def test_codex_launches_never_carry_the_lead(
        daemon, folder, tmp_path, monkeypatch, name, seam, column):
    d, store = daemon
    root = tmp_path / "proj"
    root.mkdir()
    _accounts_on(d, folder, choice=ACC_ID)
    opened = []
    _record_spawns(monkeypatch, opened)
    card = _make(store, root, column_name=column, tool="codex")
    _stub_guards(d, monkeypatch, root, card)
    ok, detail = await seam(d, card, root)
    assert ok, f"{name}: {detail}"
    assert opened[0]["argv"][0] == "/usr/local/bin/codex", name
    assert not any(str(a).startswith("CLAUDE_CONFIG_DIR=")
                   for a in opened[0]["argv"]), name
    assert dispatch.REMOTE_CONTROL_FLAG not in opened[0]["argv"], name
    assert "--name" not in opened[0]["argv"], name
    if name == "start":
        assert store.get(card["id"])["run_account"] == ""


@pytest.mark.asyncio
async def test_refine_records_the_account(daemon, folder, tmp_path, monkeypatch):
    d, store = daemon
    root = tmp_path / "proj"
    root.mkdir()
    _accounts_on(d, folder, choice=ACC_ID)
    opened = []
    _record_spawns(monkeypatch, opened)
    card = _make(store, root, column_name="prep")
    _stub_guards(d, monkeypatch, root, card)
    ok, detail = await d._refine_card_locked(card["id"])
    assert ok, detail
    assert store.get(card["id"])["run_account"] == "Work"


@pytest.mark.asyncio
async def test_mission_control_stays_on_main(daemon, folder, tmp_path, monkeypatch):
    """"New sessions use" does not move Lead Agents: with a pinned, ready
    account but no reading for either, its main terminal opens on Main (the
    least-used rule has nothing to weigh)."""
    from pathlib import Path
    from dark_army_daemon import enrollment, paths
    from dark_army_menubar import dev_build
    repo = Path(__file__).resolve().parents[2]
    checkout = tmp_path / "dark-army"
    (checkout / "docs").mkdir(parents=True)
    (checkout / "docs" / "mission-control-brief.md").write_text(
        (repo / "docs" / "mission-control-brief.md").read_text())
    monkeypatch.setattr(paths, "MISSION_PATH", tmp_path / "mission.json")
    monkeypatch.setattr(dev_build, "find_repo_root", lambda: checkout)
    canonical = dispatch.normalise_root(str(checkout))
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {canonical})
    monkeypatch.setattr(enrollment, "enrolled_label", lambda _c: "dark-army")
    d, _store = daemon
    _accounts_on(d, folder, choice=ACC_ID)
    opened = []
    _record_spawns(monkeypatch, opened)
    monkeypatch.setattr(d._pty, "owns", lambda pid: "h-mission")
    ok, detail = await d.open_mission()
    assert ok, detail
    assert opened[0]["argv"][0] == "/usr/local/bin/claude"
    assert not any(str(a).startswith("CLAUDE_CONFIG_DIR=")
                   for a in opened[0]["argv"])


def test_the_background_helpers_stay_on_main():
    """The small `claude -p` helpers bill Main by decision: none of them
    asks for the account. (Lead Agents' terminals choose the least used
    account, below.)"""
    import inspect
    for fn in ("_prepare_card_text_locked",):
        body = inspect.getsource(getattr(BobDaemon, fn))
        assert "_account_wrap" not in body, fn
        assert "account_argv" not in body, fn


# --- a new Lead Agents tab: the least used account ------------------------


def _mission_checkout(d, monkeypatch, tmp_path):
    from pathlib import Path
    from dark_army_daemon import enrollment, paths
    from dark_army_menubar import dev_build
    repo = Path(__file__).resolve().parents[2]
    checkout = tmp_path / "dark-army"
    (checkout / "docs").mkdir(parents=True)
    (checkout / "docs" / "mission-control-brief.md").write_text(
        (repo / "docs" / "mission-control-brief.md").read_text())
    monkeypatch.setattr(paths, "MISSION_PATH", tmp_path / "mission.json")
    monkeypatch.setattr(dev_build, "find_repo_root", lambda: checkout)
    canonical = dispatch.normalise_root(str(checkout))
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {canonical})
    monkeypatch.setattr(enrollment, "enrolled_label", lambda _c: "dark-army")
    monkeypatch.setattr(d._pty, "owns", lambda pid: "h-mission")


@pytest.mark.asyncio
@pytest.mark.parametrize("main_pct,acc_pct,on_account", [
    (60, 20, True),     # the account has spent less: it takes the tab
    (20, 60, False),    # Main has spent less: Main, as before
    (None, 10, False),  # Main unknown keeps Main
    (40, None, False),  # the account unknown keeps Main
])
async def test_a_new_mission_tab_opens_on_the_least_used_account(
        daemon, folder, tmp_path, monkeypatch, main_pct, acc_pct, on_account):
    d, _store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    # "Sessions start on" says Main; the tab's rule is its own.
    _accounts_on(d, folder, choice="main")
    if main_pct is not None:
        _main_at(d, main_pct)
    if acc_pct is not None:
        _account_at(d, folder, acc_pct)
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, detail, _spawned = await d._spawn_mission_terminal(least_used=True)
    assert ok, detail
    argv = opened[0]["argv"]
    if on_account:
        assert argv[0:2] == _lead(folder)
        assert argv[2] == "/usr/local/bin/claude"
        assert argv[3] == dispatch.REMOTE_CONTROL_FLAG
    else:
        assert argv[0:2] == ["/usr/local/bin/claude",
                             dispatch.REMOTE_CONTROL_FLAG]
    assert argv.count(dispatch.REMOTE_CONTROL_FLAG) == 1


@pytest.mark.asyncio
async def test_open_mission_tab_asks_for_the_least_used_account(
        daemon, monkeypatch):
    d, _store = daemon
    seen = []

    async def spawn(*, least_used=False, **_kw):
        seen.append(least_used)
        return False, "stop here", None

    monkeypatch.setattr(d, "_spawn_mission_terminal", spawn)
    monkeypatch.setattr(type(d._pty), "connected", property(lambda _s: True))
    ok, detail = await d.open_mission_tab()
    assert (ok, detail) == (False, "stop here")
    assert seen == [True]


@pytest.mark.asyncio
async def test_the_main_mission_terminal_takes_the_least_used_account(
        daemon, folder, tmp_path, monkeypatch):
    """The main Lead Agents terminal follows the tabs' rule, and never starts
    on Main while Main is at its limit (21 Dec 2026)."""
    d, _store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    _accounts_on(d, folder)
    _main_at(d, 100)
    _account_at(d, folder, 62)
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_mission()
    assert ok, detail
    assert opened[0]["argv"][0:2] == _lead(folder)


@pytest.mark.asyncio
async def test_a_mission_tab_with_the_switch_off_is_main(
        daemon, folder, tmp_path, monkeypatch):
    d, _store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    _accounts_on(d, folder)
    d.set_launch_accounts_enabled(False)
    _main_at(d, 80)
    _account_at(d, folder, 5)
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, detail, _spawned = await d._spawn_mission_terminal(least_used=True)
    assert ok, detail
    assert opened[0]["argv"][0:2] == ["/usr/local/bin/claude",
                                      dispatch.REMOTE_CONTROL_FLAG]


def test_least_used_rule():
    now = time.time()
    later = now + 3600
    acc = _ready()
    readings = {"main": {"five_hour_pct": 50.0, "five_hour_resets_at": later},
                ACC_ID: {"five_hour_pct": 10.0, "five_hour_resets_at": later,
                         "seven_day_pct": 30.0}}
    chosen, why = la.least_used([acc], readings, enabled=True, now=now)
    assert chosen["id"] == ACC_ID and "30%" in why
    # The larger window is what counts: 70% of the week is more spent.
    readings[ACC_ID]["seven_day_pct"] = 70.0
    assert la.least_used([acc], readings, enabled=True,
                         now=now)[0]["id"] == "main"
    # A passed reset reads 0.
    readings["main"]["five_hour_resets_at"] = now - 1
    readings[ACC_ID]["seven_day_pct"] = 5.0
    assert la.least_used([acc], readings, enabled=True,
                         now=now)[0]["id"] == "main"
    # Whole percents: 40.9 against 40.2 is a tie, and a tie is Main.
    ties = {"main": {"five_hour_pct": 40.9}, ACC_ID: {"five_hour_pct": 40.2}}
    assert la.least_used([acc], ties, enabled=True, now=now)[0]["id"] == "main"
    # Not ready, or the switch off: Main.
    lopsided = {"main": {"five_hour_pct": 90.0}, ACC_ID: {"five_hour_pct": 1.0}}
    assert la.least_used([_ready(ready=False)], lopsided, enabled=True,
                         now=now)[0]["id"] == "main"
    assert la.least_used([acc], lopsided, enabled=False,
                         now=now) == (la.main_account(), "off")
    # An account at its limit is never chosen, Main included.
    full = {"main": {"five_hour_pct": 100.0, "five_hour_resets_at": later},
            ACC_ID: {"five_hour_pct": 62.0, "five_hour_resets_at": later}}
    assert la.least_used([acc], full, enabled=True,
                         now=now)[0]["id"] == ACC_ID
    seven = {"main": {"five_hour_pct": 50.0},
             ACC_ID: {"seven_day_pct": 100.0, "seven_day_resets_at": later}}
    assert la.least_used([acc], seven, enabled=True,
                         now=now)[0]["id"] == "main"
    # The lowest of several wins.
    acc2 = _ready(ACC2_ID, "Side")
    three = {"main": {"five_hour_pct": 50.0}, ACC_ID: {"five_hour_pct": 30.0},
             ACC2_ID: {"five_hour_pct": 10.0}}
    assert la.least_used([acc, acc2], three, enabled=True,
                         now=now)[0]["id"] == ACC2_ID


# --- Remote Control and the session name ---------------------------------------


def test_remote_control_is_on_for_every_account(tmp_path):
    first, second, third = (tmp_path / n for n in ("one", "two", "three"))
    accounts = la.normalise([_acc(first), _acc(second, ACC2_ID, "Side"),
                             _acc(third, "cc33dd44", "Third")], HOME)
    assert len(accounts) == 3
    assert all("remote_control" not in a for a in accounts)
    assert all(la.remote_control_for(a) is True for a in accounts)
    assert la.remote_control_for(la.main_account()) is True
    assert la.remote_control_for(None) is False
    assert la.remote_control_for("main") is False
    assert la.remote_control_for({}) is False
    assert la.remote_control_for({"id": la.OTHER_ID}) is False
    # A stored choice wins over the default, both ways, and survives
    # `normalise`; anything that is not a bool is the default.
    stored = la.normalise([_acc(first, remote_control=False),
                           _acc(second, ACC2_ID, "Side", remote_control=True)],
                          HOME)
    assert stored[0]["remote_control"] is False
    assert la.remote_control_for(stored[0]) is False
    assert la.remote_control_for(stored[1]) is True
    junk = la.normalise([_acc(first, remote_control="yes")], HOME)
    assert "remote_control" not in junk[0]
    assert la.remote_control_for(junk[0]) is True


def test_remote_control_argv():
    argv = ["/usr/local/bin/claude", "/buildidea implement plans/x.md"]
    out = dispatch.remote_control_argv(argv)
    # One element after the executable, so the optional `[name]` value can
    # never swallow the prompt, which stays last and whole.
    assert out == ["/usr/local/bin/claude", "--remote-control=",
                   "/buildidea implement plans/x.md"]
    assert dispatch.remote_control_argv(out) == out
    assert dispatch.remote_control_argv([]) == []
    assert dispatch.remote_control_argv(["/usr/local/bin/claude"]) == [
        "/usr/local/bin/claude", "--remote-control="]


def _two_accounts(d, folder, other, *, choice, **first):
    d.set_launch_accounts_enabled(True)
    d.set_launch_accounts([_acc(folder, status="current", **first),
                           _acc(other, ACC2_ID, "Side", status="current")])
    d.set_launch_account_choice(choice)
    d._account_ledger = {ACC_ID: {"seen_at": time.time()},
                         ACC2_ID: {"seen_at": time.time()}}


@pytest.mark.asyncio
@pytest.mark.parametrize("choice", ["main", ACC_ID, ACC2_ID, "off"])
async def test_a_start_on_any_account_turns_remote_control_on(
        daemon, folder, tmp_path, monkeypatch, choice):
    d, store = daemon
    d.set_agent_models({"claude": {"main": ""}})
    d.set_agent_efforts({"claude": {"main": ""}})
    other = tmp_path / "acct-side"
    other.mkdir()
    _two_accounts(d, folder, other,
                  choice="main" if choice == "off" else choice)
    if choice == "off":
        d.set_launch_accounts_enabled(False)
    opened = []
    _record_spawns(monkeypatch, opened)
    _card, ok, detail = await _start(d, store, monkeypatch, tmp_path)
    assert ok, detail
    argv = opened[0]["argv"]
    lead = {ACC_ID: _lead(folder), ACC2_ID: _lead(other)}.get(choice, [])
    assert argv == [*lead, "/usr/local/bin/claude",
                    dispatch.REMOTE_CONTROL_FLAG, "--name", "do the thing",
                    "go"]


@pytest.mark.asyncio
async def test_an_account_turned_off_starts_without_remote_control(
        daemon, folder, tmp_path, monkeypatch):
    d, store = daemon
    other = tmp_path / "acct-side"
    other.mkdir()
    _two_accounts(d, folder, other, choice=ACC_ID, remote_control=False)
    opened = []
    _record_spawns(monkeypatch, opened)
    _card, ok, detail = await _start(d, store, monkeypatch, tmp_path)
    assert ok, detail
    assert opened[0]["argv"][0:2] == _lead(folder)
    assert dispatch.REMOTE_CONTROL_FLAG not in opened[0]["argv"]


@pytest.mark.asyncio
async def test_a_title_starting_with_a_dash_is_the_name_and_not_a_flag(
        daemon, folder, tmp_path, monkeypatch):
    d, store = daemon
    _accounts_on(d, folder, choice="main")
    opened = []
    _record_spawns(monkeypatch, opened)
    title = "-p drop the old flag and everything that reads it"
    _card, ok, detail = await _start(d, store, monkeypatch, tmp_path,
                                     title=title)
    assert ok, detail
    argv = opened[0]["argv"]
    assert argv[argv.index("--name") + 1] == title[:40]
    assert argv.count("--name") == 1
    assert argv[-1] == "go"


@pytest.mark.parametrize("source", ["statusline", "registry", "cli"])
def test_a_name_dark_army_gave_does_not_rename_the_row(daemon, source):
    """`--name` is for the Claude app. Claude Code reports it back three
    ways; the row and the tab keep reading as they did."""
    from dark_army_daemon.session_registry import RegistryEntry
    d, _store = daemon
    given = "refine: do the thing"
    stamp = origin.stamp("card-refine", "c1", "bc-planner")
    d._note_launch_plan(stamp, slot="refine", model="", effort="",
                        fallback="", picked="", launch_name=given)
    d._session_states["s1"] = {"launch_plan": d._launch_plans.pop(stamp)}
    stub = {"project": "proj", "cli_name": given if source == "cli" else ""}
    if source == "statusline":
        d._session_metrics["s1"] = {"session_name": given}
    reg = (RegistryEntry(session_id="s1", name=given, name_source="explicit")
           if source == "registry" else None)
    assert d._session_name("s1", stub, "", reg) == UNNAMED_SESSION
    # A name the person typed afterwards still wins.
    d._session_metrics["s1"] = {"session_name": "mine now"}
    assert d._session_name("s1", stub, "") == "mine now"


# --- Sign in -----------------------------------------------------------------


def _enrolled(monkeypatch, tmp_path, *names, own=""):
    """Stand in for the enrolment ledger and Dark Army's own checkout."""
    from dark_army_daemon import daemon_board, enrollment
    roots = []
    for name in names:
        root = tmp_path / name
        root.mkdir(exist_ok=True)
        roots.append(dispatch.normalise_root(str(root)))
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: set(roots))
    monkeypatch.setattr(daemon_board, "_find_own_checkout",
                        lambda: str(tmp_path / own) if own else "")
    return roots


@pytest.mark.asyncio
async def test_open_account_login_opens_in_an_enrolled_project_with_the_lead(
        daemon, folder, tmp_path, monkeypatch):
    """The sign-in session runs in an enrolled project, so its hooks carry
    that project's key and are admitted; the account rides the argv lead."""
    d, _ = daemon
    _accounts_on(d, folder)
    roots = _enrolled(monkeypatch, tmp_path, "b-proj", "a-proj")
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, _detail = await d.open_account_login(ACC_ID)
    assert ok
    assert opened[0]["argv"] == _lead(folder) + ["/usr/local/bin/claude"]
    assert opened[0]["root"] == sorted(roots)[0]          # deterministic
    assert opened[0]["root"] != os.path.realpath(str(folder))
    assert opened[0]["name"] == "sign in · Work"


@pytest.mark.asyncio
async def test_open_account_login_prefers_dark_armys_own_checkout(
        daemon, folder, tmp_path, monkeypatch):
    d, _ = daemon
    _accounts_on(d, folder)
    roots = _enrolled(monkeypatch, tmp_path, "a-proj", "dark-army",
                      own="dark-army")
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, _ = await d.open_account_login(ACC_ID)
    assert ok
    assert opened[0]["root"] == [r for r in roots if r.endswith("dark-army")][0]


@pytest.mark.asyncio
async def test_open_account_login_refuses_with_nothing_enrolled(
        daemon, folder, tmp_path, monkeypatch):
    d, _ = daemon
    _accounts_on(d, folder)
    _enrolled(monkeypatch, tmp_path)
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_account_login(ACC_ID)
    assert not ok and "enrol a project first" in detail
    assert opened == []


@pytest.mark.asyncio
async def test_open_account_login_refusals(daemon, folder, tmp_path, monkeypatch):
    d, _ = daemon
    _accounts_on(d, folder)
    _enrolled(monkeypatch, tmp_path, "proj")
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_account_login("deadbeef")
    assert not ok and "does not know" in detail
    ok, _ = await d.open_account_login(ACC_ID)
    assert ok
    ok, detail = await d.open_account_login(ACC_ID)
    assert not ok and "just opened" in detail
    d.board_dispatch_enabled = False
    d._account_login_at = {}
    ok, detail = await d.open_account_login(ACC_ID)
    assert not ok and "not allowed to start sessions" in detail
    assert len(opened) == 1


def _record_tracks(monkeypatch, d):
    tracked = []
    monkeypatch.setattr(d, "analytics", lambda: SimpleNamespace(
        track=lambda event, props=None, **_kw: tracked.append((event, props)),
        track_diary=lambda *a, **k: None))
    return tracked


@pytest.mark.asyncio
@pytest.mark.parametrize("pid,receipt", [(4242, True), (None, False)])
async def test_a_sign_in_window_is_counted_with_whether_it_answered(
        daemon, folder, tmp_path, monkeypatch, pid, receipt):
    d, _ = daemon
    _accounts_on(d, folder)
    _enrolled(monkeypatch, tmp_path, "proj")
    _record_spawns(monkeypatch, [])

    async def spawn(root, argv, name, *, stamp="", **_kw):
        return True, "opened", pid

    monkeypatch.setattr(dispatch, "spawn_terminal_app", spawn)
    tracked = _record_tracks(monkeypatch, d)
    ok, detail = await d.open_account_login(ACC_ID)
    assert ok, detail
    assert [t for t in tracked if t[0] == "terminal_window_opened"] == [
        ("terminal_window_opened", {"kind": "sign_in", "receipt": receipt})]


@pytest.mark.asyncio
async def test_a_refused_sign_in_counts_no_window(
        daemon, folder, tmp_path, monkeypatch):
    d, _ = daemon
    _accounts_on(d, folder)
    _enrolled(monkeypatch, tmp_path, "proj")
    _record_spawns(monkeypatch, [], ok=False)
    tracked = _record_tracks(monkeypatch, d)
    ok, _ = await d.open_account_login(ACC_ID)
    assert not ok
    assert [t for t in tracked if t[0] == "terminal_window_opened"] == []


@pytest.mark.asyncio
async def test_open_account_login_refuses_a_missing_folder(
        daemon, folder, tmp_path, monkeypatch):
    d, _ = daemon
    _accounts_on(d, folder)
    _enrolled(monkeypatch, tmp_path, "proj")
    folder.rmdir()
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_account_login(ACC_ID)
    assert not ok and "not there" in detail
    assert opened == []


@pytest.mark.asyncio
async def test_a_keyed_session_from_the_account_folder_makes_it_ready(
        enforce_enrolment, tmp_path, folder):
    """End to end through the real door: the sign-in session's hook and
    statusline carry the enrolled project's key, its transcript sits under
    the account folder, and that first report marks the account ready."""
    from dark_army_daemon import enrollment
    root = tmp_path / "proj"
    root.mkdir()
    ok, _ = enrollment.enroll(str(root))
    assert ok
    key = (root / enrollment.KEY_RELATIVE).read_text().strip()
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.set_launch_accounts_enabled(True)
    d.set_launch_accounts([_acc(folder, status="current")])
    assert not d._launch_accounts_ready(d.launch_account_readings())[0]["ready"]
    transcript = os.path.join(os.path.realpath(str(folder)), "projects",
                              "proj", "s-sign.jsonl")
    await d._handle_message({"event": "session_start", "session_id": "s-sign",
                             "key": key, "cwd": str(root),
                             "transcript_path": transcript})
    await d._handle_message({"event": "statusline", "session_id": "s-sign",
                             "key": key, "data": {
                                 "session_id": "s-sign",
                                 "transcript_path": transcript,
                                 "rate_limits": {"five_hour": {
                                     "used_percentage": 12,
                                     "resets_at": time.time() + 3600}}}})
    assert d._session_account("s-sign") == ACC_ID
    d._observe_account_readings({"working": [
        {"session_id": "s-sign", "provider": "claude"}]})
    ready = d._launch_accounts_ready(d.launch_account_readings())
    assert ready[0]["ready"] is True
    assert d.launch_account_readings()[ACC_ID]["five_hour_pct"] == 12


@pytest.mark.asyncio
async def test_an_unkeyed_session_from_the_account_folder_teaches_nothing(
        enforce_enrolment, tmp_path, folder):
    """The door is unchanged: a message with no key is refused, and its
    claimed transcript path is never trusted."""
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.set_launch_accounts_enabled(True)
    d.set_launch_accounts([_acc(folder, status="current")])
    transcript = os.path.join(os.path.realpath(str(folder)), "projects",
                              "p", "s.jsonl")
    await d._handle_message({"event": "session_start", "session_id": "s-x",
                             "transcript_path": transcript})
    await d._handle_message({"event": "statusline", "session_id": "s-x",
                             "data": {"session_id": "s-x",
                                      "transcript_path": transcript,
                                      "rate_limits": {"five_hour": {
                                          "used_percentage": 5}}}})
    assert "s-x" not in d._session_states
    assert "s-x" not in d._session_metrics
    d._observe_account_readings({"working": [
        {"session_id": "s-x", "provider": "claude"}]})
    assert not d._launch_accounts_ready(d.launch_account_readings())[0]["ready"]


# --- attribution and readings on the daemon ----------------------------------


def test_rows_and_readings_are_kept_per_account(daemon, folder):
    d, _ = daemon
    _accounts_on(d, folder)
    _main_at(d, 30)
    _account_at(d, folder, 70)
    assert d._session_account("main-1") == "main"
    assert d._session_account("acc-1") == ACC_ID
    readings = d.launch_account_readings()
    assert readings["main"]["five_hour_pct"] == 30
    assert readings[ACC_ID]["five_hour_pct"] == 70
    # The strip's figure is Main's alone.
    assert [p["five_hour_pct"] for p in d.live_statusline_metrics()] == [30]


def test_observing_a_live_row_sets_seen_at_and_saves(daemon, folder):
    from dark_army_daemon import paths
    d, _ = daemon
    _accounts_on(d, folder, seen=False)
    d._account_ledger = None
    _account_at(d, folder, 20)
    d._observe_account_readings({"working": [
        {"session_id": "acc-1", "provider": "claude"}]})
    assert d._account_ledger[ACC_ID]["seen_at"]
    saved = json.loads(paths.ACCOUNT_READINGS_PATH.read_text())
    assert saved[ACC_ID]["reading"]["five_hour_pct"] == 20


def test_mains_reading_is_remembered_with_no_accounts(daemon, tmp_path):
    d, _ = daemon
    _main_at(d, 60)
    d._observe_account_readings({"working": [
        {"session_id": "main-1", "provider": "claude"}]})
    later = BobDaemon(sessions_path=tmp_path / "later.json")
    later._observe_account_readings({})
    assert later.launch_account_readings()["main"]["five_hour_pct"] == 60
    assert later._goal_window_reading()[0] == 60


def test_set_launch_accounts_normalises_and_resets_a_vanished_pin(daemon, folder):
    d, _ = daemon
    _accounts_on(d, folder, choice=ACC_ID)
    assert d.launch_account_choice == ACC_ID
    d.set_launch_accounts([])
    assert d.launch_account_choice == "main"
    d.set_launch_account_choice("nonsense!")
    assert d.launch_account_choice == "auto"


def _row_for(d, sid, transcript):
    d._session_states[sid] = {"state": "idle", "last_event": 0,
                              "transcript_path": transcript}
    stub = {"session_id": sid, "project": "proj", "state": "idle",
            "subagents": 0, "subagent_ids": [], "_category": "sleeping"}
    return d._enrich_agent_stubs([stub])["sleeping"][0]


def test_an_unregistered_folder_is_labelled_other_even_with_none_registered(
        tmp_path):
    """A session hand-run under another CLAUDE_CONFIG_DIR is kept out of
    Main's chips, signals and goal gate, as the strip already keeps it out."""
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    elsewhere = str(tmp_path / "hand-run" / "projects" / "p" / "s.jsonl")
    assert _row_for(d, "s-other", elsewhere)["account"] == la.OTHER_LABEL
    main = os.path.expanduser("~/.claude/projects/p/m.jsonl")
    assert "account" not in _row_for(d, "s-main", main)
    assert "account" not in _row_for(d, "s-unknown", "")


def test_a_registered_account_row_carries_its_label(tmp_path, folder):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.set_launch_accounts([_acc(folder, status="current")])
    path = os.path.join(os.path.realpath(str(folder)), "projects", "p", "s.jsonl")
    assert _row_for(d, "s-work", path)["account"] == "Work"


def test_the_account_memo_hits_with_no_accounts_registered(tmp_path, monkeypatch):
    """A session costs one attribution, not one per ask, even with none
    registered — the memo is keyed on the list itself, not a fresh copy."""
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    calls = []
    real = la.attribute

    def counting(path, accounts, *a, **kw):
        calls.append(path)
        return real(path, accounts, *a, **kw)

    monkeypatch.setattr(la, "attribute", counting)
    d._session_states["s1"] = {"state": "idle", "last_event": 0,
                               "transcript_path": str(tmp_path / "x.jsonl")}
    first = d._session_account("s1")
    for _ in range(3):
        assert d._session_account("s1") == first
    assert len(calls) == 1
    d.set_launch_accounts([])           # a new list judges afresh, once
    d._session_account("s1")
    d._session_account("s1")
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_sign_in_is_refused_while_a_card_is_starting_in_that_project(
        daemon, folder, tmp_path, monkeypatch):
    """The sign-in is an ad-hoc launch: a card binding in the chosen project
    holds it off in words, so binding by elimination cannot mix the two."""
    from dark_army_daemon import enrollment
    d, _ = daemon
    _accounts_on(d, folder)
    roots = _enrolled(monkeypatch, tmp_path, "proj")
    monkeypatch.setattr(enrollment, "enrolled_label",
                        lambda root: "proj" if root in roots else "")
    opened = []
    _record_spawns(monkeypatch, opened)

    async def cards(*_a, **_kw):
        return [{"id": "c1", "project": "proj", "link_state": "dispatching",
                 "dispatched_at": time.time()}]

    monkeypatch.setattr(d, "_board_call", cards)
    ok, detail = await d.open_account_login(ACC_ID)
    assert not ok and detail == dispatch.PROJECT_BUSY_REFUSAL
    assert opened == [] and d._adhoc_launches == {}
    # Refused, so the cooldown was not spent: the next press may try again.
    assert ACC_ID not in getattr(d, "_account_login_at", {})


@pytest.mark.asyncio
async def test_a_sign_in_holds_its_project_against_a_card_start(
        daemon, folder, tmp_path, monkeypatch):
    """A sign-in that opened records an ad-hoc launch from its receipt, so a
    card started in that project meanwhile is held, not bound to it."""
    from dark_army_daemon import enrollment
    d, _ = daemon
    _accounts_on(d, folder)
    roots = _enrolled(monkeypatch, tmp_path, "proj")
    monkeypatch.setattr(enrollment, "enrolled_label",
                        lambda root: "proj" if root in roots else "")
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, _ = await d.open_account_login(ACC_ID)
    assert ok
    [entry] = d._adhoc_launches.values()
    assert entry["project"] == "proj" and entry["root"] == roots[0]
    assert entry["pid"] == 4242 and entry["handle"] == ""
    in_flight = d._launch_inflight([])
    assert any(e.get("project") == "proj" for e in in_flight)
    ok, detail = dispatch.adhoc_guard(
        root=roots[0], project="proj", roots=set(roots), in_flight=in_flight,
        tool="claude", now=time.time())
    assert not ok and detail == dispatch.PROJECT_BUSY_REFUSAL


# --- two thresholds and the phone-safe section (account hand-off) ------------


def test_the_seven_day_default_is_its_own_number():
    assert la.SEVEN_DAY_SWAP_AT_PERCENT == 97.0
    assert la.FIVE_HOUR_CHOICES == (80, 85, 90, 95)
    assert la.SEVEN_DAY_CHOICES == (90, 93, 95, 97, 99)


def test_near_limit_with_a_seven_day_ceiling_judges_each_window_alone():
    now = 1000.0
    read = {"five_hour_pct": 10, "seven_day_pct": 97}
    assert la.near_limit(read, 90, now, seven_day_ceiling=97) is True
    assert la.near_limit({"five_hour_pct": 10, "seven_day_pct": 96}, 90, now,
                         seven_day_ceiling=97) is False
    assert la.near_limit({"five_hour_pct": 91, "seven_day_pct": 1}, 90, now,
                         seven_day_ceiling=97) is True
    # Without it, one ceiling judges both windows exactly as before.
    assert la.near_limit({"five_hour_pct": 10, "seven_day_pct": 91}, 90, now) is True


def test_choose_moves_off_main_at_the_seven_day_limit_with_a_low_five_hour():
    accounts = [_ready()]
    readings = {"main": {"five_hour_pct": 10, "seven_day_pct": 97},
                ACC_ID: {"five_hour_pct": 5, "seven_day_pct": 5}}
    chosen, reason = la.choose(accounts, readings, enabled=True, choice="auto",
                               ceiling=90, seven_day_ceiling=97, now=1000.0)
    assert chosen["id"] == ACC_ID and "Main near its limit" in reason
    chosen, _ = la.choose(accounts, {"main": {"five_hour_pct": 10,
                                              "seven_day_pct": 96}},
                          enabled=True, choice="auto", ceiling=90,
                          seven_day_ceiling=97, now=1000.0)
    assert chosen["id"] == "main"


@pytest.mark.parametrize("value", [91, True])
def test_normalise_threshold_rejects_what_is_not_a_listed_int(value):
    assert la.normalise_threshold(value, la.FIVE_HOUR_CHOICES, 90) == 90


def test_normalise_threshold_keeps_a_listed_value():
    assert la.normalise_threshold(85, la.FIVE_HOUR_CHOICES, 90) == 85
    assert la.normalise_threshold(99, la.SEVEN_DAY_CHOICES, 97) == 99


def _section(accounts=None, readings=None, **over):
    accounts = [dict(_ready(), managed=True, status="current",
                     remote_control=True)] if accounts is None else accounts
    readings = readings if readings is not None else {
        "main": {"five_hour_pct": 82, "seven_day_pct": 41},
        ACC_ID: {"five_hour_pct": 91, "seven_day_pct": 70}}
    args = dict(enabled=True, choice="auto", five=90, seven=97,
                handoff_enabled=True, sessions_by_account={"main": 3},
                handing_off_by_account={ACC_ID: 1}, now=1000.0)
    args.update(over)
    return la.accounts_section(accounts, readings, **args)


def test_the_section_never_carries_a_folder_or_an_account_internal():
    text = json.dumps(_section())
    for banned in ("config_dir", "managed", "status", "remote_control", "/x/"):
        assert banned not in text


def test_the_section_leads_with_main_and_marks_the_next_account():
    section = _section()
    assert [a["id"] for a in section["accounts"]] == ["main", ACC_ID]
    assert section["accounts"][0]["next"] is True
    assert section["accounts"][1]["next"] is False
    assert section["five_hour_percent"] == 90
    assert section["seven_day_percent"] == 97
    assert section["five_hour_choices"] == [80, 85, 90, 95]
    assert section["handoff_enabled"] is True
    assert section["accounts"][0]["sessions_line"] == "3 sessions · starts next"


def test_the_section_badges_and_sentences():
    main, work = _section()["accounts"]
    assert main["badge"] == "ready" and main["reading_line"] == "5h 82% · 7d 41%"
    assert work["badge"] == "handing_off"
    assert work["sessions_line"] == "no sessions · handing off 1"
    near = _section(handing_off_by_account={})["accounts"][1]
    assert near["badge"] == "near" and near["near_limit"] is True
    waiting = _section(accounts=[_ready(ready=False)], readings={})["accounts"][1]
    assert waiting["badge"] == "waiting" and waiting["five_hour_pct"] is None
    assert waiting["reading_line"] == "5h — · 7d —"


def test_the_next_mark_follows_choose():
    readings = {"main": {"five_hour_pct": 95, "seven_day_pct": 1},
                ACC_ID: {"five_hour_pct": 5, "seven_day_pct": 5}}
    section = _section(readings=readings, handing_off_by_account={})
    assert [a["next"] for a in section["accounts"]] == [False, True]


# --- Helpers use (docs/launch-accounts.md, *Helpers on another account*) ----


def _helper(**over):
    args = dict(enabled=True, choice=ACC_ID, ceiling=90.0,
                seven_day_ceiling=97.0, now=1000.0)
    args.update(over)
    accounts = args.pop("accounts", [_ready()])
    readings = args.pop("readings", {})
    return la.choose_helper(accounts, readings, **args)


def test_choose_helper_off_and_main_are_main():
    assert _helper(enabled=False) == (la.main_account(), "off")
    assert _helper(choice="main") == (la.main_account(), "main chosen")
    assert _helper(choice="auto")[1] == "main chosen"


def test_choose_helper_gone_id_reads_main():
    assert _helper(choice="deadbeef")[1] == "main chosen"


def test_choose_helper_not_ready_falls_back():
    acc, why = _helper(accounts=[_ready(ready=False)])
    assert acc["id"] == "main" and why == "not_ready"


def test_choose_helper_near_either_limit_falls_back_unlike_a_pinned_launch():
    acc, why = _helper(readings={ACC_ID: {"five_hour_pct": 95}})
    assert acc["id"] == "main" and why == "near_limit"
    acc, why = _helper(readings={ACC_ID: {"seven_day_pct": 98}})
    assert acc["id"] == "main" and why == "near_limit"


def test_choose_helper_a_passed_reset_or_unknown_reading_is_room():
    passed = {ACC_ID: {"five_hour_pct": 99, "five_hour_resets_at": 500.0}}
    assert _helper(readings=passed)[0]["id"] == ACC_ID
    assert _helper(readings={})[1] == "ready"


def test_normalise_helper_choice():
    accounts = [_ready()]
    assert la.normalise_helper_choice("auto", accounts) == "main"
    assert la.normalise_helper_choice("junk", accounts) == "main"
    assert la.normalise_helper_choice(None, accounts) == "main"
    assert la.normalise_helper_choice(ACC2_ID, accounts) == "main"
    assert la.normalise_helper_choice(ACC_ID, accounts) == ACC_ID


def test_helper_decision_holds_five_keys_and_no_path():
    got = la.helper_decision(_ready(), "ready", ACC_ID, now=5.0)
    assert set(got) == {"version", "choice", "account", "reason", "decided_at"}
    assert "/" not in json.dumps(got)
    assert got["account"] == ACC_ID and got["decided_at"] == 5.0


def test_save_helper_decision_is_atomic_0600_and_clear_is_forgiving(tmp_path):
    path = tmp_path / "helper-account.json"
    assert la.save_helper_decision({"version": 1}, path) is True
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text()) == {"version": 1}
    la.clear_helper_decision(path)
    la.clear_helper_decision(path)
    assert not path.exists()
    assert la.save_helper_decision({"x": object()}, path) is False


def test_helper_line_wording():
    assert la.helper_line({"handoffs": 0}) == ""
    assert la.helper_line(None) == ""
    assert la.helper_line({"handoffs": 1}) == "Helpers today: 1 hand-off"
    assert la.helper_line({"handoffs": 3}) == "Helpers today: 3 hand-offs"
    assert la.helper_line({"handoffs": 3, "fallbacks": 1}) == (
        "Helpers today: 3 hand-offs, 1 of them a fallback")


def test_the_sessions_line_suffix_appears_only_with_helper_handoffs():
    base = _section()["accounts"][1]["sessions_line"]
    none = _section(helpers_by_account={ACC_ID: {"handoffs": 0}})
    assert none["accounts"][1]["sessions_line"] == base
    one = _section(helpers_by_account={ACC_ID: {"handoffs": 1}})
    assert one["accounts"][1]["sessions_line"] == base + " · 1 helper hand-off today"
    two = _section(helpers_by_account={ACC_ID: {"handoffs": 2}})
    assert two["accounts"][1]["sessions_line"].endswith(" · 2 helper hand-offs today")


def test_save_helper_decision_survives_concurrent_writers(tmp_path):
    """The limits worker and a Settings press write the decision at once:
    each thread has its own temp file, so the result is always whole JSON."""
    import json as _json
    import threading as _threading

    from dark_army_daemon import launch_accounts as la

    target = tmp_path / "helper-account.json"
    results = []

    def write(n):
        for i in range(50):
            results.append(la.save_helper_decision(
                la.helper_decision({"id": f"acc{n}"}, "ready", f"acc{n}",
                                   now=1000.0 + i), path=target))

    threads = [_threading.Thread(target=write, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(results)
    data = _json.loads(target.read_text())
    assert data["account"] == data["choice"]
    assert not list(tmp_path.glob(".helper-account.json.*.tmp"))


@pytest.mark.asyncio
async def test_a_refine_of_a_missing_card_refuses_in_words(daemon):
    d, _store = daemon
    ok, detail = await d._refine_card_locked("no-such-card")
    assert not ok and "no such card" in detail
