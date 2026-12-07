"""The relay's pass check, in Python, for the fakes that play the relays.

``verify`` mirrors ``relay/lib/pass.js`` (the real verifier, which
``test_relay_pass.py`` runs under node against the same vector): the fake
mailbox and the fake socket relay are as strict as the real ones, so a
connector that forgot its header fails here rather than in production.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time

#: The push password every fixture stores (the relay's PUSH_SECRET).
TEST_PUSH_SECRET = "test push password"

_SHAPE = re.compile(r"^(\d{1,12})\.([0-9a-f]{64})$")
SKEW = 300


def store_secret(url: str | None = None, secret: str = TEST_PUSH_SECRET) -> None:
    """Store a push password on the Mac, keeping a loopback ``url`` seam
    (``set_url`` refuses plain http, so the file is written directly)."""
    from dark_army_daemon import relay
    data = relay.load()
    if url is not None:
        data["url"] = url
    data["push_secret"] = secret
    assert relay.save(data)


def verify(header, lane: str, verb: str, chan: str, target: str,
           secret: str | None = None, now: float | None = None) -> str:
    """``ok`` | ``unauthorized`` | ``clock``, ``pass.js``'s three words."""
    secret = TEST_PUSH_SECRET if secret is None else secret
    match = _SHAPE.match(header or "")
    if not secret or not match:
        return "unauthorized"
    t = int(match.group(1))
    if abs((time.time() if now is None else now) - t) > SKEW:
        return "clock"
    pass_bytes = hmac.new(secret.encode(), b"dark-army relay pass v1|"
                          + chan.encode(), hashlib.sha256).digest()
    msg = f"dark-army relay tag v1|{lane}|{verb}|{chan}|{target}|{t}".encode()
    expected = hmac.new(pass_bytes, msg, hashlib.sha256).hexdigest()
    return "ok" if hmac.compare_digest(expected, match.group(2)) else "unauthorized"
