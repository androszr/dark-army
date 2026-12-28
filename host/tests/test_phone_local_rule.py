"""The phone's simulator tests run on this Mac only for an `ios/` change.

The rule is `gate.sh phone` (`PHONE_PATHS`); these pins keep it honest without
spawning anything: CI's filter never covers less than the local rule, the phone
project reads nothing outside `ios/`, and no instruction names `xcodebuild`
without the question (`docs/machine-load.md`, *The phone's simulator tests*).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / ".claude/skills/buildidea/gate.sh"
TESTS_YML = REPO / ".github/workflows/tests.yml"
PBXPROJ = REPO / "ios/BobPhone.xcodeproj/project.pbxproj"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _local_pattern() -> str:
    found = re.search(r"^PHONE_PATHS='([^']+)'", _text(GATE), re.M)
    assert found, "gate.sh lost PHONE_PATHS"
    return found.group(1)


def test_ci_runs_the_phone_for_every_path_the_local_rule_does():
    ci = re.search(r"grep -E '([^']*ios/[^']*)'", _text(TESTS_YML))
    assert ci, "tests.yml's changes job lost its phone filter"
    ci_alternatives = set(ci.group(1).split("|"))
    for alternative in _local_pattern().split("|"):
        assert alternative in ci_alternatives, alternative


def test_the_phone_project_reads_nothing_outside_ios():
    stray = [
        line.strip() for line in _text(PBXPROJ).splitlines()
        if "../" in line and "@executable_path/" not in line
    ]
    assert stray == []


def _instruction_files() -> list[Path]:
    files: list[Path] = []
    for pattern in (".claude/agents/*.md", ".claude/leads/*.md",
                    ".claude/skills/buildidea/**/*.md"):
        files += sorted(REPO.glob(pattern))
    files += [REPO / "docs/context-development.md", REPO / "docs/machine-load.md",
              REPO / "CONTRIBUTING.md"]
    return files


def test_every_instruction_that_names_xcodebuild_names_the_gate():
    bad = []
    for path in _instruction_files():
        text = _text(path)
        if "xcodebuild" not in text:
            continue
        if path.name == "CONTRIBUTING.md":
            ok = "under `ios/`" in text
        elif path.name == "bc-planner.md":
            ok = "gate.sh phone" in text or "`ios/`" in text
        else:
            ok = "gate.sh phone" in text
        if not ok:
            bad.append(str(path.relative_to(REPO)))
    assert bad == []


def test_the_lead_checklist_no_longer_asks_for_an_unconditional_simulator():
    pocket = _text(REPO / ".claude/leads/pocket.md")
    assert "gate.sh phone" in pocket
    assert "simulator checks" not in pocket


def test_the_briefs_ask_before_they_run():
    assert "gate.sh phone && " in _text(REPO / ".claude/agents/bc-implementer.md")
    # The checker asks with --final: a plain ask answers `later` after a green
    # run and the chain would never reach `reuse`.
    assert "gate.sh phone --final && " in _text(REPO / ".claude/agents/bc-verifier.md")


def test_every_phone_command_is_addressed_by_name_never_id():
    for rel in (".claude/agents/bc-implementer.md", ".claude/agents/bc-verifier.md",
                ".claude/skills/buildidea/references/implement.md"):
        assert "never `id=`" in _text(REPO / rel), rel


def test_the_briefs_name_the_reuse_and_the_lock():
    implementer = " ".join(_text(REPO / ".claude/agents/bc-implementer.md").split())
    verifier = " ".join(_text(REPO / ".claude/agents/bc-verifier.md").split())
    for text in (implementer, verifier):
        assert "gate.sh reuse phone" in text
        assert "suite lock" in text
    assert "python3 tools/suite_lock.py --label phone -- " in verifier


#: The rows that keep the person's keys and secret files, by their exact text.
PROTECTED_ROWS = tuple(
    "Read(~/%s/%s)" % (folder, name)
    for folder in (".dark-army", ".bob-companion")
    for name in ("api-token", "relay.json", "devices.json", "grok-bot.json",
                 "grok-bot.secrets", "grok-bot-mcp-token", "offsite.env",
                 "router-settings.json", "analytics.json")
) + (
    "Read(**/.dark-army/key)",
    "Read(**/.bob-companion/key)",
    "Bash(cat ~/.dark-army/relay.json*)",
    "Bash(cat ~/.dark-army/devices.json*)",
    "Bash(cat ~/.dark-army/grok-bot*)",
    "Bash(cat .dark-army/key*)",
    "Edit(**/.dark-army/worktree-setup.sh)",
    "Edit(**/.dark-army/worktree-copy.txt)",
)


def _settings() -> dict:
    return json.loads(_text(REPO / ".claude/settings.json"))


def test_direct_simulator_commands_are_refused_in_this_project():
    settings = _settings()
    deny = settings["permissions"]["deny"]
    # A direct test is the hook's to refuse; a row read as a ban on the queue.
    for row in ("Bash(xcodebuild test:*)",
                "Bash(xcodebuild test-without-building:*)"):
        assert row not in deny, row
    for row in ("Bash(xcrun simctl shutdown:*)", "Bash(xcrun simctl create:*)"):
        assert row in deny, row
    hooks = [hook for group in settings["hooks"]["PreToolUse"]
             if group.get("matcher") == "Bash" for hook in group["hooks"]]
    assert any("tools/phone_test_guard.py" in hook["command"] for hook in hooks)
    # Builds and releases need the tool itself.
    assert "Bash(xcodebuild:*)" not in deny


def test_the_queue_route_opened_nothing_wider():
    permissions = _settings()["permissions"]
    for row in PROTECTED_ROWS:
        assert row in permissions["deny"], row
    for row in permissions["allow"]:
        assert not row.startswith(("Bash(xcodebuild", "Bash(bash:", "Bash(sh:")), row
        assert row != "Bash(*)"
    assert "defaultMode" not in json.dumps(_settings())


def test_the_instructions_say_the_queue_needs_no_approval():
    for rel in ("CLAUDE.md", "docs/machine-load.md"):
        assert "no approval" in " ".join(_text(REPO / rel).split()), rel


def test_no_brief_tells_an_agent_to_test_outside_the_helper():
    command = re.compile(r"xcodebuild test(?:-without-building)? -")
    for path in _instruction_files():
        if path.name == "CONTRIBUTING.md":      # a person's commands, not an agent's
            continue
        for line in _text(path).splitlines():
            for found in command.finditer(line):
                before = line[:found.start()]
                assert "gate.sh run phone" in before or "gate.sh simulator --" in before, (
                    f"{path.relative_to(REPO)}: {line[:200]}")


def test_the_phone_instructions_ask_the_helper_which_iphone():
    for rel in (".claude/agents/bc-implementer.md", ".claude/agents/bc-verifier.md",
                ".claude/skills/buildidea/references/implement.md"):
        text = _text(REPO / rel)
        assert "gate.sh simulator-pick" in text, rel
        assert "bootstatus" not in text, rel


def test_phone_tests_run_first_and_no_build_stands_in_for_them():
    def folded(rel):
        return " ".join(_text(REPO / rel).split())

    implementer = folded(".claude/agents/bc-implementer.md")
    assert "in dispatch 1 as soon as the targeted tests are green" in implementer
    assert "never an app build in their place" in implementer
    verifier = folded(".claude/agents/bc-verifier.md")
    assert "build once, at the closing pass" in verifier
    assert "Never run `build-for-testing` in place of phone tests" in verifier
    route = folded(".claude/skills/buildidea/references/implement.md")
    assert "**Phone tests before any checker.** Run `gate.sh phone --ran` first." in route
