"""`tools/review_timing.py`: how long the Review & merge helpers took and how
they ran the host suite, on synthetic transcripts under `tmp_path`."""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))

import review_timing as rt  # noqa: E402  (needs the path above)

from dark_army_daemon import dispatch  # noqa: E402

T0 = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)
FAST = ("cd host && python3 ../tools/suite_lock.py -- .venv/bin/pytest -q "
        "-n 8 -p no:cacheprovider")
SLOW = "cd host && .venv/bin/pytest -q"


@pytest.mark.parametrize("command, expected", [
    (SLOW, (1, 1)),
    ("python -m pytest -q", (1, 1)),
    ("../../host/.venv/bin/python -m pytest -q -p no:cacheprovider 2>&1 | tail -30", (1, 1)),
    (FAST, (1, 0)),
    ("cd host && .venv/bin/pytest -q -n auto > $S/pytest.log 2>&1", (1, 0)),
    ("cd host && .venv/bin/pytest -q -n8 tests/", (1, 0)),
    ('sh -c "cd host && .venv/bin/pytest -q"', (1, 1)),
    ('python3 ../tools/suite_lock.py --label x -- sh -c "pytest -q" > log', (1, 1)),
    ("for i in 1 2 3; do python3 $W/tools/suite_lock.py -- $W/.venv/bin/pytest -q -n 8; done", (1, 0)),
    ("cd host && .venv/bin/pytest -q tests/test_x.py", (0, 0)),
    ("cd host && .venv/bin/pytest -q tests/test_x.py::test_a", (0, 0)),
    ("cd host && .venv/bin/pytest -q -k verdict", (0, 0)),
    ("cd host && .venv/bin/pytest -q -m swift_pin -n 8", (0, 0)),
    ("cd host && .venv/bin/pytest -q $FILES", (0, 0)),
    ('grep -n "pytest -q" CLAUDE.md', (0, 0)),
    ('git commit -m "run pytest -q once"', (0, 0)),
    ("cat <<'X' > note.md\ncd host && pytest -q\nX\necho done", (0, 0)),
    ("echo ok  # then pytest -q", (0, 0)),
])
def test_which_commands_are_whole_host_runs(command, expected):
    assert rt.host_runs(command) == expected


def test_the_opening_is_the_start_of_the_review_and_merge_preamble():
    assert dispatch.REVIEW_MERGE_PREAMBLE.startswith(rt.OPENING)
    assert not dispatch.REVIEW_PREAMBLE.startswith(rt.OPENING)


def _stamp(minute: float) -> str:
    return (T0 + dt.timedelta(minutes=minute)).isoformat().replace("+00:00", "Z")


class World:
    """Two account roots, one checkout and an event log."""

    def __init__(self, tmp: Path):
        self.checkout = tmp / "repo"
        self.checkout.mkdir()
        self.roots = [tmp / ".claude/projects", tmp / ".claude-two/projects"]
        self.log = tmp / "event-log.jsonl"
        self.log.write_text("", encoding="utf-8")

    def session(self, card, *, start=0.0, minutes=5.0, commands=(), root=0,
                opening=rt.OPENING + " review finds.", results=(),
                name="s.jsonl", broken=False):
        folder = self.roots[root] / rt.encode(
            f"{self.checkout}/.worktrees/card-{card}")
        folder.mkdir(parents=True, exist_ok=True)
        records = [{"type": "user", "timestamp": _stamp(start),
                    "message": {"content": opening}}]
        for i, command in enumerate(commands):
            call = {"type": "assistant", "timestamp": _stamp(start + 1),
                    "message": {"content": [{
                        "type": "tool_use", "id": f"{card}-{name}-{i}",
                        "name": "Bash", "input": {"command": command}}]}}
            records += [call, call]  # the harness writes a call twice
        for text in results:
            records.append({"type": "user", "timestamp": _stamp(start + 2),
                            "message": {"content": [{
                                "type": "tool_result", "content": text}]}})
        records.append({"type": "system", "timestamp": _stamp(start + minutes)})
        lines = [json.dumps(r) for r in records]
        if broken:
            lines.insert(1, '{"type": "assi')
        (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def merged(self, card, minute=60.0):
        with open(self.log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "kind": "card_merged", "card_id": card + "0" * 24,
                "ts": (T0 + dt.timedelta(minutes=minute)).timestamp()}) + "\n")

    def argv(self, *extra):
        out = ["--checkout", str(self.checkout), "--event-log", str(self.log)]
        for root in self.roots:
            out += ["--claude-root", str(root)]
        return out + list(extra)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_one_card_counts_both_accounts_and_each_call_once(world, capsys):
    world.session("aaaaaaaa", minutes=6, commands=[SLOW], broken=True,
                  results=["suite lock: acquired (pytest) after 1m 30s",
                           "suite lock: acquired (pytest) after 1m 30s"])
    world.session("aaaaaaaa", start=10, minutes=3, commands=[FAST], root=1,
                  name="retry.jsonl",
                  results=["suite lock: gave up after 15m 0s waiting for pid 1 (x); nothing ran"])
    world.merged("aaaaaaaa")
    assert rt.main(world.argv("--last", "1")) == 1
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if x.startswith("aaaaaaaa"))
    assert "9.0 min" in line and "2 whole runs" in line
    assert "1 in one process" in line and "at least 16m 30s" in line
    assert SLOW not in out and rt.OPENING not in out


def test_unmerged_cards_and_other_helpers_are_left_out(world, capsys):
    world.session("aaaaaaaa", commands=[FAST])
    world.merged("aaaaaaaa")
    world.session("bbbbbbbb", commands=[SLOW])                 # never merged
    world.session("cccccccc", start=120, commands=[SLOW])
    world.merged("cccccccc", minute=30)                        # merged before
    world.session("dddddddd", commands=[SLOW],
                  opening=dispatch.REVIEW_PREAMBLE)            # Run review
    world.merged("dddddddd")
    assert rt.main(world.argv("--last", "1")) == 0
    out = capsys.readouterr().out
    for card in ("bbbbbbbb", "cccccccc", "dddddddd"):
        assert card not in out


def test_a_merge_the_event_log_forgot_is_read_from_git(world, capsys):
    def git(*args):
        subprocess.run(["git", "-C", str(world.checkout), "-c",
                        "user.email=t@t", "-c", "user.name=t", *args],
                       check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("commit", "-qm", "init", "--allow-empty")
    git("checkout", "-qb", "card/aaaaaaaa-x")
    git("commit", "-qm", "work", "--allow-empty")
    git("checkout", "-q", "main")
    git("merge", "-q", "--no-ff", "-m", "Merge card/aaaaaaaa: x",
        "card/aaaaaaaa-x")
    world.session("aaaaaaaa", commands=[FAST])
    assert rt.main(world.argv("--last", "1")) == 0
    assert "aaaaaaaa" in capsys.readouterr().out


@pytest.mark.parametrize("minutes, command, last, code, line", [
    (10, FAST, 2, 0, "review timing: MET (2 of 2)"),
    (11, FAST, 2, 1, "review timing: NOT MET (2 of 2)"),
    (5, SLOW, 2, 1, "review timing: NOT MET (2 of 2)"),
    (5, FAST, 3, 2, "review timing: TOO FEW (2 of 3)"),
], ids=["met", "too-slow", "one-process", "too-few"])
def test_verdict(world, capsys, minutes, command, last, code, line):
    for card in ("aaaaaaaa", "bbbbbbbb"):
        world.session(card, minutes=minutes, commands=[command])
        world.merged(card)
    assert rt.main(world.argv("--last", str(last))) == code
    assert capsys.readouterr().out.strip().splitlines()[-1] == line


def test_the_window_is_read_on_the_reviews_start(world, capsys):
    world.session("aaaaaaaa", start=0, commands=[FAST])
    world.session("bbbbbbbb", start=30, commands=[FAST])
    world.merged("aaaaaaaa")
    world.merged("bbbbbbbb")
    assert rt.main(world.argv("--last", "1", "--until", _stamp(10))) == 0
    out = capsys.readouterr().out
    assert "aaaaaaaa" in out and "bbbbbbbb" not in out
    assert rt.main(world.argv("--last", "1", "--since", _stamp(10))) == 0
    out = capsys.readouterr().out
    assert "bbbbbbbb" in out and "aaaaaaaa" not in out


# -- ready to merged (`--landing`) ---------------------------------------------

def _landing_diary(world, minutes, *, checked=True):
    at = T0.timestamp()
    for n, wait in enumerate(minutes):
        card = f"{n:08x}" + "0" * 24
        lines = []
        if checked:
            lines.append({"kind": "card_merge_check", "card_id": card,
                          "ts": at + n * 600,
                          "detail": {"status": "passed",
                                     "duration_seconds": 240}})
        lines.append({"kind": "card_merged", "card_id": card,
                      "project": "repo", "ts": at + n * 600 + 1,
                      "detail": {"ready_seconds": wait * 60}})
        with open(world.log, "a", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x) + "\n" for x in lines))


def _landing(world, capsys, *extra):
    code = rt.main(["--landing", "--checkout", str(world.checkout),
                    "--event-log", str(world.log), "--last", "4",
                    *(extra or ("--app-log", str(world.log) + ".none"))])
    return code, capsys.readouterr().out


@pytest.mark.parametrize("minutes, checked, code, word", [
    ([10, 12, 13, 14], True, 0, "MET (4 of 4)"),
    ([14, 14, 14, 14], True, 1, "NOT MET"),      # by the median
    ([5, 6, 7, 60], True, 1, "NOT MET"),         # by the average
    ([5, 5, 5, 5], False, 1, "NOT MET"),         # no passed check
    ([5, 5], True, 2, "TOO FEW (2 of 4)"),
])
def test_landing_report_answers(tmp_path, capsys, minutes, checked, code, word):
    world = World(tmp_path)
    _landing_diary(world, minutes, checked=checked)
    got, out = _landing(world, capsys)
    assert got == code
    assert out.strip().splitlines()[-1] == f"landing timing: {word}" \
        + ("" if "(" in word else " (4 of 4)")


def test_landing_reads_the_apps_log_and_counts_one_merge_once(tmp_path, capsys):
    import gzip
    world = World(tmp_path)
    _landing_diary(world, [10])
    at = int(T0.timestamp())
    line = ("x INFO landing timing: card=%s at=%d ready_seconds=%d "
            "review_seconds=1 landing_seconds=240 check=%s\n")
    old = tmp_path / "dark-army.log.2026-12-21.gz"
    with gzip.open(old, "wt") as fh:
        fh.write(line % ("00000000", at + 2, 600, "passed"))
        fh.write(line % ("aaaaaaaa", at - 900, 660, "passed"))
        fh.write(line % ("bbbbbbbb", at - 800, 720, "passed"))
        fh.write(line % ("cccccccc", at - 700, -1, "passed"))
    live = tmp_path / "dark-army.log"
    live.write_text(line % ("dddddddd", at + 900, 780, "passed"))
    code, out = _landing(world, capsys, "--app-log", str(old),
                         "--app-log", str(live))
    assert code == 0
    assert "median 11.5 min" in out and "average 11.5 min" in out
    assert "no passed check before them: 0" in out


def test_landing_counts_an_unchecked_plain_merge(tmp_path, capsys):
    world = World(tmp_path)
    at = int(T0.timestamp())
    line = ("landing timing: card=%s at=%d ready_seconds=%d review_seconds=-1 "
            "landing_seconds=1 check=%s\n")
    # A timed merge with no passed check counts; one with no ready time (an
    # older merge, or nothing moved) does not.
    log = tmp_path / "app.log"
    log.write_text("".join(
        line % (f"{n:08x}", at + n, 60, "passed") for n in range(4))
        + line % ("eeeeeeee", at + 9, -1, "none"))
    code, out = _landing(world, capsys, "--app-log", str(log))
    assert code == 0 and "no passed check before them: 0" in out
    with open(log, "a") as fh:
        fh.write(line % ("ffffffff", at + 10, 60, "none"))
    code, out = _landing(world, capsys, "--app-log", str(log))
    assert code == 1 and "no passed check before them: 1" in out


def test_landing_with_no_timed_merge_says_too_few(tmp_path, capsys):
    world = World(tmp_path)
    with open(world.log, "a", encoding="utf-8") as fh:
        for n in range(3):
            fh.write(json.dumps({
                "kind": "card_merged", "card_id": f"{n}" * 32,
                "project": "repo", "ts": T0.timestamp() + n,
                "detail": {}}) + "\n")
    code, out = _landing(world, capsys)
    assert code == 2 and "TOO FEW (0 of 4)" in out
    assert "no passed check before them: 0" in out
