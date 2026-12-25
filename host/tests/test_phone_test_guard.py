"""`tools/phone_test_guard.py`: a direct phone test is answered with the queue.

The guard reads one PreToolUse payload and never runs what it reads. The
commands the instructions document are read out of the documents themselves,
so a changed document is judged too (`docs/machine-load.md`, *The phone's
simulator tests*).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GUARD = REPO / "tools/phone_test_guard.py"

_spec = importlib.util.spec_from_file_location("phone_test_guard", GUARD)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

RUN = "xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone"


def _payload(command, tool="Bash"):
    return {"hook_event_name": "PreToolUse", "tool_name": tool,
            "tool_input": {"command": command}}


def _reason(command, tool="Bash"):
    return guard.decide(_payload(command, tool))


REFUSED = {
    "plain": RUN,
    "after_cd": "cd ios && " + RUN,
    "after_newline": "cd ios\n" + RUN,
    "after_a_comment": "# it's the phone\n" + RUN,
    "continued_line": "xcodebuild \\\n  test -scheme BobPhone",
    "leading_variables": "A=1 B='two words' " + RUN,
    "after_a_substituted_variable": "S=$(pwd) " + RUN,
    "substitution_before_the_action":
        "xcodebuild -derivedDataPath $(pwd)/build test",
    "piped_into_tail": RUN + " 2>&1 | tail -20",
    "redirected_before_the_action": "xcodebuild >log.txt test",
    "action_last": "xcodebuild -project P -scheme S -quiet test",
    "xcrun": "xcrun " + RUN,
    "full_path": "/usr/bin/" + RUN,
    "inside_sh_c": "sh -c 'cd ios && " + RUN + "'",
    "inside_bash_lc": 'bash -lc "' + RUN + '"',
    "for_loop": "for i in 1 2; do " + RUN + "; done",
    "brackets": "(cd ios && " + RUN + ")",
    "substitution": "out=$(cd ios && " + RUN + ")",
    "quoted_substitution": 'echo "$(' + RUN + ')"',
    "backticks": "echo `" + RUN + "`",
    "timeout": "timeout 600 " + RUN,
    "nice": "nice -n 5 " + RUN,
    "env": "env -u HOME A=1 " + RUN,
    "nohup_time": "nohup time -p " + RUN,
    "low_priority":
        "bash .claude/skills/buildidea/low-priority.sh " + RUN,
    "without_building": "xcodebuild test-without-building -scheme BobPhone",
    "suite_lock_without_the_phone_label":
        "python3 tools/suite_lock.py -- sh -c 'cd ios && " + RUN + "'",
    "suite_lock_with_another_label":
        "python3 tools/suite_lock.py --label swift -- " + RUN,
    "gate_run_swift":
        "bash .claude/skills/buildidea/gate.sh run swift 1 -- " + RUN,
    "gate_simulator_boot":
        "bash .claude/skills/buildidea/gate.sh simulator-boot X -- " + RUN,
    "after_the_queue":
        "python3 tools/suite_lock.py --label phone -- true; " + RUN,
}


@pytest.mark.parametrize("command", list(REFUSED.values()), ids=list(REFUSED))
def test_a_direct_phone_test_is_refused_with_the_queues_command(command):
    reason = _reason(command)
    assert reason, command
    assert "gate.sh simulator --" in reason
    assert "suite_lock.py --label phone" in reason


def test_the_reason_says_first_that_this_is_no_ban_and_then_what_to_run():
    reason = _reason(RUN)
    places = [reason.index(text) for text in (
        "not a ban", "no approval", "gate.sh simulator-pick",
        "suite_lock.py --label phone", "phone_look_pictures.py",
        "docs/machine-load.md")]
    assert places == sorted(places)


def test_the_reason_names_the_short_command_for_a_few_tests():
    assert "gate.sh run phone-targeted <dispatch> -- <Class>" in guard.REASON


def test_the_monitor_tool_is_judged_like_the_shell():
    assert _reason(RUN, tool="Monitor")


def _spans(text):
    """Every fenced block and inline code span, inline ones on one line."""
    fence = re.compile(r"^```[a-z]*\n(.*?)^```", re.S | re.M)
    spans = fence.findall(text)
    for inline in re.findall(r"`([^`]+)`", fence.sub("", text)):
        spans.append(inline.replace("\n", " "))
    return spans


DOCUMENTS = ("docs/machine-load.md", ".claude/agents/bc-implementer.md",
             ".claude/agents/bc-verifier.md", "docs/images/SHOTS.md")


@pytest.mark.parametrize("rel", DOCUMENTS)
def test_every_documented_phone_command_passes(rel):
    text = (REPO / rel).read_text(encoding="utf-8")
    commands = [span for span in _spans(text) if "xcodebuild test -" in span]
    assert commands, rel
    for command in commands:
        filled = re.sub(r"<[^<>\n]*>", "X", command)
        assert _reason(filled) is None, filled


def test_the_queue_command_in_the_reason_passes_its_own_guard():
    commands = [line.strip() for line in _reason(RUN).splitlines()
                if line.strip().startswith("python3 tools/")]
    assert len(commands) == 2
    for command in commands:
        assert _reason(command) is None, command


PASSED = {
    "the_refused_shape_of_15_04":
        "S=/tmp/s; N=$(bash .claude/skills/buildidea/gate.sh simulator-pick"
        " | tail -1); python3 tools/suite_lock.py --label phone -- bash"
        " .claude/skills/buildidea/gate.sh simulator -- sh -c \"cd ios && "
        + RUN + " -derivedDataPath $S/build/phone\"",
    "label_with_equals":
        "python3 ../tools/suite_lock.py --label=phone -- " + RUN,
    "gate_simulator":
        "bash .claude/skills/buildidea/gate.sh simulator -- sh -c '" + RUN + "'",
    "own_phone":
        "bash .claude/skills/buildidea/gate.sh simulator-own -- sh -c 'cd ios"
        " && " + RUN + " -destination \"platform=iOS Simulator,"
        "id=$DARK_ARMY_SIMULATOR_OWN\"'",
    "own_phone_of_a_named_model":
        "bash .claude/skills/buildidea/gate.sh simulator-own --like"
        " 'iPhone 17' -- sh -c '" + RUN + "'",
    "gate_run_phone":
        "SCRATCH=/s bash .claude/skills/buildidea/gate.sh run phone 1 -- bash"
        " -c 'cd ios && " + RUN + "'",
    "pictures":
        "python3 tools/suite_lock.py -- python3 tools/phone_look_pictures.py"
        " --device 'iPhone 17' --derived-data d --drawings w --out o",
    "build": "xcodebuild build -scheme BobPhone",
    "build_for_testing": "xcodebuild build-for-testing -scheme BobPhone",
    "archive": "xcodebuild -scheme BobPhone archive",
    "export": "xcodebuild -exportArchive -archivePath a -exportPath test",
    "scheme_named_test": "xcodebuild -scheme test build",
    "commit_message": "git commit -m 'xcodebuild test goes through the queue'",
    "grep": "grep -rn 'xcodebuild test' docs",
    "bare_words_as_arguments": "echo xcodebuild test",
    "heredoc": "cat <<'EOF' > notes.md\n" + RUN + "\nEOF",
    "commit_heredoc":
        "git commit -m \"$(cat <<'EOF'\n" + RUN + " isn't run\nEOF\n)\"",
    "comment": "ls # " + RUN,
    "looked_up": "command -v xcodebuild test",
}


@pytest.mark.parametrize("command", list(PASSED.values()), ids=list(PASSED))
def test_the_queue_and_mere_mentions_pass(command):
    assert _reason(command) is None, command


@pytest.mark.parametrize("payload", [
    _payload(RUN, tool="Read"),
    {"tool_name": "Bash", "tool_input": {}},
    {"tool_name": "Bash", "tool_input": {"command": ["xcodebuild", "test"]}},
    {"tool_name": "Bash", "tool_input": None},
    _payload(RUN + " 'unclosed"),
    [],
    None,
])
def test_what_it_cannot_judge_it_leaves_alone(payload):
    assert guard.decide(payload) is None


def _process(raw):
    return subprocess.run(["/usr/bin/python3", "-I", "-S", str(GUARD)],
                          input=raw, capture_output=True, text=True,
                          timeout=30)


system_python = pytest.mark.skipif(not Path("/usr/bin/python3").exists(),
                                   reason="no system python3")


@pytest.mark.slow
@system_python
def test_as_a_process_it_denies_in_the_hooks_shape():
    done = _process(json.dumps(_payload("cd ios && " + RUN)))
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse"
    assert out["permissionDecision"] == "deny"
    assert "gate.sh simulator --" in out["permissionDecisionReason"]


@pytest.mark.slow
@system_python
@pytest.mark.parametrize("raw", [
    "", "{broken", "[1]", json.dumps(_payload("ls")),
    json.dumps(_payload(RUN, tool="Write")),
    json.dumps(_payload(RUN + ' "unclosed')),
])
def test_as_a_process_it_is_quiet_and_exits_zero(raw):
    done = _process(raw)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def _wired_command():
    settings = json.loads(
        (REPO / ".claude/settings.json").read_text(encoding="utf-8"))
    found = [hook["command"]
             for group in settings["hooks"]["PreToolUse"]
             for hook in group["hooks"]
             if "phone_test_guard.py" in hook["command"]]
    assert len(found) == 1
    return found[0]


def _wired(folder, cwd):
    return subprocess.run(
        ["/bin/sh", "-c", _wired_command()],
        input=json.dumps(_payload("cd ios && " + RUN)), capture_output=True,
        text=True, timeout=30, cwd=str(cwd),
        env=dict(os.environ, CLAUDE_PROJECT_DIR=str(folder)))


@pytest.mark.slow
def test_the_wired_command_refuses_from_any_working_folder(tmp_path):
    done = _wired(REPO, tmp_path)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"


@pytest.mark.slow
def test_the_wired_command_allows_when_the_script_is_missing(tmp_path):
    done = _wired(tmp_path, tmp_path)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


@pytest.mark.slow
def test_the_wired_command_allows_when_the_script_raises(tmp_path):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools/phone_test_guard.py").write_text(
        "raise RuntimeError('broken')\n", encoding="utf-8")
    done = _wired(tmp_path, tmp_path)
    assert (done.returncode, done.stdout) == (0, "")


def test_the_guard_parses_under_python_3_9_and_imports_only_the_stdlib():
    tree = ast.parse(GUARD.read_text(encoding="utf-8"), feature_version=(3, 9))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or "").split(".")[0])
    assert names <= set(sys.stdlib_module_names), names
    assert "socket" not in names and "subprocess" not in names
