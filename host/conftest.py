"""The host suite's root plugin: share the cores between concurrent runs.

Runs before pytest-xdist turns `-n` into workers (both are `tryfirst`; a
conftest registers after the xdist entry point, so it is called first). The
fixtures live in `tests/conftest.py`; the sharing rule in
`tests/worker_share.py`.
"""

import pytest

from tests import worker_share


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config):
    if hasattr(config, "workerinput"):
        return None
    workers = worker_share.resolve(getattr(config.option, "numprocesses", None))
    if workers is not None:
        config.option.numprocesses = workers
        config._dark_army_worker_slot = True
    return None


def pytest_unconfigure(config):
    if getattr(config, "_dark_army_worker_slot", False):
        worker_share.release()
