"""Tests the rule cannot judge: a class with a base, a fixture by name."""
import unittest


class TestBased(unittest.TestCase):
    def test_in_a_subclass(self):
        self.assertTrue(True)


def test_fetches_a_fixture_by_name(request):
    assert request.getfixturevalue("tmp_path")
