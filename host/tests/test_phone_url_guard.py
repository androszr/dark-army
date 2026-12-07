"""Static guard: nothing in the phone app force-unwraps.

`Pairing.swift` once built its pairing URL with `URL(string: ...)!`, which is
nil for the everyday typed address — a space in it — so the app died on the one
pairing route the simulator has. The fix routes every address through
`HostAddress.check`; this is the standing check that no `)!`, `try!` or `as!`
comes back into `ios/BobPhone/`.

It is a *lint*, not a behavioural test: the phone app has no test target by
explicit decision, and the checker's own rules are exercised in Swift over in
`panel/Tests/BobPanelTests/HostAddressTests.swift`.
"""

from pathlib import Path

PHONE = Path(__file__).resolve().parents[2] / "ios" / "BobPhone"

# The three ways Swift traps at runtime on a value it was handed. Whole-line
# comments are skipped — prose about the old crash lives in these files' own
# doc comments — but a trailing comment is *not* cut off the line, because a
# URL in the code carries `//` of its own and cutting there would blind the
# scan to the very line it exists to catch.
BANNED = (")!", "try!", "as!")

# The literal line that used to kill the app. The self-test below feeds it
# through the same scan, so a future "cleanup" of the rules above cannot quietly
# turn this file into a vacuous pass.
OLD_CRASH_LINE = '            url: URL(string: "http://\\(trimmedHost):\\(port)/api/pair")!)'


def _offences(text: str) -> list[tuple[int, str]]:
    hits = []
    for number, line in enumerate(text.splitlines(), start=1):
        code = line.strip()
        if code.startswith("//") or code.startswith("///"):
            continue
        if any(token in code for token in BANNED):
            hits.append((number, line.strip()))
    return hits


def test_the_phone_app_source_is_there():
    assert PHONE.is_dir(), f"{PHONE} is missing — this guard must never silently skip"
    assert list(PHONE.glob("*.swift")), "no Swift sources under ios/BobPhone"


def _force_unwraps(folder: Path) -> list[str]:
    """Every force-unwrap under `folder`, one `name:line: code` per offence."""
    found = []
    for path in sorted(folder.glob("*.swift")):
        found += [f"{path.name}:{number}: {line}"
                  for number, line in _offences(path.read_text())]
    return found


def test_no_force_unwrap_in_the_phone_app():
    """One test over every file, naming each offender and its line."""
    hits = _force_unwraps(PHONE)
    assert not hits, (
        "the phone app force-unwraps:\n  " + "\n  ".join(hits)
        + "\n— refuse in words instead (see HostAddress.swift)"
    )


def test_the_sweep_names_every_offending_file_and_line(tmp_path):
    """The scan the one test above runs, over a folder holding two offenders
    and a clean file: both are named, each with its line, the clean one not."""
    (tmp_path / "Bad.swift").write_text("let a = 1\nlet u = URL(string: s)!\n")
    (tmp_path / "Worse.swift").write_text("// try! in prose\ntry! run()\nx as! Y\n")
    (tmp_path / "Fine.swift").write_text("let ok = 1\n")
    assert _force_unwraps(tmp_path) == [
        "Bad.swift:2: let u = URL(string: s)!",
        "Worse.swift:2: try! run()",
        "Worse.swift:3: x as! Y",
    ]


def test_the_scan_catches_the_line_it_was_written_for():
    assert _offences(OLD_CRASH_LINE) == [(1, OLD_CRASH_LINE.strip())]
