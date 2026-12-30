"""`tools/needs_you_audit.py` over a fixture log: read-only, and right."""
import gzip
import importlib.util
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "needs_you_audit.py"

spec = importlib.util.spec_from_file_location("needs_you_audit", TOOL)
audit = importlib.util.module_from_spec(spec)
sys.modules["needs_you_audit"] = audit
spec.loader.exec_module(audit)


BASE = time.time() - 3600


def _stamp(offset):
    return time.strftime("%Y-%m-%d %H:%M:%S",
                         time.localtime(BASE + offset)) + ",000"


def _line(offset, text):
    return f"{_stamp(offset)} [dark-army] INFO: {text}"


def _hook(offset, event, hook, sid, tag="card-aaaa", rest=""):
    return _line(offset, f"Hook message: event={event} hook={hook} "
                         f"session={sid} [{tag}]{rest}")


OLD = [
    # finished: Stop raised, 60s later the idle Notification reads the report
    _hook(0, "add", "Stop", "aaaaaaaa-111", rest=" msg=Waiting for input"),
    _hook(60, "add", "Notification", "aaaaaaaa-111", rest=" msg=Waiting"),
    _line(60, "No Notification card for aaaaaaaa-111 — the turn ended"),
    # self_resumed after 3s
    _hook(100, "add", "Stop", "bbbbbbbb-222", rest=" msg=Waiting for input"),
    _hook(103, "tool_use", "", "bbbbbbbb-222", rest=" tool=Bash"),
    # parked: never a stretch
    _hook(110, "add", "Stop", "cccccccc-333", rest=" msg=Waiting for input"),
    _line(110, "Suppressing Stop card for cccccccc-333 — parked on 1"),
    # a person typed
    _hook(120, "add", "Stop", "dddddddd-444", tag="other",
          rest=" msg=Waiting for input"),
    _hook(220, "dismiss", "UserPromptSubmit", "dddddddd-444", tag="other"),
    # a helper reported back
    _hook(130, "add", "Stop", "eeeeeeee-555", rest=" msg=Waiting for input"),
    _hook(130, "dismiss", "UserPromptSubmit", "eeeeeeee-555", rest=" machine=1"),
]


def _rows(lines, **kw):
    parsed = []
    for raw in lines:
        m = audit.LINE.match(raw)
        parsed.append((audit._epoch(m.group(1)), m.group(2)))
    return audit.stretches(parsed, **kw)


def test_old_logs_are_rebuilt_from_the_hook_messages():
    rows = {r["sid"]: r for r in _rows(OLD)}
    assert set(rows) == {"aaaaaaaa-111", "bbbbbbbb-222", "dddddddd-444",
                         "eeeeeeee-555"}
    assert rows["aaaaaaaa-111"]["outcome"] == "finished"
    assert rows["bbbbbbbb-222"]["outcome"] == "self_resumed"
    assert rows["dddddddd-444"]["outcome"] == "person"
    assert rows["dddddddd-444"]["card_run"] is False
    assert rows["eeeeeeee-555"]["outcome"] == "machine_prompt"
    assert round(rows["bbbbbbbb-222"]["end"] - rows["bbbbbbbb-222"]["start"]) == 3


def test_the_new_line_is_read_as_it_is():
    rows = _rows([
        _hook(0, "add", "Stop", "ffffffff-666"),
        _line(0, "Holding the Stop card for ffffffff-666 for 3.0s"),
        _line(20, "Needs-you ended for ffffffff-666: finished after 17s"),
        # held and cancelled inside the grace: no stretch
        _hook(30, "add", "Stop", "gggggggg-777"),
        _line(30, "Holding the Stop card for gggggggg-777 for 3.0s"),
        _hook(31, "tool_use", "", "gggggggg-777", rest=" tool=Bash"),
    ])
    assert [(r["sid"], r["outcome"], round(r["end"] - r["start"]))
            for r in rows] == [("ffffffff-666", "finished", 17)]


def test_the_command_reads_gz_logs_and_the_ledger_and_writes_nothing(
        tmp_path, capsys):
    logs = tmp_path / "logs"
    logs.mkdir()
    with gzip.open(logs / "dark-army.log.2026-01-01.gz", "wt") as fh:
        fh.write("\n".join(OLD[:5]) + "\n")
    (logs / "dark-army.log").write_text("\n".join([*OLD[5:],
        _line(140, "Raising the held Stop card for ffffffff-666"),
        _line(150, "Needs-you ended for ffffffff-666: machine_prompt after 10s"),
        _line(160, "Raising the held Stop card for gggggggg-777"),
        _line(170, "Withdrawing the held Stop card for gggggggg-777 — parked"),
        _line(170, "Needs-you ended for gggggggg-777: self_resumed after 10s"),
        _line(180, "Raising the held Stop card for hhhhhhhh-888"),
        _line(190, "Needs-you ended for hhhhhhhh-888: person after 10s"),
        _line(195, "Needs-you ended for hhhhhhhh-888: self_resumed after 5s"),
    ]) + "\n")
    ledger = tmp_path / "buzz.jsonl"
    ledger.write_text(json.dumps({
        "rule": "card", "ts": BASE + 101,
        "session_id": "bbbbbbbb-222-full"}) + "\n")
    before = sorted(p.name for p in tmp_path.rglob("*"))
    code = audit.main(["--days", "2", "--logs-dir", str(logs),
                       "--ledger", str(ledger),
                       "--projects", str(tmp_path / "none")])
    assert code == 0
    out = capsys.readouterr().out
    assert "Card runs" in out and "Other sessions" in out
    assert "Raised by a released hold: 3, went on by itself 2" in out
    assert "self_resumed" in out and "false (self_resumed)" in out
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


CAUSES = [
    _line(0, "Needs-you raised for aaaaaaaa-111: cause=question row=card "
             "roster=busy"),
    _line(10, "Needs-you ended for aaaaaaaa-111: person after 10s "
              "cause=question row=card roster=busy"),
    _line(20, "Needs-you raised for bbbbbbbb-222: cause=stuck_command "
              "row=chat roster=idle"),
    _line(25, "Needs-you told for bbbbbbbb-222"),
    _line(30, "Needs-you told for bbbbbbbb-222"),
    _line(40, "Needs-you ended for bbbbbbbb-222: self_resumed after 20s "
              "cause=stuck_command row=chat roster=idle"),
    _line(50, "Needs-you raised for cccccccc-333: cause=turn row=chat "
              "roster=unknown"),
]


def _by_cause(lines):
    parsed = []
    for raw in lines:
        m = audit.LINE.match(raw)
        parsed.append((audit._epoch(m.group(1)), m.group(2)))
    return "\n".join(audit.by_cause(parsed, audit.stretches(parsed)))


def test_the_waits_are_counted_by_cause_and_an_old_log_has_none():
    out = _by_cause(CAUSES + OLD)
    assert "By cause" in out
    rows = {line.split()[0]: line.split()[1:] for line in out.split("The roster")[0].splitlines()
            if line.startswith("  ") and line.split()[0] in (
                "question", "stuck_command", "turn", "cause")}
    #                        raised false real undecided told-again
    assert rows["question"] == ["1", "0", "1", "0", "0"]
    assert rows["stuck_command"] == ["1", "1", "0", "0", "1"]
    assert rows["turn"] == ["1", "0", "0", "1", "0"]
    assert "cause not recorded" in out
    # The roster's word is shown beside a question and a stuck run.
    assert "question        busy     person" in out
    assert "stuck_command   idle     self_resumed" in out


def test_a_peers_message_and_a_reminder_standing_are_counted():
    lines = [
        _hook(0, "add", "Stop", "aaaaaaaa-111", rest=" msg=Waiting for input"),
        _hook(9, "dismiss", "UserPromptSubmit", "aaaaaaaa-111", rest=" peer=1"),
        _hook(20, "add", "Stop", "bbbbbbbb-222", rest=" msg=Waiting for input"),
        _line(23, "Needs-you stands for bbbbbbbb-222"),
        _hook(60, "dismiss", "UserPromptSubmit", "bbbbbbbb-222",
              rest=" machine=1"),
    ]
    rows = _rows(lines)
    assert [(r["sid"], r["outcome"]) for r in rows] == [
        ("aaaaaaaa-111", "peer_prompt")]
    assert "peer_prompt" not in audit.FALSE_OUTCOMES
    parsed = [(audit._epoch(m.group(1)), m.group(2))
              for m in map(audit.LINE.match, lines)]
    assert "Needs-you stands: 1" in audit.by_cause(parsed, rows)
