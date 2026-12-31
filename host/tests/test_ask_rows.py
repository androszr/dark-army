"""A permission rule that keeps asking is named once, and tried before it lands."""

import ast
import asyncio
import io
import json
import os
from pathlib import Path

from dark_army_daemon import ask_rows, chief, enrollment
from dark_army_daemon.daemon import BobDaemon

_REPO = Path(__file__).resolve().parents[2]
_MEASURED = Path(__file__).parent / "fixtures" / "ask_rows_measured.json"
_COPIES = (
    "host/dark_army_daemon/ask_rows.py",
    ".claude/skills/buildidea/ask_rows.py",
    "host/dark_army_menubar/agent_pack/template/.claude/skills/buildidea/"
    "ask_rows.py",
)


def _project(root: Path, ask, scripts=("tools/check_loop.py",)):
    (root / ".claude").mkdir(parents=True, exist_ok=True)
    (root / ".claude" / "settings.json").write_text(
        json.dumps({"permissions": {"ask": list(ask)}}), encoding="utf-8")
    for name in scripts:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("print(1)\n", encoding="utf-8")
    return root


def _caught(rows, command):
    steps, _ = ask_rows.steps(command)
    return any(ask_rows.catches(row, step) for row in rows for step in steps)


def test_commands_are_matched_as_claude_code_did():
    measured = json.loads(_MEASURED.read_text(encoding="utf-8"))
    wrong = []
    for group in measured["sets"]:
        rows = group["ask"]
        wrong += [("asks", c) for c in group["asks"] if not _caught(rows, c)]
        wrong += [("runs", c) for c in group["runs"] if _caught(rows, c)]
    assert wrong == []
    first = (_REPO / _COPIES[0]).read_bytes()
    assert all((_REPO / name).read_bytes() == first for name in _COPIES)
    ast.parse(first.decode("utf-8"), feature_version=(3, 9))
    assert b"{{" not in first and b"}}" not in first


def test_a_narrower_row_is_offered_only_where_every_run_still_asks(tmp_path):
    scripts = ("tools/check_loop.py", "tools/run_me.py", "device/x_step.py",
               "tools/y.env")
    root = str(_project(tmp_path, [], scripts))
    os.chmod(os.path.join(root, "tools/run_me.py"), 0o755)

    def offer(row):
        return ask_rows.narrower(ask_rows.guarded(row), [row], root)

    rows = offer("Bash(*check_loop.py *)")
    assert rows == [
        "Bash(python* check_loop.py)", "Bash(python* check_loop.py *)",
        "Bash(python* */check_loop.py)", "Bash(python* */check_loop.py *)",
        "Bash(bash *check_loop.py*)", "Bash(sh *check_loop.py*)",
        "Bash(zsh *check_loop.py*)"]
    assert _caught(rows, "timeout 5 python3 tools/check_loop.py a")
    assert not _caught(rows, "sed -n 1,20p tools/check_loop.py notes.txt")
    for old in (["Bash(*run_me.py *)"], ["Bash(*x_step.py *)"],
                ["Bash(*nowhere.py *)"],
                # A plain twin does not hide a row that guards something else.
                ["Bash(*check_loop.py *)", "Bash(*uv run*check_loop.py*)"]):
        name = ask_rows.guarded(old[0])
        assert ask_rows.narrower(name, old, root) == [], old
    assert ask_rows.kind(
        root, "check_loop.py", "Bash(*fastboot*check_loop.py*)") == "tool"
    assert ask_rows.guarded("Bash(*git push --force*)") == "push"


def test_the_check_blocks_a_new_wide_row_and_reports_an_old_one(
        tmp_path, monkeypatch, capsys):
    root = _project(tmp_path / "p", ["Bash(*old_step.py *)"],
                    ("tools/old_step.py", "tools/check_loop.py"))
    before = tmp_path / "before.json"
    before.write_bytes((root / ".claude" / "settings.json").read_bytes())

    def run(*argv):
        code = ask_rows.main(list(argv))
        return code, capsys.readouterr().out

    monkeypatch.chdir(root)
    _project(root, ["Bash(*old_step.py *)", "Bash(*check_loop.py *)"], ())
    local = root / ".claude" / "settings.local.json"
    local.write_text(json.dumps(
        {"permissions": {"ask": ["Bash(*tools/check_loop.py*)"]}}))
    code, out = run("check", "--root", str(root), "--before", str(before))
    assert code == 1
    assert "WARN: Bash(*old_step.py *)" in out
    assert "BLOCK: Bash(*check_loop.py *)" in out
    assert "Bash(python* */check_loop.py *)" in out
    assert "WARN: Bash(*tools/check_loop.py*)" in out
    assert "read what the script does first" in out
    local.unlink()
    assert run("check", "--root", str(root))[0] == 0
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b"{}")))
    code, out = run("check", "--root", str(root), "--before", "-")
    assert code == 1 and "BLOCK: Bash(*old_step.py *)" in out
    # A failed `git show` pipes nothing: never read as "nothing new".
    _project(root, [], ())
    before.write_text("")
    code, out = run("check", "--root", str(root), "--before", str(before))
    assert code == 1 and "no row was compared" in out
    _project(root, ["Bash(python* */check_loop.py *)"], ())
    assert run("check", "--root", str(root)) == (
        0, "ask rows: nothing too wide (1 tried)\n")

    def plan(line, step="Edit `.claude/settings.json`"):
        path = tmp_path / "plan.md"
        path.write_text(
            "## Files to change\n\n| `.claude/settings.json` | ask rows |\n\n"
            f"## Steps\n\n1. {step}\n2. Then the rest.\n\n{line}\n",
            encoding="utf-8")
        return run("plan", str(path))

    code, out = plan("- Ask row: `Bash(*check_loop.py *)`", "Edit a script")
    assert code == 1
    assert "BLOCK: Bash(*check_loop.py *)" in out
    assert "git update-index --no-skip-worktree .claude/settings.json" in out
    code, out = plan("**Ask row:** `Bash(*/adb *)`")
    assert code == 0 and "WARN: Bash(*/adb *)" in out
    code, out = plan("- Ask row: none")
    assert code == 0 and "WARN" not in out and "BLOCK" not in out, out
    code, out = plan("This adds an ask row.")
    assert code == 0 and "WARN" in out and "Ask row: `Bash(" in out


def test_the_third_stopped_look_names_the_rule_once_a_day(
        tmp_path, monkeypatch):
    rows = ["Bash(*check_loop.py)", "Bash(*check_loop.py *)", "Bash(*adb *)"]
    script = ("tools/check_loop.py",)
    root = _project(tmp_path / "dark-rabbit", rows, script)
    card = _project(root / ".worktrees" / "card-a", rows, script)
    other = _project(root / ".worktrees" / "card-b", rows, script)
    # The person's own rules are never named, though every look ends on this.
    _project(tmp_path / "home", ["Bash(*notes.txt)"], ())
    enrolled = [enrollment.normalise(str(root))]

    def _root_enrolled(cwd):
        here = enrollment.normalise(cwd) if cwd else ""
        return next((r for r in enrolled
                     if here == r or here.startswith(r + os.sep)), "")

    monkeypatch.setattr(enrollment, "root_enrolled", _root_enrolled)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    before = {p: (p / ".claude" / "settings.json").read_bytes()
              for p in (root, card, other)}
    day = ["2026-12-31"]
    events = []
    asked = []

    def daemon():
        made = BobDaemon(headless=True, sessions_path=None)
        made._ask_rule_today = lambda: day[0]
        made.track_event = lambda name, props=None, **_: events.append(
            (name, props))
        return made

    async def ask(made, command, folder, times=1):
        for _ in range(times):
            sid = "s" + str(len(asked))
            made._session_states[sid] = {
                "state": "working", "pid": 1, "cwd": str(folder)}
            asked.append(made)
            made._decide_permission_ask({
                "session_id": sid, "request_id": "r" + sid, "claim": "c",
                "tool_name": "Bash", "description": command,
                "input_preview": json.dumps({"command": command})})
            await made._ask_rule_done()
        await made._chief_saves_done()
        return [n for n in made._chief_state()["held_notes"]
                if "keeps asking" in n]

    look = "sed -n 1,5p tools/check_loop.py notes.txt"

    async def scenario():
        first = daemon()
        assert await ask(first, look, card, 2) == []
        lines = await ask(first, "wc -l tools/check_loop.py", card)
        assert len(lines) == 1
        line = lines[0]
        assert line.startswith("⚠ ") and len(line) <= 760
        assert ("in dark-rabbit: `Bash(*check_loop.py)` and 1 more in "
                ".claude/settings.json stopped 3 commands today that only "
                "read") in line
        assert "`Bash(python* */check_loop.py *)`" in line
        assert line.endswith("Dark Army changed nothing.")
        assert "sed -n" not in line
        assert await ask(first, look, card, 3) == lines
        reloaded = daemon()
        reloaded._chief_load_lines()
        assert await ask(reloaded, look, card, 3) == []
        assert await ask(reloaded, look, other, 3) == []
        day[0] = "2027-01-01"
        assert len(await ask(reloaded, look, other, 3)) == 1
        day[0] = "2027-01-02"
        quiet = daemon()
        for command in ("python3 tools/check_loop.py go",
                        "cat tools/check_loop.py | python3"):
            assert await ask(quiet, command, card, 3) == [], command

    asyncio.run(scenario())
    # The longest names and rows still end on what Dark Army did not do.
    longest = chief.ask_rule_line(
        "p" * 60, "n" * 60, ["Bash(*" + "n" * 114 + " *)"] * 200,
        ".claude/settings.local.json", 999, False, ["x"])
    assert len(longest) <= 760
    assert longest.endswith("Dark Army changed nothing.")
    assert "read what the script does first" in longest
    assert events == [
        ("ask_rule_named", {"asks": 3, "rows": 2, "only_read": True,
                            "offer": "narrower", "again": again})
        for again in (False, True)]
    assert not any(row.get("verdict") for made in asked
                   for row in made._permission_requests.values())
    assert before == {p: (p / ".claude" / "settings.json").read_bytes()
                      for p in before}
