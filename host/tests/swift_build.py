# host/tests/swift_build.py
"""One shared, disk-cached ``swiftc`` builder for the host tests.

About fifty test files run a slice of the panel's or the phone's Swift under
``swiftc`` — a rule table, a reducer, a decoder — rather than reading it.
Each used to compile its own program once per file per run (a module
fixture) or once per test, and under fleet load one compile of the phone's
model sources costs tens of seconds. This module builds each distinct
program **once** and keeps it:

- **The key is every byte that goes in**: a format tag, the toolchain's
  identity (``swiftc --version`` and the resolved path), the flags, each
  source's path relative to the repository and its bytes, in order, then
  the harness text. Change any of them and it is a different program.
- **Only a green build is stored.** A compile that exits non-zero fails the
  test with ``swiftc``'s own stderr and leaves nothing behind, so the next
  run compiles again; a cache hit can never hide a red build.
- **Workers build once.** A per-key ``fcntl.flock`` serialises the xdist
  worker processes; the second one in finds the binary the first one left.
- **Outside the tree, per user**: ``dark-army-tests-swift`` in the shared
  temporary folder, never a run's own, which is removed when the run ends
  (``conftest.py``'s ``dark-army-tests-pycache`` precedent), or
  ``$DARK_ARMY_SWIFT_TEST_CACHE``. Folders not used for 14 days are pruned.

``into`` hands the caller its own hard link (a copy where a link cannot be
made) inside a folder it owns, so a test that writes beside its binary —
a scratch ``HOME`` — never writes into the shared cache.

``subprocess.run``, ``shutil.which`` and ``os.getloadavg`` are read through
their modules at call time, so ``monkeypatch`` reaches them.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import importlib.util
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
from typing import Iterator, Literal, Sequence

import pytest

from tests import slow_tier

ROOT = pathlib.Path(__file__).resolve().parents[2]
FORMAT = b"v1"
PARSE_FORMAT = b"parse-v1"
PRUNE_AFTER_S = 14 * 24 * 3600

_identity: dict[str, str | None] = {}
_pruned: set[str] = set()


def _shared_tmp() -> str:
    """The temporary folder every run shares (`tools/run_tmp.py`): under a
    run's own folder the cache would start cold each time."""
    spec = importlib.util.spec_from_file_location(
        "dark_army_run_tmp", str(ROOT / "tools" / "run_tmp.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.shared()


def cache_dir() -> pathlib.Path:
    """The cache's root: ``$DARK_ARMY_SWIFT_TEST_CACHE``, else
    ``<shared temporary folder>/dark-army-tests-swift``. Created private (0700)."""
    override = os.environ.get("DARK_ARMY_SWIFT_TEST_CACHE")
    root = (pathlib.Path(override) if override
            else pathlib.Path(_shared_tmp()) / "dark-army-tests-swift")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def toolchain_identity() -> str | None:
    """``swiftc --version`` plus the resolved compiler path, once per
    process and per path; ``None`` when there is no ``swiftc``."""
    found = shutil.which("swiftc")
    if not found:
        return None
    resolved = os.path.realpath(found)
    if resolved not in _identity:
        slow_tier.note("swift_build")
        try:
            version = subprocess.run([found, "--version"], capture_output=True,
                                     text=True, timeout=60).stdout
        except (OSError, subprocess.TimeoutExpired):
            version = ""
        _identity[resolved] = f"{resolved}\n{version.strip()}"
    return _identity[resolved]


def _relative(path: pathlib.Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return path.name


def _key(tag: bytes, identity: str, flags: Sequence[str],
         sources: Sequence[pathlib.Path], harness: str | None,
         harness_name: str = "main.swift") -> str:
    digest = hashlib.sha256()

    def part(data: bytes) -> None:
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)

    part(tag)
    part(identity.encode())
    part("\0".join(flags).encode())
    for source in sources:
        part(_relative(source).encode())
        part(source.read_bytes())
    part(b"" if harness is None
         else b"harness:" + harness_name.encode() + b"\0" + harness.encode())
    return digest.hexdigest()


def _missing(missing: str) -> None:
    if missing == "skip":
        pytest.skip("no swiftc on this machine")
    pytest.fail("swiftc is required on this macOS repository; it was not found",
                pytrace=False)


def _timed_out(what: str, seconds: float, on_timeout: str) -> None:
    if on_timeout == "skip":
        load1 = os.getloadavg()[0]
        cpus = os.cpu_count() or 1
        pytest.skip(f"swiftc did not finish {what} within {seconds:g} s "
                    f"(load {load1:.1f} on {cpus} cores): the machine is too "
                    "busy to judge this file, which is not a failure in it")
    pytest.fail(f"swiftc did not finish {what} within {seconds:g} s",
                pytrace=False)


@contextlib.contextmanager
def _locked(lock_path: pathlib.Path, timeout: float, what: str,
            on_timeout: str) -> Iterator[None]:
    """An exclusive ``flock`` on ``lock_path``, polled up to ``timeout``."""
    deadline = time.monotonic() + timeout
    with open(lock_path, "a") as handle:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    _timed_out(f"{what} (waiting for another worker's build)",
                               timeout, on_timeout)
                time.sleep(0.1)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _prune(root: pathlib.Path) -> None:
    """At most once per process: drop key folders unused for 14 days."""
    if str(root) in _pruned:
        return
    _pruned.add(str(root))
    cutoff = time.time() - PRUNE_AFTER_S
    for shard in root.iterdir():
        if not shard.is_dir():
            continue
        for entry in shard.iterdir():
            with contextlib.suppress(OSError):
                if entry.suffix == ".parsed":
                    if entry.stat().st_mtime < cutoff:
                        entry.unlink()
                    continue
                if not entry.is_dir():
                    continue
                stamps = [p.stat().st_mtime for p in entry.iterdir()
                          if p.is_file()] or [entry.stat().st_mtime]
                if max(stamps) < cutoff:
                    shutil.rmtree(entry, ignore_errors=True)
                    (shard / f"{entry.name}.lock").unlink(missing_ok=True)


def _hand_over(binary: pathlib.Path, into: pathlib.Path | None) -> pathlib.Path:
    if into is None:
        return binary
    into.mkdir(parents=True, exist_ok=True)
    target = into / binary.name
    with contextlib.suppress(FileNotFoundError):
        target.unlink()
    try:
        os.link(binary, target)
    except OSError:
        shutil.copy2(binary, target)
    return target


def build(sources: Sequence[os.PathLike | str], *, name: str,
          harness: str | None = None, harness_name: str = "main.swift",
          flags: Sequence[str] = ("-Onone",),
          timeout: float = 240, missing: Literal["fail", "skip"] = "fail",
          on_timeout: Literal["fail", "skip"] = "fail",
          cache: pathlib.Path | None = None,
          into: pathlib.Path | None = None) -> pathlib.Path:
    """The executable for ``sources`` plus ``harness`` (written as
    ``harness_name`` after them — ``main.swift`` for top-level code, any
    other name for an ``@main`` type), compiled once and cached by content.

    A missing ``swiftc`` fails or skips per ``missing``; a non-zero compile
    fails with its stderr and caches nothing; a compile (or a lock wait)
    past ``timeout`` fails or skips per ``on_timeout``.
    """
    slow_tier.note("swift_build")
    paths = [pathlib.Path(s) for s in sources]
    identity = toolchain_identity()
    if identity is None:
        _missing(missing)
    swiftc = shutil.which("swiftc")
    root = cache if cache is not None else cache_dir()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    _prune(root)
    key = _key(FORMAT, identity, flags, paths, harness,
               harness_name=harness_name)
    shard = root / key[:2]
    shard.mkdir(exist_ok=True)
    folder = shard / key
    final = folder / name
    if final.is_file():
        os.utime(final)
        return _hand_over(final, into)
    with _locked(shard / f"{key}.lock", timeout, name, on_timeout):
        if final.is_file():
            os.utime(final)
            return _hand_over(final, into)
        folder.mkdir(exist_ok=True)
        work = pathlib.Path(tempfile.mkdtemp(prefix="build-", dir=folder))
        try:
            inputs = [str(p) for p in paths]
            if harness is not None:
                main = work / harness_name
                main.write_text(harness)
                inputs.append(str(main))
            out = work / name
            try:
                built = subprocess.run([swiftc, *flags, *inputs, "-o", str(out)],
                                       capture_output=True, text=True,
                                       timeout=timeout)
            except subprocess.TimeoutExpired:
                _timed_out(name, timeout, on_timeout)
            if built.returncode != 0:
                pytest.fail(f"swiftc could not compile {name}:\n{built.stderr}",
                            pytrace=False)
            os.replace(out, final)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return _hand_over(final, into)


def parse_ok(sources: Sequence[os.PathLike | str], *,
             timeout: float = 300) -> subprocess.CompletedProcess | None:
    """``xcrun swiftc -parse`` over ``sources`` together. ``None`` when the
    same bytes already parsed green; otherwise the finished process, and a
    marker is written only when it exited 0 — red is never remembered."""
    slow_tier.note("swift_build")
    paths = [pathlib.Path(s) for s in sources]
    identity = toolchain_identity() or "xcrun"
    root = cache_dir()
    key = _key(PARSE_FORMAT, identity, ("-parse",), paths, None)
    shard = root / key[:2]
    shard.mkdir(exist_ok=True)
    marker = shard / f"{key}.parsed"
    if marker.is_file():
        os.utime(marker)
        return None
    done = parse(paths, timeout=timeout)
    if done.returncode == 0:
        marker.write_text("ok\n")
    return done


def parse(sources: Sequence[os.PathLike | str], *,
          timeout: float = 300) -> subprocess.CompletedProcess:
    """``xcrun swiftc -parse`` over ``sources``, never cached (stderr bytes)."""
    slow_tier.note("swift_build")
    return subprocess.run(["xcrun", "swiftc", "-parse", *map(str, sources)],
                          capture_output=True, timeout=timeout)
