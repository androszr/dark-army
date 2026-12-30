"""The other Macs that run our tests: the list, its bounds, the slots and the
one ssh command (`docs/testing-machines.md`).

One copy of the rule for two readers: the daemon imports it, and
`tools/other_mac.py` loads it by its path. So it is standard library only,
Python 3.9, and imports nothing of ours. Every function that touches a file
takes the state folder; nothing here finds it by itself.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import statistics
import tempfile
import time
from pathlib import Path

LIST_NAME = "test-machines.json"
STATE_NAME = "test-machines-state.json"
RUNS_NAME = "test-machine-runs.jsonl"
FOLDER_NAME = "test-machines"
RUNS_KEEP = 500
MOST_MACHINES = 12
MOST_SLOTS = 4
#: Matching results before a merge that raise the trust.
NEEDED = 10
KINDS = ("cards", "merges", "panel", "phone")
#: What one whole host run on a machine proves.
HOST_KINDS = ("cards", "merges")
#: The Mac app's tests and the iPhone's. Each proves itself alone, and has the
#: machine to itself while it runs.
SWIFT_KINDS = ("panel", "phone")
#: A row or a slot may also say another project's own checks, which has no
#: switch of its own (`project_of`).
ROW_KINDS = KINDS + ("project",)
WHENS = ("free", "busy", "night")
STEPS = ("address", "trust", "checks", "prepare", "trial", "done")
RESULTS = ("passed", "failed", "nothing")
COMPARED = ("", "matched", "wrong_yes", "only_there")
WHY_HERE = ("off", "not_ready", "unreachable", "untrusted", "battery",
            "would_sleep", "unplugged", "hot",
            "disk", "asleep", "signed_out", "busy", "resting", "not_now",
            "kind_off", "secret_file", "test_tools_changed", "spot_check",
            "lost", "unclear")
#: How long a machine is left alone after it said no, by the reason.
REST = {"unreachable": 600.0, "untrusted": 600.0, "not_ready": 600.0,
        "signed_out": 600.0, "disk": 600.0, "battery": 300.0, "would_sleep": 300.0,
        "unplugged": 120.0, "hot": 300.0,
        "busy": 120.0, "asleep": 600.0, "lost": 1800.0, "unclear": 1800.0}
#: Free room below which nothing is sent.
DISK_LEAST_GB = 10
#: No run starts there below this battery percent, on its charger or not; a run
#: that goes ends there at the lower one, off its charger.
BATTERY_LEAST, BATTERY_STOP = 25, 10

_ID = re.compile(r"^[0-9a-f]{8}$")
_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")
_FINGERPRINT = re.compile(r"^SHA256:[A-Za-z0-9+/]{43}$")

SSH = "/usr/bin/ssh"
#: What the other Mac is asked to run, always the same words: read a length,
#: then so many bytes, and run them. Everything else follows on its input, so
#: no value ever becomes shell text. Unbuffered: the program reads on where
#: this stopped.
REMOTE = ("/usr/bin/python3 -I -c 'import io\n"
          "f=io.FileIO(0,closefd=False)\n"
          "n=int(f.readline(12))\n"
          'b=b""\n'
          "while len(b)<n:\n"
          " c=f.read(n-len(b))\n"
          " if not c: raise SystemExit(3)\n"
          " b+=c\n"
          'exec(compile(b,"dark-army","exec"),{"__name__":"__main__"})\'')
_OPTIONS = (
    "BatchMode=yes", "NumberOfPasswordPrompts=0", "StrictHostKeyChecking=yes",
    "PreferredAuthentications=publickey", "IdentitiesOnly=yes",
    "IdentityAgent=none", "GlobalKnownHostsFile=/dev/null",
    "HostKeyAlgorithms=ssh-ed25519", "VerifyHostKeyDNS=no",
    "UpdateHostKeys=no", "ForwardAgent=no", "ForwardX11=no",
    "ClearAllForwardings=yes", "Tunnel=no", "PermitLocalCommand=no",
    "RemoteCommand=none", "RequestTTY=no", "ControlMaster=no",
    "ControlPath=none", "ConnectTimeout=5", "ConnectionAttempts=1",
    "ServerAliveInterval=5", "ServerAliveCountMax=3")


# --- names and bounds ------------------------------------------------------------


def valid_id(value) -> bool:
    return isinstance(value, str) and bool(_ID.match(value))


def valid_name(value) -> bool:
    """1 to 40 printable characters, none of them a space at an end."""
    return (isinstance(value, str) and 1 <= len(value) <= 40
            and value.isprintable() and value == value.strip())


def valid_address(value) -> bool:
    """`user@host`, both of a closed alphabet, neither starting with `-` or
    `.`: never an option and never shell text."""
    if not isinstance(value, str) or len(value) > 253 or not value.isascii():
        return False
    user, at, host = value.partition("@")
    return bool(at and _PART.fullmatch(user) and _PART.fullmatch(host))


def valid_fingerprint(value) -> bool:
    return isinstance(value, str) and bool(_FINGERPRINT.fullmatch(value))


def _whole(value, low: int, high: int, default: int) -> int:
    if type(value) is not int:
        return default
    return max(low, min(high, value))


def bounds(machine: dict) -> tuple:
    """`(most whole runs at once, most tests side by side)`."""
    cores = _whole(machine.get("cores"), 0, 1024, 0)
    memory = _whole(machine.get("memory_gb"), 0, 65536, 0)
    return (max(1, min(MOST_SLOTS, cores // 4, memory // 8)),
            max(2, min(12, cores)))


def workers(machine: dict) -> int:
    """How many tests go side by side in one run there."""
    asked = machine.get("side_by_side") or 0
    return asked or min(8, max(2, machine["cores"] // machine["runs_at_once"]))


def clean(raw) -> "dict | None":
    """One entry of the list with every rule applied, or None. A key this copy
    does not know is kept."""
    if not isinstance(raw, dict) or not valid_id(raw.get("id")) \
            or not valid_address(raw.get("address")):
        return None
    out = dict(raw)
    out["name"] = raw["name"] if valid_name(raw.get("name")) else "Mac"
    out["step"] = raw["step"] if raw.get("step") in STEPS else "address"
    out["on"] = raw.get("on") is True and out["step"] == "done"
    at = raw.get("added_at")
    out["added_at"] = at if type(at) in (int, float) else 0
    out["cores"] = _whole(raw.get("cores"), 0, 1024, 0)
    out["memory_gb"] = _whole(raw.get("memory_gb"), 0, 65536, 0)
    runs_most, side_most = bounds(out)
    out["runs_at_once"] = _whole(raw.get("runs_at_once"), 1, runs_most, 1)
    side = _whole(raw.get("side_by_side"), 0, side_most, 0)
    out["side_by_side"] = 2 if side == 1 else side
    out["when"] = raw["when"] if raw.get("when") in WHENS else "free"
    kinds = raw["kinds"] if isinstance(raw.get("kinds"), dict) else {}
    done = out["step"] == "done"
    out["kinds"] = {**kinds, **{
        k: kinds.get(k, done and k in HOST_KINDS) is True for k in KINDS}}
    return out


# --- the files -------------------------------------------------------------------


def write_private(path: Path, text: str) -> None:
    """Whole or not at all, for this user alone. Raises `OSError`."""
    fd, spare = tempfile.mkstemp(dir=str(path.parent), prefix=path.name, suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(spare, str(path))
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(spare)
        raise


def read_doc(path: Path) -> "tuple[dict, bool]":
    """`(what the file holds, damaged)`; a missing file is an empty one."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}, False
    except (OSError, ValueError):
        return {}, True
    return (doc, False) if isinstance(doc, dict) else ({}, True)


def read_list(folder: Path) -> list:
    """The machines, in the person's order. A damaged file reads empty."""
    doc, damaged = read_doc(folder / LIST_NAME)
    rows = doc.get("machines")
    if damaged or not isinstance(rows, list):
        return []
    found: dict = {}
    for raw in rows:
        machine = clean(raw)
        if machine is not None:
            found.setdefault(machine["id"], machine)
    return list(found.values())[:MOST_MACHINES]


def write_list(folder: Path, change, named=()) -> list:
    """`change(machines)` applied to a fresh reading and written whole. The
    daemon alone calls this, on a person's press; `named` are the fields it set,
    written even where this copy reads them so already."""
    path = folder / LIST_NAME
    doc, damaged = read_doc(path)
    rows = doc.get("machines", [])
    if damaged or not isinstance(rows, list):  # set aside, never written over
        os.replace(str(path), "%s.damaged-%d" % (path, int(time.time())))
        doc, rows = {}, []
    before = {m["id"]: m for m in read_list(folder)}
    raws: dict = {}
    strange = []  # an entry this copy cannot read stays as it is
    for raw in rows:
        machine = clean(raw)
        if machine is None or machine["id"] not in before:
            strange.append(raw)
        elif machine["id"] not in raws:  # a second one of the same id goes
            raws[machine["id"]] = raw
    machines = change(list(before.values()))
    # Only what the press changed is written: a step or a word of a newer build
    # is not turned into this one's.
    kept = [{**m, **raws.get(m["id"], {}), **{
        k: v for k, v in m.items() if k not in before.get(m["id"], {})
        or before[m["id"]][k] != v or k in named and before[m["id"]] is not m}}
        for m in machines]
    write_private(path, json.dumps({**doc, "v": 1, "machines": kept + strange}, indent=1))
    return machines


def _state_rows(folder: Path) -> dict:
    doc, _damaged = read_doc(folder / STATE_NAME)
    rows = doc.get("machines")
    return rows if isinstance(rows, dict) else {}


def _numbers(value) -> list:
    return [float(v) for v in value if type(v) in (int, float) and v >= 0] \
        if isinstance(value, list) else []


def state_of(rows: dict, machine_id: str) -> dict:
    raw = rows.get(machine_id)
    raw = raw if isinstance(raw, dict) else {}
    out = dict(raw)
    out["trust"] = _whole(raw.get("trust"), 0, 1000000, 0)
    out["proved"] = [k for k in KINDS if k in raw["proved"]] \
        if isinstance(raw.get("proved"), list) else []
    out["times"] = _numbers(raw.get("times"))[-5:]
    swift = raw.get("swift_times")
    swift = swift if isinstance(swift, dict) else {}
    out["swift_times"] = {**swift, **{k: _numbers(swift.get(k))[-5:] for k in SWIFT_KINDS}}
    until = raw.get("rest_until")
    out["rest_until"] = float(until) if type(until) in (int, float) else 0.0
    out["rest_why"] = raw["rest_why"] if raw.get("rest_why") in WHY_HERE else ""
    resting = raw.get("swift_rest")
    resting = resting if isinstance(resting, dict) else {}
    out["swift_rest"] = {k: float(v) for k, v in resting.items()
                         if k in SWIFT_KINDS and type(v) in (int, float)}
    digest = raw.get("venv_digest")
    out["venv_digest"] = digest if isinstance(digest, str) else ""
    seen = raw.get("seen")
    out["seen"] = seen if isinstance(seen, dict) else {}
    return out


def project_of(state: dict, key: str) -> dict:
    """What this machine has shown for the project whose first commit is `key`:
    missing reads as not proved."""
    rows = state.get("projects")
    raw = rows.get(key) if isinstance(rows, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    until = raw.get("rest_until")
    return {"proved": raw.get("proved") is True, "times": _numbers(raw.get("times"))[-5:],
            "rest_until": float(until) if type(until) in (int, float) else 0.0}


def times_of(state: dict, kind: str) -> list:
    """The seconds of the last passed runs of this kind of tests there."""
    return state.get("swift_times", {}).get(kind, []) if kind in SWIFT_KINDS \
        else state.get("times", [])


def add_time(state: dict, kind: str, seconds: int) -> None:
    times = (times_of(state, kind) + [seconds])[-5:]
    if kind in SWIFT_KINDS:
        state["swift_times"] = {**state.get("swift_times", {}), kind: times}
    else:
        state["times"] = times


def read_state(folder: Path) -> dict:
    """What each machine has shown, by its id."""
    rows = _state_rows(folder)
    return {k: state_of(rows, k) for k in rows if valid_id(k)}


@contextlib.contextmanager
def _alone(folder: Path):
    """One writer of the state and the runs at a time."""
    home = folder / FOLDER_NAME
    home.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(str(home / "state.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def change_state(folder: Path, machine_id: str, change) -> None:
    """`change(state)` on one machine's state, in place; `None` forgets it."""
    with _alone(folder):
        rows = dict(_state_rows(folder))
        if change is None:
            rows.pop(machine_id, None)
        else:
            mine = state_of(rows, machine_id)
            change(mine)
            rows[machine_id] = mine
        write_private(folder / STATE_NAME, json.dumps({"v": 1, "machines": rows}))


def rest(folder: Path, machine_id: str, why: str, kind: str = "cards") -> None:
    """Leave it alone for a while: for this kind only, when a Swift run's answer
    says nothing about the machine itself."""
    def leave_alone(state: dict) -> None:
        if kind in SWIFT_KINDS and why in ("not_ready", "unclear"):
            state["swift_rest"][kind] = time.time() + REST[why]
            return
        state["rest_until"] = time.time() + REST.get(why, 600.0)
        state["rest_why"] = why
    change_state(folder, machine_id, leave_alone)


def add_row(folder: Path, **row) -> None:
    """One line about a run: closed words and numbers, never a name."""
    whole = {"at": round(time.time(), 1), "machine": "", "kind": "cards", "card": "",
             "commit": "", "seconds": 0, "result": "nothing", "passed": 0,
             "skipped": 0, "why_here": "", "compared": "", "trial": False}
    whole.update(row)
    path = folder / RUNS_NAME
    with _alone(folder):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        write_private(path, "\n".join(lines[1 - RUNS_KEEP:] + [json.dumps(whole)]) + "\n")


def read_rows(folder: Path) -> list:
    """The rows on record, oldest first, each in the closed words."""
    try:
        lines = (folder / RUNS_NAME).read_text(encoding="utf-8",
                                               errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or type(row.get("at")) not in (int, float):
            continue
        out.append({
            "at": row["at"],
            "machine": row["machine"] if valid_id(row.get("machine")) else "",
            "kind": row["kind"] if row.get("kind") in ROW_KINDS else "cards",
            "card": _card(row.get("card")), "commit": _commit(row.get("commit")),
            "seconds": _whole(row.get("seconds"), 0, 10 ** 6, 0),
            "result": row["result"] if row.get("result") in RESULTS else "nothing",
            "passed": _whole(row.get("passed"), 0, 10 ** 7, 0),
            "skipped": _whole(row.get("skipped"), 0, 10 ** 7, 0),
            "why_here": row["why_here"] if row.get("why_here") in WHY_HERE else "",
            "compared": row["compared"] if row.get("compared") in COMPARED else "",
            "trial": row.get("trial") is True})
    return out


# --- a slot: one run on one machine ------------------------------------------------


def _card(value) -> str:
    return value if valid_id(value) else ""


def _commit(value) -> str:
    return value if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) \
        else ""


def slot_path(lock: Path, machine_id: str, number: int) -> str:
    return "%s.machine-%s.%d" % (lock, machine_id, number)


def write_slot(fd: int, line: dict) -> None:
    data = (json.dumps(line) + "\n").encode("utf-8")
    os.pwrite(fd, data, 0)
    os.ftruncate(fd, len(data))


def _hold(lock: Path, machine_id: str, number: int, line: dict) -> "int | None":
    fd = os.open(slot_path(lock, machine_id, number), os.O_RDWR | os.O_CREAT, 0o600)
    for _look in range(3):  # a reader holds it for a moment
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            write_slot(fd, line)
            return fd
        except BlockingIOError:
            time.sleep(0.02)
    os.close(fd)
    return None


def take_slot(lock: Path, machine: dict, line: dict) -> "int | None":
    """A held slot of this machine, its line written, or None when every one is
    taken. The kernel frees it when its holder ends."""
    for number in range(1, machine["runs_at_once"] + 1):
        fd = _hold(lock, machine["id"], number, line)
        if fd is not None:
            return fd
    return None


def take_all(lock: Path, machine_id: str, line: "dict | None" = None) -> list:
    """Every slot, for Prepare, or none of them. With `line`, for a run that has
    the machine to itself: the first slot says it, the others say nothing."""
    held: list = []
    rest = {"v": 1, "pid": os.getpid(), "prepare": True, **({"beside": True} if line else {})}
    for number in range(1, MOST_SLOTS + 1):
        fd = _hold(lock, machine_id, number, line if line and number == 1 else rest)
        if fd is None:
            for other in held:
                os.close(other)
            return []
        held.append(fd)
    return held


def read_slots(lock: Path, machine_id: str, prepares: bool = False) -> list:
    """The lines of the runs going on this machine now, in the closed words;
    with `prepares`, a Prepare that holds them too."""
    out = []
    for number in range(1, MOST_SLOTS + 1):
        try:
            fd = os.open(slot_path(lock, machine_id, number), os.O_RDONLY)
        except OSError:
            continue
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                continue  # nobody holds it
            except BlockingIOError:
                pass
            text = os.pread(fd, 4096, 0).split(b"\n", 1)[0]
        except OSError:
            continue
        finally:
            os.close(fd)
        try:
            line = json.loads(text)
        except (ValueError, RecursionError):
            line = {}
        line = line if isinstance(line, dict) else {}
        if line.get("prepare") is True and (not prepares or line.get("beside") is True):
            continue
        since, percent = line.get("since"), line.get("percent")
        out.append({
            "kind": line["kind"] if line.get("kind") in ROW_KINDS else "cards",
            "card": _card(line.get("card")),
            "since": since if type(since) in (int, float) else 0,
            "percent": percent if type(percent) is int and 0 <= percent <= 100 else None,
            "commit": _commit(line.get("commit")),
            "compare": line.get("compare") is True, "trial": line.get("trial") is True})
    return out


# --- choosing -----------------------------------------------------------------------


def not_now(machine: dict, state: dict, kind: str, now: float, would_wait: bool,
            trial: bool = False) -> str:
    """Why nothing is sent to this machine at this moment, or "". A reading
    counts while it is fresh; the machine itself is asked again anyway."""
    if not trial:
        if not machine["on"]:
            return "off"
        if not machine["kinds"].get(kind) \
                or kind in SWIFT_KINDS and kind not in state["proved"]:
            return "kind_off"
        if machine["when"] == "busy" and not would_wait:
            return "not_now"
        if machine["when"] == "night" and 7 <= time.localtime(now).tm_hour < 22:
            return "not_now"
        until = max(state["rest_until"], state["swift_rest"].get(kind, 0.0))
        if now < until <= now + max(REST.values()):
            return "resting"
    seen = state["seen"]
    at = seen.get("at")
    if type(at) in (int, float) and 0 <= now - at <= 90:
        return reading_says(seen)
    return ""


def power_says(charging, battery, lid_closed, stays_awake) -> str:
    """Why its power keeps runs away, or "": the one rule, here and there. A
    level it does not say is enough on the charger only. Off the charger with
    the lid closed macOS falls asleep, unless its owner switched sleep off."""
    if type(battery) in (int, float):
        if battery < BATTERY_LEAST:
            return "battery"
    elif charging is False:
        return "unplugged"
    if charging is False and lid_closed is True and stays_awake is False:
        return "would_sleep"
    return ""


def reading_says(seen: dict) -> str:
    """The reason in a reading that keeps runs away, or ""."""
    power = power_says(*(seen.get(k) for k in (
        "charging", "battery", "lid_closed", "stays_awake")))
    if power:
        return power
    if seen.get("thermal") in ("hot", "critical"):
        return "hot"
    if type(seen.get("disk_gb")) is int and seen["disk_gb"] < DISK_LEAST_GB:
        return "disk"
    return "signed_out" if seen.get("screen") is False else ""


def in_order(machines: list, states: dict, kind: str = "cards") -> list:
    """The fastest first, by the median of its last passed runs of this kind; a
    machine never timed goes last."""
    def median(machine: dict) -> float:
        times = times_of(states.get(machine["id"], {}), kind)
        return statistics.median(times) if times else float("inf")
    return sorted(machines, key=median)


# --- the connection ------------------------------------------------------------------


def key_folder(folder: Path, machine_id: str) -> Path:
    return folder / FOLDER_NAME / machine_id


def _quoted(path: Path) -> str:
    return '"%s"' % str(path).replace("%", "%%")


def ssh_argv(machine: dict, folder: Path) -> list:
    """The one ssh command there is. The person's own ssh configuration, keys
    and known hosts are not read, so nothing in them can weaken it."""
    home = key_folder(folder, machine["id"])
    if not valid_id(machine["id"]) or not valid_address(machine["address"]):
        raise ValueError("not a machine")
    argv = [SSH, "-F", "/dev/null", "-T", "-a", "-x", "-i", str(home / "key")]
    for option in _OPTIONS + (
            "UserKnownHostsFile=%s" % _quoted(home / "known_hosts"),
            "HostKeyAlias=%s" % machine["id"]):
        argv += ["-o", option]
    return argv + ["--", machine["address"], REMOTE]


def ssh_env() -> dict:
    return {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "PATH")
            if k in os.environ}


def ssh_said(text: str) -> str:
    """The word for a connection that failed, from ssh's own last words, which
    are never shown."""
    low = text.lower()
    if "host key" in low or "permission denied" in low or "identification has" in low:
        return "untrusted"
    return "unreachable"


def program(sources: Path, *names: str) -> bytes:
    """The programs `names` (files in `sources`) as one text for the other Mac,
    behind its length. The last one's `main` runs."""
    texts = [(n, (sources / (n + ".py")).read_text(encoding="utf-8")) for n in names]
    body = ("import sys, types\n"
            "for name, text in %r:\n"
            "    m = sys.modules[name] = types.ModuleType(name)\n"
            "    exec(compile(text, name + '.py', 'exec'), m.__dict__)\n"
            "m.main()\n" % (texts,)).encode("utf-8")
    return b"%d\n" % len(body) + body
