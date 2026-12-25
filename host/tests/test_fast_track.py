"""The fast track's judge (`fast_track.py`, `docs/fast-track.md`): what is
small, case by case. Pure: no daemon, no board, no git."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from dark_army_daemon import fast_track as ft
from tests import guard_tier

REPO = Path(__file__).resolve().parents[2]
RULES = ft.load_rules(REPO)
NOW = 1_000_000.0

VIEW = "panel/Sources/BobPanel/ChatView.swift"
PHONE = "ios/BobPhone/ChatView.swift"
TEST = "host/tests/test_chat_look.py"


def lines(count, word="Text"):
    return tuple(f'{word}("row {n}")' for n in range(count))


def change(path=VIEW, added=1, removed=0, **kw):
    return ft.Change(path, added=lines(added), removed=lines(removed, "Old"),
                     **kw)


def judged(*changes, recent=(), rules=RULES, **kw):
    return ft.judge(list(changes), rules, list(recent), **kw)


def test_the_projects_own_map_is_readable():
    assert RULES is not None
    assert (RULES.max_files, RULES.max_product_lines,
            RULES.max_total_lines) == (5, 150, 500)


# -- the replay's recorded cards ---------------------------------------------

FITTING = [
    ("1ef380c2", [change(VIEW, 33), change("panel/Tests/BobPanelTests/A.swift",
                                          96)]),
    ("dcb14a8f", [change(PHONE, 84),
                  change("ios/BobPhoneTests/A.swift", 251)]),
    ("6c6e4a44", [change("host/tests/test_start_steps.py", 85)]),
]


@pytest.mark.parametrize("card, changes", FITTING, ids=[c for c, _ in FITTING])
def test_the_three_cards_that_fit_still_fit(card, changes):
    assert judged(*changes).ok, judged(*changes).words


NEAR_MISSES = [
    ("eefeffae", ["host/dark_army_daemon/daemon_board.py"]),
    ("b77b4aa0", ["panel/Sources/BobPanel/Tiles.swift", "docs/chief-agent.md"]),
    ("cea22215", [VIEW, "docs/context-board.md"]),
    ("21f10311", ["ios/BobPhone/BobPhoneApp.swift"]),
    ("dd2c7c9c", ["host/dark_army_daemon/inbox.py"]),
]


@pytest.mark.parametrize("card, paths", NEAR_MISSES,
                         ids=[c for c, _ in NEAR_MISSES])
def test_the_five_near_misses_are_refused_for_their_area(card, paths):
    verdict = judged(*[change(p) for p in paths])
    assert not verdict.ok and verdict.code == "area"


# -- the area -----------------------------------------------------------------

@pytest.mark.parametrize("path", [
    "host/dark_army_daemon/api_server.py", "host/setup.py",
    "relay/worker.js", "panel/Sources/BobPanel/Lifecycle.swift",
    "panel/Sources/BobPanel/BoardClient.swift",
    "ios/BobPhone/Pairing.swift", "ios/BobPhone/RelayTransport.swift",
    "ios/BobPhone/Client.swift", "CLAUDE.md", "AGENTS.md",
    "docs/agent-context.json", ".claude/settings.json",
    ".github/workflows/tests.yml", ".dark-army/merge-check.sh",
    "tools/landing_check.py", "host/tests/conftest.py", "ruff.toml",
    "panel/Package.swift", "host/requirements.txt",
    "ios/BobPhone/BobPhone.entitlements", "ios/BobPhone/Info.plist",
    "somewhere/new.swift", "host/tests/test_merge_card.py",
])
def test_a_path_outside_the_area_is_named_and_refused(path):
    for declared in (True, False):
        verdict = judged(change(path), declared=declared)
        assert not verdict.ok and verdict.code == "area"
        assert path in verdict.words


def test_declared_mode_judges_paths_only():
    assert judged(change(VIEW, 9_000), declared=True).ok
    assert not judged(declared=True).ok


def test_guard_set_tests_are_all_refused():
    """A guard test added later cannot be forgotten by the map."""
    names = guard_tier.REPO_WIDE | guard_tier.SAFETY
    allowed = [n for n in names
               if not ft.area_refusal("host/tests/" + n.split("::")[0], RULES)]
    assert allowed == []


def test_phone_files_on_the_connection_are_all_refused():
    """A phone file that sends, reads the network path or holds a key cannot
    be added later and forgotten by the map."""
    wire = re.compile(r"URLRequest|URLSession|NWPath|SecItem|SymmetricKey")
    found = [p.name for p in sorted((REPO / "ios/BobPhone").glob("*.swift"))
             if any(wire.search(line) for line in p.read_text().split("\n")
                    if not line.strip().startswith("//"))]
    assert "MailboxLine.swift" in found
    assert [n for n in [*found, "AwayRules.swift"]
            if not ft.area_refusal("ios/BobPhone/" + n, RULES)] == []


def test_map_cannot_widen_past_the_code():
    wide = ft.rules_from({"fast_track": {
        "allow": ["*"], "never": [],
        "limits": {"files": 50, "product_lines": 9_000, "total_lines": 9_000}}})
    assert (wide.max_files, wide.max_product_lines, wide.max_total_lines) \
        == (5, 150, 500)
    for path in ("tools/x.py", "docs/agent-context.json", "Claude.md",
                 ".Claude/agents/a.md", "a/../b.swift"):
        assert not judged(change(path), rules=wide, declared=True).ok


def test_the_maps_limits_may_only_lower():
    low = ft.rules_from({"fast_track": {
        "allow": ["*"], "never": [], "limits": {"product_lines": 3}}})
    assert low.max_product_lines == 3
    assert not judged(change(VIEW, 4), rules=low).ok


@pytest.mark.parametrize("body", [
    None, "{", "[]", "{}", '{"fast_track": []}',
    '{"fast_track": {"allow": "x", "never": []}}',
    '{"fast_track": {"allow": [], "never": [1]}}',
    '{"fast_track": {"allow": [], "never": [], "limits": []}}',
    '{"fast_track": {"allow": [], "never": [], "limits": {"files": "5"}}}',
])
def test_a_missing_or_damaged_map_refuses(tmp_path, body):
    if body is not None:
        (tmp_path / "docs").mkdir()
        (tmp_path / ft.MAP_REL).write_text(body)
    rules = ft.load_rules(tmp_path)
    assert rules is None
    assert not judged(change(), rules=rules).ok


def test_an_unread_or_empty_diff_refuses():
    assert not ft.judge(None, RULES).ok
    assert not ft.judge([], RULES).ok


# -- the limits ----------------------------------------------------------------

def many(count):
    return [change(f"panel/Sources/BobPanel/V{n}View.swift") for n in
            range(count)]


def test_five_product_files_fit_and_six_do_not():
    assert judged(*many(5)).ok
    assert judged(*many(6)).code == "size"


def test_one_hundred_and_fifty_product_lines_fit_and_one_more_does_not():
    assert judged(change(VIEW, 100, 50)).ok
    assert judged(change(VIEW, 100, 51)).code == "size"


def test_five_hundred_lines_fit_and_one_more_does_not():
    assert judged(change(TEST, 500)).ok
    assert judged(change(TEST, 501)).code == "size"


def recent(n=1, files=(VIEW,), product=100, total=100):
    return [{"files": list(files), "product_lines": product,
             "total_lines": total} for _ in range(n)]


def test_fast_changes_to_the_same_file_today_are_added_up():
    assert judged(change(VIEW, 50), recent=recent()).ok
    assert judged(change(VIEW, 51), recent=recent()).code == "size"


def test_a_change_to_other_files_is_not_added():
    other = recent(files=(PHONE,))
    assert judged(change(VIEW, 150), recent=other).ok


def test_the_recorded_day_is_the_last_twenty_four_hours():
    def rec(cid, at, root="/r"):
        return {"card": cid, "root": root, "landed_at": at}

    records = {c["card"]: c for c in (
        rec("new", NOW - 10), rec("old", NOW - ft.DAY_SECONDS - 1),
        rec("elsewhere", NOW - 10, "/other"), rec("open", 0))}
    assert [r["card"] for r in ft.recent_of(records, "/r", NOW)] == ["new"]


def test_six_fast_commits_a_day_are_the_most():
    assert judged(change(), recent=recent(5, files=(PHONE,))).ok
    verdict = judged(change(), recent=recent(6, files=(PHONE,)))
    assert verdict.code == "daily_cap"


def test_the_figures_count_product_and_total_lines():
    figures = judged(change(VIEW, 3, 2), change(TEST, 7)).figures
    assert (figures["files"], figures["product_lines"],
            figures["total_lines"]) == (1, 5, 12)


# -- the final refusals --------------------------------------------------------

@pytest.mark.parametrize("kw", [
    {"status": "D", "new_mode": "000000"}, {"status": "T"}, {"status": "R"},
    {"binary": True}, {"new_mode": "120000"}, {"new_mode": "100755"},
    {"status": "A", "old_mode": "000000", "new_mode": "100755"},
])
def test_a_deleted_binary_linked_or_mode_changed_file_is_refused(kw):
    assert judged(change(VIEW, **kw)).code == "file_kind"


def test_a_new_plain_file_fits():
    assert judged(change(VIEW, status="A", old_mode="000000")).ok


@pytest.mark.parametrize("removed, added", [
    (("def test_a():", "    assert x"), ("    assert x",)),
    (("    assert x", "    assert y"), ("    assert x",)),
    ((), ("@pytest.mark.skip",)),
    ((), ("    pytest.xfail('later')",)),
    ((), ("        throw XCTSkip()",)),
    (("    self.assertEqual(a, b)",), ("    pass",)),
])
def test_a_weakened_test_is_refused(removed, added):
    verdict = judged(ft.Change(TEST, added=added, removed=removed))
    assert verdict.code == "tests_weakened"


def test_a_renamed_assertion_line_is_not_a_weakening():
    assert judged(ft.Change(TEST, added=("    assert a == 2",),
                            removed=("    assert a == 1",))).ok


@pytest.mark.parametrize("line", [
    "UserDefaults.standard.set(1)", "client.stopSession(id)",
    "store.delete(card)", "self.onTap(); send(message)",
    "URLSession.shared.data(from: url)", 'let h = "X-Bob-Token"',
    "REMOTE_ACTIONS", "try FileManager.default.removeItem(at: url)",
])
def test_a_risky_word_on_a_product_line_is_refused(line):
    assert judged(ft.Change(VIEW, added=(line,))).code == "words"
    assert judged(ft.Change(VIEW, removed=(line,))).code == "words"


def test_a_risky_word_in_a_test_or_a_doc_is_not_a_product_line():
    assert judged(ft.Change(TEST, added=("    store.delete(card)",))).ok
    assert judged(ft.Change("docs/design-system.md",
                            added=("delete_card(card)",))).ok


def test_a_security_word_refuses_a_test_or_a_doc_as_gate_sh_would():
    for path in (TEST, "docs/design-system.md"):
        verdict = judged(ft.Change(path, added=("REMOTE_ACTIONS = ()",)))
        assert verdict.code == "words", path


def test_the_word_patterns_are_gate_shs_own():
    """gate.sh builds each pattern from `'literal'` and `"$NAME"` parts; read
    them the way the shell would."""
    names = ("INTEGRATION_CONTENT", "SENDING_HELPERS", "SENDING_CALLS",
             "SECURITY_CONTENT")
    values: dict = {}
    source = (REPO / ".claude/skills/buildidea/gate.sh").read_text()
    for line in source.splitlines():
        name, eq, rest = line.partition("=")
        if not eq or name not in names:
            continue
        parts = re.findall(r"'([^']*)'|\"\$([A-Z_]+)\"", rest)
        values[name] = "".join(values[ref] if ref else text
                               for text, ref in parts)
    for name in names:
        assert values[name] == getattr(ft, name), name


# -- reading git ---------------------------------------------------------------

def test_a_raw_diff_reads_status_and_modes():
    data = b":100644 100755 aaa bbb M\0a.swift\0:000000 100644 0 b A\0b c\0"
    assert ft.parse_raw_z(data) == [("a.swift", "M", "100644", "100755"),
                                    ("b c", "A", "000000", "100644")]


@pytest.mark.parametrize("data", [b"junk\0a\0", b":100644 M\0", b"\0"])
def test_a_raw_diff_that_cannot_be_read_whole_is_none(data):
    assert ft.parse_raw_z(data) is None


def test_a_patch_reads_its_changed_lines_and_no_headers():
    patch = (b"diff --git a/a b/a\nindex 1..2 100644\n--- a/a\n+++ b/a\n"
             b"@@ -1 +1 @@\n-old\n+new\n--- still a removed line\n")
    assert ft.parse_patch(patch) == (False, ("new",),
                                     ("old", "-- still a removed line"))


def test_a_binary_patch_says_so():
    patch = b"diff --git a/a b/a\nBinary files a/a and b/a differ\n"
    assert ft.parse_patch(patch)[0] is True


# -- the record ----------------------------------------------------------------

def test_a_missing_or_damaged_record_reads_as_empty():
    for data in (None, [], "x", {"tracks": "x"}, {}):
        assert ft.read_records(data) == {}


def test_unknown_keys_and_stages_are_tolerated():
    data = {"tracks": [
        {"card": "a", "stage": "landed", "newer": 1, "attempts": "two"},
        {"card": "b", "stage": "teleporting"}, {"stage": "landed"}, 7]}
    records = ft.read_records(data)
    assert list(records) == ["a"]
    assert records["a"]["attempts"] == 0 and "newer" not in records["a"]


def test_the_record_keeps_the_newest_and_never_drops_an_open_run():
    records = {str(n): {"card": str(n), "stage": "landed", "created": n}
               for n in range(ft.MAX_RECORDS + 5)}
    records["open"] = {"card": "open", "stage": "working", "created": 0}
    kept = [r["card"] for r in ft.dump_records(records)["tracks"]]
    assert len(kept) == ft.MAX_RECORDS and "open" in kept and "0" not in kept
    json.dumps(kept)


def _gate_pattern(name):
    source = (REPO / ".claude/skills/buildidea/gate.sh").read_text()
    for line in source.splitlines():
        if line.startswith(name + "='"):
            return re.compile(line.split("'")[1])
    raise AssertionError(name)


def test_every_file_the_ship_gate_calls_security_or_integration_is_refused():
    tracked = []
    for top in ("host", "panel", "ios"):
        for folder, dirs, files in os.walk(REPO / top):
            dirs[:] = [d for d in dirs if not d.startswith(".")
                       and d not in ("build", "dist", "__pycache__")]
            tracked += [os.path.relpath(os.path.join(folder, name), REPO)
                        for name in files]
    rules = ft.load_rules(REPO)
    patterns = [_gate_pattern("SECURITY_PATHS"),
                _gate_pattern("INTEGRATION_PATHS")]
    hits = [f for f in tracked if any(p.search(f) for p in patterns)]
    assert len(hits) > 20
    assert [f for f in hits if not ft.area_refusal(f, rules)] == []


@pytest.mark.parametrize("path", [
    "ios/BobPhoneWidget/BobPhoneWidget.swift",
    "ios/BobPhoneWidgetTests/NewWidgetTests.swift",
    "ios/BobPhone/SRP.swift", "ios/BobPhone/BigUInt.swift",
    "ios/BobPhone/IntentWrite.swift", "ios/BobPhone/Receipts.swift",
    "ios/BobPhone/AnthropicPrepare.swift",
    "ios/BobPhone/TerminalStream.swift",
    "panel/Sources/BobPanel/TerminalStream.swift",
    "panel/Sources/BobPanel/StdinCommands.swift",
    "panel/Sources/BobPanel/main.swift",
    "panel/Sources/BobPanel/SettingsActions.swift",
    "panel/Sources/BobPanel/SettingsOpenWatcher.swift",
    "ios/BobPhoneTests/SRPTests.swift",
    "ios/BobPhoneTests/SealedEnvelopeTests.swift",
    "ios/BobPhoneTests/RelayPassTests.swift",
    "ios/BobPhoneTests/RelaySocketTests.swift",
    "panel/Tests/BobPanelTests/SettingsPressWatcherTests.swift",
    "panel/Tests/BobPanelTests/DeskTokenTests.swift",
    "host/tests/test_setting_asks.py", "host/tests/test_channel.py",
    "host/tests/test_event_log.py",
    "panel/Sources/BobPanel/SettingsSections.swift",
    "panel/Sources/BobPanel/SettingsInventoryPublisher.swift",
    "ios/BobPhone/BackgroundGrace.swift",
    "ios/BobPhoneTests/BackgroundGraceTests.swift",
    "panel/Tests/BobPanelTests/SettingsSectionsTests.swift",
    "panel/Tests/BobPanelTests/SettingProposalTests.swift",
])
def test_keys_tokens_the_sealed_link_and_their_pins_take_the_full_route(path):
    assert ft.area_refusal(path, ft.load_rules(REPO))
