import SwiftUI
import UIKit

/// **Bob, the Chief Agent** (`plans/2026-12-20-chief-agent.md`): the
/// phone's **Chief Agent** tab, where the person delegates everything through one
/// conversation (`CommView(chief: true)`, `PhoneActions.chiefOpen`). Every
/// word a person reads about him lives here: the persona's name may stand
/// only in the closed list of files `test_product_name.py` keeps.
enum ChiefAgent {
    static let persona = "Bob"
    static let role = "Chief Agent"
    static let title = "Bob \u{2014} Chief Agent"
    /// The tab bar's label: three letters, so five tabs still fit.
    static let tabLabel = "Chief Agent"
    static let openVerb = "Open Bob"
    static let opening = "Opening Bob\u{2026}"
    static let intro = "Bob is your Chief Agent. Tell him what you want done: he files and starts cards, hands work to Lead Agents and Support Agents, and keeps you briefed on everything that happens."

    /// His portrait, the brand folder's `chief-agent.png`, through the
    /// cast's own cache.
    static var portrait: UIImage? { Cast.portrait("chief") }
}

/// The Chief Agent tab's header: his face, his name and the conversation's state.
struct ChiefAgentHeader: View {
    let status: String

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                ChiefAgentFace(size: 34)
                VStack(alignment: .leading, spacing: 2) {
                    Text(ChiefAgent.title)
                        .font(Theme.Text.meta.mono(.semibold))
                        .foregroundStyle(Theme.phosphorBright)
                    Text(status)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.dim)
                }
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 14)
            .frame(minHeight: 48)
            .accessibilityElement(children: .combine)
            .accessibilityLabel("\(ChiefAgent.title), \(status)")
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }
}

/// His face in a square, the phone's portrait idiom.
struct ChiefAgentFace: View {
    var size: CGFloat = 34

    var body: some View {
        ZStack {
            Rectangle().fill(Theme.bg)
            if let face = ChiefAgent.portrait {
                Image(uiImage: face)
                    .resizable()
                    .interpolation(.high)
                    .scaledToFill()
                    .frame(width: size - 2, height: size - 2)
                    .clipShape(Rectangle())
            } else {
                Text(ChiefAgent.tabLabel)
                    .font(Theme.mono(size * 0.3, weight: .bold))
                    .foregroundStyle(Theme.phosphor)
            }
            Rectangle().strokeBorder(Theme.phosphor.opacity(0.6), lineWidth: 1)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// The Chief Agent tab before Bob is running: his face large and what he does.
struct ChiefAgentIntro: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("# darkarmy \u{00b7} chief agent")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.faint)
                .accessibilityAddTraits(.isHeader)
            ChiefAgentFace(size: 120)
            Text(ChiefAgent.intro)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}
