"""The briefs that send a gate through `gate.sh`, and the one command each names.

Words only: what the helper does is `test_ship_gate.py`, which sleeps while the
helper is unchanged (`tests/tooling_tier.py`). These run every time.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / ".claude/skills/buildidea/gate.sh"
IMPLEMENTER = REPO / ".claude/agents/bc-implementer.md"
VERIFIER = REPO / ".claude/agents/bc-verifier.md"
IMPLEMENT = REPO / ".claude/skills/buildidea/references/implement.md"
ADAPTER = REPO / ".claude/skills/buildidea/SKILL.md"
COMMON = REPO / ".claude/skills/buildidea/references/common.md"
LOW_PRIORITY_SCRIPT = REPO / ".claude/skills/buildidea/low-priority.sh"
PYTEST_CANON = [".venv/bin/pytest", "-q", "-n", "8", "-p", "no:cacheprovider"]
SWIFT_CANON = ["sh", "-c", "swift build --build-tests && python3 ../tools/panel_tests.py"]
PHONE_SCRIPT = (
    'cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone '
    '-destination "platform=iOS Simulator,name={name}" -skipPackagePluginValidation '
    '-derivedDataPath "$SCRATCH/build/phone"'
)


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_the_gates_table_adds_no_cd_where_the_helper_moves():
    text = IMPLEMENTER.read_text(encoding="utf-8")
    rows = {}
    for name in ("pytest-targeted", "pytest-full", "swift", "compileall", "bundle"):
        (rows[name],) = [line for line in text.splitlines()
                         if line.startswith("| ") and f"(`{name}`)" in line.split("|")[1]]
    for name, row in rows.items():
        assert "`cd " not in row, name
    flat = _flat(IMPLEMENTER)
    assert ("the `pytest-*` gates, `compileall` and `bundle` in `host/`, the swift gates in "
            "`panel/`") in flat
    assert "cwd you are in" not in flat
    assert "Give `gate.sh run` those commands without their `cd`" in _flat(IMPLEMENT)


def test_implement_reads_the_plan_where_it_lives():
    text = _flat(IMPLEMENT)
    assert "never copied into" in text and "plans/" in text


def test_the_full_suite_runs_across_workers_everywhere_it_is_named():
    for path in (IMPLEMENTER, VERIFIER, IMPLEMENT, REPO / "CLAUDE.md"):
        text = _flat(path)
        assert ".venv/bin/pytest -q -n 8 -p no:cacheprovider" in text, path
        assert "tools/suite_lock.py" in text, f"{path}: the suite lock is not named"
        assert "-n auto" not in text, f"{path}: a worker per core is still asked for"
        assert ".venv/bin/pytest -q`" not in text, f"{path}: a single-process full suite is still named"
    ini = (REPO / "host/pytest.ini").read_text(encoding="utf-8")
    assert "timeout = 300" in ini and "-n" not in ini.split("timeout")[-1]
    dev = (REPO / "host/requirements-dev.txt").read_text(encoding="utf-8")
    assert "pytest-xdist" in dev and "pytest-timeout" in dev


@pytest.mark.parametrize("name", ["CLAUDE.md", "AGENTS.md", "GEMINI.md"])
def test_no_root_file_shows_the_whole_host_suite_in_one_process(name):
    """A review reads these for its commands; a whole run shown without
    workers is a fifteen-minute run somebody copies."""
    slow = [line for line in (REPO / name).read_text(encoding="utf-8").splitlines()
            if re.search(r"pytest\s+-q", line)
            and "tests/" not in line and "-n 8" not in line]
    assert not slow, slow


# The agents check a panel change with the debug build plus the panel's own
# tests; the release build (about nine minutes) stays in host/build.sh, which
# makes the installed app.
@pytest.mark.parametrize("path", [
    IMPLEMENTER, VERIFIER, IMPLEMENT, REPO / "AGENTS.md", REPO / "CLAUDE.md",
], ids=lambda p: p.name)
def test_the_panel_check_is_the_debug_build_everywhere_it_is_named(path):
    text = _flat(path)
    assert "swift build -c release" not in text, f"{path}: the release build is still the panel check"
    assert "swift build --build-tests" in text, f"{path}: the debug panel check is not named"


def test_the_two_implementer_banners_are_one_text_and_run_the_panel_tests():
    claude = REPO / ".claude/skills/buildidea/banners/implementer.txt"
    agents = REPO / ".agents/skills/buildidea/banners/implementer.txt"
    assert claude.read_bytes() == agents.read_bytes()
    text = claude.read_text(encoding="utf-8")
    assert "swift test" in text and "swift build -c release" not in text


def test_the_briefs_name_the_helper_and_the_three_classes():
    for path in (IMPLEMENTER, VERIFIER):
        text = _flat(path)
        assert "gate.sh classify" in text, path
        for word in ("PRE-EXISTING", "IN-FLIGHT", "YOURS", "red at clean HEAD"):
            assert word in text, (path, word)
    implementer = _flat(IMPLEMENTER)
    assert "gate.sh run" in implementer and "Never write a ledger row by hand" in implementer
    assert "IN-FLIGHT: <ids or \"none\">" in implementer
    assert "when that file exists" in implementer
    assert "one quoted argument" in implementer and "one quoted argument" in _flat(VERIFIER)
    assert "printf" not in implementer, "the inline ledger row is retired"
    verifier = _flat(VERIFIER)
    assert "A `YOURS` id is a FAIL" in verifier
    assert "you never run it for them" not in verifier
    assert "ios/BobPhone/" in verifier
    assert "docs/" in verifier
    assert ".codex/agents/" in verifier
    assert "do not run the subset first" in verifier
    assert "docs/" in implementer
    assert ".codex/agents/" in implementer
    common = _flat(COMMON)
    assert "still working?" in common
    assert "does **not** pre-read the subject documents" in common or "does not pre-read the subject documents" in common
    assert "gate.sh" in _flat(ADAPTER)
    assert "gate.sh snapshot" in _flat(COMMON)
    assert "gate.sh snapshot" in _flat(IMPLEMENT)
    assert "gate.sh venv" in _flat(COMMON)
    assert "not counted" in _flat(IMPLEMENTER)
    assert "one of three words" in _flat(IMPLEMENTER)
    assert "Never wave a bare red through" in _flat(VERIFIER)
    for path in (IMPLEMENTER, VERIFIER, IMPLEMENT, COMMON, ADAPTER):
        assert "flaky" not in _flat(path).lower(), path


def test_the_implement_reference_has_the_lane_and_one_copy_of_the_floors():
    text = _flat(IMPLEMENT)
    assert "### Phase 6.6: the lane" in text
    assert "LANE: fast" in text and "skip Phase 6.7, 6.8 and 6.9" in text
    assert "### Phases 6.7–6.9: one parallel panel" in text
    assert "gate.sh dispatch <n>" in text and "printf" not in text
    assert "grep -qE" not in text, "the review floors live in gate.sh, not inline"
    for name in ("INTEGRATION_PATHS", "SECURITY_PATHS", "SECURITY_CONTENT"):
        assert name in text, name
    gate = GATE.read_text(encoding="utf-8")
    assert "ios/BobPhone/|" not in gate, "the blanket phone match is retired"
    assert "ios/BobPhone/(Client|Pairing|Push|RelayTransport|RemoteAuth" in gate


def test_the_fix_loop_names_the_touched_run():
    """The fast tier left the briefs: a fix is checked by the failing ids and
    the touched run, and the last check comes after the reviews."""
    for path in (IMPLEMENTER, IMPLEMENT):
        text = _flat(path)
        assert "pytest-fast" not in text, path
        assert "pytest-touched" in text, path
        assert '-m "not slow"' not in text, path
    for path in (IMPLEMENTER, VERIFIER, IMPLEMENT):
        assert "pytest-touched" in _flat(path), path
    assert "AT THE FULL RUN" in _flat(VERIFIER)
    assert "pass: closing" in _flat(VERIFIER) and "pass: closing" in _flat(IMPLEMENT)
    implement = _flat(IMPLEMENT)
    assert "### Phase 6.10: the last check" in implement
    assert "gate.sh reuse pytest-full" in implement
    assert "gate.sh run pytest-full" in implement


def test_the_priority_policy_is_spelled_in_one_file():
    spelled = set()
    for root in (REPO / ".claude/skills/buildidea", REPO / ".claude/agents"):
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix in {".png", ".pyc"}:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if "nice -n" in text or "taskpolicy" in text:
                spelled.add(path)
    assert spelled == {LOW_PRIORITY_SCRIPT}


def test_the_verifier_runs_its_suites_through_the_helper():
    text = _flat(VERIFIER)
    # Low priority outside, the machine-wide suite lock inside: the wait and
    # the run both yield to the person's foreground.
    lock = "low-priority.sh python3 ../tools/suite_lock.py --"
    assert f"{lock} .venv/bin/pytest -q -n 8 -p no:cacheprovider" in text
    assert f"{lock} sh -c 'swift build --build-tests && python3 ../tools/panel_tests.py'" in text


def test_ci_runs_at_normal_priority():
    for path in (REPO / ".github/workflows").iterdir():
        text = path.read_text(encoding="utf-8")
        for word in ("nice", "taskpolicy", "low-priority"):
            assert word not in text, f"{path.name} names {word}"


def test_the_allow_list_names_the_helper_no_wider():
    allow = json.loads((REPO / ".claude/settings.json").read_text(encoding="utf-8"))["permissions"]["allow"]
    helper = "../.claude/skills/buildidea/low-priority.sh"
    for entry in (f"Bash(cd host && {helper} .venv/bin/pytest:*)",
                  f"Bash(cd panel && {helper} swift build:*)",
                  f"Bash(cd panel && {helper} swift test:*)",
                  f"Bash(cd host && {helper} python3 ../tools/suite_lock.py:*)",
                  f"Bash(cd panel && {helper} python3 ../tools/suite_lock.py:*)"):
        assert entry in allow, entry
    for entry in allow:
        assert not entry.startswith(("Bash(nice", "Bash(taskpolicy")), entry
        assert not entry.endswith("low-priority.sh:*)"), entry


def test_canonical_commands_match_every_brief():
    text = GATE.read_text(encoding="utf-8")
    canon_pytest = next(l.split("=", 1)[1].strip().strip("'\"") for l in text.splitlines() if l.startswith("CANON_PYTEST_FULL="))
    canon_swift = next(l.split("=", 1)[1].strip().strip("'\"") for l in text.splitlines() if l.startswith("CANON_SWIFT="))
    assert canon_pytest == " ".join(PYTEST_CANON)
    assert canon_swift == " ".join(SWIFT_CANON)
    for path in (IMPLEMENTER, VERIFIER, IMPLEMENT):
        flat = _flat(path)
        assert canon_pytest in flat, path
        assert SWIFT_CANON[2] in flat, path


def test_verifier_and_implementer_name_reuse():
    assert "gate.sh reuse" in _flat(VERIFIER)
    assert "gate.sh reuse" in _flat(IMPLEMENT)
    assert "independent by design" not in _flat(IMPLEMENTER)


def test_the_closing_run_is_named_in_the_full_run_phase():
    text = _flat(IMPLEMENT)
    section = text[text.index("### Phase 6.10: the last check"):text.index("## Gates")]
    assert "gate.sh run pytest-full <last dispatch> --closing" in section
    assert "--closing" not in _flat(IMPLEMENTER)


def test_the_canonical_phone_command_matches_the_builders_words():
    text = GATE.read_text(encoding="utf-8")
    canon = next(l.split("=", 1)[1].strip()[1:-1] for l in text.splitlines() if l.startswith("CANON_PHONE="))
    assert canon == "bash -c " + PHONE_SCRIPT.format(name="iPhone")
    for path in (IMPLEMENTER, IMPLEMENT):
        assert PHONE_SCRIPT.format(name="<an available iPhone>") in _flat(path), path


def test_the_builder_never_runs_a_whole_app_suite_of_its_own():
    rows = {line.split("|")[1].strip(): line for line in
            IMPLEMENTER.read_text(encoding="utf-8").splitlines() if line.startswith("| P")}
    for whole in ("Panel, whole (`swift`)", "Phone, whole (`phone`)"):
        assert "**never of your own**" in rows[whole], whole
    assert "gate.sh run swift-targeted" in rows["Panel, affected (`swift-targeted`)"]
    assert "gate.sh run phone-targeted" in rows["Phone, affected (`phone-targeted`)"]


def test_a_repair_after_the_full_run_starts_no_second_whole_suite():
    text = _flat(IMPLEMENT)
    section = text[text.index("### Phase 6.10: the last check"):text.index("## Gates")]
    for words in ("**On a `card/` branch no whole suite runs**", "nothing lands without it",
                  "gate.sh reuse pytest-touched", "each whole suite runs once", "run swift", "run phone",
                  "**No whole suite runs twice**", "`repaired: yes`"):
        assert words in section, words
    assert "`repaired: yes`" in _flat(VERIFIER)
    close = text[text.index("### Phase 7b"):]
    assert ("on a `card/` branch `gate.sh reuse pytest-touched`, elsewhere "
            "`gate.sh reuse pytest-full` still answers `REUSE`") in close


def test_every_checker_answers_before_the_one_repair():
    text = _flat(IMPLEMENT)
    verify = text[text.index("### Phase 6f: blind verify"):text.index("### Phase 6.6")]
    for words in ("**Every checker looks before anything is repaired.**",
                  "Wait for all of them", "**one repair**", "the `gaps` of one dispatch"):
        assert words in verify, words
    assert "every checker's findings in one numbered list" in _flat(IMPLEMENTER)
