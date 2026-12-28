"""The phone's top bar: a plus for new cards, a profile screen holding un-pair.

Pins for `plans/2026-08-31-phone-top-bar-plus-and-profile.md`. Originally the top bar's
`⋯` menu is gone and with it the bar's own forget dialog; two buttons sit at
the trailing end of every tab's bar — plus first, person rightmost — each a
44×44 target; the board's `+ NEW` chip is gone so the composer has exactly one
entry point; and the profile screen carries what the menu used to (Forget this
Mac, behind the same are-you-sure) plus the pairing's addresses, the connection
state and a ticking last-heard line.

A **Python** lint over the Swift source, `test_phone_theme_drift.py`'s
pattern: `ios/` has no test target by explicit decision, and `cd host &&
.venv/bin/pytest` is the suite that actually runs on this machine.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

BRAND_BAR = ROOT / "ios" / "BobPhone" / "BrandBar.swift"
APP = ROOT / "ios" / "BobPhone" / "BobPhoneApp.swift"
TOP_BAR = ROOT / "ios" / "BobPhone" / "PhoneTopBar.swift"
MENU = ROOT / "ios" / "BobPhone" / "MenuView.swift"
BOARD = ROOT / "ios" / "BobPhone" / "BoardView.swift"
PROFILE = ROOT / "ios" / "BobPhone" / "ProfileView.swift"
SETTINGS_PAGES = PROFILE.parent / "SettingsPages.swift"
PHONE_DIR = ROOT / "ios" / "BobPhone"

# The dialog wording, moved verbatim from the old bar menu — a person who has
# read one confirmation must recognise the other.
DIALOG_MESSAGE = "The phone forgets its key; pair again from the Mac's Devices menu."


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def _tab_root_segment() -> str:
    """The `PhoneTabRoot` struct's own source, not the whole file."""
    text = _read(APP)
    match = re.search(r"struct PhoneTabRoot\b.*", text, re.S)
    assert match, "no PhoneTabRoot struct in BobPhoneApp.swift"
    return match.group(0)


def _content_view_segment() -> str:
    """`ContentView`'s source, ending where `PhoneTabRoot` begins."""
    text = _read(APP)
    match = re.search(r"struct ContentView\b.*?(?=struct PhoneTabRoot\b)", text, re.S)
    assert match, "ContentView must precede PhoneTabRoot in BobPhoneApp.swift"
    return match.group(0)


# ---------------------------------------------------------------- the bar


def test_the_ellipsis_menu_is_gone_from_the_bar():
    text = _read(TOP_BAR)
    assert "ellipsis" not in text
    assert "Menu {" not in text
    assert "confirmingForget" not in text
    assert "confirmationDialog" not in text


def test_the_bar_no_longer_knows_how_to_forget():
    text = _read(TOP_BAR)
    assert "Forget this Mac" not in text
    # It only hands `onForget` to the composer it pushes.
    assert "onForget()" not in text


def test_the_bar_has_the_mask_one_label_and_one_button():
    # The mask, the label and a plus, or a refresh while the Mac is silent.
    # Settings moved behind the mask and usage into the Dashboard.
    text = _read(TOP_BAR)
    assert "LookTopBar(lead: pushes == .menu ? .menuOpen(onMask) : .menu(onMask)," in text
    assert "pill: LookPill(kind:" in text
    assert text.count('symbol: "plus"') == 1
    assert text.count('symbol: "arrow.clockwise"') >= 1
    assert '"person"' not in text
    assert "UsageRing" not in text
    # The plus goes away when the away window has lapsed, or unpaired.
    assert "guard state != .unpaired, away.canAct else { return [] }" in text


def test_the_bar_is_the_shared_look_bar():
    # The finger-sized targets are `LookTopBar`'s own.
    text = _read(TOP_BAR)
    assert ".lookBars(top: { bar }, bottom: { EmptyView() })" in text
    assert "NavigationLink" not in text


def test_the_unpaired_panel_is_broken_and_promises_nothing():
    text = _read(TOP_BAR)
    panel = text[text.index("private func panel(at"):text.index("private func line(")]
    assert "let broken = silent || state == .unpaired" in panel
    assert 'Image(systemName: broken ? "wifi.slash"' in panel
    assert ".foregroundStyle(broken ? Look.warning : Look.accent)" in panel
    # Nothing is sent without a pairing, so no line says it will be; a
    # stopped press did stop, and is still said.
    assert ("if waiting > 0, state != .unpaired "
            "{ line(PillRule.waitingLine(waiting)) }") in panel
    assert "if stopped > 0 { line(PillRule.stoppedLine(stopped)) }" in panel
    # A refusal nobody can prove: the words and a plain press that asks
    # first. The lost pairing's own button above is as it was.
    assert "client.doorRefuses, silent || state == .connecting" in panel
    # The question never outlives the refusal, on either screen it is asked.
    assert "if !client.doorRefuses { confirmingReconnect = false }" in text
    assert ("if !doorRefuses { confirmingReconnect = false }"
            in _read(TOP_BAR.parent / "BrandBar.swift"))
    assert "line(DoorRefusal.words)" in panel
    assert "role: .plain,\n                                                  action: { confirmingReconnect = true })" in panel
    assert ".doorRefusalConfirmation(isPresented: $confirmingReconnect," in text
    assert panel.count("action: onForget") == 1
    brand = _read(BRAND_BAR)
    assert "role: .destructive" in brand and "DoorRefusal.keepTrying" in brand


# ---------------------------------------------------------------- the tabs


def test_the_bar_owns_its_destinations_per_page():
    # `@State` on ContentView would be one switch shared by every stack —
    # setting it would push the destination in every tab at once.
    text = _read(TOP_BAR)
    assert "@State private var composing = false" in text
    assert "@State private var showingNeedsYou = false" in text
    assert "ComposerView(client: client, outbox: outbox" in text
    assert "NeedsYouView(client: client, page: pushes ?? tab)" in text
    content_view = _content_view_segment()
    assert "composing" not in content_view
    assert "navigationDestination" not in content_view
    # Settings is the Menu's push.
    assert "ProfileView(client: client, pairing: pairing" in _read(MENU)


def test_every_tab_gets_the_same_chrome():
    content_view = _content_view_segment()
    for tab in (".dashboard", ".board", ".chief", ".fleet"):
        assert f"page({tab})" in content_view, tab
    assert "PhoneTabRoot(tab: tab," in content_view
    assert ".modifier(PhoneTopBar(tab: tab, answersSignals: true" in _tab_root_segment()
    assert ".modifier(PhoneTopBar(tab: host," in _read(MENU)
    app = _read(APP)
    match = re.search(r"enum PhoneTab.*?\n\}", app, re.S)
    assert match, "no enum PhoneTab"
    chunk = match.group(0)
    # `comm` stays a case so an old name lands on the Menu's Comm.
    assert chunk.count("case ") == 3
    assert "case dashboard, fleet, board, chief, menu" in chunk


def test_forget_stops_the_poller_before_clearing_the_record():
    # `client.stop()` first, so a pull-to-refresh on a screen being torn
    # down cannot reach the Mac.
    text = _read(APP)
    match = re.search(r"func forget\(\)\s*\{(.*?)\}", text, re.S)
    assert match, "no forget() on ContentView"
    body = match.group(1)
    assert body.index("client.stop()") < body.index("pairing.clear()")


# ---------------------------------------------------------------- the board


def test_the_board_lost_its_new_chip():
    # The composer has exactly one entry point: the top bar's plus.
    text = _read(BOARD)
    assert "+ NEW" not in text
    assert "ComposerView" not in text


# ---------------------------------------------------------------- the profile


def test_the_profile_shows_the_three_sections():
    text = _read(SETTINGS_PAGES)
    for title in ("This phone", "Paired Mac", "Connection"):
        assert f'"{title}"' in text, title


def test_the_profile_shows_the_live_address_and_identity():
    text = _read(SETTINGS_PAGES)
    # `promote` rewrites `record.host`, so showing it is showing the live
    # polling address; the record stores no device name to prefer.
    assert "record.host" in text
    assert "record.hosts" in text
    assert "record.deviceId" in text
    assert "UIDevice.current.name" in text


def test_the_last_heard_line_ticks_alone():
    # The one clock wraps only the text that changes.
    text = _read(PROFILE)
    assert "TimelineView(.periodic" in text
    assert "client.lastHeard" in text


def test_forget_moved_to_the_profile_with_its_wording():
    text = _read(PROFILE)
    assert text.count("Forget this Mac") >= 2  # row/button + dialog
    assert DIALOG_MESSAGE in _read(SETTINGS_PAGES.parent / "SettingsRules.swift")
    assert "Keep it" in text
    assert "onForget" in text


def test_the_profile_never_renders_the_pairing_secret():
    assert "token" not in _read(PROFILE)
    assert "Token" not in _read(PROFILE)


# ---------------------------------------------------------------- refusals


def test_no_manual_poll_button_appeared():
    # A "Sync now" button was offered and declined. Pull-to-refresh stays as
    # the way to nudge a poll: the refreshNow call-site count is frozen.
    # Nine today: Catch Up resolves its target after one shared refresh.
    # It was ten until `post`'s three post-write refreshes moved
    # to `refreshAfterWrite` (2 Sep 2026) — a write's refresh has to be a read
    # made *after* the write, and the plain join is not — leaving seven real
    # mentions plus the one in that helper's own doc comment. None of them is
    # a button, and `refreshNow` itself is unchanged.
    # Ten since 5 Sep 2026: the pipeline screen's own pull-to-refresh.
    # Nineteen since 3 Dec 2026: the phone usability pass put pull-to-refresh
    # (`.refreshable { await client.refreshNow() }`) on Comm, Terminals,
    # Review, Review run, Rebuild, the project screen, the card screen and
    # the agent screen's two pages; still no button.
    # Twenty since 3 Dec 2026: the new-terminal screen looks for the agent it
    # just started with `client.refreshNow()`; still no button.
    # Twenty-one since 5 Dec 2026: Comm's chat pulls to refresh on its own
    # scroll view; still no button. Nineteen once the Review and Review run
    # screens left the phone with their two pulls.
    # Twenty since 6 Dec 2026 (UI audit Q9): the connectivity banner's
    # `Retry now`, one call in the tab root (`retryNow`). It is drawn only
    # while the Mac has gone quiet, the picture is held or the link is
    # down — never while polls are landing — so it is the banner's way out
    # of a broken state, not a standing Sync button.
    # Twenty-one since 12 Dec 2026: the dashboard pulls to refresh, like
    # every other tab; still no button.
    # Twenty-two since 8 Dec 2026: the Flags screen pulls to refresh; still no
    # button.
    # Twenty-three since 13 Dec 2026: the Accounts page pulls to refresh too.
    # Twenty-four since 20 Dec 2026: the Chief Agent tab's closed state
    # pulls to refresh like every other tab; still no button.
    # Twenty-five since the top bar replaced the identity bar: its one retry
    # (the refresh button while the Mac is silent and the link panel's
    # `Check again`), drawn beside the tab root's connecting `retryNow`.
    # Twenty-seven since the redesign's step 3: the Dashboard's `Try now` on
    # its not-answering card, and Needs you's empty page pulls like its list.
    # Twenty-six since the redesign's step 6: the Board's list and its two
    # `Try again` buttons; the pipeline page and its pull are gone.
    # Twenty-five since the redesign's step 10a: the Accounts, Rebuild and
    # Flags pulls are Your Mac's and Advanced's two.
    # Twenty-six since step 10b: the access log pulls for its alerts.
    count = sum(
        text.count("refreshNow")
        for path in sorted(PHONE_DIR.glob("*.swift"))
        for text in [path.read_text()]
    )
    assert count == 26, f"refreshNow appears {count} times; the frozen count is 26"
