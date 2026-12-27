#!/usr/bin/env python3
"""Scan Dark Army's code for known security mistakes before a build.

    semgrep_gate.py scan      the whole decision; host/build.sh runs it
    semgrep_gate.py install   the one command that downloads Semgrep

The contract is `docs/security-scan.md`. `scan` prints a token and then one
headline on standard output, the details on standard error, and exits `0`
(`clean`), `4` (`findings`) or `3` (one of `REASONS`: not scanned). Exit 1 and
2 are never used, so a crash cannot read as a verdict.

"Clean" is earned three separate ways, none standing in for another: every rule
fires on its planted mistake and on no safe look-alike; every Python file and
helper script parses here, with `ast`; and the engine's answer names exactly
the files it was given, with no error that is not a listed partial read.

Standard library only. Nothing here is packaged into the app.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import traceback
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

VERSION = "1.190.0"
SCAN_SECONDS = 300
REASONS = ("not_installed", "wrong_version", "timed_out", "failed", "incomplete")
INSTALL_COMMAND = "host/.venv/bin/python tools/semgrep_gate.py install"

_SANDBOX = "/usr/bin/sandbox-exec"
_NO_NETWORK = "(version 1)(allow default)(deny network*)"
_SOURCES = ("host/launcher.py", "host/setup.py", "host/dark_army_daemon",
            "host/dark_army_menubar", "panel/Sources", "ios")
_NOT_PRODUCT = ("ios/BobPhoneTests/", "ios/BobPhoneWidgetTests/")
_SAMPLES = "tools/semgrep/samples/"
_SAMPLE_FILES = ("bad.py", "bad.swift", "safe.py", "safe.swift")
_RULES = "tools/semgrep/rules.yml"
_SHEBANG = "#!/usr/bin/env python3"
_HEADLINE_MAX = 220
_REASON_MIN = 20


class NotScanned(Exception):
    """The scan cannot say anything about the code."""

    def __init__(self, token: str, why: str):
        super().__init__(why)
        self.token = token


def _note(text: str) -> None:
    print(text, file=sys.stderr)


# --- the install -------------------------------------------------------------


def install_dir() -> Path:
    named = os.environ.get("DARK_ARMY_SEMGREP_DIR")
    if named:
        return Path(named).absolute()
    return Path.home() / ".dark-army" / f"semgrep-{VERSION}"


def _requirements(root: Path) -> Path:
    return root / "tools" / "semgrep" / "requirements.txt"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def installed_problem(root: Path) -> str:
    """`""` when the pinned engine is there, else the reason it does not count:
    only a finished install of this version from this lock file does."""
    folder = install_dir()
    try:
        marker = json.loads((folder / "installed.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "not_installed"
    # `exists` follows the link: a venv whose interpreter was upgraded away
    # cannot run, so it must be rebuilt.
    if (not isinstance(marker, dict) or not (folder / "bin" / "semgrep").is_file()
            or not (folder / "bin" / "python").exists()):
        return "not_installed"
    if (marker.get("version") != VERSION
            or marker.get("requirements_sha256") != _digest(_requirements(root))):
        return "wrong_version"
    return ""


def _run_step(argv, **kwargs):
    return subprocess.run(argv, **kwargs)


def install() -> int:
    """Download the pinned engine into its own folder. The marker is written
    last, so an interrupted install never counts."""
    if sys.version_info < (3, 10):
        _note("Semgrep needs Python 3.10 or newer; run this with host/.venv/bin/python")
        return 3
    folder = install_dir()
    if not installed_problem(ROOT):
        print(f"Semgrep {VERSION} is already installed in {folder}")
        return 0
    requirements = _requirements(ROOT)
    print(f"Installing Semgrep {VERSION} and its helper packages from pypi.org into "
          f"{folder} (about 305 MB). Removing that folder undoes it.", flush=True)
    if os.path.lexists(folder):
        if folder.is_symlink() or not folder.is_dir():
            _note(f"refused: {folder} is not a real folder; move it away first")
            return 3
        # Not `pyvenv.cfg`: every venv has one, the project's own included.
        ours = any((folder / name).exists() for name in ("installing", "installed.json"))
        if any(folder.iterdir()) and not ours:
            _note(f"refused: {folder} holds files that are not an install of this "
                  "gate; nothing was removed")
            return 3
        shutil.rmtree(folder)
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.mkdir(mode=0o700)
    folder.chmod(0o700)
    (folder / "installing").write_text(VERSION + "\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    env["SEMGREP_ENABLE_VERSION_CHECK"] = "0"
    env["SEMGREP_SEND_METRICS"] = "off"
    steps = (
        [sys.executable, "-m", "venv", str(folder)],
        [str(folder / "bin" / "python"), "-m", "pip", "install", "--require-hashes",
         "--only-binary", ":all:", "-r", str(requirements)],
    )
    for argv in steps:
        if _run_step(argv, env=env).returncode != 0:
            _note("the install did not finish; run it again")
            return 3
    # A throwaway HOME, so asking the version never writes `~/.semgrep`.
    with tempfile.TemporaryDirectory(prefix="dark-army-semgrep.") as home:
        check = _run_step([str(folder / "bin" / "semgrep"), "--version"],
                          env=dict(env, HOME=home), capture_output=True, text=True)
    if check.returncode != 0 or VERSION not in (check.stdout or "").split():
        _note(f"the installed engine does not answer as {VERSION}")
        return 3
    marker = folder / "installed.json.tmp"
    marker.write_text(json.dumps({"version": VERSION,
                                  "requirements_sha256": _digest(requirements)}) + "\n",
                      encoding="utf-8")
    os.replace(marker, folder / "installed.json")
    (folder / "installing").unlink(missing_ok=True)
    print(f"Installed Semgrep {VERSION} in {folder}")
    return 0


# --- what is scanned ---------------------------------------------------------


def _product_files(root: Path) -> list:
    try:
        done = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard", "-z", "--", *_SOURCES],
            cwd=root, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise NotScanned("incomplete", f"git could not list the files ({exc})")
    if done.returncode != 0:
        raise NotScanned("incomplete", "git could not list the files")
    names = os.fsdecode(done.stdout).split("\0")
    return sorted({
        name for name in names
        if name.endswith((".py", ".swift")) and not name.startswith(_NOT_PRODUCT)
        and (root / name).is_file()
    })


def _parse(source: str):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        return ast.parse(source)


def _embedded_scripts(root: Path, files: list, folder: Path):
    """The helper scripts kept as strings, each written out so the engine reads
    it as code. Returns `({script path: (source, [source line per script
    line])}, [what could not be parsed])`."""
    scripts, problems = {}, []
    for name in (f for f in files if f.endswith(".py")):
        try:
            source = (root / name).read_text(encoding="utf-8")
            module = _parse(source)
        except (OSError, SyntaxError, ValueError) as exc:
            problems.append(f"{name} does not parse ({type(exc).__name__})")
            continue
        lines = source.split("\n")
        for node in ast.walk(module):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and node.value.strip().startswith(_SHEBANG)):
                continue
            script = textwrap.dedent(node.value).lstrip()
            try:
                _parse(script)
            except (SyntaxError, ValueError):
                problems.append(f"the script kept in {name} at line {node.lineno} "
                                "does not parse")
                continue
            path = folder / f"script-{len(scripts)}-{Path(name).stem}.py"
            path.write_text(script, encoding="utf-8")
            scripts[str(path)] = (name, _source_lines(lines, node.lineno - 1, script))
    return scripts, problems


def _source_lines(source: list, first: int, script: str) -> list:
    """For each line of `script`, the 1-based line of `source` it came from."""
    start = next((i for i in range(first, len(source)) if _SHEBANG in source[i]), first)
    mapped, shift = [], 0
    for offset, line in enumerate(script.split("\n")):
        guess = start + offset + shift
        # A `\` continuation or an escaped newline moves the two apart.
        for step in (0, 1, -1, 2, -2, 3, -3):
            at = guess + step
            if 0 <= at < len(source) and line.strip() and line.strip() in (
                    source[at].strip(), source[at].strip().replace("\\\\", "\\")):
                shift += step
                guess = at
                break
        mapped.append(min(max(guess, 0), len(source) - 1) + 1)
    return mapped


# --- the engine --------------------------------------------------------------


def _run_engine(root: Path, targets: list, scratch: Path) -> dict:
    home, tmp = scratch / "home", scratch / "tmp"
    home.mkdir()
    tmp.mkdir()
    # Built from nothing: a stray Semgrep token or rule setting on this Mac
    # has no effect, and `~/.semgrep` is never written.
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "TMPDIR": str(tmp),
           "LANG": "en_US.UTF-8", "SEMGREP_SEND_METRICS": "off"}
    # `--timeout 0`: no limit per rule and file. The engine's own clock counts
    # waiting for a processor, so on a busy Mac it gave up on the largest file
    # (about a second of work). SCAN_SECONDS is the one deadline.
    argv = [_SANDBOX, "-p", _NO_NETWORK, str(install_dir() / "bin" / "semgrep"),
            "scan", "--quiet", "--metrics=off", "--disable-version-check",
            "--disable-nosem", "--json", "--max-target-bytes", "0",
            "--timeout", "0", "--config", _RULES, *targets]
    out, err = scratch / "answer.json", scratch / "errors.txt"
    with open(out, "wb") as stdout, open(err, "wb") as stderr:
        try:
            child = subprocess.Popen(argv, cwd=root, env=env, stdout=stdout,
                                     stderr=stderr, stdin=subprocess.DEVNULL,
                                     start_new_session=True)
        except OSError as exc:
            raise NotScanned("failed", f"the engine could not be started ({exc})")
        try:
            child.wait(timeout=SCAN_SECONDS)
        except subprocess.TimeoutExpired:
            raise NotScanned("timed_out", f"the scan took longer than {SCAN_SECONDS} s")
        finally:
            # Only the group this gate started, led by the child it holds.
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
    said = err.read_text(errors="replace").strip()[-2000:]
    try:
        data = json.loads(out.read_bytes())
        shaped = (isinstance(data["results"], list) and isinstance(data["errors"], list)
                  and isinstance(data["paths"]["scanned"], list))
    except (ValueError, KeyError, TypeError):
        shaped = False
    if child.returncode != 0 or not shaped:
        _note(said)
        raise NotScanned("failed", f"the engine gave no usable answer (exit {child.returncode})")
    return data


# --- the verdict -------------------------------------------------------------


def _rule_ids(root: Path) -> list:
    return re.findall(r"^- id:\s*(\S+)", (root / _RULES).read_text(encoding="utf-8"),
                      re.MULTILINE)


def _accepted(root: Path):
    try:
        data = json.loads((root / "tools" / "semgrep" / "accepted.json")
                          .read_text(encoding="utf-8"))
        findings, partly = list(data["findings"]), list(data["partly_read"])
        for entries, keys in ((findings, ("rule", "path", "line")), (partly, ("path",))):
            for entry in entries:
                if not all(isinstance(entry[k], str) and entry[k] for k in keys):
                    raise ValueError(f"an entry is missing one of {', '.join(keys)}")
                reason = entry.get("reason")
                if not isinstance(reason, str) or len(reason.strip()) < _REASON_MIN:
                    raise ValueError(f"the entry for {entry['path']} has no reason of at "
                                     f"least {_REASON_MIN} characters")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise NotScanned("failed", f"tools/semgrep/accepted.json: {exc}")
    return findings, {entry["path"] for entry in partly}


def _error_path(error: dict) -> tuple:
    """`(kind, path, unread lines)` of one entry in the engine's `errors`."""
    kind, spans = error.get("type"), []
    if isinstance(kind, list) and kind:
        kind, spans = kind[0], kind[1] if len(kind) > 1 else []
    path, unread = str(error.get("path") or ""), 0
    for span in spans if isinstance(spans, list) else []:
        try:
            path = path or str(span["path"])
            unread += span["end"]["line"] - span["start"]["line"] + 1
        except (KeyError, TypeError):
            continue
    return str(kind), path, unread


def _judge(root: Path, scratch: Path):
    """`(token, headline)`, raising `NotScanned` for every other ending."""
    problem = installed_problem(root)
    if problem:
        words = ("Semgrep is not installed" if problem == "not_installed"
                 else "another Semgrep version is installed")
        raise NotScanned(problem, f"{words}: run {INSTALL_COMMAND}")
    entries, partly_listed = _accepted(root)
    files = _product_files(root)
    if not files:
        raise NotScanned("incomplete", "there were no files to scan")
    folder = scratch / "scripts"
    folder.mkdir()
    scripts, problems = _embedded_scripts(root, files, folder)
    targets = files + [_SAMPLES + name for name in _SAMPLE_FILES] + sorted(scripts)
    data = _run_engine(root, targets, scratch)

    def real(path: str) -> str:
        return os.path.realpath(os.path.join(root, path))

    wanted = {real(t): t for t in targets}
    read = {real(str(p)) for p in data["paths"]["scanned"]}

    def shown(path: str) -> str:
        name = wanted.get(real(path), path)
        return scripts[name][0] if name in scripts else name

    if data.get("version") != VERSION:
        problems.append(f"the engine says it is version {data.get('version')}")
    missed = sorted(shown(wanted[p]) for p in set(wanted) - read)
    if missed:
        problems.append(f"{missed[0]} was not read ({len(missed)} file(s))")
    elif read - set(wanted):
        problems.append("the engine read files it was not given")
    partly_read = set()
    for error in data["errors"]:
        kind, path, unread = _error_path(error if isinstance(error, dict) else {})
        name = shown(path) if path else "an unnamed file"
        if kind == "PartialParsing" and name in partly_listed:
            partly_read.add(name)
            _note(f"note: {name} is only partly read, {unread} line(s) unread")
        elif kind == "PartialParsing":
            problems.append(f"{name} was only partly read")
        else:
            problems.append(f"{kind} in {name}")

    fired = {"bad": set(), "safe": set()}
    found = []
    for result in data["results"]:
        try:
            rule = str(result["check_id"]).rsplit(".", 1)[-1]
            target = wanted.get(real(str(result["path"])), str(result["path"]))
            line = int(result["start"]["line"])
            message = " ".join(str(result["extra"]["message"]).split())
        except (KeyError, TypeError, ValueError):
            raise NotScanned("failed", "the engine's findings could not be read")
        if target.startswith(_SAMPLES):
            fired["bad" if Path(target).name.startswith("bad") else "safe"].add(rule)
            continue
        if target in scripts:
            target, mapped = scripts[target]
            line = mapped[min(line, len(mapped)) - 1]
        found.append((target, line, rule, message))

    unused = list(entries)
    new, accepted = [], 0
    text_of: dict = {}
    for path, line, rule, message in sorted(found):
        if path not in text_of:
            try:
                text_of[path] = (root / path).read_text(errors="replace").split("\n")
            except OSError:
                text_of[path] = []
        rows = text_of[path]
        text = rows[line - 1].strip() if 0 < line <= len(rows) else ""
        for index, entry in enumerate(unused):
            if (entry["rule"], entry["path"], entry["line"].strip()) == (rule, path, text):
                del unused[index]
                accepted += 1
                break
        else:
            new.append((path, line, rule, message))
    for entry in unused:
        _note(f"note: the exception for {entry['rule']} in {entry['path']} matches "
              "nothing; remove it")
    for name in sorted(partly_listed - partly_read):
        _note(f"note: {name} is listed as partly read and was not; remove the entry")

    # A new finding wins over anything that stayed unread.
    if new:
        for path, line, rule, message in new:
            _note(f"{path}:{line} [{rule}] {message}")
        for problem_line in problems:
            _note(f"also not read: {problem_line}")
        path, line, _rule, message = new[0]
        more = f" (+{len(new) - 1} more)" if len(new) > 1 else ""
        return "findings", _cut(f"{path}:{line} {message}", _HEADLINE_MAX - len(more)) + more
    rules = set(_rule_ids(root))
    silent, noisy = sorted(rules - fired["bad"]), sorted(fired["safe"])
    if not rules or silent or noisy:
        raise NotScanned("failed", "the planted samples did not check out: silent "
                         f"{', '.join(silent) or 'none'}; fired on safe code "
                         f"{', '.join(noisy) or 'none'}")
    if problems:
        for problem_line in problems:
            _note(f"not read: {problem_line}")
        raise NotScanned("incomplete", f"some code could not be read: {problems[0]}")
    return "clean", (f"no new serious findings in {len(files)} files; "
                     f"{accepted} accepted, {len(partly_read)} partly read")


def _cut(text: str, limit: int = _HEADLINE_MAX) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def scan() -> int:
    try:
        with tempfile.TemporaryDirectory(prefix="dark-army-semgrep.") as scratch:
            token, headline = _judge(ROOT, Path(os.path.realpath(scratch)))
    except NotScanned as exc:
        token, headline = exc.token, str(exc)
    except Exception as exc:  # noqa: BLE001 - any crash is "not scanned", said aloud
        traceback.print_exc()
        token, headline = "failed", f"the scan could not run ({type(exc).__name__})"
    headline = _cut(headline)
    if token in REASONS:
        _note(f"NOT SCANNED for security: {token} ({headline})")
    print(token)
    print(headline)
    return {"clean": 0, "findings": 4}.get(token, 3)


def main(argv: list) -> int:
    if argv == ["scan"]:
        return scan()
    if argv == ["install"]:
        return install()
    _note("usage: semgrep_gate.py scan | install")
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
