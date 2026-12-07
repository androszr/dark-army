"""A byte pin built on the shared helper."""
from tests.swift_source import block, read


def test_the_copies_agree():
    assert block(read("a"), "enum X {") == block(read("b"), "enum X {")


def test_plain():
    assert True
