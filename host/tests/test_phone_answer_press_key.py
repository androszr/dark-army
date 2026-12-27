"""An answer pressed on the phone keeps its SENDING… mark when the box is
rebuilt mid-press.

`AnswerBox` remembered the pressed control only in `@State`. Comm's chat
reloads under its ask card ("loading the conversation…"), which rebuilds the
box: the press stayed queued but both buttons went back to their own words,
the press looked lost, and a second tap met the queue's dedupe ("That press
is already in the queue"). The box now falls back to the queued press itself
(`AnswerPressKey`, `PhoneClient.queuedReceipt`).
"""

from __future__ import annotations

from pathlib import Path

PHONE = Path(__file__).resolve().parents[2] / "ios" / "BobPhone"


def test_the_pressed_control_is_read_off_the_queue_when_state_is_gone():
    box = (PHONE / "AnswerBox.swift").read_text()
    assert "private func sending(_ key: String) -> Bool { pressedKey == key && busy }" in box
    i = box.index("private var pressedKey: String?")
    body = box[i: box.index("private func sending(", i)]
    assert "if let sendingKey { return sendingKey }" in body
    assert "client.queuedReceipt(for: agent.sessionId)" in body
    assert "AnswerPressKey.key(" in body


def test_the_rule_maps_every_verb_the_box_sends_to_its_own_key():
    box = (PHONE / "AnswerBox.swift").read_text()
    rule = box[box.index("enum AnswerPressKey"):]
    for key in ('"opt:\\(index)"', '"all"', '"reply:\\(text)"', '"send"'):
        assert key in rule, key
    assert 'fields["question_id"] == questionId' in rule
    # The offered reply buttons are the ones that wear their own mark; an
    # answer is drawn as held, then sent, by `AskPress`.
    assert 'sendingKey = busy ? "reply:\\(label)" : nil' in box
    assert "AnswerPressKey.key(action: receipt.action" in box


def test_the_client_hands_out_the_marked_press():
    client = (PHONE / "Client.swift").read_text()
    i = client.index("func queuedReceipt(for scope: String) -> Receipt?")
    assert "ReceiptLedger.marked(for: scope, in: receipts.receipts)" in client[i: i + 300]
