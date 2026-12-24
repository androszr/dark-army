"""Nothing a person uses is started with Dark Army's own Python settings.

py2app writes `PYTHONHOME` and friends into the running app. An `open` or an
`osascript` started without `env=` hands them on: a Terminal that was not
running yet is started with them, and every window in it dies with "Failed to
import encodings module" (21 Dec 2026).
"""

from __future__ import annotations

import ast
from pathlib import Path

from dark_army_daemon import paths, subprocess_env
from dark_army_menubar import hooks

HOST = Path(__file__).resolve().parents[1]
PACKAGES = (HOST / "dark_army_daemon", HOST / "dark_army_menubar")
LAUNCHERS = ("open", "/usr/bin/open", "osascript", "/usr/bin/osascript")
CALLS = ("subprocess.Popen", "subprocess.run", "asyncio.create_subprocess_exec")


def _sources():
    for package in PACKAGES:
        for path in sorted(package.rglob("*.py")):
            if "agent_pack" not in path.relative_to(package).parts:
                yield path


def _first_word(node: ast.Call) -> str:
    """The program a call names literally: the head of a literal argv list, or
    the first argument of `create_subprocess_exec`."""
    if not node.args:
        return ""
    head = node.args[0]
    if isinstance(head, (ast.List, ast.Tuple)) and head.elts:
        head = head.elts[0]
    if isinstance(head, ast.Constant) and isinstance(head.value, str):
        return head.value
    return ""


def unscrubbed(source: str) -> list:
    """Line numbers of the `open` / `osascript` launches with no `env=`."""
    out = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        if ast.unparse(node.func) not in CALLS:
            continue
        if _first_word(node) not in LAUNCHERS:
            continue
        if not any(k.arg == "env" for k in node.keywords):
            out.append(node.lineno)
    return out


def test_the_checker_bites_on_an_unscrubbed_launch():
    assert unscrubbed('subprocess.Popen(["open", url])') == [1]
    assert unscrubbed('subprocess.run(["/usr/bin/osascript", "-e", s])') == [1]
    assert unscrubbed(
        'asyncio.create_subprocess_exec("osascript", "-e", s)') == [1]
    assert unscrubbed('subprocess.Popen(["open", url], env=clean_env())') == []


def test_every_open_and_osascript_launch_passes_an_environment():
    found = {str(path.relative_to(HOST)): unscrubbed(path.read_text("utf-8"))
             for path in _sources()}
    assert {name: lines for name, lines in found.items() if lines} == {}


def test_the_hooks_and_the_terminal_command_read_one_list():
    prefix = subprocess_env.PY2APP_UNSET_PREFIX
    assert hooks.HOOK_COMMAND == f"{prefix} python3 {paths.NOTIFY_SCRIPT_PATH}"
    assert hooks.SHUNT_COMMAND.startswith(prefix + " python3 ")


def test_the_py2app_names_are_spelled_in_one_module():
    spelled = [str(path.relative_to(HOST)) for path in _sources()
               if '"_PY2APP_LAUNCHED_"' in path.read_text("utf-8")]
    assert spelled == ["dark_army_daemon/subprocess_env.py"]
