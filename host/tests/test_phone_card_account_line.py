"""The phone's card screen says which Claude account ran a card.

The daemon's `account_line` ("Ran on account Work", `launch_accounts.card_line`)
is decoded tolerantly and drawn verbatim by `statusSection`; the phone never
composes it. Contract: `docs/phone-contract.md`, *The card screen says which
account ran it*. The `swiftc` harness decodes a snapshot over `SOURCES`.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess

import pytest

from dark_army_daemon import launch_accounts
from tests.test_phone_action_queue import SOURCES
from tests import swift_build

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
MODELS = PHONE / "Models.swift"
CARD = PHONE / "CardDetailsPage.swift"
BOARD = PHONE / "BoardView.swift"
MAC_MODELS = ROOT / "panel" / "Sources" / "BobPanel" / "BoardModels.swift"
CONTRACT = ROOT / "docs" / "phone-contract.md"

LINE = "Ran on account Work"

HARNESS = r'''
import Foundation

enum PhoneClient {
    static let autostartSettlingKey = "board_autostart"
    static func parallelSettlingKey(_ root: String) -> String { "parallel:\(root)" }
}
enum PrepareRoute: Equatable { case mac, phone }
enum OutboxStore {
    static let backoffStart: TimeInterval = 10
    static let backoffCap: TimeInterval = 300
}

@main
enum Runner {
    @MainActor
    static func main() throws {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        let snap = try JSONDecoder().decode(Snapshot.self, from: data)
        for card in snap.board.cards {
            print("ACCOUNT \(card.id) [\(card.accountLine)] \(card.title)")
        }
    }
}
'''


def _read(path: pathlib.Path) -> str:
    return path.read_text()


@pytest.fixture(scope="module")
def account_bin(tmp_path_factory):
    folder = tmp_path_factory.mktemp("phone-card-account-line")
    sources = [str(PHONE / name) for name in SOURCES]
    return swift_build.build(sources, name="phone-card-account-line",
                             harness=HARNESS, harness_name="account_main.swift",
                             timeout=240, missing="fail", into=folder)


def _run(binary: pathlib.Path, cards: list[dict]) -> dict:
    home = binary.parent / "home"
    home.mkdir(exist_ok=True)
    payload = json.dumps({"board": {"available": True, "cards": cards}})
    proc = subprocess.run([str(binary)], input=payload, capture_output=True,
                          text=True, timeout=30, check=False,
                          env={**os.environ, "HOME": str(home)})
    assert proc.returncode == 0, proc.stderr or proc.stdout
    out = {}
    for line in proc.stdout.splitlines():
        key, _, rest = line.partition(" ")
        if key == "ACCOUNT":
            card_id, _, rest = rest.partition(" ")
            value, _, title = rest[1:].partition("] ")
            out[card_id] = (value, title)
    return out


def _status(card_src: str) -> str:
    """The Details page, where the status panel's lines went."""
    return card_src.split("var detailsPage: some View {", 1)[1]


# --- the rule, run ------------------------------------------------------------

def test_the_line_decodes_verbatim(account_bin):
    out = _run(account_bin, [{"id": "w", "account_line": LINE}])
    assert out["w"][0] == LINE


def test_absent_empty_and_wrongly_typed_lines_are_empty(account_bin):
    cards = [
        {"id": "absent", "title": "kept"},
        {"id": "empty", "title": "kept", "account_line": ""},
        {"id": "null", "title": "kept", "account_line": None},
        {"id": "int", "title": "kept", "account_line": 7},
        {"id": "list", "title": "kept", "account_line": ["x"]},
    ]
    out = _run(account_bin, cards)
    assert set(out) == {"absent", "empty", "null", "int", "list"}
    for card_id, (value, title) in out.items():
        assert value == "", card_id
        assert title == "kept", card_id


def test_a_run_account_alone_draws_nothing(account_bin):
    out = _run(account_bin, [{"id": "r", "run_account": "Work"}])
    assert out["r"][0] == ""


# --- source pins --------------------------------------------------------------

def test_the_decode_is_tolerant_by_source():
    models = _read(MODELS)
    for needle in ('case accountLine = "account_line"',
                   'accountLine = c.value(.accountLine, "")'):
        assert models.count(needle) == 1, needle


def test_the_line_sits_after_the_figures_and_before_the_issue():
    status = _status(_read(CARD))
    figures = status.index("runFiguresSupported")
    line = status.index("card.accountLine")
    issue = status.index("let issue = card.issue")
    assert figures < line < issue
    assert ".lineLimit(" not in status[figures:issue]


def test_the_board_tile_does_not_draw_it():
    assert _read(BOARD).count("accountLine") == 0


def test_the_card_screen_offers_no_verb_for_it():
    status = _status(_read(CARD))
    block = status[status.index("card.accountLine") - 80:
                   status.index("let issue = card.issue")]
    for banned in ("Button", "DecryptButton", "enqueue", "config_dir",
                   "folder", "email"):
        assert banned not in block, banned


def test_the_mac_has_the_same_key_and_default():
    mac = _read(MAC_MODELS)
    assert mac.count('case accountLine = "account_line"') == 1
    assert mac.count('accountLine = c.value(.accountLine, "")') == 1


def test_the_phone_draws_the_daemons_words_never_its_own():
    assert launch_accounts.card_line("Work") == LINE
    assert launch_accounts.card_line("") == ""
    assert "Ran on account" not in _read(MODELS)
    assert "Ran on account" not in _read(CARD)


def test_the_contract_names_the_line():
    contract = _read(CONTRACT)
    assert "account_line" in contract
    assert "## The card screen says which account ran it" in contract
