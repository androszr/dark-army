"""Load a script from a vendored or shipped folder without leaving bytecode
beside it.

Stdlib only, pure. A compiled copy written next to a vendored source names the
absolute path it was compiled from, so it fails the home-path check on the next
run and ships in the built app. `sys.dont_write_bytecode` is process-global and
unsafe to toggle from an executor thread while the daemon loop and the AppKit
thread import modules too, so the loader here is per-load state instead:
`set_data` is the only path through which `SourceLoader` writes a cache, and
this one writes nothing. Never touches `sys.modules` or the global flag.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import types


class _NoBytecodeLoader(importlib.machinery.SourceFileLoader):
    """A source loader whose cache write is a no-op."""

    def set_data(self, path, data, *, _mode=0o666):
        # `_cache_bytecode` passes `_mode` by keyword; keep it keyword-only.
        return None


def load_script(name: str, path) -> types.ModuleType:
    """The script at `path` executed as a module called `name`, with no cache
    written beside it and no `sys.modules` entry. Raises on any failure; the
    caller decides. Blocking file I/O."""
    path = str(path)
    spec = importlib.util.spec_from_file_location(
        name, path, loader=_NoBytecodeLoader(name, path))
    if spec is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
