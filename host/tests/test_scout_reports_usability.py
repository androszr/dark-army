"""Reports page usability (plans/2026-12-05-pages-usability.md, R1-R3, R5, R6).

The shared rules (`ScoutReportBadges`, `ScoutReportSort`, `ScoutVerdictFilter`,
`ScoutFollowUp`, `ScoutReportListNav`) are in the byte-copied
`ScoutReports.swift` and run alone under `swiftc` here; the wiring is pinned
by source greps. No new action may reach either allow-list.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
PANEL = ROOT / "panel" / "Sources" / "BobPanel"

HARNESS = r'''
import Foundation
extension KeyedDecodingContainer {
    func value<T: Decodable>(_ key: Key, _ fallback: T) -> T {
        ((try? decodeIfPresent(T.self, forKey: key)) ?? nil) ?? fallback
    }
}
func mk(_ path: String, _ at: Double, _ rec: String) -> ScoutReportRow {
    var r = ScoutReportRow(); r.path = path; r.writtenAt = at; r.recommendation = rec
    return r
}
let rows = [mk("a", 10, "do-not-build"), mk("b", 30, "build"), mk("c", 20, "build"), mk("d", 5, "odd")]
for s in ScoutReportSort.allCases {
    print("SORT \(s.rawValue) \(s.sorted(rows).map { $0.path }.joined())")
}
print("OPTIONS \(ScoutVerdictFilter.options(rows).joined(separator: ","))")
let line = "Cache the poll — it is most of the bill"
print("TITLE \(ScoutFollowUp.title(line))")
print("NOTES \(ScoutFollowUp.notes(line: line, path: "/r.md").replacingOccurrences(of: "\n", with: "|"))")
print("NAV \(ScoutReportListNav.next(index: nil, count: 3, step: -1) ?? -1) \(ScoutReportListNav.next(index: 2, count: 3, step: 1) ?? -1)")
var checked = ScoutReportRow(); checked.confidence = "high"; checked.checked = true
print("BADGES \(ScoutReportBadges.items(checked).joined(separator: ","))")
'''


def _read(path: pathlib.Path) -> str:
    assert path.is_file(), path
    return path.read_text()


def test_the_new_rules_run_alone(tmp_path):
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.fail("swiftc is required on this macOS repository")
    (tmp_path / "main.swift").write_text(HARNESS)
    binary = tmp_path / "bin"
    built = subprocess.run(
        [swiftc, str(PHONE / "ScoutReports.swift"), str(tmp_path / "main.swift"),
         "-o", str(binary)], capture_output=True, text=True, timeout=240)
    assert built.returncode == 0, built.stderr
    out = subprocess.run([str(binary)], capture_output=True, text=True,
                         timeout=30).stdout.splitlines()
    assert out == [
        "SORT newest bcad", "SORT oldest dacb", "SORT verdict bcad",
        "OPTIONS build,do-not-build,odd",
        "TITLE Cache the poll",
        "NOTES it is most of the bill||From the scout report: /r.md",
        "NAV 2 2",
        "BADGES confidence high,✓ checked",
    ]


def test_the_mac_column_opens_with_the_shared_header_and_the_pane_drops_its_heading():
    rail = _read(PANEL / "ScoutReportsRail.swift")
    assert 'PageColumnHeader(page: "reports"' in rail
    assert '"‹ Board"' not in rail and '"Refresh"' not in rail
    assert 'static let placeholder = "Search reports"' in rail
    assert "ScoutReportSort.allCases" in rail
    pane = _read(PANEL / "ScoutReportsPane.swift")
    assert "# darkarmy · scout reports" not in pane
    assert "onOpenCard" in pane and "boardCreate(" in pane
    assert 'column: "prep"' in pane
    assert "ScoutFollowUp.press(" in pane


def test_the_phone_reader_opens_the_card_promotes_and_files_through_existing_verbs():
    reader = _read(PHONE / "ScoutReportReaderView.swift")
    assert "PhoneCardDetailView(seed: card" in reader
    assert "PhoneActions.boardPromote" in reader
    assert "PhoneActions.boardCreate" in reader
    assert '"column_name": "prep"' in reader
    assert ".refreshable" in reader
    assert "ScoutFollowUp.press(" in reader
    # UI audit B2: File as card arms, and an inline `[Cancel] [File]` pair
    # under the line files it; the arming button goes inert meanwhile.
    assert '"Press again to file"' not in reader
    assert "|| armedFollowUp == line.value)" in reader
    pair = reader.split("private func followUpConfirm(", 1)[1]
    assert pair.index('DecryptButton("Cancel")') < pair.index('DecryptButton("File")')
    assert ".lineLimit(" not in reader
    assert '.navigationTitle("report")' in reader
    lst = _read(PHONE / "ScoutReportsView.swift")
    assert "ScoutVerdictFilter" in lst and "index.projects" in lst
    assert "ScoutReportBadges" in lst
    assert ".lineLimit(" not in lst


def test_no_new_action_name_is_introduced():
    for path in (PHONE / "ScoutReportReaderView.swift", PANEL / "ScoutReportsPane.swift"):
        text = _read(path)
        for name in ("board_promote", "board_create"):
            assert f'"{name}"' not in text, (path.name, name)
