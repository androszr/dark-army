"""One click: a private GitHub repository as an enrolled project's `origin`
(`docs/goal-readiness.md`, *A remote is optional*).

The person's own GitHub command-line tool (`gh`, already signed in) makes a
**private** repository named after the folder under their own account and
adds it as `origin`. **Nothing is pushed**: publishing the project's history
stays the person's own verb. Refuses a folder that is not enrolled, one that
already has an `origin`, and a Mac without a signed-in `gh`. Executor only;
never raises; the words returned carry no address and no token.
"""

import logging
import os
import re
import shutil
import subprocess

from . import enrollment
from . import work_record

logger = logging.getLogger("dark-army.github-remote")

#: Where `gh` is looked for when PATH does not have it (Homebrew's two homes).
_GH_FALLBACKS = ("/opt/homebrew/bin/gh", "/usr/local/bin/gh")

#: Bounds on the two calls: the status check is local, the create is a
#: network round trip.
_STATUS_SECONDS = 20.0
_CREATE_SECONDS = 90.0


def repo_name(root: str) -> str:
    """The repository's name: the folder's own name, reduced to the letters
    GitHub allows (`A-Z a-z 0-9 . _ -`), or `""`."""
    base = os.path.basename(str(root or "").rstrip(os.sep))
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-.")
    return name[:100]


def _gh() -> str:
    found = shutil.which("gh")
    if found:
        return found
    for path in _GH_FALLBACKS:
        if os.access(path, os.X_OK):
            return path
    return ""


def _env() -> dict:
    env = work_record.git_env(None)
    env["GH_PROMPT_DISABLED"] = "1"
    env["GH_NO_UPDATE_NOTIFIER"] = "1"
    return env


def _run(argv: list, cwd: str, seconds: float):
    """`(returncode, stdout, stderr)`; `None` when it could not run or ran
    out of time."""
    try:
        done = subprocess.run(argv, cwd=cwd, env=_env(), capture_output=True,
                              text=True, timeout=seconds,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        logger.info("could not run %s", argv[:3], exc_info=True)
        return None
    return done.returncode, done.stdout or "", done.stderr or ""


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    line = lines[-1] if lines else ""
    # Never echo an address that could carry a credential.
    line = re.sub(r"https?://\S+", "<address>", line)
    return line[:200]


def create_private(root: str) -> tuple:
    """Make a private GitHub repository for this enrolled project and set it
    as `origin`, pushing nothing. `(ok, words)`."""
    try:
        here = enrollment.normalise(root)
    except (OSError, ValueError):
        return False, "that is not a folder Dark Army can read"
    if not here or here not in enrollment.enrolled_roots():
        return False, "only an enrolled project can get a GitHub remote"
    got = _run(work_record._git_read(here) + ["remote", "get-url", "origin"], here,
               _STATUS_SECONDS)
    if got is not None and got[0] == 0 and got[1].strip():
        return False, "this project already has an origin remote"
    got = _run(work_record._git_read(here) + ["rev-parse",
                                              "--is-inside-work-tree"],
               here, _STATUS_SECONDS)
    if got is None or got[0] != 0:
        return False, "this project is not a git checkout yet"
    gh = _gh()
    if not gh:
        return False, ("GitHub's command-line tool is not installed — "
                       "install it (brew install gh) and sign in with gh auth login")
    got = _run([gh, "auth", "status"], here, _STATUS_SECONDS)
    if got is None or got[0] != 0:
        return False, "GitHub's command-line tool is not signed in — run gh auth login"
    name = repo_name(here)
    if not name:
        return False, "the folder's name cannot be a repository name"
    got = _run([gh, "repo", "create", name, "--private", "--source", here,
                "--remote", "origin"], here, _CREATE_SECONDS)
    if got is None:
        return False, "GitHub did not answer in time — no repository was made"
    if got[0] != 0:
        why = _last_line(got[2]) or _last_line(got[1]) or f"exit {got[0]}"
        return False, f"GitHub refused: {why}"
    logger.info("made a private GitHub repository for %s", name)
    return True, (f"private GitHub repository {name} made and set as origin "
                  "— nothing pushed yet")
