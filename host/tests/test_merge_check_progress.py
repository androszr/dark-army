"""While a merge's checks run, the card says which check is running
("Merging: running check 3 of 8, iOS accessibility…") instead of only
"Merging this card's branch into main…" — 20 Dec 2026, a recap card's eight
checks took ten minutes under a bare "Merging now" and read as stuck."""

import asyncio
import os
import time
import types

from dark_army_daemon import merges, project_scripts
from dark_army_daemon.daemon_board import BoardVerbsMixin


RECAP_LOG = b"""merge check: 8 gate(s) to check
merge check: ios_build_gate
warning: not stripping binary because it is signed
merge check: ios_test_gate
Monitoring boot status for iPhone 16
merge check: ios_a11y_gate
2026-12-20 21:45:32.695 xcodebuild[15475:99546267] [MT] no debugger version
"""


def test_label_spells_out_a_gate_key():
    assert merges.check_label("ios_a11y_gate") == "iOS accessibility"
    assert merges.check_label("ios_test_gate") == "iOS tests"
    assert merges.check_label("release_config_gate") == "release config"
    assert merges.check_label("") == "a check"


def test_progress_reads_the_running_check_and_the_total():
    p = merges.CheckProgress()
    assert p.note() == ""
    assert p.feed(RECAP_LOG)
    assert p.note() == "Merging: running check 3 of 8, iOS accessibility…"


def test_progress_waits_for_a_whole_line_and_ignores_the_closing_lines():
    p = merges.CheckProgress()
    assert not p.feed(b"merge check: 2 gate(s) to check\nmerge check: lint_g")
    assert p.note() == ""
    assert p.feed(b"ate\n")
    assert p.note() == "Merging: running check 1 of 2, lint…"
    assert not p.feed(b"merge check: lint_gate failed\n"
                      b"merge check: 1 gate(s) passed\n")
    assert p.note() == "Merging: running check 1 of 2, lint…"


def test_a_skipped_gate_keeps_its_place_and_an_old_script_has_no_total():
    p = merges.CheckProgress()
    p.feed(b"merge check: skipped xcode_gate (app/App.xcodeproj is not there yet)\n"
           b"merge check: test_gate\n")
    assert p.note() == "Merging: running check 2, tests…"


def test_an_unedited_first_default_is_still_managed_and_gets_replaced(tmp_path):
    texts = project_scripts._TEXTS[project_scripts.MERGE_CHECK_REL]
    assert texts[-1] == project_scripts.MERGE_CHECK_TEXT
    assert project_scripts._MERGE_CHECK_TEXT_V1 in texts[:-1]
    assert project_scripts.MERGE_CHECK_TEXT != project_scripts._MERGE_CHECK_TEXT_V1
    folder = tmp_path / ".dark-army"
    folder.mkdir(mode=0o700)
    (folder / ".gitignore").write_text("*\n")
    path = tmp_path / project_scripts.MERGE_CHECK_REL
    path.write_text(project_scripts._MERGE_CHECK_TEXT_V1)
    project_scripts.ensure(str(tmp_path))
    assert path.read_text() == project_scripts.MERGE_CHECK_TEXT


def _host():
    host = types.SimpleNamespace()
    host._merging = {"c1": {"token": "t"}}
    host._merge_check_note_set = types.MethodType(
        BoardVerbsMixin._merge_check_note_set, host)
    host._merge_line = types.MethodType(BoardVerbsMixin._merge_line, host)
    return host


def test_merge_line_says_the_running_check_then_falls_back():
    host = _host()
    assert host._merge_line({"id": "c1"}) == merges.MERGING_NOTE
    host._merge_check_note_set("c1", "Merging: running check 2 of 8, iOS tests…")
    assert host._merge_line({"id": "c1"}) == \
        "Merging: running check 2 of 8, iOS tests…"
    host._merge_check_note_set("c1", "")
    assert host._merge_line({"id": "c1"}) == merges.MERGING_NOTE


def test_the_watch_skips_last_runs_log_and_publishes_each_new_check(
        tmp_path, monkeypatch):
    log = tmp_path / "card-c1.merge.log"
    log.write_bytes(b"merge check: 9 gate(s) to check\nmerge check: old_gate\n")
    old = time.time() - 60
    os.utime(log, (old, old))
    monkeypatch.setattr(merges, "CHECK_WATCH_SECONDS", 0.01)
    host = _host()
    host._merge_check_read = BoardVerbsMixin._merge_check_read
    published = []

    async def publish():
        published.append(host._merge_line({"id": "c1"}))
    host._publish_board = publish
    watch = types.MethodType(BoardVerbsMixin._merge_check_watch, host)

    async def published_count(n):
        for _ in range(3000):           # at most ~30 s on a busy machine
            if len(published) >= n:
                return
            await asyncio.sleep(0.01)

    async def run():
        task = asyncio.ensure_future(watch("c1", str(log), time.time()))
        await asyncio.sleep(0.1)
        assert published == []          # the last run's log is not read
        log.write_bytes(b"merge check: 2 gate(s) to check\nmerge check: build_gate\n")
        await published_count(1)
        with log.open("ab") as fh:
            fh.write(b"noise\nmerge check: test_gate\n")
        await published_count(2)
        task.cancel()

    asyncio.run(run())
    assert published == ["Merging: running check 1 of 2, build…",
                         "Merging: running check 2 of 2, tests…"]
