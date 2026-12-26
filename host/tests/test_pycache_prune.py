"""`tools/pycache_prune.py`: only bytecode of folders that are gone is dropped."""
import importlib.util
import os
import pathlib
import time

TOOL = pathlib.Path(__file__).resolve().parents[2] / "tools" / "pycache_prune.py"


def _load():
    spec = importlib.util.spec_from_file_location("pycache_prune", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _store(tmp_path):
    store = tmp_path / "dark-army-tests-pycache"
    for name in ("kept/src", "gone/src"):
        inside = store / str(tmp_path / "work" / name).lstrip("/")
        inside.mkdir(parents=True)
        (inside / "a.cpython-312.pyc").write_bytes(b"x")
    (tmp_path / "work/kept/src").mkdir(parents=True)
    return store


def _copy(store, tmp_path, name):
    return store / str(tmp_path / "work" / name).lstrip("/")


def test_only_the_copy_of_a_missing_folder_goes(tmp_path):
    store = _store(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious").write_text("x")
    (store / "linked").symlink_to(outside)
    assert _load().main([str(store)]) == 0
    assert (_copy(store, tmp_path, "kept") / "src/a.cpython-312.pyc").exists()
    assert not _copy(store, tmp_path, "gone").exists()
    assert (outside / "precious").exists()


def test_it_works_once_a_day(tmp_path):
    store, tool = _store(tmp_path), _load()
    stamp = store / ".pruned"
    stamp.write_text("")
    assert tool.main([str(store)]) == 0
    assert _copy(store, tmp_path, "gone").exists()
    old = time.time() - tool.EVERY_S - 60
    os.utime(stamp, (old, old))
    assert tool.main([str(store)]) == 0
    assert not _copy(store, tmp_path, "gone").exists()


def test_any_other_folder_is_refused(tmp_path):
    (tmp_path / "work").mkdir()
    assert _load().main([str(tmp_path / "work")]) == 2
    link = tmp_path / "dark-army-tests-pycache"
    link.symlink_to(tmp_path / "work")
    assert _load().main([str(link)]) == 2
