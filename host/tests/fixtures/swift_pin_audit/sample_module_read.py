"""One test of two uses the module-level read."""
from pathlib import Path

SRC = Path("panel/Sources/BobPanel/Thing.swift").read_text()


def test_uses_the_module_level_read():
    assert "Thing" in SRC


def test_does_not():
    assert 2 > 1
