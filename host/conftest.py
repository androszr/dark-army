"""The host suite's root plugin: share the cores between concurrent runs, and
the long test files between the workers of one run.

The core share runs before pytest-xdist turns `-n` into workers (both are
`tryfirst`; a conftest registers after the xdist entry point, so it is called
first). The fixtures live in `tests/conftest.py`; the sharing rules in
`tests/worker_share.py` and `tests/balance.py`.
"""

import pytest

from tests import balance, worker_share


# `optionalhook`: a run without xdist has no such hook to implement.
@pytest.hookimpl(optionalhook=True)
def pytest_xdist_make_scheduler(config, log):
    if config.option.dist != "loadfile":
        return None
    from xdist.scheduler import LoadFileScheduling
    # Its own sort, by the number of tests, would undo the order.
    config.option.loadscopereorder = False
    return balance.scheduling(LoadFileScheduling)(config, log)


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
