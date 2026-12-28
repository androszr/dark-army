"""The phone's copy of the Mac's diary, drawn in Catch up — source pins.

`LogEntry` decodes every key the daemon publishes (`event_log.PUBLISHED_KEYS`
is imported, so the two cannot drift apart silently); the client asks for the
diary as the sealed `log` kind on both legs and defines `fetchLog` exactly
once; Agents calls it and offers Catch up once; the widget, the background
check-in and the push code never touch it; and the view composes no sentence
of its own.
"""

from __future__ import annotations

import re
from pathlib import Path

from dark_army_daemon import event_log

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
MODELS = PHONE / "Models.swift"
CLIENT = PHONE / "Client.swift"
FLEET = PHONE / "FleetView.swift"
CATCH_UP = PHONE / "CatchUpView.swift"
TIMELINE = PHONE / "CatchUpTimeline.swift"
REFRESH = PHONE / "BackgroundRefresh.swift"
PUSH = PHONE / "Push.swift"
WIDGET_DIR = ROOT / "ios" / "BobPhoneWidget"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def _block(text: str, start: str) -> str:
    """The braces-balanced block that opens at the first `start`."""
    i = text.index(start)
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[i:j + 1]
    raise AssertionError(f"unbalanced block at {start!r}")


def test_log_entry_names_every_published_key():
    keys_block = _block(_block(_read(MODELS), "struct LogEntry"), "enum CodingKeys")
    for key in event_log.PUBLISHED_KEYS:
        if "_" in key:
            assert f'= "{key}"' in keys_block, key
        else:
            assert re.search(rf"\b{key}\b", keys_block), key
    assert _read(MODELS).count("struct LogEntry") == 1


def test_log_entry_detail_is_stringified_scalars():
    models = _read(MODELS)
    assert "struct LogScalar" in models
    assert "[String: LogScalar]" in _block(models, "struct LogEntry")
    assert "struct LogPage" in models


def test_the_client_asks_for_the_log_kind_on_both_legs():
    client = _read(CLIENT)
    assert client.count("func fetchLog(") == 1
    body = _block(client, "func fetchLog(")
    assert 'channel.request(kind: "log"' in body
    assert 'kind: "log", body: body, host:' in body
    assert "knowsItIsAway" in body
    assert "since=" in body
    assert "forgetOnProof(answer.goodbye)" in body   # a proven goodbye alone, as pollUsage does


def test_the_log_is_fetched_behind_both_polls_and_on_the_fleet_tab():
    client = _read(CLIENT)
    assert "await fetchLog(host: host)" in _block(client, "private func pollDirect(")
    assert "await fetchLog()" in _block(client, "private func pollViaRelay(")
    assert "client.fetchLog(force: true)" in _read(FLEET)
    assert "CatchUpView(client: client)" in _read(FLEET)
    assert "client.fetchLog(force: true)" in _read(CATCH_UP)


def test_the_background_run_never_fetches_it():
    client = _read(CLIENT)
    assert "backgroundRun = true" in _block(client, "func backgroundRefresh(")
    assert "!backgroundRun" in _block(client, "func fetchLog(")
    for path in [REFRESH, PUSH, *sorted(WIDGET_DIR.glob("*.swift"))]:
        text = _read(path)
        assert "fetchLog" not in text, path
        assert "/api/log" not in text, path


def test_un_pairing_clears_the_log():
    assert "log = []" in _block(_read(CLIENT), "private func forgetPairing()")


def test_the_view_composes_no_sentence():
    """A diary row's sentence is the Mac's `text`, drawn as it came."""
    assert "row.text = line.text" in _read(TIMELINE)
    view = _read(CATCH_UP)
    assert "Text(row.text)" in view
    for composed in ('" started', '" finished', "Trouble."):
        assert composed not in view + _read(TIMELINE), composed


def test_the_fleet_tab_offers_catch_up_once():
    """One Catch up row, at the foot of Agents (the Filter menu offers it
    too). Exactly one, not zero: losing the row is as wrong as doubling it."""
    hits = {path.name: _read(path).count('title: "Catch up"')
            for path in sorted(PHONE.glob("*Views.swift"))}
    assert hits.get("AgentsListViews.swift") == 1, hits
    assert _read(FLEET).count("AgentsFoot(") == 1


def test_the_view_routes_to_agents_and_cards():
    view = _read(CATCH_UP)
    assert "sheets.show(.agent(agent, category))" in view
    assert "sheets.show(.card(card))" in view
