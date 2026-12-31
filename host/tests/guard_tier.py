"""The guard set: the tests a small (touched) run holds beside its own.

`tools/touched_tests.py` picks the tests a change touches. A small run that is
the last before `main` moves (a fast track, a carried landing) holds all of
these, whatever changed; one that a whole run follows holds those the change
can affect. Two lists: ``REPO_WIDE``, the checks that walk the whole tree
(size limits, name lists, brief and copy pins), and ``SAFETY``, every test for
access, secrets, the phone's locked doors, data loss and destructive actions.
The byte-equal copies come from ``swift_pin_keep.pin_index()`` rather than
being listed again. Entries are ``test_x.py`` or ``test_x.py::name``.

Also a pytest plugin, registered by ``conftest.py``: it marks them ``guard``.
The picker imports this file under a bare ``python3`` with no venv, so it
imports the standard library and ``swift_pin_keep`` alone. Not a test module.

``test_guard_tier.py`` fails for a file whose name holds a safety word and is
in neither ``SAFETY`` nor ``NOT_SAFETY``. Cost is capped on ``REPO_WIDE``
only: a ``SAFETY`` entry never leaves to make the set cheaper
(``docs/ship-efficiency.md``, *One full run per card*).

Beside them, what may never be removed at all: ``PROTECTED_EXTRA`` and
``PROTECTED_SWIFT`` (tests), ``PROTECTED_CODE`` (the product files where a
planted mistake must be noticed), and ``protected_entries()``.
"""
from __future__ import annotations

from . import swift_pin_keep

#: Checks over the whole tree: any change can break one.
REPO_WIDE: frozenset[str] = frozenset({
    "test_claude_md_size.py",
    "test_ship_context.py",
    "test_ship_provider_parity.py",
    "test_ship_step_map.py",
    "test_ship_skills.py",
    "test_agent_briefs.py",
    "test_product_name.py",
    "test_docs_current.py",
    "test_fresh_clone_docs.py",
    "test_no_changelog.py",
    "test_todo_retired.py",
    "test_panel_tooltips.py",
    "test_phone_text_in_full.py",
    "test_phone_accessibility.py",
    "test_mac_text_floor.py",
    "test_no_raw_system_colours.py",
    "test_theme_contrast.py",
    "test_ui_counts.py",
    "test_slow_tier.py",
    "test_guard_tier.py",
    "test_swift_pin_keep.py",
    "test_skill_lint.py",
    "test_skill_lint_pack.py",
    "test_skill_lint_reference_files.py",
    "test_skill_lint_shouting.py",
    "test_agent_pack_contract.py",
    "test_analytics.py",
    "test_panel_analytics.py",
    "test_phone_analytics.py",
    "test_py2app_includes.py",
    "test_portrait_tree.py",
    "test_fsociety_brand_mark.py",
    "test_third_party_notices.py",
    "test_ci_workflows_parse.py",
    "test_ci_panel_job.py",
    "test_ci_phone_job.py",
    "test_phone_local_rule.py",
    "test_phone_xcode_membership.py",
    "test_phone_picture_budget.py",
    "test_phone_widget_reload_budget.py",
    "test_phone_theme_drift.py",
    "test_banner_wording.py",
    "test_extension_era_wording.py",
    "test_dark_army_paths.py",
    "test_reduced_motion.py",
    "test_phone_offline_and_receipts.py",
    "test_thread_placement.py",
    "test_poll_audit.py",
    "test_supported_versions.py",
    "test_build_output_rule.py",
    "test_stray_dependency.py",
    "test_manual_checks_off.py",
    "test_source_conventions.py",
    # The test budget's two cheap checks (docs/test-budget.md).
    "test_suite_budget.py::test_no_protected_test_is_gone",
    "test_suite_budget.py::test_the_swift_suites_are_inside_their_budget",
})

#: Never left out of a small run.
SAFETY: frozenset[str] = frozenset({
    # Access, secrets and the phone's locked doors.
    "test_costs_sealed_read.py",
    "test_key_guard.py",
    "test_lead_permission.py",
    "test_lead_permission_daemon.py",
    "test_hard_rules.py",
    "test_preflight_script.py",
    "test_home_seal.py",
    "test_lan_access.py",
    "test_lan_door.py",
    "test_lan_upload.py",
    "test_access_log.py",
    "test_access_log_doors.py",
    "test_api_server.py",
    "test_bot_access.py",
    "test_pair_bot.py",
    "test_pake_pairing.py",
    "test_relay_box.py",
    "test_relay_client.py",
    "test_relay_lease.py",
    "test_relay_pass.py",
    "test_relay_protocol.py",
    "test_relay_push_box.py",
    "test_relay_ws.py",
    "test_relay_ws_server.py",
    "test_relay_bot_press_mark.py",
    "test_command_receipts.py",
    "test_desk_token_ready.py",
    "test_enrollment.py",
    "test_enrollment_git.py",
    "test_phone_remote.py",
    "test_phone_writes.py",
    "test_phone_url_guard.py",
    "test_permission_broker.py",
    "test_permission_prompts_providers.py",
    "test_permission_text_swap.py",
    "test_permission_hold_livefire.py",
    "test_terminal_socket.py",
    "test_lock_screen_actions.py",
    "test_trust_marks.py",
    "test_security_audit_skill.py",
    # Data loss.
    "test_board.py",
    "test_schema_drop_column_safe.py",
    "test_session_store.py",
    "test_preferences.py",
    "test_preferences_guard.py",
    "test_preferences_shrink_notice.py",
    "test_settings_restore.py",
    "test_backups.py",
    "test_state_dir_isolation.py",
    "test_state_dir_permissions.py",
    "test_state_fence.py",
    "test_jobs_store.py",
    "test_hooks_install.py",
    "test_worktree_remove.py",
    "test_merge_card_carry.py",
    "test_scratch_sweep.py",
    "test_tidy_cards.py",
    "test_clear_done_project.py",
    # Destructive actions.
    "test_agents_poll.py",
    "test_kill_switch.py",
    "test_stop_quiet_verdict.py",
    "test_board_delete_live_run.py",
    "test_close_terminal_button.py",
    "test_close_terminal_finishes_card.py",
    "test_pty_persist.py",
    "test_ptyhost.py",
    "test_pty_clear_successor.py",
    "test_own_terminal_spawn.py",
    "test_terminal_app.py",
    "test_quit_worker.py",
    "test_daemon_hardening.py",
    # A fast track commits on main by itself (docs/fast-track.md).
    "test_fast_track.py",
    "test_fast_track_daemon.py",
    "test_factory_fix.py",
    "test_factory_fix_daemon.py",
    "test_delivery_lead.py",
})

#: Never removed either, beside ``SAFETY``: they may be made faster or split.
#: None of these three lists joins the guard set, whose cost is capped.
PROTECTED_EXTRA: frozenset[str] = frozenset({
    "test_refusals.py",
    "test_action_journal.py",
    "test_closed_agents_leave.py",
    "test_codex_shared_close.py",
    "test_codex_human_close.py",
    "test_security_audit_upstream.py",
    "test_suite_lock.py",
    "test_simulator_lock.py",
    "test_phone_test_guard.py",
    "test_ship_close_out.py",
    "test_ship_close_out_plan_mode.py",
    "test_ship_close_out_done_mode.py",
    "test_refusal_recovery.py",
    "test_guard_tier.py",
    # Secrets, the doors and what they refuse (the test budget's payment bar).
    "test_channel.py",
    "test_destructive_git_rows.py",
    "test_deny_rows_livefire.py",
    "test_event_log.py",
    "test_event_log_hooks.py",
    "test_live_activity.py",
    "test_live_activity_queue.py",
    "test_dispatch.py",
    "test_chief_cancel.py",
    "test_chief_waiting.py",
    "test_agent_report_api.py",
    "test_autopilot_api.py",
    "test_bearings_api.py",
    "test_card_changes_api.py",
    "test_catch_up_api.py",
    "test_feature_flags_api.py",
    "test_history_insights_api.py",
    "test_history_week_api.py",
    "test_knowledge_api.py",
    "test_lifecycle_api.py",
    "test_manual_check_api.py",
    "test_merge_trip_api.py",
    "test_outcome_api.py",
    "test_pilot_lessons_api.py",
    "test_plans_api.py",
    "test_review_run_api.py",
    "test_scout_reports_api.py",
    "test_scouting_api.py",
    "test_work_record_api.py",
    # Single tests in files that hold much else: `file::name`.
    "test_card_split.py::test_a_split_without_the_channels_secret_is_refused",
    "test_queue_stays.py::test_a_wrong_secret_files_no_ready_item_or_link",
    "test_local_repairs.py::test_a_sealed_board_write_leaves_step_model_unchanged",
    "test_papercut.py::test_a_secret_shaped_subject_is_refused",
    "test_claude_usage.py::test_no_secret_reaches_a_log_or_a_snapshot",
    "test_menubar.py::test_the_desk_token_reaches_no_log_line",
})

#: The parts of the app where no planted mistake may go unnoticed, as paths
#: from the repository root.
PROTECTED_CODE: frozenset[str] = frozenset({
    "host/dark_army_daemon/api_server.py",
    "host/dark_army_daemon/devices.py",
    "host/dark_army_daemon/relay.py",
    "host/dark_army_daemon/relay_bot.py",
    "host/dark_army_daemon/relay_client.py",
    "host/dark_army_daemon/relay_ws.py",
    "host/dark_army_daemon/srp.py",
    "host/dark_army_daemon/enrollment.py",
    "host/dark_army_daemon/paths.py",
    "host/dark_army_daemon/lan_hosts.py",
    "host/dark_army_daemon/access_log.py",
    "host/dark_army_daemon/channel_server.py",
    "host/dark_army_daemon/terminal_stream.py",
    "host/dark_army_daemon/command_receipts.py",
    "host/dark_army_daemon/lead_permission.py",
    "host/dark_army_daemon/hard_rules.py",
    "host/dark_army_daemon/trust_marks.py",
    "host/dark_army_daemon/refusals.py",
    "host/dark_army_daemon/action_journal.py",
    "host/dark_army_daemon/board.py",
    "host/dark_army_daemon/session_store.py",
    "host/dark_army_daemon/jobs_store.py",
    "host/dark_army_daemon/backups.py",
    "host/dark_army_daemon/worktrees.py",
    "host/dark_army_daemon/scratch_sweep.py",
    "host/dark_army_daemon/ptyhost.py",
    "host/dark_army_daemon/pty_broker.py",
    "host/dark_army_daemon/terminal_app.py",
    "host/dark_army_daemon/agents_poll.py",
    "host/dark_army_daemon/dispatch.py",
    "host/dark_army_menubar/hooks.py",
    "host/dark_army_menubar/preferences.py",
    "host/dark_army_menubar/settings_restore.py",
    "host/dark_army_menubar/kill_switch.py",
})

#: Whole Swift test files that are never removed, from the repository root.
PROTECTED_SWIFT: frozenset[str] = frozenset({
    # The panel's.
    "panel/Tests/BobPanelTests/DeskTokenTests.swift",
    "panel/Tests/BobPanelTests/PairingPayloadTests.swift",
    "panel/Tests/BobPanelTests/HostAddressTests.swift",
    "panel/Tests/BobPanelTests/EnrollmentTests.swift",
    "panel/Tests/BobPanelTests/DevicesDecodeTests.swift",
    "panel/Tests/BobPanelTests/RelayDevicesMenuTests.swift",
    "panel/Tests/BobPanelTests/HardRulesTests.swift",
    "panel/Tests/BobPanelTests/SettingsRestoreTests.swift",
    "panel/Tests/BobPanelTests/StateDirectoryTests.swift",
    "panel/Tests/BobPanelTests/RefusalRecoveryTests.swift",
    "panel/Tests/BobPanelTests/BulkClearDoneTests.swift",
    "panel/Tests/BobPanelTests/DraftTests.swift",
    # Paths, links and typed text that must not reach past their place.
    "panel/Tests/BobPanelTests/BoardDocumentsResolveTests.swift",
    "panel/Tests/BobPanelTests/AttachmentTests.swift",
    "panel/Tests/BobPanelTests/TerminalDropTests.swift",
    "panel/Tests/BobPanelTests/MarkdownContractTests.swift",
    "panel/Tests/BobPanelTests/TerminalStreamCodecTests.swift",
    # A press that merges, deletes, closes, starts, restarts or answers, and when it is offered.
    "panel/Tests/BobPanelTests/ReviewMergeAllTests.swift",
    "panel/Tests/BobPanelTests/BoardMergeVerbTests.swift",
    "panel/Tests/BobPanelTests/BoardStartHoldTests.swift",
    "panel/Tests/BobPanelTests/ChatCardTests.swift",
    "panel/Tests/BobPanelTests/NoWorkMarkTests.swift",
    "panel/Tests/BobPanelTests/NoWorkWrapUpTests.swift",
    "panel/Tests/BobPanelTests/WrapUpReachTests.swift",
    "panel/Tests/BobPanelTests/LowPriorityReachTests.swift",
    "panel/Tests/BobPanelTests/RebuildReachTests.swift",
    "panel/Tests/BobPanelTests/SwitchLocalReachTests.swift",
    "panel/Tests/BobPanelTests/SettingsPressWatcherTests.swift",
    "panel/Tests/BobPanelTests/CommFocusTests.swift",
    "panel/Tests/BobPanelTests/PlanApprovalTests.swift",
    "panel/Tests/BobPanelTests/AutoStartTickTests.swift",
    "panel/Tests/BobPanelTests/CodexCapabilityTests.swift",
    "panel/Tests/BobPanelTests/ScratchSpaceTests.swift",
    # What the person wrote or chose is kept, and what is counted says no words.
    "panel/Tests/BobPanelTests/CommComposerSupportTests.swift",
    "panel/Tests/BobPanelTests/PlacementTests.swift",
    "panel/Tests/BobPanelTests/BoardFoldTests.swift",
    "panel/Tests/BobPanelTests/BoardOutcomeTests.swift",
    "panel/Tests/BobPanelTests/PanelUsageTests.swift",
    # The phone's.
    "ios/BobPhoneTests/SealedEnvelopeTests.swift",
    "ios/BobPhoneTests/SRPTests.swift",
    "ios/BobPhoneTests/RelayPassTests.swift",
    "ios/BobPhoneTests/RelaySocketTests.swift",
    "ios/BobPhoneTests/AwayRulesTests.swift",
    "ios/BobPhoneTests/AwayOpeningTests.swift",
    "ios/BobPhoneTests/SocketAddressTests.swift",
    "ios/BobPhoneTests/MailboxLineTests.swift",
    "ios/BobPhoneTests/HomeAddressTests.swift",
    "ios/BobPhoneTests/BotAccessTests.swift",
    "ios/BobPhoneTests/AwayWindowTests.swift",
    "ios/BobPhoneTests/TerminalFramingTests.swift",
    "ios/BobPhoneTests/RefusalRecoveryTests.swift",
    "ios/BobPhoneTests/IntentWriteTests.swift",
    "ios/BobPhoneTests/OfflineCacheTests.swift",
    "ios/BobPhoneTests/DecodeToleranceTests.swift",
    "ios/BobPhoneTests/PhoneInboxTests.swift",
    # Presses: held for Undo, offered only where allowed, sent once.
    "ios/BobPhoneTests/AskPressTests.swift",
    "ios/BobPhoneTests/AskRulesTests.swift",
    "ios/BobPhoneTests/CardBarRuleTests.swift",
    "ios/BobPhoneTests/ChiefQueueSendTests.swift",
    "ios/BobPhoneTests/PictureOrderTests.swift",
    "ios/BobPhoneTests/DecryptFeedbackTests.swift",
    "ios/BobPhoneTests/ActionReplyTests.swift",
    "ios/BobPhoneTests/QuickDecisionsTests.swift",
    "ios/BobPhoneTests/RebuildRulesTests.swift",
    # What a locked or re-paired phone keeps, drops and sends.
    "ios/BobPhoneTests/NotificationRoutingTests.swift",
    "ios/BobPhoneTests/CatchUpTests.swift",
    "ios/BobPhoneTests/HeldPictureTests.swift",
    "ios/BobPhoneTests/PhonePlaceTests.swift",
    "ios/BobPhoneTests/ConversationCacheTests.swift",
    "ios/BobPhoneTests/PhoneAnalyticsTests.swift",
    "ios/BobPhoneTests/ChatPicturesTests.swift",
})

#: A safety word in the name, and not a safety test: the reason why.
NOT_SAFETY: dict[str, str] = {
    "test_relay_latency_bench.py":
        "a timing harness for the relay round trip; it refuses nothing",
}


#: Of ``REPO_WIDE``, a slow one that reads one app alone: a small run that a
#: whole run follows holds it only when the change can reach it.
NARROW: frozenset[str] = frozenset({
    "test_phone_offline_and_receipts.py",
})


def guard_entries() -> list[str]:
    """Every entry as pytest takes it under ``host/``, sorted; a function
    whose whole file is listed is dropped."""
    pinned_files, pinned_nodes = swift_pin_keep.pin_index()
    entries = {"tests/" + name for name in REPO_WIDE | SAFETY}
    entries |= pinned_files | pinned_nodes
    return sorted(e for e in entries
                  if "::" not in e or e.split("::", 1)[0] not in entries)


def protected_entries() -> set[str]:
    """Every test that may never be removed: ``tests/<file>``, node ids and
    Swift paths, from ``SAFETY``, ``PROTECTED_EXTRA``, the byte pins and
    ``PROTECTED_SWIFT``."""
    pinned_files, pinned_nodes = swift_pin_keep.pin_index()
    entries = {"tests/" + name for name in SAFETY | PROTECTED_EXTRA}
    return entries | pinned_files | pinned_nodes | PROTECTED_SWIFT


def pytest_collection_modifyitems(config, items):
    entries = set(guard_entries())
    for item in items:
        nodeid = item.nodeid.split("[", 1)[0]
        if nodeid.split("::", 1)[0] in entries or nodeid in entries:
            item.add_marker("guard")
