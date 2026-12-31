"""The long test files are shared between the helpers, and none goes missing."""

import collections
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from tests import balance

HOST = Path(__file__).resolve().parents[1]

TABLE = {"test_long.py": (80.0, 4), "test_mid.py": (60.0, 1), "test_wide.py": (90.0, 2)}


def test_rows_of_one_function_stay_together():
    ids = ["tests/test_long.py::test_a[%s]" % row for row in ("1", "x::y", "[z]", "w-2")]
    ids.append("tests/test_long.py::test_a")
    assert len({balance.unit_of(i, TABLE) for i in ids}) == 1
    in_class = balance.unit_of("tests/test_long.py::TestBox::test_a[1]", TABLE)
    assert in_class == balance.unit_of("tests/test_long.py::TestBox::test_a[2]", TABLE)


def test_an_unlisted_file_is_one_unit():
    units = {balance.unit_of("tests/test_other.py::test_%d" % n, TABLE) for n in range(50)}
    units.add(balance.unit_of("tests/test_other.py::TestBox::test_a", TABLE))
    assert units == {"tests/test_other.py"}


def test_every_id_of_a_listed_file_lands_in_exactly_one_part():
    ids = ["tests/test_long.py::test_%d" % n for n in range(200)]
    found = collections.Counter(balance.unit_of(i, TABLE) for i in ids)
    assert set(found) == {"tests/test_long.py#%d" % k for k in range(4)}
    assert sum(found.values()) == len(ids)


def test_a_placed_function_goes_to_its_own_part():
    for part in range(4):
        placed = {"test_long.py::test_big": part}
        assert balance.unit_of("tests/test_long.py::test_big[3]", TABLE, placed) == (
            "tests/test_long.py#%d" % part)


def test_the_two_tests_that_share_a_pretend_phone_never_run_side_by_side():
    ids = ["tests/test_suite_lock.py::test_end_to_end_only_the_runs_own_phone_keeps_it_"
           "from_being_stuck[another-phone-by-id]",
           "tests/test_suite_lock.py::test_end_to_end_an_app_that_exits_lets_a_hanging_"
           "xcodebuild_be_ended"]
    assert len({balance.unit_of(i) for i in ids}) == 1
    source = (HOST / "tests" / "test_suite_lock.py").read_text()
    for name in balance.PLACED:
        assert "def %s(" % name.split("::")[1] in source, name


def test_another_process_gives_the_same_parts():
    ids = ["tests/test_ship_gate.py::test_%d[row]" % n for n in range(60)]
    code = ("import sys\nfrom tests import balance\n"
            "print('\\n'.join(balance.unit_of(i) for i in sys.argv[1:]))")
    for seed in ("1", "2"):
        out = subprocess.run([sys.executable, "-c", code, *ids], cwd=HOST, check=True,
                             capture_output=True, text=True, timeout=60,
                             env=dict(os.environ, PYTHONHASHSEED=seed)).stdout.split()
        assert out == [balance.unit_of(i) for i in ids]


def test_the_heaviest_parts_start_first_and_the_rest_keep_their_order():
    units = ["tests/test_b.py", "tests/test_mid.py", "tests/test_long.py#1",
             "tests/test_a.py", "tests/test_wide.py#1", "tests/test_long.py#0",
             "tests/test_wide.py#0"]
    expected = ["tests/test_mid.py", "tests/test_wide.py#0", "tests/test_wide.py#1",
                "tests/test_long.py#0", "tests/test_long.py#1",
                "tests/test_b.py", "tests/test_a.py"]
    assert balance.order(units, TABLE) == expected
    assert balance.order(list(expected), TABLE) == expected


def _root_conftest():
    spec = importlib.util.spec_from_file_location("_host_root_conftest", HOST / "conftest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_only_a_by_file_run_is_shared_out():
    hook = _root_conftest().pytest_xdist_make_scheduler
    for dist in ("load", "loadscope", "each", "no"):
        option = SimpleNamespace(dist=dist, loadscopereorder=True, tx=["popen", "popen"])
        assert hook(SimpleNamespace(option=option), None) is None
        assert option.loadscopereorder is True
    option = SimpleNamespace(dist="loadfile", loadscopereorder=True, tx=["popen", "popen"])
    config = SimpleNamespace(option=option, getvalue=lambda name: getattr(option, name))
    made = hook(config, None)
    assert made is not None and option.loadscopereorder is False
    assert made._split_scope("tests/test_ship_gate.py::test_a").startswith(
        "tests/test_ship_gate.py#")


def test_the_plan_shows_a_shorter_run_than_without_sharing():
    done = subprocess.run([sys.executable, "-m", "tests.balance", "plan", "--workers", "8"],
                          cwd=HOST, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    longest = float(re.search(r"^longest unit: ([\d.]+) s", done.stdout, re.M).group(1))
    shared = float(re.search(r"^expected test time: ([\d.]+) s", done.stdout, re.M).group(1))
    whole = float(re.search(r"^without sharing: ([\d.]+) s", done.stdout, re.M).group(1))
    assert longest <= 45 and shared <= 230 and whole >= 267


NAMES = ["test_%s" % letter for letter in "abcdefgh"]


def _sample_project(root: Path) -> Path:
    """A tiny project with the real root plugin and a table of its own."""
    (root / "tests").mkdir()
    shutil.copy(HOST / "conftest.py", root / "conftest.py")
    for name in ("__init__.py", "worker_share.py", "balance.py"):
        shutil.copy(HOST / "tests" / name, root / "tests" / name)
    with open(root / "tests" / "balance.py", "a") as handle:
        handle.write("\nHEAVY = {'test_long.py': (10.0, 2)}\nPLACED = {}\n")
    (root / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n")
    body = ["import os", "", "def note(name):",
            "    with open(os.environ['SAMPLE_LOG'], 'a') as log:",
            "        log.write('%s %s\\n' % (name, os.environ.get('PYTEST_XDIST_WORKER', '-')))"]
    for name in NAMES:
        body += ["", "def %s():" % name, "    note('%s')" % name]
    (root / "tests" / "test_long.py").write_text("\n".join(body) + "\n")
    return root


def _pytest_sample(root: Path, *args: str, timeout: float = 120):
    """The sample's run, and each (test, worker) it wrote down."""
    log = root / "ran.log"
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
    env.update(SAMPLE_LOG=str(log), DARK_ARMY_TEST_WORKERS="2")
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
                          cwd=root, env=env, capture_output=True, text=True, timeout=timeout)
    return done, [line.split() for line in log.read_text().splitlines()]


def _run_sample(root: Path, *args: str):
    done, rows = _pytest_sample(root, *args)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "%d passed" % len(NAMES) in done.stdout
    assert sorted(name for name, _ in rows) == NAMES
    return {worker for _, worker in rows}


def test_two_workers_share_one_listed_file_and_run_each_test_once(tmp_path):
    root = _sample_project(tmp_path)
    assert _run_sample(root, "-n", "2", "--dist", "loadfile") == {"gw0", "gw1"}


def test_the_project_runs_without_xdist(tmp_path):
    root = _sample_project(tmp_path)
    assert _run_sample(root, "-p", "no:xdist") == {"-"}


def test_a_dead_worker_ends_the_run_with_its_test_named_and_the_rest_run(tmp_path):
    root = _sample_project(tmp_path)
    (root / "tests" / "test_dies.py").write_text(
        "import os\nimport time\n\nfrom tests.test_long import note\n\n"
        "def test_first():\n    note('first')\n\n"
        "def test_last():\n    note('last')\n    time.sleep(0.5)\n    os._exit(1)\n")
    done, rows = _pytest_sample(root, "-n", "2", "--dist", "loadfile", timeout=60)
    assert done.returncode == 1, done.stdout + done.stderr
    failed = [line for line in done.stdout.splitlines() if line.startswith("FAILED ")]
    assert len(failed) == 1 and "tests/test_dies.py::test_last" in failed[0], done.stdout
    assert sorted(name for name, _ in rows) == sorted(NAMES + ["first", "last"])
