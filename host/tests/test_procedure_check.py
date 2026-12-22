"""`procedure_check.py`: did a card's run keep the three CLAUDE.md procedure
rules. The rule table is pinned against CLAUDE.md itself; the daemon seam is
the success criterion (a finished card carries which rules its run kept)."""
import json
import re
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import enrollment, procedure_check as pc
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

CLAUDE_MD = Path(__file__).resolve().parents[2] / "CLAUDE.md"


def _bash(command, ts=0.0):
    return {"name": "Bash", "input": {"command": command}, "ts": ts}


def _edit(path, ts=0.0, name="Edit"):
    return {"name": name, "input": {"file_path": path}, "ts": ts}


def _mcp(tool, ts=0.0):
    return {"name": "mcp__gitnexus__" + tool, "input": {}, "ts": ts}


IMPACT = "bash .claude/skills/buildidea/gate.sh gitnexus impact foo"
DETECT = "node .gitnexus/run.cjs detect-changes --scope all --repo ."
COMMIT = "git commit -m x"
CLOSE = "bash .claude/skills/buildidea/close-out.sh --done"


def _check(calls, code_index=True, pack=True, shared=False):
    return pc.check(calls, code_index=code_index, pack=pack, shared=shared)


def test_every_rule_source_is_a_sentence_in_claude_md():
    text = CLAUDE_MD.read_text(encoding="utf-8")
    assert len(pc.RULES) == 3
    for rule in pc.RULES:
        assert rule.source in text, rule.id


def test_every_must_line_has_a_row_or_a_stated_reason():
    keys = [r.source for r in pc.RULES] + list(pc.NOT_CHECKED)
    for line in CLAUDE_MD.read_text(encoding="utf-8").splitlines():
        if re.match(r"^- (\*\*)?MUST ", line):
            body = line.lstrip("- ").lstrip("*")
            assert any(body.startswith(k) for k in keys), line[:60]


@pytest.mark.parametrize("call,expected", [
    (_mcp("impact"), True),
    (_bash(IMPACT), True),
    (_bash("node .gitnexus/run.cjs impact X --direction upstream"), True),
    (_bash("npx gitnexus@latest impact X"), True),
    (_bash("git log --grep impact"), False),
    (_bash(DETECT), False),
    # text that names the check is not the check
    (_bash("cat .gitnexus/run.cjs impact notes"), False),
    (_bash("rg 'run.cjs impact' docs"), False),
])
def test_impact_classifier(call, expected):
    assert pc.is_impact(call) is expected


@pytest.mark.parametrize("command", [
    "node .gitnexus/run.cjs detect-changes --scope all",
    "bash .claude/skills/buildidea/gate.sh gitnexus detect_changes",
    "npx gitnexus@latest detect-changes",
])
def test_detect_classifier_both_spellings(command):
    assert pc.is_detect(_bash(command)) is True
    assert pc.is_impact(_bash(command)) is False


def test_detect_classifier_mcp():
    assert pc.is_detect(_mcp("detect_changes")) is True


@pytest.mark.parametrize("command,expected", [
    ("git -C x commit -m y", True),
    ("git commit --amend", True),
    ("cd a && git commit -m z", True),
    ("git log --grep commit", False),
    ("git status", False),
    ("git --no-pager commit -m y", True),
    ("(cd a; git commit -m z)", True),
    ("cd x\ngit commit -m y", True),
    ('git add -A && git commit -m "$(cat <<\'EOF\'\nSubject\n\nbody\nEOF\n)"', True),
    # a commit named in text, or another git verb, is not a commit
    ("echo git commit", False),
    ("gh pr create --body 'run git commit'", False),
    ("cat <<'EOF'\ngit commit\nEOF", False),
    ("git commit-tree x", False),
])
def test_commit_classifier(command, expected):
    assert pc.is_commit(_bash(command)) is expected


def test_code_edit_classifier():
    assert pc.is_code_edit(_edit("/a/x.py")) is True
    assert pc.is_code_edit(_edit("/a/x.swift", name="MultiEdit")) is True
    assert pc.is_code_edit(_edit("/a/x.md")) is False
    assert pc.is_code_edit(_edit("/a/x.py", name="Write")) is False


def test_close_out_classifier():
    assert pc.is_close_out(_bash(CLOSE)) is True
    assert pc.is_close_out(_bash("SCRATCH=/s " + CLOSE)) is True
    assert pc.is_close_out(_bash("ls")) is False
    # naming the script is not running it
    assert pc.is_close_out(
        _bash("ls .claude/skills/buildidea/close-out.sh")) is False
    assert pc.is_close_out(_bash("git commit -m 'run close-out.sh'")) is False


def test_one_command_that_checks_then_commits_does_both_in_order():
    call = _bash(DETECT + " && " + COMMIT)
    assert pc.events(call) == ["detect", "commit"]
    assert _check([call])["rules"]["detect_before_commit"] == "kept"
    # the check spent on that commit does not cover a later one
    later = _check([call, _bash(COMMIT, 1)])
    assert later["rules"]["detect_before_commit"] == "missed"


def test_a_commit_message_naming_the_check_is_only_a_commit():
    call = _bash('git commit -m "ran gitnexus detect-changes; ok"')
    assert pc.events(call) == ["commit"]
    assert _check([call])["rules"]["detect_before_commit"] == "missed"


def test_impact_rule_outcomes():
    kept = _check([_bash(IMPACT, 1), _edit("/a.py", 2)])
    assert kept["rules"]["impact_before_edit"] == "kept"
    missed = _check([_edit("/a.py", 1), _bash(IMPACT, 2)])
    assert missed["rules"]["impact_before_edit"] == "missed"
    assert _check([_edit("/a.md", 1)])["rules"]["impact_before_edit"] \
        == "not_applicable"
    assert _check([_edit("/a.py", 1)], code_index=False)["rules"][
        "impact_before_edit"] == "not_applicable"


def test_calls_are_ordered_by_time_not_by_file():
    reading = _check([_edit("/a.py", 5), _bash(IMPACT, 1)])
    assert reading["rules"]["impact_before_edit"] == "kept"


def test_detect_rule_outcomes():
    ok = _check([_bash(DETECT, 1), _bash(COMMIT, 2), _bash(DETECT, 3),
                 _bash(COMMIT, 4)])
    assert ok["rules"]["detect_before_commit"] == "kept"
    bad = _check([_bash(DETECT, 1), _bash(COMMIT, 2), _bash(COMMIT, 3)])
    assert bad["rules"]["detect_before_commit"] == "missed"
    assert _check([_bash("ls", 1)])["rules"]["detect_before_commit"] \
        == "not_applicable"
    assert _check([_bash(COMMIT, 1)], code_index=False)["rules"][
        "detect_before_commit"] == "not_applicable"


def test_close_out_rule_outcomes():
    assert _check([_bash(CLOSE, 1)])["rules"]["close_out"] == "kept"
    assert _check([_bash("ls", 1)])["rules"]["close_out"] == "missed"
    assert _check([], shared=True)["rules"]["close_out"] == "not_applicable"
    assert _check([], pack=False)["rules"]["close_out"] == "not_applicable"


def test_counts_in_the_reading():
    reading = _check([_edit("/a.py", 1), _bash(IMPACT, 2), _bash(CLOSE, 3)])
    assert reading["v"] == 1 and reading["calls"] == 3
    assert reading["kept"] == 1 and reading["applicable"] == 2


def test_encode_decode_round_trip_and_garbage():
    reading = _check([_edit("/a.py", 1), _bash(CLOSE, 2)])
    back = pc.decode(pc.encode(reading))
    assert back["rules"] == reading["rules"]
    assert pc.decode("") is None and pc.decode("{not json") is None
    assert pc.decode("[1]") is None
    assert pc.encode(None) == "" and pc.encode({"rules": 3}) == ""


def test_counts_are_recomputed_never_trusted():
    raw = json.dumps({"v": 1, "rules": {"close_out": "kept",
                                        "impact_before_edit": "missed"},
                      "kept": 9, "applicable": 9})
    back = pc.decode(raw)
    assert back["kept"] == 1 and back["applicable"] == 2


def test_an_unknown_rule_id_is_kept_and_worded():
    raw = json.dumps({"v": 2, "rules": {"close_out": "kept",
                                        "new_rule_here": "missed",
                                        "odd": "bogus"}})
    back = pc.decode(raw)
    assert "odd" not in back["rules"]
    assert pc.words(back) == "Procedure: 1 of 2 kept; missed: new rule here"


def test_words_for_each_shape():
    assert pc.words(None) == ""
    assert pc.words(_check([])) .startswith("Procedure: ")
    none = {"rules": {"close_out": "not_applicable"}}
    assert pc.words(pc.decode(json.dumps(none))) == \
        "Procedure: no rule applied to this run"
    allk = _check([_bash(CLOSE, 1)], code_index=False)
    assert pc.words(allk) == "Procedure: 1 of 1 kept"
    two = _check([_edit("/a.py", 1), _bash(DETECT, 2), _bash(COMMIT, 3),
                  _bash(CLOSE, 4)])
    assert pc.words(two) == \
        "Procedure: 2 of 3 kept; missed: impact before edit"


def test_analytics_props_four_shapes():
    assert pc.analytics_props(None) == {"procedure": "not_checked",
                                        "procedure_missed": "none"}
    none = pc.decode(json.dumps({"rules": {"close_out": "not_applicable"}}))
    assert pc.analytics_props(none)["procedure"] == "none_applied"
    ok = _check([_bash(CLOSE, 1)], code_index=False)
    assert pc.analytics_props(ok) == {"procedure": "all_kept",
                                      "procedure_missed": "none"}
    one = _check([_edit("/a.py", 1)], pack=False)
    assert pc.analytics_props(one) == {"procedure": "some_missed",
                                       "procedure_missed": "impact_before_edit"}
    many = _check([_edit("/a.py", 1)])
    assert pc.analytics_props(many)["procedure_missed"] == "several"


# --- the daemon seam: a finished card carries which rules its run kept -----

def _row(ts, name, **given):
    return {"type": "assistant", "timestamp": ts, "message": {"content": [
        {"type": "tool_use", "id": "i" + ts, "name": name, "input": given}]}}


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


async def _collect(tmp_path, monkeypatch, *, provider=None, transcript=True,
                   tooling=True, looked=None):
    root = tmp_path / "repo"
    root.mkdir(parents=True)
    if tooling:
        (root / ".gitnexus").mkdir()
        pack = root / ".claude" / "skills" / "buildidea"
        pack.mkdir(parents=True)
        (pack / "close-out.sh").write_text("#!/bin/sh\n")
    main = tmp_path / "proj" / "s1.jsonl"
    _write(main, [_row("2030-01-01T00:00:30.000Z", "Bash",
                       command=IMPACT)])
    _write(main.parent / "s1" / "subagents" / "agent-a.jsonl", [
        _row("2030-01-01T00:00:10.000Z", "Edit", file_path="/x/x.py"),
        _row("2030-01-01T00:01:00.000Z", "Bash", command=DETECT),
        _row("2030-01-01T00:02:00.000Z", "Bash", command=COMMIT),
        _row("2030-01-01T00:03:00.000Z", "Bash", command=CLOSE)])
    # a call before the card's run began is not the run's
    _write(main.parent / "s1" / "subagents" / "agent-b.jsonl", [
        _row("2029-12-31T00:00:00.000Z", "Edit", file_path="/old.py")])
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    try:
        async def git(argv, r, *, truncate=False):
            return True, b"", ""

        d._run_git = git
        d._publish_board = AsyncMock()
        logged = []
        monkeypatch.setattr(d, "_log_card_event",
                            lambda card, kind, session_id="", **detail:
                            logged.append((kind, detail)))
        monkeypatch.setattr(enrollment, "root_enrolled", lambda cwd: str(root))
        def _transcript(sid):
            if looked is not None:
                looked.append(sid)
            return str(main) if transcript else ""

        monkeypatch.setattr(d, "_claude_transcript", _transcript)
        if provider:
            monkeypatch.setattr(d, "_session_provider", lambda sid: provider)
        card, detail = store.create({"title": "t", "project": "p",
                                     "root": str(root), "tool": "claude"})
        assert card is not None, detail
        run_at = 1893456000.0 - 3600  # 2029-12-31T23:00:00Z
        store.open_run(card["id"], run_at, str(root), "abc")
        await d._collect_work_record(card["id"], "s1", str(root), run_at,
                                     "quiet", "", "")
        return store.run_for(card["id"]), logged
    finally:
        store.close()


@pytest.mark.asyncio
async def test_collect_stores_which_rules_the_run_kept(tmp_path, monkeypatch):
    record, logged = await _collect(tmp_path, monkeypatch)
    rules = record["procedure"]["rules"]
    assert rules == {"impact_before_edit": "missed",
                     "detect_before_commit": "kept", "close_out": "kept"}
    assert pc.words(record["procedure"]) == \
        "Procedure: 2 of 3 kept; missed: impact before edit"
    (event,) = [d for k, d in logged if k == "card_work_recorded"]
    assert event["procedure"] == "some_missed"
    assert event["procedure_missed"] == "impact_before_edit"


@pytest.mark.asyncio
async def test_collect_a_codex_run_stores_nothing(tmp_path, monkeypatch):
    record, logged = await _collect(tmp_path, monkeypatch, provider="codex")
    assert record["procedure"] is None
    (event,) = [d for k, d in logged if k == "card_work_recorded"]
    assert event["procedure"] == "not_checked"


@pytest.mark.asyncio
async def test_collect_a_missing_transcript_stores_nothing(tmp_path, monkeypatch):
    record, _ = await _collect(tmp_path, monkeypatch, transcript=False)
    assert record["procedure"] is None


@pytest.mark.asyncio
async def test_collect_without_index_or_pack_reads_no_transcript(
        tmp_path, monkeypatch):
    # No rule can apply, so no transcript is looked for: its search can walk
    # every account's projects folder, and the worktree release waits on it.
    looked = []
    record, logged = await _collect(tmp_path, monkeypatch, tooling=False,
                                    looked=looked)
    assert looked == []
    assert record["procedure"]["applicable"] == 0
    assert pc.words(record["procedure"]) == \
        "Procedure: no rule applied to this run"
    (event,) = [d for k, d in logged if k == "card_work_recorded"]
    assert event["procedure"] == "none_applied"
