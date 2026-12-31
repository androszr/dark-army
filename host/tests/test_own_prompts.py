"""Lines Dark Army types as itself are not the person typing.

The hook handler marks them `own_prompt`, which the account hand-off's count
and lead question routing read. Each line here is built by its real producer
and read by both copies of the rule (`protocol.py` and the installed script),
so rewording one without moving the mark fails.
"""

from dark_army_daemon import (account_handoff, analytics_review, chief,
                              deploys, goal_thread, goals, protocol,
                              stuck_turn)
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar.hooks import NOTIFY_SCRIPT

_SCRIPT: dict = {"__name__": "dark_army_notify_under_test"}
exec(compile(NOTIFY_SCRIPT, "dark-army-notify", "exec"), _SCRIPT)


def _marks(prompt: str) -> tuple:
    """`(own_prompt, machine_prompt)` as the daemon would receive them, the
    same from `protocol.py` and from the installed script's own handler."""
    payload = {"hook_event_name": "UserPromptSubmit", "session_id": "s",
               "prompt": prompt}
    seen = {"session_id": "s", "project": "", "pid": None,
            "provider": "claude", "hook": payload}
    marks = [(msg.get("own_prompt") is True, msg.get("machine_prompt") is True)
             for msg in (protocol.hook_payload_to_daemon_message(payload),
                         _SCRIPT["_on_prompt"](payload, seen))]
    assert marks[0] == marks[1], prompt
    return marks[0]


def _marked(lines: dict) -> dict:
    return {name: _marks(line) for name, line in lines.items()}


def _wake(what: str, routed: bool) -> str:
    return BobDaemon._goal_wake_line(
        {}, {"title": "t", "dispatch_error": "no room"}, what, routed)


def test_every_line_dark_army_types_as_itself_is_marked_own():
    nudge = stuck_turn.NUDGE_TEXT
    wakes = {
        f"wake {what} {routed}": _wake(what, routed)
        for what in ("decision", "done", "start_refused", "stopped",
                     "merge_held")
        for routed in (False, True)}
    lines = {
        "briefing": chief.render(["• a card finished"]),
        "analytics": analytics_review.line("2026-12-21",
                                           "https://example.invalid/r"),
        "goal thread": goal_thread.wake_line("Alpha", "abcd1234", "Goal"),
        "idle nudge": BobDaemon.GOAL_IDLE_NUDGE,
        "route stopped": goals.ROUTE_STOPPED.format(title="t"),
        "route merge held": goals.ROUTE_MERGE_HELD.format(title="t"),
        "route end done": goals.ROUTE_END_DONE,
        "route end held": goals.ROUTE_END_HELD.format(n=1, titles="t"),
        "lead wait": chief.lead_wait_nudge(1),
        "milestone": chief.coordination_text("finished", "A card", "abcd"),
        "deploy question": chief.deploy_ask_text("p", "/p", "aaaa1111", "w"),
        "deploy note": deploys.note_line("Alpha", "hold on"),
        "deploy answer": deploys.answer_line("Alpha", deploys.CI_NO),
        "fleet event": f'<channel source="dark-army" kind="fleet">\n{nudge}',
        "old name": f'<channel source="bob" kind="fleet">\n{nudge}',
        "leading space": "\n  AUTOPILOT: go on",
        **{name: line for name, line in wakes.items() if line},
    }
    assert _marked(lines) == dict.fromkeys(lines, (True, False))


def test_the_persons_lines_and_the_ask_are_not_own():
    lines = {
        # Left counted: the hand-off allows exactly one submit for its ask.
        "ask": account_handoff.ask_text(),
        "typed": "carry on",
        "lower case": "briefing: what changed?",
        "quoted": "why did it say AUTOPILOT: here?",
        "channel reply": '<channel source="dark-army" kind="user">ok',
        "kind later": '<channel source="x" kind="user">\n kind="fleet"',
        "leading space": " please",
    }
    assert _marked(lines) == dict.fromkeys(lines, (False, False))
    # A helper's hand-back stays a machine prompt, whatever it quotes.
    assert _marks("<task-notification>\nBRIEFING from Dark Army") == (False, True)


def test_another_sessions_message_is_a_peers():
    def read(prompt):
        payload = {"hook_event_name": "UserPromptSubmit", "session_id": "s",
                   "prompt": prompt}
        seen = {"session_id": "s", "project": "", "pid": None,
                "provider": "claude", "hook": payload}
        marks = [tuple(msg.get(k) is True for k in
                       ("peer_prompt", "own_prompt", "machine_prompt"))
                 for msg in (protocol.hook_payload_to_daemon_message(payload),
                             _SCRIPT["_on_prompt"](payload, seen))]
        assert marks[0] == marks[1], prompt
        return marks[0]

    bare = '<cross-session-message from="x">BRIEFING from Dark Army'
    peer, machine = (True, False, False), (False, False, True)
    assert read(bare) == peer
    assert read("Another Claude session sent a message:\n" + bare) == peer
    assert read("why did it send <cross-session-message >?") == (False,) * 3
    assert read('<agent-message from="x">done') == machine
    harness = "Another Claude session sent a message:"
    assert read("<cross-session-message>go") == peer
    assert read("<cross-session-message\nfrom=x>go") == peer
    assert read(harness + "\r\n\r\n" + bare) == peer
    assert read("<cross-session-messages>") == (False,) * 3
