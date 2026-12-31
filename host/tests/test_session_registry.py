"""Reading Claude Code's live-session registry. It is another program's state
directory, so the tests are mostly about being unbothered by what we find."""
import json
import os

import pytest

from dark_army_daemon import session_registry
from dark_army_daemon.session_registry import (
    MAX_FILES, RegistryEntry, read_registry, read_registry_strict,
)


def _write(dirpath, pid, **overrides):
    payload = {
        "pid": pid,
        "sessionId": f"sid-{pid}",
        "cwd": "/repos/bob",
        "kind": "interactive",
        "status": "busy",
        "version": "2.1.232",
        "name": "dark-army-6c",
        "nameSource": "derived",
        "messagingSocketPath": f"/tmp/cc-socks/{pid}.sock",
    }
    payload.update(overrides)
    (dirpath / f"{pid}.json").write_text(json.dumps(payload))
    return payload


def test_reads_the_live_sessions(tmp_path):
    _write(tmp_path, 41588, waitingFor="permission prompt",
           statusUpdatedAt=1500)
    _write(tmp_path, 41106, sessionId="sid-other", cwd="/repos/stocks")
    found = read_registry(tmp_path)
    assert set(found) == {"sid-41588", "sid-other"}
    assert found["sid-41588"].pid == 41588
    assert found["sid-41588"].cwd == "/repos/bob"
    assert found["sid-41588"].waiting_for == "permission prompt"
    assert (found["sid-41588"].status_at, found["sid-other"].status_at) == (
        1.5, 0.0)


def test_derived_names_are_not_user_chosen(tmp_path):
    """The default slug is exactly what `_session_name` step 3 rejects, so the
    registry must not smuggle it back in at step 0."""
    _write(tmp_path, 1, nameSource="derived", name="dark-army-6c")
    assert read_registry(tmp_path)["sid-1"].named_by_user is False


def test_an_explicit_name_is_user_chosen(tmp_path):
    _write(tmp_path, 1, nameSource="explicit", name="the migration")
    entry = read_registry(tmp_path)["sid-1"]
    assert entry.named_by_user is True
    assert entry.name == "the migration"


def test_explicit_but_empty_is_not_a_name(tmp_path):
    _write(tmp_path, 1, nameSource="explicit", name="")
    assert read_registry(tmp_path)["sid-1"].named_by_user is False


def test_addressability_follows_the_socket(tmp_path):
    _write(tmp_path, 1)
    _write(tmp_path, 2, sessionId="sid-2", messagingSocketPath="")
    found = read_registry(tmp_path)
    assert found["sid-1"].addressable is True
    assert found["sid-2"].addressable is False


def test_a_missing_directory_is_the_empty_case(tmp_path):
    assert read_registry(tmp_path / "nope") == {}


def test_a_file_caught_mid_rewrite_is_skipped(tmp_path):
    _write(tmp_path, 1)
    (tmp_path / "2.json").write_text('{"sessionId": "sid-2", "pi')
    found = read_registry(tmp_path)
    assert set(found) == {"sid-1"}


def test_an_entry_without_a_session_id_is_dropped(tmp_path):
    """Without one there is nothing to match it against."""
    (tmp_path / "1.json").write_text(json.dumps({"pid": 1, "name": "x"}))
    assert read_registry(tmp_path) == {}


def test_a_non_object_payload_is_survivable(tmp_path):
    (tmp_path / "1.json").write_text("[]")
    _write(tmp_path, 2, sessionId="sid-2")
    assert set(read_registry(tmp_path)) == {"sid-2"}


def test_bad_types_do_not_raise(tmp_path):
    (tmp_path / "1.json").write_text(json.dumps(
        {"sessionId": "sid-1", "pid": "not-a-pid", "name": None,
         "messagingSocketPath": 17}))
    entry = read_registry(tmp_path)["sid-1"]
    assert entry.pid is None
    assert entry.name == ""


def test_file_count_is_bounded(tmp_path):
    for pid in range(MAX_FILES + 20):
        _write(tmp_path, pid, sessionId=f"sid-{pid}")
    assert len(read_registry(tmp_path)) == MAX_FILES


def test_defaults_are_empty_not_none():
    entry = RegistryEntry()
    assert entry.name == "" and entry.addressable is False


def test_several_folders_are_merged_and_the_first_wins(tmp_path):
    main = tmp_path / "main"
    other = tmp_path / "other"
    main.mkdir()
    other.mkdir()
    _write(main, 1, sessionId="shared", cwd="/main")
    _write(other, 2, sessionId="shared", cwd="/other")
    _write(other, 3, sessionId="only-other")
    (other / "secret.key").write_text("not json, never opened")
    found = read_registry(main, extra_dirs=[other, tmp_path / "missing"])
    assert set(found) == {"shared", "only-other"}
    assert found["shared"].cwd == "/main"


def test_the_file_bound_is_per_folder(tmp_path):
    main = tmp_path / "main"
    other = tmp_path / "other"
    main.mkdir()
    other.mkdir()
    for n in range(MAX_FILES + 5):
        _write(main, 1000 + n)
    _write(other, 5)
    found = read_registry(main, extra_dirs=[other])
    assert len(found) == MAX_FILES + 1


# -- the strict reading, which says whether it saw everything ------------------


def test_strict_is_complete_for_an_empty_and_a_missing_folder(tmp_path):
    reading = read_registry_strict([tmp_path, tmp_path / "nope"])
    assert reading == ((), True, "")


def test_strict_reads_every_folder_and_keeps_a_repeated_id(tmp_path):
    main = tmp_path / "main"
    other = tmp_path / "other"
    main.mkdir()
    other.mkdir()
    _write(main, 1, sessionId="shared")
    _write(other, 2, sessionId="shared")
    (other / "secret.key").write_text("not json, never opened")
    reading = read_registry_strict([main, other])
    assert reading.complete
    assert [e.pid for e in reading.entries] == [1, 2]


def test_strict_a_file_that_vanished_is_complete(tmp_path, monkeypatch):
    _write(tmp_path, 1)
    real = os.listdir
    monkeypatch.setattr(session_registry.os, "listdir",
                        lambda p: real(p) + ["999.json"])
    reading = read_registry_strict([tmp_path])
    assert reading.complete and len(reading.entries) == 1


def test_strict_an_unlistable_folder_is_not_complete(tmp_path):
    (tmp_path / "file").write_text("x")
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        for folder in (tmp_path / "file", locked):
            reading = read_registry_strict([folder])
            assert not reading.complete and reading.reason, folder
    finally:
        locked.chmod(0o700)


@pytest.mark.parametrize("body", [
    '{"sessionId": "sid-2", "pi', "[]", "[" * 100_000,
    '{"sessionId": "sid-2"}', '{"sessionId": "sid-2", "pid": "3"}',
    '{"sessionId": "sid-2", "pid": true}', '{"sessionId": "sid-2", "pid": 0}',
    '{"pid": 3}', '{"sessionId": 7, "pid": 3}',
])
def test_strict_a_damaged_or_unusable_file_is_not_complete(tmp_path, body):
    _write(tmp_path, 1)
    (tmp_path / "2.json").write_text(body)
    reading = read_registry_strict([tmp_path])
    assert not reading.complete and reading.reason
    assert str(tmp_path) not in reading.reason
    assert [e.session_id for e in reading.entries] == ["sid-1"]


def test_strict_a_fifo_is_not_complete_and_does_not_block(tmp_path):
    os.mkfifo(tmp_path / "2.json")
    assert not read_registry_strict([tmp_path]).complete


def test_strict_one_file_over_the_limit_is_not_complete(tmp_path):
    for n in range(MAX_FILES):
        _write(tmp_path, n + 1)
    assert read_registry_strict([tmp_path]).complete
    _write(tmp_path, MAX_FILES + 1)
    reading = read_registry_strict([tmp_path])
    assert not reading.complete and len(reading.entries) == MAX_FILES


def test_strict_a_directory_named_like_a_file_leaks_no_handle(tmp_path):
    (tmp_path / "2.json").mkdir()
    before = len(os.listdir("/dev/fd"))
    for _ in range(20):
        assert not read_registry_strict([tmp_path]).complete
    assert len(os.listdir("/dev/fd")) == before
