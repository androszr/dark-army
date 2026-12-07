"""A parametrised sweep: one case per file."""
from pathlib import Path

import pytest

PHONE = Path("ios") / "BobPhone"


@pytest.mark.parametrize("path", sorted(PHONE.glob("*.swift")))
def test_each_file(path):
    assert path.read_text()
