# host/tests/test_poll_audit.py
"""`tools/poll_audit.py`: poll turns counted in card-run transcripts.

Synthetic transcripts under `tmp_path`, laid out the way Claude Code writes
them (`<root>/<encoded checkout>--worktrees-card-<id>/<session>.jsonl`, a
subagent under `<session>/subagents/agent-<id>.jsonl` beside its
`.meta.json`), and Codex rollouts under a fake `--codex-root`. Nothing here
reads `~`.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
from pathlib import Path

import pytest

from dark_army_daemon import background_watch

TOOL = Path(__file__).resolve().parents[2] / "tools" / "poll_audit.py"
CHECKOUT = "/fake/check.out"
SINCE = dt.date(2026, 11, 1)


@pytest.fixture(scope="module")
def audit():
    spec = importlib.util.spec_from_file_location("poll_audit_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- record builders ---------------------------------------------------------

def bash(tid, command):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": command}}]}}


def tool(tid, name, **params):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": tid, "name": name, "input": params}]}}


def result(tid, text):
    return {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": tid, "content": text}]}}


def launch(tid, task, path):
    return result(tid, f"Command running in background with ID: {task}. "
                       f"Output is being written to: {path}")


def notice(task):
    return {"type": "user", "message": {"content":
            f"<task-notification>\n<task-id>{task}</task-id>\n</task-notification>"}}


def write(path: Path, records) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def card_folder(root: Path, card: str) -> Path:
    return root / (CHECKOUT.replace("/", "-").replace(".", "-") + f"--worktrees-card-{card}")


def scan(audit, tmp_path, records, role="main"):
    return audit.scan_claude(write(tmp_path / "t.jsonl", records), "card-x", role)


# --- sleep-then-check --------------------------------------------------------

@pytest.mark.parametrize("command, polls, waits", [
    ("sleep 30; tail -5 log", 1, 0),
    ("cd x && sleep 5 && cat y", 1, 0),
    ("until grep -q done f; do sleep 5; done", 0, 1),
    ("sleep 5", 0, 0),
    ('for i in $(seq 1 30); do [ -s "$F" ] && break; sleep 5; done; cat "$F"', 0, 1),
])
def test_sleep_then_check(audit, tmp_path, command, polls, waits):
    run = scan(audit, tmp_path, [bash("a", command)])
    assert run["by_category"]["sleep_then_check"] == polls
    assert run["poll_turns"] == polls
    assert run["inshell_waits"] == waits
    assert run["shell_calls"] == 1


# --- early peek ----------------------------------------------------------------

def test_reads_of_a_background_output_count_until_its_notice(audit, tmp_path):
    out = "/private/tmp/claude-501/x/tasks/b1.output"
    run = scan(audit, tmp_path, [
        bash("a", "pytest -q"), launch("a", "b1", out),
        bash("b", f"tail -5 {out}"),
        bash("c", f"cat {out} | grep -c passed"),
        notice("b1"),
        bash("d", f"tail -20 {out}"),
    ])
    assert run["by_category"]["early_peek"] == 2
    assert run["poll_turns"] == 2


def test_an_in_shell_wait_on_a_background_output_is_not_a_peek(audit, tmp_path):
    out = "/tmp/t/tasks/b4.output"
    run = scan(audit, tmp_path, [
        bash("a", "pytest -q"), launch("a", "b4", out),
        bash("b", f"until grep -q passed {out}; do sleep 5; done; tail {out}"),
        notice("b4"),
    ])
    assert run["by_category"]["early_peek"] == 0
    assert run["poll_turns"] == 0
    assert run["inshell_waits"] == 1


def test_a_notice_delivered_mid_turn_as_an_attachment_closes_the_task(audit, tmp_path):
    out = "/tmp/t/tasks/b2.output"
    attachment = {"type": "attachment", "attachment": {
        "type": "queued_command", "prompt": "<task-notification>\n<task-id>b2</task-id>"}}
    run = scan(audit, tmp_path, [
        bash("a", "make"), launch("a", "b2", out), attachment,
        bash("b", f"tail {out}"),
    ])
    assert run["poll_turns"] == 0


def test_a_task_output_call_naming_a_pending_task_is_a_peek(audit, tmp_path):
    run = scan(audit, tmp_path, [
        bash("a", "make"), launch("a", "b3", "/tmp/t/tasks/b3.output"),
        tool("b", "BashOutput", bash_id="b3"),
        tool("c", "TaskOutput", task_id="other"),
    ])
    assert run["by_category"]["early_peek"] == 1
    assert run["shell_calls"] == 1


# --- timeout rerun -------------------------------------------------------------

def test_a_timed_out_command_rerun_two_calls_later_counts_once(audit, tmp_path):
    run = scan(audit, tmp_path, [
        bash("a", "pytest  -q"), result("a", "Command timed out after 2m 0.0s"),
        bash("b", "git status"),
        bash("c", "pytest -q"),
    ])
    assert run["by_category"]["timeout_rerun"] == 1


def test_a_rerun_five_calls_later_is_not_a_timeout_rerun(audit, tmp_path):
    records = [bash("a", "pytest -q"), result("a", "Command timed out after 2m")]
    records += [bash(f"x{i}", f"echo {i}") for i in range(4)]
    records.append(bash("z", "pytest -q"))
    run = scan(audit, tmp_path, records)
    assert run["by_category"]["timeout_rerun"] == 0


def test_a_tool_use_written_twice_counts_once(audit, tmp_path):
    run = scan(audit, tmp_path, [bash("a", "sleep 3; ls"), bash("a", "sleep 3; ls")])
    assert run["shell_calls"] == 1
    assert run["poll_turns"] == 1


# --- finding transcripts -----------------------------------------------------

def test_subagent_role_comes_from_its_meta_and_a_broken_meta_is_unknown(audit, tmp_path):
    folder = card_folder(tmp_path, "c1")
    write(folder / "s1.jsonl", [bash("a", "ls")])
    write(folder / "s1" / "subagents" / "agent-x.jsonl", [bash("b", "ls")])
    (folder / "s1" / "subagents" / "agent-x.meta.json").write_text(
        json.dumps({"agentType": "bc-implementer"}))
    write(folder / "s1" / "subagents" / "agent-y.jsonl", [bash("c", "ls")])
    (folder / "s1" / "subagents" / "agent-y.meta.json").write_text("{not json")
    write(folder / "s1" / "subagents" / "agent-z.jsonl", [bash("d", "ls")])
    found = sorted((p.name, role) for p, _, role in
                   audit.claude_transcripts(CHECKOUT, tmp_path, 0))
    assert found == [("agent-x.jsonl", "bc-implementer"), ("agent-y.jsonl", "?"),
                     ("agent-z.jsonl", "?"), ("s1.jsonl", "main")]


def test_other_folders_and_old_transcripts_are_ignored(audit, tmp_path):
    folder = card_folder(tmp_path, "c2")
    write(folder / "new.jsonl", [bash("a", "ls")])
    old = write(folder / "old.jsonl", [bash("b", "ls")])
    stamp = dt.datetime(2026, 10, 1).timestamp()
    os.utime(old, (stamp, stamp))
    write(tmp_path / (CHECKOUT.replace("/", "-").replace(".", "-")) / "main.jsonl",
          [bash("c", "ls")])
    write(tmp_path / "-elsewhere--worktrees-card-c3" / "x.jsonl", [bash("d", "ls")])
    cutoff = dt.datetime.combine(SINCE, dt.time()).timestamp()
    found = [p.name for p, _, _ in audit.claude_transcripts(CHECKOUT, tmp_path, cutoff)]
    assert found == ["new.jsonl"]


# --- the verdict --------------------------------------------------------------

def test_verdict_boundaries(audit):
    assert audit.verdict(19, 100, 50, 19) == "VERDICT: NOT PROVEN (too few runs: 19)"
    assert audit.verdict(20, 100, 3, 0) == "VERDICT: PROVEN"
    assert audit.verdict(20, 1000, 29, 1) == "VERDICT: NOT PROVEN"
    assert audit.verdict(20, 1000, 10, 2) == "VERDICT: PROVEN"


# --- Codex ---------------------------------------------------------------------

def rollout(cwd, commands):
    records = [{"type": "session_meta", "payload": {"cwd": cwd}}]
    for i, command in enumerate(commands):
        records.append({"type": "response_item", "payload": {
            "type": "function_call", "name": "shell", "call_id": f"c{i}",
            "arguments": json.dumps({"command": ["bash", "-lc", command]})}})
    return records


def test_a_missing_codex_root_is_zero_runs(audit, tmp_path):
    result = audit.audit(CHECKOUT, tmp_path / "claude", tmp_path / "nope", SINCE)
    assert result["codex"]["runs"] == 0
    assert audit.main(["--checkout", CHECKOUT, "--claude-root", str(tmp_path / "claude"),
                       "--codex-root", str(tmp_path / "nope")]) == 0


def test_codex_repeat_status_reads_in_a_card_folder(audit, tmp_path):
    codex = tmp_path / "codex" / "2026" / "12" / "01"
    write(codex / "rollout-a.jsonl",
          rollout(CHECKOUT + "/.worktrees/card-c9", ["tail -5 log", "tail  -5 log", "ls"]))
    write(codex / "rollout-b.jsonl",
          rollout("/somewhere/else", ["tail -5 log", "tail -5 log"]))
    result = audit.audit(CHECKOUT, tmp_path / "claude", tmp_path / "codex", SINCE)
    assert result["codex"]["runs"] == 1
    assert result["codex"]["by_category"]["repeat_status_read"] == 1
    assert result["codex"]["shell_calls"] == 3


# --- the pins ------------------------------------------------------------------

def test_patterns_match_background_watch(audit):
    assert audit.LAUNCH.pattern == background_watch.LAUNCH.pattern
    assert audit.NOTIFIED.pattern == background_watch.NOTIFIED.pattern


def test_json_verdict_equals_the_printed_last_line(audit, tmp_path, capsys):
    for i in range(20):
        write(card_folder(tmp_path / "claude", f"c{i}") / "s.jsonl",
              [bash(f"a{i}", "sleep 2; tail log"), bash(f"b{i}", "ls")])
    out = tmp_path / "out.json"
    assert audit.main(["--checkout", CHECKOUT, "--claude-root", str(tmp_path / "claude"),
                       "--codex-root", str(tmp_path / "nope"), "--since", "2026-01-01",
                       "--json", str(out)]) == 0
    printed = capsys.readouterr().out.strip().splitlines()[-1]
    data = json.loads(out.read_text())
    assert data["verdict"] == printed == "VERDICT: PROVEN"
    assert data["claude"]["runs"] == 20
