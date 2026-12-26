"""`tools/semgrep_gate.py`, the scan `host/build.sh` asks before a build.

The gate is run over a small git tree built in `tmp_path`, with a **fake
engine** in `DARK_ARMY_SEMGREP_DIR`: a script that records what it was given
and prints a prepared JSON answer. One case uses the real engine over this
checkout and skips, saying why, where Semgrep is not installed (CI always
does; the planted samples inside every real scan cover the rules there).
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from dark_army_menubar import dev_build

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "tools" / "semgrep_gate.py"
RULES = ROOT / "tools" / "semgrep" / "rules.yml"
SAMPLES = ROOT / "tools" / "semgrep" / "samples"


def _load():
    spec = importlib.util.spec_from_file_location("semgrep_gate_under_test", GATE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _rule_ids():
    return re.findall(r"^- id:\s*(\S+)", RULES.read_text(), re.MULTILINE)


# A stand-in for `semgrep scan`: it fires every rule on its language's bad
# sample, fires `PLANT:<rule>` wherever a scanned file says so, and obeys a
# `spec.json` beside it for the ways a scan goes wrong.
_ENGINE = r'''#!@PYTHON@
import json, os, re, subprocess, sys, time
home = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def load(name, default):
    try:
        with open(os.path.join(home, name)) as handle:
            return json.load(handle)
    except OSError:
        return default
spec = load("spec.json", {})
argv = sys.argv[1:]
config = argv[argv.index("--config") + 1]
targets = argv[argv.index("--config") + 2:]
with open(os.path.join(home, "seen.json"), "w") as handle:
    json.dump({"argv": argv, "env": dict(os.environ), "cwd": os.getcwd(),
               "self": os.path.abspath(__file__)}, handle)
if spec.get("sleep"):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    with open(os.path.join(home, "pids.json"), "w") as handle:
        json.dump([os.getpid(), child.pid], handle)
    time.sleep(spec["sleep"])
if "raw" in spec:
    sys.stdout.write(spec["raw"])
    sys.exit(spec.get("exit", 0))
with open(config) as handle:
    rules = re.findall(r"^- id:\s*(\S+)", handle.read(), re.MULTILINE)
def result(rule, path, line):
    return {"check_id": "tools.semgrep." + rule, "path": path,
            "start": {"line": line, "col": 1}, "end": {"line": line, "col": 2},
            "extra": {"message": "message of " + rule, "lines": "requires login"}}
results = []
for path in targets:
    name = os.path.basename(path)
    if "semgrep/samples" in path:
        lang = "swift" if path.endswith(".swift") else "python"
        for rule in rules:
            if not rule.startswith(lang + "-"):
                continue
            if name.startswith("bad") and rule not in spec.get("silent", []):
                results.append(result(rule, path, 1))
            if name.startswith("safe") and rule == spec.get("safe_hit"):
                results.append(result(rule, path, 1))
        continue
    with open(path, errors="replace") as handle:
        for number, line in enumerate(handle.read().split("\n"), 1):
            found = re.search(r"PLANT:([a-z-]+)", line)
            if found:
                results.append(result(found.group(1), path, number))
scanned = [p for p in targets
           if not any(p.endswith(d) for d in spec.get("drop", []))]
print(json.dumps({"version": spec.get("version", "1.190.0"), "results": results,
                  "errors": spec.get("errors", []),
                  "paths": {"scanned": scanned}}))
sys.exit(spec.get("exit", 0))
'''

_REQUIREMENTS = "semgrep==1.190.0 --hash=sha256:" + "0" * 64 + "\n"


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


class Tree:
    def __init__(self, tmp_path: Path, gate):
        self.gate = gate
        self.root = tmp_path / "tree"
        self.engine = tmp_path / "engine"
        tool = self.root / "tools" / "semgrep"
        shutil.copytree(SAMPLES, tool / "samples")
        shutil.copy(RULES, tool / "rules.yml")
        _write(tool / "requirements.txt", _REQUIREMENTS)
        self.accept()
        _write(self.root / "host" / "dark_army_daemon" / "door.py", "A = 1\n")
        _write(self.root / "host" / "dark_army_menubar" / "app.py", "B = 2\n")
        _write(self.root / "panel" / "Sources" / "P" / "View.swift", "let c = 3\n")
        _write(self.root / "ios" / "BobPhone" / "Comm.swift", "let d = 4\n")
        _write(self.root / "ios" / "BobPhoneTests" / "T.swift", "// PLANT:swift-trusts-any-certificate\n")
        subprocess.run(["git", "init", "-q", "."], cwd=self.root, check=True,
                       capture_output=True)
        _write(self.engine / "bin" / "semgrep",
               _ENGINE.replace("@PYTHON@", sys.executable)).chmod(0o755)
        (self.engine / "bin" / "python").symlink_to(sys.executable)
        self.installed()

    def installed(self, version="1.190.0", digest=None):
        digest = digest or hashlib.sha256(_REQUIREMENTS.encode()).hexdigest()
        _write(self.engine / "installed.json",
               json.dumps({"version": version, "requirements_sha256": digest}))

    def accept(self, findings=(), partly_read=()):
        _write(self.root / "tools" / "semgrep" / "accepted.json",
               json.dumps({"findings": list(findings), "partly_read": list(partly_read)}))

    def spec(self, **spec):
        _write(self.engine / "spec.json", json.dumps(spec))

    def seen(self):
        return json.loads((self.engine / "seen.json").read_text())


@pytest.fixture
def gate():
    return _load()


@pytest.fixture
def tree(tmp_path, gate, monkeypatch):
    made = Tree(tmp_path, gate)
    monkeypatch.setenv("DARK_ARMY_SEMGREP_DIR", str(made.engine))
    monkeypatch.setattr(gate, "ROOT", made.root)
    return made


def _scan(tree, capsys):
    code = tree.gate.main(["scan"])
    out, err = capsys.readouterr()
    lines = out.splitlines()
    assert len(lines) == 2, (out, err)
    assert len(lines[1]) <= 220
    return code, lines[0], lines[1], err


PLANTED = "python-runs-data-as-code"
ENTRY = {"rule": PLANTED, "path": "host/dark_army_daemon/door.py",
         "line": "x = 1  # PLANT:" + PLANTED,
         "reason": "planted on purpose for this test"}


def _plant(tree, copies=1):
    _write(tree.root / "host" / "dark_army_daemon" / "door.py",
           "A = 1\n" + ("    x = 1  # PLANT:" + PLANTED + "\n").lstrip() * copies)


# --- the verdict ------------------------------------------------------------


def test_a_clean_tree_is_clean_and_says_what_it_covered(tree, capsys):
    code, token, headline, _err = _scan(tree, capsys)
    assert (code, token) == (0, "clean")
    assert headline == "no new serious findings in 4 files; 0 accepted, 0 partly read"


def test_the_phone_tests_and_deleted_files_are_not_scanned(tree, capsys):
    _scan(tree, capsys)
    argv = tree.seen()["argv"]
    assert not any("BobPhoneTests" in a for a in argv)
    assert "ios/BobPhone/Comm.swift" in argv
    assert "tools/semgrep/samples/bad.py" in argv


def test_the_whole_scan_has_the_only_deadline(tree, capsys):
    """A limit per file fails on a busy Mac, where the largest one starves."""
    _scan(tree, capsys)
    argv = tree.seen()["argv"]
    assert argv[argv.index("--timeout") + 1] == "0"


def test_a_new_finding_names_the_file_the_line_and_the_mistake(tree, capsys):
    _plant(tree)
    code, token, headline, err = _scan(tree, capsys)
    assert (code, token) == (4, "findings")
    assert headline.startswith("host/dark_army_daemon/door.py:2 ")
    assert "message of " + PLANTED in headline
    assert PLANTED in err


def test_an_accepted_finding_does_not_block(tree, capsys):
    _plant(tree)
    tree.accept([ENTRY])
    code, token, headline, _err = _scan(tree, capsys)
    assert (code, token) == (0, "clean")
    assert "1 accepted" in headline


def test_a_second_copy_of_an_accepted_line_blocks(tree, capsys):
    _plant(tree, copies=2)
    tree.accept([ENTRY])
    code, _token, headline, _err = _scan(tree, capsys)
    assert code == 4
    assert headline.startswith("host/dark_army_daemon/door.py:3 ")


def test_an_entry_that_matches_nothing_is_named_and_blocks_nothing(tree, capsys):
    tree.accept([ENTRY])
    code, token, _headline, err = _scan(tree, capsys)
    assert (code, token) == (0, "clean")
    assert "matches nothing" in err


@pytest.mark.parametrize("entry", [
    {k: v for k, v in ENTRY.items() if k != "reason"},
    dict(ENTRY, reason="fine"),
])
def test_an_exception_without_a_reason_is_not_accepted(tree, capsys, entry):
    tree.accept([entry])
    code, token, _headline, _err = _scan(tree, capsys)
    assert (code, token) == (3, "failed")


def test_an_exceptions_file_that_does_not_parse_is_failed(tree, capsys):
    _write(tree.root / "tools" / "semgrep" / "accepted.json", "{not json")
    assert _scan(tree, capsys)[:2] == (3, "failed")


# --- not scanned ------------------------------------------------------------


def test_without_the_scanner_it_is_not_installed(tree, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("DARK_ARMY_SEMGREP_DIR", str(tmp_path / "nothing"))
    code, token, headline, _err = _scan(tree, capsys)
    assert (code, token) == (3, "not_installed")
    assert "semgrep_gate.py install" in headline
    assert "clean" not in headline


@pytest.mark.parametrize("kw", [{"version": "1.0.0"}, {"digest": "f" * 64}])
def test_another_version_or_another_lock_file_is_wrong_version(tree, capsys, kw):
    tree.installed(**kw)
    assert _scan(tree, capsys)[:2] == (3, "wrong_version")


def test_an_engine_whose_python_is_gone_is_not_installed(tree, capsys, tmp_path):
    python = tree.engine / "bin" / "python"
    python.unlink()
    python.symlink_to(tmp_path / "upgraded-away")
    assert _scan(tree, capsys)[:2] == (3, "not_installed")


def test_a_hang_is_timed_out_and_leaves_no_child(tree, capsys, monkeypatch):
    monkeypatch.setattr(tree.gate, "SCAN_SECONDS", 1)
    tree.spec(sleep=60)
    assert _scan(tree, capsys)[:2] == (3, "timed_out")
    pids = json.loads((tree.engine / "pids.json").read_text())
    for pid in pids:
        state = subprocess.run(["/bin/ps", "-o", "stat=", "-p", str(pid)],
                               capture_output=True, text=True).stdout.strip()
        assert state == "" or state.startswith("Z"), (pid, state)


@pytest.mark.parametrize("spec,token", [
    ({"raw": "not json at all"}, "failed"),
    ({"exit": 2}, "failed"),
    ({"drop": ["View.swift"]}, "incomplete"),
    ({"version": "9.9.9"}, "incomplete"),
    ({"errors": [{"type": "Timeout", "path": "host/dark_army_daemon/door.py",
                  "message": "rule timed out"}]}, "incomplete"),
], ids=["unreadable", "exit-2", "file-missing", "other-version", "rule-timeout"])
def test_a_scan_that_did_not_finish_is_never_clean(tree, capsys, spec, token):
    tree.spec(**spec)
    code, got, headline, _err = _scan(tree, capsys)
    assert (code, got) == (3, token)
    assert "no new" not in headline


_PARTIAL = [{"type": ["PartialParsing", [{"path": "ios/BobPhone/Comm.swift",
                                          "start": {"line": 1}, "end": {"line": 3}}]],
             "path": "ios/BobPhone/Comm.swift", "message": "partial"}]


def test_a_partly_read_file_nobody_listed_is_incomplete(tree, capsys):
    tree.spec(errors=_PARTIAL)
    code, token, headline, _err = _scan(tree, capsys)
    assert (code, token) == (3, "incomplete")
    assert "ios/BobPhone/Comm.swift" in headline


def test_a_listed_partly_read_file_is_clean_and_its_unread_lines_are_counted(tree, capsys):
    tree.spec(errors=_PARTIAL)
    tree.accept(partly_read=[{"path": "ios/BobPhone/Comm.swift",
                              "reason": "nonisolated(unsafe) is not parsed"}])
    code, token, headline, err = _scan(tree, capsys)
    assert (code, token) == (0, "clean")
    assert "1 partly read" in headline
    assert "3 line(s)" in err


def test_a_listed_file_that_is_fully_read_is_named_and_not_counted(tree, capsys):
    tree.accept(partly_read=[{"path": "ios/BobPhone/Comm.swift",
                              "reason": "nonisolated(unsafe) is not parsed"}])
    code, token, headline, err = _scan(tree, capsys)
    assert (code, token) == (0, "clean")
    assert "0 partly read" in headline
    assert "ios/BobPhone/Comm.swift is listed as partly read and was not" in err


def test_no_files_to_scan_is_incomplete(tree, capsys):
    for name in ("host", "panel", "ios"):
        shutil.rmtree(tree.root / name)
    assert _scan(tree, capsys)[:2] == (3, "incomplete")


def test_a_broken_python_file_the_engine_calls_scanned_is_incomplete(tree, capsys):
    _write(tree.root / "host" / "dark_army_daemon" / "door.py", "def f(:\n    pass\n")
    code, token, headline, _err = _scan(tree, capsys)
    assert (code, token) == (3, "incomplete")
    assert "door.py" in headline


def test_a_new_finding_wins_over_incomplete(tree, capsys):
    _plant(tree)
    tree.spec(drop=["View.swift"])
    assert _scan(tree, capsys)[:2] == (4, "findings")


@pytest.mark.parametrize("spec", [{"silent": ["swift-secret-in-preferences"]},
                                  {"safe_hit": PLANTED}],
                         ids=["silent-on-bad", "fires-on-safe"])
def test_a_rule_that_fails_its_samples_fails_the_scan(tree, capsys, spec):
    tree.spec(**spec)
    assert _scan(tree, capsys)[:2] == (3, "failed")


def test_findings_on_the_samples_are_never_product_findings(tree, capsys):
    code, _token, _headline, err = _scan(tree, capsys)
    assert code == 0
    assert "samples/bad" not in err


# --- the helper scripts kept as strings -------------------------------------


def test_a_mistake_inside_a_shebang_string_is_reported_against_the_source(tree, capsys):
    _write(tree.root / "host" / "dark_army_menubar" / "app.py",
           'B = 2\n'
           'SCRIPT = """\\\n'
           '#!/usr/bin/env python3\n'
           'import os\n'
           'y = 1  # PLANT:' + PLANTED + '\n'
           '"""\n')
    code, _token, headline, err = _scan(tree, capsys)
    assert code == 4
    # Line 5 of the source file, found inside the script; the file's own line
    # 5 is also what a scan of the file itself would see.
    assert "host/dark_army_menubar/app.py:5 " in headline
    scripts = [a for a in tree.seen()["argv"] if "script" in os.path.basename(a)]
    assert len(scripts) == 1


def test_an_indented_shebang_string_is_dedented_before_it_is_scanned(tree, capsys):
    _write(tree.root / "host" / "dark_army_menubar" / "app.py",
           'def make():\n'
           '    return """\n'
           '    #!/usr/bin/env python3\n'
           '    def f(:\n'
           '    """\n')
    code, token, headline, _err = _scan(tree, capsys)
    assert (code, token) == (3, "incomplete")
    assert "host/dark_army_menubar/app.py" in headline


# --- how the engine is run --------------------------------------------------


def test_the_engine_gets_no_network_no_metrics_and_nothing_inherited(tree, capsys, monkeypatch):
    monkeypatch.setenv("SEMGREP_APP_TOKEN", "must-not-travel")
    monkeypatch.setenv("SEMGREP_RULES", "must-not-travel")
    started = []
    real = subprocess.Popen

    def spy(argv, *args, **kwargs):
        if argv[0] == "/usr/bin/sandbox-exec":
            started.append((list(argv), kwargs))
        return real(argv, *args, **kwargs)

    monkeypatch.setattr(tree.gate.subprocess, "Popen", spy)
    _write(tree.root / "host" / "dark_army_daemon" / "door.py",
           "A = 1  # nosemgrep PLANT:" + PLANTED + "\n")
    assert _scan(tree, capsys)[0] == 4, "an inline nosemgrep hides nothing"
    (argv, kwargs), = started
    assert argv[1:3] == ["-p", "(version 1)(allow default)(deny network*)"]
    for flag in ("scan", "--quiet", "--metrics=off", "--disable-version-check",
                 "--disable-nosem", "--json"):
        assert flag in argv
    assert argv[argv.index("--max-target-bytes") + 1] == "0"
    assert kwargs["start_new_session"] is True
    env = kwargs["env"]
    assert set(env) == {"PATH", "HOME", "TMPDIR", "LANG", "SEMGREP_SEND_METRICS"}
    assert env["SEMGREP_SEND_METRICS"] == "off"
    assert env["HOME"] != os.environ["HOME"]
    assert "SEMGREP_APP_TOKEN" not in tree.seen()["env"]


# --- install ----------------------------------------------------------------


def _fake_install_steps(gate, monkeypatch, calls, fail_at=None):
    def step(argv, **kwargs):
        calls.append(list(argv))
        if "--version" in argv:
            home = kwargs["env"]["HOME"]
            assert home != os.environ["HOME"] and os.path.isdir(home)
        folder = Path(os.environ["DARK_ARMY_SEMGREP_DIR"])
        assert not (folder / "installed.json").exists(), "the marker is written last"
        if fail_at and fail_at in argv:
            return subprocess.CompletedProcess(argv, 1, "", "no")
        (folder / "bin").mkdir(parents=True, exist_ok=True)
        (folder / "pyvenv.cfg").write_text("home = x\n")
        (folder / "bin" / "semgrep").write_text("#!/bin/sh\n")
        (folder / "bin" / "python").write_text("#!/bin/sh\n")
        return subprocess.CompletedProcess(argv, 0, gate.VERSION + "\n", "")

    monkeypatch.setattr(gate, "_run_step", step)


def test_install_pins_by_hash_and_writes_the_marker_last(tree, capsys, monkeypatch, tmp_path):
    folder = tmp_path / "fresh"
    monkeypatch.setenv("DARK_ARMY_SEMGREP_DIR", str(folder))
    calls = []
    _fake_install_steps(tree.gate, monkeypatch, calls)
    assert tree.gate.main(["install"]) == 0
    pip = next(c for c in calls if "pip" in c)
    for flag in ("--require-hashes", "--only-binary", ":all:"):
        assert flag in pip
    assert (folder.stat().st_mode & 0o777) == 0o700
    marker = json.loads((folder / "installed.json").read_text())
    assert marker["version"] == tree.gate.VERSION
    assert str(folder) in capsys.readouterr().out
    assert tree.gate.main(["install"]) == 0
    assert "already installed" in capsys.readouterr().out


def test_an_interrupted_install_never_counts_and_is_replaced(tree, capsys, monkeypatch, tmp_path):
    folder = tmp_path / "half"
    monkeypatch.setenv("DARK_ARMY_SEMGREP_DIR", str(folder))
    calls = []
    _fake_install_steps(tree.gate, monkeypatch, calls, fail_at="--require-hashes")
    assert tree.gate.main(["install"]) != 0
    assert not (folder / "installed.json").exists()
    (folder / "leftover").write_text("x")
    _fake_install_steps(tree.gate, monkeypatch, calls)
    assert tree.gate.main(["install"]) == 0
    assert not (folder / "leftover").exists()


def test_install_refuses_a_link_and_a_folder_that_is_not_its_own(tree, capsys, monkeypatch, tmp_path):
    _fake_install_steps(tree.gate, monkeypatch, [])
    real = tmp_path / "real"
    _write(real / "keep", "mine")
    link = tmp_path / "link"
    link.symlink_to(real)
    for target in (link, real):
        monkeypatch.setenv("DARK_ARMY_SEMGREP_DIR", str(target))
        assert tree.gate.main(["install"]) != 0
        assert (real / "keep").read_text() == "mine"


def test_install_keeps_an_unrelated_venv(tree, capsys, monkeypatch, tmp_path):
    calls = []
    _fake_install_steps(tree.gate, monkeypatch, calls)
    venv = tmp_path / "venv"
    _write(venv / "pyvenv.cfg", "home = x\n")
    _write(venv / "keep", "mine")
    monkeypatch.setenv("DARK_ARMY_SEMGREP_DIR", str(venv))
    assert tree.gate.main(["install"]) != 0
    assert (venv / "keep").read_text() == "mine"
    assert not calls


def test_install_rebuilds_when_its_python_is_gone(tree, capsys, monkeypatch, tmp_path):
    folder = tmp_path / "stale"
    monkeypatch.setenv("DARK_ARMY_SEMGREP_DIR", str(folder))
    calls = []
    _fake_install_steps(tree.gate, monkeypatch, calls)
    assert tree.gate.main(["install"]) == 0
    (folder / "bin" / "python").unlink()
    (folder / "bin" / "python").symlink_to(tmp_path / "upgraded-away")
    calls.clear()
    assert tree.gate.main(["install"]) == 0
    assert any("venv" in c for c in calls)


# --- what is kept in the tree -----------------------------------------------


def test_every_rule_is_serious_and_named_once(gate):
    text = RULES.read_text()
    ids = _rule_ids()
    assert len(ids) == len(set(ids)) == 10
    assert re.findall(r"^  severity:\s*(\S+)", text, re.MULTILINE) == ["ERROR"] * 10
    assert len(re.findall(r"^  message:\s*\S", text, re.MULTILINE)) == 10


def test_todays_findings_are_accepted_with_a_reason():
    data = json.loads((ROOT / "tools" / "semgrep" / "accepted.json").read_text())
    assert len(data["findings"]) == 3
    assert all(len(f["reason"]) >= 20 for f in data["findings"])


def test_the_reasons_are_the_app_words(gate):
    assert set(gate.REASONS) == set(dev_build.SCAN_WORDS)


def test_nothing_shipped_imports_or_bundles_the_gate():
    pattern = re.compile(r"^\s*(from|import)\s+.*semgrep", re.MULTILINE)
    for folder in ("dark_army_daemon", "dark_army_menubar"):
        for path in (ROOT / "host" / folder).rglob("*.py"):
            assert not pattern.search(path.read_text()), path
    assert "semgrep" not in (ROOT / "host" / "setup.py").read_text()


# --- the real engine --------------------------------------------------------


def test_the_real_engine_reads_this_checkout_and_its_samples(gate, capsys):
    problem = gate.installed_problem(ROOT)
    if problem:
        pytest.skip(f"Semgrep is not installed: {problem}")
    code = gate.main(["scan"])
    out, err = capsys.readouterr()
    assert (code, out.splitlines()[0]) == (0, "clean"), out + err


def test_the_real_engine_finds_every_planted_line_and_no_other(gate, tmp_path):
    """The gate asks each rule to fire once; this asks for every way of writing
    the mistake, so narrowing a rule shows."""
    problem = gate.installed_problem(ROOT)
    if problem:
        pytest.skip(f"Semgrep is not installed: {problem}")
    names = ["tools/semgrep/samples/" + name for name in gate._SAMPLE_FILES]
    data = gate._run_engine(ROOT, names, tmp_path)
    planted = {(name, number) for name in names
               for number, line in enumerate((ROOT / name).read_text().split("\n"), 1)
               if line.endswith(" MISTAKE")}
    assert {(r["path"], r["start"]["line"]) for r in data["results"]} == planted
    assert len(planted) == 17
