"""Three convention rules, checked on the real tree by every touched run.

These replaced hand checks that `bc-verifier` ran on every card (and that
`/integration-pass` repeated), so removing a test here means putting its text
back:

- no platform test in the two host packages (Dark Army is macOS only);
- the hook handler (`NOTIFY_SCRIPT`) imports only the listed standard library
  modules, since it runs installed, with no package beside it;
- the panel writes with `X-Bob-Token`, never `Authorization`.

The fourth, the character names on the Mac and in Python, is held by
`test_identity.py` and `test_portrait_tree.py`.

Each rule also has a test that plants a fault and sees it noticed.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from dark_army_menubar.hooks import NOTIFY_SCRIPT
from tests.swift_source import block, read

ROOT = Path(__file__).resolve().parents[2]
HOST_PACKAGES = ("host/dark_army_daemon", "host/dark_army_menubar")
PANEL = "panel/Sources/BobPanel"

PLATFORM_TEST = re.compile(r"sys\.platform|platform\.system\(\)")

#: The list `.claude/skills/daemon-probe/SKILL.md` checks the installed copy
#: against: change both together.
HOOK_IMPORTS = frozenset({
    "json", "os", "re", "socket", "sys", "time", "pathlib", "urllib", "uuid",
    "hashlib", "subprocess", "ctypes",
})

# A header set by name, a name or a bearer value inside a string, and the header
# written out by hand. A value holding `\(token)` closes a bracket before the
# header's name, so the name alone has to be enough.
WRONG_HEADER = re.compile(
    r'(?:set|add)Value\([^)]*authorization'
    r'|"\s*authorization\s*[":]'
    r'|authorization:\s*bearer\b'
    r'|"\s*bearer\b', re.I)

REQUEST_FUNC = "func request(_ path: String) -> URLRequest"


def _sources(root: Path, folder: str, suffix: str):
    """`(relative name, text)` per file. A wrong path must never read as clean."""
    paths = sorted((root / folder).rglob("*" + suffix))
    assert paths, f"nothing scanned: no *{suffix} under {folder}"
    for path in paths:
        yield path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")


def _platform_hits(root: Path) -> list[str]:
    return [f"{name}:{n}: {line.strip()}"
            for folder in HOST_PACKAGES
            for name, text in _sources(root, folder, ".py")
            for n, line in enumerate(text.splitlines(), 1)
            if PLATFORM_TEST.search(line)]


def _hook_imports(script: str) -> tuple[set[str], list[str]]:
    """Every module imported anywhere in `script`, and those not allowed.
    A relative import is refused: the installed script has no package."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(script)):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.add("." * node.level + (node.module or ""))
            else:
                found.add(node.module.split(".")[0])
    return found, sorted(found - HOOK_IMPORTS)


def _is_comment(line: str) -> bool:
    return line.lstrip().startswith("//")


def _header_hits(root: Path) -> list[str]:
    return [f"{name}:{n}: {line.strip()}"
            for name, text in _sources(root, PANEL, ".swift")
            for n, line in enumerate(text.splitlines(), 1)
            if not _is_comment(line) and WRONG_HEADER.search(line)]


def test_the_host_packages_hold_no_platform_test():
    hits = _platform_hits(ROOT)
    assert not hits, "macOS only, no platform test:\n" + "\n".join(hits)


def test_the_hook_handler_imports_only_the_allowed_modules():
    found, refused = _hook_imports(NOTIFY_SCRIPT)
    assert "json" in found, "nothing read from NOTIFY_SCRIPT"
    assert not refused, f"NOTIFY_SCRIPT imports outside the list: {refused}"


def test_the_panel_sends_x_bob_token_and_never_authorization():
    hits = _header_hits(ROOT)
    assert not hits, "the panel writes with X-Bob-Token:\n" + "\n".join(hits)
    body = block(read(ROOT / PANEL / "DaemonClient.swift"), REQUEST_FUNC)
    code = "\n".join(l for l in body.splitlines() if not _is_comment(l))
    assert re.search(
        r'setValue\([^)]*forHTTPHeaderField:\s*"X-Bob-Token"', code
    ), "DaemonClient.request no longer sets X-Bob-Token"


def test_a_planted_platform_test_is_noticed(tmp_path):
    with pytest.raises(AssertionError, match="nothing scanned"):
        _platform_hits(tmp_path)
    for folder, line in zip(HOST_PACKAGES, (
            'ON_A_MAC = sys.platform == "darwin"',
            "SYSTEM = platform.system()")):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "planted.py").write_text(line + "\n",
                                                      encoding="utf-8")
    assert [h.split(":")[0] for h in _platform_hits(tmp_path)] == [
        folder + "/planted.py" for folder in HOST_PACKAGES]


def test_a_planted_import_is_noticed():
    for planted, refused in (
            ("import requests", "requests"),
            ("from dark_army_daemon import paths", "dark_army_daemon"),
            ("from . import helper", "."),
            ("def later():\n    import yaml", "yaml")):
        script = NOTIFY_SCRIPT + "\n" + planted + "\n"
        assert _hook_imports(script)[1] == [refused], planted


def test_a_planted_header_is_noticed(tmp_path):
    (tmp_path / PANEL).mkdir(parents=True)
    source = tmp_path / PANEL / "Planted.swift"
    source.write_text(
        "// never Authorization: Bearer\n"
        "let status = center.authorizationStatus()\n", encoding="utf-8")
    assert _header_hits(tmp_path) == []
    for planted in (
            'req.setValue(token, forHTTPHeaderField: "Authorization")',
            'req.setValue("Bearer \\(token)", forHTTPHeaderField: "Authorization")',
            'req.setValue("Bearer \\(token)",\n'
            '    forHTTPHeaderField: "Authorization")',
            'head += "Authorization: Bearer \\(token)\\r\\n"'):
        source.write_text(planted + "\n", encoding="utf-8")
        assert _header_hits(tmp_path), planted
