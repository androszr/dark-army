"""Waits for something that must happen: a child that has to end, a line that
has to arrive. Generous on purpose, so a busy Mac never reads as a failure.

Never for a limit a test checks: a promise that something is quick keeps its
own number.
"""

PROCESS_WAIT_S = 120.0
LISTENER_WAIT_S = 30.0
