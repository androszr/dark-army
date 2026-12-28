import SwiftUI

/// The arithmetic of `PageSplit`: which fold a content width is, and how wide
/// each column is in it.
enum PageSplitRule {
    static let wideFrom: CGFloat = 900
    static let middleFrom: CGFloat = 620
    static let sourcesRange: ClosedRange<CGFloat> = 180...260
    static let listRange: ClosedRange<CGFloat> = 236...420
    static let readerFloor: CGFloat = 300
    static let stackedList: CGFloat = 200

    enum Fold: Equatable { case wide, middle, stacked }

    struct Widths: Equatable {
        var fold: Fold
        /// 0 where no sources column is drawn.
        var sources: CGFloat
        var list: CGFloat
    }

    static func fold(width: CGFloat) -> Fold {
        if width >= wideFrom { return .wide }
        return width >= middleFrom ? .middle : .stacked
    }

    /// A saved width outside its range reads as the default.
    static func saved(_ value: CGFloat?, in range: ClosedRange<CGFloat>) -> CGFloat? {
        guard let value, value.isFinite, range.contains(value) else { return nil }
        return value
    }

    static func clamp(_ value: CGFloat, _ range: ClosedRange<CGFloat>) -> CGFloat {
        min(range.upperBound, max(range.lowerBound, value))
    }

    /// `sources` nil: a page without them. The middle fold drops the sources
    /// and takes the list down (Library 330 to 300, Autopilot 270 to 236).
    static func widths(content: CGFloat, sources: CGFloat?, list: CGFloat,
                       savedSources: CGFloat?, savedList: CGFloat?) -> Widths {
        let fold = fold(width: content)
        let kept = saved(savedList, in: listRange)
        var out = Widths(fold: fold, sources: 0, list: 0)
        switch fold {
        case .wide:
            out.sources = sources.map { saved(savedSources, in: sourcesRange) ?? $0 } ?? 0
            out.list = kept ?? list
            if content - out.sources - out.list < readerFloor {
                out.list = max(listRange.lowerBound, content - out.sources - readerFloor)
                if out.sources > 0, content - out.sources - out.list < readerFloor {
                    out.sources = max(sourcesRange.lowerBound,
                                      content - out.list - readerFloor)
                }
            }
        case .middle:
            out.list = kept ?? list - (sources == nil ? 34 : 30)
            out.list = min(out.list, max(listRange.lowerBound, content - readerFloor))
        case .stacked:
            out.list = content
        }
        return out
    }

    /// A drag to `value`: in range, and never leaving the reader under 300.
    static func dragged(_ value: CGFloat, range: ClosedRange<CGFloat>,
                        content: CGFloat, other: CGFloat) -> CGFloat {
        let room = content - other - readerFloor
        return clamp(min(value, room), range)
    }
}

/// Columns with a divider you drag: sources (optional), list, reader. Widths
/// are kept under `page_column_widths` as `<id>.sources` and `<id>.list`.
/// The width is read as an `Equatable` value, so a resize redraws only when
/// a column changes.
struct PageSplit<Sources: View, List: View, Reader: View>: View {
    typealias Fold = PageSplitRule.Fold

    static func fold(width: CGFloat) -> Fold { PageSplitRule.fold(width: width) }

    private let id: String
    private let sourcesWidth: CGFloat?
    private let listWidth: CGFloat
    /// The reader takes the list's place where the list has one row.
    private let hidesList: Bool
    private let sources: Sources
    private let list: List
    private let reader: Reader

    @State private var content: CGFloat = 1_200
    @State private var savedSources: CGFloat?
    @State private var savedList: CGFloat?
    @State private var dragFrom: CGFloat?

    init(id: String, sources: CGFloat?, list: CGFloat, hidesList: Bool = false,
         @ViewBuilder sources sourcesContent: () -> Sources,
         @ViewBuilder list listContent: () -> List,
         @ViewBuilder reader readerContent: () -> Reader) {
        self.id = id
        self.sourcesWidth = sources
        self.listWidth = list
        self.hidesList = hidesList
        self.sources = sourcesContent()
        self.list = listContent()
        self.reader = readerContent()
        let kept = PanelPlacement.pageColumnWidths()
        _savedSources = State(initialValue: kept["\(id).sources"])
        _savedList = State(initialValue: kept["\(id).list"])
    }

    private var widths: PageSplitRule.Widths {
        PageSplitRule.widths(content: content, sources: sourcesWidth, list: listWidth,
                             savedSources: savedSources, savedList: savedList)
    }

    var body: some View {
        let widths = widths
        Group {
            switch widths.fold {
            case .wide, .middle:
                HStack(spacing: 0) {
                    if widths.sources > 0 {
                        sources
                            .frame(width: widths.sources)
                            .frame(maxHeight: .infinity, alignment: .top)
                        divider(key: "sources", width: widths.sources,
                                range: PageSplitRule.sourcesRange, other: widths.list,
                                saved: $savedSources, label: "Sources width")
                    }
                    if !hidesList {
                        list
                            .frame(width: widths.list)
                            .frame(maxHeight: .infinity, alignment: .top)
                        divider(key: "list", width: widths.list,
                                range: PageSplitRule.listRange, other: widths.sources,
                                saved: $savedList, label: "List width")
                    }
                    reader.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                }
            case .stacked:
                VStack(spacing: 0) {
                    if !hidesList {
                        list.frame(maxWidth: .infinity)
                            .frame(height: PageSplitRule.stackedList, alignment: .top)
                            .clipped()
                        Rectangle().fill(Look.line).frame(height: 1)
                    }
                    reader.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .onGeometryChange(for: CGFloat.self) { proxy in
            proxy.size.width
        } action: { width in
            if width != content { content = width }
        }
    }

    private func divider(key: String, width: CGFloat, range: ClosedRange<CGFloat>,
                         other: CGFloat, saved: Binding<CGFloat?>,
                         label: String) -> some View {
        let move: (CGFloat) -> Void = { value in
            saved.wrappedValue = PageSplitRule.dragged(value, range: range,
                                                       content: content, other: other)
        }
        let keep = {
            guard let value = saved.wrappedValue else { return }
            PanelPlacement.savePageColumnWidth("\(id).\(key)", value)
        }
        return Rectangle()
            .fill(Look.line)
            .frame(width: 1)
            .frame(maxHeight: .infinity)
            .overlay {
                Color.clear
                    .frame(width: FleetRailLayout.grabWidth)
                    .contentShape(Rectangle())
                    .resizableHorizontally()
                    .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
                        .onChanged { value in
                            let origin = dragFrom ?? width
                            if dragFrom == nil { dragFrom = origin }
                            move(origin + value.translation.width)
                        }
                        .onEnded { _ in
                            dragFrom = nil
                            keep()
                        })
            }
            .zIndex(1)
            .accessibilityElement()
            .accessibilityLabel(label)
            .accessibilityValue("\(Int(width)) points")
            .accessibilityAdjustableAction { direction in
                switch direction {
                case .increment: move(width + 20)
                case .decrement: move(width - 20)
                @unknown default: break
                }
                keep()
            }
    }
}
