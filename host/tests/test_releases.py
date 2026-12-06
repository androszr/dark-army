"""Versioned deploys (`releases.py`): the next version, the version step, the
notes parse and the saved ledger."""
from __future__ import annotations

import pytest

from dark_army_daemon import releases


def test_first_release_with_no_history():
    assert releases.next_version(None, []) == "0.1.0"
    assert releases.next_version(None, ["nightly", "v1.2"]) == "0.1.0"


def test_cards_bump_the_minor_and_loose_commits_the_patch():
    assert releases.next_version("1.4.2", []) == "1.5.0"
    assert releases.next_version("1.4.2", [], has_cards=False) == "1.4.3"


def test_the_newest_of_ledger_and_tags_is_the_base():
    assert releases.next_version("0.3.0", ["v0.9.1", "v0.2.0"]) == "0.10.0"
    assert releases.next_version("2.0.0", ["v1.9.9"]) == "2.1.0"


def test_the_step_holds_only_composed_text_and_never_tags():
    step = releases.step("1.2.0", "2026-12-06")
    assert step["id"] == "version" and step["label"] == "Version 1.2.0"
    assert "version 1.2.0 (2026-12-06)" in step["how"]
    assert "never create a git tag" in step["how"]
    with pytest.raises(ValueError):
        releases.step("1.2.0; rm -rf /", "2026-12-06")
    with pytest.raises(ValueError):
        releases.step("1.2.0", "today")


def test_notes_are_bullets_bounded_and_cleaned():
    text = "# 1.0.0\n\n- one\n* two\n1. three\nnot a bullet\n- \x1bbad\x07 chars\n"
    assert releases.parse_notes(text) == ["one", "two", "three", "bad chars"]
    many = "\n".join(f"- n{i}" for i in range(40))
    assert len(releases.parse_notes(many)) == releases.MAX_NOTES
    long = releases.parse_notes("- " + "x" * 500)[0]
    assert len(long) == releases.MAX_NOTE_CHARS and long.endswith("…")


def test_released_needs_a_version_and_a_done_push():
    run = {"release_version": "1.0.0",
           "ledger": [{"id": "push", "status": "done"}]}
    assert releases.released(run)
    assert not releases.released(dict(run, release_version=""))
    assert not releases.released(dict(run, ledger=[{"id": "push", "status": "failed"}]))


def test_record_once_per_run_and_last_version_per_root(tmp_path):
    state = releases.empty()
    state, added = releases.record(state, root="/a", project="a", version="0.1.0",
                                   run_id="r1", notes=["x"], at=1.0)
    assert added
    state, added = releases.record(state, root="/a", project="a", version="0.1.0",
                                   run_id="r1", notes=["x"], at=2.0)
    assert not added
    state, _ = releases.record(state, root="/a", project="a", version="0.2.0",
                               run_id="r2", notes=[], at=3.0)
    state, _ = releases.record(state, root="/b", project="b", version="5.0.0",
                               run_id="r3", notes=[], at=4.0)
    assert releases.last_version(state, "/a") == "0.2.0"
    assert releases.last_version(state, "/c") is None
    shown = releases.section(state)["releases"]
    assert [r["version"] for r in shown] == ["5.0.0", "0.2.0", "0.1.0"]
    assert set(shown[0]) == {"project", "root", "version", "at", "notes"}


def test_a_damaged_file_reads_empty_and_unknown_keys_are_ignored(tmp_path):
    bad = tmp_path / "r.json"
    bad.write_text("{nope")
    assert releases.load(bad) == releases.empty()
    parsed = releases.parse({"releases": [
        {"version": "1.0.0", "at": 5, "root": "/a", "future": 1},
        {"version": "banana", "at": 5}, "junk"]})
    assert [r["version"] for r in parsed["releases"]] == ["1.0.0"]
