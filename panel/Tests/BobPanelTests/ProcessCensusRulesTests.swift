import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The dashboard's processes box (`DashboardProcesses.swift`): the tolerant
/// decode of `GET /api/processes` and the sort, side and heat rules.
final class ProcessCensusRulesTests: XCTestCase {
    private func group(_ kind: String, _ key: String, cpu: Double?, ram: Int,
                       gpu: Double? = nil) -> ProcessCensus.Group {
        ProcessCensus.Group(kind: kind, key: key, name: key, cpu: cpu, ramMb: ram, gpu: gpu)
    }

    func testDecodesAndDropsARaggedRowOnly() throws {
        let json = """
        {"available": true, "cores": 18, "gpu_available": true,
         "mem_total_mb": 36864, "mem_used_mb": 30000, "processes": 900,
         "machine_cpu_pct": 57.7,
         "dark_army": {"cpu": 46.0, "ram_mb": 330, "gpu": 1.4},
         "outside": {"cpu": 992.5, "ram_mb": 25715},
         "groups": [
           {"kind": "app", "key": "llama-server", "name": "llama-server",
            "cpu": 362.7, "ram_mb": 18438, "gpu": 6.7, "count": 2,
            "processes": [{"pid": 4, "name": "llama-server", "cpu": 360, "ram_mb": 18000},
                          {"pid": "bad"}]},
           {"kind": 7},
           {"kind": "session", "key": "abc", "ram_mb": 900}
         ]}
        """
        let c = try JSONDecoder().decode(ProcessCensus.self, from: Data(json.utf8))
        XCTAssertTrue(c.available)
        XCTAssertEqual(c.cores, 18)
        XCTAssertNil(c.outside.gpu)
        XCTAssertEqual(c.groups.count, 2)
        XCTAssertEqual(c.groups[0].processes.count, 1)
        XCTAssertNil(c.groups[1].cpu)
        XCTAssertTrue(c.groups[1].isInside)
    }

    func testAnEmptyBodyDecodesAsUnavailable() throws {
        let c = try JSONDecoder().decode(ProcessCensus.self, from: Data("{}".utf8))
        XCTAssertFalse(c.available)
        XCTAssertTrue(c.groups.isEmpty)
    }

    func testRowsSortByTheChosenFigureAndFilterBySide() {
        let groups = [
            group("app", "chrome", cpu: 50, ram: 4000),
            group("session", "s1", cpu: 200, ram: 900),
            group("app", "llama", cpu: 10, ram: 18000, gpu: 30),
            group("dark_army", "", cpu: 5, ram: 300),
        ]
        XCTAssertEqual(ProcessCensusRules.rows(groups, metric: .cpu, side: .all).map(\.key),
                       ["s1", "chrome", "llama", ""])
        XCTAssertEqual(ProcessCensusRules.rows(groups, metric: .ram, side: .all).first?.key,
                       "llama")
        XCTAssertEqual(ProcessCensusRules.rows(groups, metric: .cpu, side: .darkArmy).map(\.key),
                       ["s1", ""])
        XCTAssertEqual(ProcessCensusRules.rows(groups, metric: .gpu, side: .outside).map(\.key),
                       ["llama", "chrome"])
    }

    func testHeatAndWords() {
        XCTAssertEqual(ProcessCensusRules.heat(cpu: 50), .calm)
        XCTAssertEqual(ProcessCensusRules.heat(cpu: 120), .warm)
        XCTAssertEqual(ProcessCensusRules.heat(cpu: 360), .hot)
        XCTAssertEqual(ProcessCensusRules.heat(ramMb: 18000), .hot)
        XCTAssertEqual(ProcessCensusRules.heat(gpu: nil), .calm)
        XCTAssertEqual(ProcessCensusRules.cpuText(nil), "—")
        XCTAssertEqual(ProcessCensusRules.cpuText(0.01), "0%")
        XCTAssertEqual(ProcessCensusRules.cpuText(3.25), "3.2%")
        XCTAssertEqual(ProcessCensusRules.cpuText(362.7), "363%")
        XCTAssertEqual(ProcessCensusRules.ramText(18438), "18.0 GB")
        XCTAssertEqual(ProcessCensusRules.coresText(362.7), "3.6 cores")
        XCTAssertEqual(ProcessCensusRules.fraction(5, of: 0), 0)
        XCTAssertEqual(ProcessCensusRules.fraction(50, of: 10), 1)
    }

    func testVerdictNamesTheHeaviest() {
        var c = ProcessCensus()
        c.available = true
        c.groups = [group("app", "llama-server", cpu: 362, ram: 18438),
                    group("session", "s1", cpu: 20, ram: 400)]
        XCTAssertEqual(ProcessCensusRules.verdict(c),
                       "llama-server is using 3.6 cores of the processor · "
                       + "llama-server holds 18.0 GB of memory")
        c.groups = [group("app", "Finder", cpu: 1, ram: 100)]
        XCTAssertEqual(ProcessCensusRules.verdict(c), "nothing is straining this Mac right now")
    }

    private func census(used: Int?, total: Int? = 36864, inside: Int?,
                        outside: Int?) -> ProcessCensus {
        var c = ProcessCensus()
        c.memUsedMb = used
        c.memTotalMb = total
        c.darkArmy = ProcessCensus.Share(ramMb: inside)
        c.outside = ProcessCensus.Share(ramMb: outside)
        return c
    }

    func testTheMemoryBarPartsAddUpToTheUsedLength() {
        let m = ProcessCensusRules.memoryMeter(
            census(used: 23552, inside: 4181, outside: 19371))
        XCTAssertEqual(m.figure, "23.0 GB")
        XCTAssertEqual(m.caption, "of 36.0 GB used")
        XCTAssertEqual(m.inside + m.outside, 23552.0 / 36864.0, accuracy: 1e-9)
        XCTAssertEqual(m.insideText, "4.1 GB")
        XCTAssertEqual(m.outsideText, "18.9 GB")
    }

    /// Two figures rounded on their own can read a tenth away from the
    /// total above them; the box must not.
    func testThePrintedPartsAddUpToThePrintedTotal() {
        // 27298 MB prints 26.7. On their own 4126 MB prints 4.0 and
        // 23172 MB prints 22.6, which reads 26.6.
        let one = ProcessCensusRules.memoryMeter(
            census(used: 27298, inside: 4126, outside: 23172))
        XCTAssertEqual(one.figure, "26.7 GB")
        XCTAssertEqual(one.insideText, "4.0 GB")
        XCTAssertEqual(one.outsideText, "22.7 GB")
        var needed = 0
        for inside in stride(from: 500, through: 9000, by: 37) {
            let m = ProcessCensusRules.memoryMeter(
                census(used: 27298, inside: inside, outside: 27298 - inside))
            let part: Double
            if m.insideText.hasSuffix(" GB") {
                part = Double(m.insideText.dropLast(3))!
            } else {
                part = (Double(m.insideText.dropLast(3))! / 1024 * 10).rounded() / 10
            }
            let rest = Double(m.outsideText.dropLast(3))!
            XCTAssertEqual(part + rest, 26.7, accuracy: 0.001, "inside \(inside)")
            if m.outsideText != ProcessCensusRules.ramText(27298 - inside) {
                needed += 1
            }
        }
        // The cases do include figures that would read a tenth off alone.
        XCTAssertGreaterThan(needed, 0)
    }

    func testAnUnknownUsedFigureIsADashWithNoOtherPart() {
        let m = ProcessCensusRules.memoryMeter(
            census(used: nil, inside: 4181, outside: nil))
        XCTAssertEqual(m.figure, "—")
        XCTAssertEqual(m.caption, "")
        XCTAssertEqual(m.outsideText, "—")
        XCTAssertEqual(m.outside, 0)
        XCTAssertEqual(m.insideText, "4.1 GB")
        XCTAssertEqual(ProcessCensusRules.ramText(nil), "—")
    }

    func testAMissingAndANullMemoryFigureBothDecodeAsUnknown() throws {
        let json = #"{"dark_army": {"cpu": 1}, "outside": {"ram_mb": null}}"#
        let c = try JSONDecoder().decode(ProcessCensus.self, from: Data(json.utf8))
        XCTAssertNil(c.darkArmy.ramMb)
        XCTAssertNil(c.outside.ramMb)
    }

    @MainActor
    private func legendSize(width: CGFloat? = nil) -> NSSize {
        let legend = MeterLegend(outsideLabel: MeterLegend.memoryOutsideLabel,
                                 insideText: "14.1 GB", outsideText: "18.9 GB")
        let root = width.map { AnyView(legend.frame(width: $0, alignment: .leading)) }
            ?? AnyView(legend.fixedSize())
        let host = NSHostingView(rootView: root)
        host.layoutSubtreeIfNeeded()
        return host.fittingSize
    }

    @MainActor
    func testTheMemoryLegendIsOneLineWideAndTwoLinesNarrow() {
        _ = NSApplication.shared
        XCTAssertEqual(MeterLegend.memoryOutsideLabel, "other apps and macOS")
        let oneLine = legendSize()
        XCTAssertLessThanOrEqual(oneLine.width, 292)
        XCTAssertGreaterThan(oneLine.width, 220)
        XCTAssertEqual(legendSize(width: 292).height, oneLine.height, accuracy: 0.5)
        XCTAssertGreaterThan(legendSize(width: 220).height, oneLine.height * 1.6)
    }
}
