# host/tests/test_deploy_rules.py
"""`DeployGroup.swift` — the Deploy group's model and `DeployRules` — is one
file on both clients (docs/deploy.md): byte-equal between
`panel/Sources/BobPanel/` and `ios/BobPhone/`, and its words are the ones
pinned here, run through `swiftc` against a decoded `board.deploy`."""

import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel" / "DeployGroup.swift"
PHONE = ROOT / "ios" / "BobPhone" / "DeployGroup.swift"

# The tolerant decode helper both clients carry (`Models.swift`).
HELPER = '''
import Foundation
extension KeyedDecodingContainer {
    func value<T: Decodable>(_ key: Key, _ fallback: T) -> T {
        ((try? decodeIfPresent(T.self, forKey: key)) ?? nil) ?? fallback
    }
}
'''

HARNESS = '''
import Foundation
let raw = CommandLine.arguments[1].data(using: .utf8)!
let group = try! JSONDecoder().decode(DeployGroup.self, from: raw)
print("COUNT \\(DeployRules.count(group))")
print("ROOTS " + DeployRules.offeredRoots(group).joined(separator: ","))
print("ALL " + DeployRules.allLabel(count: 2, armed: false))
print("ALLARMED " + DeployRules.allLabel(count: 1, armed: true))
print("ONE " + DeployRules.label(armed: false))
print("SIG " + DeployRules.signature(group).joined(separator: ","))
for p in group.projects {
    print("REMOTE " + DeployRules.remoteLine(p))
    print("OTHER " + (DeployRules.otherLine(p) ?? "-"))
    print("DETAIL " + DeployRules.otherDetail(p).joined(separator: "|"))
    print("RUN " + (DeployRules.runLine(p.run) ?? "-"))
    print("TONE \\(DeployRules.runTone(p.run))")
    if !p.branches.isEmpty { print("BHEAD " + DeployRules.branchesHeading(p)) }
    for b in p.branches {
        print("BDETAIL " + DeployRules.branchDetail(b))
        print("BRUN " + (DeployRules.mergeRunLine(p.mergeRun, branch: b.name) ?? "-"))
    }
    print("MTONE \\(DeployRules.mergeRunTone(p.mergeRun))")
    print("HELD " + (p.heldRun.isEmpty ? "-" : p.heldRun))
}
print("END " + DeployRules.endHeldLabel(armed: false))
print("ENDARMED " + DeployRules.endHeldLabel(armed: true))
print("MERGE " + DeployRules.mergeLabel(armed: false))
print("MERGEARMED " + DeployRules.mergeLabel(armed: true))
'''


def test_the_two_copies_are_byte_equal():
    assert PANEL.read_bytes() == PHONE.read_bytes()


def test_the_rule_is_foundation_only():
    text = PANEL.read_text()
    assert "import SwiftUI" not in text and "import AppKit" not in text
    assert "import UIKit" not in text


@pytest.fixture(scope="module")
def rules_bin(tmp_path_factory):
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.fail("swiftc is required on this macOS repository")
    folder = tmp_path_factory.mktemp("deploy-rules")
    (folder / "helper.swift").write_text(HELPER)
    (folder / "main.swift").write_text(HARNESS)
    binary = folder / "deploy-rules"
    built = subprocess.run(
        [swiftc, str(PANEL), str(folder / "helper.swift"),
         str(folder / "main.swift"), "-o", str(binary)],
        capture_output=True, text=True, timeout=240)
    assert built.returncode == 0, built.stderr
    return binary


def _run(binary, group) -> dict:
    out = subprocess.run([str(binary), json.dumps(group)],
                         capture_output=True, text=True, timeout=30, check=True)
    lines: dict = {}
    for line in out.stdout.splitlines():
        key, _sp, rest = line.partition(" ")
        lines.setdefault(key, []).append(rest)
    return lines


def _project(**kw):
    base = {"root": "/p", "project": "Pocket", "branch": "main",
            "remote": "origin", "remote_url": "https://h/r",
            "visibility": "private", "ahead": 3,
            "cards": [{"id": "c1", "title": "Add haptics", "sha": "abc1234def"}],
            "other": [{"sha": "0123456789ab", "subject": "Tidy docs"}],
            "more": 1, "changed": 2, "offered": True, "reason": "", "run": {}}
    base.update(kw)
    return base


def test_the_group_words(rules_bin):
    got = _run(rules_bin, {"available": True, "projects": [
        _project(),
        _project(root="/q", project="Other", visibility="unset", cards=[],
                 other=[], more=0, changed=0, offered=False,
                 run={"id": "r1", "state": "fixing", "findings": 2,
                      "steps": [{"id": "security", "status": "done"}]}),
    ]})
    assert got["COUNT"] == ["2"]          # one card + one other-changes line
    assert got["ROOTS"] == ["/p"]
    assert got["ALL"] == ["Deploy all (2)"]
    assert got["ALLARMED"] == ["Deploy all 1 project to their remotes?"]
    assert got["ONE"] == ["Deploy"]  # sentence case (UI audit F6)
    assert got["SIG"] == ["/p|true|3|2|||false||||,"
                          "/q|false|3|0|r1|fixing|false||||"]
    assert got["HELD"] == ["-", "-"]      # an older daemon sends no held_run
    assert got["REMOTE"] == ["→ origin · main · private",
                             "→ origin · main · not marked — checked as public"]
    assert got["OTHER"] == ["Other changes: 1 other commit, 1 more commit, "
                            "2 files not committed", "-"]
    assert got["DETAIL"][0] == "0123456  Tidy docs|and 1 more"
    assert got["RUN"] == ["-", "Security check passed — committing…"]
    assert got["TONE"] == ["quiet", "working"]


@pytest.mark.parametrize("steps,state,line,tone", [
    ([{"id": "security", "status": "failed", "words": "a token in .env"}],
     "done", "Stopped: the security check failed — a token in .env", "bad"),
    ([{"id": "security", "status": "done"}, {"id": "commit", "status": "done"},
      {"id": "push", "status": "done", "words": "3 commits to origin/main"}],
     "done", "Deployed — 3 commits to origin/main", "good"),
    ([{"id": "push", "status": "failed", "words": "rejected"}],
     "done", "Not pushed — rejected", "bad"),
    ([], "reviewing", "Reviewing what is not on the remote…", "working"),
    ([], "exited", "The deploy's terminal closed before it finished", "bad"),
])
def test_the_run_line(rules_bin, steps, state, line, tone):
    got = _run(rules_bin, {"available": True, "projects": [
        _project(run={"id": "r", "state": state, "steps": steps})]})
    assert got["RUN"] == [line] and got["TONE"] == [tone]


def test_an_older_mac_with_no_group_decodes_empty(rules_bin):
    got = _run(rules_bin, {})
    assert got["COUNT"] == ["0"] and got["ROOTS"] == [""]


SETTING = ROOT / "panel" / "Sources" / "BobPanel" / "DeployRemoteSetting.swift"
SETTING_HARNESS = '''
import Foundation
for typed in CommandLine.arguments.dropFirst() {
    print(DeployRemoteSetting.problem(typed) == nil ? "OK" : "NO")
}
'''


def test_the_settings_alert_refuses_what_the_app_would_drop(tmp_path):
    """The alert says "not saved" for exactly the shapes `clean_remote`
    drops, so a typed remote is never thrown away in silence."""
    from dark_army_daemon import deploys
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.fail("swiftc is required on this macOS repository")
    (tmp_path / "main.swift").write_text(SETTING_HARNESS)
    binary = tmp_path / "setting"
    built = subprocess.run([swiftc, str(SETTING), str(tmp_path / "main.swift"),
                            "-o", str(binary)],
                           capture_output=True, text=True, timeout=240)
    assert built.returncode == 0, built.stderr
    cases = ["origin", "team/mirror", "https://github.com/me/app.git",
             "git@github.com:me/app.git", "/srv/git/app.git", "-o",
             "--upload-pack=x", "origin main", "a..b", "x;y"]
    out = subprocess.run([str(binary), *cases], capture_output=True,
                         text=True, timeout=30, check=True).stdout.split()
    assert out == ["OK" if deploys.clean_remote(c) else "NO" for c in cases]


def test_both_deploy_groups_follow_the_project_choice():
    """The board's Deploy group shows the chosen project only, as every
    column does, and DEPLOY ALL sends only the shown roots — on the Mac
    (`BoardState.showsProject`) and on the phone (`BoardProjects.matches`,
    the roots one per line, which `deploy_all` splits)."""
    mac = (ROOT / "panel" / "Sources" / "BobPanel" / "DeployGroupView.swift").read_text()
    assert "state.showsProject($0.project)" in mac
    assert "DeployRules.offeredRoots(group)" in mac
    phone = (ROOT / "ios" / "BobPhone" / "PhoneDeployGroupView.swift").read_text()
    assert "BoardProjects.matches(project: $0.project, active: activeProject)" in phone
    assert '["roots": DeployRules.offeredRoots(group).joined(separator: "\\n")]' in phone
    board = (ROOT / "ios" / "BobPhone" / "BoardView.swift").read_text()
    assert "PhoneDeployGroupView(client: client, activeProject: activeProject," in board


def test_the_branch_words(rules_bin):
    got = _run(rules_bin, {"available": True, "projects": [
        _project(cards=[], other=[], more=0, changed=0, ahead=0,
                 offered=False, trunk="main", merge_offered=True,
                 branches=[{"name": "idea/one", "sha": "abcdef012345",
                            "subject": "Try it", "ahead": 2,
                            "worktree": "/x/.worktrees/idea-one"},
                           {"name": "solo", "sha": "1234567890ab",
                            "subject": "", "ahead": 1, "worktree": ""}],
                 branches_more=1,
                 merge_run={"id": "m1", "state": "done", "branch": "idea/one",
                            "steps": [{"id": "merge", "status": "done",
                                       "words": "merged into main"}]}),
    ]})
    assert got["COUNT"] == ["2"]          # two branches, nothing to deploy
    assert got["BHEAD"] == ["Not merged into main — 3 branches with no card"]
    assert got["BDETAIL"] == ["2 commits · in idea-one · Try it", "1 commit"]
    assert got["BRUN"] == ["Merged — merged into main", "-"]
    assert got["MTONE"] == ["good"]
    assert got["MERGE"] == ["REVIEW & MERGE"]
    assert got["MERGEARMED"] == ["Review, fix and merge?"]
    assert got["SIG"] == ["/p|false|0|0|||true|m1|done||"
                          "idea/one@abcdef012345,solo@1234567890ab"]


def test_a_held_run_is_named_and_ended_by_words(rules_bin):
    """A finished run with its terminal open holds the presses off; the row
    names it, the press ends it, and the signature changes when it goes."""
    got = _run(rules_bin, {"available": True, "projects": [
        _project(offered=False, held_run="4630047b",
                 reason="the last deploy or review of this project still has "
                        "its terminal open — End that run to start again"),
    ]})
    assert got["HELD"] == ["4630047b"]
    assert got["END"] == ["End that run"]
    assert got["ENDARMED"] == ["Close its terminal?"]
    assert got["SIG"][0].startswith("/p|false|3|2|||false|||4630047b|")
