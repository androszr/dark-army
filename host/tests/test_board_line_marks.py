"""Both clients keep one mark order on the board's one-line card.

Source pins over `BoardCardView.lineMarks` (Mac) and `PhoneCardLine.marks`
(phone). Contract: `docs/phone-contract.md`, *The Board tab draws one line
per card*; `docs/context-panel.md`, *The board draws one line per card*.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAC = ROOT / "panel" / "Sources" / "BobPanel" / "BoardCardView.swift"
PHONE = ROOT / "ios" / "BobPhone" / "BoardView.swift"
PHONE_DOC = ROOT / "docs" / "phone-contract.md"
MAC_DOC = ROOT / "docs" / "context-panel.md"


def _body(path: pathlib.Path, signature: str) -> str:
    src = path.read_text()
    start = src.index(signature)
    end = src.index("\n    }\n", start)
    return src[start:end]


def _order(body: str) -> list[str]:
    return re.findall(r'out\.append\("([A-Z ]+)"\)', body)


def _mac() -> list[str]:
    return _order(_body(MAC, "static func lineMarks("))


def _phone() -> list[str]:
    return _order(_body(PHONE, "static func marks("))


def test_clients_share_one_order():
    mac = [m for m in _mac() if m != "ENDED"]
    phone = [m for m in _phone() if m not in ("DELETING", "NOTICE")]
    assert mac == phone
    assert "NEEDS YOU" in mac and "ATTENTION" in mac


def test_needs_you_and_attention_sit_in_place_on_both():
    for seq in (_mac(), _phone()):
        assert seq.index("REVIEW") < seq.index("NEEDS YOU") < seq.index("REFUSED")
        assert seq.index("REFUSED") < seq.index("ATTENTION")
        assert seq.index("ATTENTION") < seq.index("STARTING")


def test_docs_list_every_word():
    phone_doc = PHONE_DOC.read_text()
    mac_doc = MAC_DOC.read_text()
    for word in _phone():
        assert word in phone_doc, word
    for word in _mac():
        assert word in mac_doc, word


def test_phone_reads_the_bucket_never_the_lost_session_bit():
    body = _body(PHONE, "static func marks(")
    assert 'bucket == "waiting"' in body
    assert 'bucket == "running"' in body
    assert "needsYou" not in body


def test_the_change_risk_word_holds_its_place_after_review_on_both():
    """The label is appended by a variable, which `_order` cannot see, so its
    place is pinned by the call that builds it: after the `"REVIEW"` append
    and before `"NEEDS YOU"`, in both bodies."""
    for path, signature, call in (
            (MAC, "static func lineMarks(", "if let risk { out.append(risk) }"),
            (PHONE, "static func marks(", "ChangeRiskLabel.word(")):
        body = _body(path, signature)
        assert call in body, path
        assert (body.index('out.append("REVIEW")') < body.index(call)
                < body.index('out.append("NEEDS YOU")')), path
    assert "ChangeRiskLabel.word(" in MAC.read_text()
