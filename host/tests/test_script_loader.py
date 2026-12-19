"""`script_loader.load_script`: runs a script and leaves no cache beside it."""

from __future__ import annotations

import importlib.util
import sys

import pytest

from dark_army_daemon.script_loader import load_script


def _script(tmp_path, body="VALUE = 41 + 1\n\n\ndef double(x):\n    return x * 2\n"):
    path = tmp_path / "pkg" / "tool.py"
    path.parent.mkdir()
    path.write_text(body, encoding="utf-8")
    return path


def test_load_script_runs_the_module_and_writes_no_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    monkeypatch.setattr(sys, "pycache_prefix", None)  # conftest redirects caches; undo here
    path = _script(tmp_path)
    module = load_script("tool_under_test", path)
    assert module.VALUE == 42
    assert module.double(2) == 4
    assert module.__file__ == str(path)
    assert not list(tmp_path.rglob("__pycache__"))
    assert not list(tmp_path.rglob("*.pyc"))
    assert sys.dont_write_bytecode is False
    assert "tool_under_test" not in sys.modules


def test_the_plain_loader_would_have_written_one(tmp_path, monkeypatch):
    # The control: the ordinary loader leaves a cache in the same conditions.
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    monkeypatch.setattr(sys, "pycache_prefix", None)  # conftest redirects caches; undo here
    path = _script(tmp_path)
    spec = importlib.util.spec_from_file_location("tool_plain_control", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert list(tmp_path.rglob("__pycache__/*.pyc"))


def test_load_script_raises_on_a_broken_script(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    monkeypatch.setattr(sys, "pycache_prefix", None)  # conftest redirects caches; undo here
    path = _script(tmp_path, "def broken(:\n")
    with pytest.raises(SyntaxError):
        load_script("tool_broken", path)
    assert not list(tmp_path.rglob("*.pyc"))
