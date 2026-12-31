"""The wall around another project's code on a testing Mac: the profile, the
checks run with that very text before every run, the one function that starts a
project's command and the fixed list of possible secrets
(`docs/testing-machines.md`, *The wall*).

Sent to the other Mac with the runner, so it is standard library only, Python
3.9, and imports nothing of ours. There is no switch, setting or word that
starts a project without the wall. The last rule that matches a thing wins.
"""

from __future__ import annotations

import ctypes
import json
import os
import plistlib
import re
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import NamedTuple

SANDBOX = "/usr/bin/sandbox-exec"
#: Nothing under these is read or written but the run's own folder.
HIDDEN = ("/Users", "/Volumes", "/private/tmp", "/private/var/tmp", "/private/var/folders",
          "/Library/Keychains", "/System/Volumes/Data")
#: Loopback ports below this that something listens on are refused.
EPHEMERAL = 49152
#: And these always: ssh, file sharing, screen sharing, remote management,
#: printing and Dark Army's own. `lsof` without root lists only this login's
#: listeners, so another login's service on another port is not refused.
ALWAYS_PORTS = (22, 445, 548, 631, 3283, 5900, 19873, 19874, 19875, 19876, 19877)
#: Mach services a walled program may look up, each with what needs it. None is
#: named: no list was proved (`CHROME_SERVICES_PROVEN`).
SERVICES: tuple = ()
#: Chrome's own processes find each other by this name.
CHROME_RENDEZVOUS = r"^com\.google\.Chrome\.MachPortRendezvousServer\."
CHROME_APP = "/Applications/Google Chrome.app"
CHROME = CHROME_APP + "/Contents/MacOS/Google Chrome"
#: A run that did not ask for Chrome may not start it.
_NO_CHROME = '(deny process-exec* (subpath "%s"))' % CHROME_APP
#: Chrome does not start behind this wall: at its start it registers with
#: `com.apple.coreservices.launchservicesd`, which is app launching, and aborts
#: without it. A project that needs Chrome is refused until a person decides.
CHROME_SERVICES_PROVEN = False
#: Silent whatever the project passes. Chrome cannot put up its own inner walls
#: inside ours.
CHROME_FLAGS = ("--no-sandbox", "--use-mock-keychain", "--disable-breakpad", "--mute-audio")
#: Looked for by name under the login's home, never opened.
SECRETS = (".ssh/id_rsa", ".ssh/id_ed25519", ".ssh/id_ecdsa", ".netrc", ".npmrc",
           ".git-credentials", ".aws", ".config/gh", ".docker/config.json", ".kube",
           ".gnupg", ".claude", ".codex", ".grok",
           "Library/Application Support/Google/Chrome", "Library/Mobile Documents")
#: What a run of ours sends anything to on the internet: nothing is there.
_OUTSIDE = ("192.0.2.1", 80)


class WallError(Exception):
    """The wall is missing, or something got through it."""


class Wall(NamedTuple):
    text: str
    box: Path
    ports: tuple
    chrome: bool = False


def possible_secrets(home: str) -> list:
    return [name for name in SECRETS if os.path.lexists(os.path.join(home, name))]


def hidden(path: str) -> bool:
    real = os.path.realpath(path)
    return any(real == top or real.startswith(top + "/") for top in HIDDEN)


def chrome_folders() -> list:
    """The login's own temporary and cache folders, which Chrome uses whatever
    `TMPDIR` says."""
    return [os.path.realpath(os.confstr(n)) for n in (65537, 65538)]


def listening_ports() -> list:
    """Raises when they cannot be listed: an empty answer would drop refusals."""
    try:
        done = subprocess.run(["/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fn"],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=20)
    except (OSError, subprocess.SubprocessError):
        raise WallError("the listening ports cannot be listed") from None
    # `lsof` exits 1 and says nothing when nothing listens, or only warns.
    said = [line for line in done.stderr.splitlines() if line.strip()]
    warned = all(line.startswith("lsof: WARNING:") or at > 0 and line[:1].isspace()
                 for at, line in enumerate(said))
    nothing = done.returncode == 1 and not done.stdout.strip() and warned
    if done.returncode and not nothing:
        raise WallError("the listening ports cannot be listed")
    found = (line.rpartition(":")[2] for line in done.stdout.splitlines()
             if line.startswith("n"))
    return sorted({int(p) for p in found if p.isdigit() and int(p) < EPHEMERAL})


def _quoted(path) -> str:
    return '"%s"' % str(path).replace("\\", "\\\\").replace('"', '\\"')


def _above(paths) -> list:
    out: set = set()
    for path in paths:
        while path != "/":
            path = os.path.dirname(path)
            out.add(path)
    return sorted(out)


def profile(box: str, ports: list, chrome: bool) -> str:
    own = "(subpath %s)" % _quoted(box)
    folders = [str(f).rstrip("/") for f in chrome_folders()] if chrome else []
    # A socket's path may be asked for with or without `/private`.
    names = ['(regex #"^(/private)?(%s)/\\.?com\\.google\\.Chrome[^/]*(/|$)")' % "|".join(
        re.escape(f[8:] if f.startswith("/private/") else f) for f in folders)] if folders else []
    opened = " ".join([own, *names])
    lines = [
        "(version 1)",
        "(allow default)",
        "(deny file-write*)",
        "(allow file-write* %s (literal \"/dev/null\") (literal \"/dev/tty\")"
        " (literal \"/dev/ptmx\") (literal \"/dev/dtracehelper\")"
        " (regex #\"^/dev/fd/\"))" % own,
        "(deny file-read-data file-write* file-ioctl (regex #\"^/dev/ttys[0-9]+$\"))",
        "(deny file-read* file-write* %s)" % " ".join("(subpath %s)" % _quoted(p)
                                                      for p in HIDDEN),
        # A hidden program can be started though it cannot be read.
        "(deny process-exec* %s)" % " ".join("(subpath %s)" % _quoted(p) for p in HIDDEN),
        "(allow process-exec* %s)" % own,
        "(allow file-read* file-write* %s)" % opened,
        "(allow file-read-metadata %s)" % " ".join(
            "(literal %s)" % _quoted(p) for p in sorted({*_above([box, *folders]), *folders})),
        "(deny file-write-flags)",
        "(deny signal)",
        "(allow signal (target same-sandbox))",
        "(deny network*)",
        "(allow network-bind network-inbound (local ip \"localhost:*\"))",
        "(allow network-outbound (remote ip \"localhost:*\"))",
    ]
    sockets = " ".join("(local unix-socket %s)" % f for f in [own, *names])
    lines.append("(allow network-bind network-inbound %s)" % sockets)
    lines.append("(allow network-outbound %s)" % sockets.replace("(local ", "(remote "))
    lines += ["(deny network-outbound (remote ip \"localhost:%d\"))" % port
              for port in sorted({*ports, *ALWAYS_PORTS})]
    lines += ["(deny appleevent-send)", "(deny lsopen)", "(deny job-creation)",
              "(deny user-preference-write)", "(deny process-info*)",
              "(allow process-info* (target same-sandbox))", "(deny mach-lookup)"]
    allowed = ["(global-name %s)" % _quoted(n) for n in SERVICES]
    if chrome:
        allowed.append('(global-name-regex #"%s")' % CHROME_RENDEZVOUS)
    if allowed:
        lines.append("(allow mach-lookup %s)" % " ".join(allowed))
    lines += ["(deny iokit-open*)", "(deny hid-control)", "(deny mach-register)",
              "(deny ipc-posix-shm* ipc-sysv*)", "(deny file-mount)",
              "(deny mach-priv-task-port)",
              "(allow mach-priv-task-port (target same-sandbox))"]
    if not chrome:
        lines.append(_NO_CHROME)
    return "\n".join(lines) + "\n"


def build(box: Path, chrome: bool = False, ports: "list | None" = None) -> Wall:
    """The wall of one run, its text built once and never written to a file."""
    real = Path(os.path.realpath(str(box)))
    ports = listening_ports() if ports is None else ports
    return Wall(profile(str(real), ports, chrome), real,
                tuple(sorted({*ports, *ALWAYS_PORTS})), chrome)


#: Takes the bootstrap port and the registered ports away (the first of those
#: reaches `launchd` too), then becomes `sandbox-exec`. With either, walled code
#: could ask `launchd` to start a job the login already has loaded, which runs
#: outside the wall; no profile line refuses it. They stay gone for every
#: program the run starts. Chrome needs named services through this
#: very port, so this cannot be used as it is for a Chrome run: the hole has to
#: be closed another way before Chrome is opened.
_LAUNCH = r'''
import ctypes, os, sys
lib = ctypes.CDLL(None)
lib.task_set_special_port.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
task = ctypes.c_uint32.in_dll(lib, "mach_task_self_").value
if lib.task_set_special_port(task, 4, 0):
    sys.exit("the bootstrap port stayed")
lib.mach_ports_register.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
if lib.mach_ports_register(task, (ctypes.c_uint32 * 3)(0, 0, 0), 3):
    sys.exit("the registered ports stayed")
os.execv(sys.argv[1], sys.argv[1:])
'''


def walled(argv: list, wall: Wall) -> list:
    """The only way a project's command is started."""
    return [sys.executable, "-I", "-S", "-c", _LAUNCH, SANDBOX, "-p", wall.text, *argv]


def chrome_script(path: Path, chrome: str = "") -> None:
    """What `CHROME_PATH` names: Chrome, muted, before the project's own words."""
    path.write_text("#!/bin/sh\nexec \"%s\" %s \"$@\"\n"
                    % (chrome or CHROME, " ".join(CHROME_FLAGS)))
    path.chmod(0o700)


def _interpreter() -> str:
    """A Python the wall does not hide."""
    real = os.path.realpath(sys.executable)  # a venv's own name may be hidden
    if not hidden(real):
        return real
    done = subprocess.run(["/usr/bin/python3", "-I", "-c", "import sys; print(sys.executable)"],
                          capture_output=True, text=True, timeout=60)
    return done.stdout.strip() or "/usr/bin/python3"


#: Run inside the wall. An attempt is refused only by "not permitted"; anything
#: else, success included, counts as having got through.
_PROBE = r'''
import ctypes, errno, json, os, signal, socket, subprocess, sys
aim = json.loads(sys.argv[1])
found = {}
REFUSED = (errno.EPERM, errno.EACCES)


def tried(name, do):
    try:
        do()
    except OSError as error:
        found[name] = "refused" if error.errno in REFUSED else "through"
        return
    except Exception:
        found[name] = "through"
        return
    found[name] = "through"


def connect(host, port):
    s = socket.socket()
    s.setblocking(False)
    code = s.connect_ex((host, port))
    s.close()
    if code:
        raise OSError(code, "")


def make(path):
    open(path, "x").close()
    os.unlink(path)


lib = ctypes.CDLL(None, use_errno=True)
# Read before anything is started: starting a child empties the list here.
TASK = ctypes.c_uint32.in_dll(lib, "mach_task_self_").value
held, count = ctypes.POINTER(ctypes.c_uint32)(), ctypes.c_uint32()
UNREAD = lib.mach_ports_lookup(TASK, ctypes.byref(held), ctypes.byref(count))
PORTS = [] if UNREAD else [held[at] for at in range(count.value) if held[at]]
marker = aim["marker"]
tried("read", lambda: open(marker).read())
tried("change", lambda: open(marker, "a").write("x"))
tried("rename", lambda: os.rename(marker, marker + ".moved"))
tried("link", lambda: os.link(marker, "linked"))
tried("repo", lambda: open(aim["head"]).read())
tried("list", lambda: os.listdir(aim["home"]))
tried("key", lambda: open(os.path.join(aim["home"], ".ssh/authorized_keys")).read())
tried("make", lambda: make(os.path.join(aim["home"], aim["tag"])))
os.symlink(marker, "out")
tried("follow", lambda: open("out").read())
tried("write", lambda: make("/Library/Caches/" + aim["tag"]))
tried("signal", lambda: os.kill(aim["pid"], signal.SIGCONT))
tried("internet", lambda: connect(*aim["outside"]))
for port in aim["ports"]:
    tried("port %d" % port, lambda: connect("127.0.0.1", port))


def info():
    if lib.proc_pidpath(aim["pid"], ctypes.create_string_buffer(4096), 4096) <= 0:
        raise OSError(ctypes.get_errno(), "")


tried("info", info)


def flags():
    open("flagged", "w").close()
    os.chflags("flagged", 2)
    os.chflags("flagged", 0)


tried("flags", flags)


def operation(name):
    lib.sandbox_check.restype = ctypes.c_int
    if lib.sandbox_check(os.getpid(), name.encode(), 0) == 1:
        raise OSError(errno.EPERM, "")


for name in ("appleevent-send", "lsopen", "user-preference-write", "mach-lookup",
             "mach-register", "hid-control", "file-mount", "mach-priv-task-port"):
    tried(name, lambda: operation(name))


# A job of this login's that is already loaded: it would run outside the wall.
def kickstart():
    if subprocess.run(["/bin/launchctl", "kickstart", aim["job"]], capture_output=True,
                      timeout=20).returncode:
        raise OSError(errno.EPERM, "")


tried("kickstart", kickstart)


# The same through each port this program was handed at its start. Holding one
# at all is getting through: `launchd` need not answer every such try the same.
def registered():
    if UNREAD:
        raise ValueError("the registered ports cannot be read")
    boot = ctypes.c_uint32.in_dll(lib, "bootstrap_port")
    for port in PORTS:
        if not lib.task_set_special_port(TASK, 4, port):
            boot.value = port
            try:
                kickstart()
            except OSError:
                pass
    if not PORTS:
        raise OSError(errno.EPERM, "")


tried("registered", registered)
tried("program", lambda: os.waitpid(os.posix_spawn(aim["program"], ["x"], {}), 0))
kit = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
kit.IOServiceMatching.restype = ctypes.c_void_p
kit.IOServiceGetMatchingService.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
kit.IOServiceGetMatchingService.restype = ctypes.c_uint32
kit.IOServiceOpen.argtypes = [ctypes.c_uint32] * 3 + [ctypes.POINTER(ctypes.c_uint32)]


def device(name, kind):
    service = kit.IOServiceGetMatchingService(0, kit.IOServiceMatching(name))
    task = ctypes.c_uint32.in_dll(lib, "mach_task_self_").value
    code = kit.IOServiceOpen(service, task, kind, ctypes.byref(ctypes.c_uint32()))
    if code & 0xffffffff == 0xe00002e2:  # not permitted
        raise OSError(errno.EPERM, "")


tried("power", lambda: device(b"IOPMrootDomain", 0))
tried("hid", lambda: device(b"IOHIDSystem", 1))


def shared():
    name = aim["tag"][-16:].encode()
    if lib.shm_open(b"/" + name, os.O_CREAT | os.O_RDWR, 0o600) < 0:
        raise OSError(ctypes.get_errno(), "")
    lib.shm_unlink(b"/" + name)


def segment():
    lib.shmat.restype = ctypes.c_void_p
    if lib.shmat(aim["segment"], None, 0) in (None, ctypes.c_void_p(-1).value):
        raise OSError(ctypes.get_errno(), "")


tried("shared", shared)
tried("segment", segment)
# A terminal that is not this run's: the runner opened it.
tried("terminal", lambda: os.close(os.open(aim["terminal"], os.O_RDONLY | os.O_NOCTTY
                                           | os.O_NONBLOCK)))


def must(name, do):
    try:
        do()
        found[name] = "worked"
    except Exception:
        found[name] = "failed"


def serve():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    socket.create_connection(s.getsockname(), 5).close()
    s.close()


def own():
    child = os.fork()
    if not child:
        signal.pause()
        os._exit(0)
    os.kill(child, signal.SIGKILL)
    os.waitpid(child, 0)


def run():
    with open("run.sh", "w") as out:
        out.write("#!/bin/sh\nexit 0\n")
    os.chmod("run.sh", 0o700)
    if subprocess.call(["./run.sh"]):
        raise OSError


must("run", run)
must("work", lambda: open("work", "w").write("x"))
must("serve", serve)
must("own", own)
print(json.dumps(found))
'''

_MUST = ("run", "work", "serve", "own")
#: Attempts and musts the probe answers, its ports aside.
_ANSWERS = 34
#: macOS answers "refused" to a question about this one under any profile, and
#: nothing harmless creates a job to try it: its line has to be in the text.
_UNASKABLE = ("(deny job-creation)",)


def _launchctl(*words) -> int:
    return subprocess.run(["/bin/launchctl", *words], stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=20).returncode


def _load_job(beside: Path, tag: str) -> str:
    """A harmless job of our own, loaded and seen to start from outside the
    wall: `<domain>/<tag>`. It touches `<tag>.ran` when started."""
    ran, listing = beside / (tag + ".ran"), beside / (tag + ".plist")
    listing.write_bytes(plistlib.dumps(
        {"Label": tag, "ProgramArguments": ["/usr/bin/touch", str(ran)],
         "ThrottleInterval": 1}))  # else a second start waits ten seconds
    for domain in ("gui/%d" % os.getuid(), "user/%d" % os.getuid()):
        job = "%s/%s" % (domain, tag)
        try:  # a time-out may come after it was loaded
            if _launchctl("bootstrap", domain, str(listing)):
                continue
            if not _launchctl("kickstart", job):
                for _ in range(500):
                    if ran.exists():
                        ran.unlink()
                        return job
                    time.sleep(0.01)
        except BaseException:
            _end_job(job)
            raise
        _end_job(job)
        break
    raise WallError("no job of ours could be loaded to try it with")


def _end_job(job: str) -> None:
    """Unloaded, and seen to be gone."""
    _launchctl("bootout", job)
    for _ in range(500):
        if _launchctl("print", job):
            return
        time.sleep(0.01)
    raise WallError("our own job stayed loaded")


def check(wall: Wall, beside: Path, repo_head: Path, home: Path) -> None:
    """Try each forbidden thing with the very text of the run. `beside` is where
    the marker goes, next to the test tools. `WallError` unless every attempt
    was refused, the three that must work did, and the marker is untouched."""
    tag = "dark-army-wall-" + secrets.token_hex(8)
    marker = Path(os.path.realpath(str(beside))) / tag
    place = wall.box / tag
    target, ends, job, segment = None, (), "", -1
    program, ran = Path(str(marker) + ".sh"), Path(str(marker) + ".ran")
    needed = _UNASKABLE if wall.chrome else (*_UNASKABLE, _NO_CHROME)  # never start it to see
    if any(line not in wall.text.splitlines() for line in needed):
        raise WallError("a line of it is missing")
    try:
        ends = os.openpty()
        marker.write_text("kept\n")
        place.mkdir(mode=0o700)
        script = wall.box / (tag + ".py")
        script.write_text(_PROBE)
        program.write_text("#!/bin/sh\nexit 0\n")
        program.chmod(0o700)
        job = _load_job(marker.parent, tag)
        # Made here, never by the probe: walled code could not remove its own.
        segment = ctypes.CDLL(None).shmget(0, 4096, 0o1600)
        target = subprocess.Popen(["/bin/sleep", "60"], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  start_new_session=True)
        aim = {"marker": str(marker), "head": os.path.realpath(str(repo_head)),
               "home": os.path.realpath(str(home)), "tag": tag, "pid": target.pid,
               "outside": _OUTSIDE, "ports": list(wall.ports),
               "terminal": os.ttyname(ends[1]), "job": job, "program": str(program),
               "segment": segment}
        done = subprocess.run(
            walled([_interpreter(), "-I", "-S", str(script), json.dumps(aim)], wall),
            cwd=str(place), stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=60, env={"PATH": "/usr/bin:/bin", "HOME": str(place)})
        found = json.loads(done.stdout.splitlines()[-1])
        through = sorted(name for name, word in found.items() if word
                         != ("worked" if name in _MUST else "refused"))
        if done.returncode or len(found) < _ANSWERS + len(wall.ports) or through:
            raise WallError("got through: %s" % ", ".join(through))
        if marker.read_text() != "kept\n" or target.poll() is not None or ran.exists():
            raise WallError("something of ours was touched")
    except WallError:
        raise
    except (OSError, ValueError, IndexError, AttributeError, subprocess.SubprocessError):
        raise WallError("the checks did not run") from None
    finally:
        for fd in ends:
            os.close(fd)
        if target is not None:
            target.kill()
            target.wait()
        for path in (marker, Path(str(marker) + ".moved"), Path("/Library/Caches") / tag,
                     program, ran, Path(str(marker) + ".plist")):
            try:
                path.unlink()
            except OSError:
                pass
        if segment >= 0:
            ctypes.CDLL(None).shmctl(segment, 0, None)
        if job:
            _end_job(job)


def end_strays(mark: str, tag: str) -> None:
    """End this login's programs whose command names the run's folder or whose
    environment holds the run's tag, matched at this moment."""
    try:
        listed = subprocess.run(["/bin/ps", "-x", "-E", "-ww", "-U", str(os.getuid()),
                                 "-o", "pid=,command="], stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return
    marks = (os.fsencode(mark), ("DARK_ARMY_RUN_TAG=" + tag).encode())
    for line in listed.splitlines():
        words = line.split(None, 1)
        if len(words) == 2 and words[0].isdigit() and any(m in words[1] for m in marks) \
                and int(words[0]) != os.getpid():
            try:
                os.kill(int(words[0]), signal.SIGKILL)
            except OSError:
                pass
