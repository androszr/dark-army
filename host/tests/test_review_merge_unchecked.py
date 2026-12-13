"""Review & merge never records a hand-check Passed: nobody checked it.

The honest outcome end to end, on the seams `test_review_merge.py` builds: a
real `BoardStore` on a temp file, a real git repository and a stubbed spawn.
`docs/agent-checks.md`, *Review & merge is not a pass*.
"""

from __future__ import annotations

import os

import pytest

from dark_army_daemon import event_log, manual_check, merges
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _check_text, _stub_spawn, _template_repo, daemon, repo)
from tests.test_review_merge import _open_check_card


@pytest.mark.asyncio
async def test_an_open_check_becomes_unchecked_with_the_note(
        daemon, repo, monkeypatch):
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    card, path = await _open_check_card(d, store, repo)
    ok, detail = await d.review_merge_card(card["id"])
    assert ok, detail
    header = manual_check.read_header(path)
    assert header["status"] == "unchecked"
    assert header["outcome"] == merges.REVIEW_MERGE_UNCHECKED_NOTE
    assert manual_check.check(open(path).read()) == []
    assert store.get(card["id"])["manual_steps"] == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["passed", "failed"])
async def test_a_check_a_person_settled_is_not_rewritten(
        daemon, repo, monkeypatch, status):
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    card, path = await _open_check_card(d, store, repo)
    assert manual_check.write_outcome(path, status, "by hand") == ""
    before = open(path).read()
    await d.review_merge_card(card["id"])
    assert open(path).read() == before


@pytest.mark.asyncio
async def test_the_merge_gate_reads_unchecked_as_settled(
        daemon, repo, monkeypatch):
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    card, _path = await _open_check_card(d, store, repo)
    await d.review_merge_card(card["id"])
    settled = store.get(card["id"])
    assert d._merge_gate_sync(settled, busy=False)[0] not in (
        merges.MANUAL_OPEN_REFUSAL, merges.MANUAL_FAILED_REFUSAL)


@pytest.mark.asyncio
async def test_the_file_never_reads_passed_by_review(
        daemon, repo, monkeypatch):
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    card, path = await _open_check_card(d, store, repo)
    await d.review_merge_card(card["id"])
    text = open(path).read()
    assert "Passed by Review" not in text
    assert "Status:** passed" not in text


def test_the_diary_says_not_checked():
    line = event_log.sentence(
        "card_manual_outcome", title="Fit the strip", status="unchecked",
        note=merges.REVIEW_MERGE_UNCHECKED_NOTE)
    assert "manual check not checked" in line
    # Settled when the review starts, before anything merges: the diary
    # never says the card merged (13 Dec 2026).
    assert "merged" not in line
