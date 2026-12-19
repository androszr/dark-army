"""A helper's hand-back is not a person's reply.

Claude Code submits a helper's report (and a background task's result) as a
`UserPromptSubmit` while the other helpers still run. The hook handler tags
those `machine_prompt`; the daemon must keep the live helper set for them,
and clear it for a typed prompt, as before.
"""
import asyncio
import logging
import time

from dark_army_daemon.daemon import BobDaemon


def _msg(event, hook, **extra):
    return {"event": event, "hook": hook, "session_id": "s", **extra}


def _start(agent):
    return _msg("subagent_start", "SubagentStart", agent_id=agent,
                subagent_type=agent)


def _prompt(machine):
    extra = {"machine_prompt": True} if machine else {}
    return _msg("dismiss", "UserPromptSubmit", **extra)


def _stop():
    return _msg("add", "Stop", message="Waiting for input")


def _daemon_with_four_helpers():
    d = BobDaemon()
    d._session_states["s"] = {"state": "working", "last_event": time.time(),
                              "prompted": True, "subagents": set()}

    async def go():
        for name in ("a", "b", "c", "d"):
            await d._handle_message(_start(name))
    asyncio.run(go())
    return d


def test_machine_prompts_keep_the_other_helpers_and_the_stop_is_parked(caplog):
    d = _daemon_with_four_helpers()
    caplog.set_level(logging.INFO, logger="dark-army")

    async def go():
        for name in ("a", "b"):
            await d._handle_message(_prompt(machine=True))
            await d._handle_message(_msg("subagent_stop", "SubagentStop",
                                         agent_id=name, subagent_type=name))
        await d._handle_message(_stop())
    asyncio.run(go())

    assert d._session_states["s"]["subagents"] == {"c", "d"}
    assert "s" not in d._active_notifications
    assert "Suppressing Stop card" in caplog.text
    assert "parked on 2 active subagent(s)" in caplog.text


def test_a_machine_prompt_still_takes_a_showing_card_down_and_thinks():
    d = _daemon_with_four_helpers()
    d._active_notifications["s"] = {"hook": "Stop", "session_id": "s"}
    asyncio.run(d._handle_message(_prompt(machine=True)))
    assert "s" not in d._active_notifications
    assert d._session_states["s"]["state"] == "thinking"
    assert d._session_states["s"]["subagents"] == {"a", "b", "c", "d"}


def test_a_typed_prompt_still_clears_the_set():
    d = _daemon_with_four_helpers()
    asyncio.run(d._handle_message(_prompt(machine=False)))
    entry = d._session_states["s"]
    assert entry["subagents"] == set()
    assert "subagent_event_at" not in entry
    assert entry["prompted"] is True


def test_a_machine_prompt_does_not_count_as_a_typed_one():
    d = _daemon_with_four_helpers()
    asyncio.run(d._handle_message(_prompt(machine=True)))
    assert d._prompt_submits.get("s", 0) == 0
    asyncio.run(d._handle_message(_prompt(machine=False)))
    assert d._prompt_submits["s"] == 1


def test_a_machine_prompt_still_forgets_the_inbox_acks():
    d = _daemon_with_four_helpers()
    forgotten = []

    class Store:
        def forget_waiting(self, sid):
            forgotten.append(sid)
    d._inbox_acks = Store()
    asyncio.run(d._handle_message(_prompt(machine=True)))
    assert forgotten == ["s"]
    assert d._session_states["s"]["subagents"] == {"a", "b", "c", "d"}
