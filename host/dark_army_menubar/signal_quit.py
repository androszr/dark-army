"""A terminate signal is Dark Army's Quit, with a deadline behind it.

Four rules:

- No work is done in signal context. The Python handler does nothing; the
  signal number arrives as a byte on the wakeup pipe, read by the
  ``sigterm-watch`` thread.
- AppKit is reached only through the caller's ``on_signal``, which crosses to
  the main thread with ``callAfter``.
- A second SIGTERM is absorbed: it never cuts the quit under way short.
- The deadline always ends the process, a wedged AppKit thread included.

The time limits fit together: the longest quit (2 s of held answers, 2 s for
the panel, 8 s for the daemon) is under ``DEADLINE_SECONDS``, which is under
the daemon's ``TAKEOVER_WAIT_SECONDS``.

``signal.set_wakeup_fd`` is process-global. A later ``add_signal_handler`` on
a main-thread asyncio loop would replace this pipe.
"""
import logging
import os
import signal
import threading

logger = logging.getLogger("dark-army.menubar")

DEADLINE_SECONDS = 13.0


class SignalWatch:
    """The first SIGTERM asks to quit and arms the deadline."""

    def __init__(self, on_signal, deadline_seconds, exit_fn):
        self._on_signal = on_signal
        self._deadline_seconds = deadline_seconds
        self._exit_fn = exit_fn
        self._lock = threading.Lock()
        self._asked = False

    def feed(self, signum) -> bool:
        """True only for the first SIGTERM; other signals are ignored."""
        if signum != signal.SIGTERM:
            return False
        with self._lock:
            first, self._asked = not self._asked, True
        if not first:
            logger.info("Termination signal received again; the quit already "
                        "under way continues")
            return False
        try:
            self._on_signal()
        except Exception:
            logger.exception("Could not ask Dark Army to quit")
        timer = threading.Timer(self._deadline_seconds, self._expire)
        timer.daemon = True
        timer.start()
        return True

    def _expire(self) -> None:
        logger.error("Dark Army did not finish quitting within %.0fs of the "
                     "termination signal; ending the process now",
                     self._deadline_seconds)
        logging.shutdown()
        self._exit_fn(1)

    def _watch(self, fd) -> None:
        while True:
            try:
                data = os.read(fd, 64)
            except OSError:
                logger.debug("termination signal pipe closed", exc_info=True)
                return
            if not data:
                return
            for signum in data:
                self.feed(signum)


def _noop(signum, frame) -> None:
    pass


def install(on_signal, *, deadline_seconds=DEADLINE_SECONDS,
            exit_fn=None) -> SignalWatch:
    """Route SIGTERM to `on_signal`. Main thread only, or `ValueError`."""
    watch = SignalWatch(on_signal, deadline_seconds,
                        os._exit if exit_fn is None else exit_fn)
    r, w = os.pipe()
    os.set_blocking(w, False)
    signal.signal(signal.SIGTERM, _noop)
    signal.set_wakeup_fd(w, warn_on_full_buffer=False)
    threading.Thread(target=watch._watch, args=(r,), name="sigterm-watch",
                     daemon=True).start()
    return watch
