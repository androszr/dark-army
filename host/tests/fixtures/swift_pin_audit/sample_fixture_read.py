"""A reader through a fixture parameter, and one that does not take it."""
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def loaded():
    return Path("ios/BobPhone/Pairing.swift").read_text()


def test_reads_through_the_fixture(loaded):
    assert loaded


def test_takes_no_fixture(tmp_path):
    assert tmp_path
