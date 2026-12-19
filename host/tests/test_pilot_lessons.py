"""The pilots' shared lessons store (`pilot_lessons.py`, `docs/pilot-lessons.md`):
one capped, versioned file the daemon owns."""

from __future__ import annotations

import json
import os
import threading
import time

import pytest

from dark_army_daemon import paths
from dark_army_daemon import pilot_lessons as pl

NOW = time.mktime((2026, 12, 17, 14, 2, 0, 0, 0, -1))
DAY = 86400


def _entry(day="2026-12-17", body="- keep cards small"):
    return f"### {day} — a goal\n{body}\n"


@pytest.fixture
def path(tmp_path):
    return tmp_path / "pilot-lessons.json"


def test_a_missing_file_reads_empty_and_available(path):
    got = pl.load(path)
    assert got["available"] is True
    assert got["version"] == 0 and got["text"] == "" and got["versions"] == []


@pytest.mark.parametrize("body", ["[]", '{"versions": 4}', "not json"])
def test_a_file_in_the_wrong_shape_reads_unavailable_in_words(path, body):
    path.write_text(body)
    got = pl.load(path)
    assert got["available"] is False and got["problem"]


def test_the_first_write_after_a_bad_file_renames_it_aside(path):
    path.write_text("[]")
    ok, _detail, version = pl.write(path, "hello", "person", 0, now=NOW)
    assert ok and version == 1
    asides = [p for p in path.parent.iterdir() if "corrupt" in p.name]
    assert len(asides) == 1 and asides[0].read_text() == "[]"
    assert pl.load(path)["text"] == "hello"


def test_the_limit_saves_at_8000_and_refuses_at_8001(path):
    ok, _d, _v = pl.write(path, "x" * 8000, "person", 0, now=NOW)
    assert ok
    before = path.read_bytes()
    ok, detail, _v = pl.write(path, "x" * 8001, "person", 1, now=NOW)
    assert not ok and "8,000" in detail and "8001" in detail.replace(",", "")
    assert pl.last_reason() == "over_cap"
    assert path.read_bytes() == before


def test_an_emoji_counts_as_one_character(path):
    ok, *_ = pl.write(path, "\U0001F600" * 8000, "person", 0, now=NOW)
    assert ok


def test_a_write_behind_the_latest_version_is_stale_and_writes_nothing(path):
    pl.write(path, "one", "person", 0, now=NOW)
    pl.write(path, "two", "person", 1, now=NOW)
    before = path.read_bytes()
    ok, detail, _v = pl.write(path, "three", "person", 1, now=NOW)
    assert not ok and "version 2" in detail and pl.last_reason() == "stale"
    assert path.read_bytes() == before


def test_a_pilot_write_without_an_entry_dated_today_is_undated(path):
    ok, detail, _v = pl.write(path, "- no heading", "pilot", 0, now=NOW)
    assert not ok and pl.last_reason() == "undated"
    assert not path.exists()


def test_a_pilot_write_with_an_entry_dated_today_is_stored(path):
    ok, _d, version = pl.write(path, _entry(), "pilot", 0, now=NOW,
                               author="s1")
    assert ok and version == 1
    got = pl.load(path)
    assert got["versions"][0]["by"] == "pilot"
    assert got["versions"][0]["author"] == "s1"


def test_yesterday_is_dated_but_two_days_ago_is_not(path):
    assert pl.dated_today(_entry("2026-12-16"), NOW)
    assert pl.dated_today(_entry("2026-12-17"), NOW)
    assert not pl.dated_today(_entry("2026-12-15"), NOW)
    assert not pl.dated_today("2026-12-17 not a heading", NOW)


def test_a_pilots_empty_text_refuses_and_a_persons_saves(path):
    ok, _d, _v = pl.write(path, "  \n", "pilot", 0, now=NOW)
    assert not ok and pl.last_reason() == "empty"
    ok, _d, version = pl.write(path, "", "person", 0, now=NOW)
    assert ok is True and version in (0, 1)


def test_identical_text_is_unchanged_with_no_new_version(path):
    pl.write(path, "same", "person", 0, now=NOW)
    ok, detail, version = pl.write(path, "same", "person", 1, now=NOW)
    assert ok and detail == "unchanged" and version == 1
    assert len(pl.load(path)["versions"]) == 1


def test_31_saves_keep_exactly_the_latest_30(path):
    for i in range(31):
        ok, *_ = pl.write(path, f"text {i}", "person", i, now=NOW)
        assert ok
    got = pl.load(path)
    assert [v["version"] for v in got["versions"]] == list(range(31, 1, -1))
    assert got["version"] == 31 and got["text"] == "text 30"


def test_restore_writes_a_new_version_with_the_old_text(path):
    for i in range(1, 8):
        pl.write(path, f"text {i}", "person", i - 1, now=NOW)
    ok, _d, version = pl.restore(path, 5, 7, now=NOW)
    assert ok and version == 8
    top = pl.load(path)["versions"][0]
    assert top["text"] == "text 5" and top["by"] == "restore"
    assert top["restored_from"] == 5


def test_restore_of_an_unknown_version_refuses(path):
    pl.write(path, "one", "person", 0, now=NOW)
    ok, detail, _v = pl.restore(path, 99, 1, now=NOW)
    assert not ok and pl.last_reason() == "unknown_version" and detail


def test_unknown_keys_survive_a_write_and_a_missing_by_reads_as_person(path):
    path.write_text(json.dumps({"future": 1, "versions": [
        {"version": 1, "at": 5, "text": "old", "extra": "kept"}]}))
    assert pl.load(path)["versions"][0]["by"] == "person"
    ok, *_ = pl.write(path, "new", "person", 1, now=NOW)
    assert ok
    raw = json.loads(path.read_text())
    assert raw["future"] == 1
    assert raw["versions"][1]["extra"] == "kept"


def test_the_file_is_private():
    assert pl.paths.PILOT_LESSONS_NAME in paths._PRIVATE_FILES


def test_the_written_file_is_0600(path):
    pl.write(path, "x", "person", 0, now=NOW)
    assert (os.stat(path).st_mode & 0o777) == 0o600


def test_labels_for_each_author(path):
    at = NOW
    pilot = pl.version_label({"version": 12, "at": at, "by": "pilot"})
    assert pilot.startswith("Version 12 · by a pilot · 17 Dec 2026, 14:02")
    assert "by you" in pl.version_label({"version": 3, "at": at, "by": "person"})
    assert "restored from version 9" in pl.version_label(
        {"version": 4, "at": at, "by": "restore", "restored_from": 9})


def test_a_bad_author_kind_is_refused(path):
    ok, _d, _v = pl.write(path, "x", "robot", 0, now=NOW)
    assert not ok and pl.last_reason() == "bad_by"


def test_two_writers_at_once_leave_one_refused_stale(path):
    results = []
    barrier = threading.Barrier(2)

    def go(text):
        barrier.wait()
        results.append(pl.write(path, text, "person", 0, now=NOW))

    threads = [threading.Thread(target=go, args=(t,)) for t in ("a", "b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r[0] for r in results) == [False, True]
    assert pl.load(path)["version"] == 1
