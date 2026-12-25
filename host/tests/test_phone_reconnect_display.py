# host/tests/test_phone_reconnect_display.py
"""The phone's offline state: still trying, and when it will try next.

Source pins over the Swift files, `test_phone_away_latency.py`'s idiom —
`ios/` has no test target by explicit decision, and this suite is the one
that actually runs.

Three things are pinned, and each of them is a thing the next reader will be
tempted to change: the retry cadence (4s at home, 8s through the mailbox) is
observed by the display and never driven by it; the countdown is *published*
by the poll loop rather than invented in the drawing code; and the failure
sentence the Mac and the relay send is shown verbatim and never reworded.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PHONE = ROOT / "ios" / "BobPhone"
CLIENT = PHONE / "Client.swift"
BRAND = PHONE / "BrandBar.swift"
TOP_BAR = BRAND.with_name("PhoneTopBar.swift")
APP = PHONE / "BobPhoneApp.swift"
BACKGROUND = PHONE / "BackgroundRefresh.swift"
RELAY = PHONE / "RelayTransport.swift"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def _body(text: str, signature: str) -> str:
    """The slice from a function's signature to the next `func ` after it."""
    start = text.index(signature)
    rest = text[start + len(signature):]
    ends = [i for i in (rest.find("\n    func "),
                        rest.find("\n    private func ")) if i >= 0]
    return rest[:min(ends)] if ends else rest


def _struct(text: str, name: str) -> str:
    """A top-level `struct <name>` declaration, up to the next top-level one."""
    start = text.index(f"struct {name}")
    rest = text[start:]
    ends = [i for i in (rest.find("\nstruct ", 1),
                        rest.find("\nfinal class ", 1),
                        rest.find("\nextension ", 1)) if i > 0]
    return rest[:min(ends)] if ends else rest


NOTE_SIG = "private func noteAttempt() -> UInt64 {"
START_SIG = "func start(record: PairingRecord) {"
STOP_SIG = "func stop() {"


# --- the cadence is observed, never driven ------------------------------------


def test_the_poll_cadence_is_unchanged():
    """Live, 4 s at home and 8 s away, from `RetryPause`; only the pause
    after a failed attempt is shorter."""
    text = _read(CLIENT)
    body = _body(text, NOTE_SIG)
    assert "RetryPause.pause(" in body
    assert "live: status == .live, away: via == .relay" in body
    rules = _read(CLIENT.with_name("AwayRules.swift"))
    assert "let ordinary: TimeInterval = away ? 8 : 4" in rules
    assert "if live { return ordinary }" in rules
    # `start()`'s weak-self fallback is the only raw figure left here.
    assert text.count("8_000_000_000") == 0
    assert text.count("4_000_000_000") == 1


def test_the_loop_sleeps_what_noteAttempt_returned():
    body = _body(_read(CLIENT), START_SIG)
    assert body.count("world.sleep(Double(pause) / 1_000_000_000)") == 1
    assert re.search(r"let pause = await self\?\.noteAttempt\(\)", body), body


def test_the_loop_no_longer_reads_via_itself():
    body = _body(_read(CLIENT), START_SIG)
    # Code only: the slice runs up to the next `func`, so it trails the
    # doc comment of whatever declaration comes next.
    code = "\n".join(line for line in body.splitlines()
                     if not line.strip().startswith("//"))
    assert "via" not in code, code


def test_noteAttempt_is_called_from_one_site():
    text = _read(CLIENT)
    # The declaration and the single call.
    assert text.count("noteAttempt()") == 2
    background = _read(BACKGROUND)
    assert "noteAttempt" not in background


def test_a_landed_poll_resets_and_only_unreachable_counts():
    body = _body(_read(CLIENT), NOTE_SIG)
    assert "case .live: if link.failures != 0 { link.failures = 0 }" in body
    assert "case .unreachable: link.failures += 1" in body
    unpaired = re.search(r"case \.unpaired[^\n]*", body)
    assert unpaired, body
    assert "link.failures" not in unpaired.group(0)


def test_the_note_is_published_and_written_only_here():
    text = _read(CLIENT)
    assert "@Published private(set) var link = LinkAttempt()" in text
    # Every field write lives in `noteAttempt()`; `stop()` resets the whole
    # struct. Nothing else assigns into it.
    assert text.count("link.nextAttemptAt =") == 1
    assert text.count("link.waitSeconds =") == 1
    assert text.count("link.route =") == 1
    # A quiet check-in publishes nothing: each write sits under an inequality
    # guard, and the countdown's stamp (a fresh `Date()` every pass) only
    # while the phone is failing to reach the Mac.
    body = _body(text, "private func noteAttempt()")
    assert "if status != .live { link.nextAttemptAt =" in body
    assert "if link.waitSeconds != Int(seconds) { link.waitSeconds =" in body
    assert "if link.route != via { link.route =" in body
    assert "if link.failures != 0 { link.failures = 0 }" in body


def test_stop_clears_the_note():
    body = _body(_read(CLIENT), STOP_SIG)
    assert "link = LinkAttempt()" in body


# --- the bar invents nothing --------------------------------------------------


def test_the_bar_invents_nothing():
    bar = _struct(_read(BRAND), "ReconnectBar")
    assert "@State" not in bar
    assert "@ObservedObject" not in bar
    assert "+= 1" not in bar
    assert "Timer" not in bar


def test_the_failure_sentence_is_never_reworded():
    brand = _read(BRAND)
    # The client's sentence is handed to the page whole, under the title.
    view = _struct(brand, "ConnectingView")
    assert 'var sentence: String = ""' in view
    assert "detail: sentence.isEmpty ? ConnectingWords.keeps : sentence)" in view
    relay = _read(RELAY)
    trouble = relay[relay.index("enum Trouble {"):]
    trouble = trouble[:trouble.index("\n    init(")]
    literals = re.findall(r'"([^"]{12,})"', trouble)
    assert literals, "no Trouble sentences found to pin"
    for literal in literals:
        assert literal not in brand, literal


def test_the_away_badge_is_still_the_only_via_read_in_the_view_layer():
    brand = _read(BRAND)
    top = _read(TOP_BAR)
    # One comparison — the top bar's AWAY label — plus the away line's single
    # hand-off of `via` into `AwaySpan`, which owns the window's wording for
    # both the link panel and the profile. `ReconnectBar` is handed
    # `link.route` and reads no `via`.
    assert top.count("away.via == .relay") == 1
    assert top.count("via: away.via") == 1
    assert top.count("away.via") == 2
    assert "away.via" not in brand
    for text in (brand, top):
        assert "client.via" not in text
        assert "AwayState.shared.via" not in text
    bar = _struct(brand, "ReconnectBar")
    assert "away.via" not in bar
    app = _read(APP)
    assert "client.via" not in app
    assert "AwayState.shared.via" not in app


def test_the_state_says_its_name_in_words():
    brand = _read(BRAND)
    for phrase in ("RECONNECTING", "attempt ", "retry in ", "retrying now"):
        assert phrase in brand, phrase


def test_the_progress_is_determinate_and_silent_to_voiceover():
    bar = _struct(_read(BRAND), "ReconnectBar")
    assert "█" in bar and "░" in bar
    cells = bar[bar.index("Text(cells(remaining: left))"):]
    assert ".accessibilityHidden(true)" in cells[:400], cells[:400]


def test_the_first_connect_screen_shows_it_only_after_a_failure():
    view = _struct(_read(BRAND), "ConnectingView")
    # The genuine first wait is Dark Army's typed line, never a platform spinner.
    assert "ProgressView" not in view
    assert "AgentChatterView(.line, wait: .connecting" in view
    assert "ReconnectBar(" in view
    assert "link.failures > 0" in view
    # A failed attempt is named, and **Try again** stays the page's button.
    assert "title: ConnectingWords.failed" in view
    assert "title: ConnectingWords.tryAgain" in view
    assert "link.failures == 0" not in view
    assert "Theme." not in _struct(_read(BRAND), "ConnectingView")


def test_the_status_bar_renders_the_bar_rather_than_a_bare_sentence():
    app = _read(APP)
    # The first connect draws the bar; a link lost later is the top bar's
    # label and panel (`test_link_trouble_is_the_label_and_never_moves_the_page`).
    assert "ConnectingView(" in app
    assert app.count('"Could not reach the Mac."') == 1


# --- the check-in says which rung it is on ------------------------------------

POLL_SIG = ("private func poll(_ record: PairingRecord, "
            "probeHome: Bool = true) async {")
POLL_ONCE_SIG = ("private func pollOnce(_ record: PairingRecord, "
                 "probeHome: Bool = true) async {")
POLL_DIRECT_SIG = "private func pollDirect("
POLL_RELAY_SIG = "private func pollViaRelay("
SEED_SIG = "private func seedRouteFromLastPoll() {"


def _phase_strings(client: str) -> list[str]:
    """Every literal in `PhoneClient.Phase`'s table — the words the screens
    must never hold a copy of."""
    table = client[client.index("enum Phase {"):]
    table = table[:table.index("\n    }\n") + 1]
    literals = re.findall(r'"([^"\\\n]{12,})"', table)
    # `homeOther` interpolates a count, so its literal holds a `\(`; pin its
    # leading words as well, or it would be the one string not checked.
    literals += re.findall(r'"([^"\n]{12,}?)\s*\\\(', table)
    assert literals, "no Phase strings found to pin"
    assert any("another home address" in s for s in literals), literals
    return literals


def test_the_phase_is_written_in_one_place():
    text = _read(CLIENT)
    # The field lives on `LinkClock` (a rung flips twice per check-in and
    # must not publish the client); the client reads it through.
    assert 'var phase: String { clock.phase }' in text
    assert '@Published var phase = ""' in text
    # The declaration and `notePhase`'s one guarded write. Every rung goes
    # through `notePhase`, `stop()`'s reset too; nothing else assigns it.
    assert text.count("phase = ") == 2
    assert 'if clock.phase != shown { clock.phase = shown }' in text
    for path in (BRAND, APP, BACKGROUND, RELAY):
        assert "notePhase(" not in _read(path), path.name


def test_the_phase_is_stamped_at_every_rung():
    text = _read(CLIENT)
    direct = _body(text, POLL_DIRECT_SIG)
    assert "Phase.homeOnFile" in direct
    assert "Phase.homeOther(" in direct
    # The away probe behind a relay answer is worded by `pollOnce`, so the
    # walk itself stamps only on the home rule.
    assert "if patientFirst {" in direct
    relay = _body(text, POLL_RELAY_SIG)
    assert "notePhase(Phase.relayAsking)" in relay
    assert relay.index("Phase.relayAsking") < relay.index("channel.request(")
    once = _body(text, POLL_ONCE_SIG)
    assert "notePhase(Phase.homeProbe)" in once
    assert once.index("Phase.homeProbe") < once.index("pollDirect(")
    start = _body(text, START_SIG)
    assert "channel?.onSent = {" in start
    sent = start[start.index("channel?.onSent = {"):]
    sent = sent[:sent.index("\n        }") + 1]
    assert "notePhase(Phase.relayWaiting(rested:" in sent
    poll = _body(text, POLL_SIG)
    assert 'notePhase("")' in poll
    assert poll.index("await work.value") < poll.index('notePhase("")')
    stop = _body(text, STOP_SIG)
    assert 'notePhase("")' in stop
    assert "channel?.onSent = nil" in stop


def test_the_relay_says_when_the_mailbox_took_the_request():
    relay = _read(RELAY)
    assert "var onSent: (() -> Void)?" in relay
    assert relay.count("onSent?()") == 1
    line = _read(RELAY.with_name("MailboxLine.swift"))
    post = _body(line, "private func post(")
    # Only for the check-in's own frame, and only once the mailbox took it.
    assert "if question.turn == .checkIn { channel.tookFrame() }" in post
    assert post.index("guard code == 200") < post.index("channel.tookFrame()")
    # The background path words nothing and therefore hooks nothing.
    assert "onSent" not in _read(BACKGROUND)
    background = _body(_read(CLIENT), "func backgroundRefresh(")
    assert "onSent" not in background


def test_the_screens_draw_the_phase_and_hold_no_copy():
    brand = _read(BRAND)
    for name in ("ConnectingView", "ReconnectBar"):
        assert 'var phase: String = ""' in _struct(brand, name), name
    assert brand.count('var phase: String = ""') == 2
    assert _read(APP).count("phase: client.phase") == 1
    for literal in _phase_strings(_read(CLIENT)):
        assert literal not in brand, literal
    bar = _struct(brand, "ReconnectBar")
    # The countdown row is exactly today's once the attempt has ended.
    assert '"retrying now"' in bar
    assert "Text(cells(remaining: left))" in bar
    assert "phase.isEmpty" in bar
    view = _struct(brand, "ConnectingView")
    assert "Text(phase)" in view
    assert "phase: phase" in view


def test_a_cold_launch_reads_the_stored_route():
    text = _read(CLIENT)
    start = _body(text, START_SIG)
    assert "seedRouteFromLastPoll()" in start
    assert start.index("seedRouteFromLastPoll()") < start.index(
        "status = .connecting")
    seed = _body(text, SEED_SIG)
    assert "UserDefaults.standard.bool(forKey: Self.lastKnownAwayKey)" in seed
    assert "guard channel != nil" in seed
    assert "via = .relay" in seed
    assert "via = .lan" not in seed
    # The definition, `start()`, the lock-screen write's fresh client and
    # the voice ask's walk after its check-in.
    assert text.count("seedRouteFromLastPoll()") == 4


def test_the_cadence_is_still_untouched():
    test_the_poll_cadence_is_unchanged()
    text = _read(CLIENT)
    code = "\n".join(line for line in text.splitlines()
                     if not line.strip().startswith("//"))
    assert "jitter" not in code
    assert "backoff" not in code


# --- nothing else gains work --------------------------------------------------


def test_the_background_path_gains_nothing():
    background = _read(BACKGROUND)
    for token in ("LinkAttempt", "link.", "noteAttempt", "phase"):
        assert token not in background, token


def test_no_new_theme_token():
    """The reconnect bar adds no private color outside generated Signal."""
    token = re.compile(r"static let (\w+) = Color\(")
    phone = set(token.findall(_read(ROOT / "ios" / "BobPhone" / "SignalTokens.generated.swift")))
    panel = set(token.findall(
        _read(ROOT / "panel" / "Sources" / "BobPanel" / "SignalTokens.generated.swift")))
    assert phone, "no colour tokens parsed; the needle has rotted"
    assert phone == panel, phone ^ panel
    assert phone == {
        "canvas", "surface", "raised", "well", "text", "muted", "subtle",
        "accent", "accentInk", "line", "control", "attention", "danger",
        # UI audit F1/F2 (6 Dec 2026): the one alarm red, its ink and the
        # third text tier. The reconnect bar draws none of them.
        "needsYou", "onNeedsYou",
    }, "the generated Signal palette changed without revisiting reconnect"


# --- one connectivity banner (UI audit Q9) ------------------------------------


def test_every_link_state_draws_the_one_banner():
    """The held picture's banner: an icon, a line at `meta` (13pt, never the
    11pt micro), a tinted fill and one action, `Retry now`. The connecting
    page draws its wait from the new look's parts instead."""
    brand = _read(BRAND)
    banner = _struct(brand, "ConnectivityBanner<Line: View>")
    assert "Image(systemName: icon)" in banner
    assert ".font(Theme.Text.meta.mono())" in banner
    assert "Theme.Text.micro" not in banner
    assert "tint.opacity(0.12)" in banner
    # The press notes a Retry now for the phone's own usage (`PhoneAnalytics`)
    # and then runs the handed-in action, unchanged.
    assert "DecryptButton(actionTitle, action: {" in banner
    assert "PhoneAnalytics.shared.retryPressed()" in banner and "action()" in banner
    assert "@State" not in banner and "@ObservedObject" not in banner
    assert 'static let retryNow = "Retry now"' in brand
    held = _struct(brand, "HeldPictureBanner")
    assert "ConnectivityBanner(" in held
    assert "Theme.Text.micro" not in held
    # The wait is in the new look's inks, so it reads in light too.
    bar = _struct(brand, "ReconnectBar")
    assert "Look.warning" in bar
    assert "Theme.amber" not in bar and "Theme.dim" not in bar


def test_the_tab_root_hands_retry_and_pair_again_down():
    app = _read(APP)
    assert "Task { await client.refreshNow() }" in app
    assert app.count("onRetry: retryNow") == 1  # connecting
    top = _read(TOP_BAR)
    assert 'label: "Check again", action: retry' in top
    assert "Task { await client.refreshNow() }" in top
    # The lost pairing is one sheet whose Connect again forgets the record.
    assert "connectAgain: forget" in app
    assert "UnpairedPresenter()" in app
    # The old bare red sentence is gone from the status bar.
    assert "Theme.danger.opacity(0.12)" not in app


def test_link_trouble_is_the_label_and_never_moves_the_page():
    """A missed check-in once grew a banner in the top inset and pushed the
    page out from under the reader. The trouble is the top bar's label, and
    the details hang over the page on a press. Away, "quiet" waits for a whole
    mailbox cycle, not the home Wi-Fi's 12 s."""
    top = _read(TOP_BAR)
    assert ".lookBars(top: { bar }, bottom: { EmptyView() })" in top
    assert ".overlay(alignment: .top) { if showingLink { linkPanel } }" in top
    bar = top[top.index("private var bar: some View {"):top.index("private var isAway")]
    for banner in ("Banner(", "ReconnectBar(", "showingLink", "safeAreaInset"):
        assert banner not in bar, banner
    brand = _read(BRAND)
    assert "static func quietAfter(away: Bool) -> TimeInterval { away ? 60 : 12 }" in brand
    assert "LinkStanding.at(now, status: client.status," in top
    assert "if let window {" in top
