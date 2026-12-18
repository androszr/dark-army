"""`check_loop.py`, the shunt skill's fourth wrapper: a fix-and-check loop
handed to the cheap helper, fenced by the assistant's own flags.

A stub `claude` stands in for the assistant, as in `test_shunt_research.py`:
what is pinned here is the argv the wrapper builds (the fence), the refusals
made before any call, the turn cap the wrapper enforces itself, the wrapper's
own run of every check, the diff and `--undo`, and what reaches stdout and the
ledger. Whether the installed CLI honours the flags is a manual check.
"""
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "host/dark_army_menubar/agent_pack/template/.claude/skills/shunt/check_loop.py"

STUB = '''#!/usr/bin/env python3
import json, os, sys, time
with open(os.environ["STUB_LOG"], "a") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "pid": os.getpid(), "cwd": os.getcwd(),
                         "env": {k: v for k, v in os.environ.items()
                                 if k.startswith(("CLAUDE", "GROK", "CODEX", "BOB_",
                                                  "DARK_ARMY_HOOK"))}}) + "\\n")
def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()
edit = os.environ.get("STUB_EDIT")
if edit:
    os.makedirs(os.path.dirname(edit), exist_ok=True)
    with open(edit, "w") as fh:
        fh.write("SECRET-FILE-CONTENT\\n")
for _ in range(int(os.environ.get("STUB_ASSISTANTS", "2"))):
    emit({"type": "assistant", "message": {}})
    if os.environ.get("STUB_PAUSE"):
        time.sleep(float(os.environ["STUB_PAUSE"]))
if os.environ.get("STUB_SLEEP_PID"):
    with open(os.environ["STUB_SLEEP_PID"], "w") as fh:
        fh.write(str(os.getpid()))
    time.sleep(60)
if os.environ.get("STUB_FAIL"):
    sys.stderr.write("boom\\n")
    sys.exit(3)
emit({"type": "result", "subtype": os.environ.get("STUB_SUBTYPE", "success"),
      "result": os.environ.get("STUB_ANSWER", "the report"),
      "total_cost_usd": 0.0123, "num_turns": 7, "is_error": False})
'''

PLAN = """# Plan

## Files to change

| File | Change |
|---|---|
| `src/a.py` | fix it |
| `tests/test_a.py` | test it |
| `.claude/x` | barred |
| `../out` | barred |
| `plans/p.md` | barred |
| `.env` | barred |
| `src/*.py` | glob |

## New files

| File | Purpose |
|---|---|
| `src/new.py` | created |

## Acceptance criteria

- [ ] `python3 -c "import sys; sys.exit(0)"` exits 0
- [ ] `python3 -c "import sys; sys.exit(1)"` exits 1
"""
GOOD = 'python3 -c "import sys; sys.exit(0)"'
BAD = 'python3 -c "import sys; sys.exit(1)"'


@pytest.fixture()
def stubs(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("claude", "codex", "grok"):
        exe = bin_dir / name
        exe.write_text(STUB)
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    home = tmp_path / "home"
    home.mkdir()
    project = tmp_path / "proj"
    (project / "src").mkdir(parents=True)
    (project / "tests").mkdir()
    (project / "src" / "a.py").write_text("old\n")
    (project / "tests" / "test_a.py").write_text("t\n")
    (project / "src" / "link.py").symlink_to(project / "src" / "a.py")
    (project / "PLAN.md").write_text(PLAN)
    return {"bin": bin_dir, "home": home, "project": project,
            "log": tmp_path / "stub.log", "tmp": tmp_path}


def _env(stubs, provider="claude", env=None):
    environment = {k: v for k, v in os.environ.items()
                   if not k.startswith(("CLAUDE", "GROK", "CODEX", "BOB_"))}
    environment["PATH"] = os.pathsep.join([str(stubs["bin"]),
                                           str(Path(sys.executable).parent),
                                           "/usr/bin", "/bin"])
    environment["HOME"] = str(stubs["home"])
    environment["STUB_LOG"] = str(stubs["log"])
    environment["BOB_SHUNT_PROVIDER"] = provider
    environment.update(env or {})
    return environment


def _run(stubs, *args, provider="claude", env=None, cwd=None):
    return subprocess.run([sys.executable, str(CHECK), *args],
                          cwd=str(cwd or stubs["project"]),
                          env=_env(stubs, provider, env),
                          capture_output=True, text=True, timeout=60)


def _go(stubs, *extra, check=GOOD, provider="claude", env=None):
    return _run(stubs, "--plan", "PLAN.md", "--check", check, *extra,
                provider=provider, env=env)


def _calls(stubs):
    if not stubs["log"].exists():
        return []
    return [json.loads(line) for line in stubs["log"].read_text().splitlines() if line]


def _ledger(stubs):
    folder = stubs["home"] / ".dark-army" / "shunt"
    out = []
    for path in sorted(folder.glob("*.jsonl")) if folder.exists() else []:
        out.extend(json.loads(line) for line in path.read_text().splitlines() if line)
    return out


def _after(argv, flag):
    at = argv.index(flag) + 1
    out = []
    while at < len(argv) and not argv[at].startswith("--"):
        out.append(argv[at])
        at += 1
    return out


def _field(proc, name):
    match = re.search(r"^%s: (.*)$" % name, proc.stdout, re.M)
    return match.group(1) if match else None


def test_the_argv_is_the_fence(stubs):
    proc = _go(stubs)
    assert proc.returncode == 0, proc.stderr
    (call,) = _calls(stubs)
    argv = call["argv"]
    root = os.path.realpath(stubs["project"]).lstrip("/")
    assert argv[0] == "-p"
    assert _after(argv, "--model") == ["haiku"]
    assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob,Edit,Write,Bash"
    allowed = _after(argv, "--allowed-tools")
    bash = [a for a in allowed if a.startswith("Bash(")]
    assert len(bash) == 1 and re.fullmatch(r"Bash\(bash /[^*]+/check-1\.sh\)", bash[0])
    assert sorted(a for a in allowed if a.startswith(("Edit(", "Write("))) == sorted(
        ["Edit(//%s/%s)" % (root, p) for p in ("src/a.py", "tests/test_a.py", "src/new.py")]
        + ["Write(//%s/%s)" % (root, p) for p in ("src/a.py", "tests/test_a.py", "src/new.py")])
    assert "Read(//" + root + "/**)" in allowed
    assert _after(argv, "--disallowed-tools") == [
        "WebFetch", "WebSearch", "Read(//" + root + "/**/.env*)",
        "Read(//" + root + "/**/.envrc)", "Read(//" + root + "/**/.dark-army/**)",
        "Read(//" + root + "/**/.bob-companion/**)"]
    assert "--restricted" in argv
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert argv[argv.index("--permission-prompts") + 1] == "none"
    assert argv[argv.index("--max-budget-usd") + 1] == "1.00"
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert not [a for a in allowed if ":*" in a]
    # Every allow rule is scoped: no bare tool name (Grep and Glob ride the
    # Read rule and fail closed without one of their own).
    assert not [a for a in allowed if "(" not in a]
    assert "Grep" in argv[argv.index("--tools") + 1].split(",")
    assert not [a for a in allowed
                if a.startswith(("Bash(", "Edit(", "Write(")) and "**" in a]
    assert not [a for a in argv if "///" in a]


def test_a_check_outside_the_criteria_is_refused_with_no_call(stubs):
    proc = _go(stubs, check="rm -rf /")
    assert proc.returncode == 2
    assert proc.stderr.startswith("check: ")
    assert _calls(stubs) == []
    (record,) = _ledger(stubs)
    assert record["mode"] == "check" and record["outcome"] == "refused"
    assert record["ok"] is False and record["worker_cost_usd"] == 0.0
    assert record["turns"] == 0


def test_a_check_with_a_newline_is_refused(stubs):
    proc = _go(stubs, check=GOOD + "\nrm x")
    assert proc.returncode == 2 and _calls(stubs) == []


def test_the_edit_list_drops_every_barred_path(stubs):
    proc = _go(stubs)
    assert proc.returncode == 0, proc.stderr
    (call,) = _calls(stubs)
    prompt = call["argv"][1]
    listed = prompt.split("FILES:\n")[1].split("\n\n")[0].split("\n")
    assert listed == ["src/a.py", "tests/test_a.py", "src/new.py"]
    for bad in (".claude/x", "../out", "plans/p.md", ".env", "link.py", "*"):
        assert bad not in " ".join(listed)


def test_an_all_dropped_list_is_refused(stubs):
    (stubs["project"] / "PLAN.md").write_text(
        PLAN.split("## Files to change")[0]
        + "## Files to change\n\n| File | Change |\n|---|---|\n| `.claude/x` | n |\n"
        "| `src/link.py` | symlink |\n\n## Acceptance criteria\n\n- [ ] `%s`\n" % GOOD)
    proc = _go(stubs)
    assert proc.returncode == 2 and _calls(stubs) == []
    assert "no file" in proc.stderr


@pytest.mark.parametrize("provider", ["codex", "grok"])
def test_codex_and_grok_are_refused_in_words(stubs, provider):
    proc = _go(stubs, provider=provider)
    assert proc.returncode == 2
    assert "Claude sessions only" in proc.stderr
    assert _calls(stubs) == []


@pytest.mark.parametrize("where", ["home", "root"])
def test_home_or_root_as_cwd_is_refused(stubs, where):
    cwd = stubs["home"] if where == "home" else Path("/")
    proc = _run(stubs, "--plan", "PLAN.md", "--check", GOOD, cwd=cwd)
    assert proc.returncode == 2 and _calls(stubs) == []


@pytest.mark.parametrize("flag,value", [
    ("--budget-usd", "0"), ("--budget-usd", "5.5"), ("--budget-usd", "abc"),
    ("--max-turns", "0"), ("--max-turns", "201"), ("--max-turns", "x")])
def test_a_cap_out_of_range_is_refused(stubs, flag, value):
    proc = _go(stubs, flag, value)
    assert proc.returncode == 2 and _calls(stubs) == []


def test_the_scripts_are_0500_in_a_0700_folder_outside_the_project(stubs):
    proc = _go(stubs)
    assert proc.returncode == 0, proc.stderr
    (call,) = _calls(stubs)
    script = re.search(r"Bash\(bash (/[^)]+)\)",
                       " ".join(_after(call["argv"], "--allowed-tools"))).group(1)
    path = Path(script)
    assert stat.S_IMODE(path.stat().st_mode) == 0o500
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert not str(path).startswith(os.path.realpath(stubs["project"]))
    root = os.path.realpath(stubs["project"])
    assert path.read_text() == "cd %s || exit 2\n%s\n" % (root, GOOD)


def test_done_edits_a_listed_file_and_the_wrapper_runs_the_check(stubs):
    target = str(stubs["project"] / "src" / "a.py")
    proc = _go(stubs, env={"STUB_EDIT": target})
    assert proc.returncode == 0, proc.stderr
    assert _field(proc, "outcome") == "done"
    diff = Path(_field(proc, "diff"))
    assert "src/a.py" in diff.read_text()
    assert _field(proc, "changed") == "src/a.py"
    assert "SECRET-FILE-CONTENT" not in proc.stdout
    (record,) = _ledger(stubs)
    assert record["mode"] == "check" and record["outcome"] == "done"
    assert record["turns"] == 7 and record["worker_cost_usd"] == 0.0123
    assert record["stop"] == "success" and record["ok"] is True
    assert record["files"] == ["src/a.py"]


def test_stuck_prints_the_question_and_exits_zero(stubs):
    proc = _go(stubs, env={"STUB_ANSWER": "stuck: which fixture?\nmore"})
    assert proc.returncode == 0
    assert _field(proc, "outcome") == "stuck"
    assert "stuck: which fixture?" in proc.stdout


def test_the_turn_cap_kills_the_helper_and_leaves_no_orphan(stubs):
    pidfile = stubs["tmp"] / "sleep.pid"
    proc = _go(stubs, "--max-turns", "3",
               env={"STUB_ASSISTANTS": "5", "STUB_PAUSE": "0.3"})
    assert proc.returncode == 1
    assert _field(proc, "outcome") == "budget"
    (record,) = _ledger(stubs)
    assert record["stop"] == "max_turns" and record["turns"] == 3
    assert not pidfile.exists()
    pid = _calls(stubs)[0]["pid"]
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_a_budget_subtype_is_a_budget_outcome(stubs):
    proc = _go(stubs, env={"STUB_SUBTYPE": "error_max_budget_usd"})
    assert proc.returncode == 1
    assert _field(proc, "outcome") == "budget"


def test_a_check_still_red_after_the_helper_is_failed(stubs):
    proc = _go(stubs, check=BAD)
    assert proc.returncode == 1
    assert _field(proc, "outcome") == "failed"


def test_a_helper_that_fails_to_start_the_run_is_failed(stubs):
    proc = _go(stubs, env={"STUB_FAIL": "1"})
    assert proc.returncode == 1
    assert _field(proc, "outcome") == "failed"
    assert "helper failed" in proc.stderr


def test_undo_restores_the_pre_image_and_removes_a_created_file(stubs):
    a = stubs["project"] / "src" / "a.py"
    new = stubs["project"] / "src" / "new.py"
    proc = _go(stubs, env={"STUB_EDIT": str(a)})
    assert a.read_text() == "SECRET-FILE-CONTENT\n"
    ident = _field(proc, "undo").split("--undo ")[1]
    undo = _run(stubs, "--undo", ident)
    assert undo.returncode == 0, undo.stderr
    assert a.read_text() == "old\n"
    proc2 = _go(stubs, env={"STUB_EDIT": str(new)})
    assert new.exists()
    undo2 = _run(stubs, "--undo", _field(proc2, "undo").split("--undo ")[1])
    assert undo2.returncode == 0 and not new.exists()


def test_undo_refuses_a_file_that_changed_after_the_run(stubs):
    a = stubs["project"] / "src" / "a.py"
    proc = _go(stubs, env={"STUB_EDIT": str(a)})
    a.write_text("the lead's own later edit\n")
    undo = _run(stubs, "--undo", _field(proc, "undo").split("--undo ")[1])
    assert undo.returncode == 1
    assert "src/a.py" in undo.stdout
    assert a.read_text() == "the lead's own later edit\n"


def test_undo_rejects_a_path_shaped_id(stubs):
    assert _run(stubs, "--undo", "../../etc").returncode == 2


def test_the_plan_checks_and_brief_never_reach_the_ledger(stubs):
    _go(stubs, "--brief", "SECRET-BRIEF-WORDS")
    raw = json.dumps(_ledger(stubs))
    assert "SECRET-BRIEF-WORDS" not in raw and "sys.exit" not in raw
    assert "Acceptance" not in raw


def test_the_worker_env_has_no_session_id_and_quiet_hooks(stubs):
    _go(stubs, env={"CLAUDE_CODE_SESSION_ID": "sess-1", "GROK_SESSION_ID": "g"})
    (call,) = _calls(stubs)
    assert "CLAUDE_CODE_SESSION_ID" not in call["env"]
    assert "GROK_SESSION_ID" not in call["env"]
    assert call["env"]["DARK_ARMY_HOOK_SOCKET"] == "/dev/null"
    assert call["env"]["BOB_COMPANION_PORT"] == "1"
    (record,) = _ledger(stubs)
    assert record["session_id"] == "sess-1"


def test_the_timeout_leaves_the_bash_tools_ceiling_room():
    text = CHECK.read_text()
    timeout = int(re.search(r"^TIMEOUT_SECONDS = (\d+)", text, re.M).group(1))
    helper = int(re.search(r"^HELPER_SECONDS = (\d+)", text, re.M).group(1))
    assert timeout < 600 and helper < timeout


def test_sigterm_mid_run_leaves_no_orphan_and_writes_a_failed_line(stubs):
    pidfile = stubs["tmp"] / "sleep.pid"
    proc = subprocess.Popen(
        [sys.executable, str(CHECK), "--plan", "PLAN.md", "--check", GOOD],
        cwd=str(stubs["project"]),
        env=_env(stubs, env={"STUB_SLEEP_PID": str(pidfile),
                             "STUB_EDIT": str(stubs["project"] / "src" / "a.py")}),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for _ in range(100):
        if pidfile.exists() and pidfile.read_text():
            break
        time.sleep(0.1)
    helper = int(pidfile.read_text())
    proc.send_signal(signal.SIGTERM)
    proc.communicate(timeout=30)
    assert proc.returncode == 143
    time.sleep(0.3)
    with pytest.raises(ProcessLookupError):
        os.kill(helper, 0)
    (record,) = _ledger(stubs)
    assert record["ok"] is False and record["mode"] == "check"
    # The helper edited before it was cut off: the ledger names the file and
    # `--undo` still restores it.
    assert record["files"] == ["src/a.py"]
    a = stubs["project"] / "src" / "a.py"
    assert a.read_text() == "SECRET-FILE-CONTENT\n"
    undo = _run(stubs, "--undo", record["delegation_id"])
    assert undo.returncode == 0, undo.stderr
    assert a.read_text() == "old\n"


def test_the_wrapper_has_no_wildcard_rule():
    assert ":*)" not in CHECK.read_text()


def test_nested_tool_folders_and_workflows_are_dropped_from_the_edit_list(stubs):
    proj = stubs["project"]
    for rel in ("host/template/.claude/settings.json", "docs/.agents/x.md",
                ".github/workflows/x.yml", "a/.codex/c.toml", "b/.grok/g.md"):
        (proj / rel).parent.mkdir(parents=True, exist_ok=True)
        (proj / rel).write_text("x\n")
    (proj / "PLAN.md").write_text(PLAN.replace(
        "| `src/*.py` | glob |",
        "| `host/template/.claude/settings.json` | n |\n"
        "| `docs/.agents/x.md` | n |\n| `.github/workflows/x.yml` | n |\n"
        "| `a/.codex/c.toml` | n |\n| `b/.grok/g.md` | n |"))
    proc = _go(stubs)
    assert proc.returncode == 0, proc.stderr
    (call,) = _calls(stubs)
    listed = call["argv"][1].split("FILES:\n")[1].split("\n\n")[0].split("\n")
    assert listed == ["src/a.py", "tests/test_a.py", "src/new.py"]
