"""`tools/phone_run_check.py`: a phone command that cannot start is turned away
before it joins the test line.

The command is read as its shell expands it and never run: a shell function
named `xcodebuild` only prints its words, with an empty PATH. `xcodebuild`
itself is a stub here; nothing builds or boots.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools" / "phone_run_check.py"


def _load():
    spec = importlib.util.spec_from_file_location("phone_run_check_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = _load()

PBXPROJ = """\
    DEC1 /* BobPhoneTests */ = {isa = PBXNativeTarget; dependencies = (); name = BobPhoneTests; };
    DEC2 = {isa = PBXNativeTarget; dependencies = (); name = BobPhoneWidgetTests; };
"""
STUB = """#!/bin/sh
echo "$*" >> "$CALLS"
[ -n "$STUB_SLEEP" ] && exec sleep "$STUB_SLEEP"
[ -n "$STUB_SAY" ] && echo "$STUB_SAY" >&2
exit ${STUB_CODE:-0}
"""
BASE = ["xcodebuild", "test", "-project", "BobPhone.xcodeproj", "-scheme", "BobPhone",
        "-destination", "platform=iOS Simulator,name=iPhone Air"]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "a repo"
    ios = root / "ios"
    (ios / "BobPhone.xcodeproj").mkdir(parents=True)
    (ios / "BobPhone.xcodeproj/project.pbxproj").write_text(PBXPROJ)
    (ios / "BobPhoneTests").mkdir()
    (ios / "BobPhoneWidgetTests").mkdir()
    (ios / "BobPhoneTests/ActionReplyTests.swift").write_text(
        "@MainActor\nfinal class ActionReplyTests: XCTestCase {\n"
        "  func testReply() {}\n}\n")
    (ios / "BobPhoneTests/BoardSearchTests.swift").write_text(
        "final class BoardSearchTests: XCTestCase {\n  func testFind() {}\n}\n")
    (ios / "BobPhoneWidgetTests/WidgetTests.swift").write_text(
        "final class WidgetTests: XCTestCase {}\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "xcodebuild").write_text(STUB)
    (bin_dir / "xcodebuild").chmod(0o755)
    home = tmp_path / "home"
    device = home / "Library/Developer/CoreSimulator/Devices/AA-1"
    device.mkdir(parents=True)
    (device / "device.plist").write_bytes(
        plistlib.dumps({"name": "iPhone Air", "UDID": "AA-1"}))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", "%s%s%s" % (bin_dir, os.pathsep, os.environ["PATH"]))
    monkeypatch.setenv("CALLS", str(tmp_path / "calls"))
    for name in ("STUB_CODE", "STUB_SAY", "STUB_SLEEP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(ios)
    return root


def _calls(tmp_path: Path) -> list:
    path = tmp_path / "calls"
    return path.read_text().splitlines() if path.exists() else []


# --- the shapes it reads -----------------------------------------------------------


@pytest.mark.parametrize("shell", ["sh", "bash", "zsh"])
@pytest.mark.parametrize("join", [" && ", "; ", "\n"], ids=["and", "semicolon", "newline"])
def test_a_shell_string_is_read_as_that_shell_expands_it(repo, shell, join, monkeypatch):
    if not shutil.which(shell):
        pytest.skip("no " + shell)
    monkeypatch.setenv("WHERE", "build/phone")
    monkeypatch.chdir(repo)
    folder, words = check.expanded(
        [shell, "-c", 'cd ios%sxcodebuild test -derivedDataPath "$WHERE" # note' % join])
    assert words == ["test", "-derivedDataPath", "build/phone"]
    assert Path(folder).resolve() == (repo / "ios").resolve()


def test_the_wrappers_in_front_are_taken_off(repo):
    helper = str(REPO / ".claude/skills/buildidea/gate.sh")
    for front in (["bash", helper, "simulator", "--"],
                  ["/x/low-priority.sh"],
                  ["/x/low-priority.sh", "bash", helper, "simulator", "--"]):
        assert check.expanded(front + ["xcodebuild", "build"])[1] == ["build"], front


@pytest.mark.parametrize("command", [
    ["sh", "-c", "xcodebuild test $(cat list)"],
    ["sh", "-c", "xcodebuild test `cat list`"],
    ["sh", "-c", "xcodebuild test | tail -1"],
    ["sh", "-c", "xcodebuild test > log"],
    ["sh", "-c", "xcodebuild test 2>&1"],
    ["sh", "-c", "xcodebuild test <<EOF\nEOF"],
    ["sh", "-c", "exec xcodebuild test"],
    ["sh", "-c", "xcrun xcodebuild test"],
    ["sh", "-c", "/usr/bin/xcodebuild test"],
    ["sh", "-c", "echo hi; xcodebuild test"],
    ["sh", "-c", "cd ios && cd . && xcodebuild test"],
    ["sh", "-c", "xcodebuild test && xcodebuild build"],
    ["sh", "-c", "xcodebuild test || true"],
    ["sh", "-c", "xcodebuild test &"],
    ["sh", "-c", "xcodebuild test", "extra"],
    ["zsh", "-c", "xcodebuild test *(e:'true':)"],
    ["zsh", "-c", "xcodebuild test ${(e)X}"],
    ["sh", "-c", "A=1 xcodebuild test"],
    ["python3", "tool.py", "xcodebuild"],
    ["/usr/bin/xcodebuild", "test"],
    ["xcrun", "xcodebuild", "test"],
    ["sh", "script.sh"],
    [],
])
def test_anything_it_cannot_read_with_certainty_is_left_alone(repo, command):
    assert check.expanded(command) is None
    assert check.why_not(command) is None
    assert check.only_builds(command) is False


def test_nothing_the_text_names_is_run(repo, tmp_path):
    marker = tmp_path / "ran"
    check.expanded(["sh", "-c", "touch %s; xcodebuild test" % marker])
    check.expanded(["sh", "-c", 'xcodebuild test "$(touch %s)"' % marker])
    assert not marker.exists()
    assert _calls(tmp_path) == []


# --- why it cannot start -----------------------------------------------------------


@pytest.mark.parametrize("said, code", [
    ("xcodebuild: error: Unknown build action 'ActionReplyTests'.", 65),
    ("xcodebuild: error: invalid option '-schme'", 64),
    ("xcodebuild: error: option '-scheme' requires an argument", 64),
    ('xcodebuild: error: The project named "BobPhone" does not contain a scheme named '
     '"Nope".', 65),
], ids=["action", "option", "value", "scheme"])
def test_each_of_the_four_messages_is_a_refusal(repo, monkeypatch, said, code):
    monkeypatch.setenv("STUB_SAY", said)
    monkeypatch.setenv("STUB_CODE", str(code))
    why = check.why_not(BASE)
    assert why and said.split("error: ")[1].split(" The ")[0][:20] in why, why


def test_the_question_leaves_the_destination_and_the_result_bundle_out(repo, tmp_path):
    assert check.why_not(BASE + ["-resultBundlePath", "out", "-resultStreamPath", "s",
                                 "-derivedDataPath", "d"]) is None
    (call,) = _calls(tmp_path)
    assert call.endswith("-showBuildSettings")
    for word in ("-destination", "platform=", "-resultBundlePath", "out",
                 "-resultStreamPath"):
        assert word not in call.split(), call
    assert "-derivedDataPath" in call


@pytest.mark.parametrize("said, code", [
    ("xcodebuild: error: something else entirely", 65),
    ("xcodebuild: error: Unknown build action 'x'.", 1),
    ("", 70),
], ids=["other-message", "other-exit", "crash"])
def test_every_other_answer_lets_the_run_go_ahead(repo, monkeypatch, said, code):
    monkeypatch.setenv("STUB_SAY", said)
    monkeypatch.setenv("STUB_CODE", str(code))
    assert check.why_not(BASE) is None


def test_a_slow_answer_is_unknown(repo, monkeypatch):
    monkeypatch.setattr(check, "SETTINGS_TIMEOUT", 0.5)
    monkeypatch.setenv("STUB_SLEEP", "5")
    started = time.monotonic()
    assert check.why_not(BASE) is None
    assert time.monotonic() - started < 4


def test_no_project_on_disk_is_not_judged(repo, monkeypatch, tmp_path):
    monkeypatch.setenv("STUB_SAY", "xcodebuild: error: Unknown build action 'x'.")
    monkeypatch.setenv("STUB_CODE", "65")
    command = ["xcodebuild", "test", "-project", "Other.xcodeproj", "-scheme", "S"]
    assert check.why_not(command) is None
    assert _calls(tmp_path) == []


@pytest.mark.parametrize("extra, named", [
    (["-only-testing:BobPhoneTests/NopeTests"], "NopeTests"),
    (["-skip-testing:BobPhoneTests/NopeTests"], "NopeTests"),
    (["-only-testing:NopeTarget/ActionReplyTests"], "NopeTarget"),
    (["-only-testing:BobPhoneTests/ActionReplyTests/testNope"], "testNope"),
    (["-only-testing:BobPhoneWidgetTests/ActionReplyTests"], "ActionReplyTests"),
])
def test_a_missing_class_method_or_target_is_refused(repo, extra, named):
    why = check.why_not(BASE + extra)
    assert why and named in why, why


@pytest.mark.parametrize("extra", [
    ["-only-testing:BobPhoneTests"],
    ["-only-testing:BobPhoneTests/ActionReplyTests"],
    ["-only-testing:BobPhoneTests/ActionReplyTests/testReply"],
    ["-only-testing:BobPhoneTests/ActionReplyTests/testReply()"],
    ["-only-testing:@listfile"],
])
def test_tests_that_are_there_or_unknowable_go_ahead(repo, extra):
    assert check.why_not(BASE + extra) is None


@pytest.mark.parametrize("destination, refused", [
    ("platform=iOS Simulator,name=iPhone 99", True),
    ("platform=iOS Simulator,id=ZZ-9", True),
    ("platform=iOS Simulator,name=iPhone Air,OS=latest", False),
    ("platform=iOS Simulator,id=AA-1", False),
    ("generic/platform=iOS Simulator", False),
    ("platform=macOS", False),
])
def test_a_phone_that_is_not_on_this_mac_is_refused(repo, destination, refused):
    command = BASE[:-1] + [destination]
    why = check.why_not(command)
    assert bool(why) is refused, why
    if refused:
        assert "iPhone 99" in why or "ZZ-9" in why


def test_an_unreadable_device_folder_is_unknown(repo, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "empty"))
    assert check.why_not(BASE[:-1] + ["platform=iOS Simulator,name=iPhone 99"]) is None


# --- only builds -------------------------------------------------------------------


@pytest.mark.parametrize("words, builds", [
    (["build"], True),
    (["build-for-testing"], True),
    (["clean", "build"], True),
    (["clean"], False),
    ([], False),
    (["test"], False),
    (["build", "test"], False),
    (["archive"], False),
    (["build", "-scheme", "test", "-destination", "x", "A=1"], True),
    (["build", "ActionReplyTests"], False),
])
def test_what_counts_as_only_a_build(repo, words, builds):
    assert check.only_builds(["xcodebuild", *words]) is builds


# --- class names to words ------------------------------------------------------------


def _classes(repo, *words):
    return subprocess.run([sys.executable, str(TOOL), "classes", "--ios", str(repo / "ios"),
                           *words], capture_output=True, text=True, timeout=30)


def test_class_names_become_only_testing_words(repo):
    done = _classes(repo, "ActionReplyTests", "BoardSearchTests/testFind",
                    "BobPhoneWidgetTests/WidgetTests")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "-only-testing:BobPhoneTests/ActionReplyTests",
        "-only-testing:BobPhoneTests/BoardSearchTests/testFind",
        "-only-testing:BobPhoneWidgetTests/WidgetTests"]


@pytest.mark.parametrize("word, close", [
    ("ActionReplyTest", "ActionReplyTests"),
    ("ActionReplyTests/testReplies", "testReply"),
    ("Nope/ActionReplyTests", "BobPhoneTests"),
])
def test_a_wrong_name_is_refused_with_the_closest_ones(repo, word, close):
    done = _classes(repo, word)
    assert done.returncode == 2 and done.stdout == "", done.stdout
    assert close in done.stderr, done.stderr


@pytest.mark.parametrize("word", ["A;rm -rf x", "$(id)", "A B", "-x", "A'"])
def test_a_hostile_word_is_refused_before_anything_is_built(repo, word):
    done = _classes(repo, "--", word) if word.startswith("-") else _classes(repo, word)
    assert done.returncode == 2 and done.stdout == ""


# --- the command line ----------------------------------------------------------------


def test_check_exits_0_or_77_with_the_sentence(repo, tmp_path):
    def run(*command):
        return subprocess.run([sys.executable, str(TOOL), "check", "--", *command],
                              capture_output=True, text=True, timeout=30)
    assert run(*BASE).returncode == 0
    done = run(*BASE, "-only-testing:BobPhoneTests/NopeTests")
    assert done.returncode == 77 and "NopeTests" in done.stdout


def test_the_tool_is_python_39_and_stdlib_only():
    source = TOOL.read_text(encoding="utf-8")
    tree = ast.parse(source, feature_version=(3, 9))
    imported = {a.name.split(".")[0] for n in ast.walk(tree)
                if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module.split(".")[0] for n in ast.walk(tree)
                 if isinstance(n, ast.ImportFrom) and n.module}
    assert imported <= set(sys.stdlib_module_names) | {"__future__"}
