"""`tests/swift_build.py`, the shared and cached `swiftc` builder.

Hermetic: the compile is a stub (`subprocess.run` patched) that writes an
output file and counts its calls, the cache is a temp folder, and the
sources are real temp files. The one cross-process test runs a stub
compiler script in two spawned processes and counts its runs on disk.
"""
from __future__ import annotations

import multiprocessing
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile

import pytest

from tests import swift_build

IDENTITY = "/usr/bin/swiftc\nApple Swift version 0.0 (stub)"


class _Compiler:
    """A stand-in for `subprocess.run`: writes the `-o` file, records argv."""

    def __init__(self, returncode=0, stderr="", raises=None):
        self.calls: list[list[str]] = []
        self.returncode = returncode
        self.stderr = stderr
        self.raises = raises

    def __call__(self, argv, **kwargs):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        if self.raises is not None:
            raise self.raises
        if "-o" in argv and self.returncode == 0:
            out = pathlib.Path(argv[argv.index("-o") + 1])
            out.write_text("#!/bin/sh\necho built\n")
            out.chmod(0o755)
        if "-parse" in argv:
            return subprocess.CompletedProcess(argv, self.returncode, b"",
                                               self.stderr.encode())
        return subprocess.CompletedProcess(argv, self.returncode, "", self.stderr)


@pytest.fixture
def stub(monkeypatch):
    compiler = _Compiler()
    monkeypatch.setattr(swift_build.subprocess, "run", compiler)
    monkeypatch.setattr(swift_build.shutil, "which", lambda name: "/usr/bin/swiftc")
    monkeypatch.setattr(swift_build, "toolchain_identity", lambda: IDENTITY)
    return compiler


@pytest.fixture
def sources(tmp_path):
    first = tmp_path / "src" / "A.swift"
    second = tmp_path / "src" / "B.swift"
    first.parent.mkdir()
    first.write_text("struct A {}\n")
    second.write_text("struct B {}\n")
    return [first, second]


def _key(sources, harness="print(1)", flags=("-Onone",), identity=IDENTITY):
    return swift_build._key(swift_build.FORMAT, identity, flags,
                            [pathlib.Path(s) for s in sources], harness)


def test_the_key_is_stable_for_the_same_inputs(sources):
    assert _key(sources) == _key(list(sources))


def test_the_key_moves_with_every_input(sources):
    base = _key(sources)
    assert _key(sources, harness="print(2)") != base
    assert _key(sources, flags=("-O",)) != base
    assert _key(sources, identity=IDENTITY + "!") != base
    assert _key(list(reversed(sources))) != base
    sources[1].write_text("struct B { let x = 1 }\n")
    assert _key(sources) != base


def test_a_second_build_with_the_same_inputs_compiles_nothing(stub, sources, tmp_path):
    first = swift_build.build(sources, name="prog", harness="print(1)",
                              cache=tmp_path / "cache")
    second = swift_build.build(sources, name="prog", harness="print(1)",
                               cache=tmp_path / "cache")
    assert first == second and first.is_file()
    assert len(stub.calls) == 1
    argv = stub.calls[0]
    assert argv[0] == "/usr/bin/swiftc" and argv[1] == "-Onone"
    assert argv[2:4] == [str(sources[0]), str(sources[1])]
    assert pathlib.Path(argv[4]).name == "main.swift"


def test_a_changed_source_compiles_again(stub, sources, tmp_path):
    swift_build.build(sources, name="prog", harness="x", cache=tmp_path / "c")
    sources[0].write_text("struct A { }\n")
    swift_build.build(sources, name="prog", harness="x", cache=tmp_path / "c")
    assert len(stub.calls) == 2


def test_flags_are_passed_before_the_sources(stub, sources, tmp_path):
    swift_build.build(sources, name="prog", flags=("-O",), cache=tmp_path / "c")
    assert stub.calls[0][1] == "-O"
    assert "-Onone" not in stub.calls[0]
    assert not any(a.endswith("main.swift") for a in stub.calls[0])


def test_into_hands_over_a_private_copy(stub, sources, tmp_path):
    mine = tmp_path / "mine"
    binary = swift_build.build(sources, name="prog", harness="x",
                               cache=tmp_path / "c", into=mine)
    assert binary.parent == mine and binary.is_file()
    assert os.access(binary, os.X_OK)
    again = swift_build.build(sources, name="prog", harness="x",
                              cache=tmp_path / "c", into=mine)
    assert again == binary and len(stub.calls) == 1


def test_a_failed_compile_fails_with_stderr_and_caches_nothing(stub, sources, tmp_path):
    stub.returncode = 1
    stub.stderr = "error: cannot find 'Nope' in scope"
    with pytest.raises(pytest.fail.Exception) as raised:
        swift_build.build(sources, name="prog", harness="x", cache=tmp_path / "c")
    assert "cannot find 'Nope' in scope" in str(raised.value)
    assert not list((tmp_path / "c").rglob("prog"))
    stub.returncode = 0
    swift_build.build(sources, name="prog", harness="x", cache=tmp_path / "c")
    assert len(stub.calls) == 2


@pytest.mark.parametrize("missing, raised", [("fail", pytest.fail.Exception),
                                             ("skip", pytest.skip.Exception)])
def test_missing_toolchain_fails_or_skips(monkeypatch, sources, tmp_path, missing, raised):
    monkeypatch.setattr(swift_build.shutil, "which", lambda name: None)
    with pytest.raises(raised) as caught:
        swift_build.build(sources, name="prog", cache=tmp_path / "c", missing=missing)
    assert "swiftc" in str(caught.value)


def test_a_timeout_fails_by_default(stub, sources, tmp_path):
    stub.raises = subprocess.TimeoutExpired(["swiftc"], 7)
    with pytest.raises(pytest.fail.Exception) as caught:
        swift_build.build(sources, name="prog", timeout=7, cache=tmp_path / "c")
    assert "7 s" in str(caught.value)


def test_a_timeout_can_skip_naming_seconds_load_and_cores(stub, sources, tmp_path, monkeypatch):
    stub.raises = subprocess.TimeoutExpired(["swiftc"], 9)
    monkeypatch.setattr(swift_build.os, "getloadavg", lambda: (42.5, 40.0, 30.0))
    monkeypatch.setattr(swift_build.os, "cpu_count", lambda: 8)
    with pytest.raises(pytest.skip.Exception) as caught:
        swift_build.build(sources, name="prog", timeout=9, on_timeout="skip",
                          cache=tmp_path / "c")
    message = str(caught.value)
    assert "9 s" in message and "load 42.5" in message and "8 cores" in message
    assert not list((tmp_path / "c").rglob("prog"))


def test_parse_ok_remembers_green_and_never_red(stub, sources, tmp_path, monkeypatch):
    monkeypatch.setenv("DARK_ARMY_SWIFT_TEST_CACHE", str(tmp_path / "c"))
    stub.returncode = 1
    assert swift_build.parse_ok(sources).returncode == 1
    assert swift_build.parse_ok(sources).returncode == 1
    stub.returncode = 0
    assert swift_build.parse_ok(sources).returncode == 0
    assert swift_build.parse_ok(sources) is None
    assert len(stub.calls) == 3
    assert stub.calls[0][:3] == ["xcrun", "swiftc", "-parse"]


def test_cache_dir_honours_the_override_and_is_private(tmp_path, monkeypatch):
    monkeypatch.setenv("DARK_ARMY_SWIFT_TEST_CACHE", str(tmp_path / "x"))
    root = swift_build.cache_dir()
    assert root == tmp_path / "x"
    assert stat.S_IMODE(root.stat().st_mode) == 0o700


def test_the_default_cache_is_outside_the_tree(monkeypatch):
    monkeypatch.delenv("DARK_ARMY_SWIFT_TEST_CACHE", raising=False)
    root = swift_build.cache_dir()
    assert root.name == "dark-army-tests-swift"
    assert swift_build.ROOT not in root.parents


def test_the_default_cache_stays_in_the_shared_folder(tmp_path, monkeypatch):
    """A run has its own temporary folder, removed at the end; the cache must
    not go with it."""
    for name in ("shared", "run"):
        (tmp_path / name).mkdir()
    monkeypatch.delenv("DARK_ARMY_SWIFT_TEST_CACHE", raising=False)
    monkeypatch.setenv("DARK_ARMY_SHARED_TMPDIR", str(tmp_path / "shared"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "run"))
    assert swift_build.cache_dir() == tmp_path / "shared" / "dark-army-tests-swift"


def test_old_key_folders_are_pruned(stub, sources, tmp_path, monkeypatch):
    cache = tmp_path / "c"
    built = swift_build.build(sources, name="prog", cache=cache)
    old = built.stat().st_mtime - swift_build.PRUNE_AFTER_S - 60
    os.utime(built, (old, old))
    monkeypatch.setattr(swift_build, "_pruned", set())
    swift_build._prune(cache)
    assert not built.exists()


_STUB_COMPILER = """#!{python}
import pathlib, sys, time
argv = sys.argv[1:]
with open({counter!r}, "a") as f:
    f.write("x\\n")
time.sleep(1.0)
out = pathlib.Path(argv[argv.index("-o") + 1])
out.write_text("#!/bin/sh\\n")
out.chmod(0o755)
"""


def _build_in_child(args):
    compiler, source, cache, queue = args
    from tests import swift_build as child
    child.shutil.which = lambda name: compiler
    child.toolchain_identity = lambda: IDENTITY
    queue.put(str(child.build([source], name="prog", harness="x", cache=pathlib.Path(cache))))


def test_two_processes_building_one_key_compile_once(tmp_path):
    counter = tmp_path / "count"
    compiler = tmp_path / "swiftc"
    compiler.write_text(_STUB_COMPILER.format(python=sys.executable, counter=str(counter)))
    compiler.chmod(0o755)
    source = tmp_path / "A.swift"
    source.write_text("struct A {}\n")
    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    workers = [context.Process(target=_build_in_child,
                               args=((str(compiler), str(source), str(tmp_path / "c"), queue),))
               for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)
    assert [w.exitcode for w in workers] == [0, 0]
    results = {queue.get(timeout=5), queue.get(timeout=5)}
    assert len(results) == 1
    assert counter.read_text().count("x") == 1
    shutil.rmtree(tmp_path / "c")
