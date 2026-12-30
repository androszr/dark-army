"""Another project's own checks on a testing Mac, this Mac's side: may the run
go, the loop over the machines, the packed packages, the answer, the look, the
trial and the off switch (`docs/testing-machines.md`, *A project's own checks*).

Loaded by `tools/other_mac.py`, which sets `om` to itself. The answer of
`project` is one JSON line: every asked name is in `passed`, `failed` or
`left`; only `passed` counts, the rest is the caller's to run here. Any other
end means the caller runs them all here.

Stdlib only and Python 3.9-compatible.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
import sys
import tempfile
import time
from pathlib import Path

om = None

#: What a machine holds no rest of its own for: this project alone waits.
OURS = ("unclear", "no_chrome", "no_node", "no_wall", "unknown_need", "chrome_walled")
HELPER = "elsewhere"


def _say(words: str) -> None:
    print("other Mac: " + words, file=sys.stderr, flush=True)


def _words(nothing: Exception) -> str:
    missing = getattr(nothing, "missing", ()) or (str(nothing),)
    return " Also: ".join(om.WORDS.get(word, word) for word in missing)


def _declaration_bytes(path: Path) -> bytes:
    """The declaration as it lies in a folder: a plain file, never a link."""
    if path.is_symlink() or not path.is_file():
        raise om.Nothing("off")
    with open(path, "rb") as handle:
        return handle.read(om.rules.MOST_BYTES + 1)


def _at_main(root: Path, name: str) -> bytes:
    return om._git("-C", str(root), "show", "main:" + name, raw=True)


def _key(root: Path) -> str:
    """The first commit of the project's main line."""
    return om._git("-C", str(root), "rev-list", "--max-parents=0", "main")


def _declared(text: bytes, run: str) -> dict:
    try:
        return om.rules.declared(text.decode("utf-8"), run)
    except (om.rules.Refused, UnicodeDecodeError) as refused:
        _say("dark-army-tests.json is not accepted: %s" % refused)
        raise om.Nothing("off") from None


def may_go(tool, folder: Path, cwd: str, run: str, variant: str, names: list) -> dict:
    """What would go from `cwd`, or `Nothing` with the word for why not."""
    if not os.environ.get(tool.ORIGIN_ENV, "").startswith("card-start|"):
        raise om.Nothing("off")  # only a card's build and verify
    try:
        root = Path(om._git("-C", cwd, "rev-parse", "--show-toplevel"))
    except (om.Nothing, OSError):
        raise om.Nothing("off") from None
    if root.parent.name != ".worktrees" or not tool.CARD_FOLDER.match(str(root)):
        raise om.Nothing("off")
    key = _key(root)
    if key not in om.rules.SWITCHED_ON:
        raise om.Nothing("off")
    text = _declaration_bytes(root / om.rules.FILE)
    if text != _at_main(root, om.rules.FILE):
        raise om.Nothing("test_tools_changed")  # a card may not widen its own
    found = _declared(text, run)
    if variant not in found["variants"] or not all(map(om.rules.NAME.fullmatch, names)):
        raise om.Nothing("off")
    if not any(m["on"] and om.link.project_of(
            om.link.read_state(folder).get(m["id"], {}), key)["proved"]
            for m in om.link.read_list(folder)):
        raise om.Nothing("kind_off")
    names = list(dict.fromkeys(names))
    send = [n for n in names if n not in found["here"]][:om.rules.MOST_NAMES]
    if not send:
        raise om.Nothing("off")
    return {"root": root, "key": key, "found": found, "send": send,
            "left": [n for n in names if n not in send], "run": run, "variant": variant}


def _packages(root: Path, found: dict, lockfile) -> str:
    """The checksum of what is installed in `root`, "" when the run needs none."""
    if not found["packages"]:
        return ""
    folder = root / "node_modules"
    try:
        om.rules.locked(folder, lockfile())
        return om.rules.checksum(folder, _secret)
    except (om.rules.Refused, OSError) as refused:
        _say(str(refused))
        raise om.Nothing("secret_file" if "password" in str(refused) else "unclear") from None


def _secret(name: str) -> bool:
    return any(om.fnmatch.fnmatchcase(name.lower(), glob) for glob in om.SECRET_GLOBS)


def _answer(line: dict, copy, names: list) -> dict:
    """The last line of a run as checked values, or `Nothing`."""
    lists = [line.get(k) for k in ("passed", "failed", "left")]
    if line.get("done") is not True or line.get("ids") != [copy.commit, copy.tree] \
            or not all(isinstance(x, list) and all(isinstance(n, str) for n in x)
                       for x in lists) \
            or sorted(n for x in lists for n in x) != sorted(names) \
            or line.get("code") != (1 if lists[1] else 75 if lists[2] else 0):
        raise om.Nothing("unclear")
    return {"passed": lists[0], "failed": lists[1], "left": lists[2],
            "seconds": om._count(line.get("seconds"))}


def _there(machine: dict, state: dict, folder: Path, copy, root: Path, asked: dict,
           checksum: str, told, beat) -> dict:
    """One run of `copy` there: the bundle, then the packages it lacks."""
    head = {"kind": "project", "only": [], "project": asked["key"], "run": asked["run"],
            "names": asked["send"], "variant": asked["variant"], "packages": checksum,
            "needs": asked["found"]["needs"]}

    def more(talk, answer) -> None:
        if not checksum or answer.get("packages") is True:
            return
        with tempfile.NamedTemporaryFile(dir=str(copy.spare), delete=False) as spare:
            path = Path(spare.name)
        om.rules.pack(root / "node_modules", path)
        talk.send((json.dumps({"packages": path.stat().st_size}) + "\n").encode())
        talk.send(path)
    return om.test_there(machine, state, folder, copy, [], False, None, beat, told, head,
                         more, lambda line: _answer(line, copy, asked["send"]))


def _failed_there(folder: Path, machine_id: str, key: str, why: str) -> None:
    """Who waits after no answer: this project alone, or the machine."""
    if why not in OURS:
        om.link.rest(folder, machine_id, why if why in om.link.WHY_HERE else "unclear")
        return

    def wait(state: dict) -> None:
        mine = state.setdefault("projects", {}).setdefault(key, {})
        mine["rest_until"] = time.time() + om.link.REST.get(why, 600.0)
        if why == "no_wall":
            mine["proved"] = False  # only a new trial opens it again
    om.link.change_state(folder, machine_id, wait)


def _recorded(why: str) -> str:
    """A project's own words, as the run record and the page know them."""
    if why in om.link.WHY_HERE:
        return why
    return "not_ready" if why in ("no_chrome", "chrome_walled", "no_node",
                                  "unknown_need") else "unclear"


def _send(tool, folder: Path, lock: Path, asked: dict, told: list) -> dict:
    """The answer of the first machine that gives one, or `Nothing`."""
    states, listed = om.link.read_state(folder), om.link.read_list(folder)
    who = {m["id"]: om._who(folder, m) for m in listed}
    key, root, tries, why = asked["key"], asked["root"], 0, om.Nothing("off")
    copy = None
    try:
        for machine in om.link.in_order(listed, states, "project"):
            state = states.get(machine["id"]) or om.link.state_of({}, machine["id"])
            mine, now = om.link.project_of(state, key), time.time()
            if not machine["on"] or not mine["proved"]:
                continue
            if machine["when"] == "busy" and not om.would_wait(tool, lock) \
                    or machine["when"] == "night" and 7 <= time.localtime(now).tm_hour < 22:
                why = om.Nothing("not_now")
                continue
            until = max(mine["rest_until"], state["rest_until"])  # its own, or the machine's
            if now < until <= now + max(om.link.REST.values()):
                why = om.Nothing("resting")
                continue
            reading = om.link.not_now(machine, state, "project", now, False, trial=True)
            if reading:
                why = om.Nothing(reading)
                continue
            if tries >= om.ASKED:
                break
            if copy is None:
                copy = om.Copy(root)
                copy.freeze()
                checksum = _packages(root, asked["found"],
                                     lambda: (root / "pnpm-lock.yaml").read_bytes())
            slot = {"v": 1, "pid": os.getpid(), "machine": machine["id"], "kind": "project",
                    "card": tool.card_of(str(root)), "label": "plays",
                    "since": round(now, 1), "percent": None, "commit": copy.commit,
                    "compare": False, "trial": False}
            held = om.link.take_all(lock, machine["id"], slot)
            if not held:
                why = om.Nothing("busy")
                continue
            try:
                # While the place is held, its address and identity cannot change.
                if who[machine["id"]] not in [om._who(folder, m)
                                              for m in om.link.read_list(folder) if m["on"]]:
                    continue
                tries += 1

                def beat(percent, fd=held[0], slot=slot) -> None:
                    if percent != slot["percent"]:
                        slot["percent"] = percent
                        om.link.write_slot(fd, slot)
                _say("playing %s there" % ", ".join(asked["send"]))
                got = _there(machine, state, folder, copy, root, asked, checksum, told, beat)
            except om.Nothing as nothing:
                if told:
                    raise om.Told() from None
                why = nothing
                _failed_there(folder, machine["id"], key, str(nothing))
                om.link.add_row(folder, machine=machine["id"], kind="project",
                                card=slot["card"], commit=copy.commit,
                                seconds=int(time.time() - now),
                                why_here=_recorded(str(nothing)))
                if nothing.started:
                    raise
                continue
            finally:
                om._free(held)
            om.link.add_row(
                folder, machine=machine["id"], kind="project", card=slot["card"],
                commit=copy.commit, seconds=got["seconds"], passed=len(got["passed"]),
                result="failed" if got["failed"] else "nothing" if got["left"] else "passed")
            return got
        raise why
    finally:
        if copy is not None:
            copy.close()


def main(tool, argv: list) -> int:
    """`project --run R --variant V -- NAME...`."""
    cut = argv.index("--") if "--" in argv else len(argv)
    names = argv[cut + 1:]
    parser = argparse.ArgumentParser(prog="other_mac.py project")
    parser.add_argument("--run", required=True)
    parser.add_argument("--variant", required=True)
    args = parser.parse_args(argv[:cut])
    if not names:
        parser.error("name what to run after --")
    lock, told = tool.lock_path(), []
    previous = {}
    for name in tool.LEAVE_SIGNALS:
        signum = getattr(signal, name)
        if signal.getsignal(signum) != signal.SIG_IGN:
            previous[signum] = signal.signal(signum, lambda *_: told.append(1))
    out = {"v": 1, "passed": [], "failed": [], "left": list(dict.fromkeys(names)), "why": ""}
    try:
        asked = may_go(tool, lock.parent, os.getcwd(), args.run, args.variant, names)
        got = _send(tool, lock.parent, lock, asked, told)
        out.update(passed=got["passed"], failed=got["failed"],
                   left=got["left"] + asked["left"])
    except om.Told:
        return 1
    except om.Nothing as nothing:
        out["why"] = str(nothing)
        _say("not used: %s" % _words(nothing))
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    print(json.dumps(out), flush=True)
    return 0


def look(folder: Path, machine_id: str, root: Path) -> int:
    """Everything this project needs that the machine lacks. No project is sent
    and nothing of one is started."""
    try:
        needs = om.rules.all_needs(
            _declaration_bytes(Path(root) / om.rules.FILE).decode("utf-8"))
        talk = om.Talk(om._machine(folder, machine_id), folder,
                       {"do": "look", "needs": needs})
        try:
            answer = talk.first(wait=om.ASK_XCODE)
        finally:
            talk.close()
    except (om.rules.Refused, UnicodeDecodeError) as refused:
        print("dark-army-tests.json is not accepted: %s" % refused)
        return 1
    except om.Nothing as nothing:
        print("not looked at: %s" % om.WORDS.get(str(nothing), str(nothing)))
        return 1
    found = answer.get("looked")
    found = [pair for pair in found if isinstance(pair, list) and len(pair) == 2] \
        if isinstance(found, list) else []
    things = ("node", "chrome", "wall", "screen", "power", "heat", "disk")
    missing = not found
    for thing, word in found:
        if thing not in things:
            continue
        missing = missing or bool(word)
        print("missing: %s" % om.WORDS.get(word, "something is wrong with it")
              if word else "ok: %s" % thing)
    kept = answer.get("secrets")
    kept = [n for n in kept if isinstance(n, str) and n.isprintable()][:40] \
        if isinstance(kept, list) else []
    print("possible secrets there, named and never opened: %s" % (", ".join(kept) or "none"))
    return int(missing)


def trial(tool, folder: Path, lock: Path, machine_id: str, root: Path, told: list) -> int:
    """The `trial` names of the project's main, at its first variant. All green
    proves the project there and writes the helper a card's run calls."""
    copy, held = None, []
    root = Path(root).resolve()
    try:
        if not (om.ROOT / ".git").is_dir():
            om.tell(ok=False, why="not_ready",
                    words="A trial is run from Dark Army's main checkout.")
            return 1
        key = _key(root)
        if key not in om.rules.SWITCHED_ON:
            raise om.Nothing("off")
        runs = json.loads(_at_main(root, om.rules.FILE))["runs"]
        run = sorted(runs)[0]
        found = _declared(_at_main(root, om.rules.FILE), run)
        machine = om._machine(folder, machine_id)
        copy = om.Copy(root).take(om._main_commit(root))
        checksum = _packages(root, found, lambda: _at_main(root, "pnpm-lock.yaml"))
        held = om.link.take_all(lock, machine_id, {
            "v": 1, "pid": os.getpid(), "machine": machine_id, "kind": "project",
            "card": "", "label": "trial", "since": round(time.time(), 1), "percent": None,
            "commit": copy.commit, "compare": False, "trial": True})
        if not held:
            raise om.Nothing("busy")
        asked = {"key": key, "run": run, "variant": found["variants"][0],
                 "send": found["trial"], "found": found}
        om.tell(percent=0, words="Sending the project")
        got = _there(machine, om.link.read_state(folder).get(machine_id)
                     or om.link.state_of({}, machine_id), folder, copy, root, asked,
                     checksum, told, lambda percent: None)
        green = not got["failed"] and not got["left"]
        # No `trial=True`: the setup sheet would show it as the Python-tests trial.
        om.link.add_row(folder, machine=machine_id, kind="project",
                        commit=copy.commit, seconds=got["seconds"],
                        passed=len(got["passed"]), result="passed" if green else "failed")
        if green:
            def proved(state: dict) -> None:
                mine = state.setdefault("projects", {}).setdefault(key, {})
                mine.update(proved=True, rest_until=0.0, times=(
                    om.link.project_of(state, key)["times"] + [got["seconds"]])[-5:])
            om.link.change_state(folder, machine_id, proved)
            _helper(folder)
        spent = "%d min %d s" % divmod(got["seconds"], 60)
        om.tell(ok=green, seconds=got["seconds"],
                words="Trial: passed, %s" % spent if green else
                "Trial: not passed, %s. Failed: %s. Not played: %s." % (
                    spent, ", ".join(got["failed"]) or "none",
                    ", ".join(got["left"]) or "none"))
        return 0 if green else 1
    except om.Told:
        return om._failed("lost")
    except (om.Nothing, ValueError, KeyError) as nothing:
        if str(nothing) == "no_wall":
            _failed_there(folder, machine_id, key, "no_wall")  # an earlier proof goes
        om.tell(ok=False, why=str(nothing), words="Not finished: %s" % _words(nothing))
        return 1
    finally:
        om._free(held)
        if copy is not None:
            copy.close()


def _helper(folder: Path) -> None:
    """`test-machines/elsewhere`, which a project's own check command asks."""
    home = folder / om.link.FOLDER_NAME
    home.mkdir(mode=0o700, exist_ok=True)
    path = home / HELPER
    om.link.write_private(path, "#!/bin/sh\nexec /usr/bin/python3 %s project \"$@\"\n"
                          % om.shlex.quote(str(om.ROOT / "tools/other_mac.py")))
    path.chmod(0o700)


def off(folder: Path) -> int:
    """The one command that switches it off again."""
    try:
        (folder / om.link.FOLDER_NAME / HELPER).unlink()
    except FileNotFoundError:
        pass
    for machine_id in om.link.read_state(folder):
        om.link.change_state(folder, machine_id, lambda state: state.pop("projects", None))
    print("A project's checks no longer go to another Mac.")
    return 0
