"""`tests/slow_tier.py`: the `slow` marker's registry, its marking hook and
the spawn guard.

The marking is checked on this run's own collected items (the session is
reachable through `request`); the guard through `pytester` runs in-process
with `-p tests.slow_tier`, so an unmarked test that spawns `git` is seen
going red exactly as it would in the real suite.
"""
from __future__ import annotations

import os

import pytest

from tests import slow_tier

pytest_plugins = ["pytester"]


def _items(request, fragment: str) -> list[pytest.Item]:
    return [item for item in request.session.items if fragment in item.nodeid]


def test_a_test_using_a_registered_fixture_is_marked(request):
    from tests import test_merge_card
    assert hasattr(test_merge_card, "repo")
    items = [i for i in request.session.items
             if "test_merge_card.py" in i.nodeid and "repo" in i.fixturenames]
    if not items:
        pytest.skip("test_merge_card.py is not collected in this run")
    assert all(i.get_closest_marker("slow") for i in items)


def test_an_imported_fixture_is_matched_by_its_defining_file(request):
    """`test_review_merge.py` imports `repo` from `test_merge_card.py`."""
    items = [i for i in request.session.items
             if "test_review_merge.py" in i.nodeid and "repo" in i.fixturenames]
    if not items:
        pytest.skip("test_review_merge.py is not collected in this run")
    assert all(slow_tier.is_slow(i) for i in items)
    assert all(i.get_closest_marker("slow") for i in items)


def test_a_listed_module_is_marked_whole(request):
    mine = _items(request, "test_slow_tier.py::")
    assert mine and all(i.get_closest_marker("slow") for i in mine)


def test_the_registry_names_files_that_exist():
    from pathlib import Path
    here = Path(__file__).parent
    for name in slow_tier.SLOW_MODULES:
        assert (here / name).is_file(), name
    for name, _fixture in slow_tier.SLOW_FIXTURES:
        assert (here / name).is_file(), name


def test_the_slow_programs_cover_the_audit():
    for program in ("git", "swiftc", "xcrun", "xcodebuild", "bash", "sh", "node"):
        assert program in slow_tier.SLOW_PROGRAMS
    assert slow_tier._slow_program("/opt/homebrew/bin/python3.12")
    assert slow_tier._slow_program("/usr/bin/true") is None


def test_a_shebang_script_counts_as_its_interpreter(guarded):
    result = _outcome(guarded, """
import os, subprocess

def test_runs_a_script(tmp_path):
    script = tmp_path / "stand-in"
    script.write_text("#!/bin/sh\\nexit 0\\n")
    script.chmod(0o755)
    subprocess.run([str(script)], capture_output=True)
""")
    result.assert_outcomes(passed=1, errors=1)
    result.stdout.fnmatch_lines(["*sh (call)*"])


def test_an_env_shebang_counts_as_the_program_it_names(tmp_path):
    bash = tmp_path / "a"
    bash.write_text("#!/usr/bin/env bash\necho\n")
    py = tmp_path / "b"
    py.write_text("#!/usr/bin/env -S python3 -u\nprint()\n")
    assert slow_tier._slow_program(str(bash)) == "bash"
    assert slow_tier._slow_program(str(py)) == "python3"


def test_a_shebang_naming_a_fast_program_stays_fast(tmp_path):
    script = tmp_path / "fast"
    script.write_text("#!/usr/bin/true\n")
    assert slow_tier._slow_program(str(script)) is None


def test_a_bare_program_name_is_never_read_as_a_file(tmp_path, monkeypatch):
    (tmp_path / "sh-lookalike").write_text("#!/bin/sh\n")
    monkeypatch.chdir(tmp_path)
    assert slow_tier._slow_program("sh-lookalike") is None


@pytest.fixture
def guarded(pytester):
    pytester.makeini("[pytest]\nasyncio_default_fixture_loop_scope = function\n"
                     "markers =\n    slow: test marker\n")
    return pytester


def _outcome(pytester, body: str):
    pytester.makepyfile(test_probe=body)
    return pytester.runpytest_inprocess("-p", "tests.slow_tier", "-q",
                                        "-p", "no:cacheprovider")


def test_an_unmarked_test_spawning_git_goes_red(guarded):
    result = _outcome(guarded, """
import subprocess

import pytest
def test_spawns():
    subprocess.run(["git", "--version"], capture_output=True)
""")
    result.assert_outcomes(passed=1, errors=1)
    result.stdout.fnmatch_lines(["*git (call)*SLOW_MODULES*SLOW_FIXTURES*"])


def test_the_same_test_marked_slow_passes(guarded):
    result = _outcome(guarded, """
import subprocess, pytest
@pytest.mark.slow
def test_spawns():
    subprocess.run(["git", "--version"], capture_output=True)
""")
    result.assert_outcomes(passed=1)


def test_a_note_unmarked_goes_red(guarded):
    result = _outcome(guarded, """
from tests import slow_tier
def test_notes():
    slow_tier.note("x")
""")
    result.assert_outcomes(passed=1, errors=1)
    result.stdout.fnmatch_lines(["*x (call)*"])


def test_a_spawn_in_a_fixture_setup_is_charged_to_setup(guarded):
    result = _outcome(guarded, """
import subprocess, pytest
@pytest.fixture(scope="module")
def built():
    subprocess.run(["sh", "-c", "true"])
def test_uses(built):
    pass
""")
    result.assert_outcomes(passed=1, errors=1)
    result.stdout.fnmatch_lines(["*sh (setup)*"])


def test_a_fast_program_passes_unmarked(guarded):
    result = _outcome(guarded, """
import subprocess
def test_true():
    subprocess.run(["/usr/bin/true"])
""")
    result.assert_outcomes(passed=1)


def test_nothing_is_deselected(guarded):
    result = _outcome(guarded, """
import subprocess, pytest
@pytest.mark.slow
def test_a():
    pass
def test_b():
    pass
""")
    result.assert_outcomes(passed=2)


def test_every_copied_git_template_keeps_maintenance_off():
    """`core.checkStat` marks a repository built once and copied per test. A
    commit there may start a detached `git maintenance run`, whose lock file
    can vanish under the copy and fail an unrelated test."""
    here = os.path.dirname(os.path.abspath(__file__))
    marked, missing = [], []
    for name in sorted(os.listdir(here)):
        if not name.startswith("test_") or not name.endswith(".py"):
            continue
        with open(os.path.join(here, name), encoding="utf-8") as handle:
            text = handle.read()
        templates = text.count('"config", "core.' + 'checkStat"')
        if templates:
            marked.append(name)
            if text.count('"config", "maintenance.' + 'auto", "false"') < templates:
                missing.append(name)
    assert "test_merge_card.py" in marked
    assert missing == []
