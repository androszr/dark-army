import SwiftUI

// The new look's colour types, compiled into the app, the widget and the
// widget's tests beside `PhoneLook.generated.swift`.

/// The New look page's own switches. The system's transparency and contrast
/// values are read-only, so these are combined with them, never instead.
struct LookOptions: Equatable {
    var solidBars = false
    var moreContrast = false
}

private struct LookOptionsKey: EnvironmentKey {
    static let defaultValue = LookOptions()
}

extension EnvironmentValues {
    var lookOptions: LookOptions {
        get { self[LookOptionsKey.self] }
        set { self[LookOptionsKey.self] = newValue }
    }
}

/// One sRGB value: six hex digits and a percent of opacity.
struct LookRGBA: Equatable {
    let hex: UInt32
    let percent: Int

    init(_ hex: UInt32, _ percent: Int = 100) {
        self.hex = hex
        self.percent = percent
    }

    var color: Color {
        Color(.sRGB,
              red: Double((hex >> 16) & 0xFF) / 255,
              green: Double((hex >> 8) & 0xFF) / 255,
              blue: Double(hex & 0xFF) / 255,
              opacity: Double(percent) / 100)
    }
}

/// One colour of the look in its four sets. A `ShapeStyle`, so it resolves
/// against the view's own environment: `.foregroundStyle(Look.text)`.
struct LookColor: ShapeStyle {
    let dark: LookRGBA
    let light: LookRGBA
    let darkContrast: LookRGBA
    let lightContrast: LookRGBA

    func color(_ scheme: ColorScheme, moreContrast: Bool) -> Color {
        if scheme == .light { return (moreContrast ? lightContrast : light).color }
        return (moreContrast ? darkContrast : dark).color
    }

    func color(in environment: EnvironmentValues) -> Color {
        color(environment.colorScheme,
              moreContrast: environment.colorSchemeContrast == .increased
                || environment.lookOptions.moreContrast)
    }

    func resolve(in environment: EnvironmentValues) -> Color {
        color(in: environment)
    }
}
