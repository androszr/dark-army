"""Stuck turns: the counter, the row's signal, the run-health reading, the
nudge policy and judge parsing, and the daemon path with a stubbed judge and
channel (`docs/session-state-contract.md`, *Stuck turns and the nudge*)."""
import asyncio
import json

import pytest

from dark_army_daemon import run_health as rh
from dark_army_daemon import signals as sg
from dark_army_daemon import stuck_turn as st
from dark_army_daemon import steering
from dark_army_daemon.daemon import BobDaemon

CUTS = ("default", rh.DEFAULT_TYPICAL, rh.DEFAULT_LARGE)
FAILED = "Exit code 1\nmake: *** [test] Error 1"


# ── the counter ──────────────────────────────────────────────────────────────

def test_three_identical_failures_count_three_and_two_then_other_counts_two():
    c = st.TurnCounter()
    assert [c.note_failure("s", "a", {"tool": "Bash"}) for _ in range(3)] \
        == [1, 2, 3]
    c = st.TurnCounter()
    c.note_failure("s", "a", None)
    c.note_failure("s", "a", None)
    assert c.note_failure("s", "b", None) == 2
    assert c.best("s") == 2


def test_a_new_turn_starts_the_count_again_and_forget_drops_it():
    c = st.TurnCounter()
    for _ in range(3):
        c.note_failure("s", "a", {"tool": "Bash"})
    assert c.sample("s")["repeats"] == 3
    turn = c.turn("s")
    assert c.new_turn("s") == turn + 1
    assert c.best("s") == 0 and c.sample("s") is None
    assert c.note_failure("s", "a", None) == 1
    c.forget("s")
    assert not c.known("s") and c.turn("s") == 0


def test_the_thresholds_agree():
    assert st.STUCK_REPEATS == sg.STUCK_REPEATS == rh.STUCK_REPEATS_WORRY == 3


# ── the row's signal and the run-health line ─────────────────────────────────

def test_signal_and_run_health_agree_on_three():
    row = {"session_id": "s", "provider": "claude", "stuck_repeats": 3,
           "stats": {"assistant_messages": 10}, "metrics": {}}
    found = sg.evaluate_agent(dict(row, idle_seconds=0.0, current_tool="",
                                   subagents=0), "running")
    assert "stuck-turn" in {s.rule for s in found}
    out = rh.compose(row, {}, None, CUTS)
    assert out["attention"] is True and out["stuck"] == 3
    quiet = rh.compose(dict(row, stuck_repeats=2), {}, None,
                       CUTS)
    assert quiet["attention"] is False and "stuck" not in quiet
    for repeats, category in ((2, "running"), (5, "sleeping")):
        assert "stuck-turn" not in {s.rule for s in sg.evaluate_agent(
            {"session_id": "s", "stuck_repeats": repeats, "metrics": {},
             "stats": {}}, category)}


# ── the nudge policy ─────────────────────────────────────────────────────────

def _row(**over):
    row = {"session_id": "s1", "category": "running", "provider": "claude",
           "stuck_repeats": 3, "turn": 1, "question": None, "prompt": False,
           "channel": True}
    row.update(over)
    return row


def test_the_policy_picks_a_stuck_running_claude_row_with_a_channel():
    assert st.NudgePolicy().consider([_row()], True, 0.0) == ["s1"]


@pytest.mark.parametrize("over", [
    {"category": "waiting"}, {"category": "sleeping"}, {"provider": "codex"},
    {"provider": "grok"}, {"stuck_repeats": 2}, {"channel": False},
    {"question": {"q": 1}}, {"prompt": True}, {"session_id": ""}])
def test_the_policy_skips(over):
    assert st.NudgePolicy().consider([_row(**over)], True, 0.0) == []


def test_the_policy_is_off_when_the_switch_is():
    assert st.NudgePolicy().consider([_row()], False, 0.0) == []


def test_the_policy_judges_once_a_turn():
    policy = st.NudgePolicy()
    policy.mark("s1", 1, "pending")
    assert policy.consider([_row(turn=1)], True, 0.0) == []
    assert policy.consider([_row(turn=2)], True, 0.0) == ["s1"]
    policy.forget("s1")
    assert policy.consider([_row(turn=1)], True, 0.0) == ["s1"]


# ── the judge ─────────────────────────────────────────────────────────────────

def test_parse_judgement_reads_the_number_and_the_cost():
    raw = json.dumps({"type": "result", "result": "82",
                      "total_cost_usd": 0.0012})
    assert st.parse_judgement(raw) == (82, 0.0012)
    assert st.parse_judgement(json.dumps({"result": " 70% "}))[0] == 70


@pytest.mark.parametrize("raw", [
    "garbage", "", None, "[1]", json.dumps({"result": "very likely"}),
    json.dumps({"result": "101"}), json.dumps({"result": "2 of 3, 80"}),
    json.dumps({"result": None}), json.dumps({"result": True})])
def test_parse_judgement_fails_closed(raw):
    assert st.parse_judgement(raw)[0] is None


def test_sixty_nine_does_not_clear_the_floor_and_seventy_does():
    assert st.NUDGE_FLOOR_PCT == 70
    assert 69 < st.NUDGE_FLOOR_PCT <= 70


def test_the_judge_is_hardened_and_its_prompt_is_data_only():
    argv = st.judge_argv("/bin/claude")
    # The prompt never rides the command line: `claude -p` reads stdin.
    assert argv[:2] == ["/bin/claude", "-p"] and "p" not in argv[2:3]
    assert "--tools" in argv and argv[argv.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv
    assert argv[-2:] == ["--output-format", "json"]
    prompt = st.judge_prompt({"tool": "Bash", "command": "make test",
                              "error": "boom", "repeats": 3})
    assert "make test" in prompt and "boom" in prompt and "3" in prompt
    assert "number only" in prompt


def test_the_nudge_words_are_fixed_and_carry_no_marker():
    assert "<!--" not in st.NUDGE_TEXT and "bob" not in st.NUDGE_TEXT.lower()
    assert st.NUDGE_TEXT.startswith("Dark Army noticed")


def test_the_steering_kind_is_memory_only():
    kind = steering.KINDS["stuck_nudge"]
    assert (kind.durable, kind.replay, kind.journal) == (False, False, "")


# ── the daemon path ───────────────────────────────────────────────────────────

def _daemon(tmp_path):
    return BobDaemon(headless=True, sessions_path=tmp_path / "sessions.json")


def _line(row):
    return json.dumps(row) + "\n"


def _use(ident, command):
    return _line({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": ident, "name": "Bash",
         "input": {"command": command}}]}})


def _result(ident, text, error=True):
    return _line({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": ident, "content": text,
         "is_error": error}]}})


async def _settle(d):
    for _ in range(50):
        tasks = list(d._economy_tasks())
        if not tasks:
            return
        await asyncio.gather(*tasks)


def _msg(event, path, sid="s1", **extra):
    msg = {"event": event, "session_id": sid, "cwd": "/x/proj",
           "transcript_path": str(path), "provider": "claude",
           "hook": extra.pop("hook", ""), "pid": 4242}
    msg.update(extra)
    return msg


async def _stuck_session(d, path, times=3, command="make test"):
    await d._handle_message(_msg("session_start", path, hook="SessionStart"))
    await _settle(d)
    with open(path, "a", encoding="utf-8") as f:
        for n in range(times):
            f.write(_use("t%d" % n, command))
            f.write(_result("t%d" % n, FAILED))
    await d._handle_message(_msg("tool_use", path, tool_name="Bash",
                                 hook="PreToolUse"))
    await _settle(d)


def test_three_identical_failing_results_make_the_row_stuck(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("", encoding="utf-8")
    d = _daemon(tmp_path)

    async def go():
        await _stuck_session(d, path)
        return list(d._collect_agent_stubs())

    stubs = {s["session_id"]: s for s in asyncio.run(go())}
    assert d._session_states["s1"]["stuck_repeats"] == 3
    assert stubs["s1"]["stuck_repeats"] == 3
    out = rh.compose(dict(stubs["s1"], stats={}, metrics={}), {}, None,
                     CUTS)
    assert out["attention"] is True and out["stuck"] == 3


def test_two_failures_are_not_stuck_and_a_new_prompt_clears_the_count(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("", encoding="utf-8")
    d = _daemon(tmp_path)

    async def go():
        await _stuck_session(d, path, times=2)
        assert d._session_states["s1"].get("stuck_repeats", 0) == 0
        await _stuck_session_more(d, path)
        assert d._session_states["s1"]["stuck_repeats"] == 3
        await d._handle_message(_msg("dismiss", path, hook="UserPromptSubmit"))
        await _settle(d)

    async def _stuck_session_more(d, path):
        with open(path, "a", encoding="utf-8") as f:
            f.write(_use("x", "make test"))
            f.write(_result("x", FAILED))
        await d._handle_message(_msg("tool_use", path, tool_name="Bash",
                                     hook="PreToolUse"))
        await _settle(d)

    asyncio.run(go())
    assert d._session_states["s1"]["stuck_repeats"] == 0


def test_the_switch_off_counts_nothing(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("", encoding="utf-8")
    d = _daemon(tmp_path)
    d.set_stuck_turn_enabled(False)
    asyncio.run(_stuck_session(d, path))
    assert d._session_states["s1"].get("stuck_repeats", 0) == 0


def test_old_turns_are_never_read_when_the_session_is_met_mid_run(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("".join(_use("o%d" % n, "make test")
                            + _result("o%d" % n, FAILED) for n in range(5)),
                    encoding="utf-8")
    d = _daemon(tmp_path)

    async def go():
        await d._handle_message(_msg("tool_use", path, tool_name="Bash",
                                     hook="PreToolUse"))
        await _settle(d)

    asyncio.run(go())
    assert d._session_states["s1"].get("stuck_repeats", 0) == 0


def test_forget_session_clears_all_four_maps(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("", encoding="utf-8")
    d = _daemon(tmp_path)

    async def go():
        await _stuck_session(d, path)
        d._nudge_policy().mark("s1", 1, "pending")
        assert "s1" in d._economy_recs() and d._stuck_counter().known("s1")
        d._forget_session("s1", "ended")

    asyncio.run(go())
    assert "s1" not in d._economy_recs()
    assert not d._stuck_counter().known("s1")
    assert "s1" not in d._economy_published()
    assert not d._nudge_policy().judged_this_turn("s1", 1)


# ── the nudge, with the judge and the channel stubbed ─────────────────────────

class _Tracker:
    """Stands in for `BobDaemon.analytics()`: what would be sent."""

    def __init__(self, events):
        self.events = events

    def track(self, event, props=None, **kw):
        self.events.append((event, props or {}))
        return True



class _Rig:
    def __init__(self, tmp_path, monkeypatch, answer="82", channel=True):
        self.path = tmp_path / "t.jsonl"
        self.path.write_text("", encoding="utf-8")
        self.d = _daemon(tmp_path)
        self.pushes = []
        self.judged = []
        self.events = []
        d = self.d

        async def judge(sample):
            self.judged.append(sample)
            return json.dumps({"result": answer, "total_cost_usd": 0.002})

        async def push(sid, text, meta=None):
            self.pushes.append((sid, text, meta))
            return True

        monkeypatch.setattr(d, "_run_stuck_judge", judge)
        monkeypatch.setattr(d, "push_channel_event", push)
        monkeypatch.setattr(
            d, "_channel_for_session",
            (lambda sid: {"port": 1}) if channel else (lambda sid: None))
        monkeypatch.setattr(d, "analytics", lambda: _Tracker(self.events))
        d.set_stuck_nudge_enabled(True)

    def snapshot(self):
        return {"running": [{"session_id": "s1", "provider": "claude",
                             "stuck_repeats": self.d._session_states["s1"]
                             .get("stuck_repeats", 0)}]}

    async def tick(self):
        self.d._decide_stuck_nudges(self.snapshot())
        await self.d._flush_stuck_nudges()
        await _settle(self.d)
        # The steering lane runs the work after the judge task finishes.
        for _ in range(20):
            await asyncio.sleep(0)
        await _settle(self.d)

    def sent(self):
        return [p["outcome"] for e, p in self.events if e == "stuck_nudge_sent"]


def test_nudge_one_push_at_or_above_the_floor(tmp_path, monkeypatch):
    rig = _Rig(tmp_path, monkeypatch, answer="70")

    async def go():
        await _stuck_session(rig.d, rig.path)
        await rig.tick()

    asyncio.run(go())
    assert len(rig.judged) == 1
    assert rig.pushes == [("s1", st.NUDGE_TEXT, {"kind": "fleet"})]
    assert rig.sent() == ["delivered"]
    judged = [p for e, p in rig.events if e == "stuck_nudge_judged"][0]
    assert judged["verdict"] == "stuck" and judged["confidence_pct"] == 70
    assert judged["cost_microusd"] == 2000


def test_nudge_none_below_the_floor(tmp_path, monkeypatch):
    rig = _Rig(tmp_path, monkeypatch, answer="69")

    async def go():
        await _stuck_session(rig.d, rig.path)
        await rig.tick()

    asyncio.run(go())
    assert rig.pushes == [] and rig.sent() == []
    assert [p["verdict"] for e, p in rig.events
            if e == "stuck_nudge_judged"] == ["not_stuck"]


def test_nudge_never_twice_in_one_turn(tmp_path, monkeypatch):
    rig = _Rig(tmp_path, monkeypatch)

    async def go():
        await _stuck_session(rig.d, rig.path)
        await rig.tick()
        await rig.tick()
        await rig.tick()

    asyncio.run(go())
    assert len(rig.judged) == 1 and len(rig.pushes) == 1


def test_nudge_a_new_turn_may_be_nudged_again(tmp_path, monkeypatch):
    rig = _Rig(tmp_path, monkeypatch)

    async def go():
        await _stuck_session(rig.d, rig.path)
        await rig.tick()
        await rig.d._handle_message(_msg("dismiss", rig.path,
                                         hook="UserPromptSubmit"))
        await _settle(rig.d)
        with open(rig.path, "a", encoding="utf-8") as f:
            for n in range(3):
                f.write(_use("n%d" % n, "make test"))
                f.write(_result("n%d" % n, FAILED))
        await rig.d._handle_message(_msg("tool_use", rig.path,
                                         tool_name="Bash", hook="PreToolUse"))
        await _settle(rig.d)
        await rig.tick()

    asyncio.run(go())
    assert len(rig.pushes) == 2


def test_nudge_off_by_default_and_when_the_switch_is_off(tmp_path, monkeypatch):
    assert BobDaemon._stuck_nudge_enabled is False
    rig = _Rig(tmp_path, monkeypatch)
    rig.d.set_stuck_nudge_enabled(False)

    async def go():
        await _stuck_session(rig.d, rig.path)
        await rig.tick()

    asyncio.run(go())
    assert rig.judged == [] and rig.pushes == []


def test_nudge_no_channel_is_never_judged_and_never_typed(tmp_path, monkeypatch):
    rig = _Rig(tmp_path, monkeypatch, channel=False)

    async def go():
        await _stuck_session(rig.d, rig.path)
        await rig.tick()

    asyncio.run(go())
    assert rig.judged == [] and rig.pushes == []


def test_nudge_no_channel_by_the_time_the_lane_runs(tmp_path, monkeypatch):
    rig = _Rig(tmp_path, monkeypatch)

    async def go():
        await _stuck_session(rig.d, rig.path)
        rig.d._decide_stuck_nudges(rig.snapshot())
        monkeypatch.setattr(rig.d, "_channel_for_session", lambda sid: None)
        await rig.d._flush_stuck_nudges()
        await _settle(rig.d)
        for _ in range(20):
            await asyncio.sleep(0)
        await _settle(rig.d)

    asyncio.run(go())
    assert rig.pushes == [] and rig.sent() == ["no_channel"]


def test_nudge_turn_moved_when_a_prompt_lands_before_the_lane_runs(tmp_path, monkeypatch):
    rig = _Rig(tmp_path, monkeypatch)

    async def go():
        await _stuck_session(rig.d, rig.path)
        rig.d._decide_stuck_nudges(rig.snapshot())
        await rig.d._flush_stuck_nudges()
        await rig.d._handle_message(_msg("dismiss", rig.path,
                                         hook="UserPromptSubmit"))
        await _settle(rig.d)
        for _ in range(20):
            await asyncio.sleep(0)
        await _settle(rig.d)

    asyncio.run(go())
    assert rig.pushes == [] and rig.sent() == ["turn_moved"]


def test_a_failed_judge_sends_nothing(tmp_path, monkeypatch):
    rig = _Rig(tmp_path, monkeypatch, answer="not a number")

    async def go():
        await _stuck_session(rig.d, rig.path)
        await rig.tick()

    asyncio.run(go())
    assert rig.pushes == []
    assert [p["verdict"] for e, p in rig.events
            if e == "stuck_nudge_judged"] == ["failed"]


def test_a_stuck_turn_reports_its_ending_once(tmp_path, monkeypatch):
    rig = _Rig(tmp_path, monkeypatch, answer="10")

    async def go():
        await _stuck_session(rig.d, rig.path)
        await rig.d._handle_message(_msg("dismiss", rig.path,
                                         hook="UserPromptSubmit"))
        await _settle(rig.d)
        await rig.d._handle_message(_msg("dismiss", rig.path,
                                         hook="UserPromptSubmit"))
        await _settle(rig.d)

    asyncio.run(go())
    names = [e for e, _ in rig.events]
    assert names.count("stuck_turn_detected") == 1
    assert names.count("stuck_turn_ended") == 1
    detected = [p for e, p in rig.events if e == "stuck_turn_detected"][0]
    assert detected == {"repeats": 3, "tool": "bash"}
    ended = [p for e, p in rig.events if e == "stuck_turn_ended"][0]
    assert ended == {"recovered": False, "nudged": False}


def test_the_judge_seam_returns_nothing_without_a_claude_binary(tmp_path, monkeypatch):
    from dark_army_daemon import agents_poll
    d = _daemon(tmp_path)
    monkeypatch.setattr(agents_poll, "find_claude_binary", lambda: None)
    assert asyncio.run(d._run_stuck_judge({"tool": "Bash"})) is None


# ── the judge sees no secrets and the prompt stays off argv ──────────────────

def test_the_judge_prompt_sends_only_a_clean_bash_command():
    clean = st.judge_prompt({"tool": "Bash", "command": "make test",
                             "error": "boom", "repeats": 3})
    assert "command: make test" in clean
    secret = st.judge_prompt({"tool": "Bash", "repeats": 3, "error": "boom",
                              "command": "curl -H 'Authorization: Bearer abc' x"})
    assert "Bearer" not in secret and "command: \n" in secret
    token = st.judge_prompt({"tool": "Bash", "repeats": 3, "error": "boom",
                             "command": "run 0123456789abcdef0123456789abcdef0123"})
    assert "0123456789abcdef" not in token
    other = st.judge_prompt({"tool": "mcp__x__y", "command": '{"q": "hello"}',
                             "error": "boom", "repeats": 3})
    assert "hello" not in other and "tool: mcp__x__y" in other
    leak = st.judge_prompt({"tool": "Bash", "command": "make", "repeats": 3,
                            "error": "bad api_key sk-123"})
    assert "api_key" not in leak and "sk-123" not in leak


def test_the_judge_is_run_with_the_prompt_on_stdin(tmp_path, monkeypatch):
    from dark_army_daemon import agents_poll
    d = _daemon(tmp_path)
    monkeypatch.setattr(agents_poll, "find_claude_binary", lambda: "/bin/claude")
    seen = {}

    class Proc:
        returncode = 0

        async def communicate(self, data=None):
            seen["stdin"] = data
            return b'{"result": "80"}', b""

    async def fake_exec(*argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return Proc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    out = asyncio.run(d._run_stuck_judge(
        {"tool": "Bash", "command": "make test", "error": "boom", "repeats": 3}))
    assert out == '{"result": "80"}'
    assert b"make test" in seen["stdin"]
    assert not any("make test" in a for a in seen["argv"])
    assert seen["kw"]["stdin"] == asyncio.subprocess.PIPE


# ── B1: a loop that comes good is not stuck ──────────────────────────────────

def _write_pairs(path, *pairs):
    with open(path, "a", encoding="utf-8") as f:
        for n, (name, given, text, err) in enumerate(pairs):
            ident = "p%d-%s" % (n, abs(hash((name, str(given)))) % 10**6)
            f.write(_line({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": ident, "name": name,
                 "input": given}]}}))
            f.write(_result(ident, text, err))


async def _feed(d, path, *pairs):
    _write_pairs(path, *pairs)
    await d._handle_message(_msg("tool_use", path, tool_name="Bash",
                                 hook="PreToolUse"))
    await _settle(d)


async def _open(d, path):
    await d._handle_message(_msg("session_start", path, hook="SessionStart"))
    await _settle(d)


RED = ("Bash", {"command": "make test"}, FAILED, True)
GREEN = ("Bash", {"command": "make test"}, "ok", False)


def test_a_success_of_the_same_command_drops_its_failures(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("", encoding="utf-8")
    d = _daemon(tmp_path)

    async def go():
        await _open(d, path)
        await _feed(d, path, RED, RED, GREEN, RED, RED)
        assert d._session_states["s1"].get("stuck_repeats", 0) == 0
        await _feed(d, path, RED)
        assert d._session_states["s1"]["stuck_repeats"] == 3

    asyncio.run(go())


def test_a_red_green_loop_with_edits_never_reaches_stuck(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("", encoding="utf-8")
    d = _daemon(tmp_path)
    edit = ("Edit", {"file_path": "a.py"}, "ok", False)

    async def go():
        await _open(d, path)
        for _ in range(4):
            await _feed(d, path, RED, RED, edit)
        assert d._session_states["s1"].get("stuck_repeats", 0) == 0

    asyncio.run(go())


def test_a_success_clears_a_stuck_row_that_was_already_up(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("", encoding="utf-8")
    d = _daemon(tmp_path)

    async def go():
        await _open(d, path)
        await _feed(d, path, RED, RED, RED)
        assert d._session_states["s1"]["stuck_repeats"] == 3
        await _feed(d, path, GREEN)
        assert d._session_states["s1"]["stuck_repeats"] == 0
        assert "s1" not in d._economy_published()

    asyncio.run(go())


def test_the_counter_clear_call_and_reset():
    c = st.TurnCounter()
    for _ in range(3):
        c.note_failure("s", "a", {"tool": "Bash"}, key="k1")
    c.note_failure("s", "b", {"tool": "Bash"}, key="k2")
    assert c.clear_call("s", "k1") == 1
    assert c.sample("s")["repeats"] == 1
    c.reset_counts("s")
    assert c.best("s") == 0 and c.sample("s") is None


# ── B2, B3, B4 ───────────────────────────────────────────────────────────────

def test_nudge_turn_moved_when_the_latest_result_succeeded(tmp_path, monkeypatch):
    rig = _Rig(tmp_path, monkeypatch)

    async def go():
        await _stuck_session(rig.d, rig.path)
        rig.d._decide_stuck_nudges(rig.snapshot())
        await rig.d._flush_stuck_nudges()
        # The agent's next result worked while the judge was thinking; the
        # stuck mark itself is left as it was.
        rig.d._economy_recs()["s1"].last_error = False
        for _ in range(20):
            await asyncio.sleep(0)
        await _settle(rig.d)
        for _ in range(20):
            await asyncio.sleep(0)
        await _settle(rig.d)

    asyncio.run(go())
    assert rig.pushes == [] and rig.sent() == ["turn_moved"]


def test_the_queue_hand_off_loses_nothing_under_a_racing_append(tmp_path):
    import threading
    d = _daemon(tmp_path)
    d.__dict__["_stuck_queue"] = []
    lock = d._stuck_queue_lock()
    total, drained = 2000, []

    def producer():
        for n in range(total):
            with lock:
                d._stuck_queue.append(("s%d" % n, 1, {}))

    t = threading.Thread(target=producer)
    t.start()
    while t.is_alive() or d._stuck_queue:
        with lock:
            drained.extend(d._stuck_queue)
            d._stuck_queue.clear()
    t.join()
    assert len(drained) == total
    assert len({row[0] for row in drained}) == total


def test_a_stop_after_a_working_result_clears_the_stuck_mark(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("", encoding="utf-8")
    d = _daemon(tmp_path)

    async def go():
        await _open(d, path)
        await _feed(d, path, RED, RED, RED)
        assert d._session_states["s1"]["stuck_repeats"] == 3
        # The turn's last result worked (a different call, so the stuck
        # count itself stands); the Stop takes the mark off.
        _write_pairs(path, ("Read", {"file_path": "x"}, "ok", False))
        await d._handle_message(_msg("add", path, hook="Stop"))
        await _settle(d)

    asyncio.run(go())
    assert d._session_states["s1"]["stuck_repeats"] == 0


def test_a_stop_after_a_failing_result_keeps_the_stuck_mark(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("", encoding="utf-8")
    d = _daemon(tmp_path)

    async def go():
        await _open(d, path)
        await _feed(d, path, RED, RED, RED)
        await d._handle_message(_msg("add", path, hook="Stop"))
        await _settle(d)

    asyncio.run(go())
    assert d._session_states["s1"]["stuck_repeats"] == 3


# ── the row and the hook message ─────────────────────────────────────────────

def test_stuck_repeats_reaches_the_snapshot_row(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("", encoding="utf-8")
    d = _daemon(tmp_path)
    asyncio.run(_stuck_session(d, path))
    snapshot = d._enrich_agent_stubs(d._collect_agent_stubs())
    rows = [e for entries in snapshot.values() for e in entries
            if e.get("session_id") == "s1"]
    assert rows and rows[0]["stuck_repeats"] == 3


def test_an_mcp_pre_tool_use_message_carries_its_tool_name():
    from dark_army_daemon.protocol import hook_payload_to_daemon_message
    msg = hook_payload_to_daemon_message({
        "hook_event_name": "PreToolUse", "session_id": "s1",
        "tool_name": "mcp__github__create_issue", "cwd": "/x"})
    assert msg["event"] == "tool_use"
    assert msg["tool_name"] == "mcp__github__create_issue"
