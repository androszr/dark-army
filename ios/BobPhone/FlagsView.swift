import SwiftUI

/// The Menu tab's Flags screen: every feature switch the Mac publishes and,
/// for each project, whether it is on and the Mac's own reason. Read-only:
/// the daemon's `summary`, `on` and `why` are drawn as sent
/// (`FlagsScreen`, `docs/feature-flags.md`), nothing here changes a switch,
/// and the screen asks for nothing new: it reads the section the check-in
/// already carries.
struct FlagsView: View {
    @ObservedObject var client: PhoneClient

    private var section: FlagsSection { client.snapshot.flags }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                PromptLine(path: "~/flags")
                if client.refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                if !section.available {
                    Text(section.reason)
                        .font(Theme.mono(13))
                        .foregroundStyle(Theme.amber)
                        .fixedSize(horizontal: false, vertical: true)
                }
                CommentLine(text: FlagsScreen.readOnlyLine)
                if section.available {
                    if section.flags.isEmpty {
                        CommentLine(text: FlagsScreen.emptyLine)
                    }
                    ForEach(section.flags) { flag in
                        card(flag)
                    }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        .tint(Theme.phosphor)
    }

    private func card(_ flag: FeatureFlag) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(flag.key)
                .font(Theme.mono(13, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Text(flag.summary)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            Text(FlagsScreen.countLine(flag, in: section))
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            if !flag.description.isEmpty {
                Text(flag.description)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !flag.location.isEmpty {
                Text("in: " + flag.location)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(FlagsScreen.places(flag, in: section)) { place in
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(place.project) · \(place.version.isEmpty ? "no release" : place.version)")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(place.why)
                        .font(Theme.mono(11))
                        .foregroundStyle(place.on ? Theme.phosphor : Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel("\(place.project), \(place.on ? "on" : "off"), \(place.why)")
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card)
        .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
            .stroke(Theme.control, lineWidth: 1))
    }
}
