"""`boxed_browser.py`: ask before a browser starts inside a box, try once, and
keep the crash for the agent. No case here starts a browser: the "browser" is a
small script, and the only signal any of them ends with is SIGHUP, which macOS
writes no crash report for."""

import fcntl
import json
import os
import stat
import sys

import pytest

from dark_army_daemon import boxed_browser as box

_OTHER = next(n for n in box.SERVICES if n != box.MUST)


def _answers(**changed):
    answers = {name: 0 for name in (*box.SERVICES, box.RENDEZVOUS)}
    answers.update(changed)
    return answers


@pytest.mark.parametrize("answers, ok, named", [
    (_answers(**{box.MUST: 1100}), False, box.MUST),
    (_answers(**{_OTHER: 1100}), False, _OTHER),
    (_answers(**{_OTHER: 1102}), True, ""),
    (None, False, "could not ask"),
], ids=["must-refused", "another-refused", "one-nobody-by-that-name", "no-answer"])
def test_the_verdict_on_what_the_box_answered(answers, ok, named):
    got, reason = box.verdict(answers)
    assert got is ok, reason
    assert named in reason
    if not ok:
        assert reason.startswith("Chrome was not started:")


@pytest.mark.slow
def test_a_crash_is_written_down_and_not_tried_again_until_it_is_read(
        tmp_path, monkeypatch, capsys):
    marker = tmp_path / "starts"
    browser = tmp_path / "browser"
    browser.write_text(
        "#!%s\nimport os, signal\n"
        "open(%r, 'a').write('x')\n"
        "signal.signal(signal.SIGHUP, signal.SIG_DFL)\n"
        "os.kill(os.getpid(), signal.SIGHUP)\n" % (sys.executable, str(marker)))
    browser.chmod(0o755)
    stand_in = tmp_path / "sandbox-exec"   # drops `-p <text>`, runs the rest
    stand_in.write_text('#!/bin/sh\nshift 3\nexec "$@"\n')
    stand_in.chmod(0o755)
    monkeypatch.setattr(box, "SANDBOX", str(stand_in))
    monkeypatch.setattr(box, "ask_profile", lambda text: (True, "", []))
    monkeypatch.setattr(box, "REPORT_WAIT", 0)
    monkeypatch.setattr(box, "REPORTS", str(tmp_path))
    monkeypatch.setenv("SCRATCH", str(tmp_path))
    first, second = tmp_path / "a.sb", tmp_path / "b.sb"
    first.write_text("(version 1)(allow default)")
    second.write_text("(version 1)(allow default)(deny network*)")

    def run(profile, *extra):
        return box.main(["run", "--profile", str(profile), *extra, "--", str(browser)])

    assert box.main(["run", "--profile", str(first), "--",
                     "-D", "k=v", str(browser)]) == 2
    held = os.open(os.path.join(box.note_folder(), "%s.lock" % box.note_key(
        os.path.realpath(browser))), os.O_WRONLY | os.O_CREAT, 0o600)
    fcntl.flock(held, fcntl.LOCK_EX)
    assert run(first) == 5             # another run of this key is going
    os.close(held)
    assert not marker.exists()

    assert run(first) == 4
    (note,) = (tmp_path / "boxed-browser").glob("*.json")
    assert stat.S_IMODE(note.stat().st_mode) == 0o600
    note_id = note.stem.rsplit("-", 1)[1]
    capsys.readouterr()

    assert run(second) == 5            # another box is not a new try
    assert str(note) in capsys.readouterr().err
    assert run(second, "--after", "00000000") == 5
    assert marker.read_text() == "x"

    def report(pid, since):            # the note is there before the wait
        assert len(list((tmp_path / "boxed-browser").glob("*.json"))) == 2
        return "/a/report.ips"

    monkeypatch.setattr(box, "find_report", report)
    assert run(second, "--after", note_id) == 4   # once, and it crashed again
    newest = box.newest_note(box.note_folder(), box.note_key(os.path.realpath(browser)))
    with open(newest[0], encoding="utf-8") as handle:
        assert json.load(handle)["report"] == "/a/report.ips"
    assert marker.read_text() == "xx"
    assert run(second, "--after", note_id) == 5   # that id is spent
    assert marker.read_text() == "xx"


@pytest.mark.slow
@pytest.mark.skipif(bool(os.environ.get("DARK_ARMY_FAULT_BOX")),
                    reason="sandbox-exec cannot nest")
def test_a_real_box_without_the_must_service_is_refused_by_name(tmp_path, capsys):
    profile = tmp_path / "p.sb"
    profile.write_text('(version 1)(allow default)'
                       '(deny mach-lookup (global-name "%s"))' % box.MUST)
    assert box.main(["ask", "--profile", str(profile)]) == 3
    assert box.MUST in capsys.readouterr().out
    profile.write_text("(version 1)(allow nonsense")
    assert box.main(["ask", "--profile", str(profile)]) == 3
    assert "sandbox-exec" in capsys.readouterr().out
