import SwiftUI

/// The settings window's left column: the nine sections on glass, each with
/// its symbol and either a coral count or its key, and the version at the foot.
///
/// The section list is a `VStack` of drawn rows rather than a
/// `List(selection:)`, so it takes the look's own surfaces. ↑ / ↓ move the
/// selection (wrapping) once the list holds the keyboard.
struct SettingsSidebar: View {
    @ObservedObject var state: SettingsWindowState
    let version: String
    let security: SecuritySection
    /// The sections the open proposals sit on, one each.
    let proposals: [SettingsSectionID]
    @FocusState private var listFocused: Bool
    /// False from a click until a key is used or the keyboard leaves: the ring
    /// is for a person moving by keyboard.
    @State private var byKeys = true

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 2) {
                ForEach(SettingsSectionID.allCases) { section in
                    sectionRow(section)
                }
            }
            .padding(.horizontal, 8)
            // Clear of the window's three buttons.
            .padding(.top, 36)
            // The keyboard stop sits behind the rows, not round them: round
            // them, every row would read as focused and draw a ring.
            .background {
                Color.clear
                    .focusable()
                    .focused($listFocused)
                    .focusEffectDisabled()
                    .accessibilityHidden(true)
            }
            .onKeyPress(.upArrow) { move(by: -1) }
            .onKeyPress(.downArrow) { move(by: 1) }
            .onChange(of: listFocused) { _, now in if !now { byKeys = true } }
            .accessibilityElement(children: .contain)
            .accessibilityLabel("Sections")
            Spacer(minLength: 12)
            Text(version.isEmpty ? "Dark Army" : "Dark Army \(version)")
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .padding(.horizontal, 18)
                .padding(.bottom, 14)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .lookGlass(in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .padding(8)
    }

    /// The section `delta` rows away, wrapping at both ends.
    static func step(from section: SettingsSectionID, by delta: Int) -> SettingsSectionID {
        let all = SettingsSectionID.allCases
        let index = all.firstIndex(of: section) ?? 0
        let count = all.count
        return all[((index + delta) % count + count) % count]
    }

    private func move(by delta: Int) -> KeyPress.Result {
        state.select(section: Self.step(from: state.section, by: delta))
        byKeys = true
        listFocused = true
        return .handled
    }

    private func sectionRow(_ section: SettingsSectionID) -> some View {
        let chosen = state.section == section && !state.isSearching
        let badge = SettingsSections.badge(for: section, security: security,
                                           proposals: proposals)
        let shape = RoundedRectangle(cornerRadius: Look.Radius.field, style: .continuous)
        return Button {
            state.select(section: section, via: .sidebar)
            byKeys = false
            listFocused = true
        } label: {
            HStack(spacing: 8) {
                Image(systemName: section.symbol)
                    .frame(width: 18)
                    .foregroundStyle(chosen ? Look.accent : Look.muted)
                    .accessibilityHidden(true)
                Text(section.title)
                    .lookFont(.body, chosen ? .semibold : .regular)
                    .foregroundStyle(Look.text)
                Spacer(minLength: 4)
                if let badge {
                    Text(badge)
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.needsFillInk)
                        .padding(.horizontal, 6)
                        .frame(minWidth: 18, minHeight: 18)
                        .background(Capsule().fill(Look.needsFill))
                        .accessibilityLabel(badge == "1" ? "1 waits for you"
                                                         : "\(badge) wait for you")
                } else {
                    Text("⌘\(section.keyDigit)")
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .accessibilityHidden(true)
                }
            }
            .padding(.horizontal, 10)
            .frame(minHeight: Look.Size.group)
            .background { if chosen { shape.fill(Look.selected) } }
        }
        .buttonStyle(LookBareStyle(shape: shape))
        // `state.section`, not `chosen`: the ring also shows during a search.
        .lookFocusRing(shape, on: listFocused && byKeys && state.section == section)
        .accessibilityAddTraits(chosen ? .isSelected : [])
        .accessibilityHint("Command \(section.keyDigit)")
    }
}
