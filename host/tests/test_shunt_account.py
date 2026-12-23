"""Helpers use: the shunt wrappers run the helper on another registered
account (`docs/launch-accounts.md`, *Helpers on another account*).

Every case runs the real wrappers as subprocesses against the stub CLIs of
`test_shunt_wrappers.py`, under a temp `HOME` holding a `preferences.json`
(the switch, the choice and the folder by id) and Dark Army's decision file.
The stub records `CLAUDE*` variables, so the env the helper was given is
read straight off its log.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from dark_army_daemon import launch_accounts, work_record
from tests.test_shunt_wrappers import (  # noqa: F401  (stubs is a fixture)
    BULK, CHECK, RESEARCH, WRITE, _calls, _ledger_lines, _run, stubs)

ACCOUNT = "a1b2c3d4"
OTHER = "b2c3d4e5"
SCOUT = "scout/2026-12-17-x/research"


def _state(stubs):
    folder = stubs["home"] / ".dark-army"
    folder.mkdir(exist_ok=True)
    return folder


def _folder(stubs, name="acct-second"):
    folder = stubs["home"] / name
    folder.mkdir(exist_ok=True)
    return folder


def _prefs(stubs, *, enabled=True, choice=ACCOUNT, folder="default",
           extra=None):
    state = _state(stubs)
    if folder == "default":
        folder = str(_folder(stubs))
    accounts = [{"id": ACCOUNT, "label": "Work", "config_dir": folder,
                 "managed": True}]
    if extra:
        accounts.append(extra)
    (state / "preferences.json").write_text(json.dumps({
        "launch_accounts_enabled": enabled, "launch_accounts": accounts,
        "helper_account_choice": choice}))


def _decision(stubs, *, account=ACCOUNT, reason="ready", choice=ACCOUNT,
              age=0.0, raw=None):
    path = _state(stubs) / "helper-account.json"
    if raw is not None:
        path.write_text(raw)
        return
    path.write_text(json.dumps({
        "version": 1, "choice": choice, "account": account, "reason": reason,
        "decided_at": time.time() - age}))


def _invoke(stubs, which, env=None, provider=None):
    n = len(_calls(stubs))
    if which == "bulk":
        proc = _run(stubs, BULK, "--question", "where is x", "big.py",
                    env=env, provider=provider)
    elif which == "write":
        proc = _run(stubs, WRITE, "--spec", "two tests", "--reference",
                    "ref_test.py", "--out", "out%d_test.py" % n,
                    env=env, provider=provider)
    else:
        research = stubs["project"] / SCOUT
        research.mkdir(parents=True, exist_ok=True)
        (research / "brief.md").write_text("Where is the limit decided?\n")
        proc = _run(stubs, RESEARCH, "--brief", SCOUT + "/brief.md",
                    "--folder", SCOUT, env=env, provider=provider)
    assert proc.returncode == 0, proc.stderr
    return _calls(stubs)[-1]["env"], _ledger_lines(stubs)[-1]


def _strip(record):
    return {k: v for k, v in record.items()
            if k not in ("delegation_id", "at", "seconds", "files")}


WRAPPERS = ["bulk", "write", "research"]


@pytest.mark.parametrize("which", WRAPPERS)
def test_off_means_off_byte_for_byte(stubs, which):
    base_env, base_rec = _invoke(stubs, which)
    n = len(_calls(stubs))
    cases = {
        "switch off": dict(enabled=False),
        "choice main": dict(choice="main"),
    }
    for _name, kwargs in cases.items():
        _prefs(stubs, **kwargs)
        _decision(stubs)
        env, rec = _invoke(stubs, which)
        assert env == base_env
        assert "account" not in rec and "account_fallback" not in rec
        assert _strip(rec) == _strip(base_rec)


@pytest.mark.parametrize("which", WRAPPERS)
def test_a_ready_account_runs_the_helper_there(stubs, which):
    _prefs(stubs)
    _decision(stubs)
    env, rec = _invoke(stubs, which)
    assert env["CLAUDE_CONFIG_DIR"] == os.path.realpath(stubs["home"] / "acct-second")
    assert rec["account"] == ACCOUNT
    assert "account_fallback" not in rec


@pytest.mark.parametrize("name,decision,reason", [
    ("not ready", dict(account="main", reason="not_ready"), "not_ready"),
    ("near limit", dict(account="main", reason="near_limit"), "near_limit"),
    ("stale", dict(age=121), "no_decision"),
    ("other choice", dict(choice=OTHER), "no_decision"),
    ("malformed", dict(raw="{not json"), "no_decision"),
    ("future", dict(age=-3600), "no_decision"),
])
def test_a_decision_that_is_not_a_go_falls_back(stubs, name, decision, reason):
    base_env, _ = _invoke(stubs, "bulk")
    _prefs(stubs)
    _decision(stubs, **decision)
    env, rec = _invoke(stubs, "bulk")
    assert env == base_env
    assert rec["account"] == "main"
    assert rec["account_fallback"] == reason


def test_no_decision_file_falls_back(stubs):
    base_env, _ = _invoke(stubs, "bulk")
    _prefs(stubs)
    env, rec = _invoke(stubs, "bulk")
    assert env == base_env
    assert rec["account_fallback"] == "no_decision"


@pytest.mark.parametrize("where", ["gone", "claude", "state", "home"])
def test_a_folder_that_is_gone_or_forbidden_falls_back(stubs, where):
    base_env, _ = _invoke(stubs, "bulk")
    folder = {"gone": str(stubs["home"] / "nowhere"),
              "claude": str(_state(stubs).parent / ".claude"),
              "state": str(_state(stubs) / "sub"),
              "home": str(stubs["home"])}[where]
    if where in ("claude", "state"):
        os.makedirs(folder, exist_ok=True)
    _prefs(stubs, folder=folder)
    _decision(stubs)
    env, rec = _invoke(stubs, "bulk")
    assert env == base_env
    assert rec["account_fallback"] == "folder_missing"


def test_a_lead_on_another_account_keeps_it_and_the_ledger_says_so(stubs):
    lead = _folder(stubs, "acct-lead")
    _prefs(stubs, extra={"id": OTHER, "label": "Lead", "config_dir": str(lead),
                         "managed": True})
    _decision(stubs, age=500)
    env, rec = _invoke(stubs, "bulk", env={"CLAUDE_CONFIG_DIR": str(lead)})
    assert env["CLAUDE_CONFIG_DIR"] == str(lead)
    assert rec["account"] == OTHER
    assert rec["account_fallback"] == "no_decision"


@pytest.mark.parametrize("provider", ["codex", "grok"])
def test_codex_and_grok_never_move(stubs, provider):
    base_env, _ = _invoke(stubs, "bulk", provider=provider)
    _prefs(stubs)
    _decision(stubs)
    env, rec = _invoke(stubs, "bulk", provider=provider)
    assert env == base_env
    assert "account" not in rec and "account_fallback" not in rec


def test_research_signal_path_writes_the_account_fields(stubs):
    _prefs(stubs)
    _decision(stubs)
    research = stubs["project"] / SCOUT
    research.mkdir(parents=True)
    (research / "brief.md").write_text("Where?\n")
    environ = {k: v for k, v in os.environ.items()
               if not k.startswith(("CLAUDE", "GROK", "CODEX", "BOB_"))}
    environ.update({
        "PATH": os.pathsep.join([str(stubs["bin"]),
                                 str(Path(sys.executable).parent),
                                 "/usr/bin", "/bin"]),
        "HOME": str(stubs["home"]), "STUB_LOG": str(stubs["log"]),
        "BOB_SHUNT_PROVIDER": "claude", "STUB_SLEEP": "300"})
    wrapper = subprocess.Popen(
        [sys.executable, str(RESEARCH), "--brief", SCOUT + "/brief.md",
         "--folder", SCOUT], cwd=str(stubs["project"]), env=environ,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.time() + 60
        while time.time() < deadline and not _calls(stubs):
            time.sleep(0.05)
        wrapper.send_signal(signal.SIGTERM)
        wrapper.communicate(timeout=60)
    finally:
        if wrapper.poll() is None:
            wrapper.kill()
    (rec,) = _ledger_lines(stubs)
    assert rec["ok"] is False
    assert rec["account"] == ACCOUNT


def test_the_wrapper_reads_no_folder_content(stubs):
    folder = _folder(stubs)
    (folder / ".claude.json").write_text("SECRET")
    (folder / ".credentials.json").write_text("SECRET")
    _prefs(stubs)
    _decision(stubs)
    _invoke(stubs, "bulk")
    assert (folder / ".claude.json").read_text() == "SECRET"


def test_success_criterion_helper_charged_to_the_account_while_the_lead_stays(
        stubs, monkeypatch):
    """Helpers use on a registered account: the stub's env carries that
    account's folder, the ledger says so, the Accounts page counts one
    hand-off for it and none for Main, and the lead's own environment is
    untouched (the session id is stripped as `worker_env` always did)."""
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    _prefs(stubs)
    _decision(stubs)
    env, rec = _invoke(stubs, "bulk", env={"CLAUDE_CODE_SESSION_ID": "lead-1"})
    assert env["CLAUDE_CONFIG_DIR"] == os.path.realpath(stubs["home"] / "acct-second")
    assert "CLAUDE_CODE_SESSION_ID" not in env
    assert rec["account"] == ACCOUNT and rec["session_id"] == "lead-1"
    assert "CLAUDE_CONFIG_DIR" not in os.environ
    midnight = time.time() - 3600
    tally = work_record.helper_tally_since(
        str(stubs["home"] / ".dark-army" / "shunt"), midnight)
    assert launch_accounts.helper_line(tally.get(ACCOUNT)) == "Helpers today: 1 hand-off"
    assert launch_accounts.helper_line(tally.get("main")) == ""
