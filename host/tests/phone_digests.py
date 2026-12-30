"""Shared by the phone digest tests."""
from dark_army_daemon import api_server as api_mod


def _digests(state):
    """The phone's (whole, per section) digests of `state`, off a server that
    holds no beat yet."""
    srv = api_mod.ApiServer(object())
    srv.state = lambda **_kw: state
    built = srv.phone_state(done_review=False)
    return built.digest, built.section_digests
