import SwiftUI

// Dark Army's Signal look for a stand-alone app: the semantic palette, the six
// type roles and the spacing scale, read from SignalTokens.swift.
// Seeded once by Dark Army's agent pack (see design/README.md). Use it unless
// this project defines its own look; edit freely, a resync never rewrites it.

enum Theme {
    static let canvas = SignalTokens.canvas
    static let surface = SignalTokens.surface
    static let raised = SignalTokens.raised
    static let field = SignalTokens.well
    static let text = SignalTokens.text
    static let muted = SignalTokens.muted
    /// Quietest text tier. Never on glass: use `text` or `muted` there.
    static let subtle = SignalTokens.subtle
    /// Tint means "press this": the one primary verb on a screen.
    static let accent = SignalTokens.accent
    static let accentInk = SignalTokens.accentInk
    static let line = SignalTokens.line
    static let control = SignalTokens.control
    static let attention = SignalTokens.attention
    static let danger = SignalTokens.danger
    /// The one alarm colour: a person is waiting. Not a destructive verb.
    static let needsYou = SignalTokens.needsYou
    static let onNeedsYou = SignalTokens.onNeedsYou
    static let controlRadius = SignalTokens.Radii.control
    static let cardRadius = SignalTokens.Radii.card

    enum Space {
        static let xs = SignalTokens.Spacing.xs
        static let sm = SignalTokens.Spacing.sm
        static let md = SignalTokens.Spacing.md
        static let lg = SignalTokens.Spacing.lg
        static let xl = SignalTokens.Spacing.xl
        static let xxl = SignalTokens.Spacing.xxl
    }

    /// One type role: a size from the tokens, drawn in either face. Sentences
    /// use `prose`; `mono` is for identifiers, counts and code.
    struct Role {
        let size: CGFloat

        func prose(_ weight: Font.Weight = .regular) -> Font {
            .system(size: size, weight: weight, design: .default)
        }

        func mono(_ weight: Font.Weight = .regular) -> Font {
            .system(size: size, weight: weight, design: .monospaced)
        }
    }

    /// The six roles: micro, meta, body, title, heading, display. The Mac
    /// scale is one step below the phone's.
    enum Text {
        #if os(macOS)
        static let micro = Role(size: SignalTokens.Typography.desktopMicro)
        static let meta = Role(size: SignalTokens.Typography.desktopMeta)
        static let body = Role(size: SignalTokens.Typography.desktopBody)
        static let title = Role(size: SignalTokens.Typography.desktopTitle)
        static let heading = Role(size: SignalTokens.Typography.desktopHeading)
        static let display = Role(size: SignalTokens.Typography.desktopDisplay)
        #else
        static let micro = Role(size: SignalTokens.Typography.phoneMicro)
        static let meta = Role(size: SignalTokens.Typography.phoneMeta)
        static let body = Role(size: SignalTokens.Typography.phoneBody)
        static let title = Role(size: SignalTokens.Typography.phoneTitle)
        static let heading = Role(size: SignalTokens.Typography.phoneHeading)
        static let display = Role(size: SignalTokens.Typography.phoneDisplay)
        #endif
    }
}
