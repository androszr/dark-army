"""Where build output goes rides every carrier an agent reads.

Agents left build copies in temporary folders nothing cleans (about 17 GB on
5 Dec 2026). The rule — keep DerivedData, `--scratch-path` and project copies
in a folder named build inside the session's own scratch folder, never bare
/tmp — is said by the hook's standing hint (Claude), Grok's rules file, the
agent pack's `AGENTS.md` (every project the pack keeps in step) and this
repository's `CLAUDE.md`; the `/buildidea` close-out empties that folder, and
its two copies stay byte-equal.
"""
import filecmp
from pathlib import Path

from dark_army_menubar.hooks import GROK_RULES_TEXT, NOTIFY_SCRIPT

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "host" / "dark_army_menubar" / "agent_pack" / "template"
KEY = "folder named build"


def _section(text: str, heading: str) -> str:
    """The body under `heading` up to the next `## ` heading."""
    start = text.index(heading) + len(heading)
    rest = text[start:]
    end = rest.find("\n## ")
    return rest if end < 0 else rest[:end]


def test_the_hook_hint_says_it():
    ns = {"__name__": "dark_army_notify_under_test"}
    exec(compile(NOTIFY_SCRIPT, "dark-army-notify", "exec"), ns)
    hint = ns["BUILD_SCRATCH_HINT"]
    assert KEY in hint
    assert "/tmp" in hint


def test_grok_rules_say_it_under_build_output():
    body = _section(GROK_RULES_TEXT, "## Build output\n")
    assert KEY in body
    assert "/tmp" in body


def test_the_pack_agents_file_says_it_under_build_output():
    text = (TEMPLATE / "AGENTS.md").read_text(encoding="utf-8")
    assert text.count("\n## Build output\n") == 1
    body = _section(text, "## Build output\n")
    assert "`build`" in body and "folder named" in body
    assert "$SCRATCH/build" in body
    assert text.index("## Where to search") < text.index("## Build output")


def test_this_repositorys_claude_md_says_it():
    text = (REPO / "CLAUDE.md").read_text(encoding="utf-8")
    assert "$SCRATCH/build" in text
    assert "where build\n  output goes, never `/tmp`" in text


def test_the_two_close_out_copies_are_byte_equal():
    own = REPO / ".claude" / "skills" / "buildidea" / "close-out.sh"
    twin = TEMPLATE / ".claude" / "skills" / "buildidea" / "close-out.sh"
    assert filecmp.cmp(own, twin, shallow=False)
    assert 'os.path.join(scratch, "build")' in own.read_text(encoding="utf-8")
