"""A line Dark Army types is really sent, or noticed and repaired
(`docs/pty-broker-contract.md`, *A typed line is the words, then Enter*).

The real-pty cases run `tests/fixtures/stalling_box.py`, a stand-in for
Claude Code's input box that stalls the way the real one did on 26 Dec 2026;
the rest use a fake pty drawing the same box, for speed."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import signal
import stat
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from dark_army_daemon import (chief, dispatch, input_draft, paths, ptyhost,
                              session_io, steering, typed_line)
from dark_army_daemon import daemon as dm
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.ptyhost import PtyHost
from tests.fixtures import real_claude
from tests.test_draft_keeps_apart import BoxPty, _events, _journal, _lead
from tests.test_input_draft import (model_list, noticed_list, offer_one,
                                    offer_two, paint, permission_prompt)
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures

STALLING_BOX = Path(__file__).parent / "fixtures" / "stalling_box.py"
REAL = os.environ.get("DARK_ARMY_REAL_CLAUDE") == "1"
HINT = "  Send or clear your message to answer \u00b7 ctrl+s to stash"


#: A stand-in with the exact shape of the 22 December message (the words are
#: not kept, the repository being public): two tabs in its first piece of 256
#: characters and one in the second.
BULLETS = (
    "Dyd svidz kok fjdgf, lsu qkhe'wj vb ytbqzwn peru\nWwyrnuh mwi lgf\n•\tMmrkh ekm "
    "rhusoxq aubgt: nig ryuvb cz zrco. Qozn j gteztjk; U csfbeeotx R. Zt socc "
    "ydqoyj nxw.\n•\tCragb npgb: bxl ddms lo pktvu, cxh ciugysh lm fguqs vhfea. Xzj "
    "ehtpa tvpqxygy xv pb mcdrih co gfkn bknj, tgz Q gwui uy dbhlsi jehg bfo. B "
    "kexockxgb Lvaut.\n•\tTrdd zaeesbg rbzhf ito: vrtvy sxg uhawuaq, zlg wkh "
    "ycywtq. U rokmwvtox tmhnkzy hn fnmwff kcz DvwqNuuifd carsuj, eb yud bgy "
    "nhgnm miqayp lcvi phfkbi otk.\n\nf xaxqe mju xhjpd rgu wpfmy. ehzy zynccf thav "
    "cj rix - xo j gwu csct o ewls. suc bkklfa mrfd axzzf bnrm f urxqe guv vquk. "
    "vevi vbilm utf fph wn axbocaqy tcoy pmpq.\n\nbxyb ap quog wssybijl cwp cumix "
    "wlqt mfg chpnfq")


def _line(n: int) -> str:
    words = " ".join(f"word{i}" for i in range(n))
    return words[:n].rstrip()


@pytest.fixture(autouse=True)
def _records(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "TYPED_LINES_PATH", tmp_path / "typed-lines.json")
    monkeypatch.setattr(typed_line, "WATCH_FAST_SECONDS", 0.05)
    monkeypatch.setattr(typed_line, "WATCH_SLOW_SECONDS", 0.05)


async def _until(cond, seconds: float = 8.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition never held")


def _submitted(log: Path) -> list:
    if not log.exists():
        return []
    return [json.loads(x) for x in log.read_text().splitlines()]


class Box:
    """A real `PtyHost` over the stand-in, one daemon attached."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.log = tmp_path / "submitted.jsonl"
        self.host = PtyHost()
        self.handle = ""
        self.pid = 0
        self.writes: list = []

    async def open(self, *args):
        ok, detail, pid = await self.host.start(
            str(self.tmp),
            [sys.executable, str(STALLING_BOX), "--log", str(self.log), *args],
            "box")
        assert ok, detail
        self.pid, self.handle = pid, self.host.owns(pid)
        self.host.bind(self.handle, "s1")
        real = self.host.write

        def write(handle, text="", data=None):
            self.writes.append(data.decode() if data is not None else text)
            return real(handle, text, data) if data is not None \
                else real(handle, text)

        self.host.write = write
        await _until(lambda: any("\u276f" in row for row in
                                 self.host.screen(self.handle).text()))

    def daemon(self, name="sessions.json") -> BobDaemon:
        d = BobDaemon(sessions_path=self.tmp / name)
        ptyhost.install(self.host)
        d._pty = self.host
        d._session_states["s1"] = {"state": "idle", "provider": "claude"}
        session_io.set_watch(d._line_watch)
        return d

    def box(self):
        return input_draft.read(self.host.screen(self.handle))


@contextlib.asynccontextmanager
async def _box(tmp_path, *args):
    box = Box(tmp_path)
    try:
        await box.open(*args)
        yield box
    finally:
        if box.handle:
            await box.host.close(box.handle)
        ptyhost.install(None)


async def _type(d, box, route, line):
    """Type a line of Dark Army's own by either route."""
    with steering.composing():
        if route == "terminal":
            return await d._terminal_line_input(box.handle, line, "s1")
        reply = await session_io.send_text(box.pid, "", line)
        return bool(reply and reply.get("sent")), reply


# --- the failure of 26 December ------------------------------------------------


@pytest.mark.slow
@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["terminal", "send_text"])
@pytest.mark.parametrize("length,after", [(1270, 256), (200, 190)])
async def test_a_stall_still_sends_the_line_once(tmp_path, route, length,
                                                 after):
    # Its tabs go out as four spaces on both routes: Claude Code draws one so
    # but moves its cursor by one, and every later piece lands early.
    tabbed = _line(length).replace(" ", "\t", 2)
    line = tabbed.replace("\t", "    ")
    async with _box(tmp_path, "--stall-after", str(after),
                    "--stall", "0.6") as box:
        d = box.daemon()
        ok, _ = await _type(d, box, route, tabbed)
        assert ok
        await _until(lambda: _submitted(box.log))
        await asyncio.sleep(0.2)
        assert _submitted(box.log) == [line]
        assert box.box().state == input_draft.EMPTY


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_stall_on_a_message_of_several_lines(tmp_path):
    line = "\n".join(_line(120) for _ in range(5))
    async with _box(tmp_path, "--stall-after", "256",
                    "--stall", "0.6") as box:
        d = box.daemon()
        assert await _type(d, box, "terminal", line) == (True, "")
        assert _submitted(box.log) == [line]


@pytest.mark.slow
@pytest.mark.asyncio
async def test_without_a_stall_nothing_extra_is_written(tmp_path):
    line = _line(600)
    async with _box(tmp_path) as box:
        d = box.daemon()
        assert await _type(d, box, "terminal", line) == (True, "")
        assert _submitted(box.log) == [line]
        assert box.writes == [line[:256], line[256:512], line[512:], "\r"]
        assert not paths.TYPED_LINES_PATH.exists()
        # The look for a window awaits nothing.
        with pytest.raises(StopIteration) as done:
            d._clear_the_way(box.handle, "s1").send(None)
        assert done.value.value == ""
        # The 22 December message comes out word for word by both routes.
        assert BULLETS[:256].count("\t") == 2 and BULLETS[256:].count("\t") == 1
        spelled = BULLETS.replace("\t", "    ")
        assert (await _type(d, box, "terminal", BULLETS))[0]
        await _until(lambda: len(_submitted(box.log)) == 2)
        assert (await _type(d, box, "send_text", BULLETS))[0]
        await _until(lambda: len(_submitted(box.log)) == 3)
        assert _submitted(box.log)[1:] == [spelled, spelled]
        # An unconfirmed line is named with its words apart, never glued.
        assert typed_line.clean("a\tb") == "a b"


@pytest.mark.slow
@pytest.mark.asyncio
async def test_the_next_line_is_not_held_after_a_stall(tmp_path):
    async with _box(tmp_path, "--stall-after", "256", "--stall", "0.6") as box:
        d = box.daemon()
        assert (await _type(d, box, "terminal", _line(1270)))[0]
        assert d._input_draft("s1", box.handle) is False
        assert await _type(d, box, "terminal", "the next line") == (True, "")
        await _until(lambda: len(_submitted(box.log)) == 2)


# --- never twice ----------------------------------------------------------------


@pytest.mark.slow
@pytest.mark.asyncio
async def test_never_twice_when_the_enter_is_only_read_late(
        tmp_path, monkeypatch):
    line = _line(100)
    async with _box(tmp_path, "--stall-after", str(len(line)),
                    "--stall", "3.5") as box:
        d = box.daemon()
        events = _events(d, monkeypatch)
        ok, note = await _type(d, box, "terminal", line)
        assert ok and note
        await _until(lambda: _submitted(box.log))
        await _until(lambda: box.handle not in typed_line.RECORDS)
        assert _submitted(box.log) == [line]
        assert box.writes.count("\r") == 1
        sent = [p for e, p in events if e == "typed_line_unsent"]
        assert [p["outcome"] for p in sent] == ["late"]
        assert sent[0]["enters"] == 1 and sent[0]["sender"] == "dark_army"


@pytest.mark.slow
@pytest.mark.asyncio
async def test_never_twice_a_swallowed_enter_is_pressed_once_more(
        tmp_path, monkeypatch):
    line = _line(100)
    async with _box(tmp_path, "--swallow", "1") as box:
        d = box.daemon()
        events = _events(d, monkeypatch)
        assert await _type(d, box, "terminal", line) == (True, "")
        await _until(lambda: _submitted(box.log))
        await asyncio.sleep(0.3)
        assert _submitted(box.log) == [line + "\n"]
        assert box.writes.count("\r") == 2
        sent = [p for e, p in events if e == "typed_line_unsent"]
        assert [(p["outcome"], p["enters"]) for p in sent] == [("finished", 2)]


@pytest.mark.slow
@pytest.mark.asyncio
async def test_never_twice_and_never_more_than_three_enters(tmp_path):
    async with _box(tmp_path, "--swallow", "9") as box:
        d = box.daemon()
        ok, note = await _type(d, box, "send_text", _line(100))
        assert ok and note["taken"] is False
        await asyncio.sleep(1.0)
        assert box.writes.count("\r") == 3 and _submitted(box.log) == []


class Swallow(BoxPty):
    """`BoxPty` whose Enter becomes a line break while `deaf`, and whose box
    wraps the way Claude Code's does."""

    def __init__(self, *sids):
        self.deaf: int = 0
        self.above = ""
        super().__init__(*sids)

    def _draw(self, sid):
        rule = "\u2500" * 80
        drawn: list = []
        for row in self.boxes[sid].split("\n"):
            drawn += [row[i:i + 76] for i in range(0, len(row), 76)] or [""]
        # The box stands below the conversation, as Claude Code draws it.
        above = "\r\n" * 8 + (f"{self.above}\r\n\r\n" if self.above else "")
        # The cursor is placed after the lower rule is drawn, so a box taller
        # than the screen scrolls and keeps it on its last row.
        self.screens[sid].feed(
            f"\x1b[2J\x1b[H{above}{rule}\r\n❯\u00a0"
            + "\r\n  ".join(drawn)
            + f"\x1b[7m \x1b[0m\r\n{rule}\x1b[1A\x1b[{len(drawn[-1]) + 3}G")

    def write(self, handle, text="", data=None):
        sid = self._sid(handle)
        if text == "\r" and self.deaf:
            self.deaf -= 1
            self.writes.append((sid, text))
            self.boxes[sid] += "\n"
            if self.on_write:
                self.on_write(sid, text)
            self._draw(sid)
            return True
        return super().write(handle, text, data)

    def keys(self, sid, kind):
        return [t for s, t in self.writes if s == sid and t == kind]


def _fake(daemon, monkeypatch, deaf=9):
    d, _ = _lead(daemon, monkeypatch, {"main": "l1"})
    pty = d._pty = Swallow("l1")
    pty.deaf = deaf
    d._session_states["l1"] = {"state": "idle", "provider": "claude"}
    monkeypatch.setattr(typed_line, "ENTER_LOOK_SECONDS", 0.5)
    monkeypatch.setattr(typed_line, "INLINE_SECONDS", 1.0)
    monkeypatch.setattr(typed_line, "STUCK_SECONDS", 0.3)
    monkeypatch.setattr(typed_line, "LATE_HOOK_SECONDS", 0.1)
    notes: list = []
    monkeypatch.setattr(d, "_chief_note", notes.append)
    d.notes = notes
    return d, pty


async def _composed(d, text):
    with steering.composing():
        return await d._terminal_line_input("h-l1", text, "l1")


@pytest.mark.asyncio
async def test_never_twice_an_earlier_prompt_hook_confirms_nothing(
        daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    pty.on_write = lambda sid, text: (
        d._prompt_submits.update({"l1": 7}) if text == "\r" else None)
    ok, note = await _composed(d, "a hand-off")
    assert ok and note
    assert "h-l1" in typed_line.RECORDS


@pytest.mark.asyncio
async def test_never_twice_a_line_told_lost_is_not_typed_again(
        daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    d._draft_routes = {"l1": "handoff"}
    d._typed_delegate = {"l1": {"token": "t", "kind": "handoff", "route": "",
                                "text": input_draft.fold("do the thing")}}
    d._chief_state()["delegations"]["l1"] = {"typed": "t", "text": "x"}
    assert (await _composed(d, "do the thing"))[0]
    await _until(lambda: d.notes)
    assert "did not get your hand-off" in d.notes[0]
    assert "do the thing" in d.notes[0]
    assert "l1" not in d._chief_state()["delegations"]
    assert pty.boxes["l1"] == "" and "h-l1" not in typed_line.RECORDS
    await asyncio.sleep(0.5)
    assert [t for _, t in pty.writes if "do the thing" in t] == ["do the thing"]
    assert len(d.notes) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("target,who", [
    ("support", "Support Agents (Echo)"), ("delivery", "the Delivery Agent"),
    ("scout", "Scout Agent")])
async def test_a_lost_line_names_the_agent_it_was_for(
        daemon, monkeypatch, target, who):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(d, "_delegate_pool", lambda t: [
        {"tab": "t9", "session_id": "l1", "label": "Echo"}]
        if t == target else [])
    assert (await d._delegate_send("bob", "l1", target, "do the thing", "Echo",
                                   kind="handoff"))[0]
    await _until(lambda: d.notes)
    assert f"{who} did not get your hand-off" in d.notes[0]


@pytest.mark.asyncio
async def test_a_lost_briefing_is_told_in_the_next_one(daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    ok, _ = await d._chief_line("chief_briefing", "l1", "Bravo asks: which?",
                                "briefing")
    assert ok
    await _until(lambda: d.notes)
    assert "you did not get it" in d.notes[0]
    assert "Bravo asks: which?" in d.notes[0]
    assert pty.boxes["l1"] == "" and len(d.notes) == 1


@pytest.mark.asyncio
async def test_never_twice_a_reload_retypes_an_entered_line_once(
        daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(typed_line, "STUCK_SECONDS", 30)
    monkeypatch.setattr(dm, "TYPED_LINE_RETYPE_DELAY_SECONDS", 0.05)
    assert (await _composed(d, "a hand-off"))[0]
    pty.boxes["l1"] = "a hand-off"
    pty._draw("l1")
    pty.deaf = 0
    d._typed_line_fate("session_start", "SessionStart", "l1",
                       {"source": "resume"})
    await _until(lambda: pty.submitted)
    await asyncio.sleep(0.5)
    assert pty.submitted == [("l1", "a hand-off")]


@pytest.mark.asyncio
@pytest.mark.parametrize("box", ["", "do the thing"])
async def test_a_retyped_hand_off_that_sticks_is_still_the_chiefs(
        daemon, monkeypatch, box):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(typed_line, "STUCK_SECONDS", 2.0)
    monkeypatch.setattr(dm, "TYPED_LINE_RETYPE_DELAY_SECONDS", 0.05)
    assert (await d._delegate_send("bob", "l1", "mission", "do the thing",
                                   "tab main", kind="handoff"))[0]
    pty.boxes["l1"] = box                 # what the reload left there
    pty._draw("l1")
    d._typed_line_fate("session_start", "SessionStart", "l1",
                       {"source": "resume"})
    await _until(lambda: d.notes)
    assert "did not get your hand-off" in d.notes[0]
    assert "l1" not in d._chief_state()["delegations"]
    assert pty.boxes["l1"] == "" and not d._typed_delegate
    assert len([t for _, t in pty.writes if t == "do the thing"]) == 2


@pytest.mark.asyncio
async def test_never_twice_a_line_queued_into_a_turn_counts_as_taken(
        daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch, deaf=0)
    d._session_states["l1"]["state"] = "working"
    assert await _composed(d, "a hand-off") == (True, "")
    assert not typed_line.RECORDS and len(pty.keys("l1", "\r")) == 1


# --- never on a dialog or a picker ----------------------------------------------


def _dialog(d, pty, monkeypatch, kind):
    """Open `kind` over the box as the first Enter lands."""
    def opened(sid, text):
        if text != "\r":
            return
        pty.on_write = None
        if kind == "prompt":
            monkeypatch.setattr(d, "_prompts_by_session", lambda: {"l1": True})
        elif kind == "question":
            d._pending_questions["l1"] = {"q": 1}
        elif kind == "hint":
            pty.above = HINT
        elif kind == "unknown":
            d._session_states.pop("l1")
        elif kind == "raises":
            def boom():
                raise RuntimeError("no")
            monkeypatch.setattr(d, "_prompts_by_session", boom)

    pty.on_write = opened


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["unknown", "raises"])
async def test_a_dialog_gets_no_second_enter(daemon, monkeypatch, kind):
    d, pty = _fake(daemon, monkeypatch)
    _dialog(d, pty, monkeypatch, kind)
    monkeypatch.setattr(typed_line, "STUCK_SECONDS", 30)
    ok, note = await _composed(d, "a hand-off")
    assert ok and note
    await asyncio.sleep(0.4)
    assert len(pty.keys("l1", "\r")) == 1 and not pty.keys("l1", "\x15")


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["prompt", "question", "hint"])
async def test_a_dialog_is_not_cleared_under_either(daemon, monkeypatch,
                                                    kind):
    d, pty = _fake(daemon, monkeypatch)
    _dialog(d, pty, monkeypatch, kind)
    assert (await _composed(d, "a hand-off"))[0]
    await asyncio.sleep(0.8)
    assert len(pty.keys("l1", "\r")) == 1 and not pty.keys("l1", "\x15")


@pytest.mark.asyncio
async def test_a_picker_gets_nothing_more(daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch)

    def opened(sid, text):
        if text == "\r":
            pty.screens[sid].feed("\x1b[2J\x1b[HWhich one?\r\n❯ 1. Alpha\r\n")

    real = pty.write

    def write(handle, text="", data=None):
        ok = real(handle, text, data)
        opened("l1", text)
        return ok

    pty.write = write
    ok, note = await _composed(d, "a hand-off")
    assert ok and "cannot read" in note
    await asyncio.sleep(0.8)
    assert len(pty.keys("l1", "\r")) == 1 and not pty.keys("l1", "\x15")


# --- the screen is read again right before every repeated Enter -----------------


def _change_before_the_press(pty, monkeypatch, box):
    """The box becomes `box` after the last look said "swallowed" and before
    the repeated Enter is decided. No key is recorded: only the screen can
    tell."""
    real, changed = typed_line.press, []

    def press(port, line):
        if not changed:
            changed.append(line.enters)
            pty.boxes["l1"] = box
            pty._draw("l1")
        return real(port, line)

    monkeypatch.setattr(typed_line, "press", press)
    return changed


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["right after typing", "the later watch"])
@pytest.mark.parametrize("box", [
    "a person's own words", "a hand-off and mine", ""],
    ids=["their words", "words added", "empty"])
async def test_the_screen_is_read_again_before_a_repeated_enter(
        daemon, monkeypatch, route, box):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "STUCK_SECONDS", 30)
    if route == "right after typing":            # `typed_line._look`
        changed = _change_before_the_press(pty, monkeypatch, box)
        assert (await _composed(d, "a hand-off"))[0]
    else:                                        # `daemon._finish_line_now`
        with monkeypatch.context() as m:
            m.setattr(typed_line, "MAX_ENTERS", 1)
            assert (await _composed(d, "a hand-off"))[0]
        assert typed_line.RECORDS["h-l1"].state == typed_line.ENTERED
        changed = _change_before_the_press(pty, monkeypatch, box)
        await _until(lambda: changed)
    await asyncio.sleep(0.5)
    assert changed == [1]                        # it did come to a repeat
    assert len(pty.keys("l1", "\r")) == 1
    assert pty.boxes["l1"] == box and pty.submitted == []


# --- never a person's draft -----------------------------------------------------

OURS = "please look at the whole of the release notes before you go on"
THEIRS = "their own pasted paragraph, long enough to matter here"


@pytest.mark.asyncio
@pytest.mark.parametrize("box,key", [
    (OURS + " and mine", False),
    (OURS, True),
    ("[Pasted text #1 +3 lines]", False),
    (THEIRS + "[Pasted text #1 +1 line]", False),
], ids=["words added", "a key since", "their paste",
        "their paste after words"])
async def test_a_persons_draft_is_left_alone(daemon, monkeypatch, box, key):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "ENTER_LOOK_SECONDS", 0.1)

    def press(sid, text):
        if text == "\r":
            pty.on_write = None
            pty.deaf = 0
            pty.boxes[sid] = box
            if key:
                d._box_key_at = {"h-l1": time.monotonic()}

    pty.deaf = 1
    pty.on_write = press
    assert (await _composed(d, OURS))[0]
    pty.writes.clear()
    await asyncio.sleep(0.8)
    assert pty.writes == []
    pty.boxes["l1"] = box
    pty._draw("l1")
    ok, detail = await _composed(d, "the next")
    assert (ok, detail) == (False, dm.TERMINAL_DRAFT_REFUSAL)
    assert pty.writes == []


@pytest.mark.asyncio
async def test_a_persons_draft_rule_finishes_but_never_clears_their_message(
        daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch, deaf=1)
    ok, _ = await d._terminal_line_input("h-l1", "from my phone", "l1",
                                         from_phone=True)
    assert ok
    await _until(lambda: pty.submitted)
    assert len(pty.submitted) == 1

    pty.deaf = 9
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    assert (await d._terminal_line_input("h-l1", "a second one", "l1"))[0]
    await asyncio.sleep(0.8)
    assert not pty.keys("l1", "\x15") and pty.boxes["l1"].startswith("a sec")
    assert d._unsent_whose("h-l1") == ("own", "person")
    listed = d._steer_undelivered["l1"]
    assert len(listed) == 1 and "not sent" in listed[0].item["why"]
    events = _events(d, monkeypatch)
    pty.boxes["l1"] = ""                       # the person sends it
    pty._draw("l1")
    await _until(lambda: "h-l1" not in typed_line.RECORDS)
    assert not [e for e, _ in events if e == "typed_line_unsent"]


# --- across a restart -----------------------------------------------------------


async def _first_daemon(box, monkeypatch, line, after=None):
    """Daemon one types, presses once, leaves it pending and shuts down."""
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(typed_line, "ENTER_LOOK_SECONDS", 0.3)
    d = box.daemon()
    ok, note = await _type(d, box, "terminal", line)
    assert ok and note
    d._typed_watch.cancel()
    await d._save_typed_lines()
    typed_line.RECORDS.clear()
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 3)


async def _second_daemon(box, monkeypatch):
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0.1)
    d = box.daemon("second.json")
    d._prompts_by_session = lambda: {}
    await d._load_typed_lines()
    return d


@pytest.mark.slow
@pytest.mark.asyncio
async def test_after_a_restart_the_line_is_finished_once(tmp_path,
                                                         monkeypatch):
    line = _line(100) + " SECRETWORD"
    async with _box(tmp_path, "--swallow", "1") as box:
        await _first_daemon(box, monkeypatch, line)
        path = paths.TYPED_LINES_PATH
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert "SECRETWORD" not in path.read_text()
        assert "word1" not in path.read_text()
        d = await _second_daemon(box, monkeypatch)
        events = _events(d, monkeypatch)
        await _until(lambda: _submitted(box.log))
        await _until(lambda: box.handle not in typed_line.RECORDS)
        await asyncio.sleep(0.2)
        assert _submitted(box.log) == [line + "\n"]
        assert box.writes.count("\r") == 2
        assert events[-1][1]["after_restart"] is True
        await d._save_typed_lines()
        assert json.loads(path.read_text())["lines"] == []


@pytest.mark.slow
@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["box", "pid", "damaged"])
async def test_after_a_restart_nothing_is_pressed_when_unsure(
        tmp_path, monkeypatch, change):
    async with _box(tmp_path, "--swallow", "1") as box:
        await _first_daemon(box, monkeypatch, _line(100))
        path = paths.TYPED_LINES_PATH
        if change == "box":
            box.host.write(box.handle, "and theirs")
            await asyncio.sleep(0.3)
        elif change == "pid":
            doc = json.loads(path.read_text())
            doc["lines"][0]["pid"] += 1
            path.write_text(json.dumps(doc))
        else:
            path.write_text("{not json")
        await _second_daemon(box, monkeypatch)
        box.writes.clear()
        await asyncio.sleep(0.8)
        assert box.writes == [] and _submitted(box.log) == []


@pytest.mark.asyncio
async def test_after_a_restart_a_paste_placeholder_is_still_known(
        daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch, deaf=1)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    line = _line(600)

    def paste(sid, text):
        if text == "\r":
            pty.on_write = None
            pty.boxes[sid] = line[:256] + "[Pasted text #1 +1 line]"

    pty.on_write = paste
    assert (await _composed(d, line))[0]
    d._typed_watch.cancel()
    await d._save_typed_lines()
    typed_line.RECORDS.clear()
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 3)
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0.05)
    await d._load_typed_lines()
    await _until(lambda: pty.submitted)
    await asyncio.sleep(0.3)
    assert len(pty.submitted) == 1


@pytest.mark.asyncio
async def test_after_a_restart_the_hint_holds_every_key_with_no_record(
        daemon, monkeypatch):
    """Choice A: a dialog Dark Army has no record of yet, after a restart.
    Neither Enter nor Ctrl-U while the screen asks for an answer."""
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(typed_line, "STUCK_SECONDS", 30)
    assert (await _composed(d, "a hand-off"))[0]
    d._typed_watch.cancel()
    await d._save_typed_lines()
    typed_line.RECORDS.clear()
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 3)
    monkeypatch.setattr(typed_line, "STUCK_SECONDS", 0.1)
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0.05)
    pty.above = HINT
    pty._draw("l1")
    pty.writes.clear()
    await d._load_typed_lines()
    assert "h-l1" in typed_line.RECORDS
    await asyncio.sleep(0.8)
    assert pty.writes == []
    assert await d._input_line_ready("l1", "h-l1") is False
    session_io.remember_typed("h-l1", "a hand-off")
    assert await d._clear_own_words("h-l1", "l1") is False
    assert pty.writes == []


# --- whose words, and what is said ----------------------------------------------


@pytest.mark.parametrize("sender,who", [
    ("chief", "the Chief Agent"), ("person", "the person's chat"),
    ("dark_army", "Dark Army")])
def test_whose_words_name_dark_armys_own_sender(sender, who):
    words = chief.held_why_long("own", sender)
    assert f"a message from {who} that Dark Army typed there" in words
    assert "not sent yet" in words
    assert who in chief.held_back_line("mission", "Alpha", "own", ["x"],
                                       sender=sender)


@pytest.mark.asyncio
async def test_whose_words_are_named_on_the_states_line(daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(typed_line, "STUCK_SECONDS", 30)
    who = {"tab": "main", "session_id": "l1", "label": "tab main"}
    d._draft_routes = {"l1": "handoff"}
    assert (await _composed(d, "a hand-off"))[0]
    assert "Chief Agent" in d._delegate_state_words(who)
    assert await d._delegate_hold_why("main", "l1") == "own"
    typed_line.RECORDS.clear()
    assert "cannot tell whose" in d._delegate_state_words(who)
    d._box_key_at = {"h-l1": time.monotonic()}
    assert "a person's unsent words" in d._delegate_state_words(who)


def test_whose_words_the_hand_off_answer_is_true():
    assert chief.handed_words("Alpha", "") == "handed to Alpha"
    pending = chief.handed_words("Alpha", typed_line.PENDING_NOTE)
    assert pending.startswith("typed for Alpha, not confirmed yet")
    assert "Dark Army cannot read" in chief.handed_words(
        "Alpha", typed_line.UNSEEN_NOTE)
    assert chief.handed_words(
        "Alpha", steering.STEER_QUEUED_NOTE).startswith("typed for Alpha")


# --- bounds -----------------------------------------------------------------------


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_program_that_never_reads_is_busy_within_the_bound(
        tmp_path, monkeypatch):
    monkeypatch.setattr(typed_line, "BEHIND_SECONDS", 0.5)
    async with _box(tmp_path, "--deaf") as box:
        d = box.daemon()
        started = time.monotonic()
        ok, detail = await _type(d, box, "terminal", "a short line")
        assert (ok, detail) == (False, dm.TERMINAL_BUSY_REFUSAL)
        assert time.monotonic() - started < 3
        assert "\r" not in box.writes


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_raw_key_waits_behind_the_line_and_the_watch_ends(tmp_path):
    async with _box(tmp_path, "--stall-after", "256", "--stall", "0.5") as box:
        d = box.daemon()
        typing = asyncio.ensure_future(
            d._steer("terminal_line", "s1", {},
                     work=lambda: d._terminal_line_input(
                         box.handle, _line(600), "s1")))
        await _until(lambda: box.writes)
        d.terminal_stream_input(box.handle, b"k")
        assert (await typing)[0]
        await _until(lambda: box.writes[-1] == "k")
        assert box.writes[-2] == "\r"
        task = d.__dict__.get("_typed_watch")
        assert task is None or task.done()


# --- the real CLI, opt-in ---------------------------------------------------------


async def _real(tmp_path, monkeypatch, line, after_pieces):
    """A throwaway `claude` (own config, no hooks, a loopback stub for the
    model, no other network), frozen by SIGSTOP after `after_pieces` writes."""
    from tests.fixtures import real_claude
    async with real_claude.running(tmp_path) as real:
        d = BobDaemon(sessions_path=tmp_path / "sessions.json")
        ptyhost.install(real.host)
        d._pty = real.host
        real.host.bind(real.handle, "s1")
        d._session_states["s1"] = {"state": "idle", "provider": "claude"}
        write, count = real.host.write, [0]

        def freezing(handle, text="", data=None):
            ok = write(handle, text)
            count[0] += 1
            if count[0] == after_pieces:
                os.kill(real.pid, signal.SIGSTOP)
                asyncio.get_running_loop().call_later(
                    0.6, os.kill, real.pid, signal.SIGCONT)
            return ok

        real.host.write = freezing
        try:
            with steering.composing():
                ok, _ = await d._terminal_line_input(real.handle, line, "s1")
            assert ok
            await _until(lambda: real.prompts(), 20)
            await asyncio.sleep(1.0)
            assert [p.strip() for p in real.prompts()] == [line]
            assert input_draft.read(
                real.host.screen(real.handle)).state == input_draft.EMPTY
        finally:
            ptyhost.install(None)


@pytest.mark.slow
@pytest.mark.skipif(not (REAL and shutil.which("claude")),
                    reason="set DARK_ARMY_REAL_CLAUDE=1")
@pytest.mark.asyncio
@pytest.mark.parametrize("length,after", [(1270, 1), (200, 1)])
async def test_real_claude_frozen_mid_line(tmp_path, monkeypatch, length,
                                           after):
    await _real(tmp_path, monkeypatch, _line(length), after)


# --- the answer hint, everywhere ------------------------------------------------


@pytest.mark.asyncio
async def test_hint_already_up_nothing_is_written(daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch, deaf=0)
    pty.above = HINT
    pty._draw("l1")
    assert await _composed(d, "a hand-off") == (False,
                                                dm.TERMINAL_PROMPT_REFUSAL)
    assert pty.writes == []


@pytest.mark.asyncio
async def test_hint_appearing_mid_typing_holds_the_enter(daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch, deaf=0)

    def appear(sid, text):
        pty.above = HINT[:36] + "\u2026"   # a narrow pane cuts it off
        pty.on_write = None

    pty.on_write = appear
    assert await _composed(d, _line(600)) == (
        False, dm.TERMINAL_TYPED_NOT_SENT_REFUSAL)
    assert not pty.keys("l1", "\r") and not pty.keys("l1", "\x15")


def _send_route(d, pty, monkeypatch):
    monkeypatch.setattr(ptyhost, "owns", lambda pid: "h-l1")
    monkeypatch.setattr(ptyhost, "current", lambda: None)

    def send(handle, text, newline=True):
        pty.write(handle, text)
        return {"matched": True, "sent": True, "matchedBy": "pty"}

    monkeypatch.setattr(ptyhost, "send", send)
    session_io.set_watch(d._line_watch)


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["before", "mid"])
async def test_hint_on_the_send_text_kill_line_route(daemon, monkeypatch,
                                                     when):
    d, pty = _fake(daemon, monkeypatch, deaf=0)
    _send_route(d, pty, monkeypatch)
    if when == "before":
        pty.above = HINT
        pty._draw("l1")
    else:
        def appear(sid, text):
            pty.above = HINT
            pty.on_write = None

        pty.on_write = appear
    with steering.composing():
        reply = await session_io.send_text(1, "", "\x15/clear")
    assert reply["sent"] is False
    texts = [t for _, t in pty.writes]
    assert "\r" not in texts
    assert texts == ([] if when == "before" else ["\x15/clear"])


@pytest.mark.asyncio
async def test_hint_scrolled_off_a_tall_box_gets_no_second_enter(
        daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch, deaf=1)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(typed_line, "STUCK_SECONDS", 30)
    assert (await _composed(d, _line(1900)))[0]
    assert d._line_box("h-l1").partial
    d._typed_watch.cancel()
    await d._save_typed_lines()
    typed_line.RECORDS.clear()
    d._typed_unloaded = None
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 3)
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0.05)
    pty.writes.clear()
    await d._load_typed_lines()
    assert "h-l1" in typed_line.RECORDS
    await asyncio.sleep(0.8)
    assert pty.writes == []


@pytest.mark.asyncio
async def test_hint_stops_the_bare_kill_line_after_a_dropped_lead_line(
        daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch, deaf=0)
    sent: list = []

    async def send_text(pid, tty, text, newline=True, **kw):
        sent.append(text)
        pty.above = HINT
        pty._draw("l1")
        kw["still_clear"]() if kw.get("still_clear") else None
        return {"matched": True, "sent": False, "typedNotSent": True}

    monkeypatch.setattr(session_io, "send_text", send_text)
    monkeypatch.setattr(d, "_typing_pid", lambda sid: 1)
    asked: list = []
    result = await d._lead_line_now(
        "l1", "words", judge=lambda: "late" if asked.append(1) or
        len(asked) > 1 else "")
    assert result[0] is False and result[3] is True
    assert len(sent) == 1


# --- the other review findings ---------------------------------------------------


@pytest.mark.asyncio
async def test_a_hand_off_by_typed_reply_says_not_confirmed(daemon,
                                                            monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(typed_line, "STUCK_SECONDS", 30)
    d.typed_reply_enabled = True
    d._session_states["l1"]["state"] = "idle"
    monkeypatch.setattr(d, "_reconciled_categories", lambda: {"l1": "sleeping"})
    monkeypatch.setattr(d, "_roster_pid", lambda *a: 1)
    monkeypatch.setattr(d, "_ensure_session_pid", lambda *a: 1)
    _send_route(d, pty, monkeypatch)
    ok, detail = await d.chief_delegate("bob", "mission", "run it", tab="main")
    assert ok, detail
    assert "typed for" in detail and "not confirmed yet" in detail, detail
    assert "handed to" not in detail


@pytest.mark.asyncio
@pytest.mark.parametrize("event", ["hook", "resume"])
async def test_a_reload_or_hook_during_the_look(daemon, monkeypatch, event):
    d, pty = _fake(daemon, monkeypatch, deaf=1)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(dm, "TYPED_LINE_RETYPE_DELAY_SECONDS", 0.05)

    def fire(sid, text):
        if text != "\r":
            return
        pty.on_write = None
        if event == "hook":
            asyncio.get_running_loop().call_soon(
                d._typed_line_fate, "dismiss", "UserPromptSubmit", "l1", {})
        else:
            asyncio.get_running_loop().call_soon(
                d._typed_line_fate, "session_start", "SessionStart", "l1",
                {"source": "resume"})

    pty.on_write = fire
    assert (await _composed(d, "a hand-off"))[0]
    if event == "hook":
        assert "l1" not in d._typed_unconfirmed
        return
    await _until(lambda: pty.submitted)
    await asyncio.sleep(0.5)
    assert pty.submitted == [("l1", "a hand-off")]


@pytest.mark.asyncio
async def test_rows_wait_for_the_broker_and_are_not_written_over(
        daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(typed_line, "STUCK_SECONDS", 30)
    assert (await _composed(d, "a hand-off"))[0]
    d._typed_watch.cancel()
    await d._save_typed_lines()
    typed_line.RECORDS.clear()
    d._typed_unloaded = None
    pty.connected = False
    await d._load_typed_lines()
    await d._save_typed_lines()
    assert len(json.loads(paths.TYPED_LINES_PATH.read_text())["lines"]) == 1
    assert not typed_line.RECORDS
    pty.connected = True
    await _until(lambda: "h-l1" in typed_line.RECORDS)


@pytest.mark.asyncio
async def test_a_clear_stopped_partway_is_resumed(daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    line = "\n".join(["first row of the words", "second row", "third row"])
    real = pty.write

    def write(handle, text="", data=None):
        ok = real(handle, text, data)
        if text == "\x15" and len(pty.keys("l1", "\x15")) == 2:
            pty.above = HINT             # a dialog, partway through
            pty._draw("l1")
        return ok

    pty.write = write
    pty.screens["l1"].feed("\x1b[?2004h")        # takes a line with breaks
    d._draft_routes = {"l1": "handoff"}
    assert (await _composed(d, line))[0]
    await _until(lambda: len(pty.keys("l1", "\x15")) == 2)
    await asyncio.sleep(0.4)
    assert pty.boxes["l1"] and len(pty.keys("l1", "\x15")) == 2
    assert not d.notes
    pty.above = ""
    pty._draw("l1")
    await _until(lambda: d.notes)
    assert pty.boxes["l1"] == ""


@pytest.mark.asyncio
async def test_a_kill_line_that_does_nothing_is_pressed_once(daemon,
                                                             monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(dm, "OWN_WORDS_FIRST_SECONDS", 0.1)
    real = pty.write

    def write(handle, text="", data=None):
        if text == "\x15":
            pty.writes.append(("l1", text))
            return True
        return real(handle, text, data)

    pty.write = write
    d._draft_routes = {"l1": "handoff"}
    assert (await _composed(d, "a hand-off"))[0]
    await _until(lambda: d.notes)
    await asyncio.sleep(0.8)
    assert len(pty.keys("l1", "\x15")) == 1
    assert len(d.notes) == 1 and "could not clear it" in d.notes[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,route", [("milestone", ""), ("answer", ""),
                                        ("milestone", "c1")])
async def test_a_lost_notice_is_named_and_an_older_hand_off_stands(
        daemon, monkeypatch, kind, route):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    climbed: list = []
    monkeypatch.setattr(d, "_lead_route_undelivered", climbed.append)
    monkeypatch.setattr(d, "_lead_route_landed", lambda *a: None)
    older = {"at": time.time(), "text": "the older work", "kind": "handoff",
             "target": "mission", "cards": None, "label": "tab main",
             "before": "", "submits": 0, "seen_working": False}
    d._chief_state()["delegations"]["l1"] = dict(older)
    ok, note = await d._delegate_send(
        "bob", "l1", "mission", "a later notice", "tab main", kind=kind,
        route=route)
    assert ok and note
    assert d._chief_state()["delegations"]["l1"] != older
    await _until(lambda: not typed_line.RECORDS)
    assert d._chief_state()["delegations"]["l1"] == dict(older, revoked=True)
    if route:
        assert climbed == [route] and not d.notes
    else:
        assert "your hand-off" not in d.notes[0]
        assert ("card notice" if kind == "milestone"
                else "person's answer") in d.notes[0]


@pytest.mark.asyncio
async def test_a_shutdown_while_waiting_after_a_clear_still_tells(
        daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(typed_line, "LATE_HOOK_SECONDS", 30)
    d._draft_routes = {"l1": "handoff"}
    assert (await _composed(d, "a hand-off"))[0]
    await _until(lambda: typed_line.RECORDS["h-l1"].state == "cleared")
    d._typed_watch.cancel()
    await d._save_typed_lines()
    typed_line.RECORDS.clear()
    d._typed_unloaded = None
    monkeypatch.setattr(typed_line, "LATE_HOOK_SECONDS", 0.1)
    await d._load_typed_lines()
    await _until(lambda: d.notes)
    assert "did not get your hand-off" in d.notes[0]


def test_a_saved_row_with_an_impossible_number_is_dropped():
    assert typed_line.restore({"handle": "h", "salt": "s",
                               "pid": float("inf")}) is None


# --- a lost line undoes nothing taken back since --------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["everything", "switch_off", "one_card"])
async def test_a_lost_line_restores_no_permission_taken_since(
        daemon, monkeypatch, how):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    older = {"at": time.time(), "text": "the older work", "kind": "handoff",
             "target": "mission", "cards": None, "label": "tab main",
             "before": "", "submits": 0, "seen_working": False}
    d._chief_state()["delegations"]["l1"] = dict(older)
    ok, note = await d._delegate_send(
        "bob", "l1", "mission", "a later notice", "tab main",
        kind="milestone")
    assert ok and note
    if how == "everything":
        d._permission_end_turns("main", "l1")
    elif how == "switch_off":
        d._permission_end_all("switched_off")
    else:
        d._permission_mark_taken("main", "c1")
    await _until(lambda: not typed_line.RECORDS)
    record = d._chief_state()["delegations"]["l1"]
    assert record["text"] == "the older work"
    assert record["revoked"] is True


# --- a slow Ctrl-U -----------------------------------------------------------------

ROWS = "\n".join(["first row of the words", "second row", "third row"])


def _slow_first_kill(pty, delay=0.4):
    """The first Ctrl-U takes effect only after `delay`."""
    real = pty.write

    def write(handle, text="", data=None):
        if text == "\x15" and len(pty.keys("l1", "\x15")) == 0:
            pty.writes.append(("l1", text))

            def late():
                pty.boxes["l1"] = "\n".join(
                    pty.boxes["l1"].split("\n")[:-1])
                pty._draw("l1")

            asyncio.get_running_loop().call_later(delay, late)
            return True
        return real(handle, text, data)

    pty.write = write


@pytest.mark.asyncio
async def test_a_slow_kill_line_is_resumed_on_an_entered_line(daemon,
                                                              monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(typed_line, "MAX_ENTERS", 1)
    monkeypatch.setattr(dm, "OWN_WORDS_FIRST_SECONDS", 0.1)
    _slow_first_kill(pty)
    pty.screens["l1"].feed("\x1b[?2004h")
    d._draft_routes = {"l1": "handoff"}
    assert (await _composed(d, ROWS))[0]
    await _until(lambda: not typed_line.RECORDS)
    assert pty.boxes["l1"] == "" and len(d.notes) == 1


@pytest.mark.asyncio
async def test_a_slow_kill_line_is_resumed_on_a_held_back_line(daemon,
                                                               monkeypatch):
    d, pty = _fake(daemon, monkeypatch)
    monkeypatch.setattr(dm, "OWN_WORDS_FIRST_SECONDS", 0.1)
    monkeypatch.setattr(dm, "OWN_WORDS_LOOKS", 1)
    session_io.remember_typed("h-l1", ROWS)
    pty.type_draft("l1", ROWS)
    _slow_first_kill(pty)
    assert await d._input_line_ready("l1", "h-l1") is False
    assert await d._input_line_ready("l1", "h-l1") is False   # unmoved yet
    assert len(pty.keys("l1", "\x15")) == 1
    await asyncio.sleep(0.5)
    assert await d._input_line_ready("l1", "h-l1") is True
    assert pty.boxes["l1"] == ""


@pytest.mark.asyncio
async def test_hint_out_of_sight_above_a_high_box_gets_no_second_enter(
        daemon, monkeypatch):
    d, pty = _fake(daemon, monkeypatch, deaf=1)
    real = pty._draw

    def high(sid):                       # the upper rule in the top row
        real(sid)
        pty.screens[sid].feed("\x1b7\x1b[1;1H\x1b[2M\x1b8\x1b[2A")

    pty._draw = high
    pty._draw("l1")
    assert (await _composed(d, "a hand-off"))[0]
    reading = d._line_box("h-l1")
    assert reading.partial is False and reading.breaks == 1
    assert len(pty.keys("l1", "\r")) == 1


# --- a window of Claude Code's own over the box ---------------------------------


class Windowed(Swallow):
    """`Swallow` with windows drawn over the box; one Esc closes the top one,
    and no other key reaches the box while one is up."""

    def __init__(self, *sids):
        self.windows: list = []
        self.stays = False
        super().__init__(*sids)

    def _draw(self, sid):
        if self.windows:
            paint(self.screens[sid], self.windows[0](80))
        else:
            super()._draw(sid)

    def write(self, handle, text="", data=None):
        sid = self._sid(handle)
        if not self.windows:
            done = super().write(handle, text, data)
            self._draw(sid)          # a window that opened on this write
            return done
        self.writes.append((sid, text))
        if text == "\x1b" and not self.stays:
            self.windows.pop(0)
        self._draw(sid)
        return True


def _windowed(daemon, monkeypatch, *windows):
    d, _ = _lead(daemon, monkeypatch, {"main": "l1"})
    pty = d._pty = Windowed("l1")
    pty.windows = list(windows)
    pty._draw("l1")
    d._session_states["l1"] = {"state": "idle", "provider": "claude"}
    monkeypatch.setattr(typed_line, "ENTER_LOOK_SECONDS", 0.5)
    monkeypatch.setattr(dm, "WINDOW_CLOSE_SECONDS", 0.3)
    monkeypatch.setattr(ptyhost, "owns", lambda pid: "h-l1")
    monkeypatch.setattr(ptyhost, "send", lambda handle, text, newline: {
        "matched": True, "sent": pty.write(handle, text)})
    session_io.set_watch(d._line_watch)
    return d, pty, _events(d, monkeypatch)


def _met(events):
    return [(p["kind"], p["outcome"], p["screens"])
            for e, p in events if e == "typed_line_window_met"]


async def _either(d, route, line):
    """`(sent, what was said)` by either typing route."""
    with steering.composing():
        if route == "terminal":
            return await d._terminal_line_input("h-l1", line, "l1")
        reply = await session_io.send_text(4242, "", line)
        return reply["sent"], reply.get("error", "")


@pytest.mark.asyncio
@pytest.mark.parametrize("window,route", [
    (offer_one, "terminal"), (offer_one, "send_text"),
    (offer_two, "terminal")],
    ids=["first screen", "by send_text", "second screen"])
async def test_the_offer_over_the_box_is_closed_and_the_line_typed_once(
        daemon, monkeypatch, window, route):
    d, pty, events = _windowed(daemon, monkeypatch, window)
    ok, _ = await _either(d, route, "a hand-off")
    assert ok
    assert [t for _, t in pty.writes] == ["\x1b", "a hand-off", "\r"]
    assert pty.submitted == [("l1", "a hand-off")]
    assert _met(events) == [("offer", "closed", 1)]


@pytest.mark.asyncio
@pytest.mark.parametrize("window,route", [
    (model_list, "terminal"), (noticed_list, "send_text")],
    ids=["terminal", "send_text, a notice on its edge"])
async def test_an_unknown_window_over_the_box_is_refused_every_byte(
        daemon, monkeypatch, window, route):
    d, pty, events = _windowed(daemon, monkeypatch, window)
    assert await _either(d, route, "3") == (
        False, dm.TERMINAL_WINDOW_REFUSAL)
    assert pty.writes == []
    assert _met(events) == [("other", "refused", 0)]
    pty.windows = []                      # the person closes it
    pty._draw("l1")
    ok, _ = await _either(d, route, "3")
    assert ok
    assert pty.submitted == [("l1", "3")]


@pytest.mark.asyncio
async def test_a_window_opening_over_the_box_mid_line_stops_the_enter(
        daemon, monkeypatch):
    d, pty, events = _windowed(daemon, monkeypatch)
    line = _line(600)

    def opens(sid, text):
        pty.on_write = None
        pty.windows = [model_list]

    pty.on_write = opens
    ok, _ = await _either(d, "terminal", line)
    assert not ok
    assert [t for _, t in pty.writes] == [line[:256]]
    assert _met(events) == [("other", "stopped", 0)]


@pytest.mark.asyncio
async def test_an_offer_over_the_box_that_stays_is_refused(daemon,
                                                           monkeypatch):
    d, pty, events = _windowed(daemon, monkeypatch, offer_one)
    pty.stays = True
    assert await _either(d, "terminal", "a hand-off") == (
        False, dm.TERMINAL_WINDOW_REFUSAL)
    assert [t for _, t in pty.writes] == ["\x1b"]
    assert _met(events) == [("offer", "refused", 1)]
    # The terminal closes while the offer is closing: nothing more is typed.
    pty.writes.clear()
    drawn = pty.screen
    monkeypatch.setattr(pty, "screen",
                        lambda handle: None if pty.writes else drawn(handle))
    assert await _either(d, "terminal", "a hand-off") == (
        False, dm.TERMINAL_WINDOW_REFUSAL)
    assert [t for _, t in pty.writes] == ["\x1b"]


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["permission", "a fresh key"])
async def test_the_offer_over_the_box_is_left_under_a_permission_prompt_or_a_fresh_key(
        daemon, monkeypatch, why):
    d, pty, events = _windowed(daemon, monkeypatch, offer_one)
    if why == "permission":
        monkeypatch.setattr(d, "_prompts_by_session", lambda: {"l1": True})
    else:
        d._terminal_keys = {"h-l1": input_draft.Keys(time.monotonic(), False)}
    with steering.composing():
        reply = await session_io.send_text(4242, "", "a hand-off")
    assert reply["sent"] is False and pty.writes == []
    assert _met(events) == [("offer", "refused", 0)]


@contextlib.asynccontextmanager
async def _asked_for_the_offer(folder, args=()):
    """A throwaway real `claude` with the offer's own command entered, and one
    daemon over it."""
    folder.mkdir()
    async with real_claude.running(folder, permission_mode="auto",
                                   args=args) as run:
        run.host.bind(run.handle, "s1")
        d = BobDaemon(sessions_path=folder / "sessions.json")
        ptyhost.install(run.host)
        d._pty = run.host
        d._session_states["s1"] = {"state": "idle", "provider": "claude"}
        session_io.set_watch(d._line_watch)
        try:
            run.host.write(run.handle, "/auto-mode-setup")
            await asyncio.sleep(1.0)
            run.host.write(run.handle, "\r")
            await asyncio.sleep(2.0)
            yield d, run
        finally:
            ptyhost.install(None)


@pytest.mark.slow
@pytest.mark.skipif(not REAL, reason="set DARK_ARMY_REAL_CLAUDE=1")
@pytest.mark.asyncio
async def test_real_claude_offer_over_the_box(tmp_path):
    """The offer's second screen, opened by its own command: what 2.1.352
    draws is known, one Esc closes it, and the line starts one turn. The
    first screen is Claude Code's to raise and is drawn from its measurements
    above. Launched with the switch there is no such command, so no offer."""
    async with _asked_for_the_offer(tmp_path / "offered") as (d, run):
        assert d._window_over_box(run.handle) == "offer"
        line = "word0 is the answer"
        with steering.composing():
            assert await d._terminal_line_input(
                run.handle, line, "s1") == (True, "")
        await _until(lambda: run.prompts(), 20)
        await asyncio.sleep(1.0)
        assert run.prompts() == [line]
    switch = tuple(dispatch.offer_off_argv([shutil.which("claude")])[1:])
    async with _asked_for_the_offer(tmp_path / "off", switch) as (d, run):
        assert d._window_over_box(run.handle) == ""
        await _the_persons_own_windows(d, run)


async def _the_persons_own_windows(d, run):
    """What a person opens themselves: each takes no line. `/model` follows
    deleted words at once, so their notice sits on its edge."""
    def screen():
        return run.host.screen(run.handle)

    def box():
        return input_draft.read(screen())

    def edged():
        screen().cursor                    # parses what is waiting
        return any(row[0][0] == "\u2594" and any(
            cell[0].isalpha() for cell in row) for row in screen().lines)

    async def command(name):
        run.host.write(run.handle, name)
        await _until(lambda: box().state == input_draft.DRAFT
                     and name in box().text, 20)
        run.host.write(run.handle, "\r")

    def text():
        screen().cursor
        return "\n".join("".join(c[0] for c in row) for row in screen().lines)

    async def refused(closing):
        await _until(lambda: d._window_over_box(run.handle) == "other", 20)
        with steering.composing():
            assert await d._terminal_line_input(
                run.handle, "word0 is the answer", "s1") == (
                    False, dm.TERMINAL_WINDOW_REFUSAL)
        run.host.write(run.handle, closing)
        if closing == "\x1b":
            await _until(lambda: box().state == input_draft.EMPTY
                         or "esc to close" in text(), 20)
            if box().state != input_draft.EMPTY:
                run.host.write(run.handle, closing)
        await _until(lambda: box().state == input_draft.EMPTY, 20)

    await command("/config")
    # `/config` takes two: the first only leaves its search field.
    await refused("\x1b")
    run.host.write(run.handle, "words to delete")
    await _until(lambda: box().state == input_draft.DRAFT, 20)
    run.host.write(run.handle, "\x15")
    await _until(lambda: box().state == input_draft.EMPTY, 20)
    await command("/model")
    await _until(edged, 20)
    await refused("\x1b")
    run.host.write(run.handle, "\x12")        # the history search
    await refused("\x1b")
    run.host.write(run.handle, "\x0f")        # the full transcript
    await refused("\x0f")
    assert run.prompts() == []


# --- the shared last look ------------------------------------------------------


def _looking(daemon, monkeypatch):
    """`_windowed` with no window, and the daemon's own reading of the open
    prompts in place of the fixture's stand-in."""
    d, pty, events = _windowed(daemon, monkeypatch)
    monkeypatch.setattr(d, "_prompts_by_session",
                        BobDaemon._prompts_by_session.__get__(d))
    monkeypatch.setattr(d, "_permission_snapshot", lambda: [])
    return d, pty, events


def _report(d, monkeypatch, kind, sid="l1"):
    if kind == "prompt":
        monkeypatch.setattr(d, "_permission_snapshot",
                            lambda: [{"session_id": sid}])
    else:
        d._pending_questions[sid] = {"q": 1}


def _seen_by(events):
    return [p["seen_by"] for e, p in events if e == "typed_line_prompt_met"]


async def _account_move(d, monkeypatch):
    async def unchecked(ep):
        return "", None

    async def journal(*a, **kw):
        return ""

    monkeypatch.setattr(d, "_handoff_card_check", unchecked)
    monkeypatch.setattr(d, "_handoff_journal", journal)
    monkeypatch.setattr(d, "_chief_collect_before_move", lambda sid: None)
    return await d._handoff_ask_now("l1", SimpleNamespace())


@pytest.mark.asyncio
@pytest.mark.parametrize("sender,kind", [
    ("account move", "prompt"), ("limit resume", "prompt"),
    ("compact", "question"), ("low priority", "question")])
async def test_last_look_a_prompt_that_opens_late_gets_no_key(
        daemon, monkeypatch, sender, kind):
    d, pty, events = _looking(daemon, monkeypatch)
    _journal(d, monkeypatch)
    monkeypatch.setattr(d, "_ensure_session_pid", lambda sid, st: 4242)
    d._active_notifications["l1"] = {"hook": "StopFailure",
                                     "error_kind": "rate_limit"}
    ready = d._input_line_ready

    async def opens(*a, **kw):
        answer = await ready(*a, **kw)
        _report(d, monkeypatch, kind)
        # A dialog in a shape the screen reader does not know.
        pty._draw = lambda sid: paint(pty.screens[sid], (
            ["", " Run this command?", "  > Yes", "    No"], (2, 2)))
        pty._draw("l1")
        return answer

    monkeypatch.setattr(d, "_input_line_ready", opens)
    send = {
        "account move": lambda: _account_move(d, monkeypatch),
        "limit resume": lambda: d._limit_resume_now("l1", 4242),
        "compact": lambda: d._auto_compact_now("l1", 4242, "claude"),
        "low priority": lambda: d._low_priority_session_now("l1"),
    }[sender]
    assert not (await send())[0]
    assert pty.writes == [] and pty.submitted == []
    assert _seen_by(events) == ["record"]


@pytest.mark.asyncio
async def test_last_look_a_prompt_between_the_words_and_the_enter(
        daemon, monkeypatch):
    d, pty, events = _looking(daemon, monkeypatch)
    pty.on_write = lambda sid, text: _report(d, monkeypatch, "prompt")
    reply = await session_io.send_text(4242, "", "a hand-off")
    assert reply["sent"] is False
    assert [t for _, t in pty.writes] == ["a hand-off"]
    assert _seen_by(events) == ["record"]


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["the name trails a clear", "the check raises"])
async def test_last_look_finds_the_session_or_types_nothing(
        daemon, monkeypatch, why):
    d, pty, events = _looking(daemon, monkeypatch)
    if why == "the check raises":
        def boom():
            raise RuntimeError("no")

        monkeypatch.setattr(d, "_prompts_by_session", boom)
    else:
        d._session_states["l1"]["pid"] = 4242
        monkeypatch.setattr(pty, "get", lambda handle: SimpleNamespace(
            exited=False, session_id="before", handle=handle, pid=4242))
        _report(d, monkeypatch, "prompt")
    reply = await session_io.send_text(4242, "", "a hand-off")
    assert reply["sent"] is False and pty.writes == []
    assert _seen_by(events) == [
        "unsure" if why == "the check raises" else "record"]
    if why == "the check raises":
        # A screen that cannot be read blocks too, with the record check
        # working and nothing on record, and is not called "screen".
        monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
        monkeypatch.setattr(input_draft, "answer_hint", lambda screen: 1 / 0)
        reply = await session_io.send_text(4242, "", "a hand-off")
        assert reply["sent"] is False and pty.writes == []
        assert _seen_by(events) == ["unsure", "unsure"]
    else:
        # The same reading holds a repeat Enter for a swallowed line.
        d._session_states["before"] = {"state": "idle", "provider": "claude"}
        line = typed_line.make("h-l1", "a hand-off", True)
        line.session_id, line.enters = "before", 1
        pty.type_draft("l1", "a hand-off\n")
        assert not d._line_may_press(line)
        monkeypatch.setattr(d, "_permission_snapshot", lambda: [])
        assert d._line_may_press(line)


@pytest.mark.asyncio
async def test_last_look_leaves_an_answer_given_on_purpose(daemon,
                                                           monkeypatch):
    d, pty, events = _looking(daemon, monkeypatch)
    _report(d, monkeypatch, "prompt")
    reply = await session_io.send_text(4242, "", "1", newline=False)
    assert reply["sent"] and [t for _, t in pty.writes] == ["1"]
    assert _seen_by(events) == []
