# host/tests/test_deploy_rules.py
"""`DeployGroup.swift` — the Deploy group's model and `DeployRules` — is one
file on both clients (docs/deploy.md): byte-equal between
`panel/Sources/BobPanel/` and `ios/BobPhone/`, and its words are the ones
pinned here, run through `swiftc` against a decoded `board.deploy`."""

import json
import pathlib
import subprocess

import pytest

from tests import swift_build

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
        print("BLINE " + DeployRules.branchTitle(b) + " | " + DeployRules.branchQuiet(b))
        print("BWHOLE " + DeployRules.branchWhole(b).replacingOccurrences(of: "\\n", with: " / "))
        print("BRUN " + (DeployRules.mergeRunLine(p.mergeRun, branch: b.name) ?? "-"))
    }
    print("MTONE \\(DeployRules.mergeRunTone(p.mergeRun))")
    print("HELD " + (p.heldRun.isEmpty ? "-" : p.heldRun))
    print("VERSION " + DeployRules.versionLine(p))
    print("LINK " + (DeployRules.checkURL(p.run)?.absoluteString ?? "-"))
    print("BESIDE \\(DeployRules.deployBesideEnd(p))")
    print("LINKLABEL " + DeployRules.checkLinkLabel(p.run))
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
    folder = tmp_path_factory.mktemp("deploy-rules")
    (folder / "helper.swift").write_text(HELPER)
    return swift_build.build([PANEL, folder / "helper.swift"], name="deploy-rules",
                             harness=HARNESS, timeout=240, missing="fail",
                             into=folder)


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
    # The merge queue's length rides the signature (REVIEW & MERGE ALL).
    assert got["SIG"] == ["/p|true|3|2|||false||||0|,"
                          "/q|false|3|0|r1|fixing|false||||0|"]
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


@pytest.mark.slow
def test_the_settings_alert_refuses_what_the_app_would_drop(tmp_path):
    """The alert says "not saved" for exactly the shapes `clean_remote`
    drops, so a typed remote is never thrown away in silence."""
    from dark_army_daemon import deploys
    binary = swift_build.build([SETTING], name="setting", harness=SETTING_HARNESS,
                               timeout=240, missing="fail", into=tmp_path)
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
    # Every publishing press opens a question, and its answer goes only while
    # what was asked about, and where it goes, still stand.
    asking = mac[:mac.index("struct ShipNote")]
    for act in ("start(project.root)", "shipAll(offered)", "endHeld(project)"):
        assert asking.count(act) == 1, act
        assert "perform: unchanged { " + act in asking, act
    assert "DeployRules.signature(group) + group.projects.map(DeployRules.remoteLine)" in asking
    assert "client.deployAll(roots: offered)" in asking
    phone = (ROOT / "ios" / "BobPhone" / "ShipView.swift").read_text()
    assert "BoardProjects.matches(project: $0.project, active: project)" in phone
    assert "Self.group(board, project: activeProject)" in phone
    # "Ship all" always names the roots its question listed, one project
    # chosen or all of them, and the question closes when a destination moves.
    assert "act: \"Ship all\", keep: \"Not yet\") { shipAll(offered) }" in phone
    assert '["roots": offered.joined(separator: "\\n")]' in phone
    assert "activeProject.isEmpty ? [:]" not in phone
    assert ".onChange(of: group.projects.map(DeployRules.remoteLine))" in phone
    board = (ROOT / "ios" / "BobPhone" / "BoardView.swift").read_text()
    assert "ShipView(client: client, activeProject: activeProject)" in board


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
    assert got["BLINE"] == ["Try it | idea/one · 2 commits", "solo | 1 commit"]
    assert got["BWHOLE"] == ["Try it / idea/one · 2 commits / abcdef0 / in idea-one",
                             "solo / 1 commit / 1234567"]
    assert got["BRUN"] == ["Merged — merged into main", "-"]
    assert got["MTONE"] == ["good"]
    assert got["MERGE"] == ["Review & merge"]
    assert got["MERGEARMED"] == ["Review, fix and merge?"]
    assert got["SIG"] == ["/p|false|0|0|||true|m1|done||0|"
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


CHECK_URL = "https://github.com/me/app/actions/runs/7"
WAITING_LINE = ("Pushed — waiting for a GitHub machine when last checked; "
                "it is tried again by itself for up to a day")


def _ci_run(status, state="done", words="the macOS job went red",
            url=CHECK_URL):
    return {"id": "r", "state": state, "steps": [
        {"id": "security", "status": "done"},
        {"id": "push", "status": "done", "words": "1 commit"},
        {"id": "ci", "status": status, "words": words, "url": url}]}


@pytest.mark.parametrize("run,line,tone", [
    (_ci_run("failed"),
     "Pushed, but the GitHub check failed — the macOS job went red", "bad"),
    (_ci_run("failed", words=""), "Pushed, but the GitHub check failed", "bad"),
    (_ci_run("failed", state="ended"),
     "Pushed, but the GitHub check failed — the macOS job went red", "bad"),
    (_ci_run("started", state="fixing"),
     "Pushed — following the GitHub checks…", "working"),
    (_ci_run("done"), "Deployed — 1 commit", "good"),
    (_ci_run("waiting"), WAITING_LINE, "quiet"),
    (_ci_run("waiting", state="fixing"), WAITING_LINE, "quiet"),
    (_ci_run("waiting", state="ended"), WAITING_LINE, "quiet"),
    (_ci_run("started", state="fixing",
             words="waiting for an answer: the timing test"),
     "Pushed \u2014 a GitHub test failed; waiting for an answer: the timing test",
     "bad"),
    (dict(_ci_run("started", state="exited"), error="stopped by Alpha"),
     "Pushed, then stopped by Alpha before the GitHub checks ended", "bad"),
    ({"id": "r", "state": "exited", "error": "stopped by Alpha", "steps": [
        {"id": "commit", "status": "done"},
        {"id": "push", "status": "started"}]},
     "Stopped by Alpha during the push; whether it reached GitHub is not "
     "known", "bad"),
])
def test_the_check_after_the_push(rules_bin, run, line, tone):
    got = _run(rules_bin, {"available": True, "projects": [_project(run=run)]})
    assert got["RUN"] == [line] and got["TONE"] == [tone]


@pytest.mark.parametrize("run,link", [
    (_ci_run("failed"), CHECK_URL),
    (_ci_run("done"), "-"),
    (_ci_run("failed", url=""), "-"),
    (_ci_run("failed", url="http://github.com/me/app/actions/runs/7"), "-"),
    (_ci_run("failed", url="https://github.com.evil.test/a/b"), "-"),
    (_ci_run("failed", url="https://u@github.com/a/b"), "-"),
    ({"id": "r", "state": "done", "steps": [
        {"id": "ci", "status": "failed"}]}, "-"),
    (_ci_run("waiting"), CHECK_URL),
    (_ci_run("waiting", url="https://github.com.evil.test/a/b"), "-"),
])
def test_the_link_to_the_failed_check(rules_bin, run, link):
    got = _run(rules_bin, {"available": True, "projects": [_project(run=run)]})
    assert got["LINK"] == [link]
    waiting = run["steps"][-1]["status"] == "waiting"
    assert got["LINKLABEL"] == [
        "Open the GitHub run" if waiting else "Open the failed check"]


@pytest.mark.parametrize("kw,beside", [
    (dict(offered=True, held_run="a", held_stale=True), "true"),
    (dict(offered=False, held_run="a", held_stale=True), "false"),
    (dict(offered=True, held_run="a", held_stale=False), "false"),
    (dict(offered=True, held_run="", held_stale=True), "false"),
])
def test_deploy_is_drawn_beside_end_only_for_an_idle_holder(
        rules_bin, kw, beside):
    got = _run(rules_bin, {"available": True, "projects": [_project(**kw)]})
    assert got["BESIDE"] == [beside]


def test_both_views_place_the_press_and_the_link_by_the_shared_rule():
    for path in (ROOT / "panel" / "Sources" / "BobPanel" / "DeployGroupView.swift",
                 ROOT / "ios" / "BobPhone" / "ShipView.swift"):
        text = path.read_text()
        assert "DeployRules.deployBesideEnd(project)" in text, path.name
        assert "DeployRules.checkURL(project.run)" in text, path.name
        assert "DeployRules.checkLinkLabel(project.run)" in text, path.name


def _versioned(state, push, ci="", version="0.4.0"):
    steps = [{"id": "push", "status": push}] if push else []
    if ci:
        steps.append({"id": "ci", "status": ci})
    return {"id": "r", "state": state, "version": version, "steps": steps}


@pytest.mark.parametrize("kw,line", [
    (dict(run=_versioned("ended", "done", "failed")), "released v0.4.0"),
    (dict(run=_versioned("ended", "done", "failed"), next_version="0.5.0",
          ahead=2), "released v0.4.0 · next v0.5.0"),
    (dict(run=_versioned("ended", "done", "failed"), next_version="0.5.0",
          ahead=0, changed=0), "released v0.4.0"),
    (dict(run=_versioned("ended", "done", "failed"), next_version="0.4.0",
          ahead=2), "released v0.4.0"),
    (dict(run=_versioned("ended", "done", "waiting"), next_version="0.5.0",
          ahead=2), "released v0.4.0 · next v0.5.0"),
    (dict(run=_versioned("fixing", "done", "started")), "released v0.4.0"),
    (dict(run=_versioned("fixing", "")), "releasing v0.4.0"),
    (dict(run=_versioned("done", "done"), next_version="0.5.0"),
     "released v0.4.0"),
    # Finished without pushing: nothing was released.
    (dict(run=_versioned("done", "skipped"), next_version="0.4.0"),
     "next v0.4.0"),
    (dict(run=_versioned("done", "failed")), ""),
    (dict(run=_versioned("exited", ""), next_version="0.4.0"), "next v0.4.0"),
])
def test_the_version_line(rules_bin, kw, line):
    got = _run(rules_bin, {"available": True, "projects": [_project(**kw)]})
    assert got["VERSION"] == [line]
