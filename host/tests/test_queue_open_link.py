"""The queue's Open button on both clients
(`plans/2026-12-22-questions-stay-until-answered.md`): the item decodes with
and without `link` / `ready`, and the link is checked again in the client,
under `swiftc`."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "panel" / "Sources" / "BobPanel" / "ChiefAgent.swift"
PHONE = ROOT / "ios" / "BobPhone" / "Models.swift"


def _block(text: str, head: str) -> str:
    """The top-level declaration starting `head`, to its closing brace."""
    start = re.search(r"(?m)^" + re.escape(head) + r"\b", text).start()
    depth = 0
    for i in range(text.index("{", start), len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[start:i + 1]
    raise AssertionError(head)


def test_open_the_card_opens_the_card_window():
    """The queue is drawn outside the board, where a board reveal shows
    nothing."""
    text = (MAC.parent / "PanelView.swift").read_text()
    closure = text[text.index("onOpenCard: { id in"):][:300]
    assert "board.openEditor(card, client: client)" in closure
    assert "showCard(" not in closure


def test_the_link_check_is_the_same_on_both_clients():
    assert (_block(MAC.read_text(), "enum ChiefLink")
            == _block(PHONE.read_text(), "enum ChiefLink"))


@pytest.mark.parametrize("path,names", [
    (MAC, ("ChiefAsk", "ChiefAskPart", "ChiefAskPartLossy",
           "ChiefAskOptionLossy")),
    (PHONE, ("ChiefQueueItem", "ChiefQueuePart", "ChiefQueuePartLossy",
             "ChiefQueueOptionLossy")),
], ids=("mac", "phone"))
def test_the_item_decodes_and_the_link_is_checked(tmp_path, path, names):
    text = path.read_text()
    item = names[0]
    source = tmp_path / "Source.swift"
    source.write_text("\n\n".join(
        ["import Foundation",
         "extension KeyedDecodingContainer {\n"
         "    func value<T: Decodable>(_ key: Key, _ fallback: T) -> T {\n"
         "        ((try? decodeIfPresent(T.self, forKey: key)) ?? nil) "
         "?? fallback\n    }\n}",
         _block(text, "enum ChiefLink")]
        + [_block(text, f"struct {name}") for name in names]))
    harness = f'''
import Foundation
func decode(_ json: String) -> {item} {{
    try! JSONDecoder().decode({item}.self, from: Data(json.utf8))
}}
let old = decode(#"{{"id":"a","question":"q"}}"#)
precondition(old.link == "" && old.ready == "" && old.cardId == "")
let new = decode(#"{{"id":"a","question":"q","link":"https://x.io/d","ready":"design","card_id":"c"}}"#)
precondition(new.link == "https://x.io/d" && new.ready == "design" && new.cardId == "c")
precondition(ChiefLink.label(ChiefLink.url(new.link)!) == "Open \\u{{00B7}} x.io")
for bad in ["", "http://x.io", "file:///tmp/a", "https://", "https://u@x.io/",
            "https://x.io/a b", "https://x.io/\\n", "javascript:alert(1)",
            "https://x.io/" + String(repeating: "a", count: 500),
            "https://x%2Eio/", "https://x.io%00.evil.io/"] {{
    precondition(ChiefLink.url(bad) == nil, bad)
}}
print("ok")
'''
    binary = swift_build.build([source], name="queue_link", harness=harness)
    ran = subprocess.run([str(binary)], capture_output=True, text=True,
                         timeout=60)
    assert ran.returncode == 0 and ran.stdout.strip() == "ok", ran.stderr
