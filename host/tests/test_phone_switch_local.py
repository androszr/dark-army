"""Source-contract pins over `ios/BobPhone` for Switch to local model
(`test_phone_low_priority.py`'s shape): the action name, the decode keys, the
button's gate and that the verb never joined `settlingActions`."""
from pathlib import Path

PHONE = Path(__file__).resolve().parents[2] / "ios" / "BobPhone"


def _read(name: str) -> str:
    path = PHONE / name
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def test_the_action_name_is_the_daemons():
    actions = _read("Actions.swift")
    assert 'static let switchLocal = "switch_local"' in actions
    assert "switch_to_local" in actions


def test_the_agent_decodes_both_keys_with_defaults():
    models = _read("Models.swift")
    assert 'case canSwitchLocal = "can_switch_local"' in models
    assert 'case switchLocalOffer = "switch_local_offer"' in models
    assert "canSwitchLocal = c.value(.canSwitchLocal, false)" in models
    assert 'switchLocalOffer = c.value(.switchLocalOffer, "")' in models


def test_the_box_is_gated_on_the_flag_and_presses_the_verb():
    rule = _read("NeedsYouView.swift")
    assert "if agent.canSwitchLocal { verbs.append(.switchLocal) }" in rule
    assert "case .switchLocal: return PhoneActions.switchLocal" in rule
    sheet = _read("AgentSheetViews.swift")
    offers = sheet.split("private var limitOffers", 1)[1].split("private var latest", 1)[0]
    assert "if agent.canSwitchLocal" in offers
    assert "offer(agent.switchLocalOffer, verb: .switchLocal)" in offers
    assert "AgentPresses.shared.press(verb" in _read("AgentDetailView.swift")



def test_needs_you_offers_it_on_the_flag_and_appends_the_case():
    view = _read("NeedsYouView.swift")
    assert "if agent.canSwitchLocal { verbs.append(.switchLocal) }" in view
    assert "dismissFinished, switchLocal" in view
    assert "case .switchLocal: return PhoneActions.switchLocal" in view


def test_the_arm_slot_exists_and_is_cleared():
    arm = _read("Arm.swift")
    assert arm.count("case switchLocal") == 1
    assert arm.count("case .switchLocal") == 2
    assert "@Published private(set) var switchLocal: String?" in arm
    assert arm.count("switchLocal = nil") == 2


def test_the_verb_is_not_a_settling_action():
    client = _read("Client.swift")
    assert "switchLocal" not in client
    assert "PhoneActions.switchLocal" in _read("Receipts.swift")
