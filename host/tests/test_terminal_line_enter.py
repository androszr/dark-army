"""A line typed into a hosted terminal from Comm or the phone is the words,
then — after a pause — Enter as its own write.

18 Oct 2026: one write of ``text + "\\r"`` reaches Claude Code as a single
burst, which it reads as a paste; from about 140 characters the Enter lands as
a line break in the input box and nothing is submitted, while the phone is
told ok. Measured on a real Claude Code 2.1.302 on a pty: 138, 226 and 402
characters in one write were never submitted; the same 402 with the Enter
0.05, 0.15 or 0.3 s later all were. `session_io._type_into_pty` split the
same burst on 3 Oct."""
import asyncio

from dark_army_daemon import daemon as dm
from dark_army_daemon import session_io
from dark_army_daemon.daemon import BobDaemon


class FakePty:
    def __init__(self):
        self.events = []
        self.alive = True

    def write(self, handle, text="", data=None):
        self.events.append(("write", text))
        return self.alive

    async def drain(self, handle, timeout):
        self.events.append(("drain",))
        return True


def _daemon(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d._pty = FakePty()
    slept = []

    async def sleep(seconds):
        slept.append(seconds)
        d._pty.events.append(("sleep", seconds))

    monkeypatch.setattr("dark_army_daemon.daemon.asyncio.sleep", sleep)
    return d, slept


def test_the_words_and_the_enter_are_two_writes_with_a_pause(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path, monkeypatch)
    line = "x" * 200
    ok, detail = asyncio.run(d._terminal_line_input("h-1", line))
    assert (ok, detail) == (True, "")
    assert d._pty.events == [
        ("write", line), ("drain",),
        ("sleep", session_io.PTY_ENTER_GAP_SECONDS),
        ("write", "\r"), ("drain",)]


def test_a_long_line_goes_out_in_spaced_pieces(tmp_path, monkeypatch):
    """16 Dec 2026: one burst past ~800 characters is read by Claude Code
    2.1.332 as a paste and stored wrapped in `<pasted_content>` tags; the
    same 2,500 characters in 256-character writes were stored clean."""
    d, _ = _daemon(tmp_path, monkeypatch)
    line = "".join(chr(97 + i % 26) for i in range(2000))
    ok, detail = asyncio.run(d._terminal_line_input("h-1", line))
    assert (ok, detail) == (True, "")
    writes = [e[1] for e in d._pty.events if e[0] == "write"]
    assert writes[-1] == "\r"
    assert "".join(writes[:-1]) == line
    assert all(len(w) <= dm.TERMINAL_WRITE_CHUNK for w in writes)
    assert dm.TERMINAL_WRITE_CHUNK < 700
    gaps = [e for e in d._pty.events
            if e == ("sleep", dm.TERMINAL_WRITE_CHUNK_GAP_SECONDS)]
    assert len(gaps) == len(writes) - 2


def _screen_accepting_paste(d):
    class Screen:
        def accepts_paste(self):
            return True
    d._pty.screen = lambda handle: Screen()


def test_a_multiline_line_to_claude_is_unfenced(tmp_path, monkeypatch):
    """A fenced paste is what Claude Code wraps in `<pasted_content>`; it
    reads a bare line feed as a line break in its input box."""
    d, _ = _daemon(tmp_path, monkeypatch)
    _screen_accepting_paste(d)
    monkeypatch.setattr(d, "_session_provider", lambda sid: "claude")
    ok, _ = asyncio.run(d._terminal_line_input("h-1", "one\r\ntwo", "s-1"))
    assert ok
    writes = [e[1] for e in d._pty.events if e[0] == "write"]
    assert writes == ["one\ntwo", "\r"]


def test_a_multiline_line_to_another_program_stays_fenced(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path, monkeypatch)
    _screen_accepting_paste(d)
    for provider in ("codex", "grok", None):
        d._pty.events.clear()
        monkeypatch.setattr(d, "_session_provider", lambda sid, p=provider: p)
        ok, _ = asyncio.run(d._terminal_line_input("h-1", "one\ntwo", "s-1"))
        assert ok
        writes = [e[1] for e in d._pty.events if e[0] == "write"]
        assert writes == [dm.PASTE_START + "one\ntwo" + dm.PASTE_END, "\r"]


def test_no_write_ever_carries_the_words_and_the_enter_together(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path, monkeypatch)
    asyncio.run(d._terminal_line_input("h-1", "hello there\n"))
    writes = [e[1] for e in d._pty.events if e[0] == "write"]
    assert writes == ["hello there", "\r"]


def test_a_terminal_gone_before_the_enter_is_not_reported_typed(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path, monkeypatch)
    real_write = d._pty.write

    def write(handle, text="", data=None):
        if text == "\r":
            d._pty.alive = False
        return real_write(handle, text, data)

    d._pty.write = write
    ok, _ = asyncio.run(d._terminal_line_input("h-1", "hello"))
    assert ok is False


def test_a_prompt_that_appears_in_the_pause_gets_no_enter(tmp_path, monkeypatch):
    """The prompt check runs again just before the Enter: a dialog that came
    up while the words drained must not be confirmed by it."""
    from dark_army_daemon import daemon as dm
    d, _ = _daemon(tmp_path, monkeypatch)
    prompts = {}
    monkeypatch.setattr(d, "_prompts_by_session", lambda: prompts)

    async def sleep(seconds):
        prompts["s-1"] = object()

    monkeypatch.setattr("dark_army_daemon.daemon.asyncio.sleep", sleep)
    ok, detail = asyncio.run(d._terminal_line_input("h-1", "hello", "s-1"))
    assert (ok, detail) == (False, dm.TERMINAL_TYPED_NOT_SENT_REFUSAL)
    assert "not sent" in detail
    assert [e[1] for e in d._pty.events if e[0] == "write"] == ["hello"]


# 7 Dec 2026: a Comm line to a Lead Agents tab started with Remote
# Control on was typed and entered, then Claude Code reloaded the same session
# (`SessionStart`, `source=resume`) 1.7 s later and the line was gone with no
# `UserPromptSubmit`, while the chat said *sent*. The line is typed again once.

def _retype_rig(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path, monkeypatch)
    retyped = []

    async def terminal_input(sid, text, *, from_phone=False, raw=False, data=None):
        retyped.append((sid, text, from_phone))
        return True, ""

    monkeypatch.setattr(d, "terminal_input", terminal_input)
    return d, retyped


def _hook(d, event, hook="", **extra):
    msg = {"event": event, "hook": hook, "session_id": "s-1",
           "provider": "claude", **extra}
    d._typed_line_fate(event, hook, "s-1", msg)


def test_a_line_lost_to_a_reload_is_typed_again_once(tmp_path, monkeypatch):
    d, retyped = _retype_rig(tmp_path, monkeypatch)

    async def run():
        ok, _ = await d._terminal_line_input("h-1", "root cause it", "s-1")
        assert ok
        _hook(d, "session_start", source="resume")
        await asyncio.gather(*[t for t in asyncio.all_tasks()
                               if t is not asyncio.current_task()])

    asyncio.run(run())
    assert retyped == [("s-1", "root cause it", False)]
    assert "s-1" not in d._typed_unconfirmed


def test_a_submitted_line_is_never_typed_again(tmp_path, monkeypatch):
    d, retyped = _retype_rig(tmp_path, monkeypatch)

    async def run():
        await d._terminal_line_input("h-1", "hello", "s-1")
        _hook(d, "dismiss", "UserPromptSubmit")
        _hook(d, "session_start", source="resume")

    asyncio.run(run())
    assert retyped == []
    assert "s-1" not in d._typed_unconfirmed
    # The chat is told which line arrived, so its bubble can leave.
    assert [r["text"] for r in d._typed_received["s-1"]] == ["hello"]
    d._arm_typed_line("s-1", "not mine", False)
    _hook(d, "dismiss", "UserPromptSubmit", machine_prompt=True)
    assert [r["text"] for r in d._typed_received["s-1"]] == ["hello"]


def test_a_retyped_line_lost_again_is_not_typed_a_third_time(tmp_path, monkeypatch):
    d, retyped = _retype_rig(tmp_path, monkeypatch)

    async def run():
        d._typed_retyping.add(("s-1", "hello"))
        await d._terminal_line_input("h-1", "hello", "s-1")
        _hook(d, "session_start", source="resume")

    asyncio.run(run())
    assert retyped == []


def test_a_reload_long_after_the_enter_retypes_nothing(tmp_path, monkeypatch):
    from dark_army_daemon import daemon as dm
    d, retyped = _retype_rig(tmp_path, monkeypatch)

    async def run():
        await d._terminal_line_input("h-1", "hello", "s-1")
        line, at, phone, again = d._typed_unconfirmed["s-1"]
        d._typed_unconfirmed["s-1"] = (
            line, at - dm.TYPED_LINE_RELOAD_WINDOW_SECONDS - 1, phone, again)
        _hook(d, "session_start", source="resume")

    asyncio.run(run())
    assert retyped == []


def test_a_multiline_line_is_retyped_unfenced(tmp_path, monkeypatch):
    d, retyped = _retype_rig(tmp_path, monkeypatch)

    class Screen:
        def accepts_paste(self):
            return True

    d._pty.screen = lambda handle: Screen()

    async def run():
        await d._terminal_line_input("h-1", "one\ntwo", "s-1")
        _hook(d, "session_start", source="resume")
        await asyncio.gather(*[t for t in asyncio.all_tasks()
                               if t is not asyncio.current_task()])

    asyncio.run(run())
    assert retyped == [("s-1", "one\ntwo", False)]


# --- a person's draft (`docs/pty-broker-contract.md`, *A draft keeps apart*) --


def test_a_bare_enter_still_submits_over_a_draft(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path, monkeypatch)
    monkeypatch.setattr(d, "_input_draft", lambda *a, **kw: True)
    ok, _ = asyncio.run(d._terminal_line_input("h-1", ""))
    assert ok
    assert [e[1] for e in d._pty.events if e[0] == "write"] == ["\r"]


def _retype(tmp_path, monkeypatch, drafts):
    """A retype whose box holds a draft for the first `drafts` looks."""
    d, slept = _daemon(tmp_path, monkeypatch)
    looks, typed = [], []

    def draft(*a, **kw):
        looks.append(1)
        return len(looks) <= drafts

    async def terminal_input(sid, line, **kw):
        typed.append(line)
        return True, ""

    lost = []
    monkeypatch.setattr(d, "_input_draft", draft)
    monkeypatch.setattr(d, "terminal_input", terminal_input)
    monkeypatch.setattr(d, "_lead_line_lost", lost.append)
    asyncio.run(d._retype_after_reload("s-1", "the line", False))
    return slept, typed, lost


def test_the_retype_waits_for_the_draft_and_types_once(tmp_path, monkeypatch):
    slept, typed, lost = _retype(tmp_path, monkeypatch, 3)
    assert typed == ["the line"] and lost == []
    assert slept.count(dm.TYPED_LINE_RETYPE_AGAIN_SECONDS) == 3


def test_the_retype_gives_up_at_its_limit(tmp_path, monkeypatch):
    slept, typed, lost = _retype(tmp_path, monkeypatch, 10_000)
    assert typed == [] and lost == ["s-1"]
    assert sum(s for s in slept if s == dm.TYPED_LINE_RETYPE_AGAIN_SECONDS) \
        == dm.TYPED_LINE_RETYPE_HOLD_SECONDS
