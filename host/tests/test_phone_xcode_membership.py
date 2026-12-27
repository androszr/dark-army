# host/tests/test_phone_xcode_membership.py
"""Every iOS Swift file on disk is a member of the right Xcode target.

AgentReportView.swift fell out of the BobPhone target on 2026-09-10 and
the phone's other checks stayed green, because they read files from disk.
A comment-string check would miss the ten uncommented one-line
PBXBuildFile entries the test targets use, so this module walks the
project records instead.
"""
from __future__ import annotations

import re

from tests.xcode_project import (  # noqa: F401  (the parser, moved)
    EXPECTED_TARGET_NAMES, INTENTIONALLY_UNBUILT, IOS, PBXPROJ,
    REQUIRED_TARGETS, ROOT, member_problems, membership_problems,
    parse_objects, sources_by_target, swift_files_on_disk)


_REAL_TEXT = PBXPROJ.read_text()
_REAL_DISK = swift_files_on_disk()


def _drop_build_file(text: str, filename: str) -> str:
    """Remove *filename*'s PBXBuildFile object and its Sources-phase entry."""
    build_id = None
    for line in text.splitlines():
        if filename in line and "PBXBuildFile" in line:
            match = re.match(r"[ \t]*([0-9A-Za-z]+)\b", line)
            assert match is not None, filename
            build_id = match.group(1)
            break
    assert build_id is not None, filename
    kept: list[str] = []
    for line in text.splitlines(keepends=True):
        token = re.match(r"[ \t]*([0-9A-Za-z]+)\b", line)
        if token is not None and token.group(1) == build_id:
            continue
        kept.append(line)
    return "".join(kept)


def test_parser_finds_every_target_and_todays_shape():
    sources = sources_by_target(_REAL_TEXT)
    assert set(sources) == EXPECTED_TARGET_NAMES
    assert "Shared/FleetSummary.swift" in sources["BobPhone"]
    assert "Shared/FleetSummary.swift" in sources["BobPhoneWidget"]
    assert "BobPhoneTests/ActionReplyTests.swift" in sources["BobPhoneTests"]
    assert (
        "BobPhoneWidgetTests/WidgetTileTests.swift"
        in sources["BobPhoneWidgetTests"]
    )
    assert "BobPhone/AgentReportView.swift" in sources["BobPhone"]


def test_the_light_mode_test_files_are_built():
    sources = sources_by_target(_REAL_TEXT)
    for name in ("ThemeLightTests.swift", "OldPartsPicturesTests.swift"):
        assert f"BobPhoneTests/{name}" in sources["BobPhoneTests"], name


def test_a_file_dropped_from_the_project_is_reported():
    mutated = _drop_build_file(_REAL_TEXT, "AgentReportView.swift")
    assert membership_problems(mutated, _REAL_DISK) == [
        "BobPhone/AgentReportView.swift is not in target BobPhone",
    ]


def test_a_file_deleted_from_disk_is_reported():
    disk = _REAL_DISK - {"BobPhone/AgentReportView.swift"}
    assert membership_problems(_REAL_TEXT, disk) == [
        "BobPhone names BobPhone/AgentReportView.swift which is not on disk",
    ]


def test_a_stale_exception_is_reported():
    assert membership_problems(
        _REAL_TEXT, _REAL_DISK, unbuilt=frozenset({"BobPhone/Gone.swift"}),
    ) == [
        "INTENTIONALLY_UNBUILT names BobPhone/Gone.swift which is not on disk",
    ]


def test_an_exception_silences_only_its_own_file():
    mutated = _drop_build_file(_REAL_TEXT, "AgentReportView.swift")
    assert membership_problems(
        mutated,
        _REAL_DISK,
        unbuilt=frozenset({"BobPhone/AgentReportView.swift"}),
    ) == []


def test_a_project_with_no_targets_does_not_pass():
    problems = membership_problems("// objects = {}", _REAL_DISK)
    assert problems[:4] == [
        "missing target BobPhone",
        "missing target BobPhoneNotification",
        "missing target BobPhoneTests",
        "missing target BobPhoneWidget",
    ]


def test_every_phone_swift_file_is_in_its_target():
    problems = membership_problems(PBXPROJ.read_text(), swift_files_on_disk())
    assert problems == [], problems


def test_todays_counts_are_the_disk_counts():
    files = swift_files_on_disk()
    for folder in REQUIRED_TARGETS:
        present = [p for p in files if p.split("/", 1)[0] == folder]
        assert present, f"{folder} has no Swift files on disk"


# --- pinned files: one row per Swift file a feature's test once checked ------
#
# These rows replace the per-feature "is it in the project" pins that read the
# project file's comment strings, each in its own test file. The sweep above
# passes a file deleted from disk and project together, so each named file
# keeps a row here: it must be on disk and compiled into every target its row
# names. A new phone file adds one line.

APP = frozenset({"BobPhone"})
TESTS = frozenset({"BobPhoneTests"})

PINNED_MEMBERS: dict[str, frozenset[str]] = {
    "BobPhone/AgentSheetLead.swift": APP,
    "BobPhone/AgentSheetSwipe.swift": APP,
    "BobPhone/AnswerBox.swift": APP,
    "BobPhone/BackgroundGrace.swift": APP,
    "BobPhone/BoardSearch.swift": APP,
    "BobPhone/CardActionWeight.swift": APP,
    "BobPhone/CardCache.swift": APP,
    "BobPhone/CardMerge.swift": APP,
    "BobPhone/CardSheetSwipe.swift": APP,
    "BobPhone/Collaboration.swift": APP,
    "BobPhone/CollaborationView.swift": APP,
    "BobPhone/CyberComposer.swift": APP,
    "BobPhone/CyberField.swift": APP,
    "BobPhone/DecryptFeedback.swift": APP,
    "BobPhone/DecryptMotion.swift": APP,
    "BobPhone/Dictation.swift": APP,
    "BobPhone/HistoryRules.swift": APP,
    "BobPhone/HistoryWeek.swift": APP,
    "BobPhone/MagpieEntry.swift": APP,
    "BobPhone/HistoryWeekView.swift": APP,
    "BobPhone/HomeTransport.swift": APP,
    "BobPhone/Inbox.swift": APP,
    "BobPhone/KnowledgeModels.swift": APP,
    "BobPhone/KnowledgeView.swift": APP,
    "BobPhone/LedgerWeek.swift": APP,
    "BobPhone/LifecycleReport.swift": APP,
    "BobPhone/LifecycleReportView.swift": APP,
    "BobPhone/LimitPressure.swift": APP,
    "BobPhone/LinkTiming.swift": APP,
    "BobPhone/LiveReread.swift": APP,
    "BobPhone/DecisionWalk.swift": APP,
    "BobPhone/ManualCheckModels.swift": APP,
    "BobPhone/ManualCheckPages.swift": APP,
    "BobPhone/ManualCheckRules.swift": APP,
    "BobPhone/ManualChecksView.swift": APP,
    "BobPhone/MissionPages.swift": APP,
    "BobPhone/MissionTabs.swift": APP,
    "BobPhone/NeedsYouView.swift": APP,
    "BobPhone/NewTerminalSheet.swift": APP,
    "BobPhone/Outbox.swift": APP,
    "BobPhone/RefusalRecovery.swift": APP,
    "BobPhone/OutcomeModels.swift": APP,
    "BobPhone/OutcomeScreens.swift": APP,
    "BobPhone/OutcomeViews.swift": APP,
    "BobPhone/ParityVerbs.swift": APP,
    "BobPhone/PhonePlace.swift": APP,
    "BobPhone/PhoneSheet.swift": APP,
    "BobPhone/PhoneSheetHost.swift": APP,
    "BobPhone/PlanReaderView.swift": APP,
    "BobPhone/Plans.swift": APP,
    "BobPhone/PlansView.swift": APP,
    "BobPhone/ProfileView.swift": APP,
    "BobPhone/ProjectGitModels.swift": APP,
    "BobPhone/ProjectGitRules.swift": APP,
    "BobPhone/CatchUpTimeline.swift": APP,
    "BobPhone/ProjectGitView.swift": APP,
    "BobPhone/Receipts.swift": APP,
    "BobPhone/RelaySocket.swift": APP,
    "BobPhone/RelayTransport.swift": APP,
    "BobPhone/RemoteAuth.swift": APP,
    "BobPhone/ReviewMergeAll.swift": APP,
    "BobPhone/RunFigures.swift": APP,
    "BobPhone/TerminalTabs.swift": APP,
    "BobPhone/TerminalsView.swift": APP,
    "BobPhone/Verbs.swift": APP,
    "BobPhone/WidgetReloadBudget.swift": APP,
    "BobPhone/WorkRecordView.swift": APP,
    "BobPhone/WorkReport.swift": APP,
    "BobPhoneTests/AgentSheetLeadTests.swift": TESTS,
    "BobPhoneTests/RefusalRecoveryTests.swift": TESTS,
    "BobPhoneTests/AgentSheetSwipeTests.swift": TESTS,
    "BobPhoneTests/BackgroundGraceTests.swift": TESTS,
    "BobPhoneTests/BoardSearchTests.swift": TESTS,
    "BobPhoneTests/CardSheetSwipeTests.swift": TESTS,
    "BobPhoneTests/CollaborationTests.swift": TESTS,
    "BobPhoneTests/DecryptFeedbackTests.swift": TESTS,
    "BobPhoneTests/DecryptMotionTests.swift": TESTS,
    "BobPhoneTests/DemoShotsTests.swift": TESTS,
    "BobPhoneTests/HistoryMagpiePicturesTests.swift": TESTS,
    "BobPhoneTests/HistoryRulesTests.swift": TESTS,
    "BobPhoneTests/HistoryWeekTests.swift": TESTS,
    "BobPhoneTests/MagpieEntryTests.swift": TESTS,
    "BobPhoneTests/HomeAddressTests.swift": TESTS,
    "BobPhoneTests/LifecycleReportTests.swift": TESTS,
    "BobPhoneTests/LinkTimingTests.swift": TESTS,
    "BobPhoneTests/MissionPagesTests.swift": TESTS,
    "BobPhoneTests/OfflineCacheTests.swift": TESTS,
    "BobPhoneTests/ParityVerbsTests.swift": TESTS,
    "BobPhoneTests/PhoneInboxTests.swift": TESTS,
    "BobPhoneTests/PhonePlaceTests.swift": TESTS,
    "BobPhoneTests/PlanSearchTests.swift": TESTS,
    "BobPhoneTests/RelaySocketTests.swift": TESTS,
    "BobPhoneTests/SheetPresentationTests.swift": TESTS,
    "BobPhone/Look.swift": APP,
    "BobPhone/LookRules.swift": APP,
    "BobPhone/PhoneLook.generated.swift": APP,
    "BobPhone/LookControls.swift": APP,
    "BobPhone/LookBars.swift": APP,
    "BobPhone/LookCards.swift": APP,
    "BobPhone/LookPress.swift": APP,
    "BobPhone/NewLookView.swift": APP,
    "BobPhoneTests/LookRulesTests.swift": TESTS,
    "BobPhoneTests/LookPicturesTests.swift": TESTS,
}

# The targets a pinned file must never be compiled into.
PINNED_ABSENT: dict[str, frozenset[str]] = {
    # The rules file is the app's and its tests the test target's, never
    # the other way round.
    "BobPhone/MissionPages.swift": TESTS,
    "BobPhoneTests/MissionPagesTests.swift": APP,
}


def test_every_pinned_file_is_on_disk_and_in_its_targets():
    """One call over every row of PINNED_MEMBERS: a new row is one dict line,
    and a failure lists every file that is wrong."""
    assert member_problems(PINNED_MEMBERS) == []


def test_every_pinned_absence_holds():
    assert member_problems({}, absent=PINNED_ABSENT) == []


def test_a_pinned_file_dropped_from_the_project_is_one_problem():
    mutated = _drop_build_file(_REAL_TEXT, "MissionPages.swift")
    assert member_problems(PINNED_MEMBERS, absent=PINNED_ABSENT,
                           text=mutated) == [
        "BobPhone/MissionPages.swift is not in target BobPhone",
    ]


def test_a_pinned_file_gone_from_disk_and_project_is_reported():
    # The case the sweep cannot see: the file and its entries left together.
    path = "BobPhone/MissionPages.swift"
    mutated = _drop_build_file(_REAL_TEXT, "MissionPages.swift")
    assert member_problems({path: APP}, text=mutated,
                           on_disk=_REAL_DISK - {path}) == [
        f"{path} is not on disk",
        f"{path} is not in target BobPhone",
    ]


def test_a_pinned_absence_that_breaks_is_reported():
    assert member_problems({}, absent={"BobPhone/MissionPages.swift": APP}) == [
        "BobPhone/MissionPages.swift must never be in target BobPhone",
    ]
