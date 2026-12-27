"""The guard set: the tests every small (touched) run holds, whatever changed.

`tools/touched_tests.py` picks the tests a change touches; these run beside
them every time. Two lists: ``REPO_WIDE``, the checks that walk the whole tree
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
})

#: Never left out of a small run.
SAFETY: frozenset[str] = frozenset({
    # Access, secrets and the phone's locked doors.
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

#: A safety word in the name, and not a safety test: the reason why.
NOT_SAFETY: dict[str, str] = {
    "test_relay_latency_bench.py":
        "a timing harness for the relay round trip; it refuses nothing",
}


def guard_entries() -> list[str]:
    """Every entry as pytest takes it under ``host/``, sorted; a function
    whose whole file is listed is dropped."""
    pinned_files, pinned_nodes = swift_pin_keep.pin_index()
    entries = {"tests/" + name for name in REPO_WIDE | SAFETY}
    entries |= pinned_files | pinned_nodes
    return sorted(e for e in entries
                  if "::" not in e or e.split("::", 1)[0] not in entries)


def pytest_collection_modifyitems(config, items):
    entries = set(guard_entries())
    for item in items:
        nodeid = item.nodeid.split("[", 1)[0]
        if nodeid.split("::", 1)[0] in entries or nodeid in entries:
            item.add_marker("guard")
