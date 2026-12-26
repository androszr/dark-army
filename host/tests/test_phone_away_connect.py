"""The phone's away-opening limits and pure rules (`ios/BobPhone/AwayRules.swift`),
run alone under ``swiftc`` and pinned against the Mac's own figures in
``relay_client`` (`docs/phone-contract.md`, *The phone goes relay-first*)."""
from __future__ import annotations

import pathlib
import subprocess

import pytest

from dark_army_daemon import relay_client
from tests import swift_build

ROOT = pathlib.Path(__file__).resolve().parents[2]
RULES = ROOT / "ios" / "BobPhone" / "AwayRules.swift"
PRETEND = ROOT / "ios" / "BobPhoneTests" / "PretendMac.swift"

HARNESS = r'''
import Foundation

func show(_ name: String, _ value: Any) { print("\(name)=\(value)") }
let t0 = Date(timeIntervalSince1970: 1_000_000)
func at(_ s: Double) -> Date { t0.addingTimeInterval(s) }

@main struct Probe {
static func main() {
    for (n, v) in [("pictureLive", AwayRules.pictureLive), ("pictureAwake", AwayRules.pictureAwake),
                   ("pictureResting", AwayRules.pictureResting),
                   ("liveFailureCost", AwayRules.liveFailureCost), ("homeLook", AwayRules.homeLook),
                   ("lineHedge", AwayRules.lineHedge), ("retryPause", AwayRules.retryPause),
                   ("bodyLimit", AwayRules.bodyLimit), ("followLimit", AwayRules.followLimit),
                   ("openLimit", AwayRules.openLimit), ("pongLimit", AwayRules.pongLimit),
                   ("awakeWindow", AwayRules.awakeWindow)] { show(n, Int(v)) }
    show("ctrReserve", AwayRules.ctrReserve)
    show("limit_cold", Int(AwayRules.checkInLimit(lastAnswered: nil, now: at(0), lastFailed: false)))
    show("limit_awake", Int(AwayRules.checkInLimit(lastAnswered: at(0), now: at(539), lastFailed: false)))
    show("limit_old", Int(AwayRules.checkInLimit(lastAnswered: at(0), now: at(541), lastFailed: false)))
    show("limit_failed", Int(AwayRules.checkInLimit(lastAnswered: at(0), now: at(5), lastFailed: true)))
    show("turns", ["analytics", "log", "action", "state", "register_push_token",
                   "register_activity_token", "conversation"]
        .map { "\(QuestionTurn.of(kind: $0))" }.joined(separator: ","))
    show("order", QuestionTurn.checkIn < .press && QuestionTurn.press < .read
         && QuestionTurn.read < .note)

    func pause(_ live: Bool, _ away: Bool, _ channel: Bool, _ failures: Int, _ throttled: Bool) -> Int {
        Int(RetryPause.pause(live: live, away: away, hasChannel: channel,
                             failures: failures, throttled: throttled))
    }
    show("pause", [pause(true, false, true, 0, false), pause(true, true, true, 0, false),
                   pause(false, false, true, 1, false), pause(false, true, true, 10, false),
                   pause(false, true, true, 11, false), pause(false, true, true, 1, true),
                   pause(false, false, false, 1, false)].map(String.init).joined(separator: ","))

    func route(_ live: Bool, _ away: Bool, _ waited: Bool, _ channel: Bool, _ probe: Bool) -> String {
        "\(CheckInRoute.decide(live: live, away: away, waitedOn: waited, hasChannel: channel, probeHome: probe))"
    }
    show("route_nochannel", route(false, false, true, false, true))
    show("route_live_home", route(true, false, false, true, true))
    show("route_live_away", route(true, true, false, true, true))
    show("route_live_away_refresh", route(true, true, false, true, false))
    show("route_opening", route(false, true, true, true, true))
    show("route_waited_live", route(true, false, true, true, true))

    var change = PathChange()
    let wifi = PathState(usable: true, link: .wifi, gateway: "a")
    show("path_first", change.report(wifi))
    show("path_same", change.report(wifi))
    show("path_same_settle", "\(change.settle(now: at(0)))")
    _ = change.report(PathState(usable: true, link: .cellular, gateway: ""))
    _ = change.report(wifi)
    show("path_flap", "\(change.settle(now: at(1)))")
    _ = change.report(PathState(usable: true, link: .wifi, gateway: "b"))
    show("path_gateway", "\(change.settle(now: at(2)))")
    _ = change.report(PathState(usable: true, link: .cellular, gateway: ""))
    show("path_spaced", "\(change.settle(now: at(3)))")
    show("path_later", "\(change.settle(now: at(6)))")

    // A kill at any number never hands one out twice.
    var stored = 0
    var used: [Int] = []
    for life in 0..<5 {
        var ctr = stored
        for _ in 0..<(1 + life * 37) {
            let next = ctr + 1
            if let ceiling = CounterReserve.ceiling(for: next, stored: stored) { stored = ceiling }
            ctr = next
            used.append(next)
        }
    }
    show("reserve_unique", Set(used).count == used.count && used == used.sorted())
    show("reserve_quiet", CounterReserve.ceiling(for: 5, stored: 64) == nil)

    var opening = OpeningRecord()
    show("open_idle", opening.end(.connected, route: "home", now: at(0), lineHeld: false) == nil)
    opening.begin(now: at(0), cold: true)
    opening.begin(now: at(3), cold: false)
    opening.attempt()
    opening.note(step: .asking)
    let ended = opening.end(.connected, route: "away", now: at(7), lineHeld: true)!
    show("open_two_starts", "\(Int(ended.seconds)),\(ended.cold),\(ended.attempts),\(ended.step)")
    show("open_once", opening.end(.left, route: "none", now: at(8), lineHeld: true) == nil)
    opening.begin(now: at(10), cold: false)
    show("open_before_limit", opening.gaveUp(now: at(69)))
    show("open_at_limit", opening.gaveUp(now: at(70)))
    let left = opening.end(.left, route: "none", now: at(900), lineHeld: false)!
    show("open_clamped", "\(left.outcome),\(Int(left.seconds))")

    show("stalls", "\(Int(AwayRules.terminalStall)),\(Int(AwayRules.terminalLiveStall))")
    func words(_ failure: String, _ status: Int, _ detail: String, _ readable: Bool) -> String {
        ReadTrouble.words(failure: failure, status: status, detail: detail, readable: readable)
    }
    show("words_landed", words("", 200, "ignored", true))
    show("words_failure", words("no road", 0, "detail", false))
    show("words_detail", words("", 500, "the Mac said", false))
    show("words_silent", words("", 0, "", false))
    show("words_refused", words("", 500, "", false))
    show("words_unreadable", words("", 200, "", false))
    show("notYet", ReadTrouble.notYet)
    show("plain_rate", ReadTrouble.plain("The relay refused the request (rate-limited)."))
    show("plain_storage", ReadTrouble.plain("The relay's storage is unavailable."))
    show("plain_envelope", ReadTrouble.plain("An envelope failed verification."))
    show("plain_seal", ReadTrouble.plain("Could not seal the request."))
    show("plain_other", ReadTrouble.plain("Anything else."))

    var feed = AwayTerminalFeed(now: at(0))
    func feedState(_ s: Double) -> String { "\(feed.state(at: at(s)))" }
    func look(_ s: Double) -> String {
        feed.nextLook(at: at(s)).map { "\(Int($0.timeIntervalSince(t0)))" } ?? "none"
    }
    show("feed_opening", feedState(0))
    show("feed_opening_look", look(0))
    show("feed_19", feedState(19))
    show("feed_20", feedState(20))
    feed.failed("first", at: at(1))
    show("feed_one_failure", feedState(1))
    feed = AwayTerminalFeed(now: at(0))
    feed.landed(at: at(2))
    show("feed_live", feedState(2))
    show("feed_live_look", look(2))
    feed.failed("one", at: at(6))
    show("feed_live_one", feedState(6))
    feed.failed("two", at: at(10))
    show("feed_live_two", feedState(10))
    feed.landed(at: at(14))
    show("feed_recovers", feedState(14))
    show("feed_44", feedState(58))
    show("feed_45", feedState(59))
    show("feed_45_look", look(59))
    feed.refused("not hosted", at: at(60))
    show("feed_refused", feedState(60))
    show("feed_refused_look", look(60))
    feed.landed(at: at(64))
    show("feed_after_refused", feedState(64))
    feed.failed("one", at: at(68))
    feed.landed(at: at(72))
    feed.failed("again one", at: at(76))
    show("feed_failures_reset", feedState(76))

    var miss: ReadMiss? = nil
    miss = ReadMiss.next(after: miss, reason: "a")
    show("miss_first", miss!.again)
    miss = ReadMiss.next(after: miss, reason: "b")
    show("miss_second", "\(miss!.again),\(miss!.reason)")

    show("silence_slow", "\(MacSilence.of(unreachable: false, lastError: "old words"))")
    show("silence_slow_words", MacSilence.of(unreachable: false, lastError: "old words").sentence)
    show("silence_failed", MacSilence.of(unreachable: true, lastError: "The relay's storage is unavailable.").sentence)
    show("silence_bare", MacSilence.of(unreachable: true, lastError: "").sentence)
}
}
'''


@pytest.fixture(scope="module")
def rules(tmp_path_factory):
    binary = swift_build.build([RULES], name="AwayRulesProbe", harness=HARNESS,
                               harness_name="Probe.swift")
    done = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    out = done.stdout
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def test_the_limits_are_the_plans(rules):
    assert [rules[n] for n in ("pictureLive", "pictureAwake", "pictureResting",
                               "liveFailureCost")] == ["5", "8", "35", "3"]
    assert [rules[n] for n in ("homeLook", "lineHedge", "retryPause",
                               "bodyLimit", "followLimit")] == ["1", "2", "2", "60", "15"]
    assert [rules[n] for n in ("openLimit", "pongLimit", "ctrReserve")] == ["4", "5", "64"]


def test_the_streamed_reader_never_reserves_what_the_server_claims():
    world = RULES.with_name("LinkWorld.swift").read_text()
    reserve = world[world.index("data.reserveCapacity("):]
    assert "RelayTransport.frameMaxBytes" in reserve[:reserve.index("for try await")]


def test_the_figures_match_the_macs_own(rules):
    assert int(rules["awakeWindow"]) == 540 < relay_client.ACTIVE_WINDOW_SECONDS
    pretend = PRETEND.read_text()
    assert f"restingGap: TimeInterval = {int(relay_client.IDLE_GAP_MAX)}" in pretend
    assert int(rules["pictureResting"]) > relay_client.IDLE_GAP_MAX + int(rules["homeLook"])


def test_a_check_in_waits_less_only_for_a_mac_heard_lately(rules):
    assert (rules["limit_cold"], rules["limit_awake"]) == ("40", "15")
    assert (rules["limit_old"], rules["limit_failed"]) == ("40", "40")


def test_questions_go_check_in_press_read_note(rules):
    assert rules["turns"] == "note,read,press,checkIn,note,note,read"
    assert rules["order"] == "true"


def test_the_pause_shortens_only_after_a_failure(rules):
    assert rules["pause"] == "4,8,2,2,8,8,4"


def test_away_access_is_asked_first_with_the_home_look_beside_it(rules):
    assert rules["route_nochannel"] == "walkHome"
    assert rules["route_live_home"] == "walkHome"
    assert rules["route_live_away"] == "liveAway(homeFirst: Optional(2.0))"
    assert rules["route_live_away_refresh"] == "liveAway(homeFirst: nil)"
    assert rules["route_opening"] == "seek"
    assert rules["route_waited_live"] == "seek"


def test_the_first_network_report_is_no_change(rules):
    assert rules["path_first"] == "false"
    assert rules["path_same_settle"] == "none"


def test_a_flap_back_is_no_change(rules):
    assert rules["path_flap"] == "none"


def test_a_new_gateway_is_a_change_and_changes_are_spaced(rules):
    assert rules["path_gateway"] == "changed"
    assert rules["path_spaced"].startswith("wait(")
    assert rules["path_later"] == "changed"


def test_reserved_numbers_survive_a_kill_at_any_point(rules):
    assert rules["reserve_unique"] == "true"
    assert rules["reserve_quiet"] == "true"


def test_an_opening_is_recorded_once_from_its_first_start(rules):
    assert rules["open_idle"] == "true"
    assert rules["open_two_starts"] == "7,true,1,asking"
    assert rules["open_once"] == "true"


def test_an_opening_is_given_up_after_a_minute_and_clamped(rules):
    assert (rules["open_before_limit"], rules["open_at_limit"]) == ("false", "true")
    assert rules["open_clamped"] == "left,600"


def test_read_trouble_says_why_and_says_nothing_for_a_landed_read(rules):
    assert rules["words_landed"] == ""
    assert rules["words_failure"] == "no road"
    assert rules["words_detail"] == "the Mac said"
    assert rules["words_silent"] == "Your Mac did not answer."
    assert rules["words_refused"] == "The Mac refused (HTTP 500)."
    assert rules["words_unreadable"] == "The Mac sent something this app could not read."
    assert rules["notYet"] == "Your Mac has not answered yet."


def test_read_trouble_rewords_only_the_sentences_a_person_cannot_read(rules):
    assert rules["plain_rate"] == ("Too many requests in a short time. "
                                   "It works again within a minute.")
    assert rules["plain_storage"] == "The away connection has a fault of its own right now."
    assert rules["plain_envelope"] == "An answer arrived that this phone could not open."
    assert rules["plain_seal"] == "This phone could not prepare the request."
    assert rules["plain_other"] == "Anything else."


def test_read_trouble_rewords_sentences_the_transport_still_says():
    said = (RULES.with_name("RelayTransport.swift").read_text()
            + RULES.with_name("MailboxLine.swift").read_text())
    for sentence in ("The relay refused the request (rate-limited).",
                     "The relay's storage is unavailable.",
                     "An envelope failed verification.",
                     "Could not seal the request."):
        assert f'"{sentence}"' in said, sentence


def test_read_trouble_counts_a_second_miss_as_in_a_row(rules):
    assert rules["miss_first"] == "false"
    assert rules["miss_second"] == "true,b"


def test_terminal_feed_is_connecting_until_something_arrives_or_20_seconds(rules):
    assert rules["stalls"] == "20,45"
    assert rules["feed_opening"] == "connecting"
    assert rules["feed_opening_look"] == "20"
    assert rules["feed_19"] == "connecting"
    assert rules["feed_20"] == 'lost(reason: "Your Mac has not answered yet.")'
    assert rules["feed_one_failure"] == 'lost(reason: "first")'


def test_terminal_feed_once_live_takes_two_failures_or_45_seconds(rules):
    assert rules["feed_live"] == "live"
    assert rules["feed_live_look"] == "47"
    assert rules["feed_live_one"] == "live"
    assert rules["feed_live_two"] == 'lost(reason: "two")'
    assert rules["feed_recovers"] == "live"
    assert rules["feed_44"] == "live"
    assert rules["feed_45"] == 'lost(reason: "Your Mac has not answered yet.")'
    assert rules["feed_45_look"] == "none"
    assert rules["feed_failures_reset"] == "live"


def test_terminal_feed_a_refusal_is_lost_at_once_and_a_frame_recovers(rules):
    assert rules["feed_refused"] == 'lost(reason: "not hosted")'
    assert rules["feed_refused_look"] == "none"
    assert rules["feed_after_refused"] == "live"


def test_mac_silence_is_slow_unless_a_try_really_failed(rules):
    assert rules["silence_slow"] == "slow"
    assert rules["silence_slow_words"] == (
        "The answer is taking longer than usual. Nothing has failed so far.")
    assert rules["silence_failed"] == "The away connection has a fault of its own right now."
    assert rules["silence_bare"] == "Your Mac did not answer."
