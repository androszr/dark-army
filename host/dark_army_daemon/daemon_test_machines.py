"""The testing machines' daemon half (`docs/testing-machines.md`): the section,
the page's answer, the person's verbs and one quiet helper a machine.
`BobDaemon` inherits `MachineDeskMixin`; the work is `MachineDesk`'s, which
knows no daemon.

The daemon sends no test there. `tools/suite_lock.py` and the merge check do;
this only reads the slots they hold and the rows they leave. File and network
work is on the executor or in a child process, never on the loop.

This module must not import `daemon` at import time.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import fcntl
import hashlib
import json
import logging
import os
import secrets
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from . import machine_link as link
from . import machine_watch
from . import paths

logger = logging.getLogger("dark-army.test-machines")

#: The person's verbs, on the desk token alone.
ACTIONS = ("test_machine_add", "test_machine_look", "test_machine_trust",
           "test_machine_check", "test_machine_prepare", "test_machine_trial",
           "test_machine_stop", "test_machine_set", "test_machine_remove")
SOURCES = Path(__file__).resolve().parent
#: The pace while somebody looks or a run goes, and otherwise.
FAST, SLOW = 30, 300
LOOKING = 60.0
#: A changed reading is shown at most this often.
SHOW_EVERY = 30.0
#: After a drop: try again after these seconds, the last one from then on.
AGAIN = (30.0, 120.0, 300.0)
#: Readings beyond one a second that end a connection; how long an end may take.
BURST = 10
ENDING = 5.0
#: One figure shown moves only by a whole step, so a wobble resends nothing.
#: The battery alone is exact, for runs stop at one percent of it.
STEPS = {"cpu": 5, "chip_c": 2, "memory": 5, "battery": 1}
#: Free room under which the figure is exact and the page warns.
DISK_LOW = 20
#: The rest of what is known of its disk: its whole size, the tests' own folder,
#: and when leftovers were last cleared and how much that freed. In GB.
DISK = ("disk_total_gb", "tests_gb", "cleared_at", "cleared_gb")
CHECKOUT_EVERY = 600.0
#: The most runs in line the page names; `waiting` counts them all.
MOST_LINE = 20
NOT_TRIED = "not tried on that Mac yet"
#: What a trial may be of, and the kind its row is kept under. Setting a Mac up
#: ends with the first; the others are tried from its card.
TRIALS = {"host": "cards", "panel": "panel", "phone": "phone"}
#: The checks each of the last two needs on top of the Python tests' own, and what
#: is said of one that is not right. They stop that kind alone.
NEEDS = {"panel": ("xcode_same", "metal"), "phone": ("xcode_same", "metal", "simulator")}
LACKS = {"xcode_same": "need the same Xcode there as on this Mac",
         "metal": "need one more part of Xcode there",
         "simulator": "need an iPhone simulator there with the iOS that is tested here"}
NAMED = {"panel": "Mac app tests", "phone": "iPhone tests"}
NO_CHECKOUT = "Dark Army's own code is not on this Mac, so there are no tests to send"
GONE = "That Mac is not on the list any more"
BLANK = {"cpu": None, "chip_c": None, "memory": None, "thermal": "", "charging": None,
         "battery": None, "disk_gb": None, "lid_closed": None, "old_since": None,
         **{k: None for k in DISK}}


class No(Exception):
    """A refusal, in the words the person reads."""


def rounded(raw: dict, shown: "dict | None") -> dict:
    """A reading as it is published. A figure within one step of what is on
    show stays what it is."""
    raw, out = known(raw), dict(BLANK)
    for key, step in STEPS.items():
        value, old = raw.get(key), (shown or {}).get(key)
        if value is not None:
            out[key] = old if old is not None and abs(value - old) < step \
                else int(round(value / step) * step)
    for key in ("thermal", "charging", "lid_closed"):
        out[key] = raw[key]
    if raw["disk_gb"] is not None:
        old = (shown or {}).get("disk_gb")
        out["disk_gb"] = old if old is not None and abs(old - raw["disk_gb"]) < 2 \
            and raw["disk_gb"] >= DISK_LOW else raw["disk_gb"]
    for key in DISK:
        old = (shown or {}).get(key)
        if raw[key] is not None:
            out[key] = old if key == "tests_gb" and old is not None \
                and abs(old - raw[key]) < 1 else round(raw[key], 1)
    return out


def known(raw: dict) -> dict:
    """What a reading may hold: numbers in their range, yes or no, and a closed
    word. Everything else the other Mac said is dropped here."""
    out: dict = {}
    for key, most in (("cpu", 200), ("chip_c", 200), ("memory", 200), ("battery", 200),
                      ("disk_gb", 10 ** 5), ("disk_total_gb", 10 ** 5),
                      ("tests_gb", 10 ** 5), ("cleared_gb", 10 ** 5),
                      ("cleared_at", time.time())):
        value = raw.get(key)
        out[key] = value if type(value) in (int, float) and 0 <= value <= most else None
    out["disk_gb"] = None if out["disk_gb"] is None else int(out["disk_gb"])
    for key in ("charging", "lid_closed", "stays_awake", "screen"):
        out[key] = raw[key] if isinstance(raw.get(key), bool) else None
    thermal = raw.get("thermal")
    out["thermal"] = thermal if isinstance(thermal, str) \
        and thermal in machine_watch.THERMAL else ""
    return out


class Watch:
    """What one machine last said, and the connection it says it on."""

    def __init__(self) -> None:
        self.task: "asyncio.Task | None" = None
        self.proc = None
        self.raw: dict = {}
        self.kept: dict = {}
        self.at = self.paced_at = self.shown_at = self.kept_at = 0.0
        self.shown: "dict | None" = None
        self.dropped = ""
        self.pace = SLOW
        self.hour: deque = deque(maxlen=60)

    def hear(self, raw: dict, now: float) -> bool:
        """Take one reading; answer whether what is on show has moved."""
        self.raw, self.at, self.dropped = raw, now, ""
        figures = rounded(raw, None)
        if not self.hour or now - self.hour[-1][0] >= 55:
            self.hour.append([round(now), figures["cpu"], figures["chip_c"]])
        new = rounded(raw, self.shown)
        if new == self.shown or now - self.shown_at < SHOW_EVERY:
            return False
        self.shown, self.shown_at = new, now
        return True

    def reading(self, now: float) -> dict:
        """What is on show, with the moment of the last one once three are
        missing."""
        if self.shown is None:
            return dict(BLANK)
        old = now - max(self.at, self.paced_at) > 3 * self.pace
        return {**self.shown, "old_since": round(self.at) if old else None}

    def set_pace(self, pace: int, now: float) -> None:
        if pace != self.pace:
            self.pace, self.paced_at = pace, now
            self.speak()

    def speak(self) -> None:
        """Say the pace again: a helper that hears nothing ends itself."""
        if self.proc is not None and self.proc.stdin is not None \
                and not self.proc.stdin.is_closing():
            self.proc.stdin.write(b"%d\n" % self.pace)


def host_key(text: str) -> "tuple[str, str] | None":
    """`(its fingerprint, the line for known_hosts without a name)` of the one
    key `ssh-keyscan` answered."""
    for line in text.splitlines():
        words = line.split()
        if line.startswith("#") or len(words) < 3 or words[1] != "ssh-ed25519":
            continue
        try:
            blob = base64.b64decode(words[2], validate=True)
        except ValueError:
            continue
        if len(blob) == 51 and blob.startswith(b"\0\0\0\x0bssh-ed25519"):
            seen = base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
            return "SHA256:" + seen, "ssh-ed25519 " + words[2]
    return None


def scan(address: str) -> "tuple[str, str] | None":
    """The other Mac's identity as it shows it now. Executor."""
    done = subprocess.run(
        ["/usr/bin/ssh-keyscan", "-T", "5", "-t", "ed25519", address.partition("@")[2]],
        env=link.ssh_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=15)
    return host_key(done.stdout.decode("utf-8", "replace"))


def make_key(folder: Path, machine_id: str) -> None:
    """This machine's own key. No passphrase: one kept in the login keychain is
    refused as soon as the agent is out of reach. Executor."""
    home = link.key_folder(folder, machine_id)
    home.parent.mkdir(mode=0o700, exist_ok=True)
    home.mkdir(mode=0o700)
    subprocess.run(
        ["/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "",
         "-C", "dark-army:" + machine_id, "-f", str(home / "key")],
        env=link.ssh_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, check=True, timeout=15)


def paste_line(folder: Path, machine_id: str) -> str:
    """What the person runs once on the other Mac, in one piece. It holds only
    a public key, which may run commands and open nothing else."""
    try:
        words = (link.key_folder(folder, machine_id) / "key.pub").read_text(
            encoding="ascii").split()
        kind, key = words[0], words[1]
        base64.b64decode(key, validate=True)
    except (OSError, ValueError, IndexError):
        return ""
    if kind != "ssh-ed25519":
        return ""
    entry = "restrict ssh-ed25519 %s dark-army:%s" % (key, machine_id)
    return ("mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys && "
            "{ grep -qF '%s' ~/.ssh/authorized_keys || printf '\\n%%s\\n' '%s' >> "
            "~/.ssh/authorized_keys; } && chmod 600 ~/.ssh/authorized_keys; "
            "id -Gn | grep -qw admin && echo 'Careful: this login is an administrator.'; "
            "ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub" % (key, entry))


class MachineDesk:
    """`folder` is the state folder. The rest are the daemon's: `checkout()`
    answers Dark Army's own folder or "", `vitals()` this Mac's raw reading,
    `titles()` card titles by short id (all three on the executor), `changed()`
    asks for a new frame and `track(event, props)` counts."""

    def __init__(self, folder: Path, *, checkout, vitals, titles, changed, track) -> None:
        self.folder, self.lock = folder, folder / "heavy-suite.lock"
        self._checkout, self._vitals, self._titles = checkout, vitals, titles
        self._changed, self.track = changed, track
        self.machines: list = []
        self.states: dict = {}
        self.rows: list = []
        self.slots: dict = {}
        # From the clock, so a daemon started again never repeats a number.
        self.serial = int(time.time())
        self.section: dict = {"available": True, "usable": False, "serial": self.serial,
                              "machines": [], "here": self._nothing_here()}
        self.watches: "dict[str, Watch]" = {}
        self.jobs: dict = {}
        self.checks: dict = {}
        self.notes: dict = {}
        self.seen: dict = {}
        self.leftovers: list = []
        self.looked_at = 0.0
        self.here = Watch()
        self.root = ""
        self._root_at: "float | None" = None
        self._stamps: tuple = ()
        self._counted: "float | None" = None
        self._files = threading.RLock()
        self._poke = asyncio.Event()
        self._press = asyncio.Lock()
        self.task: "asyncio.Task | None" = None

    # -- reading (executor) ----------------------------------------------------------

    @staticmethod
    def _nothing_here() -> dict:
        return {"reading": dict(BLANK), "runs": [], "waiting": 0, "line": [], "stays": []}

    def refresh(self) -> None:
        """Read the files again and compose the section. **Executor only.** With
        no machine listed it is one look at a file that is not there."""
        with self._files:
            now = time.time()
            if self._root_at is None or now - self._root_at >= CHECKOUT_EVERY:
                self._root_at = now
                self.root = str(self._checkout() or "")
            stamps = tuple(self._stamp(name) for name in (
                link.LIST_NAME, link.RUNS_NAME))
            if stamps != self._stamps:
                if self._stamps[:1] != stamps[:1]:
                    self.machines = link.read_list(self.folder)
                self.rows = link.read_rows(self.folder) if self.machines else []
                self._stamps = stamps
                self.serial += 1
            if self.machines:
                self.states = link.read_state(self.folder)
                self._count_runs()
            self.slots = {m["id"]: link.read_slots(self.lock, m["id"])
                          for m in self.machines}
            self.compose(now)

    def _stamp(self, name: str) -> tuple:
        try:
            info = os.stat(self.folder / name)
            return info.st_mtime_ns, info.st_size, info.st_ino
        except OSError:
            return ()

    def _count_runs(self) -> None:
        """One event for each run there that has ended since the last look."""
        newest = max((r["at"] for r in self.rows), default=0.0)
        for row in self.rows if self._counted is not None else ():
            if row["at"] > self._counted and row["machine"]:
                self.track("test_machine_run_ended", {
                    "kind": row["kind"], "result": row["result"],
                    "why": row["why_here"] or "none",
                    "compared": row["compared"] or "none",
                    "minutes": row["seconds"] // 60})
        self._counted = max(newest, self._counted or 0.0)

    def compose(self, now: float) -> None:
        going = self._going_here() if self.machines else []
        titles = self._titles() if any(self.slots.values()) or any(
            r["card"] for r in going) else {}
        rows = [self._row(m, titles, now) for m in self.machines]
        self.section = {
            "available": True, "usable": bool(self.root), "serial": self.serial,
            "machines": rows,
            "here": self._here(going, titles, rows, now) if rows else self._nothing_here()}

    def _row(self, machine: dict, titles: dict, now: float) -> dict:
        key = machine["id"]
        state = self.states.get(key) or link.state_of({}, key)
        watch = self.watches.get(key)
        reading = watch.reading(now) if watch else dict(BLANK)
        runs = [{**r, "title": titles.get(r["card"], ""),
                 "percent": None if r["percent"] is None else r["percent"] // 5 * 5}
                for r in self.slots.get(key) or ()]
        word, why = self._state(machine, state, watch, reading, runs, now)
        last = next((r for r in reversed(self.rows) if r["machine"] == key), None)
        return {"id": key, "name": machine["name"], "on": machine["on"],
                "state": word, "why": why, "rests": self._rests(state, now), "reading": reading, "runs": runs,
                "last": {k: last[k] for k in ("at", "result", "seconds")} if last else None,
                "trust": {"matching": state["trust"], "needed": link.NEEDED,
                          "alone": False}}

    @staticmethod
    def _rests(state: dict, now: float) -> list:
        """Until when it is left alone after a run that proved nothing: for every
        kind of tests (`""`), or for one."""
        found = [("", state["rest_until"]), *sorted(state["swift_rest"].items())]
        return [{"kind": k, "until": int(until)} for k, until in found
                if now < until <= now + max(link.REST.values())]

    @staticmethod
    def _state(machine: dict, state: dict, watch, reading: dict, runs: list,
               now: float) -> tuple:
        if machine["step"] != "done":
            return "setting_up", ""
        if runs:
            return "testing", ""
        if not machine["on"]:
            return "paused", ""
        if watch is None:
            return "unknown", ""
        if watch.dropped:
            return "offline", watch.dropped
        if watch.shown is None or reading["old_since"] is not None:
            return "unknown", ""
        why = link.reading_says(watch.raw)
        if not why and now < state["rest_until"]:
            why = state["rest_why"] or "resting"
        return ("not_ready", why) if why else ("free", "")

    def _here(self, going: list, titles: dict, rows: list, now: float) -> dict:
        self.here.hear(self._vitals() or {}, now)
        line = self._line()
        free = next((r["id"] for r in rows if r["state"] == "free"), "")
        stays: list = []
        for run, waits in [(r, True) for r in line] + [(r, False) for r in going]:
            why = self._stays(run, free, waits, now) if free else ""
            rests = self._rests(self.states.get(free) or link.state_of({}, free), now)
            row = {"kind": run["kind"], "machine": free, "why": why, "until": next(
                (r["until"] for r in rests if r["kind"] == run["kind"]), None)
                if why == "resting" else None}
            if why and row not in stays:
                stays.append(row)
        return {"reading": {**(self.here.shown or BLANK), "old_since": None},
                "waiting": len(line), "line": [r["kind"] for r in line[:MOST_LINE]], "stays": stays,
                "runs": [{**{k: v for k, v in r.items() if k not in ("front", "folder", "use")},
                          "title": titles.get(r["card"], "")} for r in going]}

    def _stays(self, run: dict, key: str, waits: bool, now: float) -> str:
        """Why a run is on this Mac while the machine `key` is free, in a closed
        word: the first of `tools/other_mac.py`'s own rules that keeps it. "" when
        none is certain: a line of an older copy does not say what its run is for."""
        machine = next(m for m in self.machines if m["id"] == key)
        state = self.states.get(key) or link.state_of({}, key)
        if run["front"]:
            return "decides"
        if run["use"] == "review":
            return "review"
        if run["kind"] == "other" or run["use"] == "build":
            return "no_suite"
        if not run["use"]:
            return ""
        if run["kind"] not in self._proved(machine, state):
            return "not_tried"
        if not machine["kinds"][run["kind"]]:
            return "kind_off"
        no = link.not_now(machine, state, run["kind"], now, waits)
        if no in ("not_now", "resting"):
            return no
        return "" if run["folder"] else "no_folder"

    @staticmethod
    def _run_here(line: dict, front: bool) -> dict:
        """What a holder line or a ticket says of its run. An older copy's line
        has no kind and was a host run; an empty kind is a build or a picture."""
        kind, cwd = line.get("kind", "host"), str(line.get("cwd") or "")
        kind = kind if kind in ("panel", "phone") else "other" if kind != "host" \
            else "merges" if front else "cards"
        use = line.get("use") if line.get("use") in ("review", "tests", "build") else ""
        return {"kind": kind, "front": front, "folder": "/.worktrees/" in cwd, "use": use}

    def _line(self) -> list:
        """The runs that wait in this Mac's line, the first one first."""
        out = []
        with contextlib.suppress(OSError):
            for name in sorted(os.listdir("%s.queue" % self.lock)):
                tail = name.rsplit("-", 1)[-1]
                if not tail.isdigit() or not _alive(int(tail)):
                    continue
                try:
                    ticket = json.loads(Path("%s.queue" % self.lock, name).read_text(
                        encoding="utf-8"))
                except (OSError, ValueError, RecursionError):
                    ticket = {}
                out.append(self._run_here(ticket if isinstance(ticket, dict) else {},
                                          "-front-" in name))
        return out

    def _going_here(self) -> list:
        """The runs that hold this Mac's own places, from their holder lines. The
        kernel's lock says that one is held (`suite_lock.going_places`)."""
        out = []
        for name in (str(self.lock), str(self.lock) + ".2"):
            try:
                with open(name, encoding="utf-8") as handle:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
                        continue
                    except BlockingIOError:
                        line = json.loads(handle.read(4096))
                card = str(line.get("cwd") or "").partition("/.worktrees/card-")[2][:8]
                out.append({**self._run_here(line, line.get("front") is True),
                            "card": card if link.valid_id(card) else "",
                            "since": line["since"] if type(line.get("since"))
                            in (int, float) else 0, "percent": None, "commit": "",
                            "compare": False, "trial": False})
            except (OSError, ValueError, TypeError, AttributeError, RecursionError):
                continue
        return out

    def page(self) -> dict:
        """The page's answer. **Executor only.**"""
        with self._files:
            self.refresh()
            titles = self._titles()
            rows = {r["id"]: r for r in self.section["machines"]}
            machines = []
            for machine in self.machines:
                key = machine["id"]
                state = self.states.get(key) or link.state_of({}, key)
                runs_most, side_most = link.bounds(machine)
                proved = self._proved(machine, state)
                watch, job = self.watches.get(key), self.jobs.get(key)
                machines.append({
                    **rows[key], "address": machine["address"], "step": machine["step"],
                    "cores": machine["cores"] or None, "when": machine["when"],
                    "runs_at_once": machine["runs_at_once"], "runs_most": runs_most,
                    "side_by_side": machine["side_by_side"], "side_most": side_most,
                    "kinds": {k: self._kind(k, machine, k in proved) for k in link.KINDS},
                    "fingerprint_seen": self.seen.get(key, ""),
                    "paste_line": paste_line(self.folder, key),
                    "checks": self.checks.get(key, []) + [
                        n for n in self.notes.get(key, {}).values()
                        if n["id"] in ("prepare", "trial")],
                    "job": {k: job[k] for k in ("kind", "test", "percent", "words", "since")}
                    if job else None,
                    "hour": list(watch.hour) if watch else []})
            return {"machines": machines, "leftovers": list(self.leftovers), "runs": [
                {**r, "title": titles.get(r["card"], "")} for r in self.rows[-30:]]}

    def _kind(self, kind: str, machine: dict, tried: bool) -> dict:
        """One kind of tests on one machine: its switch, how its last trial went
        and what is missing there for it."""
        key = machine["id"]
        last = next((r for r in reversed(self.rows) if r["trial"] and r["machine"] == key
                     and r["kind"] == kind), None)
        said = self.notes.get(key, {}).get("trial_" + kind) or {"state": "ok"}
        lacks = self._lacks(key, kind)
        return {"on": machine["kinds"][kind], "tried": tried,
                "said": "" if said["state"] == "ok" else said["words"],
                "last": {k: last[k] for k in ("at", "result", "seconds")} if last else None,
                "missing": "%s %s." % (NAMED[kind], LACKS[lacks["id"]]) if lacks else "",
                "fix": "%s. Put the same version on that Mac." % lacks.get("words")
                if lacks.get("id") == "xcode_same" else str(lacks.get("fix") or ""),
                "copy": str(lacks.get("copy") or "")}

    def _lacks(self, key: str, kind: str) -> dict:
        """The first check that is not right of those this kind needs, or {}."""
        return next((c for name in NEEDS.get(kind, ()) for c in self.checks.get(key, ())
                     if isinstance(c, dict) and c.get("id") == name
                     and c.get("state") in ("warn", "bad")), {})

    @staticmethod
    def _proved(machine: dict, state: dict) -> set:
        """A host trial is behind every machine that is set up."""
        return {*state["proved"], *(link.HOST_KINDS if machine["step"] == "done" else ())}

    # -- the helpers (loop) -------------------------------------------------------------

    def look(self) -> None:
        """Somebody is reading: the machines are asked more often for a while."""
        fresh = time.time() - self.looked_at < LOOKING
        self.looked_at = time.time()
        if self.machines and not fresh:
            self._poke.set()

    async def keep(self) -> None:
        """One look now and then, and at once after a press."""
        loop = asyncio.get_running_loop()
        while True:
            try:
                await loop.run_in_executor(None, self.refresh)
                self.reconcile(time.time())
            except Exception as error:  # noqa: BLE001 - its words may name a path
                logger.warning("the testing machines were not read (%s)", type(error).__name__)
            self._poke.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._poke.wait(), 15.0 if self.machines else 60.0)

    def reconcile(self, now: float) -> None:
        """One helper for each machine that is on, none for any other."""
        wanted = {m["id"]: m for m in self.machines if m["on"]} if self.root else {}
        for key in [k for k in self.watches if k not in wanted]:
            task = self.watches.pop(key).task
            if task is not None:
                task.cancel()
        for key, machine in wanted.items():
            watch = self.watches.setdefault(key, Watch())
            watch.set_pace(FAST if self.slots.get(key) or now - self.looked_at < LOOKING
                           else SLOW, now)
            if watch.task is None or watch.task.done():
                watch.task = asyncio.create_task(self._watch(watch, machine))

    async def _watch(self, watch: Watch, machine: dict) -> None:
        tries = 0
        while True:
            began = time.monotonic()
            try:
                watch.dropped = await self._listen(watch, machine)
            except Exception as error:  # noqa: BLE001 - whatever it sent, it waits
                logger.warning("a testing machine was not read (%s)", type(error).__name__)
                watch.dropped = "unreachable"
            tries = 0 if time.monotonic() - began > 600 else tries
            await self._again()
            await asyncio.sleep(AGAIN[min(tries, len(AGAIN) - 1)])
            tries += 1

    async def _listen(self, watch: Watch, machine: dict) -> str:
        """One connection, until it ends; the word for why it did."""
        loop = asyncio.get_running_loop()
        program = await loop.run_in_executor(
            None, link.program, SOURCES, "machine_sensors", "machine_watch")
        proc = await asyncio.create_subprocess_exec(
            *link.ssh_argv(machine, self.folder), env=link.ssh_env(), cwd="/",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            limit=1 << 16, start_new_session=True)
        watch.proc = proc
        try:
            proc.stdin.write(program)
            watch.speak()
            spoke, began, heard = time.time(), time.monotonic(), 0
            while True:
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), 30.0)
                except asyncio.TimeoutError:
                    if time.time() - max(spoke, watch.paced_at) > 3 * watch.pace:
                        return "unreachable"
                    continue
                if not line:
                    break
                heard += 1
                if heard > BURST + time.monotonic() - began:
                    return "unclear"
                got = json.loads(line)
                if not isinstance(got, dict):
                    raise ValueError("not a reading")
                got, spoke = known(got), time.time()
                watch.speak()
                back = bool(watch.dropped)
                if watch.hear(got, spoke) or back:
                    await self._again()
                await self._keep_reading(watch, machine["id"], spoke)
            with contextlib.suppress(asyncio.TimeoutError):
                last = await asyncio.wait_for(proc.stderr.read(4096), 2.0)
                return link.ssh_said(last.decode("utf-8", "replace"))
            return "unreachable"
        finally:
            watch.proc = None
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            # `wait` also waits for the pipes, and one that is full is paused.
            proc._transport.close()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(proc.wait(), ENDING)

    async def _keep_reading(self, watch: Watch, key: str, now: float) -> None:
        """What keeps runs away, where the test tool can read it."""
        kept = {k: watch.raw.get(k) for k in (
            "charging", "battery", "lid_closed", "stays_awake", "thermal", "disk_gb",
            "screen")}
        if now - watch.kept_at < (60 if kept == watch.kept else 10):
            return
        watch.kept, watch.kept_at = kept, now

        def write() -> None:
            if any(m["id"] == key for m in self.machines):
                link.change_state(self.folder, key, lambda s: s.update(
                    seen={"at": round(now), **kept}))
        await asyncio.get_running_loop().run_in_executor(None, write)

    async def _again(self) -> None:
        await asyncio.get_running_loop().run_in_executor(None, self.refresh)
        self._changed()

    async def stop(self) -> None:
        """End every helper and every child this daemon started."""
        tasks = [w.task for w in self.watches.values()] + [self.task] \
            + [j["task"] for j in self.jobs.values()]
        self.watches, tasks = {}, [t for t in tasks if t is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=2 * ENDING)

    # -- the person's verbs (loop) -----------------------------------------------------------

    async def act(self, action: str, payload: dict) -> tuple:
        """`(ok, words, id)`."""
        key = payload.get("id")
        key = key if link.valid_id(key) else ""
        try:
            if action not in ACTIONS:
                raise No("Dark Army does not know that press")
            async with self._press:
                await asyncio.get_running_loop().run_in_executor(None, self.refresh)
                if action == "test_machine_add":
                    key = await self._off(self._add, payload)
                else:
                    machine = next((m for m in self.machines if m["id"] == key), None)
                    if machine is None:
                        raise No(GONE)
                    await getattr(self, "_do_" + action[len("test_machine_"):])(
                        machine, payload)
        except No as no:
            return False, str(no), key
        except (OSError, ValueError, subprocess.SubprocessError):
            logger.warning("%s did not finish", action)
            return False, "That did not work. Try it again", key
        self.serial += 1
        self._poke.set()
        await self._again()
        return True, "", key

    @staticmethod
    async def _off(work, *args):
        """`work` on the executor."""
        return await asyncio.get_running_loop().run_in_executor(None, work, *args)

    def _step(self, step: str, ok: bool, test: str = "") -> None:
        self.track("test_machine_step", {"step": step, "ok": ok, "tests": test or "none",
                                          "machines": len(self.machines)})

    def _write(self, key: str, **fields) -> None:
        """New fields of one machine. Executor."""
        with self._files:
            self.machines = link.write_list(self.folder, lambda machines: [
                link.clean({**m, **fields}) if m["id"] == key else m for m in machines],
                named=tuple(fields))

    def _named(self, address, but: str = "") -> str:
        if not link.valid_address(address):
            raise No("Write it as login@name, for example tests@macbook-air.local")
        if any(m["address"].lower() == address.lower() and m["id"] != but
               for m in self.machines):
            raise No("That Mac is on the list already")
        return address

    def _add(self, payload: dict) -> str:
        with self._files:
            address, name = self._named(payload.get("address")), payload.get("name")
            if not link.valid_name(name):
                raise No("Give it a name of 1 to 40 letters")
            if len(self.machines) >= link.MOST_MACHINES:
                raise No("There is room for %d Macs" % link.MOST_MACHINES)
            key = secrets.token_hex(4)
            make_key(self.folder, key)
            try:
                self.machines = link.write_list(self.folder, lambda machines: [
                    *machines, link.clean({
                        "id": key, "name": name, "address": address, "step": "trust",
                        "added_at": round(time.time())})])
            except BaseException:
                shutil.rmtree(link.key_folder(self.folder, key), ignore_errors=True)
                raise
        self._step("address", True)
        return key

    async def _do_look(self, machine: dict, _payload: dict) -> None:
        self.seen.pop(machine["id"], None)
        found = await self._off(scan, machine["address"])
        if found is None:
            raise No("It does not answer. Is it on, awake, and is Remote Login on? This "
                     "Mac may also need Local Network switched on for Dark Army, in "
                     "System Settings, Privacy & Security")
        self.seen[machine["id"]] = found[0]

    async def _do_trust(self, machine: dict, payload: dict) -> None:
        told = payload.get("fingerprint")
        if not link.valid_fingerprint(told):
            raise No("Compare the two codes first")
        found = await self._off(scan, machine["address"])
        if found is None or not secrets.compare_digest(found[0], told):
            self._step("trust", False)
            raise No("That Mac shows a different code now, so nothing was trusted")
        key = machine["id"]
        self.seen[key] = found[0]
        path, line = link.key_folder(self.folder, key) / "known_hosts", \
            "%s %s\n" % (key, found[1])
        new = machine["step"] in ("address", "trust")

        def write() -> bool:
            try:
                other = path.read_text(encoding="utf-8") != line
            except (OSError, ValueError):
                other = True
            if other and not new:  # another Mac has shown nothing yet
                self._idle(key, "Trust another Mac here")
                link.change_state(self.folder, key, None)
            if other or new:
                self._write(key, step="checks", on=False)
            link.write_private(path, line)
            return other and not new
        if await self._off(write):
            self.checks.pop(key, None)
            self.notes.pop(key, None)
        self._step("trust", True)

    async def _do_check(self, machine: dict, _payload: dict) -> None:
        if machine["step"] in ("address", "trust"):
            raise No("First say that it is the right Mac")
        self.checks[machine["id"]] = [
            {**c, "state": "waiting", "fix": "", "copy": ""}
            for c in self.checks.get(machine["id"], ())]
        self._begin(machine, "check")

    async def _do_prepare(self, machine: dict, _payload: dict) -> None:
        if machine["step"] in ("address", "trust", "checks"):
            raise No("The checks come first")
        if self.slots.get(machine["id"]):
            raise No("It is testing now. Prepare it when that run is over")
        self._begin(machine, "prepare")

    async def _do_trial(self, machine: dict, payload: dict) -> None:
        test = payload.get("kind") or "host"
        if not isinstance(test, str) or test not in (*TRIALS, *link.HOST_KINDS):
            raise No("Dark Army does not know tests of that kind")
        test = "host" if test in link.HOST_KINDS else test
        if machine["step"] not in ("trial", "done"):
            raise No("Prepare it first")
        if test != "host" and machine["step"] != "done":
            raise No("Finish setting it up first")
        self._begin(machine, "trial", test)

    async def _do_stop(self, machine: dict, _payload: dict) -> None:
        job = self.jobs.get(machine["id"])
        if job is None:
            raise No("Nothing is going that Dark Army started")
        job["stopped"] = True
        if job["proc"] is not None:
            with contextlib.suppress(ProcessLookupError):
                job["proc"].terminate()

    async def _do_set(self, machine: dict, payload: dict) -> None:
        asked = payload.get("changes")
        known = {"name", "on", "runs_at_once", "side_by_side", "when", "kinds", "address"}
        if not isinstance(asked, dict) or not asked or set(asked) - known:
            raise No("Dark Army does not know that setting")
        key, new = machine["id"], {}
        state = self.states.get(key) or link.state_of({}, key)
        if "name" in asked:
            if not link.valid_name(asked["name"]):
                raise No("Give it a name of 1 to 40 letters")
            new["name"] = asked["name"]
        if "on" in asked:
            if not isinstance(asked["on"], bool):
                raise No("Dark Army does not know that setting")
            if asked["on"] and machine["step"] != "done":
                raise No("Finish setting it up first")
            new["on"] = asked["on"]
        for name in ("runs_at_once", "side_by_side"):
            if name in asked:
                if type(asked[name]) is not int:
                    raise No("Dark Army does not know that setting")
                new[name] = asked[name]  # `link.clean` keeps it in its bounds
        if "when" in asked:
            if asked["when"] not in link.WHENS:
                raise No("Dark Army does not know that setting")
            new["when"] = asked["when"]
        if "kinds" in asked:
            kinds = asked["kinds"]
            if not isinstance(kinds, dict) or set(kinds) - set(link.KINDS) \
                    or not all(isinstance(v, bool) for v in kinds.values()):
                raise No("Dark Army does not know that setting")
            if any(v and k not in self._proved(machine, state) for k, v in kinds.items()):
                raise No(NOT_TRIED[0].upper() + NOT_TRIED[1:])
            new["kinds"] = {**machine["kinds"], **kinds}
        moved = "address" in asked and asked["address"] != machine["address"]
        if moved:
            new["address"] = self._named(asked["address"], but=key)
            new.update(step="trust", on=False)

        def write() -> None:
            if moved:
                self._idle(key, "Change its address")
                # Another Mac may stand there: it is trusted for nothing.
                with contextlib.suppress(FileNotFoundError):
                    (link.key_folder(self.folder, key) / "known_hosts").unlink()
                link.change_state(self.folder, key, None)
            self._write(key, **new)
        await self._off(write)
        for kind, on in (asked.get("kinds") or {}).items():
            if on != machine["kinds"][kind]:
                self.track("test_machine_kind_set", {"kind": kind, "on": on})
        if moved:
            for held in (self.seen, self.checks, self.notes):
                held.pop(key, None)

    def _idle(self, key: str, what: str) -> None:
        """Refuse while a run is there: asked of the slots themselves."""
        if link.read_slots(self.lock, key, True) or key in self.jobs:
            raise No("%s when nothing is running there" % what)

    async def _do_remove(self, machine: dict, _payload: dict) -> None:
        key = machine["id"]

        def write() -> None:
            self._idle(key, "Remove it")
            with self._files:
                self.machines = link.write_list(self.folder, lambda machines: [
                    m for m in machines if m["id"] != key])
                shutil.rmtree(link.key_folder(self.folder, key), ignore_errors=True)
                link.change_state(self.folder, key, None)
                for number in range(1, link.MOST_SLOTS + 1):
                    with contextlib.suppress(OSError):
                        os.unlink(link.slot_path(self.lock, key, number))
        await self._off(write)
        for held in (self.seen, self.checks, self.notes):
            held.pop(key, None)
        self.leftovers = [{
            "words": "%s still has its login for tests, the test folder and one line in "
                     "its list of keys. This line, pasted in Terminal there, clears the "
                     "last two. It deletes the whole test folder, also for another "
                     "Mac that sends its tests to the same login." % machine["name"],
            "copy": "rm -rf ~/.dark-army-tests ~/.dark-army-tests.noindex; "
                    "sed -i '' '/ dark-army:%s$/d' ~/.ssh/authorized_keys" % key}]
        self._step("removed", True)

    # -- check, prepare and trial: a child of ours, read line by line --------------------------

    def _begin(self, machine: dict, kind: str, test: str = "") -> None:
        if machine["id"] in self.jobs:
            raise No("Wait until the last press has finished")
        if not self.root:
            raise No(NO_CHECKOUT)
        self.notes.get(machine["id"], {}).pop(self._noted(kind, test), None)
        job = {"kind": kind, "test": test, "percent": None, "words": "", "since": round(time.time()),
               "proc": None, "stopped": False}
        self.jobs[machine["id"]] = job
        job["task"] = asyncio.create_task(self._work(machine["id"], job))

    async def _work(self, key: str, job: dict) -> None:
        try:
            if job["test"] in NEEDS:
                # Looked at anew, for what it needs may have come or gone since;
                # what is missing then is said on its row and nothing is sent.
                job["words"] = "Looking at that Mac first"
                found = (await self._child(key, job, "check")).get("checks")
                if isinstance(found, list) and not job["stopped"]:
                    self.checks[key] = found
            if self._lacks(key, job["test"]) and not job["stopped"]:
                self._step("checks", False, job["test"])
            else:
                more = ("--kind", job["test"]) if job["test"] in NEEDS else ()
                await self._ended(key, job, await self._child(key, job, job["kind"], *more))
        except (OSError, ValueError, RecursionError):
            logger.warning("a testing machine's %s did not finish", job["kind"])
            self._note(key, self._noted(job["kind"], job["test"]), False,
                       "Not finished: something went wrong")
        finally:
            self.jobs.pop(key, None)
        self.serial += 1
        self._poke.set()
        await self._again()

    async def _child(self, key: str, job: dict, *what: str) -> dict:
        """One run of the tool, its progress shown as the job's; its last line."""
        last: dict = {}
        env = {**link.ssh_env(), "DARK_ARMY_SUITE_LOCK": str(self.lock)}
        if "TMPDIR" in os.environ:
            env["TMPDIR"] = os.environ["TMPDIR"]
        proc = job["proc"] = await asyncio.create_subprocess_exec(
            "/usr/bin/python3", os.path.join(self.root, "tools/other_mac.py"),
            what[0], "--id", key, *what[1:], env=env, cwd="/", limit=1 << 16,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            if job["stopped"]:
                proc.terminate()
            while line := await proc.stdout.readline():
                got = json.loads(line)
                last = got if isinstance(got, dict) else {}
                percent, words = last.get("percent"), last.get("words")
                moved = (percent, words) != (job["percent"], job["words"])
                if "ok" not in last or what[0] == job["kind"]:
                    job["percent"] = percent if type(percent) is int else None
                    job["words"] = words if isinstance(words, str) else ""
                if moved and "ok" not in last:
                    self.serial += 1
                    await self._again()
            await proc.wait()
        finally:
            if proc.returncode is None:  # it clears up there by itself
                with contextlib.suppress(ProcessLookupError):
                    proc.terminate()
        return last

    @staticmethod
    def _noted(kind: str, test: str) -> str:
        """The name how a job went is kept under: a trial of one more kind is
        said on that kind's row, never among the steps of setting up."""
        return kind if test in ("", "host") else "trial_" + test

    def _note(self, key: str, kind: str, ok: bool, words: str) -> None:
        """How it went, as one more line under the checks: never one that
        holds the next step back."""
        if key in self.checks:
            self.checks[key] = [c for c in self.checks[key] if isinstance(c, dict)
                                and c.get("state") != "waiting"]
        self.notes.setdefault(key, {})[kind] = {
            "id": kind, "state": "ok" if ok else "warn", "words": words,
            "fix": "", "copy": ""}

    async def _ended(self, key: str, job: dict, last: dict) -> None:
        kind, ok = job["kind"], last.get("ok") is True
        machine = next((m for m in self.machines if m["id"] == key), None)
        if machine is None:
            return
        new: dict = {}
        if kind == "check":
            found = last.get("checks")
            self.checks[key] = found if isinstance(found, list) else []
            new = {k: last[k] for k in ("cores", "memory_gb") if type(last.get(k)) is int}
            if ok and machine["step"] == "checks":
                new["step"] = "prepare"
        elif ok and kind == "prepare" and machine["step"] == "prepare":
            new["step"] = "trial"
        elif ok and kind == "trial" and machine["step"] == "trial":
            # Of the others only what this Mac has proved: it may be another one
            # than the switches were set for.
            proved = (self.states.get(key) or link.state_of({}, key))["proved"]
            new.update(step="done", on=True, kinds={**machine["kinds"], **{
                k: k in link.HOST_KINDS or machine["kinds"][k] and k in proved
                for k in link.KINDS}})
        if kind != "check" or not self.checks[key]:
            words = "Stopped" if job["stopped"] and not ok else str(
                last.get("words") or "Not finished: something went wrong")
            self._note(key, self._noted(kind, job["test"]), ok, words)
        if new:
            await self._off(lambda: self._write(key, **new))
        self._step("checks" if kind == "check" else kind, ok, job["test"])


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


class MachineDeskMixin:
    def _machine_desk(self) -> "MachineDesk | None":
        return self.__dict__.get("_test_machines")

    def _test_machines_start(self) -> None:
        """From `run` alone: a bare daemon in a test has no desk."""
        from . import daemon_board
        desk = self._test_machines = MachineDesk(
            paths.STATE_DIR, checkout=daemon_board._find_own_checkout,
            vitals=self._test_machines_vitals, titles=self._test_machine_titles,
            changed=self._schedule_agents_push, track=self.track_event)
        desk.task = asyncio.create_task(desk.keep())

    async def _test_machines_stop(self) -> None:
        desk = self._machine_desk()
        if desk is not None:
            await desk.stop()

    def test_machines_snapshot(self) -> dict:
        """The `test_machines` section of `/api/state`, on the Mac's own door
        only. Loop; no I/O."""
        desk = self._machine_desk()
        return desk.section if desk is not None else {"available": False}

    def _test_machines_refresh(self) -> None:
        """In the hop that reads the vitals. **Executor only.**"""
        desk = self._machine_desk()
        if desk is not None and desk.machines:
            try:
                desk.refresh()
            except Exception as error:  # noqa: BLE001 - its words may name a path
                logger.warning("the testing machines were not read (%s)", type(error).__name__)

    def note_test_machines_look(self) -> None:
        desk = self._machine_desk()
        if desk is not None:
            desk.look()

    async def test_machines_page(self) -> dict:
        desk = self._machine_desk()
        if desk is None:
            return {"machines": [], "runs": [], "leftovers": []}
        desk.look()
        return await asyncio.get_running_loop().run_in_executor(None, desk.page)

    async def test_machine_action(self, action: str, payload: dict) -> tuple:
        desk = self._machine_desk()
        if desk is None:
            return False, "Dark Army is still starting. Try it again", ""
        return await desk.act(action, payload)

    def _test_machines_vitals(self) -> dict:
        """This Mac's own reading, from what the daemon holds already."""
        vitals, power = self.__dict__.get("_vitals") or {}, self.__dict__.get("_power") or {}
        ring = self.__dict__.get("_vitals_history")
        rows = ring.samples() if ring is not None else []
        return {"cpu": vitals.get("cpu_pct"), "memory": vitals.get("ram_pct"),
                "chip_c": rows[-1].get("chip_c") if rows else None,
                "thermal": machine_watch.thermal(), "battery": power.get("percent"),
                "charging": {"ac": True, "battery": False}.get(power.get("source")),
                "disk_gb": machine_watch.disk_gb()}

    def _test_machine_titles(self) -> dict:
        """Card titles by the first eight characters of the id. Executor."""
        cards = list((self.__dict__.get("_board_state") or {}).get("cards") or ())
        store = self.__dict__.get("_board")
        if store is not None:
            with contextlib.suppress(Exception):
                cards += store.done_since(time.time() - 14 * 86400, 400)
        return {str(c.get("id") or "").replace("-", "")[:8]: str(c.get("title") or "")
                for c in cards}
