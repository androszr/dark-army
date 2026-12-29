# host/tests/test_production_timings.py
"""Pins the production value of every timing a test shortens, so a shortcut
taken in a test can never quietly become the product's value."""

from __future__ import annotations

from dark_army_daemon import (agents_poll, api_server, ptyhost, relay_client,
                              steering)
from dark_army_menubar import hooks


def test_broadcast_min_interval_is_one_second():
    assert api_server.BROADCAST_MIN_INTERVAL == 1.0, "test_api_server.brisk_floor shortens it"


def test_broadcast_quiet_interval_is_one_second():
    assert api_server.BROADCAST_QUIET_INTERVAL == 1.0, "test_api_server stream tests"


def test_steer_reply_wait_is_twenty_seconds():
    assert steering.STEER_REPLY_WAIT_SECONDS == 20, "test_message_queue_detail privacy walk shortens it"
    assert steering.STEER_SHUTDOWN_GRACE_SECONDS == 1.0, "test_chief_queue passes stop(0)"


def test_relay_supervise_is_five_seconds():
    assert relay_client.SUPERVISE_SECONDS == 5.0, "test_relay_client.brisk_supervisor shortens it"


def test_relay_retry_is_five_seconds():
    assert relay_client.RETRY_SECONDS == 5.0, "test_relay_client refusing-mailbox test shortens it"


def test_close_grace_is_two_seconds():
    assert ptyhost.CLOSE_GRACE_SECONDS == 2.0, "test_pty_persist passes grace=0.1"


def test_agents_poll_timeout_is_eight_seconds():
    assert agents_poll.QUERY_TIMEOUT_SECONDS == 8.0, "test_agents_poll passes timeout="


def test_agents_poll_reap_timeout_is_two_seconds():
    assert agents_poll.REAP_TIMEOUT_SECONDS == 2.0, "test_agents_poll shortens it"


def test_notify_script_broker_poll_is_two_seconds():
    assert hooks.NOTIFY_SCRIPT.count("BROKER_POLL_SECONDS = 2.0\n") == 1, "test_notify_script._brisk_script"


def test_notify_script_broker_socket_timeout_is_three_seconds():
    assert hooks.NOTIFY_SCRIPT.count("BROKER_SOCKET_TIMEOUT = 3.0\n") == 1, "test_notify_script"


def test_relay_empty_poll_floor_is_one_second():
    assert relay_client.EMPTY_POLL_FLOOR_SECONDS == 1.0, "test_relay_client refusing-mailbox test shortens it"
