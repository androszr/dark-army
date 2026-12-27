"""Pins for the phone's "Needs you" tab and its one answer surface.

The iOS scheme (`BobPhoneTests`) owns projection and decode fixtures;
this file is the host-suite source pin: answer ownership, reach, the
shared count consumers, and the decision-list topology. A moved file or
an emptied pin must fail loudly.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
API = ROOT / "host" / "dark_army_daemon" / "api_server.py"
DAEMON = ROOT / "host" / "dark_army_daemon" / "daemon.py"
STATS = ROOT / "host" / "dark_army_daemon" / "session_stats.py"

NEEDS = PHONE / "NeedsYouView.swift"
ANSWER = PHONE / "AnswerBox.swift"
MODELS = PHONE / "Models.swift"
ACTIONS = PHONE / "Actions.swift"
APP = PHONE / "BobPhoneApp.swift"
DETAIL = PHONE / "AgentDetailView.swift"
PBXPROJ = ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj"

#: The keys `session_stats.question_from_tool_input` builds the dict with.
QUESTION_KEYS = ("text", "options", "details", "header", "id", "multi_select")


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


@pytest.mark.parametrize("path", [NEEDS, ANSWER, MODELS, ACTIONS, APP, DETAIL,
                                  API, DAEMON, STATS, PBXPROJ])
def test_pin_files_exist(path):
    """A missing file is a failure, never a skip."""
    assert path.is_file(), f"missing file: {path}"


def test_the_tab_draws_the_projected_decision_list():
    """One entry per row, no headings: an ask is its card with its buttons,
    everything else a row that opens the agent or card screen; it reuses
    neither the fleet's row nor the board's tile."""
    source = _read(NEEDS)
    assert "client.decisionItems" in source
    assert "ForEach(items)" in source
    assert "PhoneInbox.groups" not in source
    assert "AskCard(item: item" in source
    assert "AskRow(item: item" in source
    assert "PhoneProcessRow" not in source
    assert "PhoneBoardCard" not in source
    assert "AnswerBox(" not in source
    assert "PhoneInboxRoute.open" in source
    assert "return .card(card)" in source
    assert "return .agent(agent, category)" in source
    assert "sheets.show(sheet)" in source
    assert "swipeActions(edge: .trailing" in source


def test_the_dashboard_tab_is_first_in_the_bar_and_badged():
    """The Dashboard took Needs you's place in the bar on 6 Dec 2026 and
    pushes the full list on its own stack; since 22 Dec 2026 it is the first
    tab, the Chief Agent's tab carries the Needs you badge, and Fleet is no
    tab."""
    source = _read(APP)
    assert 'Label("Dashboard"' in source
    assert 'Label("Needs you"' not in source
    assert ".badge(client.needsYouCount)" in source
    assert "DashboardView(client: client)" in source
    dashboard = _read(PHONE / "DashboardView.swift")
    assert "NeedsYouView(client: client)" in dashboard
    assert ".navigationDestination(isPresented: $showingInbox)" in dashboard
    # Both branches hold Dashboard, Chief, Board, Agents, Search, in order,
    # and each badges the Dashboard once, where the list is.
    for start, end in (("private var liquidTabs", "private var classicTabs"),
                       ("private var classicTabs", "private var dashboardPage")):
        body = source[source.index(start):source.index(end)]
        order = [re.search(rf"\b{label}\b", body).start() for label in (
            "dashboardPage", "chiefPage", "boardPage", "agentsPage", "searchPage")]
        assert order == sorted(order)
        assert body.count("badge(client.needsYouCount)") == 1
        assert body.index("badge(client.needsYouCount)") < body.index("chiefPage")
    assert source.count("badge(client.needsYouCount)") == 2
    assert 'Label("Menu"' not in source and 'Label("Fleet"' not in source


def test_agent_question_decodes_every_key_the_daemon_publishes():
    stats = _read(STATS)
    source = _read(MODELS)
    block = source.split("struct AgentQuestion", 1)[1].split("\n}", 1)[0]
    for key in QUESTION_KEYS:
        assert f'"{key}"' in stats or f"'{key}'" in stats, (
            f"{key!r} is not built by session_stats.py — the phone must not "
            "invent fields the Mac does not publish")
        # A snake_case wire key is a camelCase Swift case with a raw value
        # (`case multiSelect = "multi_select"`); the plain keys match as is.
        assert re.search(rf"\bcase {key}\b", block) or f'= "{key}"' in block, (
            f"AgentQuestion does not decode {key!r}")
    # Tolerant decode is the house rule.
    assert "try c.decode(" not in block
    assert block.count("c.value(") == len(QUESTION_KEYS)


def test_the_option_buttons_are_gated_on_can_type():
    source = _read(ANSWER)
    # One branch: a dialog the Mac cannot type into draws words and why, and
    # every button lives in the other half.
    parts = source.split("private var sheetParts", 1)[1].split("private func questionText", 1)[0]
    assert re.search(r"if !agent\.canType \{\s*\n\s*captions\s*\n\s*\} else \{", parts)
    captions = source.split("private var captions", 1)[1].split("// MARK:", 1)[0]
    assert "AskRules.cannotType" in captions
    assert "LookOptionButton" not in captions and "DecryptButton" not in captions


def test_the_answer_carries_all_three_fields_the_daemon_parses():
    source = _read(ANSWER)
    post = source.split("private static func pickFields", 1)[1].split("\n    }\n", 1)[0]
    for field in ("session_id", "question_id", "option_index"):
        assert f'"{field}"' in post, f"{field} is not sent with the answer"
    # The question's own id, not an empty string: that match is what catches a
    # stale snapshot pointing the index at a different answer.
    held = _read(PHONE / "AskPress.swift")
    assert "question: question.id" in held
    # Zero-based, matching `0 <= option_index < len(options)` on the Mac.
    assert "String(index)" in post


def test_the_answer_is_never_arm_gated():
    source = _read(ANSWER)
    # The product name `Dark Army` contains `Arm`, and it is a label rather
    # than a gate — so it comes out before the check, which is otherwise the
    # one it always was.
    source = source.replace("Dark Army", "")
    assert "Arm" not in source, (
        "arming is for destructive verbs; a two-press answer is friction on "
        "the one path this exists to make fast")


def test_answer_box_is_the_only_file_that_posts_the_verb():
    files = sorted(PHONE.glob("*.swift"))
    assert files, "no Swift sources under ios/BobPhone"
    # The posting shape, not the bare token: `Client.swift` names the verb
    # in `answerHoldActions` (the answer hold, `test_phone_answer_hold.py`)
    # without ever posting it.
    posting = [p.name for p in files
               if "action: PhoneActions.answerQuestion" in p.read_text()]
    assert posting == ["AnswerBox.swift"], posting
    # And the detail screen no longer keeps a second copy of the reply shapes.
    detail = _read(DETAIL)
    assert "AnswerBox(agent:" in _read(PHONE / "AgentSheetViews.swift")
    assert "private var replyBox" not in detail


def test_the_verb_is_a_chosen_phone_verb_at_both_ends():
    assert 'static let answerQuestion = "answer_question"' in _read(ACTIONS)
    api = _read(API)
    chosen = api.split("LAN_ACTIONS = (", 1)[1].split(")", 1)[0]
    assert '"answer_question"' in chosen, "the verb is not in LAN_ACTIONS"
    # And `_lan_run` has a branch for it that reaches the guarded coroutine.
    branch = api.split('if action == "answer_question":', 1)[1]
    assert "self._answer_question(" in branch.split("if action in (", 1)[0]


def test_the_daemon_s_guards_are_untouched():
    """The safety argument for this whole feature lives in `answer_question`."""
    source = _read(DAEMON)
    body = source.split("    async def answer_question(", 1)[1]
    body = body.split("\n    async def answer_permission(", 1)[0]
    assert "_prompts_by_session()" in body, "the permission-prompt refusal is gone"
    assert "_session_waiting_on_question" in body, "the waiting re-check is gone"
    assert "question_id != held_id" in body, "the question_id match is gone"
    assert "option_index < len(options)" in body, "the index bound is gone"


def test_the_phone_choices_are_a_set_per_question():
    """TestFlight 33964826206: `choices` was typed `[Int: Int]` while
    `AnswerDrafts` stores `[Int: Set<Int>]`. The Mac panel compiles locally;
    the phone only archives in CI. Pin the type so a drift is a host-suite
    failure, not an archive."""
    source = _read(ANSWER)
    assert "private var choices: [Int: Set<Int>]" in source
    assert "private var choices: [Int: Int]" not in source


def test_a_chosen_toggle_tells_voiceover_it_is_selected():
    """A multi-question pick is drawn as a tick and a tint. VoiceOver needs the trait, or every option reads identically and
    the chosen one is unfindable."""
    source = _read(ANSWER)
    assert "let ticked = picked.contains(at)" in source
    assert "checked: ticked" in source
    assert ".accessibilityAddTraits(checked ? .isSelected : [])" in _read(PHONE / "LookCards.swift")


# ── the blocked row says what it is blocked on ───────────────────────────────

def test_a_blocked_row_names_the_tool_and_what_it_wants_to_touch():
    """A bare "waiting" is what the incident's phone showed. A permission
    entry is a card saying the ask itself — the reducer reads the snapshot's
    own `permissions` list, never a second definition of blocked — and it is
    drawn in full."""
    inbox = _read(PHONE / "Inbox.swift")
    assert "promptsBySession[prompt.sessionId" in inbox
    assert "prompt.toolName" in inbox
    assert "prompt.detail" in inbox
    assert "requestId: prompt.requestId" in inbox
    cards = _read(PHONE / "AskCards.swift")
    assert "detail: prompt?.detail ?? item.detail" in cards
    assert "block(words.block)" in cards
    assert ".lineLimit(" not in cards
    assert "snapshot.permissions.filter" not in _read(NEEDS) + cards


def test_the_verdict_is_held_on_the_row_and_aimed_by_request_id():
    """A permission ask answers where it is read: the press is held five
    seconds behind an Undo (`VerdictHold`, keyed by request id, shared with
    Comm and the agent screen) and only then written, synchronously. The
    verdict is never a swipe."""
    needs = _read(NEEDS)
    press = _read(PHONE / "AskPress.swift")
    assert "arm.confirm(.permission" not in needs + press
    assert "@ObservedObject private var verdicts = VerdictHold.shared" in needs
    block = press.split("func verdict(requestId: String", 1)[1].split("\n    }\n", 1)[0]
    assert '"request_id": requestId' in block
    assert "scope: scope)" in block
    assert block.index("verdicts.hold(requestId: requestId") < block.index(
        "PhoneActions.permissionVerdict")
    assert "guard verdicts.behavior(for: requestId) == nil" in block
    hold = needs.split("final class VerdictHold", 1)[1]
    assert "wait * 1_000_000_000" in hold
    assert "seconds: Double = PhoneUndo.seconds" in hold
    assert hold.index("Task.sleep(") < hold.index("due?()")
    assert "func flush()" in hold
    assert "VerdictHold.shared.flush()" in _read(PHONE / "BobPhoneApp.swift")
    assert "guard self.held[requestId] == mine else { return }" in hold
    assert "static let seconds: Double = 5" in needs
    assert "verdicts.keep(only: ids)" in needs
    assert "VerdictHold.shared" in _read(DETAIL)
    inbox = _read(PHONE / "Inbox.swift")
    assert '"Allowing…"' in inbox and '"Denying…"' in inbox
    assert '"Really allow?"' not in inbox + needs + _read(DETAIL)
    mod = needs.split("private struct InboxSwipeModifier", 1)[1].split("\n}\n", 1)[0]
    assert "permissionVerdict" not in mod


def test_classification_lives_in_the_reducer_not_the_view():
    source = _read(NEEDS)
    assert "client.decisionItems" in source
    inbox = (PHONE / "Inbox.swift").read_text()
    assert "enum PhoneInbox" in inbox
    assert 'linkState == "ended"' not in inbox
    assert "manualSteps.isEmpty" not in inbox


def test_cards_read_the_published_flag_and_keep_the_empty_state_honest():
    source = _read(NEEDS)
    assert "let items = client.decisionItems.filter" in source
    assert "AskRules.emptyPage(" in source
    assert '"All clear"' in _read(PHONE / "AskRules.swift")
    assert "PhoneInboxRoute.open" in source
    assert "PhoneBoardCard" not in source
    assert "notice:" not in source
    inbox = _read(PHONE / "Inbox.swift")
    assert "if card.needsYou {" in inbox
    assert "} else if card.manualCheckDue {" in inbox


def test_the_list_moves_no_card_and_arms_only_the_permission_verdict():
    """Mark done and Send back are the card screen's (20 Sep 2026): the
    list names neither board verb and scopes no card confirmation. Since
    the UI audit (B2) it arms nothing: the verdict is held behind an Undo."""
    source = _read(NEEDS)
    for gone in ("PhoneActions.boardUpdate", "PhoneActions.boardReset",
                 '"column_name": "done"', "scope: card.id"):
        assert gone not in source, gone
    arms = re.findall(r"arm\.(?:confirm|arm)\((\.\w+)", source)
    assert not arms, arms
    detail = _read(PHONE / "CardDetailView.swift")
    assert "PhoneCardSwipe.doneWrite(card: card, closes: showsDoneClose)" in detail
    swipe = _read(PHONE / "CardSwipe.swift")
    assert '["card_id": card.id, "column_name": "done"]' in swipe
    assert "PhoneActions.boardReset" in detail


def test_both_counts_include_cards_and_decode_is_tolerant():
    source = _read(APP)
    assert ".badge(client.needsYouCount)" in source
    assert "needsYou: client.needsYouCount" in _read(PHONE / "PhoneTopBar.swift")
    assert "client.snapshot.agents.waiting.count" not in source
    models = _read(MODELS)
    assert 'case needsYou = "needs_you"' in models
    assert "needsYou = c.value(.needsYou, false)" in models
    assert "cards.filter(\\.needsYou)" in models
    assert "needsYou.available ? needsYou.count : decisionItems.count" in models
    assert "agents.waiting.count + board.needsYouCards.count" not in models
    assert 'case closedBy = "closed_by"' in models
    assert 'case reviewedAt = "reviewed_at"' in models
    assert "closedBy = c.value(.closedBy, \"\")" in models
    assert "reviewedAt = c.maybe(.reviewedAt)" in models


def test_an_agent_row_offers_its_own_verbs_beside_dismiss():
    """23 Sep 2026: a finished agent is acknowledged and closed from Needs
    you, without opening its screen. The swipe carries the agent screen's
    own verbs, gated on the same `can_*` flags and sent with the same
    action and fields; Close is confirmed in a dialog, the rest sit under
    More, and every press queues under the row's own subject."""
    source = _read(NEEDS)
    detail = _read(DETAIL)
    verbs = source.split("enum InboxAgentVerb", 1)[1].split("\n}\n", 1)[0]
    offered = verbs.split("static func offered(for agent: Agent, wrapUpWritable: Bool = false)", 1)[1].split("\n    }", 1)[0]
    gates = ["agent.canClose", "agent.canHide", "agent.canLowPriority", "agent.canStop"]
    assert [offered.index(g) for g in gates] == sorted(offered.index(g) for g in gates)
    # The sheet's menu reads that one list, so it repeats no gate of its own.
    assert "InboxAgentVerb.offered(" in detail
    assert "InboxAgentVerb.menuOrder" in detail
    for action in ("closeTerminal", "hideSession", "lowPriority", "stopSession"):
        assert f"return PhoneActions.{action}" in verbs, action
    # The finished row's Dismiss: its own wire name, last in the offer, and
    # Needs you's own Dismiss (`inbox_ack`) stays the only one on that tab.
    assert "return PhoneActions.dismissFinished" in verbs
    assert "if agent.canDismiss { verbs.append(.dismissFinished) }" in offered
    assert ".filter { $0 != .dismissFinished }" in source
    # Only a person's close finishes the card: the same assertion the agent
    # screen sends.
    assert '["session_id": session, "by_person": "1"]' in verbs
    assert "AgentPresses.shared.press(verb" in detail
    # One word list for both apps (`Verbs.swift`, 25 Sep 2026).
    assert "Verbs.closeTerminal.label" in verbs
    assert "title: verb.label" in detail
    # A verb that cannot be taken back asks once; the swipe only asks.
    assert 'onClose: { choose(.close, on: item) }' in source
    assert "Verbs.closeTerminal.noUndo" in source
    assert 'keep: "Keep it running"' in source
    mod = source.split("private struct InboxSwipeModifier", 1)[1].split("\n}\n", 1)[0]
    assert 'Label(Verbs.closeTerminal.label' in mod
    assert "accessibilityActions" in mod
    send = source.split("private func send(_ verb: InboxAgentVerb", 1)[1].split("\n    }\n", 1)[0]
    assert "client.enqueue(" in send and "scope: scope(item)" in send
    # Never the verdict, the answer or Delete from this list.
    assert "deleteAgent" not in source
    swipe = source.split("private struct InboxSwipeModifier", 1)[1].split("\n}\n", 1)[0]
    assert "permissionVerdict" not in swipe
