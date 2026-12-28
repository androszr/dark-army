"""Preparing another Claude account's folder for Dark Army.

A session under another `CLAUDE_CONFIG_DIR` reads **that** folder's
`settings.json` and `.claude.json`, so without Dark Army's hook groups it
reports nothing, never binds to its card, and the card comes back after the
bind window. This module points the main install's own routines at another
folder — `hooks.install_claude_hooks`, `statusline.install_statusline`,
`hooks._set_claude_title_env` and `channel_install.install_in` — after a
timestamped copy of anything already there, and takes them back out on
Remove. A real file, never a link to the main `settings.json`: an atomic
replace through a link quietly turns it into a file, the main file carries
the person's `env` block (an API key there would bill the main account), and
a backup of a link means nothing (`docs/launch-accounts.md`). A link to any
other file (a dotfiles repository) is written through and stays a link.

**Blocking, and called on worker threads only** (`account-setup`,
`account-resync`, the limits worker). It never touches `~/.claude`, never
creates a folder except in `create_folder`, and never reads a credential.
"""

from __future__ import annotations

import logging
import os
import shutil
import time
from pathlib import Path

from dark_army_daemon import launch_accounts

from . import channel_install, hooks, statusline

logger = logging.getLogger("dark-army.account_setup")

#: What `status` can say about a folder, in the order a person meets them.
STATUSES = ("no_folder", "unreadable", "not_set_up", "stale",
            "foreign_statusline", "current")

#: The words the Settings row draws for each status.
STATUS_WORDS = {
    "no_folder": "folder not found",
    "unreadable": "its settings file cannot be read",
    "not_set_up": "not set up",
    "stale": "needs a repair",
    "foreign_statusline": "has its own status line",
    "current": "set up",
}


def settings_path_for(config_dir) -> Path:
    return Path(str(config_dir)) / "settings.json"


def _main_dir() -> str:
    return os.path.realpath(str(hooks.CLAUDE_SETTINGS_PATH.parent))


def refusal(config_dir) -> str:
    """`""` when Dark Army may write into this folder, else why not. Never
    the main account's folder (the one `hooks.CLAUDE_SETTINGS_PATH` names
    now, or `~/.claude`), never the home folder or Dark Army's own."""
    folder = str(config_dir or "")
    if not folder:
        return "choose a folder for the account"
    if os.path.realpath(folder) == _main_dir():
        return "that is your main account's folder"
    return launch_accounts.folder_refusal(folder, Path.home())


def status(config_dir) -> str:
    """One of `STATUSES`, read-only. `current` means every Dark Army hook
    group is there as configured and the statusLine is our collector."""
    folder = str(config_dir or "")
    if not folder or not os.path.isdir(folder):
        return "no_folder"
    path = settings_path_for(folder)
    ok, settings = hooks.read_claude_settings(settings_path=path)
    if not ok:
        return "unreadable"
    groups = settings.get("hooks")
    ours_present = isinstance(groups, dict) and any(
        isinstance(entries, list) and any(
            isinstance(g, dict) and hooks._group_runs_our_command(g)
            for g in entries)
        for entries in groups.values())
    line = settings.get("statusLine")
    line_ours = isinstance(line, dict) and statusline._command_is_ours(
        line.get("command"))
    if not ours_present and not line_ours:
        return "not_set_up"
    # The hooks are judged on their own, ahead of the status line: a folder
    # keeping a status line of its own still needs current hook groups, or a
    # renamed hook script would leave its sessions reporting nothing. So
    # out-of-date groups read `stale` — which resync rewrites and the panel
    # offers Repair for — whatever the status line says.
    if not hooks._hooks_dict_is_current(groups or {}, hooks.HOOKS_CONFIG):
        return "stale"
    if line is not None and not line_ours:
        return "foreign_statusline"
    if (isinstance(line, dict)
            and statusline._command_is_current(line.get("command"))):
        return "current"
    return "stale"


def create_folder(path) -> tuple:
    """Make a new account folder, 0700. `(ok, words)`; an existing path is
    refused — "choose *Use a folder I already have*" is the way to use one."""
    folder = str(path or "")
    why = refusal(folder)
    if why:
        return False, why
    try:
        Path(folder).mkdir(mode=0o700)
    except FileExistsError:
        return False, ("that folder already exists — choose \"Use a folder I "
                       "already have\"")
    except OSError as exc:
        return False, f"the folder could not be made: {exc.strerror or exc}"
    return True, ""


def backup_settings(settings_path) -> str:
    """A timestamped copy, `settings.json.<stamp>.bak`, beside the file
    before Dark Army writes it; deduped by content as
    `hooks._backup_unusable_settings` is. The backup's path, or `""` when
    there was nothing to copy (or an identical copy exists)."""
    path = Path(settings_path)
    try:
        current = path.read_bytes()
    except FileNotFoundError:
        return ""
    except OSError:
        logger.warning("could not read %s to back it up", path, exc_info=True)
        return ""
    for existing in path.parent.glob(path.name + ".*.bak"):
        try:
            if existing.read_bytes() == current:
                return ""
        except OSError:
            continue
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"{path.name}.{stamp}.bak")
    n = 1
    while backup.exists():
        backup = path.with_name(f"{path.name}.{stamp}-{n}.bak")
        n += 1
    try:
        shutil.copy2(path, backup)
    except OSError:
        logger.warning("could not back up %s", path, exc_info=True)
        return ""
    logger.info("Kept a copy of %s at %s", path, backup)
    return str(backup)


#: Claude Code's own two settings Dark Army fills on a folder it looks
#: after, where nothing is stored: sessions started by hand have Remote
#: Control on, and Claude may send that account's phone a notification.
REMOTE_CONTROL_KEY = "remoteControlAtStartup"
PUSH_NOTIFY_KEY = "agentPushNotifEnabled"


def fill_defaults(folder, account=None) -> bool:
    """Set `REMOTE_CONTROL_KEY` and `PUSH_NOTIFY_KEY` to true in an account
    folder's `settings.json`, each only where the key is **absent**: a
    stored value of any kind is the person's. `remote_control: false` on the
    account leaves the first out. Nothing is written when the file cannot be
    read, when nothing is missing, or for a folder `refusal` turns away (the
    main one included). True when it wrote."""
    if refusal(folder) or not os.path.isdir(str(folder)):
        return False
    path = settings_path_for(folder)
    ok, settings = hooks.read_claude_settings(for_write=True,
                                              settings_path=path)
    if not ok:
        return False
    keys = [PUSH_NOTIFY_KEY]
    if not (isinstance(account, dict)
            and account.get("remote_control") is False):
        keys.insert(0, REMOTE_CONTROL_KEY)
    missing = [k for k in keys if k not in settings]
    if not missing:
        return False
    for key in missing:
        settings[key] = True
    try:
        hooks.write_claude_settings(settings, settings_path=path)
    except OSError:
        logger.warning("could not write %s", path, exc_info=True)
        return False
    logger.info("Set %s in %s", ", ".join(missing), path)
    return True


def set_up(config_dir, account=None) -> tuple:
    """Prepare an account folder: copy first, then the hook groups, our
    statusLine, the title env key, Claude's two settings (`fill_defaults`,
    reading the account entry's stored choice) and the session channel.
    `(ok, words)`.

    Stops at the first settings write that cannot be made and says so; a
    channel that could not be registered is reported but is not a failure —
    the account still works, only without Dark Army's channel there, and the
    next launch resync tries again."""
    folder = str(config_dir or "")
    why = refusal(folder)
    if why:
        return False, why
    if not os.path.isdir(folder):
        return False, "that folder is not there"
    path = settings_path_for(folder)
    backup_settings(path)
    if not hooks.install_claude_hooks(path):
        return False, ("its settings file could not be read, so nothing was "
                       "written there; a copy of it was kept")
    notes = []
    if not statusline.install_statusline(path):
        notes.append("it keeps a status line of its own, so Dark Army cannot "
                     "read its usage")
    if not hooks._set_claude_title_env(path):
        return False, "its settings file could not be written"
    fill_defaults(folder, account)
    ok, detail = channel_install.install_in(folder, force=True)
    if not ok:
        notes.append(f"the session channel is not there yet ({detail})"
                     if detail else "the session channel is not there yet")
    return True, "; ".join(notes)


def take_down(config_dir) -> tuple:
    """Remove's other half: a copy first, then Dark Army's hook groups, its
    statusLine and the session channel back out of the folder. The folder,
    its sign-in and every setting of the person's stay. `(ok, words)`."""
    folder = str(config_dir or "")
    why = refusal(folder)
    if why:
        return False, why
    if not os.path.isdir(folder):
        return True, ""
    path = settings_path_for(folder)
    backup_settings(path)
    ok_hooks = hooks.uninstall_claude_hooks(path)
    statusline.uninstall_statusline(path)
    channel_install.uninstall_in(folder)
    if not ok_hooks:
        return False, "its settings file could not be read, so nothing was removed"
    return True, ""


def resync(accounts) -> dict:
    """Keep every **managed** account whose folder exists prepared, at
    launch: a `stale` folder is rewritten (no extra copy — the main
    install's own rule on an ordinary rewrite) and the channel re-registered
    when its signature moved; Claude's two settings are filled where absent
    (`fill_defaults`), whatever the state. Never creates a folder, never
    touches an unmanaged one. `{id: status}` after."""
    out = {}
    for acc in accounts or []:
        if not isinstance(acc, dict) or acc.get("managed") is not True:
            continue
        folder = str(acc.get("config_dir") or "")
        if refusal(folder) or not os.path.isdir(folder):
            continue
        state = status(folder)
        if state == "stale":
            # Hooks first and whatever the status line: a status line of the
            # person's own is left as it is (`install_statusline` declines).
            path = settings_path_for(folder)
            if hooks.install_claude_hooks(path):
                statusline.install_statusline(path)
                hooks._set_claude_title_env(path)
            state = status(folder)
        fill_defaults(folder, acc)
        if state in ("current", "foreign_statusline", "stale"):
            ok, detail = channel_install.install_in(folder)
            if not ok:
                logger.info("account %s: channel not registered: %s",
                            acc.get("label"), detail)
        out[str(acc.get("id") or "")] = state
    return out
