# host/tests/test_feature_flags_project_file.py
"""`pack_install.write_flags_file`: the one new project-root writer. Enrolment
is checked with `enrolled_roots()` at the write (the suite patches
`root_enrolled` to identity, so that name would pass for anything)."""

import json
import os

import pytest

from dark_army_daemon import enrollment
from dark_army_daemon import feature_flags as ff
from dark_army_menubar import pack_install


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    (root / ".dark-army").mkdir(parents=True)
    root = root.resolve()
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {str(root)})
    monkeypatch.setattr(pack_install, "_is_bobs_own", lambda r: False)
    return root


def _bytes(root, on=True):
    store = ff.empty_store()
    store["flags"] = [ff._flag_from_raw({"key": "x", "enabled": on})]
    sec = ff.section(store, {str(root): ff.unchecked_fact(str(root))}, "")
    return ff.project_file(sec, str(root))


def test_the_file_is_not_a_pack_destination():
    assert pack_install.FLAGS_FILE_KEY == ".dark-army/flags.json"
    # The pack's allowlist drives card-worktree copies and stray deletion;
    # the flags file is in neither (`pack_pathspecs` is built from it).
    assert not any("flags" in spec for spec in pack_install.pack_pathspecs())
    assert not pack_install.is_pack_path(pack_install.FLAGS_FILE_KEY)


def test_written_then_unchanged_and_the_mtime_holds(project):
    data = _bytes(project)
    assert pack_install.write_flags_file(str(project), data) == "written"
    dest = project / ".dark-army" / "flags.json"
    assert dest.read_bytes() == data
    before = dest.stat().st_mtime_ns
    assert pack_install.write_flags_file(str(project), data) == "unchanged"
    assert dest.stat().st_mtime_ns == before


def test_changed_bytes_rewrite(project):
    pack_install.write_flags_file(str(project), _bytes(project, on=True))
    assert pack_install.write_flags_file(
        str(project), _bytes(project, on=False)) == "written"
    body = json.loads((project / ".dark-army" / "flags.json").read_text())
    assert body["flags"][0]["on"] is False


def test_the_file_is_private_and_has_no_clock(project):
    pack_install.write_flags_file(str(project), _bytes(project))
    dest = project / ".dark-army" / "flags.json"
    assert oct(dest.stat().st_mode & 0o777) == "0o600"
    text = dest.read_text()
    assert "generated_at" not in text and "checked_at" not in text


def test_an_unenrolled_folder_is_never_written(tmp_path, monkeypatch):
    other = tmp_path / "other"
    (other / ".dark-army").mkdir(parents=True)
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: set())
    assert pack_install.write_flags_file(str(other), b"{}") == "not-enrolled"
    assert not (other / ".dark-army" / "flags.json").exists()


def test_enrolment_is_checked_at_the_write_not_through_root_enrolled(
        tmp_path, monkeypatch):
    other = tmp_path / "other"
    (other / ".dark-army").mkdir(parents=True)
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: set())
    monkeypatch.setattr(enrollment, "root_enrolled", lambda cwd: cwd)
    assert pack_install.write_flags_file(str(other), b"{}") == "not-enrolled"


def test_dark_armys_own_checkout_is_never_written(project, monkeypatch):
    monkeypatch.setattr(pack_install, "_is_bobs_own", lambda r: True)
    assert pack_install.write_flags_file(str(project), b"{}") == "own-checkout"
    assert not (project / ".dark-army" / "flags.json").exists()


def test_a_missing_dark_army_folder_is_never_created(tmp_path, monkeypatch):
    root = (tmp_path / "bare")
    root.mkdir()
    root = root.resolve()
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {str(root)})
    monkeypatch.setattr(pack_install, "_is_bobs_own", lambda r: False)
    assert pack_install.write_flags_file(str(root), b"{}") == "no-folder"
    assert not (root / ".dark-army").exists()


def test_a_symlinked_dark_army_folder_pointing_outside_writes_nothing(
        tmp_path, monkeypatch):
    root = (tmp_path / "linked")
    root.mkdir()
    root = root.resolve()
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, root / ".dark-army")
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {str(root)})
    monkeypatch.setattr(pack_install, "_is_bobs_own", lambda r: False)
    assert pack_install.write_flags_file(str(root), b"{}") == "no-folder"
    assert list(outside.iterdir()) == []


def test_a_symlinked_flags_file_is_not_followed(project, tmp_path):
    target = tmp_path / "victim.txt"
    target.write_text("keep")
    os.symlink(target, project / ".dark-army" / "flags.json")
    assert pack_install.write_flags_file(str(project), b"{}") == "escaped"
    assert target.read_text() == "keep"


def test_a_held_root_lock_skips_the_write(project):
    assert pack_install._begin_write(str(project), wait=False)
    try:
        assert pack_install.write_flags_file(str(project), b"{}") == "busy"
    finally:
        pack_install._end_write(str(project))
    assert not (project / ".dark-army" / "flags.json").exists()


def test_the_home_folder_and_the_root_are_never_written(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".dark-army").mkdir(parents=True)
    home = home.resolve()
    monkeypatch.setattr(pack_install.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {str(home), "/"})
    monkeypatch.setattr(pack_install, "_is_bobs_own", lambda r: False)
    assert pack_install.write_flags_file(str(home), b"{}") == "home"
    assert pack_install.write_flags_file("/", b"{}") in ("home", "not-enrolled")
    assert not (home / ".dark-army" / "flags.json").exists()
