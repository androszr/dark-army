"""The Terminal app launcher: the spool, the one string Terminal is handed,
the receipt, and the AppleScript for Jump and Close.

Every subprocess seam is a stub: no window opens and no `ps` runs. The
property that matters is `dispatch.py`'s property 5 — a hostile prompt
appears in no `osascript` argument at all.
"""

from __future__ import annotations

import json
import os
import stat

import pytest

from dark_army_daemon import (dispatch, origin, paths, subprocess_env,
                              terminal_app)

HOSTILE = "he said \"hi\" 'there' $(touch /tmp/pwned) `id`; \\ \n next line"


@pytest.fixture(autouse=True)
def _spool_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "LAUNCH_SPOOL_DIR", tmp_path / "launch")
    monkeypatch.setattr(paths, "ensure_state_dir", lambda: tmp_path)
    terminal_app._terminal_cache.clear()


def test_the_spool_round_trips_at_0600_in_a_0700_folder(tmp_path):
    stamp = origin.stamp("card-start", "abc", "")
    token = terminal_app.write_spool(["/bin/claude", HOSTILE], str(tmp_path), stamp)
    assert terminal_app.TOKEN_RE.match(token)
    path = paths.LAUNCH_SPOOL_DIR / f"{token}.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(paths.LAUNCH_SPOOL_DIR.stat().st_mode) == 0o700
    body = json.loads(path.read_text())
    assert body == {"argv": ["/bin/claude", HOSTILE], "cwd": str(tmp_path),
                    "env": {origin.ENV_VAR: stamp}}


def test_no_stamp_means_no_environment(tmp_path):
    token = terminal_app.write_spool(["/bin/claude"], str(tmp_path))
    body = json.loads((paths.LAUNCH_SPOOL_DIR / f"{token}.json").read_text())
    assert body["env"] == {}


@pytest.mark.parametrize("argv", [[], ["/bin/x", 3], None])
def test_a_bad_argv_writes_nothing(tmp_path, argv):
    with pytest.raises(OSError):
        terminal_app.write_spool(argv, str(tmp_path))
    assert not list(paths.LAUNCH_SPOOL_DIR.glob("*.json")) \
        if paths.LAUNCH_SPOOL_DIR.exists() else True


def test_tokens_are_sixteen_hex_digits_and_distinct(tmp_path):
    tokens = {terminal_app.write_spool(["/bin/x"], str(tmp_path)) for _ in range(5)}
    assert len(tokens) == 5
    assert all(terminal_app.TOKEN_RE.match(t) for t in tokens)
    for bad in ("", "xyz", "0123456789abcdeg", "0123456789ABCDEF",
                "0123456789abcdef0", "../../etc/passwd"):
        assert not terminal_app.TOKEN_RE.match(bad)
        with pytest.raises(ValueError):
            terminal_app.command_for(bad)


def test_what_terminal_is_handed_is_the_template_and_a_token_only(tmp_path):
    token = terminal_app.write_spool(["/bin/claude", HOSTILE], str(tmp_path / "wt"),
                                     "stamp")
    argv = terminal_app.open_script(token)
    assert argv[0] == "osascript"
    scripts = [argv[i + 1] for i, a in enumerate(argv) if a == "-e"]
    blob = "\n".join(scripts)
    assert terminal_app.TERMINAL_APP_COMMAND.format(token=token).replace(
        '"', '\\"') in blob
    for forbidden in (HOSTILE, "claude", "pwned", "stamp", str(tmp_path), "next line"):
        assert forbidden not in blob, forbidden
    assert not any(HOSTILE in part for part in argv)


@pytest.mark.asyncio
async def test_open_window_runs_osascript_and_maps_a_denied_permission(monkeypatch):
    seen = []

    class Proc:
        returncode = 0

        async def communicate(self):
            return b"", self.err
        err = b""

    async def fake_exec(*argv, **kw):
        seen.append(argv)
        return Proc()
    monkeypatch.setattr(terminal_app.asyncio, "create_subprocess_exec", fake_exec)
    assert await terminal_app.open_window("0123456789abcdef") == (True, "opened")
    assert seen[0][0] == "osascript"

    Proc.returncode = 1
    Proc.err = b"execution error: Not authorized to send Apple events (-1743)"
    ok, detail = await terminal_app.open_window("0123456789abcdef")
    assert not ok and detail == terminal_app.TERMINAL_APP_AUTOMATION_REFUSAL
    assert "Automation" in detail

    Proc.err = b"some other failure\nlast line"
    ok, detail = await terminal_app.open_window("0123456789abcdef")
    assert not ok and "last line" in detail


@pytest.mark.asyncio
async def test_a_missing_osascript_is_a_refusal_in_words(monkeypatch):
    async def boom(*a, **k):
        raise FileNotFoundError("osascript")
    monkeypatch.setattr(terminal_app.asyncio, "create_subprocess_exec", boom)
    ok, detail = await terminal_app.open_window("0123456789abcdef")
    assert not ok and detail


@pytest.mark.asyncio
async def test_the_receipt_poll_returns_the_pid_files_number(tmp_path, monkeypatch):
    token = "0123456789abcdef"
    paths.LAUNCH_SPOOL_DIR.mkdir(parents=True)
    (paths.LAUNCH_SPOOL_DIR / f"{token}.pid").write_text("4321")
    assert await terminal_app.await_receipt(token) == 4321


@pytest.mark.asyncio
async def test_the_receipt_poll_waits_then_gives_none(monkeypatch):
    monkeypatch.setattr(terminal_app, "LAUNCH_RECEIPT_SECONDS", 0.05)
    monkeypatch.setattr(terminal_app, "RECEIPT_POLL_SECONDS", 0.01)
    assert await terminal_app.await_receipt("0123456789abcdef") is None


@pytest.mark.asyncio
async def test_a_receipt_that_arrives_late_is_still_read(monkeypatch):
    token = "0123456789abcdef"
    paths.LAUNCH_SPOOL_DIR.mkdir(parents=True)
    monkeypatch.setattr(terminal_app, "RECEIPT_POLL_SECONDS", 0.01)
    real_sleep = terminal_app.asyncio.sleep
    calls = []

    async def sleep(seconds):
        calls.append(seconds)
        if len(calls) == 2:
            (paths.LAUNCH_SPOOL_DIR / f"{token}.pid").write_text("99")
        await real_sleep(0)
    monkeypatch.setattr(terminal_app.asyncio, "sleep", sleep)
    assert await terminal_app.await_receipt(token) == 99


def test_the_sweep_removes_only_old_launch_files(tmp_path):
    folder = paths.LAUNCH_SPOOL_DIR
    folder.mkdir(parents=True)
    old_json = folder / "0123456789abcdef.json"
    old_pid = folder / "0123456789abcdef.pid"
    fresh = folder / "fedcba9876543210.json"
    stranger = folder / "notes.txt"
    for p in (old_json, old_pid, fresh, stranger):
        p.write_text("x")
    long_ago = 1_000_000
    for p in (old_json, old_pid, stranger):
        os.utime(p, (long_ago, long_ago))
    assert terminal_app.sweep_spool() == 2
    assert not old_json.exists() and not old_pid.exists()
    assert fresh.exists() and stranger.exists()


def test_discard_spool_removes_both_files_and_ignores_bad_tokens():
    folder = paths.LAUNCH_SPOOL_DIR
    folder.mkdir(parents=True)
    token = "0123456789abcdef"
    (folder / f"{token}.json").write_text("x")
    (folder / f"{token}.pid").write_text("1")
    terminal_app.discard_spool(token)
    terminal_app.discard_spool("../x")
    assert list(folder.iterdir()) == []


PS_TERMINAL = ("/bin/claude --flag HOME=/Users/x TERM_PROGRAM=Apple_Terminal "
               "TERM_SESSION_ID=w0t0p0 SHELL=/bin/zsh")
PS_VSCODE = "/bin/claude HOME=/Users/x TERM_PROGRAM=vscode"


def _fake_ps(monkeypatch, outputs, calls=None):
    def check_output(argv, **kw):
        if calls is not None:
            calls.append(argv)
        out = outputs.get("tty", "ttys007\n") if argv[-1] == "tty=" \
            else outputs[argv[argv.index("-p") + 1]]
        if isinstance(out, Exception):
            raise out
        return out.encode()
    monkeypatch.setattr(terminal_app.subprocess, "check_output", check_output)
    monkeypatch.setattr(terminal_app, "_process_started", lambda pid: 1234.5)
    monkeypatch.setattr(terminal_app, "_inherited_only", lambda pid: False)


def test_is_terminal_app_reads_term_program_and_caches_by_start_time(monkeypatch):
    calls = []
    _fake_ps(monkeypatch, {"4242": PS_TERMINAL, "4343": PS_VSCODE}, calls)
    assert terminal_app.is_terminal_app(4242) is True
    assert terminal_app.is_terminal_app(4242) is True
    assert terminal_app.owns(4242) == "/dev/ttys007"
    # One environment read and one tty read, ever, for a process's life.
    assert len(calls) == 2
    assert terminal_app.is_terminal_app(4343) is False
    assert terminal_app.is_terminal_app(4343) is False
    assert len(calls) == 3
    for junk in (None, "x", 0, -4):
        assert terminal_app.is_terminal_app(junk) is False


def test_the_tty_is_cached_beside_the_answer_so_a_snapshot_forks_nothing(monkeypatch):
    calls = []
    _fake_ps(monkeypatch, {"4242": PS_TERMINAL}, calls)
    for _ in range(5):
        assert terminal_app.owns(4242) == "/dev/ttys007"
    assert len(calls) == 2


def test_a_failed_read_is_kept_briefly_not_reforked_every_snapshot(monkeypatch):
    import subprocess
    calls = []
    outputs = {"4242": subprocess.SubprocessError("gone")}
    _fake_ps(monkeypatch, outputs, calls)
    for _ in range(4):
        assert terminal_app.is_terminal_app(4242) is False
    assert len(calls) == 1
    # After the TTL it is asked again, and a yes is believed.
    monkeypatch.setattr(terminal_app, "_FAILURE_TTL_SECONDS", 0.0)
    outputs["4242"] = PS_TERMINAL
    assert terminal_app.is_terminal_app(4242) is True


def test_a_prompt_in_the_command_line_cannot_spoof_the_environment(monkeypatch):
    spoof = ("/bin/claude TERM_PROGRAM=Apple_Terminal HOME=/Users/x "
             "TERM_PROGRAM=vscode SHELL=/bin/zsh")
    _fake_ps(monkeypatch, {"4242": spoof})
    assert terminal_app.is_terminal_app(4242) is False
    terminal_app._terminal_cache.clear()
    spoof = "/bin/claude TERM_PROGRAM=vscode HOME=/x TERM_PROGRAM=Apple_Terminal"
    _fake_ps(monkeypatch, {"4242": spoof})
    assert terminal_app.is_terminal_app(4242) is True


def test_owns_names_the_tty_only_for_a_terminal_session(monkeypatch):
    _fake_ps(monkeypatch, {"4242": PS_TERMINAL, "tty": "ttys007\n"})
    assert terminal_app.owns(4242) == "/dev/ttys007"
    _fake_ps(monkeypatch, {"4242": PS_VSCODE, "tty": "ttys007\n"})
    terminal_app._terminal_cache.clear()
    assert terminal_app.owns(4242) is None
    _fake_ps(monkeypatch, {"4242": PS_TERMINAL, "tty": "??\n"})
    terminal_app._terminal_cache.clear()
    assert terminal_app.owns(4242) is None


def _scripts(argv):
    return [argv[i + 1] for i, a in enumerate(argv) if a == "-e"]


def test_reveal_and_close_build_only_the_tty_matching_script():
    reveal = _scripts(terminal_app.reveal_script("/dev/ttys007"))
    assert 'if tty of t is "/dev/ttys007" then' in reveal
    assert "set selected of t to true" in reveal and "activate" in reveal
    close = _scripts(terminal_app.close_script("/dev/ttys007"))
    assert 'if tty of t is "/dev/ttys007" then' in close
    assert "activate" not in close
    for bad in ("/dev/ttys7; do shell script \"x\"", "ttys007", "", "/dev/tty\"",
                None, "/dev/ttys007\nx"):
        with pytest.raises(ValueError):
            terminal_app.reveal_script(bad)
        with pytest.raises(ValueError):
            terminal_app.close_script(bad)


def test_close_shuts_a_lone_tab_by_window_and_a_shared_one_by_command_w_after_rechecking():
    close = _scripts(terminal_app.close_script("/dev/ttys007"))
    guard = close.index("if (count of tabs of w) is not 1 then")
    # A tab sharing its window: select it, raise its window, then re-read the
    # front window and its selected tab before the keystroke.
    assert close[guard + 1] == "set wid to id of w"
    assert close[guard + 2] == "set selected of t to true"
    key = next(i for i, l in enumerate(close) if 'keystroke "w"' in l)
    front = close.index("if (id of front window) is not wid then")
    same = close.index('if (tty of selected tab of front window) is not '
                       '"/dev/ttys007" then')
    assert guard < front < same < key
    assert close[front + 1] == 'return "tabs"' and close[same + 1] == 'return "tabs"'
    # Without Accessibility the keystroke errors: refuse, close nothing.
    err = close.index("on error", key)
    assert close[err + 1] == 'return "tabs"'
    # A lone tab closes its window, as before.
    assert close[close.index("else", key) + 1] == "close w"
    assert not any("close t" in line or "close tab" in line for line in close)


def test_the_loop_returns_straight_after_the_action_so_a_closed_window_is_not_stepped_past():
    reveal = _scripts(terminal_app.reveal_script("/dev/ttys007"))
    act = reveal.index("activate")
    assert reveal[act + 1] == "return true" and reveal[act + 2] == "end if"
    close = _scripts(terminal_app.close_script("/dev/ttys007"))
    # The one `return true` of a close is the poll's, after the window went;
    # the template's own trailing one only follows the whole action.
    poll = close.index("if not stillThere then")
    assert close[poll + 1] == "return true"
    assert close.index("close w") < poll
    assert "return true" not in close[:poll]
    assert "set found to true" not in close and "set found to true" not in reveal


def test_close_polls_for_the_tab_to_go_and_says_pending_only_when_it_stays():
    close = _scripts(terminal_app.close_script("/dev/ttys007"))
    shut = close.index("close w")
    # The lone-tab `close w` and the shared tab's ⌘W meet at the one poll.
    assert close[shut + 1] == "end if"
    assert close[shut + 2] == f"repeat {terminal_app.CLOSE_POLL_ROUNDS} times"
    assert close[shut + 3] == f"delay {terminal_app.CLOSE_POLL_STEP_SECONDS}"
    # Longer than the old half second: Terminal's sheet needs a person, but
    # the whole close must answer inside the phone's 8 s first attempt.
    assert terminal_app.CLOSE_POLL_SECONDS == 5.0
    assert terminal_app.CLOSE_OSASCRIPT_SECONDS < 8.0
    assert terminal_app.CLOSE_OSASCRIPT_SECONDS > terminal_app.CLOSE_POLL_SECONDS
    check = close.index('if tty of t2 is "/dev/ttys007" then')
    assert close[check + 1] == "set stillThere to true"
    # A -1719 while the window list changes reads as "still there".
    err = close.index("on error", check)
    assert close[err + 1] == "set stillThere to true"
    assert close.index("try", shut) < check < err
    assert close.index('return "pending"') > close.index("if not stillThere then")
    assert close.index("if (count of tabs of w) is not 1 then") < shut


def test_a_cold_terminal_only_takes_window_one_when_it_is_one_idle_window_and_never_errors():
    token = "0123456789abcdef"
    lines = _scripts(terminal_app.open_script(token))
    command = terminal_app.command_for(token).replace('"', '\\"')
    plain = f'do script "{command}"'
    assert lines[0] == 'set wasRunning to (application "Terminal" is running)'
    assert lines.index("activate") > 0
    run = lines.index("if wasRunning then")
    assert lines[run + 1] == plain and lines[run + 2] == "else"
    assert lines[run + 3] == "try"
    assert lines[run + 4] == (
        "if (count of windows) is 1 and (count of tabs of window 1) is 1 "
        "and (busy of tab 1 of window 1) is false then")
    assert "restored" in terminal_app.open_script.__doc__
    assert lines[run + 5] == plain + " in window 1"
    assert lines[run + 6] == "else" and lines[run + 7] == plain
    assert lines[run + 8] == "end if" and lines[run + 9] == "on error"
    assert lines[run + 10] == plain and lines[run + 11] == "end try"
    assert all(token not in l for l in lines[:run])
    assert "".join(lines).replace(command, "<C>").count("<C>") == 4


@pytest.mark.asyncio
async def test_reveal_and_close_report_what_the_script_answered(monkeypatch):
    answers = []
    seen = []

    async def fake(argv, timeout=None):
        seen.append(timeout)
        return answers.pop(0)
    monkeypatch.setattr(terminal_app, "_osascript", fake)
    answers[:] = [(0, "true\n", "")]
    assert (await terminal_app.reveal("/dev/ttys007"))[0] is True
    assert seen[-1] == terminal_app.REVEAL_OSASCRIPT_SECONDS < 5.0
    answers[:] = [(0, "false\n", "")]
    ok, detail = await terminal_app.reveal("/dev/ttys007")
    assert not ok and "gone" in detail
    answers[:] = [(1, "", "(-1743)")]
    assert await terminal_app.reveal("/dev/ttys007") == (
        False, terminal_app.TERMINAL_APP_AUTOMATION_REFUSAL)
    assert (await terminal_app.reveal("nonsense"))[0] is False
    # Jump's own words for a timeout, naming the Automation switch.
    answers[:] = [(-1, "", "timed out")]
    ok, detail = await terminal_app.reveal("/dev/ttys007")
    assert not ok and detail == terminal_app.TERMINAL_APP_REVEAL_TIMEOUT_REFUSAL
    assert "Automation" in detail and "Jump" in detail

    answers[:] = [(0, "true\n", "")]
    assert await terminal_app.close("/dev/ttys007") == {"matched": True}
    answers[:] = [(0, "false\n", "")]
    assert await terminal_app.close("/dev/ttys007") is None
    answers[:] = [(0, "tabs\n", "")]
    refused = await terminal_app.close("/dev/ttys007")
    assert refused == {"matched": False,
                       "error": terminal_app.TERMINAL_APP_OTHER_TABS_REFUSAL}
    assert "other tabs" in refused["error"]
    answers[:] = [(0, "pending\n", "")]
    pending = await terminal_app.close("/dev/ttys007")
    assert pending == {"matched": False,
                       "error": terminal_app.TERMINAL_APP_CONFIRM_PENDING_REFUSAL}
    assert "Answer it there" in pending["error"]
    answers[:] = [(-1, "", "timed out")]
    assert (await terminal_app.close("/dev/ttys007"))["error"] == \
        terminal_app.TERMINAL_APP_CLOSE_TIMEOUT_REFUSAL
    answers[:] = [(1, "", "(-1743)")]
    assert (await terminal_app.close("/dev/ttys007"))["error"] == \
        terminal_app.TERMINAL_APP_AUTOMATION_REFUSAL
    assert await terminal_app.close("nonsense") is None


@pytest.mark.asyncio
async def test_a_start_that_times_out_names_the_automation_switch(monkeypatch):
    async def fake(argv, timeout=None):
        return -1, "", "timed out"
    monkeypatch.setattr(terminal_app, "_osascript", fake)
    ok, detail = await terminal_app.open_window("0123456789abcdef")
    assert not ok and detail == terminal_app.TERMINAL_APP_TIMEOUT_REFUSAL
    assert "Privacy & Security" in detail and "Automation" in detail


def test_the_module_is_macos_by_construction_and_dispatch_still_has_no_subprocess():
    import pathlib
    src = pathlib.Path(terminal_app.__file__).read_text()
    assert "sys.platform" not in src and "platform.system" not in src
    code = pathlib.Path(dispatch.__file__).read_text()
    assert "import subprocess" not in code


# --- the daemon's two rungs: Jump and the row's flag -------------------------


@pytest.mark.asyncio
async def test_jump_raises_the_terminal_window(monkeypatch):
    from dark_army_daemon import daemon as dm
    raised = []

    async def reveal(tty):
        raised.append(tty)
        return True, "shown in its Terminal window"
    monkeypatch.setattr(terminal_app, "owns", lambda pid: "/dev/ttys007")
    monkeypatch.setattr(terminal_app, "reveal", reveal)
    d = dm.BobDaemon(headless=True)
    monkeypatch.setattr(d, "_legacy_navigation_pid", lambda _inp: 4242)
    ok, detail = await d.reveal_session_terminal("s1")
    assert (ok, raised) == (True, ["/dev/ttys007"])
    assert "Terminal window" in detail


def test_a_row_in_a_terminal_window_says_so_and_stays_untypeable(monkeypatch):
    from dark_army_daemon import daemon as dm
    from dark_army_daemon import session_io
    monkeypatch.setattr(session_io, "can_send_text", lambda pid: False)
    monkeypatch.setattr(terminal_app, "is_terminal_app", lambda pid: pid == 4242)
    monkeypatch.setattr(terminal_app, "owns",
                        lambda pid: "/dev/ttys007" if pid == 4242 else None)
    d = dm.BobDaemon(headless=True)

    def row(**kw):
        stub = {"session_id": "s1", "pid": 4242, "_category": "waiting", "cwd": ""}
        stub.update(kw)
        out = d._enrich_agent_stubs([stub])
        return [r for b in out.values() for r in b if r["session_id"] == "s1"][0]

    entry = row()
    assert entry["terminal_app"] is True
    assert entry["can_close"] is True            # Close reaches the window
    assert entry["can_type"] is False            # typing is the honest gap
    assert entry["own_terminal"] is False and entry["can_terminal_input"] is False
    assert row(pid=999)["terminal_app"] is False
    assert row(tab_gone=True)["terminal_app"] is False
    assert row(kind="background")["terminal_app"] is False


# --- Close re-checks at the press; the one tty lookup; the startup reconcile -


def _closing_daemon(monkeypatch, category):
    from dark_army_daemon import daemon as dm
    d = dm.BobDaemon(headless=True)
    d._session_states["s1"] = {"state": "idle", "project": "p"}
    monkeypatch.setattr(d, "_ensure_session_pid", lambda sid, st: 4242)
    monkeypatch.setattr(d, "_reconciled_categories", lambda: {"s1": category})
    return d


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["running", "finished", "abandoned"])
async def test_a_terminal_window_mid_turn_is_refused_at_the_press(monkeypatch, category):
    from dark_army_daemon import session_io
    d = _closing_daemon(monkeypatch, category)
    monkeypatch.setattr(terminal_app, "owns", lambda pid: "/dev/ttys007")

    async def boom(*a, **k):
        raise AssertionError("closed a window mid-turn")
    monkeypatch.setattr(session_io, "close_terminal", boom)
    ok, detail = await d._close_session_terminal("s1")
    assert (ok, detail) == (False, terminal_app.TERMINAL_APP_WINDOW_BUSY_REFUSAL)
    ok, detail = await d.close_session_terminal("s1", by_person=True)
    assert (ok, detail) == (False, terminal_app.TERMINAL_APP_WINDOW_BUSY_REFUSAL)


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["waiting", "sleeping"])
async def test_a_stopped_terminal_window_closes_with_the_tty_resolved_once(
        monkeypatch, category):
    from dark_army_daemon import session_io
    d = _closing_daemon(monkeypatch, category)
    looked_up = []
    monkeypatch.setattr(terminal_app, "owns",
                        lambda pid: looked_up.append(pid) or "/dev/ttys007")
    closed = []

    async def tclose(tty):
        closed.append(tty)
        return {"matched": True}
    monkeypatch.setattr(terminal_app, "close", tclose)
    ok, detail = await d._close_session_terminal("s1")
    assert ok, detail
    assert looked_up == [4242] and closed == ["/dev/ttys007"]


@pytest.mark.asyncio
async def test_a_window_with_other_tabs_is_a_refusal_in_words(monkeypatch):
    d = _closing_daemon(monkeypatch, "sleeping")
    monkeypatch.setattr(terminal_app, "owns", lambda pid: "/dev/ttys007")

    async def tclose(tty):
        return {"matched": False, "error": terminal_app.TERMINAL_APP_OTHER_TABS_REFUSAL}
    monkeypatch.setattr(terminal_app, "close", tclose)
    ok, detail = await d.close_session_terminal("s1", by_person=True)
    assert (ok, detail) == (False, terminal_app.TERMINAL_APP_OTHER_TABS_REFUSAL)
    assert "other tabs" in detail and "close it there" in detail


@pytest.mark.asyncio
async def test_the_category_gate_is_only_for_terminal_windows(monkeypatch):
    """An editor tab keeps its old behaviour: no category refusal."""
    from dark_army_daemon import session_io
    d = _closing_daemon(monkeypatch, "running")
    monkeypatch.setattr(terminal_app, "owns", lambda pid: None)

    async def editor(pid, tty, **kw):
        return {"matched": True}
    monkeypatch.setattr(session_io, "close_terminal", editor)
    assert (await d._close_session_terminal("s1"))[0] is True


@pytest.mark.asyncio
async def test_a_jump_that_overruns_its_bound_says_so_instead_of_an_empty_reason(monkeypatch):
    from dark_army_daemon import daemon as dm
    d = dm.BobDaemon(headless=True)
    monkeypatch.setattr(d, "_legacy_navigation_pid", lambda _inp: 4242)
    monkeypatch.setattr(terminal_app, "owns", lambda pid: "/dev/ttys007")

    async def slow(tty):
        raise TimeoutError()
    monkeypatch.setattr(terminal_app, "reveal", slow)
    ok, detail = await d.reveal_session_terminal("s1")
    assert not ok and detail and not detail.endswith(": ")


@pytest.mark.parametrize("prefs, kept", [
    ({"board_launcher": "own", "board_own_terminal": False}, "own"),
    ({"board_launcher": "editor", "board_own_terminal": True}, "own"),
    ({"board_launcher": "terminal", "board_own_terminal": True}, "terminal"),
    ({"board_launcher": "own", "board_own_terminal": True}, "own"),
    ({"board_launcher": "terminal", "board_own_terminal": False}, "terminal"),
    ({"board_launcher": "editor", "board_own_terminal": False}, "own"),
    ({"board_launcher": "", "board_own_terminal": True}, ""),
])
def test_a_stored_editor_launcher_reads_as_own_and_nothing_is_rewritten(
        monkeypatch, prefs, kept):
    from dark_army_menubar import app as A
    saved = []
    monkeypatch.setattr(A, "save_preferences", lambda updates: saved.append(updates))
    original = dict(prefs)
    result = A._reconciled_launcher(prefs)
    assert result["board_launcher"] == kept
    assert prefs == original            # the caller's dict is not rewritten
    assert saved == []                  # the stored key stays for a downgrade
    from dark_army_daemon import daemon as dm
    d = dm.BobDaemon(headless=True)
    d.board_launcher = result["board_launcher"]
    d.board_own_terminal_enabled = bool(original["board_own_terminal"])
    assert d._machine_launcher() == (kept or "own")


@pytest.mark.asyncio
async def test_a_session_with_no_category_is_refused_like_a_running_one(monkeypatch):
    from dark_army_daemon import session_io
    d = _closing_daemon(monkeypatch, "sleeping")
    monkeypatch.setattr(d, "_reconciled_categories", lambda: {})
    monkeypatch.setattr(terminal_app, "owns", lambda pid: "/dev/ttys007")

    async def boom(*a, **k):
        raise AssertionError("closed a session nothing says has stopped")
    monkeypatch.setattr(session_io, "close_terminal", boom)
    ok, detail = await d.close_session_terminal("s1", by_person=True)
    assert (ok, detail) == (False, terminal_app.TERMINAL_APP_WINDOW_BUSY_REFUSAL)


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["running", "finished", None])
async def test_a_card_moving_to_done_closes_a_running_terminal_window(
        monkeypatch, category):
    """`_wrap_up_for_done` is Dark Army's own close of a session it has done
    with: the stopped-category gate belongs to the press, not to it."""
    d = _closing_daemon(monkeypatch, "running")
    monkeypatch.setattr(d, "_reconciled_categories",
                        lambda: {} if category is None else {"s1": category})
    monkeypatch.setattr(terminal_app, "owns", lambda pid: "/dev/ttys007")
    closed = []

    async def tclose(tty):
        closed.append(tty)
        return {"matched": True}
    monkeypatch.setattr(terminal_app, "close", tclose)
    ok, detail = await d._close_session_terminal("s1", check_stopped=False)
    assert ok, detail
    assert closed == ["/dev/ttys007"]
    # And the board's own callers pass exactly that: the wrap-up for Done,
    # the reviewer's close after SHIP, the Fix helper's close once it
    # says Merge ready (`_close_ready_merge_fixers`) and a person's Delete of
    # a Prep card its refinement found nothing to plan
    # (`_close_no_work_terminal`).
    import inspect
    from dark_army_daemon import daemon_board
    src = inspect.getsource(daemon_board)
    assert src.count("check_stopped=False") == 4


@pytest.mark.asyncio
async def test_the_done_leg_of_the_board_closes_a_running_window_end_to_end(
        monkeypatch):
    d = _closing_daemon(monkeypatch, "running")
    monkeypatch.setattr(terminal_app, "owns", lambda pid: "/dev/ttys007")
    monkeypatch.setattr(d, "_session_provider", lambda sid: "claude")
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
    closed = []

    async def tclose(tty):
        closed.append(tty)
        return {"matched": True}
    monkeypatch.setattr(terminal_app, "close", tclose)
    # The Done leg runs `_wrap_up_for_done`; the press path would refuse here.
    ok, detail = await d.close_session_terminal("s1", by_person=True)
    assert not ok and detail == terminal_app.TERMINAL_APP_WINDOW_BUSY_REFUSAL
    d.board_close_terminal_enabled = True
    await d._wrap_up_for_done(
        {"id": "c1", "column_name": "in_progress"},
        {"id": "c1", "column_name": "done", "link_state": "live",
         "session_id": "s1", "tool": "claude"})
    assert closed == ["/dev/ttys007"]


def test_a_stale_editor_launcher_is_read_as_own_without_a_save(monkeypatch):
    from dark_army_menubar import app as A

    def broken(updates):
        raise OSError("read-only")
    monkeypatch.setattr(A, "save_preferences", broken)
    result = A._reconciled_launcher({"board_launcher": "editor",
                                     "board_own_terminal": False})
    assert result["board_launcher"] == "own"


@pytest.mark.asyncio
async def test_close_gives_osascript_the_longer_bound(monkeypatch):
    seen = []

    async def fake(argv, timeout=None):
        seen.append(timeout)
        return 0, "true\n", ""
    monkeypatch.setattr(terminal_app, "_osascript", fake)
    assert await terminal_app.close("/dev/ttys007") == {"matched": True}
    assert seen == [terminal_app.CLOSE_OSASCRIPT_SECONDS]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, finishes", [("true\n", True),
                                              ("pending\n", False)])
async def test_a_window_that_goes_after_the_confirm_finishes_the_card_and_one_that_stays_does_not(
        monkeypatch, answer, finishes):
    d = _closing_daemon(monkeypatch, "sleeping")
    monkeypatch.setattr(terminal_app, "owns", lambda pid: "/dev/ttys007")

    async def fake(argv, timeout=None):
        return 0, answer, ""
    monkeypatch.setattr(terminal_app, "_osascript", fake)
    forgotten = []
    monkeypatch.setattr(d, "_forget_session",
                        lambda sid, why: forgotten.append(sid))
    ok, detail = await d._close_session_terminal("s1")
    if finishes:
        assert ok, detail
        assert forgotten == ["s1"]
    else:
        assert (ok, detail) == (
            False, terminal_app.TERMINAL_APP_CONFIRM_PENDING_REFUSAL)
        assert forgotten == []


@pytest.mark.asyncio
async def test_a_merge_pre_close_refuses_when_the_cache_says_sleeping_but_it_is_running(
        monkeypatch):
    d = _closing_daemon(monkeypatch, "running")     # the live reconciled view
    monkeypatch.setattr(terminal_app, "owns", lambda pid: "/dev/ttys007")
    monkeypatch.setattr(d, "_finished_card_sessions_sync",
                        lambda card: ["s1"])        # the cached bucket
    closed = []

    async def tclose(tty):
        closed.append(tty)
        return {"matched": True}
    monkeypatch.setattr(terminal_app, "close", tclose)
    ok, detail = await d.close_session_terminal("s1")
    assert (ok, detail) == (False, terminal_app.TERMINAL_APP_WINDOW_BUSY_REFUSAL)
    assert closed == []
    # Finished sessions read `sleeping` live, so the gate lets them through.
    monkeypatch.setattr(d, "_reconciled_categories", lambda: {"s1": "sleeping"})
    ok, detail = await d.close_session_terminal("s1")
    assert ok, detail
    assert closed == ["/dev/ttys007"]


def test_a_running_terminal_opens_the_card_as_a_tab_of_the_projects_window():
    token = "0123456789abcdef"
    lines = _scripts(terminal_app.open_script(
        token, ["/dev/ttys003", "nonsense\"; do shell script \"x", "/dev/ttys009"]))
    command = terminal_app.command_for(token).replace('"', '\\"')
    assert 'set hostTTYs to {"/dev/ttys003", "/dev/ttys009"}' in lines
    assert not any("nonsense" in l or "do shell script" in l for l in lines)
    run = lines.index("if wasRunning then")
    key = next(i for i, l in enumerate(lines) if 'keystroke "t"' in l)
    tab = lines.index(f'do script "{command}" in selected tab of window id hostId')
    assert run < key < tab
    assert lines[tab + 1] == 'return "tab"'
    # No window found, no Accessibility, no new tab: a window of its own.
    assert lines[tab + 2] == "else" and lines[tab + 3] == f'do script "{command}"'
    assert all(HOSTILE not in l for l in lines)


def test_without_a_project_window_a_running_terminal_opens_a_window():
    lines = _scripts(terminal_app.open_script("0123456789abcdef", []))
    run = lines.index("if wasRunning then")
    assert lines[run + 1].startswith("do script ") and "hostTTYs" not in "".join(lines)


@pytest.mark.asyncio
async def test_open_window_says_when_it_opened_a_tab(monkeypatch):
    seen = []

    async def fake(argv, timeout=terminal_app.OSASCRIPT_TIMEOUT_SECONDS):
        seen.append(argv)
        return 0, "tab\n", ""
    monkeypatch.setattr(terminal_app, "_osascript", fake)
    assert await terminal_app.open_window(
        "0123456789abcdef", ["/dev/ttys003"]) == (True, "opened in a tab")
    assert any('"/dev/ttys003"' in a for a in seen[0])


class _FakeProc:
    def __init__(self, pid, tty, cwd="/", uid=None, alive=True):
        self.pid = pid
        self.info = {"terminal": tty,
                     "uids": type("U", (), {"real": os.getuid() if uid is None else uid})()}
        self._cwd = cwd
        self.signals = []

    def cwd(self):
        if self._cwd is None:
            raise terminal_app.psutil.AccessDenied(self.pid)
        return self._cwd

    def send_signal(self, sig):
        self.signals.append(sig)


def test_project_ttys_finds_the_ttys_working_inside_the_project(
        tmp_path, monkeypatch, real_project_ttys):
    root = tmp_path / "proj"
    (root / ".worktrees" / "card").mkdir(parents=True)
    (tmp_path / "proj-2").mkdir()
    procs = [_FakeProc(1, "/dev/ttys003", str(root)),
             _FakeProc(2, "/dev/ttys004", str(root / ".worktrees" / "card")),
             _FakeProc(3, "/dev/ttys005", str(tmp_path / "proj-2")),
             _FakeProc(4, None, str(root)),
             _FakeProc(5, "/dev/ttys006", None),
             _FakeProc(6, "/dev/ttys003", str(root))]
    monkeypatch.setattr(terminal_app.process_table, "process_iter",
                        lambda attrs: procs)
    got = real_project_ttys(str(root))
    assert got == ["/dev/ttys003", "/dev/ttys004"]


def test_end_tty_processes_hangs_up_only_this_users_processes_on_that_tty(
        monkeypatch, real_end_tty_processes):
    mine = _FakeProc(10, "/dev/ttys007")
    child = _FakeProc(11, "/dev/ttys007")
    other_tty = _FakeProc(12, "/dev/ttys008")
    other_user = _FakeProc(13, "/dev/ttys007", uid=os.getuid() + 1)
    me = _FakeProc(os.getpid(), "/dev/ttys007")
    procs = [mine, child, other_tty, other_user, me]
    monkeypatch.setattr(terminal_app.process_table, "my_processes",
                        lambda attrs: procs)
    monkeypatch.setattr(terminal_app.psutil, "wait_procs",
                        lambda alive, timeout: (alive, []))
    assert real_end_tty_processes("/dev/ttys007") == 2
    assert mine.signals == [1] and child.signals == [1]
    assert other_tty.signals == other_user.signals == me.signals == []
    assert real_end_tty_processes("not a tty") == 0


def test_end_tty_processes_escalates_when_a_process_lingers(
        monkeypatch, real_end_tty_processes):
    stubborn = _FakeProc(10, "/dev/ttys007")
    monkeypatch.setattr(terminal_app.process_table, "my_processes",
                        lambda attrs: [stubborn])
    monkeypatch.setattr(terminal_app.psutil, "wait_procs",
                        lambda alive, timeout: ([], alive))
    real_end_tty_processes("/dev/ttys007")
    assert stubborn.signals == [1, 15, 9]


@pytest.mark.asyncio
async def test_close_ends_the_tabs_processes_before_closing_so_terminal_never_asks(
        monkeypatch):
    order = []
    monkeypatch.setattr(terminal_app, "end_tty_processes",
                        lambda tty: order.append(("end", tty)) or 3)

    async def fake(argv, timeout=terminal_app.OSASCRIPT_TIMEOUT_SECONDS):
        order.append(("osascript",))
        return 0, "false\n", ""
    monkeypatch.setattr(terminal_app, "_osascript", fake)
    # The tab closed itself once its processes ended: that is a close.
    assert await terminal_app.close("/dev/ttys007") == {"matched": True}
    assert order == [("end", "/dev/ttys007"), ("osascript",)]


# --- Review fixes: a tab that stays after its processes ended; the press-time
# --- identity check; a planning run closing its own tab ----------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["tabs\n", "pending\n"])
async def test_a_tab_left_open_after_its_processes_ended_is_a_close(monkeypatch, answer):
    """`end_tty_processes` runs before the script: once it has ended the
    session, a tab that could not be closed is still a session that is gone,
    so the caller must forget it rather than report a refusal about it."""
    async def fake(argv, timeout=None):
        return 0, answer, ""
    monkeypatch.setattr(terminal_app, "_osascript", fake)
    monkeypatch.setattr(terminal_app, "end_tty_processes", lambda tty: 2)
    result = await terminal_app.close("/dev/ttys007")
    assert result["matched"] is True and result["tab_left_open"] is True
    assert result["note"]
    # Nothing ended: the refusal in words, as before.
    monkeypatch.setattr(terminal_app, "end_tty_processes", lambda tty: 0)
    result = await terminal_app.close("/dev/ttys007")
    assert result["matched"] is False and result["error"]


@pytest.mark.asyncio
async def test_a_recycled_pid_is_never_aimed_at_a_terminal_tab(
        monkeypatch, real_pid_is_session_now):
    """A session that died without SessionEnd leaves its pid on the row; when
    that number is now somebody else's process, Close must not end every
    process on that process's tab."""
    from dark_army_daemon import daemon as dm
    from dark_army_daemon import session_io
    d = _closing_daemon(monkeypatch, "sleeping")

    class Stranger:
        def name(self):
            return "zsh"

        def cmdline(self):
            return ["-zsh"]
    monkeypatch.setattr(dm.psutil, "Process", lambda pid: Stranger())

    def owns(pid):
        raise AssertionError("looked a stranger's tty up")
    monkeypatch.setattr(terminal_app, "owns", owns)

    async def boom(*a, **k):
        raise AssertionError("closed a stranger's tab")
    monkeypatch.setattr(session_io, "close_terminal", boom)
    ok, _detail = await d._close_session_terminal("s1")
    assert ok is False
    assert real_pid_is_session_now(4242, "codex") is True


@pytest.mark.asyncio
async def test_a_planning_run_closes_its_own_running_tab_and_nobody_else_does(monkeypatch):
    """close-out.sh `--plan` runs inside the planning session's last Bash
    call, so the session reads `running`: its own request on the session token
    passes the stopped gate, but only for a card's live planning run."""
    from dark_army_daemon import session_io
    d = _closing_daemon(monkeypatch, "running")
    monkeypatch.setattr(terminal_app, "owns", lambda pid: "/dev/ttys007")
    closed = []

    async def tclose(pid, tty, **kw):
        closed.append(kw.get("terminal_tty"))
        return {"matched": True}
    monkeypatch.setattr(session_io, "close_terminal", tclose)
    # Not a planning run: refused, own request or not.
    d._board_state = {"cards": []}
    ok, detail = await d.close_session_terminal("s1", own_planning=True)
    assert (ok, detail) == (False, terminal_app.TERMINAL_APP_WINDOW_BUSY_REFUSAL)
    # A card's live planning run: its own request closes its tab...
    d._board_state = {"cards": [{"id": "c", "refine_session_id": "s1",
                                 "refine_state": "live"}]}
    ok, detail = await d.close_session_terminal("s1", own_planning=True)
    assert ok, detail
    assert closed == ["/dev/ttys007"]
    # ...but a press from anywhere else is still gated.
    d._session_states["s1"] = {"state": "idle", "project": "p"}
    ok, detail = await d.close_session_terminal("s1", by_person=True)
    assert (ok, detail) == (False, terminal_app.TERMINAL_APP_WINDOW_BUSY_REFUSAL)


# --- Dark Army's own settings never reach Terminal ---------------------------


class _AnsweringOsascript:
    returncode = 0

    async def communicate(self):
        return b"true", b""


@pytest.mark.asyncio
@pytest.mark.parametrize("verb", ["open_window", "reveal", "close"])
async def test_osascript_is_handed_an_environment_without_dark_armys_own(
        verb, monkeypatch):
    """A Terminal that is not running is started with `osascript`'s
    environment, so none of Dark Army's own names may be in it."""
    for name in subprocess_env.STRIPPED_ENV_VARS:
        monkeypatch.setenv(name, "leaked")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    seen = []

    async def spawn(*argv, **kwargs):
        seen.append((argv, kwargs))
        return _AnsweringOsascript()

    monkeypatch.setattr(terminal_app.asyncio, "create_subprocess_exec", spawn)
    arg = "0123456789abcdef" if verb == "open_window" else "/dev/ttys001"
    await getattr(terminal_app, verb)(arg)

    assert len(seen) == 1
    env = seen[0][1]["env"]
    assert not set(env) & set(subprocess_env.STRIPPED_ENV_VARS)
    assert env["PATH"].startswith("/usr/bin:/bin")


def test_the_terminal_command_clears_the_environment_of_dark_armys_python():
    command = terminal_app.TERMINAL_APP_COMMAND
    assert command.startswith(
        "exec " + subprocess_env.PY2APP_UNSET_PREFIX + " ")
    for name in subprocess_env.PY2APP_ENV_VARS:
        assert f"-u {name} " in command
    # `TERM_PROGRAM` is how a Terminal session is recognised; it stays.
    for name in subprocess_env.SESSION_ENV_VARS:
        assert name not in command
