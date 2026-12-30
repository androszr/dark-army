"""Another project's own checks on a testing Mac: which projects are switched
on, what a project's declaration may say, the checksum and packing of its
packages, its command and the reader of its result lines
(`docs/testing-machines.md`, *A project's own checks*).

One copy for both sides: `tools/other_mac.py` loads it here and it is sent to
the other Mac with the runner. So it is standard library only, Python 3.9, and
imports nothing of ours. Everything a project says is untrusted input.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import tarfile
from pathlib import Path

FILE = "dark-army-tests.json"
MOST_BYTES = 16 * 1024
#: The projects whose checks may go to another Mac, each by its first commit.
SWITCHED_ON = frozenset(("4d93825a0c0c7ae95bfc09a86f92cece7ced956f",))
#: The closed list of what a project may ask a Mac to have.
NEEDS = {"node": lambda v: type(v) is int and 1 <= v <= 99,
         "chrome": lambda v: v is True}
#: How many names one asking may send.
MOST_NAMES = 8

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,60}", re.ASCII)
VARIANT = re.compile(r"[a-z0-9][a-z0-9x.-]{0,30}", re.ASCII)
_WORD = re.compile(r"-{0,2}[a-z0-9][A-Za-z0-9=.-]{0,60}", re.ASCII)
_SCRIPT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,200}\.(mjs|js)", re.ASCII)
_FOLDER = re.compile(r"[A-Z][A-Z0-9_]{3,60}", re.ASCII)
_PLACES = ("{variant}", "{jobs}", "{names}")
#: Names the runner sets itself, and the kinds that change what a program loads.
_OWN = ("HOME", "CFFIXED_USER_HOME", "TMPDIR", "PATH", "LANG", "USER", "LOGNAME",
        "CHROME_PATH", "DARK_ARMY_SUITE_LOCK", "DARK_ARMY_RUN_TAG")
_LOADS = ("DYLD_", "NODE_", "GIT_", "LD_")
_LINE = re.compile(r"(ok|FAILED|NOT PLAYED) +(\S+) at (\S+)", re.ASCII)


class Refused(ValueError):
    """Why this is not accepted, in plain words."""


def _strict(found: dict, needed: tuple, more: tuple = ()) -> None:
    if not isinstance(found, dict) or set(found) - {*needed, *more} or set(needed) - set(found):
        raise Refused("a key is missing or not known")


def _listed(value, rule, most: int, least: int = 1) -> list:
    if not isinstance(value, list) or not least <= len(value) <= most or not all(
            isinstance(v, str) and rule.fullmatch(v) for v in value):
        raise Refused("a list holds something not allowed")
    return value


def _runs(text: str) -> dict:
    if len(text.encode("utf-8", "replace")) > MOST_BYTES:
        raise Refused("the declaration is too long")
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        raise Refused("the declaration is not JSON") from None
    _strict(doc, ("version", "runs"))
    if type(doc["version"]) is not int or doc["version"] != 1:
        raise Refused("a version that is not known")
    runs = doc["runs"]
    if not isinstance(runs, dict) or not 1 <= len(runs) <= 8 or not all(
            NAME.fullmatch(k) for k in runs):
        raise Refused("no runs, or one with a strange name")
    return runs


def declared(text: str, run: str) -> dict:
    """The run `run` of a declaration as a plain dict, or `Refused`."""
    runs = _runs(text)
    if run not in runs:
        raise Refused("it declares no run of that name")
    body = runs[run]
    _strict(body, ("needs", "command", "variants", "results", "trial"),
            ("packages", "folders", "here"))
    needs = body["needs"]
    if not isinstance(needs, dict) or not all(
            k in NEEDS and NEEDS[k](v) for k, v in needs.items()) or "node" not in needs:
        raise Refused("a need that is not known")
    packages = body.get("packages", "")
    if packages not in ("", "pnpm") or body["results"] != "ok-failed":
        raise Refused("a packages or results word that is not known")
    command = body["command"]
    if not isinstance(command, list) or not 2 <= len(command) <= 40 \
            or not all(isinstance(w, str) for w in command) or command[0] != "node" \
            or not _SCRIPT.fullmatch(command[1]) or ".." in command[1].split("/") \
            or not all(w in _PLACES or _WORD.fullmatch(w) for w in command[2:]):
        raise Refused("a command that is not allowed")
    folders = _listed(body.get("folders", []), _FOLDER, 8, 0)
    if any(f in _OWN or f.startswith(_LOADS) for f in folders):
        raise Refused("a folder name that is not allowed")
    return {"needs": dict(needs), "packages": packages, "command": list(command),
            "variants": _listed(body["variants"], VARIANT, 8), "folders": folders,
            "trial": _listed(body["trial"], NAME, MOST_NAMES),
            "here": _listed(body.get("here", []), NAME, 100, 0)}


def all_needs(text: str) -> dict:
    """What every run of a declaration needs together, the newest Node asked."""
    out: dict = {}
    for run in _runs(text):
        for key, value in declared(text, run)["needs"].items():
            out[key] = max(value, out.get(key, value))
    return out


def valid_needs(needs) -> bool:
    return isinstance(needs, dict) and all(k in NEEDS and NEEDS[k](v)
                                           for k, v in needs.items())


def command(found: dict, variant: str, jobs: int, names: list) -> list:
    out: list = []
    for word in found["command"]:
        out += names if word == "{names}" else [
            variant if word == "{variant}" else str(jobs) if word == "{jobs}" else word]
    return out


def answer(lines: list, names: list, variant: str, code: int) -> "dict | None":
    """`passed`, `failed` and `left` of a run's printed lines, or None unless each
    asked name has exactly one line, no other name has one and the exit code
    says the same."""
    said: dict = {}
    for line in lines:
        found = _LINE.match(line)
        if not found:
            continue
        word, name, at = found.group(1), found.group(2), found.group(3)
        if name not in names or at != variant or name in said:
            return None
        said[name] = word
    if set(said) != set(names):
        return None
    out = {key: [n for n in names if said[n] == word] for key, word in (
        ("passed", "ok"), ("failed", "FAILED"), ("left", "NOT PLAYED"))}
    if code != (1 if out["failed"] else 75 if out["left"] else 0):
        return None
    return out


# --- the packages ------------------------------------------------------------------


def locked(folder: Path, lockfile: bytes) -> None:
    """`Refused` unless what is installed is what the lockfile says."""
    try:
        installed = (folder / ".pnpm/lock.yaml").read_bytes()
    except OSError:
        raise Refused("its packages are not installed") from None
    if installed != lockfile:
        raise Refused("its packages are not the ones the lockfile names")


def _entries(folder: Path, secret) -> list:
    """`(name, kind, path, extra)` of what travels: `.pnpm` and the top-level
    entries that do not start with a dot, every `.bin` left out."""
    inside = os.path.realpath(str(folder)) + os.sep
    out: list = []

    def walk(path: str, name: str) -> None:
        if secret is not None and secret(os.path.basename(name)):
            raise Refused("a package file looks like a key or a password")
        info = os.lstat(path)
        if stat.S_ISLNK(info.st_mode):
            if os.path.isabs(os.readlink(path)) or not os.path.realpath(path).startswith(inside):
                raise Refused("a link in the packages leads out")
            out.append((name, "link", path, os.readlink(path)))
        elif stat.S_ISDIR(info.st_mode):
            out.append((name, "dir", path, ""))
            for child in sorted(os.listdir(path)):
                if child != ".bin":
                    walk(os.path.join(path, child), name + "/" + child)
        elif stat.S_ISREG(info.st_mode):
            out.append((name, "file", path, "x" if info.st_mode & 0o100 else ""))
        else:
            raise Refused("a strange file in the packages")

    for child in sorted(os.listdir(str(folder))):
        if child == ".pnpm" or not child.startswith("."):
            walk(os.path.join(str(folder), child), child)
    return out


def checksum(folder: Path, secret=None) -> str:
    total = hashlib.sha256()
    for name, kind, path, extra in _entries(folder, secret):
        total.update(("%s\0%s\0%s\0" % (kind, name, extra)).encode("utf-8", "surrogateescape"))
        if kind == "file":
            with open(path, "rb") as handle:
                total.update(hashlib.sha256(handle.read()).digest())
    return total.hexdigest()


def pack(folder: Path, out: Path) -> None:
    with tarfile.open(str(out), "w:gz", compresslevel=1) as tar:
        for name, kind, path, extra in _entries(folder, None):
            info = tarfile.TarInfo(name)
            if kind == "dir":
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
            elif kind == "link":
                info.type, info.linkname = tarfile.SYMTYPE, extra
                tar.addfile(info)
            else:
                data = Path(path).read_bytes()
                info.size, info.mode = len(data), 0o755 if extra else 0o644
                tar.addfile(info, io.BytesIO(data))


def _plain(name: str) -> bool:
    return bool(name) and not name.startswith("/") and all(
        part not in ("", ".", "..") for part in name.split("/"))


def unpack(path: Path, dest: Path, total: str) -> None:
    """Into the empty folder `dest`, member by member: files, folders and links
    that stay inside. The links come last, so nothing is written through one.
    `Refused` unless the result has the checksum `total`."""
    links: list = []
    try:
        with tarfile.open(str(path), "r:gz") as tar:
            for member in tar:
                if not _plain(member.name):
                    raise Refused("a name that leads out")
                target = dest / member.name
                if member.isdir():
                    target.mkdir(mode=0o755, exist_ok=True)
                elif member.isreg():
                    fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL
                                 | os.O_NOFOLLOW, 0o755 if member.mode & 0o100 else 0o644)
                    with os.fdopen(fd, "wb") as out:
                        source = tar.extractfile(member)
                        for part in iter(lambda: source.read(1 << 16), b""):
                            out.write(part)
                elif member.issym():
                    links.append((member.name, member.linkname))
                else:
                    raise Refused("a strange member")
        for name, linkname in links:
            joined = os.path.normpath(os.path.join(os.path.dirname(name), linkname))
            if os.path.isabs(linkname) or not _plain(joined):
                raise Refused("a link that leads out")
            parent = os.path.join(os.path.realpath(str(dest)), os.path.dirname(name))
            if os.path.realpath(parent) != os.path.normpath(parent):
                raise Refused("a link below a link")
            os.symlink(linkname, str(dest / name))
        if checksum(dest) != total:  # it also walks every link's real end
            raise Refused("not the packages that were named")
    except (OSError, EOFError, tarfile.TarError):
        raise Refused("the packages could not be unpacked") from None
