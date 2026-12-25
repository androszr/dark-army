"""Pins over the phone's Accounts page (plans/2026-12-13-account-switch-handoff.md).

`ios/` is compiled by Xcode's own tests (`AccountsRulesTests`); this lint over
the Swift source holds the rules a compiler cannot: the tile is lit by
`AccountsScreen.published`, the three verbs are posted, the section is read
tolerantly, and no folder, config path or email word appears in the phone's
account files."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
FILES = ("AccountsModels.swift", "AccountsRules.swift", "AccountsView.swift")


def _read(name: str) -> str:
    path = PHONE / name
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def test_the_three_files_exist_and_are_registered_in_the_project():
    project = (ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()
    for name in FILES + ("AccountsRulesTests.swift",):
        assert name in project, name
    for name in FILES:
        # Both a file reference and a build file: the app target compiles it.
        assert len(re.findall(re.escape(name), project)) >= 4, name


def test_no_folder_config_or_email_word_reaches_the_phones_account_files():
    for name in FILES:
        # Code, not the comments that say what the code never does.
        text = "\n".join(line for line in _read(name).splitlines()
                         if not line.lstrip().startswith("//"))
        for banned in ("config_dir", "configDir", "folder", "/.claude",
                       "CLAUDE_CONFIG_DIR", "email", "managed"):
            assert banned not in text, f"{name}: {banned}"


def test_the_accounts_are_lit_by_the_published_rule_on_your_mac():
    menu = _read("MenuView.swift")
    page = _read("YourMacView.swift")
    assert "AccountsScreen.listed(client.snapshot.accounts)" in page
    assert "AccountsScreen.published(section)" in _read("AccountsView.swift")
    assert "accounts: Bool = false" in menu
    assert re.search(r"case usage, [^\n]*autopilot, accounts\n", menu)
    assert 'case .accounts: return "Accounts"' in menu
    assert 'symbol' in menu and '"person.2.circle"' in menu
    assert "AccountsCard(client: client)" in page
    assert "AccountDials(client: client)" in page


def test_the_page_posts_the_three_verbs_and_holds_the_value_until_a_snapshot():
    view = _read("AccountsView.swift")
    for const in ("setLaunchAccountChoice", "setAccountThresholds",
                  "setAccountHandoff"):
        assert f"PhoneActions.{const}" in view, const
    assert "beginSettlingPreference" in view
    assert "settlingPreferences" in view
    actions = _read("Actions.swift")
    for wire in ("set_launch_account_choice", "set_account_thresholds",
                 "set_account_handoff"):
        assert f'"{wire}"' in actions, wire
    client = _read("Client.swift")
    for key in ("accountsChoiceKey", "accountsFiveKey", "accountsSevenKey",
                "accountsHandoffKey"):
        assert key in client, key


def test_the_chips_come_from_the_macs_lists_and_never_a_literal_set():
    rules = _read("AccountsRules.swift")
    view = _read("AccountsView.swift")
    assert "section.fiveHourChoices" in rules and "section.sevenDayChoices" in rules
    assert not re.search(r"\[\s*80\s*,\s*85", view + rules)
    assert not re.search(r"\[\s*90\s*,\s*93", view + rules)


def test_the_section_decodes_through_the_tolerant_helpers():
    models = _read("AccountsModels.swift")
    assert "c.value(" in models and "c.maybe(" in models
    assert "FlagLossy<AccountTile>" in models
    assert "try c.decode(" not in models
    snapshot = _read("Models.swift")
    assert "accounts = c.value(.accounts, AccountsSection())" in snapshot
    assert "case .accounts: accounts = held.accounts" in snapshot


def test_the_hand_off_sentence_is_drawn_verbatim_under_the_origin_line():
    detail = _read("AgentDetailView.swift")
    assert "agent.handoffLine" in detail
    assert detail.index("agent.originLine") < detail.index("agent.handoffLine")
    assert 'case handoffLine = "handoff_line"' in _read("Models.swift")


def test_the_page_never_clips_prose_or_hides_a_press_target():
    view = _read("AccountsView.swift")
    assert "lineLimit" not in view and "truncationMode" not in view
    assert "minHeight: Look.Size.row" in view
    assert "minHeight: Look.Size.target" in view
    assert "LookCard {" in view


def test_every_new_verb_has_a_receipt_label():
    receipts = _read("Receipts.swift")
    for const in ("setLaunchAccountChoice", "setAccountThresholds",
                  "setAccountHandoff"):
        assert f"PhoneActions.{const}" in receipts, const
