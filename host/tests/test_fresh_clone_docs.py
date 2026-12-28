"""What a newcomer reads before running anything (README, CONTRIBUTING and
the reference page) says what a fresh clone needs and what a first run writes.

A release is published, so the download comes first and building second."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _section(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin:text.index(end, begin + len(start))]


def _readme_quick_start() -> str:
    return _section((ROOT / "README.md").read_text(), "## Quick start",
                    "## A day with Dark Army")


def _running_it() -> str:
    text = (ROOT / "CONTRIBUTING.md").read_text()
    start = text.index("## Running it")
    nxt = text.find("\n## ", start + 5)
    return text[start:nxt if nxt != -1 else None]


def test_readme_downloads_first_and_builds_second():
    section = " ".join(_readme_quick_start().split())
    assert section.index("releases/latest/download/dark-army-macos-arm64.zip") \
        < section.index("git clone")
    assert section.index("Move to Trash") < section.index("Open Anyway")
    assert "xcode-select --install" in section
    assert "code.claude.com/docs/en/setup" in section


def test_readme_says_which_python_and_how_long():
    section = _readme_quick_start()
    for needle in ("brew install python@3.12", "python3.12 -m venv",
                   "Xcode 27", "20 minutes"):
        assert needle in section, needle


def test_readme_names_what_a_first_run_writes():
    section = _readme_quick_start()
    assert "~/.codex/hooks.json" in section
    assert "~/.grok/hooks/dark-army.json" in section


def test_contributing_names_what_a_source_launch_writes():
    section = _running_it()
    for needle in ("~/.claude/settings.json", "~/.codex/hooks.json",
                   "~/.grok/hooks/dark-army.json", "LaunchAgents",
                   "first_run_walkthrough.py"):
        assert needle in section, needle


def test_contributing_runs_the_projects_own_ruff_and_names_fork_actions():
    text = (ROOT / "CONTRIBUTING.md").read_text()
    assert ".venv/bin/ruff check ." in text
    assert "enable Actions" in text


def test_reference_says_the_hook_files_are_written_whether_or_not():
    text = " ".join((ROOT / "docs" / "reference.md").read_text().split())
    assert "whether or not those assistants are installed" in text


def test_readme_does_not_claim_the_first_run_writes_nothing_else():
    section = " ".join(_readme_quick_start().split())
    assert "nothing else outside" not in section
    assert "mcp add" in section and "board server" in section
    assert "~/Library/Logs/DarkArmy" in section


def test_contributing_names_the_board_server_registrations_and_the_log():
    section = " ".join(_running_it().split())
    assert "mcp add" in section and "board server" in section
    assert "dark-army-board" in section
    assert "Logs/DarkArmy" in section


def test_readme_uninstall_does_not_condition_the_mcp_removal_on_a_choice():
    text = (ROOT / "README.md").read_text()
    assert "only if you turned the channel on" not in text


def test_readme_uninstall_cleans_grok_and_codex_files_unconditionally():
    text = (ROOT / "README.md").read_text()
    uninstall = " ".join(text[text.index("## Uninstall"):].split())
    assert "If you used Grok" not in uninstall
    assert "If you used Codex" not in uninstall
    assert "even if you never installed Grok or Codex" in " ".join(uninstall.split())
    # Nothing is lost on the way: the person's status line is read before the
    # state folder goes, and both board server names come off.
    assert uninstall.index("statusline-chain") < uninstall.index("rm -rf ~/.dark-army")
    assert uninstall.index("dark-army-notify") < uninstall.index("rm -rf ~/.dark-army")
    assert uninstall.index("Stop everything") < uninstall.index("rm -rf")
    assert "mcp remove -s user bob" in uninstall
