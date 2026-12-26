import SwiftUI

/// The projects' switches, under Advanced: every feature flag the Mac
/// publishes, and on a press, each project's state with the Mac's own reason.
/// Read-only: the daemon's `summary`, `on` and `why` are drawn as sent
/// (`FlagsScreen`, `docs/feature-flags.md`), nothing here changes a switch,
/// and the screen asks for nothing new: it reads the section the check-in
/// already carries.
struct FlagRows: View {
    @ObservedObject var client: PhoneClient
    @State private var open: Picked?
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.lookOptions) private var lookOptions
    @Environment(\.colorScheme) private var scheme
    @Environment(\.macPageOpens) private var opens

    private struct Picked: Identifiable {
        let id: String
    }

    private var section: FlagsSection { client.snapshot.flags }

    var body: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            if !FlagsScreen.published(section) {
                words("Your Mac does not have these yet.")
            } else if !section.available {
                words(section.reason)
            } else if section.flags.isEmpty {
                words(FlagsScreen.emptyLine)
            } else {
                LookCard {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(section.flags) { flag in
                            if flag.key != section.flags.first?.key { MacDivider() }
                            row(flag)
                        }
                    }
                }
            }
            words(FlagsScreen.readOnlyLine)
        }
        .onAppear { if case .flag(let key) = opens { open = Picked(id: key) } }
        .sheet(item: $open) { picked in
            FlagSheet(client: client, key: picked.id)
                .environment(\.lookOptions, lookOptions)
                .environment(\.colorScheme, scheme)
                .preferredColorScheme(scheme)
        }
    }

    private func words(_ text: String) -> some View {
        Text(text)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 6)
    }

    private func row(_ flag: FeatureFlag) -> some View {
        let tag = FlagsScreen.tag(flag, in: section)
        return DecryptButton { open = Picked(id: flag.key) } label: {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                          spacing: Look.Size.gap) {
                MacRowFace(symbol: "flag", title: flag.key,
                           detail: FlagsScreen.countLine(flag, in: section))
                LookTag(words: tag, tone: tag == "Off" ? .plain : .good)
            }
        }
        .buttonStyle(.plain)
        .accessibilityHint("Shows each project")
    }
}

/// One flag's half sheet: what it is, its notes and each project's reason.
struct FlagSheet: View {
    @ObservedObject var client: PhoneClient
    let key: String

    private var section: FlagsSection { client.snapshot.flags }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                Text(key)
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if let flag = section.flag(key: key) {
                    words(flag.summary, ink: Look.text)
                    if !flag.description.isEmpty { words(flag.description) }
                    if !flag.location.isEmpty { words("In: " + flag.location) }
                    ForEach(FlagsScreen.places(flag, in: section)) { place in
                        LookCard {
                            VStack(alignment: .leading, spacing: 4) {
                                words("\(place.project) · \(place.version.isEmpty ? "no release" : place.version)",
                                      ink: Look.text)
                                words(place.why, ink: place.on ? Look.accent : Look.muted)
                            }
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityLabel("\(place.project), \(place.on ? "on" : "off"), \(place.why)")
                    }
                } else {
                    words("The Mac no longer lists this switch.")
                }
                words(FlagsScreen.readOnlyLine)
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.top, 28)
            .padding(.bottom, Look.Size.edge)
        }
        .presentationDetents([.medium, .large])
        .lookSheet()
    }

    private func words(_ text: String, ink: LookColor = Look.muted) -> some View {
        Text(text)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }
}
