"""`research.py`, the shunt skill's third wrapper: a written brief handed to
the cheap helper, which writes its notes inside the run's `scout/` folder.

A stub `claude` stands in for the assistant, as in `test_shunt_wrappers.py`:
what is pinned here is the argv the wrapper builds (the fence is the
assistant's own flags), the refusals made before any call, and what reaches
stdout and the ledger. Whether the installed CLI honours the flags is a manual
check in the plan.
"""
import json
import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = ROOT / "host/dark_army_menubar/agent_pack/template/.claude/skills/shunt/research.py"

STUB = '''#!/usr/bin/env python3
import json, os, sys, time
with open(os.environ["STUB_LOG"], "a") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "pid": os.getpid(), "cwd": os.getcwd(),
                         "env": {k: v for k, v in os.environ.items()
                                 if k.startswith(("CLAUDE", "GROK", "CODEX", "BOB_",
                                                  "DARK_ARMY_HOOK"))}}) + "\\n")
if os.environ.get("STUB_SLEEP"):
    time.sleep(float(os.environ["STUB_SLEEP"]))
target = os.environ.get("STUB_WRITE")
if target:
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w") as fh:
        fh.write("SECRET-FILE-CONTENT\\n")
if os.environ.get("STUB_FAIL"):
    sys.stderr.write("boom\\n")
    sys.exit(3)
sys.stdout.write(json.dumps({"result": os.environ.get("STUB_ANSWER", "the report"),
                             "total_cost_usd": 0.0123, "num_turns": 9,
                             "subtype": "success"}))
'''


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
    folder = project / "scout" / "2026-12-16-x" / "research"
    folder.mkdir(parents=True)
    (folder / "brief.md").write_text("Where is the retry limit decided?\n")
    return {"bin": bin_dir, "home": home, "project": project, "folder": folder,
            "log": tmp_path / "stub.log", "tmp": tmp_path}


BRIEF = "scout/2026-12-16-x/research/brief.md"
FOLDER = "scout/2026-12-16-x/research"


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


def _run(stubs, *args, provider="claude", env=None):
    return subprocess.run([sys.executable, str(RESEARCH), *args],
                          cwd=str(stubs["project"]), env=_env(stubs, provider, env),
                          capture_output=True, text=True, timeout=30)


def _go(stubs, *extra, provider="claude", env=None):
    return _run(stubs, "--brief", BRIEF, "--folder", FOLDER, *extra,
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
    """The values after `flag` up to the next `--flag`."""
    at = argv.index(flag) + 1
    out = []
    while at < len(argv) and not argv[at].startswith("--"):
        out.append(argv[at])
        at += 1
    return out


def test_the_argv_is_the_fence_in_order(stubs):
    proc = _go(stubs)
    assert proc.returncode == 0, proc.stderr
    (call,) = _calls(stubs)
    argv = call["argv"]
    # Computed apart from the wrapper's own format: the absolute-path form is
    # two slashes then the path without its leading one.
    root = os.path.realpath(stubs["project"]).lstrip("/")
    folder = os.path.realpath(stubs["folder"]).lstrip("/")
    assert argv[0] == "-p"
    flags = [a for a in argv if a.startswith("--")]
    assert flags == ["--model", "--no-session-persistence", "--strict-mcp-config",
                     "--setting-sources", "--restricted", "--tools", "--allowed-tools",
                     "--disallowed-tools", "--permission-mode", "--permission-prompts",
                     "--max-budget-usd", "--output-format"]
    assert _after(argv, "--model") == ["haiku"]
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob,Write,Edit,WebFetch"
    assert "Bash" not in argv[argv.index("--tools") + 1].split(",")
    assert _after(argv, "--allowed-tools") == [
        "Read(//" + root + "/**)", "Grep", "Glob",
        "Write(//" + folder + "/**)", "Edit(//" + folder + "/**)", "WebFetch"]
    assert _after(argv, "--disallowed-tools") == [
        "Bash", "Read(//" + root + "/**/.env*)", "Read(//" + root + "/**/.envrc)",
        "Read(//" + root + "/**/.dark-army/**)",
        "Read(//" + root + "/**/.bob-companion/**)"]
    assert not [a for a in argv if "///" in a]
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert argv[argv.index("--permission-prompts") + 1] == "none"
    assert argv[argv.index("--max-budget-usd") + 1] == "1.00"
    assert argv[argv.index("--output-format") + 1] == "json"


def test_the_model_and_effort_come_from_workers_json(stubs, tmp_path):
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "research.py").write_text(RESEARCH.read_text(encoding="utf-8"))
    (skill / "workers.json").write_text(json.dumps(
        {"claude": "sonnet", "efforts": {"claude": "low"}}))
    proc = subprocess.run([sys.executable, str(skill / "research.py"), "--brief", BRIEF,
                           "--folder", FOLDER], cwd=str(stubs["project"]),
                          env=_env(stubs), capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    argv = _calls(stubs)[0]["argv"]
    assert argv[argv.index("--model") + 1] == "sonnet"
    assert argv[argv.index("--effort") + 1] == "low"
    assert argv.index("--effort") == argv.index("--model") + 2


def test_no_web_drops_webfetch_from_both_lists(stubs):
    assert _go(stubs, "--no-web").returncode == 0
    argv = _calls(stubs)[0]["argv"]
    assert "WebFetch" not in argv[argv.index("--tools") + 1]
    assert "WebFetch" not in _after(argv, "--allowed-tools")


@pytest.mark.parametrize("provider", ["codex", "grok"])
def test_other_assistants_are_refused_before_any_call(stubs, provider):
    proc = _go(stubs, provider=provider)
    assert proc.returncode == 2
    assert "Claude sessions only" in proc.stderr
    assert _calls(stubs) == [] and _ledger(stubs) == []


@pytest.mark.parametrize("where", ["home", "root"])
def test_the_home_folder_and_the_filesystem_root_are_refused(stubs, where):
    cwd = stubs["home"] if where == "home" else Path("/")
    proc = subprocess.run([sys.executable, str(RESEARCH), "--brief", "scout/a/b.md",
                           "--folder", "scout/a"], cwd=str(cwd), env=_env(stubs),
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 2 and "project folder" in proc.stderr
    assert _calls(stubs) == [] and _ledger(stubs) == []


def test_a_missing_claude_is_refused(stubs):
    proc = _go(stubs, env={"PATH": "/usr/bin:/bin"})
    assert proc.returncode == 2 and "no claude executable" in proc.stderr
    assert _ledger(stubs) == []


@pytest.mark.parametrize("folder", ["host", "scout", "scout/../host", "ABS", "scout/link"])
def test_a_folder_outside_scout_is_refused_and_not_created(stubs, folder):
    outside = stubs["tmp"] / "elsewhere"
    outside.mkdir()
    (stubs["project"] / "scout" / "link").symlink_to(outside)
    if folder == "ABS":
        folder = str(stubs["tmp"] / "abs")
    proc = _run(stubs, "--brief", BRIEF, "--folder", folder)
    assert proc.returncode == 2, proc.stderr
    assert _calls(stubs) == [] and _ledger(stubs) == []
    assert not (stubs["project"] / "host").exists()
    assert not (stubs["tmp"] / "abs").exists()


@pytest.mark.parametrize("case", ["missing", "empty", "outside", "huge"])
def test_a_bad_brief_is_refused(stubs, case):
    brief = BRIEF
    if case == "missing":
        brief = FOLDER + "/nope.md"
    elif case == "empty":
        (stubs["folder"] / "brief.md").write_text("  \n")
    elif case == "outside":
        (stubs["project"] / "scout" / "other.md").write_text("x\n")
        brief = "scout/other.md"
    else:
        (stubs["folder"] / "brief.md").write_text("x" * 600_100)
    proc = _run(stubs, "--brief", brief, "--folder", FOLDER)
    assert proc.returncode == 2, proc.stderr
    assert _calls(stubs) == [] and _ledger(stubs) == []


@pytest.mark.parametrize("budget", ["0", "-1", "5.01", "nan", "inf", "abc"])
def test_a_budget_outside_zero_to_five_is_refused(stubs, budget):
    proc = _go(stubs, "--budget-usd=" + budget)
    assert proc.returncode == 2 and "--budget-usd" in proc.stderr
    assert _calls(stubs) == []


def test_a_budget_is_passed_on(stubs):
    assert _go(stubs, "--budget-usd", "2.5").returncode == 0
    argv = _calls(stubs)[0]["argv"]
    assert argv[argv.index("--max-budget-usd") + 1] == "2.50"


def test_success_lists_files_clamps_the_report_and_logs(stubs):
    written = stubs["folder"] / "findings.md"
    proc = _go(stubs, env={"STUB_WRITE": str(written), "STUB_ANSWER": "r" * 5000})
    assert proc.returncode == 0, proc.stderr
    first, rest = proc.stdout.split("\n", 1)
    assert first == "research: wrote 1 file(s) in %s: findings.md" % FOLDER
    assert rest.startswith("---\n")
    report = rest[len("---\n"):].rstrip("\n")
    assert report.endswith("[clamped]") and len(report) <= 3000 + len("\n[clamped]")
    assert "SECRET-FILE-CONTENT" not in proc.stdout
    (record,) = _ledger(stubs)
    assert record["mode"] == "research"
    assert record["files"] == [FOLDER + "/findings.md"]
    assert record["lines_kept_out"] == 0
    assert record["worker_cost_usd"] == 0.0123
    assert record["turns"] == 9 and record["stop"] == "success"
    assert record["ok"] is True and record["provider"] == "claude"


def test_a_helper_that_wrote_nothing_still_prints_its_report(stubs):
    proc = _go(stubs)
    assert proc.returncode == 0
    assert proc.stdout.startswith("research: wrote 0 file(s) in %s: \n---\nthe report" % FOLDER)


def test_the_brief_never_reaches_the_ledger(stubs):
    (stubs["folder"] / "brief.md").write_text("PRIVATE-QUESTION-TEXT\n")
    assert _go(stubs).returncode == 0
    text = " ".join(p.read_text() for p in (stubs["home"] / ".dark-army" / "shunt").glob("*"))
    assert "PRIVATE-QUESTION-TEXT" not in text


def test_a_failed_helper_is_exit_1_and_ok_false(stubs):
    proc = _go(stubs, env={"STUB_FAIL": "1"})
    assert proc.returncode == 1 and "boom" in proc.stderr
    (record,) = _ledger(stubs)
    assert record["ok"] is False


def test_the_worker_has_no_session_id_and_quiet_hooks(stubs):
    proc = _go(stubs, env={"CLAUDE_CODE_SESSION_ID": "sess-1", "GROK_SESSION_ID": "g",
                           "CODEX_THREAD_ID": "c"})
    assert proc.returncode == 0, proc.stderr
    env = _calls(stubs)[0]["env"]
    assert not {"CLAUDE_CODE_SESSION_ID", "GROK_SESSION_ID", "CODEX_THREAD_ID"} & set(env)
    assert env["DARK_ARMY_HOOK_SOCKET"] == "/dev/null"
    assert env["BOB_COMPANION_PORT"] == "1"
    assert _ledger(stubs)[0]["session_id"] == "sess-1"


def test_the_timeout_sits_under_the_bash_tools_maximum():
    text = RESEARCH.read_text(encoding="utf-8")
    (line,) = [l for l in text.splitlines() if l.startswith("TIMEOUT_SECONDS = ")]
    assert int(line.split("=")[1].split("#")[0].strip()) < 600
    assert "600 s" in text and "600000" in text


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


@pytest.mark.parametrize("sig,code", [(signal.SIGTERM, 143), (signal.SIGHUP, 129)])
def test_a_signal_mid_run_leaves_no_orphan(stubs, sig, code):
    wrapper = subprocess.Popen(
        [sys.executable, str(RESEARCH), "--brief", BRIEF, "--folder", FOLDER],
        cwd=str(stubs["project"]), env=_env(stubs, env={"STUB_SLEEP": "300"}),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.time() + 60
        while time.time() < deadline and not _calls(stubs):
            time.sleep(0.05)
        (call,) = _calls(stubs)
        wrapper.send_signal(sig)
        _, stderr = wrapper.communicate(timeout=60)
    finally:
        if wrapper.poll() is None:
            wrapper.kill()
    assert wrapper.returncode == code, stderr
    (record,) = _ledger(stubs)
    assert record["mode"] == "research" and record["ok"] is False
    assert record["worker_cost_usd"] is None and record["turns"] is None
    deadline = time.time() + 60
    while time.time() < deadline and _alive(call["pid"]):
        time.sleep(0.05)
    assert not _alive(call["pid"]), "helper orphaned"


def test_the_prompt_starts_with_the_rules_and_carries_the_brief(stubs):
    assert _go(stubs).returncode == 0
    argv = _calls(stubs)[0]["argv"]
    prompt = argv[argv.index("-p") + 1]
    import importlib.util
    loaded = importlib.util.spec_from_file_location("shunt_research", RESEARCH)
    module = importlib.util.module_from_spec(loaded)
    loaded.loader.exec_module(module)
    assert prompt.startswith(module.RESEARCH_RULES)
    assert "FOLDER: " + FOLDER in prompt
    assert "BRIEF:\nWhere is the retry limit decided?" in prompt
