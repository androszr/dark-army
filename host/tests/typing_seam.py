"""A stand-in for "a terminal Dark Army can type into and close".

`session_io` reaches two real terminals: Dark Army's own pty and a Terminal.app
window it opened (closing only). Most verb tests (wrap-up, the answer burst,
typed replies, auto-compact, card messages) are about the *verb's* logic, not
the terminal, and want a session that "types" and records what it was given.

`foreign_terminal(monkeypatch)` installs that for the length of one test: it
routes `session_io`'s four functions for a pid the pty does not own to the
returned object's `send_text`, `can_send_text`, `close_terminal` and
`can_close_terminal`, which a test replaces with `monkeypatch.setattr(term,
"send_text", fake)` in the old stub shapes (`async (pid, tty, text,
newline=True)`, `(pid, tty="") -> bool`). The pty and Terminal.app legs stay the
real ones.
"""
from __future__ import annotations

from dark_army_daemon import ptyhost, session_io, terminal_app


class _ForeignTerminal:
    async def send_text(self, pid, tty, text, newline=True):
        return None

    def can_send_text(self, pid, tty=""):
        return False

    async def close_terminal(self, pid, tty):
        return None

    def can_close_terminal(self, pid, tty=""):
        return False


def foreign_terminal(monkeypatch) -> _ForeignTerminal:
    """Idempotent per test: a second call returns the first call's terminal."""
    existing = getattr(monkeypatch, "_foreign_terminal", None)
    if existing is not None:
        return existing
    term = _ForeignTerminal()
    monkeypatch._foreign_terminal = term
    real_send = session_io.send_text
    real_close = session_io.close_terminal

    def can_send_text(pid, tty=""):
        if ptyhost.owns(pid) is not None:
            return True
        return bool(term.can_send_text(pid, tty) if tty
                    else term.can_send_text(pid))

    def can_close_terminal(pid, tty=""):
        if ptyhost.owns(pid) is not None or terminal_app.owns(pid):
            return True
        return bool(term.can_close_terminal(pid, tty) if tty
                    else term.can_close_terminal(pid))

    async def send_text(pid, tty, text, newline=True, *, still_clear=None):
        if not text:
            return None
        if ptyhost.owns(pid) is not None:
            return await real_send(pid, tty, text, newline,
                                   still_clear=still_clear)
        if newline:
            return await term.send_text(pid, tty, text)
        return await term.send_text(pid, tty, text, newline=False)

    async def close_terminal(pid, tty, *, terminal_tty=session_io.UNRESOLVED):
        if ptyhost.owns(pid) is not None:
            return await real_close(pid, tty, terminal_tty=terminal_tty)
        if terminal_tty is session_io.UNRESOLVED:
            terminal_tty = terminal_app.owns(pid)
        if terminal_tty:
            return await real_close(pid, tty, terminal_tty=terminal_tty)
        return await term.close_terminal(pid, tty)

    monkeypatch.setattr(session_io, "can_send_text", can_send_text)
    monkeypatch.setattr(session_io, "can_close_terminal", can_close_terminal)
    monkeypatch.setattr(session_io, "send_text", send_text)
    monkeypatch.setattr(session_io, "close_terminal", close_terminal)
    return term
