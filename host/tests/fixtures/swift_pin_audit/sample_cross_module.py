"""A reader through a name imported from another test module."""
from tests.sample_module_read import SRC


def test_uses_the_imported_read():
    assert SRC
