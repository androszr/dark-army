"""Start a hosted agent in a macOS app group (coalition) of its own.

A coalition is inherited from the parent, and only launchd may make a new one
(`coalition_create` and a spawn that names one both answer EPERM). So the
keeper asks launchd to run this module as a one-terminal job, hands it the
pty's slave side over a private socket, and the job forks the agent there. The
daemon starts the keeper itself the same way, with `/dev/null` for a terminal.
A Force Quit of an app the agent opened then reaches that terminal alone
(`docs/pty-broker-contract.md`, *Each terminal is its own app group*).

`start()` is the keeper's half, on its asyncio loop. `main()` is the job's
half: stdlib only, one thread, blocking calls. The agent's argv and
environment cross the 0600 socket and nothing else: never the plist, the
job's argv or the log.
"""
from __future__ import annotations

import array
import fcntl
import json
import os
import plistlib
import secrets
import signal
import socket
import struct
import sys
import termios

#: The launchd label of one terminal's job. A module global so a test uses a
#: prefix of its own.
LABEL_PREFIX = "com.dark-army.terminal."
LAUNCHCTL = "/bin/launchctl"
MODULE = "dark_army_daemon.terminal_carrier"
#: `launchctl bootstrap` and the job's connection together.
START_BUDGET_SECONDS = 4.0
#: Handing the terminal over and hearing that the agent started. The two
#: budgets and a bootout together stay under `ptyhost.BROKER_RPC_TIMEOUT`.
REPLY_BUDGET_SECONDS = 2.5
_BOOTOUT_SECONDS = 1.0
#: How often a carrier that went without a word has its agent looked for.
_POLL_SECONDS = 0.5
#: What the job's interpreter needs to find this package, and nothing else.
ENV_KEYS = ("PYTHONHOME", "PYTHONPATH", "RESOURCEPATH",
            "PYTHONDONTWRITEBYTECODE")

# `<sys/un.h>`; not all of these are on the `socket` module.
_SOL_LOCAL = 0
_LOCAL_PEERCRED = 0x001
_LOCAL_PEERPID = 0x002


class CarrierUnavailable(Exception):
    """Nothing was handed over, so the caller may start the agent itself."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _peer_uid(conn: socket.socket) -> int:
    """The uid on the other end of a unix socket, or -1."""
    try:
        cred = conn.getsockopt(_SOL_LOCAL, _LOCAL_PEERCRED, 128)
        return struct.unpack_from("II", cred)[1]
    except (OSError, struct.error):
        return -1


# ── the keeper's half ────────────────────────────────────────────────────────

class CarriedProc:
    """What `PtyHost` holds for a carried agent: `.pid` and `.wait()`."""

    def __init__(self, pid: int, carrier_pid: int, conn: socket.socket,
                 buffered: bytes):
        import psutil
        self.pid = pid
        self.carrier_pid = carrier_pid
        self._conn = conn
        self._buffered = bytes(buffered)
        self._task = None
        self._gone = False
        self._started = None
        try:
            self._started = psutil.Process(pid).create_time()
        except psutil.NoSuchProcess:
            self._gone = True
        except psutil.Error:
            pass

    def let_go(self) -> None:
        """Close the link to the starter without ending anything. Its later
        words go nowhere, which `_tell` tolerates; `wait()` is not for a
        process that has been let go."""
        self._conn.close()

    async def wait(self):
        """The agent's exit status as `asyncio` states one (negative for a
        signal), or None when the carrier went before saying. May be awaited
        more than once, and a caller that gives up does not stop the watch."""
        import asyncio
        if self._task is None:
            self._task = asyncio.ensure_future(self._outcome())
        return await asyncio.shield(self._task)

    async def _outcome(self):
        import asyncio
        loop = asyncio.get_running_loop()
        data = self._buffered
        try:
            while b"\n" not in data:
                chunk = await loop.sock_recv(self._conn, 4096)
                if not chunk:
                    break
                data += chunk
        except OSError:
            pass
        finally:
            self._conn.close()
        line, newline, _ = data.partition(b"\n")
        if newline:
            try:
                return int(json.loads(line)["status"])
            except (ValueError, KeyError, TypeError):
                pass
        # The carrier is gone and said nothing. The agent is not this
        # process's child, so there is no event to wait on: a live agent is
        # never called exited.
        while self._agent_alive():
            await asyncio.sleep(_POLL_SECONDS)
        return None

    def _agent_alive(self) -> bool:
        import psutil
        if self._gone:
            return False
        try:
            proc = psutil.Process(self.pid)
            if (self._started is not None
                    and proc.create_time() != self._started):
                return False
            return proc.status() != psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return False
        except psutil.Error:
            return True


async def _launchctl(timeout: float, *args: str) -> int:
    import asyncio
    proc = await asyncio.create_subprocess_exec(
        LAUNCHCTL, *args, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        return await asyncio.wait_for(proc.wait(), max(0.05, timeout))
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        raise


async def _bootout(label: str) -> None:
    """Never raises: a label that is already gone is the wanted outcome."""
    import asyncio
    try:
        await _launchctl(_BOOTOUT_SECONDS, "bootout",
                         f"gui/{os.getuid()}/{label}")
    except (OSError, asyncio.TimeoutError):
        pass


def _is_our_carrier(conn: socket.socket, path: str) -> int:
    """The peer's pid when it is this user's process running this module with
    this socket, else 0."""
    import psutil
    if _peer_uid(conn) != os.getuid():
        return 0
    try:
        pid = struct.unpack(
            "i", conn.getsockopt(_SOL_LOCAL, _LOCAL_PEERPID, 4))[0]
        argv = psutil.Process(pid).cmdline()
    except (OSError, struct.error, psutil.Error):
        return 0

    def _pair(flag: str, value: str) -> bool:
        return any(argv[i] == flag and argv[i + 1] == value
                   for i in range(len(argv) - 1))

    return pid if _pair("-m", MODULE) and _pair("--sock", path) else 0


async def _accept(server: socket.socket, path: str, deadline: float):
    """`(conn, pid)` of the carrier. A wrong peer is closed and the wait goes
    on."""
    import asyncio
    loop = asyncio.get_running_loop()
    refused = False
    while True:
        try:
            conn, _ = await asyncio.wait_for(
                loop.sock_accept(server), max(0.0, deadline - loop.time()))
        except asyncio.TimeoutError:
            raise CarrierUnavailable("bad_peer" if refused else "timed_out")
        pid = _is_our_carrier(conn, path)
        if pid:
            conn.setblocking(False)
            return conn, pid
        refused = True
        conn.close()


def null_terminal() -> int:
    """`/dev/null` for a job that needs no terminal (the keeper's own)."""
    return os.open(os.devnull, os.O_RDWR)


def _write_job(path: str, label: str, sock: str, job_env: dict) -> None:
    job = {
        "Label": label,
        "ProgramArguments": [sys.executable, "-m", MODULE, "--sock", sock],
        "RunAtLoad": True,
        "LaunchOnlyOnce": True,
        "ProcessType": "Interactive",
        "EnvironmentVariables": {
            key: job_env[key] for key in ENV_KEYS if key in job_env},
    }
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        plistlib.dump(job, fh)


def _unlink(*paths: str) -> None:
    for path in paths:
        try:
            os.unlink(path)
        except OSError:
            pass


async def _hand_over(conn: socket.socket, request: bytes, slave: int):
    """Send the terminal and the request; `(reply, rest of the stream)`."""
    import asyncio
    loop = asyncio.get_running_loop()
    rights = array.array("i", [slave])
    sent = conn.sendmsg(
        [request[:4096]], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, rights)])
    await loop.sock_sendall(conn, request[sent:])
    data = b""
    while b"\n" not in data:
        chunk = await loop.sock_recv(conn, 4096)
        if not chunk:
            raise OSError("the terminal's starter went away")
        data += chunk
    line, _, rest = data.partition(b"\n")
    return json.loads(line), rest


async def start(argv: list, cwd: str, env: dict, slave: int,
                folder: str, *, label_prefix: str | None = None,
                job_env: dict | None = None) -> CarriedProc:
    """Run `argv` on `slave` under a launchd job of its own.

    `label_prefix` (default `LABEL_PREFIX`) names the job. `job_env` (default
    this process's) is where the job's `ENV_KEYS` are read from; no other key
    of it ever reaches the plist.

    `CarrierUnavailable` means nothing was handed over. `OSError` means the
    terminal was: there is no second attempt, or one press could start two
    agents.
    """
    import asyncio
    loop = asyncio.get_running_loop()
    deadline = loop.time() + START_BUDGET_SECONDS
    token = secrets.token_hex(6)
    label = (label_prefix or LABEL_PREFIX) + token
    sock_path = os.path.join(folder, f"carrier-{token}.sock")
    plist_path = os.path.join(folder, f"carrier-{token}.plist")
    server = None
    conn = None
    asked = False
    handed = False
    carried = None
    try:
        try:
            request = (json.dumps(
                {"argv": argv, "cwd": cwd, "env": env}) + "\n").encode("utf-8")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.setblocking(False)
            server.bind(sock_path)
            os.chmod(sock_path, 0o600)
            server.listen(4)
            _write_job(plist_path, label, sock_path,
                       os.environ if job_env is None else job_env)
            asked = True
            try:
                code = await _launchctl(
                    deadline - loop.time(), "bootstrap",
                    f"gui/{os.getuid()}", plist_path)
            except asyncio.TimeoutError:
                raise CarrierUnavailable("timed_out")
            if code != 0:
                raise CarrierUnavailable("launchctl_failed")
            conn, carrier_pid = await _accept(server, sock_path, deadline)
        except CarrierUnavailable:
            raise
        except Exception as exc:
            raise CarrierUnavailable("launchctl_failed") from exc
        _unlink(sock_path, plist_path)
        handed = True
        try:
            reply, rest = await asyncio.wait_for(
                _hand_over(conn, request, slave), REPLY_BUDGET_SECONDS)
            error = str(reply.get("error") or "")
            pid = int(reply.get("pid") or 0)
        except asyncio.TimeoutError:
            raise OSError("the terminal's starter did not answer")
        except (ValueError, TypeError, AttributeError) as exc:
            raise OSError("the terminal's starter answered nonsense") from exc
        if error or pid <= 0:
            raise OSError(error or "the terminal's starter named no process")
        carried = CarriedProc(pid, carrier_pid, conn, rest)
        return carried
    finally:
        if server is not None:
            server.close()
        if carried is None:
            if conn is not None:
                conn.close()
            _unlink(sock_path, plist_path)
            # After a hand-over this also ends a carrier that may still be
            # starting the agent; before it, a late one finds no socket.
            if asked or handed:
                await _bootout(label)


# ── the job's half ───────────────────────────────────────────────────────────

def _receive(conn: socket.socket):
    """`(request, slave fd)` from the keeper."""
    data = b""
    fds = array.array("i")
    while not data.endswith(b"\n"):
        chunk, ancillary, _flags, _addr = conn.recvmsg(
            65536, socket.CMSG_SPACE(fds.itemsize))
        for level, kind, payload in ancillary:
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                fds.frombytes(payload[:fds.itemsize])
        if not chunk:
            raise OSError("the keeper hung up")
        data += chunk
    if not fds:
        raise OSError("no terminal was handed over")
    return json.loads(data), fds[0]


def _become_agent(request: dict, slave: int, failure: int) -> None:
    """In the forked child: take the terminal and become the agent. Never
    returns; a failure is written down the close-on-exec pipe."""
    try:
        os.setsid()
        for number in range(1, signal.NSIG):
            if number not in (signal.SIGKILL, signal.SIGSTOP):
                try:
                    signal.signal(number, signal.SIG_DFL)
                except (OSError, ValueError):
                    pass
        signal.pthread_sigmask(signal.SIG_SETMASK, [])
        for fd in (0, 1, 2):
            os.dup2(slave, fd)
        try:
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)
        except OSError:
            pass
        limit = min(max(os.sysconf("SC_OPEN_MAX"), 256), 65536)
        os.closerange(3, failure)
        os.closerange(failure + 1, limit)
        os.chdir(request["cwd"])
        argv = [str(a) for a in request["argv"]]
        os.execvpe(argv[0], argv, request["env"])
    except BaseException as exc:  # noqa: BLE001 - this process must not live on
        try:
            os.write(failure, (str(exc) or type(exc).__name__).encode(
                "utf-8", "replace")[:2000])
        finally:
            os._exit(127)


def _tell(conn: socket.socket, message: dict) -> None:
    """A keeper that has gone is not told anything; the closing terminal
    already hangs the agent up."""
    try:
        conn.sendall((json.dumps(message) + "\n").encode("utf-8"))
    except OSError:
        pass


def main(argv: list | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] != "--sock":
        return 2
    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    conn.settimeout(30.0)
    try:
        conn.connect(args[1])
        # Never run a program for a peer that is not this user.
        if _peer_uid(conn) != os.getuid():
            return 3
        request, slave = _receive(conn)
    except (OSError, ValueError):
        return 3
    conn.settimeout(None)
    read_end, write_end = os.pipe()
    pid = os.fork()
    if pid == 0:
        _become_agent(request, slave, write_end)
    os.close(write_end)
    os.close(slave)
    with os.fdopen(read_end, "rb") as fh:
        error = fh.read().decode("utf-8", "replace")
    if error:
        os.waitpid(pid, 0)
        _tell(conn, {"pid": 0, "error": error})
        return 1
    _tell(conn, {"pid": pid, "error": ""})
    _, status = os.waitpid(pid, 0)
    _tell(conn, {"status": os.waitstatus_to_exitcode(status)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
