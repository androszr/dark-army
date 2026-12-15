"""The test-worker share: concurrent suites split the cores, never stack."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests import worker_share as ws

HOST = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _no_override(monkeypatch):
    monkeypatch.delenv(ws.OVERRIDE_ENV, raising=False)


def test_allot_caps_at_half_and_floors_at_two():
    assert ws.allot(18, 18, 0) == 9
    assert ws.allot(18, 18, 9) == 9
    assert ws.allot(18, 18, 18) == 2
    assert ws.allot(4, 18, 0) == 4
    assert ws.allot(1, 18, 30) == 1


def test_concurrent_claims_split_the_cores(tmp_path):
    me = os.getpid()
    other = os.getppid()  # alive for the whole test
    assert ws.claim(18, cores=18, slots=tmp_path, pid=other) == 9
    assert ws.claim(18, cores=18, slots=tmp_path, pid=me) == 9
    third = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert ws.claim(18, cores=18, slots=tmp_path, pid=third.pid) == 2
    finally:
        third.kill()
        third.wait()
    ws.release(slots=tmp_path, pid=me)
    assert not (tmp_path / f"{me}.json").exists()


def test_dead_and_stale_slots_are_swept(tmp_path):
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    (tmp_path / f"{dead.pid}.json").write_text(json.dumps({"workers": 9}))
    stale = tmp_path / f"{os.getppid()}.json"
    stale.write_text(json.dumps({"workers": 9}))
    old = time.time() - ws.STALE_AFTER_S - 60
    os.utime(stale, (old, old))
    assert ws.claim(18, cores=18, slots=tmp_path, pid=os.getpid()) == 9
    assert not (tmp_path / f"{dead.pid}.json").exists()
    assert not stale.exists()


def test_unwritable_slot_folder_still_caps(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("")
    assert ws.claim(18, cores=18, slots=blocked / "slots", pid=1) == 9


def test_resolve_leaves_serial_runs_alone(monkeypatch):
    assert ws.resolve(None) is None
    assert ws.resolve(0) is None
    assert ws.resolve(1) is None
    monkeypatch.setenv(ws.OVERRIDE_ENV, "5")
    assert ws.resolve("auto") == 5


def test_root_conftest_reaches_xdist():
    """`host/conftest.py` rewrites `-n auto` before xdist spawns its workers."""
    env = dict(os.environ, **{ws.OVERRIDE_ENV: "3"})
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-n", "auto", "-p", "no:cacheprovider",
         "tests/test_worker_share.py", "-k", "allot"],
        cwd=HOST, env=env, capture_output=True, text=True, timeout=120)
    text = out.stdout + out.stderr
    assert out.returncode == 0, text
    assert "created: 3/3 workers" in text, text
