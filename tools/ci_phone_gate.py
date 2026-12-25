#!/usr/bin/env python3
"""ci_phone_gate.py: did Tests already pass the phone tests on this commit?

    python3 tools/ci_phone_gate.py --commit SHA [--once]

TestFlight's `gate` job asks this before it builds. It prints and writes to
`GITHUB_OUTPUT` `tests=passed` when the phone job of the Tests run for exactly
this commit, pushed to `main` of this repository, ran and passed; `tests=none`
in every other case, and TestFlight then runs the phone tests itself. When they
ran and failed it writes nothing and exits 1, so nothing ships. Without
`--once` it waits for a Tests run that is still going, at most 50 minutes.
It only reads, through `gh api`. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from typing import List, Optional

TESTS_PATH = ".github/workflows/tests.yml"
PHONE_JOB = "Phone (xcodebuild test)"
BRANCH = "main"
ASK_EVERY_SECONDS = 60
MAX_ASKS = 50
MAX_WAIT_SECONDS = 50 * 60
#: How long a run that does not exist yet is waited for.
MISSING_RUN_SECONDS = 180


class ApiError(Exception):
    pass


#: What a GitHub answer that cannot be read raises.
_ERRORS = (ApiError, KeyError, TypeError, AttributeError, ValueError,
           IndexError)


def clock() -> float:
    return time.monotonic()


def sleep(seconds: float) -> None:
    time.sleep(seconds)


def api(path: str):
    try:
        done = subprocess.run(["gh", "api", path], capture_output=True,
                              text=True, timeout=60)
        if done.returncode != 0:
            raise ApiError((done.stderr.strip() or "gh api failed")
                           .splitlines()[0][:200])
        return json.loads(done.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        raise ApiError(type(err).__name__) from err


def _is_phone_job(job: dict) -> bool:
    name = str(job.get("name"))
    return name == PHONE_JOB or name.startswith(f"{PHONE_JOB} / ")


def judge(run: Optional[dict], jobs: Optional[List[dict]], sha: str,
          repo: str) -> str:
    """`passed`, `failed`, `pending` or `none`. `jobs` is None when the listing
    was not complete. The run's own conclusion is never read as a pass."""
    if run is None:
        return "pending"
    ours = (
        str(run.get("path") or "").split("@")[0] == TESTS_PATH
        and run.get("event") == "push"
        and run.get("head_branch") == BRANCH
        and run.get("head_sha") == sha
        and all((run.get(key) or {}).get("full_name") == repo
                for key in ("repository", "head_repository")))
    if not ours or jobs is None:
        return "none"
    phone = [job for job in jobs if _is_phone_job(job)]
    if not phone:
        return "none" if run.get("status") == "completed" else "pending"
    if len(phone) > 1:
        return "none"
    job = phone[0]
    if job.get("status") != "completed":
        return "pending"
    ran = bool(job.get("runner_id")) and bool(job.get("steps"))
    if not ran:
        return "none"
    if job.get("conclusion") == "success":
        return "passed"
    if job.get("conclusion") in ("failure", "timed_out"):
        return "failed"
    return "none"


def ask(sha: str, repo: str):
    """(the Tests run for this commit or None, its jobs or None)."""
    found = api(f"repos/{repo}/actions/workflows/tests.yml/runs?"
                f"head_sha={sha}&event=push&branch={BRANCH}&per_page=1"
                )["workflow_runs"]
    if not found:
        return None, []
    listing = api(f"repos/{repo}/actions/runs/{int(found[0]['id'])}/jobs?"
                  "filter=latest&per_page=100")
    jobs = listing["jobs"]
    if listing["total_count"] > len(jobs):
        jobs = None
    return found[0], jobs


def wait_for(sha: str, repo: str, once: bool) -> str:
    """`passed`, `failed` or `none`. An error counts as pending."""
    started = clock()
    for count in range(1, MAX_ASKS + 1):
        missing = False
        try:
            if not repo:
                repo = api("repos/{owner}/{repo}")["full_name"]
            run, jobs = ask(sha, repo)
            missing = run is None
            answer = judge(run, jobs, sha, repo)
        except _ERRORS as err:
            print(f"GitHub could not be asked ({err})", file=sys.stderr)
            answer = "pending"
        if answer != "pending":
            return answer
        elapsed = clock() - started
        if (once or count == MAX_ASKS
                or elapsed + ASK_EVERY_SECONDS > MAX_WAIT_SECONDS
                or (missing and elapsed >= MISSING_RUN_SECONDS)):
            break
        sleep(ASK_EVERY_SECONDS)
    return "none"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--commit", required=True)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[0-9a-f]{40}", args.commit):
        parser.error("--commit needs the full 40-character SHA")
    answer = wait_for(args.commit, os.environ.get("GITHUB_REPOSITORY") or "",
                      args.once)
    print(answer)
    if answer == "failed":
        print("The phone tests ran and failed in Tests on this commit. "
              "Nothing ships.", file=sys.stderr)
        return 1
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"tests={answer}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
