"""The three account dials on both phone doors, and the `accounts` section's
privacy (plans/2026-12-13-account-switch-handoff.md).

`set_launch_account_choice`, `set_account_thresholds` and
`set_account_handoff` are handed to the menu-bar app through
`request_preference` and nothing else; a value off the closed sets is a 400,
never clamped; the paired bot is refused all three; and the section both
doors carry names accounts by id and label only."""
import asyncio
import json

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import devices
from dark_army_daemon import launch_accounts as la
from dark_army_daemon.api_server import ApiServer

VERBS = ("set_launch_account_choice", "set_account_thresholds",
         "set_account_handoff")


class _Daemon:
    def __init__(self, answer=(True, "asked the Mac to change that")):
        self.answer = answer
        self.asked = []

    def request_preference(self, key, value):
        self.asked.append((key, value))
        return self.answer


def _run(daemon, action, payload, device_id=""):
    srv = object.__new__(ApiServer)
    srv._daemon = daemon
    return asyncio.run(srv._lan_run(action, payload, device_id))


def test_each_verb_is_on_both_tuples_once_and_away_stays_inside_home():
    for verb in VERBS:
        assert ApiServer.LAN_ACTIONS.count(verb) == 1, verb
        assert ApiServer.REMOTE_ACTIONS.count(verb) == 1, verb
        assert verb in ApiServer.BOT_NEVER_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)


def test_the_preferences_are_on_the_phone_list():
    for key in ("launch_account_choice", "account_thresholds", "account_handoff_enabled"):
        assert key in daemon_mod.PHONE_PREFERENCES


@pytest.mark.parametrize("payload", [
    {}, {"choice": ""}, {"choice": "../x"}, {"choice": "AB12"},
    {"choice": "ab"}, {"choice": "main/"},
])
def test_a_bad_choice_is_a_400_and_asks_nobody(payload):
    daemon = _Daemon()
    status, _, _ = _run(daemon, "set_launch_account_choice", payload)
    assert status == 400 and daemon.asked == []


@pytest.mark.parametrize("choice", ["auto", "main", "ab12", "0123456789abcdef"])
def test_a_good_choice_is_handed_over_verbatim(choice):
    daemon = _Daemon()
    status, _, body = _run(daemon, "set_launch_account_choice",
                           {"choice": choice})
    assert status == 200 and json.loads(body)["ok"] is True
    assert daemon.asked == [("launch_account_choice", choice)]


@pytest.mark.parametrize("payload", [
    {}, {"five_hour": "91"}, {"five_hour": "ninety"}, {"five_hour": "-80"},
    {"seven_day": "95.0"}, {"seven_day": "80"}, {"five_hour": "99"},
    {"five_hour": "90", "seven_day": "100"},
    {"five_hour": "９０"}, {"five_hour": "090"}, {"five_hour": "9"},
])
def test_a_threshold_off_its_list_is_a_400_never_clamped(payload):
    daemon = _Daemon()
    status, _, _ = _run(daemon, "set_account_thresholds", payload)
    assert status == 400 and daemon.asked == []


def test_thresholds_are_handed_over_as_ints_one_or_both():
    daemon = _Daemon()
    assert _run(daemon, "set_account_thresholds", {"five_hour": "95"})[0] == 200
    assert _run(daemon, "set_account_thresholds",
                {"five_hour": "80", "seven_day": "99"})[0] == 200
    assert daemon.asked == [
        ("account_thresholds", {"five_hour": 95}),
        ("account_thresholds", {"five_hour": 80, "seven_day": 99})]


@pytest.mark.parametrize("payload", [{}, {"enabled": "yes"}, {"enabled": "1"},
                                     {"enabled": ""}])
def test_the_handoff_switch_400s_on_anything_but_on_or_off(payload):
    daemon = _Daemon()
    status, _, _ = _run(daemon, "set_account_handoff", payload)
    assert status == 400 and daemon.asked == []


@pytest.mark.parametrize("wire,want", [("on", True), ("off", False)])
def test_the_handoff_switch_hands_a_bool_over(wire, want):
    daemon = _Daemon()
    assert _run(daemon, "set_account_handoff", {"enabled": wire})[0] == 200
    assert daemon.asked == [("account_handoff_enabled", want)]


def test_a_refusal_is_a_409_in_the_daemons_words():
    daemon = _Daemon(answer=(False, daemon_mod.PREFERENCE_UNREACHABLE_REFUSAL))
    status, _, body = _run(daemon, "set_account_handoff", {"enabled": "on"})
    assert status == 409
    assert json.loads(body)["detail"] == daemon_mod.PREFERENCE_UNREACHABLE_REFUSAL


@pytest.mark.parametrize("verb,payload", [
    ("set_launch_account_choice", {"choice": "main"}),
    ("set_account_thresholds", {"five_hour": "90"}),
    ("set_account_handoff", {"enabled": "on"}),
])
def test_the_paired_bot_is_refused(monkeypatch, verb, payload):
    monkeypatch.setattr(devices, "is_bot", lambda device_id: True)
    daemon = _Daemon()
    status, _, body = _run(daemon, verb, payload, device_id="bot")
    assert status == 403
    assert json.loads(body)["detail"] == api_mod.BOT_NEVER_REFUSAL
    assert daemon.asked == []


def test_the_marker_is_on_the_pipeline_writable_set():
    daemon = daemon_mod.BobDaemon(headless=True)
    assert daemon._pipeline_writable()["accounts_writable"] is True


# ── the section the doors carry ─────────────────────────────────────────

HOME_PATH = "/Users/someone/.claude-work"


def _daemon_with_accounts():
    from dark_army_daemon.daemon import BobDaemon
    daemon = BobDaemon(headless=True)
    daemon.launch_accounts_enabled = True
    daemon.launch_accounts = [{
        "id": "ab12", "label": "Work", "config_dir": HOME_PATH,
        "managed": True, "status": "current"}]
    daemon.account_handoff_enabled = True
    daemon._account_ledger = {"ab12": {"seen_at": 1.0}}
    return daemon


def test_the_section_is_omittable_and_not_loopback_only():
    assert "accounts" in api_mod._OMITTABLE_SECTIONS
    assert "accounts" not in api_mod._LOOPBACK_ONLY_SECTIONS


def test_the_snapshot_names_accounts_but_never_a_folder_or_an_email():
    section = _daemon_with_accounts().accounts_snapshot()
    assert section["available"] is True and section["handoff_enabled"] is True
    assert [a["label"] for a in section["accounts"]] == ["Main", "Work"]
    state = {"accounts": section, "agents": {}}
    for text in (json.dumps(section), json.dumps(api_mod.phone_picture(state))):
        for banned in ("config_dir", "/.claude", HOME_PATH, "@", "managed"):
            assert banned not in text, banned


def test_a_daemon_with_the_switch_off_publishes_an_unavailable_section():
    from dark_army_daemon.daemon import BobDaemon
    section = BobDaemon(headless=True).accounts_snapshot()
    assert section["available"] is False and section["accounts"] == []


def test_the_snapshot_counts_sessions_by_account():
    daemon = _daemon_with_accounts()
    daemon._session_states["s1"] = {"transcript_path": HOME_PATH + "/projects/x/a.jsonl"}
    daemon._session_states["s2"] = {"transcript_path": ""}
    tiles = {t["id"]: t for t in daemon.accounts_snapshot()["accounts"]}
    assert tiles["ab12"]["sessions"] == 1 and tiles["main"]["sessions"] == 1


def test_the_defaults_are_the_documented_ones():
    from dark_army_daemon.daemon import BobDaemon
    daemon = BobDaemon(headless=True)
    assert daemon.launch_account_five_hour_percent == 90
    assert daemon.launch_account_seven_day_percent == 97
    assert daemon.account_handoff_enabled is False
    daemon.set_account_thresholds(95, 99)
    assert (daemon.launch_account_five_hour_percent,
            daemon.launch_account_seven_day_percent) == (95, 99)
    daemon.set_account_thresholds(91, "x")
    assert (daemon.launch_account_five_hour_percent,
            daemon.launch_account_seven_day_percent) == (
        int(la.SWAP_AT_PERCENT), int(la.SEVEN_DAY_SWAP_AT_PERCENT))
    daemon.set_account_handoff_enabled("yes")
    assert daemon.account_handoff_enabled is False
    daemon.set_account_handoff_enabled(True)
    assert daemon.account_handoff_enabled is True


# ── Helpers use: desk-only, and the decision names no folder ─────────────

def test_helpers_use_is_desk_only_and_the_decision_names_no_folder(tmp_path):
    assert "set_helper_account_choice" not in ApiServer.LAN_ACTIONS
    assert "set_helper_account_choice" not in ApiServer.REMOTE_ACTIONS
    daemon = _daemon_with_accounts()
    daemon.helper_account_choice = "ab12"
    daemon._account_ledger = {"ab12": {"seen_at": 1.0, "five_hour_pct": 10}}
    decision = daemon.helper_account_decision()
    path = tmp_path / "helper-account.json"
    assert la.save_helper_decision(decision, path)
    text = path.read_text()
    assert json.loads(text)["reason"] in ("ready", "not_ready", "near_limit")
    for banned in ("config_dir", "/.claude", "/Users", "@", HOME_PATH):
        assert banned not in text


def test_the_section_with_a_helper_tally_names_no_folder_or_email():
    daemon = _daemon_with_accounts()
    daemon.set_helper_tally({"ab12": {"handoffs": 2, "fallbacks": 1},
                             "main": {"handoffs": 1, "fallbacks": 1}})
    section = daemon.accounts_snapshot()
    lines = [a["sessions_line"] for a in section["accounts"]]
    assert any("2 helper hand-offs today" in line for line in lines)
    text = json.dumps(section)
    for banned in ("config_dir", "/.claude", "/Users", "@", HOME_PATH):
        assert banned not in text
